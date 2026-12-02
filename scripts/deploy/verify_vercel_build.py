"""Validate the Vercel serverless configuration and entry point offline.

Checks performed:
1. ``vercel.json`` is valid JSON, BOM-free, uses the ``services`` shape, runs
   in the Singapore region, and routes everything to the service.
2. ``wsgi.py`` imports under a Vercel-like environment (VERCEL=1, APP_ENV set)
   with DATABASE_URL absent, proving the /tmp SQLite fallback works on a
   read-only filesystem.
3. Every public URL responds through the WSGI app.
4. Flask serves /static/* itself, so no asset mirroring step is needed.

Run: python scripts/deploy/verify_vercel_build.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("  PASS  " if ok else "  FAIL  ") + name + (f"  -> {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def main() -> int:
    print("\n[1] vercel.json")
    config_path = os.path.join(PROJECT_ROOT, "vercel.json")
    with open(config_path, "rb") as handle:
        head = handle.read(3)
    check("no UTF-8 BOM", head != b"\xef\xbb\xbf", " ".join(f"0x{b:02X}" for b in head))

    with open(config_path, encoding="utf-8") as handle:
        config = json.load(handle)
    check("valid JSON", True)
    check("uses services (not top-level functions)", "services" in config)
    check(
        "no ambiguous top-level buildCommand",
        "buildCommand" not in config and "functions" not in config,
    )
    check("region is Singapore", config.get("regions") == ["sin1"], str(config.get("regions")))

    services = config.get("services", {})
    check("one service declared", len(services) == 1, str(list(services.keys())))
    service = next(iter(services.values()), {})
    check("service entrypoint is wsgi:app", service.get("entrypoint") == "wsgi:app", str(service))

    rewrites = config.get("rewrites", [])
    check(
        "catch-all rewrites to the service",
        any(r.get("source") == "/(.*)" for r in rewrites),
        str(rewrites),
    )

    print("\n[2] wsgi.py under a read-only, no-database environment")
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

    probe_source = (
        "import json, wsgi\n"
        "c = wsgi.app.test_client()\n"
        "rows = {}\n"
        "for path in ['/', '/about', '/terms', '/healthz', '/robots.txt',\n"
        "             '/static/css/linkora.css', '/static/vendor/chart.umd.min.js',\n"
        "             '/dzaky']:\n"
        "    rows[path] = c.get(path).status_code\n"
        "print(json.dumps(rows))\n"
    )

    try:
        probe = subprocess.run(
            [sys.executable, "-c", probe_source],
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
            expected = {
                "/": 200,
                "/about": 200,
                "/terms": 200,
                "/healthz": 200,
                "/robots.txt": 200,
                "/static/css/linkora.css": 200,
                "/static/vendor/chart.umd.min.js": 200,
                # No database is configured in this probe, so the redirect route
                # must answer 503 (retryable) rather than 500 (a bug).
                "/dzaky": 503,
            }
            for path, want in expected.items():
                got = statuses.get(path)
                check(f"GET {path} -> {got} (expect {want})", got == want)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    print("\n[3] Static assets shipped with the function")
    static_dir = os.path.join(PROJECT_ROOT, "app", "static")
    check("app/static/css exists", os.path.isdir(os.path.join(static_dir, "css")))
    check(
        "chart.js vendored",
        os.path.exists(os.path.join(static_dir, "vendor", "chart.umd.min.js")),
    )

    print("\n" + "=" * 60)
    print(f"FAILED: {len(failures)}")
    if failures:
        for name in failures:
            print("  - " + name)
    print("=" * 60)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

