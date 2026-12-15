-- CS2-IN-NCB — Centralized Monitoring Database schema
-- Target: Azure SQL Database (Task 4 real deployment), per LLD Part 1, Sec. 3.1
-- Matches the ERD exactly: SYSTEMS (1) --- (N) METRICS
--
-- This file is applied automatically, every container start, by api/init_db.py
-- (see entrypoint.sh). Every statement below is guarded so re-running it against
-- a database that already has the tables is a safe no-op.

IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'systems')
BEGIN
    CREATE TABLE systems (
        id          INT IDENTITY(1,1) PRIMARY KEY,
        hostname    VARCHAR(100) NOT NULL UNIQUE   -- identity is DNS-resolvable hostname, deliberately no
                                                    -- stored ip_address: an IP goes stale the moment DHCP
                                                    -- reassigns it, and storing one here would mean typing
                                                    -- addresses in by hand instead of actually relying on
                                                    -- DNS (the Azure DNS Private Resolver / on-prem
                                                    -- conditional forwarder, LLD Part 1 Sec. 2.5). Anything
                                                    -- that needs an address resolves the hostname live.
    );
END;

IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'metrics')
BEGIN
    CREATE TABLE metrics (
        id           INT IDENTITY(1,1) PRIMARY KEY,
        system_id    INT NOT NULL REFERENCES systems(id) ON DELETE CASCADE,
        metric_name  VARCHAR(100) NOT NULL,
        value        FLOAT NOT NULL,
        recorded_at  DATETIME2 NOT NULL   -- always UTC by convention (no tz type in T-SQL), see app.py
    );
END;

-- Read pattern is "recent readings, optionally filtered by host/metric" (API GET /api/v1/metrics),
-- so index the columns that filter/sort it rather than leaving a full-table scan on growth.
IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'idx_metrics_system_id')
    CREATE INDEX idx_metrics_system_id ON metrics (system_id);

IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'idx_metrics_recorded_at')
    CREATE INDEX idx_metrics_recorded_at ON metrics (recorded_at DESC);

IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'idx_metrics_name')
    CREATE INDEX idx_metrics_name ON metrics (metric_name);

-- Seed the one host the S2P1 monitoring application already runs on, so the API has
-- something to resolve hostname -> system_id against on first boot. Add more rows here
-- (or let a future admin endpoint do it) as additional monitored hosts come online.
IF NOT EXISTS (SELECT 1 FROM systems WHERE hostname = 'MON01')
    INSERT INTO systems (hostname) VALUES ('MON01');
