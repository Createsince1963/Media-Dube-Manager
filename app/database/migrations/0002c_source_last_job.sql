-- 0002: letzter Scan-Job je Quelle
ALTER TABLE sources ADD COLUMN last_scan_job_id INTEGER;
