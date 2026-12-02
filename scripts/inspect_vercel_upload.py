"""Inspect which files the Vercel CLI would upload.

Runs ``vercel deploy --dry --json`` and reports whether the ``app`` package
(in particular ``app/public``) is included in the upload manifest. This is the
quickest way to confirm a ``.gitignore`` pattern is silently excluding source
files from a Vercel build.

Run: python scripts/inspect_vercel_upload.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GENERATED = os.path.join(PROJECT_ROOT, "dryrun.json")


def vercel_binary() -> str:
    for name in ("vercel", "vercel.cmd", "vc"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("Vercel CLI not found")


def extract_json(text: str) -> dict:
    """Return the largest complete JSON object in ``text``."""
    text = text.lstrip("\ufeff")
    objects: list[str] = []
    depth = 0
    buffer = ""
    for char in text:
        buffer += char
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                objects.append(buffer)
                buffer = ""
    if not objects:
        raise ValueError("no JSON object found in CLI output")

    parsed = []
    for candidate in objects:
        try:
            parsed.append(json.loads(candidate))
        except ValueError:
            continue
    if not parsed:
        raise ValueError("no parseable JSON object found")

    return max(parsed, key=lambda item: len(json.dumps(item)))


def collect_paths(payload: dict) -> list[str]:
    """Pull file paths out of whichever shape the CLI used."""
    for key in ("files", "sourceFiles", "paths"):
        value = payload.get(key)
        if isinstance(value, list) and value:
            return [str(item.get("file") or item.get("name") or item) if isinstance(item, dict) else str(item) for item in value]

    deployment = payload.get("deployment")
    if isinstance(deployment, dict):
        for key in ("files", "sourceFiles"):
            value = deployment.get(key)
            if isinstance(value, list) and value:
                return [str(item.get("file") or item.get("name") or item) if isinstance(item, dict) else str(item) for item in value]
    return []


def main() -> int:
    cli = vercel_binary()
    result = subprocess.run(
        [cli, "deploy", "--dry", "--json", "--yes"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )

    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    with open(GENERATED, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(combined)

    print(f"CLI exit code: {result.returncode}")
    print(f"raw output saved to {GENERATED}")

    try:
        payload = extract_json(combined)
    except ValueError as exc:
        print(f"Could not parse CLI output: {exc}")
        print(combined[-2500:])
        return 1

    print("\ntop-level keys:", sorted(payload.keys()))

    paths = collect_paths(payload)
    print(f"\nmanifest entries: {len(paths)}")

    app_paths = sorted(p for p in paths if p.startswith("app/") or p.startswith("./app/"))
    public_paths = [p for p in paths if "public" in p]

    print(f"\napp/** entries ({len(app_paths)}):")
    for path in app_paths[:60]:
        print("   ", path)

    print(f"\nentries containing 'public' ({len(public_paths)}):")
    for path in public_paths[:20]:
        print("   ", path)

    print("\napp/public/__init__.py present:", any("app/public/__init__.py" in p for p in paths))
    print("app/public/routes.py present:", any("app/public/routes.py" in p for p in paths))

    if not paths:
        print("\nNo manifest found; printing detected framework info:")
        print(json.dumps(payload, indent=2)[:1200])

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
