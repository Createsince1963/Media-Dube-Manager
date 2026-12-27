# -*- coding: utf-8 -*-
"""Originalauswahl-Scoring — deterministischer Vorschlag je Dublettengruppe.

Ranking (nur diese Kriterien, in dieser Reihenfolge):
  1. Auflösung (width*height), höher = besser
  2. Quellen-Priorität (Source.priority, niedriger = besser)
  3. Dateigröße absteigend
  4. mtime ältester (früher angelegt = eher Original)
  5. rel_path lexikalisch (finaler Tiebreak)
"""
from __future__ import annotations

from app.core import resolution
from app.core.models import MediaFile, Source


def select_original(members: list[MediaFile],
                    sources_by_id: dict[int | None, Source]) -> int | None:
    """Gibt die file_id des vorgeschlagenen Originals zurück.

    Leere Members-Liste → None. Deterministisch: identische Eingaben
    liefern identische Ergebnisse.
    """
    if not members:
        return None

    def prio(m: MediaFile) -> int:
        s = sources_by_id.get(m.source_id)
        return s.priority if s is not None else 99

    def key(m: MediaFile):
        return (
            -resolution.pixels(m),
            prio(m),
            -m.size,
            m.mtime,
            m.rel_path,
        )

    best = min(members, key=key)
    return best.id