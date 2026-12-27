"""Licences of the app and of everything shipped with it."""
from __future__ import annotations

import importlib.metadata
import os
import sys

# (component, licence, what it is used for)
COMPONENTS = (
    ("Qt 6 / PySide6 / Shiboken", "LGPL-3.0 (or GPL, commercial)", "user interface, video player"),
    ("FFmpeg libraries inside Qt Multimedia and OpenCV", "LGPL-2.1", "video decoding"),
    ("Python", "PSF License", "runtime"),
    ("Pillow", "MIT-CMU", "reading pictures"),
    ("NumPy", "BSD-3-Clause (and others)", "picture hashes"),
    ("OpenCV (opencv-python)", "Apache-2.0 / MIT", "video fallback"),
    ("Requests", "Apache-2.0", "local AI connection"),
    ("urllib3, charset-normalizer", "MIT", "used by Requests"),
    ("idna", "BSD-3-Clause", "used by Requests"),
    ("certifi", "MPL-2.0", "used by Requests"),
    ("SQLite", "Public Domain", "database"),
    ("PyInstaller bootloader", "GPL-2.0 with bootloader exception", "exe only"),
)
PACKAGES = ("pillow", "numpy", "opencv-python-headless", "opencv-python", "requests", "urllib3",
            "charset-normalizer", "idna", "certifi", "pyinstaller")


def package_texts() -> dict[str, str]:
    """Licence files of the installed packages (name -> text)."""
    texts: dict[str, str] = {}
    python_license = os.path.join(sys.base_prefix, "LICENSE.txt")
    if os.path.isfile(python_license):
        texts["Python"] = _read(python_license)
    for name in PACKAGES:
        try:
            files = importlib.metadata.distribution(name).files or []
        except importlib.metadata.PackageNotFoundError:
            continue
        parts = []
        for file in files:
            upper = file.name.upper()
            if upper.startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE")) and \
                    not upper.endswith((".PY", ".PYC")):
                path = str(file.locate())
                if os.path.isfile(path):
                    text = _read(path)
                    if text not in parts:
                        parts.append(text)
        if parts:
            texts[name] = "\n\n".join(parts)
    return texts


def all_texts(resource_dir: str) -> dict[str, str]:
    """Shipped licence texts plus those of the packages."""
    texts: dict[str, str] = {}
    for folder in (os.path.join(resource_dir, "docs", "licenses"),
                   os.path.join(resource_dir, "licenses")):     # collected for the exe
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                texts[os.path.splitext(name)[0]] = _read(os.path.join(folder, name))
    if not getattr(sys, "frozen", False):
        texts.update(package_texts())
    return texts


def app_license(resource_dir: str) -> str:
    path = os.path.join(resource_dir, "LICENSE")
    return _read(path) if os.path.isfile(path) else ""


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()
