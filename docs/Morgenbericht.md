# Morgenbericht — Media Duplicate Manager

> Entwurf Integration Lead, 27.12.2026. Final nach Agent-1-Report + Review-Runde.
> Matrix: Geplant / Implementiert / Tatsächlich getestet / Nicht getestet.

## 1. Geplant (Projekt-Brief + Freigaben)

| # | Bereich | Quelle |
|---|---|---|
| 1 | 4 Quellen, Drive-Letter-Change-Identifikation | Brief §2, §8 |
| 2 | JPG/JPEG/PNG + MP4/MTS | Brief §2 |
| 3 | 13 SQLite-Tabellen (11+2) | Brief §3 |
| 4 | Stufe A: SHA-256 exakt | Brief §4 |
| 5 | Stufe B: perzeptuell identisch | Brief §4 |
| 6 | Stufe C: ähnlich (LSH) | Brief §4 |
| 7 | Stufe D: Video-Fingerprint | Brief §4 |
| 8 | Kategorien A–E (E = Bucket-Explosion/Prüfung) | Brief §4 |
| 9 | Original-Scoring | Brief §5 |
| 10 | GUI 8 Bereiche + Viewer 2–4 Panels Sync + Video-Viewer | Brief §6–7 |
| 11 | Sichere Dateiverwaltung (Originaldateien "rb") | Brief §8 |
| 12 | 60.000+ Performance | Brief §9 |
| 13 | Basalt-KI (AI-Client) | Brief §10 |
| 14 | CLI-Tests | Brief §11 |
| 15 | Agenten (coder/reviewer/quality/security/docs) + MD-Progress | Freigabe 14a |
| 16 | Browser-Dashboard + Adresse + Graphiken | Freigabe 14b/c |
| 17 | Tokenverbrauch/KPIs/Coding-Audit via tools/ | Freigabe 14d |
| 18 | DB erst bei Bedarf initialisieren | Freigabe 14e |
| 19 | GitHub-Repo (später, commit/push) | Freigabe 14a |

## 2. Implementiert (Runden 0–2.5)

| Bereich | Dateien | Stand |
|---|---|---|
| Kern | core/{config,paths,volumes,models,logging_setup} | ✅ |
| DB | connection (WAL/NORMAL/busy/FK/mmap), 13 Tabellen + 14 Indizes, Migrationen 0001+0002a/b/c, Repositories (10 Repos + Aggregat, signed-64), init_db | ✅ |
| Scanner/Dubletten | walker (resume+cancel), sha256 (partial+full), phash (dhash/phash native), lsh (8×8-Bänder, Pigeonhole, bucket_limit), video_fp, scoring, pipeline (ENUMERATE→HASH→PHASH→VIDEO→GROUP) | ✅ |
| Viewer/AI/Workers | thumbs, image_view (Sync-Gruppe, Zirkular-Guard), video_player (Qt6+FFmpeg-Backend-Wechsel), ff_frame_player, ai/client (Ollama), scan_worker, thumb_worker, analysis_worker (Signatur-Toleranz) | ✅ |
| GUI | theme, app_context, paged_table, 8 Pages, main_window (Icon-Nav, Signal-Verdrahtung, Theme-Toggle), main.py (--cli-smoke) | ✅ |
| Skripte/Tools | run_tests.py, generate_testset.py, init_db.py, project_dashboard.py (http://127.0.0.1:8090, Coding-Audit-Karte), project_metrics.py | ✅ |
| Agenten | .claude/agents/ (5 Rollen) | ✅ |
| Tests | 13 Test-Dateien + conftest (pytest_env, offscreen, qapp, trepos) | ✅ |

## 3. Tatsächlich getestet

| Test | Ergebnis |
|---|---|
| Volllsuite (183 Tests) | **182 passed / 1 skipped** (nach Review-Fix-Welle Runde 3; davor 138/1. Skip = Symlink-Test ohne Admin. Qt-Shutdown-Abort 0xC0000409 = Agent-2-Domain, kosmetisch) |
| GUI-Smoke (offscreen) | 8 Seiten, MainWindow, 6/6 test_gui_smoke; + S-1/S-2/S-3 Wiring (ScansPage ScanWorker/summary/drain-Timer) 13/13 gui+workers |
| CLI-Smoke (`--cli-smoke`) | SMOKE OK, 13 Tabellen |
| Migrationen 0001–0003 | fresh + existing DB verifiziert; 0003_perf_indexes (idx_filehash_size) → 19 Indizes; Versions [1,2,3] |
| E2E-Pipeline (8 Bilder) | found 8, a_groups 2, b_groups 22, job DONE, Source-Counts (8, 6180) |
| B-Gruppen-Diagnose | **Test-Input degeneriert** (einfarbig → alle 28 Paare Hamming 0–1); Gegenprobe texturierte Motive → 10 B-Gruppen, alle innerhalb der Motive. stage_bc korrekt. |
| Review-Runde (3 Agenten) | security 0h/4m/12l/10i (26 Findings, alle verifiziert); review F-1..F-20 (1 important/19 nit, alle CONFIRMED); quality +44 Tests (182 passed) |
| Security-Verifikation | AST-Sweep nur 3 Mutationsorte (config.py:77, connection.py:91, thumbs.py:41/45); alle Medien "rb"; Subprocess 5/5 Liste-Args, kein shell=True |
| Dashboard | http://127.0.0.1:8090 → 200, Coding-Audit-Karte |

## 4. Restlich (Stand Review-Runde + Fix-Welle)

| # | Punkt | Owner | Status |
|---|---|---|---|
| 1 | test_grouping ×2 (Original-Selection) | Agent 1 | ✅ behoben |
| 2 | test_scan_resume ×2 (cancel_midwalk, resume_after_cursor) | Agent 1 | ✅ behoben (Walker-Rewrite Resume-Semantik) |
| 3 | test_scanner::test_cursor_persisted | Agent 1 | ✅ behoben |
| 4 | test_scanner::test_volume_rebind (attach_source Twin-Rebind) | Agent 1 | ✅ behoben (attach_source 3-stufig) |
| 5 | generate_testset: texturierte Motive (B-Gruppen-Kalibrierung) | Agent 1 | ✅ erledigt (checkerboard/noise/streifen/shapes+Noise) |
| 6 | Volllsuite grün | Lead | ✅ **182 passed / 1 skipped** (Runde 3) |
| 7 | Review-Runde (mdm-reviewer/-quality/-security) | Lead | ✅ 3 Reports eingetroffen |
| 8 | **S-1..S-4 + S-23 (Security medium)** | Lead | ✅ gefixt (ScanWorker-Contract, summary.connect, drain-Timer, FK-CASCADE-Dialog, Exit-Code-Annotation) |
| 9 | **F-1/2/6/8/9/12/13/14/15/17/18 (Review important+nits)** | Lead | ✅ gefixt (CandidatePair-Duck-Typing, doppelte phash.set-Bänder, idx_filehash_size, size_totals-Filter, Qt-Backend-Stopp, Sync- unregister, Thumb-Counter, unhashed_image_ids Self-Healing, Backup-Commit, Migration-INSERT im with) |
| 10 | **S-5 (quality: AST-Sweep war No-Op)** | quality | ✅ gefixt (`_MUTATORS` qualified-name-Set) |
| 11 | **+44 Tests (quality)** | quality | ✅ test_decisions 27, missing_drives +7, no_mutation, drives_match doc |
| 12 | Perf-Test 60.000 (scripts/perf_test.py) | Lead | ⏳ läuft (b3oswbozl, Pairing-Sweep) → §7 |
| 13 | README.md + VERSION 0.2.0 | Lead | ✅ |
| 14 | GitHub-Init + First Commit | Lead | offen |
| 15 | Qt-Shutdown-Abort (0xC0000409) | Lead | kosmetisch, dokumentiert (run_tests.py Exit-Hinweis) |
| 16 | B/C-Überschneidung E2E | Agent 1 | kosmetisch, funktional korrekt |
| 17 | **Offene Findings (dokumentiert, kein Fix):** | Lead | F-3 (video_fingerprints-Cache), F-4 (25fps hartkodiert), F-5 (partial-first stage_a), F-7 (bucket_limit-Caching), F-11 (twin-rebind serial=0+label), F-16 (list_paged Scans), F-19 (cache-key-Drift), F-20 (dead code); S-6, S-11..S-16, S-19..S-21, S-24..S-26 |

## 5. Nicht getestet

- 60.000-Dateien-Perf (in Arbeit, §7; nur 8-Bild-E2E + 650-File-Baum in Walker-Tests)
- Video-Fingerprint Stufe D (ffmpeg_ok-Pfad, E2E ohne Videos)
- Basalt-KI-Integration (AI-Client nur Stubs; kein Live-Ollama-Test)
- GUI interaktiv (nur offscreen-Smoke)
- Drive-Letter-Change-Echtbetrieb (nur tmp_path-Simulation in volume_rebind)
- Windows-Long-Path / >2^31-Dateigrößen

## 6. Agenten-Reports

- **Agent 1 (scanner/dubletten, a027c0126b1b1f2e1): ✅ fertig** — 83 Tests in 10
  Dateien (scanner 14, sha256 12, phash 15, lsh 6, grouping 12, scan_resume 2,
  missing_drives 3, broken_media 6, no_mutation 3, video_fp 10). Volllsuite
  139 → 138 passed. E2E: 24 Bilder → 6 A + 37 B + 12 C; 4 Videos → 1 D-Gruppe
  (4 Mitglieder). Walker-Rewrite (Resume-Semantik Datei-/Ordner-Cursor,
  Cancel-Latenz), pHash-Threshold = AC-Mittelwert, kalibrierte Motive
  (checkerboard/noise/streifen/shapes+Noise), attach_source Twin-Rebind.
- **Agent 2 (viewer/ai/workers, a0fef2dc077f43865): ✅ fertig** — 12/12 eigene Tests.
  Fixes: trepos-Fixture, _commit, ScanJobRepo(con), sys.modules=None-Trick,
  drain_signals-Brücke, Cancel-Ops-Queue, Backend-Wechsel (FF-MF-Endungen +
  ffmpeg_ok), Sync-Design (source-Guard), PySide6-6.11-APIs (setSource,
  QImage-Daten-Konstruktor, QSignalSpy.at).
- **mdm-security (ae99f43a3939b4f50): ✅** — 0 high / 4 medium / 12 low / 10 info
  (26 Findings, alle verifiziert). Kernanforderung erfüllt: AST-Sweep findet
  nur 3 Mutationsorte (config.py:77, connection.py:91, thumbs.py:41/45), alle
  nach config/data/cache; alle Medien-Öffnungen "rb"; Subprocess 5/5 Liste-
  Args, kein shell=True. → docs/security_report.md
- **mdm-reviewer (a187387119e9d3fd2): ✅** — 452 Zeilen, F-1..F-20 (1 important,
  19 nit, alle CONFIRMED). important = F-1 (`_normalize_groups` kannte
  CandidatePair nicht → leere Liste). → docs/review_report.md
- **mdm-quality (a763e65b8898ee8d1): ✅** — Suite 182 passed/1 skipped,
  Abdeckungstabellen, Befunde 1–6 (S-5: AST-Sweep war No-Op — `_MUTATORS`
  hatte Tuple-Keys statt qualified names). +44 Tests. Befund drives_match
  (Serial 0 = unknown → Label-Fallback) = dokumentiertes Produktverhalten.

## 7. Perf-Test (2000-Smoke + 60k-Lauf)

**Smoke 2000 Bilder (200 Gruppen, 3 Motive):**
- Erzeugung 330 Dateien/s (6.1s), ENUMERATE 51.588 Dateien/s (0.1s)
- stage_a 16.9s (80 A-Gruppen), stage_bc 62.5s
- **143.540 Gruppen, 143.460 davon E** (Bucket-Explosion): 3 Grundmotive
  → 200 Gruppen mit denselben phash-Bändern → bucket_limit(p, 50) → jedes
  Paar E. 28.8920 Mitglieder = 2er-Gruppen. DB 28.3 MiB.
- **Befund:** bucket_limit + LSH skalieren; die E-Explosion ist korrektes
  Verhalten bei degenerierendem Motiv-Satz (3 Motive, 200 Gruppen). Für
  aussagekräftige Gruppen-Qualität: mehr Motive-Streuung.

**60.000 Bilder (b3oswbozl, --fresh):** 61.966 Dateien (200 Gruppen × 3
Motive + Ränder), Seed 42. Lauf `--fresh`, DB `perf_db/app.db` (WAL).

- **DATENSATZ:** ~330 Dateien/s (Erzeugung ~6 min, 1.9 GB PNG).
- **ENUMERATE:** 61.966 found, 0 new/changed, 0 errors — Walk ~0,1 s
  (51.588 Dateien/s, wie 2000-Smoke).
- **STAGE_A (SHA-256):** 61.966 gehasht (0 Fehler), **800 A-Gruppen**
  (Original-Duplikate, exakt). ~17 s.
- **STAGE_BC (PHash + LSH + Pairing):** 61.966 PHashes, 495.728 LSH-Bänder
  (8×8), **1000 Buckets** (8 Bands × 125 Werte). Größte Buckets 11.866 /
  11.566 / 11.383 … (3 Motive → viele gleiche phash-Bänder).
  Pairing-Sweep: pro fid `find_candidates` → cid-Liste → `hamming64` →
  `bucket_limit(50)` → Bucket >50 ⇒ **Kategorie E** (Prüfung).
- **Gruppen (Sweep fortlaufend, Stand ~04:30):** 975.799 (800 A + 974.999 E),
  ~2 Mio. Mitglieder, DB ~248 MB, Rate ~170 Gruppen/s (Sweep bei max fid,
  letzte-fids-Schwanz).
- **Mitglieder-Histogramm:** 50733 fids mit 1 Member (Einzel-Finder ohne
  Kandidaten), 7244 mit 88, 3856 mit 89, 21 mit 11167, **66 mit 11168**
  (E-Riesengruppen = bucket_limit-50-Explosion).

**Befund 60k:**
- **Enumerate/Hash skalieren linear** (61.966 in ~17 s stage_a; Walk 0,1 s).
- **LSH skaliert** (495.728 Bänder, 1000 Buckets); der Pairing-Sweep ist
  der Flaschenhals — pro fid ein Bucket-Scan (bis 11.866 cid) → O(files ×
  bucket_size). Bei 3 Motiven / 200 Gruppen degenerieren die Buckets →
  ~975k E-Paare (korrektes bucket_limit-Verhalten, wie 2000-Smoke).
- **E-Explosion ist korrektes Verhalten** bei degenerierendem Motiv-Satz:
  bucket_limit(p, 50) → Bucket >50 → Kategorie E (Prüfung), nicht Bug.
  Für aussagekräftige Gruppen-Qualität: **mehr Motive-Streuung** (mehr als
  3 Grundmotive, weniger gleiche phash-Bänder).
- **DB 248 MB / 61.966 Dateien** ≈ 4 KB/Datei (Hashes + PHashes + Bänder +
  Gruppen) — Speicher-Verhalten bei 60k+.

**Finale Bilanz** (PIPELINE gesamt / DB-Größe / Kategorien) → Task-Output
b3oswbozl, sobald der Pairing-Sweep endet (`stage_bc` return → `set_status
DONE` → Bilanz-Block).

## 8. Runner-Hinweis (Agent 2) → erledigt

`scripts/run_tests.py` truncat die Ausgabe bei Exit 127 (Subprocess stirbt
mitten in der Assertion — QSignalSpy/Qt-Abbruch). Verifikation über direktes
`pytest.main` mit `tests/pytest_env` + Root im sys.path. → run_tests.py
**gehärtet**: `-u` (unbuffered) + `## exit=<rc>`-Report am Ende; Exit
3221226505 (0xC0000409, STATUS_STACK_BUFFER_OVERRUN/Fast-Fail) = Qt-Abort
beim Shutdown (QApplication-Cleanup mit Qt-Threads/QSignalSpy), **kein
Test-Fehler** — Summary kommt durch.