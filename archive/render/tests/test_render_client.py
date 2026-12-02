"""Archived tests for the Render API client payload shape.

Not part of the active suite (see ``pytest.ini``). The Render request payload
encoded the zero-cost guarantee (``plan: "free"``), which is why these tests
were written; they are preserved here so the historical reasoning survives.
"""

from __future__ import annotations

import pytest

from render_client import CreatedService, RenderClient, RenderError  # noqa: F401


class ProbeClient(RenderClient):
    """Render client that records requests instead of performing them."""

    def __init__(self, response=None, api_key="test-key"):
        super().__init__(api_key)
        self.calls: list[tuple[str, str, dict | None]] = []
        self._response = response or {}

    def _request(self, method: str, path: str, body: dict | None = None):
        self.calls.append((method, path, body))
        return self._response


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


# ----------------------------------------------------------------------
# Render request shape
# ----------------------------------------------------------------------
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
    from render_client import Deploy

    deploy = Deploy.from_api({"deploy": {"id": "d1", "status": status}})
    assert deploy.is_terminal is terminal
    assert deploy.succeeded is succeeded
