"""Unit tests for the analytics helpers.

Focus: correct day bucketing in the application timezone (clicks between 00:00
and 07:00 WIB belong to the local day, not the UTC one) and SQL-side
aggregation of the breakdown dimensions.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import analytics as ana
from app.extensions import db
from app.models import Click, Link

WIB = ZoneInfo("Asia/Jakarta")


def _utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


class _FakeClick:
    def __init__(self, clicked_at):
        self.clicked_at = clicked_at


# ----------------------------------------------------------------------
# daily_series
# ----------------------------------------------------------------------
def test_daily_series_is_dense_and_zero_filled():
    now = _utc(2026, 12, 3, 12, 0)
    series = ana.daily_series([], days=7, now=now)

    assert len(series["labels"]) == 7
    assert series["values"] == [0] * 7
    assert series["labels"][-1] == "2026-12-03"
    assert series["labels"][0] == "2026-11-27"


def test_daily_series_buckets_utc_clicks_on_utc_days_by_default():
    now = _utc(2026, 12, 3, 12, 0)
    clicks = [_FakeClick(_utc(2026, 12, 2, 19, 30))]  # 02:30 WIB on 3 Dec

    series = ana.daily_series(clicks, days=3, now=now)

    assert dict(zip(series["labels"], series["values"], strict=False))["2026-12-02"] == 1
    assert dict(zip(series["labels"], series["values"], strict=False))["2026-12-03"] == 0


def test_daily_series_uses_local_day_when_timezone_given():
    """02:30 WIB on 3 December is 19:30 UTC on 2 December."""
    now = _utc(2026, 12, 3, 12, 0)
    clicks = [_FakeClick(_utc(2026, 12, 2, 19, 30))]

    series = ana.daily_series(clicks, days=3, now=now, tz=WIB)
    buckets = dict(zip(series["labels"], series["values"], strict=False))

    assert buckets["2026-12-03"] == 1, "early-morning WIB click must land on the local day"
    assert buckets["2026-12-02"] == 0


def test_daily_series_window_edges_follow_local_midnight():
    """A click just before local midnight belongs to the previous local day."""
    now = _utc(2026, 12, 3, 12, 0)
    # 2026-12-02 16:59 UTC == 2026-12-02 23:59 WIB
    clicks = [_FakeClick(_utc(2026, 12, 2, 16, 59))]

    series = ana.daily_series(clicks, days=3, now=now, tz=WIB)
    buckets = dict(zip(series["labels"], series["values"], strict=False))

    assert buckets["2026-12-02"] == 1
    assert buckets["2026-12-03"] == 0


def test_daily_series_accepts_bare_datetimes_and_rows():
    now = _utc(2026, 12, 3, 12, 0)
    moment = _utc(2026, 12, 3, 2, 0)

    from_objects = ana.daily_series([_FakeClick(moment)], days=2, now=now)
    from_datetimes = ana.daily_series([moment], days=2, now=now)
    from_rows = ana.daily_series([(moment,)], days=2, now=now)

    assert from_objects == from_datetimes == from_rows
    assert from_rows["values"][-1] == 1


def test_daily_series_ignores_clicks_outside_the_window():
    now = _utc(2026, 12, 3, 12, 0)
    clicks = [_FakeClick(_utc(2026, 11, 1, 0, 0)), _FakeClick(_utc(2026, 12, 1, 0, 0))]

    series = ana.daily_series(clicks, days=3, now=now)

    assert sum(series["values"]) == 1


def test_daily_series_handles_naive_datetimes_as_utc():
    now = _utc(2026, 12, 3, 12, 0)
    clicks = [_FakeClick(datetime(2026, 12, 3, 1, 0))]  # naive, as SQLite returns

    series = ana.daily_series(clicks, days=2, now=now)

    assert series["values"][-1] == 1


# ----------------------------------------------------------------------
# tally / tally_from_query
# ----------------------------------------------------------------------
def test_tally_folds_the_tail_into_other():
    values = ["a"] * 5 + ["b"] * 3 + ["c", "d", "e"]

    result = ana.tally(values, limit=3)

    assert list(result)[:3] == ["a", "b", "c"]
    assert result["Other"] == 2


def test_tally_maps_missing_values_to_unknown():
    assert ana.tally([None, "", "  "]) == {"Unknown": 3}


def test_tally_from_query_aggregates_every_row(app):
    link = Link(alias="semuaklik", original_url="https://example.com/x")
    db.session.add(link)
    db.session.flush()

    # 60 desktop + 40 mobile: more rows than the 50-row UI table shows.
    for _ in range(60):
        db.session.add(Click(link_id=link.id, device_type="desktop", browser="Chrome"))
    for _ in range(40):
        db.session.add(Click(link_id=link.id, device_type="mobile", browser="Safari"))
    db.session.commit()

    result = ana.tally_from_query(Click.query.filter_by(link_id=link.id), Click.device_type)

    assert result == {"desktop": 60, "mobile": 40}
    assert sum(result.values()) == 100


def test_tally_from_query_reports_null_as_unknown(app):
    link = Link(alias="tanpaua", original_url="https://example.com/y")
    db.session.add(link)
    db.session.flush()
    db.session.add(Click(link_id=link.id, device_type=None))
    db.session.add(Click(link_id=link.id, device_type="bot"))
    db.session.commit()

    result = ana.tally_from_query(Click.query.filter_by(link_id=link.id), Click.device_type)

    assert result == {"Unknown": 1, "bot": 1}


def test_tally_from_query_folds_tail_into_other(app):
    link = Link(alias="banyakdimensi", original_url="https://example.com/z")
    db.session.add(link)
    db.session.flush()
    for index in range(12):
        db.session.add(Click(link_id=link.id, browser=f"Browser{index}"))
    db.session.commit()

    result = ana.tally_from_query(Click.query.filter_by(link_id=link.id), Click.browser, limit=3)

    assert len(result) == 4
    assert result["Other"] == 9


# ----------------------------------------------------------------------
# User-agent classification (unchanged behaviour, locked down here)
# ----------------------------------------------------------------------
def test_classify_user_agent_detects_bot():
    assert ana.classify_user_agent("Googlebot/2.1 (+http://www.google.com/bot.html)") == (
        "bot",
        "Bot",
        "Bot",
    )


def test_classify_user_agent_detects_mobile_chrome_android():
    ua = (
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36"
    )
    assert ana.classify_user_agent(ua) == ("mobile", "Chrome", "Android")


def test_classify_user_agent_handles_empty():
    assert ana.classify_user_agent(None) == ("unknown", "Unknown", "Unknown")


def test_clean_referrer_keeps_host_only():
    assert ana.clean_referrer("https://twitter.com/user/status/1?x=2") == "twitter.com"
    assert ana.clean_referrer(None) is None


def test_daily_series_never_returns_negative_days():
    now = _utc(2026, 12, 3, 12, 0)
    series = ana.daily_series([], days=1, now=now)
    assert series["labels"] == ["2026-12-03"]


def test_is_bot_helper():
    assert ana.is_bot("curl/8.0") is True
    assert ana.is_bot("Mozilla/5.0") is False


def test_daily_series_matches_timedelta_window(app):
    """Guard against double conversion: stored UTC in, local buckets out."""
    link = Link(alias="jendelawaktu", original_url="https://example.com/w")
    db.session.add(link)
    db.session.flush()
    moment = datetime.now(timezone.utc) - timedelta(hours=1)
    db.session.add(Click(link_id=link.id, clicked_at=moment, device_type="desktop"))
    db.session.commit()

    rows = (
        Click.query.filter_by(link_id=link.id).with_entities(Click.clicked_at).all()
    )
    series = ana.daily_series(rows, days=2, tz=WIB)

    assert sum(series["values"]) == 1
