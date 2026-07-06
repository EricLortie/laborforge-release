"""
Unit tests for per-tenant kind enablement
(``modules.api._provider_kinds.enablement``).

These exercise the resolution logic against a fake DB session so the
tests don't need a real Postgres instance — the actual
``Ecosystem.enabled_integration_kinds`` column comes online via the
PR 7 migration; the resolution semantics live entirely in this module.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from modules.api._provider_kinds.enablement import (
    KindDisabledError,
    get_enabled_kinds_for_ecosystem,
    is_kind_enabled,
    require_kind_enabled,
)


def _db_with_ecosystem(ecosystem):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = ecosystem
    return db


# ─── get_enabled_kinds_for_ecosystem ─────────────────────────────────


def test_null_column_returns_none_all_enabled():
    eco = SimpleNamespace(enabled_integration_kinds=None)
    db = _db_with_ecosystem(eco)
    assert get_enabled_kinds_for_ecosystem(db, ecosystem_id=42) is None


def test_empty_list_returns_empty_set_nothing_enabled():
    eco = SimpleNamespace(enabled_integration_kinds=[])
    db = _db_with_ecosystem(eco)
    assert get_enabled_kinds_for_ecosystem(db, ecosystem_id=42) == set()


def test_non_empty_list_returns_string_set():
    eco = SimpleNamespace(
        enabled_integration_kinds=["calendar", "email"]
    )
    db = _db_with_ecosystem(eco)
    assert get_enabled_kinds_for_ecosystem(db, ecosystem_id=42) == {
        "calendar",
        "email",
    }


def test_missing_ecosystem_returns_empty_set_locked_out():
    """Defensive: if we can't find the ecosystem, fail closed.

    A non-existent ecosystem hitting the kind routes is almost
    certainly a malformed header — better to surface "not enabled"
    than fail open and accidentally serve another tenant's surface.
    """
    db = _db_with_ecosystem(None)
    assert get_enabled_kinds_for_ecosystem(db, ecosystem_id=999) == set()


def test_attribute_missing_treated_as_null():
    """Pre-PR-7 ecosystems won't have the attribute. The resolver should
    treat that the same as NULL (all enabled)."""
    eco = SimpleNamespace()  # no enabled_integration_kinds attribute
    db = _db_with_ecosystem(eco)
    assert get_enabled_kinds_for_ecosystem(db, ecosystem_id=42) is None


# ─── is_kind_enabled ─────────────────────────────────────────────────


def test_is_enabled_when_column_is_null():
    eco = SimpleNamespace(enabled_integration_kinds=None)
    db = _db_with_ecosystem(eco)
    assert is_kind_enabled(db, 42, "calendar") is True
    assert is_kind_enabled(db, 42, "anything_at_all") is True


def test_is_enabled_only_if_in_allowlist():
    eco = SimpleNamespace(enabled_integration_kinds=["calendar"])
    db = _db_with_ecosystem(eco)
    assert is_kind_enabled(db, 42, "calendar") is True
    assert is_kind_enabled(db, 42, "email") is False


def test_empty_allowlist_disables_everything():
    eco = SimpleNamespace(enabled_integration_kinds=[])
    db = _db_with_ecosystem(eco)
    assert is_kind_enabled(db, 42, "calendar") is False


# ─── require_kind_enabled ────────────────────────────────────────────


def test_require_passes_when_enabled():
    eco = SimpleNamespace(enabled_integration_kinds=["calendar"])
    db = _db_with_ecosystem(eco)
    # Should NOT raise.
    require_kind_enabled(db, 42, "calendar")


def test_require_raises_kind_disabled_error_when_disabled():
    eco = SimpleNamespace(enabled_integration_kinds=["email"])
    db = _db_with_ecosystem(eco)
    with pytest.raises(KindDisabledError) as exc_info:
        require_kind_enabled(db, 42, "calendar")
    err = exc_info.value
    assert err.status_code == 404
    assert err.kind == "calendar"
    assert err.ecosystem_id == 42


def test_kind_disabled_error_detail_body_is_structured():
    """The 404 body is a dict, not a plain string, so frontend can
    distinguish 'kind disabled' from 'kind unknown' at parse time."""
    eco = SimpleNamespace(enabled_integration_kinds=[])
    db = _db_with_ecosystem(eco)
    with pytest.raises(KindDisabledError) as exc_info:
        require_kind_enabled(db, 42, "messaging")
    detail = exc_info.value.detail
    assert isinstance(detail, dict)
    assert detail["error"] == "integration_kind_disabled"
    assert detail["kind"] == "messaging"
    assert detail["ecosystem_id"] == 42
    assert "enable it" in detail["message"]


def test_kind_disabled_error_is_an_http_exception():
    """The factory's existing flow re-raises HTTPExceptions; ensure ours
    inherits cleanly so FastAPI's exception handler picks it up."""
    eco = SimpleNamespace(enabled_integration_kinds=[])
    db = _db_with_ecosystem(eco)
    with pytest.raises(HTTPException):
        require_kind_enabled(db, 42, "anything")
