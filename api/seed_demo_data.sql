-- Local Docker Compose demo data only (Task 3). Not part of the production
-- schema and never runs against the real Azure SQL database, it exists so
-- the frontend dashboard has something real to show when you run
-- `docker compose up` locally, instead of every metric reading being empty.
-- Runs after schema.sql (file name order) via Postgres's own
-- docker-entrypoint-initdb.d mechanism.

INSERT INTO metrics (system_id, metric_name, value, recorded_at)
SELECT s.id, m.metric_name, m.value, NOW() - m.ago
FROM systems s
CROSS JOIN (
    VALUES
        ('cpu-usage',    23.5, INTERVAL '1 minute'),
        ('cpu-usage',    31.2, INTERVAL '6 minutes'),
        ('cpu-usage',    19.8, INTERVAL '11 minutes'),
        ('memory-usage', 54.1, INTERVAL '1 minute'),
        ('memory-usage', 52.7, INTERVAL '6 minutes'),
        ('memory-usage', 55.3, INTERVAL '11 minutes'),
        ('disk-usage',   67.0, INTERVAL '1 minute'),
        ('disk-usage',   67.0, INTERVAL '6 minutes'),
        ('disk-usage',   66.8, INTERVAL '11 minutes')
) AS m(metric_name, value, ago)
WHERE s.hostname = 'MON01';
