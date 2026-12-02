"""Administrator blueprint: dashboard, link management, analytics, settings."""

from __future__ import annotations

from flask import Blueprint

bp = Blueprint("admin", __name__)

from app.admin import routes  # noqa: E402,F401  (register route handlers)
