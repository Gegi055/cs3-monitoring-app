-- CS2-IN-NCB — Centralized Monitoring Database schema
-- Target: Azure Database for PostgreSQL (Flexible Server), per LLD Part 1, Sec. 3.1
-- Matches the ERD exactly: SYSTEMS (1) --- (N) METRICS

CREATE TABLE IF NOT EXISTS systems (
    id          SERIAL PRIMARY KEY,
    hostname    VARCHAR(100) NOT NULL UNIQUE   -- identity is DNS-resolvable hostname, deliberately no
                                                -- stored ip_address: an IP goes stale the moment DHCP
                                                -- reassigns it, and storing one here would mean typing
                                                -- addresses in by hand instead of actually relying on
                                                -- DNS (the Azure DNS Private Resolver / on-prem
                                                -- conditional forwarder, LLD Part 1 Sec. 2.5). Anything
                                                -- that needs an address resolves the hostname live.
);

CREATE TABLE IF NOT EXISTS metrics (
    id           SERIAL PRIMARY KEY,
    system_id    INTEGER NOT NULL REFERENCES systems(id) ON DELETE CASCADE,
    metric_name  VARCHAR(100) NOT NULL,
    value        DOUBLE PRECISION NOT NULL,
    recorded_at  TIMESTAMPTZ NOT NULL
);

-- Read pattern is "recent readings, optionally filtered by host/metric" (API GET /api/v1/metrics),
-- so index the columns that filter/sort it rather than leaving a full-table scan on growth.
CREATE INDEX IF NOT EXISTS idx_metrics_system_id   ON metrics (system_id);
CREATE INDEX IF NOT EXISTS idx_metrics_recorded_at ON metrics (recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_metrics_name         ON metrics (metric_name);

-- Seed the one host the S2P1 monitoring application already runs on, so the API has
-- something to resolve hostname -> system_id against on first boot. Add more rows here
-- (or let a future admin endpoint do it) as additional monitored hosts come online.
INSERT INTO systems (hostname) VALUES
    ('MON01')
ON CONFLICT (hostname) DO NOTHING;
