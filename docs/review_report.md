# Review-Report — Media Duplicate Manager (Runde 3)

**Reviewer:** mdm-reviewer (Code-Review duplicates / database / scanner / workers
gegen `docs/media_duplicate_manager/Phase1_Architektur.md`, plus viewer/ und
workers/ im Umfang der Prioritäten 4) · **Rolle:** read-only · **Datum:** 2026-12-27

**Review-Objekt:** Projektstamm `C:\Temp\AI Modell\Workspace\MediaDuplicateManager`
(138 Tests grün, Suite-Status am Ende des Reviews: **174 passed / 1 skipped /
0 failed**, Qt-Shutdown-Abort 0xC0000409 kosmetisch, von `run_tests.py` annotiert).

**Verifikations-Methodik:** statischer Lesepass über alle Prioritäts-Dateien
(voll oder bloß zentrale Abschnitte), `EXPLAIN QUERY PLAN`-Repros gegen die echte
Migration-Schema, Exec-Repros (Contract-Mismatches, Cache-Key-Drift,
`select_original`-Ranking), Grep-Sweeps (toter Code, Mutationsorte, Aufrufer),
zweimaliger Volllsuite-Lauf, mtime-Sweep über `app/**/*.py`.

**6-Punkte-Checkliste (Ergebnis):** Contract-Treue (models/repositories) —
1 Kontrakt-Mismatch (F-1), Rest ok; Korrektheit (Hamming/LSH/Schwellen/
Bucket-Limit/Scoring/Batches/Resume) — kein Korrektheits-Bug gefunden (Resume-
Semantik + Walker-Cursor explizit geprüft, s. Abschnitt "Suite-Status / Nicht-
Bugs geklärt"); Fehlerschutz (kaputte Medien, fehlende Dateien, DB busy, Cancel)
— gut (gedeckt: errors.add + mark_missing_pass, Cancel-Pfad, busy_timeout);
Performance — 6 Performance-Findings (F-2, F-3, F-6, F-7, F-8, F-16); Read-
Only-Originaldateien — alle Medien-Öffnungen "rb" (AST-Confirm security_report
S-Kern + thumbs.py:94 Pillow-Decode); PySide6 — Signatur/Thread-Affinität ok
(F-14, F-12, F-13 als Randnotizen).

**Übersicht:** 20 Findings — 1 important (F-1), 19 nit (F-2 bis F-20). Alle
CONFIRMED; F-12 und F-13 zusätzlich CONFIRMED-by-Code (kein Exec-Repro, da
GUI-/Medien-Stack erforderlich). Security-Report-Overlap: F-18 = S-9, F-19 =
S-14, F-14 = S-18; bereits Lead-gefixt: S-1 bis S-4 (siehe Abschnitt unten).

---

## Findings

### F-1 · important · `app/workers/analysis_worker.py:146` / `:209-231` vs. `app/duplicates/lsh.py:24-29,78` · Contract

**Problem:** `lsh.group_candidates` liefert eine `list[CandidatePair]`
(dataclass `file_a/file_b/hamming`, `lsh.py:24-29,78`). `_normalize_groups`
(analysis_worker.py:209-231) kennt nur dict, list-of-dicts, int, set, tuple und
gibt für jeden unbekannten Typ `return []` (:231). Ein `CandidatePair` fällt
hindurch → die Phase-2-Gruppe wird zu `[]`. Zusätzlich fehlt im Worker das
hamming→Kategorie-Mapping (B/C/E); `group.category` fällt pauschal auf C
(:151-155).

**Reproduktion:** `_normalize_groups([CandidatePair(1, 2, 3)])` → `[]` (Exec-
Repro, verifiziert). Die Tests decken das nicht ab, weil sie einen Stub mit
dict-Gruppen füttern; der REAL-Provider (`lsh.group_candidates`) ist im
AnalysisWorker-Pfad nie im Test verdrahtet (Worker GUI-seitig nicht
angeschlossen → latent).

**Fix:** CandidatePair-Zweig in `_normalize_groups` (→ `CandidatePair(file_a,
file_b, hamming)` bzw. direkte Zuordnung) und Kategorie aus dem Hamming-Wert
(≤5 → B, ≤10 → C, sonst `bucket_limit`-Prüfung) statt Category-Fallback C.
Beide Fixe greifen erst, wenn der AnalysisWorker tatsächlich verdrahtet wird.

**CONFIRMED** (Code + Exec-Repro).

### F-2 · nit · `app/workers/analysis_worker.py:125-126` vs. `app/duplicates/phash.py:108-109` · Performance (doppelte Writes)

**Problem:** `compute_for_file` (phash.py:108) persistiert bereits
`repos.phash.set(fid, ...)` und `repos.lsh.replace_bands(fid, ...)` (:109).
Der AnalysisWorker ruft danach NOCHMAL `phash.set` (:125) und
`lsh.replace_bands` (:126) auf → pro Datei zwei zusätzliche
INSERT/UPDATE-Commits (jeweils eigene Transaktionen, repositories.py:306/339).

**Reproduktion:** Code-Pfad-Verfolgung: phash.py:92-109 (persistiert) →
analysis_worker.py:118 (`compute_for_file`) → :125-126 (setzt identische
Werte erneut).

**Fix:** In analysis_worker die zwei `set`/`replace_bands`-Aufrufe streichen
(oder umgekehrt in phash.compute_for_file) — eine Quelle der Wahrheit.

**CONFIRMED** (Code).

### F-3 · nit · `app/duplicates/video_fp.py:203` / `:231` / `:249` · Performance (kein Fingerprint-Cache)

**Problem:** `stage_d` berechnet `todo = [m for m in videos if m.duration_s <= 0
or not m.full_path]` (:203) — genutzt nur als `len(todo) or 1`-Nenner für
`on_progress` (:249), **nicht** zum Filtern. Danach werden ALLE Videos bei
JEDEM Stage-D-Lauf erneut gefrobt (`_probe_cached` 2× pro Member: :208
bucketing, :231 fingerprinting) und Frames re-dekodiert. Es existiert kein
Fingerprint-Cache: die `video_fingerprints`-Tabelle fehlt in 0001_init.sql;
`_probe_cached` heißt nur `ffprobe_json` + `media.set_av` (:268-275).

**Reproduktion:** Code-Pfad: stage_d iteriert `videos=iter_all` (:201), ruft
pro Member `_probe_cached` (:208, :231) — kein `video_fingerprints`-Lookup.
Grep: `video_fingerprints` kommt nur in video_fp.py:15 als Kommentar vor
("Fingerprint-Spalte der DuplicateGroup; video_fingerprints-Tabelle folgt dem
Schema" — Tabelle nie angelegt), nicht im Migration-Schema.

**Fix:** `video_fingerprints(file_id, fingerprint, computed_at)`-Tabelle via
Migration 0003; Fingerprint beim ersten Decode persistieren und bei erneutem
Stage-D-Lauf wiederverwenden; `todo`-Liste entweder für Progress-Zählung
verwenden (dann zählt todo statt videos) oder verwerfen.

**CONFIRMED** (Code + Grep).

### F-4 · nit · `app/duplicates/video_fp.py:140` · Korrektheit (benign)

**Problem:** Frame-Index `eq(n,{int(round(i * (duration * 25) / max(1, n_samples)))})`
— **hartcodiert 25 fps**. Bei 50/60-fps-Videos landen die Samples auf anderen
Zeitpunkten (Faktor 2/2,5 Verschiebung). Die Gruppierung bleibt konsistent
(identische Formel für beide Dateien), es ist also nur eine Präzisions-, keine
Korrektheits-Abweichung. `video_player.py` nutzt `DEFAULT_FPS = 25.0` (:41)
als separates, dokumentiertes Konstanten-Pendant.

**Reproduktion:** Code (`video_fp.py:140`); 60-fps-Clip mit identischem Sample-
Index → Frame an anderer Stelle (2,5× später) als bei 25-fps.

**Fix:** fps aus dem ffprobe-Ergebnis (`avg_frame_rate`) holen und in die
Formel einsetzen (im `_probe_cached`-Payload bereits vorhanden, wenn ffprobe
JSON geparst wird).

**CONFIRMED** (Code).

### F-5 · nit · `app/duplicates/sha256.py:35` / `:80-81` / `:91-143` · Architektur-Abweichung

**Problem:** `partial_sha256` (head+tail 4 MiB, :35) wird berechnet und via
`set_partial` persistiert (:80-81, ohne Commit), aber Stage A paart ausschließlich
über den **vollen** sha256 (:136-168). Der Partial-Hash ist nie als Vorfilter
genutzt — die Architektur (§4.1) sieht Partial-first vor: erst partial
vergleichen, nur bei Gleichstand full hashen. Der Index `idx_filehash_partial`
(0001_init.sql) bleibt ungenutzt.

**Reproduktion:** Code-Pfad: stage_a (:91) → `by_sha`-Grouping (:157-168) über
full sha256; kein `partial_sha256`-Vergleich in stage_a.

**Fix:** Stage A um Partial-Vergleich erweitern: `partial_sha256`-Paare mit
gleichem Partial-Hash gruppieren, vor dem Full-Hash die volle Datei nur bei
Partial-Gleichstand hashen (spart Full-Hash-I/O bei Duplikaten mit
unterschiedlichen Köpfen/Schwänzen nicht, aber bei identischen Duplikaten den
Full-Hash des bereits geordneten Bruders).

**CONFIRMED** (Code + Architektur §4.1).

### F-6 · nit · `app/duplicates/sha256.py:138-141` + `app/database/migrations/0001_init.sql:53-54` · Performance (SCAN + N+1)

**Problem:** `SELECT DISTINCT size FROM file_hashes WHERE sha256 != ''` (:138-140)
und `candidates_by_size` (:290) laufen beide über `file_hashes` **ohne size-
Index** → `SCAN file_hashes` + TEMP B-TREE (EXPLAIN QUERY PLAN verifiziert).
Zusätzlich `media.get` (:151) und `hashes.get` (:157) **pro Member** = N+1.

**Reproduktion:** EXPLAIN QUERY PLAN gegen die gemigrierte DB (Repro verifiziert):
`DISTINCT size` → SCAN file_hashes + TEMP B-TREE; `candidates_by_size` → SCAN
file_hashes (kein size-Index); `idx_filehash_partial` (0001_init.sql:54) deckt
nur partial_sha256, nicht size.

**Fix:** Migration 0003: `CREATE INDEX idx_filehash_size ON file_hashes(size)`;
`candidates_by_size`-/Member-Abfragen durch `WHERE size IN (...)`-Batch bzw.
JOIN ersetzen (media/hashes je Member-Query je Gruppe cachen).

**CONFIRMED** (Code + EXPLAIN).

### F-7 · nit · `app/duplicates/phash.py:195-197` · Performance (bucket_limit pro Paar)

**Problem:** In der Pairing-Schleife (:175-213) wird pro Kandidatenpaar
`lsh.bucket_limit(p, limit, exclude_file_id=fid)` (:195-196) aufgerufen — 8
zusätzliche Band-Queries pro Paar, obwohl `find_candidates` (:177) dieselben
Bänder bereits abgefragt hat. Der gelieferte `limited`-Wert wird verworfen
(nur None-Check :197).

**Reproduktion:** Code-Pfad: find_candidates (:177) → hamming64 (:187) →
bucket_limit (:195) pro Iteration; der gelieferte `limited`-Wert wird nur per
None-Check (:197) verworfen.

**Fix:** Bucket-Größen einmalig cachen (z. B. `LshRepo.stats` :374 liefert
bereits Band-Größen) oder `band_size`-Lookup je Band statt 8 Queries pro Paar.

**CONFIRMED** (Code).

### F-8 · nit · `app/duplicates/pipeline.py:81-83` · Performance (Materialisierung)

**Problem:** `rows = list(repos.media.iter_all(source_id=src_id))` (:81)
materialisiert ALLE MediaFiles einer Quelle, nur um `len(rows)` und
`sum(r.size for r in rows)` (:82-83) zu bilden. `MediaRepo.count` (:206) und
`size_totals` (:217) sind SQL-Seitige Alternativen (aggregiert, eine Query).

**Reproduktion:** Code-Pfad + Repos-Signaturen (repositories.py:206/:217).

**Fix:** `update_counts(src_id, repos.media.count(src_id),
repos.media.size_totals(src_id))` statt `list(iter_all(...))`.

**CONFIRMED** (Code).

### F-9 · nit · `app/database/repositories.py:346-372` · Style/DB

**Problem:** `LshRepo.find_candidates` (:350) und `LshRepo.bucket_limit` (:363)
wickeln **reine Reads** in `with self.con` — jeder Aufruf erzeugt BEGIN/COMMIT-
Roundtrips, obwohl nichts geschrieben wird. Harmlos (sqlite3 startet die
Transaktion lazy), aber unnötig.

**Reproduktion:** Code (`with self.con:` um SELECT-only-Blöcke).

**Fix:** `with self.con` in beiden Methoden entfernen (Reads laufen autocommit,
`con.row_factory` unverändert).

**CONFIRMED** (Code).

### F-10 · nit · `app/scanner/walker.py:257` / `:266` / `:301-339` · Resume-Semantik (kein Bug)

**Problem/Befund:** Der Ordner-Cursor (`cursor:dir:X`) wird beim Subdir-Push auf
den **Eltern-Ordner** gesetzt (:257) und beim Ordner-Betreten (:266);
`_resume_start` (:301-339) dokumentiert (:316-319): "Der Ordner-Startpunkt ist
der Cursor-Ordner selbst … identische Reihenfolge, keine Doppel (Dedup via
Unique-Index fängt Rest ab)." Cancel **vor** dem ersten `save_cursor` (:145-149,
alle 200 Dateien, :187) setzt den Cursor auf Start/"" → der nächste Lauf
wiederholt das Band; Unique-Index dedup → harmlos.

**Reproduktion:** Tests `test_scan_resume.py` (cancel_midwalk, resume_after_
cursor) grün; Doku-Block :316-319; `save_cursor`-Ruf im Dir-Loop (:257/:266).

**Fix:** keiner nötig — im Bericht als "geprüft, kein Bug" dokumentiert.

**CONFIRMED** (Code + Tests + Doku).

### F-11 · nit · `app/scanner/walker.py:365-366` + `app/core/volumes.py:63-64` · Korrektheit (Twin-Rebind, edge)

**Problem:** `attach_source` sucht per `find_by_identity(vi.serial, vi.label,
exclude_root=root_path)` (:365-366) nach einer Twin-Quelle. `volume_info`
liefert `None` nur bei `serial == 0` **und** leerem Label (:63-64) → `serial=0`
+ Label ist möglich. Eine fremde Quelle mit derselben 0-Serial und gleichem
Label (z. B. anderes Volume im selben System) wird als Twin erkannt →
falscher Rebind.

**Reproduktion:** Code-Pfad (volumes.py:63-64 + repositories.py:64-71
`WHERE volume_serial=? AND volume_label=? AND lower(root_path) != lower(?)`);
`find_by_identity` ORDER BY id LIMIT 1.

**Fix:** Twin-Rebind gegen Pfad-Plausibilität absichern (z. B. `drives_match`
bzw. Root-Verzeichnis-Check) oder serial==0 nur rebinden, wenn der Root-Pfad
identisch/verwandt ist.

**CONFIRMED** (Code).

### F-12 · nit · `app/viewer/video_player.py:158-182` · UX/Ressourcen (Backend-Switch)

**Problem:** Der QT→FFMPEG-Backend-Wechsel (`_activate_ffmpeg` :170-182)
cleared/stopped den `QMediaPlayer` nicht: `setSource` (:161-166) bleibt auf der
alten Quelle; bei einer QT→FFMPEG-Umschaltung könnte Audio weiterlaufen (Media-
Player bleibt in `statePlaying` / Source gesetzt).

**Reproduktion:** Code-Pfad: `open()` (:144) QT-Pfad setzt Source (:161-166);
FFMPEG-Pfad (:158-159, :170-182) berührt `_media` nicht; `_on_media_error`
(:247-253) → `open(force_ffmpeg=True)` (:253).

**Fix:** Im FFmpeg-Zweig `self._media.setSource(QUrl())` (bzw. stop) aufrufen.

**CONFIRMED-by-Code** (kein Exec-Repro, da Media-Backend erforderlich).

### F-13 · nit · `app/gui/pages/viewer_page.py:141-154` + `app/viewer/image_view.py:195` · Leak/Design (ImageViewSync)

**Problem:** `_apply_sync` (:141-154): `if not self.chk_sync.isChecked():
return` (:142-143) — beim **Ausschalten** der Sync-Checkbox wird nur
`self.sync = None` (:154) gesetzt, der alte `ImageViewSync` bleibt funktional;
die Views in `sync._views` sind nicht entfernt. Beim Wiedereinschalten
erzeugt `ImageViewSync()` (:146) eine neue Instanz ohne `remove` der alten.
`_rebuild` (:128-139) deleteLater'te Panels bleiben im alten Sync-`_views`
liegen. `ImageViewSync.remove` (image_view.py:195, disconnect +
set_sync_group(None)) existiert, wird aber von viewer_page nie aufgerufen.

**Reproduktion:** Code-Pfad + Grep (`remove(` in viewer_page: kein Treffer).

**Fix:** Vor Toggle-OFF/Rebuild je Panel `old.sync.remove(view)` aufrufen
(und die alte Sync-Instanz verwerfen), bevor `self.sync = None` gesetzt wird.

**CONFIRMED** (Code + Grep).

### F-14 · nit · `app/workers/thumb_worker.py:82` / `:106` · Thread-Sicherheit

**Problem:** `ThumbPool._active` wird in `submit` (:82, Main-Thread) mit
`+= 1` hochgezählt und in `_on_result` (:106, Worker-Thread) **ohne Lock** mit
`-= 1` heruntergezählt — `+=`/`-=` auf einem Attribut ist unter GIL/Threads
nicht atomar garantiert. Security-Report S-18 deckt denselben Punkt ab.

**Reproduktion:** Code (:82 vs. :106); security_report.md S-18.

**Fix:** `threading.Lock` um den Counter (wie `_results` :107-108 schon) oder
`itertools`/Counter-Queue.

**CONFIRMED** (Code + security S-18).

### F-15 · nit · `app/duplicates/phash.py:108-109` + `app/database/repositories.py:306` / `:339-344` · Transaktions-Atomicität

**Problem:** `PhashRepo.set` committet (:306), `LshRepo.replace_bands` startet
eigene Transaktion (:339). Zwei separate Transaktionen **pro Datei** in
`compute_for_file`. Crash zwischen beiden: phash persistiert, Bands fehlen →
`unhashed_image_ids` (:317) prüft nur `perceptual_hashes` (p.file_id IS NULL) →
das Bild taucht nie wieder als LSH-Kandidat auf (**stiller Miss**, kein
Fehler-Eintrag).

**Reproduktion:** Code-Pfade + repositories.py:306/:317/:339.

**Fix:** `replace_bands` in die `phash.set`-Transaktion holen (oder eine
gemeinsame "persist image hash + bands"-Transaktion in phash.py:108-109).

**CONFIRMED** (Code).

### F-16 · nit · `app/gui/pages/scans_page.py:71-77` · Performance (Seitenwechsel)

**Problem:** `_fetch` (:71-77) ruft `list_recent(500)` (:72) und slicet dann
per Python (:76) — bei jedem Seitenwechsel werden 500 Zeilen aus der DB geholt,
obwohl `PagedModel` (:59-64, offset/page_size) schon paginiert.

**Reproduktion:** Code-Pfad (scans_page.py:72/:76 + paged_table.py:59-64).

**Fix:** Repo-Seite `list_paged(offset, page_size)` (Muster aus
`GroupRepo.list_paged` :438) für Scans verwenden.

**CONFIRMED** (Code).

### F-17 · nit · `app/database/connection.py:82-87` · backup_db

**Problem:** `backup_db` macht `os.remove` + `VACUUM INTO ?` (:86) **ohne
in_transaction-Check**; `VACUUM INTO` wirft bei offener Transaktion. Nur der
Test ist gehärtet (test_schema.py:180 `con.commit()` vor `backup_db`), die
Funktion selbst nicht.

**Reproduktion:** Code-Pfad + test_schema.py:174-183 (Commit als Fix im Test).

**Fix:** `if con.in_transaction: con.commit()` vor `backup_db`-Body.

**CONFIRMED** (Code).

### F-18 · nit · `app/database/connection.py:73-77` · Migration (Security S-9)

**Problem:** `INSERT OR IGNORE INTO schema_migrations` (:76) läuft **außerhalb**
der Migrationstransaktion (`with con` :73 endet vorher). Bei einem Crash
zwischen Transaktions-Commit und Version-INSERT läuft die Migration im nächsten
Pass erneut — idempotent (`INSERT OR IGNORE`), aber unsauber. Security-Report
S-9.

**Reproduktion:** Code-Pfad + security_report.md S-9.

**Fix:** Version-INSERT in die `with con`-Transaktion der jeweiligen Migration
ziehen.

**CONFIRMED** (Code + security S-9).

### F-19 · nit · `app/gui/pages/viewer_page.py:71-82` + `app/viewer/thumbs.py:29-32` · Cache-Key-Drift (Security S-14)

**Problem:** `make_thumbnail_from_path` (:71-82) berechnet `key =
sha256(path...[:32]` (:77) — **ungenutzt**; konstruiert `MediaFile(id=None, …)`
(:78-79) → `make_thumbnail` nutzt `cache_key_for(MediaFile)` =
`sha256(rel_path|size|mtime)` (thumbs.py:29-32). Zwei Keys → Drift:
`"bd0599…"` vs. `"c9c734…"` (Exec-Repro verifiziert). Der Fast-Path
`media.thumb_key` (:80-83) wird nie getroffen, weil `thumb_key` nie persistiert
wird (→ F-20).

**Reproduktion:** Exec-Repro (post-compaction verifiziert): `make_thumbnail_
from_path` berechnet `"bd0599…"`, `cache_key_for(MediaFile)` liefert
`"c9c734…"`.

**Fix:** `make_thumbnail_from_path` auf den MediaFile-Key umstellen (bzw.
`cache_key_for` als Single Source of Truth; den ungenutzten `key`-Zeilen-
Vorberechner :77 streichen).

**CONFIRMED** (Code + Exec-Repro + security S-14).

### F-20 · nit · `app/database/repositories.py:269` (reset_full) / `:159` (set_thumb_key) · Toter Code

**Problem:** `HashRepo.reset_full` (:269) und `MediaRepo.set_thumb_key` (:159)
werden von app/, tests/, scripts/ **nirgends** aufgerufen (Grep-Sweep). Folge
aus S-14: `thumb_key` wird nie gesetzt → `make_thumbnail`-Fast-Path
(thumbs.py:80-83) ungenutzt.

**Reproduktion:** Grep über app/, tests/, scripts/ (0 Aufrufer, verifiziert).

**Fix:** Entweder `reset_full`/`set_thumb_key` verdrahten (z. B. Thumb-Worker
persistiert thumb_key → Fast-Path aktiv) oder entfernen.

**CONFIRMED** (Grep).

---

## Bereits vom Lead gefixt (S-1..S-3, security_report + PROGRESS)

Im Review-Kontext gefunden, aber **bereits korrigiert** (Lead, security-Report-
Triage; dokumentiert in PROGRESS.md "S-1..S-4 sofort gefixt" + security_report.md):

- **S-1** `app/gui/pages/scans_page.py:106-107` — `ScanWorker(self.ctx, job_id)`
  → TypeError; jetzt 3-arg-Ctor `ScanWorker(ctx.paths.db_path, ctx.config,
  job_id)`. (Repro `ScanWorker(Ctx(), 7)` → TypeError war der Originalbefund.)
- **S-2** `scans_page.py:110` — `finished.connect` (QThread.finished = Exit-Code)
  → `summary.connect`.
- **S-3** `scans_page.py:23-25/:113/:118-121` — `drain_signals` GUI-seitig nie
  aufgerufen → Drain-Timer 250 ms (`_drain_timer` QTimer + `_drain` :118-121),
  sonst friert Live-Progress auf 0.
- **S-4** `sources_page._remove` — Text vs. FK CASCADE (medien_count +
  CASCADE-Hinweis).
- **test_schema.py** — Row-Vergleich + `con.commit()` vor `backup_db` (:180,
  siehe F-17).
- **run_tests.py** — Exit 3221226505 (0xC0000409) annotiert (S-23).

Der Lead hat die S-1..S-3-Repros **vor** diesen Fixes in den Review-Daten
erfasst (ScansPage-2-arg-Repro → TypeError); der Review bestätigt die Fixes
gegen den aktuellen Stand (174 passed/1 skipped). Der Lead-Fix-Overlap mit
`test_decisions.py` (parallel umgeschrieben, 03:57→04:01) wird im Abschnitt
"Suite-Status / Nicht-Bugs geklärt" dokumentiert.

## Suite-Status / Nicht-Bugs geklärt

- **Volllsuite:** 174 passed / 1 skipped / 0 failed (zweiter Lauf). Erster Lauf
  7 failed/167 passed, weil `test_decisions.py` parallel umgeschrieben wurde
  (mtime 03:57→04:01, 483→499 Zeilen) — Lead-Fix-Overlap, nicht Produkt-Bug.
  Repro: alter Fixture-Datensatz → `select_original` = 1; aktuelle Daten → 3 ✓.
- **Migration 0002a/b/c:** alle drei laufen im ersten Pass (seen-Set pro
  Präfix), `schema_migrations`-Version 2 einmal — kein Bug.
- **Row == tuple** (tests): `sqlite3.Row` vergleicht tuple-gleich — kein Bug.
- **Walker-Dir-Cursor-Semantik:** Tests (test_scan_resume) + Doku-Block korrekt
  (F-10).
- **`_normalize_groups`-Doku** betrifft nur compute_for_file, nicht die
  Contract-Frage (F-1 ist der echte Mismatch).
- **Originaldatei-Schutz:** alle Medien-Öffnungen "rb" (security AST-Sweep +
  thumbs.py:94 Pillow-Decode, `_atomic_jpeg` schreibt nur in cache/).
- **signed-64:** `_u64_to_i64`/`_i64_to_u64` korrekt (Runde-2-Befund bestätigt).

## Offene Punkte / Triage-Vorschlag

1. **Sofort (bei Verdrahtung AnalysisWorker):** F-1 (+F-2) — der einzige
   important-Befund, Contract-Mismatch `group_candidates`↔`_normalize_groups`.
2. **Vor 60k-Perf-Auswertung/Next-Release:** F-6 (size-Index, EXPLAIN-
   verifiziert) + F-8 (Materialisierung) + F-7 (bucket_limit pro Paar).
3. **Nächste Migrationswelle 0003:** F-3 (video_fingerprints) + F-6 (Index).
4. **Security-Triage-Overlap (S-9/S-14/S-18):** F-18, F-19, F-14 — zusammen mit
   den security-Report-Fixes erledigen.
5. **Rest (nit):** F-4, F-5, F-9, F-11, F-12, F-13, F-15, F-16, F-17, F-20.

---

## Verifikations-Methodik (Kurzfassung)

- **Statik:** voller Lesepass über app/duplicates/{sha256,phash,lsh,video_fp,
  scoring,pipeline}.py, app/database/{repositories,connection}.py +
  migrations/0001_init.sql, app/scanner/walker.py, app/workers/*.py,
  app/viewer/*, app/gui/pages/{viewer,scans,duplicates}_page.py,
  app/core/{volumes,models}.py, tests (test_decisions/test_scan_resume/
  test_schema/conftest).
- **Exec-Repros:** `_normalize_groups([CandidatePair(1,2,3)]) == []`;
  `ScanWorker(Ctx(), 7)` → TypeError (S-1); Thumb-Key-Drift (bd0599 vs. c9c734);
  `select_original` alte/neue Testdaten (1 vs. 3).
- **EXPLAIN QUERY PLAN:** `DISTINCT size FROM file_hashes` → SCAN + TEMP
  B-TREE; `candidates_by_size` → SCAN file_hashes (kein size-Index);
  `lsh_bands` → SEARCH USING INDEX idx_lsh_band ✓; `iter_unhashed` → SCAN m +
  PK-LEFT-JOIN ✓.
- **Grep-Sweeps:** `reset_full`/`set_thumb_key` (0 Aufrufer), Mutationsorte
  (config.py:77, connection.py:85, thumbs.py:41/45), `remove(` in viewer_page.
- **Suite:** Volllsuite 2× (`scripts/run_tests.py -q --color=no`): 7 failed/167
  (Lead-Fix-Overlap) → **174 passed / 1 skipped / 0 failed**.
- **mtime-Sweep** über app/**/*.py (Sweep-Korrektur: conftest 23:51 älter als
  die meisten GUI-Files → kompletter Sweep statt `find -newer`).