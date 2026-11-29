"""Раскладка текста через Qt: стиль букв, ширина колонки, Жирность и автоподбор кегля.

Один и тот же `Typography.style()` используется и для измерения (при расстановке),
и для показа на холсте, поэтому размеры совпадают с тем, что видно на экране.

Стиль каждой буквы ложится в формат знака Qt. Кроме шрифта, там же хранится сам
CharStyle (свойство STYLE_PROPERTY): по нему после правки текста восстанавливается
стиль каждой буквы, и новые буквы наследуют стиль соседней, как в Фотошопе.
"""
import json
from dataclasses import asdict, dataclass
from functools import lru_cache

from qtpy.QtCore import QRectF, Qt
from qtpy.QtGui import QBrush, QColor, QFont, QFontMetricsF, QGuiApplication, QPen, QTextCharFormat, QTextCursor
from qtpy.QtWidgets import QGraphicsTextItem

from .document import CharStyle, TextBlock
from .fonts import FontLibrary
from .hyphenation import SOFT_HYPHEN, hyphenate_text
from .punctuation import fix_punctuation
from .translation import Line

REPLY_START_SIZE = 11.0
SOUND_START_SIZE = 28.0
STYLE_PROPERTY = 0x100000 + 1   # QTextFormat.UserProperty + 1: CharStyle буквы в формате знака


def _style_key(style: CharStyle) -> str:
    return json.dumps(asdict(style), sort_keys=True, ensure_ascii=False)


@lru_cache(maxsize=512)
def _style_from_key(key: str) -> CharStyle:
    return CharStyle(**json.loads(key))


def _runs(styles):
    """[(длина, стиль)] для подряд идущих одинаковых стилей."""
    runs = []
    for s in styles:
        if runs and runs[-1][1] == s:
            runs[-1][0] += 1
        else:
            runs.append([1, s])
    return runs


def _dpi() -> float:
    screen = QGuiApplication.primaryScreen()
    return screen.logicalDotsPerInchY() if screen else 96.0


@dataclass(frozen=True)
class SetLine:
    """Строка текста так, как её разложил Qt (координаты — относительно блока)."""
    text: str           # с дефисом на месте переноса, без мягких переносов
    center_x: float
    baseline_y: float
    width: float        # ширина набранной строки
    styles: tuple = ()  # CharStyle каждой буквы `text`


@dataclass(frozen=True)
class SetText:
    """Разложенный текст блока: строки, кегль большинства букв и интерлиньяж в пикселях стрипа."""
    lines: list
    size_px: float
    leading_px: float
    px_per_pt: float = 96 / 72      # пикселей стрипа в пункте кегля


class Typography:
    def __init__(self, fonts: FontLibrary):
        self.fonts = fonts

    # ------------------------------------------------------------------ стиль

    def qfont(self, style: CharStyle) -> QFont:
        """Шрифт Qt для стиля букв. Высоты букв в Qt нет: буквы выше в height раз — это
        кегль больше во столько же раз при ширине, меньшей во столько же раз (форма та же)."""
        f = QFont(self.fonts.family(style.font))
        h = style.height / 100
        f.setPointSizeF(max(5.0, style.size) * h)
        f.setStretch(max(1, round(style.stretch / h)))
        f.setItalic(style.italic)
        if style.tracking:
            em = max(5.0, style.size) * _dpi() / 72
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, em * style.tracking / 1000)
        return f

    def font(self, block: TextBlock) -> QFont:
        """Шрифт большинства букв блока (им же набираются буквы в пустом блоке)."""
        return self.qfont(block.base_style)

    @staticmethod
    def pen_width(bold: int, size: float) -> float:
        """Толщина обводки Жирности для букв такого кегля."""
        return bold * max(0.32, size * 0.032) if bold > 0 else 0.0

    @classmethod
    def bold_pen_width(cls, block: TextBlock) -> float:
        return cls.pen_width(block.bold, block.size)

    def char_format(self, style: CharStyle, bold: int) -> QTextCharFormat:
        """Формат знака Qt для буквы этого стиля в блоке с такой Жирностью."""
        fmt = QTextCharFormat()
        fmt.setFont(self.qfont(style))
        fmt.setForeground(QBrush(QColor("black")))
        if bold > 0:
            fmt.setTextOutline(QPen(QColor("black"), self.pen_width(bold, style.size), Qt.PenStyle.SolidLine,
                                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        else:
            fmt.setTextOutline(QPen(Qt.PenStyle.NoPen))
        fmt.setProperty(STYLE_PROPERTY, _style_key(style))
        return fmt

    def read_styles(self, item: QGraphicsTextItem, block: TextBlock) -> list:
        """Стиль каждой буквы текста, который сейчас в элементе (в том числе набранного в правке)."""
        doc = item.document()
        cursor = QTextCursor(doc)
        styles, prev = [], block.base_style
        for i in range(doc.characterCount() - 1):
            cursor.setPosition(i + 1)               # формат знака перед курсором — знака i
            key = cursor.charFormat().property(STYLE_PROPERTY)
            prev = _style_from_key(key) if isinstance(key, str) and key else prev
            styles.append(prev)
        return styles

    def style(self, item: QGraphicsTextItem, block: TextBlock) -> None:
        """Применяет к текстовому элементу Qt шрифт и вид блока (текст не меняет)."""
        f = self.font(block)
        item.setFont(f)
        item.document().setDefaultFont(f)
        item.setDefaultTextColor(QColor("black"))
        if block.is_reply:
            item.setTextWidth(max(TextBlock.MIN_WIDTH, block.width))
            doc = item.document()
            opt = doc.defaultTextOption()
            opt.setAlignment(Qt.AlignmentFlag.AlignCenter)
            opt.setWrapMode(opt.WrapMode.WordWrap)
            doc.setDefaultTextOption(opt)
        else:
            item.setTextWidth(-1)
        self.apply_char_format(item, block)

    def apply_char_format(self, item: QGraphicsTextItem, block: TextBlock) -> None:
        """Стиль каждой буквы (без «залипания» старого) и плавная Жирность обводкой.
        Текст и курсор элемента не меняются."""
        doc = item.document()
        cursor = QTextCursor(doc)
        styles = block.char_styles()
        if not styles or doc.characterCount() - 1 != len(styles):
            # пустой блок (или текст в элементе ещё не тот): всё — стилем большинства, им же наберутся буквы
            fmt = self.char_format(block.base_style, block.bold)
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.setCharFormat(fmt)
            cursor.setBlockCharFormat(fmt)
            return
        pos = 0
        for length, style in _runs(styles):
            cursor.setPosition(pos)
            cursor.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(self.char_format(style, block.bold))
            pos += length

    # -------------------------------------------------------------- измерение

    def bounds(self, block: TextBlock) -> QRectF:
        """Прямоугольник текста блока в его собственных координатах (без полей под Изгиб)."""
        probe = QGraphicsTextItem()
        probe.setPlainText(block.text)
        self.style(probe, block)
        return probe.boundingRect()

    def set_text(self, block: TextBlock) -> SetText:
        """Строки блока с точными переносами Qt и стилем каждой буквы — для экспорта в другие программы."""
        probe = QGraphicsTextItem()
        probe.setPlainText(block.text)
        self.style(probe, block)
        styles = block.char_styles()
        if len(styles) != len(block.text):
            styles = [block.base_style] * len(block.text)
        lines = []
        b = probe.document().begin()
        while b.isValid():
            layout, text, origin = b.layout(), b.text(), b.layout().position()
            for i in range(layout.lineCount()):
                ln = layout.lineAt(i)
                start = ln.textStart()
                letters = list(zip(text[start:start + ln.textLength()],
                                   styles[b.position() + start:b.position() + start + ln.textLength()]))
                while letters and letters[-1][0] == " ":
                    letters.pop()
                if letters and letters[-1][0] == SOFT_HYPHEN:
                    letters[-1] = ("-", letters[-1][1])     # перенос здесь — дефис его стилем
                letters = [(c, st) for c, st in letters if c != SOFT_HYPHEN]
                lines.append(SetLine(
                    text="".join(c for c, _ in letters),
                    center_x=origin.x() + ln.naturalTextRect().center().x(),
                    baseline_y=origin.y() + ln.y() + ln.ascent(),
                    width=ln.naturalTextWidth(),
                    styles=tuple(st for _, st in letters),
                ))
            b = b.next()
        px_per_pt = _dpi() / 72.0
        if len(lines) > 1:
            leading = lines[1].baseline_y - lines[0].baseline_y
        else:
            leading = QFontMetricsF(probe.font()).lineSpacing()
        return SetText(lines=lines, size_px=block.size * px_per_pt, leading_px=leading, px_per_pt=px_per_pt)

    def fit(self, line: Line, box) -> TextBlock:
        """Текстовый блок для строки Перевода, вписанный и отцентрованный в место на стрипе."""
        bx, by, bw, bh = box[0], box[1], box[2], box[3]
        text = fix_punctuation(line.text).upper()
        text = hyphenate_text(text) if line.is_reply else text
        block = TextBlock(
            text=text, is_reply=line.is_reply, font=self.fonts.default,
            x=0.0, y=0.0, width=bw,
            size=REPLY_START_SIZE if line.is_reply else SOUND_START_SIZE,
            arch=getattr(box, "arch", 0),
        )
        probe = QGraphicsTextItem()
        probe.setPlainText(text)

        if line.is_reply:
            target_w, target_h = max(70, bw * 0.94), max(32, bh * 0.96)
            block.width = target_w
            sizes, best, slack_w, slack_h, lift = [s / 2.0 for s in range(44, 12, -1)], 6.5, 1.05, 1.06, 2
        else:
            target_w, target_h = bw, bh
            sizes, best, slack_w, slack_h, lift = [float(s) for s in range(58, 14, -1)], 20.0, 1.08, 1.15, 0

        for size in sizes:
            block.size = size
            self.style(probe, block)
            rect = probe.boundingRect()
            if rect.width() <= target_w * slack_w and rect.height() <= target_h * slack_h:
                best = size
                break
        block.size = best
        self.style(probe, block)
        rect = probe.boundingRect()
        block.x = bx + (bw - rect.width()) / 2
        block.y = by + (bh - rect.height()) / 2 - lift
        return block
