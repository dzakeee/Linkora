"""Provider-agnostic deployment payload builders.

These helpers used to live inside the Render deployment script, but the Vercel
path needs exactly the same values, so they now live in their own module with no
provider-specific imports.

Nothing here prints a secret: ``build_env_vars`` returns values in memory for the
caller to push through the provider's own CLI/API.
"""

from __future__ import annotations

import secrets as pysecrets
from urllib.parse import unquote, urlsplit

from scripts.lib.deployment_secrets import Secrets

#: Runtime variables that are identical on every platform.
BASE_ENV_VARS: tuple[tuple[str, str], ...] = (
    ("APP_ENV", "production"),
    ("FLASK_ENV", "production"),
    ("TZ", "Asia/Jakarta"),
    ("PYTHONUNBUFFERED", "1"),
)


def parse_database_url(url: str) -> dict:
    """Split a Postgres/Neon connection string into its parts.

    Handles the legacy ``postgres://`` scheme Neon used to hand out. The
    password is returned decoded but is never printed by callers.
    """
    normalized = url.replace("postgres://", "postgresql://", 1)
    parts = urlsplit(normalized)
    return {
        "host": parts.hostname or "",
        "port": parts.port or 5432,
        "user": unquote(parts.username or ""),
        "password": unquote(parts.password or ""),
        "database": (parts.path or "/neondb").lstrip("/") or "neondb",
    }


def build_env_vars(
    secret_values: Secrets,
    base_url: str | None,
    *,
    extra: dict[str, str] | None = None,
) -> list[dict]:
    """Produce the full production environment variable list.

    ``SECRET_KEY`` and ``ADMIN_PASSWORD_HASH`` are generated on the operator's
    machine, so the plaintext admin password never leaves ``.linkora-secrets``.

    :param extra: additional variables (for example a Redis-backed rate-limit
        storage URI) pushed verbatim when present and non-empty.
    """
    from werkzeug.security import generate_password_hash

    variables: list[dict] = [{"key": key, "value": value} for key, value in BASE_ENV_VARS]
    variables += [
        {"key": "SECRET_KEY", "value": pysecrets.token_urlsafe(64)},
        {"key": "DATABASE_URL", "value": secret_values.database_url},
        {"key": "ADMIN_USERNAME", "value": secret_values.admin_username},
        {
            "key": "ADMIN_PASSWORD_HASH",
            "value": generate_password_hash(
                secret_values.admin_password, method="pbkdf2:sha256"
            ),
        },
    ]
    if base_url:
        variables.append({"key": "BASE_URL", "value": base_url})
    for key, value in (extra or {}).items():
        if value:
            variables.append({"key": key, "value": value})
    return variables


def env_var_names(variables: list[dict]) -> list[str]:
    """Names only, for logging - never values."""
    return sorted(item["key"] for item in variables)
