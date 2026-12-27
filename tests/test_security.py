"""Read-only safety checks."""
from __future__ import annotations

from PIL import Image

from app.security import checks

ALL = {"content": True, "oversize": True, "damaged": True, "defender": False}


def _jpg(path, size=(64, 48)):
    Image.new("RGB", size, "red").save(path)
    return str(path)


def test_clean_file_has_no_findings(tmp_path):
    assert checks.run([(_jpg(tmp_path / "a.jpg"), "image")], ALL) == []


def test_disguised_program_and_damaged_file(tmp_path):
    program = tmp_path / "evil.jpg"
    program.write_bytes(b"MZ" + b"\0" * 100)
    cut = tmp_path / "cut.jpg"
    Image.effect_noise((600, 600), 80).convert("RGB").save(cut)
    cut.write_bytes(cut.read_bytes()[:3000])
    found = checks.run([(str(program), "image"), (str(cut), "image")], ALL)
    assert {(f.check, f.level) for f in found} >= {("content", "danger"), ("damaged", "warning")}
    assert program.exists() and cut.stat().st_size == 3000      # nothing changed


def test_disabled_checks_stay_silent(tmp_path):
    program = tmp_path / "evil.jpg"
    program.write_bytes(b"MZ" + b"\0" * 100)
    assert checks.run([(str(program), "image")], dict.fromkeys(checks.CHECKS, False)) == []


def test_oversize(tmp_path, monkeypatch):
    monkeypatch.setattr(checks.resolution, "OVERSIZE_PIXELS", 1000)
    found = checks.run([(_jpg(tmp_path / "big.jpg"), "image")], ALL)
    assert [f.check for f in found] == ["oversize"]


def test_defender_only_reports():
    assert "-DisableRemediation" in checks.defender_command("MpCmdRun.exe", "x")
    assert checks.enabled_checks(None)["defender"] is False
    assert checks.enabled_checks({"content": False})["content"] is False
