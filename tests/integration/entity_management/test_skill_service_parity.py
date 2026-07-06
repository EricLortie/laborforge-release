"""Integration tests: SkillService.upsert_by_slug against a real Postgres DB.

Pins the contract the package-apply path depends on:

  * upsert_by_slug persists the canonical row shape.
  * Idempotent re-run preserves the row count.
  * Re-run with a changed field updates in place.
  * Defaults populate (visibility, is_active) when caller doesn't supply.
  * fields blob passthrough -- only SKILL_ROW_FIELDS make it onto the row.
  * IGNORE_FIELDS (execution_count, last_executed_at, etc.) suppressed.
  * is_published False -> True transition auto-stamps published_at.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


def test_upsert_persists_canonical_row(rollback_session, fresh_ecosystem):
    from modules.models import Skill
    from modules.services.skill_service import SkillService

    service = SkillService(rollback_session, ecosystem_id=fresh_ecosystem.id)
    result = service.upsert_by_slug(
        slug="parity-skill",
        name="Parity Skill",
        prompt_template="Do the thing with {{input}}.",
        description="Integration parity test skill",
        fields={
            "category": "discovery",
            "tags": ["test", "parity"],
            "version": "1.2.3",
            "visibility": "ecosystem",
            "icon": "test_tube",
        },
    )
    assert result.success, result.error
    assert result.created

    persisted = (
        rollback_session.query(Skill)
        .filter(
            Skill.ecosystem_id == fresh_ecosystem.id,
            Skill.slug == "parity-skill",
        )
        .first()
    )
    assert persisted is not None
    assert persisted.name == "Parity Skill"
    assert persisted.prompt_template == "Do the thing with {{input}}."
    assert persisted.category == "discovery"
    assert persisted.tags == ["test", "parity"]
    assert persisted.version == "1.2.3"
    assert persisted.visibility == "ecosystem"
    # Service-defaulted values.
    assert persisted.is_active is True
    assert persisted.is_system is False


def test_upsert_is_idempotent(rollback_session, fresh_ecosystem):
    from modules.models import Skill
    from modules.services.skill_service import SkillService

    service = SkillService(rollback_session, ecosystem_id=fresh_ecosystem.id)
    first = service.upsert_by_slug(
        slug="idem-skill",
        name="Idem",
        prompt_template="...",
    )
    second = service.upsert_by_slug(
        slug="idem-skill",
        name="Idem",
        prompt_template="...",
    )
    assert first.success and second.success
    assert first.created
    # Second call: identical fields; no diff detected.
    assert not second.created

    rows = (
        rollback_session.query(Skill)
        .filter(
            Skill.ecosystem_id == fresh_ecosystem.id,
            Skill.slug == "idem-skill",
        )
        .all()
    )
    assert len(rows) == 1


def test_upsert_updates_in_place(rollback_session, fresh_ecosystem):
    from modules.services.skill_service import SkillService

    service = SkillService(rollback_session, ecosystem_id=fresh_ecosystem.id)
    service.upsert_by_slug(
        slug="update-skill",
        name="Original",
        prompt_template="v1",
        fields={"category": "old"},
    )
    second = service.upsert_by_slug(
        slug="update-skill",
        name="Renamed",
        prompt_template="v2",
        fields={"category": "new"},
    )
    assert second.success
    assert second.updated
    assert second.entity.name == "Renamed"
    assert second.entity.prompt_template == "v2"
    assert second.entity.category == "new"


def test_ignore_fields_suppress_runtime_state(rollback_session, fresh_ecosystem):
    """Caller blobs cannot set execution_count / last_executed_at / fork_count."""
    from modules.services.skill_service import SkillService

    service = SkillService(rollback_session, ecosystem_id=fresh_ecosystem.id)
    result = service.upsert_by_slug(
        slug="locked-runtime",
        name="Locked",
        prompt_template="...",
        fields={
            "category": "allowed",       # ROW_FIELD
            "execution_count": 9999,      # IGNORE_FIELDS
            "last_executed_at": "now",    # IGNORE_FIELDS
            "fork_count": 50,             # IGNORE_FIELDS
            "id": 12345,                  # IGNORE_FIELDS
        },
    )
    assert result.success
    assert result.entity.category == "allowed"
    # Runtime fields default to 0; the bogus values didn't reach the row.
    assert result.entity.execution_count == 0
    assert result.entity.fork_count == 0
    assert result.entity.last_executed_at is None


def test_is_published_transition_stamps_published_at(
    rollback_session, fresh_ecosystem,
):
    """First time is_published goes True, the service stamps published_at."""
    from modules.services.skill_service import SkillService

    service = SkillService(rollback_session, ecosystem_id=fresh_ecosystem.id)
    create = service.upsert_by_slug(
        slug="publishable",
        name="Publishable",
        prompt_template="...",
    )
    assert create.success
    assert create.entity.is_published is False
    assert create.entity.published_at is None

    publish = service.upsert_by_slug(
        slug="publishable",
        name="Publishable",
        prompt_template="...",
        fields={"is_published": True},
    )
    assert publish.success
    assert publish.entity.is_published is True
    assert publish.entity.published_at is not None


def test_required_fields_validation(rollback_session, fresh_ecosystem):
    from modules.services.skill_service import SkillService

    service = SkillService(rollback_session, ecosystem_id=fresh_ecosystem.id)

    assert not service.upsert_by_slug(
        slug="", name="X", prompt_template="x",
    ).success
    assert not service.upsert_by_slug(
        slug="x", name="", prompt_template="x",
    ).success
    assert not service.upsert_by_slug(
        slug="x", name="X", prompt_template="",
    ).success
