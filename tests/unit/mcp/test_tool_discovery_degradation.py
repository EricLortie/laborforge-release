"""Tests for the tool-discovery DegradationState integration.

When MCP tool discovery hard-fails for an instance (server unreachable,
all retries exhausted, or 0 tools with no prior catalog),
`tool_discovery._upsert_tool_discovery_degradation` writes a
DegradationState row scoped to that instance so:

  * The autonomous recovery system has a queryable signal independent of
    MCPServerInstance.status.
  * The /status integrity check `mcp.discovery.failed` has an
    authoritative source.

On the next successful discovery,
`tool_discovery._recover_tool_discovery_degradation` flips the state
back to HEALTHY — but only for rows we own (triggered_by=tool_discovery).
Circuit-breaker rows must be left alone, otherwise a tool-call
circuit-open could be silently recovered by an unrelated discovery
success.

Tests cover the helpers in isolation; integration with discover_and_sync_tools
is covered by the existing tool_discovery integration tests under
tests/integration/mcp/.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.mcp.tool_discovery import (
    _recover_tool_discovery_degradation,
    _upsert_tool_discovery_degradation,
)
from modules.models import (
    DegradationEvent,
    DegradationState,
    Ecosystem,
    MCPServerDefinition,
    MCPServerInstance,
)
from modules.services.degradation_thresholds import (
    DegradationScope,
    DegradationStatus,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def ecosystem(db):
    eco = Ecosystem(
        name=f"MCP-Disc-{uuid4().hex[:6]}",
        slug=f"mcp-disc-{uuid4().hex[:6]}",
        description="mcp discovery degradation test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture
def mcp_instance(db, ecosystem):
    """Real MCPServerInstance + minimal definition for the FK."""
    definition = MCPServerDefinition(
        name=f"test-server-{uuid4().hex[:6]}",
        display_name="Test MCP Server",
        description="discovery degradation tests",
        scope="ecosystem",
        transport_type="http",
        is_internal=True,
    )
    db.add(definition)
    db.commit()
    db.refresh(definition)

    instance = MCPServerInstance(
        definition_id=definition.id,
        ecosystem_id=ecosystem.id,
        instance_name=f"test-instance-{uuid4().hex[:6]}",
        status="active",
        connection_config={"url": "http://test-server:1234/mcp"},
        is_active=True,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)
    return instance


# ---------------------------------------------------------------------------
# _upsert_tool_discovery_degradation
# ---------------------------------------------------------------------------


def test_upsert_creates_new_degraded_state_when_none_exists(db, mcp_instance):
    """First discovery failure on a healthy instance must create a fresh
    DegradationState row marked DEGRADED with triggered_by=tool_discovery."""
    error_msg = "Tool discovery returned 0 tools (server unreachable)"

    _upsert_tool_discovery_degradation(db, mcp_instance.id, error_msg)
    db.commit()

    state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationState.entity_id == mcp_instance.id,
    ).first()

    assert state is not None
    assert state.status == DegradationStatus.DEGRADED.value
    assert state.triggered_by == "tool_discovery"
    assert state.reason == error_msg
    assert state.threshold_key == "mcp_instance.tool_discovery_failures"
    assert state.recovery_mode == "auto"
    assert state.degraded_at is not None

    # And an audit event was emitted
    event = db.query(DegradationEvent).filter(
        DegradationEvent.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationEvent.entity_id == mcp_instance.id,
        DegradationEvent.event_type == "degradation",
    ).first()
    assert event is not None
    assert event.previous_status is None
    assert event.new_status == DegradationStatus.DEGRADED.value


def test_upsert_truncates_long_reason_to_500_chars(db, mcp_instance):
    """A very long error message must not blow past the DB column width."""
    long_msg = "X" * 2000
    _upsert_tool_discovery_degradation(db, mcp_instance.id, long_msg)
    db.commit()

    state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationState.entity_id == mcp_instance.id,
    ).first()
    assert state is not None
    assert len(state.reason) == 500


def test_upsert_refuses_to_stomp_circuit_breaker_state(db, mcp_instance):
    """A discovery failure must NOT overwrite an existing circuit-breaker
    DegradationState — the circuit breaker manages its own row with
    different recovery semantics (DISABLED, manual clearance)."""
    now = datetime.now(timezone.utc)
    cb_state = DegradationState(
        scope=DegradationScope.MCP_INSTANCE.value,
        entity_id=mcp_instance.id,
        status=DegradationStatus.DISABLED.value,
        reason="Circuit breaker opened after 5 consecutive failures",
        triggered_by="circuit_breaker",
        threshold_key="mcp_instance.consecutive_failures",
        disabled_at=now,
        created_at=now,
    )
    db.add(cb_state)
    db.commit()

    # Discovery now fails — must not touch the circuit-breaker row.
    _upsert_tool_discovery_degradation(
        db, mcp_instance.id, "Tool discovery returned 0 tools"
    )
    db.commit()

    state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationState.entity_id == mcp_instance.id,
    ).first()
    assert state is not None
    assert state.triggered_by == "circuit_breaker", (
        "circuit-breaker row was overwritten by tool_discovery"
    )
    assert state.status == DegradationStatus.DISABLED.value
    assert "Circuit breaker opened" in state.reason


def test_upsert_idempotent_when_already_degraded_by_tool_discovery(db, mcp_instance):
    """Re-firing the upsert on a row we already own refreshes the reason
    but emits no duplicate degradation events (only on status transitions)."""
    _upsert_tool_discovery_degradation(db, mcp_instance.id, "first failure")
    db.commit()

    initial_event_count = db.query(DegradationEvent).filter(
        DegradationEvent.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationEvent.entity_id == mcp_instance.id,
    ).count()
    assert initial_event_count == 1

    _upsert_tool_discovery_degradation(db, mcp_instance.id, "second failure")
    db.commit()

    state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationState.entity_id == mcp_instance.id,
    ).first()
    assert state is not None
    assert state.reason == "second failure"

    # No new degradation event — we stayed in DEGRADED, no transition.
    event_count = db.query(DegradationEvent).filter(
        DegradationEvent.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationEvent.entity_id == mcp_instance.id,
    ).count()
    assert event_count == initial_event_count


# ---------------------------------------------------------------------------
# _recover_tool_discovery_degradation
# ---------------------------------------------------------------------------


def test_recover_clears_tool_discovery_state_on_success(db, mcp_instance):
    """A successful discovery after a previous failure must flip our
    DegradationState back to HEALTHY and emit a recovery audit event."""
    _upsert_tool_discovery_degradation(db, mcp_instance.id, "transient unreachable")
    db.commit()

    # Now discovery succeeds:
    _recover_tool_discovery_degradation(db, mcp_instance.id)
    db.commit()

    state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationState.entity_id == mcp_instance.id,
    ).first()
    assert state is not None
    assert state.status == DegradationStatus.HEALTHY.value
    assert state.recovered_at is not None
    assert state.reason == "tool discovery succeeded"

    recovery_event = db.query(DegradationEvent).filter(
        DegradationEvent.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationEvent.entity_id == mcp_instance.id,
        DegradationEvent.event_type == "recovery",
    ).first()
    assert recovery_event is not None
    assert recovery_event.previous_status == DegradationStatus.DEGRADED.value
    assert recovery_event.new_status == DegradationStatus.HEALTHY.value


def test_recover_leaves_circuit_breaker_state_untouched(db, mcp_instance):
    """A discovery success must NOT auto-recover a circuit-breaker
    degradation. Circuit-breaker clearance has its own logic
    (consecutive successes, cooldown) — discovery touching it would
    bypass safety."""
    now = datetime.now(timezone.utc)
    cb_state = DegradationState(
        scope=DegradationScope.MCP_INSTANCE.value,
        entity_id=mcp_instance.id,
        status=DegradationStatus.DISABLED.value,
        reason="Circuit breaker opened",
        triggered_by="circuit_breaker",
        threshold_key="mcp_instance.consecutive_failures",
        disabled_at=now,
        created_at=now,
    )
    db.add(cb_state)
    db.commit()

    _recover_tool_discovery_degradation(db, mcp_instance.id)
    db.commit()

    state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationState.entity_id == mcp_instance.id,
    ).first()
    # Circuit-breaker row is intact
    assert state is not None
    assert state.status == DegradationStatus.DISABLED.value
    assert state.triggered_by == "circuit_breaker"
    assert state.recovered_at is None


def test_recover_is_a_noop_when_no_state_exists(db, mcp_instance):
    """Calling recover on an instance with no DegradationState must not raise."""
    _recover_tool_discovery_degradation(db, mcp_instance.id)
    db.commit()

    state = db.query(DegradationState).filter(
        DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationState.entity_id == mcp_instance.id,
    ).first()
    assert state is None


def test_recover_is_a_noop_when_already_healthy(db, mcp_instance):
    """Calling recover when the state is already HEALTHY emits no
    redundant recovery events."""
    now = datetime.now(timezone.utc)
    state = DegradationState(
        scope=DegradationScope.MCP_INSTANCE.value,
        entity_id=mcp_instance.id,
        status=DegradationStatus.HEALTHY.value,
        triggered_by="tool_discovery",
        created_at=now,
    )
    db.add(state)
    db.commit()

    before_events = db.query(DegradationEvent).filter(
        DegradationEvent.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationEvent.entity_id == mcp_instance.id,
    ).count()

    _recover_tool_discovery_degradation(db, mcp_instance.id)
    db.commit()

    after_events = db.query(DegradationEvent).filter(
        DegradationEvent.scope == DegradationScope.MCP_INSTANCE.value,
        DegradationEvent.entity_id == mcp_instance.id,
    ).count()
    assert after_events == before_events
