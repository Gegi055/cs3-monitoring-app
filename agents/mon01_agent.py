"""CS3 Task 5 - real metrics collector agent.

Runs on a monitored host (MON01 in the GNS3 lab, or any other Linux/Windows
box you point it at) and periodically collects real CPU, memory and disk
usage with psutil, then POSTs each reading to the monitoring frontend's
/ingest/metrics bridge route (see frontend/app.py), which forwards it on to
the real backend API's POST /api/v1/metrics (api/app.py).

Why it talks to the frontend, not the backend directly: the backend API
runs with --ingress internal in the real Azure deployment (Task 4), so it
is never reachable from outside the Azure VNet. The frontend is the only
piece that's actually public, so it carries one deliberate, narrow,
key-authenticated forwarding route for exactly this use case. See the
docstring on ingest_metrics() in frontend/app.py and the Security Report
(Task 6) for the reasoning.

Usage:
    pip install -r requirements.txt
    MONITORING_INGEST_URL="https://ca-monitoring-frontend.<your-domain>/ingest/metrics" \\
    MONITORING_API_KEY="<the shared API key>" \\
    MONITORING_HOSTNAME="MON01" \\
    python3 mon01_agent.py

All settings can also be passed as command-line flags; see --help.
Requires Python 3.9 or later.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime, timezone

try:
    import psutil
except ImportError:  # pragma: no cover - startup guard, not a code path
    print("psutil is required: pip install -r requirements.txt", file=sys.stderr)
    raise

import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S%z",
)
logger = logging.getLogger("mon01-agent")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mon01_agent.py",
        description="Collects real CPU/memory/disk usage and posts it to the monitoring app.",
    )
    parser.add_argument(
        "--ingest-url",
        default=os.environ.get("MONITORING_INGEST_URL", ""),
        help="Full URL of the frontend's /ingest/metrics route "
             "(env: MONITORING_INGEST_URL)",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("MONITORING_API_KEY", ""),
        help="Shared API key, must match the frontend/backend secret "
             "(env: MONITORING_API_KEY)",
    )
    parser.add_argument(
        "--hostname",
        default=os.environ.get("MONITORING_HOSTNAME", "MON01"),
        help="Hostname to report readings as (env: MONITORING_HOSTNAME, default: MON01)",
    )
    parser.add_argument(
        "--disk-path",
        default=os.environ.get("MONITORING_DISK_PATH", "/"),
        help="Filesystem path to report disk usage for (env: MONITORING_DISK_PATH, default: /)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.environ.get("MONITORING_INTERVAL_SECONDS", "60")),
        help="Seconds between readings (env: MONITORING_INTERVAL_SECONDS, default: 60)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Collect and send one reading, then exit (useful for testing/cron).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("MONITORING_TIMEOUT", "10")),
        help="HTTP request timeout in seconds (default: 10)",
    )
    return parser


def collect_readings(disk_path: str) -> dict[str, float]:
    """Real system stats, not simulated. cpu_percent needs a short blocking
    sample to be meaningful (instantaneous calls otherwise return 0.0 or a
    stale value from the last call)."""
    cpu_percent = psutil.cpu_percent(interval=1)
    memory_percent = psutil.virtual_memory().percent
    disk_percent = psutil.disk_usage(disk_path).percent
    return {
        "cpu-usage": cpu_percent,
        "memory-usage": memory_percent,
        "disk-usage": disk_percent,
    }


def send_reading(ingest_url: str, api_key: str, hostname: str, metric: str,
                  value: float, timeout: float) -> bool:
    recorded_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = {
        "hostname": hostname,
        "metric": metric,
        "value": round(value, 1),
        "recorded_at": recorded_at,
    }
    try:
        resp = requests.post(
            ingest_url,
            json=body,
            headers={"X-API-Key": api_key},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        logger.error("Failed to send %s for %s: %s", metric, hostname, exc)
        return False

    if resp.status_code == 201:
        logger.info("Sent %s=%.1f for %s", metric, value, hostname)
        return True

    logger.error(
        "Server rejected %s for %s: HTTP %s - %s",
        metric, hostname, resp.status_code, resp.text[:200],
    )
    return False


def run_once(ingest_url: str, api_key: str, hostname: str, disk_path: str, timeout: float) -> bool:
    readings = collect_readings(disk_path)
    all_ok = True
    for metric, value in readings.items():
        ok = send_reading(ingest_url, api_key, hostname, metric, value, timeout)
        all_ok = all_ok and ok
    return all_ok


def main() -> None:
    args = build_arg_parser().parse_args()

    if not args.ingest_url:
        print("Error: --ingest-url (or MONITORING_INGEST_URL) is required.", file=sys.stderr)
        sys.exit(2)
    if not args.api_key:
        print("Error: --api-key (or MONITORING_API_KEY) is required.", file=sys.stderr)
        sys.exit(2)

    logger.info(
        "Starting agent: hostname=%s ingest_url=%s interval=%ss",
        args.hostname, args.ingest_url, args.interval,
    )

    if args.once:
        ok = run_once(args.ingest_url, args.api_key, args.hostname, args.disk_path, args.timeout)
        sys.exit(0 if ok else 1)

    while True:
        run_once(args.ingest_url, args.api_key, args.hostname, args.disk_path, args.timeout)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
