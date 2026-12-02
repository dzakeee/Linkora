"""Flask CLI entry-point configuration.

Flask's ``--app`` autodiscovery loads ``config.py`` from the project root for
``flask`` commands such as ``flask db upgrade``. The real configuration lives
in :mod:`app.config`; this module only re-exports it so the CLI and the
application factory always agree.
"""

from __future__ import annotations

try:  # pragma: no cover - convenience when running from the project root
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

from app.config import (  # noqa: E402  (import after load_dotenv on purpose)
    Config,
    DevelopmentConfig,
    ProductionConfig,
    TestingConfig,
    get_config,
    normalize_database_url,
)

__all__ = [
    "Config",
    "DevelopmentConfig",
    "ProductionConfig",
    "TestingConfig",
    "get_config",
    "normalize_database_url",
]
