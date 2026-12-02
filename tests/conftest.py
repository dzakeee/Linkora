"""Shared pytest fixtures for the Linkora test suite."""

from __future__ import annotations

import os
import sys
from datetime import timedelta

import pytest
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app  # noqa: E402
from app.extensions import db as _db  # noqa: E402
from app.models import Link, utcnow  # noqa: E402

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "correct-horse-battery-staple"


@pytest.fixture()
def app():
    """A fresh application bound to an in-memory SQLite database."""
    application = create_app(
        "testing",
        SECRET_KEY="test-secret-key",
        ADMIN_USERNAME=ADMIN_USERNAME,
        ADMIN_PASSWORD_HASH=generate_password_hash(ADMIN_PASSWORD),
        BASE_URL="https://linkora.test",
        WTF_CSRF_ENABLED=False,
        RATELIMIT_ENABLED=False,
    )

    with application.app_context():
        _db.create_all()
        yield application
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def runner(app):
    return app.test_cli_runner()


@pytest.fixture()
def admin_client(client):
    """A test client already logged in as the administrator."""
    client.post(
        "/auth/login",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        follow_redirects=True,
    )
    return client


@pytest.fixture()
def sample_link(app):
    """A single active, non-expiring link."""
    link = Link(alias="dzaky", original_url="https://example.com/target")
    _db.session.add(link)
    _db.session.commit()
    return link


@pytest.fixture()
def expired_link(app):
    link = Link(
        alias="kadaluarsa",
        original_url="https://example.com/old",
        expires_at=utcnow() - timedelta(days=1),
    )
    _db.session.add(link)
    _db.session.commit()
    return link


@pytest.fixture()
def disabled_link(app):
    link = Link(
        alias="nonaktif",
        original_url="https://example.com/off",
        is_active=False,
    )
    _db.session.add(link)
    _db.session.commit()
    return link
