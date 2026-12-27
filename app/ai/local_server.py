# -*- coding: utf-8 -*-
"""Start and stop the local AI through the user's existing launchers."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import urllib.request
from app.core.i18n import tr

ENGINES = {
    "basalt": {"title": "Basalt", "port": 8081, "model": "qwen4",
               "claude": "Claude_Basalt.bat"},
    "strata": {"title": "Strata", "port": 8080, "model": "qwen4-35b-a3b-compact",
               "claude": "Claude_Local.bat"},
}
TOOLS = r"D:\@AI Tools"
_NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_root(project_dir: str) -> str:
    """Folder holding Start_Local_AI.bat: above the project, else the default."""
    current = os.path.abspath(project_dir)
    for _ in range(4):
        if os.path.isfile(os.path.join(current, "Start_Local_AI.bat")):
            return current
        current = os.path.dirname(current)
    return r"C:\Temp\AI Modell"


def port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def state(engine: str) -> str:
    """'off', 'loading' or 'ready'."""
    port = ENGINES[engine]["port"]
    if not port_open(port):
        return "off"
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health",
                                    timeout=1) as response:
            return "ready" if json.load(response).get("loaded") else "loading"
    except Exception:  # noqa: BLE001 - port open, server not answering yet
        return "loading"


def _require(path: str) -> str:
    if not os.path.isfile(path):
        raise FileNotFoundError(tr('Nicht gefunden: {}').format(path))
    return path


def _launch(command: str, cwd: str) -> None:
    subprocess.Popen(command, cwd=cwd, creationflags=_NEW_CONSOLE)


def open_launcher(root: str) -> None:
    bat = _require(os.path.join(root, "Start_Local_AI.bat"))
    _launch(f'cmd /s /c ""{bat}""', root)


def start_server(root: str, engine: str) -> None:
    for other, info in ENGINES.items():
        if other != engine and port_open(info["port"]):
            raise RuntimeError(tr('{} läuft noch. Beide Modelle passen nicht gleichzeitig auf die Grafikkarte.').format(info['title']))
    if port_open(ENGINES[engine]["port"]):
        return
    if engine == "basalt":
        folder = os.path.join(root, "Basalt")
        _require(os.path.join(folder, "bin", "basalt.exe"))
        _launch(r'cmd /s /k "bin\basalt.exe serve --config basalt_config.json"', folder)
    else:
        bat = _require(os.path.join(TOOLS, "Strata", "start_strata_server.bat"))
        _launch(f'cmd /s /k ""{bat}""', os.path.dirname(bat))


def start_claude(root: str, engine: str, folder: str) -> None:
    bat = _require(os.path.join(root, ENGINES[engine]["claude"]))
    folder = folder.strip().strip('"').rstrip("\\") or os.path.join(root, "Workspace")
    if not os.path.isdir(folder):
        raise FileNotFoundError(tr('Ordner nicht gefunden: {}').format(folder))
    _launch(f'cmd /s /c ""{bat}" "{folder}""', root)


def server_processes(engine: str) -> list[tuple[int, str]]:
    """(pid, name) listening on the engine's port that belong to the engine."""
    port = ENGINES[engine]["port"]
    script = (
        f"Get-NetTCPConnection -State Listen -LocalPort {port} -ErrorAction "
        "SilentlyContinue | ForEach-Object { Get-CimInstance Win32_Process "
        "-Filter \"ProcessId=$($_.OwningProcess)\" } | ForEach-Object "
        "{ \"$($_.ProcessId)`t$($_.Name)`t$($_.ExecutablePath) $($_.CommandLine)\" }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                         capture_output=True, text=True, timeout=20,
                         creationflags=_NO_WINDOW).stdout
    found = {}
    for line in out.splitlines():
        parts = line.split("\t", 2)
        # some other program on that port is left alone
        if len(parts) == 3 and engine in parts[2].lower():
            found[int(parts[0])] = parts[1]
    return sorted(found.items())


def stop(processes: list[tuple[int, str]]) -> None:
    for pid, _name in processes:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, creationflags=_NO_WINDOW)
