# -*- coding: utf-8 -*-
"""Rekursive Enumeration (os.scandir) — Scan-Stufe „enumerate".

Regeln:
  - Ext-Filter aus AppConfig (case-insensitive): image_exts / video_exts
  - Nur reguläre Dateien; Symlinks und Reparse-Points (Junctions) werden
    übersprungen → keine Rekursionsschleife.
  - Resume: Start lexikalisch ab job.cursor_path; Cursor periodisch persistiert.
  - Cancel: job.cancel_requested (ScanJobRepo) regelmäßig prüfen → cancelled.
  - Batch-500 über MediaRepo.upsert_batch; Fehler pro Datei → ErrorRepo.
  - Volume-Identität (core.volumes) bei Anlegen/Neandanken der Quelle.

Resume-Semantik: ``cursor_path`` ist der zuletzt verarbeitete *Eintrag*
(Datei O. Ordner, lexikalische Reihenfolge). Der Fortsetzungs-Scan beginnt
lexikalisch hinter diesem Eintrag — bereits verarbeitete Bänder werden nicht
nochmal aufgerufen (Dedup via (source_id, rel_path)-Unique-Index).
  - Datei-Cursor     → Resume startet im Eltern-Ordner des Cursor-Ordners;
    pro Ordner filtert der Resume-Filter (Einträge >= Resume-Punkt),
    damit bereits verarbeitete Einträge nicht wiederholt werden.
  - Ordner-Cursor (``cursor:dir:X``) → Resume startet im Ordner X: X liegt
    als Eltern-Ordner bereits auf dem Stack, seine Kinder wurden schon
    gesehen; der Walk beginnt hinter X (gleicher Stack-Inhalt, identische
    lexikalische Reihenfolge → keine Doppel).
  - Kompletter Lauf  → der Cursor wird am Ende zurückgesetzt, damit der
    nächste (Resume-)Scan wieder bei der Wurzel startet.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from app.core.config import AppConfig
from app.core.models import MediaKind, Source
from app.core.volumes import volume_info
from app.database.repositories import Repositories
from app.scanner.options import ScanOptions

_CURSOR_EVERY = 200          # Dateien zwischen zwei Cursor-Schreibungen
_BATCH_EVERY = 500           # Dateien zwischen zwei upsert_batch-Commits
_CANCEL_EVERY = 50           # Dateien zwischen zwei Cancel-Prüfungen
_CURSOR_DIR_PREFIX = "cursor:dir:"   # Marker: Cursor zeigt auf einen Ordner


@dataclass
class WalkResult:
    """Ergebnis eines walk_source-Laufs (bei Resume: nur dieser Lauf)."""
    found: int = 0
    new: int = 0
    changed: int = 0
    errors: int = 0
    cancelled: bool = False
    cursor_path: str = ""
    taken: int = 0        # new or changed files accepted in this run
    remaining: int = 0    # left for the next run because of the limit


def _ext_sets(config: AppConfig) -> tuple[frozenset[str], frozenset[str]]:
    img = frozenset(e.lower() for e in config.get("image_exts", []))
    vid = frozenset(e.lower() for e in config.get("video_exts", []))
    return img, vid


def _is_reparse(ent: os.DirEntry) -> bool:
    """Symlink / Junction / Mount-Point — nie folgen (Rekursionsschutz)."""
    try:
        is_link = ent.is_symlink()
    except OSError:
        is_link = False
    if is_link:
        return True
    try:
        st = ent.stat(follow_symlinks=False)
    except OSError:
        return False
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & 0x400)      # FILE_ATTRIBUTE_REPARSE_POINT


def walk_source(source: Source, job_id: int, repos: Repositories,
                config: AppConfig,
                on_progress=None,
                options: ScanOptions | None = None,
                budget: int | None = None) -> WalkResult:
    """Enumeration einer Quelle.

    on_progress(file_id, found, new, changed, errors) — optional, je Datei.
    Der Job-Status wird nicht gesetzt (orchestriert von pipeline.py);
    Cursor, Cancel und Progress (ScanJobRepo.update_progress) schreibt der
    Walker selbst.
    """
    if source.id is None:
        raise ValueError("walk_source benötigt source.id")
    img_exts, vid_exts = _ext_sets(config)
    root = source.root_path
    job = repos.jobs.get(job_id)
    cursor = (job.cursor_path or "") if job else ""
    start = _resume_start(root, cursor)
    opts = options or ScanOptions()
    if opts.folder and not cursor:
        start = os.path.normpath(opts.folder)
    if budget is None and opts.limit > 0:
        budget = opts.limit
    known = repos.media.known_files(source.id) if budget is not None else {}
    postponed: list[int] = []     # changed files that wait for the next run

    res = WalkResult(cursor_path=start)
    batch: list[tuple] = []
    batch_ids: list[int] = []
    files_since_cancel_check = 0
    files_since_cursor = 0
    cancelled = False
    cursor_path = start if cursor else root
    # Datei-Cursor → Resume-Start im ELTERN-Ordner des Cursor-Ordners (damit
    # auch die nachfolgenden Geschwister-Ordner erreicht werden); pro Ordner
    # wird der Resume-Filter (resume_after_key) angewandt:
    #   folder == Cursor-Ordner    → Einträge >= Cursor-Datei
    #   folder == Eltern-Ordner    → Einträge >= Cursor-Ordner (ältere
    #                                Geschwister entfallen, der Cursor-Ordner
    #                                und alle späteren bleiben)
    #   sonst                      → alles behalten (ab hier nur noch
    #                                Nachfolgeteilmappen, alle Einträge neu)
    # Ordner-Cursor (``cursor:dir:X``): Resume startet im Ordner X; die
    # Stack-Einträge der Kinder liegen bereits im Stack, Scandir von X
    # liefert dieselbe lexikalische Reihenfolge.
    is_file_cursor = bool(cursor) and \
        not cursor.startswith(_CURSOR_DIR_PREFIX) and os.path.isfile(cursor)
    cursor_folder = os.path.dirname(cursor) if is_file_cursor else ""
    cursor_parent = os.path.dirname(cursor_folder) if is_file_cursor else ""
    # Filter-Flag: nur bei Datei-Cursor wird pro Ordner gefiltert (Resume-
    # Punkt wird im Dir-Scan aus cursor/cursor_folder/cursor_parent berechnet).
    resume_filter = is_file_cursor

    def cancel_requested() -> bool:
        j = repos.jobs.get(job_id)
        return bool(j and j.cancel_requested)

    def flush_batch() -> None:
        nonlocal batch, batch_ids
        if not batch:
            return
        out = repos.media.upsert_batch(batch)
        for (fid, _is_new, _changed) in out:
            batch_ids.append(fid)
        for (fid, is_new, changed) in out:
            res.new += int(is_new)
            res.changed += int(changed)
        batch = []
        repos.jobs.update_progress(job_id, found=res.found, errors=res.errors)
        if on_progress is not None:
            for fid in batch_ids:
                try:
                    on_progress(fid, res.found, res.new, res.changed, res.errors)
                except Exception:
                    pass
        batch_ids = []

    def save_cursor(path: str) -> None:
        nonlocal cursor_path
        repos.jobs.set_cursor(job_id, path)
        res.cursor_path = path
        cursor_path = path

    def add_file(ent: os.DirEntry) -> None:
        nonlocal files_since_cancel_check, files_since_cursor, cancelled
        full = ent.path
        name = ent.name.lower()
        if name.endswith(tuple(img_exts)):
            kind = MediaKind.IMAGE
        elif name.endswith(tuple(vid_exts)):
            kind = MediaKind.VIDEO
        else:
            return
        if opts.kind and kind.value != opts.kind:
            return
        rel = os.path.relpath(full, root).replace("\\", "/")
        # Datei-Cursor: Der Cursor-Eintrag wurde in einem VORHERIGEN Lauf
        # verarbeitet → dieser Lauf beginnt im Ordner des Cursors; der
        # Cursor-Eintrag selbst (gleicher Pfad) überspringen wir hier.
        if is_file_cursor and _same_path(full, cursor):
            return
        try:
            st = ent.stat(follow_symlinks=False)
        except OSError as exc:
            repos.errors.add(None, full, "enumerate", str(exc), "stat_failed")
            res.errors += 1
            repos.jobs.update_progress(job_id, errors=res.errors)
            return
        if budget is not None:
            old = known.get(rel)
            if old is None or old[1] != st.st_size \
                    or abs(old[2] - st.st_mtime) > 1.0:
                if res.taken >= budget:
                    res.remaining += 1
                    if old is not None:
                        postponed.append(old[0])
                    return
                res.taken += 1
        batch.append((source.id, rel, full, kind, st.st_size, st.st_mtime, job_id))
        res.found += 1
        repos.jobs.tick("enumerate", res.found)
        files_since_cancel_check += 1
        files_since_cursor += 1

        if len(batch) >= _BATCH_EVERY:
            flush_batch()
        if files_since_cancel_check >= _CANCEL_EVERY:
            files_since_cancel_check = 0
            if cancel_requested():
                cancelled = True
        if files_since_cursor >= _CURSOR_EVERY:
            files_since_cursor = 0
            save_cursor(full)
        if cancelled:
            return

    # Iterative DFS, pro Ordner lexikalisch sortiert (Resume-kompatibel).
    # Stack-Einträge: ("dir", pfad) O. ("file", DirEntry). Ordner-Entries
    # werden beim Pop betreten; der Cursor zeigt dann auf den Eltern-Ordner.
    stack: list[tuple[str, object]] = [("dir", start)]
    while stack and not cancelled:
        kind, item = stack.pop()
        if kind == "dir":
            folder = str(item)
            try:
                with os.scandir(folder) as it:
                    entries = sorted(it, key=lambda e: (e.name.lower(),
                                                        e.path.lower()))
            except OSError as exc:
                repos.errors.add(None, folder, "enumerate", str(exc),
                                 "scandir_failed")
                res.errors += 1
                repos.jobs.update_progress(job_id, errors=res.errors)
                save_cursor(folder)
                continue
            # Resume-Filter (nur Datei-Cursor, nur in Cursor-Ordner und
            # Eltern-Ordner): Einträge lexikalisch NACH dem Resume-Punkt
            # behalten — der Resume-Punkt selbst wurde bereits verarbeitet:
            #   Cursor-Ordner    → der Cursor-Datei-Eintrag entfallen (>)
            #                      (sonst würde add_file ihn per _same_path
            #                      überspringen, ohne ihn einzufügen);
            #   Eltern-Ordner    → der Cursor-Ordner-Eintrag BLEIBT (>=):
            #                      ältere Geschwister entfallen, der
            #                      Cursor-Ordner und alle späteren bleiben.
            keep_after: tuple[str, str] | None = None
            keep_inclusive = False
            if resume_filter:
                fl = folder.lower()
                if _same_path(fl, cursor_folder.lower()):
                    # Resume-Punkt = Cursor-Datei: Einträge > Cursor-Datei.
                    keep_after = (os.path.basename(cursor).lower(),
                                  cursor.lower())
                elif _same_path(fl, cursor_parent.lower()):
                    # Resume-Punkt = Cursor-Ordner: Cursor-Ordner (>=) und
                    # alle späteren Geschwister bleiben.
                    keep_after = (os.path.basename(cursor_folder).lower(),
                                  cursor_folder.lower())
                    keep_inclusive = True
            # LIFO: letzter Eintrag zuerst. Ordner-Entries nach hinten,
            # damit Dateien eines Ordners vor dessen Kindordnern kommen.
            subdirs = []
            file_entries = []
            for e in entries:
                if keep_after is not None:
                    key = (e.name.lower(), e.path.lower())
                    if keep_inclusive:
                        if key < keep_after:
                            continue
                    elif key <= keep_after:
                        continue
                try:
                    if not _is_reparse(e) and e.is_dir(follow_symlinks=False):
                        subdirs.append(e)
                        continue
                except OSError:
                    pass
                file_entries.append(e)
            for e in reversed(file_entries):
                stack.append(("file", e))
            # Betreten eines Kindordners: Der Eltern-Ordner liegt bereits
            # auf dem Stack (direkt dahinter) → Ordner-Cursor = Eltern-Ordner.
            for e in reversed(subdirs):
                save_cursor(_CURSOR_DIR_PREFIX + folder)
                stack.append(("dir", e.path))
            continue
        ent = item
        if _is_reparse(ent):
            continue
        try:
            if ent.is_dir(follow_symlinks=False):
                # Safety: Ordner wurde beim Einscannen nicht erkannt.
                save_cursor(_CURSOR_DIR_PREFIX + ent.path)
                stack.append(("dir", ent.path))
                continue
        except OSError:
            pass
        add_file(ent)
        if cancelled:
            break

    if batch:
        flush_batch()
    if postponed:
        repos.media.restore_present(postponed)
    if cancelled:
        # Cursor steht bereits auf dem abbrechenden Eintrag.
        save_cursor(cursor_path)
    else:
        # Kompletter Lauf: Cursor zurücksetzen → nächster Resume-Scan startet
        # bei der Wurzel.
        repos.jobs.set_cursor(job_id, "")
        res.cursor_path = ""
        cursor_path = ""
    res.cancelled = cancelled
    return res


def _same_path(a: str, b: str) -> bool:
    """Pfadvergleich (case-insensitive, Both-Case): identischer Eintrag?"""
    if a == b:
        return True
    try:
        return os.path.normcase(os.path.normpath(a)) == \
            os.path.normcase(os.path.normpath(b))
    except OSError:
        return False


def _resume_start(root: str, cursor: str) -> str:
    """Resume-Startpunkt: Der Cursor zeigt auf den zuletzt verarbeiteten
    Eintrag (Datei O. Ordner, lexikalische Reihenfolge); der
    Fortsetzungs-Scan beginnt lexikalisch DAHINTER.

    - Datei-Cursor       → Start im ELTERN-Ordner des Cursor-Ordners; pro
      Ordner wird der Resume-Filter in walk_source angewandt (Cursor-Ordner:
      Einträge >= Cursor-Datei; Eltern-Ordner: Einträge >= Cursor-Ordner).
      Liegt der Cursor-Ordner auf der Wurzel, startet der Walk bei der
      Wurzel (der Ordner-Filter greift dort ohnehin).
    - Ordner-Cursor (``cursor:dir:X``): X liegt noch auf dem Stack (Eltern-
      Ordner) → Kinder von X wurden schon gesehen; der Walk startet im
      Kind-Ordner X (dessen Kinder sind alle bereits heruntergestapelt).
    - Cursor fehlt/veraltet → Wurzel.

    Der Ordner-Startpunkt ist der Cursor-Ordner selbst (nicht sein Kind):
    Die Stack-Einträge der Kinder liegen bereits im Stack, und das
    Resume-Scandir von X liefert dieselben Einträge → identische
    Reihenfolge, keine Doppel (Dedup via Unique-Index fängt Rest ab).
    """
    if not cursor:
        return root
    if cursor.startswith(_CURSOR_DIR_PREFIX):
        inner = cursor[len(_CURSOR_DIR_PREFIX):]
        return inner if os.path.isdir(inner) else root
    if os.path.isdir(cursor):
        return cursor
    if os.path.isfile(cursor):
        # Eltern-Ordner des Cursor-Ordners; liegt der Cursor-Ordner auf der
        # Wurzel (oder ist die Wurzel nicht erreichbar), startet der Walk bei
        # der Wurzel — der Ordner-Filter in walk_source greift dann im
        # Cursor-Ordner (= Wurzel) und überspringt die Einträge vor dem
        # Cursor-Datei-Eintrag.
        cf = os.path.dirname(cursor)
        if _same_path(cf, root):
            return root
        parent = os.path.dirname(cf)
        return parent if os.path.isdir(parent) else root
    return root                          # Cursor veraltet → Wurzel


# ---------------------------------------------------------------- attach_source
def attach_source(repos: Repositories, label: str, root_path: str,
                  priority: int = 1) -> Source:
    """Quelle anlegen oder wieder anbinden (Volume-Identität).

    1. Exakter root_path-Treffer → bestehende Quelle (Volume-Daten nachziehen).
    2. Volumen-Serial+Label-Match gegen eine andere Quelle → Neandankung
       (Laufwerksbuchstabe hat sich geändert), set_root.
    3. Sonst: neu anlegen, Serial+Label mitschreiben.
    """
    root_path = os.path.normpath(root_path)
    existing = repos.sources.get_by_root(root_path)
    if existing is not None:
        vi = volume_info(root_path)
        if vi is not None and existing.id is not None and (
                existing.volume_serial != vi.serial
                or existing.volume_label != vi.label):
            repos.sources.set_root(existing.id, root_path, vi.serial, vi.label)
            return repos.sources.get(existing.id)
        return existing

    vi = volume_info(root_path)
    if vi is not None and (vi.serial or vi.label):
        twin = repos.sources.find_by_identity(vi.serial, vi.label,
                                              exclude_root=root_path)
        if twin is not None and twin.id is not None:
            repos.sources.set_root(twin.id, root_path, vi.serial, vi.label)
            return repos.sources.get(twin.id)

    sid = repos.sources.add(label, root_path,
                            volume_serial=vi.serial if vi else 0,
                            volume_label=vi.label if vi else "",
                            priority=priority)
    return repos.sources.get(sid)


def source_root_exists(source: Source) -> bool:
    """Schnellprüfung: Wurzelverzeichnis der Quelle noch erreichbar?"""
    return os.path.isdir(source.root_path)