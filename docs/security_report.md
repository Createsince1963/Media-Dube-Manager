# Security-Report — Media Duplicate Manager (Runde 3)

**Prüfer:** mdm-security · **Datum:** 2026-12-27 · **Modus:** Read-only (Grep + Read + AST-Subsonden `perf/_sec_probe*.py`, danach entfernt; Sonden-Skripte: Mutation-Whitelist-Sweep, open()-Modi, subprocess-Args, requests-Timeouts, SQL-F-Strings, ScanWorker-Signatur)

## Zusammenfassung

| Severity | Anzahl | Befunde |
|---|---|---|
| **high** | 0 | — (Originaldatei-Schutz hält vollständig) |
| **medium** | 4 | S-1 ScanWorker-Konstruktor-Mismatch, S-2 GUI-Drain/`finished`-Bindung, S-3 `drain_signals` GUI-seitig nie aufgerufen, S-4 FK-CASCADE vs. "Medien bleiben in DB" |
| **low** | 12 | S-5..S-16 |
| **info** | 10 | S-17..S-26 |

**Kernaussage (Prüfbereich 1):** Der AST-/Grep-Sweep über das gesamte `app/` findet **drei** echte Datei-Mutationsorte (`config.py:77`, `connection.py:85`, `thumbs.py:41/45`) — alle drei schreiben ausschließlich nach `config/`, `data/` bzw. `cache/`. **Kein einziger Mutation-Call trifft einen Medienpfad.** open()-Sweep: alle Medien-Öffnungen `"rb"`. Subprocess: 5/5 List-Args, kein `shell=True`, alle mit Timeout. **Die Kernanforderung (Originaldatei-Schutz) ist erfüllt.**

---

## 1. Originaldatei-Schutz

**S-1 · Bereich: GUI · Befund: ScanWorker-Konstruktor-Mismatch — „Scan starten" wirft TypeError · Severity: MEDIUM · `app/gui/pages/scans_page.py:97` vs. `app/workers/scan_worker.py:35` · VERIFIZIERT (Signatur per `inspect` + AST + Grep)**
- Signatur: `ScanWorker(db_path: str, config: AppConfig, job_id: int, parent=None)`.
- Aufruf: `self.worker = ScanWorker(self.ctx, job_id)` — `self.ctx` (AppContext) wird als `db_path`-String erwartet; `job_id` liegt als 2. Pos-Arg auf `config`; das 3. Arg fehlt → `TypeError: __init__() missing 1 required positional argument`.
- `ScansPage._start()` hat keinen try/except. Tests decken nur den **direkten** Aufruf (`tests/test_workers.py:88,115,134,156` — alle mit korrekter Signatur); die GUI-Seite wird von `test_gui_smoke.py` nur gebaut, nie gestartet. Erster User-Klick ⇒ Crash.
- Empfehlung: `ScanWorker(self.ctx.db.db_path, self.ctx.config, job_id)` — oder Signatur auf `AppContext` umstellen (db_path/config aus ctx ziehen).

**S-2 · Bereich: GUI · Befund: `finished.connect` bindet QThread.finished, Slot erwartet `summary: dict` · Severity: MEDIUM · `scans_page.py:99` + `scan_worker.py:32` · VERIFIZIERT**
- ScanWorker definiert `summary = Signal(dict)`; der Slot `_on_finished(self, summary: dict)` ruft `summary.get('found', '?')`. Verdrahtet wird `self.worker.finished.connect(...)` — das ist **QThread.finished**, das beim Beenden einen Exit-Code (bzw. Nichts) liefert, nicht das Summary-Dict. `summary.get` ⇒ `AttributeError`.
- Empfehlung: `self.worker.summary.connect(self._on_finished)` (bzw. QThread.finished nur als Cleanup) — in Kombination mit S-3.

**S-3 · Bereich: GUI/Threads · Befund: `drain_signals()` GUI-seitig nie aufgerufen · Severity: MEDIUM · `scans_page.py`/`duplicates_page.py`/`viewer_page.py` (kein Aufrufort) · VERIFIZIERT (Grep)**
- `drain_signals` existiert in ScanWorker (:80), AnalysisWorker (:66), ThumbPool (:94) und wird **nur in Tests** direkt aufgerufen (`test_workers.py:94,119,138,162,176,228,266`). Im `app/`-Baum kommt es nirgends vor (nur `docs/*.md`).
- Folge: Worker-Signale (`progress`, `summary`, `failed`) werden in die `_pending`-Queue gestellt, aber nichts emittiert sie zurück in den Main-Thread → **Live-Progress friert, `_on_finished`/`_on_failed` erreichen die Seite nie** (Progress-UI bleibt auf 0). Der Scan selbst läuft (DB wird geschrieben), nur die Anzeige nicht.
- Empfehlung: In den Seiten einen Drain-Timer (`QTimer` ~250 ms) oder `drain_signals()` in den jeweiligen `refresh()`-Pfad hängen; für ThumbPool/AnalysisWorker analog.

**S-4 · Bereich: DB/GUI · Befund: Quelle entfernen meldet „Medien bleiben in DB" — FK `ON DELETE CASCADE` löscht sie mit · Severity: MEDIUM · `app/gui/pages/sources_page.py:97-98` + `migrations/0001_init.sql:19` · VERIFIZIERT**
- Message: `f"Quelle #{sid} entfernen? (Medien bleiben in DB)"`.
- Schema: `media_files.source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE` (0001_init.sql:19) + `PRAGMA foreign_keys=ON` (connection.py, je Verbindung). `sources.delete` ⇒ media_files (+ media_metadata, file_hashes, duplikat_members …) kaskadisch weg.
- Empfehlung: Text korrigieren (Ehrlichkeit) **oder** `delete_source` auf „soft-delete via `sources.active=0`" umstellen; `list_active()`-Methode existiert bereits als Indiz für das soft-delete-Design.

**S-5 · Bereich: Scanner · Befund: `test_no_mutation.py` deckt Attribut-Mutatoren + Subprocess-Variablen nicht ab · Severity: LOW (Test-Härtung) · `tests/test_no_mutation.py` · VERIFIZIERT (Sonden + Lesart)**
- `_MUTATORS`-Set matcht nur Modulknoten `(os|shutil|pathlib.Path, name)`. `Path.unlink()/rename()/replace()/touch()/mkdir()/write_text()` (Attribut-Aufrufe) liefern `_qual_name()` `"p.unlink"` → werden **nicht** erkannt. Subprocess-Test prüft nur `shell=True`-Kwarg und `ast.Constant`-String als erstes Arg (keine Variable/Listen-Var).
- Empfehlung: `_qual_name`-Kette um Attribut-Aufrufe auf `Path`-Instanzen ergänzen (heuristisch: erster Teil-Name in {Path, Pfad}); Subprocess-Test: Variable akzeptieren + `LIST-Var`-Risiko markieren statt nur String.

**S-6 · Bereich: Scanner · Befund: `rel_path` ohne `..`-Escape-Guard · Severity: LOW · `app/scanner/walker.py:161` · VERIFIZIERT**
- `rel = os.path.relpath(full, root).replace("\\", "/")`. Praktisch schützt nur die Konstruktion (root wird nie betreten, weil Reparse-Skip + Batch-Verzeichnis-Liste), aber kein Defense-in-depth.
- Empfehlung: Guard `if rel.startswith(".."): skip + Log` (1 Zeile), oder `assert not rel.startswith("..")` in `attach_source`.

**S-7 · Bereich: Subprocess · Befund: `frame_hashes`-stdout ungekappt (alle Frames im RAM) · Severity: LOW · `app/duplicates/video_fp.py:149` · VERIFIZIERT**
- `subprocess.run(list, capture_output=True, timeout=60+5·n)` — stdout-Puffer hält **alle** rawvideo-Frames (32×32×3 ≈ 3 KB/Frame, realistisch ok), aber bei extremen duration/wide-Konfigurationen ohne Limit. Vergleich: `ffprobe_json` (:68) hat denselben Muster-Verzicht (JSON ≤ MB, unkritisch).
- Empfehlung: `stdout` in Temp-File streamen (`tempfile.TemporaryFile`) oder Byte-Cap im communicate-Pfad.

**S-8 · Bereich: Subprocess · Befund: select-Filter interpoliert `duration`/`width` · Severity: LOW (config-/DB-kontrolliert, kein Angreifer-Pfad) · `app/duplicates/video_fp.py:~120-140` · VERIFIZIERT**
- `sel = f"select='{idx}',scale={width}:-2"`; `idx`-Teile via `int(round(...))` aus duration-Float; `width` aus Config int-cast → nur `ffprobe`-Duration (DB) + Config-Fließkomma. Kein User-String, kein `-vf`-Escape-Vektor realistisch; dokumentieren/reformulieren genügt (`select='eq(n,1)'`-Style statt `select='1'`).
- Empfehlung: Filter-String in Test festschreiben + Kommentar.

**S-9 · Bereich: DB · Befund: Migration-INSERT außerhalb der Migrationstransaktion · Severity: LOW · `app/database/connection.py:71-77` · VERIFIZIERT**
- `executescript` in `with con:` (eigene Transaktion), **danach separat** `INSERT OR IGNORE INTO schema_migrations`. Crash zwischen beiden ⇒ Script läuft beim nächsten Start erneut (migrations sind idempotent geschrieben, `INSERT OR IGNORE` + `CREATE TABLE IF NOT EXISTS`-Muster) — Re-Run-Schaden: nur doppelte `CREATE INDEX`-Versuche (werden von `executescript`-Re-Run abgefangen, wenn IF NOT EXISTS). Restrisiko klein.
- Empfehlung: `executescript` + Version-INSERT in **eine** Transaktion (`con.execute("BEGIN")` + try/commit), bzw. Version-INSERT in das Script-SQL packen.

**S-10 · Bereich: DB · Befund: `scan_errors.file_id` ohne FK-Referenz · Severity: INFO · `migrations/0001_init.sql:107-109` · VERIFIZIERT**
- `file_id INTEGER` (nur INTEGER, kein REFERENCES) — alle Nachbartabellen (:40,47,57,65) haben FK. Bewusste Wahl (Fehler-Log überlebt Medien-Löschung?), aber inkonsistent. Empfehlung: dokumentieren oder FK ergänzen (Migration 0003).

**S-11 · Bereich: KI-Client · Befund: Antwortgrößen-Limit fehlt · Severity: LOW · `app/ai/client.py:194` (`_post`) · VERIFIZIERT**
- `requests.post(..., timeout=...)` ohne `stream`/Cap; `resp.text` komplett im RAM. Nur 127.0.0.1 (lokaler Server) → Angreifer = lokaler Prozess oder kompromittierter LAN-Server. Data-URI-Cap (8 MiB, `_data_uri`) schützt nur **Richtung Anfrage**.
- Empfehlung: `resp.iter_content` + Cap (z. B. 16 MiB) oder `Content-Length`-Check; `resp.text`-Truncation existiert für Fehler-Pfad schon (`[:300]`).

**S-12 · Bereich: KI-Client/GUI · Befund: `rate_group` synchron im GUI-Thread · Severity: LOW · `app/gui/pages/duplicates_page.py:_ai_rate` + `client.py:rate_group` · VERIFIZIERT (Verdrahtung gelesen)**
- AI-Bewertung wird synchron aufgerufen (bis Timeout blockiert — UI-Freeze). `ai.enabled=false` in Live-Config ⇒ latent. Empfehlung: in AnalysisWorker-QThread verlagern (Muster existiert).

**S-13 · Bereich: Cache · Befund: `.tmp`-Race bei parallelem gleichem Cache-Key · Severity: LOW · `app/viewer/thumbs.py:35-47` · VERIFIZIERT (Code), Auswirkung latent**
- `_atomic_jpeg(dest)`: `tmp = dest + ".tmp"` im Zielordner; zwei Threads gleicher Key → beide schreiben gleiches `.tmp`; zweites `os.replace(tmp, dest)` → `FileNotFoundError` (tmp vom ersten weg) → `except` → `None`. **Mildernder Befund:** ThumbPool/ThumbWorker werden **GUI-seitig nie instantiiert** (Grep: nur tests/test_workers.py + workers/__init__) → heute nur ein Thread (viewer synchron). Race wird relevant, sobald S-3 behoben/Pool verdrahtet wird.
- Empfehlung: `tmp = dest + f".{os.getpid()}.{threading.get_ident()}.tmp"` (eindeutiger Name) — dann ist der Race weg.

**S-14 · Bereich: Cache · Befund: `set_thumb_key` toter Code → thumb_key nie persistiert · Severity: LOW · `app/database/repositories.py:159` (nie aufgerufen), `viewer_page.py` Cache-Key-Abweichung · VERIFIZIERT (Grep)**
- `MediaRepo.set_thumb_key` existiert, `thumb_key`-Spalte (:31 Schema) bleibt immer `''`. viewer_page-Baustelle nutzt `sha256(path)[:32]` (nur Pfad, size/mtime=0) statt `cache_key_for` (rel_path|size|mtime) ⇒ Key-Drift zwischen Pfad-basiertem Cache-Key und DB-Spalte; Re-Encode-Erkennung greift nur über Dateipfad-Cache.
- Empfehlung: `set_thumb_key` in `make_thumbnail`-Pfad aufrufen (wenn Spalte genutzt wird) — oder Spalte/Key-Schema dokumentiert streichen.

**S-15 · Bereich: Pfad-Handling · Befund: UNC + Lang-Paths · Severity: LOW · `app/core/volumes.py` · VERIFIZIERT**
- `VolumeIdentifier.get()`: `root = path[:3]`; `len(root) < 3 or root[1] != ":"` → `root = path + "\\"` — bei `\\server\share` wird das **ganze** UNC als "drive" an `GetVolumeInformationW` gegeben (dort expected `\\?\UNC\server\share\`). `volume_info()` analog `path[:3]` → `drive=""` für UNC.
- Lang-Paths: kein `\\?\`-Prefixing anywhere → Quellen >260 Zeichen brechen in `os.stat`/ffmpeg-Pfaden (Windows-Limit).
- Empfehlung: UNC-Erkennung (`path.startswith("\\\\")` → `\\?\UNC\`-Form), optional Long-Path-Präfix bei Quelle + ffmpeg.

**S-16 · Bereich: DB · Befund: `lower(root_path)` in SQL = ASCII-only · Severity: LOW · `app/database/repositories.py` `SourceRepo.get_by_root` · VERIFIZIERT**
- `SQLite lower()` matcht nur ASCII — `Umlaute`/ß in Quell-Roots (`\\server\Freigabe\Bücher`) werden bei `get_by_root` nie wiedergefunden. `normcase`-Vergleich in `_same_path` ist Windows-korrekt (Culture-Dependent), also nur der SQL-Pfad.
- Empfehlung: Caseless-Vergleich über `NOCASE`-Kollation/Kollations-Index oder Collation beim Source-Insert.

**S-17 · Bereich: Duplicates · Befund: `Image.MAX_IMAGE_PIXELS = None` · Severity: INFO · `app/duplicates/phash.py:25` · VERIFIZIERT**
- Dekompressions-Bomben-Guard bewusst deaktiviert (kommentiert) — 100k×100k-TIF dekodiert in RAM. Nur eigene Medien-Bibliotheken (vertrauenswürdige Quellen), Pillow-Decode mit try/except. Empfehlung: dokumentieren (Steht so) — oder `MAX_IMAGE_PIXELS` grob hochsetzen (z. B. 500 Mio) statt None.

**S-18 · Bereich: GUI/Threads · Befund: `ThumbPool._active` ohne Lock · Severity: INFO · `app/workers/thumb_worker.py` · VERIFIZIERT**
- `_active += 1` im submit (Main-Thread), `_active -= 1` in `_on_result` (Worker-Thread) — GIL-Make-it-work-Tipp. Latent, da Pool GUI-seitig ungenutzt (siehe S-13). Empfehlung: Lock oder `QMetaObject.invokeMethod`-Atomic.

**S-19 · Bereich: Pfad-Handling · Befund: toter Code in `volumes.py` (fs-Ermittlung) · Severity: INFO · `app/core/volumes.py:66-74` · VERIFIZIERT**
- Zweiter `GetVolumeInformationW`-Aufruf mit `size=0`: `buf.value` bleibt immer `""` ⇒ `fs` nie gefüllt; `drives_match`-Fallback Label-only. Empfehlung: Size-Argument des zweiten Aufrufs setzen oder Block löschen.

**S-20 · Bereich: DB · Befund: `backup_db` importiert, nie aufgerufen · Severity: INFO · `scripts/init_db.py` (Import) + `connection.py:84-86` · VERIFIZIERT (Grep)**
- `VACUUM INTO ?` + `os.remove(target_path)` davor — korrekt (Ziel app-kontrolliert, data/), nur nie verdrahtet. Empfehlung: `init_db.py`-Flag `--backup` oder Aufrufort dokumentieren.

**S-21 · Bereich: Subprocess/FFmpeg · Befund: `_find_ffmpeg`-Pfadvertrauen · Severity: INFO · `app/core/config.py` (`_find_ffmpeg` via `shutil.which`, `ffmpeg_ok = isfile`) · VERIFIZIERT**
- Config-`ffmpeg_dir`-Eintrag wird nur per `isfile` geprüft (kein `ffmpeg -version`-Probe, keine Signatur). `ffmpeg_ok` blockiert nur — ein bösartiger `ffmpeg.exe` im ffmpeg_dir wäre volles RCE-Potenzial. Nur lokaler Admin-Kontrollpfad. Empfehlung: einmaliger `-version`-Probe beim Setzen (optional).

**S-22 · Bereich: DB · Befund: Migration-Prefix-Parsing fragile · Severity: INFO · `connection.py:run_migrations` · VERIFIZIERT**
- `fname[:4].isdigit()` + `fname[4].isalpha()` → prefix[:5], `int(prefix.rstrip("abcdefghijklmnopqrstuvwxyz"))` — `0002a/b/c`-Suffixe funktionieren; `00010x`/Buchstaben-Quirk bräche. Empfehlung: Regex `^(\d{4})([a-z]?)_` + Test.

**S-23 · Bereich: GUI/Threads · Befund: `run_tests`-Exit 0xC0000409 nicht annotiert · Severity: INFO · `scripts/run_tests.py` + Volllsuite · VERIFIZIERT**
- 138 passed, 1 skipped, aber `## exit=3221226505` (= 0xC0000409, Qt-Teardown-Abort in `QApplication`-Shutdown). run_tests annotiert nur 127/139/3221225477. Empfehlung: Code in Abfangliste aufnehmen (Kosmetik/CI).

**S-24 · Bereich: Originaldatei-Schutz · Befund: Sweep-Resultat (Bestätigung) · Severity: INFO · VERIFIZIERT (Sonde 1 + Grep + AST)**
- AST-Superset-Sweep (os/shutil/Path-Mutatoren inkl. mkdir/write_text/rmdir/chmod/truncate): **3 echte Orte** — `config.py:77` (os.replace, config/app.json.tmp, Whitelist ok), `connection.py:85` (os.remove target_path, backup_db, app-kontrolliert), `thumbs.py:41/45` (os.replace/os.remove, nur cache/-Ziel, .tmp im Zielordner). GUI-`replace`-Treffer (dashboard:94-95, duplicates:136, scans:53-54, paged_table:153) = String-`.replace(",",".")`.
- open()-Sweep: `ai/client.py:221` rb, `sha256.py:43/61` rb, `config.py:75` w (config/), Rest r/`''` (config, paths VERSION, migrations, logs). Image.open: phash.py:100, thumbs.py:94, ai/client.py:247 (read-only). QMediaPlayer/QImageReader read-only. **Jede Medien-Öffnung ist "rb".**

**S-25 · Bereich: Subprocess · Befund: Sweep-Resultat (Bestätigung) · Severity: INFO · VERIFIZIERT (Sonde 1)**
- 5/5 `subprocess.run(list)` (video_fp:68, video_fp:149, ff_frame_player:72, ff_frame_player:131, thumbs:60): `args=LIST-Var shell=False timeout=True`. ff_frame_player: `-ss f"{t:.6f}"` (float-formatiert), path list-based, scale aus int-Metadaten. requests: client.py:176 (GET) + :194 (POST), beide timeout=True.

**S-26 · Bereich: DB · Befund: Sweep-Resultat (Bestätigung) · Severity: INFO · VERIFIZIERT (Sonde 1, Section 5)**
- 8 f-String-Statements: `connection.py:34` PRAGMA busy_timeout (int), repositories.py:199/201/214/447/449/629/631 — `{where}`-Fragmente aus fixen Bedingungs-Strings (`cond.append("source_id=?")`), Werte via `?`-args. **Kein SQL-Injection-Pfad.** PRAGMAs: WAL, synchronous=NORMAL, busy_timeout 5000, foreign_keys=ON, temp_store, cache_size -64000, mmap 256 MiB.

---

## Verifiziert vs. verdächtig

**Verifiziert (Code gelesen + Sonde/Grep belegt):** S-1 … S-4, S-5 … S-26 (alle Befunde mit Datei:Zeile).
**Bloß verdächtig / latent:** S-13 (Race — Pool ungenutzt, wird erst bei Verdrahtung real), S-12 (UI-Freeze — ai.enabled=false), S-8 (select-Filter — config-/DB-kontrolliert), S-4 (Nur UX-/Integritäts-Aussage, kein Angreifer-Pfad).

## Prioritäten-Empfehlung

1. **S-1** (ScanWorker-Mismatch) — ein Zeilen-Fix, entblockt den kompletten Scan-Start.
2. **S-2 + S-3** (Signal-Drain + `finished`-Bindung) — zusammen mit S-1: Progress/Summary erreichen die GUI.
3. **S-4** (CASCADE-Text vs. soft-delete) — Daten-/UX-Integrität.
4. **S-13 + S-18** (tmp-Race + Lock) — bevor ThumbPool verdrahtet wird.
5. **S-11/S-12** (AI-Cap, async) — vor Aktivierung von `ai.enabled`.
6. Rest (S-5..S-10, S-14..S-16, Infos) — Test-/Code-Härtung.