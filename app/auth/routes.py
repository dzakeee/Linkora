"""Login / logout routes with brute-force protection."""

from __future__ import annotations

import logging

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
from app.helpers import safe_redirect_target
from app.models import verify_admin_credentials

logger = logging.getLogger(__name__)


def _safe_next(target: str | None) -> str:
    """Only allow same-origin relative redirect targets (open-redirect guard).

    Thin wrapper around :func:`app.helpers.safe_redirect_target` so the guard
    lives in exactly one place and is shared with the admin routes.
    """
    return safe_redirect_target(target, url_for("admin.dashboard"))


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
