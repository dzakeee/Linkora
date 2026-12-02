"""Login / logout routes with brute-force protection."""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

from flask import (
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.auth import bp
from app.extensions import limiter
from app.models import verify_admin_credentials

logger = logging.getLogger(__name__)


def _safe_next(target: str | None) -> str:
    """Only allow same-origin relative redirect targets (open-redirect guard)."""
    default = url_for("admin.dashboard")
    if not target:
        return default
    candidate = target.strip()
    if not candidate.startswith("/") or candidate.startswith("//"):
        return default
    parts = urlsplit(candidate)
    if parts.scheme or parts.netloc or "\\" in candidate:
        return default
    return candidate


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit(
    "10 per minute",
    methods=["POST"],
    error_message="Terlalu banyak percobaan login. Coba lagi beberapa saat lagi.",
)
def login():
    """Authenticate the single administrator account."""
    if session.get("admin_username"):
        return redirect(url_for("admin.dashboard"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if verify_admin_credentials(username, password, current_app):
            session.clear()
            session["admin_username"] = username
            session.permanent = True
            logger.info("Administrator '%s' logged in", username)
            flash("Selamat datang kembali!", "success")
            target = request.args.get("next") or request.form.get("next")
            return redirect(_safe_next(target))

        # Deliberately vague: never reveal which part was wrong.
        logger.warning("Failed admin login for username '%s'", username[:64])
        flash("Username atau password salah.", "error")
        return render_template("auth/login.html", username=username), 401

    return render_template("auth/login.html", username="")


@bp.post("/logout")
def logout():
    """Destroy the administrator session.

    POST-only so it cannot be triggered by a cross-site image tag; Flask-WTF
    validates the CSRF token.
    """
    username = session.get("admin_username")
    session.clear()
    if username:
        logger.info("Administrator '%s' logged out", username)
    flash("Anda telah logout.", "success")
    return redirect(url_for("public.home"))
