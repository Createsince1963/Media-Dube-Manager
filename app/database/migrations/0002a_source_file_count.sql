-- 0002: sources-Zähler (Dateien)
ALTER TABLE sources ADD COLUMN file_count INTEGER NOT NULL DEFAULT 0;
