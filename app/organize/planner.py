# -*- coding: utf-8 -*-
"""Select files and compute their target paths. Changes nothing on disk."""
from __future__ import annotations

import os
from dataclasses import dataclass

from app.core import dates
from app.core.models import MediaFile
from app.duplicates.scoring import select_original
from app.organize import naming
from app.organize.scans import active_clause

SCOPE_UNIQUE, SCOPE_DUPLICATES, SCOPE_ALL = "unique", "duplicates", "all"


@dataclass
class Operation:
    file_id: int
    source: str
    target: str
    size: int


def redundant_ids(repos, keep_similar: bool = True) -> set[int]:
    """Files that are a surplus copy of another file.

    Groups sharing a file are merged, so every cluster keeps exactly one file.
    """
    categories = ["A", "B", "D"] + ([] if keep_similar else ["C"])
    marks = ",".join("?" * len(categories))
    rows = repos.groups.con.execute(
        "SELECT g.id, g.original_file_id, d.file_id FROM duplicate_groups g"
        " JOIN duplicate_members d ON d.group_id=g.id"
        " JOIN media_files m ON m.id=d.file_id AND m.status='present'"
        f" AND {active_clause('m.')}"
        f" WHERE g.category IN ({marks})"
        " AND COALESCE(g.decision,'') NOT IN ('ignore','superseded')",
        categories).fetchall()

    parent: dict[int, int] = {}

    def find(x: int) -> int:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first_of_group: dict[int, int] = {}
    originals: set[int] = set()
    for group_id, original, file_id in rows:
        first = first_of_group.setdefault(group_id, file_id)
        parent[find(file_id)] = find(first)
        if original == file_id:
            originals.add(file_id)

    clusters: dict[int, list[int]] = {}
    for file_id in list(parent):
        clusters.setdefault(find(file_id), []).append(file_id)

    sources = {s.id: s for s in repos.sources.list_all()}
    surplus: set[int] = set()
    for ids in clusters.values():
        candidates = [i for i in ids if i in originals] or ids
        keep = select_original([repos.media.get(i) for i in candidates], sources)
        surplus.update(i for i in ids if i != keep)
    return surplus


def select_files(repos, scope: str, keep_similar: bool = True,
                 job_ids: set[int | None] | None = None) -> list[MediaFile]:
    """`job_ids` limits the result to those scans, None means all scans.

    Inactive sources are left out. Surplus copies are judged against all
    scans of the active sources.
    """
    active = {s.id for s in repos.sources.list_all() if s.active}
    files = [f for f in repos.media.iter_all(only_present=True)
             if f.source_id in active]
    if job_ids is not None:
        files = [f for f in files if f.last_scan_job in job_ids]
    if scope == SCOPE_ALL:
        return files
    surplus = redundant_ids(repos, keep_similar)
    wanted = scope == SCOPE_DUPLICATES
    return [f for f in files if (f.id in surplus) == wanted]


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def plan(files: list[MediaFile], target_root: str, folder_template: str,
         name_template: str, date_mode: str = dates.AUTO,
         on_progress=None,
         source_labels: dict[int, str] | None = None,
         several: bool | None = None
         ) -> tuple[list[Operation], int]:
    """Returns (operations, skipped). Never points at an existing file."""
    # files of several sources are kept apart by a folder per source
    # (pass `several` when `files` is only a sample of the whole selection)
    if several is None:
        several = len({f.source_id for f in files}) > 1
    taken: set[str] = set()
    operations: list[Operation] = []
    skipped = 0
    stamped = []
    for index, media in enumerate(files):
        if on_progress and not on_progress(index, len(files)):
            break
        when = dates.capture_date(media.full_path, date_mode)
        if when is None:            # file is gone
            skipped += 1
            continue
        stamped.append((when, media))
    for when, media in sorted(stamped, key=lambda item: (item[0], item[1].rel_path)):
        stem, ext = os.path.splitext(os.path.basename(media.full_path))
        kept = media.rel_path.split("/")[:-1]
        if several:
            label = (source_labels or {}).get(media.source_id,
                                              f"Quelle {media.source_id}")
            kept = [naming.clean_part(label), *kept]
        folder = os.path.join(os.path.abspath(target_root),
                              *naming.folder_parts(folder_template, when, stem,
                                                   kept))
        base, ext = os.path.splitext(
            naming.file_name(name_template, when, stem, ext.lower()))
        number = 1
        while True:
            suffix = "" if number == 1 else f"_{number}"
            target = os.path.join(folder, base + suffix + ext)
            if _norm(target) == _norm(media.full_path):
                target = ""             # already in place
                break
            if _norm(target) not in taken and not os.path.lexists(target):
                break
            number += 1
        if not target:
            skipped += 1
            continue
        taken.add(_norm(target))
        operations.append(Operation(media.id, media.full_path, target, media.size))
    return operations, skipped
