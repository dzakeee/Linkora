"""Deploy Linkora to Render Free, wired to a Neon PostgreSQL database.

Reads credentials from the gitignored ``.linkora-secrets`` file - no secret is
ever taken from the command line, printed, or written into the repository.

What it does, in order:

1. Preflight   - validate secrets file, confirm it is gitignored.
2. Database    - connect to Neon, verify TLS + the pooler endpoint, ensure the
                 database exists (creates it if missing).
3. Secrets     - generate SECRET_KEY, hash ADMIN_PASSWORD locally.
4. Service     - create (or reuse) a Render Free Python web service pointed at
                 this GitHub repository, with a /healthz health check.
5. Env vars    - push every variable, including BASE_URL derived from the real
                 service URL.
6. Build       - wait for the deploy to reach "live", streaming status.
7. Verify      - hit /healthz publicly.

Usage:
    python archive/render/deploy_render.py            # full deployment
    python archive/render/deploy_render.py --status   # report current state only
    python archive/render/deploy_render.py --logs     # tail the last deploy log
"""

from __future__ import annotations

import argparse
import json
import os
import secrets as pysecrets
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

_HERE = os.path.abspath(os.path.dirname(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
sys.path.insert(0, _ROOT)
sys.path.insert(0, _HERE)

from scripts.lib.deployment_secrets import (  # noqa: E402
    Secrets,
    SecretsMissingError,
    is_git_ignored,
    load_secrets,
)
from render_client import RenderClient, RenderError, Service  # noqa: E402

REPO = "https://github.com/dzakeee/Linkora"
BRANCH = "main"
BUILD_COMMAND = "pip install --upgrade pip && pip install -r requirements.txt"
START_COMMAND = (
    "gunicorn run:app --workers 1 --threads 4 --timeout 60 "
    "--access-logfile - --error-logfile - --log-level info"
)

OK = "  [ok]  "
INFO = "  [..]  "
WARN = "  [!!]  "
FAIL = "  [xx]  "


def say(prefix: str, message: str) -> None:
    print(prefix + message, flush=True)


# ----------------------------------------------------------------------
# Phase 1 - preflight
# ----------------------------------------------------------------------
def preflight() -> Secrets:
    print("\n=== Phase 1: Preflight ===")

    if not is_git_ignored():
        raise SystemExit(
            FAIL + ".linkora-secrets is NOT ignored by git. Fix .gitignore first."
        )
    say(OK, ".linkora-secrets is gitignored")

    try:
        secrets = load_secrets()
    except SecretsMissingError as exc:
        raise SystemExit(FAIL + str(exc)) from exc

    say(OK, f"Render API key loaded ({secrets.render_key_prefix})")
    say(OK, f"Neon host: {secrets.database_host} (pooled: {secrets.database_is_pooled})")
    say(OK, f"Admin username: {secrets.admin_username}")
    say(OK, f"Admin password: set ({len(secrets.admin_password)} chars)")

    if len(secrets.admin_password) < 12:
        raise SystemExit(FAIL + "ADMIN_PASSWORD must be at least 12 characters")
    if not secrets.database_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        raise SystemExit(FAIL + "DATABASE_URL does not look like a PostgreSQL URL")
    return secrets


# ----------------------------------------------------------------------
# Phase 2 - database
# ----------------------------------------------------------------------
def parse_database_url(url: str) -> dict:
    from urllib.parse import unquote, urlsplit

    normalized = url.replace("postgres://", "postgresql://", 1)
    parts = urlsplit(normalized)
    return {
        "host": parts.hostname or "",
        "port": parts.port or 5432,
        "user": unquote(parts.username or ""),
        "password": unquote(parts.password or ""),
        "database": (parts.path or "/neondb").lstrip("/") or "neondb",
    }


def ensure_database(secrets: Secrets) -> None:
    """Verify the Neon database is reachable and the target DB exists."""
    print("\n=== Phase 2: Neon PostgreSQL ===")

    import psycopg

    info = parse_database_url(secrets.database_url)
    say(INFO, f"Connecting to {info['host']}:{info['port']} over TLS...")

    # 1. Connect to the maintenance database to confirm credentials + TLS.
    try:
        admin_connection = psycopg.connect(
            dbname="postgres",
            user=info["user"],
            password=info["password"],
            host=info["host"],
            port=info["port"],
            sslmode="require",
            connect_timeout=15,
            prepare_threshold=None,
        )
    except psycopg.OperationalError as exc:
        message = str(exc)
        hint = ""
        if "does not exist" in message:
            hint = (
                "\n  The 'postgres' maintenance database is unavailable on this\n"
                "  Neon branch. Create the database in the Neon console first."
            )
        elif "password authentication" in message:
            hint = "\n  Check the password in the connection string."
        elif "timeout" in message.lower() or "could not connect" in message.lower():
            hint = (
                "\n  Neon may have suspended the compute. Open the Neon console\n"
                "  (or run a query there) to wake it, then retry."
            )
        raise SystemExit(FAIL + f"Neon connection failed: {message}{hint}") from exc

    with admin_connection:
        with admin_connection.cursor() as cursor:
            cursor.execute("SELECT version()")
            version = cursor.fetchone()[0]
            cursor.execute("SHOW ssl")
            ssl_state = cursor.fetchone()[0]
            say(OK, f"Connected: {version.split(',')[0]}")
            say(OK, f"SSL enforced (SHOW ssl = {ssl_state})")

            cursor.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (info["database"],)
            )
            exists = cursor.fetchone() is not None

            if not exists:
                say(INFO, f"Database '{info['database']}' not found - creating it")
                cursor.execute(f'CREATE DATABASE "{info["database"]}"')
                say(OK, f"Created database '{info['database']}'")
            else:
                say(OK, f"Database '{info['database']}' exists")

    # 2. Connect to the application database itself.
    try:
        with psycopg.connect(
            dbname=info["database"],
            user=info["user"],
            password=info["password"],
            host=info["host"],
            port=info["port"],
            sslmode="require",
            connect_timeout=15,
            prepare_threshold=None,
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database(), current_user")
                database, user = cursor.fetchone()
                cursor.execute(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
                table_count = cursor.fetchone()[0]
        say(OK, f"Application DB reachable: {database} as {user}")
        say(INFO, f"Existing public tables: {table_count} (migrations will create what is missing)")
    except psycopg.OperationalError as exc:
        raise SystemExit(FAIL + f"Cannot open '{info['database']}': {exc}") from exc

    if not secrets.database_is_pooled:
        say(WARN, "Using the direct Neon endpoint. The pooled (-pooler) endpoint is")
        say(WARN, "recommended for web services to survive idle disconnects.")
        say(WARN, "Linkora handles both, so this is a recommendation, not a blocker.")


# ----------------------------------------------------------------------
# Phase 3 - runtime secrets
# ----------------------------------------------------------------------
def build_env_vars(secret_values: Secrets, base_url: str | None) -> list[dict]:
    """Produce the full Render environment variable list.

    Returned in memory; never printed. ``SECRET_KEY`` and
    ``ADMIN_PASSWORD_HASH`` are generated here on the operator's machine, so the
    plaintext password never leaves ``.linkora-secrets``.
    """
    from werkzeug.security import generate_password_hash

    generated_secret = pysecrets.token_urlsafe(64)
    password_hash = generate_password_hash(
        secret_values.admin_password, method="pbkdf2:sha256"
    )

    variables = [
        {"key": "PYTHON_VERSION", "value": "3.11.9"},
        {"key": "APP_ENV", "value": "production"},
        {"key": "FLASK_ENV", "value": "production"},
        {"key": "TZ", "value": "Asia/Jakarta"},
        {"key": "PYTHONUNBUFFERED", "value": "1"},
        {"key": "SKIP_DB_BOOTSTRAP", "value": "0"},
        {"key": "SECRET_KEY", "value": generated_secret},
        {"key": "DATABASE_URL", "value": secret_values.database_url},
        {"key": "ADMIN_USERNAME", "value": secret_values.admin_username},
        {"key": "ADMIN_PASSWORD_HASH", "value": password_hash},
    ]
    if base_url:
        variables.append({"key": "BASE_URL", "value": base_url})
    return variables


# ----------------------------------------------------------------------
# Phase 4 - Render service
# ----------------------------------------------------------------------
def ensure_service(
    client: RenderClient, secrets: Secrets
) -> tuple[Service, CreatedService | None]:
    """Create the web service, or reuse an existing one with the same name.

    Returns ``(service, created)`` where ``created`` carries the id of the
    deploy Render kicks off automatically when the service is created.
    """
    name = secrets.render_service_name
    existing = client.find_service(name)

    if existing:
        say(OK, f"Service '{existing.name}' already exists ({existing.id})")
        say(INFO, f"URL: {existing.url}")
        say(INFO, f"Plan: {existing.plan}, Region: {existing.region}")
        if existing.plan and existing.plan.lower() != "free":
            say(WARN, f"Existing service plan is '{existing.plan}', not 'free'.")
            say(WARN, "Linkora will NOT change it. Verify billing yourself.")
        return existing, None

    owner_id = client.default_owner_id()
    say(INFO, f"Workspace: {owner_id}")
    say(INFO, f"Creating Free web service '{name}' in {secrets.render_region}...")

    created = client.create_web_service(
        owner_id=owner_id,
        name=name,
        repo=REPO,
        branch=BRANCH,
        region=secrets.render_region,
        plan="free",
        build_command=BUILD_COMMAND,
        start_command=START_COMMAND,
        health_check_path="/healthz",
        auto_deploy=True,
    )
    service = created.service

    say(OK, f"Service created: {service.id}")
    say(INFO, f"URL: {service.url}")
    say(INFO, f"Plan: {service.plan}")
    if created.deploy_id:
        say(INFO, f"Initial deploy queued: {created.deploy_id}")

    if service.plan and service.plan.lower() != "free":
        raise SystemExit(
            FAIL
            + f"Render created a '{service.plan}' plan service. Aborting so no "
            "charge can occur. Delete it in the dashboard and retry."
        )
    return service, created


def push_env_vars(client: RenderClient, service: Service, secrets: Secrets) -> str:
    """Set all environment variables, including BASE_URL, and return the base URL."""
    print("\n=== Phase 4b: Environment variables ===")

    base_url = (service.url or "").rstrip("/")
    if not base_url:
        # Fall back to the deterministic onrender.com hostname.
        base_url = f"https://{service.name}.onrender.com"
        say(WARN, f"Service URL not reported yet; assuming {base_url}")

    variables = build_env_vars(secrets, base_url)
    client.set_env_vars(service.id, variables)

    say(OK, f"Set {len(variables)} environment variables")
    say(OK, f"BASE_URL = {base_url}")
    say(INFO, "SECRET_KEY generated locally (64 bytes, urlsafe)")
    say(INFO, "ADMIN_PASSWORD_HASH generated locally (pbkdf2:sha256)")
    say(INFO, "Plaintext password was NOT uploaded")
    return base_url


# ----------------------------------------------------------------------
# Phase 5 - build & deploy
# ----------------------------------------------------------------------
def deploy_and_wait(
    client: RenderClient, service: Service, *, initial_deploy_id: str | None = None
) -> bool:
    """Trigger a deploy (unless one is already running) and wait for it.

    A freshly created service already has a deploy queued by Render; reusing its
    id avoids starting a redundant build.
    """
    print("\n=== Phase 5: Build & deploy ===")

    deploy = None
    if initial_deploy_id:
        try:
            deploy = client.get_deploy(service.id, initial_deploy_id)
            say(INFO, f"Reusing the deploy Render queued at creation: {deploy.id}")
        except RenderError as exc:
            say(WARN, f"Could not read the initial deploy ({exc}); triggering a new one")
            deploy = None

    if deploy is None:
        deploy = client.trigger_deploy(service.id)
        say(INFO, f"Deploy started: {deploy.id} (status: {deploy.status})")

    started = time.monotonic()

    def on_change(current) -> None:
        elapsed = int(time.monotonic() - started)
        label = {
            "created": "queued",
            "build_in_progress": "building",
            "update_in_progress": "starting",
            "live": "LIVE",
            "build_failed": "BUILD FAILED",
            "update_failed": "UPDATE FAILED",
            "canceled": "canceled",
            "pre_deploy_failed": "pre-deploy failed",
        }.get(current.status, current.status)
        say(INFO, f"[{elapsed:>4}s] {label}")

    try:
        final = client.wait_for_deploy(
            service.id, deploy.id, timeout=1200, poll_interval=10, on_poll=on_change
        )
    except RenderError as exc:
        say(FAIL, str(exc))
        return False

    elapsed = int(time.monotonic() - started)
    if final.succeeded:
        say(OK, f"Deploy finished in {elapsed}s with status '{final.status}'")
        return True

    say(FAIL, f"Deploy ended in '{final.status}' after {elapsed}s")
    print_deploy_logs(client, service, deploy.id, tail=60)
    return False


def print_deploy_logs(
    client: RenderClient, service: Service, deploy_id: str, *, tail: int = 40
) -> None:
    events = client.deploy_logs(service.id, deploy_id)
    if not events:
        say(INFO, "No log events returned by the API. Check the Render dashboard.")
        return

    print("\n--- last deploy log lines ---")
    for event in events[-tail:]:
        message = (
            event.get("message")
            or event.get("text")
            or event.get("event")
            or json.dumps(event)[:200]
        )
        print("   " + str(message).rstrip())
    print("--- end log ---\n")

    text = "\n".join(
        str(event.get("message", "") or event.get("text", "")) for event in events
    )
    hints = []
    if "No module named 'fcntl'" in text:
        hints.append("Start command must be gunicorn, not `python run.py`.")
    if "sslmode" in text.lower() or "SSL connection" in text:
        hints.append("Add ?sslmode=require to DATABASE_URL.")
    if "already exists" in text and "relation" in text:
        hints.append("Schema drift; Linkora should adopt it automatically on retry.")
    if "password authentication failed" in text:
        hints.append("DATABASE_URL credentials are wrong.")
    if "prepared statement" in text:
        hints.append("Use the Neon -pooler endpoint or keep prepare_threshold=None.")
    if hints:
        print("Suggested fixes:")
        for hint in hints:
            print("   * " + hint)
        print()


# ----------------------------------------------------------------------
# Phase 6 - public verification
# ----------------------------------------------------------------------
def verify_public(base_url: str, timeout: int = 120) -> dict | None:
    print("\n=== Phase 6: Public verification ===")

    health_url = f"{base_url}/healthz"
    deadline = time.monotonic() + timeout
    last_error = None

    while time.monotonic() < deadline:
        try:
            request = urllib.request.Request(health_url)
            request.add_header("User-Agent", "LinkoraDeployCheck/1.0")
            context = ssl.create_default_context()
            with urllib.request.urlopen(request, timeout=20, context=context) as response:
                payload = json.loads(response.read())
            say(OK, f"GET {health_url} -> HTTP {response.status}")
            say(OK, f"status={payload.get('status')} database={payload.get('database', {}).get('database')}")
            return payload
        except urllib.error.HTTPError as err:
            last_error = f"HTTP {err.code}"
        except (urllib.error.URLError, socket.timeout, ValueError) as err:
            last_error = str(err)
        time.sleep(6)

    say(WARN, f"Health check not ready yet ({last_error})")
    say(WARN, "Render free tier cold-starts can take 30-60s. It may be live shortly.")
    return None


def verify_homepage(base_url: str) -> bool:
    try:
        request = urllib.request.Request(f"{base_url}/")
        request.add_header("User-Agent", "LinkoraDeployCheck/1.0")
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
        ok = response.status == 200 and b"Linkora" in body
        say(OK if ok else WARN, f"GET {base_url}/ -> HTTP {response.status}, Linkora present: {b'Linkora' in body}")
        return ok
    except Exception as exc:  # pragma: no cover - network dependent
        say(WARN, f"Homepage check failed: {exc}")
        return False


# ----------------------------------------------------------------------
# Status / logs modes
# ----------------------------------------------------------------------
def show_status(client: RenderClient, secrets: Secrets) -> int:
    print("\n=== Status ===")
    service = client.find_service(secrets.render_service_name)
    if not service:
        say(WARN, f"No service named '{secrets.render_service_name}' found")
        return 1

    say(OK, f"Service: {service.name} ({service.id})")
    say(OK, f"URL: {service.url}")
    say(OK, f"Plan: {service.plan}")
    say(OK, f"Region: {service.region}")
    say(OK, f"Branch: {service.branch}")

    env_vars = client.get_env_vars(service.id)
    keys = sorted(v.get("key", "") for v in env_vars)
    say(OK, f"Env vars: {', '.join(keys)}")

    deploys = client.list_deploys(service.id, limit=5)
    print("\nRecent deploys:")
    for deploy in deploys:
        print(f"   {deploy.id}  {deploy.status:<18} {deploy.commit or ''}")

    if service.url:
        verify_public(service.url, timeout=30)
    return 0


# ----------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------
def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Deploy Linkora to Render Free")
    parser.add_argument("--status", action="store_true", help="report state only")
    parser.add_argument("--logs", action="store_true", help="print last deploy log")
    args = parser.parse_args(argv[1:])

    print("=" * 68)
    print("Linkora -> Render Free + Neon PostgreSQL")
    print("=" * 68)

    secrets = preflight()
    client = RenderClient(secrets.render_api_key)

    if args.status:
        return show_status(client, secrets)

    if args.logs:
        service = client.find_service(secrets.render_service_name)
        if not service:
            say(FAIL, "Service not found")
            return 1
        latest = client.latest_deploy(service.id)
        if not latest:
            say(FAIL, "No deploys found")
            return 1
        say(INFO, f"Latest deploy {latest.id}: {latest.status}")
        print_deploy_logs(client, service, latest.id, tail=80)
        return 0

    # --- Full deployment ---
    ensure_database(secrets)

    print("\n=== Phase 3: Runtime secrets ===")
    say(INFO, "SECRET_KEY and ADMIN_PASSWORD_HASH are generated locally on write")

    print("\n=== Phase 4: Render service ===")
    service, created = ensure_service(client, secrets)

    print("\n=== Phase 4b: Environment variables ===")
    base_url = push_env_vars(client, service, secrets)

    initial_deploy_id = created.deploy_id if created else None
    ok = deploy_and_wait(client, service, initial_deploy_id=initial_deploy_id)
    if not ok:
        say(FAIL, "Deployment did not reach 'live'. See the log above.")
        return 1

    payload = verify_public(base_url)
    verify_homepage(base_url)

    print("\n" + "=" * 68)
    print("DEPLOYMENT REPORT")
    print("=" * 68)
    print(f"  Public URL        : {base_url}")
    print(f"  Health check      : {base_url}/healthz")
    print(f"  Login             : {base_url}/auth/login")
    print(f"  Admin username    : {secrets.admin_username}")
    print(f"  Service ID        : {service.id}")
    print(f"  Plan              : {service.plan}")
    print(f"  Region            : {service.region}")
    print(f"  Repository        : {REPO}")
    print(f"  Database host     : {secrets.database_host}")
    print(f"  Database pooled   : {secrets.database_is_pooled}")
    print(f"  Newly created     : {created is not None}")
    print(f"  Health payload    : {json.dumps(payload) if payload else 'not yet responding'}")
    print("=" * 68)
    print("\nNext: run the end-to-end verification with")
    print(f"  python scripts/dev/smoke_test.py {base_url} {secrets.admin_username} <ADMIN_PASSWORD>\\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
