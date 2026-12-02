"""Unit tests for URL and alias validation."""

from __future__ import annotations

import pytest

from app.errors import UnsafeURLError, ValidationError
from app.validators import normalize_url, validate_alias

RESERVED = frozenset({"admin", "static", "api", "login"})


# ----------------------------------------------------------------------
# normalize_url
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("https://example.com/path", "https://example.com/path"),
        ("http://example.com/path?a=1#frag", "http://example.com/path?a=1#frag"),
        ("example.com/path", "https://example.com/path"),
        ("https://example.com", "https://example.com"),
        ("  https://example.com/x  ", "https://example.com/x"),
        # Non-default ports survive; default ports are stripped.
        ("https://example.com:8443/x", "https://example.com:8443/x"),
        ("https://example.com:443/x", "https://example.com/x"),
    ],
)
def test_normalize_url_accepts_valid_input(raw, expected):
    assert normalize_url(raw) == expected


def test_normalize_url_trailing_dot_hostname_is_normalized():
    assert normalize_url("https://example.com./path") == "https://example.com/path"


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "javascript:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "mailto:someone@example.com",
        "vbscript:msgbox(1)",
    ],
)
def test_normalize_url_rejects_dangerous_schemes(raw):
    with pytest.raises(UnsafeURLError):
        normalize_url(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "http://localhost/admin",
        "http://127.0.0.1:8080/",
        "http://[::1]/",
        "http://192.168.1.10/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest/meta-data/",
        "http://intranet/",
        "http://metadata.google.internal/",
    ],
)
def test_normalize_url_rejects_private_and_internal_hosts(raw):
    with pytest.raises(UnsafeURLError):
        normalize_url(raw)


def test_normalize_url_rejects_embedded_credentials():
    with pytest.raises(UnsafeURLError):
        normalize_url("https://user:password@evil.example.com/")


def test_normalize_url_rejects_control_characters():
    with pytest.raises(UnsafeURLError):
        normalize_url("https://example.com/\r\nX-Injected: 1")


def test_normalize_url_rejects_overlong_input():
    with pytest.raises(UnsafeURLError):
        normalize_url("https://example.com/" + "a" * 5000)


# ----------------------------------------------------------------------
# validate_alias
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "alias",
    ["dzaky", "my-link", "my_link", "abc123", "A1B", "link-2026"],
)
def test_validate_alias_accepts_valid(alias):
    assert (
        validate_alias(
            alias, min_length=3, max_length=32, reserved=RESERVED
        )
        == alias
    )


def test_validate_alias_trims_whitespace():
    assert (
        validate_alias("  dzaky  ", min_length=3, max_length=32, reserved=RESERVED)
        == "dzaky"
    )


@pytest.mark.parametrize(
    "alias",
    [
        "",
        "  ",
        "ab",
        "a" * 33,
        "-leading",
        "trailing-",
        "_leading",
        "trailing_",
        "has space",
        "has/slash",
        "has.dot",
        "emoji🎉",
        "koma,here",
    ],
)
def test_validate_alias_rejects_invalid(alias):
    with pytest.raises(ValidationError):
        validate_alias(alias, min_length=3, max_length=32, reserved=RESERVED)


@pytest.mark.parametrize("alias", ["admin", "ADMIN", "Static", "api"])
def test_validate_alias_rejects_reserved_names_case_insensitively(alias):
    with pytest.raises(ValidationError) as exc:
        validate_alias(alias, min_length=3, max_length=32, reserved=RESERVED)
    assert "tidak tersedia" in exc.value.message


def test_validate_alias_respects_custom_bounds():
    with pytest.raises(ValidationError):
        validate_alias("abc", min_length=5, max_length=32, reserved=RESERVED)
