"""Phase 2: ActivityQueryService visibility (fail-closed).

Covers the security-critical access decisions, which raise ActivityAccessError
*before* any query executes (so a MagicMock db is fine), plus principal
construction. The authorized success path (member sees ecosystem rows) is
verified live post-deploy.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.timeline.activity_query_service import (
    ActivityAccessError,
    ActivityFilters,
    ActivityPrincipal,
    ActivityQueryService,
)


def _svc():
    return ActivityQueryService(MagicMock())


# ─── fail-closed scope decisions ──────────────────────────────────────────────


def test_platform_requires_platform_ok():
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1}))  # not platform_ok
    with pytest.raises(ActivityAccessError):
        _svc().query(p, ActivityFilters(scope="platform"))


def test_ecosystem_requires_membership():
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1}))
    with pytest.raises(ActivityAccessError):
        _svc().query(p, ActivityFilters(scope="ecosystem", ecosystem_id=2))


def test_ecosystem_requires_ecosystem_id():
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1}))
    with pytest.raises(ActivityAccessError):
        _svc().query(p, ActivityFilters(scope="ecosystem"))


def test_agent_requires_agent_id():
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1}))
    with pytest.raises(ActivityAccessError):
        _svc().query(p, ActivityFilters(scope="agent"))


def test_invalid_scope_raises():
    p = ActivityPrincipal(is_superuser=True, platform_ok=True)
    with pytest.raises(ActivityAccessError):
        _svc().query(p, ActivityFilters(scope="bogus"))


def test_agent_in_other_ecosystem_denied():
    svc = ActivityQueryService(MagicMock())
    # target agent lives in ecosystem 2; principal only sees ecosystem 1
    svc.db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
        id=9, ecosystem_id=2
    )
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1}))
    with pytest.raises(ActivityAccessError):
        svc.query(p, ActivityFilters(scope="agent", agent_id=9))


# ─── principal construction / visibility ──────────────────────────────────────


def test_superuser_principal_is_platform():
    p = ActivityPrincipal(is_superuser=True, platform_ok=True)
    assert p.may_read_ecosystem(999) is True


def test_member_visibility():
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1, 4}))
    assert p.may_read_ecosystem(1) is True
    assert p.may_read_ecosystem(4) is True
    assert p.may_read_ecosystem(2) is False
    assert p.may_read_ecosystem(None) is False


def test_from_agent_admin_system_is_platform():
    db = MagicMock()
    agent = SimpleNamespace(is_platform_agent=True, ecosystem_id=1)
    admin_eco = SimpleNamespace(id=1)
    db.query.return_value.filter.return_value.first.side_effect = [agent, admin_eco]
    p = ActivityPrincipal.from_agent(db, agent_id=5, ecosystem_id=1)
    assert p.is_platform_agent is True
    assert p.platform_ok is True


def test_from_agent_regular_is_scoped():
    db = MagicMock()
    agent = SimpleNamespace(is_platform_agent=False, ecosystem_id=2)
    admin_eco = SimpleNamespace(id=1)
    db.query.return_value.filter.return_value.first.side_effect = [agent, admin_eco]
    p = ActivityPrincipal.from_agent(db, agent_id=5, ecosystem_id=2)
    assert p.platform_ok is False
    assert p.may_read_ecosystem(2) is True
    assert p.may_read_ecosystem(99) is False


# ─── status filter wiring (Phase D review polish) ─────────────────────────────


def _chainable_svc():
    """A service whose query builder returns itself for each chained call, so we
    can inspect which filter clauses were applied without a real DB."""
    svc = ActivityQueryService(MagicMock())
    q = svc.db.query.return_value
    for method in ("filter", "order_by", "offset", "limit"):
        getattr(q, method).return_value = q
    q.count.return_value = 0
    q.all.return_value = []
    return svc, q


def _applied_filter_clauses(q):
    return [str(c.args[0]) for c in q.filter.call_args_list if c.args]


def test_status_filter_applied_when_set():
    svc, q = _chainable_svc()
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1}))
    svc.query(p, ActivityFilters(scope="ecosystem", ecosystem_id=1, status="failed"))
    assert any("agent_events.status" in cl for cl in _applied_filter_clauses(q))


def test_status_filter_absent_when_unset():
    svc, q = _chainable_svc()
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1}))
    svc.query(p, ActivityFilters(scope="ecosystem", ecosystem_id=1))
    assert not any("agent_events.status" in cl for cl in _applied_filter_clauses(q))
