"""Lock Agent ORM column defaults to AgentService.create() convergence values."""

from __future__ import annotations

import uuid

import pytest

from modules.models import Agent
from modules.services.entity_management.agent_service import AgentService

# Fields that must match between a bare ORM insert and AgentService.create().
# See docs/plans/ECOSYSTEM_AGENT_CREATION.md §3.2 and item 13.
_CONVERGENCE_DEFAULT_FIELDS = (
    "listed",
    "access_level",
    "chat_policy",
    "chat_rate_limits",
    "confidence",
    "memory_scope",
    "fork_policy",
    "embed_policy",
    "enabled",
)


def _snapshot_agent(agent: Agent) -> dict:
    return {field: getattr(agent, field) for field in _CONVERGENCE_DEFAULT_FIELDS}


@pytest.mark.integration
def test_agent_column_defaults_match_service_create(rollback_session, fresh_ecosystem):
    suffix = uuid.uuid4().hex[:8]

    raw = Agent(
        name=f"Raw defaults {suffix}",
        slug=f"raw-defaults-{suffix}",
        ecosystem_id=fresh_ecosystem.id,
    )
    rollback_session.add(raw)
    rollback_session.flush()
    rollback_session.refresh(raw)
    raw_defaults = _snapshot_agent(raw)

    service = AgentService(
        rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        auto_commit=False,
        skip_lifecycle_hooks=True,
    )
    result = service.create(
        name=f"Service defaults {suffix}",
        trigger_consent_workflow=False,
    )
    assert result.success and result.entity is not None
    service_defaults = _snapshot_agent(result.entity)

    assert raw_defaults == service_defaults, (
        "Agent column defaults diverged from AgentService.create(); "
        f"raw={raw_defaults} service={service_defaults}"
    )
