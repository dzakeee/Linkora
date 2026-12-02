"""Flask extension singletons.

Kept in a dedicated module so blueprints can ``from app.extensions import db``
without creating circular imports through the application factory.
"""

from __future__ import annotations

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()
migrate = Migrate()
csrf = CSRFProtect()


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    """Turn on foreign-key enforcement for SQLite connections.

    SQLite ships with foreign keys disabled by default, which would silently
    break ``ON DELETE CASCADE`` (for example deleting a link leaving orphaned
    click rows). PostgreSQL enforces constraints natively, so this only affects
    local development and the test suite.
    """
    if dbapi_connection.__class__.__module__.split(".")[0] != "sqlite3":
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()



def _rate_limit_key() -> str:
    """Rate-limit key.

    Authenticated administrators are keyed by username so that a shared NAT
    address does not throttle an entire office; anonymous traffic falls back to
    the client IP (as resolved by ``ProxyFix``).
    """
    try:
        from flask import session

        username = session.get("admin_username")
        if username:
            return f"user:{username}"
    except RuntimeError:  # pragma: no cover - outside request context
        pass
    return f"ip:{get_remote_address()}"


limiter = Limiter(key_func=_rate_limit_key)
