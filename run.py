"""WSGI/gunicorn entry point for Linkora.

Render runs ``gunicorn run:app``. The module-level ``app`` is built once per
worker, and :func:`_bootstrap_database` runs Alembic migrations exactly once per
process start so a fresh Neon database is initialised automatically.
"""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

# Load .env before the application factory reads configuration. In production
# Render injects real environment variables and no .env file exists, so this is
# a no-op there.
load_dotenv()

from app import create_app  # noqa: E402  (import after load_dotenv on purpose)

logger = logging.getLogger(__name__)

app = create_app()


def _bootstrap_database(flask_app) -> None:
    """Initialise the schema once at process start.

    Guarded by an environment flag so that gunicorn's ``--preload`` and
    multi-worker setups do not race Alembic against each other. When
    ``SKIP_DB_BOOTSTRAP`` is set, the schema is assumed to already exist (the
    normal state after the first deploy).

    Failures are logged, never raised: the app must still start so that the
    health endpoint can explain what went wrong instead of the platform showing
    an opaque "application failed to boot" error.
    """
    if os.environ.get("SKIP_DB_BOOTSTRAP", "").lower() in {"1", "true", "yes"}:
        logger.info("SKIP_DB_BOOTSTRAP set - skipping schema bootstrap")
        return

    with flask_app.app_context():
        try:
            from app.bootstrap import init_database

            result = init_database(run_migrations=True)
            logger.info(result.summary())
        except Exception:  # pragma: no cover - depends on live database
            logger.exception(
                "Database bootstrap failed. The app will start but requests "
                "requiring the database will fail until this is resolved."
            )


_bootstrap_database(app)


if __name__ == "__main__":  # local development only
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=app.config.get("DEBUG", False))
