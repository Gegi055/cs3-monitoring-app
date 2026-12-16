
import os
import logging
from functools import wraps

try:
   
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


app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1, x_for=0, x_port=1)

app.secret_key = os.environ.get("FLASK_SECRET_KEY")
if not app.secret_key:
 
    logger.warning("FLASK_SECRET_KEY is not set - sessions/login will not work correctly.")


from flask_session import Session
app.config["SESSION_TYPE"] = "filesystem"
Session(app)

app.register_blueprint(auth_bp)

API_BASE_URL = os.environ.get("MONITORING_API_URL", "http://localhost:5000/api/v1")
API_KEY = os.environ.get("MONITORING_API_KEY")
REQUEST_TIMEOUT_SECONDS = float(os.environ.get("MONITORING_TIMEOUT", "5"))
HISTORY_LIMIT = int(os.environ.get("MONITORING_HISTORY_LIMIT", "20"))

METRICS_SHOWN = ["cpu-usage", "memory-usage", "disk-usage"]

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

    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5050)))
