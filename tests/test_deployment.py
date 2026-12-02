"""Tests for the deployment tooling.

The Render request payload encodes the zero-cost guarantee (``plan: "free"``),
so it is worth locking down even though it is operator tooling rather than
application code.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from scripts.deployment_secrets import (
    Secrets,
    SecretsMissingError,
    is_git_ignored,
    load_secrets,
)
from scripts.render_client import CreatedService, RenderClient, RenderError


class ProbeClient(RenderClient):
    """Render client that records requests instead of performing them."""

    def __init__(self, response=None, api_key="test-key"):
        super().__init__(api_key)
        self.calls: list[tuple[str, str, dict | None]] = []
        self._response = response or {}

    def _request(self, method: str, path: str, body: dict | None = None):
        self.calls.append((method, path, body))
        return self._response


# ----------------------------------------------------------------------
# Render request shape
# ----------------------------------------------------------------------
def _service_response(plan="free"):
    return {
        "service": {
            "id": "srv-123",
            "name": "linkora",
            "type": "web_service",
            "branch": "main",
            "repo": "https://github.com/dzakeee/Linkora",
            "suspended": "not_suspended",
            "dashboardUrl": "https://dashboard.render.com/web/srv-123",
            "serviceDetails": {
                "plan": plan,
                "region": "singapore",
                "url": "https://linkora.onrender.com",
                "env": "python",
                "runtime": "python",
            },
        },
        "deployId": "dep-456",
    }


def test_create_web_service_targets_services_endpoint():
    client = ProbeClient(_service_response())
    client.create_web_service(owner_id="own-1", name="linkora", repo="https://github.com/a/b")

    method, path, body = client.calls[0]
    assert method == "POST"
    assert path == "/services"
    assert body["type"] == "web_service"
    assert body["ownerId"] == "own-1"


def test_create_web_service_forces_the_free_plan():
    client = ProbeClient(_service_response())
    client.create_web_service(owner_id="o", name="n", repo="r")

    details = client.calls[0][2]["serviceDetails"]
    assert details["plan"] == "free"


def test_create_web_service_rejects_paid_plans():
    client = ProbeClient(_service_response())
    for paid in ("starter", "standard", "pro", "0.5c-512mb"):
        with pytest.raises(RenderError) as exc:
            client.create_web_service(owner_id="o", name="n", repo="r", plan=paid)
        assert "free plan" in str(exc.value)
    # Nothing was sent to the API.
    assert client.calls == []


def test_create_web_service_sets_python_runtime_and_commands():
    client = ProbeClient(_service_response())
    client.create_web_service(owner_id="o", name="n", repo="r")

    details = client.calls[0][2]["serviceDetails"]
    assert details["runtime"] == "python"
    assert details["healthCheckPath"] == "/healthz"
    assert "requirements.txt" in details["envSpecificDetails"]["buildCommand"]
    assert details["envSpecificDetails"]["startCommand"].startswith("gunicorn run:app")


def test_create_web_service_uses_auto_deploy_trigger_not_deprecated_field():
    client = ProbeClient(_service_response())
    client.create_web_service(owner_id="o", name="n", repo="r", auto_deploy=True)

    body = client.calls[0][2]
    assert body["autoDeployTrigger"] == "commit"
    assert "autoDeploy" not in body


def test_create_web_service_can_disable_auto_deploy():
    client = ProbeClient(_service_response())
    client.create_web_service(owner_id="o", name="n", repo="r", auto_deploy=False)
    assert client.calls[0][2]["autoDeployTrigger"] == "off"


def test_create_web_service_returns_deploy_id_and_parsed_details():
    client = ProbeClient(_service_response())
    created = client.create_web_service(owner_id="o", name="n", repo="r")

    assert isinstance(created, CreatedService)
    assert created.deploy_id == "dep-456"
    assert created.service.id == "srv-123"
    assert created.service.plan == "free"
    assert created.service.region == "singapore"
    assert created.service.url == "https://linkora.onrender.com"
    assert created.service.dashboard_url.endswith("srv-123")


def test_create_web_service_passes_env_vars_when_given():
    client = ProbeClient(_service_response())
    variables = [{"key": "FOO", "value": "bar"}]
    client.create_web_service(owner_id="o", name="n", repo="r", env_vars=variables)
    assert client.calls[0][2]["envVars"] == variables


def test_create_web_service_omits_env_vars_when_empty():
    client = ProbeClient(_service_response())
    client.create_web_service(owner_id="o", name="n", repo="r")
    assert "envVars" not in client.calls[0][2]


def test_set_env_vars_replaces_the_full_list():
    client = ProbeClient([])
    variables = [{"key": "A", "value": "1"}, {"key": "B", "value": "2"}]
    client.set_env_vars("srv-123", variables)

    method, path, body = client.calls[0]
    assert method == "PUT"
    assert path == "/services/srv-123/env-vars"
    assert body == variables


def test_set_env_vars_sends_nothing_sensitive_in_the_path():
    client = ProbeClient([])
    client.set_env_vars("srv-123", [{"key": "SECRET_KEY", "value": "hunter2"}])
    assert "hunter2" not in client.calls[0][1]


# ----------------------------------------------------------------------
# Deploy status handling
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "status, terminal, succeeded",
    [
        ("created", False, False),
        ("build_in_progress", False, False),
        ("update_in_progress", False, False),
        ("live", True, True),
        ("build_failed", True, False),
        ("update_failed", True, False),
        ("canceled", True, False),
    ],
)
def test_deploy_status_classification(status, terminal, succeeded):
    from scripts.render_client import Deploy

    deploy = Deploy.from_api({"deploy": {"id": "d1", "status": status}})
    assert deploy.is_terminal is terminal
    assert deploy.succeeded is succeeded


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
        "DATABASE_URL=postgresql://u:p@ep-x-pooler.neon.tech/linkora\n"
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


def test_load_secrets_ignores_comments_and_blank_lines():
    path = _write_secrets(
        "# a comment\n"
        "\n"
        "RENDER_API_KEY=rnd_x\n"
        "DATABASE_URL=postgresql://u:p@h/d\n"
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
        "RENDER_API_KEY=   rnd_spaced   \n"
        "DATABASE_URL=postgresql://u:p@h/d\n"
        "ADMIN_USERNAME= admin \n"
        "ADMIN_PASSWORD= pw \n"
    )
    try:
        secrets = load_secrets(path)
        assert secrets.render_api_key == "rnd_spaced"
        assert secrets.admin_username == "admin"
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
        render_api_key="rnd_supersecretvalue",
        database_url="postgresql://user:dbpassword@ep-x-pooler.neon.tech/linkora",
        admin_username="admin",
        admin_password="AdminPassword123",
    )
    # The redaction helpers expose only non-sensitive fragments.
    assert secrets.render_key_prefix == "rnd_supe..."
    assert secrets.database_host == "ep-x-pooler.neon.tech"
    assert "dbpassword" not in secrets.database_host
    assert secrets.database_is_pooled is True

    shown = f"{secrets.render_key_prefix} {secrets.database_host}"
    assert "supersecretvalue" not in shown
    assert "dbpassword" not in shown
    assert "AdminPassword123" not in shown


def test_database_is_pooled_false_for_direct_endpoint():
    secrets = Secrets(
        render_api_key="k",
        database_url="postgresql://u:p@ep-direct.neon.tech/linkora",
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
def test_build_env_vars_contains_no_plaintext_password():
    from scripts.deploy_render import build_env_vars

    secrets = Secrets(
        render_api_key="k",
        database_url="postgresql://u:p@ep-x-pooler.neon.tech/linkora",
        admin_username="admin",
        admin_password="PlaintextPassword123",
    )
    variables = {v["key"]: v["value"] for v in build_env_vars(secrets, "https://x.onrender.com")}

    assert "PlaintextPassword123" not in str(variables)
    assert variables["ADMIN_PASSWORD_HASH"].startswith("pbkdf2:sha256")
    assert variables["ADMIN_USERNAME"] == "admin"
    assert variables["BASE_URL"] == "https://x.onrender.com"
    assert variables["APP_ENV"] == "production"
    assert variables["TZ"] == "Asia/Jakarta"
    assert variables["DATABASE_URL"] == secrets.database_url


def test_build_env_vars_generates_a_strong_secret_key():
    from scripts.deploy_render import build_env_vars

    secrets = Secrets(
        render_api_key="k",
        database_url="postgresql://u:p@h/d",
        admin_username="a",
        admin_password="b",
    )
    first = {v["key"]: v["value"] for v in build_env_vars(secrets, None)}
    second = {v["key"]: v["value"] for v in build_env_vars(secrets, None)}

    assert len(first["SECRET_KEY"]) >= 64
    assert first["SECRET_KEY"] != second["SECRET_KEY"], "SECRET_KEY must be random per run"
    assert "BASE_URL" not in first


def test_generated_hash_verifies_against_the_password():
    from werkzeug.security import check_password_hash

    from scripts.deploy_render import build_env_vars

    secrets = Secrets(
        render_api_key="k",
        database_url="postgresql://u:p@h/d",
        admin_username="admin",
        admin_password="PlaintextPassword123",
    )
    variables = {v["key"]: v["value"] for v in build_env_vars(secrets, None)}
    assert check_password_hash(variables["ADMIN_PASSWORD_HASH"], "PlaintextPassword123")
    assert not check_password_hash(variables["ADMIN_PASSWORD_HASH"], "wrong-password")


# ----------------------------------------------------------------------
# Database URL parsing
# ----------------------------------------------------------------------
def test_parse_database_url_decodes_percent_encoded_credentials():
    from scripts.deploy_render import parse_database_url

    info = parse_database_url(
        "postgresql://neondb_owner:p%40ss%3Aword@ep-x-pooler.ap-southeast-1.aws.neon.tech/linkora?sslmode=require"
    )
    assert info["password"] == "p@ss:word"
    assert info["user"] == "neondb_owner"
    assert info["database"] == "linkora"
    assert info["host"].endswith("-pooler.ap-southeast-1.aws.neon.tech")


def test_parse_database_url_handles_legacy_postgres_scheme():
    from scripts.deploy_render import parse_database_url

    info = parse_database_url("postgres://u:p@host.example/dbname")
    assert info["host"] == "host.example"
    assert info["database"] == "dbname"


def test_parse_database_url_defaults_to_neondb_when_path_missing():
    from scripts.deploy_render import parse_database_url

    info = parse_database_url("postgresql://u:p@host.example")
    assert info["database"] == "neondb"
