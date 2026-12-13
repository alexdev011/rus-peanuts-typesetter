"""Документ вёрстки: расстановка Перевода по местам, правки Текстовых блоков, отмена."""
from pathlib import Path

import numpy as np
import pytest

from conftest import block_state, fixture_path
from rus_peanuts.typesetting import analysis, translation
from rus_peanuts.typesetting.document import BLACK, FALLBACK_Y, RESTORE, WHITE, Document, TextBlock

DATA = Path(__file__).parent / "data"
SHY = "\u00ad"


def strip(name):
    return analysis.load_image(fixture_path("strips", f"{name}.png"))


def lines(text):
    return translation.parse(text)


def center(doc, block):
    r = doc.typography.bounds(block)
    return block.x + r.center().x(), block.y + r.center().y()


def inside(point, box, slack=2):
    x, y = point
    bx, by, bw, bh = box[:4]
    return bx - slack <= x <= bx + bw + slack and by - slack <= y <= by + bh + slack


def fallback(i):
    return (80 + i * 180, FALLBACK_Y, 160, 70)


# ------------------------------------------------------ Текстовые блоки

def test_text_is_uppercased_and_only_replies_get_soft_hyphens(doc):
    doc.set_translation(lines("- приходить\nприходить\n"))
    reply, sound = doc.blocks
    assert reply.text.replace(SHY, "") == "ПРИХОДИТЬ" and SHY in reply.text
    assert sound.text == "ПРИХОДИТЬ"


def test_every_new_block_gets_the_reply_font(doc):
    """Реплики и Звуки ставятся Шрифтом реплик; другой Шрифт выбирают руками."""
    doc.set_translation(lines("- Привет!\nБАЦ!\n"))
    reply, sound = doc.blocks
    assert reply.font == sound.font == "PeanutsRusbyme-Regular"
    assert (reply.bold, reply.arch, sound.bold, sound.arch) == (0, 0, 0, 0)


def block(**kw):
    defaults = dict(text="X", is_reply=True, font="PeanutsRusbyme-Regular", x=0, y=0, width=100, size=12)
    return TextBlock(**{**defaults, **kw})


def test_font_is_set_by_postscript_name():
    b = block()
    b.set_font("MPMangaFontBold")
    assert b.font == "MPMangaFontBold"


def test_limits():
    b = block()
    b.set_stretch(10), b.set_bold(-3)
    assert (b.stretch, b.bold) == (50, 0)
    b.set_stretch(1000), b.set_bold(99)
    assert (b.stretch, b.bold) == (400, 10)
    b.set_arch(1000)
    assert b.arch == 150
    b.set_arch(-1000)
    assert b.arch == -150


def test_editing_reply_text_rehyphenates():
    b = block(is_reply=True)
    b.set_text("ПРИХОДИТЬ")
    assert b.text == "ПРИ" + SHY + "ХО" + SHY + "ДИТЬ"
    s = block(is_reply=False)
    s.set_text("ПРИХОДИТЬ")
    assert s.text == "ПРИХОДИТЬ"


def test_quotes_and_ellipsis_from_translation_and_editing(doc):
    """Прямых кавычек и … нет в Шрифте реплик: «лапки» и три точки — и в Переводе, и при правке."""
    doc.set_translation(lines('- Он сказал: "Привет…"\n'))
    assert doc.blocks[0].text.replace(SHY, "") == "ОН СКАЗАЛ: “ПРИВЕТ...”"
    s = block(is_reply=False)
    s.set_text('"БАЦ"…')
    assert s.text == "“БАЦ”..."



# ------------------------------------------------------ стиль отдельных букв

def fonts_of(b):
    return "".join("M" if s.font == "MPMangaFontBold" else "p" for s in b.char_styles())


def test_letters_can_have_their_own_style():
    b = block(text="Я НИКОГДА")
    b.set_style(2, 9, font="MPMangaFontBold", size=14)
    assert fonts_of(b) == "ppMMMMMMM"
    assert [s.size for s in b.char_styles()] == [12] * 2 + [14] * 7
    assert not b.uniform


def test_change_for_the_whole_block_reaches_every_letter():
    """Как в Фотошопе: выбрал блок целиком и сменил Шрифт — сменился у всех букв, а кегли остались свои."""
    b = block(text="Я НИКОГДА")
    b.set_style(2, 9, font="MPMangaFontBold", size=14)
    b.set_style(font="TroubleSide")
    assert {s.font for s in b.char_styles()} == {"TroubleSide"}
    assert [s.size for s in b.char_styles()] == [12] * 2 + [14] * 7
    b.set_style(size=10)
    assert b.uniform and b.size == 10 and b.font == "TroubleSide"


def test_letters_set_back_to_the_rest_make_the_block_uniform_again():
    b = block(text="АБВГД")
    b.set_style(1, 3, italic=True)
    b.set_style(1, 3, italic=False)
    assert b.uniform and b.spans == []


def test_scale_keeps_the_proportions_of_letters():
    b = block(text="АБВГД", size=10)
    b.set_style(0, 2, size=15)
    start = TextBlock(**{**b.__dict__, "spans": list(b.spans)})
    b.scale(1.2, like=start)
    b.scale(1.2, like=start)                            # от начального состояния — не копится
    assert [s.size for s in b.char_styles()] == [18, 18, 12, 12, 12]


def test_letter_limits():
    b = block(text="А")
    b.set_style(size=1, height=1000, stretch=10, tracking=-5000)
    s = b.char_styles()[0]
    assert (s.size, s.height, s.stretch, s.tracking) == (5.0, 300, 50, -500)


def test_edited_text_keeps_letter_styles_through_hyphens_and_quotes():
    """Новые знаки (перенос, вторая и третья точка из …) получают стиль соседней буквы."""
    b = block(text="", is_reply=True)
    plain = 'ОН "ПРИХОДИЛ"…'
    loud = b.base_style.__class__(**{**b.base_style.__dict__, "font": "MPMangaFontBold"})
    styles = [b.base_style] * 3 + [loud] * 11
    b.set_text(plain, styles)
    assert b.text == "ОН “ПРИ" + SHY + "ХО" + SHY + "ДИЛ”..."
    assert fonts_of(b) == "ppp" + "M" * (len(b.text) - 3)


# ------------------------------------------------- расстановка по местам

def test_replies_fill_bubbles_in_reading_order(doc):
    doc.open_strip(strip("pe1963-04-08"), translation.read(DATA / "pe1963-04-08.txt").only())
    replies = [b for b in doc.blocks if b.is_reply]
    for b, box in zip(replies, doc.bubbles):
        assert inside(center(doc, b), box)


def test_extra_reply_goes_to_fallback_row(doc):
    """В 04-12 найдено 4 Бабла, а Реплик 5: пятая встаёт в запасной ряд вверху слева."""
    doc.open_strip(strip("pe1963-04-12"), translation.read(DATA / "pe1963-04-12_overflow.txt").only())
    assert len(doc.bubbles) == 4
    replies = [b for b in doc.blocks if b.is_reply]
    assert inside(center(doc, replies[4]), fallback(0))


def test_extra_lines_do_not_shift_each_other():
    """Лишняя Реплика не сдвигает Звуки: у каждого типа своя очередь мест."""
    from rus_peanuts.typesetting.analysis import Box, SoundBox
    from rus_peanuts.typesetting.document import assign_places

    bubbles = [Box(0, 0, 10, 10)]
    sounds = [SoundBox(100, 0, 10, 10, 0), SoundBox(200, 0, 10, 10, 0)]
    placed = [box for _, box in assign_places(lines("- А\n- Б\nЗвуки:\n- БАЦ!\n- БУМ!\n- ХРЯСЬ!\n"),
                                              bubbles, sounds)]
    assert placed[0] == bubbles[0]
    assert placed[1] == fallback(0)               # лишняя Реплика
    assert placed[2:4] == sounds                  # Звуки — на свои места
    assert placed[4] == fallback(1)               # лишний Звук


def test_sound_gets_the_detected_arch(doc):
    from rus_peanuts.typesetting.analysis import SoundBox

    block = doc.typography.fit(lines("БАЦ!\n")[0], SoundBox(100, 100, 300, 80, 25))
    assert block.arch == 25 and not block.is_reply


def test_arch_is_read_from_letter_centres():
    from rus_peanuts.typesetting.analysis import _read_arch

    xs = range(0, 300, 30)
    smile = [(x, 50 + int(((x - 135) / 135) ** 2 * 20), 20, 30) for x in xs]   # края ниже середины
    assert _read_arch(smile) > 0
    assert _read_arch([(x, 50, 20, 30) for x in xs]) == 0                    # ровная строка


def test_translation_before_or_after_image_gives_same_blocks(typography):
    a, b = Document(typography), Document(typography)
    a.set_translation(translation.read(DATA / "pe1963-04-08.txt").only())
    a.open_strip(strip("pe1963-04-08"))
    b.open_strip(strip("pe1963-04-08"))
    b.set_translation(translation.read(DATA / "pe1963-04-08.txt").only())
    assert [block_state(x) for x in a.blocks] == [block_state(x) for x in b.blocks]


def test_without_image_lines_go_to_fallback_row(doc):
    doc.set_translation(lines("- Привет!\nБАЦ!\n"))
    assert doc.image is None
    assert inside(center(doc, doc.blocks[0]), fallback(0))
    assert inside(center(doc, doc.blocks[1]), fallback(1))


def test_image_without_translation_is_cleaned_with_no_blocks(doc):
    doc.open_strip(strip("pe1963-04-08"))
    assert doc.blocks == []
    assert (doc.image == doc.analysis.cleaned).all()
    assert doc.image is not doc.analysis.cleaned


# ------------------------------------------------------------------ отмена

@pytest.fixture
def loaded(doc):
    doc.open_strip(strip("pe1963-04-08"), translation.read(DATA / "pe1963-04-08.txt").only())
    return doc


def test_undo_restores_blocks_and_selection(loaded):
    before = [block_state(b) for b in loaded.blocks]
    loaded.checkpoint(selected=[1])
    loaded.blocks[1].size += 2
    loaded.blocks[1].set_italic(True)
    assert loaded.undo() == [1]
    assert [block_state(b) for b in loaded.blocks] == before
    assert loaded.undo() is None


def test_undo_restores_painted_pixels(loaded):
    before = loaded.image.copy()
    loaded.checkpoint()                 # так делает холст перед каждым штрихом Карандаша
    assert loaded.paint(50, 450, 50, 450, 12, WHITE)
    assert (loaded.image != before).any()
    loaded.undo()
    assert (loaded.image == before).all()


def test_pencil_paints_a_solid_line_in_white_or_black(doc):
    doc.open_strip(np.full((100, 200, 3), 128, np.uint8))
    assert doc.paint(20, 50, 180, 50, 5, BLACK)
    assert (doc.image[45:56, 20:181] == 0).all()                 # сплошная линия толщиной 11 px
    assert (doc.image[50, 14] == 0).all() and (doc.image[50, 13] == 128).all()  # круглый конец
    assert (doc.image[40, 100] == 128).all()                     # выше линии не задето
    assert doc.paint(100, 50, 100, 50, 3, WHITE)                  # точка
    assert (doc.image[47:54, 100] == 255).all()
    assert set(np.unique(doc.image)) == {0, 128, 255}            # без сглаживания


def test_restore_brings_back_the_original_under_the_brush_only(loaded):
    erased = (loaded.image != loaded.original).any(axis=2)
    y, x = (int(v[0]) for v in erased.nonzero())
    before = loaded.image.copy()
    loaded.checkpoint()
    assert loaded.paint(x, y, x, y, 4, RESTORE)
    near = np.zeros(erased.shape, bool)
    near[max(0, y - 4):y + 5, max(0, x - 4):x + 5] = True
    assert (loaded.image[y, x] == loaded.original[y, x]).all()
    assert (loaded.image[~near] == before[~near]).all()
    loaded.undo()
    assert (loaded.image == before).all()


def test_restore_and_paint_override_each_other(loaded):
    for color in (BLACK, RESTORE, WHITE):
        loaded.paint(50, 450, 90, 450, 5, color)
        area = np.s_[446:455, 50:91]
        want = loaded.original[area] if color == RESTORE else np.full_like(loaded.image[area], color[0])
        assert (loaded.image[area] == want).all()


def test_restored_place_survives_a_new_translation(loaded):
    h, w = loaded.image.shape[:2]
    loaded.paint(0, h // 2, w, h // 2, h, RESTORE)              # весь стрип
    assert (loaded.image == loaded.original).all()
    loaded.set_translation(loaded.lines)
    assert (loaded.image == loaded.original).all()


def test_pencil_out_of_reach_does_nothing_but_reaches_the_edge(loaded):
    before = loaded.image.copy()
    assert not loaded.paint(-30, 10, -20, 10, 12, BLACK)
    assert not loaded.paint(10_000, 10, 10_000, 10, 12, BLACK)
    assert (loaded.image == before).all()
    assert loaded.paint(-5, 10, -5, 10, 12, BLACK)                # кисть задевает край стрипа
    assert (loaded.image[10, 0:7] == 0).all()


def test_pencil_without_strip_does_nothing(doc):
    assert not doc.paint(5, 5, 6, 6, 3, BLACK)


def test_history_keeps_last_40_states(loaded):
    for _ in range(60):
        loaded.checkpoint()
    assert loaded.history_size == 40


def test_saved_state_and_later_edits(loaded):
    assert not loaded.dirty
    loaded.checkpoint()
    assert loaded.dirty
    exported = loaded.version                       # долгое сохранение (PSD) началось здесь
    loaded.checkpoint()                             # а правка случилась, пока оно шло
    loaded.mark_saved(exported)
    assert loaded.dirty                             # последняя правка не сохранена
    loaded.mark_saved()
    loaded.mark_saved(exported)                     # опоздавшее старое сохранение не отменяет новое
    assert not loaded.dirty


def test_dropped_checkpoint_is_forgotten(loaded):
    loaded.checkpoint()
    loaded.drop_checkpoint()
    assert not loaded.can_undo


def test_loading_translation_onto_image_can_be_undone(doc):
    doc.open_strip(strip("pe1963-04-08"))
    doc.set_translation(lines("- Привет!\n"))
    assert len(doc.blocks) == 1
    doc.undo()
    assert doc.blocks == []


def test_new_translation_keeps_pencil_work(loaded):
    loaded.paint(50, 450, 80, 450, 12, BLACK)
    painted = loaded.image.copy()
    loaded.set_translation(lines("- Другая реплика\n"))
    assert (loaded.image == painted).all()
    loaded.undo()                                   # отмена возвращает и Перевод, и блоки
    assert len(loaded.blocks) == 4 and len(loaded.lines) == 4
    assert (loaded.image == painted).all()


def test_sound_is_erased_only_under_a_translated_sound(doc):
    """Найденный Звук стирается, только когда на него встаёт строка Перевода."""
    doc.open_strip(strip("pe1963-04-14"))
    assert len(doc.sounds) == 1
    x, y, w, h = doc.sounds[0][:4]
    english = doc.original[y:y + h, x:x + w]
    assert (doc.image[y:y + h, x:x + w] == english).all()            # без Перевода — на месте
    doc.set_translation(lines("- Реплика\nЗвуки:\n- БАЦ!\n"))
    assert doc.erased_sounds == (0,)
    assert (doc.image[y:y + h, x:x + w] != english).any()            # под переведённым — стёрт
    doc.set_translation(lines("- Реплика\n"))
    assert doc.erased_sounds == () and (doc.image[y:y + h, x:x + w] == english).all()


def test_fallback_row_wraps_inside_the_strip():
    from rus_peanuts.typesetting.document import assign_places

    boxes = [b for _, b in assign_places(lines("".join(f"- {i}\n" for i in range(15))), [], [], width=2229)]
    assert max(b.x + b.w for b in boxes) <= 2229
    assert boxes[0] == fallback(0) and boxes[-1].y > boxes[0].y


def test_new_strip_starts_history_over_and_keeps_translation(loaded):
    """Новый стрип — новая история: Ctrl+Z не возвращает предыдущий стрип
    (в монолите возвращал: это было побочным эффектом, а не задумкой)."""
    loaded.checkpoint()
    loaded.open_strip(strip("pe1963-04-09"))
    assert not loaded.can_undo
    assert len(loaded.blocks) == 4


def test_remove_blocks(loaded):
    first = loaded.blocks[0]
    loaded.remove([first])
    assert first not in loaded.blocks and len(loaded.blocks) == 3
