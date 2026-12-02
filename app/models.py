"""SQLAlchemy models for Linkora.

Tables:

* ``links``    - shortened links owned by the administrator (custom alias only).
* ``clicks``   - one row per redirect, powering the analytics dashboard.
* ``settings`` - simple key/value store for runtime-editable options.

No user table exists: Linkora is single-administrator by design, so the
administrator's credentials live entirely in environment variables.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from werkzeug.security import check_password_hash

from app.extensions import db

#: Characters allowed in a custom alias. Deliberately conservative so aliases
#: are safe in URLs, QR codes and filenames.
ALIAS_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?$")


def utcnow() -> datetime:
    """Timezone-aware UTC now.

    Replaces ``datetime.utcnow()``, which is deprecated in Python 3.12+ and
    returns naive datetimes.
    """
    return datetime.now(timezone.utc)


class Link(db.Model):
    """A shortened link identified by a user-chosen custom alias."""

    __tablename__ = "links"

    id = db.Column(db.Integer, primary_key=True)
    alias = db.Column(db.String(64), unique=True, nullable=False, index=True)
    original_url = db.Column(db.Text, nullable=False)
    title = db.Column(db.String(200), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    # Expiration is optional; a NULL value means the link never expires.
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    click_count = db.Column(db.Integer, nullable=False, default=0)

    clicks = db.relationship(
        "Click",
        back_populates="link",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Click.clicked_at.desc()",
    )

    __table_args__ = (
        db.Index("ix_links_active_expires", "is_active", "expires_at"),
    )

    # ------------------------------------------------------------------
    # Derived state
    # ------------------------------------------------------------------
    @property
    def is_expired(self) -> bool:
        """True when an expiry is set and has already passed."""
        if self.expires_at is None:
            return False
        expires = self.expires_at
        if expires.tzinfo is None:
            # SQLite returns naive datetimes; assume the stored value is UTC.
            expires = expires.replace(tzinfo=timezone.utc)
        return expires <= utcnow()

    @property
    def is_available(self) -> bool:
        """True when the link should currently resolve."""
        return bool(self.is_active) and not self.is_expired

    @property
    def status(self) -> str:
        """Human-readable status used by the dashboard badges."""
        if not self.is_active:
            return "disabled"
        if self.is_expired:
            return "expired"
        return "active"

    @property
    def days_remaining(self) -> int | None:
        """Whole days left before expiry, or ``None`` when non-expiring."""
        if self.expires_at is None:
            return None
        expires = self.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        delta = expires - utcnow()
        return max(delta.days, 0)

    def short_path(self) -> str:
        return f"/{self.alias}"

    def short_url(self, base_url: str) -> str:
        return f"{base_url.rstrip('/')}{self.short_path()}"

    def to_dict(self, base_url: str = "") -> dict:
        return {
            "id": self.id,
            "alias": self.alias,
            "short_path": self.short_path(),
            "short_url": self.short_url(base_url) if base_url else self.short_path(),
            "original_url": self.original_url,
            "title": self.title,
            "notes": self.notes,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
            "expires_at": _iso(self.expires_at),
            "is_active": self.is_active,
            "is_expired": self.is_expired,
            "status": self.status,
            "click_count": self.click_count,
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<Link {self.alias} -> {self.original_url[:40]!r}>"


class Click(db.Model):
    """A single hit on a short link."""

    __tablename__ = "clicks"

    id = db.Column(db.Integer, primary_key=True)
    link_id = db.Column(
        db.Integer,
        db.ForeignKey("links.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    clicked_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )

    # Analytics dimensions, all optional and privacy-preserving: no IP address
    # is ever persisted. ``country`` is reserved for a future, privacy-safe
    # source (for example a coarse header from the edge); Linkora performs no
    # geo-IP lookup and always stores NULL, so no UI presents it as a metric.
    referrer = db.Column(db.String(512), nullable=True)
    user_agent = db.Column(db.String(512), nullable=True)
    device_type = db.Column(db.String(32), nullable=True, index=True)
    browser = db.Column(db.String(64), nullable=True)
    os_name = db.Column(db.String(64), nullable=True)
    country = db.Column(db.String(64), nullable=True, index=True)

    link = db.relationship("Link", back_populates="clicks")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "clicked_at": _iso(self.clicked_at),
            "referrer": self.referrer,
            "device_type": self.device_type,
            "browser": self.browser,
            "os_name": self.os_name,
            "country": self.country,
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<Click link={self.link_id} at={self.clicked_at}>"


class Setting(db.Model):
    """Runtime-editable application settings (key/value)."""

    __tablename__ = "settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text, nullable=True)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    @classmethod
    def get(cls, key: str, default: str | None = None) -> str | None:
        row = db.session.get(cls, key)
        return row.value if row is not None else default

    @classmethod
    def set(cls, key: str, value: str | None) -> Setting:
        row = db.session.get(cls, key)
        if row is None:
            row = cls(key=key, value=value)
            db.session.add(row)
        else:
            row.value = value
        return row

    @classmethod
    def as_dict(cls) -> dict:
        return {row.key: row.value for row in cls.query.all()}

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<Setting {self.key}={self.value!r}>"


def verify_admin_credentials(username: str, password: str, app) -> bool:
    """Constant-ish time check of the single administrator's credentials.

    Both the username and the password hash come from environment variables;
    no administrator record is stored in the database.
    """
    expected_user = app.config.get("ADMIN_USERNAME", "")
    expected_hash = app.config.get("ADMIN_PASSWORD_HASH", "")

    if not expected_user or not expected_hash:
        return False

    user_ok = _secure_equals(username or "", expected_user)
    try:
        password_ok = check_password_hash(expected_hash, password or "")
    except (ValueError, TypeError):  # malformed hash -> deny
        password_ok = False
    return user_ok and password_ok


def _secure_equals(a: str, b: str) -> bool:
    """Length-aware constant-time comparison without leaking length."""
    import hmac

    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()
