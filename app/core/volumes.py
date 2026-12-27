# -*- coding: utf-8 -*-
"""Laufwerk-Identifikation über Windows GetVolumeInformationW.

Ein Wechseldatenträger (USB, NAS-Outlook) ändert oft den Buchstaben —
die Identität liefert Volume-Serial + Label. Quelle wird über den
Buchstaben neu angebunden, wenn Serial+Label übereinstimmen.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass


class VolumeIdentifier:
    """ ctypes-Wrapper, damit die Unit-Tests ohne Windows-Laufwerke laufen. """

    @staticmethod
    def get(path: str) -> tuple[int, str]:
        """Gibt (volume_serial, volume_label) zurück; (0, "") bei Fehler."""
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_vol = kernel32.GetVolumeInformationW
        get_vol.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPWSTR,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPWSTR,
            wintypes.DWORD,
        ]
        root = path[:3]  # "C:\"
        if len(root) < 3 or root[1] != ":":
            root = path + "\\"
        name = ctypes.create_unicode_buffer(261)
        serial = wintypes.DWORD()
        max_comp = wintypes.DWORD()
        comp = wintypes.DWORD()
        fs_flags = wintypes.DWORD()
        fs_name = ctypes.create_unicode_buffer(261)
        ok = get_vol(root, name, 261, ctypes.byref(serial), ctypes.byref(max_comp),
                     ctypes.byref(comp), fs_name, 261)
        if not ok:
            return 0, ""
        return serial.value, name.value


@dataclass(frozen=True)
class VolumeInfo:
    drive: str          # "E:" (ohne Backslash)
    serial: int
    label: str
    filesystem: str = ""


def volume_info(path: str) -> VolumeInfo | None:
    """Serial+Label für einen Pfad ermitteln; None wenn nicht ermittelbar."""
    drive = path[:3]
    if len(drive) == 3 and drive[1] == ":":
        drive = drive[:2]
    serial, label = VolumeIdentifier.get(path)
    if serial == 0 and not label:
        return None
    fs = ""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        buf = ctypes.create_unicode_buffer(261)
        if kernel32.GetVolumeInformationW(path[:3], None, 0, None, None, None, None, 0):
            # zweiter Aufruf nur für FS-Name ist unnötig; wir lassen fs leer
            pass
        fs = buf.value if buf.value else ""
    except OSError:
        pass
    return VolumeInfo(drive=drive, serial=serial, label=label, filesystem=fs)


def drives_match(a: tuple[int, str], b: tuple[int, str]) -> bool:
    """Identitätsvergleich zweier (serial, label)-Paare.

    - Beide Serials != 0 → nur der Serial entscheidet (Label egal).
    - Sonst (mind. eine Seite Serial 0 = "nicht ermittelbar") → Label-
      Vergleich, nur wenn Label gesetzt. Serial 0 ist UNKNOWN, kein
      Mismatch — bei gleichem Label ist Treffer die vernünftige
      Heuristik (Befund mdm-quality, dokumentiert in
      test_drives_match; kein Fix).
    """
    sa, la = a
    sb, lb = b
    if sa and sb:
        return sa == sb
    return bool(la) and la == lb