"""Read deployment secrets from the gitignored ``.linkora-secrets`` file.

Centralises parsing so no script ever needs to print or log a credential.
Values are returned to callers in memory only.

Usage:
    from scripts.lib.deployment_secrets import load_secrets
    secrets = load_secrets()          # raises SecretsMissingError if incomplete
"""

from __future__ import annotations

import os
from dataclasses import dataclass

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SECRETS_PATH = os.path.join(PROJECT_ROOT, ".linkora-secrets")

#: Keys that must be present and non-empty for a deployment to proceed.
#: ``RENDER_API_KEY`` is no longer required: the live deployment path is Vercel
#: (see ``scripts/deploy/deploy_vercel.py``), and the Render tooling is archived.
REQUIRED = ("DATABASE_URL", "ADMIN_USERNAME", "ADMIN_PASSWORD")

#: Keys that are read when present but never block a deployment.
OPTIONAL = ("RENDER_API_KEY", "VERCEL_TOKEN", "RATELIMIT_STORAGE_URI")


class SecretsMissingError(RuntimeError):
    """Raised when the secrets file is absent or incomplete."""


@dataclass
class Secrets:
    """Deployment credentials, held in memory only."""

    database_url: str
    admin_username: str
    admin_password: str
    #: Optional now that Render is archived; kept so the archived tooling runs.
    render_api_key: str = ""
    #: Optional Redis-compatible storage for Flask-Limiter. Empty means the app
    #: falls back to in-process memory storage (per-instance on serverless).
    ratelimit_storage_uri: str = ""
    vercel_token: str = ""
    render_region: str = "singapore"
    render_service_name: str = "linkora"
    neon_project_name: str = "linkora"

    # --- Redaction helpers used when printing status -------------------
    @property
    def database_host(self) -> str:
        """Hostname only - safe to display, never the password."""
        from urllib.parse import urlsplit

        from app.config import normalize_database_url

        try:
            return urlsplit(normalize_database_url(self.database_url)).hostname or "?"
        except Exception:
            return "?"

    @property
    def database_is_pooled(self) -> bool:
        return "-pooler" in self.database_host

    @property
    def render_key_prefix(self) -> str:
        """First 8 characters of the API key, enough to confirm which key is used."""
        key = self.render_api_key
        if not key:
            return "(not set)"
        return key[:8] + "..." if len(key) > 8 else "(too short)"

    @property
    def ratelimit_storage_host(self) -> str:
        """Host of the rate-limit storage URI - safe to display."""
        if not self.ratelimit_storage_uri:
            return "(memory)"
        try:
            from urllib.parse import urlsplit

            return urlsplit(self.ratelimit_storage_uri).hostname or "?"
        except Exception:
            return "?"


def load_secrets(path: str = SECRETS_PATH, *, require_all: bool = True) -> Secrets:
    """Parse the secrets file.

    Raises :class:`SecretsMissingError` with an actionable message when a
    required value is absent. Never echoes credential values.
    """
    if not os.path.exists(path):
        raise SecretsMissingError(
            f"Secrets file not found: {path}\n"
            "Create it with:\n"
            "    Copy-Item .linkora-secrets.example .linkora-secrets\n"
            "then fill in the values."
        )

    values: dict[str, str] = {}
    with open(path, encoding="utf-8-sig") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()

    if require_all:
        missing = [key for key in REQUIRED if not values.get(key)]
        if missing:
            raise SecretsMissingError(
                "These keys are empty in .linkora-secrets: " + ", ".join(missing)
            )

    return Secrets(
        database_url=values.get("DATABASE_URL", ""),
        admin_username=values.get("ADMIN_USERNAME", ""),
        admin_password=values.get("ADMIN_PASSWORD", ""),
        render_api_key=values.get("RENDER_API_KEY", ""),
        ratelimit_storage_uri=values.get("RATELIMIT_STORAGE_URI", ""),
        vercel_token=values.get("VERCEL_TOKEN", ""),
        render_region=values.get("RENDER_REGION", "singapore") or "singapore",
        render_service_name=values.get("RENDER_SERVICE_NAME", "linkora") or "linkora",
        neon_project_name=values.get("NEON_PROJECT_NAME", "linkora") or "linkora",
    )


def secrets_file_exists(path: str = SECRETS_PATH) -> bool:
    return os.path.exists(path)


def is_git_ignored(path: str = SECRETS_PATH) -> bool:
    """Confirm Git will not track the secrets file (defence in depth)."""
    import subprocess

    try:
        result = subprocess.run(
            ["git", "check-ignore", "-q", path],
            cwd=PROJECT_ROOT,
            capture_output=True,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
