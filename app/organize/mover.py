# -*- coding: utf-8 -*-
"""The only module that moves or copies source media.

Rules: started by the user only; never overwrites; every step is written to a
journal before it happens, so the last run can be undone.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from datetime import datetime

from app.organize.planner import Operation
from app.core.i18n import tr
from app.organize import tag_folder

log = logging.getLogger("organize")
MOVE, COPY, REMOVE = "move", "copy", "remove"


def journal_dir(paths) -> str:
    return os.path.join(paths.data_dir, "move_journal")


CHUNK = 4 * 1024 * 1024


def _digest(path: str, on_bytes=None) -> str:
    value = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(CHUNK):
            value.update(chunk)
            if on_bytes:
                on_bytes(len(chunk))
    return value.hexdigest()


def _copy(source: str, target: str, on_bytes) -> None:
    """Like shutil.copy2, but reports every copied block."""
    with open(source, "rb") as reader, open(target, "wb") as writer:
        while chunk := reader.read(CHUNK):
            writer.write(chunk)
            on_bytes(len(chunk))
    shutil.copystat(source, target)


def _transfer(source: str, target: str, mode: str, on_file=None) -> None:
    """on_file(source, phase, done, total) reports the progress of one file."""
    if os.path.lexists(target):
        raise FileExistsError(tr('Ziel existiert bereits: {}').format(target))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if mode in (MOVE, REMOVE):
        try:
            os.rename(source, target)          # same drive: atomic
            return
        except OSError:
            if not os.path.isfile(source) or os.path.lexists(target):
                raise
    part = target + ".part"
    size = os.path.getsize(source)
    done = 0

    def report(phase: str):
        def step(count: int) -> None:
            nonlocal done
            done += count
            if on_file:
                on_file(source, phase, done, 3 * size)  # copy + two checks
        return step

    try:
        _copy(source, part, report("copy"))
        if _digest(part, report("verify_copy")) != _digest(source, report("verify_source")):
            raise OSError(tr('Kopie weicht vom Original ab: {}').format(source))
        os.rename(part, target)
    finally:
        if os.path.exists(part):
            os.remove(part)
    if mode in (MOVE, REMOVE):
        os.remove(source)                      # only after the verified copy


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _source_for(repos, folder_root: str, path: str):
    """The source containing `path`; the target folder becomes one if needed."""
    best = None
    for source in repos.sources.list_all():
        root = _norm(source.root_path).rstrip("\\/") + os.sep
        if _norm(path).startswith(root):
            if best is None or len(source.root_path) > len(best.root_path):
                best = source
    if best is not None:
        return best
    label = os.path.basename(folder_root.rstrip("\\/")) or "Ziel"
    repos.sources.add(label, folder_root)
    return repos.sources.get_by_root(folder_root)


def _relocate(repos, file_id: int, source, path: str) -> None:
    """Point the database row at the new location; hashes and groups stay."""
    rel = os.path.relpath(path, source.root_path).replace(os.sep, "/")
    con = repos.media.con
    with con:
        con.execute("DELETE FROM media_files WHERE source_id=? AND rel_path=?"
                    " AND status='missing' AND id<>?", (source.id, rel, file_id))
        con.execute("UPDATE media_files SET source_id=?, rel_path=?, full_path=?"
                    " WHERE id=?", (source.id, rel, path, file_id))


def _set_status(repos, file_id: int, status: str) -> None:
    with repos.media.con:
        repos.media.con.execute("UPDATE media_files SET status=? WHERE id=?",
                                (status, file_id))


def _refresh_counts(repos) -> None:
    for source in repos.sources.list_all():
        row = repos.media.con.execute(
            "SELECT COUNT(*), COALESCE(SUM(size),0) FROM media_files"
            " WHERE source_id=? AND status='present'", (source.id,)).fetchone()
        repos.sources.update_counts(source.id, row[0], row[1])


def execute(repos, paths, operations: list[Operation], target_root: str,
            mode: str = MOVE, on_progress=None,
            on_file=None) -> tuple[int, list[str], str]:
    """Returns (done, error messages, journal path)."""
    os.makedirs(journal_dir(paths), exist_ok=True)
    journal = os.path.join(journal_dir(paths),
                           datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".jsonl")
    done, errors = 0, []
    with open(journal, "w", encoding="utf-8") as handle:
        for index, op in enumerate(operations):
            if on_progress and not on_progress(index, len(operations)):
                break
            media = repos.media.get(op.file_id)
            entry = {"mode": mode, "file_id": op.file_id, "from": op.source,
                     "to": op.target,
                     "source_id": media.source_id if media else None,
                     "rel_path": media.rel_path if media else ""}
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            try:
                if on_file:
                    on_file(op.source, "start", 0, 3 * op.size)
                _transfer(op.source, op.target, mode, on_file)
                if mode == MOVE and media:
                    source = _source_for(repos, os.path.abspath(target_root),
                                         op.target)
                    _relocate(repos, op.file_id, source, op.target)
                elif mode == REMOVE:
                    _set_status(repos, op.file_id, "removed")
                done += 1
            except Exception as error:  # noqa: BLE001 - report, keep going
                log.warning("organize failed: %s -> %s: %s",
                            op.source, op.target, error)
                errors.append(f"{op.source}: {error}")
    _refresh_counts(repos)
    return done, errors, journal


def last_journal(paths) -> str | None:
    folder = journal_dir(paths)
    if not os.path.isdir(folder):
        return None
    names = sorted(n for n in os.listdir(folder) if n.endswith(".jsonl")
                   and os.path.getsize(os.path.join(folder, n)) > 0)
    return os.path.join(folder, names[-1]) if names else None


def history(paths) -> list[dict]:
    """All recorded runs, newest first."""
    folder = journal_dir(paths)
    if not os.path.isdir(folder):
        return []
    runs = []
    for name in sorted(os.listdir(folder), reverse=True):
        if not name.endswith((".jsonl", ".jsonl.undone")):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as handle:
                entries = [json.loads(line) for line in handle if line.strip()]
            when = datetime.strptime(name.split(".")[0], "%Y%m%d_%H%M%S_%f")
        except (OSError, ValueError):
            log.warning("unreadable journal: %s", path)
            continue
        if not entries:
            continue
        runs.append({"path": path, "when": when, "mode": entries[0]["mode"],
                     "count": len(entries), "undone": name.endswith(".undone"),
                     "target": os.path.commonpath(
                         [os.path.dirname(e["to"]) for e in entries])
                     if len({os.path.splitdrive(e["to"])[0]
                             for e in entries}) == 1 else tr("mehrere Laufwerke"),
                     "entries": entries})
    return runs


def close_run(journal: str) -> None:
    """Give up on a run that cannot be reversed completely."""
    os.replace(journal, journal + ".undone")


def undo(repos, paths, journal: str,
         on_progress=None, on_file=None) -> tuple[int, list[str]]:
    """Reverse one run. A copy is removed only if it still equals its original."""
    with open(journal, encoding="utf-8") as handle:
        entries = [json.loads(line) for line in handle if line.strip()]
    done, errors = 0, []
    for index, entry in enumerate(reversed(entries)):
        if on_progress and not on_progress(index, len(entries)):
            return done, errors                # journal stays for a retry
        old = tag_folder.current_path(paths, entry["from"])
        new = tag_folder.current_path(paths, entry["to"])
        try:
            if not os.path.isfile(new):
                continue                       # never happened or gone
            if entry["mode"] == COPY:
                if not os.path.isfile(old) or _digest(old) != _digest(new):
                    errors.append(tr('{}: verändert, bleibt liegen').format(new))
                    continue
                os.remove(new)
            else:
                if on_file:
                    on_file(new, "start", 0, 3 * os.path.getsize(new))
                _transfer(new, old, MOVE, on_file)
                row = repos.sources.get(entry["source_id"])
                if entry["mode"] == REMOVE:
                    _set_status(repos, entry["file_id"], "present")
                elif row and entry["rel_path"]:
                    _relocate(repos, entry["file_id"], row, old)
            done += 1
        except Exception as error:  # noqa: BLE001
            errors.append(f"{new}: {error}")
    _refresh_counts(repos)
    if not errors:
        os.replace(journal, journal + ".undone")
    return done, errors
