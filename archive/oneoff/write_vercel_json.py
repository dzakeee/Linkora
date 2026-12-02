"""Write vercel.json in the modern `services` shape (BOM-free).

Vercel 68 rejects top-level ``buildCommand``/``functions`` when the project is
auto-detected as a service ("the owning service is ambiguous"). Configuration
for the Python app therefore lives inside the ``services`` entry.

Flask serves ``/static/*`` itself from ``app/static``, which ships with the
function, so no separate asset layer is needed.

Run: python archive/oneoff/write_vercel_json.py
"""

from __future__ import annotations

import json
import os

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TARGET = os.path.join(PROJECT_ROOT, "vercel.json")

CONFIG = {
    "$schema": "https://openapi.vercel.sh/vercel.json",
    # Singapore keeps compute close to the Neon database in ap-southeast-1.
    "regions": ["sin1"],
    "services": {
        "linkora": {
            "root": ".",
            # Vercel loads the WSGI callable named `app` from wsgi.py.
            "entrypoint": "wsgi:app",
        }
    },
    # Expose the service publicly. Everything, including /static/*, is handled
    # by Flask so behaviour matches the gunicorn deployment exactly.
    "rewrites": [
        {"source": "/(.*)", "destination": {"service": "linkora"}}
    ],
}


def main() -> int:
    with open(TARGET, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(CONFIG, handle, indent=2)
        handle.write("\n")

    with open(TARGET, "rb") as handle:
        head = handle.read(3)

    print(f"wrote {TARGET}")
    print(f"first bytes: {' '.join(f'0x{b:02X}' for b in head)}")
    print("BOM present:", head == b"\xef\xbb\xbf")

    with open(TARGET, encoding="utf-8") as handle:
        parsed = json.load(handle)
    print("valid JSON: True")
    print("services:", list(parsed["services"].keys()))
    print("regions:", parsed["regions"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
