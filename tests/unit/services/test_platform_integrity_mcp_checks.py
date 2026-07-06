"""Tests for the split MCP integrity-check sub-buckets.

The previous `_check_mcp_instances` emitted a single
`mcp.tools.discovered_nonempty` check that conflated three distinct
failure modes:
  1. Discovery has never run (instance.last_tool_sync IS NULL).
  2. Discovery hard-failed (instance.status == 'error').
  3. Discovery succeeded but the server returned 0 tools.

After splitting, each is its own check key with tailored remediation:
  * `mcp.discovery.never_ran`
  * `mcp.discovery.failed`
  * `mcp.tools.discovered_nonempty` (now only the true-empty case)

These tests pin each branch + the recommendation text so an operator
reading the /status report can tell which failure mode they're in.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import (
    Ecosystem,
    MCPDiscoveredTool,
    MCPServerDefinition,
    MCPServerInstance,
)
from modules.services.platform_integrity_service import PlatformIntegrityService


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
        name=f"MCPInt-{uuid4().hex[:6]}",
        slug=f"mcp-int-{uuid4().hex[:6]}",
        description="mcp integrity check test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _make_instance(
    db,
    ecosystem,
    *,
    status: str = "active",
    last_tool_sync: datetime | None = None,
    enabled: bool = True,
    last_error: str | None = None,
) -> MCPServerInstance:
    """Helper: create an MCPServerInstance + its definition."""
    definition = MCPServerDefinition(
        name=f"def-{uuid4().hex[:6]}",
        display_name="Test MCP Definition",
        description="integrity check fixture",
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
        instance_name=f"inst-{uuid4().hex[:6]}",
        status=status,
        connection_config={"url": f"http://test-{uuid4().hex[:4]}/mcp"},
        is_active=enabled,
        last_tool_sync=last_tool_sync,
        last_error=last_error,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)
    return instance


def _add_tool(db, instance: MCPServerInstance) -> MCPDiscoveredTool:
    """Helper: register one MCPDiscoveredTool for an instance."""
    tool = MCPDiscoveredTool(
        server_instance_id=instance.id,
        tool_name=f"tool-{uuid4().hex[:6]}",
        description="integrity check fixture tool",
        input_schema={"type": "object", "properties": {}},
    )
    db.add(tool)
    db.commit()
    return tool


def _find_check(results, key: str):
    """Helper: return the first CheckResult with the given key, or None."""
    for r in results:
        if r.check_key == key:
            return r
    return None


# ---------------------------------------------------------------------------
# mcp.discovery.never_ran
# ---------------------------------------------------------------------------


def test_never_ran_passes_when_all_instances_have_synced(db, ecosystem):
    """All instances have a last_tool_sync timestamp → never_ran=pass."""
    inst = _make_instance(
        db, ecosystem,
        status="active",
        last_tool_sync=datetime.now(timezone.utc),
    )
    _add_tool(db, inst)

    service = PlatformIntegrityService(db)
    results = service._check_mcp_instances(scope="ecosystem", ecosystem_id=ecosystem.id)

    never_ran = _find_check(results, "mcp.discovery.never_ran")
    assert never_ran is not None
    assert never_ran.status == "pass"


def test_never_ran_warns_during_warmup_window(db, ecosystem):
    """Instance with last_tool_sync IS NULL but updated within 10-minute
    warmup window → never_ran=warn (informational, not failure)."""
    # Brand-new instance: last_tool_sync IS NULL, updated_at is fresh.
    _make_instance(db, ecosystem, status="active", last_tool_sync=None)

    service = PlatformIntegrityService(db)
    results = service._check_mcp_instances(scope="ecosystem", ecosystem_id=ecosystem.id)

    never_ran = _find_check(results, "mcp.discovery.never_ran")
    assert never_ran is not None
    # Just-created instance is within warmup → warn, not fail
    assert never_ran.status == "warn"


def test_never_ran_fails_past_warmup_window(db, ecosystem):
    """Instance with last_tool_sync IS NULL and updated_at >10 min ago
    → never_ran=fail with actionable recommendation."""
    inst = _make_instance(db, ecosystem, status="active", last_tool_sync=None)

    # Manually push updated_at past the warmup window.
    inst.updated_at = datetime.now(timezone.utc) - timedelta(minutes=30)
    db.commit()

    service = PlatformIntegrityService(db)
    results = service._check_mcp_instances(scope="ecosystem", ecosystem_id=ecosystem.id)

    never_ran = _find_check(results, "mcp.discovery.never_ran")
    assert never_ran is not None
    assert never_ran.status == "fail"
    assert "discovery has not run" in never_ran.message.lower()
    # The recommendations must point the operator at the actionable next step.
    assert any("manual sync" in r.lower() or "sync tools" in r.lower()
               for r in never_ran.recommendations)


# ---------------------------------------------------------------------------
# mcp.discovery.failed
# ---------------------------------------------------------------------------


def test_discovery_failed_passes_when_no_instance_in_error(db, ecosystem):
    """No instance has status='error' → discovery.failed=pass."""
    inst = _make_instance(
        db, ecosystem,
        status="healthy",
        last_tool_sync=datetime.now(timezone.utc),
    )
    _add_tool(db, inst)

    service = PlatformIntegrityService(db)
    results = service._check_mcp_instances(scope="ecosystem", ecosystem_id=ecosystem.id)

    failed = _find_check(results, "mcp.discovery.failed")
    assert failed is not None
    assert failed.status == "pass"


def test_discovery_failed_fails_when_instance_in_error_status(db, ecosystem):
    """status='error' → discovery.failed=fail with the last_error surfaced."""
    _make_instance(
        db, ecosystem,
        status="error",
        last_tool_sync=datetime.now(timezone.utc),
        last_error="Tool discovery returned 0 tools (server unreachable)",
    )

    service = PlatformIntegrityService(db)
    results = service._check_mcp_instances(scope="ecosystem", ecosystem_id=ecosystem.id)

    failed = _find_check(results, "mcp.discovery.failed")
    assert failed is not None
    assert failed.status == "fail"
    # Instance diagnostics include the last_error for the operator
    assert failed.details.get("instances")
    first = failed.details["instances"][0]
    assert first.get("last_error") == "Tool discovery returned 0 tools (server unreachable)"


# ---------------------------------------------------------------------------
# mcp.tools.discovered_nonempty (the true "empty after success" case)
# ---------------------------------------------------------------------------


def test_discovered_nonempty_passes_when_all_instances_have_tools(db, ecosystem):
    """Instance synced + has ≥1 MCPDiscoveredTool → discovered_nonempty=pass."""
    inst = _make_instance(
        db, ecosystem,
        status="healthy",
        last_tool_sync=datetime.now(timezone.utc),
    )
    _add_tool(db, inst)

    service = PlatformIntegrityService(db)
    results = service._check_mcp_instances(scope="ecosystem", ecosystem_id=ecosystem.id)

    nonempty = _find_check(results, "mcp.tools.discovered_nonempty")
    assert nonempty is not None
    assert nonempty.status == "pass"


def test_discovered_nonempty_fails_when_synced_instance_has_zero_tools(db, ecosystem):
    """Synced instance, non-error status, but 0 tool rows → fail.
    This is the true 'server returned 0 tools or schema validation dropped
    everything' case — distinct from 'never ran' and 'discovery failed'."""
    _make_instance(
        db, ecosystem,
        status="active",
        last_tool_sync=datetime.now(timezone.utc),
    )
    # Deliberately no _add_tool call.

    service = PlatformIntegrityService(db)
    results = service._check_mcp_instances(scope="ecosystem", ecosystem_id=ecosystem.id)

    nonempty = _find_check(results, "mcp.tools.discovered_nonempty")
    assert nonempty is not None
    assert nonempty.status == "fail"
    assert "zero tools" in nonempty.message.lower()
    # Recommendation must point at the right diagnostic, not at "wait for
    # warmup" (the warmup-vs-real-empty conflation that the split fixes).
    joined_recs = " ".join(nonempty.recommendations).lower()
    assert (
        "schema validation" in joined_recs
        or "tools_skipped_invalid_schema" in joined_recs
        or "published tool list" in joined_recs
    )


# ---------------------------------------------------------------------------
# Ensure split keys do NOT cross-trigger
# ---------------------------------------------------------------------------


def test_error_instance_only_triggers_discovery_failed_not_nonempty(db, ecosystem):
    """An instance in 'error' status with 0 tools must register as
    discovery.failed=fail AND discovered_nonempty=pass. The previous
    coarse check fired both together; the split ensures operators don't
    see two failures for one underlying problem."""
    _make_instance(
        db, ecosystem,
        status="error",
        last_tool_sync=datetime.now(timezone.utc),
        last_error="connection refused",
    )
    # No tools added.

    service = PlatformIntegrityService(db)
    results = service._check_mcp_instances(scope="ecosystem", ecosystem_id=ecosystem.id)

    failed = _find_check(results, "mcp.discovery.failed")
    nonempty = _find_check(results, "mcp.tools.discovered_nonempty")
    never_ran = _find_check(results, "mcp.discovery.never_ran")

    assert failed is not None and failed.status == "fail"
    # Status-error instances are accounted for under discovery.failed, not
    # double-counted here.
    assert nonempty is not None and nonempty.status == "pass"
    # And the instance has synced, so never_ran is pass.
    assert never_ran is not None and never_ran.status == "pass"
