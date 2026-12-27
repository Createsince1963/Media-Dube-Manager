# -*- coding: utf-8 -*-
"""Fehlende Laufwerke / Rescan: mark_missing_pass + Re-Scan setzt present
zurück, Rescan einer nicht mehr vorhandenen Quelle, Cursor-Reset."""
from __future__ import annotations

import os

from app.core.models import FileStatus
from app.scanner.walker import attach_source, walk_source


def _mk(root: str, name: str, data: bytes = b"x" * 50) -> str:
    """Legt eine Datei unter root/name an (inkl. Zwischenordner)."""
    p = os.path.join(root, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


class TestVolumeIdentity:
    """Volume-Identität (core.volumes) + Buchstabenwechsel im attach_source.

    Soll-Verhalten:
      - VolumeIdentifier.get liefert (serial, label) für einen Pfad;
        (0, "") bei Fehler (leerer/unklarer Pfad).
      - volume_info → VolumeInfo mit drive-Segment ohne Backslash; None
        wenn Serial 0 UND Label leer (nicht ermittelbar).
      - drives_match: beide Serials != 0 → nur Serial-Entscheid; sonst
        (Fallback) Label-Vergleich nur wenn Label nicht leer.
      - attach_source Stufe 1: exakter Root-Treffer → dieselbe Quelle,
        Volume-Daten (Serial+Label) werden nachgezogen.
      - attach_source Stufe 2: kein exakter Treffer, aber identische
        Serial+Label → Twin-Rebind: DIESELBE Quelle wird auf den neuen
        Root umbogen (set_root), es wird KEINE zweite Quelle angelegt.
    tmp_path liegt auf C: — alle Sub-Verzeichnisse sind dieselben Volumes
    (identische Serial+Label) → Twin-Rebind ist hier die Simulation des
    Buchstabenwechsels; echte Buchstabenwechsel haben andere Serials.
    """

    def test_volume_identifier_get(self, tmp_path):
        from app.core.volumes import VolumeIdentifier
        serial, label = VolumeIdentifier.get(str(tmp_path))
        assert isinstance(serial, int) and isinstance(label, str)
        # Fehlerpfad (UNC ohne \\?\UNC\-Präfix): VolumeIdentifier.get
        # leitet das Root-Präfix aus path[:3] ab; "\\server\share"
        # ergibt "\\se" (root[1] != ":") → als Root-Präfix an
        # GetVolumeInformationW übergeben, das dafür kein gültiges
        # Laufwerk sieht → ok=0 → (0, "").
        # (Im security_report dokumentiert: UNC-Pfade bräuchten das
        # \\?\UNC\-Präfix — hier nur der Fehlerpfad, kein Erfolg.)
        serial2, label2 = VolumeIdentifier.get("\\\\server\\share")
        assert (serial2, label2) == (0, "")

    def test_volume_info_drive_and_none(self, tmp_path):
        from app.core.volumes import volume_info
        vi = volume_info(str(tmp_path / "sub"))
        assert vi is not None
        assert vi.drive == os.path.splitdrive(str(tmp_path))[0][:2]  # "C:"
        assert isinstance(vi.serial, int) and isinstance(vi.label, str)
        # drive-Segment ohne Backslash ("C:" nicht "C:\\")
        assert not vi.drive.endswith("\\")
        # None, wenn Serial 0 UND Label leer (nicht ermittelbar):
        # derselbe Fehlerpfad — UNC-Root-Präfix "\\se" → (0, "").
        assert volume_info("\\\\server\\share") is None

    def test_drives_match(self):
        from app.core.volumes import drives_match
        # Beide Serials gesetzt → nur der Serial entscheidet.
        assert drives_match((1, "A"), (1, "B"))
        assert not drives_match((1, "A"), (2, "A"))
        # Fallback: beide Serials 0 → Label-Vergleich, nur wenn Label da.
        assert drives_match((0, "USB"), (0, "USB"))
        assert not drives_match((0, "USB"), (0, "NAS"))
        assert not drives_match((0, ""), (0, ""))
        # Mischfall (nur eine Seite Serial 0): `if sa and sb:` ist nur
        # bei BEIDEN Serials != 0 wahr — sonst greift der Label-
        # Fallback. Produkt-Verhalten (Befund mdm-quality):
        # drives_match((1, "A"), (0, "A")) == True, weil `bool(la) and
        # la == lb` → True. Kein Crash, aber die Mischfall-Semantik ist
        # fragwürdig: ein Serial-Mismatch wird ignoriert, sobald das
        # Label auf der Serial-0-Seite gleich ist.
        # → Befund-Liste im Qualitätsbericht (mdm-quality), kein Fix.
        assert drives_match((1, "A"), (0, "A"))

    def test_attach_same_root_pulls_volume_identity(self, repos, tmp_path):
        """Stufe 1: exakter Root-Treffer → dieselbe Quelle + Volume-Daten
        werden nachgezogen (Quelle ohne Identität → Identität ergänzt)."""
        root = str(tmp_path / "s")
        os.makedirs(root, exist_ok=True)
        # Quelle OHNE Identität direkt über das Repo anlegen.
        sid = repos.sources.add("A", root)
        s = attach_source(repos, "A", root)
        assert s.id == sid                      # exakter Treffer
        assert s.volume_serial or s.volume_label  # Identität nachgezogen

    def test_attach_new_root_twin_rebind(self, repos, tmp_path):
        """Stufe 2: kein exakter Treffer, aber identische Serial+Label
        (gleicher Buchstabe/Volume) → DIESELBE Quelle wird auf den neuen
        Root umbogen, statt einer zweiten Quelle anzulegen."""
        a = str(tmp_path / "a")
        b = str(tmp_path / "b")
        os.makedirs(a)
        os.makedirs(b)
        src_a = attach_source(repos, "A", a)
        src_b = attach_source(repos, "B", b)
        assert src_b.id == src_a.id
        assert len(repos.sources.list_all()) == 1
        s = repos.sources.get(src_a.id)
        assert os.path.normcase(s.root_path) == os.path.normcase(b)

    def test_attach_rebind_keeps_media(self, repos, config, tmp_path):
        """Buchstabenwechsel-Simulation: nach dem Rebind trägt DIESELBE
        Quelle alle Medien der alten Wurzel (source_id unverändert)."""
        a = str(tmp_path / "a")
        os.makedirs(a)
        _mk(a, "x.png")
        src = attach_source(repos, "S", a)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        assert repos.media.count(src.id) == 1
        b = str(tmp_path / "b")
        os.makedirs(b)
        src2 = attach_source(repos, "S", b)
        assert src2.id == src.id
        assert repos.media.count(src.id) == 1
        assert os.path.normcase(repos.sources.get(src.id).root_path) == \
            os.path.normcase(b)

    def test_find_by_identity(self, repos, tmp_path):
        a = str(tmp_path / "a")
        b = str(tmp_path / "b")
        os.makedirs(a)
        os.makedirs(b)
        src = attach_source(repos, "S", a)
        # Andere Quelle mit derselben Identität anlegen.
        sid2 = repos.sources.add("S2", b,
                                 volume_serial=src.volume_serial,
                                 volume_label=src.volume_label)
        # exclude_root = a → nur die andere Quelle (b) ist ein Treffer.
        twin = repos.sources.find_by_identity(src.volume_serial,
                                              src.volume_label,
                                              exclude_root=os.path.normpath(a))
        assert twin is not None and twin.id == sid2
        # exclude_root = b → die erste Quelle (a) ist der Treffer.
        twin2 = repos.sources.find_by_identity(src.volume_serial,
                                               src.volume_label,
                                               exclude_root=os.path.normpath(b))
        assert twin2 is not None and twin2.id == src.id
        # Falsche Identität (Label weicht ab) → None.
        assert repos.sources.find_by_identity(src.volume_serial,
                                              src.volume_label + "X") is None


class TestMissingRescan:
    def test_mark_missing_then_rescan_restores(self, repos, config, tmp_path):
        src_root = str(tmp_path / "src")
        _mk(src_root, "a.png")
        _mk(src_root, "sub/b.jpg")
        src = attach_source(repos, "S", src_root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        assert repos.media.count() == 2
        assert repos.media.missing_count(src.id) == 0

        # Dateien "verschwinden" (Laufwerk weg): Pass-1 markiert alles missing.
        repos.media.mark_missing_pass(src.id)
        assert repos.media.missing_count(src.id) == 2
        for m in repos.media.iter_all():
            assert m.status is FileStatus.MISSING

        # Re-Scan: Dateien sind wieder da → upsert setzt status=present.
        _mk(src_root, "a.png")
        _mk(src_root, "sub/b.jpg")
        job2 = repos.jobs.create(src.id)
        res = walk_source(src, job2, repos, config)
        assert res.found == 2
        assert repos.media.missing_count(src.id) == 0
        assert repos.media.count() == 2

    def test_rescan_of_removed_source_marks_missing(self, repos, config,
                                                    tmp_path):
        """Quelle wird aus dem Verzeichnisbaum entfernt: Rescan (nur Pass 1,
        kein walker) → alle missing, keine Löschungen."""
        src_root = str(tmp_path / "src")
        _mk(src_root, "a.png")
        _mk(src_root, "b.png")
        _mk(src_root, "c.png")
        src = attach_source(repos, "S", src_root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        assert repos.media.count() == 3

        # Nur Pass 1 (kein walk_source): Pass-1-Semantik des Rescans.
        repos.media.mark_missing_pass(src.id)
        assert repos.media.missing_count(src.id) == 3
        assert repos.media.count() == 3
        for m in repos.media.iter_all():
            assert m.status is FileStatus.MISSING

    def test_missing_files_still_iterable(self, repos, config, tmp_path):
        """only_present=False liefert auch missing; only_present=True nicht."""
        src_root = str(tmp_path / "src")
        _mk(src_root, "a.png")
        _mk(src_root, "b.png")
        src = attach_source(repos, "S", src_root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)

        repos.media.mark_missing_pass(src.id)
        assert len(list(repos.media.iter_all())) == 2
        assert len(list(repos.media.iter_all(only_present=True))) == 0
        # Nach Re-Scan zurück.
        job2 = repos.jobs.create(src.id)
        walk_source(src, job2, repos, config)
        assert len(list(repos.media.iter_all(only_present=True))) == 2
        assert repos.media.missing_count(src.id) == 0