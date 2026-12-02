"""Show which files the Vercel CLI ignores and why.

Reads the dry-run output written by inspect_vercel_upload.py, or runs a fresh
dry run, and prints the ``ignored`` list plus the detected framework/output
directories. Useful when a source package silently disappears from a Vercel
build.

Run: python scripts/show_vercel_ignored.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from scripts.inspect_vercel_upload import extract_json, vercel_binary  # noqa: E402

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def main() -> int:
    result = subprocess.run(
        [vercel_binary(), "deploy", "--dry", "--json", "--yes"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    combined = (result.stdout or "") + "\n" + (result.stderr or "")

    try:
        payload = extract_json(combined)
    except ValueError as exc:
        print(f"parse failed: {exc}")
        print(combined[-2000:])
        return 1

    print("framework      :", payload.get("framework"))
    print("basePath       :", payload.get("basePath"))
    print("fileCount      :", payload.get("fileCount"))
    print("ignoredCount   :", payload.get("ignoredCount"))
    print("directories    :", json.dumps(payload.get("directories"))[:400])

    ignored = payload.get("ignored") or []
    print(f"\nignored entries ({len(ignored)}):")
    for entry in ignored[:80]:
        if isinstance(entry, dict):
            print("   ", entry.get("path") or entry.get("name"), "|", entry.get("reason", ""))
        else:
            print("   ", entry)

    files = payload.get("files") or []
    has_public = any(
        (item.get("path") if isinstance(item, dict) else str(item)) == "app/public/__init__.py"
        for item in files
    )
    print("\nUPLOAD includes app/public/__init__.py:", has_public)

    # Also report whether anything named 'public' is ignored at the root level.
    root_public = [
        item for item in ignored
        if isinstance(item, dict) and str(item.get("path", "")).strip("/") == "public"
    ]
    print("root 'public' ignored:", bool(root_public))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
