# Media Duplicate Manager

Dubletten- und Ähnlichkeits-Manager für Bilder (JPG/JPEG/PNG) und Videos
(MP4/MTS) — bis zu 20 Quellen mit Laufwerksbuchstaben-Wechsel-Identifikation,
4 Erkennungsstufen (SHA-256 exakt, perzeptuell identisch, ähnlich via LSH,
Video-Fingerprint), Kategorien A–E, Original-Scoring, 2–4-Panel-Sync-Viewer
und Browser-Dashboard. PySide6/Qt6 + SQLite (WAL).

## Stack

- Python 3.13 (`D:\@AI Tools\@Runtime\python`)
- PySide6 6.11 (Qt6), Pillow, numpy, requests
- SQLite (13 Tabellen, WAL, synchronous=NORMAL)
- FFmpeg (Video-Fingerprint, optional; Auto-Discovery via AppConfig)
- pytest (in `tests/pytest_env`)

## Projektstruktur

```
MediaDuplicateManager/
├── app/
│   ├── core/            config, paths, volumes, models, logging_setup
│   ├── database/        connection (WAL/Migrationen), repositories (10 Repos)
│   ├── scanner/         walker (resume+cancel, Volume-Identität, attach_source)
│   ├── duplicates/      sha256, phash, lsh, video_fp, scoring, pipeline (A→E)
│   ├── viewer/          thumbs, image_view (Sync), video_player, ff_frame_player
│   ├── ai/              client (Ollama, AIWorker)
│   ├── workers/         scan_worker, thumb_worker, analysis_worker
│   ├── gui/             theme, app_context, paged_table, 8 Pages, main_window
│   └── main.py          --cli-smoke, --dark
├── scripts/             run_tests.py, init_db.py, generate_testset.py,
│                        perf_test.py
├── tests/               13 Test-Dateien + conftest (pytest_env, offscreen, qapp)
├── docs/                PROGRESS.md, Morgenbericht.md
├── data/ cache/ logs/ config/
└── VERSION
```

## Schichten

`gui → workers → scanner/duplicates/viewer/ai → database → core`

## Schnellstart

```bash
# DB initialisieren
python scripts/init_db.py

# GUI starten (offscreen-Smoke: --cli-smoke)
python app/main.py
python app/main.py --cli-smoke
python app/main.py --dark

# Tests (pytest_env + PySide6 in EINEM Prozess, offscreen)
python scripts/run_tests.py -q --color=no
python scripts/run_tests.py -q tests/test_workers.py

# Synthetischer Testdatensatz
python scripts/generate_testset.py --out perf --images 24 --videos 4 --groups 4

# Performance 60.000 Dateien
python scripts/perf_test.py --images 60000 --groups 200
```

## Erkennungsstufen

| Stufe | Mechanismus | Kategorie |
|---|---|---|
| A | SHA-256 (partial + full), Size-Prefilter | A (exakt identisch) |
| B | pHash Hamming ≤ identical_max (5) | B (visuell identisch) |
| C | pHash Hamming ≤ similar_max (10) | C (ähnlich) |
| D | Video-Fingerprint (Frame-Hashes) | D (Video) |
| E | Bucket-Explosion (Muster-Falle) | E (Prüfung) |

- **LSH**: 8 Bänder × 8 Bit über 64-Bit-pHash; Pigeonhole Hamming ≤ 7
  garantiert Kandidaten-Treffer; bucket_limit 50 → Overflow = Kategorie E.
- **Original-Scoring** (`select_original`): Auflösung, Dateigröße, Priorität,
  Pfad-Tiefe.

## Sicherheit / Dateischutz

- Originaldateien werden **nur** mit `"rb"` geöffnet (kein Mutation-Call auf
  Quellen; Ausnahme: eigene Cache-/Tmp-Dateien).
- `test_no_mutation.py` (AST-Grep) prüft core/scanner/duplicates/viewer/ai.
- Sichere Dateiverwaltung über `data/`, `cache/`, `logs/`, `config/`.

## Dashboard + Metriken

- `tools/project_dashboard.py` — http://127.0.0.1:8090 (KPI-Karten, Pipeline-
  Phasen, SVG-Donut, Kategorie-Balken, Coding-Audit-Karte, 120-s-TTL)
- `tools/project_metrics.py` — Transcript-Auswertung (Tokens, Tools, Fehler-
  rate, Output/Min, Subagent-Launches, Rework-Dateien) → metrics_cache.json

## Agenten (`.claude/agents/`, Workspace)

mdm-coder · mdm-reviewer · mdm-quality · mdm-security · mdm-docs

## Tests

13 Test-Dateien, 109 Tests (conftest: pytest_env, offscreen, qapp-Fixture,
tmp-DB/Repos/Testpfade). GUI-Smoke: 8 Seiten offscreen. Volllsuite:
`python scripts/run_tests.py -q --color=no`.

## Versionierung

SemVer `0.x.0` je Meilenstein; CHANGELOG.md (neueste oben), docs/PROGRESS.md
(Runden-Logs), docs/Morgenbericht.md. GitHub: Repo-Init + First Commit (später).