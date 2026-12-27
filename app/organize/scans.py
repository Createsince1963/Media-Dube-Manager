# -*- coding: utf-8 -*-
"""What the views show: files of active sources in the chosen scans.

A file belongs to the last scan that saw it.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from app.core.i18n import tr


@dataclass
class ScanEntry:
    job_id: int | None      # None: files without a scan number
    finished_at: str
    folder: str             # common folder of the files of this scan
    count: int


def active_clause(alias: str = "") -> str:
    """SQL condition: the file belongs to an active source."""
    return f"{alias}source_id IN (SELECT id FROM sources WHERE active=1)"


def list_scans(repos) -> list[ScanEntry]:
    """Scans that own present files, newest (= current) first.

    A scan that was fully repeated later does not show up any more.
    """
    rows = repos.media.con.execute(
        "SELECT last_scan_job, COUNT(*),"
        # sources may be stored with '/' or '\\'; compare one spelling only
        " MIN(replace(full_path, '\\', '/')),"
        " MAX(replace(full_path, '\\', '/'))"
        f" FROM media_files WHERE status='present' AND {active_clause()}"
        " GROUP BY last_scan_job"
        " ORDER BY last_scan_job DESC").fetchall()     # NULL sorts last
    entries = []
    for job_id, count, low, high in rows:
        job = None if job_id is None else repos.jobs.get(job_id)
        # the common prefix of the smallest and largest path holds for all
        folder = os.path.dirname(os.path.commonprefix([low, high]))
        entries.append(ScanEntry(job_id, (job and job.finished_at) or "",
                                 os.path.normpath(folder) if folder
                                 else tr("mehrere Laufwerke"), count))
    return entries


def effective_ids(entries: list[ScanEntry], chosen: set | None) -> set:
    """The chosen scans; without a (still valid) choice the current one."""
    known = {entry.job_id for entry in entries}
    picked = known & chosen if chosen else set()
    return picked or {entry.job_id for entry in entries[:1]}


def scan_clause(job_ids: set | None, alias: str = "") -> tuple[str, list]:
    """SQL condition and arguments; None means no restriction at all."""
    if job_ids is None:
        return "1", []
    column = f"{alias}last_scan_job"
    numbers = sorted(i for i in job_ids if i is not None)
    parts = []
    if numbers:
        parts.append(f"{column} IN ({','.join('?' * len(numbers))})")
    if None in job_ids:
        parts.append(f"{column} IS NULL")
    return (f"(({' OR '.join(parts) or '0'}) AND {active_clause(alias)})",
            numbers)


def file_ids(repos, job_ids: set | None) -> set[int]:
    """Ids of the visible files."""
    clause, args = scan_clause(job_ids)
    return {r[0] for r in repos.media.con.execute(
        f"SELECT id FROM media_files WHERE {clause}", args)}


def scan_name(entry: ScanEntry) -> str:
    return tr("Ohne Scan") if entry.job_id is None else f"Scan #{entry.job_id}"


def scan_text(entry: ScanEntry, current: bool) -> str:
    name = scan_name(entry) + (tr(" (aktuell)") if current else "")
    parts = [name, entry.folder, tr('{} Dateien').format(entry.count)]
    if entry.finished_at:
        parts.append(tr('beendet {} UTC').format(entry.finished_at[:16]))
    return "  ·  ".join(parts)
