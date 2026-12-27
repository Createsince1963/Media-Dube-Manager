# -*- coding: utf-8 -*-
"""UI language. German source texts are the keys; see i18n_en.py.

`tr()` is called when a widget is built, so switching the language rebuilds the
main window. Texts defined at module level are translated where they are used.
"""
from __future__ import annotations

from app.core.i18n_en import EN

LANGUAGES = ("de", "en")
_language = "de"


def set_language(language: str) -> None:
    global _language
    _language = language if language in LANGUAGES else "de"


def language() -> str:
    return _language


def tr(text: str) -> str:
    return EN.get(text, text) if _language == "en" else text
