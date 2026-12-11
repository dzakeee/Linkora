"""Public routes: landing page, health check, QR codes and short-link redirect.

The short-link catch-all is deliberately registered *after* every other route
in the application (see :func:`register_catch_all`) so a custom alias can never
shadow a real endpoint such as ``/admin`` or ``/static``.
"""

from __future__ import annotations

import io
import logging

from flask import (
    Response,
    abort,
    current_app,
    make_response,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from sqlalchemy import func

from app import analytics
from app.bootstrap import healthcheck
from app.extensions import db, limiter
from app.models import Click, Link
from app.qr import qr_png_bytes, qr_svg_bytes
from app.web import bp

logger = logging.getLogger(__name__)


class DatabaseUnavailable(RuntimeError):
    """Raised when a database read fails.

    Surfaced as HTTP 503 (retryable) rather than 500, because on serverless
    platforms a cold start or a suspended database is transient.
    """


# ----------------------------------------------------------------------
# Information pages
# ----------------------------------------------------------------------
@bp.get("/")
def home():
    """Public landing page describing the service."""
    if session.get("admin_username"):
        return redirect(url_for("admin.dashboard"))

    # Stats are decorative: if the database is unreachable or unmigrated the
    # page must still render rather than returning a 500.
    stats = {"links": 0, "clicks": 0}
    try:
        stats["links"] = db.session.query(func.count(Link.id)).scalar() or 0
        stats["clicks"] = (
            db.session.query(func.coalesce(func.sum(Link.click_count), 0)).scalar() or 0
        )
    except Exception:
        db.session.rollback()
        logger.warning("Landing page stats unavailable; showing zeros", exc_info=True)

    # Real links make the landing page honest; the template falls back to
    # clearly-labelled examples on a fresh installation.
    examples = []
    try:
        examples = (
            Link.query.filter(Link.is_active.is_(True))
            .order_by(Link.click_count.desc(), Link.created_at.desc())
            .limit(3)
            .all()
        )
    except Exception:
        db.session.rollback()
        logger.warning("Landing page examples unavailable", exc_info=True)

    return render_template("web/home.html", stats=stats, examples=examples)


@bp.get("/about")
def about():
    """Static explanation of the service, its rules and its limits."""
    return render_template("web/about.html")


@bp.get("/terms")
def terms():
    return render_template("web/terms.html")


# ----------------------------------------------------------------------
# Operations endpoints
# ----------------------------------------------------------------------
@bp.get("/healthz")
@bp.get("/health")
@limiter.exempt
def health():
    """Health-check endpoint used by Render and external uptime monitors.

    Reports process liveness plus database reachability. Always answers HTTP
    200 so an upstream database hiccup never makes the platform recycle an
    otherwise healthy container; the JSON body carries the real detail.
    """
    db_status = healthcheck()
    payload = {
        "status": "ok" if db_status["database"] == "up" else "degraded",
        "service": current_app.config.get("APP_NAME", "Linkora"),
        "database": db_status,
    }
    return make_response(payload, 200)


@bp.get("/robots.txt")
@limiter.exempt
def robots():
    """Keep crawlers off administrative areas and API endpoints."""
    root = request.url_root.rstrip("/")
    body = (
        "User-agent: *\n"
        "Disallow: /admin/\n"
        "Disallow: /auth/\n"
        "Disallow: /api/\n"
        "Disallow: /qr/\n"
        f"Sitemap: {root}\n"
    )
    return Response(body, mimetype="text/plain")


# ----------------------------------------------------------------------
# QR codes
# ----------------------------------------------------------------------
@bp.get("/qr/<alias>.<fmt>")
@limiter.limit("120 per minute")
def qr_code(alias: str, fmt: str):
    """Render the QR code for a short link on demand.

    Nothing is persisted: the PNG/SVG is generated per request, which keeps the
    deploy artifact small and Render's ephemeral filesystem clean.
    """
    link = _find_link(alias)
    if link is None:
        abort(404)

    base = current_app.config.get("BASE_URL") or request.url_root.rstrip("/")
    target = link.short_url(base)

    fmt = (fmt or "").lower()
    download = request.args.get("download") == "1"
    filename = f"linkora-{link.alias}.{fmt}"
    disposition = "attachment" if download else "inline"

    try:
        if fmt == "svg":
            payload = qr_svg_bytes(target)
            mimetype = "image/svg+xml"
        elif fmt in {"png", "jpg", "jpeg"}:
            size = int(request.args.get("size", 10) or 10)
            payload = qr_png_bytes(target, box_size=size)
            mimetype = "image/png"
            if fmt in {"jpg", "jpeg"}:
                filename = f"linkora-{link.alias}.png"
        else:
            abort(404)
    except ValueError:
        abort(400)

    response = send_file(
        io.BytesIO(payload),
        mimetype=mimetype,
        as_attachment=download,
        download_name=filename,
        max_age=3600,
    )
    response.headers["Content-Disposition"] = f"{disposition}; filename={filename}"
    return response


# ----------------------------------------------------------------------
# Short-link resolution
# ----------------------------------------------------------------------
def register_catch_all(app) -> None:
    """Add the ``/<alias>`` rule last so it cannot shadow real routes."""

    app.add_url_rule(
        "/<alias>",
        endpoint="public.redirect_alias",
        view_func=limiter.limit("240 per minute")(handle_redirect),
        methods=["GET", "HEAD"],
    )


def handle_redirect(alias: str):
    """Resolve a custom alias and redirect the visitor to the destination."""
    try:
        link = _find_link(alias)
    except DatabaseUnavailable:
        return _unavailable_response()

    if link is None:
        abort(404)

    if not link.is_active:
        return (
            render_template(
                "errors/410.html",
                title="Link disabled",
                heading="This link has been disabled",
                message="Its owner switched this link off. It may be re-enabled later.",
            ),
            410,
        )

    if link.is_expired:
        return (
            render_template(
                "errors/410.html",
                title="Link expired",
                heading="This link has expired",
                message="Its expiry date has passed, so it no longer redirects.",
            ),
            410,
        )

    _record_click(link)

    response = redirect(link.original_url, code=302)
    # Short links must never be cached: expiry can flip at any moment and a
    # cached redirect would keep serving a dead destination.
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _find_link(alias: str) -> Link | None:
    """Case-insensitive alias lookup.

    Raises :class:`DatabaseUnavailable` when the database cannot be reached, so
    callers can answer 503 (retryable) instead of 500 (a bug). This matters on
    serverless platforms, where a cold start or a suspended database is
    transient rather than a defect.
    """
    if not alias or len(alias) > 64:
        return None
    try:
        return Link.query.filter(func.lower(Link.alias) == alias.lower()).first()
    except Exception as exc:
        db.session.rollback()
        logger.warning("Alias lookup failed for %r: %s", alias, type(exc).__name__)
        raise DatabaseUnavailable() from exc


def _unavailable_response():
    """Render the 503 page used when the database cannot be reached."""
    return (
        render_template(
            "errors/503.html",
            message=(
                "The database is not reachable right now. This is usually temporary - "
                "please try again in a few seconds."
            ),
        ),
        503,
    )


def _record_click(link: Link) -> None:
    """Persist one click plus its coarse analytics dimensions.

    Analytics must never break a redirect, so every failure here is swallowed
    after a rollback. No IP address is stored - only derived, non-identifying
    attributes.
    """
    try:
        user_agent = request.headers.get("User-Agent")
        device, browser, os_name = analytics.classify_user_agent(user_agent)

        click = Click(
            link_id=link.id,
            referrer=analytics.clean_referrer(request.headers.get("Referer")),
            user_agent=(user_agent or "")[:512] or None,
            device_type=device,
            browser=browser,
            os_name=os_name,
            country=None,  # no geo-IP lookup: keeps this fully offline & free
        )
        db.session.add(click)
        # Atomic increment avoids lost updates when two visitors race.
        Link.query.filter_by(id=link.id).update(
            {Link.click_count: func.coalesce(Link.click_count, 0) + 1},
            synchronize_session=False,
        )
        db.session.commit()
    except Exception:  # pragma: no cover - analytics is best-effort
        db.session.rollback()
        logger.exception("Failed to record click for link %s", link.id)
