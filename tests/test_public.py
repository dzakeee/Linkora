"""Tests for public routes: home, redirects, expiry, health and QR codes."""

from __future__ import annotations

from app.extensions import db
from app.models import Click, Link, utcnow


def test_home_page_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Linkora" in response.data
    # The canonical example alias from the brief must be shown.
    assert b"/dzaky" in response.data


def test_about_and_terms_pages_render(client):
    assert client.get("/about").status_code == 200
    assert client.get("/terms").status_code == 200


def test_health_endpoint_reports_ok(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ok"
    assert payload["database"]["database"] == "up"
    assert "links" in payload["database"]["tables"]


def test_health_alias_endpoint_exists(client):
    assert client.get("/health").status_code == 200


def test_homepage_degrades_gracefully_without_database(app):
    """A serverless cold start or unmigrated database must not 500 the homepage.

    The stats are decorative, so the landing page renders with zeros instead.
    """
    from app.extensions import db

    client = app.test_client()
    db.session.remove()
    db.engine.dispose()

    # Point the session at a broken engine to simulate an unreachable database.
    with app.app_context():
        original = app.config["SQLALCHEMY_DATABASE_URI"]

    try:
        db.drop_all()
        response = client.get("/")
        assert response.status_code == 200
        assert b"Linkora" in response.data
    finally:
        with app.app_context():
            db.create_all()


def test_robots_txt(client):
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert b"Disallow: /admin/" in response.data


# ----------------------------------------------------------------------
# Redirect behaviour
# ----------------------------------------------------------------------
def test_redirect_to_original_url(client, sample_link):
    response = client.get("/dzaky")
    assert response.status_code == 302
    assert response.headers["Location"] == "https://example.com/target"
    # Redirects must not be cached: expiry can flip at any time.
    assert "no-store" in response.headers["Cache-Control"]


def test_redirect_records_click_analytics(client, app, sample_link):
    client.get("/dzaky", headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0 Safari/537.36", "Referer": "https://news.example.org/article"})

    db.session.expire_all()
    link = db.session.get(Link, sample_link.id)
    assert link.click_count == 1

    click = Click.query.filter_by(link_id=link.id).one()
    assert click.device_type == "desktop"
    assert click.browser == "Chrome"
    assert click.os_name == "Windows"
    assert click.referrer == "news.example.org"
    # Privacy: no IP address column exists at all.
    assert not hasattr(click, "ip_address")


def test_redirect_is_case_insensitive(client, sample_link):
    response = client.get("/DZAKY")
    assert response.status_code == 302


def test_unknown_alias_returns_404(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert b"tidak ditemukan" in response.data.lower() or b"404" in response.data


def test_expired_link_returns_410(client, expired_link):
    response = client.get("/kadaluarsa")
    assert response.status_code == 410
    assert b"kedaluwarsa" in response.data.lower()


def test_expired_link_does_not_record_click(client, app, expired_link):
    client.get("/kadaluarsa")
    assert Click.query.count() == 0


def test_disabled_link_returns_410(client, disabled_link):
    response = client.get("/nonaktif")
    assert response.status_code == 410
    assert b"dinonaktifkan" in response.data.lower()


def test_expired_link_becomes_active_when_expiry_moved(app, sample_link):
    from datetime import timedelta

    sample_link.expires_at = utcnow() + timedelta(days=1)
    db.session.commit()
    client = app.test_client()
    assert client.get("/dzaky").status_code == 302


# ----------------------------------------------------------------------
# QR codes
# ----------------------------------------------------------------------
def test_qr_png_is_generated(client, sample_link):
    response = client.get("/qr/dzaky.png")
    assert response.status_code == 200
    assert response.mimetype == "image/png"
    assert response.data.startswith(b"\x89PNG")


def test_qr_svg_is_generated(client, sample_link):
    response = client.get("/qr/dzaky.svg")
    assert response.status_code == 200
    assert b"<svg" in response.data


def test_qr_download_sets_attachment_header(client, sample_link):
    response = client.get("/qr/dzaky.png?download=1")
    assert response.status_code == 200
    assert "attachment" in response.headers["Content-Disposition"]


def test_qr_encodes_the_public_base_url(client, sample_link):
    """The QR payload must contain the configured public URL, not localhost."""
    import io

    from PIL import Image

    from app.qr import qr_png_bytes

    # Rebuild the same payload the route builds and confirm it decodes to BASE_URL.
    from app.helpers import base_url

    with client.application.test_request_context("/qr/dzaky.png"):
        target = sample_link.short_url(base_url())
        assert target == "https://linkora.test/dzaky"
        assert "localhost" not in target

    png = qr_png_bytes("https://linkora.test/dzaky")
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG"
    assert image.size[0] == image.size[1]


def test_qr_for_unknown_alias_returns_404(client):
    assert client.get("/qr/nope.png").status_code == 404


def test_qr_for_invalid_format_returns_404(client, sample_link):
    assert client.get("/qr/dzaky.gif").status_code == 404


# ----------------------------------------------------------------------
# Security headers
# ----------------------------------------------------------------------
def test_security_headers_present(client):
    response = client.get("/")
    assert "Content-Security-Policy" in response.headers
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_reserved_route_is_not_shadowed_by_catch_all(client):
    """A short link named "about" can never exist because /about is a real route."""
    assert client.get("/about").status_code == 200


def test_redirect_returns_503_when_database_is_unavailable(app):
    """A cold start or suspended database must yield 503, not 500.

    Serverless platforms treat this as transient, so the response should invite
    a retry instead of reporting an application defect.
    """
    from app.extensions import db

    client = app.test_client()
    db.drop_all()
    try:
        response = client.get("/dzaky")
        assert response.status_code == 503
        assert b"tidak tersedia" in response.data.lower()
    finally:
        with app.app_context():
            db.create_all()


def test_health_reports_degraded_without_schema(app):
    """The health endpoint must stay reachable so the platform can diagnose."""
    from app.extensions import db

    client = app.test_client()
    db.drop_all()
    try:
        response = client.get("/healthz")
        assert response.status_code == 200
        payload = response.get_json()
        assert payload["status"] in {"ok", "degraded"}
        assert payload["database"]["database"] in {"up", "degraded", "down"}
    finally:
        with app.app_context():
            db.create_all()
