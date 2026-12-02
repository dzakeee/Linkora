"""Print the latest Vercel runtime log messages for the project.

Vercel's log stream returns one JSON object per line. This prints the message
field of each so a stack trace is readable without paging through raw JSON.

Run: python scripts/deploy/show_vercel_logs.py [domain]
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_DOMAIN = "https://linkora-ten-theta.vercel.app"


def vercel_binary() -> str:
    for name in ("vercel", "vercel.cmd", "vc"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("Vercel CLI not found")


def main(argv: list[str]) -> int:
    domain = argv[1] if len(argv) > 1 else DEFAULT_DOMAIN

    result = subprocess.run(
        [vercel_binary(), "logs", "--deployment", domain, "--json"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )

    lines = [
        line
        for line in ((result.stdout or "") + "\n" + (result.stderr or "")).splitlines()
        if line.strip().startswith("{")
    ]

    print(f"records: {len(lines)}\n")
    seen = set()
    for line in lines:
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if payload.get("type") != "log":
            continue
        data = payload.get("data", {})
        message = (data.get("message") or "").strip()
        if not message or message in seen:
            continue
        seen.add(message)
        print(f"--- {data.get('level', 'info')} {data.get('requestPath', '')} ---")
        print(message[:3000])
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
