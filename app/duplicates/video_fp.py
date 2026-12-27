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

from app.core import video_cv
from app.core.config import AppConfig
from app.core.models import (DuplicateCategory, MediaKind, ScanStatus,
                             ScanPhase)
from app.database.repositories import Repositories
from app.duplicates.groups import sync_groups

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
    if not ffprobe_exe:
        return video_cv.probe(path)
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
    """dHash of N frames spread evenly over the whole video.

    One seek per sample: independent of the frame rate, and no frames are
    duplicated by the muxer. Frames are scaled to a fixed width x width
    square, so the byte size does not depend on the aspect ratio.
    """
    count = max(1, n_samples)
    times = ([(i + 0.5) * duration / count for i in range(count)]
             if duration > 0 else [0.0])
    frame_bytes = width * width * 3
    out: list[int] = []
    if not ffmpeg_exe:                      # OpenCV fallback
        for frame in video_cv.frames(path, times):
            if frame is None:
                if out:
                    out.append(out[-1])
                continue
            out.append(_dhash_array(video_cv.resized(frame, width, width)))
        return out if len(out) * 2 >= len(times) else []
    for t in times:
        cmd = [ffmpeg_exe, "-v", "error", "-ss", f"{t:.3f}", "-i", path,
               "-frames:v", "1", "-vf", f"scale={width}:{width}",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=60,
                                  stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if proc.returncode != 0:
            return []
        if len(proc.stdout) < frame_bytes:
            if out:           # past the last frame (low frame rate)
                out.append(out[-1])
            continue
        frame = np.frombuffer(proc.stdout[:frame_bytes], dtype=np.uint8)
        out.append(_dhash_array(frame.reshape(width, width, 3)))
    # too few samples is not a usable fingerprint
    return out if len(out) * 2 >= len(times) else []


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
    clusters = []
    evaluated: set[int] = set()
    seen = 0
    backend = "ff" if config.ffmpeg_ok else "cv"
    cache_key = f"vfp:{backend}:{n_samples}"
    for i, (key, members) in enumerate(sorted(buckets.items())):
        if len(members) < 2:            # nothing to compare with, no decoding
            seen += len(members)
            continue
        if job_id is not None and i % _CANCEL_EVERY == 0:
            job = repos.jobs.get(job_id)
            if job and job.cancel_requested:
                repos.jobs.set_status(job_id, ScanStatus.CANCELLED,
                                      ScanPhase.VIDEO)
                return {"probed": probed, "hashed": hashed,
                        "groups_d": 0, "errors": errors,
                        "cancelled": True}
        fps: dict[int, VideoFingerprint] = {}
        for m in members:
            seen += 1
            repos.jobs.tick("video", seen, len(videos))
            job = repos.jobs.get(job_id) if job_id is not None else None
            if job and job.cancel_requested:
                repos.jobs.set_status(job_id, ScanStatus.CANCELLED,
                                      ScanPhase.VIDEO)
                return {"probed": probed, "hashed": hashed, "groups_d": 0,
                        "errors": errors, "cancelled": True}
            info = _probe_cached(m, repos, config)
            if not info:
                errors += 1
                continue
            probed += 1
            cached = repos.media.get_meta(m.id, cache_key)
            hashes = VideoFingerprint.from_hex(cached).hashes if cached else \
                frame_hashes(m.full_path,
                                  config.ffmpeg_exe if config.ffmpeg_ok else "",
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
            if not cached:
                repos.media.set_meta(m.id, cache_key, fp.to_hex())
            evaluated.add(m.id)
            if on_progress is not None:
                on_progress(hashed, len(todo) or 1)
        # gleiche Frame-Hash-Folge → Gruppe D
        by_fp: dict[str, list] = {}
        for m in members:
            fp = fps.get(m.id)
            if fp is not None:
                by_fp.setdefault(fp.to_hex(), []).append(m)
        for _hex, group in by_fp.items():
            if len(group) >= 2:
                clusters.append((DuplicateCategory.D_VIDEO, _hex,
                                 [m.id for m in group]))
    created = sync_groups(repos, clusters, {DuplicateCategory.D_VIDEO},
                          evaluated)
    return {"probed": probed, "hashed": hashed, "groups_d": len(created),
            "errors": errors}


def _probe_cached(m, repos: Repositories, config: AppConfig) -> dict:
    """ffprobe-Ergebnis; setzt width/height/duration_s in media_files."""
    if m.width > 0 and m.duration_s > 0:      # reset when the file changes
        return {"width": m.width, "height": m.height,
                "duration": m.duration_s, "codec": ""}
    info = ffprobe_json(m.full_path,
                        config.ffprobe_exe if config.ffmpeg_ok else "")
    if not info or (info["width"] == 0 and info["duration"] == 0.0):
        return {}
    repos.media.set_av(m.id, info["width"], info["height"],
                       info["duration"])
    return info