"""Tiny i18n layer. All UI strings live in locales/{en,ar}.json."""

import json
from functools import lru_cache
from pathlib import Path

LOCALES = Path(__file__).parent / "locales"
SUPPORTED = ("en", "ar")


@lru_cache(maxsize=None)
def catalog(lang: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))


def t(key: str, lang: str = "en", **kwargs: object) -> str:
    text = catalog(lang).get(key) or catalog("en").get(key) or key
    return text.format(**kwargs) if kwargs else text


def direction(lang: str) -> str:
    return "rtl" if lang == "ar" else "ltr"
