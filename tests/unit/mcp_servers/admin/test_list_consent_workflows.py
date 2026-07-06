"""Unit tests for the `list_consent_workflows` admin MCP tool.

`get_consent_workflow_status` only takes a specific record/agent id, so
during the 2026-05-12 investigation there was no platform-wide way to ask
"how is consent progressing across all agents?" — the operator had to
drop to SQL. This tool fills that gap.

These tests pin:

- Counts rollup is over the full population (not the truncated record window)
- Stages histogram surfaces stuck-at-zero patterns (the 2026-05-12 case:
  21 agents in_progress, all with stages_count=0 because LLM calls were
  timing out before any stage advanced)
- The stalled-only filter restricts the record window to non-terminal
  rows older than the stall threshold
- Ecosystem filter narrows correctly
- Records are returned oldest-first so stalled rows surface at the top
- Defensive: empty DB returns an honest empty payload, not an exception
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def admin_server_instance():
    """Build just enough of the admin server to call the tool."""
    # The tool is a method on AdminServer (via its mixin chain). We need
    # an instance that has the method bound, but we don't need any of
    # the server's MCP wiring for this unit test.
    from modules.mcp_servers.admin.server import AdminServer

    inst = object.__new__(AdminServer)  # bypass __init__ — avoids MCP setup
    return inst


def _consent_record(
    *,
    rec_id: int,
    agent_id: int,
    agent_slug: str,
    status: str,
    stages: int = 0,
    minutes_ago: float = 0.0,
    decision_at: datetime = None,
    ecosystem_id: int = 1,
):
    """Stand-in for AgentConsentRecord with related Agent."""
    rec = MagicMock()
    rec.id = rec_id
    rec.agent_id = agent_id
    rec.consent_status = status
    rec.onboarding_stages_completed = [f"stage_{i}" for i in range(stages)]
    rec.updated_at = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    rec.decision_at = decision_at

    rec.agent = MagicMock()
    rec.agent.slug = agent_slug
    rec.agent.ecosystem_id = ecosystem_id

    return rec


def _patch_db_query(records):
    """Patch SessionLocal to return a session whose query returns `records`."""
    db = MagicMock()
    q = MagicMock()
    q.join.return_value = q
    q.filter.return_value = q
    q.all.return_value = records
    db.query.return_value = q
    db.rollback = MagicMock()
    db.close = MagicMock()
    return patch(
        "modules.database.SessionLocal",
        return_value=db,
    )


# ---------------------------------------------------------------------------
# Headline case — the 2026-05-12 shape
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_2026_05_12_consent_shape(admin_server_instance):
    """21 in_progress (all stages=0), 19 pending, 23 exempt, 0 consented."""
    records = (
        [_consent_record(rec_id=i, agent_id=i, agent_slug=f"agent-{i}",
                         status="in_progress", stages=0,
                         minutes_ago=15.0) for i in range(1, 22)]
        + [_consent_record(rec_id=100 + i, agent_id=100 + i,
                           agent_slug=f"pending-{i}", status="pending",
                           stages=0, minutes_ago=34.0) for i in range(1, 20)]
        + [_consent_record(rec_id=200 + i, agent_id=200 + i,
                           agent_slug=f"exempt-{i}", status="exempt",
                           stages=0, minutes_ago=0.0) for i in range(1, 24)]
    )

    with _patch_db_query(records):
        result = await admin_server_instance.list_consent_workflows()

    assert result["success"] is True
    assert result["total"] == 21 + 19 + 23
    assert result["counts"]["in_progress"] == 21
    assert result["counts"]["pending"] == 19
    assert result["counts"]["exempt"] == 23
    # The smoking-gun shape — every active record has zero stages done.
    assert result["stages_distribution"][0] == 21 + 19 + 23
    # Oldest non-terminal is the pending bucket (34 min ago).
    assert result["oldest_non_terminal_minutes"] >= 30.0


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stalled_only_filter_restricts_records(admin_server_instance):
    """include_stalled_only excludes terminal AND fresh records."""
    records = [
        # Stalled — non-terminal AND old.
        _consent_record(rec_id=1, agent_id=1, agent_slug="stuck",
                        status="in_progress", minutes_ago=120.0),
        # Fresh — non-terminal but recent.
        _consent_record(rec_id=2, agent_id=2, agent_slug="fresh",
                        status="in_progress", minutes_ago=2.0),
        # Terminal — completed long ago.
        _consent_record(rec_id=3, agent_id=3, agent_slug="done",
                        status="consented", minutes_ago=200.0),
    ]
    with _patch_db_query(records):
        result = await admin_server_instance.list_consent_workflows(
            include_stalled_only=True, stall_minutes=30,
        )

    # Counts rollup is unchanged (covers the full population).
    assert result["counts"]["in_progress"] == 2
    assert result["counts"]["consented"] == 1
    # But only the stalled row appears in records.
    assert result["records_returned"] == 1
    assert result["records"][0]["agent_slug"] == "stuck"


@pytest.mark.asyncio
async def test_records_sorted_oldest_first(admin_server_instance):
    records = [
        _consent_record(rec_id=1, agent_id=1, agent_slug="newer",
                        status="in_progress", minutes_ago=5.0),
        _consent_record(rec_id=2, agent_id=2, agent_slug="older",
                        status="in_progress", minutes_ago=60.0),
    ]
    with _patch_db_query(records):
        result = await admin_server_instance.list_consent_workflows()

    slugs = [r["agent_slug"] for r in result["records"]]
    assert slugs[0] == "older"
    assert slugs[1] == "newer"


@pytest.mark.asyncio
async def test_limit_caps_records_but_not_counts(admin_server_instance):
    records = [
        _consent_record(rec_id=i, agent_id=i, agent_slug=f"a-{i}",
                        status="pending", minutes_ago=10.0)
        for i in range(1, 100)
    ]
    with _patch_db_query(records):
        result = await admin_server_instance.list_consent_workflows(limit=10)

    assert result["counts"]["pending"] == 99   # Full population
    assert result["records_returned"] == 10    # Truncated window
    assert result["records_capped_at_limit"] is True


# ---------------------------------------------------------------------------
# Defensive
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_empty_population_returns_honest_zero(admin_server_instance):
    """No records — return zeros, not an error."""
    with _patch_db_query([]):
        result = await admin_server_instance.list_consent_workflows()

    assert result["success"] is True
    assert result["total"] == 0
    assert result["counts"] == {}
    assert result["oldest_non_terminal_minutes"] is None
    assert result["records"] == []


# ---------------------------------------------------------------------------
# scope='platform' — bypass the MCP framework's auto-injected ecosystem_id
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scope_platform_overrides_injected_ecosystem_id(
    admin_server_instance,
):
    """Regression guard: on the 2026-05-12 audit the tool silently filtered
    to admin eco only because the MCP framework auto-injects the calling
    agent's ``ecosystem_id`` into the args dict regardless of what the
    caller passed. ``scope='platform'`` is the explicit override that
    must win.

    The fake DB returns rows from multiple ecosystems; we assert the tool
    surfaces all of them and the response's ``filters.ecosystem_id`` is
    None (signaling no filter was applied).
    """
    records = [
        _consent_record(rec_id=1, agent_id=1, agent_slug="a1",
                        status="pending", ecosystem_id=1),
        _consent_record(rec_id=2, agent_id=2, agent_slug="a2",
                        status="in_progress", ecosystem_id=5),
        _consent_record(rec_id=3, agent_id=3, agent_slug="a3",
                        status="exempt", ecosystem_id=9),
    ]
    with _patch_db_query(records):
        result = await admin_server_instance.list_consent_workflows(
            scope="platform",
            ecosystem_id=1,  # Should be ignored when scope='platform'
        )

    assert result["success"] is True
    assert result["total"] == 3
    assert result["filters"]["scope"] == "platform"
    # The filter echo MUST be None — the tool clears it when scope=platform.
    # Without this, operators auditing the response can't tell whether they
    # got a filtered or full-platform view.
    assert result["filters"]["ecosystem_id"] is None


@pytest.mark.asyncio
async def test_scope_ecosystem_default_respects_filter(admin_server_instance):
    """Default ``scope='ecosystem'`` still applies the ecosystem_id filter
    as before — backwards-compatible with all existing callers."""
    records = [
        _consent_record(rec_id=1, agent_id=1, agent_slug="a1",
                        status="pending", ecosystem_id=1),
    ]
    with _patch_db_query(records):
        result = await admin_server_instance.list_consent_workflows(
            ecosystem_id=1,
        )

    assert result["filters"]["scope"] == "ecosystem"
    assert result["filters"]["ecosystem_id"] == 1
