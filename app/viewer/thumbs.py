# -*- coding: utf-8 -*-
"""Thumbnail- und Video-Vorschau-Dienst (Pillow + ffmpeg-Pipe).

Regeln:
- Originaldateien werden NUR gelesen (Pillow-Decode / ffmpeg-stdout-Pipe).
- Atomic Writes ausschließlich nach cache/ (thumb_path / video_preview_path):
  .tmp-Datei im Zielverzeichnis + os.replace — kein Teilbild, kein .tmp-Rest.
- Cache-Key = sha256(rel_path + size + mtime)[:32]; vorhandener, gültiger
  Cache-Eintrag ⇒ nur Pfad zurück (kein Re-Encode).
- Fehler (fehlende Datei, defektes Bild, ffmpeg-Fehler) ⇒ None (Best-Effort).
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from io import BytesIO

from PIL import Image, ImageOps

from app.core import video_cv
from app.core.config import AppConfig
from app.core.models import MediaFile
from app.core.paths import ApplicationPaths

PREVIEW_TIMEOUT_S = 60.0
JPEG_QUALITY = 85


def cache_key_for(media: MediaFile) -> str:
    """Stabiler Cache-Key aus (rel_path, size, mtime) — 32 Hex-Zeichen."""
    raw = f"{media.rel_path}|{media.size}|{media.mtime:.6f}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _atomic_jpeg(img: Image.Image, dest: str) -> None:
    """JPEG-Qualität 85 atomic schreiben: .tmp im Zielordner + os.replace."""
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    tmp = dest + ".tmp"
    try:
        img.save(tmp, "JPEG", quality=JPEG_QUALITY)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _decode_first_frame(path: str, ffmpeg_exe: str, px: int,
                        timeout: float = PREVIEW_TIMEOUT_S) -> bytes | None:
    """Erster Frame als MJPEG-Bytes über ffmpeg-Pipe (stdout, kein Deadlock:
    communicate liest PIPE vollständig mit Timeout)."""
    cmd = [ffmpeg_exe, "-hide_banner", "-loglevel", "error",
           "-i", path,
           "-vf", f"scale={px}:-2",
           "-frames:v", "1", "-an",
           "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    return proc.stdout


def make_thumbnail(media: MediaFile, paths: ApplicationPaths,
                   config: AppConfig) -> str | None:
    """256-px-JPEG-Thumbnail (Longest Side) für eine MediaFile erzeugen.

    Reihenfolge: vorhandener thumb_key → Cache-Datei? ⇒ Pfad zurück.
    Sonst Key berechnen; Cache-Datei vorhanden? ⇒ Pfad zurück (kein Re-Encode).
    Sonst Pillow-Decode (+EXIF-Orientierung) → thumbnail → RGB → JPEG.
    Gibt bei Erfolg den Zieldatei-Pfad zurück, sonst None.
    """
    px = int(config.get("thumbnail_px", 256) or 256)

    if media.thumb_key:
        cached = paths.thumb_path(media.thumb_key)
        if os.path.isfile(cached):
            return cached

    key = cache_key_for(media)
    dest = paths.thumb_path(key)
    if os.path.isfile(dest):
        return dest

    src = media.full_path
    if not src or not os.path.isfile(src):
        return None
    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((px, px), Image.BICUBIC)
            if im.mode != "RGB":
                im = im.convert("RGB")
            _atomic_jpeg(im, dest)
    except (OSError, ValueError):
        return None          # UnidentifiedImageError, defekte Datei, …
    return dest


def _cv_preview(src: str, dest: str, px: int) -> str | None:
    for frame in video_cv.frames(src, [0.0]):
        if frame is None:
            break
        img = Image.fromarray(frame)
        img.thumbnail((px, px), Image.BICUBIC)
        _atomic_jpeg(img, dest)
        return dest
    return None


def make_video_preview(media: MediaFile, paths: ApplicationPaths,
                       config: AppConfig, index: int = 0) -> str | None:
    """Vorschau-JPEG (video_preview_px) für eine MediaFile: Frame `index`
    (Default 0 = erster Frame) via ffmpeg-Pipe → JPEG nach cache/video_previews.

    Gleiche Cache-Regeln wie make_thumbnail. Bei fehlendem ffmpeg oder
    ffmpeg-Fehler ⇒ None.
    """
    px = int(config.get("video_preview_px", 512) or 512)
    key = cache_key_for(media)
    dest = paths.video_preview_path(key, index)
    if os.path.isfile(dest):
        return dest

    src = media.full_path
    if not src or not os.path.isfile(src):
        return None
    if not config.ffmpeg_ok:
        return _cv_preview(src, dest, px)

    data = _decode_first_frame(src, config.ffmpeg_exe, px)
    if not data:
        return None
    try:
        with Image.open(BytesIO(data)) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode != "RGB":
                im = im.convert("RGB")
            _atomic_jpeg(im, dest)
    except (OSError, ValueError):
        return None
    return dest