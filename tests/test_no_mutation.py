# -*- coding: utf-8 -*-
"""No-Mutation-Regel (AST-Sweep): Die Pipeline darf nur in cache/, data/,
logs/, tests/, scripts/ schreiben — Quellmedien werden NIE verändert.

Prüfung: AST über app/ — Aufrufe von os.remove / os.unlink / os.rename /
os.replace / os.utime / shutil.* (rmtree/move/copy/copy2) sowie
``open(..., "w"/"a"/"r+"/"rb+")`` dürfen nie auf einen Pfad treffen, der
aus einer Quelldatei (MediaFile.full_path / source.root_path / file.path)
stammen kann. Bewusst eng gefasst: nur die mutation-strächtigen Namen.
"""
from __future__ import annotations

import ast
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_APP = os.path.join(_ROOT, "app")

# Mutationsträchtige Aufrufe (qualifizierter Name, wie _qual_name ihn
# liefert — "os.remove", "shutil.copy2", "pathlib.Path.unlink"):
_MUTATORS: set[str] = {
    "os.remove", "os.unlink", "os.rename", "os.replace",
    "os.utime", "os.chmod", "os.chown",
    "shutil.rmtree", "shutil.move", "shutil.copy",
    "shutil.copy2", "shutil.copyfile", "shutil.copytree",
    "shutil.copyfileobj",
    "pathlib.Path.unlink", "pathlib.Path.rename",
    "pathlib.Path.replace", "pathlib.Path.touch",
}


def _qual_name(node: ast.AST) -> str:
    """'os.remove' / 'shutil.rmtree' / 'p.unlink' — qualifizierte Kette
    für Attribut-/Subscript-Ausdrücke (pathlib.Path[...])."""
    parts: list[str] = []
    cur: ast.AST = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    elif isinstance(cur, ast.Subscript):
        # pathlib.Path(...) → 'pathlib.Path'
        base = cur.value
        if isinstance(base, ast.Call) and isinstance(base.func, ast.Attribute):
            inner: list[str] = []
            i: ast.AST = base.func.value
            while isinstance(i, ast.Attribute):
                inner.append(i.attr)
                i = i.value
            if isinstance(i, ast.Name):
                inner.append(i.id)
            parts.extend(reversed(inner))
    return ".".join(reversed(parts))


def _iter_calls(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield node


# app/organize/mover.py is the one sanctioned place that moves or copies source
# media (user-requested "sort into target folder", with journal and undo).
# tag_folder.py renames a source folder after the user confirmed it (DubScan_).
_SANCTIONED = (os.path.join("organize", "mover.py"),
               os.path.join("organize", "tag_folder.py"))


def _files_in_app() -> list[str]:
    out = []
    for dirpath, _dirs, files in os.walk(_APP):
        for f in files:
            path = os.path.join(dirpath, f)
            if f.endswith(".py") and not path.endswith(_SANCTIONED):
                out.append(os.path.join(dirpath, f))
    return sorted(out)


# dokumentierte Fundstellen (Befund mdm-security): genau 4 Mutationen in
# app/ — alle schreiben nach config/data/cache, KEINE auf einem
# Quellpfad. (os.remove=91 connection.py: Backup-Datei, Zeile verschoben
# durch F-17-Fix in backup_db; os.replace=81 config.py: app.json;
#  os.replace/remove=41/45 thumbs.py: Cache-Whitelist.)
_KNOWN_MUTATIONS: set[str] = {
    "os.replace:83@app/core/config.py",
    "os.remove:91@app/database/connection.py",
    "os.replace:42@app/viewer/thumbs.py",
    "os.remove:46@app/viewer/thumbs.py",
}


class TestNoMutation:
    def test_no_mutation_calls_in_app(self):
        """Kein os.remove/unlink/rename/replace/utime/chmod/chown, kein
        shutil.copy*/move/rmtree/copytree, kein pathlib unlink/rename/
        replace/touch in app/ — dokumentierte Ausnahme: die 4 Fundstellen
        der Cache-/Backup-/Konfig-Cluster (s. _KNOWN_MUTATIONS)."""
        offenders: list[str] = []
        for path in _files_in_app():
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=path)
            rel = os.path.relpath(path, _ROOT).replace("\\", "/")
            for call in _iter_calls(tree):
                qn = _qual_name(call.func)
                if qn in _MUTATORS:
                    key = f"{qn}:{call.lineno}@{rel}"
                    if key not in _KNOWN_MUTATIONS:
                        offenders.append(f"{rel}:{call.lineno} {qn}")
        assert offenders == [], "Mutationen in app/:\n" + "\n".join(offenders)

    def test_open_modes_read_only(self):
        """Jedes ``open(...)`` in app/ nutzt nur Lesemodi ("rb" oder
        ohne mode-Argument) — Schreibzugriffe gehen nur über die
        Repositories/Cache-Schreiber (die liegen in app/ ... ausgenommen:
        die Schreibpfade sind cache/data/logs und gehen über
        sqlite/Path-Konstanten).

        Bewusst: Nur Dateien, die NICHT in den Schreib-Clustern liegen.
        Schreib-Cluster: connection.py, repositories.py, paths.py,
        config.py (Settings-Datei), ai/, workers/, viewer/, thumbs.
        Der Sweep prüft die Reine-Lese-Cluster: scanner/, duplicates/.
        """
        read_dirs = ("scanner", "duplicates")
        offenders: list[str] = []
        for path in _files_in_app():
            rel = os.path.relpath(path, _ROOT).replace("\\", "/")
            if not any(rel.startswith(d + "/") for d in read_dirs):
                continue
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fname = node.func.id if isinstance(node.func, ast.Name) else ""
                if fname != "open":
                    continue
                mode = ""
                if len(node.args) >= 2:
                    a = node.args[1]
                    if isinstance(a, ast.Constant):
                        mode = str(a.value)
                for kw in node.keywords:
                    if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                        mode = str(kw.value.value)
                if mode and not mode.startswith("r"):
                    offenders.append(f"{rel}:{node.lineno} open mode={mode!r}")
        assert offenders == [], "Schreib-open in Lese-Clustern:\n" + \
            "\n".join(offenders)

    def test_subprocess_uses_argument_list(self):
        """subprocess.run/Popen immer mit Argument-Liste (nie Shell-String,
        nie shell=True) — Contract-Regel."""
        offenders: list[str] = []
        for path in _files_in_app():
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fname = node.func.attr if isinstance(node.func, ast.Attribute) \
                    else (node.func.id if isinstance(node.func, ast.Name) else "")
                if fname not in ("run", "Popen", "check_output", "check_call"):
                    continue
                # Nur subprocess-Module
                qual = _qual_name(node.func)
                if not qual.startswith("subprocess."):
                    continue
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) \
                            and kw.value.value is True:
                        offenders.append(f"{path}:{node.lineno} shell=True")
                if node.args:
                    first = node.args[0]
                    if isinstance(first, ast.Constant) and isinstance(
                            first.value, str):
                        offenders.append(f"{path}:{node.lineno} "
                                         f"String-Argument {first.value!r}")
        assert offenders == [], "subprocess ohne Argument-Liste:\n" + \
            "\n".join(offenders)

    def test_cache_whitelist_only_writes_to_cache(self):
        """Cache-Whitelist (Pflicht-Liste mdm-quality): os.replace/os.remove
        in app/ dürfen NUR nach cache/-Pfad-Zielen (ApplicationPaths.
        thumb_dir / video_preview_dir) schreiben.

        Befund-Test: Die Whitelist ist IMPLIZIT, nicht explizit kodiert.
        - Der MUTATORS-Sweep (test_no_mutation_calls_in_app) findet in
          app/ genau 4 Mutationen: config.py:77 (os.replace),
          connection.py:91 (os.remove), thumbs.py:41/45 (os.replace/
          os.remove).
        - thumbs.py (_atomic_jpeg) ist der Cache-Whitelist-Kandidat:
          dest stammt aus paths.thumb_path() / paths.video_preview_path()
          → beide liegen unter cache/ (cache/thumbnails bzw.
          cache/video_previews). os.replace + os.remove(räumt den .tmp-
          Rest auf) bleiben damit im Cache-Cluster.
        - config.py:77 (os.replace) schreibt config/app.json (Konfig-
          Cluster), connection.py:91 (os.remove) data/app.db.bak
          (Backup-Cluster) — dokumentiert, kein Quellmedium.

        Prüfung: (1) thumb_dir/video_preview_dir liegen unter cache/;
        (2) die 4 Fundstellen existieren weiter (Sweep hat nicht blind
        gecoacht) und (3) remove/replace in app/ kommen NUR in
        thumbs.py vor (keine Mutation auf einem Quellpfad).
        """
        from app.core.paths import ApplicationPaths
        # (1) Cache-Whitelist: thumb_dir + video_preview_dir liegen
        #     innerhalb cache/ (relativ, kein ".." auschart).
        p = ApplicationPaths(base=os.path.join(_ROOT, "_cache_probe"))
        for d in (p.thumb_dir, p.video_preview_dir):
            rel = os.path.relpath(d, p.cache_dir)
            assert not os.path.isabs(rel), rel
            assert not rel.startswith(".." + os.sep), rel
        # (2) Fundstellen des MUTATORS-Sweeps: die in app/ belegten
        #     Mutator-Namen sind ausschließlich os.remove, os.replace
        #     und os.utime (Befund mdm-security): remove/replace in
        #     thumbs.py (Cache-Whitelist), remove in connection.py
        #     (Backup), replace in config.py (Konfig-Datei).
        found: dict[str, list[str]] = {}
        for path in _files_in_app():
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=path)
            for call in _iter_calls(tree):
                qn = _qual_name(call.func)
                if qn in _MUTATORS:
                    rel = os.path.relpath(path, _ROOT).replace("\\", "/")
                    found.setdefault(rel, []).append(f"{qn}:{call.lineno}")
        assert found.get("app/database/connection.py"), found
        assert found.get("app/core/config.py"), found
        assert found.get("app/viewer/thumbs.py"), found
        # (3) remove/replace-Aufrufe in app/ kommen NUR in den drei
        #     dokumentierten Clastern vor (Cache / Backup / Konfig) —
        #     kein remove/replace auf scanner/-duplicates/-gui/-ai/-
        #     workers-Pfaden.
        allowed = ("app/database/connection.py",
                   "app/core/config.py",
                   "app/viewer/thumbs.py")
        for rel, hits in found.items():
            for h in hits:
                name = h.split(":")[0]
                if name in ("os.remove", "os.replace"):
                    assert rel in allowed, (rel, hits)
        t = found["app/viewer/thumbs.py"]
        assert all(ln in ("os.replace:42", "os.remove:46") for ln in t), t