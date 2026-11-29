"""Изогнутый текст: одна дуга на весь блок, у каждой буквы свой стиль, строки — как в раскладке Qt."""
from rus_peanuts.typesetting.document import TextBlock
from rus_peanuts.typesetting.graphics import BlockGraphic

FONT = "PeanutsRusbyme-Regular"


def sound(text="БАБАХ", arch=30, size=30):
    return TextBlock(text=text, is_reply=False, font=FONT, x=0, y=0, width=100, size=size, arch=arch)


def letters(typography, block):
    return BlockGraphic(block, typography).arched_letters()


def rows_of(drawn):
    """Буквы по строкам: новая строка начинается, когда буква снова левее предыдущей."""
    rows = [[]]
    for letter in drawn:
        if rows[-1] and letter.x < rows[-1][-1].x:
            rows.append([])
        rows[-1].append(letter)
    return rows


def test_plus_arch_lifts_the_middle_and_minus_lowers_it(typography):
    up = letters(typography, sound(arch=30))
    assert [x.char for x in up] == list("БАБАХ")
    assert up[2].y < up[0].y and up[2].y < up[4].y
    assert up[0].angle < 0 < up[4].angle                    # буквы повёрнуты по касательной
    down = letters(typography, sound(arch=-30))
    assert down[2].y > down[0].y and down[0].angle > 0 > down[4].angle


def test_each_letter_is_drawn_with_its_own_style(typography):
    b = sound()
    b.set_style(3, 5, size=50, font="MPMangaFontBold-Bold", height=120)
    drawn = letters(typography, b)
    assert [x.style for x in drawn] == b.char_styles()
    assert drawn[4].x - drawn[3].x > drawn[1].x - drawn[0].x   # крупные буквы и стоят шире


def test_arched_reply_keeps_the_lines_of_straight_text_on_one_arc(typography):
    """Раньше изогнутая Реплика рисовалась одной строкой поверх колонки; теперь строки — как без
    Изгиба, а дуга общая: короткая строка изгибается не так круто, как длинная."""
    b = TextBlock(text="", is_reply=True, font=FONT, x=0, y=0, width=300, size=20, arch=25)
    b.set_text("ЭТО ДЛИННАЯ ИЗОГНУТАЯ РЕПЛИКА В НЕСКОЛЬКО СТРОК ПО ОДНОЙ ДУГЕ И ВСЁ")
    item = BlockGraphic(b, typography)
    rows = rows_of(item.arched_letters())
    assert len(rows) == item.document().begin().layout().lineCount() > 1
    drawn = "".join(x.char for row in rows for x in row)
    assert drawn.replace("-", "") == b.text.replace(" ", "").replace("­", "")
    steepest = [max(abs(x.angle) for x in row) for row in rows]
    widest = max(range(len(rows)), key=lambda k: rows[k][-1].x - rows[k][0].x)
    shortest = min(range(len(rows)), key=lambda k: rows[k][-1].x - rows[k][0].x)
    assert steepest[shortest] < steepest[widest] * 0.8
