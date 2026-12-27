-- 0001_init.sql — Media Duplicate Manager, Schema v1 (13 Tabellen)
-- Ausgeführt via app/database/connection.py:run_migrations

CREATE TABLE sources (
    id            INTEGER PRIMARY KEY,
    label         TEXT NOT NULL,
    root_path     TEXT NOT NULL,
    volume_serial INTEGER NOT NULL DEFAULT 0,
    volume_label  TEXT NOT NULL DEFAULT '',
    priority      INTEGER NOT NULL DEFAULT 1,
    active        INTEGER NOT NULL DEFAULT 1,
    added_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX idx_sources_root ON sources (root_path);
CREATE INDEX idx_sources_serial ON sources (volume_serial, volume_label);

CREATE TABLE media_files (
    id             INTEGER PRIMARY KEY,
    source_id      INTEGER NOT NULL REFERENCES sources (id) ON DELETE CASCADE,
    rel_path       TEXT NOT NULL,
    full_path      TEXT NOT NULL,
    kind           TEXT NOT NULL,             -- 'image' | 'video'
    size           INTEGER NOT NULL DEFAULT 0,
    mtime          REAL NOT NULL DEFAULT 0,
    width          INTEGER NOT NULL DEFAULT 0,
    height         INTEGER NOT NULL DEFAULT 0,
    duration_s     REAL NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'present',  -- present | missing
    first_seen_job INTEGER,
    last_scan_job  INTEGER,
    thumb_key      TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX idx_media_source_rel ON media_files (source_id, rel_path);
CREATE INDEX idx_media_source   ON media_files (source_id);
CREATE INDEX idx_media_size     ON media_files (size);
CREATE INDEX idx_media_kind     ON media_files (kind, status);
CREATE INDEX idx_media_sha_join ON media_files (id);

CREATE TABLE media_metadata (
    file_id INTEGER NOT NULL REFERENCES media_files (id) ON DELETE CASCADE,
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (file_id, key)
);

CREATE TABLE file_hashes (
    file_id       INTEGER PRIMARY KEY REFERENCES media_files (id) ON DELETE CASCADE,
    size          INTEGER NOT NULL DEFAULT 0,
    partial_sha256 TEXT NOT NULL DEFAULT '',   -- erste+letzte 4 MiB (Stage-A-Vorfilter)
    sha256        TEXT NOT NULL DEFAULT '',    -- Vollhash, leer = noch nicht
    computed_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_filehash_sha     ON file_hashes (sha256);
CREATE INDEX idx_filehash_partial ON file_hashes (partial_sha256);

CREATE TABLE perceptual_hashes (
    file_id     INTEGER PRIMARY KEY REFERENCES media_files (id) ON DELETE CASCADE,
    dhash       INTEGER NOT NULL,               -- 64 Bit, signed
    phash       INTEGER NOT NULL,               -- 64 Bit, signed
    computed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_phash_phash ON perceptual_hashes (phash);

CREATE TABLE lsh_bands (
    file_id    INTEGER NOT NULL REFERENCES media_files (id) ON DELETE CASCADE,
    band_idx   INTEGER NOT NULL,                -- 0..7
    band_value INTEGER NOT NULL,                -- 8 Bit, signed
    PRIMARY KEY (file_id, band_idx)
);
CREATE INDEX idx_lsh_band ON lsh_bands (band_idx, band_value);

CREATE TABLE duplicate_groups (
    id               INTEGER PRIMARY KEY,
    category         TEXT NOT NULL,             -- A | B | C | D | E
    fingerprint      TEXT NOT NULL DEFAULT '',
    original_file_id INTEGER REFERENCES media_files (id) ON DELETE SET NULL,
    decision         TEXT,                      -- keep_original | keep_manual | move | copy | delete | ignore
    ai_rationale     TEXT NOT NULL DEFAULT '',
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_groups_cat       ON duplicate_groups (category);
CREATE INDEX idx_groups_fingerprint ON duplicate_groups (fingerprint);

CREATE TABLE duplicate_members (
    group_id INTEGER NOT NULL REFERENCES duplicate_groups (id) ON DELETE CASCADE,
    file_id  INTEGER NOT NULL REFERENCES media_files (id) ON DELETE CASCADE,
    role     TEXT NOT NULL DEFAULT 'member',    -- original | member
    PRIMARY KEY (group_id, file_id)
);
CREATE INDEX idx_members_file ON duplicate_members (file_id);

CREATE TABLE scan_jobs (
    id               INTEGER PRIMARY KEY,
    source_id        INTEGER REFERENCES sources (id) ON DELETE CASCADE,
    status           TEXT NOT NULL DEFAULT 'pending',  -- pending|running|paused|done|failed|cancelled
    phase            TEXT NOT NULL DEFAULT 'enumerate',-- enumerate|hash|phash|video|group
    cursor_path      TEXT NOT NULL DEFAULT '',
    files_found      INTEGER NOT NULL DEFAULT 0,
    files_hashed     INTEGER NOT NULL DEFAULT 0,
    files_error      INTEGER NOT NULL DEFAULT 0,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    started_at       TEXT,
    finished_at      TEXT
);
CREATE INDEX idx_jobs_source ON scan_jobs (source_id);

CREATE TABLE scan_errors (
    id         INTEGER PRIMARY KEY,
    file_id    INTEGER,
    path       TEXT NOT NULL DEFAULT '',
    stage      TEXT NOT NULL,
    message    TEXT NOT NULL DEFAULT '',
    code       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_errors_stage ON scan_errors (stage);

CREATE TABLE user_decisions (
    id               INTEGER PRIMARY KEY,
    group_id         INTEGER NOT NULL REFERENCES duplicate_groups (id) ON DELETE CASCADE,
    file_id          INTEGER NOT NULL REFERENCES media_files (id) ON DELETE CASCADE,
    kind             TEXT NOT NULL,
    original_file_id INTEGER REFERENCES media_files (id) ON DELETE SET NULL,
    note             TEXT NOT NULL DEFAULT '',
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_decisions_group ON user_decisions (group_id);
CREATE INDEX idx_decisions_file  ON user_decisions (file_id);

CREATE TABLE application_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);