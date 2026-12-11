"""Runtime-editable site settings (the ``settings`` table) with a small cache.

The admin Settings page writes ``site_title``, ``site_tagline`` and
``default_expiry_days`` into the database. This module is the single read path
for those values, so they actually reach the templates and forms instead of
being write-only data.

Why a cache: every page renders at least the site title, and on a serverless
platform an extra round-trip per request is wasted latency. The cache is
per-process with a short TTL and is invalidated explicitly whenever the admin
saves settings, so a change is visible immediately on the instance that made it
and within ``CACHE_TTL`` seconds everywhere else.

Every read is defensive: an unreachable or unmigrated database must never break
page rendering, so failures fall back to :data:`DEFAULTS`.
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)

#: Fallbacks used before anything is stored, and whenever the DB is unreachable.
DEFAULTS: dict[str, str] = {
    "site_title": "Linkora",
    "site_tagline": "Short links that stay short, safe, and entirely yours.",
    "default_expiry_days": "0",
}

#: Known keys. Anything else in the table is ignored by readers.
KEYS: tuple[str, ...] = ("site_title", "site_tagline", "default_expiry_days")

#: Cache lifetime in seconds.
CACHE_TTL = 30.0

_lock = threading.Lock()
_cache: dict[str, str] | None = None
_cache_expires_at = 0.0


def _load_from_db() -> dict[str, str]:
    """Read the known keys from the database, falling back to defaults."""
    from app.extensions import db
    from app.models import Setting

    values = dict(DEFAULTS)
    try:
        rows = Setting.query.filter(Setting.key.in_(KEYS)).all()
        for row in rows:
            if row.value is not None and str(row.value).strip():
                values[row.key] = str(row.value).strip()
    except Exception as exc:  # pragma: no cover - depends on live database state
        db.session.rollback()
        logger.warning("Site settings unavailable (%s); using defaults", type(exc).__name__)
    return values


def get_site_settings(*, force_refresh: bool = False) -> dict[str, str]:
    """Return the effective site settings (never raises)."""
    global _cache, _cache_expires_at

    now = time.monotonic()
    with _lock:
        if not force_refresh and _cache is not None and now < _cache_expires_at:
            return dict(_cache)

    values = _load_from_db()

    with _lock:
        _cache = values
        _cache_expires_at = time.monotonic() + CACHE_TTL
    return dict(values)


def invalidate_site_settings() -> None:
    """Drop the cache after a write so the next read sees fresh values."""
    global _cache, _cache_expires_at
    with _lock:
        _cache = None
        _cache_expires_at = 0.0


def site_title() -> str:
    """Site name used in the header, ``<title>`` and email-free branding."""
    return get_site_settings().get("site_title") or DEFAULTS["site_title"]


def site_tagline() -> str:
    """One-line value proposition shown under the brand and in the hero."""
    return get_site_settings().get("site_tagline") or DEFAULTS["site_tagline"]


def default_expiry_days() -> int:
    """Pre-selected expiry for the create-link form (``0`` = never expires)."""
    raw = get_site_settings().get("default_expiry_days", "0")
    try:
        days = int(str(raw).strip())
    except (TypeError, ValueError):
        return 0
    return max(days, 0)
