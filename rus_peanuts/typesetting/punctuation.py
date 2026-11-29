"""Знаки, которых нет в Шрифте реплик: прямая кавычка и многоточие одним знаком.

В Peanuts by me нет прямой кавычки `"` и знака `…`. Программа и Фотошоп молча
берут их из другого шрифта (в PSD команды так появлялся MyriadPro). Поэтому прямые
кавычки становятся “лапками”, которые в шрифте есть, а `…` — тремя точками.
"""
OPEN_QUOTE, CLOSE_QUOTE = "“", "”"
ELLIPSIS = "…"

# после чего прямая кавычка открывает цитату, а не закрывает
_OPENS_AFTER = set(" \t\n\r ([{«“—–-/")


def punctuation_replacements(text: str) -> list:
    """Чем заменить каждый знак текста (обычно им самим): прямые кавычки -> “лапки"
    (открывающая в начале и после пробела, скобки или тире, иначе закрывающая), `…` -> три точки."""
    out = []
    for ch in text:
        if ch == '"':
            out.append(OPEN_QUOTE if not out or out[-1][-1] in _OPENS_AFTER else CLOSE_QUOTE)
        elif ch == ELLIPSIS:
            out.append("...")
        else:
            out.append(ch)
    return out


def fix_punctuation(text: str) -> str:
    """Текст с “лапками” вместо прямых кавычек и тремя точками вместо `…`."""
    return "".join(punctuation_replacements(text))
