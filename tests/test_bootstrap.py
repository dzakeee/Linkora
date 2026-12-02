"""Tests for safe, idempotent database bootstrap.

These guard the deployment contract: restarting the app must never drop or
recreate data, and a schema that already exists must be adopted rather than
replayed.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import inspect, text

from app.bootstrap import init_database
from app.extensions import db
from app.models import Click, Link


def test_init_database_creates_core_tables(app):
    tables = set(inspect(db.engine).get_table_names())
    assert {"links", "clicks", "settings"} <= tables


def test_init_database_is_idempotent(app):
    db.session.add(Link(alias="keepme", original_url="https://example.com/keep"))
    db.session.commit()

    first = init_database(run_migrations=False)
    second = init_database(run_migrations=False)

    assert first.created == []
    assert second.created == []
    assert Link.query.filter_by(alias="keepme").count() == 1


def test_init_database_stamps_alembic_revision(app):
    """After create_all the revision must be recorded, or the next start
    would try to replay the initial migration and fail."""
    db.session.execute(text("DROP TABLE IF EXISTS alembic_version"))
    db.session.commit()

    result = init_database(run_migrations=False)

    assert result.stamped is True
    revision = db.session.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalar()
    assert revision


def test_migrations_report_not_run_when_already_current(app):
    """A second migration pass must not claim to have migrated anything."""
    first = init_database(run_migrations=True)
    second = init_database(run_migrations=True)

    if first.migrated:
        assert second.migrated is False


def test_existing_data_survives_repeated_bootstrap(app):
    link = Link(alias="survivor", original_url="https://example.com/keep")
    db.session.add(link)
    db.session.commit()
    db.session.add(Click(link_id=link.id, device_type="desktop"))
    db.session.commit()

    for _ in range(3):
        init_database(run_migrations=False)

    assert Link.query.filter_by(alias="survivor").count() == 1
    assert Click.query.count() == 1


def test_bootstrap_never_drops_columns(app):
    """Repeated bootstrap must not remove columns added by a later model."""
    before = {c["name"] for c in inspect(db.engine).get_columns("links")}
    init_database(run_migrations=False)
    after = {c["name"] for c in inspect(db.engine).get_columns("links")}
    assert before == after


def test_healthcheck_reports_up_on_initialised_schema(app):
    from app.bootstrap import healthcheck

    status = healthcheck()
    assert status["database"] == "up"
    assert "links" in status["tables"]
    assert status["error"] is None


def test_healthcheck_reports_degraded_without_tables(app):
    from app.bootstrap import healthcheck

    with app.app_context():
        db.drop_all()
        try:
            status = healthcheck()
            assert status["database"] in {"degraded", "down"}
        finally:
            db.create_all()
