# -*- coding: utf-8 -*-
"""Pflicht-Tests: Entscheidungen (Original-Scoring + Accept-Suggestion).

Soll-Verhalten (mdm-quality / mdm-quality.md, "test_decisions.py"):
  1. Original-Scoring: die fünf Kriterien in EXAKT dieser Reihenfolge —
       (1) source.priority (niedriger = besser), (2) Dateigröße absteigend,
       (3) Auflösung width*height (absteigend), (4) mtime ältester,
       (5) rel_path lexikalisch.
     Leere Members → None. Identische Eingaben → identisches Ergebnis
     (deterministisch, unabhängig von der Listreihenfolge).
     Ein Member ohne Quelle (Source fehlt) bekommt Priorität 99
     (schlechtestes Gewicht).
  2. DecisionRepo: record (je Member + Original), latest_for_group,
     for_file, list_paged (DESC) — Entscheidungen je Member der Gruppe.
  3. Accept-Suggestion auf Repo-Ebene: GroupRepo.set_original setzt
     original_file_id + Rollen um; GroupRepo.set_decision schreibt den
     Gruppen-Entscheid; DecisionRepo.record je Member.
  4. Accept-Suggestion auf GUI-Ebene (DuplicatesPage._accept): Gruppe ohne
     Original → Hinweis-Dialog (kein Decision); Gruppe mit Original →
     decision=keep_original an der Gruppe, je Nicht-Original-Member eine
     keep_original-Entscheidung mit Original-Referenz.

Die GUI-Tests laufen offscreen (conftest: QT_QPA_PLATFORM=offscreen) und
skippen, wenn PySide6 fehlt (wie test_gui_smoke.py).
"""
from __future__ import annotations

import os

import pytest

from app.core.models import (DecisionKind, DuplicateCategory, MediaFile,
                             MediaKind, Source)
from app.duplicates.scoring import select_original


def _mf(fid: int, source_id: int, rel: str, size: int = 100, mtime: float = 0.0,
        w: int = 0, h: int = 0) -> MediaFile:
    return MediaFile(id=fid, source_id=source_id, rel_path=rel,
                     full_path=rel, kind=MediaKind.IMAGE, size=size,
                     mtime=mtime, width=w, height=h)


def _src(sid: int, prio: int = 1) -> Source:
    return Source(id=sid, label=f"Quelle {sid}", root_path=f"/v{sid}",
                  priority=prio)


class TestSelectOriginal:
    """Original-Scoring: Reihenfolge der fünf Kriterien, leere Liste,
     Determinismus, unbekannte Quelle."""

    def test_priority_wins_over_everything(self):
        by = {1: _src(1, prio=2), 2: _src(2, prio=1)}
        # (1) Priorität 1 schlägt alles (größere Datei, Auflösung, mtime, Pfad)
        m1 = _mf(10, 1, "a.png", size=999, w=1920, h=1080, mtime=1.0)
        m2 = _mf(20, 2, "zzz.png", size=1, w=64, h=64, mtime=5000.0)
        assert select_original([m1, m2], by) == 20

    def test_size_descending_when_priority_equal(self):
        by = {1: _src(1, prio=1)}
        big = _mf(10, 1, "big.png", size=999)
        small = _mf(20, 1, "small.png", size=2)
        assert select_original([small, big], by) == 10

    def test_resolution_descending_when_size_equal(self):
        by = {1: _src(1, prio=1)}
        hd = _mf(10, 1, "hd.png", size=100, w=1920, h=1080)
        sd = _mf(20, 1, "sd.png", size=100, w=640, h=480)
        assert select_original([sd, hd], by) == 10

    def test_mtime_oldest_when_resolution_equal(self):
        by = {1: _src(1, prio=1)}
        old = _mf(10, 1, "old.png", size=100, w=100, h=100, mtime=1000.0)
        new = _mf(20, 1, "new.png", size=100, w=100, h=100, mtime=5000.0)
        assert select_original([new, old], by) == 10

    def test_rel_path_lexical_as_final_tiebreak(self):
        by = {1: _src(1, prio=1)}
        a = _mf(20, 1, "z.png", size=100, mtime=1.0)
        b = _mf(10, 1, "a.png", size=100, mtime=1.0)
        assert select_original([a, b], by) == 10

    def test_full_ranking_order(self):
        """Alle fünf Kriterien greifen in dieser Reihenfolge:
        prio > size > resolution > mtime > rel_path.

        Kandidaten (Prio 1, außer m2 mit Prio 2):
          m1 (prio 1, size 200, res 20×20,  mtime 5.0, "b.png")
          m2 (prio 2, size 900, res 50×50,  mtime 1.0, "a.png")
          m3 (prio 1, size 200, res 20×20,  mtime 1.0, "a.png")
          m4 (prio 1, size 200, res 10×10,  mtime 2.0, "a.png")
          m5 (prio 1, size 100, res 50×50,  mtime 9.0, "a.png")
        Rangfolge der Kriterien (Reihenfolge der Tuple-Elemente):
          Stufe 1 prio:  m2 (2) vs. Rest (1) → m2 scheidet (Prio 1 besser).
          Stufe 2 size:  m5 (100) < Rest (200) → m5 scheidet.
          Stufe 3 res:   m4 (100) < m1/m3 (400) → m4 scheidet.
          Stufe 4 mtime: m3 (1.0) < m1 (5.0) → m3 gewinnt.
          (Stufe 5 rel_path bleibt als finaler Tiebreak ungenutzt —
           identische Kandidaten auf Stufe 4 gäbe es hier nicht.)
        """
        by = {1: _src(1, prio=1), 2: _src(2, prio=2)}
        members = [
            _mf(1, 1, "b.png", size=200, w=20, h=20, mtime=5.0),   # mtime
            _mf(2, 2, "a.png", size=900, w=50, h=50, mtime=1.0),   # prio
            _mf(3, 1, "a.png", size=200, w=20, h=20, mtime=1.0),   # mtime
            _mf(4, 1, "a.png", size=200, w=10, h=10, mtime=2.0),   # resolution
            _mf(5, 1, "a.png", size=100, w=50, h=50, mtime=9.0),   # size
        ]
        assert select_original(members, by) == 3

    def test_empty_members_returns_none(self):
        assert select_original([], {}) is None
        assert select_original([], {1: _src(1)}) is None

    def test_deterministic_regardless_of_input_order(self):
        by = {1: _src(1, prio=1)}
        m1 = _mf(10, 1, "a.png", size=999)
        m2 = _mf(20, 1, "b.png", size=2)
        first = select_original([m1, m2], by)
        for _ in range(10):
            assert select_original([m2, m1], by) == first
            assert select_original(list(reversed([m1, m2])), by) == first

    def test_single_member(self):
        only = _mf(7, 1, "only.png")
        assert select_original([only], {1: _src(1)}) == 7

    def test_unknown_source_gets_worst_priority(self):
        """Member ohne Quelle (sources_by_id-Eintrag fehlt) → Prio 99;
       Member mit Quelle Prio 1 gewinnt."""
        by = {1: _src(1, prio=1)}
        known = _mf(10, 1, "known.png", size=100)
        unknown = _mf(20, 2, "unknown.png", size=1)  # Quelle 2 fehlt in by
        assert select_original([unknown, known], by) == 10
        # Umgekehrt: nur unbekannte Quelle → 99 ist schlechter als 1,
        # aber der bekannte gewinnt trotzdem.
        by2 = {1: _src(1, prio=5)}
        assert select_original([unknown, known], by2) == 10


class TestDecisionRepo:
    """DecisionRepo-Contract: record / latest_for_group / for_file /
    list_paged (DESC)."""

    @pytest.fixture()
    def group_with_members(self, repos):
        src = repos.sources.add("S", "/v/s", priority=1)
        ids = []
        for name in ("a.png", "b.png", "c.png"):
            fid, _, _ = repos.media.upsert(src, name, f"/v/s/{name}",
                                           MediaKind.IMAGE, 100, 1.0)
            ids.append(fid)
        gid = repos.groups.create(DuplicateCategory.A_EXACT, "fp1",
                                  ids, original_file_id=ids[0])
        return src, ids, gid

    def test_record_and_latest_for_group(self, repos, group_with_members):
        _, ids, gid = group_with_members
        repos.decisions.record(gid, ids[0], DecisionKind.KEEP_ORIGINAL,
                               original_file_id=ids[0], note="automatisch")
        repos.decisions.record(gid, ids[1], DecisionKind.KEEP_ORIGINAL,
                               original_file_id=ids[0])
        repos.decisions.record(gid, ids[1], DecisionKind.KEEP_MANUAL,
                               original_file_id=ids[0])
        rows = repos.decisions.latest_for_group(gid)
        assert len(rows) == 3
        assert [r["kind"] for r in rows] == ["keep_original", "keep_original",
                                             "keep_manual"]
        assert rows[0]["file_id"] == ids[0]
        assert rows[0]["original_file_id"] == ids[0]
        assert rows[0]["note"] == "automatisch"

    def test_latest_for_group_empty(self, repos, group_with_members):
        _, _, gid = group_with_members
        assert repos.decisions.latest_for_group(gid) == []

    def test_for_file_across_groups(self, repos, group_with_members):
        _, ids, gid = group_with_members
        src = repos.sources.add("S2", "/v/s2", priority=1)
        fid2, _, _ = repos.media.upsert(src, "d.png", "/v/s2/d.png",
                                        MediaKind.IMAGE, 100, 1.0)
        gid2 = repos.groups.create(DuplicateCategory.B_IDENTICAL, "fp2",
                                   [ids[2], fid2], original_file_id=ids[2])
        repos.decisions.record(gid, ids[2], DecisionKind.KEEP_ORIGINAL,
                               original_file_id=ids[0])
        repos.decisions.record(gid2, ids[2], DecisionKind.KEEP_MANUAL)
        rows = repos.decisions.for_file(ids[2])
        assert len(rows) == 2
        assert {r["group_id"] for r in rows} == {gid, gid2}
        assert [r["kind"] for r in rows] == ["keep_original", "keep_manual"]
        # for_file eines Dateid ohne Entscheidung → leer
        assert repos.decisions.for_file(ids[1]) == []

    def test_list_paged_desc_and_total(self, repos, group_with_members):
        _, ids, gid = group_with_members
        for fid in ids:
            repos.decisions.record(gid, fid, DecisionKind.KEEP_ORIGINAL,
                                   original_file_id=ids[0])
        rows, total = repos.decisions.list_paged(0, 2)
        assert total == 3
        assert len(rows) == 2
        # DESC: jüngste (letzte) Entscheidung zuerst
        assert [r["file_id"] for r in rows] == [ids[2], ids[1]]
        rows2, total2 = repos.decisions.list_paged(2, 2)
        assert total2 == 3
        assert [r["file_id"] for r in rows2] == [ids[0]]

    def test_record_returns_rowid_and_defaults(self, repos, group_with_members):
        _, ids, gid = group_with_members
        did = repos.decisions.record(gid, ids[1], DecisionKind.IGNORE)
        assert did >= 1
        row = repos.con.execute(
            "SELECT * FROM user_decisions WHERE id=?", (did,)).fetchone()
        assert row["kind"] == "ignore"
        assert row["original_file_id"] is None
        assert row["note"] == ""
        assert row["group_id"] == gid
        assert row["file_id"] == ids[1]

    def test_group_cascade_deletes_decisions(self, repos, group_with_members):
        """FK user_decisions.group_id → duplicate_groups (CASCADE)."""
        _, ids, gid = group_with_members
        repos.decisions.record(gid, ids[0], DecisionKind.KEEP_ORIGINAL,
                               original_file_id=ids[0])
        repos.groups.delete(gid)
        assert repos.decisions.latest_for_group(gid) == []
        assert repos.decisions.for_file(ids[0]) == []


class TestSuggestAcceptRepo:
    """Accept-Suggestion auf Repo-Ebene: set_original + set_decision +
    DecisionRepo.record (dasselbe, was die GUI-Buttons tun)."""

    def test_set_original_updates_group_and_roles(self, repos):
        src = repos.sources.add("S", "/v/s", priority=1)
        ids = []
        for name in ("a.png", "b.png"):
            fid, _, _ = repos.media.upsert(src, name, f"/v/s/{name}",
                                           MediaKind.IMAGE, 100, 1.0)
            ids.append(fid)
        gid = repos.groups.create(DuplicateCategory.A_EXACT, "fp1",
                                  ids, original_file_id=ids[0])
        roles = {f.id: "Original"
                 for f in repos.groups.members(gid)}
        # Rollen nach create: ids[0]=original, ids[1]=member
        assert roles[ids[0]] == "Original"

        # Vorschlag akzeptieren: Original auf ids[1] umbiegen.
        repos.groups.set_original(gid, ids[1])
        g = repos.groups.get(gid)
        assert g["original_file_id"] == ids[1]
        rows = repos.con.execute(
            "SELECT file_id, role FROM duplicate_members WHERE group_id=?",
            (gid,)).fetchall()
        by_file = {r["file_id"]: r["role"] for r in rows}
        assert by_file[ids[1]] == "original"
        assert by_file[ids[0]] == "member"

    def test_set_decision_stored_on_group(self, repos):
        src = repos.sources.add("S", "/v/s", priority=1)
        fid, _, _ = repos.media.upsert(src, "a.png", "/v/s/a.png",
                                       MediaKind.IMAGE, 100, 1.0)
        gid = repos.groups.create(DuplicateCategory.A_EXACT, "fp1", [fid])
        repos.groups.set_decision(gid, DecisionKind.KEEP_ORIGINAL.value)
        assert repos.groups.get(gid)["decision"] == "keep_original"
        repos.groups.set_decision(gid, None)
        assert repos.groups.get(gid)["decision"] is None

    def test_accept_suggestion_flow(self, repos):
        """Kompletter Vorschlag+Akzeptiert-Flow (Repo-Ebene): Gruppe A,
        2 Mitglieder, Original via Scoring, Akzept → decision=keep_original
        an der Gruppe + je Nicht-Original-Member eine keep_original-
        Entscheidung mit Original-Referenz."""
        src = repos.sources.add("S", "/v/s", priority=1)
        ids = []
        for name in ("a.png", "b.png"):
            fid, _, _ = repos.media.upsert(src, name, f"/v/s/{name}",
                                           MediaKind.IMAGE, 100, 1.0)
            ids.append(fid)
        gid = repos.groups.create(DuplicateCategory.A_EXACT, "fp1",
                                  ids, original_file_id=None)
        members = repos.groups.members(gid)
        src_by_id = {s.id: s for s in repos.sources.list_all()}
        original = select_original(members, src_by_id)
        assert original is not None
        repos.groups.set_original(gid, original)
        g = repos.groups.get(gid)
        repos.groups.set_decision(gid, DecisionKind.KEEP_ORIGINAL.value)
        for mf in repos.groups.members(gid):
            if mf.id != g["original_file_id"]:
                repos.decisions.record(gid, mf.id, DecisionKind.KEEP_ORIGINAL,
                                       g["original_file_id"])
        assert repos.groups.get(gid)["decision"] == "keep_original"
        dec = repos.decisions.latest_for_group(gid)
        assert len(dec) == 1
        assert dec[0]["file_id"] != original
        assert dec[0]["kind"] == "keep_original"
        assert dec[0]["original_file_id"] == original

    def test_only_pending_filter_after_decision(self, repos):
        """list_paged(only_pending=True) blendet entschiedene Gruppen aus."""
        src = repos.sources.add("S", "/v/s", priority=1)
        fid, _, _ = repos.media.upsert(src, "a.png", "/v/s/a.png",
                                       MediaKind.IMAGE, 100, 1.0)
        g1 = repos.groups.create(DuplicateCategory.A_EXACT, "fp1", [fid])
        fid2, _, _ = repos.media.upsert(src, "b.png", "/v/s/b.png",
                                        MediaKind.IMAGE, 200, 1.0)
        g2 = repos.groups.create(DuplicateCategory.A_EXACT, "fp2", [fid2])
        repos.groups.set_decision(g1, DecisionKind.KEEP_ORIGINAL.value)
        rows, total = repos.groups.list_paged(0, 10, only_pending=True)
        assert total == 1
        assert [r["id"] for r in rows] == [g2]


class TestAcceptSuggestionGui:
    """Accept-Suggestion auf GUI-Ebene: DuplicatesPage._accept.

    Offscreen (QT_QPA_PLATFORM=offscreen); Skip, falls PySide6 fehlt.

    ACHTUNG (Falle im Repo-Befund): ``AppContext(paths=paths)`` öffnet
    ``paths.db_path`` — die ``repos``-Fixture (tmp/app.db) ist eine ANDERE
    Verbindung auf demselben Dateipfad, aber die Seite liest AUF IHRE ctx-DB.
    Seed + Assertions daher über ``pg.ctx.repos``, nicht über die
    ``repos``-Fixture (sonst sieht die Seite eine leere DB)."""

    @pytest.fixture()
    def page(self, paths, qapp):
        pytest.importorskip("PySide6.QtWidgets",
                            reason="PySide6 nicht installiert")
        from app.gui.app_context import AppContext
        from app.gui.pages.duplicates_page import DuplicatesPage
        ctx = AppContext(paths=paths)
        pg = DuplicatesPage(ctx)
        pg.table.view.resize(900, 400)
        pg.show()
        qapp.processEvents()
        yield pg
        pg.close()
        ctx.close()

    @staticmethod
    def _select_group(page, gid: int) -> None:
        model = page.table.model
        model.reload()  # Rows frisch aus der ctx-DB laden
        row = next((i for i, r in enumerate(model.rows) if r[0] == gid), None)
        assert row is not None, model.rows
        page.table.view.selectRow(row)
        assert page.table.selected_row()[0] == gid

    def test_select_group_via_table(self, page, qapp):
        pg = page
        src = pg.ctx.repos.sources.add("S", "/v/s", priority=1)
        fid, _, _ = pg.ctx.repos.media.upsert(src, "a.png", "/v/s/a.png",
                                              MediaKind.IMAGE, 100, 1.0)
        gid = pg.ctx.repos.groups.create(DuplicateCategory.A_EXACT, "fp1",
                                         [fid])
        pg.refresh()
        qapp.processEvents()
        self._select_group(pg, gid)
        assert pg._group_id() == gid

    def test_accept_without_original_opens_hint(self, page, qapp):
        """Gruppe ohne Original → QMessageBox.information (kein Decision)."""
        from app.gui.pages import duplicates_page as dp_mod
        pg = page
        src = pg.ctx.repos.sources.add("S", "/v/s", priority=1)
        fid, _, _ = pg.ctx.repos.media.upsert(src, "a.png", "/v/s/a.png",
                                              MediaKind.IMAGE, 100, 1.0)
        gid = pg.ctx.repos.groups.create(DuplicateCategory.A_EXACT, "fp1",
                                         [fid], original_file_id=None)
        pg.refresh()
        qapp.processEvents()
        self._select_group(pg, gid)
        calls: list = []
        monkey = dp_mod.QMessageBox.information
        dp_mod.QMessageBox.information = staticmethod(
            lambda *a, **k: calls.append(a))
        try:
            pg._accept()
        finally:
            dp_mod.QMessageBox.information = monkey
        assert len(calls) == 1
        assert calls[0][1] == "Dubletten"
        assert "Original" in calls[0][2]
        assert pg.ctx.repos.groups.get(gid)["decision"] is None

    def test_accept_writes_decision_and_records(self, page, qapp):
        """Gruppe mit Original → Akzept: decision=keep_original an der
        Gruppe, je Nicht-Original-Member eine keep_original-Entscheidung
        mit Original-Referenz."""
        pg = page
        repos = pg.ctx.repos
        src = repos.sources.add("S", "/v/s", priority=1)
        ids = []
        for name in ("a.png", "b.png"):
            fid, _, _ = repos.media.upsert(src, name, f"/v/s/{name}",
                                           MediaKind.IMAGE, 100, 1.0)
            ids.append(fid)
        gid = repos.groups.create(DuplicateCategory.A_EXACT, "fp1",
                                  ids, original_file_id=ids[0])
        pg.refresh()
        qapp.processEvents()
        self._select_group(pg, gid)
        pg._accept()
        qapp.processEvents()

        g = repos.groups.get(gid)
        assert g["decision"] == "keep_original"
        dec = repos.decisions.latest_for_group(gid)
        assert len(dec) == 1
        assert dec[0]["file_id"] == ids[1]           # Nicht-Original
        assert dec[0]["kind"] == "keep_original"
        assert dec[0]["original_file_id"] == ids[0]
        # GUI-Liste zeigt die Entscheidung
        pg.refresh()
        qapp.processEvents()
        row = next(r for r in pg.table.model.rows if r[0] == gid)
        assert row[5] == "keep_original"

    def test_accept_two_members_only_non_original_recorded(self, page, qapp):
        """3 Mitglieder: Akzept schreibt nur 2 Entscheidungen (je
        Nicht-Original-Member), nicht die Original-Zeile."""
        pg = page
        repos = pg.ctx.repos
        src = repos.sources.add("S", "/v/s", priority=1)
        ids = []
        for name in ("a.png", "b.png", "c.png"):
            fid, _, _ = repos.media.upsert(src, name, f"/v/s/{name}",
                                           MediaKind.IMAGE, 100, 1.0)
            ids.append(fid)
        gid = repos.groups.create(DuplicateCategory.A_EXACT, "fp1",
                                  ids, original_file_id=ids[2])
        pg.refresh()
        qapp.processEvents()
        self._select_group(pg, gid)
        pg._accept()
        qapp.processEvents()
        assert repos.groups.get(gid)["decision"] == "keep_original"
        dec = repos.decisions.latest_for_group(gid)
        assert [r["file_id"] for r in dec] == [ids[0], ids[1]]
        assert all(r["kind"] == "keep_original" for r in dec)
        assert all(r["original_file_id"] == ids[2] for r in dec)

    def test_suggest_then_accept_via_buttons(self, page, qapp):
        """Suggest → Accept über die Buttons: Original wird gesetzt
        (Scoring), dann akzeptiert."""
        pg = page
        repos = pg.ctx.repos
        src = repos.sources.add("S", "/v/s", priority=1)
        ids = []
        for name in ("a.png", "b.png"):
            fid, _, _ = repos.media.upsert(src, name, f"/v/s/{name}",
                                           MediaKind.IMAGE, 100, 1.0)
            ids.append(fid)
        gid = repos.groups.create(DuplicateCategory.A_EXACT, "fp1",
                                  ids, original_file_id=None)
        pg.refresh()
        qapp.processEvents()
        self._select_group(pg, gid)
        pg.btn_suggest.click()          # → _suggest_original
        qapp.processEvents()
        g = repos.groups.get(gid)
        assert g["original_file_id"] in ids
        pg.btn_accept.click()           # → _accept
        qapp.processEvents()
        g = repos.groups.get(gid)
        assert g["decision"] == "keep_original"
        dec = repos.decisions.latest_for_group(gid)
        assert len(dec) == 1
        assert dec[0]["file_id"] != g["original_file_id"]
        assert dec[0]["original_file_id"] == g["original_file_id"]

    def test_ignore_sets_decision(self, page, qapp):
        """Gruppe ignorieren → decision=ignore (keine member-Decisions)."""
        pg = page
        repos = pg.ctx.repos
        src = repos.sources.add("S", "/v/s", priority=1)
        fid, _, _ = repos.media.upsert(src, "a.png", "/v/s/a.png",
                                       MediaKind.IMAGE, 100, 1.0)
        gid = repos.groups.create(DuplicateCategory.A_EXACT, "fp1", [fid])
        pg.refresh()
        qapp.processEvents()
        self._select_group(pg, gid)
        pg.btn_ignore.click()
        qapp.processEvents()
        assert repos.groups.get(gid)["decision"] == "ignore"
        assert repos.decisions.latest_for_group(gid) == []

    def test_no_selection_is_noop(self, page, qapp):
        """Kein Gruppenauswahl → _accept/_ignore/_suggest: kein Decision,
        kein Crash (leere DB)."""
        pg = page
        assert pg._group_id() is None
        pg._accept()
        pg._ignore()
        pg._suggest_original()
        qapp.processEvents()
        assert pg.table.model.total == 0