# -*- coding: utf-8 -*-
"""Pipeline-Orchestrierung: enumerate → stage_a → stage_bc → stage_d.

Reihenfolge (Phasen via ScanJobRepo.set_status):
  ENUMERATE  walk_source je aktiver Quelle (mark_missing_pass vorab,
             Re-Scan setzt present zurück), Resume über cursor_path,
             Cancel-Check zwischen den Quellen.
  HASH       stage_a — SHA-256 → Kategorie A.
  PHASH      stage_bc — dHash/pHash + LSH → Kategorie B/C/E.
  VIDEO      stage_d — ffprobe + Frame-Hashes → Kategorie D.
  GROUP      (in stage_a/bc/d bereits erzeugt; Phase dient der Sichtbarkeit).

Cancel-Checks zwischen den Stufen; eine abgebrochene Pipeline setzt den
Job auf CANCELLED (Cursor persistiert → Resume möglich).

Rückgabe: Summary-Dict (found/new/changed/errors, a_groups, b/c/e/d-Gruppen,
abgebrochene Phase).
"""
from __future__ import annotations

import os

from app.core.config import AppConfig
from app.core.models import ScanStatus, ScanPhase
from app.database.repositories import Repositories
from app.scanner.options import ScanOptions
from app.scanner.walker import walk_source
from app.duplicates.sha256 import stage_a
from app.duplicates.phash import stage_bc
from app.duplicates.video_fp import stage_d
from app.core.i18n import tr


def _job_cancelled(repos: Repositories, job_id: int | None) -> bool:
    if job_id is None:
        return False
    job = repos.jobs.get(job_id)
    return bool(job and job.cancel_requested)


def run_pipeline(repos: Repositories, config: AppConfig,
                 job_id: int, options: ScanOptions | None = None) -> dict:
    """Kompletter Scan-/Dubletten-Lauf für einen Scan-Job.

    Fortschritt läuft über ScanJobRepo.update_progress (GUI pollt den Job);
    Callbacks je Datei liefert walk_source(stages intern).
    """
    opts = options or ScanOptions()
    summary: dict = {
        "remaining": 0,
        "sources": 0, "found": 0, "new": 0, "changed": 0, "errors": 0,
        "a_groups": 0, "b_groups": 0, "c_groups": 0, "d_groups": 0,
        "e_groups": 0, "videos_hashed": 0, "videos_probed": 0,
        "cancelled": False, "cancelled_at": "",
    }

    job = repos.jobs.get(job_id)
    source_ids = ([job.source_id] if job and job.source_id is not None
                  else [s.id for s in repos.sources.list_active()])

    # ------------------------------------------------------------ enumerate
    repos.jobs.set_status(job_id, ScanStatus.RUNNING, ScanPhase.ENUMERATE)
    taken = 0
    for src_id in source_ids:
        source = repos.sources.get(src_id)
        if source is None or source.id is None or not source.active:
            continue
        if _job_cancelled(repos, job_id):
            summary["cancelled"] = True
            summary["cancelled_at"] = ScanPhase.ENUMERATE.value
            break
        summary["sources"] += 1
        prefix = ""
        if opts.folder:
            rel = os.path.relpath(opts.folder, source.root_path)
            if not os.path.isdir(opts.folder):
                repos.errors.add(None, opts.folder, "enumerate",
                                 tr("Ordner nicht erreichbar"), "folder_missing")
                summary["errors"] += 1
                continue
            prefix = "" if rel == "." else rel.replace("\\", "/") + "/"
        budget = (max(0, opts.limit - taken) if opts.limit > 0 else None)
        was_present = repos.media.present_ids(source.id)
        scope = {k: v for k, v in (("kind", opts.kind),
                                  ("prefix", prefix)) if v}
        repos.media.mark_missing_pass(source.id, **scope)
        res = walk_source(source, job_id, repos, config, options=opts,
                          budget=budget)
        taken += res.taken
        summary["remaining"] += res.remaining
        if res.cancelled:
            # Files not visited yet are unknown, not missing.
            repos.media.restore_present(was_present)
        summary["found"] += res.found
        summary["new"] += res.new
        summary["changed"] += res.changed
        summary["errors"] += res.errors
        if res.cancelled:
            summary["cancelled"] = True
            summary["cancelled_at"] = ScanPhase.ENUMERATE.value
            break

    # Zähler je Quelle nachziehen (Review F-8: SQL statt Materialisierung —
    # 60k-Dateien-Qualle nicht mehr als MediaFile-Objekte in den RAM)
    for src_id in source_ids:
        src = repos.sources.get(src_id)
        if src is not None:
            totals = repos.media.size_totals(src_id)
            n = sum(c for c, _b in totals.values())
            nbytes = sum(b for _c, b in totals.values())
            repos.sources.update_counts(src_id, n, nbytes)

    if summary["cancelled"]:
        repos.jobs.set_status(job_id, ScanStatus.CANCELLED,
                              ScanPhase.ENUMERATE)
        return summary

    # ------------------------------------------------------------ stage A
    a_created = stage_a(repos, config, job_id=job_id)
    summary["a_groups"] = len(a_created)
    if _job_cancelled(repos, job_id):
        summary["cancelled"] = True
        summary["cancelled_at"] = ScanPhase.HASH.value
        repos.jobs.set_status(job_id, ScanStatus.CANCELLED, ScanPhase.HASH)
        return summary

    # ------------------------------------------------------------ stage B/C
    bc = (stage_bc(repos, config, job_id=job_id)
          if opts.kind != "video" else {})
    summary["b_groups"] = int(bc.get("groups_b", 0))
    summary["c_groups"] = int(bc.get("groups_c", 0))
    summary["e_groups"] = int(bc.get("groups_e", 0))
    if bc.get("cancelled") or _job_cancelled(repos, job_id):
        summary["cancelled"] = True
        summary["cancelled_at"] = ScanPhase.PHASH.value
        repos.jobs.set_status(job_id, ScanStatus.CANCELLED, ScanPhase.PHASH)
        return summary

    # ------------------------------------------------------------ stage D
    if opts.kind == "image":
        pass
    elif config.video_ok:
        d = stage_d(repos, config, job_id=job_id)
        summary["videos_probed"] = int(d.get("probed", 0))
        summary["videos_hashed"] = int(d.get("hashed", 0))
        summary["d_groups"] = int(d.get("groups_d", 0))
        if d.get("cancelled") or _job_cancelled(repos, job_id):
            summary["cancelled"] = True
            summary["cancelled_at"] = ScanPhase.VIDEO.value
            repos.jobs.set_status(job_id, ScanStatus.CANCELLED,
                                  ScanPhase.VIDEO)
            return summary
    else:
        repos.errors.add(None, "", "video", tr("Videovergleich nicht möglich: weder"
                         " ffmpeg noch OpenCV verfügbar"), "no_ffmpeg")

    # ------------------------------------------------------------ group/done
    repos.jobs.set_status(job_id, ScanStatus.RUNNING, ScanPhase.GROUP)
    repos.jobs.update_progress(job_id, found=summary["found"],
                               errors=summary["errors"])
    repos.jobs.set_status(job_id, ScanStatus.DONE, ScanPhase.GROUP)
    return summary