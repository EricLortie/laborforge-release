"""Integration tests: MCPInstanceService against a real Postgres DB.

Pins:
  * upsert_by_instance_name persists the canonical row shape.
  * NULL ecosystem_id is allowed (platform-wide instance).
  * Re-running upsert with identical fields is idempotent.
  * Re-running with changed fields applies the update in place.
  * find_or_create_for_definition uses (definition_id, ecosystem_id,
    region) composite lookup and auto-generates instance_name.
  * IGNORE_FIELDS suppresses runtime-state writes -- last_health_check,
    oauth_status, telemetry counters can't be set via the fields blob.
  * set_status flips status (and optionally last_error) idempotently.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


def test_upsert_persists_canonical_row(
    rollback_session, fresh_ecosystem, fresh_mcp_definition,
):
    from modules.models import MCPServerInstance
    from modules.services.entity_management import MCPInstanceService

    service = MCPInstanceService(rollback_session, auto_commit=False)
    result = service.upsert_by_instance_name(
        instance_name=f"mcp-test-eco-{fresh_ecosystem.id}",
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
        fields={
            "connection_config": {"url": "https://example.test"},
            "secrets": {"api_key": "redacted"},
            "region": "us-east-1",
            "cpu_limit": 0.5,
            "memory_limit_mb": 512,
            "base_action_point_cost": 5,
            "daily_call_quota": 1000,
        },
    )
    assert result.success, result.error
    assert result.created

    persisted = (
        rollback_session.query(MCPServerInstance)
        .filter(
            MCPServerInstance.instance_name == f"mcp-test-eco-{fresh_ecosystem.id}",
        )
        .first()
    )
    assert persisted is not None
    assert persisted.definition_id == fresh_mcp_definition.id
    assert persisted.ecosystem_id == fresh_ecosystem.id
    assert persisted.connection_config == {"url": "https://example.test"}
    assert persisted.region == "us-east-1"
    assert persisted.cpu_limit == 0.5
    assert persisted.memory_limit_mb == 512
    # Service-defaulted columns when caller didn't pass them.
    assert persisted.status == "pending"
    assert persisted.is_active is True


def test_upsert_with_null_ecosystem_is_platform_wide(
    rollback_session, fresh_mcp_definition,
):
    """ecosystem_id=None lands as a platform-wide row."""
    from modules.models import MCPServerInstance
    from modules.services.entity_management import MCPInstanceService

    service = MCPInstanceService(rollback_session, auto_commit=False)
    result = service.upsert_by_instance_name(
        instance_name=f"{fresh_mcp_definition.name}-platform",
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=None,
    )
    assert result.success
    persisted = (
        rollback_session.query(MCPServerInstance)
        .filter(MCPServerInstance.id == result.entity.id)
        .first()
    )
    assert persisted is not None
    assert persisted.ecosystem_id is None


def test_upsert_is_idempotent(
    rollback_session, fresh_ecosystem, fresh_mcp_definition,
):
    from modules.models import MCPServerInstance
    from modules.services.entity_management import MCPInstanceService

    service = MCPInstanceService(rollback_session, auto_commit=False)
    name = f"mcp-idem-{fresh_ecosystem.id}"

    first = service.upsert_by_instance_name(
        instance_name=name,
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
    )
    second = service.upsert_by_instance_name(
        instance_name=name,
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
    )
    assert first.success and second.success
    assert first.created
    # Second call: same fields, no change.
    assert not second.created
    assert not second.updated

    rows = (
        rollback_session.query(MCPServerInstance)
        .filter(MCPServerInstance.instance_name == name)
        .all()
    )
    assert len(rows) == 1


def test_upsert_updates_in_place_when_fields_differ(
    rollback_session, fresh_ecosystem, fresh_mcp_definition,
):
    from modules.services.entity_management import MCPInstanceService

    service = MCPInstanceService(rollback_session, auto_commit=False)
    name = f"mcp-update-{fresh_ecosystem.id}"

    service.upsert_by_instance_name(
        instance_name=name,
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
        fields={"region": "us-east-1", "cpu_limit": 0.5},
    )
    second = service.upsert_by_instance_name(
        instance_name=name,
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
        fields={"region": "eu-west-1", "cpu_limit": 2.0},
    )
    assert second.success
    assert second.updated
    assert second.entity.region == "eu-west-1"
    assert second.entity.cpu_limit == 2.0


def test_ignore_fields_suppress_runtime_state_writes(
    rollback_session, fresh_ecosystem, fresh_mcp_definition,
):
    """Caller blobs cannot overwrite health-check / OAuth / telemetry state."""
    from modules.services.entity_management import MCPInstanceService

    service = MCPInstanceService(rollback_session, auto_commit=False)
    result = service.upsert_by_instance_name(
        instance_name=f"mcp-ignore-{fresh_ecosystem.id}",
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
        fields={
            # ROW_FIELD -- accepted
            "status": "external",
            # IGNORE_FIELDS -- dropped
            "last_health_check": "2099-01-01",
            "oauth_status": "authenticated",
            "total_calls_today": 9999,
            "avg_cost_per_call": 100,
        },
    )
    assert result.success
    assert result.entity.status == "external"
    # Runtime fields were NOT set by the caller blob.
    assert result.entity.oauth_status != "authenticated"
    assert result.entity.total_calls_today == 0


def test_find_or_create_for_definition_uses_composite_key(
    rollback_session, fresh_ecosystem, fresh_mcp_definition,
):
    from modules.models import MCPServerInstance
    from modules.services.entity_management import MCPInstanceService

    service = MCPInstanceService(rollback_session, auto_commit=False)
    result = service.find_or_create_for_definition(
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
        region="us-west-2",
    )
    assert result.success
    # instance_name auto-generated from the pattern; should contain
    # the definition name + ecosystem id.
    assert fresh_mcp_definition.name in result.entity.instance_name
    assert str(fresh_ecosystem.id) in result.entity.instance_name
    assert result.entity.region == "us-west-2"

    # Re-run with same composite key -> finds the existing row.
    second = service.find_or_create_for_definition(
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
        region="us-west-2",
    )
    assert second.success
    assert second.entity.id == result.entity.id


def test_set_status_flips_status_and_last_error(
    rollback_session, fresh_ecosystem, fresh_mcp_definition,
):
    from modules.services.entity_management import MCPInstanceService

    service = MCPInstanceService(rollback_session, auto_commit=False)
    create = service.upsert_by_instance_name(
        instance_name=f"mcp-status-{fresh_ecosystem.id}",
        definition_id=fresh_mcp_definition.id,
        ecosystem_id=fresh_ecosystem.id,
    )
    assert create.success

    flip = service.set_status(
        instance_id=create.entity.id,
        status="error",
        last_error="connection refused",
    )
    assert flip.success
    assert flip.updated
    assert create.entity.status == "error"
    assert create.entity.last_error == "connection refused"

    # Idempotent re-flip with same status -> no_change.
    second = service.set_status(
        instance_id=create.entity.id,
        status="error",
        last_error="connection refused",
    )
    assert second.success
    assert not second.updated
