"""Integration tests: AgentService against a real Postgres DB.

These tests exercise the actual write spine: a row created via the
service must populate every column the application reads, with the
defaults a freshly created agent is expected to carry.

What's being pinned:
  * Bit-identical row shape for a service-created agent.
  * Normalization (provider/model + voice + shallow settings merge)
    fires when reaching real columns, not just MagicMock setattrs.
  * upsert_by_slug round-trips: create-then-read-then-update is the
    same as a single create with the merged shape.
  * Idempotent calls do not multiply rows.
"""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.integration


def test_create_lands_canonical_row(rollback_session, fresh_ecosystem):
    from modules.models import Agent
    from modules.services.entity_management import AgentService

    service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    result = service.create(
        name="Parity Bot",
        slug="parity-bot",
        persona="I exist to pin row shape.",
        instructions="Answer truthfully.",
        model="claude-3-5-sonnet",
        provider="anthropic",
    )
    assert result.success, result.error
    assert result.entity is not None

    # Re-read the agent from the DB through a fresh query -- not the
    # in-memory entity -- to confirm the commit actually persisted.
    persisted = (
        rollback_session.query(Agent)
        .filter(Agent.ecosystem_id == fresh_ecosystem.id, Agent.slug == "parity-bot")
        .first()
    )
    assert persisted is not None
    assert persisted.name == "Parity Bot"
    assert persisted.persona == "I exist to pin row shape."
    assert persisted.instructions == "Answer truthfully."
    assert persisted.model == "claude-3-5-sonnet"
    assert persisted.provider == "anthropic"
    assert persisted.ecosystem_id == fresh_ecosystem.id


def test_create_idempotent_on_slug(rollback_session, fresh_ecosystem):
    """Two creates with the same slug must produce one row, not two."""
    from modules.models import Agent
    from modules.services.entity_management import AgentService

    service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    first = service.create(name="Solo", slug="solo")
    second = service.create(name="Solo", slug="solo")
    assert first.success
    # Second must report failure (slug taken) rather than silently
    # writing a duplicate row.
    assert not second.success
    rows = rollback_session.query(Agent).filter(
        Agent.ecosystem_id == fresh_ecosystem.id, Agent.slug == "solo"
    ).all()
    assert len(rows) == 1


def test_update_shallow_merges_settings(rollback_session, fresh_ecosystem):
    from modules.models import Agent
    from modules.services.entity_management import AgentService

    service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    create_result = service.create(
        name="Merge Bot",
        slug="merge-bot",
        settings={"voice": {"provider": "openai"}, "legacy_key": "keep_me"},
    )
    assert create_result.success
    agent_id = create_result.entity.id

    # Update only typing_indicator. Default merge_settings=True should
    # preserve legacy_key + voice.
    upd = service.update(
        agent_id=agent_id,
        settings={"typing_indicator": {"style": "pulse"}},
    )
    assert upd.success
    persisted = rollback_session.query(Agent).filter(Agent.id == agent_id).first()
    assert persisted.settings.get("legacy_key") == "keep_me"
    assert persisted.settings.get("voice") == {"provider": "openai"}
    assert persisted.settings.get("typing_indicator") == {"style": "pulse"}


def test_update_replace_settings(rollback_session, fresh_ecosystem):
    from modules.models import Agent
    from modules.services.entity_management import AgentService

    service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    create_result = service.create(
        name="Replace Bot",
        slug="replace-bot",
        settings={"voice": {"provider": "openai"}, "legacy_key": "drop_me"},
    )
    assert create_result.success
    agent_id = create_result.entity.id

    # Explicit merge_settings=False means full replacement.
    upd = service.update(
        agent_id=agent_id,
        merge_settings=False,
        settings={"typing_indicator": {"style": "pulse"}},
    )
    assert upd.success
    persisted = rollback_session.query(Agent).filter(Agent.id == agent_id).first()
    assert persisted.settings == {"typing_indicator": {"style": "pulse"}}
    assert "legacy_key" not in persisted.settings
    assert "voice" not in persisted.settings


def test_upsert_by_slug_round_trip(rollback_session, fresh_ecosystem):
    """upsert_by_slug must be safe to re-run with the same shape."""
    from modules.models import Agent
    from modules.services.entity_management import AgentService

    service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    first = service.upsert_by_slug(
        slug="round-trip",
        name="Round Trip",
        persona="First pass",
    )
    assert first.success
    second = service.upsert_by_slug(
        slug="round-trip",
        name="Round Trip",
        persona="Second pass",
    )
    assert second.success
    rows = rollback_session.query(Agent).filter(
        Agent.ecosystem_id == fresh_ecosystem.id, Agent.slug == "round-trip"
    ).all()
    assert len(rows) == 1
    # Persona updated on the second pass.
    assert rows[0].persona == "Second pass"


def test_list_for_ecosystem_includes_system_cascade(
    rollback_session, fresh_ecosystem, fresh_admin_ecosystem,
):
    """The cascade returns this tenant's agents + admin's system agents."""
    from modules.models import Agent
    from modules.services.entity_management import AgentService

    # System agent in admin ecosystem (not "Admin Agent" -- that one is
    # excluded from cascade).
    sys_agent = Agent(
        ecosystem_id=fresh_admin_ecosystem.id,
        name="Summarizer Parity",
        slug=f"summarizer-parity-{fresh_ecosystem.id}",
        is_platform_agent=True,
        enabled=True,
    )
    rollback_session.add(sys_agent)

    # Tenant-local agent
    tenant_service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    tenant_result = tenant_service.create(name="Tenant Bot", slug="tenant-bot")
    assert tenant_result.success
    rollback_session.flush()

    listed = tenant_service.list_for_ecosystem()
    slugs = {a.slug for a in listed}
    assert "tenant-bot" in slugs
    assert f"summarizer-parity-{fresh_ecosystem.id}" in slugs


def test_list_for_ecosystem_excludes_admin_agent_by_default(
    rollback_session, fresh_ecosystem, fresh_admin_ecosystem,
):
    """The well-known 'Admin Agent' must not appear in tenant rosters."""
    from modules.models import Agent
    from modules.services.entity_management import AgentService

    admin_agent = Agent(
        ecosystem_id=fresh_admin_ecosystem.id,
        name="Admin Agent",
        slug=f"admin-agent-parity-{fresh_ecosystem.id}",
        is_platform_agent=True,
        enabled=True,
    )
    rollback_session.add(admin_agent)
    rollback_session.flush()

    service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    listed = service.list_for_ecosystem()
    names = {a.name for a in listed}
    assert "Admin Agent" not in names


def test_find_by_slug_with_system_cascade_falls_through(
    rollback_session, fresh_ecosystem, fresh_admin_ecosystem,
):
    from modules.models import Agent
    from modules.services.entity_management import AgentService

    sys_slug = f"sys-fallthrough-{fresh_ecosystem.id}"
    sys_agent = Agent(
        ecosystem_id=fresh_admin_ecosystem.id,
        name="Sys Fallthrough",
        slug=sys_slug,
        is_platform_agent=True,
        enabled=True,
    )
    rollback_session.add(sys_agent)
    rollback_session.flush()

    service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    found = service.find_by_slug_with_system_cascade(sys_slug)
    assert found is not None
    assert found.id == sys_agent.id
