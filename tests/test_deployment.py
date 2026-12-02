"""Tests for the live deployment tooling (Vercel + Neon).

These cover the pieces the active deployment path depends on:

* ``scripts.lib.deployment_secrets`` - parsing the gitignored credentials file and,
  crucially, never exposing a secret through its redaction helpers.
* ``scripts.lib.env_builder`` - building the production environment variable list
  (SECRET_KEY and ADMIN_PASSWORD_HASH generated locally, plaintext password
  never uploaded).

The Render-specific payload tests live in ``archive/render/tests/`` and are not
collected by the default suite.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from scripts.lib.deployment_secrets import (
    Secrets,
    SecretsMissingError,
    is_git_ignored,
    load_secrets,
)
from scripts.lib.env_builder import build_env_vars, env_var_names, parse_database_url


# ----------------------------------------------------------------------
# Secrets handling
# ----------------------------------------------------------------------
def _write_secrets(content: str) -> str:
    handle, path = tempfile.mkstemp(suffix=".linkora-secrets")
    with os.fdopen(handle, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


def test_load_secrets_reads_all_values():
    path = _write_secrets(
        "RENDER_API_KEY=rnd_abc123\n"
        "DATABASE_URL=postgresql://u:***@ep-x-pooler.neon.tech/linkora\n"
        "ADMIN_USERNAME=admin\n"
        "ADMIN_PASSWORD=a-strong-password\n"
    )
    try:
        secrets = load_secrets(path)
        assert secrets.render_api_key == "rnd_abc123"
        assert secrets.admin_username == "admin"
        assert secrets.admin_password == "a-strong-password"
    finally:
        os.remove(path)


def test_render_api_key_is_no_longer_required():
    """The Vercel path needs no Render key, so its absence must not block."""
    path = _write_secrets(
        "DATABASE_URL=postgresql://u:***@ep-x-pooler.neon.tech/linkora\n"
        "ADMIN_USERNAME=admin\n"
        "ADMIN_PASSWORD=a-strong-password\n"
    )
    try:
        secrets = load_secrets(path)
        assert secrets.render_api_key == ""
        assert secrets.render_key_prefix == "(not set)"
    finally:
        os.remove(path)


def test_load_secrets_reads_optional_ratelimit_storage():
    path = _write_secrets(
        "DATABASE_URL=postgresql://u:***@h/d\n"
        "ADMIN_USERNAME=admin\n"
        "ADMIN_PASSWORD=pw\n"
        "RATELIMIT_STORAGE_URI=rediss://default:tok@eu1.redis.upstash.io:6379\n"
    )
    try:
        secrets = load_secrets(path)
        assert secrets.ratelimit_storage_uri.startswith("rediss://")
        # The redaction helper exposes the host only, never the token.
        assert secrets.ratelimit_storage_host == "eu1.redis.upstash.io"
        assert "tok" not in secrets.ratelimit_storage_host
    finally:
        os.remove(path)


def test_ratelimit_storage_defaults_to_memory():
    secrets = Secrets(
        database_url="postgresql://u:***@h/d",
        admin_username="a",
        admin_password="b",
    )
    assert secrets.ratelimit_storage_uri == ""
    assert secrets.ratelimit_storage_host == "(memory)"


def test_load_secrets_ignores_comments_and_blank_lines():
    path = _write_secrets(
        "# a comment\n"
        "\n"
        "DATABASE_URL=postgresql://u:***@h/d\n"
        "ADMIN_USERNAME=admin\n"
        "# ADMIN_PASSWORD is next\n"
        "ADMIN_PASSWORD=pw-with-equals=inside\n"
    )
    try:
        secrets = load_secrets(path)
        assert secrets.admin_password == "pw-with-equals=inside"
    finally:
        os.remove(path)


def test_load_secrets_strips_surrounding_whitespace():
    path = _write_secrets(
        "RENDER_API_KEY=keywithspaces\n"
        "DATABASE_URL=postgresql://u:***@h/d\n"
        "ADMIN_USERNAME= admin \n"
        "ADMIN_PASSWORD= pw \n"
    )
    try:
        secrets = load_secrets(path)
        assert secrets.render_api_key == "keywithspaces"
        assert secrets.admin_username == "admin"
        assert secrets.admin_password == "pw"
    finally:
        os.remove(path)


def test_load_secrets_rejects_incomplete_file():
    path = _write_secrets("RENDER_API_KEY=rnd_x\nADMIN_USERNAME=admin\n")
    try:
        with pytest.raises(SecretsMissingError) as exc:
            load_secrets(path)
        message = str(exc.value)
        assert "DATABASE_URL" in message
        assert "ADMIN_PASSWORD" in message
    finally:
        os.remove(path)


def test_load_secrets_missing_file_gives_actionable_error():
    with pytest.raises(SecretsMissingError) as exc:
        load_secrets("definitely-not-here.linkora-secrets")
    assert ".linkora-secrets" in str(exc.value)


def test_secrets_never_reveal_the_password_or_api_key():
    secrets = Secrets(
        database_url="postgresql://user:notasecretpw@ep-x-pooler.neon.tech/linkora",
        admin_username="admin",
        admin_password="AdminPassword123",
        render_api_key="keyvaluethatislong",
    )
    # The redaction helpers expose only non-sensitive fragments.
    assert secrets.render_key_prefix == "keyvalue..."
    assert secrets.database_host == "ep-x-pooler.neon.tech"
    assert "notasecretpw" not in secrets.database_host
    assert secrets.database_is_pooled is True

    shown = f"{secrets.render_key_prefix} {secrets.database_host}"
    assert "ethatislong" not in shown
    assert "notasecretpw" not in shown
    assert "AdminPassword123" not in shown


def test_database_is_pooled_false_for_direct_endpoint():
    secrets = Secrets(
        database_url="postgresql://u:***@ep-direct.neon.tech/linkora",
        admin_username="a",
        admin_password="b",
    )
    assert secrets.database_is_pooled is False


def test_secrets_file_is_gitignored():
    """The real secrets file must never be tracked by Git."""
    assert is_git_ignored() is True


# ----------------------------------------------------------------------
# Env var construction
# ----------------------------------------------------------------------
def _secrets(**overrides) -> Secrets:
    base = {
        "database_url": "postgresql://u:***@ep-x-pooler.neon.tech/linkora",
        "admin_username": "admin",
        "admin_password": "PlaintextPassword123",
    }
    base.update(overrides)
    return Secrets(**base)


def test_build_env_vars_contains_no_plaintext_password():
    variables = {v["key"]: v["value"] for v in build_env_vars(_secrets(), "https://x.example")}

    assert "PlaintextPassword123" not in str(variables)
    assert variables["ADMIN_PASSWORD_HASH"].startswith("pbkdf2:sha256")
    assert variables["ADMIN_USERNAME"] == "admin"
    assert variables["BASE_URL"] == "https://x.example"
    assert variables["APP_ENV"] == "production"
    assert variables["TZ"] == "Asia/Jakarta"
    assert variables["DATABASE_URL"] == "postgresql://u:***@ep-x-pooler.neon.tech/linkora"


def test_build_env_vars_generates_a_strong_secret_key():
    first = {v["key"]: v["value"] for v in build_env_vars(_secrets(), None)}
    second = {v["key"]: v["value"] for v in build_env_vars(_secrets(), None)}

    assert len(first["SECRET_KEY"]) >= 64
    assert first["SECRET_KEY"] != second["SECRET_KEY"], "SECRET_KEY must be random per run"
    assert "BASE_URL" not in first


def test_build_env_vars_pushes_extra_variables_when_present():
    """Rate-limit storage is optional: absent values must not be pushed."""
    variables = {
        v["key"]: v["value"]
        for v in build_env_vars(
            _secrets(),
            None,
            extra={"RATELIMIT_STORAGE_URI": "rediss://h:6379", "EMPTY": ""},
        )
    }
    assert variables["RATELIMIT_STORAGE_URI"] == "rediss://h:6379"
    assert "EMPTY" not in variables


def test_generated_hash_verifies_against_the_password():
    from werkzeug.security import check_password_hash

    variables = {v["key"]: v["value"] for v in build_env_vars(_secrets(), None)}
    assert check_password_hash(variables["ADMIN_PASSWORD_HASH"], "PlaintextPassword123")
    assert not check_password_hash(variables["ADMIN_PASSWORD_HASH"], "wrong-password")


def test_env_var_names_exposes_keys_only():
    names = env_var_names(build_env_vars(_secrets(), "https://x.example"))
    assert "SECRET_KEY" in names
    assert names == sorted(names)
    assert "PlaintextPassword123" not in " ".join(names)


# ----------------------------------------------------------------------
# Database URL parsing
# ----------------------------------------------------------------------
def test_parse_database_url_decodes_percent_encoded_credentials():
    info = parse_database_url(
        "postgresql://neondb_owner:p%40ss%3Aword@ep-x-pooler.ap-southeast-1.aws.neon.tech"
        "/linkora?sslmode=require"
    )
    assert info["password"] == "p@ss:word"
    assert info["user"] == "neondb_owner"
    assert info["database"] == "linkora"
    assert info["host"].endswith("-pooler.ap-southeast-1.aws.neon.tech")


def test_parse_database_url_handles_legacy_postgres_scheme():
    info = parse_database_url("postgres://u:***@host.example/dbname")
    assert info["host"] == "host.example"
    assert info["database"] == "dbname"


def test_parse_database_url_defaults_to_neondb_when_path_missing():
    info = parse_database_url("postgresql://u:***@host.example")
    assert info["database"] == "neondb"
