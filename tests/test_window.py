"""Окно вёрстки: загрузка файлов, кнопки панели, Шрифты, Карандаш, отмена, сохранение PNG."""
from pathlib import Path

import pytest
from qtpy.QtCore import Qt
from qtpy.QtTest import QTest

from conftest import block_state, fixture_path, qt6_metrics

DATA = Path(__file__).parent / "data"


# ----------------------------------------------------------------- эталоны

@qt6_metrics
@pytest.mark.parametrize("strip, translation", [
    ("pe1963-04-08", DATA / "pe1963-04-08.txt"),
    ("pe1963-04-13", None),  # перевод вытащен из PSD команды
], ids=["pe1963-04-08", "pe1963-04-13"])
def test_typeset_matches_golden(typesetter, golden, tmp_path, monkeypatch, strip, translation):
    """Тот же результат, что давал монолит: тексты, места, кегли, очистка и итоговый PNG."""
    translation = translation or fixture_path("translations", f"{strip}.txt")
    ts = typesetter.load_image(fixture_path("strips", f"{strip}.png")).load_txt(translation)
    g = golden()
    rendered = ts.render(tmp_path / "out.png", monkeypatch)
    g.check({
        "status": ts.win.lbl_status.text(),
        "blocks": ts.snapshot(),
        "cleaned": g.image("cleaned", ts.doc.image),
        "rendered": g.image("rendered", rendered),
    })


# ---------------------------------------------------------------- загрузка

def test_status_after_image_only(typesetter):
    ts = typesetter.load_image(fixture_path("strips", "pe1963-04-08.png"))
    assert ts.items == []
    assert ts.win.lbl_status.text() == "Стрип очищен! Найдено баблов: 4, звуков: 0."



def test_save_dialogs_open_in_the_multitool_result_folder(typesetter, tmp_path, monkeypatch):
    """PNG, Проект и PSD предлагаются в ту же папку result, куда пишет Multi tool."""
    from rus_peanuts.ui import main_window

    monkeypatch.chdir(tmp_path)
    asked = []
    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName",
                        staticmethod(lambda parent, title, path, *a: asked.append(path) or ("", "")))
    ts = typesetter.load_image(fixture_path("strips", "pe1963-04-08.png"))
    ts.win.save_result()
    ts.win.save_project()
    ts.win.export_psd()
    result = tmp_path / "result"
    assert [Path(p) for p in asked] == [result / "pe1963-04-08.png", result / "pe1963-04-08.rpeanuts",
                                        result / "pe1963-04-08.psd"]
    assert result.is_dir()

def test_translation_loaded_before_image_is_applied_when_image_arrives(typography, typesetter):
    from conftest import Typesetter

    ts = typesetter.load_txt(DATA / "pe1963-04-08.txt").load_image(fixture_path("strips", "pe1963-04-08.png"))
    reference = Typesetter(typography)
    reference.load_image(fixture_path("strips", "pe1963-04-08.png")).load_txt(DATA / "pe1963-04-08.txt")
    assert ts.snapshot() == reference.snapshot()
    assert ts.win.lbl_status.text() == reference.win.lbl_status.text()
    reference.win.close()


def test_unreadable_image_shows_error(typesetter, tmp_path, monkeypatch):
    from rus_peanuts.ui import main_window

    errors = []
    monkeypatch.setattr(main_window.QMessageBox, "critical", staticmethod(lambda *a, **k: errors.append(a)))
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    typesetter.load_image(bad)
    assert len(errors) == 1


# ------------------------------------------------------------ правка блоков

@pytest.fixture
def loaded(typesetter):
    return typesetter.load_image(fixture_path("strips", "pe1963-04-08.png")).load_txt(DATA / "pe1963-04-08.txt")


def test_toolbar_edits_only_selected_blocks(loaded):
    ts = loaded
    first, second = ts.items[0], ts.items[1]
    before_second = block_state(second.block)
    ts.select(first)
    ts.win.btn_italic.click()
    ts.win.spin_stretch.setValue(130)
    ts.win.spin_bold.setValue(3)
    b = first.block
    assert (b.italic, b.stretch, b.bold) == (True, 130, 3)
    assert block_state(second.block) == before_second
    assert ts.doc.history_size == 1 + 3  # загрузка перевода + три правки


def test_one_value_for_several_selected_blocks(loaded):
    ts = loaded
    ts.select(ts.items[0], ts.items[1])
    ts.win.spin_bold.setValue(4)
    assert [it.block.bold for it in ts.items] == [4, 4, 0, 0]


def test_controls_show_selected_block_and_are_off_without_selection(loaded):
    ts = loaded
    ts.items[1].block.set_bold(5)
    ts.items[1].block.set_stretch(150)
    ts.items[1].block.set_italic(True)
    ts.select(ts.items[1])
    win = ts.win
    assert (win.spin_bold.value(), win.spin_stretch.value(), win.btn_italic.isChecked()) == (5, 150, True)
    assert ts.doc.history_size == 1  # показ значений не считается правкой
    win.scene.clearSelection()
    assert not any(w.isEnabled() for w in (win.spin_bold, win.spin_stretch, win.btn_italic,
                                           win.combo_font, win.btn_arch))


def test_buttons_do_nothing_without_selection(loaded):
    ts = loaded
    before, history = ts.snapshot(), ts.doc.history_size
    ts.win.scene.clearSelection()
    ts.win.set_font("MPMangaFontBold")
    ts.win.set_bold(7)
    assert ts.snapshot() == before
    assert ts.doc.history_size == history


def test_new_style_is_shown_on_canvas(loaded):
    ts = loaded
    item = ts.items[0]
    ts.select(item)
    before = item.text_rect().height()
    ts.win.spin_stretch.setValue(200)
    assert item.text_rect().height() > before  # колонка той же ширины, строк стало больше


def test_toolbar_fits_full_hd_screen(typesetter):
    assert typesetter.win.minimumSizeHint().width() <= 1400


def test_strip_is_fitted_to_window_and_zoom_works(loaded):
    win = loaded.win
    win.resize(1320, 860)
    win.show()
    view = win.view
    view.fit()
    fitted = view.zoom_level
    assert fitted < 1.0  # стрип 2229 px шире окна — уменьшен
    vp = view.viewport().rect()
    shown = view.mapToScene(vp).boundingRect()
    assert shown.width() >= win.scene.sceneRect().width() - 1  # виден целиком по ширине
    view.zoom(2)
    assert not view.fit_mode and abs(view.zoom_level - 2 * fitted) < 1e-6
    view.fit()
    assert view.fit_mode and abs(view.zoom_level - fitted) < 1e-6
    win.hide()


# ---------------------------------------------------------------- Шрифты

def choose_font(win, postscript):
    """Как выбор в выпадающем списке шрифтов мышью."""
    index = win.combo_font.findData(postscript)
    assert index >= 0, postscript
    win.combo_font.setCurrentIndex(index)
    win.combo_font.activated.emit(index)


def test_font_list_shows_the_whole_font_set(loaded):
    combo = loaded.win.combo_font
    names = {combo.itemData(i): combo.itemText(i) for i in range(combo.count())}
    assert names["PeanutsRusbyme-Regular"] == "Peanuts by me"     # название — как у файла шрифта
    assert names["MPMangaFontBold"] == "Mp Manga Bold Shadow"
    assert "MPMangaFontBold-Bold" in names


def test_choosing_a_font_changes_selected_blocks_and_can_be_undone(loaded):
    ts = loaded
    first, second, third = ts.items[0], ts.items[1], ts.items[2]
    ts.select(first, second)
    history = ts.doc.history_size
    choose_font(ts.win, "MPMangaFontBold")
    assert [it.block.font for it in ts.items] == ["MPMangaFontBold"] * 2 + ["PeanutsRusbyme-Regular"] * 2
    assert ts.doc.history_size == history + 1
    family = ts.win.typography.fonts.get("MPMangaFontBold").family
    assert first.font().family() == family                       # видно на холсте
    ts.select(third)
    assert ts.win.combo_font.currentData() == "PeanutsRusbyme-Regular"
    ts.win.btn_undo.click()
    assert [it.block.font for it in ts.items] == ["PeanutsRusbyme-Regular"] * 4


def test_recent_font_goes_to_the_top_of_the_list(loaded):
    ts = loaded
    ts.select(ts.items[0])
    choose_font(ts.win, "MPMangaFontBold-Bold")
    assert ts.win.combo_font.itemData(0) == "MPMangaFontBold-Bold"
    assert ts.win.combo_font.currentData() == "MPMangaFontBold-Bold"


def test_block_with_missing_font_is_shown_and_kept(loaded):
    ts = loaded
    ts.items[0].block.set_font("TroubleSide")
    ts.select(ts.items[0])
    combo = ts.win.combo_font
    assert combo.currentIndex() == -1 and combo.placeholderText() == "нет шрифта: TroubleSide"
    assert ts.items[0].block.font == "TroubleSide"


def test_added_font_is_copied_and_listed(typography, tmp_path):
    from conftest import ROOT, Typesetter
    from rus_peanuts.typesetting.fonts import load_fonts
    from rus_peanuts.typesetting.layout import Typography

    empty = tmp_path / "fonts"
    ts = Typesetter(Typography(load_fonts(search_dirs=[], folder=str(empty))))
    assert ts.win.combo_font.count() == 0
    not_a_font = tmp_path / "readme.ttf"
    not_a_font.write_bytes(b"hello")
    added = ts.win.add_fonts([str(ROOT / "fonts" / "Mp Manga Bold Shadow.ttf"), str(not_a_font)])
    assert [f.postscript for f in added] == ["MPMangaFontBold"]
    assert sorted(p.name for p in empty.iterdir()) == ["Mp Manga Bold Shadow.ttf"]
    assert ts.win.combo_font.itemData(0) == "MPMangaFontBold"
    assert ts.win.lbl_status.text() == "Добавлено шрифтов: 1"
    ts.win.close()


def test_delete_key_removes_selected_blocks(loaded):
    ts = loaded
    victim = ts.items[0]
    ts.select(victim)
    QTest.keyClick(ts.win, Qt.Key.Key_Delete)
    assert victim not in ts.items
    assert victim.block not in ts.doc.blocks
    assert len(ts.doc.blocks) == 3


def test_moving_a_block_updates_document(loaded):
    item = loaded.items[0]
    item.setPos(item.pos().x() + 30, item.pos().y() + 5)
    assert (item.block.x, item.block.y) == (item.pos().x(), item.pos().y())


def press(widget, key, shift=False, repeat=False):
    """Нажатие клавиши; repeat — автоповтор, когда клавишу держат."""
    from qtpy.QtCore import QEvent
    from qtpy.QtGui import QKeyEvent
    from qtpy.QtWidgets import QApplication

    mods = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, key, mods, "", repeat))


def test_arrow_keys_nudge_selected_blocks(loaded):
    ts, win = loaded, loaded.win
    first, second = ts.items[0], ts.items[1]
    ts.select(first, second)
    start = [(it.block.x, it.block.y) for it in (first, second)]
    history = ts.doc.history_size
    press(win.view, Qt.Key.Key_Right)
    press(win.view, Qt.Key.Key_Down, shift=True)                # Shift — на 10 пикселей
    assert [(it.block.x, it.block.y) for it in (first, second)] == [(x + 1, y + 10) for x, y in start]
    assert ts.doc.history_size == history + 2                   # каждое нажатие — шаг отмены
    win.btn_undo.click()
    win.btn_undo.click()
    assert [(b.x, b.y) for b in ts.doc.blocks[:2]] == start


def test_held_arrow_is_one_undo_step(loaded):
    ts, win = loaded, loaded.win
    item = ts.items[0]
    ts.select(item)
    x, history = item.block.x, ts.doc.history_size
    press(win.view, Qt.Key.Key_Left)
    for _ in range(4):
        press(win.view, Qt.Key.Key_Left, repeat=True)
    assert item.block.x == x - 5 and ts.doc.history_size == history + 1


def test_arrows_do_not_move_blocks_without_selection_or_while_editing(loaded):
    ts, win = loaded, loaded.win
    before, history = ts.snapshot(), ts.doc.history_size
    win.scene.clearSelection()
    press(win.view, Qt.Key.Key_Right)                           # без выделения — прокрутка, как раньше
    item = ts.items[2]
    ts.select(item)
    item.start_editing()
    press(win.view, Qt.Key.Key_Right)                           # в правке — курсор по буквам
    assert item.textCursor().position() == 1
    item.finish_editing()
    assert ts.snapshot() == before



# --------------------------------------------------- стиль отдельных букв

def select_letters(item, start, end):
    """Правка текста блока и выделенные мышью буквы text[start:end]."""
    from qtpy.QtGui import QTextCursor

    item.start_editing()
    cursor = item.textCursor()
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    item.setTextCursor(cursor)
    item.editor.sync_style_controls()


def point_size_at(item, pos):
    from qtpy.QtGui import QTextCursor

    cursor = QTextCursor(item.document())
    cursor.setPosition(pos + 1)
    return cursor.charFormat().fontPointSize()


def test_panel_changes_only_the_selected_letters_while_editing(loaded):
    ts, win = loaded, loaded.win
    item = ts.items[2]                                  # «ОГО!»
    base, history = item.block.size, ts.doc.history_size
    select_letters(item, 0, 2)
    win.spin_size.setValue(30)
    assert [s.size for s in item.block.char_styles()] == [30, 30, base, base]
    assert point_size_at(item, 1) == 30 and point_size_at(item, 3) == base     # видно на холсте
    assert item.is_editing() and item.textCursor().selectedText() == "ОГ"      # правка и выделение на месте
    assert ts.doc.history_size == history + 1
    win.btn_undo.click()
    assert ts.items[2].block.uniform and ts.items[2].block.size == base


def test_panel_changes_every_letter_of_selected_blocks(loaded):
    ts, win = loaded, loaded.win
    item = ts.items[2]
    item.block.set_style(0, 2, size=30, font="MPMangaFontBold")
    item.refresh()
    ts.select(item)
    win.spin_height.setValue(120)
    win.spin_tracking.setValue(-30)
    styles = item.block.char_styles()
    assert {(s.height, s.tracking) for s in styles} == {(120, -30)}
    assert [s.size for s in styles][:2] == [30, 30]                             # кегли — свои


def test_mixed_values_are_shown_as_a_dash(loaded):
    ts, win = loaded, loaded.win
    item = ts.items[2]
    item.block.set_style(0, 2, size=30, font="MPMangaFontBold")
    item.refresh()
    ts.select(item)
    assert win.spin_size.value() == win.spin_size.minimum() and win.spin_size.specialValueText() == "—"
    assert win.combo_font.currentIndex() == -1 and win.combo_font.placeholderText() == "разные шрифты"
    assert win.spin_height.value() == 100                                       # высота у всех одна
    select_letters(item, 0, 2)
    assert win.spin_size.value() == 30 and win.combo_font.currentData() == "MPMangaFontBold"


def test_letter_styles_are_read_back_from_the_canvas(loaded):
    """Стиль каждой буквы лежит в тексте на холсте и читается оттуда без потерь (так работает правка)."""
    item = loaded.items[0]
    item.block.set_style(3, 9, font="MPMangaFontBold", size=19.5, height=115, stretch=90, tracking=-20,
                         italic=True)
    item.refresh()
    assert loaded.win.typography.read_styles(item, item.block) == item.block.char_styles()


def test_scale_handle_grows_all_letters_in_proportion(shown):
    ts, win = shown, shown.win
    item = ts.items[0]
    item.block.set_style(0, 3, size=item.block.size * 1.5)
    item.refresh()
    ts.select(item)
    before = [s.size for s in item.block.char_styles()]
    h = item.mapToScene(item.scale_handle_rect().center())
    win.view.centerOn(h)
    drag(win.view, Qt.MouseButton.LeftButton, [(h.x(), h.y()), (h.x() + 25, h.y() + 25)])
    after = [s.size for s in item.block.char_styles()]
    k = after[-1] / before[-1]
    assert k > 1.1 and after == pytest.approx([size * k for size in before], abs=0.02)


# ----------------------------------------------------------------- отмена

def test_undo_button_undoes_and_restores_selection(loaded):
    ts = loaded
    before = ts.snapshot()
    ts.select(ts.items[2])
    ts.win.spin_bold.setValue(2)
    assert ts.win.shortcut_undo.key().toString() == "Ctrl+Z"
    ts.win.btn_undo.click()
    assert ts.snapshot() == before
    assert [it.isSelected() for it in ts.items] == [False, False, True, False]
    assert ts.win.lbl_status.text() == "Действие отменено!"


# --------------------------------------------------------------- Карандаш

def drag(view, button, scene_points):
    """Штрих мышью по холсту через точки стрипа."""
    from qtpy.QtCore import QEvent, QPointF
    from qtpy.QtGui import QMouseEvent
    from qtpy.QtWidgets import QApplication

    def send(kind, pt, buttons):
        pos = QPointF(view.mapFromScene(QPointF(*pt)))
        ev = QMouseEvent(kind, pos, QPointF(view.viewport().mapToGlobal(pos.toPoint())), button, buttons,
                         Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(view.viewport(), ev)

    send(QEvent.Type.MouseButtonPress, scene_points[0], button)
    for pt in scene_points[1:]:
        send(QEvent.Type.MouseMove, pt, button)
    send(QEvent.Type.MouseButtonRelease, scene_points[-1], Qt.MouseButton.NoButton)


@pytest.fixture
def shown(loaded):
    loaded.win.resize(1320, 860)
    loaded.win.show()
    loaded.win.view.zoom(1 / loaded.win.view.zoom_level)  # 100 %: точка стрипа = точка экрана
    yield loaded
    loaded.win.hide()


def test_pencil_paints_black_stroke_and_one_undo_step(shown):
    ts, win = shown, shown.win
    win.btn_black.click()                       # выбор цвета включает Карандаш
    assert win.btn_pencil.isChecked() and win.view.pencil
    win.spin_brush.setValue(10)
    before, history = ts.doc.image.copy(), ts.doc.history_size
    win.view.centerOn(300, 440)
    drag(win.view, Qt.MouseButton.LeftButton, [(250, 440), (300, 440), (350, 440)])
    assert (ts.doc.image[436:445, 250:351] == 0).all()
    assert ts.doc.history_size == history + 1
    win.btn_undo.click()
    assert (ts.doc.image == before).all()


def test_pencil_does_not_move_blocks(shown):
    ts, win = shown, shown.win
    item = ts.items[0]
    win.btn_pencil.click()
    start = item.pos()
    center = item.sceneBoundingRect().center()
    win.view.centerOn(center)
    drag(win.view, Qt.MouseButton.LeftButton, [(center.x(), center.y()), (center.x() + 60, center.y() + 20)])
    assert item.pos() == start and not item.isSelected()


def test_right_button_erases_white_without_pencil(shown):
    ts, win = shown, shown.win
    assert not win.btn_pencil.isChecked()
    win.view.centerOn(300, 440)
    drag(win.view, Qt.MouseButton.RightButton, [(300, 440), (320, 440)])
    assert (ts.doc.image[440, 300:321] == 255).all()


def test_cursor_button_and_escape_turn_pencil_off(loaded):
    win = loaded.win
    assert win.btn_cursor.isChecked() and not win.btn_cursor.icon().isNull()
    win.btn_pencil.click()
    assert win.view.pencil and not win.btn_cursor.isChecked()
    win.btn_cursor.click()
    assert not win.btn_pencil.isChecked() and not win.view.pencil and win.view.isInteractive()
    win.btn_pencil.click()
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert win.btn_cursor.isChecked() and not win.view.pencil


def test_pencil_survives_loading_a_translation(shown, tmp_path):
    ts, win = shown, shown.win
    win.btn_black.click()
    win.spin_brush.setValue(10)
    win.view.centerOn(300, 440)
    drag(win.view, Qt.MouseButton.LeftButton, [(250, 440), (350, 440)])
    txt = tmp_path / "t.txt"
    txt.write_text("- Новая реплика\n", encoding="utf-8")
    ts.load_txt(txt)
    assert (ts.doc.image[436:445, 250:351] == 0).all()


def test_restore_shows_what_was_erased_and_brings_it_back(shown, tmp_path, monkeypatch):
    ts, win = shown, shown.win
    erased = (ts.doc.image != ts.doc.original).any(axis=2)
    y, x = (int(v[len(v) // 2]) for v in erased.nonzero())

    def highlight():
        return win.erased_item.pixmap().toImage().pixelColor(x, y).alpha()

    win.btn_black.click()
    assert win.erased_item is None
    win.btn_restore.click()                     # Карандаш уже включён — меняется только цвет
    assert win.view.pencil and highlight() > 0
    win.spin_brush.setValue(10)
    win.view.centerOn(x, y)
    drag(win.view, Qt.MouseButton.LeftButton, [(x, y), (x + 20, y)])
    assert (ts.doc.image[y, x] == ts.doc.original[y, x]).all()
    assert highlight() == 0                     # вернул — подсветка пропала
    win.btn_undo.click()
    assert highlight() > 0                      # отмена возвращает и её

    win.btn_orig.click()
    assert win.erased_item is None
    win.btn_orig.click()
    assert win.erased_item is not None
    with_highlight = ts.render(tmp_path / "a.png", monkeypatch)
    win.btn_cursor.click()
    assert win.erased_item is None
    assert (ts.render(tmp_path / "b.png", monkeypatch) == with_highlight).all()


def test_no_painting_while_original_is_shown(loaded):
    win = loaded.win
    win.btn_orig.click()
    assert not win.can_paint
    win.btn_orig.click()
    assert win.can_paint


# ------------------------------------------------------ инструмент «Текст»
# На pe1963-04-08 под баблами (x 1000–1700, y 250–450) Текстовых блоков нет.

def click(view, scene_point):
    drag(view, Qt.MouseButton.LeftButton, [scene_point])


@pytest.fixture
def active(shown):
    """Окно активно, как у человека за компьютером: клавиши доходят до текста, который правят."""
    shown.win.activateWindow()
    QTest.qWaitForWindowActive(shown.win, 1000)
    return shown


def test_text_tool_drag_makes_a_box_of_that_width(active):
    ts, win = active, active.win
    win.btn_text.click()
    assert win.view.text_tool and not win.btn_cursor.isChecked()
    count, history = len(ts.doc.blocks), ts.doc.history_size
    win.view.centerOn(1125, 330)
    drag(win.view, Qt.MouseButton.LeftButton, [(1000, 300), (1100, 330), (1250, 360)])
    box = ts.doc.blocks[-1]
    assert len(ts.doc.blocks) == count + 1 and box.is_reply and box.text == ""
    assert box.width == pytest.approx(250, abs=2) and (box.x, box.y) == pytest.approx((1000, 300), abs=2)
    replies = sorted(b.size for b in ts.doc.blocks[:-1] if b.is_reply)
    assert box.size == (replies[1] + replies[2]) / 2                         # кегль — как у Реплик стрипа
    assert box.font == win.typography.fonts.default
    assert win.editing_item().block is box
    QTest.keyClicks(win.view, "Hello")
    win.finish_editing()
    QTest.qWait(10)
    assert box.text == "Hello" and win.editing_item() is None and box in ts.doc.blocks
    assert ts.doc.history_size == history + 1                             # один шаг отмены
    win.btn_undo.click()
    assert len(ts.doc.blocks) == count


def test_text_tool_click_makes_a_standard_box_around_the_point(active):
    ts, win = active, active.win
    win.btn_text.click()
    win.view.centerOn(1600, 350)
    click(win.view, (1600, 350))
    item = win.editing_item()
    centre = item.mapToScene(item.text_rect().center())
    assert item.block.width == 160 and (centre.x(), centre.y()) == pytest.approx((1600, 350), abs=3)


def test_empty_box_disappears_and_leaves_no_undo_step(active):
    ts, win = active, active.win
    count, history = len(ts.doc.blocks), ts.doc.history_size
    win.btn_text.click()
    win.view.centerOn(1300, 350)
    click(win.view, (1600, 350))
    assert len(ts.doc.blocks) == count + 1
    click(win.view, (1100, 330))                # клик мимо заканчивает правку, а новый бокс не создаёт
    QTest.qWait(10)
    assert len(ts.doc.blocks) == count and len(ts.items) == count
    assert ts.doc.history_size == history


def test_text_tool_click_on_a_block_edits_it(active):
    ts, win = active, active.win
    item = ts.items[2]
    start = item.pos()
    win.btn_text.click()
    centre = item.sceneBoundingRect().center()
    win.view.centerOn(centre)
    click(win.view, (centre.x(), centre.y()))
    assert win.editing_item() is item and item.pos() == start and len(ts.doc.blocks) == 4


def test_escape_finishes_editing_then_returns_to_cursor(active):
    win = active.win
    win.btn_text.click()
    win.view.centerOn(1600, 350)
    click(win.view, (1600, 350))
    QTest.keyClicks(win.view, "A")
    QTest.keyClick(win.view, Qt.Key.Key_Escape)
    assert win.editing_item() is None and win.btn_text.isChecked()
    QTest.keyClick(win.view, Qt.Key.Key_Escape)
    assert win.btn_cursor.isChecked() and not win.view.text_tool


def test_focus_leaving_the_canvas_does_not_end_editing(active):
    """Фокус ушёл с холста — на панель (кегль выделенным буквам) или в другое окно (скопировать
    текст): правка не закрылась, пустой бокс ждёт. Клик по холсту мимо текста её заканчивает."""
    win = active.win
    win.btn_text.click()
    win.view.centerOn(1600, 350)
    click(win.view, (1600, 350))
    item = win.editing_item()
    win.spin_size.setFocus()
    QTest.qWait(10)
    assert item.is_editing() and item in win.items
    win.view.setFocus()
    click(win.view, (1100, 330))
    QTest.qWait(10)
    assert not item.is_editing() and item not in win.items



def test_typed_letters_reach_the_block_at_once(active):
    """Пока правка открыта, блок уже знает набранное: сохранить можно, не выходя из правки."""
    win = active.win
    win.btn_text.click()
    win.view.centerOn(1600, 350)
    click(win.view, (1600, 350))
    item = win.editing_item()
    QTest.keyClicks(win.view, "Hi")
    assert item.is_editing() and item.block.text == "Hi" and len(item.block.char_styles()) == 2


def test_no_text_box_without_a_strip(typesetter):
    assert typesetter.win.add_text_box(10, 10) is None


def test_new_image_keeps_translation_and_clears_history(loaded, monkeypatch):
    from rus_peanuts.ui import main_window

    ts = loaded
    ts.win.checkpoint()
    monkeypatch.setattr(main_window.QMessageBox, "question",        # «Закрыть без сохранения?» — да
                        staticmethod(lambda *a, **k: main_window.QMessageBox.StandardButton.Yes))
    ts.load_image(fixture_path("strips", "pe1963-04-09.png"))
    assert not ts.doc.can_undo and not ts.win.btn_undo.isEnabled()
    assert len(ts.items) == 4


# ------------------------------------------------- несохранённые правки

@pytest.fixture
def asked(monkeypatch):
    """Вопрос «Закрыть без сохранения?»: `asked.answer` — что ответить, `asked.texts` — что спросили."""
    from types import SimpleNamespace

    from rus_peanuts.ui import main_window

    state = SimpleNamespace(answer=main_window.QMessageBox.StandardButton.No, texts=[])

    def question(parent, title, text, *a, **k):
        state.texts.append(text)
        return state.answer

    monkeypatch.setattr(main_window.QMessageBox, "question", staticmethod(question))
    return state


def test_opening_another_strip_asks_about_unsaved_edits(loaded, asked):
    from rus_peanuts.ui import main_window

    ts = loaded
    doc = ts.doc
    ts.load_image(fixture_path("strips", "pe1963-04-09.png"))
    assert asked.texts == ["В стрипе pe1963-04-08 есть несохранённые правки.\nЗакрыть без сохранения?"]
    assert ts.doc is doc and ts.win.strip_name == "pe1963-04-08"          # передумали — стрип на месте
    asked.answer = main_window.QMessageBox.StandardButton.Yes
    ts.load_image(fixture_path("strips", "pe1963-04-09.png"))
    assert ts.win.strip_name == "pe1963-04-09"


def test_opening_a_project_or_folder_asks_too(loaded, asked, tmp_path):
    ts = loaded
    assert ts.win.load_project(str(tmp_path / "нет.rpeanuts")) is False
    assert ts.win.open_folder(str(tmp_path)) is False
    assert len(asked.texts) == 2 and ts.win.strip_name == "pe1963-04-08"


def test_untouched_or_saved_strip_is_closed_without_asking(typesetter, asked, tmp_path, monkeypatch):
    from rus_peanuts.ui import main_window

    ts = typesetter.load_image(fixture_path("strips", "pe1963-04-08.png"))
    ts.load_image(fixture_path("strips", "pe1963-04-09.png"))              # ничего не правили
    ts.load_txt(DATA / "pe1963-04-08.txt")
    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(tmp_path / "out.png"), "")))
    ts.win.save_result()
    ts.load_image(fixture_path("strips", "pe1963-04-08.png"))              # всё сохранено
    assert asked.texts == [] and ts.win.strip_name == "pe1963-04-08"


def test_closing_the_window_with_an_unsaved_strip_can_be_cancelled(loaded, asked):
    from qtpy.QtGui import QCloseEvent

    event = QCloseEvent()
    loaded.win.closeEvent(event)
    assert not event.isAccepted() and len(asked.texts) == 1


def test_cancelled_drop_leaves_the_strip_and_its_translation_alone(loaded, asked):
    """Перетащили стрип вместе с Переводом и передумали: старый стрип не трогается вовсе."""
    from types import SimpleNamespace

    from qtpy.QtCore import QMimeData, QUrl

    ts = loaded
    before, txt = ts.snapshot(), ts.win.current_txt_path
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(DATA / "pe1963-04-12_overflow.txt")),
                  QUrl.fromLocalFile(str(fixture_path("strips", "pe1963-04-09.png")))])
    ts.win.dropEvent(SimpleNamespace(mimeData=lambda: mime))
    assert len(asked.texts) == 1
    assert ts.snapshot() == before and ts.win.current_txt_path == txt and ts.win.strip_name == "pe1963-04-08"


# --------------------------------------------------------- показ оригинала

def test_show_original_hides_blocks_and_back(loaded):
    ts = loaded
    ts.win.toggle_original(True)
    assert not any(it.isVisible() for it in ts.items)
    assert ts.win.btn_orig.text() == "Вернуть результат"
    ts.win.toggle_original(False)
    assert all(it.isVisible() for it in ts.items)
