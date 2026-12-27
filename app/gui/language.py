# -*- coding: utf-8 -*-
"""Switch the UI language, including Qt's own buttons (Yes/No …)."""
from __future__ import annotations

from PySide6.QtCore import QLibraryInfo, QTranslator

from app.core import i18n


def apply_language(app, language: str) -> None:
    i18n.set_language(language)
    old = getattr(app, "mdm_translator", None)
    if old is not None:
        app.removeTranslator(old)
        app.mdm_translator = None
    if i18n.language() == "de":
        translator = QTranslator(app)
        if translator.load("qtbase_de",
                           QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(translator)
            app.mdm_translator = translator
