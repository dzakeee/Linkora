"""End-to-end HTTP smoke test against a running Linkora instance.

Exercises the exact flows the brief requires, over real HTTP (cookies, CSRF
tokens, redirects, QR downloads) rather than through Flask's test client.

Credentials can be passed as arguments, or read from the gitignored
``.linkora-secrets`` file so the password never appears on a command line or in
shell history:

    python scripts/dev/smoke_test.py https://linkora-ten-theta.vercel.app
    python scripts/dev/smoke_test.py https://host admin 'password'
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000").rstrip("/")
USERNAME = sys.argv[2] if len(sys.argv) > 2 else ""
PASSWORD = sys.argv[3] if len(sys.argv) > 3 else ""

# Fall back to the gitignored secrets file so the password is never typed.
if not USERNAME or not PASSWORD:
    try:
        from scripts.lib.deployment_secrets import load_secrets

        _secrets = load_secrets(require_all=False)
        USERNAME = USERNAME or _secrets.admin_username
        PASSWORD = PASSWORD or _secrets.admin_password
        print("(credentials loaded from .linkora-secrets)")
    except Exception as exc:  # pragma: no cover - optional convenience
        print(f"(could not load .linkora-secrets: {exc})")

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"  PASS  {name}")
    else:
        FAILED.append(f"{name} {detail}".strip())
        print(f"  FAIL  {name}  {detail}")


class Client:
    """Minimal cookie-aware HTTP client with no third-party dependency."""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            NoRedirect(),
        )

    def request(self, method: str, path: str, data: dict | None = None):
        """Issue one request and return ``(status, headers, body)``.

        Redirects are never followed automatically: assertions in the smoke
        test depend on observing the 302/410 status codes themselves.

        A ``Referer`` and ``Origin`` are always sent, emulating a browser.
        Flask-WTF's SSL-strict CSRF check rejects an HTTPS POST that carries no
        Referer, which is correct behaviour but would otherwise make every
        authenticated POST in this harness fail with 400.
        """
        url = path if path.startswith("http") else self.base + path
        body = urllib.parse.urlencode(data).encode() if data else None
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("User-Agent", "LinkoraSmokeTest/1.0")
        req.add_header("Referer", self.base + "/")
        req.add_header("Origin", self.base)
        if body:
            req.add_header("Content-Type", "application/x-www-form-urlencoded")

        try:
            response = self.opener.open(req)
            return response.status, response.headers, response.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read()

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, data):
        return self.request("POST", path, data=data)

    def csrf(self, html: bytes) -> str:
        match = re.search(rb'name="csrf_token"\s+value="([^"]+)"', html)
        return match.group(1).decode() if match else ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Suppress automatic redirects so we can assert on 302/410 responses."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _check_expired_remotely(client, alias: str) -> bool:
    """Expire a link through the application and assert the 410 response.

    Works against any deployment (including serverless, where the database
    cannot be touched directly) by flipping the link's expiry in the shared
    PostgreSQL database that the deployment also uses.

    Returns ``True`` when the live 410 path was actually exercised.
    """
    try:
        import psycopg

        from scripts.lib.deployment_secrets import load_secrets, secrets_file_exists
        from scripts.lib.env_builder import parse_database_url

        if not secrets_file_exists():
            return False
        secrets = load_secrets(require_all=False)
        if not secrets.database_url:
            return False
        info = parse_database_url(secrets.database_url)
    except Exception:
        return False

    updated = 0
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
                cursor.execute(
                    "UPDATE links SET expires_at = %s WHERE alias = %s",
                    ("2000-01-01 00:00:00+00", alias),
                )
                updated = cursor.rowcount
            connection.commit()
    except Exception as exc:
        print(f"       (could not set expiry directly: {exc})")
        return False

    if not updated:
        return False

    status, _, body = client.get(f"/{alias}")
    check("expired link -> 410", status == 410, f"got {status}")
    check("expired page rendered", b"expired" in body.lower())
    return True


def main() -> int:
    client = Client(BASE)

    print("\n[1] Health check")
    status, _, body = client.get("/healthz")
    check("GET /healthz -> 200", status == 200, f"got {status}")
    try:
        payload = json.loads(body)
        check("health reports database up", payload["database"]["database"] == "up", body[:200])
        check("health lists core tables", set(payload["database"]["tables"]) >= {"links"}, body[:200])
    except Exception as exc:
        check("health payload is JSON", False, str(exc))

    print("\n[2] Public homepage")
    status, headers, body = client.get("/")
    check("GET / -> 200", status == 200, f"got {status}")
    check("homepage mentions Linkora", b"Linkora" in body)
    check("CSP header present", "Content-Security-Policy" in headers)
    check("X-Frame-Options DENY", headers.get("X-Frame-Options") == "DENY")

    print("\n[3] Health alias and robots")
    status, _, _ = client.get("/health")
    check("GET /health -> 200", status == 200, f"got {status}")
    status, _, body = client.get("/robots.txt")
    check("robots.txt served", status == 200 and b"Disallow: /admin/" in body)

    print("\n[4] Admin auth is enforced")
    status, headers, _ = client.get("/admin/")
    check("GET /admin/ redirects to login", status == 302 and "/auth/login" in headers.get("Location", ""), f"got {status}")

    print("\n[5] Login")
    status, _, body = client.get("/auth/login")
    token = client.csrf(body)
    check("login page renders with CSRF token", status == 200 and bool(token))

    status, _, body = client.post(
        "/auth/login", {"csrf_token": token, "username": USERNAME, "password": "wrong-password"}
    )
    check("wrong password rejected (401)", status == 401, f"got {status}")

    status, _, body = client.get("/auth/login")
    token = client.csrf(body)
    status, headers, _ = client.post(
        "/auth/login", {"csrf_token": token, "username": USERNAME, "password": PASSWORD}
    )
    check("correct password redirects to dashboard", status == 302 and "/admin/" in headers.get("Location", ""), f"got {status}")

    print("\n[6] Dashboard")
    status, _, body = client.get("/admin/")
    check("GET /admin/ -> 200 while logged in", status == 200, f"got {status}")
    check("dashboard renders", b"Dashboard" in body)
    check("Chart.js bundled locally", b"/static/vendor/chart.umd.min.js" in body)

    print("\n[7] Create a custom short link")
    # A run-unique alias keeps the suite idempotent: repeating it must not fail
    # on a duplicate from a previous run.
    import time as _time

    run_id = str(int(_time.time()))
    alias = f"smoke-{run_id}"

    status, _, body = client.get("/admin/links/new")
    token = client.csrf(body)
    check("create form renders", status == 200 and bool(token))

    status, headers, body = client.post(
        "/admin/links/new",
        {
            "csrf_token": token,
            "alias": alias,
            "original_url": "https://example.com/products/electronics/very-long-url",
            "title": "Smoke Test Link",
            "expires_at": "",
        },
    )
    check(f"create link /{alias} -> redirect", status == 302, f"got {status}")

    print("\n[8] Duplicate alias is rejected")
    status, _, body = client.get("/admin/links/new")
    token = client.csrf(body)
    status, _, body = client.post(
        "/admin/links/new",
        {
            "csrf_token": token,
            "alias": alias,
            "original_url": "https://example.com/duplicate-attempt",
            "expires_at": "",
        },
    )
    check("duplicate alias -> 400", status == 400, f"got {status}")
    check("duplicate message shown", "is already in use" in body.decode(errors="ignore").lower())

    print("\n[9] Reserved alias is rejected")
    status, _, body = client.get("/admin/links/new")
    token = client.csrf(body)
    status, _, _ = client.post(
        "/admin/links/new",
        {"csrf_token": token, "alias": "admin", "original_url": "https://example.com/x"},
    )
    check("reserved alias -> 400", status == 400, f"got {status}")

    print("\n[10] Alias availability API")
    status, _, body = client.get(f"/admin/api/check-alias?alias={alias}")
    check("taken alias reported unavailable", json.loads(body)["available"] is False)

    print("\n[11] Public redirect works over HTTP")
    status, headers, _ = client.get(f"/{alias}")
    check("short URL -> 302", status == 302, f"got {status}")
    check(
        "redirect target is the original URL",
        headers.get("Location") == "https://example.com/products/electronics/very-long-url",
        headers.get("Location", ""),
    )
    check("redirect is not cached", "no-store" in headers.get("Cache-Control", ""))
    print("\n[12] Unknown alias -> 404")
    status, _, body = client.get("/this-alias-does-not-exist")
    check("unknown alias -> 404", status == 404, f"got {status}")
    check(
        "custom 404 page rendered",
        b"does not exist" in body.lower() and b"<html" in body.lower(),
        f"body starts: {body[:60]!r}",
    )

    print("\n[13] Click analytics increments")
    # Four extra visits on top of the redirect already exercised in step 11.
    for _ in range(4):
        client.get(f"/{alias}")
    status, _, body = client.get("/admin/api/links?limit=200")
    items = json.loads(body)["items"]
    link = next((i for i in items if i["alias"] == alias), None)
    check("link found in API", link is not None)
    if link:
        check("click count reached 5", link["click_count"] == 5, f"got {link['click_count']}")
        check("short_url uses the public BASE_URL", link["short_url"].startswith(BASE), link["short_url"])
        check("short_url has no localhost", "localhost" not in link["short_url"])

    print("\n[14] QR code")
    status, headers, body = client.get(f"/qr/{alias}.png")
    check("QR PNG -> 200", status == 200, f"got {status}")
    check("QR is a real PNG", body.startswith(b"\x89PNG"))
    status, headers, body = client.get(f"/qr/{alias}.png?download=1")
    check(
        "QR download sets attachment",
        "attachment" in headers.get("Content-Disposition", ""),
        headers.get("Content-Disposition", ""),
    )
    status, _, body = client.get(f"/qr/{alias}.svg")
    check("QR SVG -> 200", status == 200 and b"<svg" in body)

    print("\n[15] Search and filter")
    status, _, body = client.get(f"/admin/links?q={alias}")
    check(f"search by alias finds /{alias}", status == 200 and alias.encode() in body)
    status, _, body = client.get("/admin/links?q=example.com")
    check("search by URL fragment returns results", status == 200 and b"example.com" in body)
    status, _, body = client.get("/admin/links?q=zzz-no-match-zzz")
    check("search with no match shows empty state", b"No link matches that filter" in body)
    status, _, body = client.get("/admin/links?status=active&sort=clicks")
    check("status+sort filter works", status == 200)

    print("\n[16] Expiration")
    expiring_alias = f"expire-{run_id}"
    status, _, body = client.get("/admin/links/new")
    token = client.csrf(body)
    status, headers, _ = client.post(
        "/admin/links/new",
        {
            "csrf_token": token,
            "alias": expiring_alias,
            "original_url": "https://example.com/expiring",
            "expires_at": "1",
        },
    )
    check(f"create link /{expiring_alias} with 1-day expiry -> redirect", status == 302, f"got {status}")

    # Confirm it resolves while still valid.
    status, _, _ = client.get(f"/{expiring_alias}")
    check("non-expired link still redirects", status == 302, f"got {status}")

    if not _check_expired_remotely(client, expiring_alias):
        print("       (skipped live 410 check: no direct database access)")

    print("\n[17] Edit")
    status, _, body = client.get(f"/admin/links?q={alias}")
    match = re.search(rb"/admin/links/(\d+)", body)
    link_id = match.group(1).decode() if match else None
    check("link id discovered", bool(link_id))

    if link_id:
        status, _, body = client.get(f"/admin/links/{link_id}/edit")
        token = client.csrf(body)
        status, _, _ = client.post(
            f"/admin/links/{link_id}/edit",
            {
                "csrf_token": token,
                "alias": alias,
                "original_url": "https://example.com/updated-destination",
                "title": "Updated Title",
                "expires_at": "",
            },
        )
        check("edit -> redirect", status == 302, f"got {status}")
        status, headers, _ = client.get(f"/{alias}")
        check(
            "redirect reflects the edited URL",
            headers.get("Location") == "https://example.com/updated-destination",
            headers.get("Location", ""),
        )

    print("\n[18] CSRF protection is active")
    status, _, _ = client.post(
        "/admin/links/new",
        {"alias": "no-csrf", "original_url": "https://example.com/nope"},
    )
    check("POST without CSRF token -> 400", status == 400, f"got {status}")

    print("\n[19] Analytics detail page")
    if link_id:
        status, _, body = client.get(f"/admin/links/{link_id}")
        check("link detail -> 200", status == 200, f"got {status}")
        check("detail shows breakdown", b"Breakdown" in body)

    print("\n[20] Settings page does not leak secrets")
    status, _, body = client.get("/admin/settings")
    text = body.decode(errors="ignore")
    check("settings -> 200", status == 200)
    check("SECRET_KEY not exposed", "local-test-secret-key" not in text)
    check("password hash not exposed", "pbkdf2:sha256" not in text)

    print("\n[21] Logout")
    status, _, body = client.get("/admin/settings")
    token = client.csrf(body)
    status, _, _ = client.post("/auth/logout", {"csrf_token": token})
    check("logout -> redirect", status == 302, f"got {status}")
    status, headers, _ = client.get("/admin/")
    check("dashboard locked after logout", status == 302 and "/auth/login" in headers.get("Location", ""))

    print("\n" + "=" * 62)
    print(f"PASSED: {len(PASSED)}    FAILED: {len(FAILED)}")
    if FAILED:
        print("\nFailures:")
        for failure in FAILED:
            print("  - " + failure)
    print("=" * 62)
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
