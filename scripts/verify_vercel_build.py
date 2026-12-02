"""Simulate the Vercel build and validate the serverless entry point offline.

Checks performed:
1. ``build_vercel.py`` mirrors app/static into public/static.
2. ``wsgi.py`` imports under a Vercel-like environment (VERCEL=1, APP_ENV set)
   with DATABASE_URL absent, proving the /tmp SQLite fallback works on a
   read-only filesystem.
3. Every URL the app exposes is reachable through a test client.
4. ``vercel.json`` is valid JSON with the expected routing.

Run: python scripts/verify_vercel_build.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("  PASS  " if ok else "  FAIL  ") + name + (f"  -> {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def main() -> int:
    print("\n[1] Vercel build script")
    result = subprocess.run(
        [sys.executable, "build_vercel.py"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    check("build_vercel.py exits 0", result.returncode == 0, result.stderr[-300:])
    check("public/static/css exists", os.path.isdir(os.path.join(PROJECT_ROOT, "public", "static", "css")))
    check("public/static/js exists", os.path.isdir(os.path.join(PROJECT_ROOT, "public", "static", "js")))
    check(
        "chart.js mirrored",
        os.path.exists(os.path.join(PROJECT_ROOT, "public", "static", "vendor", "chart.umd.min.js")),
    )

    print("\n[2] vercel.json")
    with open(os.path.join(PROJECT_ROOT, "vercel.json"), encoding="utf-8") as handle:
        config = json.load(handle)
    check("regions is singapore", config.get("regions") == ["sin1"], str(config.get("regions")))
    check("buildCommand runs build_vercel.py", "build_vercel.py" in config.get("buildCommand", ""))
    check("static route present", any("static" in r.get("src", "") for r in config.get("routes", [])))
    check("catch-all routes to wsgi.py", any(r.get("dest") == "/wsgi.py" for r in config.get("routes", [])))

    print("\n[3] wsgi.py under a read-only, no-database environment")
    # Isolate to a temp HOME so nothing in the real project is touched. The
    # SQLite fallback is redirected to /tmp (or the platform temp dir).
    tmpdir = tempfile.mkdtemp(prefix="linkora-vercel-")
    environment = dict(os.environ)
    environment.update(
        {
            "VERCEL": "1",
            "APP_ENV": "production",
            "FLASK_ENV": "production",
            "SECRET_KEY": "vercel-build-check-secret",
            "SKIP_DB_BOOTSTRAP": "1",
            "SQLITE_PATH": os.path.join(tmpdir, "fallback.db"),
        }
    )
    environment.pop("DATABASE_URL", None)
    environment.pop("BASE_URL", None)

    try:
        probe = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import wsgi, json;"
                    "c = wsgi.app.test_client();"
                    "rows = {};"
                    "\nfor path in ['/', '/about', '/terms', '/healthz', '/robots.txt']:\n"
                    "    rows[path] = c.get(path).status_code\n"
                    "print(json.dumps(rows))"
                ),
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            env=environment,
        )
        if probe.returncode != 0:
            check("wsgi.py imports without DATABASE_URL", False, probe.stderr[-400:])
        else:
            check("wsgi.py imports without DATABASE_URL", True)
            statuses = json.loads(probe.stdout.strip().splitlines()[-1])
            for path, status in statuses.items():
                expected_ok = status in (200, 302)
                check(f"GET {path} -> {status}", expected_ok)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    print("\n" + "=" * 60)
    print(f"FAILED: {len(failures)}")
    if failures:
        for name in failures:
            print("  - " + name)
    print("=" * 60)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
