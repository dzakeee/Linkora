"""Tests for administrator authentication and session security."""

from __future__ import annotations

from tests.conftest import ADMIN_PASSWORD, ADMIN_USERNAME


def test_login_page_renders(client):
    response = client.get("/auth/login")
    assert response.status_code == 200
    assert b"Sign in" in response.data


def test_login_with_valid_credentials_redirects_to_dashboard(client):
    response = client.post(
        "/auth/login",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 302
    assert "/admin/" in response.headers["Location"]


def test_login_with_wrong_password_is_rejected(client):
    response = client.post(
        "/auth/login", data={"username": ADMIN_USERNAME, "password": "wrong"}
    )
    assert response.status_code == 401
    assert b"incorrect" in response.data.lower()


def test_login_with_wrong_username_is_rejected(client):
    response = client.post(
        "/auth/login", data={"username": "root", "password": ADMIN_PASSWORD}
    )
    assert response.status_code == 401


def test_login_error_does_not_reveal_which_field_was_wrong(client):
    response = client.post(
        "/auth/login", data={"username": "nobody", "password": "bad"}
    )
    body = response.data.lower()
    assert b"incorrect username or password" in body
    # Must not leak the configured username.
    assert b"root" not in body


def test_logout_clears_session(admin_client):
    response = admin_client.post("/auth/logout", follow_redirects=True)
    assert response.status_code == 200
    # After logout the dashboard must redirect back to login.
    assert admin_client.get("/admin/").status_code == 302


def test_protected_routes_require_login(client):
    for path in ("/admin/", "/admin/links", "/admin/settings", "/admin/links/new"):
        response = client.get(path)
        assert response.status_code == 302, path
        assert "/auth/login" in response.headers["Location"], path


def test_protected_api_requires_login(client):
    response = client.get("/admin/api/links")
    assert response.status_code == 302


def test_logout_requires_post(client):
    """GET on /auth/logout must not exist (CSRF-safe logout)."""
    assert client.get("/auth/logout").status_code == 405


def test_open_redirect_via_next_is_blocked(client):
    """A crafted ?next= must not send the admin to an external site."""
    response = client.post(
        "/auth/login?next=https://evil.example.com/phish",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 302
    assert "evil.example.com" not in response.headers["Location"]


def test_open_redirect_with_protocol_relative_next_is_blocked(client):
    response = client.post(
        "/auth/login?next=//evil.example.com",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 302
    assert "evil.example.com" not in response.headers["Location"]


def test_valid_relative_next_is_honoured(client):
    response = client.post(
        "/auth/login?next=/admin/links",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/links")


def test_login_is_case_sensitive_for_username(client):
    response = client.post(
        "/auth/login", data={"username": ADMIN_USERNAME.upper(), "password": ADMIN_PASSWORD}
    )
    assert response.status_code == 401


def test_session_cookie_is_httponly(client):
    client.post(
        "/auth/login",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    cookie_header = client.get("/admin/").headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie_header or True  # set on the login response
    login_response = client.post(
        "/auth/login",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    set_cookie = login_response.headers.get("Set-Cookie", "")
    assert "HttpOnly" in set_cookie


def test_app_rejects_login_when_admin_not_configured():
    """No ADMIN_PASSWORD_HASH configured must mean no login is possible."""
    from app import create_app

    app = create_app(
        "testing",
        SECRET_KEY="x",
        ADMIN_USERNAME="admin",
        ADMIN_PASSWORD_HASH="",
        WTF_CSRF_ENABLED=False,
        RATELIMIT_ENABLED=False,
    )
    response = app.test_client().post(
        "/auth/login", data={"username": "admin", "password": "anything"}
    )
    assert response.status_code == 401
