"""Click analytics helpers.

Kept dependency-free: a small hand-rolled user-agent classifier is enough for
the dashboard and avoids pulling a heavyweight UA-parsing library into the
free-tier build.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo
from urllib.parse import urlsplit

_BOT_RE = re.compile(
    r"(bot|crawler|spider|crawl|slurp|bingpreview|facebookexternalhit|"
    r"whatsapp|telegrambot|discordbot|slackbot|twitterbot|embedly|quora link "
    r"preview|outbrain|pinterest|vkShare|W3C_Validator|headlesschrome|"
    r"python-requests|curl/|wget/|go-http-client|okhttp|axios|postmanruntime)",
    re.IGNORECASE,
)

_MOBILE_RE = re.compile(r"(android|iphone|ipod|ipad|windows phone|mobile|opera mini)", re.I)
_TABLET_RE = re.compile(r"(ipad|tablet|kindle|silk|playbook)", re.I)

_BROWSERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Edge", re.compile(r"Edg(?:e|A|iOS)?/", re.I)),
    ("Opera", re.compile(r"(OPR/|Opera/)", re.I)),
    ("Samsung Internet", re.compile(r"SamsungBrowser/", re.I)),
    ("Chrome", re.compile(r"(Chrome/|CriOS/|Chromium/)", re.I)),
    ("Firefox", re.compile(r"(Firefox/|FxiOS/)", re.I)),
    ("Safari", re.compile(r"Version/.*Safari/", re.I)),
    ("Internet Explorer", re.compile(r"(MSIE |Trident/)", re.I)),
)

_OSES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Windows", re.compile(r"Windows", re.I)),
    ("Android", re.compile(r"Android", re.I)),
    ("iOS", re.compile(r"(iPhone|iPad|iPod)", re.I)),
    ("macOS", re.compile(r"(Macintosh|Mac OS X)", re.I)),
    ("ChromeOS", re.compile(r"CrOS", re.I)),
    ("Linux", re.compile(r"Linux", re.I)),
)


def classify_user_agent(user_agent: str | None) -> tuple[str, str, str]:
    """Return ``(device_type, browser, os_name)`` for a user-agent string."""
    ua = (user_agent or "").strip()
    if not ua:
        return "unknown", "Unknown", "Unknown"

    if _BOT_RE.search(ua):
        return "bot", "Bot", "Bot"

    if _TABLET_RE.search(ua):
        device = "tablet"
    elif _MOBILE_RE.search(ua):
        device = "mobile"
    else:
        device = "desktop"

    browser = "Other"
    for name, pattern in _BROWSERS:
        if pattern.search(ua):
            browser = name
            break

    os_name = "Other"
    for name, pattern in _OSES:
        if pattern.search(ua):
            os_name = name
            break

    return device, browser, os_name


def clean_referrer(referrer: str | None) -> str | None:
    """Store a bounded, scheme-less referrer for privacy and column limits."""
    if not referrer:
        return None
    referrer = referrer.strip()
    if not referrer:
        return None
    try:
        parts = urlsplit(referrer)
    except ValueError:
        return referrer[:512]
    host = parts.netloc or parts.path
    host = host.strip()
    return host[:512] or None


def is_bot(user_agent: str | None) -> bool:
    """True when the request clearly came from a crawler or automation."""
    return bool(_BOT_RE.search(user_agent or ""))


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _extract_timestamp(item) -> datetime | None:
    """Pull a timestamp out of whatever the caller iterated over.

    Accepts a ``Click`` model instance, a bare ``datetime``, or a one-column
    row (``(datetime,)``) from a ``with_entities(Click.clicked_at)`` query, so
    callers can aggregate without hydrating whole ORM objects.
    """
    if item is None:
        return None
    if isinstance(item, datetime):
        return item
    if isinstance(item, tuple | list):
        return item[0] if item else None
    return getattr(item, "clicked_at", None)


def daily_series(
    clicks,
    days: int = 30,
    *,
    now: datetime | None = None,
    tz: tzinfo | None = None,
) -> dict[str, list]:
    """Bucket click timestamps into a dense per-day series.

    ``clicks`` is any iterable of ``Click`` objects, datetimes, or single-column
    rows. Returns ``{"labels": [...], "values": [...]}`` with one entry per day,
    including days with zero clicks so Chart.js renders a continuous axis.

    :param tz: timezone that defines what "a day" means. Stored timestamps are
        UTC, so without this a click at 02:00 WIB (19:00 UTC the day before)
        lands on the wrong day for an Indonesian audience. Defaults to UTC to
        keep this module framework-free; callers inside a request pass
        :func:`app.helpers.app_timezone`.
    """
    zone = tz or timezone.utc
    now_local = _ensure_utc(now or datetime.now(timezone.utc)).astimezone(zone)
    today = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days - 1)

    buckets: dict[str, int] = {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        buckets[day.strftime("%Y-%m-%d")] = 0

    for item in clicks:
        clicked_at = _extract_timestamp(item)
        if clicked_at is None:
            continue
        local = _ensure_utc(clicked_at).astimezone(zone)
        if local < start:
            continue
        key = local.strftime("%Y-%m-%d")
        if key in buckets:
            buckets[key] += 1

    labels = list(buckets.keys())
    return {"labels": labels, "values": [buckets[k] for k in labels]}


def tally(values: list[str | None], limit: int = 8) -> dict[str, int]:
    """Count occurrences, folding everything past ``limit`` into ``Other``."""
    counts: dict[str, int] = {}
    for value in values:
        key = (value or "Unknown").strip() or "Unknown"
        counts[key] = counts.get(key, 0) + 1

    return _fold(counts, limit)


def tally_from_query(base_query, column, limit: int = 8) -> dict[str, int]:
    """Aggregate one analytics dimension in SQL instead of in Python.

    ``base_query`` is a ``Click`` query already filtered the way the caller
    wants (for example every click of one link); ``column`` is the dimension to
    group by (``Click.device_type``, ...). Grouping in the database means the
    breakdown covers **all** matching rows, not just the most recent page that
    happened to be loaded, and no click rows travel over the wire.

    ``NULL`` is reported as ``Unknown`` and everything past ``limit`` folds into
    ``Other``, matching :func:`tally` so both paths render identically.
    """
    from sqlalchemy import func

    bucket = func.coalesce(column, "Unknown")
    rows = (
        base_query.with_entities(bucket.label("bucket"), func.count().label("total"))
        .group_by(bucket)
        .all()
    )
    counts = {str(name or "Unknown"): int(total) for name, total in rows}
    return _fold(counts, limit)


def _fold(counts: dict[str, int], limit: int) -> dict[str, int]:
    """Sort by count (then name) and collapse the tail into ``Other``."""
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    head = dict(ordered[:limit])
    tail = ordered[limit:]
    if tail:
        head["Other"] = head.get("Other", 0) + sum(count for _, count in tail)
    return head
