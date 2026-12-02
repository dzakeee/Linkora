"""Minimal Render REST API client.

Implements only the endpoints Linkora needs. The API key is held in memory and
never written to disk or logged.

Reference: https://api-docs.render.com
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

API_BASE = "https://api.render.com/v1"


class RenderError(RuntimeError):
    """Raised for any non-2xx Render API response."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"Render API {status}: {message}")
        self.status = status
        self.message = message


@dataclass
class Service:
    """A Render service (only the fields Linkora uses)."""

    id: str
    name: str
    type: str
    url: str | None
    plan: str | None
    region: str | None
    branch: str | None
    repo: str | None
    suspended: str | None = None
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_api(cls, payload: dict) -> "Service":
        # Render returns either the object directly or wrapped in {"service": ...}.
        service = payload.get("service", payload)
        details = service.get("serviceDetails") or {}
        repo = (service.get("repo") or "").strip() or None
        return cls(
            id=service.get("id", ""),
            name=service.get("name", ""),
            type=service.get("type", ""),
            url=details.get("url") or service.get("url"),
            plan=details.get("plan") or service.get("plan"),
            region=details.get("region") or service.get("region"),
            branch=service.get("branch"),
            repo=repo,
            suspended=service.get("suspended"),
            raw=service,
        )

    @property
    def dashboard_url(self) -> str:
        return self.raw.get("dashboardUrl") or "https://dashboard.render.com"


@dataclass
class CreatedService:
    """Result of ``POST /services``: the service plus its first deploy id."""

    service: Service
    deploy_id: str | None

    @classmethod
    def from_api(cls, payload: dict) -> "CreatedService":
        return cls(
            service=Service.from_api(payload),
            deploy_id=payload.get("deployId"),
        )


@dataclass
class Deploy:
    """A Render deploy."""

    id: str
    status: str
    commit: str | None = None
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_api(cls, payload: dict) -> "Deploy":
        deploy = payload.get("deploy", payload)
        commit = deploy.get("commit") or {}
        return cls(
            id=deploy.get("id", ""),
            status=deploy.get("status", "unknown"),
            commit=commit.get("id") if isinstance(commit, dict) else None,
            raw=deploy,
        )

    @property
    def is_terminal(self) -> bool:
        return self.status in {
            "live",
            "build_failed",
            "update_failed",
            "canceled",
            "pre_deploy_failed",
        }

    @property
    def succeeded(self) -> bool:
        return self.status == "live"


class RenderClient:
    """Thin wrapper over the Render REST API."""

    def __init__(self, api_key: str, *, timeout: int = 30) -> None:
        self._api_key = api_key
        self._timeout = timeout

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------
    def _request(self, method: str, path: str, body: dict | None = None) -> dict | list:
        url = f"{API_BASE}{path}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self._api_key}")
        request.add_header("Accept", "application/json")
        if data:
            request.add_header("Content-Type", "application/json")

        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw = response.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")
            try:
                parsed = json.loads(detail)
                detail = parsed.get("message") or detail
            except (ValueError, AttributeError):
                pass
            raise RenderError(err.code, detail) from err
        except urllib.error.URLError as err:
            raise RenderError(0, f"network error: {err.reason}") from err

    # ------------------------------------------------------------------
    # Owners / services
    # ------------------------------------------------------------------
    def list_owners(self) -> list[dict]:
        """Return the workspaces (owners) this API key can create services in."""
        payload = self._request("GET", "/owners?limit=20")
        if isinstance(payload, dict):
            payload = payload.get("items", [])
        return [item.get("owner", item) for item in payload]

    def default_owner_id(self) -> str:
        owners = self.list_owners()
        if not owners:
            raise RenderError(404, "no workspace found for this API key")
        # Prefer the personal workspace when several exist.
        for owner in owners:
            if owner.get("type") in {"user", "personal"}:
                return owner["id"]
        return owners[0]["id"]

    def list_services(self, *, name: str | None = None, limit: int = 100) -> list[Service]:
        payload = self._request("GET", f"/services?limit={limit}")
        if isinstance(payload, dict):
            payload = payload.get("items", [])
        services = [Service.from_api(item) for item in payload]
        if name:
            services = [s for s in services if s.name == name]
        return services

    def find_service(self, name: str) -> Service | None:
        matches = self.list_services(name=name)
        return matches[0] if matches else None

    def get_service(self, service_id: str) -> Service:
        return Service.from_api(self._request("GET", f"/services/{service_id}"))

    def create_web_service(
        self,
        *,
        owner_id: str,
        name: str,
        repo: str,
        branch: str = "main",
        region: str = "singapore",
        plan: str = "free",
        build_command: str = "pip install --upgrade pip && pip install -r requirements.txt",
        start_command: str = "gunicorn run:app --workers 1 --threads 4 --timeout 60",
        health_check_path: str = "/healthz",
        auto_deploy: bool = True,
        env_vars: list[dict] | None = None,
    ) -> CreatedService:
        """Create a Free-plan Python web service.

        ``plan`` is validated here so a paid tier can never be created by
        accident: Render's default for a new service is a paid plan, so this is
        a deliberate safety check, not a formality.

        ``runtime`` is sent in addition to the deprecated ``env`` field because
        the API accepts both and older/newer responses differ.
        """
        if plan != "free":
            raise RenderError(400, "Linkora only deploys on the free plan")

        body = {
            "type": "web_service",
            "name": name,
            "ownerId": owner_id,
            "repo": repo,
            "branch": branch,
            "autoDeployTrigger": "commit" if auto_deploy else "off",
            "serviceDetails": {
                "env": "python",
                "runtime": "python",
                "plan": plan,
                "region": region,
                "healthCheckPath": health_check_path,
                "envSpecificDetails": {
                    "buildCommand": build_command,
                    "startCommand": start_command,
                },
            },
        }
        if env_vars:
            body["envVars"] = env_vars

        return CreatedService.from_api(self._request("POST", "/services", body))

    def set_env_vars(self, service_id: str, env_vars: list[dict]) -> None:
        """Replace all environment variables for a service."""
        self._request("PUT", f"/services/{service_id}/env-vars", env_vars)

    def get_env_vars(self, service_id: str) -> list[dict]:
        payload = self._request("GET", f"/services/{service_id}/env-vars?limit=100")
        if isinstance(payload, dict):
            payload = payload.get("items", [])
        return [
            item.get("envVar", item) for item in payload
        ]

    # ------------------------------------------------------------------
    # Deploys
    # ------------------------------------------------------------------
    def trigger_deploy(self, service_id: str, *, clear_cache: bool = False) -> Deploy:
        body = {"clearCache": "clear" if clear_cache else "do_not_clear"}
        return Deploy.from_api(self._request("POST", f"/services/{service_id}/deploys", body))

    def latest_deploy(self, service_id: str) -> Deploy | None:
        payload = self._request("GET", f"/services/{service_id}/deploys?limit=1")
        if isinstance(payload, dict):
            payload = payload.get("items", [])
        if not payload:
            return None
        return Deploy.from_api(payload[0])

    def list_deploys(self, service_id: str, limit: int = 5) -> list[Deploy]:
        payload = self._request("GET", f"/services/{service_id}/deploys?limit={limit}")
        if isinstance(payload, dict):
            payload = payload.get("items", [])
        return [Deploy.from_api(item) for item in payload]

    def wait_for_deploy(
        self,
        service_id: str,
        deploy_id: str,
        *,
        timeout: int = 900,
        poll_interval: int = 10,
        on_poll=None,
    ) -> Deploy:
        """Poll a deploy until it reaches a terminal status or times out."""
        deadline = time.monotonic() + timeout
        last_status = None

        while time.monotonic() < deadline:
            deploy = self.get_deploy(service_id, deploy_id)
            if deploy.status != last_status:
                if on_poll:
                    on_poll(deploy)
                last_status = deploy.status

            if deploy.is_terminal:
                return deploy

            time.sleep(poll_interval)

        raise RenderError(0, f"deploy {deploy_id} timed out after {timeout}s")

    def get_deploy(self, service_id: str, deploy_id: str) -> Deploy:
        return Deploy.from_api(
            self._request("GET", f"/services/{service_id}/deploys/{deploy_id}")
        )

    def deploy_logs(self, service_id: str, deploy_id: str) -> list[dict]:
        """Return log events for a deploy (used to diagnose build failures)."""
        try:
            payload = self._request(
                "GET",
                f"/services/{service_id}/deploys/{deploy_id}/events?limit=200",
            )
        except RenderError:
            return []
        if isinstance(payload, dict):
            payload = payload.get("events", payload.get("items", []))
        return payload if isinstance(payload, list) else []
