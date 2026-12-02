"""Application configuration.

All sensitive values are read from environment variables so that nothing
secret ever lives in source control. Local development falls back to a
SQLite file; production (Vercel serverless, or self-hosted gunicorn) must
supply ``DATABASE_URL`` pointing at Neon PostgreSQL.
"""

from __future__ import annotations

import os
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

basedir = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
instance_dir = os.path.join(basedir, "instance")


def _resolve_sqlite_path() -> str:
    """Where the SQLite development fallback lives.

    Honour ``SQLITE_PATH`` when set so serverless platforms (which provide only
    ``/tmp`` as writable) can redirect it. Otherwise use ``./instance``, which
    is also the folder :func:`app.create_app` creates.
    """
    configured = os.environ.get("SQLITE_PATH")
    if configured:
        return os.path.abspath(configured)
    return os.path.join(instance_dir, "linkora-dev.db")


default_sqlite_path = _resolve_sqlite_path()

#: Query parameters that are meaningful to psycopg 3 when passed through the
#: SQLAlchemy URL. Anything else is stripped so provider-specific parameters
#: (``pgbouncer=true``, ``connect_timeout`` variants, ...) cannot break the
#: driver.
_PSYCOPG_QUERY_KEYS = {
    "sslmode",
    "sslrootcert",
    "sslcert",
    "sslkey",
    "channel_binding",
    "application_name",
    "connect_timeout",
    "options",
    "target_session_attrs",
}


def normalize_database_url(url: str | None) -> str:
    """Return a SQLAlchemy-compatible URL for the given connection string.

    Handles the three URL dialects providers hand out:

    * ``postgres://``           (legacy copy-paste form)
    * ``postgresql://``         (standard libpq DSN)
    * ``postgresql+psycopg://`` (already SQLAlchemy-ready)

    The driver is always pinned to ``psycopg`` (v3) and ``sslmode=require`` is
    enforced because Neon rejects unencrypted connections.
    """
    if not url:
        return f"sqlite:///{default_sqlite_path}"

    url = url.strip()

    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix) :]
            break

    if url.startswith("postgresql+psycopg"):
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        cleaned = {k: v for k, v in query.items() if k in _PSYCOPG_QUERY_KEYS}
        cleaned.setdefault("sslmode", "require")
        url = urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(cleaned), parts.fragment)
        )

    return url


def _is_postgres(uri: str) -> bool:
    return uri.startswith("postgresql")


def _uses_neon_pooler(url: str | None) -> bool:
    """True when the URL points at Neon's PgBouncer endpoint."""
    if not url:
        return False
    try:
        netloc = urlsplit(url).netloc
    except ValueError:  # pragma: no cover - malformed URL
        return False
    return "-pooler" in netloc


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _build_engine_options(uri: str, raw_url: str | None) -> dict:
    """Engine options tuned per backend.

    SQLite cannot accept QueuePool sizing arguments, so those are only applied
    to PostgreSQL.

    ``prepare_threshold=None`` disables psycopg's automatic server-side prepared
    statements. That is *mandatory* behind Neon's PgBouncer pooler endpoint
    (prepared statements are bound to one backend connection, and the pooler
    moves queries between backends), and unnecessary for a direct connection -
    so it is applied only when the hostname really is a pooler.
    """
    if not _is_postgres(uri):
        return {"pool_pre_ping": True}

    connect_args: dict = {"connect_timeout": 10}
    if _uses_neon_pooler(raw_url or uri):
        connect_args["prepare_threshold"] = None

    return {
        # Replace connections Neon closed while idle instead of erroring out.
        "pool_pre_ping": True,
        # Recycle below Neon's ~5 minute idle disconnect.
        "pool_recycle": 280,
        "pool_size": 5,
        "max_overflow": 5,
        "pool_timeout": 30,
        "connect_args": connect_args,
    }


class Config:
    """Shared configuration for every environment."""

    APP_NAME = "Linkora"

    # --- Core ---
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-insecure-secret-key"
    DEBUG = False
    TESTING = False
    PREFERRED_URL_SCHEME = "https"

    # --- Database ---
    RAW_DATABASE_URL = os.environ.get("DATABASE_URL")
    SQLALCHEMY_DATABASE_URI = normalize_database_url(RAW_DATABASE_URL)
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = _build_engine_options(
        SQLALCHEMY_DATABASE_URI, RAW_DATABASE_URL
    )
    #: Set by the serverless entry point to relocate the SQLite fallback.
    SQLITE_PATH = os.environ.get("SQLITE_PATH")

    # --- Sessions / cookies ---
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False  # overridden in ProductionConfig
    SESSION_COOKIE_NAME = "linkora_session"
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # --- CSRF ---
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = None  # token lives as long as the session

    # --- Rate limiting ---
    RATELIMIT_ENABLED = True
    #: Redis-compatible URI for shared counters across instances (Upstash,
    #: ElastiCache, local Redis, ...). Empty/unset = per-process memory storage,
    #: which on serverless is only a soft deterrent. Re-read at runtime by
    #: ``app.create_app`` so a deploy can change it without a code edit.
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "").strip() or "memory://"
    RATELIMIT_STRATEGY = "fixed-window"
    RATELIMIT_HEADERS_ENABLED = True
    RATELIMIT_DEFAULT = "600 per hour"

    # --- Application behaviour ---
    BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")
    TZ = os.environ.get("TZ", "Asia/Jakarta")

    ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH", "")

    # Alias rules (custom aliases only - Linkora never auto-generates one)
    ALIAS_MIN_LENGTH = 3
    ALIAS_MAX_LENGTH = 32
    RESERVED_ALIASES = frozenset(
        {
            "admin", "api", "auth", "login", "logout", "static", "healthz",
            "health", "qr", "about", "terms", "privacy", "dashboard", "links",
            "settings", "analytics", "favicon.ico", "robots.txt", "sitemap.xml",
            "error", "errors", "expired", "not-found", "assets", "vendor",
        }
    )

    MAX_URL_LENGTH = 2048
    MAX_EXPIRY_DAYS = 3650

    #: Number of trusted reverse proxies in front of the app. Both Vercel and
    #: Render terminate TLS at their edge and forward exactly one hop, so a
    #: single hop is honoured for scheme/host/IP. Set to 0 when running
    #: gunicorn directly against the internet.
    TRUSTED_PROXY_COUNT = 1

    #: Blueprint ENABLE_HEALTHCHECK_* default behaviour
    HEALTHCHECK_VERBOSE = True


class DevelopmentConfig(Config):
    DEBUG = True


class TestingConfig(Config):
    TESTING = True
    DEBUG = False
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    SESSION_COOKIE_SECURE = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    PREFERRED_URL_SCHEME = "https"
    #: Inherited from ``Config`` (env-driven). Deliberately not hard-coded here:
    #: a production deploy is exactly where a shared Redis storage matters.
    RATELIMIT_DEFAULT = "300 per hour"


_CONFIG_BY_NAME = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def _default_env_name() -> str:
    explicit = os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV")
    if explicit:
        return explicit
    # Platform-managed runtimes always mean production: Vercel sets VERCEL=1,
    # Render sets RENDER=true. Their absence implies a developer machine.
    if _bool_env("VERCEL") or _bool_env("RENDER"):
        return "production"
    return "development"


def get_config(name: str | None = None) -> type[Config]:
    """Resolve a configuration class from a name or the environment."""
    if name is None:
        name = _default_env_name()
    return _CONFIG_BY_NAME.get(name.lower().strip(), ProductionConfig)
