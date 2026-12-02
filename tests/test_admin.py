"""Tests for administrator link CRUD, search/filter, analytics and settings."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models import Click, Link, utcnow
from tests.conftest import ADMIN_PASSWORD


# ----------------------------------------------------------------------
# Dashboard
# ----------------------------------------------------------------------
def test_dashboard_renders_with_stats(admin_client, sample_link):
    response = admin_client.get("/admin/")
    assert response.status_code == 200
    assert b"Dashboard" in response.data
    assert b"/dzaky" in response.data


def test_dashboard_handles_empty_database(admin_client):
    response = admin_client.get("/admin/")
    assert response.status_code == 200


# ----------------------------------------------------------------------
# Create
# ----------------------------------------------------------------------
def test_create_link_with_custom_alias(admin_client, app):
    response = admin_client.post(
        "/admin/links/new",
        data={
            "alias": "promo2026",
            "original_url": "https://example.com/campaign",
            "title": "Promo 2026",
            "expires_at": "",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200

    link = Link.query.filter_by(alias="promo2026").one()
    assert link.original_url == "https://example.com/campaign"
    assert link.title == "Promo 2026"
    assert link.expires_at is None
    assert link.click_count == 0


def test_create_link_requires_custom_alias(admin_client):
    """Linkora never auto-generates an alias; an empty alias must fail."""
    response = admin_client.post(
        "/admin/links/new",
        data={"alias": "", "original_url": "https://example.com/x"},
    )
    assert response.status_code == 400
    assert Link.query.count() == 0


def test_create_link_rejects_duplicate_alias(admin_client, sample_link):
    response = admin_client.post(
        "/admin/links/new",
        data={"alias": "dzaky", "original_url": "https://example.com/other"},
    )
    assert response.status_code == 400
    assert b"sudah digunakan" in response.data
    assert Link.query.count() == 1


def test_duplicate_alias_check_is_case_insensitive(admin_client, sample_link):
    response = admin_client.post(
        "/admin/links/new",
        data={"alias": "DZAKY", "original_url": "https://example.com/other"},
    )
    assert response.status_code == 400
    assert Link.query.count() == 1


def test_create_link_rejects_reserved_alias(admin_client):
    response = admin_client.post(
        "/admin/links/new",
        data={"alias": "admin", "original_url": "https://example.com/x"},
    )
    assert response.status_code == 400
    assert Link.query.count() == 0


def test_create_link_rejects_invalid_url(admin_client):
    response = admin_client.post(
        "/admin/links/new",
        data={"alias": "mysite", "original_url": "javascript:alert(1)"},
    )
    assert response.status_code == 400
    assert Link.query.count() == 0


def test_create_link_rejects_self_referencing_url(admin_client):
    """Pointing a short link at Linkora itself would create a redirect loop."""
    response = admin_client.post(
        "/admin/links/new",
        data={"alias": "loop", "original_url": "https://linkora.test/loop"},
    )
    assert response.status_code == 400
    assert Link.query.count() == 0


def test_create_link_with_relative_expiry_days(admin_client):
    response = admin_client.post(
        "/admin/links/new",
        data={
            "alias": "seven",
            "original_url": "https://example.com/week",
            "expires_at": "7",
        },
    )
    assert response.status_code == 302
    link = Link.query.filter_by(alias="seven").one()
    assert link.expires_at is not None
    assert 6 <= link.days_remaining <= 7


def test_create_link_with_absolute_datetime(admin_client):
    future = (datetime.now(timezone.utc) + timedelta(days=10)).strftime("%Y-%m-%dT%H:%M")
    response = admin_client.post(
        "/admin/links/new",
        data={
            "alias": "absolute",
            "original_url": "https://example.com/abs",
            "expires_at": future,
        },
    )
    assert response.status_code == 302
    assert Link.query.filter_by(alias="absolute").one().expires_at is not None


def test_create_link_rejects_past_expiry(admin_client):
    past = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    response = admin_client.post(
        "/admin/links/new",
        data={
            "alias": "pastlink",
            "original_url": "https://example.com/past",
            "expires_at": past,
        },
    )
    assert response.status_code == 400
    assert Link.query.count() == 0


def test_create_link_accepts_bare_domain(admin_client):
    response = admin_client.post(
        "/admin/links/new",
        data={"alias": "bare", "original_url": "example.org/page"},
    )
    assert response.status_code == 302
    assert Link.query.filter_by(alias="bare").one().original_url == "https://example.org/page"


# ----------------------------------------------------------------------
# Edit / toggle / delete
# ----------------------------------------------------------------------
def test_edit_link_updates_fields(admin_client, sample_link):
    response = admin_client.post(
        f"/admin/links/{sample_link.id}/edit",
        data={
            "alias": "dzaky-baru",
            "original_url": "https://example.com/updated",
            "title": "Diperbarui",
            "expires_at": "",
        },
    )
    assert response.status_code == 302

    db.session.expire_all()
    link = db.session.get(Link, sample_link.id)
    assert link.alias == "dzaky-baru"
    assert link.original_url == "https://example.com/updated"
    assert link.title == "Diperbarui"


def test_edit_link_can_keep_its_own_alias(admin_client, sample_link):
    """Uniqueness check must exclude the link being edited."""
    response = admin_client.post(
        f"/admin/links/{sample_link.id}/edit",
        data={
            "alias": "dzaky",
            "original_url": "https://example.com/changed",
            "title": "",
            "expires_at": "",
        },
    )
    assert response.status_code == 302
    db.session.expire_all()
    assert db.session.get(Link, sample_link.id).original_url == "https://example.com/changed"


def test_edit_link_rejects_alias_taken_by_another(admin_client, sample_link, app):
    other = Link(alias="taken", original_url="https://example.com/other")
    db.session.add(other)
    db.session.commit()

    response = admin_client.post(
        f"/admin/links/{sample_link.id}/edit",
        data={"alias": "taken", "original_url": "https://example.com/x"},
    )
    assert response.status_code == 400


def test_edit_link_can_clear_expiry(admin_client, app):
    link = Link(
        alias="clearme",
        original_url="https://example.com/x",
        expires_at=utcnow() + timedelta(days=5),
    )
    db.session.add(link)
    db.session.commit()

    response = admin_client.post(
        f"/admin/links/{link.id}/edit",
        data={"alias": "clearme", "original_url": "https://example.com/x", "expires_at": ""},
    )
    assert response.status_code == 302
    db.session.expire_all()
    assert db.session.get(Link, link.id).expires_at is None


def test_toggle_link_disables_and_reenables(admin_client, sample_link):
    admin_client.post(f"/admin/links/{sample_link.id}/toggle")
    db.session.expire_all()
    assert db.session.get(Link, sample_link.id).is_active is False

    admin_client.post(f"/admin/links/{sample_link.id}/toggle")
    db.session.expire_all()
    assert db.session.get(Link, sample_link.id).is_active is True


def test_delete_link_cascades_clicks(admin_client, app, sample_link):
    db.session.add(Click(link_id=sample_link.id))
    db.session.add(Click(link_id=sample_link.id))
    db.session.commit()
    assert Click.query.count() == 2

    response = admin_client.post(f"/admin/links/{sample_link.id}/delete", follow_redirects=True)
    assert response.status_code == 200
    assert Link.query.count() == 0
    assert Click.query.count() == 0


def test_delete_unknown_link_returns_404(admin_client):
    assert admin_client.post("/admin/links/9999/delete").status_code == 404


def test_toggle_requires_post(admin_client, sample_link):
    assert admin_client.get(f"/admin/links/{sample_link.id}/toggle").status_code == 405


# ----------------------------------------------------------------------
# Search & filtering
# ----------------------------------------------------------------------
def test_search_filters_by_alias(admin_client, app):
    for alias in ("alpha", "beta", "gamma"):
        db.session.add(Link(alias=alias, original_url=f"https://example.com/{alias}"))
    db.session.commit()

    response = admin_client.get("/admin/links?q=alp")
    assert response.status_code == 200
    assert b"/alpha" in response.data
    assert b"/beta" not in response.data


def test_search_filters_by_original_url(admin_client, app):
    db.session.add(Link(alias="onetwo", original_url="https://special-domain.example/thing"))
    db.session.add(Link(alias="other", original_url="https://example.com/plain"))
    db.session.commit()

    response = admin_client.get("/admin/links?q=special-domain")
    assert b"/onetwo" in response.data
    assert b"/other" not in response.data


def test_filter_by_status_expired(admin_client, expired_link, sample_link):
    response = admin_client.get("/admin/links?status=expired")
    assert response.status_code == 200
    assert b"/kadaluarsa" in response.data
    assert b"/dzaky" not in response.data


def test_filter_by_status_active(admin_client, expired_link, sample_link):
    response = admin_client.get("/admin/links?status=active")
    assert b"/dzaky" in response.data
    assert b"/kadaluarsa" not in response.data


def test_filter_by_status_disabled(admin_client, disabled_link, sample_link):
    response = admin_client.get("/admin/links?status=disabled")
    assert b"/nonaktif" in response.data
    assert b"/dzaky" not in response.data


def test_sort_by_clicks(admin_client, app):
    low = Link(alias="lowclicks", original_url="https://example.com/a", click_count=1)
    high = Link(alias="highclicks", original_url="https://example.com/b", click_count=99)
    db.session.add_all([low, high])
    db.session.commit()

    body = admin_client.get("/admin/links?sort=clicks").data.decode()
    assert body.index("/highclicks") < body.index("/lowclicks")


def test_pagination(admin_client, app):
    for i in range(20):
        db.session.add(
            Link(alias=f"page{i:03d}", original_url=f"https://example.com/{i}")
        )
    db.session.commit()

    first = admin_client.get("/admin/links?page=1")
    second = admin_client.get("/admin/links?page=2")
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.data != second.data


# ----------------------------------------------------------------------
# Analytics
# ----------------------------------------------------------------------
def test_link_detail_shows_analytics(admin_client, sample_link, app):
    for _ in range(3):
        db.session.add(
            Click(
                link_id=sample_link.id,
                device_type="desktop",
                browser="Chrome",
                os_name="Windows",
                referrer="google.com",
            )
        )
    db.session.commit()

    response = admin_client.get(f"/admin/links/{sample_link.id}")
    assert response.status_code == 200
    assert b"Chrome" in response.data
    assert b"google.com" in response.data


def test_api_stats_returns_series(admin_client, sample_link, app):
    db.session.add(Click(link_id=sample_link.id, device_type="mobile"))
    db.session.commit()

    payload = admin_client.get("/admin/api/stats").get_json()
    assert payload["ok"] is True
    assert len(payload["series"]["labels"]) == 30
    assert len(payload["series"]["values"]) == 30
    assert sum(payload["series"]["values"]) == 1
    assert payload["device"] == {"mobile": 1}


def test_api_links_returns_short_urls(admin_client, sample_link):
    payload = admin_client.get("/admin/api/links").get_json()
    assert payload["ok"] is True
    assert payload["items"][0]["alias"] == "dzaky"
    assert payload["items"][0]["short_url"] == "https://linkora.test/dzaky"
    assert "localhost" not in payload["items"][0]["short_url"]


def test_api_check_alias_availability(admin_client, sample_link):
    available = admin_client.get("/admin/api/check-alias?alias=brandnew").get_json()
    assert available["available"] is True

    taken = admin_client.get("/admin/api/check-alias?alias=dzaky").get_json()
    assert taken["available"] is False

    reserved = admin_client.get("/admin/api/check-alias?alias=admin").get_json()
    assert reserved["available"] is False

    invalid = admin_client.get("/admin/api/check-alias?alias=-bad-").get_json()
    assert invalid["available"] is False


def test_api_check_alias_excludes_self(admin_client, sample_link):
    payload = admin_client.get(
        f"/admin/api/check-alias?alias=dzaky&exclude_id={sample_link.id}"
    ).get_json()
    assert payload["available"] is True


# ----------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------
def test_settings_page_renders(admin_client):
    response = admin_client.get("/admin/settings")
    assert response.status_code == 200
    assert b"Pengaturan" in response.data


def test_settings_never_leak_secrets(admin_client, app):
    response = admin_client.get("/admin/settings")
    body = response.data.decode()
    assert "test-secret-key" not in body
    assert ADMIN_PASSWORD not in body


def test_settings_saves_values(admin_client, app):
    response = admin_client.post(
        "/admin/settings",
        data={
            "site_title": "Linkora Saya",
            "site_tagline": "Tagline baru",
            "default_expiry_days": "14",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200

    from app.models import Setting

    assert Setting.get("site_title") == "Linkora Saya"
    assert Setting.get("default_expiry_days") == "14"


def test_settings_rejects_invalid_expiry(admin_client):
    response = admin_client.post(
        "/admin/settings",
        data={"site_title": "X", "site_tagline": "Y", "default_expiry_days": "-5"},
    )
    assert response.status_code == 302  # redirected back with a flash error


# ----------------------------------------------------------------------
# Bootstrap / idempotency
# ----------------------------------------------------------------------
def test_init_database_is_idempotent(app):
    from app.bootstrap import init_database

    db.session.add(Link(alias="keepme", original_url="https://example.com/keep"))
    db.session.commit()

    first = init_database(run_migrations=False)
    second = init_database(run_migrations=False)

    assert first.created == []
    assert second.created == []
    # Data survives repeated initialisation.
    assert Link.query.filter_by(alias="keepme").count() == 1


# ----------------------------------------------------------------------
# Query parameter validation (regression: ?page=abc used to raise a 500)
# ----------------------------------------------------------------------
def test_links_rejects_non_numeric_page(admin_client):
    response = admin_client.get("/admin/links?page=abc")
    assert response.status_code == 400
    assert b"500" not in response.data[:200]


def test_links_rejects_float_page(admin_client):
    assert admin_client.get("/admin/links?page=1.5").status_code == 400


def test_links_rejects_injection_in_page(admin_client):
    assert admin_client.get("/admin/links?page=1%20OR%201=1").status_code == 400


def test_links_clamps_page_zero_to_first_page(admin_client):
    response = admin_client.get("/admin/links?page=0")
    assert response.status_code == 200


def test_links_clamps_negative_page(admin_client):
    assert admin_client.get("/admin/links?page=-3").status_code == 200


def test_api_links_rejects_non_numeric_limit(admin_client):
    response = admin_client.get("/admin/api/links?limit=abc")
    assert response.status_code == 400
    assert response.get_json()["ok"] is False


def test_api_links_clamps_limit_to_the_maximum(admin_client, app):
    for index in range(5):
        db.session.add(Link(alias=f"batas{index}", original_url="https://example.com/x"))
    db.session.commit()

    response = admin_client.get("/admin/api/links?limit=99999")
    assert response.status_code == 200
    assert len(response.get_json()["items"]) <= 200


def test_api_stats_rejects_non_numeric_limit(admin_client):
    # /admin/api/stats takes no pagination, but an unknown junk param is ignored
    # rather than crashing.
    assert admin_client.get("/admin/api/stats?limit=abc").status_code == 200


# ----------------------------------------------------------------------
# Safe redirects (regression: toggle honoured a raw Referer header)
# ----------------------------------------------------------------------
def test_toggle_ignores_external_referrer(admin_client, sample_link):
    response = admin_client.post(
        f"/admin/links/{sample_link.id}/toggle",
        headers={"Referer": "https://evil.example.com/steal"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/links")
    assert "evil.example.com" not in response.headers["Location"]


def test_toggle_ignores_protocol_relative_referrer(admin_client, sample_link):
    response = admin_client.post(
        f"/admin/links/{sample_link.id}/toggle",
        headers={"Referer": "//evil.example.com/admin"},
    )
    assert "evil.example.com" not in response.headers["Location"]


def test_toggle_keeps_same_origin_referrer(admin_client, sample_link):
    response = admin_client.post(
        f"/admin/links/{sample_link.id}/toggle",
        headers={"Referer": "https://linkora.test/admin/links?status=active"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/links?status=active")


def test_toggle_falls_back_without_referrer(admin_client, sample_link):
    response = admin_client.post(f"/admin/links/{sample_link.id}/toggle")
    assert response.headers["Location"].endswith("/admin/links")


# ----------------------------------------------------------------------
# Analytics aggregation
# ----------------------------------------------------------------------
def test_api_stats_aggregates_every_click_in_the_window(admin_client, app):
    link = Link(alias="agregasi", original_url="https://example.com/a")
    db.session.add(link)
    db.session.flush()
    # More rows than any single page would load.
    for _ in range(60):
        db.session.add(Click(link_id=link.id, device_type="desktop", browser="Chrome"))
    for _ in range(40):
        db.session.add(Click(link_id=link.id, device_type="mobile", browser="Safari"))
    db.session.commit()

    payload = admin_client.get("/admin/api/stats").get_json()

    assert payload["device"] == {"desktop": 60, "mobile": 40}
    assert payload["browser"] == {"Chrome": 60, "Safari": 40}
    assert sum(payload["series"]["values"]) == 100
    assert len(payload["series"]["labels"]) == 30


def test_link_detail_breakdown_covers_more_than_the_visible_table(admin_client, app):
    link = Link(alias="rinci", original_url="https://example.com/b")
    db.session.add(link)
    db.session.flush()
    for index in range(70):
        db.session.add(
            Click(
                link_id=link.id,
                device_type="desktop" if index % 2 else "mobile",
                browser="Chrome",
                os_name="Windows",
            )
        )
    db.session.commit()

    response = admin_client.get(f"/admin/links/{link.id}")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    # The SQL aggregation reports all 70 clicks even though the table shows 50.
    assert "70" in html


# ----------------------------------------------------------------------
# Template context (regression: admin_logged_in was never provided)
# ----------------------------------------------------------------------
def test_admin_navigation_shows_the_logged_in_menu(admin_client):
    html = admin_client.get("/admin/").get_data(as_text=True)
    assert "Logout" in html
    assert "Kelola Link" in html
    assert "Login Admin" not in html


def test_anonymous_navigation_offers_login(client):
    html = client.get("/").get_data(as_text=True)
    assert "Login Admin" in html
    assert "Logout" not in html
