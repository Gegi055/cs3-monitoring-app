"""
CS3 Task 1 — Monitoring Web Frontend (REQ-S2P3-01)

A Flask frontend that reads from the existing CS2-IN-NCB monitoring API
(api/app.py in this same submission) — it adds no new data store and no
write path, it only calls the API's existing GET /api/v1/health,
GET /api/v1/systems, and GET /api/v1/metrics endpoints and renders them.

Two routes for now, matching the "key information" the brief asks for:
  GET /            - dashboard: API/DB health banner + one row per known
                      host with its latest cpu/memory/disk reading
  GET /host/<name> - per-host history: the last N readings for that host,
                      one table per metric

Auth (REQ-S2P3-02, Task 2): every route below that shows real data is
wrapped in auth.login_required, which sends an unauthenticated visitor
through Entra ID (see auth.py) before they ever reach the view function.
current_role() now reads the signed-in user's real App Role claim via
auth.current_user_role() instead of the Task 1 placeholder that always
said "viewer" - behaviour is the same today (still always "viewer", since
App Roles aren't assigned to anyone yet, full RBAC being out of scope),
but it's now backed by a real claim lookup, so assigning roles later is
an Entra ID admin task, not a code change.
"""

import os
import logging
from functools import wraps

try:
    # Must run before "from auth import ..." below - auth.py reads
    # ENTRA_CLIENT_ID/ENTRA_TENANT_ID/ENTRA_CLIENT_SECRET from os.environ at
    # import time (module-level code), so .env has to be loaded first or
    # those come back empty and MSAL silently falls back to the generic
    # "common" authority with no client_id, which is confusing to debug.
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import requests
from flask import Flask, render_template, abort, request, jsonify
from werkzeug.middleware.proxy_fix import ProxyFix

from auth import auth_bp, login_required, current_user_role, current_user_name

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("monitoring-frontend")

app = Flask(__name__)

# Azure Container Apps terminates HTTPS at its own edge and forwards plain
# HTTP internally, so Flask (and MSAL's redirect_uri it builds from the
# request) would otherwise think every request is HTTP and generate an
# http:// redirect URI - which Entra then rejects (AADSTS50011) because only
# the https:// version is registered. Trusting the platform's own
# X-Forwarded-Proto/Host headers fixes that. x_for=0 since there's no extra
# hop to account for beyond the platform's own edge.
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1, x_for=0, x_port=1)

app.secret_key = os.environ.get("FLASK_SECRET_KEY")
if not app.secret_key:
    # Sessions (and so login) can't work without this - fail loudly rather
    # than silently falling back to an insecure default key.
    logger.warning("FLASK_SECRET_KEY is not set - sessions/login will not work correctly.")

# Server-side session storage (Task 2 real-world fix): the default Flask
# session is a signed cookie held entirely in the browser, capped at ~4KB.
# MSAL's serialized token cache alone runs well past that (~6-7KB seen in
# testing), so the browser silently drops the cookie and every request looks
# logged-out, which shows up as an endless bounce back to the Microsoft
# account picker with no visible error. Storing the session server-side
# instead keeps only a small session ID in the browser's cookie.
from flask_session import Session
app.config["SESSION_TYPE"] = "filesystem"
Session(app)

app.register_blueprint(auth_bp)

API_BASE_URL = os.environ.get("MONITORING_API_URL", "http://localhost:5000/api/v1")
API_KEY = os.environ.get("MONITORING_API_KEY")
REQUEST_TIMEOUT_SECONDS = float(os.environ.get("MONITORING_TIMEOUT", "5"))
HISTORY_LIMIT = int(os.environ.get("MONITORING_HISTORY_LIMIT", "20"))

METRICS_SHOWN = ["cpu-usage", "memory-usage", "disk-usage"]


# ---------------------------------------------------------------------------
# Role helpers. current_role() is now a thin wrapper so the rest of this
# file (and the templates) didn't need to change when Task 2 landed.
# ---------------------------------------------------------------------------
def current_role():
    return current_user_role()


def require_role(*allowed_roles):
    """Decorator kept ready for when a role actually needs restricting
    (e.g. a future admin/config page). Unused by any route today because
    every current route is viewer-safe, but it means adding a restricted
    route later doesn't need new plumbing."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if current_role() not in allowed_roles:
                abort(403)
            return view_func(*args, **kwargs)
        return wrapped
    return decorator


# ---------------------------------------------------------------------------
# Small API client helpers — all server-side; the API key never reaches
# the browser.
# ---------------------------------------------------------------------------
def api_get(path, params=None):
    headers = {"X-API-Key": API_KEY} if API_KEY else {}
    try:
        resp = requests.get(
            f"{API_BASE_URL}{path}",
            headers=headers,
            params=params,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return resp.json(), None
    except requests.RequestException as exc:
        logger.error("API call to %s failed: %s", path, exc)
        return None, str(exc)


def api_post(path, json_body):
    headers = {"X-API-Key": API_KEY} if API_KEY else {}
    try:
        resp = requests.post(
            f"{API_BASE_URL}{path}",
            headers=headers,
            json=json_body,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        return resp.json(), resp.status_code
    except requests.RequestException as exc:
        logger.error("API POST to %s failed: %s", path, exc)
        return {"error": str(exc)}, 502


def get_health():
    body, err = api_get("/health")
    if err:
        return {"status": "unreachable", "database": "unknown"}
    return body


def get_systems():
    body, err = api_get("/systems")
    if err or not body:
        return []
    return body.get("systems", [])


def get_latest_metrics(hostname):
    """One most-recent reading per metric we care about, for the dashboard row."""
    latest = {}
    for metric in METRICS_SHOWN:
        body, err = api_get("/metrics", params={"host": hostname, "metric": metric, "limit": 1})
        if err or not body or not body.get("results"):
            latest[metric] = None
            continue
        latest[metric] = body["results"][0]
    return latest


def get_history(hostname):
    """Up to HISTORY_LIMIT recent readings per metric, newest first, for the
    per-host detail page."""
    history = {}
    for metric in METRICS_SHOWN:
        body, err = api_get(
            "/metrics", params={"host": hostname, "metric": metric, "limit": HISTORY_LIMIT}
        )
        history[metric] = [] if (err or not body) else body.get("results", [])
    return history


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
@login_required
def dashboard():
    health = get_health()
    hosts = get_systems()
    rows = [{"hostname": h, "latest": get_latest_metrics(h)} for h in hosts]
    return render_template(
        "dashboard.html",
        health=health,
        rows=rows,
        role=current_role(),
        user_name=current_user_name(),
        metrics_shown=METRICS_SHOWN,
    )


@app.route("/host/<hostname>")
@login_required
def host_detail(hostname):
    hosts = get_systems()
    if hostname not in hosts:
        abort(404)
    history = get_history(hostname)
    return render_template(
        "host.html",
        hostname=hostname,
        history=history,
        role=current_role(),
        user_name=current_user_name(),
        metrics_shown=METRICS_SHOWN,
    )


@app.route("/ingest/metrics", methods=["POST"])
def ingest_metrics():
    """Machine-to-machine ingest endpoint for automated collector scripts
    (e.g. the MON01 Python agent, see agents/mon01_agent.py - Task 5).

    The backend API runs with --ingress internal (Task 4): it is never
    exposed to the public internet, only reachable from inside the
    Container Apps environment's own VNet. A script running outside Azure
    (MON01, in the GNS3 lab) has no path to call it directly unless a
    Site-to-Site VPN into that VNet is up and routing correctly.

    Human users authenticate interactively via Entra ID (see
    auth.login_required on the dashboard/host_detail routes above) - that
    flow needs a real browser and can't be driven by an unattended script.
    So this one route, on the already-public frontend, accepts the same
    shared API key the frontend itself already uses to call the backend,
    and simply forwards the request on to the real internal API over the
    Container Apps environment's internal networking. The backend is still
    never exposed directly to the internet; this is the one deliberate,
    narrow, key-authenticated bridge for machine clients. Documented here
    and in the Security Report (Task 6) as a conscious ZTA trade-off.
    """
    supplied = request.headers.get("X-API-Key")
    if not API_KEY or not supplied or supplied != API_KEY:
        return jsonify({"error": "unauthorized"}), 401

    body = request.get_json(silent=True)
    if not body:
        return jsonify({"error": "request body must be JSON"}), 400

    result, status = api_post("/metrics", body)
    return jsonify(result), status


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404, message="That host isn't known to the monitoring API."), 404


@app.errorhandler(403)
def forbidden(_e):
    return render_template("error.html", code=403, message="Your role doesn't have access to this page."), 403


@app.errorhandler(401)
def unauthorized(_e):
    return render_template("error.html", code=401, message="Sign-in failed or was cancelled."), 401


if __name__ == "__main__":
    # Local/dev entry point only. Under Docker Compose and in the real Azure
    # deployment (Task 4), the container runs under gunicorn instead (see
    # Dockerfile), and MONITORING_API_URL becomes the api container's service
    # name, e.g. http://api:8000/api/v1, matching the port the real backend
    # image (acrmon.azurecr.io/monitoring-app:v1) already runs gunicorn on.
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5050)))
