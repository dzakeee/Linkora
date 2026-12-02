"""Optional demo-data seeder used by ``flask seed-demo`` during development."""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models import Click, Link, utcnow

_DEMO = [
    ("dzaky", "https://github.com/dzaky/linkora", "Repository Linkora", None),
    ("docs", "https://docs.python.org/3/", "Dokumentasi Python 3", None),
    (
        "promo",
        "https://example.com/products/electronics/very-long-url",
        "Kampanye Promo Elektronik",
        30,
    ),
]


def seed_demo_links() -> str:
    """Insert demo links if they do not already exist."""
    created = 0
    for alias, url, title, expires_days in _DEMO:
        if Link.query.filter_by(alias=alias).first():
            continue
        expires_at = utcnow() + timedelta(days=expires_days) if expires_days else None
        link = Link(
            alias=alias,
            original_url=url,
            title=title,
            expires_at=expires_at,
        )
        db.session.add(link)
        created += 1

    db.session.commit()
    return f"seed-demo created {created} link(s)"


def record_fake_clicks(alias: str, count: int = 10) -> int:
    """Utility for local demos: attach synthetic clicks to a link."""
    link = Link.query.filter_by(alias=alias).first()
    if link is None:
        return 0
    for _ in range(count):
        db.session.add(Click(link_id=link.id, device_type="desktop", browser="Chrome"))
    link.click_count = (link.click_count or 0) + count
    db.session.commit()
    return count
