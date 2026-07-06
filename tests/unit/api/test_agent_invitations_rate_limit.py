"""Unit tests for the per-user / per-ecosystem invite rate limit on
``POST /api/agent-invitations/invite`` (B-11 in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

The plan calls out unbounded invite creation as a spam vector. The
helper ``_check_invite_rate_limits`` enforces a rolling-24h cap per
user and per ecosystem; the API endpoint calls it after the standard
access check. These tests pin the helper in isolation — verifying the
exact count-based behavior — so the API surface stays small and the
caps are easy to tune later.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from modules.api import agent_invitations as ai


def _mock_db_with_counts(*, user_count: int, eco_count: int):
    """Return a MagicMock ``db`` whose ``.query().filter().count()``
    chain returns ``user_count`` on the first call (user-scoped query)
    and ``eco_count`` on the second (ecosystem-scoped query)."""
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.count.side_effect = [user_count, eco_count]
    db.query.return_value = chain
    return db


def test_rate_limit_under_caps_returns_silently():
    db = _mock_db_with_counts(
        user_count=ai._INVITE_DAILY_CAP_PER_USER - 1,
        eco_count=ai._INVITE_DAILY_CAP_PER_ECOSYSTEM - 1,
    )
    # Must NOT raise.
    ai._check_invite_rate_limits(db, ecosystem_id=1, user_id=7)


def test_rate_limit_at_user_cap_raises_429():
    db = _mock_db_with_counts(
        user_count=ai._INVITE_DAILY_CAP_PER_USER,
        eco_count=0,
    )
    with pytest.raises(HTTPException) as ex:
        ai._check_invite_rate_limits(db, ecosystem_id=1, user_id=7)
    assert ex.value.status_code == 429
    assert "per user" in ex.value.detail


def test_rate_limit_at_ecosystem_cap_raises_429():
    db = _mock_db_with_counts(
        user_count=0,
        eco_count=ai._INVITE_DAILY_CAP_PER_ECOSYSTEM,
    )
    with pytest.raises(HTTPException) as ex:
        ai._check_invite_rate_limits(db, ecosystem_id=1, user_id=7)
    assert ex.value.status_code == 429
    assert "per ecosystem" in ex.value.detail


def test_rate_limit_user_cap_checked_before_ecosystem_cap():
    """The user-scoped count is the first chain.count() call. If both
    caps are at threshold, the user-scoped 429 fires first — keeps the
    error message specific to the smallest scope that's blocking."""
    db = _mock_db_with_counts(
        user_count=ai._INVITE_DAILY_CAP_PER_USER,
        eco_count=ai._INVITE_DAILY_CAP_PER_ECOSYSTEM,
    )
    with pytest.raises(HTTPException) as ex:
        ai._check_invite_rate_limits(db, ecosystem_id=1, user_id=7)
    assert "per user" in ex.value.detail


def test_rate_limit_caps_are_sane_constants():
    """Guard against accidental zeroing of the caps (which would lock
    out all invites)."""
    assert ai._INVITE_DAILY_CAP_PER_USER >= 1
    assert ai._INVITE_DAILY_CAP_PER_ECOSYSTEM >= ai._INVITE_DAILY_CAP_PER_USER
