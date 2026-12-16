
import os
from functools import wraps

try:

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
SCOPE = ["User.Read"]  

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
