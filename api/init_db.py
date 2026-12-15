"""
One-time (idempotent) schema bootstrap, run once at container startup before
Gunicorn takes requests (see entrypoint.sh). Safe to run on every restart:
schema.sql guards every CREATE with an existence check, so re-running it once
the tables already exist is a no-op.

Demo seed data (seed_demo_data.sql) only runs when SEED_DEMO_DATA=true, which
is set in docker-compose.yml for local Task 3 testing. It is never set in the
real Azure deployment, so the real Azure SQL database is never touched by it.
"""

import os
import sys
import time

import pyodbc

DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = os.environ.get("DB_PORT", "1433")
DB_NAME = os.environ.get("DB_NAME", "monitoring")
DB_USER = os.environ.get("DB_USER")
DB_PASSWORD = os.environ.get("DB_PASSWORD")
DB_TRUST_SERVER_CERT = os.environ.get("DB_TRUST_SERVER_CERT", "no")
SEED_DEMO_DATA = os.environ.get("SEED_DEMO_DATA", "false").lower() == "true"

def _conn_str(database):
    return (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={DB_HOST},{DB_PORT};"
        f"DATABASE={database};"
        f"UID={DB_USER};PWD={DB_PASSWORD};"
        f"Encrypt=yes;TrustServerCertificate={DB_TRUST_SERVER_CERT};"
        "Connection Timeout=30;"
    )


HERE = os.path.dirname(os.path.abspath(__file__))


def connect_with_retry(database, attempts=15, delay=3, autocommit=False):
    """The DB container/service can take a few seconds longer to accept
    connections than its healthcheck suggests (especially SQL Server's first
    boot), so retry rather than fail the whole container on a race."""
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            return pyodbc.connect(_conn_str(database), autocommit=autocommit)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            print(f"[init_db] DB not ready yet ({attempt}/{attempts}): {exc}", file=sys.stderr)
            time.sleep(delay)
    raise last_exc


def ensure_database_exists():
    """Unlike Postgres (POSTGRES_DB auto-creates the database on first boot),
    SQL Server starts with no user database at all. CREATE DATABASE also can't
    run inside a transaction, hence autocommit=True here specifically. This
    works the same way against a local SQL Server container and the real
    Azure SQL logical server (both accept CREATE DATABASE against master)."""
    conn = connect_with_retry("master", autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM sys.databases WHERE name = ?", (DB_NAME,))
            if cur.fetchone() is None:
                print(f"[init_db] database {DB_NAME!r} does not exist yet, creating it")
                cur.execute(f"CREATE DATABASE [{DB_NAME}]")
            else:
                print(f"[init_db] database {DB_NAME!r} already exists")
    finally:
        conn.close()


def run_script(conn, filename):
    path = os.path.join(HERE, filename)
    with open(path, "r", encoding="utf-8") as f:
        sql = f.read()
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def log_existing_schema(conn):
    """Diagnostic only: print whatever columns already exist for systems/metrics,
    so a schema mismatch against a table that predates this script (e.g. created
    by hand earlier in the case study) shows up clearly in the logs instead of
    just as an opaque SQL error partway through schema.sql."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME IN ('systems', 'metrics')
            ORDER BY TABLE_NAME, ORDINAL_POSITION
            """
        )
        rows = cur.fetchall()
    if not rows:
        print("[init_db] diagnostic: no 'systems' or 'metrics' table exists yet")
    else:
        print("[init_db] diagnostic: existing columns before schema.sql runs:")
        for table_name, column_name, data_type in rows:
            print(f"[init_db]   {table_name}.{column_name} ({data_type})")


def main():
    ensure_database_exists()
    conn = connect_with_retry(DB_NAME)
    try:
        log_existing_schema(conn)
        print("[init_db] applying schema.sql")
        run_script(conn, "schema.sql")
        if SEED_DEMO_DATA:
            print("[init_db] SEED_DEMO_DATA=true, applying seed_demo_data.sql")
            run_script(conn, "seed_demo_data.sql")
        else:
            print("[init_db] SEED_DEMO_DATA not set, skipping demo seed data")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
