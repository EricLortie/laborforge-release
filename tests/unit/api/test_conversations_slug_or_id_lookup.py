"""Regression test for the slug-or-integer-id fallback in _get_conversation_by_slug.

The FE has historically passed integer ids stringified into the {slug} path
param across several routes. Before this fix, every such call 404ed because
the lookup only matched on Conversation.slug. The all-digits fallback unblocks
those callers without affecting normal slug lookups.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from modules.api.conversations import _get_conversation_by_slug


def _fake_db_with_results(*sequential_results):
    """Build a Session mock whose .query(...).filter(...).first() returns the
    given results in order — one per call. Lets us simulate "slug miss, id hit"
    by passing (None, conversation_obj)."""
    db = MagicMock()
    chain = MagicMock()
    db.query.return_value = chain
    chain.filter.return_value = chain
    chain.first.side_effect = list(sequential_results)
    return db


@pytest.fixture
def superuser():
    return SimpleNamespace(is_superuser=True, id=1)


@pytest.fixture
def member():
    return SimpleNamespace(is_superuser=False, id=2)


@pytest.fixture(autouse=True)
def _allow_read(monkeypatch):
    # This suite tests slug-vs-integer-id resolution + fallback, not the read
    # predicate (which has its own tests). _get_conversation_by_slug gained a
    # can_user_read_conversation gate; treat every *found* conversation as
    # readable so the fallback logic is exercised in isolation. (The not-found
    # tests 404 before the gate, so they're unaffected.)
    monkeypatch.setattr(
        "modules.api.access.can_user_read_conversation", lambda *a, **k: True
    )


def test_slug_hit_returns_immediately_without_fallback(member):
    conv = SimpleNamespace(id=1720, slug="aBc123XYZ012")
    db = _fake_db_with_results(conv)  # only ever asked once

    out = _get_conversation_by_slug(db, "aBc123XYZ012", 1, member)
    assert out is conv
    # The fallback query is never built.
    assert db.query.call_count == 1


def test_integer_string_falls_back_to_id_lookup(member):
    conv = SimpleNamespace(id=1720, slug="aBc123XYZ012")
    db = _fake_db_with_results(None, conv)  # slug miss, then id hit

    out = _get_conversation_by_slug(db, "1720", 1, member)
    assert out is conv
    # Two queries: the slug attempt and the id fallback.
    assert db.query.call_count == 2


def test_non_digit_miss_does_not_attempt_id_fallback(member):
    db = _fake_db_with_results(None)  # slug miss, no second attempt

    with pytest.raises(HTTPException) as exc:
        _get_conversation_by_slug(db, "ghost-slug", 1, member)
    assert exc.value.status_code == 404
    assert db.query.call_count == 1


def test_integer_string_miss_both_paths_raises_404(member):
    db = _fake_db_with_results(None, None)

    with pytest.raises(HTTPException) as exc:
        _get_conversation_by_slug(db, "999999", 1, member)
    assert exc.value.status_code == 404
    assert db.query.call_count == 2


def test_superuser_cross_ecosystem_also_uses_fallback(superuser):
    conv = SimpleNamespace(id=1720, slug="aBc123XYZ012")
    db = _fake_db_with_results(None, conv)

    out = _get_conversation_by_slug(db, "1720", 999, superuser, allow_cross_ecosystem=True)
    assert out is conv
    assert db.query.call_count == 2
