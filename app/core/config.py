# -*- coding: utf-8 -*-
"""Anwendungskonfiguration (config/app.json).

Enthält: FFmpeg-Verzeichnis, Scan-/Analysis-Defaults, Schwellen, KI-Einstellungen.
Werte können zur Laufzeit aus application_settings (DB) überstimmt werden.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Any

from app.core import video_cv

DEFAULT_FFMPEG_CANDIDATES = (
    r"C:\Users\mail\AI_Coworker_Claude\Tools_Central\Media\ffmpeg\bin",
    r"D:\@AI Tools\@Runtime\Tools\ffmpeg\bin",
    r"C:\Users\mail\AI_Coworker_Claude\Tools_Central\ffmpeg\bin",
    r"C:\ffmpeg\bin",
)

DEFAULTS: dict[str, Any] = {
    "ffmpeg_dir": "",
    "image_exts": [".jpg", ".jpeg", ".png"],
    "video_exts": [".mp4", ".mts"],
    "hash_block_mib": 4,
    "workers": 4,
    "batch_size": 500,
    "identical_max_hamming": 5,
    "similar_max_hamming": 10,
    "video_frame_samples": 12,
    "video_duration_tolerance": 0.02,
    "bucket_limit": 50,
    "thumbnail_px": 256,
    "video_preview_px": 512,
    "db_busy_timeout_ms": 5000,
    "ai": {
        "enabled": False,
        "base_url": "http://127.0.0.1:8080",
        "model": "",
        "timeout_s": 60,
        "supports_vision": True,
    },
    "theme": "dark",
    "language": "de",
}


@dataclass
class AppConfig:
    values: dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS))
    path: str = ""

    # ------------------------------------------------------------- laden
    @classmethod
    def load(cls, path: str) -> "AppConfig":
        values = dict(DEFAULTS)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    for k, v in loaded.items():
                        if k == "ai" and isinstance(v, dict):
                            values["ai"] = {**DEFAULTS["ai"], **v}
                        else:
                            values[k] = v
            except (OSError, json.JSONDecodeError):
                pass
        cfg = cls(values=values, path=path)
        if not cfg.ffmpeg_ok:
            cfg.ffmpeg_dir = _find_ffmpeg()
        return cfg

    def save(self) -> None:
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.values, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    # ------------------------------------------------------------- Zugriff
    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        self.values[key] = value

    def as_dict(self) -> dict[str, Any]:
        return dict(self.values)

    # ------------------------------------------------------------- Ableitungen
    @property
    def ffmpeg_dir(self) -> str:
        return self.get("ffmpeg_dir") or ""

    @ffmpeg_dir.setter
    def ffmpeg_dir(self, value: str) -> None:
        if value:
            self.values["ffmpeg_dir"] = value

    @property
    def ffprobe_exe(self) -> str:
        d = self.ffmpeg_dir
        return os.path.join(d, "ffprobe.exe") if d else "ffprobe"

    @property
    def ffmpeg_exe(self) -> str:
        d = self.ffmpeg_dir
        return os.path.join(d, "ffmpeg.exe") if d else "ffmpeg"

    @property
    def ffmpeg_ok(self) -> bool:
        return bool(self.ffmpeg_dir) and os.path.isfile(self.ffprobe_exe)

    @property
    def video_ok(self) -> bool:
        """Videos can be analysed with ffmpeg or with the OpenCV fallback."""
        return self.ffmpeg_ok or video_cv.available()

    @property
    def ai(self) -> dict[str, Any]:
        return dict(self.get("ai") or DEFAULTS["ai"])


def _find_ffmpeg() -> str:
    """FFmpeg-Verzeichnis finden: Config, PATH, bekannte Fundorte."""
    from shutil import which

    p = which("ffprobe")
    if p:
        return os.path.dirname(p)
    for cand in DEFAULT_FFMPEG_CANDIDATES:
        if os.path.isfile(os.path.join(cand, "ffprobe.exe")):
            return cand
    return ""