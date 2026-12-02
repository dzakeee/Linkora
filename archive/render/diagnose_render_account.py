"""Inspect the Render account: workspaces, billing gate, existing services.

Does not create anything. Used to diagnose an HTTP 402 from POST /services.

Run: python archive/render/diagnose_render_account.py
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


def probe(client: RenderClient, method: str, path: str, label: str) -> None:
    try:
        result = client._request(method, path)
        preview = json.dumps(result)[:400] if not isinstance(result, str) else result[:400]
        print(f"  [ok]   {label}")
        print(f"         {preview}")
    except RenderError as exc:
        print(f"  [{exc.status}] {label}: {exc.message[:200]}")


def main() -> int:
    secrets = load_secrets()
    client = RenderClient(secrets.render_api_key)

    print("=" * 70)
    print("Render account diagnosis")
    print("=" * 70)

    print("\n[1] Workspaces this API key can access")
    try:
        owners = client.list_owners()
        for owner in owners:
            print(
                f"  id={owner.get('id')}\n"
                f"    name={owner.get('name')}\n"
                f"    type={owner.get('type')}\n"
                f"    email={owner.get('email', '-')}"
            )
    except RenderError as exc:
        print(f"  [{exc.status}] {exc.message}")
        owners = []

    print("\n[2] Existing services")
    try:
        services = client.list_services()
        if services:
            for service in services:
                print(f"  {service.name:<24} {service.type:<14} plan={service.plan} {service.url or ''}")
        else:
            print("  (none)")
    except RenderError as exc:
        print(f"  [{exc.status}] {exc.message}")

    print("\n[3] Billing-related endpoints")
    probe(client, "GET", "/billing", "GET /billing")
    probe(client, "GET", "/users", "GET /users")
    for owner in owners:
        probe(
            client,
            "GET",
            f"/owners/{owner.get('id')}",
            f"GET /owners/{owner.get('id')}",
        )

    print("\n[4] Interpretation")
    print("  HTTP 402 on POST /services means Render requires payment")
    print("  information on this account before any service can be created,")
    print("  including Free-plan services.")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
