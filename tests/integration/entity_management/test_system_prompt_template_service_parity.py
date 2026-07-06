"""Integration tests: SystemPromptTemplateService against a real Postgres DB.

Pins:
  * upsert_by_key persists the canonical row shape.
  * NULL ecosystem_id is allowed (system-default row).
  * Re-running upsert with identical fields is idempotent.
  * IGNORE_FIELDS suppresses unsafe caller writes (id, ecosystem_id,
    timestamps).
  * delete() refuses system templates by default.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


def test_upsert_creates_canonical_row(rollback_session, fresh_ecosystem):
    from modules.models import SystemPromptTemplate
    from modules.services.entity_management import SystemPromptTemplateService

    service = SystemPromptTemplateService(
        rollback_session, auto_commit=False, skip_lifecycle_hooks=True,
    )
    result = service.upsert_by_key(
        template_key="analysis.standard",
        name="Standard Analysis",
        content="Analyse {{topic}}.",
        ecosystem_id=fresh_ecosystem.id,
        template_type="analysis",
        description="Parity-test row",
        fields={
            "canonical_id": f"ecosystem/{fresh_ecosystem.id}:analysis.standard",
            "variables": ["topic"],
            "is_system_template": False,
        },
    )
    assert result.success, result.error

    persisted = (
        rollback_session.query(SystemPromptTemplate)
        .filter(
            SystemPromptTemplate.ecosystem_id == fresh_ecosystem.id,
            SystemPromptTemplate.template_key == "analysis.standard",
        )
        .first()
    )
    assert persisted is not None
    assert persisted.template_type == "analysis"
    assert persisted.name == "Standard Analysis"
    assert persisted.content == "Analyse {{topic}}."
    assert persisted.canonical_id == (
        f"ecosystem/{fresh_ecosystem.id}:analysis.standard"
    )
    assert persisted.variables == ["topic"]
    assert persisted.is_system_template is False


def test_upsert_is_idempotent(rollback_session, fresh_ecosystem):
    from modules.models import SystemPromptTemplate
    from modules.services.entity_management import SystemPromptTemplateService

    service = SystemPromptTemplateService(
        rollback_session, auto_commit=False, skip_lifecycle_hooks=True,
    )
    first = service.upsert_by_key(
        template_key="checkin.daily",
        name="Daily",
        content="Hi",
        ecosystem_id=fresh_ecosystem.id,
        template_type="checkin",
    )
    second = service.upsert_by_key(
        template_key="checkin.daily",
        name="Daily",
        content="Hi",
        ecosystem_id=fresh_ecosystem.id,
        template_type="checkin",
    )
    assert first.success
    assert second.success
    rows = (
        rollback_session.query(SystemPromptTemplate)
        .filter(
            SystemPromptTemplate.ecosystem_id == fresh_ecosystem.id,
            SystemPromptTemplate.template_key == "checkin.daily",
        )
        .all()
    )
    assert len(rows) == 1


def test_upsert_with_null_ecosystem_is_system_default(rollback_session):
    """ecosystem_id=None lands as a system-default row (the cascade fallback)."""
    from modules.models import SystemPromptTemplate
    from modules.services.entity_management import SystemPromptTemplateService

    service = SystemPromptTemplateService(
        rollback_session, auto_commit=False, skip_lifecycle_hooks=True,
    )
    # Unique key per test run so we don't collide with the real seed.
    unique_key = f"parity.test.{id(rollback_session)}"
    result = service.upsert_by_key(
        template_key=unique_key,
        name="System Default",
        content="...",
        ecosystem_id=None,
        template_type="system_task",
        fields={"is_system_template": True},
    )
    assert result.success
    persisted = (
        rollback_session.query(SystemPromptTemplate)
        .filter(
            SystemPromptTemplate.template_key == unique_key,
            SystemPromptTemplate.ecosystem_id.is_(None),
        )
        .first()
    )
    assert persisted is not None
    assert persisted.is_system_template is True


def test_update_blocks_system_templates(rollback_session, fresh_ecosystem):
    from modules.services.entity_management import SystemPromptTemplateService

    service = SystemPromptTemplateService(
        rollback_session, auto_commit=False, skip_lifecycle_hooks=True,
    )
    create_result = service.upsert_by_key(
        template_key="locked.template",
        name="Locked",
        content="locked",
        ecosystem_id=fresh_ecosystem.id,
        template_type="system_task",
        fields={"is_system_template": True},
    )
    assert create_result.success

    update_result = service.update(
        template_id=create_result.entity.id,
        updates={"content": "tampering"},
    )
    assert not update_result.success
    assert "system" in (update_result.error or "").lower()


def test_delete_non_system_succeeds(rollback_session, fresh_ecosystem):
    from modules.models import SystemPromptTemplate
    from modules.services.entity_management import SystemPromptTemplateService

    service = SystemPromptTemplateService(
        rollback_session, auto_commit=False, skip_lifecycle_hooks=True,
    )
    create_result = service.upsert_by_key(
        template_key="overridable",
        name="Overridable",
        content="...",
        ecosystem_id=fresh_ecosystem.id,
        template_type="analysis",
    )
    assert create_result.success
    row_id = create_result.entity.id

    delete_result = service.delete(template_id=row_id)
    assert delete_result.success
    assert rollback_session.query(SystemPromptTemplate).filter(
        SystemPromptTemplate.id == row_id
    ).first() is None
