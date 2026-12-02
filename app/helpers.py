"""Shared view helpers: authentication guards, URL building, security headers."""

from __future__ import annotations

import functools
from datetime import datetime, timedelta, timezone, tzinfo
from urllib.parse import urlsplit

from flask import current_app, flash, redirect, request, session, url_for
from werkzeug.wrappers import Response


def base_url() -> str:
    """Return the canonical public base URL for building short links.

    Resolution order:

    1. ``BASE_URL`` environment variable (authoritative in production).
    2. The current request's own scheme + host, which is correct for local
       development and for any deployment where ``BASE_URL`` was not set.

    The result never has a trailing slash and never contains ``localhost``
    when ``BASE_URL`` is configured.
    """
    configured = (current_app.config.get("BASE_URL") or "").strip().rstrip("/")
    if configured:
        return configured

    try:
        return request.url_root.rstrip("/")
    except RuntimeError:  # outside a request context (CLI, migrations)
        return "http://localhost:5000"


def absolute_url(path: str) -> str:
    """Join the public base URL with an application-relative path."""
    if not path.startswith("/"):
        path = "/" + path
    return f"{base_url()}{path}"


def admin_required(view):
    """Require an authenticated administrator session."""

    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("admin_username"):
            flash("Silakan login terlebih dahulu.", "warning")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapper


def safe_redirect_target(target: str | None, default: str) -> str:
    """Return ``target`` only when it is a same-origin relative path.

    Anything else (absolute URL, protocol-relative ``//host``, backslash
    trickery, scheme-bearing path) falls back to ``default``. This is the single
    open-redirect guard used by the login ``next`` parameter and by admin
    actions that honour ``Referer``.

    :param default: an already-built absolute path, e.g. ``url_for(...)``.
    """
    if not target:
        return default
    candidate = target.strip()
    if not candidate.startswith("/") or candidate.startswith("//"):
        return default
    if "\\" in candidate:
        return default
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return default
    if parts.scheme or parts.netloc:
        return default
    return candidate


def safe_referrer(default: str) -> str:
    """Same-origin-only version of ``request.referrer``.

    ``Referer`` is attacker-influenced (a page on any domain can set it before
    linking here), so it must go through :func:`safe_redirect_target`. Only the
    path of the referrer is considered, because an external referrer would
    otherwise send the administrator off-site after a POST.
    """
    referrer = request.referrer
    if not referrer:
        return default
    try:
        parts = urlsplit(referrer)
    except ValueError:
        return default
    if parts.scheme or parts.netloc:
        # Only a same-origin referrer may be honoured; anything else would send
        # the administrator off-site after a POST.
        origin = urlsplit(base_url())
        if parts.netloc.lower() != origin.netloc.lower():
            return default
    candidate = parts.path or "/"
    if parts.query:
        candidate = f"{candidate}?{parts.query}"
    return safe_redirect_target(candidate, default)


def positive_int_arg(
    name: str, *, default: int, minimum: int = 1, maximum: int | None = None
) -> int:
    """Read an integer query parameter, raising a 400 for non-numeric input.

    Out-of-range values are clamped (a request for ``page=0`` is a harmless
    mistake, not an attack), but ``page=abc`` is a client error and must not
    surface as a 500 from ``int()``.
    """
    from app.errors import ValidationError

    raw = request.args.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ValidationError(
            f"Parameter '{name}' harus berupa angka bulat.", field=name
        ) from None
    if value < minimum:
        return minimum
    if maximum is not None and value > maximum:
        return maximum
    return value



def wants_json() -> bool:
    """True only when the client explicitly prefers JSON over HTML.

    The comparison must be strict. With ``Accept: */*`` (sent by curl, urllib,
    and some bots) Werkzeug reports equal quality for JSON and HTML, and a
    non-strict ``>=`` would then answer an HTML-only public route such as
    ``/<alias>`` with a JSON body instead of the custom 404 page.

    Any path containing ``/api/`` (``/admin/api/links``, ...) is a JSON
    endpoint by construction, so its errors are JSON too - including the 400
    raised for a malformed query parameter.
    """
    if "/api/" in request.path:
        return True
    accept = request.accept_mimetypes
    return accept["application/json"] > accept["text/html"]


def apply_security_headers(response: Response) -> Response:
    """Attach hardening headers to every response.

    ``none`` for frame-ancestors blocks clickjacking; the CSP allows the
    self-hosted Chart.js and inline bootstrap data through a nonce-free
    ``'self'`` policy. Inline ``style`` attributes are permitted because the
    templates use them for progress bars only.
    """
    if current_app.config.get("TESTING"):
        # Keep test assertions readable while still exercising the code path.
        pass

    csp = (
        "default-src 'self'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'; "
        "img-src 'self' data: blob:; "
        "font-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "connect-src 'self'; "
        "object-src 'none'"
    )

    response.headers.setdefault("Content-Security-Policy", csp)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "geolocation=(), microphone=(), camera=(), payment=()"
    )
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")

    if request.is_secure:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )

    return response


def parse_datetime_local(value: str | None) -> datetime | None:
    """Parse an ``<input type="datetime-local">`` value as UTC.

    Browsers submit wall-clock time with no timezone. Linkora interprets it in
    the configured application timezone (``TZ``, default ``Asia/Jakarta``) and
    converts to UTC for storage. Returns ``None`` for empty input.
    """
    if not value or not value.strip():
        return None

    raw = value.strip()
    parsed: datetime | None = None

    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(raw, fmt)
            break
        except ValueError:
            continue

    if parsed is None:
        raise ValueError("Format tanggal/waktu tidak valid.")

    return parsed.replace(tzinfo=app_timezone()).astimezone(timezone.utc)


def app_timezone() -> tzinfo:
    """Return the configured application timezone.

    Uses ``zoneinfo`` when the IANA database is available (Linux/macOS and
    Windows with ``tzdata`` installed) and degrades to a fixed +07:00 offset,
    which matches the documented default of ``Asia/Jakarta``.
    """
    name = current_app.config.get("TZ", "Asia/Jakarta")
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)  # type: ignore[return-value]
    except Exception:  # pragma: no cover - depends on host tzdata
        return timezone(timedelta(hours=7))


def format_datetime(value: datetime | None, fmt: str = "%d %b %Y, %H:%M") -> str:
    """Render a stored UTC datetime in the application timezone."""
    if value is None:
        return "-"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    try:
        localized = value.astimezone(app_timezone())
    except Exception:  # pragma: no cover
        localized = value
    return localized.strftime(fmt)
