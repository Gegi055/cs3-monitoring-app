"""
CS3 Task 2 — Entra ID authentication (OAuth 2.0 / OpenID Connect), REQ-S2P3-02.

Uses MSAL's confidential-client Authorization Code flow, the same pattern
Microsoft's own quickstart uses for a server-side Flask app: this app never
sees the user's password, Entra ID handles that, and all we get back is an
ID token with the signed-in user's claims.

Three routes:
  GET /login      - starts the flow: builds the Microsoft login URL and
                     redirects the browser there
  GET /getAToken  - the redirect URI Entra ID sends the user back to with an
                     auth code; MSAL exchanges it here for tokens
  GET /logout     - clears the local session AND signs the user out of
                     Entra ID (not just this app)

login_required wraps any route that needs a signed-in user. In app.py that's
the dashboard and host_detail routes from Task 1.

current_user_role() is the real implementation of the current_role() seam
Task 1 left as a stub: it reads the signed-in user's App Role from their ID
token claims. Entra ID only issues a 'roles' claim once App Roles are
defined on the app registration AND assigned to specific users/groups -
neither is set up yet since full RBAC is explicitly out of scope, so every
signed-in user is a 'viewer' until that's done, same as before, just now
driven by a real claim lookup instead of a hardcoded string.
"""
import os
from functools import wraps

try:
    # Defensive: loads .env if this module is ever imported before app.py
    # does it (app.py normally does this first, but a module shouldn't
    # depend on being imported in a particular order to read its own config).
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import msal
from flask import Blueprint, redirect, request, session, url_for, render_template

CLIENT_ID = os.environ.get("ENTRA_CLIENT_ID")
CLIENT_SECRET = os.environ.get("ENTRA_CLIENT_SECRET")
TENANT_ID = os.environ.get("ENTRA_TENANT_ID")
AUTHORITY = f"https://login.microsoftonline.com/{TENANT_ID}" if TENANT_ID else None
SCOPE = ["User.Read"]  # minimal - enough to sign the user in, nothing else

auth_bp = Blueprint("auth", __name__)


def _build_msal_app(cache=None):
    return msal.ConfidentialClientApplication(
        CLIENT_ID, authority=AUTHORITY, client_credential=CLIENT_SECRET, token_cache=cache
    )


def _load_cache():
    cache = msal.SerializableTokenCache()
    if session.get("token_cache"):
        cache.deserialize(session["token_cache"])
    return cache


def _save_cache(cache):
    if cache.has_state_changed:
        session["token_cache"] = cache.serialize()


@auth_bp.route("/login")
def login():
    session["flow"] = _build_msal_app().initiate_auth_code_flow(
        SCOPE, redirect_uri=url_for("auth.authorized", _external=True)
    )
    return redirect(session["flow"]["auth_uri"])


@auth_bp.route("/getAToken")
def authorized():
    cache = _load_cache()
    result = _build_msal_app(cache).acquire_token_by_auth_code_flow(
        session.get("flow", {}), request.args
    )
    if "error" in result:
        return (
            render_template(
                "error.html", code=401,
                message=result.get("error_description", "Sign-in failed."),
            ),
            401,
        )
    session["user"] = result.get("id_token_claims", {})
    _save_cache(cache)
    return redirect(url_for("dashboard"))


@auth_bp.route("/logout")
def logout():
    session.clear()
    return redirect(
        f"{AUTHORITY}/oauth2/v2.0/logout"
        f"?post_logout_redirect_uri={url_for('dashboard', _external=True)}"
    )


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("auth.login"))
        return view_func(*args, **kwargs)
    return wrapped


def current_user_name():
    return session.get("user", {}).get("name", "unknown")


def current_user_role():
    roles = session.get("user", {}).get("roles") or []
    return roles[0] if roles else "viewer"
