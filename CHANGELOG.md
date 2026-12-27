# Changelog — Media Duplicate Manager

Neueste Version oben. Format: SemVer `0.x.0` je Meilenstein (Rollen-Definition
mdm-docs), Datumsangaben DD.MM.YYYY.

---

## [Unveröffentlicht]

### Hinzugefügt
- Quellen: Ordner per Drag & Drop hinzufügen; bis zu 20 Quellen statt 4
- Quellen: doppelt erfasste (gleiche oder verschachtelte) Ordner rot, mit Auswahl, welche Quelle bleibt
- Einsortieren und Rückgängig: zweiter Fortschrittsbalken für die aktuelle Datei (Art, Name, Größe, Schritt)

---

## [0.3.0] — 27.12.2026

### Hinzugefügt
- Oberfläche Deutsch/Englisch, Hilfe (F1), Abfrage zur DB-Sicherung beim Beenden
- Scans löschen/zurücksetzen, Kennzeichnung erfasster Ordner (DubScan_)
- Höhere Auflösung als Original bevorzugt, Warnung bei Übergröße
- Sicherheitsprüfung, Markierung defekter Dateien, Verschieben nach „defekt“
- Windows-EXE über build_exe.bat

## [0.2.0] — 26./27.12.2026 — Fundament + Pipeline + GUI (in Arbeit)

### Hinzugefügt
- **Kern** (`app/core/`): AppConfig (Defaults, FFmpeg-Auto-Discovery, KI-Block),
  ApplicationPaths (Projektstamm-Erkennung, Cache-Pfade), VolumeIdentifier
  (GetVolumeInformationW → Serial+Label für Laufbuchstaben-Wechsel),
  Domänen-Modelle (10 Klassen), setup_logging + QtLogHandler (core Qt-frei)
- **Datenbank** (`app/database/`): connection.py (WAL, synchronous=NORMAL,
  busy_timeout, FK, mmap 256 MiB, cache 64 MiB, Row-Factory), Migrationen
  (`migrations/0001_init.sql`: 13 Tabellen + 14 Indizes), Repositories
  (Source/Media/Hash/Phash/Lsh/Group/Decision/Job/Settings/Error + Aggregat,
  signed-64-Bit-Konversion für Phash), `scripts/init_db.py`, backup_db
- **Scanner/Dubletten** (`app/scanner/`, `app/duplicates/`): Walker mit
  Resume-Cursor + Cancel, SHA-256 (partial+full), dhash/phash + LSH
  (8×8-Bänder, Pigeonhole, Bucket-Limit), Video-Fingerprint (Frame-Hashes),
  Stage-A/B/C/D/Pipeline, Original-Scoring (`select_original`)
- **Viewer/AI/Workers** (`app/viewer/`, `app/ai/`, `app/workers/`):
  Thumbnails (256 px, Cache), ImageView + ImageViewSync (2–4 Panels),
  VideoPlayer (Qt-Multimedia + FFmpeg-Frame-Backend), AiClient (chat/
  rate_group/test_connection), ScanWorker/ThumbPool/AnalysisWorker
- **GUI** (`app/gui/`): Theme (Light/Dark-QSS), AppContext, PagedTable
  (fetch-basiert), 8 Seiten (Dashboard, Quellen, Scans, Dubletten, Viewer,
  Entscheidungen, Einstellungen, Protokolle), MainWindow (Icon-Navigation,
  Signal-Verdrahtung, Theme-Toggle), `app/main.py` (--cli-smoke, --dark)
- **Skripte/Tools**: scripts/run_tests.py (pytest_env + Root + offscreen),
  scripts/generate_testset.py, tools/project_dashboard.py (http://127.0.0.1:8090),
  tools/project_metrics.py (Transcript-KPIs)
- **Tests**: 13 Dateien, 139 Tests (conftest: pytest_env, offscreen, qapp-
  Fixture, tmp-DB/Repos/Testpfade, trepos); 138 passed / 1 skipped;
  test_gui_smoke (6), test_workers (7), scanner/sha256/phash/lsh/grouping/
  scan_resume/missing_drives/broken_media/no_mutation/video_fp (83)
- **Agenten** (`.claude/agents/`, Workspace): mdm-coder, mdm-reviewer,
  mdm-quality, mdm-security, mdm-docs

### Geändert
- `QMediaContent` → `setSource(QUrl)` (PySide6 6.11 Qt6-Multimedia)
- `QImage.fromData` → `QImage(w, h, Format)` + ScanLine-Kopie (Overload-Fix)
- `Qt.RenderHint` → `QPainter.RenderHint`; QStyle-Icons → StandardPixmap-Enum
- logs_page: QHBoxLayout→QVBoxLayout-Panel, Signal→_RecordSignal-Adapter

### Behoben
- OverflowError bei Phash >2^63 (signed-64-Bit-Konversion)
- repositories-Paket shadowte repositories-Modul (leeres `__init__.py` entfernt)
- run_migrations fehlender Default-Argument
- `Signal`-Imports sources/duplicates; `setOrientation` auf QHBoxLayout (logs)

### Bekannt (offen)
- Qt-Shutdown-Abort (0xC0000409, test_video_player_smoke isoliert reproduzierbar):
  alle Tests green, nur Prozess-Exit stirbt (nativer PySide6-Dealloc nach
  Qt-Teardown) — Agent-2/Lead-Domain, kosmetisch
- B/C-Überschneidung E2E: identische Fingerprint-Hex in der Gruppenliste
  (Mischklassifikation pro Bucket-Pfad) — funktional korrekt, kosmetisch
- `changed`-Semantik: MediaRepo.upsert liefert für neue Zeilen
  (id, True, True) → frischer Walk meldet changed=n (Repo-Konvention)

### Erledigt (Runde 2/2.5)
- Contract-Mismatch compute_for_file → Signatur-Toleranz (_call_compute)
- GroupRepo.create: Kategorie-Enum (DuplicateCategory) durchgängig
- QSignalSpy → .at(idx)/.count() (nicht subscriptable/iterierbar)
- Walker-Resume/Cancel-Test-Drift → Walker-Rewrite (Resume-Semantik
  Datei-/Ordner-Cursor, Cancel-Latenz je Batch)
- generate_testset: kalibrierte Motive (checkerboard/noise/streifen/shapes+Noise)
- run_tests.py: unbuffered (-u) + Exit-Code-Report
- attach_source: Twin-Rebind bei Volume-Identitäts-Match (3-stufig)

### Erledigt (Runde 3 — Review-Fix-Welle, 27.12.2026)
**Security (mdm-security, 0 high / 4 medium / 12 low):**
- S-1 `scans_page._start`: ScanWorker(self.ctx, job_id) → TypeError beim
  ersten Klick → `ScanWorker(ctx.paths.db_path, ctx.config, job_id)`
- S-2 `scans_page`: `finished.connect` (QThread.finished = Exit-Code) →
  `summary.connect`; Cancel-Label mit a/b/c/d_groups + Cancel-Flag
- S-3 `scans_page`: drain_signals GUI-seitig nie aufgerufen → 250-ms-Drain-
  Timer (Live-Progress frier sonst auf 0)
- S-4 `sources_page._remove`: Text vs. FK CASCADE → Dialog zeigt
  media.count(source_id) + CASCADE-Hinweis
- S-23 run_tests.py: Exit 3221226505 (0xC0000409) annotiert

**Review (mdm-reviewer, 1 important / 19 nit, alle CONFIRMED):**
- F-1 `analysis_worker._normalize_groups`: CandidatePair (file_a/file_b/
  hamming) nicht kenntlich → Duck-Typing-Zweig + Hamming→Kategorie
  (≤5→B, ≤10→C, sonst E)
- F-2 `analysis_worker`: Doppel-Write (compute_for_file persistiert bereits
  phash.set + lsh.replace_bands) → Worker-Seite gestrichen
- F-6 Migration 0003: `idx_filehash_size` (Stage-A-Vorfilter war Voll-SCAN)
- F-8 `pipeline`: update_counts materialisierte alle MediaFiles →
  size_totals(source_id) (SQL)
- F-9 `LshRepo.find_candidates/bucket_limit`: `with self.con` um reine Reads
  → entfernt (BEGIN/COMMIT-Roundtrips)
- F-12 `video_player._activate_ffmpeg`: QMediaPlayer bei Backend-Wechsel
  stoppen + setSource(QUrl()) (sonst Audio im Hintergrund)
- F-13 `viewer_page._apply_sync`: alter Sync nicht abgemeldet →
  sync.remove(view) vor Toggle-OFF/Rebuild
- F-14 `thumb_worker`: _active-Counter ohne Lock (Main vs. Worker-Thread) →
  threading.Lock
- F-15 `PhashRepo.unhashed_image_ids`: Self-Healing — "Phash da, Bänder
  fehlen" gilt jetzt als unbehandelt (Crash-Fenster zwischen zwei
  Transaktionen)
- F-17 `backup_db`: con.in_transaction → commit vor VACUUM INTO
- F-18 `run_migrations`: Version-INSERT in die Migrationstransaktion
  (Crash-Fenster geschlossen)

**Quality (mdm-quality, 182 passed / 1 skipped, +44 Tests):**
- test_decisions.py neu (27), test_missing_drives +7, test_no_mutation +1
  (S-5: AST-Sweep war No-op — _MUTATORS-Format-Fix)
- drives_match Mischfall dokumentiert (Serial 0 = unknown, Label-Fallback)

**Tests-Anpassungen (Folge der Fix-Welle):**
- test_workers: compute_for_file-Stub persistiert jetzt (F-2-Vertrag)
- test_schema: 19 Indizes, Versionen [1,2,3], 0003 in Dateiliste
- test_no_mutation: Whitelist connection.py:85→91 (F-17-Verschiebung)

### Diagnose B-Gruppen-Overgrouping (E2E-Smoke, 26./27.12.2026)
- 8 **einfarbige** Bilder → 22 B-Gruppen (statt ~2). **Befund: Test-Input
  degeneriert, Pipeline korrekt.** Alle 28 File-Paare Hamming 0–1 (flache
  Bilder), 6 davon bereits in A-Gruppen → die restlichen 22 werden je einmal
  in einer B-2er-Gruppe geführt. known_pairs/cid<fid/Pair-Addition greifen
  wie spezifiziert.
- Gegenprobe (texturierte Motive, generate_testset-Stil: orig/copy/resize95/
  bright je 2 Motive) → 10 B-Gruppen, alle **innerhalb** der Motive (Motiv-
  vs.-Motiv Hamming > 5) — keine跨-Motiv-Übergänge.
- Konsequenz für Tests: generate_testset/E2E-Tests brauchen **texturierte**
  Motive; B-Gruppen-Erwartung = 2er-Gruppen je Variante-Motiv-Kombination.
  (Agent 1: kalibrierte Motive erledigt — E2E 24 Bilder → 6 A + 37 B + 12 C.)
- `hamming64` signed-sicher (Maske 0xFFFF…), `bands_of` unsigned-sicher —
  Phash-Signed-Storage kein Bug.

---

## [0.1.0] — 26.12.2026 — Grundgerüst + Phase-1-Analyse

### Hinzugefügt
- Projektstruktur app/{core,gui,scanner,duplicates,viewer,ai,workers,database},
  config, data, cache, logs, tests, docs, scripts; VERSION 0.1.0
- pytest in tests/pytest_env installiert
- Phase-1-Architektur-Report (15 Kapitel): Schichten, 13 Tabellen, Stufen
  A–D, LSH, Kategorien A–E, Viewer, Dateischutz, Performance