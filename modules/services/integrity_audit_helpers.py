from __future__ import annotations

# pylint: disable=not-callable

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import Mock, patch

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    DashboardSnapshot,
    DiagnosticHistory,
    DegradationState,
    Ecosystem,
    EcosystemAPIKey,
    ExternalAgentAuditLog,
    MCPToolCallLog,
    OrgRole,
    OrgRoleAssignment,
    OrgRoleInstall,
    ProviderModel,
    SocialRoom,
    Team,
    TeamMembership,
    User,
    UserEcosystemMembership,
)
from modules.seeding.seed_contracts import get_active_seed_contract
from modules.services.entity_management.base import run_async_safe
from modules.yaml_importer import YAMLImporter

RUNTIME_INTEGRITY_AUDIT_DIMENSIONS = [
    "seed/reset invariants",
    "public/api contract invariants",
    "mcp/job/provider contract invariants",
    "graceful-failure contract invariants",
]

ADVISORY_AUDIT_DIMENSIONS = [
    "visual UX scoring",
    "qualitative responsive review",
    "semantic agent communicability review",
    "release-style perf/security/i18n/browser signoff",
]

def get_launch_ecosystems() -> List[str]:
    return get_active_seed_contract().ecosystem_slugs


def get_expected_memberships() -> Dict[str, List[str]]:
    return get_active_seed_contract().expected_memberships()


def get_ecosystems_without_human_members() -> List[str]:
    return get_active_seed_contract().ecosystems_without_human_members()


# Backwards-compatible names for older callers. New code should call the helper
# functions above so profile changes are resolved at runtime.
LAUNCH_ECOSYSTEMS = get_launch_ecosystems()
EXPECTED_MEMBERSHIPS: Dict[str, List[str]] = get_expected_memberships()
ECOSYSTEMS_WITHOUT_HUMAN_MEMBERS: List[str] = get_ecosystems_without_human_members()

_PAUSE_ONLY_THRESHOLD_KEYS = {
    "ecosystem.llm_provider_health": {
        "interactive_chat": True,
        "autonomous_tasks": True,
        "agent_to_agent": True,
        "inbound_email": True,
        "mcp_tool_calls": True,
        "curator_artifacts": True,
    },
    "ecosystem.task_failure_rate": {
        "interactive_chat": False,
        "autonomous_tasks": True,
        "agent_to_agent": True,
        "inbound_email": True,
        "mcp_tool_calls": True,
        "curator_artifacts": True,
    },
    "ecosystem.cost_velocity_anomaly": {
        "interactive_chat": False,
        "autonomous_tasks": True,
        "agent_to_agent": True,
        "inbound_email": True,
        "mcp_tool_calls": True,
        "curator_artifacts": True,
    },
    "ecosystem.budget_utilization": {
        "interactive_chat": False,
        "autonomous_tasks": True,
        "agent_to_agent": True,
        "inbound_email": True,
        "mcp_tool_calls": True,
        "curator_artifacts": True,
    },
}


def get_audit_boundary_definition() -> Dict[str, List[str]]:
    return {
        "runtime_integrity": list(RUNTIME_INTEGRITY_AUDIT_DIMENSIONS),
        "advisory_only": list(ADVISORY_AUDIT_DIMENSIONS),
    }


def validate_launch_seed_configuration(config_dir: Path) -> List[str]:
    try:
        importer = YAMLImporter(config_dir)
        importer.import_all(ecosystem_slugs=get_launch_ecosystems())
        return []
    except ValueError as exc:
        return [str(exc)]


def validate_launch_seed_database_state(db: Session) -> List[str]:
    errors: List[str] = []
    launch_ecosystems = get_launch_ecosystems()
    expected_memberships = get_expected_memberships()
    ecosystems_without_human_members = get_ecosystems_without_human_members()
    ecosystems = {
        ecosystem.slug: ecosystem
        for ecosystem in db.query(Ecosystem).filter(Ecosystem.slug.in_(launch_ecosystems)).all()
    }
    for slug in launch_ecosystems:
        if slug not in ecosystems:
            errors.append(f"Missing launch ecosystem '{slug}'")

    for ecosystem_slug, expected_emails in expected_memberships.items():
        ecosystem = ecosystems.get(ecosystem_slug)
        if ecosystem is None:
            continue

        for email in expected_emails:
            membership = (
                db.query(UserEcosystemMembership)
                .join(User, User.id == UserEcosystemMembership.user_id)
                .filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem.id,
                    func.lower(User.email) == email.lower(),
                )
                .first()
            )
            if membership is None:
                errors.append(
                    f"Missing seeded membership for '{email}' in ecosystem '{ecosystem_slug}'"
                )

    # Org-role and team-membership warnings: skip ecosystems that intentionally
    # seed no human members. Their users.yaml is empty by design (see
    # `ECOSYSTEMS_WITHOUT_HUMAN_MEMBERS`).
    for ecosystem_slug, ecosystem in ecosystems.items():
        if ecosystem_slug in ecosystems_without_human_members:
            continue
        if ecosystem_slug not in expected_memberships:
            continue

        human_role_count = (
            db.query(OrgRoleAssignment)
            .filter(
                OrgRoleAssignment.ecosystem_id == ecosystem.id,
                OrgRoleAssignment.user_id.is_not(None),
                OrgRoleAssignment.is_active == True,  # noqa: E712
            )
            .count()
        )
        if human_role_count == 0:
            errors.append(
                f"Ecosystem '{ecosystem_slug}' has no active human org-role assignments"
            )

        human_team_count = (
            db.query(TeamMembership)
            .join(Team, Team.id == TeamMembership.team_id)
            .filter(
                Team.ecosystem_id == ecosystem.id,
                TeamMembership.user_id.is_not(None),
                TeamMembership.is_active == True,  # noqa: E712
            )
            .count()
        )
        if human_team_count == 0:
            errors.append(
                f"Ecosystem '{ecosystem_slug}' has no active human team memberships"
            )

    return errors


def collect_launch_seed_metrics(db: Session) -> Dict[str, Any]:
    launch_slugs = get_launch_ecosystems()
    launch_ecosystems = db.query(Ecosystem).filter(Ecosystem.slug.in_(launch_slugs)).all()
    listed_public_ecosystems = db.query(func.count(Ecosystem.id)).filter(
        Ecosystem.listed == True,  # noqa: E712
        Ecosystem.access_level.in_(["public", "interactive", "community", "read-only"]),
    ).scalar() or 0
    chat_enabled_public_agents = db.query(func.count(Agent.id)).join(
        Ecosystem, Agent.ecosystem_id == Ecosystem.id
    ).filter(
        Ecosystem.access_level.in_(["public", "interactive", "community"]),
        Agent.chat_policy != "disabled",
    ).scalar() or 0
    org_roles = db.query(func.count(OrgRole.id)).filter(OrgRole.is_active == True).scalar() or 0
    org_role_installs = (
        db.query(func.count(OrgRoleInstall.id)).filter(OrgRoleInstall.status == "active").scalar() or 0
    )
    org_role_assignments = (
        db.query(func.count(OrgRoleAssignment.id))
        .filter(OrgRoleAssignment.is_active == True)  # noqa: E712
        .scalar()
        or 0
    )
    human_role_assignments = (
        db.query(func.count(OrgRoleAssignment.id))
        .filter(
            OrgRoleAssignment.is_active == True,  # noqa: E712
            OrgRoleAssignment.user_id.is_not(None),
        )
        .scalar()
        or 0
    )
    human_team_memberships = (
        db.query(func.count(TeamMembership.id))
        .filter(
            TeamMembership.is_active == True,  # noqa: E712
            TeamMembership.user_id.is_not(None),
        )
        .scalar()
        or 0
    )
    return {
        "seed_profile": get_active_seed_contract().profile,
        "launch_ecosystems_expected": len(launch_slugs),
        "launch_ecosystems_found": len(launch_ecosystems),
        "launch_ecosystem_slugs_found": sorted(e.slug for e in launch_ecosystems if e.slug),
        "listed_public_ecosystems": int(listed_public_ecosystems),
        "chat_enabled_public_agents": int(chat_enabled_public_agents),
        "org_roles": int(org_roles),
        "org_role_installs": int(org_role_installs),
        "org_role_assignments": int(org_role_assignments),
        "human_role_assignments": int(human_role_assignments),
        "human_team_memberships": int(human_team_memberships),
    }


def collect_public_stats_baseline(db: Session) -> Dict[str, Any]:
    public_social_rooms = db.query(func.count(SocialRoom.id)).filter(
        SocialRoom.visibility_policy["discover"].astext == "public"
    ).scalar() or 0
    total_social_rooms = db.query(func.count(SocialRoom.id)).scalar() or 0
    org_roles = db.query(func.count(OrgRole.id)).filter(OrgRole.is_active == True).scalar() or 0
    org_role_installs = (
        db.query(func.count(OrgRoleInstall.id)).filter(OrgRoleInstall.status == "active").scalar() or 0
    )
    org_role_assignments = (
        db.query(func.count(OrgRoleAssignment.id))
        .filter(OrgRoleAssignment.is_active == True)  # noqa: E712
        .scalar()
        or 0
    )
    models_available = (
        db.query(func.count(ProviderModel.id))
        .filter(ProviderModel.is_available == True)  # noqa: E712
        .scalar()
        or 0
    )
    providers_available = (
        db.query(func.count(func.distinct(ProviderModel.provider)))
        .filter(ProviderModel.is_available == True)  # noqa: E712
        .scalar()
        or 0
    )
    return {
        "public_social_rooms": int(public_social_rooms),
        "total_social_rooms": int(total_social_rooms),
        "org_roles": int(org_roles),
        "org_role_installs": int(org_role_installs),
        "org_role_assignments": int(org_role_assignments),
        "models_available": int(models_available),
        "providers_available": int(providers_available),
    }


def collect_external_tool_telemetry_metrics(db: Session, *, lookback_hours: int = 168) -> Dict[str, Any]:
    window_start = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    successful_external_tool_calls = (
        db.query(func.count(ExternalAgentAuditLog.id))
        .filter(
            ExternalAgentAuditLog.provider_type == "tool_gateway",
            ExternalAgentAuditLog.success == True,  # noqa: E712
            ExternalAgentAuditLog.action.like("tool:%"),
            ExternalAgentAuditLog.timestamp >= window_start,
        )
        .scalar()
        or 0
    )
    recent_mcp_tool_logs = (
        db.query(func.count(MCPToolCallLog.id))
        .filter(MCPToolCallLog.timestamp >= window_start)
        .scalar()
        or 0
    )
    return {
        "lookback_hours": lookback_hours,
        "successful_external_tool_calls": int(successful_external_tool_calls),
        "recent_mcp_tool_logs": int(recent_mcp_tool_logs),
    }


def collect_external_mcp_readiness_metrics(
    db: Session,
    *,
    lookback_hours: int = 24,
    recency_minutes: int = 30,
    consecutive_failure_window: int = 3,
) -> Dict[str, Any]:
    def _as_utc(dt: Any) -> Optional[datetime]:
        if not isinstance(dt, datetime):
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    window_start = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    recency_cutoff = datetime.now(timezone.utc) - timedelta(minutes=recency_minutes)

    rows = (
        db.query(DiagnosticHistory)
        .filter(
            DiagnosticHistory.diagnostic_type == "external_mcp_readiness",
            DiagnosticHistory.created_at >= window_start,
        )
        .order_by(DiagnosticHistory.created_at.desc(), DiagnosticHistory.id.desc())
        .all()
    )

    total_runs = len(rows)
    status_counts = {"healthy": 0, "degraded": 0, "unhealthy": 0, "error": 0}
    consecutive_failures = 0
    recent_statuses: List[str] = []

    for row in rows:
        status = str(row.status or "").lower()
        if status in status_counts:
            status_counts[status] += 1
        recent_statuses.append(status)

    for status in recent_statuses[:max(consecutive_failure_window, 1)]:
        if status in {"degraded", "unhealthy", "error"}:
            consecutive_failures += 1
        else:
            break

    latest = rows[0] if rows else None
    latest_status = str(latest.status or "").lower() if latest else None
    latest_created_dt = _as_utc(latest.created_at) if latest else None
    latest_created_at = latest_created_dt.isoformat() if latest_created_dt else None
    latest_is_recent = bool(latest_created_dt and latest_created_dt >= recency_cutoff)

    return {
        "lookback_hours": lookback_hours,
        "recency_minutes": recency_minutes,
        "consecutive_failure_window": consecutive_failure_window,
        "total_runs": total_runs,
        "status_counts": status_counts,
        "recent_statuses": recent_statuses[:10],
        "latest_status": latest_status,
        "latest_created_at": latest_created_at,
        "latest_is_recent": latest_is_recent,
        "consecutive_failures": consecutive_failures,
    }


def collect_dashboard_snapshot_metrics(db: Session, *, max_age_minutes: int = 90) -> Dict[str, Any]:
    snapshot = (
        db.query(DashboardSnapshot)
        .filter(DashboardSnapshot.scope == "platform", DashboardSnapshot.ecosystem_id.is_(None))
        .order_by(DashboardSnapshot.snapshot_at.desc())
        .first()
    )
    if not snapshot:
        return {
            "present": False,
            "max_age_minutes": max_age_minutes,
            "age_minutes": None,
        }

    age = datetime.now(timezone.utc) - snapshot.snapshot_at.astimezone(timezone.utc)
    return {
        "present": True,
        "max_age_minutes": max_age_minutes,
        "snapshot_at": snapshot.snapshot_at.isoformat() if snapshot.snapshot_at else None,
        "age_minutes": round(age.total_seconds() / 60.0, 1),
    }


def collect_provider_catalog_metrics(db: Session) -> Dict[str, Any]:
    configured_provider_count = (
        db.query(func.count(func.distinct(EcosystemAPIKey.provider)))
        .filter(EcosystemAPIKey.provider.isnot(None))
        .scalar()
        or 0
    )
    available_provider_count = (
        db.query(func.count(func.distinct(ProviderModel.provider)))
        .filter(ProviderModel.is_available == True)  # noqa: E712
        .scalar()
        or 0
    )
    available_model_count = (
        db.query(func.count(ProviderModel.id))
        .filter(ProviderModel.is_available == True)  # noqa: E712
        .scalar()
        or 0
    )
    return {
        "configured_provider_count": int(configured_provider_count),
        "available_provider_count": int(available_provider_count),
        "available_model_count": int(available_model_count),
    }


def collect_graceful_degradation_metrics(db: Session) -> Dict[str, Any]:
    tracked_states = (
        db.query(DegradationState, Ecosystem)
        .join(Ecosystem, Ecosystem.id == DegradationState.entity_id)
        .filter(
            DegradationState.scope == "ecosystem",
            DegradationState.threshold_key.in_(list(_PAUSE_ONLY_THRESHOLD_KEYS.keys())),
            DegradationState.status.in_(["degraded", "disabled"]),
        )
        .all()
    )

    violations: List[Dict[str, Any]] = []
    for state, ecosystem in tracked_states:
        settings = ecosystem.settings or {}
        activity_control = settings.get("activity_control") if isinstance(settings, dict) else {}
        expected_block = _PAUSE_ONLY_THRESHOLD_KEYS.get(state.threshold_key or "", {})
        actual_block = activity_control.get("block") if isinstance(activity_control, dict) else {}

        if not isinstance(activity_control, dict):
            activity_control = {}

        if ecosystem.is_active is not True:
            violations.append(
                {
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_slug": ecosystem.slug,
                    "threshold_key": state.threshold_key,
                    "issue": "ecosystem_not_active",
                }
            )
            continue

        if activity_control.get("mode") != "paused" or activity_control.get("source") != "degradation":
            violations.append(
                {
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_slug": ecosystem.slug,
                    "threshold_key": state.threshold_key,
                    "issue": "missing_degradation_pause",
                }
            )
            continue

        for block_key, expected in expected_block.items():
            if bool(actual_block.get(block_key)) != expected:
                violations.append(
                    {
                        "ecosystem_id": ecosystem.id,
                        "ecosystem_slug": ecosystem.slug,
                        "threshold_key": state.threshold_key,
                        "issue": f"block_mismatch:{block_key}",
                        "expected": expected,
                        "actual": bool(actual_block.get(block_key)),
                    }
                )

    return {
        "tracked_state_count": len(tracked_states),
        "violation_count": len(violations),
        "violations": violations[:20],
    }


def _audit_chat_handler_budget_pause(
    provider_error: str,
) -> Dict[str, Any]:
    """Simulate a halted budget in the chat handler and capture the SSE
    error event it would emit.

    Phase 6.4 of the resource-governance plan: the chat handler used to
    return a generic ``BUDGET_EXCEEDED`` error string when an ecosystem
    hit a hard halt. This synthesises the same kind of provider /
    budget error the memory cases use, drives it through
    ``ConversationGraphExecutor._build_budget_blocked_error``, and
    returns the resulting dict so the audit can pin the
    ``paused/retryable/reason`` shape.

    Returns a dict shaped like::

        {"chat_handler.budget_halt": <SSE error event>}

    keyed by the audit case name. Wrapping the call in
    ``try/except`` keeps the audit honest: an import / instantiation
    failure surfaces as a contract violation rather than a noisy
    traceback that masks the real signal.
    """
    case_name = "chat_handler.budget_halt"
    try:
        from modules.conversations.graph_executor import (
            ConversationGraphExecutor,
        )
    except Exception as exc:  # pylint: disable=broad-except
        return {
            case_name: {
                "error": f"could not import ConversationGraphExecutor: {exc}",
            }
        }

    conversation = Mock()
    conversation.id = 9999
    conversation.ecosystem_id = 1
    executor = ConversationGraphExecutor(Mock())
    try:
        event = executor._build_budget_blocked_error(  # pylint: disable=protected-access
            conversation,
            provider_error,
            "BUDGET_EXCEEDED",
        )
    except Exception as exc:  # pylint: disable=broad-except
        return {case_name: {"error": f"handler raised: {exc}"}}

    return {case_name: event}


def evaluate_credit_pause_contracts() -> Dict[str, Any]:
    from modules.mcp_servers.memory.server import MemoryServer

    server = MemoryServer()
    mock_db = Mock()
    mock_db.close = Mock()
    provider_error = "SyntheticProviderBudgetError: insufficient credits - payment required"

    cases = {
        "save_agent_memory": (
            server._save_agent_memory,  # pylint: disable=protected-access
            {"content": "Remember this", "ecosystem_id": 1, "agent_id": 1},
        ),
        "create_research_project": (
            server._create_research_project,  # pylint: disable=protected-access
            {"project_name": "Audit", "ecosystem_id": 1, "agent_id": 1},
        ),
        "add_research_note": (
            server._add_research_note,  # pylint: disable=protected-access
            {"project_id": "proj-1", "content": "note", "ecosystem_id": 1, "agent_id": 1},
        ),
    }

    failures: List[str] = []
    responses: Dict[str, Dict[str, Any]] = {}

    for name, (handler, params) in cases.items():
        with patch.object(server, "_get_db_session", return_value=mock_db):
            with patch(
                "modules.providers.memory.get_memory_provider",
                side_effect=Exception(provider_error),
            ):
                with patch("modules.mcp_servers.memory.server.logger.warning"):
                    result = run_async_safe(handler(**params))

        if not isinstance(result, dict):
            responses[name] = {"error": "handler execution failed"}
            failures.append(f"{name}: handler did not return a response")
            continue

        responses[name] = result
        if result.get("paused") is not True:
            failures.append(f"{name}: paused flag missing")
        if result.get("retryable") is not True:
            failures.append(f"{name}: retryable flag missing")
        if "Provider credits exhausted" not in str(result.get("reason") or ""):
            failures.append(f"{name}: reason not normalized")

    # Phase 6.4: also audit the chat handler. The
    # ``BudgetEnforcementService.check_budget_allowed`` halt path
    # surfaces a string like ``"Budget halted: daily_exceeded"`` /
    # ``"Daily budget exceeded: $10.00/$10.00"``. Both should drive the
    # chat error event into the same paused/retryable shape as the
    # memory cases.
    chat_provider_error = "Budget halted: daily_exceeded"
    chat_responses = _audit_chat_handler_budget_pause(chat_provider_error)
    for name, event in chat_responses.items():
        responses[name] = event
        # ``_audit_chat_handler_budget_pause`` returns ``{"error": ...}``
        # without any pause fields when the harness itself failed to
        # drive the handler (import error, instantiation error). That's
        # an audit failure, not a contract mismatch — fail with a
        # distinct message so the operator knows the chat-handler
        # surface wasn't actually exercised.
        if event.get("paused") is None and event.get("retryable") is None:
            failures.append(f"{name}: chat handler audit could not run")
            continue
        if event.get("paused") is not True:
            failures.append(f"{name}: paused flag missing")
        if event.get("retryable") is not True:
            failures.append(f"{name}: retryable flag missing")
        if "Provider credits exhausted" not in str(event.get("reason") or ""):
            failures.append(f"{name}: reason not normalized")

    return {
        "all_passed": not failures,
        "failure_count": len(failures),
        "failures": failures,
        "responses": responses,
        "synthetic_provider_error": True,
    }


def evaluate_degradation_summary_contract(db: Session) -> Dict[str, Any]:
    from modules.services.degradation_message_service import get_degradation_summary

    failures: List[str] = []
    samples: Dict[str, Dict[str, Any]] = {}

    summary = get_degradation_summary(db)
    samples["platform"] = summary

    required_keys = {
        "active",
        "scope",
        "status",
        "tier",
        "title",
        "message",
        "blocked_capabilities",
        "available_capabilities",
        "provider_budget_active",
        "admin_impacted",
    }
    missing_keys = sorted(required_keys.difference(summary.keys()))
    if missing_keys:
        failures.append(f"platform summary missing keys: {', '.join(missing_keys)}")

    if not isinstance(summary.get("blocked_capabilities"), list):
        failures.append("platform summary blocked_capabilities is not a list")
    if not isinstance(summary.get("available_capabilities"), list):
        failures.append("platform summary available_capabilities is not a list")

    first_ecosystem = db.query(Ecosystem.id).order_by(Ecosystem.id.asc()).first()
    if first_ecosystem:
        eco_summary = get_degradation_summary(db, ecosystem_id=first_ecosystem.id)
        samples["ecosystem"] = eco_summary
        eco_missing = sorted(required_keys.difference(eco_summary.keys()))
        if eco_missing:
            failures.append(f"ecosystem summary missing keys: {', '.join(eco_missing)}")

    return {
        "all_passed": not failures,
        "failure_count": len(failures),
        "failures": failures,
        "samples": samples,
    }


def evaluate_comms_strategy_contract(db: Session) -> Dict[str, Any]:
    from modules.services.comms_strategy_service import CommsStrategyService

    failures: List[str] = []
    samples: Dict[str, Any] = {}

    first_ecosystem = db.query(Ecosystem.id).order_by(Ecosystem.id.asc()).first()
    if not first_ecosystem:
        return {
            "all_passed": False,
            "failure_count": 1,
            "failures": ["no ecosystems available for comms strategy audit"],
            "samples": {},
        }

    service = CommsStrategyService(db)
    config_response = service.get_config(first_ecosystem.id)
    summary = service.get_summary(first_ecosystem.id)
    samples["config"] = config_response
    samples["summary"] = {
        "ecosystem_id": summary.get("ecosystem_id"),
        "preview_due_count": summary.get("preview", {}).get("due_count"),
        "recent_execution_count": len(summary.get("recent_executions") or []),
        "executor_keys": sorted((summary.get("executors") or {}).keys()),
    }

    required_config_keys = {"config", "source", "is_inherited", "ecosystem_id"}
    missing_config = sorted(required_config_keys.difference(config_response.keys()))
    if missing_config:
        failures.append(f"comms config missing keys: {', '.join(missing_config)}")

    config = config_response.get("config") or {}
    for key in ["strategy_slug", "phase", "channel_policies", "cadence_lanes", "watch_events"]:
        if key not in config:
            failures.append(f"comms config missing contract section '{key}'")

    preview = summary.get("preview") or {}
    if not isinstance(preview.get("intents"), list):
        failures.append("comms preview intents is not a list")

    executors = summary.get("executors") or {}
    for required_executor in ["notifications", "social", "content", "email"]:
        if required_executor not in executors:
            failures.append(f"executor registry missing '{required_executor}'")

    return {
        "all_passed": not failures,
        "failure_count": len(failures),
        "failures": failures,
        "samples": samples,
    }
