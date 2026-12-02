"""Public blueprint: landing page, health check, QR codes and redirects.

Note: the package is named ``web`` rather than ``public`` because Vercel's
Python builder treats a top-level ``public/`` directory as static assets and
drops it from the function bundle (the import fails with
``ModuleNotFoundError: No module named 'app.public'``). The endpoint names
themselves are unchanged.
"""

from __future__ import annotations

from flask import Blueprint

bp = Blueprint("public", __name__)

from app.web import routes  # noqa: E402,F401  (register route handlers)

