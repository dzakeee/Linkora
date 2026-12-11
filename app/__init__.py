"""Application factory for Linkora."""

from __future__ import annotations

import logging
import os
import re
import sys
from datetime import timezone

from flask import Flask, jsonify, render_template, request, session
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
    wants_json,
)
from app.site_settings import site_tagline, site_title

__all__ = ["create_app"]


def create_app(config_name: str | None = None, **overrides) -> Flask:
    """Build and configure a Linkora application instance."""
    app = Flask(__name__, instance_relative_config=True)

    config_class = get_config(config_name)
    app.config.from_object(config_class)
    _apply_runtime_config(app)
    if overrides:
        app.config.update(overrides)

    _ensure_instance_folder(app)
    _configure_logging(app)
    _init_extensions(app)
    _register_blueprints(app)
    _register_context_processors(app)
    _register_jinja(app)
    _register_error_handlers(app)
    _register_hooks(app)
    _register_cli(app)
    _warn_missing_secret(app)
    _warn_weak_rate_limit_storage(app)

    return app


def _apply_runtime_config(app: Flask) -> None:
    """Read environment-driven config that must not be frozen at import time.

    ``app/config.py`` evaluates its class attributes once, when the module is
    first imported. Variables an operator sets per deployment therefore have to
    be re-read here, before extensions are initialised.
    """
    storage_uri = os.environ.get("RATELIMIT_STORAGE_URI", "").strip()
    if storage_uri:
        app.config["RATELIMIT_STORAGE_URI"] = storage_uri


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
    _init_limiter(app)

    # Render terminates TLS at its edge proxy, so exactly one X-Forwarded-* hop
    # is trusted. Without this, url_for(_external=True) would emit http:// and
    # the session cookie's Secure flag would misbehave.
    hops = int(app.config.get("TRUSTED_PROXY_COUNT", 0) or 0)
    if hops:
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops, x_port=hops
        )


def _init_limiter(app: Flask) -> None:
    """Initialise Flask-Limiter, degrading to memory storage instead of crashing.

    A shared Redis-compatible backend (Upstash, ElastiCache, local Redis) is the
    only way rate limits mean anything across serverless instances, so it is
    configured through ``RATELIMIT_STORAGE_URI``. If that backend is
    unavailable - driver not installed, malformed URI, unreachable host - the
    app must still boot: limits fall back to per-process memory storage and the
    downgrade is logged loudly (without ever printing credentials).
    """
    configured = str(app.config.get("RATELIMIT_STORAGE_URI") or "memory://")
    try:
        limiter.init_app(app)
        return
    except Exception as exc:
        # ``exc`` can embed the raw URI (limits echoes it back), so the message
        # is scrubbed before it reaches the log stream.
        app.logger.error(
            "Rate-limit storage %s is unusable (%s: %s); falling back to memory:// "
            "- limits will be per-instance only.",
            _redact_uri(configured),
            type(exc).__name__,
            _redact_credentials(str(exc)),
        )
        app.config["RATELIMIT_STORAGE_URI"] = "memory://"
        limiter.init_app(app)


#: ``scheme://user:password@host`` - the credential part must never be logged.
_URI_CREDENTIALS_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")


def _redact_credentials(text: str) -> str:
    """Strip ``user:password@`` out of any URI embedded in a message."""
    return _URI_CREDENTIALS_RE.sub(r"\1***:***@", text)


def _redact_uri(uri: str) -> str:
    """Scheme + host only, so storage errors never leak a password to logs."""
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(uri)
        host = parts.hostname or "?"
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme}://{host}{port}"
    except ValueError:
        return "<unparseable-uri>"


def _register_blueprints(app: Flask) -> None:
    from app.admin import bp as admin_bp
    from app.auth import bp as auth_bp
    from app.web import bp as public_bp
    from app.web.routes import register_catch_all

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    # The catch-all short-link route is registered last so it can never shadow
    # a real route such as /admin or /static.
    register_catch_all(app)


def _register_context_processors(app: Flask) -> None:
    @app.context_processor
    def _inject_template_globals() -> dict:
        """Values every template needs but no view should have to pass.

        ``admin_logged_in`` drives the header navigation; without this processor
        the variable is Jinja-undefined and the admin menu silently never shows.
        """
        username = session.get("admin_username")
        pinned = (request.cookies.get("linkora_theme") or "").strip().lower()
        return {
            "admin_logged_in": bool(username),
            "current_admin": username or "",
            # Rendered on <html data-theme>, so a pinned theme never flashes:
            # the browser cannot run an inline bootstrap script under our CSP.
            "theme_pref": pinned if pinned in {"light", "dark"} else "",
        }


def _register_jinja(app: Flask) -> None:
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True
    app.jinja_env.globals.update(
        # Site identity comes from the database-backed settings (see
        # app/site_settings.py) so the admin Settings page has a real effect.
        app_name=site_title,
        site_tagline=site_tagline,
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
        if wants_json():
            return jsonify({"ok": False, "error": error.message}), 400
        return (
            render_template(
                "errors/400.html",
                message=error.message,
                title="Invalid request",
            ),
            400,
        )

    @app.errorhandler(404)
    def _handle_404(error):
        if wants_json():
            return jsonify({"ok": False, "error": "Not found"}), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(410)
    def _handle_410(error):
        if wants_json():
            return jsonify({"ok": False, "error": "Gone"}), 410
        return render_template("errors/410.html"), 410

    @app.errorhandler(429)
    def _handle_429(error):
        if wants_json():
            return jsonify({"ok": False, "error": "Too many requests."}), 429
        return (
            render_template(
                "errors/429.html",
                message=getattr(error, "description", "Too many requests."),
            ),
            429,
        )

    @app.errorhandler(403)
    def _handle_403(error):
        if wants_json():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(503)
    def _handle_503(error):
        if wants_json():
            return jsonify({"ok": False, "error": "Service unavailable"}), 503
        return render_template("errors/503.html"), 503

    @app.errorhandler(HTTPException)
    def _handle_http_exception(error: HTTPException):
        if wants_json():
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
        if wants_json():
            return jsonify({"ok": False, "error": "Something went wrong on our side."}), 500
        return render_template("errors/500.html"), 500


def _register_hooks(app: Flask) -> None:
    @app.after_request
    def _after(response):
        return apply_security_headers(response)


def _register_cli(app: Flask) -> None:
    from app.cli import register_cli

    register_cli(app)


def _warn_missing_secret(app: Flask) -> None:
    if str(app.config.get("SECRET_KEY", "")).startswith("dev-only"):
        if not app.config.get("DEBUG") and not app.config.get("TESTING"):
            app.logger.warning(
                "SECRET_KEY is not set. Sessions are insecure in production. "
                "Set the SECRET_KEY environment variable."
            )


def _warn_weak_rate_limit_storage(app: Flask) -> None:
    """Be explicit when rate limiting is only per-process.

    ``memory://`` storage counts requests per instance. On a serverless platform
    every cold instance starts from zero, so the configured limits are a soft
    deterrent rather than a real brute-force defence. Set
    ``RATELIMIT_STORAGE_URI`` to a Redis-compatible URI (for example an Upstash
    Redis TLS endpoint) for shared counters. See README "Rate limiting".
    """
    uri = str(app.config.get("RATELIMIT_STORAGE_URI", "memory://"))
    if uri.startswith("memory://"):
        if not app.config.get("TESTING"):
            app.logger.warning(
                "Rate limits use in-process memory storage; counters are NOT "
                "shared between instances. Set RATELIMIT_STORAGE_URI to a "
                "Redis-compatible URI for real protection."
            )
