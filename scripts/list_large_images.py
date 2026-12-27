"""List images above Pillow's warning limit. Read-only: database and pictures stay unchanged."""
from __future__ import annotations

import csv
import sqlite3
import warnings
from pathlib import Path

from PIL import Image

LIMIT = 89_478_485  # pixels
ROOT = Path(__file__).resolve().parents[1]

Image.MAX_IMAGE_PIXELS = None
warnings.filterwarnings("ignore")

con = sqlite3.connect(f"{(ROOT / 'data' / 'app.db').as_uri()}?mode=ro", uri=True)
paths = [row[0] for row in con.execute("SELECT full_path FROM media_files WHERE kind='image'")]
con.close()

large, unreadable = [], 0
for number, path in enumerate(paths, 1):
    if number % 1000 == 0:
        print(f"{number} / {len(paths)}", flush=True)
    try:
        with Image.open(path) as image:  # header only
            width, height = image.size
    except Exception:  # noqa: BLE001 - missing or broken file
        unreadable += 1
        continue
    if width * height > LIMIT:
        large.append((round(width * height / 1e6, 1), width, height, path))

large.sort(reverse=True)
out = ROOT / "logs" / "large_images.csv"
out.parent.mkdir(exist_ok=True)
with out.open("w", newline="", encoding="utf-8-sig") as handle:
    writer = csv.writer(handle, delimiter=";")
    writer.writerow(["megapixel", "width", "height", "path"])
    writer.writerows(large)

print(f"\n{len(large)} Bilder über 89 Megapixel, {unreadable} nicht lesbar")
for row in large[:10]:
    print(f"{row[0]} MP  {row[1]} x {row[2]}  {row[3]}")
print(f"Liste: {out}")
