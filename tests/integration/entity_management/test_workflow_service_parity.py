"""Integration tests: WorkflowService against a real Postgres DB.

Pins:
  * create writes a complete LangGraphWorkflow row with the canonical
    column set populated.
  * upsert_by_slug is idempotent (no duplicate rows on re-run).
  * update() respects bump_version semantics.
  * is_system rows are 403-blocked from update by default; allow_system
    opts in.
  * IGNORE_FIELDS (version, updated_at, etc.) cannot be set via the
    updates blob -- the service ignores them.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


def test_create_persists_canonical_row(rollback_session, fresh_ecosystem):
    from modules.models import LangGraphWorkflow
    from modules.services.entity_management import WorkflowService

    service = WorkflowService(
        db=rollback_session,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    result = service.create(
        ecosystem_id=fresh_ecosystem.id,
        name="Parity Workflow",
        slug="parity-workflow",
        description="Pin row shape",
        reactflow_definition={"nodes": [], "edges": []},
        langgraph_definition={"nodes": []},
        fields={
            "is_active": True,
            "is_public": False,
            "schedule_cron": "@daily",
            "timeout_seconds": 1800,
            "max_retries": 5,
            "circuit_breaker_enabled": True,
            "circuit_breaker_max_failures": 7,
        },
    )
    assert result.success, result.error

    persisted = (
        rollback_session.query(LangGraphWorkflow)
        .filter(
            LangGraphWorkflow.ecosystem_id == fresh_ecosystem.id,
            LangGraphWorkflow.slug == "parity-workflow",
        )
        .first()
    )
    assert persisted is not None
    assert persisted.name == "Parity Workflow"
    assert persisted.is_active is True
    assert persisted.is_public is False
    assert persisted.schedule_cron == "@daily"
    assert persisted.timeout_seconds == 1800
    assert persisted.max_retries == 5
    assert persisted.circuit_breaker_enabled is True
    assert persisted.circuit_breaker_max_failures == 7


def test_create_normalizes_explicit_slug(rollback_session, fresh_ecosystem):
    """An explicit but messy slug is slugified, not stored verbatim.

    Pre-fix the service only ``.strip()``'d an explicit slug, so an API/MCP
    caller could persist ``"My Messy Slug!!"`` (spaces, caps, punctuation)
    which then breaks slug-based lookup/routing. The derived (name-only) path
    already slugified; this pins parity for the explicit path.
    """
    from modules.models import LangGraphWorkflow
    from modules.services.entity_management import WorkflowService

    service = WorkflowService(
        db=rollback_session,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    result = service.create(
        ecosystem_id=fresh_ecosystem.id,
        name="Messy Name",
        slug="My Messy Slug!!",
        reactflow_definition={"nodes": [], "edges": []},
        langgraph_definition={"nodes": []},
    )
    assert result.success, result.error

    persisted = (
        rollback_session.query(LangGraphWorkflow)
        .filter(
            LangGraphWorkflow.ecosystem_id == fresh_ecosystem.id,
            LangGraphWorkflow.slug == "my-messy-slug",
        )
        .first()
    )
    assert persisted is not None, "explicit slug should be normalized to 'my-messy-slug'"
    assert persisted.slug == "my-messy-slug"


def test_create_rejects_duplicate_slug(rollback_session, fresh_ecosystem):
    from modules.services.entity_management import WorkflowService

    service = WorkflowService(
        db=rollback_session, skip_versioning=True, skip_lifecycle_hooks=True
    )
    first = service.create(
        ecosystem_id=fresh_ecosystem.id,
        name="Duplicate",
        slug="duplicate",
        reactflow_definition={"nodes": []},
        langgraph_definition={"nodes": []},
    )
    second = service.create(
        ecosystem_id=fresh_ecosystem.id,
        name="Duplicate",
        slug="duplicate",
        reactflow_definition={"nodes": []},
        langgraph_definition={"nodes": []},
    )
    assert first.success
    assert not second.success
    assert "already exists" in (second.error or "")


def test_update_bumps_version(rollback_session, fresh_ecosystem):
    from modules.models import LangGraphWorkflow
    from modules.services.entity_management import WorkflowService

    service = WorkflowService(
        db=rollback_session, skip_versioning=True, skip_lifecycle_hooks=True
    )
    create_result = service.create(
        ecosystem_id=fresh_ecosystem.id,
        name="Bumping",
        slug="bumping",
        reactflow_definition={"nodes": []},
        langgraph_definition={"nodes": []},
    )
    workflow = create_result.entity
    # default version after create is 1.
    starting_version = workflow.version

    update_result = service.update(
        workflow_id=workflow.id,
        updates={"description": "First update"},
    )
    assert update_result.success
    persisted = rollback_session.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow.id
    ).first()
    assert persisted.version == starting_version + 1


def test_update_without_bump(rollback_session, fresh_ecosystem):
    """Seeders pass bump_version=False; the row keeps its current version."""
    from modules.models import LangGraphWorkflow
    from modules.services.entity_management import WorkflowService

    service = WorkflowService(
        db=rollback_session, skip_versioning=True, skip_lifecycle_hooks=True
    )
    create_result = service.create(
        ecosystem_id=fresh_ecosystem.id,
        name="No Bump",
        slug="no-bump",
        reactflow_definition={"nodes": []},
        langgraph_definition={"nodes": []},
    )
    workflow = create_result.entity
    starting_version = workflow.version

    update_result = service.update(
        workflow_id=workflow.id,
        updates={"description": "seed pass"},
        bump_version=False,
    )
    assert update_result.success
    persisted = rollback_session.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow.id
    ).first()
    assert persisted.version == starting_version


def test_update_blocks_system_workflow_by_default(rollback_session, fresh_ecosystem):
    from modules.services.entity_management import WorkflowService

    service = WorkflowService(
        db=rollback_session, skip_versioning=True, skip_lifecycle_hooks=True
    )
    create_result = service.create(
        ecosystem_id=fresh_ecosystem.id,
        name="System Pinned",
        slug="system-pinned",
        reactflow_definition={"nodes": []},
        langgraph_definition={"nodes": []},
        fields={"is_system": True},
    )
    assert create_result.success

    # Default allow_system=False -- update must refuse.
    update_result = service.update(
        workflow_id=create_result.entity.id,
        updates={"description": "Tampering attempt"},
    )
    assert not update_result.success
    assert "system" in (update_result.error or "").lower()


def test_upsert_by_slug_idempotent(rollback_session, fresh_ecosystem):
    from modules.models import LangGraphWorkflow
    from modules.services.entity_management import WorkflowService

    service = WorkflowService(
        db=rollback_session, skip_versioning=True, skip_lifecycle_hooks=True
    )
    first = service.upsert_by_slug(
        ecosystem_id=fresh_ecosystem.id,
        slug="ups-flow",
        name="Upsert Flow",
        reactflow_definition={"nodes": []},
        langgraph_definition={"nodes": []},
    )
    second = service.upsert_by_slug(
        ecosystem_id=fresh_ecosystem.id,
        slug="ups-flow",
        name="Upsert Flow",
        reactflow_definition={"nodes": []},
        langgraph_definition={"nodes": []},
    )
    assert first.success and second.success
    rows = rollback_session.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == fresh_ecosystem.id,
        LangGraphWorkflow.slug == "ups-flow",
    ).all()
    assert len(rows) == 1


def test_update_ignores_blacklisted_fields(rollback_session, fresh_ecosystem):
    """version is in IGNORE_FIELDS; seeder code sets it directly post-call."""
    from modules.models import LangGraphWorkflow
    from modules.services.entity_management import WorkflowService

    service = WorkflowService(
        db=rollback_session, skip_versioning=True, skip_lifecycle_hooks=True
    )
    create_result = service.create(
        ecosystem_id=fresh_ecosystem.id,
        name="Ignore Field",
        slug="ignore-field",
        reactflow_definition={"nodes": []},
        langgraph_definition={"nodes": []},
    )
    workflow = create_result.entity
    starting_version = workflow.version

    # Try to set version through the updates blob -- service should ignore.
    update_result = service.update(
        workflow_id=workflow.id,
        updates={"version": 999, "description": "Side-channel test"},
        bump_version=False,
    )
    assert update_result.success
    persisted = rollback_session.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow.id
    ).first()
    # version must NOT jump to 999; the field went through IGNORE_FIELDS.
    assert persisted.version == starting_version
    assert persisted.description == "Side-channel test"
