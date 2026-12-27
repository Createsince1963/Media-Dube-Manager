# -*- coding: utf-8 -*-
"""Per-file user mark 'keep' / 'remove' and the plan for removing marked files.

"Remove" never deletes: the files are moved into a folder chosen by the user
and can be moved back.
"""
from __future__ import annotations

import os

from app.organize.naming import clean_part
from app.organize.planner import Operation
from app.organize.scans import scan_clause
from app.core.i18n import tr

KEEP, REMOVE = "keep", "remove"
_KEY = "mark"


def get_mark(repos, file_id: int) -> str:
    row = repos.media.con.execute(
        "SELECT value FROM media_metadata WHERE file_id=? AND key=?",
        (file_id, _KEY)).fetchone()
    return row[0] if row else ""


def set_mark(repos, file_id: int, value: str) -> None:
    con = repos.media.con
    with con:
        con.execute("DELETE FROM media_metadata WHERE file_id=? AND key=?",
                    (file_id, _KEY))
        if value:
            con.execute("INSERT INTO media_metadata (file_id, key, value)"
                        " VALUES (?,?,?)", (file_id, _KEY, value))


def marked_ids(repos) -> list[int]:
    return [r[0] for r in repos.media.con.execute(
        "SELECT d.file_id FROM media_metadata d JOIN media_files m"
        " ON m.id=d.file_id WHERE d.key=? AND d.value=? AND m.status='present'",
        (_KEY, REMOVE))]


def mark_all_copies(repos, file_ids: set[int]) -> None:
    """Mark surplus copies for removal; an explicit 'keep' wins."""
    for file_id in file_ids:
        if get_mark(repos, file_id) != KEEP:
            set_mark(repos, file_id, REMOVE)


def group_status(repos, group_id: int, decision: str | None,
                 job_ids: set | None = None) -> str:
    """Text for the decision column.

    A group is decided once it was confirmed or at least one of its files is
    marked for removal (by the user or by the tool).
    """
    if decision == "ignore":
        return "ignoriert"
    clause, args = scan_clause(job_ids, "m.")
    total, remove, keep = repos.groups.con.execute(
        "SELECT COUNT(*), COALESCE(SUM(x.value=?), 0),"
        " COALESCE(SUM(x.value=?), 0) FROM duplicate_members d"
        " JOIN media_files m ON m.id=d.file_id"
        " LEFT JOIN media_metadata x ON x.file_id=m.id AND x.key=?"
        f" WHERE d.group_id=? AND m.status<>'removed' AND {clause}",
        (REMOVE, KEEP, _KEY, group_id, *args)).fetchone()
    text = "entschieden" if decision or remove else "offen"
    if remove:
        text += tr(' · {} von {} entfernen').format(remove, total)
    elif keep:
        text += tr(' · {} von {} behalten').format(keep, total)
    return text


def groups_losing_all(repos, only: set[int] | None = None) -> int:
    """Groups in which no file would be left."""
    marked = set(marked_ids(repos))
    if only is not None:
        marked &= only
    rows = repos.groups.con.execute(
        "SELECT d.group_id, d.file_id FROM duplicate_members d JOIN media_files m"
        " ON m.id=d.file_id WHERE m.status='present'").fetchall()
    groups: dict[int, list[int]] = {}
    for group_id, file_id in rows:
        groups.setdefault(group_id, []).append(file_id)
    return sum(1 for ids in groups.values() if all(i in marked for i in ids))


def plan_removal(repos, folder: str,
                 only: set[int] | None = None) -> list[Operation]:
    """<folder>/<source label>/<relative path>, never an existing file."""
    sources = {s.id: s for s in repos.sources.list_all()}
    taken: set[str] = set()
    operations = []
    for file_id in marked_ids(repos):
        if only is not None and file_id not in only:
            continue
        media = repos.media.get(file_id)
        source = sources.get(media.source_id)
        label = clean_part(source.label if source else "Quelle")
        base, ext = os.path.splitext(os.path.join(
            os.path.abspath(folder), label, *media.rel_path.split("/")))
        target, number = base + ext, 1
        while os.path.normcase(target) in taken or os.path.lexists(target):
            number += 1
            target = f"{base}_{number}{ext}"
        taken.add(os.path.normcase(target))
        operations.append(Operation(file_id, media.full_path, target, media.size))
    return operations
