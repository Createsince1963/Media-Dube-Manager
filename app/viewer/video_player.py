# -*- coding: utf-8 -*-
"""VideoPlayer — Wiedergabe-Panel mit zwei Backends (Architektur §7.2).

Primär:   QMediaPlayer + QVideoWidget (QtMultimedia).
Fallback: FFmpegFramePlayer (ffmpeg rawvideo-Pipe) — wenn
          config.ffmpeg_ok und die Datei nicht von QMediaPlayer supportet wird.

Backend-Wahl pro Datei (keine globale Entscheidung):
1. Explizite Liste: .mts/.m2ts/.avchd/.evr gelten als nicht von Media
   Foundation supportet (Risiko R1) → FFmpeg, falls ffmpeg_ok.
2. Laufende Korrektur: QMediaPlayer meldet error → automatischer Wechsel
   auf FFmpegFramePlayer (dasselbe Panel, Signal backend_changed).

Frame ±1: Position ± (1000/fps) ms via setPosition; Signal frame_step(±1).
fps wird aus durationChanged/Frame-Step-Schätzung abgeleitet (Default 25).
"""
from __future__ import annotations

import enum
import os

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QHBoxLayout, QPushButton, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from app.core.config import AppConfig

from app.viewer.ff_frame_player import FFmpegFramePlayer

# Von QMediaPlayer (Media Foundation) erwartbar supportete Container:
QT_MF_EXTS = frozenset({
    ".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".wmv",
    ".ts", ".m2t", ".mpg", ".mpeg", ".ogv", ".3gp",
})
# Bekannt problematisch (AVCHD/MTS) — nur mit ffmpeg_ok decodebar:
FF_MF_EXTS = frozenset({".mts", ".m2ts", ".avchd", ".evr"})

DEFAULT_FPS = 25.0


class VideoBackend(str, enum.Enum):
    QT = "qt"
    FFMPEG = "ffmpeg"


class VideoPlayer(QWidget):
    """Videoviewer: Transport-Regler + Backend-Stack (QVideoWidget | ffmpeg)."""
    playing_changed = Signal(bool)
    position_changed = Signal(int)        # ms
    duration_changed = Signal(int)        # ms
    frame_step = Signal(int)              # Richtung ±1
    backend_changed = Signal(str)         # "qt" | "ffmpeg"
    error_occurred = Signal(str)

    def __init__(self, config: AppConfig | None = None,
                 ffmpeg_scale_px: int = 640, parent=None) -> None:
        super().__init__(parent)
        self._config = config
        self._ffmpeg_scale = ffmpeg_scale_px
        self._path = ""
        self._backend = VideoBackend.QT
        self._fps = DEFAULT_FPS
        self._duration_ms = 0

        # ---- Qt-Backend
        self._video_widget = QVideoWidget(self)
        self._media = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._media.setAudioOutput(self._audio)
        self._media.setVideoOutput(self._video_widget)

        # ---- FFmpeg-Backend (lazy im Stack)
        self._ff_player: FFmpegFramePlayer | None = None

        self._stack = QStackedWidget(self)
        self._stack.addWidget(self._video_widget)     # Index 0 = Qt
        self._stack.setCurrentIndex(0)

        # ---- Transport-Regler
        self._btn_play = QPushButton("▶", self)
        self._btn_play.setFixedWidth(40)
        self._btn_frame_prev = QPushButton("‹1", self)
        self._btn_frame_next = QPushButton("1›", self)
        self._slider = QSlider(Qt.Orientation.Horizontal, self)
        self._slider.setRange(0, 0)

        row = QHBoxLayout()
        row.addWidget(self._btn_frame_prev)
        row.addWidget(self._btn_play)
        row.addWidget(self._btn_frame_next)
        row.addWidget(self._slider, 1)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.addWidget(self._stack, 1)
        col.addLayout(row)

        # ---- Signale
        self._btn_play.clicked.connect(self.toggle_playback)
        self._btn_frame_prev.clicked.connect(lambda: self.step_frame(-1))
        self._btn_frame_next.clicked.connect(lambda: self.step_frame(+1))
        self._slider.sliderMoved.connect(self._on_slider_moved)
        self._media.positionChanged.connect(self._on_position_changed)
        self._media.durationChanged.connect(self._on_duration_changed)
        self._media.playbackStateChanged.connect(self._on_state_changed)
        self._media.errorOccurred.connect(self._on_media_error)

    # ------------------------------------------------------------ Eigenschaften
    @property
    def backend(self) -> VideoBackend:
        return self._backend

    @property
    def path(self) -> str:
        return self._path

    @property
    def position_ms(self) -> int:
        return self._media.position() if self._backend is VideoBackend.QT \
            else int(self._ff_position_ms())

    @property
    def duration_ms(self) -> int:
        return self._duration_ms

    @property
    def frame_ms(self) -> int:
        """Eine Frame-Dauer in ms (aus fps-Schätzung, Default 40 ms)."""
        return max(1, int(round(1000.0 / self._fps)))

    @property
    def fps(self) -> float:
        return self._fps

    @property
    def is_playing(self) -> bool:
        if self._backend is VideoBackend.QT:
            return self._media.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        return self._ff_player.is_playing if self._ff_player else False

    # ------------------------------------------------------------ Öffnen
    def open(self, path: str, force_ffmpeg: bool = False) -> VideoBackend:
        """Datei öffnen; wählt das Backend (siehe Modul-Doku) und gibt es zurück.

        force_ffmpeg=True: erzwungener Wechsel (QMediaPlayer-Fehler).
        """
        self._path = path
        self._duration_ms = 0
        self._slider.setRange(0, 0)
        self._fps = DEFAULT_FPS

        backend = VideoBackend.FFMPEG if (
            force_ffmpeg or (self._config is not None and self._config.ffmpeg_ok
                             and os.path.splitext(path)[1].lower() in FF_MF_EXTS)
        ) else VideoBackend.QT
        if backend is VideoBackend.FFMPEG:
            self._activate_ffmpeg(path)
        else:
            self._stack.setCurrentIndex(0)
            self._backend = VideoBackend.QT
            self._ff_player = None
            # Qt 6: QMediaPlayer.media ist eine Property → Setter heißt
            # setSource (setMedia gibt es nur in Qt 5).
            self._media.setSource(QUrl.fromLocalFile(path))
        self.backend_changed.emit(self._backend.value)
        return self._backend

    def _activate_ffmpeg(self, path: str) -> None:
        if self._ff_player is None:
            self._ff_player = FFmpegFramePlayer(self._config,
                                                scale_px=self._ffmpeg_scale,
                                                parent=self)
            if self._stack.indexOf(self._ff_player) < 0:
                self._stack.addWidget(self._ff_player)
            self._ff_player.playing_changed.connect(self._on_ff_playing)
            self._ff_player.duration_changed.connect(
                lambda s: self.duration_changed.emit(int(s * 1000)))
        # Qt-Backend beim Wechsel stoppen + Quelle leeren (Review F-12:
        # sonst läuft QMediaPlayer im Hintergrund weiter — Audio/Metas).
        if self._backend is VideoBackend.QT:
            self._media.stop()
            self._media.setSource(QUrl())
        self._backend = VideoBackend.FFMPEG
        self._stack.setCurrentIndex(self._stack.indexOf(self._ff_player))
        self._ff_player.open(path)

    # ------------------------------------------------------------ Transport
    def play(self) -> None:
        if self._backend is VideoBackend.QT:
            self._media.play()
        elif self._ff_player:
            self._ff_player.play()

    def pause(self) -> None:
        if self._backend is VideoBackend.QT:
            self._media.pause()
        elif self._ff_player:
            self._ff_player.pause()

    def toggle_playback(self) -> None:
        if self.is_playing:
            self.pause()
        else:
            self.play()

    def step_frame(self, direction: int) -> None:
        """Frame ±1: Position um frame_ms verschieben; Signal frame_step(±1)."""
        step = direction * self.frame_ms
        if self._backend is VideoBackend.FFMPEG and self._ff_player:
            ff = self._ff_player
            idx = ff.current_frame + direction
            if ff.frame_count > 0:
                idx %= ff.frame_count
            ff.pause()
            ff.seek_frame(idx)
        else:
            pos = self._media.position() + step
            if self._duration_ms > 0:
                pos = max(0, min(pos, self._duration_ms - 1))
            self._media.setPosition(pos)
        self.frame_step.emit(direction)

    def seek_ms(self, ms: int) -> None:
        if self._backend is VideoBackend.QT:
            self._media.setPosition(max(0, ms))
        elif self._ff_player and self._ff_player.fps:
            self._ff_player.seek_frame(int(ms / 1000.0 * self._ff_player.fps))

    # ------------------------------------------------------------ Slider
    def _on_slider_moved(self, value: int) -> None:
        self.seek_ms(value)

    # ------------------------------------------------------------ Signale
    def _on_position_changed(self, ms: int) -> None:
        if not self._slider.isSliderDown():
            self._slider.setRange(0, max(0, self._duration_ms))
            self._slider.setValue(ms)
        self.position_changed.emit(ms)

    def _on_duration_changed(self, ms: int) -> None:
        self._duration_ms = int(ms)
        self._slider.setRange(0, max(0, ms))
        self.duration_changed.emit(int(ms))

    def _on_state_changed(self, state) -> None:
        self.playing_changed.emit(
            state == QMediaPlayer.PlaybackState.PlayingState)
        self._btn_play.setText("❚❚" if self.is_playing else "▶")

    def _on_media_error(self, _error, error_string: str) -> None:
        """QtMultimedia-Fehler (z. B. MTS nicht dekodierbar) → FFmpeg-Fallback."""
        if (self._backend is VideoBackend.QT and self._path
                and self._config is not None and self._config.ffmpeg_ok
                and error_string):
            self.error_occurred.emit(error_string)
            self.open(self._path, force_ffmpeg=True)

    def _on_ff_playing(self, playing: bool) -> None:
        self.playing_changed.emit(playing)
        self._btn_play.setText("❚❚" if playing else "▶")

    def _ff_position_ms(self) -> int:
        ff = self._ff_player
        if ff is None or not ff.fps:
            return 0
        return int(ff.current_frame / ff.fps * 1000)