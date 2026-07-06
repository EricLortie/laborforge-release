from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
import modules.services.platform_integrity_service as integrity_module
from modules.database import SessionLocal
from modules.models import Agent, Conversation, Ecosystem, Message
from modules.services.platform_integrity_service import (
    CheckResult,
    PlatformIntegrityService,
    _check_agent_health_impl,
    _compute_overall_status,
)


def test_compute_overall_status_treats_error_as_warning():
    status = _compute_overall_status(
        [
            CheckResult(check_key="example.error", status="error", message="boom"),
        ]
    )

    assert status == "warn"


def test_seed_core_entities_fails_when_launch_ecosystems_missing(monkeypatch):
    service = PlatformIntegrityService(MagicMock())

    monkeypatch.setattr(
        integrity_module,
        "collect_launch_seed_metrics",
        lambda _db: {
            "launch_ecosystems_expected": 8,
            "launch_ecosystems_found": 7,
            "launch_ecosystem_slugs_found": ["admin"],
            "listed_public_ecosystems": 1,
            "chat_enabled_public_agents": 1,
            "org_roles": 8,
            "org_role_installs": 8,
            "org_role_assignments": 8,
            "human_role_assignments": 2,
            "human_team_memberships": 2,
        },
    )

    results = service._check_seed_core_entities(scope="platform")  # pylint: disable=protected-access

    assert len(results) == 1
    assert results[0].check_key == "seed.core_entities"
    assert results[0].status == "fail"


def test_provider_catalog_readiness_fails_when_models_missing(monkeypatch):
    service = PlatformIntegrityService(MagicMock())

    monkeypatch.setattr(
        integrity_module,
        "collect_provider_catalog_metrics",
        lambda _db: {
            "configured_provider_count": 2,
            "available_provider_count": 0,
            "available_model_count": 0,
        },
    )

    results = service._check_provider_catalog_readiness(scope="platform")  # pylint: disable=protected-access

    assert len(results) == 1
    assert results[0].check_key == "providers.model_catalog"
    assert results[0].status == "fail"


def test_tool_call_telemetry_fails_when_external_calls_have_no_mcp_rows(monkeypatch):
    service = PlatformIntegrityService(MagicMock())

    monkeypatch.setattr(
        integrity_module,
        "collect_external_tool_telemetry_metrics",
        lambda _db: {
            "lookback_hours": 168,
            "successful_external_tool_calls": 3,
            "recent_mcp_tool_logs": 0,
        },
    )

    results = service._check_tool_call_telemetry(scope="platform")  # pylint: disable=protected-access

    assert len(results) == 1
    assert results[0].check_key == "automation.tool_call_logging"
    assert results[0].status == "fail"


def test_external_mcp_readiness_fails_on_repeated_probe_failures(monkeypatch):
    service = PlatformIntegrityService(MagicMock())

    monkeypatch.setattr(
        integrity_module,
        "collect_external_mcp_readiness_metrics",
        lambda _db: {
            "lookback_hours": 24,
            "recency_minutes": 30,
            "consecutive_failure_window": 3,
            "total_runs": 5,
            "status_counts": {"healthy": 1, "degraded": 2, "unhealthy": 1, "error": 1},
            "recent_statuses": ["error", "degraded", "unhealthy"],
            "latest_status": "error",
            "latest_created_at": datetime.now(timezone.utc).isoformat(),
            "latest_is_recent": True,
            "consecutive_failures": 3,
        },
    )

    results = service._check_external_mcp_readiness(scope="platform")  # pylint: disable=protected-access

    assert len(results) == 1
    assert results[0].check_key == "external_integration.mcp_readiness"
    assert results[0].status == "fail"


def test_external_mcp_readiness_warns_when_no_probe_history(monkeypatch):
    service = PlatformIntegrityService(MagicMock())

    monkeypatch.setattr(
        integrity_module,
        "collect_external_mcp_readiness_metrics",
        lambda _db: {
            "lookback_hours": 24,
            "recency_minutes": 30,
            "consecutive_failure_window": 3,
            "total_runs": 0,
            "status_counts": {"healthy": 0, "degraded": 0, "unhealthy": 0, "error": 0},
            "recent_statuses": [],
            "latest_status": None,
            "latest_created_at": None,
            "latest_is_recent": False,
            "consecutive_failures": 0,
        },
    )

    results = service._check_external_mcp_readiness(scope="platform")  # pylint: disable=protected-access

    assert len(results) == 1
    assert results[0].check_key == "external_integration.mcp_readiness"
    assert results[0].status == "warn"


def test_graceful_failure_contracts_fail_when_pause_contracts_break(monkeypatch):
    service = PlatformIntegrityService(MagicMock())

    monkeypatch.setattr(
        integrity_module,
        "collect_graceful_degradation_metrics",
        lambda _db: {
            "tracked_state_count": 1,
            "violation_count": 1,
            "violations": [{"ecosystem_id": 2, "issue": "missing_degradation_pause"}],
        },
    )
    monkeypatch.setattr(
        integrity_module,
        "evaluate_credit_pause_contracts",
        lambda: {
            "all_passed": False,
            "failure_count": 1,
            "failures": ["save_agent_memory: paused flag missing"],
            "responses": {},
        },
    )
    monkeypatch.setattr(
        integrity_module,
        "evaluate_degradation_summary_contract",
        lambda _db: {
            "all_passed": False,
            "failure_count": 1,
            "failures": ["platform summary missing keys: message"],
            "samples": {},
        },
    )
    monkeypatch.setattr(
        integrity_module,
        "evaluate_comms_strategy_contract",
        lambda _db: {
            "all_passed": False,
            "failure_count": 1,
            "failures": ["executor registry missing 'email'"],
            "samples": {},
        },
    )

    results = service._check_graceful_failure_contracts(scope="platform", ecosystem_id=None)  # pylint: disable=protected-access

    assert [result.check_key for result in results] == [
        "graceful_failure.ecosystem_pause_contract",
        "graceful_failure.credit_pause_paths",
        "graceful_failure.degradation_summary_contract",
        "graceful_failure.comms_strategy_contract",
    ]
    assert all(result.status == "fail" for result in results)


class _FakeQuery:
    """Minimal SQLAlchemy-query stand-in: filter/limit are no-ops, all() returns seeded rows."""

    def __init__(self, rows):
        self._rows = rows

    def filter(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def all(self):
        return list(self._rows)


class _FakeSocialSession:
    """Routes query(SocialRoom)/query(Conversation) to seeded rows by class name."""

    def __init__(self, social_rooms, conversations):
        self._by_name = {
            "SocialRoom": social_rooms,
            "Conversation": conversations,
        }

    def query(self, model):
        name = getattr(model, "__name__", str(model))
        return _FakeQuery(self._by_name.get(name, []))


def test_social_room_surface_consistency_handles_null_conversation_id():
    """A forum-format SocialRoom (conversation_id=None) must not crash the
    check with "'<' not supported between NoneType and int".

    Regression: conversation_id is nullable by design (forum-format rooms
    live in room_threads/room_posts). The check used to fold None into the
    id set and then sorted() it, turning the whole check into a blind error
    the moment a single forum room existed.
    """
    from types import SimpleNamespace

    social_rooms = [
        SimpleNamespace(id=1, conversation_id=None),  # forum-format room
        SimpleNamespace(id=2, conversation_id=5),  # chat-format room
    ]
    service = PlatformIntegrityService(
        _FakeSocialSession(social_rooms, conversations=[])
    )

    results = service._check_social_room_surface_consistency(  # pylint: disable=protected-access
        scope="platform", ecosystem_id=None
    )

    assert len(results) == 1
    result = results[0]
    assert result.check_key == "social.room_surface_consistency"
    assert result.status in ("pass", "warn")
    # The None-valued room is counted as forum-format, never sorted/compared.
    assert result.details["forum_format_rooms"] == 1
    assert result.details["chat_format_rooms"] == 1
    assert None not in result.details["missing_metadata_conversation_ids"]


def test_run_checks_includes_new_audit_derived_checks(monkeypatch):
    service = PlatformIntegrityService(MagicMock())

    def _empty_results(_self, **_kwargs):
        return []

    method_names = [
        "_check_db_health",
        "_check_redis_health",
        "_check_celery_health",
        "_check_celery_beat_schedule",
        "_check_tenant_isolation",
        "_check_stuck_conversations",
        "_check_periodic_task_execution",
        "_check_zombie_celery_tasks",
        "_check_pending_task_queue",
        "_check_task_throughput",
        "_check_task_over_execution",
        "_check_memory_system_health",
        "_check_memory_extraction_backlog",
        "_check_provider_config",
        "_check_vector_provider_config",
        "_check_mcp_instances",
        "_check_external_mcp_readiness",
        "_check_jobs_health",
        "_check_job_tool_references",
        "_check_agent_health",
        "_check_degradation_states",
        "_check_ontology_schema",
        "_check_ontology_extraction_health",
        "_check_system_tasks",
        "_check_checkins",
        "_check_llm_reachability",
        "_check_provider_health",
        "_check_mcp_bindings",
        "_check_mcp_schema_freshness",
        "_check_memory_isolation",
        "_check_memory_type_system",
        "_check_ontology_data_quality",
        "_check_simulation_health",
        "_check_osprey_health",
    ]

    for method_name in method_names:
        monkeypatch.setattr(PlatformIntegrityService, method_name, _empty_results)

    monkeypatch.setattr(
        PlatformIntegrityService,
        "_check_seed_core_entities",
        lambda self, **_kwargs: [CheckResult(check_key="seed.core_entities", status="pass", message="ok")],
    )
    monkeypatch.setattr(
        PlatformIntegrityService,
        "_check_dashboard_snapshot_readiness",
        lambda self, **_kwargs: [CheckResult(check_key="dashboard.platform_snapshot", status="pass", message="ok")],
    )
    monkeypatch.setattr(
        PlatformIntegrityService,
        "_check_graceful_failure_contracts",
        lambda self, **_kwargs: [CheckResult(check_key="graceful_failure.credit_pause_paths", status="pass", message="ok")],
    )
    monkeypatch.setattr(
        PlatformIntegrityService,
        "_check_public_stats_consistency",
        lambda self, **_kwargs: [CheckResult(check_key="public.stats_consistency", status="pass", message="ok")],
    )
    monkeypatch.setattr(
        PlatformIntegrityService,
        "_check_seed_org_structure",
        _empty_results,
    )
    monkeypatch.setattr(
        PlatformIntegrityService,
        "_check_provider_catalog_readiness",
        _empty_results,
    )
    monkeypatch.setattr(
        PlatformIntegrityService,
        "_check_tool_call_telemetry",
        _empty_results,
    )

    results = service.run_checks(scope="platform", mode="light")
    keys = {result.check_key for result in results}

    assert "seed.core_entities" in keys
    assert "dashboard.platform_snapshot" in keys
    assert "graceful_failure.credit_pause_paths" in keys
    assert "public.stats_consistency" in keys


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _create_ecosystem(session, slug: str) -> Ecosystem:
    ecosystem = Ecosystem(
        name=slug.title(),
        slug=slug,
        description=f"Test ecosystem {slug}",
        is_active=True,
        settings={},
    )
    session.add(ecosystem)
    session.commit()
    session.refresh(ecosystem)
    return ecosystem


def _create_agent(session, ecosystem_id: int, slug: str) -> Agent:
    agent = Agent(
        slug=slug,
        name=slug.replace("-", " ").title(),
        ecosystem_id=ecosystem_id,
        enabled=True,
    )
    session.add(agent)
    session.commit()
    session.refresh(agent)
    return agent


def _create_conversation(
    session,
    *,
    ecosystem_id: int,
    agent_id: int,
    slug: str,
    metadata=None,
) -> Conversation:
    conversation = Conversation(
        slug=slug,
        title=slug,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        conversation_type="user-agent",
        status="active",
        conversation_metadata=metadata or {},
        message_count=0,
        created_at=datetime.now(timezone.utc),
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)
    return conversation


def _add_assistant_message(session, conversation_id: int, content: str = "ok") -> Message:
    message = Message(
        conversation_id=conversation_id,
        sender="agent",
        sender_type="agent",
        content=content,
        role="assistant",
        message_metadata={},
    )
    session.add(message)
    session.commit()
    session.refresh(message)
    return message


def test_celery_beat_integrity_uses_current_schedule_names():
    service = PlatformIntegrityService(MagicMock())

    results = service._check_celery_beat_schedule(scope="platform")
    beat_result = next(result for result in results if result.check_key == "celery.beat_schedule_integrity")

    assert beat_result.status == "pass"


def test_agent_health_ignores_low_sample_false_positive(db):
    suffix = uuid4().hex[:8]
    ecosystem = _create_ecosystem(db, f"health-low-sample-{suffix}")
    agent = _create_agent(db, ecosystem.id, f"low-sample-agent-{suffix}")
    _create_conversation(
        db,
        ecosystem_id=ecosystem.id,
        agent_id=agent.id,
        slug=f"conv-low-sample-{suffix}",
    )

    results = _check_agent_health_impl(db, scope="platform", ecosystem_id=None)
    health_result = next(result for result in results if result.check_key == "agents.health_metrics")

    assert health_result.status == "pass"


def test_agent_health_ignores_graceful_blocked_conversations(db):
    suffix = uuid4().hex[:8]
    ecosystem = _create_ecosystem(db, f"health-graceful-{suffix}")
    agent = _create_agent(db, ecosystem.id, f"graceful-agent-{suffix}")

    for idx in range(3):
        conversation = _create_conversation(
            db,
            ecosystem_id=ecosystem.id,
            agent_id=agent.id,
            slug=f"conv-healthy-{suffix}-{idx}",
        )
        _add_assistant_message(db, conversation.id)

    _create_conversation(
        db,
        ecosystem_id=ecosystem.id,
        agent_id=agent.id,
        slug=f"conv-blocked-{suffix}",
        metadata={
            "graceful_blocked": True,
            "graceful_block_code": "PROVIDER_UNAVAILABLE",
        },
    )

    results = _check_agent_health_impl(db, scope="platform", ecosystem_id=None)
    health_result = next(result for result in results if result.check_key == "agents.health_metrics")

    assert health_result.status == "pass"
