-- 0002: sources-Zähler (Bytes)
ALTER TABLE sources ADD COLUMN byte_count INTEGER NOT NULL DEFAULT 0;
