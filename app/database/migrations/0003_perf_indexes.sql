-- 0003 — Performance-Indizes (Review F-6)
-- Stage A paart über candidates_by_size → "SELECT file_id FROM file_hashes
-- WHERE size=?": ohne Index ein Voll-SCAN der Hash-Tabelle (EXPLAIN
-- verifiziert, mdm-reviewer). Ab hier Index-Seek.
CREATE INDEX IF NOT EXISTS idx_filehash_size ON file_hashes (size);