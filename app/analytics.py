"""Click analytics helpers.

Kept dependency-free: a small hand-rolled user-agent classifier is enough for
the dashboard and avoids pulling a heavyweight UA-parsing library into the
free-tier build.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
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


def daily_series(
    clicks: list, days: int = 30, *, now: datetime | None = None
) -> dict[str, list]:
    """Bucket click timestamps into a dense per-day series.

    ``clicks`` is any iterable of objects with a ``clicked_at`` attribute.
    Returns ``{"labels": [...], "values": [...]}`` with one entry per day,
    including days with zero clicks so Chart.js renders a continuous axis.
    """
    now = _ensure_utc(now or datetime.now(timezone.utc))
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days - 1)

    buckets: dict[str, int] = {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        buckets[day.strftime("%Y-%m-%d")] = 0

    for click in clicks:
        clicked_at = getattr(click, "clicked_at", None)
        if clicked_at is None:
            continue
        clicked_at = _ensure_utc(clicked_at)
        if clicked_at < start:
            continue
        key = clicked_at.strftime("%Y-%m-%d")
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

    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    head = dict(ordered[:limit])
    tail = ordered[limit:]
    if tail:
        head["Other"] = sum(count for _, count in tail)
    return head
