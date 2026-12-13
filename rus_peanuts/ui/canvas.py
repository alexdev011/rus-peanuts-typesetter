"""Холст со стрипом: стрип вписывается в окно, Ctrl+колесо — масштаб, Карандаш и инструмент «Текст».

Карандаш закрашивает стрип белым или чёрным либо возвращает Оригинал («Вернуть»). Пока он включён, левая кнопка мыши
рисует выбранным цветом, а блоки не выделяются и не двигаются. Правая кнопка
мыши всегда рисует белым — быстрый ластик и без включённого Карандаша.

Инструмент «Текст» создаёт боксы: протянуть рамку — бокс такой ширины, просто клик —
бокс стандартной ширины. Клик по тексту открывает его правку, клик мимо — заканчивает её.
"""
from qtpy.QtCore import QPointF, QRect, QSize, Qt
from qtpy.QtGui import QColor, QCursor, QPainter, QPen, QPixmap
from qtpy.QtWidgets import QGraphicsView, QRubberBand

from rus_peanuts.typesetting.document import WHITE

from .block_item import BlockItem

ZOOM_STEP = 1.15
MIN_SCALE, MAX_SCALE = 0.05, 8.0
DEFAULT_BRUSH = 24          # толщина Карандаша в пикселях стрипа
MAX_CURSOR = 256            # больше этого курсор-кружок не рисуется
MIN_BOX_DRAG = 6            # рамка уже этого (в точках экрана) — это просто клик
ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}


class StripCanvasView(QGraphicsView):
    """`editor` — окно вёрстки: даёт `can_paint`, `checkpoint()`, `paint(x0, y0, x1, y1, radius, color)`,
    `nudge(dx, dy, repeat)`, а для инструмента «Текст» — `editing_item()`, `finish_editing()`,
    `edit_block(item, pos)` и `add_text_box(x, y, width)`."""

    def __init__(self, scene, editor):
        super().__init__(scene)
        self.editor = editor
        self.fit_mode = True  # стрип вписан в окно и следует за размером окна
        self.pencil = False
        self.text_tool = False
        self.pencil_color = WHITE
        self.brush_size = DEFAULT_BRUSH
        self._stroke = None   # (кнопка мыши, цвет, последняя точка) — пока ведётся штрих
        self._box_start = None  # где начали тянуть рамку бокса (точка окна)
        self._rubber = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # -------------------------------------------------------------- масштаб

    @property
    def zoom_level(self) -> float:
        return self.transform().m11()

    def fit(self) -> None:
        """Вписать стрип в окно целиком (но не увеличивать больше 100 %)."""
        self.fit_mode = True
        rect = self.scene().sceneRect() if self.scene() else None
        if rect is None or rect.isEmpty():
            return
        self.resetTransform()
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        if self.zoom_level > 1.0:
            self.resetTransform()
        self._update_cursor()

    def zoom(self, factor: float) -> None:
        self.fit_mode = False
        factor = max(MIN_SCALE / self.zoom_level, min(MAX_SCALE / self.zoom_level, factor))
        self.scale(factor, factor)
        self._update_cursor()

    def keyPressEvent(self, event):
        """Стрелки двигают выделенные блоки (Shift — в 10 раз дальше). В правке текста и без
        выделения стрелки работают как обычно: курсор по буквам или прокрутка стрипа."""
        step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        offset = ARROWS.get(event.key())
        if offset and self.editor.nudge(offset[0] * step, offset[1] * step, event.isAutoRepeat()):
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(ZOOM_STEP if event.angleDelta().y() > 0 else 1 / ZOOM_STEP)
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit_mode:
            self.fit()

    # ------------------------------------------------------------- Карандаш

    def set_pencil(self, on: bool) -> None:
        """Включить или выключить Карандаш: пока он включён, блоки не трогаются мышью."""
        self.pencil = bool(on)
        self.setInteractive(not self.pencil)
        self._update_cursor()

    def set_text_tool(self, on: bool) -> None:
        """Включить или выключить инструмент «Текст»."""
        self.text_tool = bool(on)
        self._update_cursor()

    def set_brush(self, color=None, size=None) -> None:
        if color is not None:
            self.pencil_color = color
        if size is not None:
            self.brush_size = max(1, int(size))
        self._update_cursor()

    @property
    def brush_radius(self) -> int:
        return self.brush_size // 2

    def _update_cursor(self) -> None:
        """Курсор Карандаша — кружок толщины кисти в текущем масштабе; у «Текста» — I-образный."""
        if self.text_tool:
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            return
        if not self.pencil:
            self.viewport().unsetCursor()
            return
        d = max(4, min(MAX_CURSOR, round(self.brush_size * self.zoom_level)))
        pix = QPixmap(d + 3, d + 3)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor("white"), 3))
        p.drawEllipse(QPointF((d + 3) / 2, (d + 3) / 2), d / 2, d / 2)
        p.setPen(QPen(QColor("black"), 1))
        p.drawEllipse(QPointF((d + 3) / 2, (d + 3) / 2), d / 2, d / 2)
        p.end()
        self.viewport().setCursor(QCursor(pix, (d + 3) // 2, (d + 3) // 2))

    def _paint_to(self, view_pos) -> None:
        button, color, last = self._stroke
        pt = self.mapToScene(view_pos)
        x, y = int(pt.x()), int(pt.y())
        x0, y0 = last if last is not None else (x, y)
        self.editor.paint(x0, y0, x, y, self.brush_radius, color)
        self._stroke = (button, color, (x, y))

    def mousePressEvent(self, event):
        color = None
        if self._stroke is None and self.editor.can_paint:
            if event.button() == Qt.MouseButton.RightButton:
                color = WHITE
            elif event.button() == Qt.MouseButton.LeftButton and self.pencil:
                color = self.pencil_color
        if color is not None:
            self.editor.checkpoint()        # каждый штрих — один шаг отмены
            self._stroke = (event.button(), color, None)
            self._paint_to(event.pos())
            event.accept()
            return
        if self.text_tool and event.button() == Qt.MouseButton.LeftButton and self._stroke is None:
            self._text_press(event)
            return
        super().mousePressEvent(event)

    def _text_press(self, event) -> None:
        editing = self.editor.editing_item()
        hit = next((it for it in self.items(event.pos()) if isinstance(it, BlockItem)), None)
        if editing is not None and hit is editing:
            super().mousePressEvent(event)          # курсор и выделение букв внутри текста
            return
        event.accept()
        if editing is not None:
            self.editor.finish_editing()            # клик мимо — закончить правку, нового бокса нет
        elif hit is not None:
            self.editor.edit_block(hit, self.mapToScene(event.pos()))
        elif self.editor.can_paint:
            self._box_start = event.pos()
            self._rubber.setGeometry(QRect(event.pos(), QSize()))
            self._rubber.show()

    def mouseMoveEvent(self, event):
        if self._stroke is not None:
            if self.editor.can_paint:
                self._paint_to(event.pos())
            event.accept()
            return
        if self._box_start is not None:
            self._rubber.setGeometry(QRect(self._box_start, event.pos()).normalized())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._stroke is not None and event.button() == self._stroke[0]:
            self._stroke = None
            event.accept()
            return
        if self._box_start is not None and event.button() == Qt.MouseButton.LeftButton:
            rect = QRect(self._box_start, event.pos()).normalized()
            self._box_start = None
            self._rubber.hide()
            if rect.width() < MIN_BOX_DRAG:
                pt = self.mapToScene(rect.center())
                self.editor.add_text_box(pt.x(), pt.y())              # клик: бокс вокруг точки
            else:
                area = self.mapToScene(rect).boundingRect()
                self.editor.add_text_box(area.left(), area.top(), area.width())
            event.accept()
            return
        super().mouseReleaseEvent(event)
