"""Tests for threshold monitor cost-velocity guardrails."""

# pylint: disable=protected-access

import pytest

from modules.services.threshold_monitor_service import (
    DegradationScope,
    DegradationStatus,
    MetricsSnapshot,
    ThresholdMonitorService,
)


@pytest.mark.asyncio
async def test_cost_velocity_floor_suppresses_low_spend_anomaly():
    service = ThresholdMonitorService(db=None)
    ecosystem = type("EcosystemStub", (), {"id": 1, "name": "Admin Ecosystem"})()
    metrics = MetricsSnapshot(
        scope=DegradationScope.ECOSYSTEM,
        entity_id=1,
        entity_name="Admin Ecosystem",
        metrics={
            "cost_velocity_anomaly": 4399.0,
            "cost_velocity_recent_spend_usd": 0.00184758,
            "cost_velocity_baseline_spend_usd": 0.00000042,
        },
        sample_sizes={"cost_velocity_anomaly": 106},
    )

    service._collect_ecosystem_metrics = lambda _: metrics
    service._get_current_state = lambda scope, entity_id: None
    service.is_in_seed_cost_anomaly_warmup = lambda: False
    service._get_cost_velocity_guardrails = lambda ecosystem_id: {
        "enabled": True,
        "minimum_recent_spend_usd": 0.01,
        "minimum_baseline_spend_usd": 0.001,
    }

    result = await service._evaluate_ecosystem(ecosystem)

    assert result is None


@pytest.mark.asyncio
async def test_cost_velocity_floor_recovers_existing_low_spend_false_positive():
    service = ThresholdMonitorService(db=None)
    ecosystem = type("EcosystemStub", (), {"id": 1, "name": "Admin Ecosystem"})()
    metrics = MetricsSnapshot(
        scope=DegradationScope.ECOSYSTEM,
        entity_id=1,
        entity_name="Admin Ecosystem",
        metrics={
            "cost_velocity_anomaly": 4399.0,
            "cost_velocity_recent_spend_usd": 0.00184758,
            "cost_velocity_baseline_spend_usd": 0.00000042,
        },
        sample_sizes={"cost_velocity_anomaly": 106},
    )
    current_state = type(
        "StateStub",
        (),
        {
            "status": DegradationStatus.DEGRADED.value,
            "threshold_key": "ecosystem.cost_velocity_anomaly",
        },
    )()

    service._collect_ecosystem_metrics = lambda _: metrics
    service._get_current_state = lambda scope, entity_id: current_state
    service.is_in_seed_cost_anomaly_warmup = lambda: False
    service._get_cost_velocity_guardrails = lambda ecosystem_id: {
        "enabled": True,
        "minimum_recent_spend_usd": 0.01,
        "minimum_baseline_spend_usd": 0.001,
    }

    result = await service._evaluate_ecosystem(ecosystem)

    assert result is not None
    assert result.action == "recover"
    assert "spend floor" in result.reason


@pytest.mark.asyncio
async def test_cost_velocity_disabled_recovers_existing_state():
    service = ThresholdMonitorService(db=None)
    ecosystem = type("EcosystemStub", (), {"id": 2, "name": "Test Ecosystem"})()
    metrics = MetricsSnapshot(
        scope=DegradationScope.ECOSYSTEM,
        entity_id=2,
        entity_name="Test Ecosystem",
        metrics={
            "cost_velocity_recent_spend_usd": 1.0,
            "cost_velocity_baseline_spend_usd": 0.5,
        },
        sample_sizes={"cost_velocity_recent_spend_usd": 30, "cost_velocity_baseline_spend_usd": 50},
    )
    current_state = type(
        "StateStub",
        (),
        {
            "status": DegradationStatus.DEGRADED.value,
            "threshold_key": "ecosystem.cost_velocity_anomaly",
        },
    )()

    service._collect_ecosystem_metrics = lambda _: metrics
    service._get_current_state = lambda scope, entity_id: current_state
    service.is_in_seed_cost_anomaly_warmup = lambda: False
    service._get_cost_velocity_guardrails = lambda ecosystem_id: {"enabled": False}

    result = await service._evaluate_ecosystem(ecosystem)

    assert result is not None
    assert result.action == "recover"
    assert "disabled" in result.reason.lower()


@pytest.mark.asyncio
async def test_cost_velocity_confidence_gates_recover_when_metric_absent():
    service = ThresholdMonitorService(db=None)
    ecosystem = type("EcosystemStub", (), {"id": 3, "name": "Sparse Ecosystem"})()
    metrics = MetricsSnapshot(
        scope=DegradationScope.ECOSYSTEM,
        entity_id=3,
        entity_name="Sparse Ecosystem",
        metrics={
            "cost_velocity_recent_spend_usd": 0.01,
            "cost_velocity_baseline_spend_usd": 0.02,
        },
        sample_sizes={"cost_velocity_recent_spend_usd": 5, "cost_velocity_baseline_spend_usd": 8},
    )
    current_state = type(
        "StateStub",
        (),
        {
            "status": DegradationStatus.DEGRADED.value,
            "threshold_key": "ecosystem.cost_velocity_anomaly",
        },
    )()

    service._collect_ecosystem_metrics = lambda _: metrics
    service._get_current_state = lambda scope, entity_id: current_state
    service.is_in_seed_cost_anomaly_warmup = lambda: False
    service._get_cost_velocity_guardrails = lambda ecosystem_id: {
        "enabled": True,
        "minimum_recent_spend_usd": 0.02,
        "minimum_baseline_spend_usd": 0.05,
        "minimum_recent_record_count": 25,
        "minimum_baseline_record_count": 40,
    }

    result = await service._evaluate_ecosystem(ecosystem)

    assert result is not None
    assert result.action == "recover"
    assert "confidence" in result.reason.lower()


from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.database import SessionLocal
from modules.models import Ecosystem
from modules.services.threshold_monitor_service import (
    GRACE_PERIOD_SETTING_KEY,
    clear_degradation_grace_period,
    set_degradation_grace_period,
)


def test_set_and_clear_degradation_grace_period_persists_to_admin_settings():
    db = SessionLocal()
    try:
        admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if admin is None:
            admin = Ecosystem(
                id=ADMIN_ECOSYSTEM_ID,
                name="Admin",
                slug="admin",
                description="Admin ecosystem for threshold monitor tests",
                is_active=True,
                settings={},
            )
            db.add(admin)
            db.commit()

        assert set_degradation_grace_period(db, minutes=5) is True

        db.expire_all()
        persisted_admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        assert persisted_admin is not None
        assert persisted_admin.settings.get(GRACE_PERIOD_SETTING_KEY)

        assert clear_degradation_grace_period(db) is True

        db.expire_all()
        cleared_admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        assert cleared_admin is not None
        assert GRACE_PERIOD_SETTING_KEY not in (cleared_admin.settings or {})
    finally:
        db.rollback()
        db.close()


# ---------------------------------------------------------------------------
# Top-down attribution: a platform-wide LLM backbone outage must not be
# mis-attributed downward as a per-agent fault (and cascade to ecosystem
# disable). See _provider_backbone_unavailable / _BACKBONE_CONTAMINATED_*.
# ---------------------------------------------------------------------------


class _StubAgentResolver:
    """Yields the static agent thresholds without touching the cascade/db."""

    def iter_for_scope(self, scope, ecosystem_id):
        from modules.services.degradation_thresholds import AGENT_THRESHOLDS
        return list(AGENT_THRESHOLDS.items())


@pytest.mark.asyncio
async def test_backbone_outage_does_not_disable_agent_on_symptom_metrics():
    """While the shared LLM backbone is down, symptom-rate metrics must NOT
    disable an agent — it is inherited-unavailable, not self-failed. The exact
    same metrics WITH the backbone up DO disable it, proving the gate is the
    only thing suppressing the action."""
    service = ThresholdMonitorService(db=None)
    service._resolver = _StubAgentResolver()
    service._build_action_evidence = lambda **_: {}
    service._get_current_state = lambda scope, entity_id: None

    agent = type(
        "AgentStub", (),
        {"id": 7, "name": "Buddy", "ecosystem_id": 4, "provider": "openrouter"},
    )()

    # Metrics that would normally trip the critical (disable) thresholds.
    metrics = MetricsSnapshot(
        scope=DegradationScope.AGENT,
        entity_id=7,
        entity_name="Buddy",
        metrics={
            "consecutive_failures": 5.0,   # critical = 5
            "error_rate": 100.0,           # critical = 25
            "llm_failure_rate": 100.0,     # critical = 40
        },
        sample_sizes={
            "consecutive_failures": 1,
            "error_rate": 10,
            "llm_failure_rate": 10,
        },
    )
    service._collect_agent_metrics = lambda _: metrics

    # Backbone DOWN -> contaminated metrics skipped -> no action.
    service._provider_backbone_unavailable = lambda: True
    assert await service._evaluate_agent(agent) is None

    # Backbone UP -> identical metrics now attributable -> agent disabled.
    service._provider_backbone_unavailable = lambda: False
    action = await service._evaluate_agent(agent)
    assert action is not None
    assert action.action == "disable"


@pytest.mark.asyncio
async def test_backbone_outage_still_flags_structural_agent_defect():
    """The gate is selective: a structural defect (missing_tool_access) is
    independent of the LLM backbone and must still be flagged during an outage.
    Guards against over-suppression."""
    service = ThresholdMonitorService(db=None)
    service._resolver = _StubAgentResolver()
    service._build_action_evidence = lambda **_: {}
    service._get_current_state = lambda scope, entity_id: None
    service._provider_backbone_unavailable = lambda: True

    agent = type(
        "AgentStub", (),
        {"id": 8, "name": "Orphan", "ecosystem_id": 4, "provider": "openrouter"},
    )()
    metrics = MetricsSnapshot(
        scope=DegradationScope.AGENT,
        entity_id=8,
        entity_name="Orphan",
        metrics={"missing_tool_access": 1.0},
        sample_sizes={"missing_tool_access": 1},
    )
    service._collect_agent_metrics = lambda _: metrics

    action = await service._evaluate_agent(agent)
    assert action is not None
    assert action.action in ("degrade", "disable")


def _ecosystem_service_with_stubs(metrics):
    """A ThresholdMonitorService wired with the minimal stubs to exercise
    _evaluate_ecosystem without a DB."""
    service = ThresholdMonitorService(db=None)
    service._collect_ecosystem_metrics = lambda _: metrics
    service._get_current_state = lambda scope, entity_id: None
    service.is_in_seed_cost_anomaly_warmup = lambda: False
    service._get_cost_velocity_guardrails = lambda ecosystem_id: {"enabled": True}
    service._get_cost_velocity_floor_reason = lambda ecosystem_id, m: None
    service._build_action_evidence = lambda **_: {}
    return service


@pytest.mark.asyncio
async def test_backbone_outage_does_not_hard_disable_ecosystem_via_agent_rate():
    """A 100% agent-degradation rate must NOT hard-disable the ecosystem while
    the backbone is down (those agents are starved, not broken). The same rate
    WITH the backbone up does disable it — isolating the gate as the cause."""
    ecosystem = type("EcoStub", (), {"id": 4, "name": "Eric Lortie"})()
    metrics = MetricsSnapshot(
        scope=DegradationScope.ECOSYSTEM,
        entity_id=4,
        entity_name="Eric Lortie",
        metrics={"agent_degradation_rate": 100.0, "llm_provider_health": 0.95},
        sample_sizes={"agent_degradation_rate": 5, "llm_provider_health": 1},
    )
    service = _ecosystem_service_with_stubs(metrics)

    # Backbone DOWN: agent_degradation_rate skipped, provider health healthy ->
    # ecosystem is NOT disabled.
    service._provider_backbone_unavailable = lambda: True
    assert await service._evaluate_ecosystem(ecosystem) is None

    # Backbone UP: the same 100% rate hard-disables the ecosystem.
    service._provider_backbone_unavailable = lambda: False
    action = await service._evaluate_ecosystem(ecosystem)
    assert action is not None
    assert action.action == "disable"
    assert action.threshold.key == "ecosystem.agent_degradation_rate"


@pytest.mark.asyncio
async def test_backbone_outage_still_pauses_ecosystem_via_provider_health():
    """The gate must NOT suppress llm_provider_health — it is the correct
    top-level signal and pauses reversibly. Even with agent_degradation_rate at
    100%, the action that fires is the provider-health pause, not the agent-rate
    hard-disable."""
    ecosystem = type("EcoStub", (), {"id": 4, "name": "Eric Lortie"})()
    metrics = MetricsSnapshot(
        scope=DegradationScope.ECOSYSTEM,
        entity_id=4,
        entity_name="Eric Lortie",
        metrics={"agent_degradation_rate": 100.0, "llm_provider_health": 0.0},
        sample_sizes={"agent_degradation_rate": 5, "llm_provider_health": 1},
    )
    service = _ecosystem_service_with_stubs(metrics)
    service._provider_backbone_unavailable = lambda: True

    action = await service._evaluate_ecosystem(ecosystem)
    assert action is not None
    assert action.threshold.key == "ecosystem.llm_provider_health"


@pytest.mark.asyncio
async def test_already_paused_ecosystem_is_idempotent_during_outage():
    """An ecosystem already paused for llm_provider_health must not re-issue the
    pause every cycle — that re-emitted thousands of degradation_pause events
    over the outage (the flapping). Same metric + already degraded/disabled =>
    no action issued => execute_action is never called => no duplicate event."""
    ecosystem = type("EcoStub", (), {"id": 4, "name": "Eric Lortie"})()
    metrics = MetricsSnapshot(
        scope=DegradationScope.ECOSYSTEM,
        entity_id=4,
        entity_name="Eric Lortie",
        metrics={"llm_provider_health": 0.0},
        sample_sizes={"llm_provider_health": 1},
    )
    service = _ecosystem_service_with_stubs(metrics)
    service._provider_backbone_unavailable = lambda: True
    # Recovery cannot fire during the outage (health 0.0 << recovery threshold);
    # stub it so the test stays hermetic and isolates the idempotency guard.
    service._check_recovery_conditions = lambda state, m: False

    # No prior state -> the pause IS issued (the first transition).
    service._get_current_state = lambda scope, entity_id: None
    first = await service._evaluate_ecosystem(ecosystem)
    assert first is not None
    assert first.threshold.key == "ecosystem.llm_provider_health"

    # Already paused for the same metric -> NO re-issue (idempotent).
    paused = type(
        "StateStub", (),
        {
            "status": DegradationStatus.DEGRADED.value,
            "threshold_key": "ecosystem.llm_provider_health",
        },
    )()
    service._get_current_state = lambda scope, entity_id: paused
    assert await service._evaluate_ecosystem(ecosystem) is None
