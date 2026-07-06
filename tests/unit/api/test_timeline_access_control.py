"""
Access-control tests for the timeline endpoints.

Regression coverage for tenant-isolation gaps. Two waves are pinned here:

1. Read endpoints (security follow-up to PR #1144): four timeline read
   endpoints returned cross-tenant data to *any* authenticated user because
   they never checked ecosystem membership.

       GET /timeline/agent/{agent_id}
       GET /timeline/agent/{agent_id}/graph
       GET /timeline/event/{event_id}
       GET /timeline/event/{event_id}/tree

   Each now derives the owning ecosystem from the row (Agent.ecosystem_id /
   AgentEvent.ecosystem_id) and enforces
   ``require_ecosystem_membership_or_superuser`` — mirroring the already-guarded
   ``/timeline/ecosystem/{ecosystem_id}`` endpoints.

2. The aggregate/write endpoint:

       POST /timeline/aggregate

   triggered ``EventAggregator`` work with no auth at all — with
   ``ecosystem_id=None`` it spans *every* tenant (an unauthenticated,
   cross-tenant, resource-consuming mutation). It now requires authentication
   and scopes authorization: membership for an ``ecosystem_id`` (or the
   ``agent_id``'s owning ecosystem), and superuser for cross-tenant runs.

Contract asserted here:
- unauthenticated            -> 401 (the auth dependency is wired)
- authenticated non-member   -> 403 (membership is enforced)
- agent/event does not exist -> 404 (existence is not leaked to non-members)
- member or superuser        -> 200 (legitimate callers still get data)

These run with a fake DB session injected via ``dependency_overrides`` so the
guard logic is exercised deterministically without touching real rows — while
still going through FastAPI's real dependency resolution (so a missing
``Depends(current_active_user)`` would surface as a failure, not a pass).
"""

import types

import pytest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.api import timeline as timeline_module
from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import Agent, AgentEvent, Ecosystem, UserEcosystemMembership


# The ecosystem that owns the test agent/event. The caller-under-test is a
# member of it only in the "member"/"superuser" scenarios.
OWNER_ECOSYSTEM_ID = 7

AGENT_PATHS = ["/timeline/agent/1", "/timeline/agent/1/graph"]
EVENT_PATHS = ["/timeline/event/evt-1", "/timeline/event/evt-1/tree"]
ALL_PATHS = AGENT_PATHS + EVENT_PATHS


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

def _user(user_id: int, *, is_superuser: bool = False):
    return types.SimpleNamespace(
        id=user_id, is_superuser=is_superuser, email=f"user{user_id}@test.local"
    )


def _agent_row():
    return types.SimpleNamespace(id=1, ecosystem_id=OWNER_ECOSYSTEM_ID, name="A", slug="a")


def _event_row():
    # agent_id/source_* are None so get_event's metadata enrichment is a no-op,
    # and root_event_id is None so get_event_tree roots on event_id itself.
    return types.SimpleNamespace(
        event_id="evt-1",
        ecosystem_id=OWNER_ECOSYSTEM_ID,
        agent_id=None,
        root_event_id=None,
        event_metadata={},
        source_type=None,
        source_id=None,
    )


def _ecosystem_row():
    return types.SimpleNamespace(id=OWNER_ECOSYSTEM_ID, slug="eco7")


def _membership_row():
    return types.SimpleNamespace(effective_access_tier="member")


class _FakeQuery:
    """Minimal SQLAlchemy ``Query`` stand-in returning canned terminals."""

    def __init__(self, first_value=None, all_value=None):
        self._first = first_value
        self._all = all_value if all_value is not None else []

    # All chaining methods are no-ops that return self.
    def filter(self, *args, **kwargs):
        return self

    def filter_by(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def offset(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def first(self):
        return self._first

    def all(self):
        return list(self._all)

    def scalar(self):
        return 0


class _FakeSession:
    """Dispatches ``db.query(Model)`` to a canned ``(first, all)`` per model."""

    def __init__(self, results):
        # results: {model_class: (first_value, all_value)}
        self._results = results

    def query(self, *entities):
        entity = entities[0] if entities else None
        for model, (first_value, all_value) in self._results.items():
            if entity is model:
                return _FakeQuery(first_value, all_value)
        # Unknown entity (e.g. func.count(...)) — empty, scalar 0.
        return _FakeQuery(None, [])

    def close(self):
        pass


def _make_client(results, user=None):
    """Mount the timeline router with overridden get_db / current_active_user.

    Pass ``user=None`` to leave authentication un-overridden (so the real
    ``current_active_user`` runs and rejects the token-less request with 401).
    """
    app = FastAPI()
    app.include_router(timeline_module.router)
    app.dependency_overrides[get_db] = lambda: _FakeSession(results)
    if user is not None:
        app.dependency_overrides[current_active_user] = lambda: user
    return TestClient(app)


def _results(*, agent, event, membership):
    return {
        Agent: (agent, []),
        AgentEvent: (event, []),
        UserEcosystemMembership: (membership, []),
        Ecosystem: (_ecosystem_row(), []),
    }


# ---------------------------------------------------------------------------
# Read endpoints
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", ALL_PATHS)
def test_requires_authentication(path):
    """No token -> 401: the auth dependency is actually wired on each endpoint."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=None)
    client = _make_client(results, user=None)  # do NOT override current_active_user
    resp = client.get(path)
    assert resp.status_code == 401


@pytest.mark.parametrize("path", ALL_PATHS)
def test_non_member_is_forbidden(path):
    """Authenticated user with no membership row -> 403 (cross-tenant blocked)."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=None)
    client = _make_client(results, user=_user(99, is_superuser=False))
    resp = client.get(path)
    assert resp.status_code == 403


@pytest.mark.parametrize("path", ALL_PATHS)
def test_missing_row_returns_404(path):
    """Nonexistent agent/event -> 404, raised before the membership check."""
    results = _results(agent=None, event=None, membership=None)
    client = _make_client(results, user=_user(99, is_superuser=False))
    resp = client.get(path)
    assert resp.status_code == 404


@pytest.mark.parametrize(
    "user",
    [
        _user(5, is_superuser=False),  # member of OWNER_ECOSYSTEM_ID (membership present)
        _user(1, is_superuser=True),   # platform superuser (bypasses membership)
    ],
    ids=["member", "superuser"],
)
def test_event_tree_allows_member_and_superuser(user):
    """Members and superusers reach the data (200) for an event tree."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=_membership_row())
    client = _make_client(results, user=user)
    resp = client.get("/timeline/event/evt-1/tree")
    assert resp.status_code == 200
    assert resp.json() == {"nodes": [], "edges": []}


@pytest.mark.parametrize(
    "user",
    [
        _user(5, is_superuser=False),  # member
        _user(1, is_superuser=True),   # superuser
    ],
    ids=["member", "superuser"],
)
def test_agent_graph_allows_member_and_superuser(user):
    """Members and superusers reach the data (200) for an agent timeline graph."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=_membership_row())
    client = _make_client(results, user=user)
    with patch.object(timeline_module, "EventAggregator") as MockAggregator:
        MockAggregator.return_value.get_timeline.return_value = []
        resp = client.get("/timeline/agent/1/graph")
    assert resp.status_code == 200
    assert resp.json() == {"nodes": [], "edges": []}


# ---------------------------------------------------------------------------
# Aggregate / write endpoint  (POST /timeline/aggregate)
# ---------------------------------------------------------------------------

def _agg_counts():
    """A minimal aggregate result shaped like EventAggregator's return."""
    return {
        "messages": 1,
        "tasks": 0,
        "tool_calls": 0,
        "logs": 0,
        "documents": 0,
        "content": 0,
        "summaries": 0,
        "memories": 0,
        "notifications": 0,
        "avatars": 0,
        "degradation": 0,
        "total": 1,
    }


def test_aggregate_requires_authentication():
    """No token -> 401, before any aggregation work (and before the body matters)."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=None)
    client = _make_client(results, user=None)  # real current_active_user runs
    resp = client.post("/timeline/aggregate", json={"ecosystem_id": 1})
    assert resp.status_code == 401


def test_aggregate_non_member_with_ecosystem_id_forbidden():
    """A logged-in non-member targeting a specific ecosystem is forbidden."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=None)
    client = _make_client(results, user=_user(99, is_superuser=False))
    with patch.object(timeline_module, "EventAggregator") as MockAggregator:
        resp = client.post("/timeline/aggregate", json={"ecosystem_id": OWNER_ECOSYSTEM_ID})
    assert resp.status_code == 403
    # Authorization fails before any aggregation runs.
    MockAggregator.assert_not_called()


def test_aggregate_member_with_ecosystem_id_allows():
    """A member of the targeted ecosystem may aggregate it (scoped to that eco)."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=_membership_row())
    client = _make_client(results, user=_user(5, is_superuser=False))
    with patch.object(timeline_module, "EventAggregator") as MockAggregator:
        MockAggregator.return_value.aggregate_recent_events.return_value = _agg_counts()
        resp = client.post("/timeline/aggregate", json={"ecosystem_id": OWNER_ECOSYSTEM_ID})
    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    MockAggregator.return_value.aggregate_recent_events.assert_called_once()
    assert (
        MockAggregator.return_value.aggregate_recent_events.call_args.kwargs["ecosystem_id"]
        == OWNER_ECOSYSTEM_ID
    )


def test_aggregate_non_superuser_cross_tenant_forbidden():
    """No ecosystem_id and no agent_id -> cross-tenant aggregation; a
    non-superuser is forbidden (membership can't scope it)."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=None)
    client = _make_client(results, user=_user(99, is_superuser=False))
    with patch.object(timeline_module, "EventAggregator") as MockAggregator:
        resp = client.post("/timeline/aggregate", json={})
    assert resp.status_code == 403
    MockAggregator.assert_not_called()


def test_aggregate_superuser_cross_tenant_allows():
    """A superuser may trigger cross-tenant aggregation over every ecosystem."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=None)
    client = _make_client(results, user=_user(1, is_superuser=True))
    with patch.object(timeline_module, "EventAggregator") as MockAggregator:
        MockAggregator.return_value.aggregate_recent_events.return_value = _agg_counts()
        resp = client.post("/timeline/aggregate", json={})
    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    MockAggregator.return_value.aggregate_recent_events.assert_called_once()
    assert (
        MockAggregator.return_value.aggregate_recent_events.call_args.kwargs["ecosystem_id"]
        is None
    )


def test_aggregate_agent_id_member_allows():
    """agent_id without ecosystem_id derives the agent's ecosystem; a member
    of that ecosystem is allowed."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=_membership_row())
    client = _make_client(results, user=_user(5, is_superuser=False))
    with patch.object(timeline_module, "EventAggregator") as MockAggregator:
        MockAggregator.return_value.aggregate_recent_events.return_value = _agg_counts()
        resp = client.post("/timeline/aggregate", json={"agent_id": 1})
    assert resp.status_code == 200
    MockAggregator.return_value.aggregate_recent_events.assert_called_once()


def test_aggregate_agent_id_non_member_forbidden():
    """Non-member of the agent's owning ecosystem is forbidden."""
    results = _results(agent=_agent_row(), event=_event_row(), membership=None)
    client = _make_client(results, user=_user(99, is_superuser=False))
    with patch.object(timeline_module, "EventAggregator") as MockAggregator:
        resp = client.post("/timeline/aggregate", json={"agent_id": 1})
    assert resp.status_code == 403
    MockAggregator.assert_not_called()


def test_aggregate_agent_id_unknown_returns_404():
    """agent_id that resolves to no agent -> 404 (can't derive an eco to scope)."""
    results = _results(agent=None, event=_event_row(), membership=None)
    client = _make_client(results, user=_user(99, is_superuser=False))
    with patch.object(timeline_module, "EventAggregator") as MockAggregator:
        resp = client.post("/timeline/aggregate", json={"agent_id": 999})
    assert resp.status_code == 404
    MockAggregator.assert_not_called()
