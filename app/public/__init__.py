"""Public blueprint: landing page, health check, QR codes and redirects."""

from __future__ import annotations

from flask import Blueprint

bp = Blueprint("public", __name__)

from app.public import routes  # noqa: E402,F401  (register route handlers)
