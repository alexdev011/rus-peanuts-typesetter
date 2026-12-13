"""Документ вёрстки: стрип, Перевод, Текстовые блоки и история отмены.

Документ — единственный источник правды о том, что стоит на стрипе. Интерфейс
только показывает его и вызывает его операции; каждая правка, которую можно
отменить, начинается с `checkpoint()`.
"""
import copy
from collections import Counter
from dataclasses import dataclass, field, replace

import cv2
import numpy as np

from . import analysis as _analysis
from .analysis import Box, SoundBox, StripAnalysis
from .hyphenation import SOFT_HYPHEN, hyphenate_text
from .punctuation import punctuation_replacements
from .translation import Line

HISTORY_LIMIT = 40

# Цвета Карандаша (BGR, как картинка стрипа) и как они хранятся в слое Карандаша
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RESTORE = "original"        # «Вернуть»: вместо краски — пиксели Оригинала
_PENCIL_CODE = {WHITE: 1, BLACK: 2, RESTORE: 3}

# Запасной ряд мест вверху стрипа для строк, которым не нашлось места
FALLBACK_X, FALLBACK_STEP, FALLBACK_Y, FALLBACK_W, FALLBACK_H = 80, 180, 45, 160, 70


@dataclass(frozen=True)
class CharStyle:
    """Как набрана буква — как панель «Символ» в Фотошопе."""
    font: str               # Шрифт: PostScript-имя из Набора шрифтов
    size: float             # кегль
    height: int = 100       # высота букв, %
    stretch: int = 100      # ширина букв (растяжение), %
    tracking: int = 0       # межбуквенный интервал, тысячные доли кегля (как в Фотошопе)
    italic: bool = False


# Пределы свойств букв (кегль ограничен снизу MIN_SIZE)
STYLE_LIMITS = {"size": (5.0, 300.0), "height": (50, 300), "stretch": (50, 400), "tracking": (-500, 1000)}


def clamp_style(**changes) -> dict:
    """Значения свойств букв в допустимых пределах (font — строка, italic — да/нет)."""
    out = {}
    for name, value in changes.items():
        if name == "font":
            out[name] = str(value)
        elif name == "italic":
            out[name] = bool(value)
        else:
            low, high = STYLE_LIMITS[name]
            value = max(low, min(high, value))
            out[name] = round(float(value), 2) if name == "size" else int(round(value))
    return out


@dataclass(frozen=True)
class Span:
    """Буквы text[start:end], набранные не так, как остальной текст блока."""
    start: int
    end: int
    style: CharStyle


@dataclass
class TextBlock:
    """Русский текст одной Реплики или одного Звука на стрипе.

    У каждой буквы свой стиль (CharStyle). Хранится он так: поля font…italic — стиль
    большинства букв, а `spans` — куски, набранные иначе. Это только способ хранения:
    правка всего блока меняет свойство у всех букв, а `set_char_styles` сама выбирает,
    какой стиль держать в полях.
    """
    text: str               # как показывается, с мягкими переносами
    is_reply: bool          # Реплика переносится по колонке, Звук стоит одной строкой
    font: str               # Шрифт большинства букв: PostScript-имя из Набора шрифтов
    x: float                # левый верхний угол текста
    y: float
    width: float            # ширина колонки Реплики
    size: float             # кегль большинства букв
    stretch: int = 100      # ширина букв, %
    italic: bool = False
    bold: int = 0           # Жирность 0..10 — у всего блока
    arch: int = 0           # Изгиб: плюс — дуга вверх — у всего блока
    height: int = 100       # высота букв, %
    tracking: int = 0       # межбуквенный интервал, тысячные доли кегля
    spans: list = field(default_factory=list)   # [Span] по возрастанию, не пересекаются

    MIN_SIZE = 5.0
    MAX_DRAG_SIZE = 72.0
    MIN_WIDTH = 45

    # ------------------------------------------------------------ стиль букв

    @property
    def base_style(self) -> CharStyle:
        """Стиль букв, не попавших в `spans`."""
        return CharStyle(self.font, self.size, self.height, self.stretch, self.tracking, self.italic)

    def _set_base(self, s: CharStyle) -> None:
        self.font, self.size, self.height = s.font, s.size, s.height
        self.stretch, self.tracking, self.italic = s.stretch, s.tracking, s.italic

    def char_styles(self) -> list:
        """Стиль каждой буквы `text`."""
        styles = [self.base_style] * len(self.text)
        for sp in self.spans:
            styles[sp.start:sp.end] = [sp.style] * (sp.end - sp.start)
        return styles

    def set_char_styles(self, styles) -> None:
        """Задать стиль каждой буквы. В поля идёт самый частый стиль, остальное — в `spans`."""
        styles = list(styles)
        if len(styles) != len(self.text):
            raise ValueError("стилей должно быть столько же, сколько букв")
        if styles:
            counts = Counter(styles)
            top = max(counts.values())
            if counts.get(self.base_style, 0) < top:
                self._set_base(next(s for s in styles if counts[s] == top))
        base, spans, i = self.base_style, [], 0
        while i < len(styles):
            j = i + 1
            while j < len(styles) and styles[j] == styles[i]:
                j += 1
            if styles[i] != base:
                spans.append(Span(i, j, styles[i]))
            i = j
        self.spans = spans

    @property
    def uniform(self) -> bool:
        """Все буквы набраны одинаково."""
        return not self.spans

    def set_style(self, start: int = 0, end: int | None = None, **changes) -> None:
        """Свойства (font, size, height, stretch, tracking, italic) букв text[start:end];
        по умолчанию — всех букв, и тогда и тех, что будут набраны в пустом блоке."""
        changes = clamp_style(**changes)
        styles = self.char_styles()
        end = len(styles) if end is None else end
        styles[start:end] = [replace(s, **changes) for s in styles[start:end]]
        if start == 0 and end == len(styles):
            self._set_base(replace(self.base_style, **changes))
        self.set_char_styles(styles)

    def scale(self, factor: float, like: "TextBlock | None" = None) -> None:
        """Все кегли в `factor` раз — от кеглей блока `like` (по умолчанию этого же):
        маркер считает от состояния на начало перетаскивания, чтобы не копилось округление."""
        src = like if like is not None else self
        size = clamp_style(size=src.size * factor)["size"]
        styles = [replace(s, size=clamp_style(size=s.size * factor)["size"]) for s in src.char_styles()]
        self._set_base(replace(src.base_style, size=size))
        self.set_char_styles(styles)

    # ---------------------------------------------- свойства всего блока

    def set_stretch(self, value) -> None:
        self.set_style(stretch=value)

    def set_bold(self, value) -> None:
        self.bold = max(0, min(10, int(value)))

    def set_italic(self, on) -> None:
        self.set_style(italic=on)

    def set_font(self, postscript) -> None:
        self.set_style(font=postscript)

    def set_arch(self, value) -> None:
        self.arch = max(-150, min(150, int(value)))

    def set_text(self, text: str, styles=None) -> None:
        """Новый текст (из правки). `styles` — стиль каждой его буквы, по умолчанию как у
        большинства. Прямые кавычки и … заменяются, у Реплик переносы расставляются заново;
        новые знаки получают стиль буквы, из которой получились или за которой стоят."""
        styles = list(styles) if styles is not None else [self.base_style] * len(text)
        chars = [(c, s) for c, s in zip(text, styles) if c != SOFT_HYPHEN]
        plain = "".join(c for c, _ in chars)
        chars = [(r, s) for (_, s), rep in zip(chars, punctuation_replacements(plain)) for r in rep]
        plain = "".join(c for c, _ in chars)
        final = hyphenate_text(plain) if self.is_reply else plain
        out, j = [], 0
        for c in final:
            if c == SOFT_HYPHEN:
                out.append(chars[j - 1][1] if j else self.base_style)
            else:
                out.append(chars[j][1])
                j += 1
        self.text = final
        self.set_char_styles(out)


def assign_places(lines: list[Line], bubbles: list[Box], sounds: list[SoundBox], width: int | None = None):
    """Сопоставляет строки Перевода местам на стрипе по Порядку чтения.

    N-я Реплика идёт в N-й Бабл, N-й Звук — в N-е место Звука. Строки без места
    встают в запасной ряд вверху стрипа и не сдвигают остальные; если ряд не влезает
    в ширину стрипа `width`, он продолжается ниже.
    """
    per_row = max(1, (width - FALLBACK_X) // FALLBACK_STEP) if width else 10 ** 6
    bubble_idx = sound_idx = spare = 0
    for line in lines:
        if line.is_reply and bubble_idx < len(bubbles):
            box = bubbles[bubble_idx]
            bubble_idx += 1
        elif not line.is_reply and sound_idx < len(sounds):
            box = sounds[sound_idx]
            sound_idx += 1
        else:
            col, row = spare % per_row, spare // per_row
            box = Box(FALLBACK_X + col * FALLBACK_STEP, FALLBACK_Y + row * (FALLBACK_H + 20), FALLBACK_W, FALLBACK_H)
            spare += 1
        yield line, box


class Document:
    """Картинка под текстом (`image`) собирается из трёх слоёв: Оригинал с Очисткой Баблов,
    стёртые Звуки, на которые встал Перевод, и слой Карандаша поверх. Поэтому новый
    Перевод не стирает работу Карандашом."""

    def __init__(self, typography):
        self.typography = typography
        self.analysis: StripAnalysis | None = None
        self.lines: list[Line] | None = None
        self.image: np.ndarray | None = None      # то, что видно под текстом
        self.pencil: np.ndarray | None = None     # слой Карандаша: 0 — нет, иначе _PENCIL_CODE
        self.erased_sounds: tuple = ()            # номера Звуков, стёртых под строками Перевода
        self.blocks: list[TextBlock] = []
        self._history: list = []
        self._edits = 0                           # правок с открытия стрипа (для «не сохранено»)
        self._saved_at = 0

    @property
    def edited(self) -> bool:
        """Стрип правили руками (или загружали в него Перевод) после открытия."""
        return self._edits > 0

    @property
    def dirty(self) -> bool:
        """Есть правки, которые ещё не сохранены."""
        return self._edits != self._saved_at

    @property
    def version(self) -> int:
        """Номер состояния: растёт с каждой правкой и отменой."""
        return self._edits

    def mark_saved(self, version: int | None = None) -> None:
        """Сохранено текущее состояние или, если сохранение шло долго, состояние `version`."""
        self._saved_at = self._edits if version is None else max(self._saved_at, version)

    # ------------------------------------------------------------ состояние

    @property
    def original(self) -> np.ndarray | None:
        return self.analysis.original if self.analysis else None

    @property
    def bubbles(self) -> list[Box]:
        return self.analysis.bubbles if self.analysis else []

    @property
    def sounds(self) -> list[SoundBox]:
        return self.analysis.sounds if self.analysis else []

    # -------------------------------------------------------- стрип и Перевод

    def open_strip(self, image: np.ndarray, lines: list[Line] | None = None) -> None:
        """Новый стрип: анализ, Очистка и расстановка Перевода. История начинается заново."""
        self.analysis = _analysis.analyze(image)
        self.pencil = np.zeros(image.shape[:2], np.uint8)
        if lines is not None:
            self.lines = lines
        self._history.clear()
        self._edits = self._saved_at = 0
        self._place()

    def set_translation(self, lines: list[Line]) -> None:
        """Новый Перевод: Текстовые блоки расставляются заново (это можно отменить).
        Работа Карандашом остаётся."""
        if self.image is not None:
            self.checkpoint()
        self.lines = lines
        self._place()

    def _place(self) -> None:
        width = self.analysis.original.shape[1] if self.analysis is not None else None
        placed = list(assign_places(self.lines or [], self.bubbles, self.sounds, width))
        self.blocks = [self.typography.fit(line, box) for line, box in placed]
        self.erased_sounds = tuple(k for k, s in enumerate(self.sounds) if any(box is s for _, box in placed))
        self._render()

    def _render(self) -> None:
        """Собирает картинку под текстом: Очистка, стёртые Звуки, Карандаш."""
        if self.analysis is None:
            self.image = None
            return
        self.image = self.analysis.cleaned_with(self.erased_sounds)
        if self.pencil is not None:
            self._apply_pencil(np.s_[:, :])

    def _apply_pencil(self, area) -> None:
        """Накладывает слой Карандаша на кусок картинки `area`."""
        image, pencil, original = self.image[area], self.pencil[area], self.analysis.original[area]
        image[pencil == _PENCIL_CODE[WHITE]] = WHITE
        image[pencil == _PENCIL_CODE[BLACK]] = BLACK
        restored = pencil == _PENCIL_CODE[RESTORE]
        image[restored] = original[restored]

    # ---------------------------------------------------------------- правки

    def add(self, block: TextBlock) -> None:
        """Текстовый блок, добавленный вручную (инструмент «Текст»)."""
        self.blocks.append(block)

    def remove(self, blocks) -> None:
        ids = {id(b) for b in blocks}
        self.blocks = [b for b in self.blocks if id(b) not in ids]

    def paint(self, x0: int, y0: int, x1: int, y1: int, radius: int, color) -> bool:
        """Карандаш: закрашивает стрип линией от (x0, y0) до (x1, y1) круглой кистью.

        Цвет — WHITE, BLACK или RESTORE (вернуть Оригинал: и стёртое Очисткой, и закрашенное). Края без сглаживания, как у карандаша Фотошопа.
        False — стрипа нет или кисть не достаёт до картинки.
        """
        if self.image is None or self.pencil is None:
            return False
        h, w = self.image.shape[:2]
        r = max(0, int(radius))
        if max(x0, x1) < -r or min(x0, x1) >= w + r or max(y0, y1) < -r or min(y0, y1) >= h + r:
            return False
        code = _PENCIL_CODE[color]
        cv2.circle(self.pencil, (x0, y0), r, code, -1)
        if (x0, y0) != (x1, y1):
            cv2.line(self.pencil, (x0, y0), (x1, y1), code, 2 * r + 1)
            cv2.circle(self.pencil, (x1, y1), r, code, -1)
        self._apply_pencil(self.stroke_area(x0, y0, x1, y1, r))
        return True

    def stroke_area(self, x0: int, y0: int, x1: int, y1: int, radius: int) -> tuple[slice, slice]:
        """Кусок картинки (строки, столбцы), который мог задеть такой штрих Карандаша."""
        h, w = self.image.shape[:2]
        pad = radius + 2
        return (slice(max(0, min(y0, y1) - pad), max(0, min(h, max(y0, y1) + pad + 1))),
                slice(max(0, min(x0, x1) - pad), max(0, min(w, max(x0, x1) + pad + 1))))

    # --------------------------------------------------------------- отмена

    def checkpoint(self, selected=()) -> None:
        """Запоминает состояние перед правкой. `selected` — индексы выделенных блоков."""
        if self.image is None:
            return
        self._history.append((self.pencil.copy(), copy.deepcopy(self.blocks), self.lines, self.erased_sounds,
                              tuple(selected)))
        self._edits += 1
        if len(self._history) > HISTORY_LIMIT:
            self._history.pop(0)

    def drop_checkpoint(self) -> None:
        """Отменяет последний checkpoint, если правка в итоге ничего не изменила."""
        if self._history:
            self._history.pop()
            self._edits -= 1

    @property
    def can_undo(self) -> bool:
        return bool(self._history)

    @property
    def history_size(self) -> int:
        return len(self._history)

    def undo(self):
        """Возвращает предыдущее состояние. Результат — индексы блоков, которые были
        выделены, или None, если отменять нечего."""
        if not self._history:
            return None
        self.pencil, self.blocks, self.lines, self.erased_sounds, selected = self._history.pop()
        self._edits += 1  # отмена — тоже изменение по сравнению с сохранённым
        self._render()
        return list(selected)
