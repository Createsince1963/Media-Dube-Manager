# -*- coding: utf-8 -*-
"""generate_testset.py — synthetischer Testdatensatz (Bilder + Videos).

Aufruf vom Projektstamm:
    python scripts/generate_testset.py --out DIR --images 24 --videos 4 \
        --groups 4 --seed 42

Bilder (Pillow, deterministisch per Seed):
  pro Gruppe: Original + byte-identische Kopien + Variationen
  (resize 95 %, JPEG-Qualität 70, leichtes Rauschen, Helligkeit ±5).
  Motive mit ECHTEM Kontrast (keine flachen Farbfelder — sonst fallen
  alle phash-Bits zusammen und stage B/C erzeugt Spuriengruppen):
  Schachbrett-Muster, strong Noise (Vollbereich), Kreise/Balken mit
  hohem Kontrast, diagonale Streifen.

Videos (ffmpeg lavfi testsrc2):
  -f lavfi -i testsrc2=size=320x240:rate=10 -t 2 → .mp4 (H.264);
  pro Gruppe zusätzlich .mts (MPEG-TS, H.264) — gleiche Pixel, anderer Container.

Duplikat-Kopien sind byte-identisch (Kategorie A / D).
"""
from __future__ import annotations

import argparse
import copy
import os
import random
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image, ImageDraw  # noqa: E402


# ------------------------------------------------------------------ Motive
def _motif_checkerboard(rng: random.Random, size: tuple[int, int]) -> Image.Image:
    """Hartes Schachbrett — maximale phash-Struktur (hoher Kontrast).

    Zellen 8 px + Rauschen ±20: feine Struktur überlebt den 32×32-Downsample
    und gibt Transformationen (resize/JPEG/Brightness) echte Hamming-Bits.
    """
    img = Image.new("RGB", size)
    px = img.load()
    w, h = size
    cell = 8
    c1 = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
    c2 = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
    for y in range(h):
        for x in range(w):
            v = c1 if ((x // cell) + (y // cell)) % 2 == 0 else c2
            px[x, y] = tuple(min(255, max(0, c + rng.randrange(-20, 20)))
                             for c in v)
    return img


def _motif_noise(rng: random.Random, size: tuple[int, int]) -> Image.Image:
    """Vollbereichs-Rauschen — starke DFT-Energie über alle Frequenzen."""
    img = Image.new("RGB", size)
    px = img.load()
    w, h = size
    for y in range(h):
        for x in range(w):
            px[x, y] = (rng.randrange(256), rng.randrange(256),
                        rng.randrange(256))
    return img


def _motif_shapes(rng: random.Random, size: tuple[int, int]) -> Image.Image:
    """Rauschen mit diagonaler Helligkeitsmodulation — hochfrequente
    Energie + periodische Struktur.

    Reines Figuren-Motiv (Kreise/Balken) war beim 32×32-Downsample
    transformationsblind (D=0 für alle Varianten): die DCT-Signatur
    strukturierten Motivs hat eine Lücke um den Schwellwert, die
    Transformationen (resize/JPEG/Brightness) verschieben alle
    Koeffizienten gleich. Rauschen + Modulation gibt es in jedes
    Frequenzband und macht Transformationen messbar.
    """
    img = Image.new("RGB", size)
    px = img.load()
    w, h = size
    period = rng.choice((8, 12, 16))
    base = rng.randrange(40, 90)
    for y in range(h):
        for x in range(w):
            mod = 60 * (((x + y) // period) % 2)
            v = min(255, max(0, base + mod + rng.randrange(-70, 70)))
            px[x, y] = (v, min(255, max(0, v + rng.randrange(-30, 30))),
                        min(255, max(0, v + rng.randrange(-30, 30))))
    return img


def _motif_streifen(rng: random.Random, size: tuple[int, int]) -> Image.Image:
    """Diagonale Streifen — periodische Struktur mit klarem Peak.

    Periode 8 px + Rauschen ±20 (analog Schachbrett).
    """
    img = Image.new("RGB", size)
    px = img.load()
    w, h = size
    period = 8
    c1 = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
    c2 = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
    for y in range(h):
        for x in range(w):
            v = c1 if ((x + y) // period) % 2 == 0 else c2
            px[x, y] = tuple(min(255, max(0, c + rng.randrange(-20, 20)))
                             for c in v)
    return img


_MOTIFS = (_motif_checkerboard, _motif_noise, _motif_shapes, _motif_streifen)


def _resize_95(img: Image.Image) -> Image.Image:
    w, h = img.size
    return img.resize((max(2, int(w * 0.95)), max(2, int(h * 0.95))),
                      Image.LANCZOS)


def _jpeg_q70(img: Image.Image, path: str) -> None:
    img.save(path, format="JPEG", quality=70)


def _add_noise(img: Image.Image, rng: random.Random) -> Image.Image:
    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    out = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    px = out.load()
    w, h = out.size
    for y in range(h):
        for x in range(w):
            px[x, y] = tuple(min(255, max(0, px[x, y][i]
                                             + rng.randrange(-12, 12)))
                             for i in range(3))
    return out


def _brightness(img: Image.Image, delta: int) -> Image.Image:
    px = img.load()
    w, h = img.size
    for y in range(h):
        for x in range(w):
            px[x, y] = tuple(min(255, max(0, px[x, y][i] + delta))
                             for i in range(3))
    return img


# ------------------------------------------------------------------ Bilder
def make_images(out_dir: str, n: int, groups: int,
                seed: int) -> list[str]:
    """n Bilder in ``groups`` Gruppen; Rest als Einzelbilder."""
    os.makedirs(out_dir, exist_ok=True)
    rng = random.Random(seed)
    made: list[str] = []
    per_group = max(3, (n + groups - 1) // groups)
    idx = 0
    for g in range(groups):
        if idx >= n:
            break
        motif = _MOTIFS[(g + seed) % len(_MOTIFS)]
        # Nicht-potenz-zahlige Dimensionen: 240×120 o.ä. würde den
        # 32×32-Downsample auf ein multiples Gitter zwingen —
        # Transformationen (resize95) würden dann dieselben Bits liefern.
        size = (rng.choice((197, 233, 211)), rng.choice((117, 131, 149)))
        base = motif(rng, size)
        copies = max(1, per_group // 3)
        plan: list[tuple[str, Image.Image]] = [("original", base)]
        for c in range(copies):
            plan.append((f"copy{c}", copy.copy(base)))  # byte-identisch
        # base_ref bleibt unmanipuliert: _brightness/_add_noise arbeiten teils
        # in place — sonst kippt jede Variante den Gruppen-Base-Puffer.
        base_ref = copy.copy(base)
        for v in range(max(0, per_group - 1 - copies)):
            kind = v % 4
            if kind == 0:
                plan.append(("resize95", _resize_95(base_ref)))
            elif kind == 1:
                plan.append(("bright_up", _brightness(copy.copy(base_ref), 5)))
            elif kind == 2:
                plan.append(("bright_down",
                             _brightness(copy.copy(base_ref), -5)))
            else:
                plan.append(("noise", _add_noise(copy.copy(base_ref), rng)))
        for (tag, im) in plan:
            if idx >= n:
                break
            path = os.path.join(out_dir, f"g{g:03d}_{tag}_{idx:04d}.png")
            im.save(path, format="PNG")
            made.append(path)
            idx += 1
        # JPEG-Variante (Recompression) der Gruppe
        if idx < n and plan:
            path = os.path.join(out_dir, f"g{g:03d}_jpeg70_{idx:04d}.jpg")
            _jpeg_q70(plan[0][1], path)
            made.append(path)
            idx += 1
    # Einzelbilder (Rest)
    while idx < n:
        motif = _MOTIFS[(idx + seed) % len(_MOTIFS)]
        size = (rng.choice((197, 233, 211)), rng.choice((117, 131, 149)))
        im = motif(rng, size)
        name = f"single_{idx:04d}.png"
        path = os.path.join(out_dir, name)
        im.save(path, format="PNG")
        made.append(path)
        idx += 1
    return made


# ------------------------------------------------------------------ Videos
def _find_ffmpeg(config_dir: str) -> str:
    from app.core.config import AppConfig
    cfg = AppConfig.load(os.path.join(config_dir, "app.json"))
    return cfg.ffmpeg_exe


def make_videos(out_dir: str, n: int, groups: int, ffmpeg_exe: str) -> list[str]:
    """n Videos; pro Gruppe: .mp4 + .mts (gleiche testsrc2-Quelle)."""
    os.makedirs(out_dir, exist_ok=True)
    made: list[str] = []
    count = 0
    g = 0
    base = "testsrc2=size=320x240:rate=10"
    while count < n:
        mp4 = os.path.join(out_dir, f"v{g:03d}.mp4")
        cmd = [ffmpeg_exe, "-v", "error", "-y",
               "-f", "lavfi", "-i", base,
               "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", mp4]
        subprocess.run(cmd, capture_output=True, timeout=120)
        if os.path.isfile(mp4):
            made.append(mp4)
            count += 1
        mts = os.path.join(out_dir, f"v{g:03d}.mts")
        cmd = [ffmpeg_exe, "-v", "error", "-y",
               "-f", "lavfi", "-i", base,
               "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-f", "mpegts", mts]
        subprocess.run(cmd, capture_output=True, timeout=120)
        if os.path.isfile(mts):
            made.append(mts)
            count += 1
        g += 1
    return made


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="Zielverzeichnis")
    ap.add_argument("--images", type=int, default=24)
    ap.add_argument("--videos", type=int, default=4)
    ap.add_argument("--groups", type=int, default=4)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ffmpeg_exe = _find_ffmpeg(root)

    imgs = make_images(a.out, a.images, a.groups, a.seed)
    print(f"Bilder: {len(imgs)} → {a.out}")
    if a.videos and ffmpeg_exe:
        vids = make_videos(a.out, a.videos, a.groups, ffmpeg_exe)
        print(f"Videos: {len(vids)} → {a.out}")
    else:
        print("Videos übersprungen (ffmpeg nicht gefunden oder --videos 0)")


if __name__ == "__main__":
    main()