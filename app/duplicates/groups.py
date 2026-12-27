# -*- coding: utf-8 -*-
"""Reconcile freshly computed duplicate clusters with the stored groups.

Groups are derived data, user decisions are not. A group whose members did not
change keeps its id and decision. A group whose members changed keeps its id
but needs a new review. user_decisions rows cascade with their group, so a
group with history is never deleted, only marked as superseded.
"""
from __future__ import annotations

from app.core.models import DuplicateCategory
from app.database.repositories import Repositories
from app.duplicates.scoring import select_original

# (category, fingerprint, member file ids)
Cluster = tuple[DuplicateCategory, str, list[int]]


def sync_groups(repos: Repositories, clusters: list[Cluster],
                categories: set[DuplicateCategory],
                evaluated: set[int]) -> list[tuple[int, DuplicateCategory]]:
    """Make the groups of ``categories`` match ``clusters``.

    ``evaluated`` holds the files that were actually compared in this run.
    Members outside of it (offline drive, decode error) are not dropped.
    Returns (group_id, category) of the newly created groups.
    """
    marks = ",".join("?" * len(categories))
    rows = repos.con.execute(
        "SELECT id, category FROM duplicate_groups WHERE category IN"
        f" ({marks}) AND COALESCE(decision,'') != 'superseded' ORDER BY id",
        [c.value for c in categories]).fetchall()
    old = {r["id"]: (r["category"], set(repos.groups.file_ids(r["id"])))
           for r in rows}
    groups_of: dict[int, set[int]] = {}
    for gid, (_cat, members) in old.items():
        for fid in members:
            groups_of.setdefault(fid, set()).add(gid)

    sources = {s.id: s for s in repos.sources.list_all()}
    created: list[tuple[int, DuplicateCategory]] = []
    used: set[int] = set()
    for category, fingerprint, ids in sorted(clusters,
                                             key=lambda c: -len(c[2])):
        overlap: dict[int, int] = {}
        for fid in ids:
            for gid in groups_of.get(fid, ()):
                if gid not in used:
                    overlap[gid] = overlap.get(gid, 0) + 1
        if not overlap:
            original = select_original(
                [m for m in map(repos.media.get, ids) if m], sources)
            gid = repos.groups.create(category, fingerprint, sorted(ids),
                                      original_file_id=original)
            created.append((gid, category))
            continue
        gid = max(overlap, key=lambda g: (overlap[g], -g))
        used.add(gid)
        old_category, members = old[gid]
        target = set(ids) | (members - evaluated)
        if target != members or category.value != old_category:
            repos.groups.replace_members(gid, category, fingerprint, target,
                                         sources)

    for gid, (category, members) in old.items():
        if gid in used:
            continue
        kept = members - evaluated
        if kept == members:
            continue                      # nothing new is known about it
        if len(kept) >= 2:
            repos.groups.replace_members(
                gid, DuplicateCategory(category),
                repos.groups.get(gid)["fingerprint"], kept, sources)
        else:
            repos.groups.retire(gid)
    return created
