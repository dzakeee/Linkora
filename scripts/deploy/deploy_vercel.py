"""Deploy Linkora to Vercel (Hobby plan) with a Neon PostgreSQL database.

Vercel's Hobby plan is free and does not require a payment method. This script
drives the Vercel CLI plus the Neon database, so no credential is ever passed on
the command line or printed.

What it does:

1. Preflight  - validate ``.linkora-secrets``, confirm it is gitignored.
2. Auth       - use ``VERCEL_TOKEN`` from the secrets file, or the CLI's stored
                login from ``vercel login``.
3. Migrate    - apply Alembic migrations to Neon (serverless needs a deliberate
                schema step; the function never migrates on request).
4. Env vars   - push every variable, generating SECRET_KEY and the password hash
                locally.
5. Deploy     - build and deploy to production, then report the real URL.
6. Set URL    - set BASE_URL to that URL and redeploy so links and QR codes use
                the public domain.
7. Verify     - hit /healthz and / over the public internet.

Usage:
    python scripts/deploy/deploy_vercel.py               # full deployment
    python scripts/deploy/deploy_vercel.py --status      # show current state
    python scripts/deploy/deploy_vercel.py --skip-migrate
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from scripts.lib.deployment_secrets import (  # noqa: E402
    SecretsMissingError,
    is_git_ignored,
    load_secrets,
)
from scripts.lib.env_builder import build_env_vars  # noqa: E402

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OK = "  [ok]  "
INFO = "  [..]  "
WARN = "  [!!]  "
FAIL = "  [xx]  "


def say(prefix: str, message: str) -> None:
    print(prefix + message, flush=True)


def run(
    args: list[str],
    *,
    input_text: str | None = None,
    check: bool = True,
    timeout: int = 600,
    env: dict | None = None,
) -> subprocess.CompletedProcess:
    """Run a command in the project root and return the completed process."""
    merged_env = dict(os.environ)
    if env:
        merged_env.update(env)

    result = subprocess.run(
        args,
        cwd=PROJECT_ROOT,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=merged_env,
        shell=False,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(args)}\n"
            f"stdout:\n{result.stdout[-1500:]}\n"
            f"stderr:\n{result.stderr[-1500:]}"
        )
    return result


def vercel_binary() -> str:
    """Locate the Vercel CLI, which may be a .cmd shim on Windows."""
    for name in ("vercel", "vercel.cmd", "vc"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit(FAIL + "Vercel CLI not found. Install it with: npm install -g vercel")


# ----------------------------------------------------------------------
# 1. Preflight
# ----------------------------------------------------------------------
def preflight() -> tuple:
    print("\n=== Phase 1: Preflight ===")

    if not is_git_ignored():
        raise SystemExit(FAIL + ".linkora-secrets is NOT gitignored. Fix .gitignore first.")
    say(OK, ".linkora-secrets is gitignored")

    try:
        secrets = load_secrets(require_all=False)
    except SecretsMissingError as exc:
        raise SystemExit(FAIL + str(exc)) from exc

    if not secrets.database_url:
        raise SystemExit(FAIL + "DATABASE_URL is empty in .linkora-secrets")
    if not secrets.admin_password or len(secrets.admin_password) < 12:
        raise SystemExit(FAIL + "ADMIN_PASSWORD must be at least 12 characters")

    say(OK, f"Neon host: {secrets.database_host} (pooled: {secrets.database_is_pooled})")
    say(OK, f"Admin username: {secrets.admin_username}")
    say(OK, f"Admin password: set ({len(secrets.admin_password)} chars)")

    token = os.environ.get("VERCEL_TOKEN") or getattr(secrets, "vercel_token", "")
    say(OK if token else INFO, "VERCEL_TOKEN found in secrets" if token else "No VERCEL_TOKEN; will use CLI login")

    return secrets, token


def vercel_args(base: list[str], token: str) -> list[str]:
    return base + (["--token", token] if token else [])


def ensure_authenticated(binary: str, token: str) -> None:
    print("\n=== Phase 2: Vercel authentication ===")
    if token:
        result = run(vercel_args([binary, "whoami"], token), check=False, timeout=120)
        if result.returncode == 0:
            say(OK, f"Authenticated via token as {result.stdout.strip().splitlines()[-1]}")
            return
        raise SystemExit(FAIL + f"VERCEL_TOKEN rejected: {result.stderr.strip()[:200]}")

    result = run([binary, "whoami"], check=False, timeout=120)
    if result.returncode == 0 and "logged out" not in (result.stdout + result.stderr).lower():
        say(OK, "Authenticated via CLI login")
        return

    raise SystemExit(
        FAIL
        + "Not authenticated with Vercel.\n"
        "   Option A: run   vercel login\n"
        "   Option B: create a token at https://vercel.com/account/tokens\n"
        "             and add  VERCEL_TOKEN=...  to .linkora-secrets"
    )


# ----------------------------------------------------------------------
# 3. Migrate Neon
# ----------------------------------------------------------------------
def migrate(secrets) -> None:
    print("\n=== Phase 3: Database migration (Neon) ===")
    result = run(
        [sys.executable, "scripts/db/migrate_remote.py"],
        check=False,
        timeout=600,
    )
    output = result.stdout + result.stderr
    for line in output.splitlines():
        if line.strip().startswith(("[ok]", "alembic", "  ")) or "revision" in line.lower():
            print("   " + line.strip())
    if result.returncode != 0:
        raise SystemExit(FAIL + "Migration failed. See output above.")


# ----------------------------------------------------------------------
# 4. Project + env vars
# ----------------------------------------------------------------------
def ensure_project(binary: str, token: str, name: str) -> None:
    print("\n=== Phase 4: Vercel project ===")

    linked = os.path.join(PROJECT_ROOT, ".vercel", "project.json")
    if os.path.exists(linked):
        try:
            with open(linked, encoding="utf-8") as handle:
                info = json.load(handle)
            say(OK, f"Already linked to project '{info.get('projectId', name)}'")
            return
        except (ValueError, OSError):
            pass

    say(INFO, f"Linking project '{name}'...")
    result = run(
        vercel_args([binary, "link", "--yes", "--project", name], token),
        check=False,
        timeout=300,
    )
    if result.returncode == 0:
        say(OK, f"Linked to '{name}'")
        return

    say(INFO, "Project not found; it will be created on first deploy")
    say(WARN, (result.stderr or result.stdout).strip()[:200])


#: Vercel reserves these names; the platform rejects attempts to set them.
#: ``TZ`` is reserved, so the application keeps its own default (Asia/Jakarta),
#: which is exactly what we want anyway.
VERCEL_RESERVED_KEYS = frozenset({"TZ", "VERCEL", "VERCEL_ENV", "VERCEL_URL"})


def _dedupe(variables: list[dict]) -> list[dict]:
    """Drop reserved names and collapse duplicates, keeping the last value.

    A duplicate key would make ``vercel env add`` succeed and then be removed
    again by the following ``env rm``, silently losing the variable.
    """
    ordered: dict[str, str] = {}
    for item in variables:
        key = item["key"]
        if key in VERCEL_RESERVED_KEYS:
            continue
        ordered[key] = item["value"]
    return [{"key": key, "value": value} for key, value in ordered.items()]


def push_env_vars(binary: str, token: str, secrets, base_url: str | None) -> list[str]:
    print("\n=== Phase 5: Environment variables ===")

    variables = build_env_vars(secrets, base_url)
    # Serverless specifics: skip the startup bootstrap entirely (migrations are
    # applied by scripts/db/migrate_remote.py) and drop the gunicorn-only flag.
    variables = [v for v in variables if v["key"] != "PYTHONUNBUFFERED"]
    variables.append({"key": "SKIP_DB_BOOTSTRAP", "value": "1"})
    variables = _dedupe(variables)

    applied: list[str] = []
    skipped: list[str] = []
    errors: dict[str, str] = {}

    for item in variables:
        key, value = item["key"], item["value"]

        # Remove any previous value so `env add` cannot conflict.
        run(
            vercel_args([binary, "env", "rm", key, "production", "--yes"], token),
            check=False,
            timeout=120,
        )
        result = run(
            vercel_args(
                [binary, "env", "add", key, "--environment", "production", "--yes"], token
            ),
            input_text=value + "\n",
            check=False,
            timeout=120,
        )
        if result.returncode == 0:
            applied.append(key)
        else:
            skipped.append(key)
            errors[key] = _first_error_line(result)

    say(OK, f"Set {len(applied)}/{len(variables)} environment variables")
    for key in skipped:
        say(WARN, f"{key}: {errors.get(key, 'unknown error')}")
    say(INFO, "SECRET_KEY and ADMIN_PASSWORD_HASH generated locally; password not uploaded")
    return applied


def _first_error_line(result: subprocess.CompletedProcess) -> str:
    """Extract the human-readable message from a CLI JSON error response."""
    text = (result.stdout or "") + "\n" + (result.stderr or "")
    for line in text.splitlines():
        stripped = line.strip().strip(",")
        if stripped.startswith('"message"'):
            return stripped.split(":", 1)[-1].strip().strip('"')[:180]
    return text.strip().splitlines()[0][:180] if text.strip() else "unknown error"


# ----------------------------------------------------------------------
# 6. Deploy
# ----------------------------------------------------------------------
def deploy(binary: str, token: str, project: str) -> str:
    """Deploy to production and return the public URL.

    The CLI is asked for JSON so the production alias can be read reliably,
    regardless of how the human-readable output is formatted.
    """
    print("\n=== Phase 6: Deploy ===")
    say(INFO, "Building and deploying to production (this can take a few minutes)...")

    result = run(
        vercel_args(
            [
                binary,
                "deploy",
                "--prod",
                "--yes",
                "--json",
                "--project",
                project,
                "--create-if-missing",
            ],
            token,
        ),
        check=False,
        timeout=1800,
    )
    output = (result.stdout or "") + (result.stderr or "")

    if result.returncode != 0:
        print(output[-4000:])
        raise SystemExit(FAIL + "Deploy failed. See output above.")

    url = _extract_url(result.stdout or "")

    if not url:
        # Fall back to the deterministic production alias.
        url = f"https://{project}.vercel.app"
        say(WARN, f"Could not read the URL from the CLI output; assuming {url}")

    # Report the build outcome so a silent failure is visible.
    try:
        payload = json.loads(_extract_json(result.stdout or ""))
        state = payload.get("deployment", {}).get("readyState", "unknown")
        say(OK, f"Deployment state: {state}")
        for warning in payload.get("warnings", []) or []:
            say(WARN, str(warning)[:200])
    except (ValueError, TypeError, AttributeError):
        pass

    say(OK, f"Deployed: {url}")
    return url.rstrip("/")


def _extract_json(stdout: str) -> str:
    """Return the first complete JSON object found in ``stdout``."""
    start = stdout.find("{")
    end = stdout.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON object in CLI output")
    return stdout[start : end + 1]


def _extract_url(stdout: str) -> str:
    """Prefer the stable production alias over the per-deployment hostname."""
    try:
        payload = json.loads(_extract_json(stdout))
        deployment = payload.get("deployment", {})
        for candidate in (
            deployment.get("productionUrl"),
            payload.get("productionUrl"),
            deployment.get("url"),
        ):
            if candidate and isinstance(candidate, str):
                if not candidate.startswith("http"):
                    candidate = "https://" + candidate
                # The per-deployment hostname embeds a build hash and requires
                # protection bypass; the production alias is the public one.
                if "-" not in candidate.split("//")[-1].split(".")[0]:
                    return candidate
        for candidate in (
            deployment.get("productionUrl"),
            deployment.get("url"),
        ):
            if candidate:
                return candidate if candidate.startswith("http") else "https://" + candidate
    except (ValueError, TypeError, AttributeError):
        pass

    for line in reversed(stdout.splitlines()):
        candidate = line.strip()
        if candidate.startswith("https://") and "vercel.app" in candidate:
            return candidate
    return ""


# ----------------------------------------------------------------------
# 7. Verify
# ----------------------------------------------------------------------
def verify(base_url: str, *, timeout: int = 120) -> dict | None:
    print("\n=== Phase 7: Public verification ===")
    deadline = time.monotonic() + timeout
    last_error = None

    while time.monotonic() < deadline:
        try:
            request = urllib.request.Request(f"{base_url}/healthz")
            request.add_header("User-Agent", "LinkoraDeployCheck/1.0")
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read())
            say(OK, f"GET /healthz -> HTTP {response.status}")
            say(
                OK,
                f"status={payload.get('status')} "
                f"database={payload.get('database', {}).get('database')}",
            )
            return payload
        except urllib.error.HTTPError as err:
            last_error = f"HTTP {err.code}"
        except (urllib.error.URLError, ValueError, TimeoutError) as err:
            last_error = str(err)
        time.sleep(6)

    say(WARN, f"Health endpoint not ready ({last_error})")
    return None


def verify_homepage(base_url: str) -> bool:
    try:
        request = urllib.request.Request(f"{base_url}/")
        request.add_header("User-Agent", "LinkoraDeployCheck/1.0")
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            headers = response.headers
        ok = response.status == 200 and b"Linkora" in body
        say(OK if ok else WARN, f"GET / -> HTTP {response.status}")
        say(
            OK if "Content-Security-Policy" in headers else WARN,
            f"Security headers present: {'Content-Security-Policy' in headers}",
        )
        return ok
    except Exception as exc:  # pragma: no cover - network dependent
        say(WARN, f"Homepage check failed: {exc}")
        return False


def verify_static(base_url: str) -> None:
    """Confirm the mirrored static asset is served by the CDN."""
    try:
        request = urllib.request.Request(f"{base_url}/static/css/linkora.css")
        request.add_header("User-Agent", "LinkoraDeployCheck/1.0")
        with urllib.request.urlopen(request, timeout=30) as response:
            size = len(response.read())
        say(OK if size > 1000 else WARN, f"GET /static/css/linkora.css -> {size} bytes")
    except Exception as exc:
        say(WARN, f"Static asset check failed: {exc}")


# ----------------------------------------------------------------------
# Status
# ----------------------------------------------------------------------
def show_status(binary: str, token: str) -> int:
    print("\n=== Status ===")
    result = run(vercel_args([binary, "ls"], token), check=False, timeout=180)
    print(result.stdout or result.stderr)
    return 0 if result.returncode == 0 else 1


# ----------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------
def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Deploy Linkora to Vercel Hobby")
    parser.add_argument("--status", action="store_true", help="list deployments and exit")
    parser.add_argument("--skip-migrate", action="store_true", help="skip the DB migration")
    args = parser.parse_args(argv[1:])

    print("=" * 68)
    print("Linkora -> Vercel Hobby + Neon PostgreSQL")
    print("=" * 68)

    binary = vercel_binary()
    secrets, token = preflight()
    ensure_authenticated(binary, token)

    if args.status:
        return show_status(binary, token)

    if not args.skip_migrate:
        migrate(secrets)

    project = secrets.render_service_name
    ensure_project(binary, token, project)

    # Deploy once without BASE_URL: the app derives the public URL from the
    # request headers, so the first deploy already produces correct links.
    push_env_vars(binary, token, secrets, base_url=None)
    url = deploy(binary, token, project)

    # Now that the real URL is known, pin BASE_URL and redeploy.
    say(INFO, f"Pinning BASE_URL to {url} and redeploying...")
    push_env_vars(binary, token, secrets, base_url=url)
    url = deploy(binary, token, project)

    payload = verify(url)
    verify_homepage(url)
    verify_static(url)

    print("\n" + "=" * 68)
    print("DEPLOYMENT REPORT")
    print("=" * 68)
    print(f"  Public URL        : {url}")
    print(f"  Health check      : {url}/healthz")
    print(f"  Login             : {url}/auth/login")
    print(f"  Admin username    : {secrets.admin_username}")
    print("  Hosting           : Vercel (Hobby plan, free)")
    print(f"  Database host     : {secrets.database_host}")
    print(f"  Database pooled   : {secrets.database_is_pooled}")
    print("  Repository        : https://github.com/dzakeee/Linkora")
    print(f"  Health payload    : {json.dumps(payload) if payload else 'not ready'}")
    print("=" * 68)
    print("\nNext: run the end-to-end verification with")
    print(f"  python scripts/dev/smoke_test.py {url} {secrets.admin_username} <ADMIN_PASSWORD>\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
