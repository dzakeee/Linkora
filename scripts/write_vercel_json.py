"""Write vercel.json without a BOM (some editors/PowerShell add one).

Run: python scripts/write_vercel_json.py
"""

from __future__ import annotations

import json
import os

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TARGET = os.path.join(PROJECT_ROOT, "vercel.json")

CONFIG = {
    "$schema": "https://openapi.vercel.sh/vercel.json",
    "buildCommand": "python build_vercel.py",
    "regions": ["sin1"],
    "functions": {
        "wsgi.py": {
            "maxDuration": 60,
            "memory": 1024,
        }
    },
    "routes": [
        {"src": "/static/(.*)", "dest": "/public/static/$1"},
        {"handle": "filesystem"},
        {"src": "/(.*)", "dest": "/wsgi.py"},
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
