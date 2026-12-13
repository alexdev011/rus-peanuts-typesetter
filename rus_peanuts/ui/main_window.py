"""Главное окно: вкладка вёрстки (холст + панель кнопок) и вкладка Multi tool."""
import os
import statistics
import sys
from pathlib import Path

from qtpy.QtCore import QProcess, QRectF, Qt, QTimer, QUrl
from qtpy.QtGui import QDesktopServices, QFont, QIcon, QKeySequence, QPainter, QShortcut
from qtpy.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QFileDialog, QGraphicsPixmapItem, QGraphicsScene, QHBoxLayout,
    QInputDialog, QLabel,
    QDoubleSpinBox, QListWidget, QMainWindow, QMenu, QMessageBox, QPushButton, QSizePolicy, QSpinBox, QSplitter,
    QTabWidget, QVBoxLayout, QWidget,
)

from rus_peanuts import publishing, update
from rus_peanuts.export import psd
from rus_peanuts.export.png import export_png
from rus_peanuts.typesetting import analysis, project, translation
from rus_peanuts.typesetting.batch import IMAGE_EXTENSIONS, Batch, strip_date
from rus_peanuts.typesetting.document import BLACK, RESTORE, WHITE, Document, TextBlock, clamp_style
from rus_peanuts.typesetting.fonts import FONT_EXTENSIONS
from rus_peanuts.typesetting.hyphenation import SOFT_HYPHEN
from rus_peanuts.typesetting.layout import REPLY_START_SIZE, Typography

from . import dialogs, embedded
from .icons import cursor_icon
from rus_peanuts.typesetting.graphics import erased_overlay, to_qpixmap

from .block_item import BlockItem
from .canvas import DEFAULT_BRUSH, StripCanvasView
from .multitool_tab import MultiToolQtTab
from .qt_setup import add_action
from .update_bar import UpdateBar


cv2_to_qpixmap = to_qpixmap
RECENT_FONTS = 5  # сколько недавних шрифтов показывать вверху списка
TEXT_BOX_WIDTH = 160  # ширина бокса, созданного инструментом «Текст» простым кликом


def result_path(filename: str = "") -> str:
    """Путь в папке result — той же, куда пишет Multi tool. Окна сохранения открываются в ней."""
    folder = os.path.abspath(publishing.RESULT_DIR)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, filename) if filename else folder


class MainWindow(QMainWindow):
    def __init__(self, typography: Typography):
        super().__init__()
        self.setWindowTitle("RUS PEANUTS — Auto-Typesetter")
        self.resize(1320, 860)
        self.setAcceptDrops(True)

        self.typography = typography
        self.document = Document(typography)
        self.current_txt_path = None            # Файл перевода
        self.strip_name = "strip"
        self.strip_path = None                  # Оригинал, открытый одним файлом
        self.batch: Batch | None = None         # Пачка, если открыта папка
        self.batch_index = -1
        self.batch_problems = None
        self.psd_process = None
        self.items: list[BlockItem] = []        # Текстовые блоки на холсте, в порядке Документа
        self.new_box = None                     # (бокс инструмента «Текст», Документ.version после создания)
        self.pick_note = ""                     # что не так с выбором Перевода для одного стрипа
        self.cleaned_pixmap = None
        self.orig_qpixmap = None
        self.pixmap_item = None
        self._leaving = False
        self.erased_item = None                 # подсветка стёртого, пока включено «Вернуть»
        self.items: list[BlockItem] = []
        self.recent_fonts: list[str] = []
        self._syncing = False

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(10, 6, 10, 10)

        #Фиксированный логотип по центру сверху
        header_layout = QHBoxLayout()
        header_layout.addStretch()
        self.lbl_logo = QLabel()
        self.lbl_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(self.lbl_logo)
        header_layout.addStretch()
        layout.addLayout(header_layout)

        self.init_fixed_logo()

        self.updates = UpdateBar(self.restart_updated)
        layout.addWidget(self.updates)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        self.tab_typesetter = QWidget()
        ts_layout = QVBoxLayout(self.tab_typesetter)
        ts_layout.setContentsMargins(0, 4, 0, 0)

        # Панель: файлы, отмена и вид текста — стиль букв (как панель «Символ» в Фотошопе),
        # потом Жирность и Изгиб всего блока. В правке текста стиль ложится на выделенные буквы.
        bar = QHBoxLayout()
        self.btn_img = self._button("1. Стрип", None, "Открыть один стрип или папку со стрипами (Пачку)")
        img_menu = QMenu(self.btn_img)
        img_menu.addAction("Файл…", self.open_image_dialog)
        img_menu.addAction("Папка…", self.open_folder_dialog)
        self.btn_img.setMenu(img_menu)
        self.btn_txt = self._button("2. Перевод", self.open_txt_dialog, "Загрузить перевод (.txt)")
        self.btn_undo = self._button("↩ Отменить", self.undo_action, "Отменить последнее действие (Ctrl+Z)")
        self.btn_undo.setEnabled(False)
        for w in (self.btn_img, self.btn_txt, self.btn_undo):
            bar.addWidget(w)
        bar.addSpacing(16)

        # Ширину колонки и кегль всех букв меняют и маркеры на рамке блока (синий и зелёный квадратики)
        self.style_spins = {}
        self.spin_size = self._style_spin("size", 5, 300, 0.5, "", " пт", "Кегль", decimals=1)
        self.spin_height = self._style_spin("height", 50, 300, 5, "↕ ", " %", "Высота букв")
        self.spin_stretch = self._style_spin("stretch", 50, 400, 10, "↔ ", " %", "Ширина букв (растяжение)")
        self.spin_tracking = self._style_spin("tracking", -500, 1000, 10, "VA ", "",
                                              "Межбуквенный интервал, тысячные доли кегля (как трекинг в Фотошопе)")
        self.spin_bold = self._spin(-1, 10, 1, "", self.set_bold, "Жирность всего блока: 0 — обычный, дальше толще")
        self.spin_bold.setSpecialValueText("—")
        self.btn_italic = self._button("Курсив", self.set_italic, "Курсив", checkable=True)
        self.btn_arch = self._button("Изгиб", self.open_arch_dialog, "Изогнуть выделенный текст дугой вверх или вниз")
        self.combo_font = QComboBox()
        self.combo_font.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_font.setMinimumContentsLength(18)
        self.combo_font.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_font.setMaxVisibleItems(25)
        self.combo_font.view().setMinimumWidth(320)  # имена шрифтов в списке — своим шрифтом, они шире
        self.combo_font.setToolTip("Шрифт. Свои шрифты — меню «Шрифты»")
        self.combo_font.activated.connect(self._font_chosen)
        for w in (self.combo_font, self.spin_size, self.spin_height, self.spin_stretch, self.spin_tracking,
                  self.btn_italic):
            bar.addWidget(w)
        bar.addSpacing(12)
        bar.addWidget(QLabel("Жирность"))
        bar.addWidget(self.spin_bold)
        bar.addWidget(self.btn_arch)
        bar.addStretch()
        ts_layout.addLayout(bar)
        style_tip = ("\nВ правке текста — выделенным буквам, иначе всем буквам выделенных блоков. "
                     "«—» — у букв разные значения.")
        for w in (self.combo_font, self.btn_italic, *self.style_spins.values()):
            w.setToolTip(w.toolTip() + style_tip)

        self.btn_orig = self._button("Показать оригинал", self.toggle_original, "Сверить с английским оригиналом",
                                     checkable=True)
        self.btn_guide = self._button("Руководство", self.show_guide)

        # Второй ряд: инструмент (Курсор, Текст или Карандаш), цвет и толщина Карандаша, строка состояния
        tools = QHBoxLayout()
        self.btn_cursor = self._button("Курсор", None, "Выделять и двигать текст (Esc)", checkable=True)
        self.btn_cursor.setIcon(cursor_icon())
        self.btn_text = self._button(
            "T Текст", None,
            "Добавить текст: протяни рамку — бокс такой ширины, просто кликни — бокс стандартной ширины.\n"
            "Клик по тексту — править его, клик мимо — закончить. Вернуться — «Курсор» или Esc.", checkable=True)
        self.btn_pencil = self._button(
            "✎ Карандаш", None,
            "Закрашивать стрип левой кнопкой мыши. Вернуться к выделению текста — «Курсор» или Esc.\n"
            "Правая кнопка мыши всегда стирает белым — и без Карандаша.", checkable=True)
        self.tool_buttons = QButtonGroup(self)
        self.tool_buttons.addButton(self.btn_cursor)
        self.tool_buttons.addButton(self.btn_text)
        self.tool_buttons.addButton(self.btn_pencil)
        self.btn_cursor.setChecked(True)
        self.btn_text.toggled.connect(self.toggle_text_tool)
        self.btn_pencil.toggled.connect(self.toggle_pencil)
        self.btn_white = self._button("Белый", lambda *_: self.set_pencil_color(WHITE), "Карандаш белым", checkable=True)
        self.btn_black = self._button("Чёрный", lambda *_: self.set_pencil_color(BLACK), "Карандаш чёрным", checkable=True)
        self.btn_restore = self._button(
            "Вернуть", lambda *_: self.set_pencil_color(RESTORE),
            "Вернуть оригинал там, где проведёшь: если очистка задела рисунок или закрасил лишнее.\n"
            "Стёртое подсвечено розовым. Вернул лишнее — сотри правой кнопкой мыши.", checkable=True)
        self.pencil_colors = QButtonGroup(self)
        self.pencil_colors.addButton(self.btn_white)
        self.pencil_colors.addButton(self.btn_black)
        self.pencil_colors.addButton(self.btn_restore)
        self.btn_white.setChecked(True)
        self.spin_brush = self._spin(2, 200, 2, " px", self.set_brush_size, "Толщина Карандаша и ластика")
        for w in (self.btn_cursor, self.btn_text, self.btn_pencil, self.btn_white, self.btn_black,
                  self.btn_restore, QLabel("Толщина"), self.spin_brush):
            tools.addWidget(w)
        tools.addSpacing(16)
        self.lbl_status = QLabel("Добро Пожаловать!")
        self.lbl_status.setStyleSheet("font-weight: bold; font-size: 12px;")
        # длинное сообщение обрезается, а не раздвигает окно
        self.lbl_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tools.addWidget(self.lbl_status, stretch=1)
        tools.addWidget(self.btn_orig)
        tools.addWidget(self.btn_guide)
        ts_layout.addLayout(tools)

        self.scene = QGraphicsScene(self)
        self.scene.selectionChanged.connect(self.sync_style_controls)
        self.view = StripCanvasView(self.scene, self)

        # Пачка: список стрипов слева от холста (виден, только когда открыта папка)
        self.batch_panel = QWidget()
        panel = QVBoxLayout(self.batch_panel)
        panel.setContentsMargins(0, 0, 0, 0)
        nav = QHBoxLayout()
        self.btn_prev = self._button("◀", lambda: self.step_strip(-1), "Предыдущий стрип (Ctrl+PgUp)")
        self.btn_next = self._button("▶", lambda: self.step_strip(1), "Следующий стрип (Ctrl+PgDown)")
        self.lbl_batch = QLabel()
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.lbl_batch, stretch=1)
        nav.addWidget(self.btn_next)
        panel.addLayout(nav)
        self.list_strips = QListWidget()
        self.list_strips.setToolTip("● — есть несохранённые правки, ✓ — сохранён")
        self.list_strips.currentRowChanged.connect(self.show_strip)
        panel.addWidget(self.list_strips)
        self.batch_panel.setMinimumWidth(190)
        self.batch_panel.hide()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.batch_panel)
        splitter.addWidget(self.view)
        splitter.setStretchFactor(1, 1)
        splitter.setChildrenCollapsible(False)
        ts_layout.addWidget(splitter, stretch=1)
        self.spin_brush.setValue(DEFAULT_BRUSH)

        self.tab_multitool = MultiToolQtTab(self)
        self.tabs.addTab(self.tab_typesetter, "1. RUS PEANUTS — Auto-Typesetter")
        self.tabs.addTab(self.tab_multitool, "2. Multi tool for Pinats by Alimtair")

        self.shortcut_undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        self.shortcut_undo.activated.connect(self.undo_action)
        QShortcut(QKeySequence("Ctrl+PgDown"), self).activated.connect(lambda: self.step_strip(1))
        QShortcut(QKeySequence("Ctrl+PgUp"), self).activated.connect(lambda: self.step_strip(-1))
        self.init_menus()
        self.refresh_font_list()

    def _button(self, text, slot, tip=None, checkable=False) -> QPushButton:
        btn = QPushButton(text)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCheckable(checkable)
        if tip:
            btn.setToolTip(tip)
        if slot:
            btn.clicked.connect(slot)
        return btn

    def _style_spin(self, prop, low, high, step, prefix, suffix, tip, decimals=0):
        """Счётчик свойства букв. Значение ниже `low` показывается как «—»: у букв разные значения."""
        spin = QDoubleSpinBox() if decimals else QSpinBox()
        if decimals:
            spin.setDecimals(decimals)
        spin.setRange(low - step, high)
        spin.setSpecialValueText("—")
        spin.setSingleStep(step)
        spin.setPrefix(prefix)
        spin.setSuffix(suffix)
        spin.setToolTip(tip)
        spin.setKeyboardTracking(False)  # число применяется по Enter, а не на каждую цифру
        spin.valueChanged.connect(lambda value: value > spin.minimum() and self.apply_style(**{prop: value}))
        self.style_spins[prop] = spin
        return spin

    def _spin(self, low, high, step, suffix, slot, tip) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setSingleStep(step)
        spin.setSuffix(suffix)
        spin.setToolTip(tip)
        spin.setKeyboardTracking(False)  # число применяется по Enter, а не на каждую цифру
        spin.valueChanged.connect(slot)
        return spin

    def init_menus(self):
        """Меню: файлы и экспорт, масштаб холста, справка."""
        menu = self.menuBar().addMenu("Файл")
        menu.addAction("Открыть стрип…", self.open_image_dialog)
        menu.addAction("Открыть папку стрипов (Пачку)…", self.open_folder_dialog)
        menu.addAction("Загрузить файл перевода (.txt)…", self.open_txt_dialog)
        menu.addSeparator()
        self.act_open_project = add_action(menu, "Открыть проект…", self.open_project_dialog, "Ctrl+O")
        self.act_save_project = add_action(menu, "Сохранить проект…", self.save_project, "Ctrl+S")
        menu.addSeparator()
        self.act_save_png = add_action(menu, "Сохранить PNG…", self.save_result, "Ctrl+Shift+S")
        self.act_export_psd = menu.addAction("Экспорт в PSD (через Фотошоп)…", self.export_psd)
        self.act_export_psd.setStatusTip("PSD с настоящими текстовыми слоями — его соберёт Фотошоп")
        menu.addSeparator()
        self.act_save_all = menu.addAction("Сохранить всю Пачку (PNG и проекты)…", self.save_all)
        self.act_save_all.setEnabled(False)

        view = self.menuBar().addMenu("Вид")
        add_action(view, "Вписать стрип в окно", self.view.fit, "Ctrl+0")
        add_action(view, "Крупнее", lambda: self.view.zoom(1.25), "Ctrl+=")
        add_action(view, "Мельче", lambda: self.view.zoom(0.8), "Ctrl+-")

        fonts_menu = self.menuBar().addMenu("Шрифты")
        self.act_add_fonts = fonts_menu.addAction("Добавить шрифты…", self.add_fonts_dialog)
        fonts_menu.addAction("Открыть папку шрифтов", self.open_fonts_folder)

        help_menu = self.menuBar().addMenu("Справка")
        help_menu.addAction("Руководство: вёрстка", self.show_guide)
        help_menu.addAction("Руководство: Multi tool", lambda: dialogs.show_multitool_guide(self))
        help_menu.addAction("Проверить обновления", self.updates.check)
        help_menu.addAction("О нас", self.show_about)

    def init_fixed_logo(self):
        pix_logo = embedded.pixmap(embedded.EMBEDDED_LOGO_B64)
        if not pix_logo.isNull():
            self.lbl_logo.setPixmap(pix_logo)
        pix_icon = embedded.pixmap(embedded.EMBEDDED_APP_ICON_B64)
        if not pix_icon.isNull():
            self.setWindowIcon(QIcon(pix_icon))

    # ------------------------------------------------ Документ <-> холст

    def rebuild_scene(self, selected=()):
        """Перерисовать холст целиком по Документу."""
        doc = self.document
        self.new_box = None
        self.items = []         # до clear(): он шлёт selectionChanged, а старых элементов уже нет
        self.scene.clear()
        self.pixmap_item = self.erased_item = None
        self.cleaned_pixmap = None
        if doc.image is not None:
            self.cleaned_pixmap = cv2_to_qpixmap(doc.image)
            self.pixmap_item = self.scene.addPixmap(self.cleaned_pixmap)
            self.scene.setSceneRect(QRectF(self.cleaned_pixmap.rect()))
            self.sync_erased()
        for i, block in enumerate(doc.blocks):
            item = BlockItem(block, self)
            self.scene.addItem(item)
            item.setSelected(i in selected)
            self.items.append(item)
        self.update_undo_button()
        self.sync_style_controls()
        if self.view.fit_mode:
            self.view.fit()

    def selected_items(self) -> list[BlockItem]:
        return [it for it in self.scene.selectedItems() if isinstance(it, BlockItem)]

    def checkpoint(self):
        selected = [i for i, it in enumerate(self.items) if it.isSelected()]
        self.document.checkpoint(selected)
        self.update_undo_button()
        self.refresh_strip_list()

    def drop_checkpoint(self):
        self.document.drop_checkpoint()
        self.update_undo_button()
        self.refresh_strip_list()

    def update_undo_button(self):
        self.btn_undo.setEnabled(self.document.can_undo)

    def undo_action(self):
        selected = self.document.undo()
        if selected is None:
            return
        self.rebuild_scene(selected)
        self.refresh_strip_list()
        self.lbl_status.setText("Действие отменено!")

    # ---------------------------------------------------- загрузка файлов

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        def ext(path):
            return os.path.splitext(path)[1].lower()

        def opens_new_work(path):
            return os.path.isdir(path) or ext(path) in IMAGE_EXTENSIONS or ext(path) == project.EXTENSION

        # Сначала стрип, папка или проект: если пользователь передумает закрывать несохранённое,
        # Перевод из того же перетаскивания не должен лечь на старый стрип
        paths = sorted((url.toLocalFile() for url in event.mimeData().urls()), key=lambda p: not opens_new_work(p))
        for path in paths:
            if os.path.isdir(path):
                opened = self.open_folder(path)
            elif ext(path) in IMAGE_EXTENSIONS:
                opened = self.load_image(path)
            elif ext(path) == project.EXTENSION:
                opened = self.load_project(path)
            elif ext(path) == ".txt":
                opened = self.load_txt(path)
            elif ext(path) in FONT_EXTENSIONS:
                opened = self.add_fonts([path])
            else:
                opened = None
            if opened is False:
                return

    def open_image_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "Выбрать стрип", "", "Изображения (*.png *.jpg *.jpeg)")
        if f:
            self.load_image(f)

    def open_txt_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "Выбрать файл перевода", "", "Текст (*.txt)")
        if f:
            self.load_txt(f)

    def open_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Папка со стрипами")
        if folder:
            self.open_folder(folder)

    def _pick_lines(self, tf, date):
        """Перевод для одного стрипа из Файла перевода: по дате, а без даты — спросить.
        Заметку для строки состояния кладёт в `self.pick_note`."""
        self.pick_note = ""
        if tf is None:
            return None
        if tf.undated is not None or (date is None and len(tf.dates) == 1):
            return tf.only()
        if date is None:
            date, ok = QInputDialog.getItem(self, "Какой Перевод взять",
                                            "В имени стрипа нет даты. Выберите дату из файла перевода:",
                                            tf.dates, 0, False)
            if not ok or not date:
                return None
        lines = tf.for_date(date)
        if lines is None and len(tf.dates) == 1:
            # один стрип и один Перевод — путать нечего, но дата не сходится: возможно, опечатка
            self.pick_note = f"В файле перевода дата {tf.dates[0]}, а у стрипа {date} — взят единственный Перевод. "
            return tf.only()
        if lines is None:
            self.pick_note = f"В файле перевода нет Перевода на {date}. "
        return lines

    def load_image(self, path):
        """False — пользователь не стал закрывать несохранённое."""
        if not self._leave_current():
            return False
        img = analysis.load_image(path)
        if img is None:
            QMessageBox.critical(self, "Ошибка", "Не удалось открыть изображение.")
            return None
        # Перевод перечитывается с диска: если файл поправили, подхватятся изменения
        tf = translation.read(self.current_txt_path) if self.current_txt_path else None
        self.document = Document(self.typography)
        self.document.open_strip(img, self._pick_lines(tf, strip_date(path)))
        self.strip_path = path
        self.strip_name = os.path.splitext(os.path.basename(path))[0]
        self._show_document()

    def load_txt(self, path):
        tf = translation.read(path)
        if tf is None:
            QMessageBox.warning(self, "Перевод", "Не удалось прочитать файл перевода или он пустой.")
            return
        self.current_txt_path = path
        if self.batch is not None:
            self.batch.set_translation(path)
            self.batch_problems = self.batch.problems()
            strip = self.batch.strips[self.batch_index]
            if strip.document is None:              # стрип не правили — собрать заново с новым Переводом
                self.document = self.batch.open(self.batch_index)
            else:
                self.document.set_translation(self.batch.lines_for(strip, tf) or [])
            self._show_document()
            self._report_batch_problems()
            return
        if self.document.image is None and tf.only() is None:
            self.lbl_status.setText(f"Файл перевода загружен: переводов {len(tf.dates)}. Теперь откройте стрип или папку.")
            return
        date = strip_date(self.strip_path) if self.strip_path else None
        lines = self._pick_lines(tf, date)
        if lines is None:
            if self.pick_note:
                self.lbl_status.setText(self.pick_note)
            return
        self.document.set_translation(lines)
        self.rebuild_scene()
        self._show_counts()

    def _show_document(self):
        """Показать текущий Документ с нуля: новый стрип, стрип Пачки, открытый проект."""
        if self.btn_orig.isChecked():
            self.btn_orig.setChecked(False)
            self.btn_orig.setText("Показать оригинал")
        self.orig_qpixmap = None
        self.view.fit_mode = True
        self.rebuild_scene()
        self._show_counts()
        self.refresh_strip_list()

    def _show_counts(self):
        doc = self.document
        prefix = self.pick_note if self.batch is None else ""
        if self.batch is not None:
            strip = self.batch.strips[self.batch_index]
            prefix = f"{strip.name}: "
            if strip.date is None:
                prefix += "в имени нет даты, перевода нет. "
            elif self.batch_problems and strip.name in self.batch_problems.no_translation:
                prefix += f"нет Перевода на {strip.date}. "
        if doc.lines is None:
            self.lbl_status.setText(
                prefix + f"Стрип очищен! Найдено баблов: {len(doc.bubbles)}, звуков: {len(doc.sounds)}."
            )
            return
        text = prefix + (f"Найдено баблов: {len(doc.bubbles)}, звуков: {len(doc.sounds)}"
                         f" | Расставлено фраз: {len(doc.lines)}.")
        undashed = translation.replies_without_dash(doc.lines)
        if undashed:
            names = ", ".join(f"«{ln.text[:20]}»" for ln in undashed[:2]) + (" …" if len(undashed) > 2 else "")
            text += f" Без тире до «Звуки:» — поставлены как реплики: {names}"
        self.lbl_status.setText(text)

    # ------------------------------------------------------- правка блоков

    def _edit_selected(self, change):
        items = self.selected_items()
        if items:
            self.checkpoint()
            for item in items:
                change(item.block)
                item.refresh()

    def _set_on_selected(self, attr, value, setter):
        """Задать значение выделенным блокам (без записи в историю, если менять нечего)."""
        if self._syncing:
            return
        items = self.selected_items()
        if items and any(getattr(it.block, attr) != value for it in items):
            self._edit_selected(lambda b: setter(b, value))

    def _style_targets(self):
        """Чьи буквы меняет панель: [(элемент, начало, конец)]. В правке текста — выделенные
        буквы (без выделения — весь текст), иначе все буквы выделенных блоков."""
        editing = self.editing_item()
        if editing is not None:
            cursor = editing.textCursor()
            if cursor.hasSelection():
                return [(editing, cursor.selectionStart(), cursor.selectionEnd())]
            return [(editing, 0, None)]
        return [(it, 0, None) for it in self.selected_items()]

    @staticmethod
    def _styles_of(targets) -> list:
        styles = []
        for item, start, end in targets:
            letters = item.block.char_styles()
            styles += letters[start:end] if letters else [item.block.base_style]
        return styles

    def apply_style(self, **changes):
        """Свойства букв (font, size, height, stretch, tracking, italic) — тем, кого меняет панель.
        Если менять нечего, в историю ничего не пишется."""
        if self._syncing:
            return
        targets = self._style_targets()
        changes = clamp_style(**changes)
        styles = self._styles_of(targets)
        if not styles or all(getattr(s, k) == v for s in styles for k, v in changes.items()):
            return
        self.checkpoint()
        for item, start, end in targets:
            item.block.set_style(start, end, **changes)
            item.refresh()
        self.sync_style_controls()

    def set_stretch(self, value):
        self.apply_style(stretch=value)

    def set_bold(self, value):
        if value >= 0:
            self._set_on_selected("bold", value, TextBlock.set_bold)

    def set_italic(self, checked):
        self.apply_style(italic=bool(checked))

    def sync_style_controls(self):
        """Панель показывает стиль тех букв, которые она сейчас меняет; «—» — значения разные."""
        targets = self._style_targets()
        styles = self._styles_of(targets)

        def common(values):
            return values[0] if values and all(v == values[0] for v in values) else None

        self._syncing = True
        try:
            for w in (self.combo_font, self.spin_bold, self.btn_italic, self.btn_arch, *self.style_spins.values()):
                w.setEnabled(bool(targets))
            for prop, spin in self.style_spins.items():
                value = common([getattr(s, prop) for s in styles])
                spin.setValue(spin.minimum() if value is None else value)
            bold = common([item.block.bold for item, _, _ in targets])
            self.spin_bold.setValue(self.spin_bold.minimum() if bold is None else bold)
            self.btn_italic.setChecked(bool(common([s.italic for s in styles])))
            font = common([s.font for s in styles])
            if font is None:
                self.combo_font.setPlaceholderText("разные шрифты" if styles else "Шрифт")
                self.combo_font.setCurrentIndex(-1)
            else:
                self.combo_font.setPlaceholderText(f"нет шрифта: {font}")
                self.combo_font.setCurrentIndex(self.combo_font.findData(font))
        finally:
            self._syncing = False

    # ---------------------------------------------------------------- Шрифты

    def refresh_font_list(self):
        """Список шрифтов: недавние сверху, дальше весь Набор по алфавиту."""
        library = self.typography.fonts
        recent = [f for f in (library.get(ps) for ps in self.recent_fonts) if f]
        self._syncing = True
        try:
            self.combo_font.clear()
            for face in recent:
                self._add_font_item(face)
            if recent:
                self.combo_font.insertSeparator(self.combo_font.count())
            for face in library.faces:
                self._add_font_item(face)
        finally:
            self._syncing = False
        self.sync_style_controls()

    def _add_font_item(self, face):
        combo = self.combo_font
        combo.addItem(face.name, face.postscript)
        i = combo.count() - 1
        combo.setItemData(i, QFont(face.family, 11), Qt.ItemDataRole.FontRole)  # имя — своим шрифтом
        combo.setItemData(i, face.postscript, Qt.ItemDataRole.ToolTipRole)

    def _font_chosen(self, index):
        postscript = self.combo_font.itemData(index)
        if postscript:
            self.set_font(postscript)

    def set_font(self, postscript):
        if self._syncing or not self._style_targets():
            return
        self.apply_style(font=postscript)
        if postscript in self.recent_fonts:
            self.recent_fonts.remove(postscript)
        self.recent_fonts.insert(0, postscript)
        del self.recent_fonts[RECENT_FONTS:]
        self.refresh_font_list()

    def add_fonts_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Добавить шрифты", "", "Шрифты (*.ttf *.otf)")
        if files:
            self.add_fonts(files)

    def add_fonts(self, paths) -> list:
        """Копирует шрифты в папку Набора — они останутся и после перезапуска."""
        added, failed = [], []
        for path in paths:
            try:
                face = self.typography.fonts.install(path)
            except OSError as e:
                face, reason = None, str(e)
            else:
                reason = "не похоже на шрифт"
            if face:
                added.append(face)
            else:
                failed.append(f"{os.path.basename(path)}: {reason}")
        self.refresh_font_list()
        self.lbl_status.setText(f"Добавлено шрифтов: {len(added)}")
        if failed:
            QMessageBox.warning(self, "Шрифты", "Не удалось добавить:\n" + "\n".join(failed))
        return added

    def open_fonts_folder(self):
        folder = self.typography.fonts.folder
        if folder:
            os.makedirs(folder, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def open_arch_dialog(self):
        items = self.selected_items()
        if not items:
            QMessageBox.information(self, "Изгиб текста", "Сначала кликни на нужный текст на стрипе, чтобы выделить его.")
            return
        self.checkpoint()
        dialogs.arch_dialog(self, items)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.editing_item() is not None:
            self.finish_editing()                   # Esc в правке текста — закончить её
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and (self.btn_pencil.isChecked() or self.btn_text.isChecked()):
            self.btn_cursor.setChecked(True)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Delete:
            items = self.selected_items()
            if items:
                self.checkpoint()
                self.document.remove([it.block for it in items])
                for it in items:
                    self.scene.removeItem(it)
                    self.items.remove(it)
            event.accept()
            return
        super().keyPressEvent(event)

    def nudge(self, dx, dy, repeat=False) -> bool:
        """Сдвинуть выделенные блоки стрелками на (dx, dy) пикселей стрипа. Зажатая стрелка —
        один шаг отмены. False — двигать нечего (идёт правка текста, нет выделения или
        показан оригинал): тогда стрелки работают как обычно."""
        items = self.selected_items()
        if not items or self.editing_item() is not None or not self.can_paint:
            return False
        if not repeat:
            self.checkpoint()
        for item in items:
            item.moveBy(dx, dy)                     # позицию в TextBlock запишет itemChange
        return True

    # ------------------------------------------------------ инструмент «Текст»

    def toggle_text_tool(self, on):
        self.view.set_text_tool(on)
        if on:
            self.lbl_status.setText("Текст: протяни рамку или кликни, где нужен бокс. Клик по тексту — править. "
                                    "Вернуться — «Курсор» или Esc.")

    @property
    def text_tool(self) -> bool:
        return self.btn_text.isChecked()

    def editing_item(self):
        """Блок, текст которого сейчас правят, или None."""
        return next((it for it in self.items if it.is_editing()), None)

    def finish_editing(self) -> None:
        item = self.editing_item()
        if item is not None:
            item.finish_editing()

    def edit_block(self, item, scene_pos=None) -> None:
        """Открыть правку текста блока (клик инструментом «Текст»)."""
        self.scene.clearSelection()
        item.setSelected(True)
        self.checkpoint()
        item.start_editing(scene_pos)

    def add_text_box(self, x, y, width=None):
        """Новый бокс инструментом «Текст»: с рамкой `width` его левый верхний угол в (x, y),
        без неё — бокс стандартной ширины вокруг точки. Кегль — как у Реплик стрипа."""
        if not self.can_paint:
            return None
        doc = self.document
        sizes = [b.size for b in doc.blocks if b.is_reply]
        block = TextBlock(text="", is_reply=True, font=self.typography.fonts.default, x=x, y=y,
                          width=max(TextBlock.MIN_WIDTH, width or TEXT_BOX_WIDTH),
                          size=statistics.median(sizes) if sizes else REPLY_START_SIZE)
        if width is None:
            rect = self.typography.bounds(block)
            block.x, block.y = x - rect.width() / 2, y - rect.height() / 2
        self.checkpoint()
        doc.add(block)
        item = BlockItem(block, self)
        self.scene.addItem(item)
        self.items.append(item)
        self.scene.clearSelection()
        item.setSelected(True)
        self.new_box = (item, doc.version)
        item.start_editing()
        return item

    def editing_finished(self, item) -> None:
        """Правку закончили. Пустой блок убирается: из Qt-обработчика самого блока — чуть позже."""
        if not item.block.text.replace(SOFT_HYPHEN, "").strip():
            QTimer.singleShot(0, lambda: self._remove_empty(item))
        elif self.new_box and self.new_box[0] is item:
            self.new_box = None
        self.sync_style_controls()

    def _remove_empty(self, item) -> None:
        if item not in self.items or item.is_editing() or item.block.text.replace(SOFT_HYPHEN, "").strip():
            return
        self.document.remove([item.block])
        self.scene.removeItem(item)
        self.items.remove(item)
        if self.new_box and self.new_box[0] is item:
            if self.document.version == self.new_box[1]:
                self.drop_checkpoint()              # пустой новый бокс — будто его и не было
            self.new_box = None
        self.update_undo_button()
        self.refresh_strip_list()

    # -------------------------------------------------------------- Карандаш

    def toggle_pencil(self, on):
        self.view.set_pencil(on)
        self.sync_erased()
        if on and self.view.pencil_color == RESTORE:
            self.lbl_status.setText("Вернуть: води по розовому. Правая кнопка стирает.")
        elif on:
            self.lbl_status.setText("Карандаш: рисуй левой кнопкой мыши. Вернуться к тексту — «Курсор» или Esc.")

    def set_pencil_color(self, color):
        self.view.set_brush(color=color)
        self.btn_pencil.setChecked(True)  # выбрал цвет — значит, хочешь рисовать
        self.toggle_pencil(True)          # Карандаш мог быть уже включён — подсказка и подсветка по цвету

    def sync_erased(self):
        """Подсветка стёртого: есть, только пока включено «Вернуть» и на холсте не Оригинал.
        Лежит прямо на стрипе, под Текстовыми блоками; в Результат не попадает."""
        if self.erased_item is not None:
            self.scene.removeItem(self.erased_item)
            self.erased_item = None
        if self.pixmap_item is not None and self.can_paint and self.view.pencil and self.view.pencil_color == RESTORE:
            overlay = erased_overlay(self.document.original, self.document.image)
            self.erased_item = QGraphicsPixmapItem(overlay, self.pixmap_item)

    def set_brush_size(self, size):
        self.view.set_brush(size=size)

    @property
    def can_paint(self) -> bool:
        return self.cleaned_pixmap is not None and not self.btn_orig.isChecked()

    def paint(self, x0, y0, x1, y1, radius, color):
        if self.pixmap_item is None or not self.document.paint(x0, y0, x1, y1, radius, color):
            return
        # На экране обновляется только закрашенный кусок — на больших Страницах это заметно быстрее
        area = self.document.stroke_area(x0, y0, x1, y1, radius)
        top, left = area[0].start, area[1].start
        image = self.document.image[area]
        if not image.size:
            return
        painter = QPainter(self.cleaned_pixmap)
        painter.drawPixmap(left, top, cv2_to_qpixmap(image))
        painter.end()
        self.pixmap_item.setPixmap(self.cleaned_pixmap)
        if self.erased_item is not None:
            overlay = self.erased_item.pixmap()
            painter = QPainter(overlay)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawPixmap(left, top, erased_overlay(self.document.original[area], image))
            painter.end()
            self.erased_item.setPixmap(overlay)

    # ------------------------------------------------------------- прочее

    def toggle_original(self, checked):
        if self.document.original is None or not self.cleaned_pixmap:
            self.btn_orig.setChecked(False)
            return
        if checked:
            if self.orig_qpixmap is None:
                self.orig_qpixmap = cv2_to_qpixmap(self.document.original)
            self.pixmap_item.setPixmap(self.orig_qpixmap)
            for it in self.items:
                it.setVisible(False)
            self.btn_orig.setText("Вернуть результат")
        else:
            self.pixmap_item.setPixmap(self.cleaned_pixmap)
            for it in self.items:
                it.setVisible(True)
            self.btn_orig.setText("Показать оригинал")
        self.sync_erased()

    def show_guide(self):
        dialogs.show_guide(self)

    def show_about(self):
        dialogs.show_about(self)

    def save_result(self):
        if self.document.image is None:
            return
        self.scene.clearSelection()
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить", result_path(self.strip_name + ".png"), "PNG (*.png)")
        if out:
            export_png(self.document, self.typography, out)
            self._mark_saved()
            QMessageBox.information(self, "Готово", "Стрип сохранен!")

    # ------------------------------------------------------------- проект

    def open_project_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "Открыть проект", "", f"Проект RUS PEANUTS (*{project.EXTENSION})")
        if f:
            self.load_project(f)

    def load_project(self, path):
        """False — пользователь не стал закрывать несохранённое."""
        if not self._leave_current():
            return False
        try:
            doc = project.load(path, self.typography)
        except (project.ProjectError, OSError) as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось открыть проект:\n{e}")
            return
        self.document = doc
        self.current_txt_path = None  # Перевод уже внутри проекта
        self.strip_path = None
        self.strip_name = os.path.splitext(os.path.basename(path))[0]
        self._show_document()
        self.lbl_status.setText(f"Проект открыт: {os.path.basename(path)} | Текстовых блоков: {len(doc.blocks)}.")

    def save_project(self):
        if self.document.analysis is None:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Сохранить проект", result_path(self.strip_name + project.EXTENSION),
                                             f"Проект RUS PEANUTS (*{project.EXTENSION})")
        if not out:
            return
        try:
            project.save(self.document, out)
        except (project.ProjectError, OSError) as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось сохранить проект:\n{e}")
            return
        self._mark_saved()
        self.lbl_status.setText(f"Проект сохранён: {os.path.basename(out)}")

    def _current_strip(self):
        """Стрип Пачки, который сейчас на экране (None — Пачки нет)."""
        return self.batch.strips[self.batch_index] if self.batch is not None and self.batch_index >= 0 else None

    def _mark_saved(self, doc=None, version=None, strip=None):
        """Отметить сохранение. Без аргументов — текущий стрип сейчас; PSD собирается долго,
        поэтому он передаёт Документ, его состояние на начало экспорта и стрип Пачки."""
        if doc is None:
            doc, strip = self.document, self._current_strip()
        doc.mark_saved(version)
        if strip is not None:
            strip.saved = True
        self.refresh_strip_list()

    # ---------------------------------------------------------------- Пачка

    def open_folder(self, folder):
        """False — пользователь не стал закрывать несохранённое."""
        if not self._leave_current():
            return False
        batch = Batch(folder, self.typography, self.current_txt_path)
        if not batch.strips:
            QMessageBox.warning(self, "Пачка", "В папке нет стрипов (PNG, JPG).")
            return
        self.batch = batch
        self.batch_problems = batch.problems()
        self.batch_index = -1
        self.list_strips.blockSignals(True)
        self.list_strips.clear()
        self.list_strips.addItems([s.name for s in batch.strips])
        self.list_strips.blockSignals(False)
        self.batch_panel.show()
        self.act_save_all.setEnabled(True)
        self.list_strips.setCurrentRow(0)
        self._report_batch_problems()

    def show_strip(self, index):
        """Перейти к стрипу Пачки (правки прежнего остаются в памяти)."""
        if self.batch is None or index < 0 or index == self.batch_index:
            return
        if self.batch_index >= 0:
            self.batch.leave(self.batch_index)
        try:
            doc = self.batch.open(index)
        except OSError as e:
            QMessageBox.critical(self, "Ошибка", str(e))
            return
        strip = self.batch.strips[index]
        self.batch_index = index
        self.document = doc
        self.strip_path = str(strip.path)
        self.strip_name = strip.name
        self._show_document()

    def step_strip(self, delta):
        if self.batch is not None:
            row = max(0, min(len(self.batch.strips) - 1, self.batch_index + delta))
            self.list_strips.setCurrentRow(row)

    def refresh_strip_list(self):
        """Подписи в списке Пачки: ● — есть несохранённые правки, ✓ — сохранён, ? — нет перевода."""
        if self.batch is None:
            return
        missing = set(self.batch_problems.no_translation + self.batch_problems.no_date) if self.batch_problems else set()
        for k, strip in enumerate(self.batch.strips):
            mark = " ●" if strip.unsaved else (" ✓" if strip.saved else "")
            if strip.name in missing:
                mark += "  ? нет перевода"
            item = self.list_strips.item(k)
            if item is not None and item.text() != strip.name + mark:
                item.setText(strip.name + mark)
        self.lbl_batch.setText(f"{self.batch_index + 1} из {len(self.batch.strips)}")

    def _report_batch_problems(self):
        problems = self.batch_problems
        if not problems:
            return
        parts = []
        if not self.current_txt_path:
            parts.append("Файл перевода ещё не загружен — кнопка «2. Перевод».")
        else:
            if problems.no_translation:
                parts.append("Нет Перевода для: " + ", ".join(problems.no_translation))
            if problems.no_strip:
                parts.append("Переводы без стрипа: " + ", ".join(problems.no_strip))
            if problems.duplicates:
                parts.append("Дата встречается дважды (взят первый Перевод): " + ", ".join(problems.duplicates))
        if problems.no_date:
            parts.append("В имени нет даты (сначала Датировка в Multi tool): " + ", ".join(problems.no_date))
        QMessageBox.information(self, "Пачка", "\n\n".join(parts))

    def save_all(self):
        if self.batch is None:
            return
        out = QFileDialog.getExistingDirectory(self, "Куда сохранить Пачку", result_path())
        if not out:
            return
        self.scene.clearSelection()

        def log(message):
            self.lbl_status.setText(message)
            QApplication.processEvents()

        errors = self.batch.save_all(out, log)
        self.refresh_strip_list()
        saved = len(self.batch.strips) - len(errors)
        text = f"Сохранено стрипов: {saved} из {len(self.batch.strips)} (PNG и проекты) в {out}"
        self.lbl_status.setText(text)
        if errors:
            QMessageBox.warning(self, "Пачка", text + "\n\nНе получилось:\n" + "\n".join(errors))
        else:
            QMessageBox.information(self, "Пачка", text)

    def _leave_current(self) -> bool:
        """Закрыть текущий стрип или Пачку, спросив про несохранённое. False — пользователь передумал."""
        if not self._confirm_unsaved():
            return False
        if self.batch is not None:
            self.batch = None
            self.batch_index = -1
            self.batch_problems = None
            self.batch_panel.hide()
            self.act_save_all.setEnabled(False)
        return True

    def _confirm_unsaved(self) -> bool:
        """Спросить, можно ли бросить несохранённые правки. True — можно (или бросать нечего)."""
        if self.batch is not None:
            unsaved = self.batch.unsaved()
            if not unsaved:
                return True
            names = ", ".join(s.name for s in unsaved[:5]) + (" …" if len(unsaved) > 5 else "")
            title = "Несохранённые стрипы"
            text = f"В Пачке есть несохранённые правки ({len(unsaved)}): {names}."
        elif self.document.dirty:
            title = "Несохранённый стрип"
            text = f"В стрипе {self.strip_name} есть несохранённые правки."
        else:
            return True
        answer = QMessageBox.question(self, title, text + "\nЗакрыть без сохранения?")
        return answer == QMessageBox.StandardButton.Yes

    def restart_updated(self, new_exe) -> None:
        """Поставить скачанную версию: старая закрывается, новая запускается."""
        if self.psd_process is not None:
            QMessageBox.information(self, "Обновление", "Фотошоп ещё собирает PSD. Дождись его и нажми снова.")
            return
        if not self._confirm_unsaved():
            return
        try:
            update.install_and_start(new_exe, Path(sys.executable))
        except update.UpdateError as e:
            QMessageBox.critical(self, "Обновление", f"Обновиться не вышло: {e}.")
            return
        self._leaving = True        # про несохранённое уже спросили
        self.close()

    def closeEvent(self, event):
        if self._leaving or self._confirm_unsaved():
            event.accept()
        else:
            event.ignore()

    # ---------------------------------------------------------- экспорт PSD

    def export_psd(self):
        if self.document.image is None or self.psd_process is not None:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Экспорт в PSD", result_path(self.strip_name + ".psd"),
                                             "Photoshop (*.psd)")
        if not out:
            return
        self.scene.clearSelection()
        try:
            job = psd.prepare(self.document, self.typography, out)
        except (ValueError, OSError) as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось подготовить PSD:\n{e}")
            return
        cmd = psd.photoshop_command(job)
        # пока Фотошоп работает, стрип можно править дальше и даже сменить: сохранённым
        # считается то состояние, которое ушло в PSD
        saved = (self.document, self.document.version, self._current_strip())
        proc = QProcess(self)
        proc.finished.connect(lambda *_: self._psd_finished(job, saved))
        proc.errorOccurred.connect(lambda *_: self._psd_finished(job, saved))
        self.psd_process = proc
        self.act_export_psd.setEnabled(False)
        self.lbl_status.setText("Фотошоп собирает PSD… (первый запуск Фотошопа может занять минуту)")
        proc.start(cmd[0], cmd[1:])

    def _psd_finished(self, job, saved=None):
        """`saved` — (Документ, его состояние на начало экспорта, стрип Пачки)."""
        if self.psd_process is None:
            return
        self.psd_process.deleteLater()
        self.psd_process = None
        self.act_export_psd.setEnabled(True)
        ok, message = psd.result(job)
        if ok:
            if saved is not None:
                self._mark_saved(*saved)
            self.lbl_status.setText(f"PSD сохранён: {job.psd_path.name}")
            text = f"PSD сохранён:\n{job.psd_path}"
            if message:
                text += f"\n\nПредупреждения Фотошопа:\n{message}"
            QMessageBox.information(self, "Готово", text)
        else:
            self.lbl_status.setText("PSD не собран")
            QMessageBox.warning(
                self, "PSD не собран",
                f"{message}\n\nМожно собрать вручную: в Фотошопе Файл → Сценарии → Обзор… "
                f"и выбрать файл\n{job.script}",
            )
