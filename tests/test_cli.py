"""Tests for the Flask CLI commands (``flask init-db`` / ``flask seed-demo``).

The commands moved out of the application factory into ``app/cli.py``; these
tests keep the development workflow honest, including idempotency.
"""

from __future__ import annotations

from app.extensions import db
from app.models import Click, Link


def test_init_db_reports_and_is_idempotent(runner):
    first = runner.invoke(args=["init-db"])
    assert first.exit_code == 0, first.output
    assert "init-database" in first.output

    second = runner.invoke(args=["init-db"])
    assert second.exit_code == 0, second.output


def test_seed_demo_creates_the_demo_links(runner):
    result = runner.invoke(args=["seed-demo"])

    assert result.exit_code == 0, result.output
    assert "created 3 link(s)" in result.output
    assert Link.query.count() == 3
    assert Link.query.filter_by(alias="dzaky").first() is not None


def test_seed_demo_is_idempotent(runner):
    runner.invoke(args=["seed-demo"])
    second = runner.invoke(args=["seed-demo"])

    assert second.exit_code == 0, second.output
    assert "created 0 link(s)" in second.output
    assert Link.query.count() == 3


def test_seed_demo_can_generate_chart_data(runner):
    result = runner.invoke(args=["seed-demo", "--clicks", "4"])

    assert result.exit_code == 0, result.output
    assert "12 click(s)" in result.output
    assert Click.query.count() == 12
    for link in Link.query.all():
        assert link.click_count == 4


def test_seed_demo_rejects_absurd_click_counts(runner):
    result = runner.invoke(args=["seed-demo", "--clicks", "100000"])
    assert result.exit_code != 0

    result = runner.invoke(args=["seed-demo", "--clicks", "-1"])
    assert result.exit_code != 0


def test_seed_demo_adds_clicks_to_existing_links(runner):
    runner.invoke(args=["seed-demo"])
    runner.invoke(args=["seed-demo", "--clicks", "2"])

    assert Link.query.count() == 3
    assert Click.query.count() == 6
    assert all(link.click_count == 2 for link in Link.query.all())


def test_cli_commands_are_registered(app):
    assert "init-db" in app.cli.commands
    assert "seed-demo" in app.cli.commands


def test_seed_demo_leaves_the_session_clean(runner):
    runner.invoke(args=["seed-demo", "--clicks", "1"])

    # No pending state: a later query in the same context works normally.
    assert not db.session.new
    assert Link.query.count() == 3
