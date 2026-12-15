-- Local Docker Compose demo data only (Task 3). Not part of the production
-- schema and never runs against the real Azure SQL database: api/init_db.py
-- only applies this file when SEED_DEMO_DATA=true, which docker-compose.yml
-- sets for the local `db` service and the real Azure deployment never sets.
-- It exists so the frontend dashboard has something real to show when you run
-- `docker compose up` locally, instead of every metric reading being empty.

INSERT INTO metrics (system_id, metric_name, value, recorded_at)
SELECT s.id, m.metric_name, m.value, DATEADD(MINUTE, -m.ago_minutes, SYSUTCDATETIME())
FROM systems s
CROSS JOIN (
    VALUES
        ('cpu-usage',    23.5, 1),
        ('cpu-usage',    31.2, 6),
        ('cpu-usage',    19.8, 11),
        ('memory-usage', 54.1, 1),
        ('memory-usage', 52.7, 6),
        ('memory-usage', 55.3, 11),
        ('disk-usage',   67.0, 1),
        ('disk-usage',   67.0, 6),
        ('disk-usage',   66.8, 11)
) AS m(metric_name, value, ago_minutes)
WHERE s.hostname = 'MON01'
-- Guard against duplicate rows piling up every container restart (this script
-- can run more than once against the same local dev database).
AND NOT EXISTS (
    SELECT 1 FROM metrics m2
    JOIN systems s2 ON s2.id = m2.system_id
    WHERE s2.hostname = 'MON01' AND m2.metric_name = m.metric_name
);
