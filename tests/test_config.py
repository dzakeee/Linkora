"""Tests for configuration resolution: database URLs, engine options, env overrides.

These lock down Neon-specific behaviour that is easy to break silently:
prepared statements must be disabled behind PgBouncer but not forced on a
direct connection, and operator-facing environment variables must be read at
app-construction time rather than frozen at import time.
"""

from __future__ import annotations

from app import create_app
from app.config import (
    ProductionConfig,
    TestingConfig,
    _build_engine_options,
    _uses_neon_pooler,
    get_config,
    normalize_database_url,
)

POOLER_URL = (
    "postgresql://neondb_owner:***@ep-cool-123-pooler.ap-southeast-1.aws.neon.tech"
    "/neondb?sslmode=require"
)
DIRECT_URL = (
    "postgresql://neondb_owner:***@ep-cool-123.ap-southeast-1.aws.neon.tech"
    "/neondb?sslmode=require"
)


# ----------------------------------------------------------------------
# URL normalisation
# ----------------------------------------------------------------------
def test_normalize_adds_psycopg_driver_and_sslmode():
    result = normalize_database_url("postgres://user:***@host/db")
    assert result.startswith("postgresql+psycopg://")
    assert "sslmode=require" in result


def test_normalize_keeps_known_psycopg_params_and_drops_others():
    result = normalize_database_url(
        "postgresql://u:***@h/d?pgbouncer=true&sslmode=require&connect_timeout=5"
    )
    assert "pgbouncer" not in result
    assert "sslmode=require" in result
    assert "connect_timeout=5" in result


def test_normalize_falls_back_to_sqlite_when_empty():
    assert normalize_database_url(None).startswith("sqlite:///")
    assert normalize_database_url("").startswith("sqlite:///")


def test_sqlite_path_honours_environment(monkeypatch, tmp_path):
    """Serverless filesystems are read-only, so SQLITE_PATH must win."""
    from app import config as config_module

    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "nested" / "linkora.db"))

    resolved = config_module._resolve_sqlite_path()

    assert resolved.endswith("linkora.db")
    assert str(tmp_path) in resolved
    assert config_module.normalize_database_url(None).startswith("sqlite:///")


# ----------------------------------------------------------------------
# Engine options
# ----------------------------------------------------------------------
def test_pooler_detection():
    assert _uses_neon_pooler(POOLER_URL) is True
    assert _uses_neon_pooler(DIRECT_URL) is False
    assert _uses_neon_pooler(None) is False


def test_engine_options_disable_prepared_statements_for_pooler():
    uri = normalize_database_url(POOLER_URL)
    options = _build_engine_options(uri, POOLER_URL)

    assert options["connect_args"]["prepare_threshold"] is None
    assert options["pool_pre_ping"] is True
    assert options["pool_recycle"] == 280


def test_engine_options_do_not_disable_prepared_statements_for_direct_connection():
    """The old ``or raw_url`` short-circuit made the pooler check meaningless."""
    uri = normalize_database_url(DIRECT_URL)
    options = _build_engine_options(uri, DIRECT_URL)

    assert "prepare_threshold" not in options["connect_args"]
    assert options["connect_args"]["connect_timeout"] == 10


def test_engine_options_for_sqlite_are_minimal():
    options = _build_engine_options("sqlite:////tmp/linkora.db", None)
    assert options == {"pool_pre_ping": True}


# ----------------------------------------------------------------------
# Config resolution
# ----------------------------------------------------------------------
def test_get_config_falls_back_to_production_for_unknown_names():
    assert get_config("staging") is ProductionConfig
    assert get_config("PRODUCTION") is ProductionConfig


def test_testing_config_uses_in_memory_sqlite_and_disables_protections():
    assert TestingConfig.SQLALCHEMY_DATABASE_URI == "sqlite:///:memory:"
    assert TestingConfig.WTF_CSRF_ENABLED is False
    assert TestingConfig.RATELIMIT_ENABLED is False


def test_vercel_environment_implies_production(monkeypatch):
    from app import config as config_module

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("FLASK_ENV", raising=False)
    monkeypatch.delenv("RENDER", raising=False)

    assert config_module._default_env_name() == "production"
    assert config_module.get_config(None) is config_module.ProductionConfig


def test_absent_platform_flags_mean_development(monkeypatch):
    from app import config as config_module

    for name in ("APP_ENV", "FLASK_ENV", "VERCEL", "RENDER"):
        monkeypatch.delenv(name, raising=False)

    assert config_module._default_env_name() == "development"


# ----------------------------------------------------------------------
# Rate-limit storage configuration
# ----------------------------------------------------------------------
def test_ratelimit_storage_defaults_to_memory(monkeypatch):
    monkeypatch.delenv("RATELIMIT_STORAGE_URI", raising=False)
    app = create_app("testing")
    assert app.config["RATELIMIT_STORAGE_URI"] == "memory://"


def test_ratelimit_storage_is_read_from_environment_at_construction(monkeypatch):
    """Class attributes are frozen at import; create_app must re-read the env."""
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "rediss://default:tok@eu1.redis.upstash.io:6379")
    app = create_app("testing")
    assert app.config["RATELIMIT_STORAGE_URI"].startswith("rediss://")


def test_ratelimit_storage_override_wins_over_environment(monkeypatch):
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "rediss://env-host:6379")
    app = create_app("testing", RATELIMIT_STORAGE_URI="memory://")
    assert app.config["RATELIMIT_STORAGE_URI"] == "memory://"


def test_unusable_ratelimit_storage_falls_back_to_memory(monkeypatch, caplog):
    """A bad storage URI must not stop the app from booting."""
    import logging

    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "not-a-real-scheme://host:1234")

    with caplog.at_level(logging.ERROR):
        # Production config: the testing profile disables the limiter entirely,
        # which would skip storage construction and prove nothing.
        app = create_app("production", TESTING=False, DATABASE_URL=None)

    assert app.config["RATELIMIT_STORAGE_URI"] == "memory://"
    assert any("falling back to memory" in record.message for record in caplog.records)


def test_ratelimit_storage_error_log_redacts_credentials(monkeypatch, caplog):
    import logging

    monkeypatch.setenv(
        "RATELIMIT_STORAGE_URI", "not-a-real-scheme://user:supersecrettoken@host:6379"
    )

    with caplog.at_level(logging.ERROR):
        create_app("production", TESTING=False, DATABASE_URL=None)

    assert "supersecrettoken" not in caplog.text
    assert "not-a-real-scheme://host:6379" in caplog.text


def test_production_warns_when_rate_limit_storage_is_in_memory(monkeypatch, caplog):
    monkeypatch.delenv("RATELIMIT_STORAGE_URI", raising=False)
    import logging

    with caplog.at_level(logging.WARNING):
        create_app("production", TESTING=False, DATABASE_URL=None)

    assert any("memory storage" in record.message for record in caplog.records)


def test_no_warning_when_shared_storage_configured(monkeypatch, caplog):
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "redis://localhost:6379/0")
    import logging

    with caplog.at_level(logging.WARNING):
        create_app("production", TESTING=False, DATABASE_URL=None)

    assert not any("memory storage" in record.message for record in caplog.records)


def test_secret_key_override_wins(monkeypatch):
    """Config reads SECRET_KEY at import; explicit overrides must still win."""
    app = create_app("testing", SECRET_KEY="explicit-override")
    assert app.config["SECRET_KEY"] == "explicit-override"


def test_missing_secret_key_warns_in_production(caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        create_app(
            "production",
            TESTING=False,
            DEBUG=False,
            SECRET_KEY="dev-only-insecure-secret-key",
            DATABASE_URL=None,
        )

    assert any("SECRET_KEY" in record.message for record in caplog.records)
