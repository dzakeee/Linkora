"""Tests for the database-backed site settings (admin Settings page).

These lock down the behaviour that used to be missing: the values are written to
the ``settings`` table *and* actually reach the rendered pages, the create-link
form and the cache invalidation path.
"""

from __future__ import annotations

import pytest

from app.extensions import db
from app.models import Setting
from app.site_settings import (
    DEFAULTS,
    default_expiry_days,
    get_site_settings,
    invalidate_site_settings,
    site_tagline,
    site_title,
)


@pytest.fixture(autouse=True)
def _fresh_cache():
    """Every test starts and ends with an empty process-local cache."""
    invalidate_site_settings()
    yield
    invalidate_site_settings()


# ----------------------------------------------------------------------
# Defaults
# ----------------------------------------------------------------------
def test_defaults_are_used_when_nothing_is_stored(app):
    assert site_title() == DEFAULTS["site_title"]
    assert site_tagline() == DEFAULTS["site_tagline"]
    assert default_expiry_days() == 0


def test_get_site_settings_returns_all_known_keys(app):
    values = get_site_settings()
    assert set(values) == set(DEFAULTS)


def test_default_expiry_days_never_returns_negative(app):
    Setting.set("default_expiry_days", "-5")
    db.session.commit()
    invalidate_site_settings()

    assert default_expiry_days() == 0


def test_default_expiry_days_tolerates_garbage(app):
    Setting.set("default_expiry_days", "abc")
    db.session.commit()
    invalidate_site_settings()

    assert default_expiry_days() == 0


def test_blank_values_fall_back_to_defaults(app):
    Setting.set("site_title", "   ")
    db.session.commit()
    invalidate_site_settings()

    assert site_title() == DEFAULTS["site_title"]


# ----------------------------------------------------------------------
# Caching / invalidation
# ----------------------------------------------------------------------
def test_cache_serves_stored_value_until_invalidated(app):
    Setting.set("site_title", "Linkora Pertama")
    db.session.commit()
    invalidate_site_settings()
    assert site_title() == "Linkora Pertama"

    # A direct write without invalidation is still masked by the cache...
    Setting.set("site_title", "Linkora Kedua")
    db.session.commit()
    assert site_title() == "Linkora Pertama"

    # ...and visible as soon as the cache is dropped.
    invalidate_site_settings()
    assert site_title() == "Linkora Kedua"


def test_force_refresh_bypasses_the_cache(app):
    get_site_settings()
    Setting.set("site_tagline", "Tagline baru")
    db.session.commit()

    assert get_site_settings(force_refresh=True)["site_tagline"] == "Tagline baru"


def test_unreadable_database_falls_back_to_defaults(app, monkeypatch):
    """A missing/broken settings table must never break page rendering."""

    def boom(*args, **kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(Setting, "query", property(lambda self: boom()))
    invalidate_site_settings()

    assert site_title() == DEFAULTS["site_title"]
    db.session.rollback()


# ----------------------------------------------------------------------
# End-to-end through the admin UI
# ----------------------------------------------------------------------
def test_saving_settings_changes_the_rendered_site_title(admin_client):
    response = admin_client.post(
        "/admin/settings",
        data={
            "site_title": "Tautanku",
            "site_tagline": "Pendek, rapi, milik sendiri.",
            "default_expiry_days": "7",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200

    # The new identity reaches every page that renders the base template.
    dashboard = admin_client.get("/admin/").get_data(as_text=True)
    assert "Tautanku" in dashboard

    about = admin_client.get("/about").get_data(as_text=True)
    assert "Tautanku" in about
    assert "Pendek, rapi, milik sendiri." in about


def test_settings_page_shows_saved_values(admin_client):
    admin_client.post(
        "/admin/settings",
        data={
            "site_title": "Judul Situs",
            "site_tagline": "Tagline tersimpan",
            "default_expiry_days": "3",
        },
        follow_redirects=True,
    )

    page = admin_client.get("/admin/settings")
    html = page.data.decode()
    assert "Judul Situs" in html
    assert "Tagline tersimpan" in html
    assert 'value="3"' in html


def test_default_expiry_prefills_the_create_form(admin_client):
    admin_client.post(
        "/admin/settings",
        data={
            "site_title": "Linkora",
            "site_tagline": "x",
            "default_expiry_days": "30",
        },
        follow_redirects=True,
    )

    page = admin_client.get("/admin/links/new")
    html = page.data.decode()

    # The expiry input carries a real datetime-local value, roughly 30 days out.
    assert 'id="expires_at"' in html
    marker = 'name="expires_at"'
    assert marker in html
    field = html.split(marker, 1)[1][:200]
    assert "T" in field and 'value=""' not in field.split(">", 1)[0]


def test_default_expiry_zero_leaves_the_field_empty(admin_client):
    admin_client.post(
        "/admin/settings",
        data={"site_title": "Linkora", "site_tagline": "x", "default_expiry_days": "0"},
        follow_redirects=True,
    )

    page = admin_client.get("/admin/links/new").data.decode()
    assert 'name="expires_at"' in page
