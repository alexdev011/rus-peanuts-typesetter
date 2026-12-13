"""Как Документ выглядит на картинке: Текстовый блок как графический элемент Qt и сцена стрипа.

Этим пользуются и холст окна (с мышью поверх), и экспорт в PNG — поэтому
сохранённый файл выглядит ровно так же, как стрип на экране.
"""
import math
from dataclasses import dataclass

import cv2
import numpy as np
from qtpy.QtCore import QPointF, QRectF, Qt
from qtpy.QtGui import QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPixmap
from qtpy.QtWidgets import QGraphicsScene, QGraphicsTextItem, QStyle, QStyleOptionGraphicsItem

from .document import CharStyle, Document, TextBlock
from .hyphenation import SOFT_HYPHEN

ERASED_COLOR = (130, 0, 255)    # BGR: розовый, которого в чёрно-белом стрипе нет
ERASED_OPACITY = 0.55           # плотность подсветки там, где стёрто чёрное


@dataclass(frozen=True)
class ArchedLetter:
    """Буква изогнутого текста: что, каким стилем, где (центр буквы на базовой линии,
    в координатах блока) и под каким углом рисовать."""
    char: str
    style: CharStyle
    x: float
    y: float
    angle: float        # градусы, по касательной к дуге


def _x(value) -> float:
    """QTextLine.cursorToX в разных версиях PyQt отдаёт число или (число, позиция)."""
    return value[0] if isinstance(value, tuple) else value


def to_qpixmap(bgr) -> QPixmap:
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    return QPixmap.fromImage(QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy())


def erased_overlay(original, image) -> QPixmap:
    """Подсветка стёртого: чем сильнее картинка отличается от Оригинала, тем плотнее цвет."""
    diff = cv2.absdiff(original, image).max(axis=2)
    h, w = diff.shape
    bgra = np.empty((h, w, 4), np.uint8)
    bgra[..., :3] = ERASED_COLOR
    bgra[..., 3] = diff * ERASED_OPACITY
    return QPixmap.fromImage(QImage(bgra.data, w, h, 4 * w, QImage.Format.Format_ARGB32).copy())


class BlockGraphic(QGraphicsTextItem):
    """Текстовый блок на сцене: стиль букв и вид из Typography, Изгиб — побуквенной отрисовкой."""

    def __init__(self, block: TextBlock, typography):
        super().__init__()
        self.block = block
        self.typography = typography
        self.setPlainText(block.text)
        self.refresh()
        self.setPos(block.x, block.y)

    def refresh(self) -> None:
        """Перерисовать после изменения блока (кроме позиции и текста)."""
        self.prepareGeometryChange()
        self.typography.style(self, self.block)
        if self.scene():
            self.scene().update()
        else:
            self.update()

    def text_rect(self) -> QRectF:
        return super().boundingRect()

    def boundingRect(self):
        pad_y = abs(self.block.arch) + 18 if self.block.arch != 0 else 8
        pad_x = 18 if self.block.arch != 0 else 8
        return self.text_rect().adjusted(-pad_x, -pad_y, pad_x, pad_y)

    def is_editing(self) -> bool:
        return self.textInteractionFlags() == Qt.TextInteractionFlag.TextEditorInteraction

    def paint(self, painter, option, widget=None):
        opt = QStyleOptionGraphicsItem(option)
        opt.state &= ~QStyle.StateFlag.State_Selected
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        if self.block.arch != 0 and not self.is_editing():
            self._paint_arched(painter)
        else:
            super().paint(painter, opt, widget)

    def _letter_font(self, style: CharStyle, cache: dict) -> tuple:
        """(шрифт, метрики) буквы этого стиля — без межбуквенного интервала: место буквы
        в строке и так считает Qt, а рисуется каждая буква отдельно."""
        if style not in cache:
            font = QFont(self.typography.qfont(style))
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0)
            cache[style] = (font, QFontMetricsF(font))
        return cache[style]

    def arched_letters(self) -> list:
        """Буквы изогнутого текста. Строки, переносы и место каждой буквы — из раскладки Qt
        (так у букв может быть разный стиль), а дуга одна на весь блок, как деформация «Дуга»
        в Фотошопе: парабола по самой длинной строке, её середина выше краёв на Изгиб
        (ниже — при минусе); каждая буква повёрнута по касательной."""
        arch, text = self.block.arch, self.toPlainText()
        styles = self.block.char_styles()
        if len(styles) != len(text):
            styles = [self.block.base_style] * len(text)
        lines = []                                      # (позиция блока Qt, начало слоя, строка Qt)
        tb = self.document().begin()
        while tb.isValid():
            layout = tb.layout()
            lines += [(tb.position(), layout.position(), layout.lineAt(k)) for k in range(layout.lineCount())]
            tb = tb.next()
        half_w = max([line.naturalTextWidth() / 2 for _, _, line in lines] + [1.0])
        centre_x = self.text_rect().center().x()
        cache, letters = {}, []
        for block_pos, origin, line in lines:
            base_y = origin.y() + line.y() + line.ascent()
            first, last = line.textStart(), line.textStart() + line.textLength()
            for local in range(first, last):
                i = block_pos + local
                ch = text[i]
                if ch == SOFT_HYPHEN:
                    if local != last - 1:
                        continue                        # перенос не здесь — знака не видно
                    ch = "-"
                if ch.isspace():
                    continue
                _, metrics = self._letter_font(styles[i], cache)
                mid = origin.x() + _x(line.cursorToX(local)) + metrics.horizontalAdvance(ch) / 2
                t = (mid - centre_x) / half_w                         # -1 … 1 по самой длинной строке
                letters.append(ArchedLetter(
                    char=ch, style=styles[i], x=mid,
                    y=base_y + arch * (t * t - 0.5),                 # при arch > 0 середина выше краёв
                    angle=math.degrees(math.atan(2.0 * arch * t / half_w)),
                ))
        return letters

    def _paint_arched(self, painter):
        """Каждая буква — своим стилем на дуге, повёрнутая по касательной к ней."""
        bold = self.block.bold
        cache = {}
        painter.save()
        painter.setPen(QColor("black"))
        painter.setBrush(QBrush(QColor("black")))
        for letter in self.arched_letters():
            font, metrics = self._letter_font(letter.style, cache)
            half = metrics.horizontalAdvance(letter.char) / 2
            painter.save()
            painter.translate(letter.x, letter.y)
            painter.rotate(letter.angle)
            if bold > 0:
                path = QPainterPath()
                path.addText(QPointF(-half, 0), font, letter.char)
                painter.setPen(QPen(QColor("black"), self.typography.pen_width(bold, letter.style.size),
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.drawPath(path)
            else:
                painter.setFont(font)
                painter.drawText(QPointF(-half, 0), letter.char)
            painter.restore()
        painter.restore()


def build_scene(doc: Document, typography) -> QGraphicsScene:
    """Сцена с очищенным стрипом и всеми Текстовыми блоками Документа (без интерактива)."""
    scene = QGraphicsScene()
    if doc.image is not None:
        pixmap = to_qpixmap(doc.image)
        scene.addPixmap(pixmap)
        scene.setSceneRect(QRectF(pixmap.rect()))
    for block in doc.blocks:
        scene.addItem(BlockGraphic(block, typography))
    return scene


def render_scene(scene: QGraphicsScene, size) -> QImage:
    """Сцена в картинку: белый фон, сглаживание текста — как кнопка «Сохранить (PNG)»."""
    img = QImage(size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.white)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    scene.render(painter)
    painter.end()
    return img
