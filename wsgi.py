"""Vercel serverless entry point.

Vercel's Python runtime looks for a module-level WSGI callable named ``app`` in
``app.py``, ``index.py``, ``server.py``, ``main.py``, ``wsgi.py``, ``asgi.py``,
or the same filenames inside ``src/`` or ``app/``. This file provides that
callable; the project layout, application factory, templates and static assets
are unchanged from the gunicorn deployment.

Differences from the gunicorn path (``run.py``):

* The filesystem is read-only except for ``/tmp``, so the SQLite fallback is
  redirected to ``/tmp`` rather than ``./instance``.
* Migrations are NOT run at import time. A serverless invocation must stay fast
  and multiple instances would race Alembic. Schema setup is a deliberate,
  separate step (``scripts/migrate_remote.py`` or ``scripts/deploy_vercel.py``).
"""

from __future__ import annotations

import logging
import os
import sys

# Vercel sets VERCEL=1 in the build and function environment. APP_ENV must be
# resolved before the application factory reads configuration.
os.environ.setdefault("APP_ENV", "production")
os.environ.setdefault("FLASK_ENV", "production")

# Serverless functions may only write to /tmp. Point the SQLite fallback there
# so the app still starts (and serves a clear health response) if DATABASE_URL
# is ever missing, instead of crashing on a read-only filesystem.
if os.environ.get("VERCEL") and not os.environ.get("DATABASE_URL"):
    os.environ.setdefault(
        "SQLITE_PATH", "/tmp/linkora-vercel.db"
    )

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - dotenv is optional at runtime
    pass

from app import create_app  # noqa: E402  (import after environment setup)


def _diagnose_bundle() -> str:
    """Describe what actually shipped with the function.

    Only runs when ``VERCEL_DIAGNOSE`` is set, so normal requests pay nothing.
    Vercel's bundled function cannot be inspected from outside, so this is the
    only way to see why an import failed.
    """
    lines: list[str] = []
    try:
        task_root = "/var/task"
        lines.append(f"cwd={os.getcwd()}")
        lines.append(f"sys.path[0:6]={sys.path[0:6]}")
        lines.append(f"var/task exists={os.path.isdir(task_root)}")

        if os.path.isdir(task_root):
            for name in sorted(os.listdir(task_root))[:60]:
                lines.append(f"  task/{name}")

            app_dir = os.path.join(task_root, "app")
            if os.path.isdir(app_dir):
                lines.append("  app/ contents:")
                for name in sorted(os.listdir(app_dir)):
                    marker = "/" if os.path.isdir(os.path.join(app_dir, name)) else ""
                    lines.append(f"    {name}{marker}")
            else:
                lines.append("  app/ MISSING")
    except Exception as exc:  # pragma: no cover - diagnostics only
        lines.append(f"diagnostics failed: {exc!r}")

    report = "\n".join(lines)
    print("=== Linkora bundle diagnostics ===\n" + report, flush=True)
    return report


if os.environ.get("VERCEL_DIAGNOSE"):
    _diagnose_bundle()

logging.getLogger(__name__).info(
    "Linkora starting on Vercel (env=%s, database_configured=%s)",
    os.environ.get("APP_ENV"),
    bool(os.environ.get("DATABASE_URL")),
)

app = create_app()

# Vercel's Python runtime also recognises an ``application`` alias.
application = app

__all__ = ["app", "application"]
