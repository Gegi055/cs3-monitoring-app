"""
CS2-IN-NCB — Centralized Monitoring API
Implements LLD Part 1, Sec. 3.3 exactly:
  POST /api/v1/metrics  - submit one reading (auth required)
  GET  /api/v1/metrics  - retrieve recent readings, optional host/metric filters (auth required)
  GET  /api/v1/health   - liveness check, no auth (REQ-S2P2-05)
  GET  /api/v1/systems  - list known hostnames (auth required) - added for CS3 (REQ-S2P3-01),
                          so the new web frontend can render a dashboard without hardcoding hosts

Auth: static API key via the X-API-Key header (Sec. 3.3). The key itself is never
hardcoded here — it's read from the API_KEY environment variable, which in the real
deployment is a Container Apps secret (Part 2, Sec. 6.2).

DB: Azure SQL Database (Task 4 real deployment target), reached over a private
endpoint from the same VNet. Connection details come from environment variables —
see .env.example in this folder. Uses pyodbc + the Microsoft ODBC Driver 18 for
SQL Server (installed in the Dockerfile).

This file intentionally has no Azure-specific code in it: it runs the same way
locally, in a container, or deployed to Container Apps. Only the environment
variables (and, locally vs. Azure, the DB engine behind them) change.
"""

import os
import logging
from datetime import datetime, timezone

from flask import Flask, request, jsonify
import pyodbc

try:
    # Local/dev convenience only — loads .env into os.environ for secure,
    # out-of-source credential handling (Task 4 / REQ-S2P2-06). In the real
    # Azure deployment these same names are Container Apps settings, with
    # API_KEY and DB_PASSWORD backed by secrets (LLD Part 2, Sec. 6.2) —
    # nothing below changes between the two, only where the values come from.
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("monitoring-api")

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration (environment variables only — nothing secret is hardcoded)
# ---------------------------------------------------------------------------
API_KEY = os.environ.get("API_KEY")
DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = os.environ.get("DB_PORT", "1433")
DB_NAME = os.environ.get("DB_NAME", "monitoring")
DB_USER = os.environ.get("DB_USER")
DB_PASSWORD = os.environ.get("DB_PASSWORD")
# Azure SQL always requires an encrypted connection. TrustServerCertificate only
# needs to be "yes" for the local Docker Compose SQL Server container, which
# presents a self-signed certificate; the real Azure SQL Database has a proper
# CA-issued certificate, so production leaves this at "no" (verify the cert).
DB_TRUST_SERVER_CERT = os.environ.get("DB_TRUST_SERVER_CERT", "no")

if not API_KEY:
    # Fail loudly at startup rather than silently accepting unauthenticated requests.
    logger.warning("API_KEY is not set — every authenticated request will be rejected.")


def _conn_str():
    return (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={DB_HOST},{DB_PORT};"
        f"DATABASE={DB_NAME};"
        f"UID={DB_USER};PWD={DB_PASSWORD};"
        f"Encrypt=yes;TrustServerCertificate={DB_TRUST_SERVER_CERT};"
        "Connection Timeout=30;"
    )


def get_conn():
    # No connection pool: pyodbc has no built-in pooling like psycopg2.pool, and
    # at this workload's traffic (a handful of hosts reporting a few metrics a
    # minute) a plain connection per request is simple and fast enough. The ODBC
    # driver manager still reuses the underlying TCP connection where it can.
    return pyodbc.connect(_conn_str())


def rows_to_dicts(cur):
    """pyodbc rows aren't dict-subscriptable like psycopg2's RealDictCursor rows,
    so convert using the cursor's own column order."""
    columns = [col[0] for col in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def require_api_key():
    """Returns an error response tuple if the request isn't authenticated, else None.

    Checked before any payload validation or database work (LLD Part 1, Sec. 3.2 —
    the API-key check is modelled as the first decision point in the process flow).
    """
    supplied = request.headers.get("X-API-Key")
    if not API_KEY or not supplied or supplied != API_KEY:
        return jsonify({"error": "unauthorized"}), 401
    return None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/api/v1/health", methods=["GET"])
def health():
    """Liveness check, independent of API-key auth (Sec. 3.3) — used by monitoring
    to confirm the API tier itself is up, separately from whether a given client
    is authorized to submit data."""
    db_ok = True
    try:
        conn = get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 — health check reports, never raises
        db_ok = False
        logger.error("health check DB connectivity failed: %s", exc)
    status = "healthy" if db_ok else "degraded"
    return jsonify({"status": status, "database": "up" if db_ok else "down"}), (200 if db_ok else 503)


@app.route("/api/v1/systems", methods=["GET"])
def list_systems():
    """List every known host (REQ-S2P3-01) - lets the new CS3 web frontend render a
    dashboard without hardcoding hostnames. Same auth model as /metrics: this is
    still internal operational data, not a public liveness check like /health."""
    auth_error = require_api_key()
    if auth_error:
        return auth_error

    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT hostname FROM systems ORDER BY hostname;")
            rows = rows_to_dicts(cur)
    finally:
        conn.close()

    return jsonify({"count": len(rows), "systems": [r["hostname"] for r in rows]}), 200


@app.route("/api/v1/metrics", methods=["POST"])
def submit_metric():
    """Submit one monitoring reading. Request body per Sec. 3.3:
        {"hostname": "MON01", "metric": "cpu-usage", "value": 42.7,
         "recorded_at": "2026-11-11T09:30:00Z"}
    Response: 201 {"status": "stored", "id": <metrics.id>}
    """
    auth_error = require_api_key()
    if auth_error:
        return auth_error

    body = request.get_json(silent=True)
    if not body:
        return jsonify({"error": "request body must be JSON"}), 400

    hostname = body.get("hostname")
    metric_name = body.get("metric")
    value = body.get("value")
    recorded_at_raw = body.get("recorded_at")

    if not hostname or not metric_name or value is None or not recorded_at_raw:
        return jsonify({"error": "hostname, metric, value, and recorded_at are all required"}), 400

    try:
        value = float(value)
    except (TypeError, ValueError):
        return jsonify({"error": "value must be numeric"}), 400

    try:
        recorded_at = datetime.fromisoformat(recorded_at_raw.replace("Z", "+00:00"))
    except ValueError:
        return jsonify({"error": "recorded_at must be ISO-8601, e.g. 2026-11-11T09:30:00Z"}), 400

    # SQL Server's DATETIME2 has no timezone of its own (unlike Postgres's
    # TIMESTAMPTZ), so we normalize to UTC and store a plain (naive) UTC value —
    # every value in this column is always UTC by convention, enforced here.
    recorded_at_utc_naive = recorded_at.astimezone(timezone.utc).replace(tzinfo=None)

    conn = get_conn()
    try:
        with conn.cursor() as cur:
            # Auto-register a system the first time it's seen, matching SYSTEMS'
            # role as the identity table (Sec. 3.1). Identity is the hostname
            # only — no ip_address is stored. An IP is a point-in-time fact
            # (DHCP can reassign it) and request.remote_addr would often be a
            # NAT'd address on the private link anyway, not the host's own.
            # Anything that later needs an address resolves the hostname via
            # DNS live (see onprem/dns-conditional-forwarder.ps1 and
            # iac/bicep/modules/dns.bicep), which also means a stale stored
            # value can never drift from reality.
            cur.execute(
                """
                IF NOT EXISTS (SELECT 1 FROM systems WHERE hostname = ?)
                BEGIN
                    INSERT INTO systems (hostname) VALUES (?)
                END
                """,
                (hostname, hostname),
            )
            cur.execute("SELECT id FROM systems WHERE hostname = ?", (hostname,))
            system_id = cur.fetchone()[0]

            cur.execute(
                """
                INSERT INTO metrics (system_id, metric_name, value, recorded_at)
                OUTPUT inserted.id
                VALUES (?, ?, ?, ?)
                """,
                (system_id, metric_name, value, recorded_at_utc_naive),
            )
            metric_id = cur.fetchone()[0]
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        logger.error("failed to store metric: %s", exc)
        return jsonify({"error": "internal error storing metric"}), 500
    finally:
        conn.close()

    return jsonify({"status": "stored", "id": metric_id}), 201


@app.route("/api/v1/metrics", methods=["GET"])
def list_metrics():
    """Retrieve recent readings, optionally filtered by host/metric (Sec. 3.3) —
    for future dashboards or ad-hoc checks, not the write path the script uses."""
    auth_error = require_api_key()
    if auth_error:
        return auth_error

    host = request.args.get("host")
    metric_name = request.args.get("metric")
    try:
        limit = min(int(request.args.get("limit", 100)), 1000)
    except ValueError:
        return jsonify({"error": "limit must be an integer"}), 400

    # T-SQL has no LIMIT, so the row cap uses TOP (?) instead — it has to be the
    # first placeholder in the query text since pyodbc binds "?" positionally.
    query = """
        SELECT TOP (?) s.hostname, m.metric_name, m.value, m.recorded_at
        FROM metrics m
        JOIN systems s ON s.id = m.system_id
        WHERE 1 = 1
    """
    params = [limit]
    if host:
        query += " AND s.hostname = ?"
        params.append(host)
    if metric_name:
        query += " AND m.metric_name = ?"
        params.append(metric_name)
    query += " ORDER BY m.recorded_at DESC"

    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = rows_to_dicts(cur)
    finally:
        conn.close()

    results = [
        {
            "hostname": r["hostname"],
            "metric": r["metric_name"],
            "value": r["value"],
            # recorded_at comes back as a naive datetime (DATETIME2 has no tz of
            # its own); every value in this column is UTC by convention (see the
            # write path above), so attach it rather than converting.
            "recorded_at": r["recorded_at"].replace(tzinfo=timezone.utc).isoformat(),
        }
        for r in rows
    ]
    return jsonify({"count": len(results), "results": results}), 200


if __name__ == "__main__":
    # Local/dev entry point only. In the container this runs under Gunicorn
    # (entrypoint.sh), not via `python app.py` — this block never executes there.
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
