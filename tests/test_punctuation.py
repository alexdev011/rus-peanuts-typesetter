"""Знаки, которых нет в Шрифте реплик: прямые кавычки и многоточие."""
import pytest

from rus_peanuts.typesetting.punctuation import fix_punctuation


@pytest.mark.parametrize("text, expected", [
    ('"Привет!"', "“Привет!”"),
    ('Он сказал: "да" и ушёл', "Он сказал: “да” и ушёл"),
    ('("в скобках")', "(“в скобках”)"),
    ('—"Да!"', "—“Да!”"),
    ('Строка\n"вторая"', "Строка\n“вторая”"),
    ("Ну…", "Ну..."),
    ("«ёлочки», 'апостроф' и “лапки”", "«ёлочки», 'апостроф' и “лапки”"),   # эти знаки в шрифте есть
], ids=["start", "middle", "brackets", "dash", "new-line", "ellipsis", "untouched"])
def test_fix_punctuation(text, expected):
    assert fix_punctuation(text) == expected
