"""Flask CLI commands for Linkora.

Kept out of the application factory so ``app/__init__.py`` stays focused on
wiring, and so the development-only demo seeder no longer sits in the
application package root as ``bootstrap_demo.py``.

Commands::

    flask --app run.py init-db              # create missing tables (idempotent)
    flask --app run.py seed-demo            # insert demo links
    flask --app run.py seed-demo --clicks 8 # ...plus synthetic clicks per link
"""

from __future__ import annotations

from datetime import timedelta

import click
from flask.cli import with_appcontext

from app.extensions import db
from app.models import Click, Link, utcnow

#: ``(alias, destination, title, expires_in_days)`` for the demo seeder.
DEMO_LINKS: tuple[tuple[str, str, str, int | None], ...] = (
    ("dzaky", "https://github.com/dzakeee/Linkora", "Repository Linkora", None),
    ("docs", "https://docs.python.org/3/", "Python 3 documentation", None),
    (
        "promo",
        "https://example.com/products/electronics/very-long-url",
        "Electronics promo campaign",
        30,
    ),
)


def seed_demo_links(clicks_per_link: int = 0) -> str:
    """Insert demo links (and optional synthetic clicks) when they are absent.

    Idempotent: an alias that already exists is skipped, so running this twice
    never duplicates data.
    """
    created = 0
    clicks = 0
    for alias, url, title, expires_days in DEMO_LINKS:
        link = Link.query.filter_by(alias=alias).first()
        if link is None:
            link = Link(
                alias=alias,
                original_url=url,
                title=title,
                expires_at=utcnow() + timedelta(days=expires_days) if expires_days else None,
            )
            db.session.add(link)
            # Flush so link.id exists before the synthetic clicks reference it.
            db.session.flush()
            created += 1

        if clicks_per_link > 0:
            for _ in range(clicks_per_link):
                db.session.add(
                    Click(link_id=link.id, device_type="desktop", browser="Chrome", os_name="Other")
                )
            link.click_count = (link.click_count or 0) + clicks_per_link
            clicks += clicks_per_link

    db.session.commit()
    summary = f"seed-demo created {created} link(s)"
    if clicks_per_link > 0:
        summary += f" and {clicks} click(s)"
    return summary


def register_cli(app) -> None:
    """Attach the CLI commands to an application instance."""

    @app.cli.command("init-db")
    @with_appcontext
    def init_db_command() -> None:
        """Create any missing tables. Safe to run repeatedly (idempotent)."""
        from app.bootstrap import init_database

        click.echo(init_database(run_migrations=False).summary())

    @app.cli.command("seed-demo")
    @click.option(
        "--clicks",
        "clicks_per_link",
        type=click.IntRange(min=0, max=500),
        default=0,
        show_default=True,
        help="Synthetic clicks to attach to each demo link (charts need data).",
    )
    @with_appcontext
    def seed_demo_command(clicks_per_link: int) -> None:
        """Insert a few demo links so the dashboard is not empty in dev."""
        click.echo(seed_demo_links(clicks_per_link))
