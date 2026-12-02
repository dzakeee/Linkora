"""Application factory for Linkora."""

from __future__ import annotations

import logging
import os
import sys
from datetime import timezone

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import get_config
from app.errors import LinkoraError
from app.extensions import csrf, db, limiter, migrate
from app.helpers import (
    absolute_url,
    app_timezone,
    apply_security_headers,
    base_url,
    format_datetime,
)

__all__ = ["create_app"]


def create_app(config_name: str | None = None, **overrides) -> Flask:
    """Build and configure a Linkora application instance."""
    app = Flask(__name__, instance_relative_config=True)

    config_class = get_config(config_name)
    app.config.from_object(config_class)
    if overrides:
        app.config.update(overrides)

    _ensure_instance_folder(app)
    _configure_logging(app)
    _init_extensions(app)
    _register_blueprints(app)
    _register_jinja(app)
    _register_error_handlers(app)
    _register_hooks(app)
    _register_cli(app)
    _warn_missing_secret(app)

    return app


def _ensure_instance_folder(app: Flask) -> None:
    """Create the instance folder when the filesystem allows it.

    Serverless platforms mount the deployment read-only, so this is best-effort:
    a missing instance folder is harmless when ``DATABASE_URL`` is configured.
    """
    try:
        os.makedirs(app.instance_path, exist_ok=True)
    except OSError:
        pass

    # Also make sure the parent of an explicitly configured SQLite path exists.
    sqlite_path = app.config.get("SQLITE_PATH")
    if sqlite_path:
        try:
            os.makedirs(os.path.dirname(sqlite_path), exist_ok=True)
        except OSError:
            pass


def _configure_logging(app: Flask) -> None:
    """Send logs to stdout so Render captures them in the run console."""
    level = logging.DEBUG if app.config.get("DEBUG") else logging.INFO
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("[%(asctime)s] %(levelname)s in %(module)s: %(message)s")
    )

    root = logging.getLogger()
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        root.addHandler(handler)
    root.setLevel(level)

    app.logger.setLevel(level)


def _init_extensions(app: Flask) -> None:
    db.init_app(app)
    # render_as_batch lets Alembic alter columns on SQLite (local development);
    # PostgreSQL ignores the setting.
    migrate.init_app(app, db, render_as_batch=True)
    csrf.init_app(app)
    limiter.init_app(app)

    # Render terminates TLS at its edge proxy, so exactly one X-Forwarded-* hop
    # is trusted. Without this, url_for(_external=True) would emit http:// and
    # the session cookie's Secure flag would misbehave.
    hops = int(app.config.get("TRUSTED_PROXY_COUNT", 0) or 0)
    if hops:
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops, x_port=hops
        )


def _register_blueprints(app: Flask) -> None:
    from app.admin import bp as admin_bp
    from app.auth import bp as auth_bp
    from app.public import bp as public_bp
    from app.public.routes import register_catch_all

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    # The catch-all short-link route is registered last so it can never shadow
    # a real route such as /admin or /static.
    register_catch_all(app)


def _register_jinja(app: Flask) -> None:
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True
    app.jinja_env.globals.update(
        app_name=lambda: app.config.get("APP_NAME", "Linkora"),
        base_url=base_url,
        absolute_url=absolute_url,
        current_year=lambda: __import__("datetime").date.today().year,
    )
    app.jinja_env.filters["datetime_local"] = _format_datetime_local
    app.jinja_env.filters["localtime"] = format_datetime
    app.jinja_env.filters["humanize_dt"] = format_datetime


def _format_datetime_local(value) -> str:
    """Format a stored UTC datetime for an ``input[type=datetime-local]``."""
    if value is None:
        return ""
    try:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(app_timezone()).strftime("%Y-%m-%dT%H:%M")
    except Exception:  # pragma: no cover - defensive
        return ""


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(LinkoraError)
    def _handle_app_error(error: LinkoraError):
        if _wants_json():
            return jsonify({"ok": False, "error": error.message}), 400
        return (
            render_template(
                "errors/400.html",
                message=error.message,
                title="Permintaan Tidak Valid",
            ),
            400,
        )

    @app.errorhandler(404)
    def _handle_404(error):
        if _wants_json():
            return jsonify({"ok": False, "error": "Not found"}), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(410)
    def _handle_410(error):
        if _wants_json():
            return jsonify({"ok": False, "error": "Gone"}), 410
        return render_template("errors/410.html"), 410

    @app.errorhandler(429)
    def _handle_429(error):
        if _wants_json():
            return jsonify({"ok": False, "error": "Terlalu banyak permintaan."}), 429
        return (
            render_template(
                "errors/429.html",
                message=getattr(error, "description", "Terlalu banyak permintaan."),
            ),
            429,
        )

    @app.errorhandler(403)
    def _handle_403(error):
        if _wants_json():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(503)
    def _handle_503(error):
        if _wants_json():
            return jsonify({"ok": False, "error": "Service unavailable"}), 503
        return render_template("errors/503.html"), 503

    @app.errorhandler(HTTPException)
    def _handle_http_exception(error: HTTPException):
        if _wants_json():
            return jsonify({"ok": False, "error": error.description}), error.code
        return (
            render_template(
                "errors/generic.html",
                code=error.code,
                name=error.name,
                description=error.description,
            ),
            error.code,
        )

    @app.errorhandler(Exception)
    def _handle_unexpected(error: Exception):
        if isinstance(error, HTTPException):
            return _handle_http_exception(error)
        app.logger.exception("Unhandled exception: %s", error)
        if _wants_json():
            return jsonify({"ok": False, "error": "Terjadi kesalahan server."}), 500
        return render_template("errors/500.html"), 500


def _wants_json() -> bool:
    if request.path.startswith("/api/"):
        return True
    accept = request.accept_mimetypes
    return (
        accept["application/json"] >= accept["text/html"]
        and accept["application/json"] > 0
    )


def _register_hooks(app: Flask) -> None:
    @app.after_request
    def _after(response):
        return apply_security_headers(response)


def _register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db_command():
        """Create any missing tables. Safe to run repeatedly (idempotent)."""
        from app.bootstrap import init_database

        print(init_database(run_migrations=False).summary())

    @app.cli.command("seed-demo")
    def seed_demo_command():
        """Insert a few demo links so the dashboard is not empty in dev."""
        from app.bootstrap_demo import seed_demo_links

        print(seed_demo_links())


def _warn_missing_secret(app: Flask) -> None:
    if str(app.config.get("SECRET_KEY", "")).startswith("dev-only"):
        if not app.config.get("DEBUG") and not app.config.get("TESTING"):
            app.logger.warning(
                "SECRET_KEY is not set. Sessions are insecure in production. "
                "Set the SECRET_KEY environment variable."
            )
