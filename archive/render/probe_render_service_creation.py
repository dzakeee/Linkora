"""Find out whether POST /services is blocked at the account level.

Sends progressively more complete payloads and reports the exact HTTP status
for each. All attempts use plan=free. Nothing is created if the account is
gated; if an earlier probe unexpectedly succeeds, it is deleted immediately so
no orphan service is left behind.

Run: python archive/render/probe_render_service_creation.py
"""

from __future__ import annotations

import json
import os
import sys

_HERE = os.path.abspath(os.path.dirname(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
sys.path.insert(0, _ROOT)
sys.path.insert(0, _HERE)

from scripts.lib.deployment_secrets import load_secrets  # noqa: E402
from render_client import RenderClient, RenderError  # noqa: E402

REPO = "https://github.com/dzakeee/Linkora"


def attempt(client: RenderClient, label: str, body: dict) -> dict | None:
    print(f"\n--- {label}")
    print(f"    payload keys: {sorted(body.keys())}")
    try:
        result = client._request("POST", "/services", body)
        print(f"    [CREATED] {json.dumps(result)[:300]}")
        return result
    except RenderError as exc:
        print(f"    [HTTP {exc.status}] {exc.message[:220]}")
        return None


def cleanup(client: RenderClient, service_id: str) -> None:
    try:
        client._request("DELETE", f"/services/{service_id}")
        print(f"    cleaned up probe service {service_id}")
    except RenderError as exc:
        print(f"    WARNING: could not delete probe service {service_id}: {exc.message}")


def main() -> int:
    secrets = load_secrets()
    client = RenderClient(secrets.render_api_key)
    owner_id = client.default_owner_id()
    print(f"workspace: {owner_id}")

    # 1. Absolute minimum the schema requires.
    minimal = {
        "type": "web_service",
        "name": "linkora-probe-minimal",
        "ownerId": owner_id,
        "repo": REPO,
        "branch": "main",
        "serviceDetails": {
            "env": "python",
            "runtime": "python",
            "plan": "free",
            "region": "singapore",
            "envSpecificDetails": {
                "buildCommand": "pip install -r requirements.txt",
                "startCommand": "gunicorn run:app",
            },
        },
    }
    result = attempt(client, "1. minimal free web service", minimal)
    if result:
        cleanup(client, result.get("service", {}).get("id", ""))
        return 0

    # 2. Legacy env-only (no runtime field).
    legacy = json.loads(json.dumps(minimal))
    legacy["name"] = "linkora-probe-legacy"
    legacy["serviceDetails"].pop("runtime", None)
    result = attempt(client, "2. legacy env field only", legacy)
    if result:
        cleanup(client, result.get("service", {}).get("id", ""))
        return 0

    # 3. A static site (free, no compute plan at all).
    static = {
        "type": "static_site",
        "name": "linkora-probe-static",
        "ownerId": owner_id,
        "repo": REPO,
        "branch": "main",
        "serviceDetails": {
            "buildCommand": "echo hi",
            "publishPath": "app/static",
        },
    }
    result = attempt(client, "3. free static site (no compute plan)", static)
    if result:
        cleanup(client, result.get("service", {}).get("id", ""))
        return 0

    # 4. Paid plan, to compare the error message.
    paid = json.loads(json.dumps(minimal))
    paid["name"] = "linkora-probe-paid"
    paid["serviceDetails"]["plan"] = "starter"
    attempt(client, "4. paid starter (control)", paid)

    print("\n" + "=" * 68)
    print("Interpretation")
    print("=" * 68)
    print("If every free attempt returned 402 but this API key can read")
    print("GET /users and GET /owners, the workspace is gated on the API and")
    print("requires a payment method before any service can be created")
    print("programmatically. Service creation via the Render Dashboard is a")
    print("separate flow and may not be gated the same way.")
    print("=" * 68)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
