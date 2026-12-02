"""Diagnose a failing admin login against a deployed Linkora instance.

Prints the login page's cookie, the CSRF token length, the POST response
status, and the first part of the response body. No credentials are printed.

Run:
    python scripts/dev/diagnose_login.py https://<host> admin <password>
"""

from __future__ import annotations

import http.cookiejar
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:5000"
USERNAME = sys.argv[2] if len(sys.argv) > 2 else "admin"
PASSWORD = sys.argv[3] if len(sys.argv) > 3 else ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main() -> int:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar), NoRedirect()
    )

    print("=== GET /auth/login ===")
    response = opener.open(f"{BASE}/auth/login")
    page = response.read().decode("utf-8", "replace")
    print(f"status      : {response.status}")
    print(f"cookies     : {[c.name for c in jar]}")
    print(f"set-cookie  : {response.headers.get('Set-Cookie', '(none)')[:160]}")

    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', page)
    token = match.group(1) if match else ""
    print(f"csrf token  : {'found' if token else 'MISSING'} (len {len(token)})")
    print(f"hidden inputs: {re.findall(r'name=\"([a-z_]+)\"', page)}")

    print("\n=== POST /auth/login ===")
    body = urllib.parse.urlencode(
        {"csrf_token": token, "username": USERNAME, "password": PASSWORD}
    ).encode()
    request = urllib.request.Request(f"{BASE}/auth/login", data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    request.add_header("User-Agent", "LinkoraLoginDiag/1.0")
    request.add_header("Referer", f"{BASE}/auth/login")

    try:
        response = opener.open(request)
        status = response.status
        text = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        status = err.code
        text = err.read().decode("utf-8", "replace")

    print(f"status      : {status}")
    print(f"cookies now : {[c.name for c in jar]}")
    print(f"location    : {response.headers.get('Location') if hasattr(response, 'headers') else '-'}")

    # Surface the reason from the error page without dumping the whole document.
    flat = re.sub(r"\s+", " ", text)
    for marker in ("CSRF", "csrf", "salah", "tidak valid", "Tidak Valid", "Terlalu banyak"):
        index = flat.find(marker)
        if index != -1:
            print(f"\nmatch '{marker}': ...{flat[max(0, index - 120): index + 200]}...")
            break
    else:
        title = re.search(r"<h1[^>]*>(.*?)</h1>", flat)
        print(f"\nh1: {title.group(1) if title else '(none)'}")
        print(f"body head: {flat[:300]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
