"""Tests for shared view helpers: redirect safety, query-param parsing, headers.

The redirect guards are security controls, so they are tested against the
bypass shapes that actually appear in the wild (protocol-relative URLs,
backslashes, absolute URLs, whitespace padding).
"""

from __future__ import annotations

import pytest

from app.errors import ValidationError
from app.helpers import (
    absolute_url,
    base_url,
    positive_int_arg,
    safe_redirect_target,
    safe_referrer,
)

DEFAULT = "/admin/"


# ----------------------------------------------------------------------
# safe_redirect_target
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "target",
    [
        "https://evil.example.com/",
        "http://evil.example.com",
        "//evil.example.com/path",
        "///evil.example.com",
        "/\\evil.example.com",
        "https:/evil.example.com",
        "javascript:alert(1)",
        "  https://evil.example.com/  ",
    ],
)
def test_safe_redirect_target_rejects_external_shapes(target):
    assert safe_redirect_target(target, DEFAULT) == DEFAULT


@pytest.mark.parametrize(
    "target",
    ["/admin/links", "/admin/links?page=2", "/", "/admin/links/17/edit"],
)
def test_safe_redirect_target_accepts_internal_paths(target):
    assert safe_redirect_target(target, DEFAULT) == target


def test_safe_redirect_target_handles_empty_and_none():
    assert safe_redirect_target(None, DEFAULT) == DEFAULT
    assert safe_redirect_target("", DEFAULT) == DEFAULT
    assert safe_redirect_target("   ", DEFAULT) == DEFAULT


def test_safe_redirect_target_strips_surrounding_whitespace():
    assert safe_redirect_target("  /admin/links  ", DEFAULT) == "/admin/links"


# ----------------------------------------------------------------------
# safe_referrer
# ----------------------------------------------------------------------
def test_safe_referrer_ignores_external_referrer(app):
    with app.test_request_context("/admin/links/1/toggle", headers={"Referer": "https://evil.example.com/x"}):
        assert safe_referrer(DEFAULT) == DEFAULT


def test_safe_referrer_accepts_same_origin_referrer(app):
    referer = base_url() + "/admin/links?status=active"
    with app.test_request_context("/admin/links/1/toggle", headers={"Referer": referer}):
        assert safe_referrer(DEFAULT) == "/admin/links?status=active"


def test_safe_referrer_falls_back_when_absent(app):
    with app.test_request_context("/admin/links/1/toggle"):
        assert safe_referrer(DEFAULT) == DEFAULT


def test_safe_referrer_rejects_protocol_relative_referrer(app):
    with app.test_request_context(
        "/admin/links/1/toggle", headers={"Referer": "//evil.example.com/admin"}
    ):
        assert safe_referrer(DEFAULT) == DEFAULT


# ----------------------------------------------------------------------
# positive_int_arg
# ----------------------------------------------------------------------
def test_positive_int_arg_defaults_when_missing(app):
    with app.test_request_context("/admin/links"):
        assert positive_int_arg("page", default=1, minimum=1) == 1


def test_positive_int_arg_defaults_when_blank(app):
    with app.test_request_context("/admin/links?page="):
        assert positive_int_arg("page", default=3, minimum=1) == 3


def test_positive_int_arg_rejects_non_numeric(app):
    with app.test_request_context("/admin/links?page=abc"):
        with pytest.raises(ValidationError) as exc:
            positive_int_arg("page", default=1, minimum=1)
        assert "whole number" in exc.value.message
        assert exc.value.field == "page"


def test_positive_int_arg_rejects_floats(app):
    with app.test_request_context("/admin/links?page=1.5"):
        with pytest.raises(ValidationError):
            positive_int_arg("page", default=1, minimum=1)


def test_positive_int_arg_clamps_below_minimum(app):
    with app.test_request_context("/admin/links?page=-4"):
        assert positive_int_arg("page", default=1, minimum=1) == 1


def test_positive_int_arg_clamps_above_maximum(app):
    with app.test_request_context("/admin/api/links?limit=9999"):
        assert positive_int_arg("limit", default=50, minimum=1, maximum=200) == 200


def test_positive_int_arg_accepts_valid_value(app):
    with app.test_request_context("/admin/api/links?limit=25"):
        assert positive_int_arg("limit", default=50, minimum=1, maximum=200) == 25


# ----------------------------------------------------------------------
# URL helpers
# ----------------------------------------------------------------------
def test_base_url_uses_configuration(app):
    with app.test_request_context("/"):
        assert base_url() == "https://linkora.test"


def test_absolute_url_joins_paths(app):
    with app.test_request_context("/"):
        assert absolute_url("/polban") == "https://linkora.test/polban"
        assert absolute_url("polban") == "https://linkora.test/polban"


def test_safe_redirect_target_allows_internal_path_with_query(app):
    # A same-origin path that merely mentions an external URL is still safe.
    target = "/admin/links?q=https://example.com"
    assert safe_redirect_target(target, DEFAULT) == target
