# -*- coding: utf-8 -*-
"""Plain-text description of the duplicate categories (German UI strings)."""
from __future__ import annotations
from app.core.i18n import tr

CATEGORY_INFO: dict[str, tuple[str, str]] = {
    "A": ("Exakt identisch",
          "Byte für Byte dieselbe Datei (SHA-256), auch Videos. Sicher doppelt."),
    "B": ("Optisch gleich",
          "Dasselbe Bild, aber andere Größe oder Komprimierung."),
    "C": ("Ähnlich",
          "Bilder sehen sich ähnlich (Serienaufnahme, Zuschnitt). Bitte ansehen."),
    "D": ("Gleiches Video",
          "Videos mit gleicher Dauer und gleichen Stichproben-Bildern."),
    "E": ("Manuell prüfen",
          "Auffällig große Gruppe, die nicht automatisch bewertet wird."),
}


def title(code: str) -> str:
    return tr(CATEGORY_INFO.get(code, ("Unbekannt", ""))[0])


KIND_FILTERS = (("Bilder und Videos", ""), ("Nur Bilder", "image"),
                ("Nur Videos", "video"))
