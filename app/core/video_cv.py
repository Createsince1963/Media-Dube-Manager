# -*- coding: utf-8 -*-
"""OpenCV fallback for video probing/decoding when ffmpeg/ffprobe are missing."""
from __future__ import annotations

try:
    import cv2
except ImportError:  # pragma: no cover - depends on the installation
    cv2 = None


def available() -> bool:
    return cv2 is not None


def probe(path: str) -> dict:
    """Same shape as video_fp.ffprobe_json; empty dict on failure."""
    if cv2 is None:
        return {}
    cap = cv2.VideoCapture(path)
    try:
        if not cap.isOpened():
            return {}
        fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
        return {
            "duration": frames / fps if fps > 0 and frames > 0 else 0.0,
            "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
            "codec": "",
        }
    finally:
        cap.release()


def frames(path: str, times: list[float]):
    """Yield one RGB array (or None) per requested time in seconds."""
    if cv2 is None:
        return
    cap = cv2.VideoCapture(path)
    try:
        if not cap.isOpened():
            return
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            yield cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if ok else None
    finally:
        cap.release()


def resized(frame, width: int, height: int):
    return cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
