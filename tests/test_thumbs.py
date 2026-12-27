# -*- coding: utf-8 -*-
"""Thumbnail-/Vorschau-Dienst: JPG+PNG, 256px, atomic, Cache-Treffer."""
from __future__ import annotations

import os
import subprocess

from PIL import Image

from app.core.models import MediaFile, MediaKind
from app.viewer.thumbs import (
    cache_key_for, make_thumbnail, make_video_preview,
)


def _media(full_path: str, rel_path: str, kind: MediaKind = MediaKind.IMAGE) -> MediaFile:
    st = os.stat(full_path)
    return MediaFile(id=1, source_id=1, rel_path=rel_path, full_path=full_path,
                     kind=kind, size=st.st_size, mtime=st.st_mtime)


def _make_jpg(path: str) -> None:
    im = Image.new("RGB", (640, 480))
    px = im.load()
    for y in range(0, 480, 8):
        for x in range(0, 640, 8):
            for dx in range(8):
                for dy in range(8):
                    px[x + dx, y + dy] = (x % 256, y % 256, (x + y) % 256)
    im.save(path, "JPEG", quality=90)


def _make_png(path: str) -> None:
    Image.new("RGB", (500, 400), (10, 200, 30)).save(path, "PNG")


def _make_mp4(path: str, ffmpeg_exe: str) -> None:
    subprocess.run([ffmpeg_exe, "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25",
                    "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    path], check=True, timeout=60)


class TestMakeThumbnail:
    def test_jpg_256px_exists(self, paths, config, tmp_path):
        src = str(tmp_path / "src" / "a.jpg")
        os.makedirs(os.path.dirname(src), exist_ok=True)
        _make_jpg(src)
        out = make_thumbnail(_media(src, "src/a.jpg"), paths, config)
        assert out is not None
        assert os.path.isfile(out)
        assert out.startswith(paths.thumb_dir)
        with Image.open(out) as im:
            assert max(im.size) == 256
            assert min(im.size) > 0
            assert im.mode == "RGB"

    def test_png_converted_to_jpeg(self, paths, config, tmp_path):
        src = str(tmp_path / "b.png")
        _make_png(src)
        out = make_thumbnail(_media(src, "b.png"), paths, config)
        assert out is not None and out.endswith(".jpg")
        with Image.open(out) as im:
            assert im.format == "JPEG"
            assert max(im.size) == 256

    def test_cache_key_format_and_path(self, paths, config, tmp_path):
        src = str(tmp_path / "c.jpg")
        _make_jpg(src)
        m = _media(src, "c.jpg")
        key = cache_key_for(m)
        assert len(key) == 32 and all(c in "0123456789abcdef" for c in key)
        assert paths.thumb_path(key) == os.path.join(
            paths.thumb_dir, key[:2], key[2:4], f"{key}.jpg")
        make_thumbnail(m, paths, config)
        assert os.path.isfile(paths.thumb_path(key))

    def test_atomic_no_tmp_leftover(self, paths, config, tmp_path):
        src = str(tmp_path / "d.jpg")
        _make_jpg(src)
        out = make_thumbnail(_media(src, "d.jpg"), paths, config)
        assert out
        leftovers = [f for f in os.listdir(os.path.dirname(out))
                     if f.endswith(".tmp")]
        assert leftovers == []

    def test_cache_hit_skips_reencode(self, paths, config, tmp_path):
        src = str(tmp_path / "e.jpg")
        _make_jpg(src)
        m = _media(src, "e.jpg")
        out1 = make_thumbnail(m, paths, config)
        assert out1
        mtime_before = os.stat(out1).st_mtime_ns
        # alter Key im Modell + neue MediaFile mit identischem Inhalt:
        m.thumb_key = cache_key_for(m)
        out2 = make_thumbnail(m, paths, config)
        assert out2 == out1
        assert os.stat(out2).st_mtime_ns == mtime_before   # kein Re-Encode

    def test_missing_file_returns_none(self, paths, config, tmp_path):
        m = MediaFile(id=9, source_id=1, rel_path="ghost.jpg",
                      full_path=str(tmp_path / "ghost.jpg"), size=0, mtime=0.0)
        assert make_thumbnail(m, paths, config) is None

    def test_corrupt_file_returns_none(self, paths, config, tmp_path):
        bad = tmp_path / "bad.jpg"
        bad.write_bytes(b"not a jpeg")
        m = MediaFile(id=8, source_id=1, rel_path="bad.jpg",
                      full_path=str(bad), size=bad.stat().st_size,
                      mtime=bad.stat().st_mtime)
        assert make_thumbnail(m, paths, config) is None


class TestVideoPreview:
    def test_first_frame_preview(self, paths, config, ffmpeg_dir, tmp_path):
        if not ffmpeg_dir:
            import pytest
            pytest.skip("ffmpeg nicht gefunden")
        src = str(tmp_path / "v.mp4")
        _make_mp4(src, config.ffmpeg_exe)
        m = _media(src, "v.mp4", MediaKind.VIDEO)
        m.duration_s = 1.0
        out = make_video_preview(m, paths, config)
        assert out is not None
        assert os.path.isfile(out)
        assert out.startswith(paths.video_preview_dir)
        with Image.open(out) as im:
            assert im.format == "JPEG"
            assert max(im.size) <= 512
        # Cache-Treffer: gleicher Pfad, kein Re-Encode
        mtime = os.stat(out).st_mtime_ns
        assert make_video_preview(m, paths, config) == out
        assert os.stat(out).st_mtime_ns == mtime

    def test_missing_ffmpeg_returns_none(self, paths, config, tmp_path):
        config.set("ffmpeg_dir", "")
        src = tmp_path / "v2.mp4"
        src.write_bytes(b"\x00\x00\x00\x18ftypmp42")   # Dummy reicht
        m = _media(str(src), "v2.mp4", MediaKind.VIDEO)
        assert make_video_preview(m, paths, config) is None