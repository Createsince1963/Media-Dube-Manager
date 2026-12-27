"""Read-only safety checks for media files. Nothing is changed, moved or deleted.

The checks give hints; a clean result does not prove that a file is harmless.
"""
from __future__ import annotations

import glob
import os
import subprocess
import time
from dataclasses import dataclass

from PIL import Image

from app.core import resolution
from app.core.i18n import tr

CHECKS = ("content", "oversize", "damaged", "defender")
DEFAULT_ENABLED = {"content": True, "oversize": True, "damaged": True, "defender": False}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DANGER, WARNING, INFO = "danger", "warning", "info"


@dataclass
class Finding:
    check: str
    level: str
    path: str
    message: str


def enabled_checks(stored: dict | None) -> dict[str, bool]:
    return {name: bool((stored or {}).get(name, DEFAULT_ENABLED[name])) for name in CHECKS}


def check_content(path: str) -> Finding | None:
    """Do the first bytes match the file extension?"""
    with open(path, "rb") as handle:
        head = handle.read(16)
    ext = os.path.splitext(path)[1].lower()
    if head.startswith((b"MZ", b"\x7fELF", b"#!")):
        return Finding("content", DANGER, path,
                       tr("Programm oder Skript mit Medien-Endung. Nicht öffnen."))
    if ext in (".jpg", ".jpeg"):
        ok = head.startswith(b"\xff\xd8\xff")
    elif ext == ".png":
        ok = head.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext in (".mp4", ".mov"):
        ok = head[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide", b"skip")
    elif ext in (".mts", ".m2ts"):
        ok = head[:1] == b"G" or head[4:5] == b"G"     # transport stream sync byte
    else:
        return None
    if ok:
        return None
    return Finding("content", WARNING, path, tr("Inhalt passt nicht zur Dateiendung."))


def check_oversize(path: str, kind: str) -> Finding | None:
    if kind != "image":
        return None
    try:
        with Image.open(path) as image:
            width, height = image.size
    except Exception:  # noqa: BLE001 - reported by the "damaged" check
        return None
    if width * height <= resolution.OVERSIZE_PIXELS:
        return None
    return Finding("oversize", INFO, path,
                   f"{width} × {height}{resolution.oversize_note(width, height)}")


def check_damaged(path: str, kind: str, ffprobe: str = "") -> Finding | None:
    """Decode images completely; let ffprobe read the video container."""
    try:
        if kind == "image":
            with Image.open(path) as image:
                image.draft("RGB", (512, 512))     # JPEG: faster, still reads all data
                image.load()
            return None
        if not ffprobe:
            return None
        run = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
            capture_output=True, text=True, errors="replace", timeout=60,
            creationflags=NO_WINDOW)
        if run.returncode == 0 and not run.stderr.strip():
            return None
        detail = (run.stderr.strip().splitlines() or [""])[0][:200]
    except Exception as exc:  # noqa: BLE001 - every failure is a finding
        detail = str(exc)[:200]
    return Finding("damaged", WARNING, path, tr("Defekt oder nicht lesbar: {}").format(detail))


def find_defender() -> str:
    """Newest MpCmdRun.exe, empty if Microsoft Defender is not available."""
    data = os.environ.get("ProgramData", "")
    found = glob.glob(os.path.join(data, "Microsoft", "Windows Defender",
                                   "Platform", "*", "MpCmdRun.exe")) if data else []
    if found:
        def version(path: str) -> list[int]:
            name = os.path.basename(os.path.dirname(path))
            return [int(p) for p in name.replace("-", ".").split(".") if p.isdigit()]
        return max(found, key=version)
    fallback = os.path.join(os.environ.get("ProgramFiles", ""), "Windows Defender", "MpCmdRun.exe")
    return fallback if os.path.isfile(fallback) else ""


def defender_command(exe: str, folder: str) -> list[str]:
    # -DisableRemediation: Defender only reports, it does not quarantine or delete
    return [exe, "-Scan", "-ScanType", "3", "-File", folder, "-DisableRemediation"]


def run_defender(exe: str, folder: str, cancelled) -> list[Finding]:
    process = subprocess.Popen(defender_command(exe, folder), stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, errors="replace",
                               creationflags=NO_WINDOW)
    while True:
        try:
            output, _ = process.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if cancelled():
                process.kill()
                process.communicate()
                return []
            time.sleep(0.1)
    if process.returncode == 0:
        return [Finding("defender", INFO, folder, tr("Defender: keine Bedrohung gemeldet."))]
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    detail = " | ".join(lines[-12:])[:1000]
    return [Finding("defender", DANGER, folder,
                    tr("Defender: Bedrohung oder Scan-Fehler (Code {}). {}").format(
                        process.returncode, detail))]


def run(files: list[tuple[str, str]], enabled: dict, ffprobe: str = "",
        on_progress=None, cancelled=lambda: False) -> list[Finding]:
    """files: (path, "image" | "video"). Returns the findings of the enabled checks."""
    findings: list[Finding] = []
    per_file = any(enabled.get(name) for name in ("content", "oversize", "damaged"))
    missing = 0
    if per_file:
        for number, (path, kind) in enumerate(files, 1):
            if cancelled():
                return findings
            if not os.path.isfile(path):
                missing += 1
            else:
                try:
                    results = [
                        check_content(path) if enabled.get("content") else None,
                        check_oversize(path, kind) if enabled.get("oversize") else None,
                        check_damaged(path, kind, ffprobe) if enabled.get("damaged") else None]
                except OSError as exc:
                    results = [Finding("content", WARNING, path,
                                       tr("Defekt oder nicht lesbar: {}").format(exc))]
                findings.extend(r for r in results if r)
            if on_progress and (number % 20 == 0 or number == len(files)):
                on_progress(number, len(files))
    if missing:
        findings.append(Finding("content", INFO, "",
                                tr("{} Dateien nicht gefunden und nicht geprüft.").format(missing)))
    if enabled.get("damaged") and not ffprobe and any(k == "video" for _, k in files):
        findings.append(Finding("damaged", INFO, "", tr("Videos nicht geprüft: FFmpeg fehlt.")))
    if enabled.get("defender") and files and not cancelled():
        exe = find_defender()
        if not exe:
            findings.append(Finding("defender", INFO, "", tr("Microsoft Defender nicht gefunden.")))
        else:
            for folder in scan_folders([path for path, _ in files]):
                if cancelled():
                    break
                if on_progress:
                    on_progress(0, 0)
                findings.extend(run_defender(exe, folder, cancelled))
    return findings


def scan_folders(paths: list[str]) -> list[str]:
    """One common folder per drive, so Defender is started only a few times."""
    by_drive: dict[str, list[str]] = {}
    for path in paths:
        norm = os.path.normpath(path)
        by_drive.setdefault(os.path.splitdrive(norm)[0].lower(), []).append(os.path.dirname(norm))
    return [os.path.commonpath(folders) for folders in by_drive.values()]
