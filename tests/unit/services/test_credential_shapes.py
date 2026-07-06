"""Tests for the credential shape registry.

The registry declares what fields each credential shape carries, what's
required vs optional, and what primitive type each value must have.
Validation runs at store time (so bad payloads can't reach the encrypted
blob) and at retrieve time (so a tightened shape surfaces as a clear
error, not silently-wrong downstream usage).

These tests pin the *behavior* of the validator, not specific shape
definitions — the shape registry is data, not logic. Adding a new shape
shouldn't require changing this test file.
"""

from __future__ import annotations

import pytest

from modules.services.credential_shapes import (
    API_KEY,
    BROWSER_PROFILE_REF,
    OAUTH_TOKEN,
    SESSION_COOKIE,
    SHAPES,
    USERNAME_PASSWORD,
    CredentialShape,
    CredentialShapeError,
    CredentialShapeMismatchError,
    get_shape,
    known_shape_types,
)


# ---------------------------------------------------------------------------
# Registry surface
# ---------------------------------------------------------------------------

def test_all_advertised_shapes_are_registered():
    """The five named shapes (API key, OAuth, username/password, session
    cookie, browser profile ref) must all be present in SHAPES. If a
    future change drops one without an explicit deprecation, callers
    will get UnknownShape at runtime."""
    expected = {
        "api_key",
        "oauth_token",
        "username_password",
        "session_cookie",
        "browser_profile_ref",
    }
    assert expected.issubset(set(SHAPES.keys()))


def test_get_shape_returns_known_shape():
    shape = get_shape("username_password")
    assert isinstance(shape, CredentialShape)
    assert shape.shape_type == "username_password"


def test_get_shape_unknown_raises_with_helpful_message():
    with pytest.raises(CredentialShapeError) as excinfo:
        get_shape("not_a_real_shape")
    msg = str(excinfo.value)
    assert "not_a_real_shape" in msg
    # Error must list what *is* known so the caller can find their typo.
    assert "Known shapes" in msg
    assert "username_password" in msg


def test_known_shape_types_returns_iterable_of_strings():
    types = list(known_shape_types())
    assert "api_key" in types
    assert all(isinstance(t, str) for t in types)


def test_each_shape_has_consistent_shape_type():
    """``SHAPES[name].shape_type == name`` — drift here is a real bug
    because callers will key-lookup by one and the validator will
    self-identify as the other."""
    for key, shape in SHAPES.items():
        assert key == shape.shape_type, (
            f"SHAPES['{key}'] declares shape_type='{shape.shape_type}'"
        )


# ---------------------------------------------------------------------------
# Validator: required fields
# ---------------------------------------------------------------------------

def test_validate_accepts_well_shaped_username_password():
    USERNAME_PASSWORD.validate({"username": "uncertain-eric", "password": "hunter2"})


def test_validate_rejects_missing_required_field():
    with pytest.raises(CredentialShapeError) as excinfo:
        USERNAME_PASSWORD.validate({"username": "uncertain-eric"})
    assert "password" in str(excinfo.value)


def test_validate_rejects_empty_string_for_required_field():
    """An empty string is treated as missing — empty creds are almost
    always a programming bug (defaulted to '' somewhere) rather than
    intentional."""
    with pytest.raises(CredentialShapeError) as excinfo:
        USERNAME_PASSWORD.validate({"username": "", "password": "hunter2"})
    assert "username" in str(excinfo.value)


def test_validate_rejects_none_for_required_field():
    with pytest.raises(CredentialShapeError) as excinfo:
        USERNAME_PASSWORD.validate({"username": None, "password": "hunter2"})
    assert "username" in str(excinfo.value)


def test_validate_accepts_optional_field_absent():
    """``login_url`` and ``mfa_secret`` are optional; omitting them is fine."""
    USERNAME_PASSWORD.validate({"username": "u", "password": "p"})


def test_validate_accepts_optional_field_present():
    USERNAME_PASSWORD.validate(
        {"username": "u", "password": "p", "login_url": "https://substack.com/sign-in"}
    )


# ---------------------------------------------------------------------------
# Validator: type checks
# ---------------------------------------------------------------------------

def test_validate_rejects_wrong_field_type():
    with pytest.raises(CredentialShapeError) as excinfo:
        USERNAME_PASSWORD.validate({"username": 1234, "password": "hunter2"})
    msg = str(excinfo.value)
    assert "username" in msg
    assert "str" in msg


def test_validate_rejects_bool_where_int_declared():
    """``bool`` is a subclass of ``int`` in Python. We reject it
    explicitly so a True/False slip doesn't become 1/0 in storage."""
    custom = CredentialShape(
        shape_type="custom_int",
        description="test",
        required_fields=("count",),
        field_types={"count": int},
    )
    with pytest.raises(CredentialShapeError) as excinfo:
        custom.validate({"count": True})
    assert "bool" in str(excinfo.value)


def test_validate_accepts_list_for_list_typed_field():
    """``session_cookie`` declares ``cookie_jar: list`` — the
    Playwright/Puppeteer storage_state shape."""
    SESSION_COOKIE.validate(
        {
            "domain": "substack.com",
            "cookie_jar": [{"name": "session", "value": "abc", "domain": ".substack.com"}],
        }
    )


def test_validate_rejects_string_for_list_typed_field():
    with pytest.raises(CredentialShapeError) as excinfo:
        SESSION_COOKIE.validate(
            {"domain": "substack.com", "cookie_jar": "should-be-list"}
        )
    assert "cookie_jar" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Validator: unexpected fields
# ---------------------------------------------------------------------------

def test_validate_rejects_unexpected_field():
    """Surplus fields are caught at store time — otherwise an operator
    typo (``passwrod`` instead of ``password``) would land a
    silently-required field as an unknown one and the credential would
    fail at retrieve/use time, far from the source of the bug."""
    with pytest.raises(CredentialShapeError) as excinfo:
        USERNAME_PASSWORD.validate(
            {"username": "u", "password": "p", "passwrod": "typo"}
        )
    msg = str(excinfo.value)
    assert "passwrod" in msg
    assert "unexpected" in msg.lower()


def test_validate_accepts_extra_field_via_extra_slot():
    """Shapes declare an optional ``extra: dict`` slot for free-form
    additional data callers may need (provider-specific config). That
    keeps the validator strict while leaving an escape hatch."""
    USERNAME_PASSWORD.validate(
        {
            "username": "u",
            "password": "p",
            "extra": {"workspace_slug": "sonder-uncertainly"},
        }
    )


def test_validate_ignores_reserved_internal_fields():
    """``__shape__`` and ``__stored_at__`` are written by the storage
    wrapper for round-trip integrity. They must not trip the
    unexpected-field check or every retrieve would fail."""
    USERNAME_PASSWORD.validate(
        {
            "username": "u",
            "password": "p",
            "__shape__": "username_password",
            "__stored_at__": "2026-05-22T12:00:00+00:00",
        }
    )


# ---------------------------------------------------------------------------
# Validator: non-mapping inputs
# ---------------------------------------------------------------------------

def test_validate_rejects_non_mapping_input():
    """A common shape-bug is passing a string or list where a dict was
    intended (e.g. ``store_credential(..., values="hunter2")`` instead
    of ``values={"password": "hunter2"}``)."""
    with pytest.raises(CredentialShapeError) as excinfo:
        USERNAME_PASSWORD.validate("hunter2")
    assert "dict" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Specific shape sanity checks (these guard against silent renames)
# ---------------------------------------------------------------------------

def test_api_key_shape_requires_api_key_field():
    assert "api_key" in API_KEY.required_fields


def test_oauth_token_shape_requires_access_token():
    assert "access_token" in OAUTH_TOKEN.required_fields


def test_username_password_shape_requires_both():
    assert set(USERNAME_PASSWORD.required_fields) == {"username", "password"}


def test_session_cookie_shape_requires_domain_and_jar():
    assert set(SESSION_COOKIE.required_fields) == {"domain", "cookie_jar"}


def test_browser_profile_ref_requires_backend_and_id():
    assert set(BROWSER_PROFILE_REF.required_fields) == {"backend", "profile_id"}


# ---------------------------------------------------------------------------
# CredentialShapeMismatchError is a subclass of CredentialShapeError
# ---------------------------------------------------------------------------

def test_mismatch_error_is_subclass_of_shape_error():
    """Lets callers catch the broader category if they want to."""
    assert issubclass(CredentialShapeMismatchError, CredentialShapeError)
    # And CredentialShapeError subclasses ValueError so legacy
    # except-ValueError sites don't need to be rewritten.
    assert issubclass(CredentialShapeError, ValueError)
