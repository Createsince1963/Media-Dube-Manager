# -*- coding: utf-8 -*-
"""perf_test.py — Performance-Test 60.000 Dateien (Brief §9).

Erzeugt einen synthetischen Datensatz (Bilder, optional Videos), legt eine
frische DB an, lässt die komplette Pipeline (walk → stage_a → stage_bc →
stage_d) laufen und misst:

  - Datei-Erzeugung (Disk-I/O + Pillow)
  - ENUMERATE (walker)
  - stage_a (SHA-256, Kategorie A)
  - stage_bc (dHash/pHash + LSH, Kategorie B/C/E)
  - stage_d (Video-Fingerprint, optional)
  - GROUP/DONE
  - DB-Größe + Gruppenzähler

Aufruf vom Projektstamm:
    python scripts/perf_test.py --images 60000 [--videos 200] [--out DIR]

Out-Verzeichnisse: perf/ (Testdatensatz) + perf_db/ (DB) unter dem Projektstamm.
Der Datensatz bleibt erhalten (Wiederverwendung ohne --fresh).
"""
from __future__ import annotations

import argparse
import os
import random
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from app.core.config import AppConfig  # noqa: E402
from app.core.models import ScanPhase, ScanStatus  # noqa: E402
from app.database.connection import connect, run_migrations  # noqa: E402
from app.database.repositories import Repositories  # noqa: E402
from app.duplicates.phash import stage_bc  # noqa: E402
from app.duplicates.sha256 import stage_a  # noqa: E402
from app.duplicates.video_fp import stage_d  # noqa: E402
from app.scanner.walker import attach_source, walk_source  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOTIFS = ("gradient", "noise", "shapes")


def _motif(name: str, rng: random.Random, size: tuple[int, int]) -> Image.Image:
    """Einfaches texturiertes Motiv (gradient/noise/shapes) — keine flachen
    Farbfelder (sonst degenerieren die phash-Paare, siehe Diagnose)."""
    from PIL import ImageDraw
    w, h = size
    if name == "gradient":
        img = Image.new("RGB", size)
        px = img.load()
        c1 = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        c2 = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        for y in range(h):
            for x in range(w):
                t = (x + y) / (w + h)
                px[x, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
        return img
    if name == "noise":
        img = Image.new("RGB", size)
        px = img.load()
        base = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        for y in range(h):
            for x in range(w):
                px[x, y] = tuple(min(255, max(0, base[i] + rng.randrange(-60, 60)))
                                 for i in range(3))
        return img
    img = Image.new("RGB", size, (rng.randrange(256), rng.randrange(256),
                                  rng.randrange(256)))
    d = ImageDraw.Draw(img)
    for _ in range(6):
        x0, y0 = rng.randrange(w), rng.randrange(h)
        x1 = min(w, x0 + rng.randrange(20, w))
        y1 = min(h, y0 + rng.randrange(20, h))
        col = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        if rng.random() < 0.5:
            d.ellipse([x0, y0, x1, y1], fill=col)
        else:
            d.rectangle([x0, y0, x1, y1], fill=col)
    return img


def generate_dataset(out_dir: str, n: int, groups: int, seed: int,
                     videos: int = 0) -> int:
    """n Bilder (+ videos Videos) in out_dir; gibt Dateianzahl zurück.

    Bilder: n in `groups` Gruppen (Original + byte-identische Kopien +
    resize95/bright/noise-Varianten), Rest als Einzelbilder.
    """
    os.makedirs(out_dir, exist_ok=True)
    rng = random.Random(seed)
    made = 0
    per_group = max(3, (n + groups - 1) // groups)
    idx = 0
    g = 0
    while made < n:
        if idx >= n:
            break
        motif = MOTIFS[(g + seed) % len(MOTIFS)]
        size = (rng.choice((160, 200, 240)), rng.choice((120, 160, 180)))
        base = _motif(motif, rng, size)
        copies = max(1, per_group // 3)
        plan: list[tuple[str, Image.Image]] = [("original", base)]
        for c in range(copies):
            plan.append((f"copy{c}", base))
        for v in range(max(0, per_group - 1 - copies)):
            kind = v % 4
            if kind == 0:
                w, h = base.size
                plan.append(("resize95", base.resize(
                    (max(2, int(w * 0.95)), max(2, int(h * 0.95))),
                    Image.LANCZOS)))
            elif kind == 1:
                plan.append(("bright_up", Image.eval(
                    base, lambda p: min(255, p + 5))))
            elif kind == 2:
                plan.append(("bright_down", Image.eval(
                    base, lambda p: max(0, p - 5))))
            else:
                plan.append(("noise", base))
        for (tag, im) in plan:
            if made >= n:
                break
            path = os.path.join(out_dir, f"g{g:03d}_{tag}_{made:05d}.png")
            im.save(path, format="PNG")
            made += 1
        g += 1
    # Einzelbilder (Rest)
    while made < n:
        motif = MOTIFS[(made + seed) % len(MOTIFS)]
        size = (rng.choice((120, 160, 200)), rng.choice((120, 160)))
        path = os.path.join(out_dir, f"single_{made:05d}.png")
        _motif(motif, rng, size).save(path, format="PNG")
        made += 1
    if videos:
        from app.core.config import AppConfig as _AC
        cfg = _AC.load(os.path.join(ROOT, "config", "app.json"))
        from scripts.generate_testset import make_videos
        make_videos(out_dir, videos, groups, cfg.ffmpeg_exe)
    return made


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--images", type=int, default=60000)
    ap.add_argument("--videos", type=int, default=0)
    ap.add_argument("--groups", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=os.path.join(ROOT, "perf"))
    ap.add_argument("--db-dir", default=os.path.join(ROOT, "perf_db"))
    ap.add_argument("--fresh", action="store_true",
                    help="Testdatensatz neu erzeugen")
    ap.add_argument("--skip-enum", action="store_true",
                    help="Resume: bestehende DB + Source/Job wiederverwenden, "
                         "Enumerate+stage_a+Phasen-Reset überspringen, nur "
                         "stage_bc/stage_d + Bilanz (für abgebrochene Sweeps)")
    a = ap.parse_args()

    os.makedirs(a.db_dir, exist_ok=True)
    db_path = os.path.join(a.db_dir, "app.db")
    if os.path.isfile(db_path) and not a.skip_enum:
        os.remove(db_path)

    # ------------------------------------------------------------ erzeugen
    if a.skip_enum:
        made = len([f for f in os.listdir(a.out)
                    if os.path.isfile(os.path.join(a.out, f))])
        print(f"DATENSATZ  {made} Dateien (vorhanden)")
    elif a.fresh or not os.path.isdir(a.out) or not os.listdir(a.out):
        t0 = time.perf_counter()
        made = generate_dataset(a.out, a.images, a.groups, a.seed, a.videos)
        t_gen = time.perf_counter() - t0
        print(f"DATENSATZ  {made} Dateien  {t_gen:,.1f}s "
              f"({made / max(t_gen, 1e-9):,.0f} Dateien/s)")
    else:
        made = len([f for f in os.listdir(a.out)
                    if os.path.isfile(os.path.join(a.out, f))])
        print(f"DATENSATZ  {made} Dateien (vorhanden)")

    # ------------------------------------------------------------ DB + Pipeline
    con = connect(db_path)
    run_migrations(con)
    repos = Repositories(con)
    config = AppConfig.load(os.path.join(ROOT, "config", "app.json"))

    phases: dict[str, float] = {}

    if a.skip_enum:
        src = repos.sources.list_all()[0]
        job_id = repos.jobs.list_recent(1)[0].id
        n_files_resume = con.execute(
            "SELECT COUNT(*) FROM media_files").fetchone()[0]
        print(f"RESUME    Source={src.id} Job={job_id} Files={n_files_resume}")
    else:
        src = attach_source(repos, "Perf", a.out)
        job_id = repos.jobs.create(src.id)
        src = repos.sources.get(src.id)

        t = time.perf_counter()
        res = walk_source(src, job_id, repos, config)
        phases["enumerate"] = time.perf_counter() - t
        print(f"ENUMERATE  found={res.found} new={res.new} changed={res.changed}"
              f" errors={res.errors} cancelled={res.cancelled}"
              f"  {phases['enumerate']:,.1f}s "
              f"({res.found / max(phases['enumerate'], 1e-9):,.0f} Dateien/s)")

        t = time.perf_counter()
        a_created = stage_a(repos, config, job_id=job_id)
        phases["stage_a"] = time.perf_counter() - t
        print(f"STAGE_A    Gruppen={len(a_created)}  {phases['stage_a']:,.1f}s")

    t = time.perf_counter()
    bc = stage_bc(repos, config, job_id=job_id)
    phases["stage_bc"] = time.perf_counter() - t
    print(f"STAGE_BC   {bc}  {phases['stage_bc']:,.1f}s")

    if config.ffmpeg_ok and a.videos:
        t = time.perf_counter()
        d = stage_d(repos, config, job_id=job_id)
        phases["stage_d"] = time.perf_counter() - t
        print(f"STAGE_D    {d}  {phases['stage_d']:,.1f}s")

    repos.jobs.set_status(job_id, ScanStatus.DONE, ScanPhase.GROUP)
    phases["total"] = sum(phases.values())

    # ------------------------------------------------------------ Bilanz
    db_size = os.path.getsize(db_path) if os.path.isfile(db_path) else 0
    cur = con.cursor()
    n_files = cur.execute("SELECT COUNT(*) FROM media_files").fetchone()[0]
    n_hashes = cur.execute("SELECT COUNT(*) FROM file_hashes").fetchone()[0]
    n_phashes = cur.execute("SELECT COUNT(*) FROM perceptual_hashes").fetchone()[0]
    n_bands = cur.execute("SELECT COUNT(*) FROM lsh_bands").fetchone()[0]
    n_groups = cur.execute("SELECT COUNT(*) FROM duplicate_groups").fetchone()[0]
    n_members = cur.execute("SELECT COUNT(*) FROM duplicate_members").fetchone()[0]
    by_cat = dict(cur.execute(
        "SELECT category, COUNT(*) FROM duplicate_groups"
        " GROUP BY category").fetchall())

    print("-" * 60)
    print(f"PIPELINE   gesamt {phases['total']:,.1f}s")
    for k, v in phases.items():
        if k != "total":
            print(f"  {k:<12} {v:,.1f}s")
    print(f"DB         {n_files} Dateien, {n_hashes} Hashes, {n_phashes} PHashes,"
          f" {n_bands} Bänder, {n_groups} Gruppen ({n_members} Mitglieder)")
    print(f"Kategorien {by_cat}")
    print(f"DB-Größe   {db_size / 1048576:,.1f} MiB")
    con.close()


if __name__ == "__main__":
    main()