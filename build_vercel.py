"""Vercel build step for Linkora.

Vercel serves files under ``public/`` from its CDN and does not route requests
into the Flask static folder. This script mirrors ``app/static`` into
``public/static`` so the same URLs work unchanged (``/static/css/linkora.css``).

It runs as the ``buildCommand`` in ``vercel.json``, after dependency
installation and before the function is packaged.

Run locally with: python build_vercel.py
"""

from __future__ import annotations

import os
import shutil
import sys

PROJECT_ROOT = os.path.abspath(os.path.dirname(__file__))
SOURCE = os.path.join(PROJECT_ROOT, "app", "static")
PUBLIC = os.path.join(PROJECT_ROOT, "public")
DESTINATION = os.path.join(PUBLIC, "static")


def copy_tree(source: str, destination: str) -> int:
    """Copy ``source`` into ``destination``, replacing it, and return file count."""
    if not os.path.isdir(source):
        raise FileNotFoundError(f"static source not found: {source}")

    if os.path.isdir(destination):
        shutil.rmtree(destination)
    shutil.copytree(source, destination)

    count = 0
    for _, _, files in os.walk(destination):
        count += len(files)
    return count


def write_health_probe() -> None:
    """Write a tiny file so Vercel always has a non-empty output directory.

    Vercel's filesystem route resolves before the function, so having at least
    one file in ``public/`` keeps the static layer well-defined.
    """
    os.makedirs(PUBLIC, exist_ok=True)
    with open(os.path.join(PUBLIC, "robots.txt"), "w", encoding="utf-8") as handle:
        handle.write("User-agent: *\nDisallow: /admin/\nDisallow: /auth/\n")


def main() -> int:
    print("Vercel build: mirroring static assets into public/")
    try:
        count = copy_tree(SOURCE, DESTINATION)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    write_health_probe()
    print(f"  copied {count} file(s) to public/static")
    print("Vercel build: done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
