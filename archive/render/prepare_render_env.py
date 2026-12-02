"""Generate the Render environment variables for manual dashboard entry.

Used when the Render API is unavailable (for example when the workspace
requires a payment method for API-driven service creation, while the Dashboard
creation flow does not).

Writes ``render-env-for-dashboard.env`` next to this project. That file is
gitignored. Its contents are designed to be pasted into Render's
"Environment -> Add from .env" box, so nothing has to be typed by hand.

Run:
    python archive/render/prepare_render_env.py --base-url https://linkora.onrender.com
"""

from __future__ import annotations

import argparse
import os
import sys

_HERE = os.path.abspath(os.path.dirname(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
sys.path.insert(0, _ROOT)
sys.path.insert(0, _HERE)

from scripts.lib.env_builder import build_env_vars  # noqa: E402
from scripts.lib.deployment_secrets import (  # noqa: E402
    is_git_ignored,
    load_secrets,
)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUTPUT_PATH = os.path.join(PROJECT_ROOT, "render-env-for-dashboard.env")

#: Keys whose values are secret. They are written to the file but masked in the
#: console summary so a screenshot or scrollback cannot leak them.
SENSITIVE_KEYS = {"SECRET_KEY", "DATABASE_URL", "ADMIN_PASSWORD_HASH"}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default="",
        help="Public Render URL, e.g. https://linkora.onrender.com",
    )
    parser.add_argument(
        "--service-name",
        default="",
        help="Render service name; used to derive BASE_URL when --base-url is omitted",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Also print the file contents (only use on a private machine)",
    )
    args = parser.parse_args(argv[1:])

    print("=" * 68)
    print("Preparing Render environment variables")
    print("=" * 68)

    secrets = load_secrets()

    base_url = args.base_url.strip().rstrip("/")
    if not base_url:
        name = args.service_name or secrets.render_service_name
        base_url = f"https://{name}.onrender.com"
        print(f"  BASE_URL derived from the service name: {base_url}")

    variables = build_env_vars(secrets, base_url)

    lines = [
        "# Linkora - Render environment variables",
        f"# Paste into: Render Dashboard -> your service -> Environment -> Add from .env",
        f"# BASE_URL is set to {base_url}",
        "# Generated locally. Contains secrets - do not commit or share.",
        "",
    ]
    for item in variables:
        lines.append(f"{item['key']}={item['value']}")
    content = "\n".join(lines) + "\n"

    with open(OUTPUT_PATH, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)

    if os.environ.get("SKIP_DB_BOOTSTRAP"):
        del os.environ["SKIP_DB_BOOTSTRAP"]

    print(f"\n  Written: {OUTPUT_PATH}")
    print(f"  Gitignored: {'yes' if is_git_ignored() else 'NO - check .gitignore'}")
    print(f"  Variables: {len(variables)}")

    print("\n  Contents (secrets masked):")
    for item in variables:
        key = item["key"]
        if key in SENSITIVE_KEYS:
            print(f"    {key:<22} = <{len(item['value'])} characters, masked>")
        else:
            print(f"    {key:<22} = {item['value']}")

    print(
        "\n  Confirm untracked by Git:\n"
        "    git status --porcelain --untracked-files=all | Select-String dashboard\n"
        "    (no output means it is safely ignored)"
    )

    if args.stdout:
        print("\n--- file contents ---")
        print(content)
        print("--- end ---")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
