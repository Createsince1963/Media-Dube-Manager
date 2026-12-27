# -*- coding: utf-8 -*-
"""Mark scanned source folders by a name prefix.

Renames the source root folder and rewrites the stored paths. Every rename is
written to data/folder_renames.jsonl, so undo of older moves still finds the
files (see current_path).
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from app.core.i18n import tr

PREFIX = "DubScan_"


def log_path(paths) -> str:
    return os.path.join(paths.data_dir, "folder_renames.jsonl")


def is_tagged(root: str) -> bool:
    return os.path.basename(os.path.normpath(root)).startswith(PREFIX)


def blocked(root: str) -> str:
    """Why the folder cannot be renamed, '' if it can."""
    path = os.path.normpath(root)
    if os.path.dirname(path) == path or not os.path.basename(path):
        return tr("Laufwerke können nicht umbenannt werden")
    if not os.path.isdir(path):
        return tr("Ordner nicht erreichbar")
    if os.path.exists(target(path, not is_tagged(path))):
        return tr("Zielname existiert bereits")
    return ""


def target(root: str, tag: bool) -> str:
    path = os.path.normpath(root)
    name = os.path.basename(path)
    name = PREFIX + name if tag else name[len(PREFIX):]
    return os.path.join(os.path.dirname(path), name)


def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _moved(path: str, old: str, new: str) -> str | None:
    """path below old, expressed below new; None if it is not below old."""
    full, root = os.path.normpath(path), os.path.normpath(old)
    if _norm(full) == _norm(root):
        return new
    if _norm(full).startswith(_norm(root) + os.sep):
        return os.path.join(new, full[len(root) + 1:])
    return None


def rename(repos, paths, source_id: int, tag: bool = True) -> str:
    """Add or remove the prefix. Returns the new folder; raises OSError."""
    source = repos.sources.get(source_id)
    old = os.path.normpath(source.root_path)
    if is_tagged(old) == tag:
        return old
    reason = blocked(old)
    if reason:
        raise OSError(reason)
    new = target(old, tag)
    with open(log_path(paths), "a", encoding="utf-8") as log:
        log.write(json.dumps({"old": old, "new": new, "when":
                              datetime.now().isoformat()}) + "\n")
    os.rename(old, new)
    try:
        with repos.con:
            for other in repos.sources.list_all():
                moved = _moved(other.root_path, old, new)
                if moved:
                    repos.con.execute("UPDATE sources SET root_path=? WHERE id=?",
                                      (moved, other.id))
            rows = repos.con.execute("SELECT id, full_path FROM media_files").fetchall()
            for file_id, full in rows:
                moved = _moved(full, old, new)
                if moved:
                    repos.con.execute("UPDATE media_files SET full_path=? WHERE id=?",
                                      (moved, file_id))
    except Exception:
        os.rename(new, old)
        raise
    return new


def current_path(paths, path: str) -> str:
    """Where a path recorded before a folder rename is now."""
    try:
        with open(log_path(paths), encoding="utf-8") as log:
            renames = [json.loads(line) for line in log if line.strip()]
    except OSError:
        return path
    for entry in renames:
        if not os.path.exists(entry["old"]) and os.path.isdir(entry["new"]):
            path = _moved(path, entry["old"], entry["new"]) or path
    return path
