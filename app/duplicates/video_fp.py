# -*- coding: utf-8 -*-
"""Stage D — Video-Fingerprints (ffprobe + ffmpeg rawvideo-Pipes).

Ablauf:
  1. ffprobe_json: Subprocess (Argument-LISTE, nie Shell), JSON →
     duration, width, height, codec.
  2. frame_hashes: ffmpeg dekodiert, skaliert auf width:-2, liefert N
     gleichmäßig über die Dauer verteilte Frames als rawvideo-Pipe →
     pro Frame dHash 64 Bit.
  3. Bucket: (Auflösklasse = width//16, Dauer ± video_duration_tolerance).
     Nur Bucket-Kandidaten erhalten Frame-Fingerprints; Hamming über alle
     Samples → Kategorie-D-Gruppe (gleiche Gruppen = gleiche Inhaltsspur).

VideoFingerprint serialisiert die Frame-Hashes als Hex-Liste (fingerprint-
Spalte der DuplicateGroup; video_fingerprints-Tabelle folgt dem Schema,
Persistenz erfolgt hier über duplicate_groups).
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from app.core.config import AppConfig
from app.core.models import (DuplicateCategory, MediaKind, ScanStatus,
                             ScanPhase)
from app.database.repositories import Repositories
from app.duplicates.scoring import select_original

_CANCEL_EVERY = 8           # Videos zwischen Cancel-Prüfungen (teuer)


@dataclass
class VideoFingerprint:
    """Metadaten + geordnete Frame-Hashes eines Videos."""
    duration: float = 0.0
    width: int = 0
    height: int = 0
    codec: str = ""
    hashes: list[int] = field(default_factory=list)

    def to_hex(self) -> str:
        return ",".join(f"{h:016x}" for h in self.hashes)

    @classmethod
    def from_hex(cls, text: str, duration: float = 0.0, width: int = 0,
                 height: int = 0, codec: str = "") -> "VideoFingerprint":
        hs = [int(x, 16) for x in text.split(",") if x.strip()]
        return cls(duration, width, height, codec, hs)


# ------------------------------------------------------------------ ffprobe
def ffprobe_json(path: str, ffprobe_exe: str, timeout: int = 30) -> dict:
    """ffprobe → dict mit duration/width/height/codec (erster Video-Stream).

    Subprocess immer als Argument-Liste. Bei Fehler (exit≠0, JSON kaputt)
    → leeres dict.
    """
    cmd = [ffprobe_exe, "-v", "error",
           "-select_streams", "v:0",
           "-show_entries", "stream=width,height,codec_name,duration",
           "-show_entries", "format=duration",
           "-of", "json", path]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if proc.returncode != 0:
        return {}
    try:
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return {}
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    duration = 0.0
    for cand in (stream.get("duration"), fmt.get("duration")):
        try:
            if cand is not None:
                duration = float(cand)
                break
        except (TypeError, ValueError):
            continue
    return {
        "duration": duration,
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "codec": str(stream.get("codec_name") or ""),
    }


# ------------------------------------------------------------------ Frames
def _dhash_array(frame: np.ndarray) -> int:
    """dHash eines rawvideo-Arrays (H×W×3 uint8, rgb24) — MSB-first.

    Graustufen → auf 9×8 herunterskalieren (Mittelung über Blöcke) →
    horizontaler Gradient.
    """
    g = frame.mean(axis=2)
    if g.shape[0] < 8 or g.shape[1] < 9:
        return 0
    small = _resize_9x8(g)
    grad = small[:, 1:] > small[:, :-1]
    value = 0
    for b in grad.flatten():
        value = (value << 1) | int(b)
    return value


def _resize_9x8(g: np.ndarray) -> np.ndarray:
    """Blockmittelung eines H×W-Grau-Arrays auf 8×9 (numpy-only)."""
    h, w = g.shape
    bh, bw = h / 8.0, w / 9.0
    small = np.zeros((8, 9), dtype=np.float64)
    for y in range(8):
        y0, y1 = int(y * bh), max(int((y + 1) * bh), int(y * bh) + 1)
        for x in range(9):
            x0, x1 = int(x * bw), max(int((x + 1) * bw), int(x * bw) + 1)
            small[y, x] = g[y0:y1, x0:x1].mean()
    return small


def frame_hashes(path: str, ffmpeg_exe: str, n_samples: int,
                 duration: float = 0.0, width: int = 32) -> list[int]:
    """N gleichmäßig über die Dauer verteilte Frames → dHash je Frame.

    ffmpeg: ``select`` auf die N gleichmäßigen Frame-Indizes (duration-
    bekannt) + ``scale=width:-2`` + rawvideo-Pipe (rgb24). Fallback ohne
    Dauer: fps-Filter mit n/duration≈1 Hz. Subprocess als Argument-Liste.
    """
    if duration > 0 and n_samples > 0:
        # Expressions mit '+' verknüpfen: select-Filter darf keine
        # Zeilenumbrüche enthalten (Windows-Subprocess-Args werden nicht
        # gecleaned — 'eq(n,0),\r\n...' → "Invalid chars").
        idx = "+".join(
            f"eq(n\\,{int(round(i * (duration * 25) / max(1, n_samples)))})"
            for i in range(n_samples))
        sel = f"select='{idx}',scale={width}:-2"
    else:
        sel = f"fps=1,scale={width}:-2"
    cmd = [ffmpeg_exe, "-v", "error", "-i", path,
           "-vf", sel, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    timeout = 60 + max(1, n_samples) * 5
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0 or not proc.stdout:
        return []
    frame_bytes = width * (width // 2) * 3
    if frame_bytes <= 0:
        return []
    raw = proc.stdout
    out: list[int] = []
    for off in range(0, len(raw) - frame_bytes + 1, frame_bytes):
        chunk = raw[off:off + frame_bytes]
        arr = np.frombuffer(chunk, dtype=np.uint8).reshape(width, width // 2, 3)
        out.append(_dhash_array(arr))
    return out[:n_samples] if n_samples else out


# ------------------------------------------------------------------ Stage D
def resolution_class(width: int) -> int:
    """Auflösklasse: 16-px-Raster (320x240 → 20)."""
    return (width + 15) // 16


def bucket_key(width: int, duration: float, tolerance: float) -> tuple:
    """Bucket-Schlüssel: (Auflösklasse, Dauer quantisiert auf Toleranz)."""
    if duration <= 0:
        return (resolution_class(width), 0)
    step = max(tolerance, 1e-6)
    return (resolution_class(width), round(duration / step))


def stage_d(repos: Repositories, config: AppConfig,
            job_id: int | None = None,
            on_progress=None) -> dict[str, int]:
    """Stufe D: Videos bucketen → Frame-Fingerprints → Kategorie D.

    Pro Bucket: je Video ffprobe (Metadaten → media_files) + Frame-Hashes.
    Zwei Videos im selben Bucket mit gleicher Frame-Hash-Folge (Hamming
    0 je Sample, identische Liste) → DuplicateGroup Kategorie D.

    Summary: {probed, hashed, groups_d, errors}.
    """
    n_samples = int(config.get("video_frame_samples", 12))
    tolerance = float(config.get("video_duration_tolerance", 0.02))

    if job_id is not None:
        repos.jobs.set_status(job_id, ScanStatus.RUNNING, ScanPhase.VIDEO)

    probed = hashed = errors = 0
    sources_by_id = {s.id: s for s in repos.sources.list_all()}

    videos = list(repos.media.iter_all(kind=MediaKind.VIDEO, only_present=True))
    # Bereits gefingerprintete (duration>0 + Metadaten gesetzt) überspringen.
    todo = [m for m in videos if m.duration_s <= 0 or not m.full_path]

    # ------------------------------------------------------------ bucketen
    buckets: dict[tuple, list] = {}
    for m in videos:
        info = _probe_cached(m, repos, config)
        if not info:
            repos.errors.add(m.id, m.full_path, "video",
                             "ffprobe fehlgeschlagen (Metadaten)",
                             "probe_failed")
            errors += 1
            continue
        key = bucket_key(info["width"], info["duration"], tolerance)
        buckets.setdefault(key, []).append(m)

    # ------------------------------------------------------------ fingerprint
    groups_d = 0
    for i, (key, members) in enumerate(sorted(buckets.items())):
        if job_id is not None and i % _CANCEL_EVERY == 0:
            job = repos.jobs.get(job_id)
            if job and job.cancel_requested:
                repos.jobs.set_status(job_id, ScanStatus.CANCELLED,
                                      ScanPhase.VIDEO)
                return {"probed": probed, "hashed": hashed,
                        "groups_d": groups_d, "errors": errors,
                        "cancelled": True}
        fps: dict[int, VideoFingerprint] = {}
        for m in members:
            info = _probe_cached(m, repos, config)
            if not info:
                errors += 1
                continue
            probed += 1
            hashes = frame_hashes(m.full_path, config.ffmpeg_exe,
                                  n_samples, info["duration"])
            if not hashes:
                repos.errors.add(m.id, m.full_path, "video",
                                 "frame_hashes leer (Dekodierung)",
                                 "decode_failed")
                errors += 1
                continue
            fp = VideoFingerprint(info["duration"], info["width"],
                                  info["height"], info["codec"], hashes)
            hashed += 1
            fps[m.id] = fp
            if on_progress is not None:
                on_progress(hashed, len(todo) or 1)
        # gleiche Frame-Hash-Folge → Gruppe D
        by_fp: dict[str, list] = {}
        for m in members:
            fp = fps.get(m.id)
            if fp is not None:
                by_fp.setdefault(fp.to_hex(), []).append(m)
        for _hex, group in by_fp.items():
            if len(group) < 2:
                continue
            original = select_original(group, sources_by_id)
            repos.groups.create(DuplicateCategory.D_VIDEO, _hex,
                                [m.id for m in group],
                                original_file_id=original)
            groups_d += 1
    return {"probed": probed, "hashed": hashed, "groups_d": groups_d,
            "errors": errors}


def _probe_cached(m, repos: Repositories, config: AppConfig) -> dict:
    """ffprobe-Ergebnis; setzt width/height/duration_s in media_files."""
    info = ffprobe_json(m.full_path, config.ffprobe_exe)
    if not info or (info["width"] == 0 and info["duration"] == 0.0):
        return {}
    repos.media.set_av(m.id, info["width"], info["height"],
                       info["duration"])
    return info