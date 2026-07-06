"""Tests for `modules.services.bootstrap_verification`.

The verifier detects post-seed inconsistencies and writes DegradationState
rows at the right cascade scope. These tests pin:

  * Per-agent DegradationState (agent.missing_tool_access threshold)
  * Per-ecosystem cascade (ecosystem.agent_degradation_rate)
  * Admin promotion to platform (existing _promote_admin_stopper_to_platform)
  * Non-admin cross-ecosystem cascade (platform.ecosystem_degradation_rate)
  * No false positives on agents without capabilities
  * No false positives on disabled agents
  * Idempotency — re-running on healthy state doesn't write spurious rows

Real DB fixtures (SessionLocal pattern, rolled back per test) because the
cascade logic relies on DegradationActionService internals that are
expensive to mock cleanly.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.database import SessionLocal
from modules.models import (
    Agent,
    AgentMCPPermission,
    DegradationState,
    Ecosystem,
    ExternalAgentAccess,
    MCPServerDefinition,
    MCPServerInstance,
)
from modules.services.bootstrap_verification import (
    verify_agent_mcp_permissions,
    verify_all,
)
from modules.services.degradation_thresholds import (
    DegradationScope,
    DegradationStatus,
)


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
        name=f"BV-{uuid4().hex[:6]}",
        slug=f"bv-{uuid4().hex[:6]}",
        description="bootstrap verification test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture
def mcp_instance(db, ecosystem):
    """Reusable MCP instance — needed so we can write actual permission rows."""
    definition = MCPServerDefinition(
        name=f"def-{uuid4().hex[:6]}",
        display_name="Test MCP",
        description="bootstrap verification fixture",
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
        status="healthy",
        connection_config={"url": "http://test/mcp"},
        is_active=True,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)
    return instance


def _make_agent(
    db,
    eco,
    *,
    slug: str | None = None,
    enabled: bool = True,
    capabilities: list | None = None,
    is_platform_agent: bool = False,
) -> Agent:
    """Make an enabled tenant agent with the given capability list."""
    if slug is None:
        slug = f"bv-agent-{uuid4().hex[:6]}"
    agent = Agent(
        name=slug.replace("-", " ").title(),
        slug=slug,
        ecosystem_id=eco.id,
        persona="bootstrap verification fixture",
        enabled=enabled,
        capabilities=capabilities if capabilities is not None else ["content.search"],
        is_platform_agent=is_platform_agent,
        consent_required=False,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


def _grant_perm(db, agent, instance) -> AgentMCPPermission:
    perm = AgentMCPPermission(
        agent_id=agent.id,
        mcp_instance_id=instance.id,
        permission_level="write",
        is_active=True,
    )
    db.add(perm)
    db.commit()
    return perm


def _get_state(db, scope: DegradationScope, entity_id):
    return (
        db.query(DegradationState)
        .filter(
            DegradationState.scope == scope.value,
            DegradationState.entity_id == entity_id,
        )
        .first()
    )


# ---------------------------------------------------------------------------
# Per-agent: agents with zero perms get DegradationState
# ---------------------------------------------------------------------------


def test_agent_with_zero_perms_gets_degraded_state(db, ecosystem):
    """Capability-eligible agent with zero perms → scope=agent
    DegradationState(status=DEGRADED, triggered_by=bootstrap_verification)."""
    agent = _make_agent(db, ecosystem, capabilities=["content.search", "knowledge.web_search"])

    result = verify_agent_mcp_permissions(db)
    db.commit()

    state = _get_state(db, DegradationScope.AGENT, agent.id)
    assert state is not None, "expected DegradationState for the broken agent"
    assert state.status == DegradationStatus.DEGRADED.value
    assert state.triggered_by == "bootstrap_verification"
    assert state.threshold_key == "agent.missing_tool_access"
    assert state.actual_value == 0.0

    metrics = state.trigger_metrics or {}
    assert metrics.get("bootstrap_verification") is True
    assert metrics.get("verifier") == "agent_mcp_permissions"

    assert result["agents_with_zero_perms"] >= 1


def test_agent_with_one_perm_is_skipped(db, ecosystem, mcp_instance):
    """An agent with even ONE permission row is not flagged. The
    threshold is structural ('has any perms vs. zero'), not coverage-based."""
    agent = _make_agent(db, ecosystem, capabilities=["content.search"])
    _grant_perm(db, agent, mcp_instance)

    verify_agent_mcp_permissions(db)
    db.commit()

    state = _get_state(db, DegradationScope.AGENT, agent.id)
    assert state is None, "agent with perms should not be flagged"


def test_agent_without_capabilities_is_skipped(db, ecosystem):
    """Agents with no capabilities defined can't legitimately be granted
    anything by capability-based seeding — skipping them avoids false
    positives on bootstrap-only system agents (robopsychologist, ethicist)."""
    agent = _make_agent(db, ecosystem, capabilities=[])

    verify_agent_mcp_permissions(db)
    db.commit()

    state = _get_state(db, DegradationScope.AGENT, agent.id)
    assert state is None, "agent without capabilities should not be flagged"


def test_disabled_agent_is_skipped(db, ecosystem):
    """A disabled agent is out of scope — its missing perms are expected."""
    agent = _make_agent(
        db, ecosystem,
        enabled=False,
        capabilities=["content.search"],
    )

    verify_agent_mcp_permissions(db)
    db.commit()

    state = _get_state(db, DegradationScope.AGENT, agent.id)
    assert state is None


def test_external_agent_access_managed_agent_is_skipped(db, ecosystem):
    """Agents with an active `ExternalAgentAccess` row use the
    allowed_mcp_servers / mode_config contract, not `AgentMCPPermission`.
    Local-coding-agent is the canonical case: it's registered with
    `allowed_mcp_servers=["*"]` and has zero `AgentMCPPermission` rows
    by design. Flagging it would be a false positive that triggers
    spurious DegradationState writes."""
    agent = _make_agent(
        db, ecosystem,
        slug=f"external-runtime-{uuid4().hex[:6]}",
        capabilities=["code_analysis", "bug_fixing"],
    )
    # Mark this agent as ExternalAgentAccess-managed.
    db.add(ExternalAgentAccess(
        agent_id=agent.id,
        access_token=f"lf_ext_test_{uuid4().hex[:12]}",
        interaction_mode="mcp_direct",
        mode_config={"mcp_servers": ["admin", "memory"]},
        allowed_mcp_servers=["*"],
        permission_categories=["read", "write", "agent", "admin"],
        declared_capabilities=["code_analysis", "bug_fixing"],
    ))
    db.commit()

    result = verify_agent_mcp_permissions(db)
    db.commit()

    # Even though the agent has capabilities + zero AgentMCPPermission rows,
    # the verifier must NOT write a DegradationState for it.
    state = _get_state(db, DegradationScope.AGENT, agent.id)
    assert state is None, (
        "agents managed by ExternalAgentAccess must be skipped — their "
        "MCP access lives in allowed_mcp_servers / mode_config, not "
        "AgentMCPPermission. Flagging them is a false positive."
    )
    # And the verifier reports the skipped count for visibility.
    assert result.get("external_access_managed_agents_skipped", 0) >= 1


# ---------------------------------------------------------------------------
# Ecosystem cascade: rate threshold (25% warn) triggers ecosystem-level state
# ---------------------------------------------------------------------------


def test_ecosystem_with_majority_broken_agents_gets_degraded(db, ecosystem, mcp_instance):
    """3 of 4 agents missing perms → 75% rate → ecosystem DEGRADED via
    existing ecosystem.agent_degradation_rate threshold."""
    # 1 healthy
    healthy = _make_agent(db, ecosystem)
    _grant_perm(db, healthy, mcp_instance)
    # 3 broken
    for _ in range(3):
        _make_agent(db, ecosystem)

    verify_agent_mcp_permissions(db)
    db.commit()

    eco_state = _get_state(db, DegradationScope.ECOSYSTEM, ecosystem.id)
    assert eco_state is not None
    assert eco_state.status == DegradationStatus.DEGRADED.value
    assert eco_state.threshold_key == "ecosystem.agent_degradation_rate"
    assert eco_state.actual_value is not None
    assert eco_state.actual_value >= 25.0  # crosses warning threshold
    metrics = eco_state.trigger_metrics or {}
    assert metrics.get("verifier") == "agent_mcp_permissions"


def test_ecosystem_under_threshold_is_not_flagged(db, ecosystem, mcp_instance):
    """1 of 10 broken → 10% rate → below 25% warn → no ecosystem row."""
    for _ in range(9):
        agent = _make_agent(db, ecosystem)
        _grant_perm(db, agent, mcp_instance)
    _make_agent(db, ecosystem)  # 1 broken

    verify_agent_mcp_permissions(db)
    db.commit()

    eco_state = _get_state(db, DegradationScope.ECOSYSTEM, ecosystem.id)
    assert eco_state is None, (
        "10% broken rate is below the 25% warning threshold; ecosystem "
        "should not be flagged"
    )


# ---------------------------------------------------------------------------
# Admin promotion: admin-ecosystem flagged → platform DegradationState
# ---------------------------------------------------------------------------


def test_admin_ecosystem_break_promotes_to_platform(db):
    """When the admin ecosystem itself has zero-perm agents past the rate
    threshold, the existing _promote_admin_stopper_to_platform helper
    must write a scope=platform DegradationState (because
    ecosystem.agent_degradation_rate is in
    _ADMIN_PLATFORM_STOPPER_THRESHOLD_KEYS)."""
    admin_eco = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if admin_eco is None:
        pytest.skip("admin ecosystem (id=1) not present in test DB")

    # Make 3 admin-ecosystem agents with no perms — guarantees crossing
    # the 25% rate threshold within the admin eco's eligible-agents set.
    broken_admin_agents = []
    for i in range(3):
        a = _make_agent(
            db, admin_eco,
            slug=f"bv-admin-broken-{uuid4().hex[:6]}",
            capabilities=["content.search"],
        )
        broken_admin_agents.append(a)

    verify_agent_mcp_permissions(db)
    db.commit()

    platform_state = _get_state(db, DegradationScope.PLATFORM, None)
    assert platform_state is not None, (
        "admin-ecosystem perm gap should promote to platform DegradationState"
    )
    assert platform_state.status == DegradationStatus.DEGRADED.value
    metrics = platform_state.trigger_metrics or {}
    assert metrics.get("admin_ecosystem_stopper") is True
    assert metrics.get("admin_ecosystem_id") == ADMIN_ECOSYSTEM_ID

    # The admin-ecosystem row itself should also exist
    admin_eco_state = _get_state(db, DegradationScope.ECOSYSTEM, ADMIN_ECOSYSTEM_ID)
    assert admin_eco_state is not None
    assert admin_eco_state.threshold_key == "ecosystem.agent_degradation_rate"


# ---------------------------------------------------------------------------
# Idempotency / healthy-state
# ---------------------------------------------------------------------------


def test_healthy_state_writes_no_rows(db, ecosystem, mcp_instance):
    """Every eligible agent has at least one perm → no DegradationState
    rows written. Re-running on healthy state must be a no-op."""
    for _ in range(3):
        a = _make_agent(db, ecosystem)
        _grant_perm(db, a, mcp_instance)

    result = verify_agent_mcp_permissions(db)
    db.commit()

    assert result["agents_with_zero_perms"] == 0
    assert result["ecosystems_flagged"] == 0
    eco_state = _get_state(db, DegradationScope.ECOSYSTEM, ecosystem.id)
    assert eco_state is None


def test_repeated_run_is_idempotent(db, ecosystem):
    """Re-running the verifier on the same broken state must not create
    duplicate rows (the upsert helper handles this) and must not raise."""
    agent = _make_agent(db, ecosystem, capabilities=["content.search"])

    verify_agent_mcp_permissions(db)
    db.commit()
    first_state = _get_state(db, DegradationScope.AGENT, agent.id)
    assert first_state is not None

    verify_agent_mcp_permissions(db)
    db.commit()

    second_state = _get_state(db, DegradationScope.AGENT, agent.id)
    assert second_state is not None
    assert second_state.id == first_state.id, "upsert must update, not duplicate"


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------


def test_verify_all_returns_per_verifier_results(db, ecosystem):
    """verify_all wraps each verifier and returns its result keyed by name."""
    _make_agent(db, ecosystem, capabilities=["content.search"])

    results = verify_all(db)
    db.commit()

    assert "agent_mcp_permissions" in results
    assert results["agent_mcp_permissions"]["verifier"] == "agent_mcp_permissions"
    assert results["agent_mcp_permissions"]["agents_with_zero_perms"] >= 1


def test_verify_all_continues_when_a_verifier_raises(db, monkeypatch):
    """A verifier raising must not crash the dispatcher; its result entry
    carries the error string instead. This protects the bootstrap from
    a single buggy verifier blocking the others or aborting boot."""
    import modules.services.bootstrap_verification as bv

    def _bomb(_db):
        raise RuntimeError("synthetic verifier failure")

    # Replace the module-level verifier; the dispatcher tuple is
    # constructed inside verify_all() at call time and looks up the
    # module-level name, so the patch takes effect.
    monkeypatch.setattr(bv, "verify_agent_mcp_permissions", _bomb)

    results = bv.verify_all(db)
    db.commit()

    assert "agent_mcp_permissions" in results
    assert results["agent_mcp_permissions"].get("error") == "synthetic verifier failure"
