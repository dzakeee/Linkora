"""Administrator routes: dashboard, link CRUD, analytics and settings.

Every route here is protected by :func:`app.helpers.admin_required`, and all
state-changing requests are POST-only so Flask-WTF's CSRF protection applies.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from flask import (
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import func, or_

from app import analytics as ana
from app.admin import bp
from app.errors import ValidationError
from app.extensions import db, limiter
from app.helpers import (
    admin_required,
    app_timezone,
    base_url,
    parse_datetime_local,
    positive_int_arg,
    safe_referrer,
)
from app.models import Click, Link, Setting, utcnow
from app.site_settings import DEFAULTS as SITE_SETTING_DEFAULTS
from app.site_settings import default_expiry_days, invalidate_site_settings
from app.validators import (
    ensure_alias_available,
    looks_like_own_short_url,
    normalize_url,
    validate_alias,
)

logger = logging.getLogger(__name__)

PAGE_SIZE = 12


# ----------------------------------------------------------------------
# Dashboard
# ----------------------------------------------------------------------
@bp.get("/")
@admin_required
def dashboard():
    """Overview: headline metrics, a 30-day chart and the most recent links."""
    total_links = db.session.query(func.count(Link.id)).scalar() or 0
    active_links = (
        db.session.query(func.count(Link.id))
        .filter(
            Link.is_active.is_(True),
            or_(Link.expires_at.is_(None), Link.expires_at > utcnow()),
        )
        .scalar()
        or 0
    )
    expired_links = (
        db.session.query(func.count(Link.id))
        .filter(Link.expires_at.isnot(None), Link.expires_at <= utcnow())
        .scalar()
        or 0
    )
    total_clicks = (
        db.session.query(func.coalesce(func.sum(Link.click_count), 0)).scalar() or 0
    )

    # Aggregate in SQL: only the timestamps the chart needs cross the wire, and
    # the 30-day counter never hydrates a Click object. Days are bucketed in the
    # application timezone so a 02:00 WIB click lands on the local day.
    tz = app_timezone()
    since = utcnow() - timedelta(days=30)
    window = Click.query.filter(Click.clicked_at >= since)
    timestamps = window.with_entities(Click.clicked_at).order_by(Click.clicked_at.asc()).all()
    series = ana.daily_series(timestamps, days=30, tz=tz)
    devices = ana.tally_from_query(window, Click.device_type, limit=4)

    recent_links = Link.query.order_by(Link.created_at.desc()).limit(8).all()
    top_links = (
        Link.query.filter(Link.click_count > 0)
        .order_by(Link.click_count.desc(), Link.created_at.desc())
        .limit(5)
        .all()
    )

    stats = {
        "total_links": total_links,
        "active_links": active_links,
        "expired_links": expired_links,
        "total_clicks": total_clicks,
        "clicks_30d": sum(series["values"]),
        "avg_clicks": round(total_clicks / total_links, 1) if total_links else 0,
    }

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        chart=series,
        recent_links=recent_links,
        top_links=top_links,
        devices=devices,
        timezone_name=current_app.config.get("TZ", "Asia/Jakarta"),
    )


# ----------------------------------------------------------------------
# Link listing
# ----------------------------------------------------------------------
@bp.get("/links")
@admin_required
def links():
    """Paginated, searchable, filterable link list."""
    query = Link.query

    search = (request.args.get("q") or "").strip()
    if search:
        needle = f"%{search.lower()}%"
        query = query.filter(
            or_(
                func.lower(Link.alias).like(needle),
                func.lower(Link.original_url).like(needle),
                func.lower(func.coalesce(Link.title, "")).like(needle),
            )
        )

    status = (request.args.get("status") or "all").strip().lower()
    if status == "active":
        query = query.filter(
            Link.is_active.is_(True),
            or_(Link.expires_at.is_(None), Link.expires_at > utcnow()),
        )
    elif status == "expired":
        query = query.filter(Link.expires_at.isnot(None), Link.expires_at <= utcnow())
    elif status == "disabled":
        query = query.filter(Link.is_active.is_(False))
    elif status == "expiring":
        soon = utcnow() + timedelta(days=7)
        query = query.filter(
            Link.is_active.is_(True),
            Link.expires_at.isnot(None),
            Link.expires_at > utcnow(),
            Link.expires_at <= soon,
        )

    sort = (request.args.get("sort") or "newest").strip().lower()
    ordering = {
        "newest": Link.created_at.desc(),
        "oldest": Link.created_at.asc(),
        "clicks": Link.click_count.desc(),
        "alias": func.lower(Link.alias).asc(),
    }.get(sort, Link.created_at.desc())
    query = query.order_by(ordering)

    page = positive_int_arg("page", default=1, minimum=1)
    pagination = query.paginate(page=page, per_page=PAGE_SIZE, error_out=False)

    return render_template(
        "admin/links.html",
        pagination=pagination,
        links=pagination.items,
        search=search,
        status=status,
        sort=sort,
    )


# ----------------------------------------------------------------------
# Create
# ----------------------------------------------------------------------
@bp.route("/links/new", methods=["GET", "POST"])
@admin_required
@limiter.limit("60 per hour", methods=["POST"])
def create_link():
    """Create a new short link with a mandatory custom alias."""
    form = {"alias": "", "original_url": "", "title": "", "notes": "", "expires_at": ""}

    if request.method == "POST":
        form = {
            "alias": (request.form.get("alias") or "").strip(),
            "original_url": (request.form.get("original_url") or "").strip(),
            "title": (request.form.get("title") or "").strip(),
            "notes": (request.form.get("notes") or "").strip(),
            "expires_at": (request.form.get("expires_at") or "").strip(),
        }

        try:
            link = _persist_link(form, link=None)
        except ValidationError as exc:
            flash(exc.message, "error")
            return render_template("admin/link_form.html", form=form, mode="create"), 400
        except Exception:
            db.session.rollback()
            logger.exception("Failed to create link")
            flash("Could not save the link. Please try again.", "error")
            return render_template("admin/link_form.html", form=form, mode="create"), 500

        flash(f"Short link /{link.alias} created.", "success")
        return redirect(url_for("admin.link_detail", link_id=link.id))

    # The administrator's configured default expiry pre-fills the form, so the
    # Settings page has a visible effect here.
    form["expires_at"] = _default_expiry_field_value()
    return render_template(
        "admin/link_form.html",
        form=form,
        mode="create",
        default_expiry_days=default_expiry_days(),
    )


# ----------------------------------------------------------------------
# Detail / edit / delete
# ----------------------------------------------------------------------
@bp.get("/links/<int:link_id>")
@admin_required
def link_detail(link_id: int):
    """Per-link analytics detail page."""
    link = db.session.get(Link, link_id)
    if link is None:
        abort(404)

    tz = app_timezone()
    since = utcnow() - timedelta(days=30)
    timestamps = (
        Click.query.filter(Click.link_id == link.id, Click.clicked_at >= since)
        .with_entities(Click.clicked_at)
        .order_by(Click.clicked_at.asc())
        .all()
    )
    series = ana.daily_series(timestamps, days=30, tz=tz)

    # The table under the chart stays bounded (50 most recent rows), but the
    # breakdowns aggregate EVERY click this link has ever received, in SQL.
    all_clicks = Click.query.filter_by(link_id=link.id)
    breakdown = {
        "device": ana.tally_from_query(all_clicks, Click.device_type),
        "browser": ana.tally_from_query(all_clicks, Click.browser),
        "os": ana.tally_from_query(all_clicks, Click.os_name),
        "referrer": ana.tally_from_query(all_clicks, Click.referrer),
    }
    recent = all_clicks.order_by(Click.clicked_at.desc()).limit(50).all()

    return render_template(
        "admin/link_detail.html",
        link=link,
        chart=series,
        clicks=recent,
        breakdown=breakdown,
        breakdown_scope="all-time",
        total_recent=len(recent),
        timezone_name=current_app.config.get("TZ", "Asia/Jakarta"),
    )


@bp.route("/links/<int:link_id>/edit", methods=["GET", "POST"])
@admin_required
@limiter.limit("120 per hour", methods=["POST"])
def edit_link(link_id: int):
    """Edit an existing link's alias, destination, title and expiry."""
    link = db.session.get(Link, link_id)
    if link is None:
        abort(404)

    if request.method == "POST":
        form = {
            "alias": (request.form.get("alias") or "").strip(),
            "original_url": (request.form.get("original_url") or "").strip(),
            "title": (request.form.get("title") or "").strip(),
            "notes": (request.form.get("notes") or "").strip(),
            "expires_at": (request.form.get("expires_at") or "").strip(),
        }

        try:
            link = _persist_link(form, link=link)
        except ValidationError as exc:
            flash(exc.message, "error")
            return (
                render_template(
                    "admin/link_form.html", form=form, mode="edit", link=link
                ),
                400,
            )
        except Exception:
            db.session.rollback()
            logger.exception("Failed to update link %s", link_id)
            flash("Could not update the link. Please try again.", "error")
            return (
                render_template(
                    "admin/link_form.html", form=form, mode="edit", link=link
                ),
                500,
            )

        flash("Changes saved.", "success")
        return redirect(url_for("admin.link_detail", link_id=link.id))

    form = {
        "alias": link.alias,
        "original_url": link.original_url,
        "title": link.title or "",
        "notes": link.notes or "",
        "expires_at": link.expires_at.strftime("%Y-%m-%dT%H:%M")
        if link.expires_at
        else "",
    }
    return render_template(
        "admin/link_form.html", form=form, mode="edit", link=link
    )


@bp.post("/links/<int:link_id>/toggle")
@admin_required
def toggle_link(link_id: int):
    """Enable or disable a link without touching its alias or history."""
    link = db.session.get(Link, link_id)
    if link is None:
        abort(404)

    link.is_active = not link.is_active
    db.session.commit()
    state = "enabled" if link.is_active else "disabled"
    flash(f"/{link.alias} is now {state}.", "success")
    # ``Referer`` is attacker-influenced: only a same-origin path is honoured.
    return redirect(safe_referrer(url_for("admin.links")))


@bp.post("/links/<int:link_id>/delete")
@admin_required
def delete_link(link_id: int):
    """Permanently delete a link and its click history."""
    link = db.session.get(Link, link_id)
    if link is None:
        abort(404)

    alias = link.alias
    db.session.delete(link)
    db.session.commit()
    logger.info("Deleted link '%s'", alias)
    flash(f"/{alias} deleted.", "success")
    return redirect(url_for("admin.links"))


# ----------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------
@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    """Runtime-editable preferences stored in the ``settings`` table."""
    defaults = dict(SITE_SETTING_DEFAULTS)

    if request.method == "POST":
        site_title = (request.form.get("site_title") or "").strip()[:120]
        site_tagline = (request.form.get("site_tagline") or "").strip()[:200]
        default_expiry = (request.form.get("default_expiry_days") or "0").strip()

        try:
            days = int(default_expiry or 0)
            if days < 0 or days > current_app.config.get("MAX_EXPIRY_DAYS", 3650):
                raise ValueError
        except ValueError:
            flash("Enter a sensible number of days (0 or more).", "error")
            return redirect(url_for("admin.settings"))

        Setting.set("site_title", site_title or defaults["site_title"])
        Setting.set("site_tagline", site_tagline or defaults["site_tagline"])
        Setting.set("default_expiry_days", str(days))
        db.session.commit()
        # The in-process cache must not keep serving the previous values.
        invalidate_site_settings()
        flash("Settings saved.", "success")
        return redirect(url_for("admin.settings"))

    values = {**defaults, **Setting.as_dict()}
    return render_template(
        "admin/settings.html",
        values=values,
        base_url_value=base_url(),
        max_expiry_days=current_app.config.get("MAX_EXPIRY_DAYS", 3650),
    )


# ----------------------------------------------------------------------
# JSON API used by the dashboard's live widgets
# ----------------------------------------------------------------------
@bp.get("/api/links")
@admin_required
def api_links():
    """Return the most recent links as JSON (used by the copy/QR widgets)."""
    limit = positive_int_arg("limit", default=50, minimum=1, maximum=200)
    rows = Link.query.order_by(Link.created_at.desc()).limit(limit).all()
    base = base_url()
    return jsonify({"ok": True, "items": [row.to_dict(base) for row in rows]})


@bp.get("/api/stats")
@admin_required
def api_stats():
    """Return aggregate statistics for the dashboard charts."""
    since = utcnow() - timedelta(days=30)
    window = Click.query.filter(Click.clicked_at >= since)
    timestamps = window.with_entities(Click.clicked_at).order_by(Click.clicked_at.asc()).all()
    return jsonify(
        {
            "ok": True,
            "series": ana.daily_series(timestamps, days=30, tz=app_timezone()),
            "device": ana.tally_from_query(window, Click.device_type),
            "browser": ana.tally_from_query(window, Click.browser),
        }
    )


@bp.get("/api/check-alias")
@admin_required
@limiter.limit("240 per hour")
def api_check_alias():
    """Live alias availability check for the create/edit form."""
    alias = (request.args.get("alias") or "").strip()
    exclude_id = request.args.get("exclude_id", type=int)

    if not alias:
        return jsonify({"ok": True, "available": False, "reason": "Enter an alias first."})

    try:
        validated = validate_alias(
            alias,
            min_length=current_app.config["ALIAS_MIN_LENGTH"],
            max_length=current_app.config["ALIAS_MAX_LENGTH"],
            reserved=current_app.config["RESERVED_ALIASES"],
        )
    except ValidationError as exc:
        return jsonify({"ok": True, "available": False, "reason": exc.message})

    query = Link.query.filter(func.lower(Link.alias) == validated.lower())
    if exclude_id:
        query = query.filter(Link.id != exclude_id)

    if db.session.query(query.exists()).scalar():
        return jsonify({"ok": True, "available": False, "reason": "That alias is already taken."})
    return jsonify({"ok": True, "available": True, "reason": "This alias is available."})


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _persist_link(form: dict, *, link: Link | None) -> Link:
    """Validate ``form`` and create/update the link.

    Raises :class:`ValidationError` subclasses so callers can render an inline
    message without a traceback. The database session is left clean.
    """
    alias = validate_alias(
        form.get("alias", ""),
        min_length=current_app.config["ALIAS_MIN_LENGTH"],
        max_length=current_app.config["ALIAS_MAX_LENGTH"],
        reserved=current_app.config["RESERVED_ALIASES"],
    )
    ensure_alias_available(alias, exclude_id=link.id if link else None)

    raw_url = form.get("original_url", "")
    if len(raw_url) > current_app.config["MAX_URL_LENGTH"]:
        raise ValidationError(
            f"The URL must be at most {current_app.config['MAX_URL_LENGTH']} characters.",
            field="original_url",
        )
    original_url = normalize_url(raw_url)

    public_base = base_url()
    if looks_like_own_short_url(original_url, public_base):
        raise ValidationError(
            "The destination cannot point at Linkora's own domain "
            "(that would create a redirect loop).",
            field="original_url",
        )

    expires_at = _resolve_expiry(form.get("expires_at"))

    title = (form.get("title") or "").strip()[:200] or None
    notes = (form.get("notes") or "").strip()[:2000] or None

    if link is None:
        link = Link(alias=alias)
        db.session.add(link)

    link.alias = alias
    link.original_url = original_url
    link.title = title
    link.notes = notes
    link.expires_at = expires_at

    db.session.commit()
    logger.info("Saved link '%s' -> %s", link.alias, link.original_url)
    return link


def _default_expiry_field_value() -> str:
    """Render the configured default expiry as a ``datetime-local`` value.

    Stored times are UTC; the form field shows wall-clock time in the
    application timezone, so convert once here and let ``_resolve_expiry``
    convert back on submit.
    """
    days = default_expiry_days()
    if days <= 0:
        return ""
    moment = (utcnow() + timedelta(days=days)).astimezone(app_timezone())
    return moment.strftime("%Y-%m-%dT%H:%M")


def _resolve_expiry(raw: str | None) -> datetime | None:
    """Interpret the expiry form field.

    Accepts either an absolute ``datetime-local`` value or a relative day
    count, so both the form's picker and quick presets work.
    """
    if not raw:
        return None
    value = raw.strip()
    if not value:
        return None

    # Relative day presets: "7", "30", "never".
    if value.isdigit() or value.lower() in {"never", "none"}:
        if value.lower() in {"never", "none"}:
            return None
        days = int(value)
        if days <= 0:
            return None
        max_days = int(current_app.config.get("MAX_EXPIRY_DAYS", 3650))
        if days > max_days:
            raise ValidationError(
                f"Expiry can be at most {max_days} days.", field="expires_at"
            )
        return utcnow() + timedelta(days=days)

    try:
        parsed = parse_datetime_local(value)
    except ValueError as exc:
        raise ValidationError(str(exc), field="expires_at") from exc

    if parsed is None:
        return None

    if parsed <= utcnow():
        raise ValidationError(
            "The expiry date must be in the future.", field="expires_at"
        )
    return parsed
