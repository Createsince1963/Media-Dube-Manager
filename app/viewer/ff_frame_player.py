# -*- coding: utf-8 -*-
"""FFmpegFramePlayer — Fallback-Videodecoder über ffmpeg-Subprocess.

Einsatz: QtMultimedia (Media Foundation) dekodiert z. B. MTS/AVCHD nicht
zuverlässig → Frame-weise Wiedergabe über ffmpeg rawvideo-Pipe.

Aufbau:
- `_decode_frame(...)`: reine Helper-Funktion (testbar ohne Window): ein Frame
  als rgb24-Bytes via ffmpeg-Pipe, `-ss` VOR `-i` (Schnell-Sekunde),
  `-frames:v 1`, communicate() liest den PIPE-Puffer vollständig (kein
  Deadlock bei großem Bild) + Timeout.
- `probe_video(...)`: ffprobe-JSON → Auflösung, fps, Dauer, Frame-Anzahl.
- `_FrameThread(QThread)`: Decode-Queue mit LRU-Cache (16 Frames).
- `FFmpegFramePlayer(QWidget)`: open()/play()/pause()/seek_frame(i),
  Signal frame_pixmap(QPixmap).

Nur-Lese-Regel: Originaldatei ausschließlich über ffmpeg-stdin/Pipe;
geschrieben wird nirgends (reiner Viewer).
"""
from __future__ import annotations

import json
import queue
import subprocess
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QPushButton, QHBoxLayout, QVBoxLayout, QWidget

from app.core.config import AppConfig

CACHE_LIMIT = 16
DECODE_TIMEOUT_S = 30.0
PROBE_TIMEOUT_S = 15.0


@dataclass
class VideoInfo:
    """Metadaten eines Videos (aus ffprobe)."""
    width: int
    height: int
    fps: float
    duration_s: float
    frame_count: int
    raw: dict | None = None


def _parse_rate(value: str) -> float:
    """"30000/1001" → float; fehlertolerant."""
    if not value or value == "0/0":
        return 0.0
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            den_f = float(den)
            return float(num) / den_f if den_f else 0.0
        return float(value)
    except ValueError:
        return 0.0


def probe_video(path: str, ffprobe_exe: str,
                timeout: float = PROBE_TIMEOUT_S) -> VideoInfo | None:
    """ffprobe-JSON → VideoInfo. None bei Fehler/leeren Streams."""
    cmd = [ffprobe_exe, "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=width,height,avg_frame_rate,nb_frames",
           "-show_entries", "format=duration",
           "-of", "json", path]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return None
    streams = data.get("streams") or []
    if not streams:
        return None
    st = streams[0]
    width = int(st.get("width") or 0)
    height = int(st.get("height") or 0)
    fps = _parse_rate(st.get("avg_frame_rate", ""))
    duration_s = 0.0
    try:
        duration_s = float((data.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        duration_s = 0.0
    nb = int(st.get("nb_frames") or 0)
    if not nb and fps and duration_s:
        nb = round(duration_s * fps)
    return VideoInfo(width=width, height=height, fps=fps,
                     duration_s=duration_s, frame_count=nb, raw=data)


def scaled_dims(info: VideoInfo, scale_px: int | None) -> tuple[int, int]:
    """Ziel-(Breite, Höhe) für scale_px (gerade Höhe, Seitenverhältnis)."""
    if not scale_px or scale_px <= 0 or not info.width:
        return info.width, info.height
    if info.width <= scale_px:
        return info.width, info.height
    h = round(info.height * scale_px / info.width)
    h += h % 2  # yuv420p/tv-Verträglichkeit
    return scale_px, max(2, h)


def _decode_frame(path: str, index: int, fps: float, ffmpeg_exe: str,
                  width: int, height: int, scale_px: int | None = None,
                  timeout: float = DECODE_TIMEOUT_S) -> bytes | None:
    """Frame `index` als rgb24-Rohbytes via ffmpeg-Pipe (Helfer, kein Widget).

    Position: -ss (index/fps) VOR -i (Schnell-Sekunde + Keyframe-Suche).
    stdout kann groß sein (640×480×3 ≈ 0,9 MiB) → communicate() liest
    den PIPE-Puffer vollständig mit Timeout (kein Deadlock).
    """
    tw, th = scaled_dims(VideoInfo(width, height, fps, 0.0, 0), scale_px)
    if tw <= 0 or th <= 0:
        return None
    t = max(0.0, index / fps) if fps > 0 else 0.0
    cmd = [ffmpeg_exe, "-hide_banner", "-loglevel", "error",
           "-ss", f"{t:.6f}", "-i", path,
           "-vf", f"scale={tw}:{th}",
           "-frames:v", "1", "-an",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    data = proc.stdout
    expect = tw * th * 3
    if len(data) < expect:
        return None
    return data[:expect]


def frame_to_pixmap(data: bytes, width: int, height: int) -> QPixmap:
    """rgb24-Rohbytes → QPixmap (Qt-Format RGB888)."""
    if width <= 0 or height <= 0 or len(data) < width * height * 3:
        return QPixmap()
    from PySide6.QtGui import QImage
    stride = width * 3
    buf = bytes(data[: stride * height])
    # PySide6-6.11: QImage.fromData(data, format) löst das Format-Enum-
    # Overload nicht auf → Daten-Konstruktor QImage(data, w, h, format).
    img = QImage(buf, width, height, QImage.Format.Format_RGB888)
    if img.isNull():
        return QPixmap()
    return QPixmap.fromImage(img)


class _FrameThread(QThread):
    """Decode-Queue mit LRU-Cache (max. CACHE_LIMIT Frames)."""
    frame_ready = Signal(int, bytes)   # (Frame-Index, rgb24-Bytes)

    def __init__(self, path: str, fps: float, width: int, height: int,
                 ffmpeg_exe: str, scale_px: int | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        self._path = path
        self._fps = fps
        self._width = width
        self._height = height
        self._ffmpeg = ffmpeg_exe
        self._scale = scale_px
        self._queue: queue.Queue[int | None] = queue.Queue()
        self._cache: OrderedDict[int, bytes] = OrderedDict()

    def request(self, index: int) -> None:
        self._queue.put(index)

    def stop(self, wait_ms: int = 2000) -> None:
        self._queue.put(None)
        self.wait(wait_ms)

    def run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                break
            idx = int(item)
            if idx in self._cache:
                self._cache.move_to_end(idx)
                self.frame_ready.emit(idx, self._cache[idx])
                continue
            data = _decode_frame(self._path, idx, self._fps, self._ffmpeg,
                                 self._width, self._height, self._scale)
            if data:
                self._cache[idx] = data
                while len(self._cache) > CACHE_LIMIT:
                    self._cache.popitem(last=False)
                self.frame_ready.emit(idx, data)


class FFmpegFramePlayer(QWidget):
    """Frame-weise Video-Wiedergabe über ffmpeg (Fallback für QMediaPlayer)."""
    frame_pixmap = Signal(QPixmap)
    frame_changed = Signal(int)
    playing_changed = Signal(bool)
    duration_changed = Signal(float)

    def __init__(self, config: AppConfig | None = None,
                 scale_px: int = 640, parent=None) -> None:
        super().__init__(parent)
        self._config = config
        self._scale = scale_px
        self._path = ""
        self._info: VideoInfo | None = None
        self._current = 0
        self._playing = False
        self._thread: _FrameThread | None = None

        self._image_label = _ImageLabel(self)
        self._btn_prev = QPushButton("◀", self)
        self._btn_toggle = QPushButton("▶", self)
        self._btn_next = QPushButton("▶|", self)
        self._btn_prev.setFixedWidth(36)
        self._btn_next.setFixedWidth(36)
        row = QHBoxLayout()
        row.addWidget(self._btn_prev)
        row.addWidget(self._btn_toggle)
        row.addWidget(self._btn_next)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.addWidget(self._image_label, 1)
        col.addLayout(row)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)

        self._btn_prev.clicked.connect(lambda: self.seek_frame(self._current - 1))
        self._btn_next.clicked.connect(lambda: self.seek_frame(self._current + 1))
        self._btn_toggle.clicked.connect(self.toggle_playback)

    # ------------------------------------------------------------ Metadaten
    @property
    def info(self) -> VideoInfo | None:
        return self._info

    @property
    def path(self) -> str:
        return self._path

    @property
    def frame_count(self) -> int:
        return self._info.frame_count if self._info else 0

    @property
    def fps(self) -> float:
        return self._info.fps if self._info else 0.0

    @property
    def current_frame(self) -> int:
        return self._current

    @property
    def is_playing(self) -> bool:
        return self._playing

    # ------------------------------------------------------------ Steuerung
    def open(self, path: str) -> bool:
        """Video öffnen: probe → Frame 0 dekodieren. True bei Erfolg."""
        if not path:
            return False
        ffprobe = self._config.ffprobe_exe if self._config else "ffprobe"
        info = probe_video(path, ffprobe)
        if info is None or info.width <= 0:
            return False
        self._path = path
        self._info = info
        self._current = 0
        self.duration_changed.emit(info.duration_s)
        if self._thread is not None:
            self._thread.stop()
        ffmpeg = self._config.ffmpeg_exe if self._config else "ffmpeg"
        self._thread = _FrameThread(path, info.fps, info.width, info.height,
                                    ffmpeg, self._scale, self)
        self._thread.frame_ready.connect(self._on_frame_ready)
        self._thread.start()
        self._thread.request(0)
        if self._playing:
            self._restart_timer()
        return True

    def play(self) -> None:
        if not self._info:
            return
        self._playing = True
        self._btn_toggle.setText("❚❚")
        self.playing_changed.emit(True)
        self._restart_timer()

    def pause(self) -> None:
        self._playing = False
        self._btn_toggle.setText("▶")
        self.playing_changed.emit(False)
        self._timer.stop()

    def toggle_playback(self) -> None:
        if self._playing:
            self.pause()
        else:
            self.play()

    def seek_frame(self, index: int) -> None:
        """Frame index anzeigen (mod frame_count, geklammert auf [0, n-1])."""
        if not self._info or self.frame_count <= 0:
            return
        if self.frame_count > 0:
            index %= self.frame_count
        idx = max(0, min(index, self.frame_count - 1))
        self._current = idx
        self.frame_changed.emit(idx)
        if self._thread is not None:
            self._thread.request(idx)
        if self._playing:
            self._restart_timer()

    def close(self) -> None:  # noqa: A003 (Bewusst: Widget-Ressourcen)
        self._timer.stop()
        if self._thread is not None:
            self._thread.stop()
            self._thread = None

    # ------------------------------------------------------------ intern
    def _restart_timer(self) -> None:
        fps = self.fps or 25.0
        self._timer.start(max(10, int(round(1000.0 / fps))))

    def _on_tick(self) -> None:
        if self.frame_count <= 0:
            return
        self.seek_frame((self._current + 1) % self.frame_count)

    def _on_frame_ready(self, index: int, data: bytes) -> None:
        """Nur der angeforderte (neuere) Frame darf gezeichnet werden."""
        if index != self._current or not self._info:
            return
        pm = frame_to_pixmap(data, *scaled_dims(self._info, self._scale))
        if not pm.isNull():
            self._image_label.set_pixmap(pm)
            self.frame_pixmap.emit(pm)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        if self._thread is not None:
            self._thread.stop()
            self._thread = None
        event.accept()


class _ImageLabel(QWidget):
    """MinimalerPixmap-Host (QLabel würde extra Abhängigkeit ziehen)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pixmap = QPixmap()

    def set_pixmap(self, pm: QPixmap) -> None:
        self._pixmap = pm
        self.update()

    @property
    def pixmap(self) -> QPixmap:
        return self._pixmap

    def paintEvent(self, event) -> None:  # noqa: N802
        from PySide6.QtGui import QPainter
        p = QPainter(self)
        try:
            p.fillRect(self.rect(), Qt.GlobalColor.black)
            if not self._pixmap.isNull():
                from PySide6.QtCore import QRectF
                target = QRectF(self.rect()).adjusted(0, 0, 0, 0)
                scaled = self._pixmap.scaled(
                    target.size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
                x = (target.width() - scaled.width()) / 2
                y = (target.height() - scaled.height()) / 2
                p.drawPixmap(int(x), int(y), scaled)
        finally:
            p.end()