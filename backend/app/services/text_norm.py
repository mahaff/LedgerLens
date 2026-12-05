"""Text normalization: Arabic-Indic digits, bidi marks, diacritics and letter folding.

``clean`` and ``fold`` return strings of the SAME length so regex offsets found on the
folded text can slice the clean text (keeps Arabic vendor names intact).
"""

import re

_DIGIT_MAP: dict[int, str] = {}
for _i in range(10):
    _DIGIT_MAP[0x0660 + _i] = str(_i)  # Arabic-Indic
    _DIGIT_MAP[0x06F0 + _i] = str(_i)  # Extended Arabic-Indic (Persian/Urdu)
_DIGIT_MAP.update({0x066B: ".", 0x066C: ",", 0x060C: ",", 0x066A: "%"})
_DIGITS = str.maketrans(_DIGIT_MAP)

# bidi/formatting marks, tatweel, harakat (diacritics) carry no meaning for extraction
_STRIP = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\u061c\u0640\u064b-\u065f\u0670]")

_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي"})


def digits(text: str) -> str:
    return text.translate(_DIGITS)


def clean(text: str) -> str:
    """Digits to ASCII, marks removed, NBSP to space. Keeps letters unchanged."""
    return _STRIP.sub("", digits(text)).replace("\u00a0", " ")


def fold(text: str) -> str:
    """Length-preserving letter folding for label matching (alef/ya variants)."""
    return text.translate(_FOLD)


def prepare(text: str) -> tuple[str, str]:
    """(clean, folded) with identical length."""
    c = clean(text)
    return c, fold(c)
