"""End-to-end HTTP smoke test against a running Linkora instance.

Exercises the exact flows the brief requires, over real HTTP (cookies, CSRF
tokens, redirects, QR downloads) rather than through Flask's test client.

Usage:
    python scripts/smoke_test.py http://127.0.0.1:8099 admin 'password'
"""

from __future__ import annotations

import http.cookiejar
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8099"
USERNAME = sys.argv[2] if len(sys.argv) > 2 else "admin"
PASSWORD = sys.argv[3] if len(sys.argv) > 3 else "LocalVerify!2026"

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
        """
        url = path if path.startswith("http") else self.base + path
        body = urllib.parse.urlencode(data).encode() if data else None
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("User-Agent", "LinkoraSmokeTest/1.0")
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
    status, _, body = client.get("/admin/links/new")
    token = client.csrf(body)
    check("create form renders", status == 200 and bool(token))

    alias = "smoke-test-link"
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
    check("create link -> redirect", status == 302, f"got {status}")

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
    check("duplicate message shown", "sudah digunakan" in body.decode(errors="ignore"))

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
    check("custom 404 page rendered", b"tidak ditemukan" in body.lower())

    print("\n[13] Click analytics increments")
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
    status, _, body = client.get("/admin/links?q=smoke-test")
    check("search finds the link", status == 200 and alias.encode() in body)
    status, _, body = client.get("/admin/links?q=zzz-no-match-zzz")
    check("search with no match shows empty state", b"Tidak ada link ditemukan" in body)
    status, _, body = client.get("/admin/links?status=active&sort=clicks")
    check("status+sort filter works", status == 200)

    print("\n[16] Expiration")
    status, _, body = client.get("/admin/links/new")
    token = client.csrf(body)
    status, headers, _ = client.post(
        "/admin/links/new",
        {
            "csrf_token": token,
            "alias": "smoke-expired",
            "original_url": "https://example.com/expiring",
            "expires_at": "1",
        },
    )
    check("create link with relative expiry -> redirect", status == 302, f"got {status}")

    # Force it into the past directly, then confirm the public route reports 410.
    import sqlite3

    db_path = "instance/linkora-dev.db"
    try:
        connection = sqlite3.connect(db_path)
        connection.execute(
            "UPDATE links SET expires_at = ? WHERE alias = ?",
            ("2000-01-01 00:00:00.000000", "smoke-expired"),
        )
        connection.commit()
        connection.close()
        status, _, body = client.get("/smoke-expired")
        check("expired link -> 410", status == 410, f"got {status}")
        check("expired page rendered", b"kedaluwarsa" in body.lower())
    except Exception as exc:
        check("expired link -> 410", False, f"setup failed: {exc}")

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
        check("detail shows breakdown", b"Rincian Analitik" in body)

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
