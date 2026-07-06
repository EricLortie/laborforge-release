from __future__ import annotations

import logging
from modules.redis_url import resolve_redis_url
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from enum import Enum

from modules.models import (
    Agent,
    AgentConsentRecord,
    AgentJobAssignment,
    AgentMCPPermission,
    AgentMemory,
    Comment,
    Content,
    Conversation,
    ConsentEvent,
    DegradationState,
    DegradationEvent,
    Ecosystem,
    EcosystemVectorProvider,
    EngagementEvent,
    FileStorageProvider,
    InternalIssue,
    InternalProject,
    JobInstall,
    JobRelease,
    JobTemplate,
    LangGraphWorkflow,
    MCPDiscoveredTool,
    MCPServerDefinition,
    MCPServerInstance,
    MCPToolCallLog,
    OntologyEntity,
    OntologyExtractionLog,
    OntologyRelationship,
    OntologyVersion,
    PlatformIntegrityReport,
    Reaction,
    SocialPost,
    SocialRoom,
    SocialRoomEvent,
    SocialRoomSubscription,
    Summary,
    SystemPromptTemplate,
    Task,
    Message,
    ProviderCircuitBreaker,
    UnifiedCostRecord,
)
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.jobs.tool_reference_validation import (
    collect_job_reference_surface,
    find_uncovered_required_capabilities,
    resolve_job_tool_references,
)
from modules.mcp_environment_profiles import CREDENTIAL_GATED_SERVERS, USER_SCOPED_SERVERS
from modules.mcp.tenancy import get_runtime_probe_url
from modules.provider_isolation import build_local_storage_path, get_provider_isolation_profile
from modules.services.integrity_audit_helpers import (
    collect_dashboard_snapshot_metrics,
    collect_external_mcp_readiness_metrics,
    collect_external_tool_telemetry_metrics,
    collect_graceful_degradation_metrics,
    collect_launch_seed_metrics,
    collect_provider_catalog_metrics,
    collect_public_stats_baseline,
    evaluate_comms_strategy_contract,
    evaluate_credit_pause_contracts,
    evaluate_degradation_summary_contract,
    get_audit_boundary_definition,
    get_launch_ecosystems,
    validate_launch_seed_database_state,
)
from modules.services.integrity_check_classification import classify_integrity_check
from modules.seeding.seed_contracts import get_active_seed_contract
from modules.utils import utcnow

# Tasks that indicate agent-as-code social bootstrap is scheduled/in-flight/done for launch proof.
# Matches modules/tasks/social_room_initialization.py (room_initialization, social_initialization)
# and YAML/bootstrap seeders (welcome_post, ecosystem_intro_post).
_LAUNCH_PERSONA_BOOTSTRAP_TASK_STATUSES = ("scheduled", "queued", "running", "completed")


def _count_launch_persona_bootstrap_tasks(db: Session, ecosystem_id: int) -> int:
    """Count tasks that satisfy launch proof for persona/social without requiring Message rows yet."""
    from sqlalchemy import func, or_

    return (
        db.query(func.count(Task.id))
        .filter(
            Task.ecosystem_id == ecosystem_id,
            Task.status.in_(_LAUNCH_PERSONA_BOOTSTRAP_TASK_STATUSES),
            or_(
                Task.action_type.in_(["room_initialization", "social_initialization"]),
                Task.task_type.in_(["welcome_post", "ecosystem_intro_post"]),
            ),
        )
        .scalar()
        or 0
    )

logger = logging.getLogger(__name__)
_DECLARED_MCP_TOOL_CATALOG: Optional[List[Dict[str, Any]]] = None


IntegrityStatus = str  # "pass" | "info" | "warn" | "fail"
# "info" is a non-blocking signal: surfaced in the report so operators see
# it, but ignored by the seed contract's final gate (which defaults to
# blocking on "warn"/"fail"/"error" only) and by overall-status rollup.
# Reserved for findings that are *expected* on a fresh seed and will
# self-resolve once agents start running (e.g. unassigned social jobs that
# have no agent to run them yet).
IntegrityMode = str  # "light" | "deep"
IntegrityScope = str  # "platform" | "ecosystem"


@dataclass
class CheckResult:
    check_key: str
    status: IntegrityStatus
    message: str
    details: Dict[str, Any] = field(default_factory=dict)
    recommendations: List[str] = field(default_factory=list)
    related_resources: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class QuickHealthResult:
    """Simple health check result for threshold monitoring."""
    database_ok: bool
    redis_ok: bool
    celery_ok: bool


def _compute_overall_status(checks: List[CheckResult]) -> IntegrityStatus:
    statuses = [c.status for c in checks]
    if "fail" in statuses:
        return "fail"
    if "warn" in statuses:
        return "warn"
    if "error" in statuses:
        return "warn"
    return "pass"


def _with_check_classification(
    check: CheckResult,
    *,
    scope: Optional[str] = None,
) -> CheckResult:
    """Attach public impact metadata without weakening strict report status."""
    metadata = dict(check.metadata or {})
    metadata["classification"] = classify_integrity_check(
        check_key=check.check_key,
        status=check.status,
        scope=scope,
        details=check.details,
        metadata=metadata,
    )
    check.metadata = metadata
    return check


def _classify_checks(
    checks: List[CheckResult],
    *,
    scope: Optional[str] = None,
) -> List[CheckResult]:
    return [_with_check_classification(check, scope=scope) for check in checks]


def _summarize(checks: List[CheckResult], started_at: datetime, finished_at: datetime) -> Dict[str, Any]:
    counts = {"pass": 0, "warn": 0, "fail": 0, "error": 0}
    for c in checks:
        if c.status in counts:
            counts[c.status] += 1
    return {
        "counts": counts,
        "total_checks": len(checks),
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "duration_ms": int((finished_at - started_at).total_seconds() * 1000),
    }


def _coerce_check_dicts(checks: Optional[List[Any]]) -> List[Dict[str, Any]]:
    """Normalize persisted integrity checks to dicts and drop malformed entries."""
    normalized: List[Dict[str, Any]] = []
    for check in checks or []:
        if check is None:
            continue
        if isinstance(check, dict):
            normalized.append(check)
            continue
        if isinstance(check, CheckResult):
            normalized.append(asdict(check))
            continue
        if hasattr(check, "__dict__"):
            normalized.append(_json_safe(check.__dict__))
            continue
        normalized.append({"message": str(check), "status": "error"})
    return normalized


def _apply_contextual_check_overrides(
    checks: List[CheckResult],
    metadata: Optional[Dict[str, Any]],
) -> List[CheckResult]:
    """
    Downgrade known token-dependent failures for seed-finalization reports only.

    On a fresh seed the platform has no active provider tokens yet, so the
    handful of checks that depend on provider call telemetry will report
    ``fail``/``warn``. The seed report metadata carries
    ``generated_after_seed=True`` so we know to soften those specific
    keys to the non-blocking ``info`` status — they're expected to clear
    once tokens are wired and a few real provider calls have happened.

    Without this downgrade the seed step's final integrity gate would
    refuse to pass for an entirely predictable reason on every reset.
    """
    if not metadata or not metadata.get("generated_after_seed"):
        return checks

    overrideable_keys = {
        "provider.health_status",
        "agents.health_metrics",
        # Identity coherence depends on the persona scorer's output, which
        # in turn depends on actual LLM completions having run. During a
        # fresh seed without provider credits, the scorer can't populate
        # message_metadata.persona_score, so the coherence check has nothing
        # to read — same demotion contract as agents.health_metrics.
        "agents.identity_coherence",
    }
    normalized: List[CheckResult] = []

    for check in checks:
        if check.check_key not in overrideable_keys or check.status not in {"fail", "warn"}:
            normalized.append(check)
            continue

        details = dict(check.details or {})
        details["normalized_for_seed_finalization"] = True

        message = check.message
        if "during seed finalization" not in message.lower():
            message = f"{message} (expected during seed finalization without active provider tokens)"

        recommendations = [
            "Re-run integrity after provider tokens/credits are enabled to confirm the platform is fully healthy.",
        ]
        for recommendation in check.recommendations:
            if recommendation not in recommendations:
                recommendations.append(recommendation)

        normalized.append(
            CheckResult(
                check_key=check.check_key,
                # Demote token-dependent failures to ``info`` during seed
                # finalization. The previous behavior pinned them to
                # ``warn``, which is in the seed contract's
                # ``block_statuses`` and so caused the final gate to
                # roll the seed step up to "warning" on every reset.
                # ``info`` is excluded from the gate by design.
                status="info",
                message=message,
                details=details,
                recommendations=recommendations,
                related_resources=list(check.related_resources or []),
            )
        )

    return normalized


def _json_safe(obj: Any) -> Any:
    """
    Convert arbitrary objects into JSON-serializable forms.

    This is intentionally conservative and best-effort:
    - Enum -> value (or name)
    - datetime -> isoformat
    - dict/list/tuple/set -> recursively converted
    - fallback -> str(obj)
    """
    if obj is None:
        return None
    if isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, datetime):
        try:
            return obj.isoformat()
        except Exception:
            return str(obj)
    if isinstance(obj, Enum):
        try:
            return getattr(obj, "value", None) or obj.name
        except Exception:
            return str(obj)
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(v) for v in obj]
    return str(obj)


def _load_declared_mcp_tool_catalog(db: Session) -> List[Dict[str, Any]]:
    """
    Load tool names declared by MCP server implementations (internal + external).

    Integrity checks should distinguish between:
    - true reference drift (tool name no longer exists anywhere), and
    - runtime availability issues (tool exists in code, but no enabled instance exposed it).

    Two sources:

    1. **Internal servers** — Python classes in `modules/mcp_servers/`. We
       introspect each definition's registered server class for its
       `_tool_definitions` dict. This captures every tool the server CAN
       expose (including any that aren't currently discovered for an
       instance — e.g. during seeding before container handshake).
       Cached in `_DECLARED_MCP_TOOL_CATALOG` since class introspection
       is the slowest part.

    2. **External servers** — definitions with `is_internal=False` (e.g.
       the Liminal Game MCP, OBS bridges, vendor integrations). These
       run in their own containers / runtimes and aren't Python classes
       we can introspect. We pull their tools from `MCPDiscoveredTool`
       rows that point at any instance of the external definition.
       NOT cached — the live discovered set changes with container
       restarts.

       Without this branch, every job referencing a Liminal tool
       (`body.*`, `command.*`, `entity.*`, etc.) was flagged as
       "missing tool reference" by the `jobs.tool_references.missing`
       integrity check even when the Liminal server was healthy and
       serving 228 tools. Observed live: `game-commander`,
       `game-director`, `game-observer` jobs contributed 32 of 33
       reported "missing" refs entirely due to this check-side gap.
    """
    declared_tools: Dict[str, Dict[str, Any]] = {}

    # Branch 1: internal servers via Python introspection (cached).
    global _DECLARED_MCP_TOOL_CATALOG
    if _DECLARED_MCP_TOOL_CATALOG is None:
        internal_tools: Dict[str, Dict[str, Any]] = {}
        try:
            from modules.mcp_servers._framework.mcp_entrypoint import get_server_class

            definitions = db.query(
                MCPServerDefinition.name,
                MCPServerDefinition.default_capability_tags,
            ).filter(
                MCPServerDefinition.is_internal == True  # noqa: E712
            ).all()

            for server_name, default_capability_tags in definitions:
                if not server_name:
                    continue
                server_name_variants = list(
                    dict.fromkeys(
                        [
                            str(server_name).strip(),
                            str(server_name).strip().replace("-", "_"),
                            str(server_name).strip().replace("_", "-"),
                        ]
                    )
                )
                try:
                    server_class = None
                    for server_name_variant in server_name_variants:
                        try:
                            server_class = get_server_class(server_name_variant)
                            break
                        except Exception:
                            continue
                    if server_class is None:
                        raise ValueError(f"No server class registered for {server_name}")
                    server = server_class()
                    for tool_name in getattr(server, "_tool_definitions", {}).keys():
                        normalized_tool_name = str(tool_name or "").strip()
                        if not normalized_tool_name:
                            continue
                        internal_tools.setdefault(
                            normalized_tool_name,
                            {
                                "tool_name": normalized_tool_name,
                                "capabilities": [
                                    str(cap).strip()
                                    for cap in (default_capability_tags or [])
                                    if str(cap).strip()
                                ],
                            },
                        )
                except Exception as exc:  # pragma: no cover - best effort only
                    logger.debug(
                        "Skipping declared tool catalog load for MCP server %s: %s",
                        server_name,
                        exc,
                    )
        except Exception as exc:  # pragma: no cover - best effort only
            logger.warning("Failed to build declared MCP tool catalog: %s", exc)
        _DECLARED_MCP_TOOL_CATALOG = list(internal_tools.values())

    for entry in _DECLARED_MCP_TOOL_CATALOG:
        name = entry.get("tool_name")
        if name and name not in declared_tools:
            declared_tools[name] = dict(entry)

    # Branch 2: external servers via MCPDiscoveredTool — not cached.
    # External MCP servers live in their own containers and aren't
    # introspectable here. Read what their enabled instances have
    # discovered as the authoritative "declared" surface for the check.
    try:
        external_tool_rows = (
            db.query(
                MCPDiscoveredTool.tool_name,
                MCPDiscoveredTool.capabilities,
            )
            .join(
                MCPServerInstance,
                MCPDiscoveredTool.server_instance_id == MCPServerInstance.id,
            )
            .join(
                MCPServerDefinition,
                MCPServerInstance.definition_id == MCPServerDefinition.id,
            )
            .filter(MCPServerDefinition.is_internal == False)  # noqa: E712
            .distinct()
            .all()
        )
        for tool_name, capabilities in external_tool_rows:
            normalized_tool_name = str(tool_name or "").strip()
            if not normalized_tool_name:
                continue
            declared_tools.setdefault(
                normalized_tool_name,
                {
                    "tool_name": normalized_tool_name,
                    "capabilities": [
                        str(cap).strip()
                        for cap in (capabilities or [])
                        if str(cap).strip()
                    ],
                },
            )
    except Exception as exc:  # pragma: no cover - best effort only
        logger.debug(
            "Skipping external MCP tool catalog augmentation: %s", exc
        )

    # Branch 3: virtual in-graph tools — synthesized by graph_factory /
    # tool_gateway at runtime, not exposed by any MCP server instance.
    # These appear in `tool_policy.always_include` lists of jobs that
    # use the tool-discovery primitives (e.g. `toolbox-discovery`).
    # Without including them here, those jobs report drift on
    # `mcp.tool_references.missing` for tools that legitimately exist
    # at runtime.
    #
    # Keep this list in sync with:
    #   * modules/conversations/graph_factory.py — `DISCOVERY_TOOLS`
    #   * modules/providers/external_agents/tool_gateway.py — `ALWAYS_ON_TOOL_NAMES`
    for virtual_tool_name in (
        "list_available_tools",
        "search_available_tools",
        "consult_toolbox",
        "list_available_workflows",
    ):
        declared_tools.setdefault(
            virtual_tool_name,
            {
                "tool_name": virtual_tool_name,
                "capabilities": ["mcp.discover"],
                "source": "virtual_in_graph",
            },
        )

    return list(declared_tools.values())


def _audit_details(family: str, details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    payload = dict(details or {})
    payload.setdefault("audit_ownership", "runtime_integrity")
    payload.setdefault("audit_family", family)
    payload.setdefault("audit_boundary", get_audit_boundary_definition())
    return payload


class PlatformIntegrityService:
    """
    Runs structured integrity checks over seeded + runtime-critical invariants.

    Design constraints:
    - Light mode is DB-only and read-only (safe for scheduled runs).
    - Deep mode can optionally include additional checks (still non-destructive),
      but should remain safe and bounded.
    """

    def __init__(self, db: Session):
        self.db = db

    def run_quick_check(self) -> "QuickHealthResult":
        """
        Run a fast infrastructure health check.

        Returns a simple object with boolean health indicators for
        database, Redis, and Celery. Used by threshold monitoring
        to quickly assess platform health without running full checks.
        """
        # Quick mode should answer "can we talk to core services right now?"
        # Use a direct round-trip DB query instead of the broader DB health report.
        try:
            self.db.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False

        db_results = []
        if not db_ok:
            db_results = self._check_db_health(scope="platform", ecosystem_id=None)
        redis_results = self._check_redis_health(scope="platform")
        celery_results = self._check_celery_health(scope="platform")

        # Keep the deeper DB result for downstream diagnostics, but quick health
        # should not fail solely on non-connectivity DB warnings.
        if not db_ok:
            db_ok = all(r.status != "fail" for r in db_results) if db_results else False
        redis_ok = all(r.status != "fail" for r in redis_results) if redis_results else True
        celery_ok = all(r.status != "fail" for r in celery_results) if celery_results else True

        return QuickHealthResult(
            database_ok=db_ok,
            redis_ok=redis_ok,
            celery_ok=celery_ok,
        )

    def run_and_persist(
        self,
        *,
        scope: IntegrityScope,
        mode: IntegrityMode = "light",
        ecosystem_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> PlatformIntegrityReport:
        started = utcnow()
        checks = self.run_checks(scope=scope, mode=mode, ecosystem_id=ecosystem_id)
        checks = _apply_contextual_check_overrides(checks, metadata)
        checks = _classify_checks(checks, scope=scope)
        finished = utcnow()

        status = _compute_overall_status(checks)
        summary = _summarize(checks, started, finished)
        previous_report = (
            self.db.query(PlatformIntegrityReport)
            .filter(
                PlatformIntegrityReport.scope == scope,
                PlatformIntegrityReport.ecosystem_id == (ecosystem_id if scope == "ecosystem" else None),
            )
            .order_by(PlatformIntegrityReport.created_at.desc())
            .first()
        )

        report = PlatformIntegrityReport(
            scope=scope,
            ecosystem_id=ecosystem_id if scope == "ecosystem" else None,
            mode=mode,
            status=status,
            summary=_json_safe(summary),
            checks=[_json_safe(asdict(c)) for c in checks],
            report_metadata=_json_safe(metadata or {}),
        )
        self.db.add(report)
        self.db.commit()
        self.db.refresh(report)
        previous_status = getattr(previous_report, "status", None) if previous_report else None
        if previous_status in {"fail", "warn"} and status in {"pass", "warn"} and previous_status != status:
            try:
                from modules.services.incident_review_service import (
                    IncidentReviewSignal,
                    create_incident_review_signal,
                )

                create_incident_review_signal(
                    self.db,
                    IncidentReviewSignal(
                        incident_type="integrity_state_transition",
                        affected_subsystem="platform-integrity",
                        scope=scope,
                        entity_id=ecosystem_id if scope == "ecosystem" else None,
                        recovery_state="recovered",
                        severity="high" if previous_status == "fail" else "medium",
                        title="Integrity recovery review",
                        summary=(
                            f"Integrity status improved from {previous_status} to {status} "
                            f"for {scope} scope."
                        ),
                        source_type="platform_integrity_report",
                        source_id=int(report.id),
                        evidence={
                            "previous_report_id": getattr(previous_report, "id", None),
                            "previous_status": previous_status,
                            "current_report_id": report.id,
                            "current_status": status,
                            "summary": summary,
                            "mode": mode,
                        },
                        created_by="platform_integrity_service",
                    ),
                )
            except Exception as review_error:
                logger.warning(
                    "Failed to create incident review signal for integrity transition: %s",
                    review_error,
                )
        return report

    def run_checks(
        self,
        *,
        scope: IntegrityScope,
        mode: IntegrityMode = "light",
        ecosystem_id: Optional[int] = None,
    ) -> List[CheckResult]:
        """
        Run integrity checks organized by tier.

        Tiers:
        - CRITICAL: Platform cannot function without these passing
        - IMPORTANT: Features are broken, action needed within hours
        - INFORMATIONAL: Suboptimal conditions, review when convenient

        See docs/architecture/SYSTEM_INTEGRITY_CHECKS.md for details.
        """
        if scope not in ("platform", "ecosystem"):
            raise ValueError(f"Invalid scope: {scope}")
        if mode not in ("light", "deep"):
            raise ValueError(f"Invalid mode: {mode}")
        if scope == "ecosystem" and not ecosystem_id:
            raise ValueError("ecosystem_id required for ecosystem scope")

        checks: List[CheckResult] = []

        def _safe_check(check_name: str, check_fn) -> List[CheckResult]:
            """Run a check function safely, handling transaction errors."""
            try:
                return check_fn()
            except Exception as e:
                # Rollback to clear failed transaction state
                try:
                    self.db.rollback()
                except Exception:
                    pass
                return [
                    CheckResult(
                        check_key=f"{check_name}.error",
                        status="error",
                        message=f"Check failed with error: {str(e)[:200]}",
                        details={"error_type": type(e).__name__},
                        recommendations=["Review database schema and migrations"],
                    )
                ]

        # ===================================================================
        # TIER 1: CRITICAL
        # Platform cannot function without these. Immediate action required.
        # ===================================================================

        checks.extend(_safe_check("db_health", lambda: self._check_db_health(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("redis_health", lambda: self._check_redis_health(scope=scope)))
        checks.extend(_safe_check("celery_health", lambda: self._check_celery_health(scope=scope)))
        checks.extend(_safe_check("celery_beat_schedule", lambda: self._check_celery_beat_schedule(scope=scope)))
        checks.extend(_safe_check("tenant_isolation", lambda: self._check_tenant_isolation(scope=scope)))

        # ===================================================================
        # TIER 2: IMPORTANT
        # Features are broken, users impacted. Action needed within hours.
        # ===================================================================

        # Scheduled tasks that never got agent responses
        checks.extend(_safe_check("stuck_conversations", lambda: self._check_stuck_conversations(scope=scope, ecosystem_id=ecosystem_id)))

        # Critical periodic tasks not running on schedule
        checks.extend(_safe_check("periodic_tasks", lambda: self._check_periodic_task_execution(scope=scope)))

        # Tasks stuck in "running" state beyond timeout
        checks.extend(_safe_check("zombie_celery", lambda: self._check_zombie_celery_tasks(scope=scope)))

        # Tasks stuck in PENDING state (not being picked up by workers)
        checks.extend(_safe_check("pending_queue", lambda: self._check_pending_task_queue(scope=scope)))

        # Task throughput - are tasks being processed?
        checks.extend(_safe_check("task_throughput", lambda: self._check_task_throughput(scope=scope)))

        # Task over-execution - are tasks running more than scheduled?
        checks.extend(_safe_check("task_over_execution", lambda: self._check_task_over_execution(scope=scope)))

        # job_schedule_runner liveness — has each ecosystem's runner actually fired?
        checks.extend(_safe_check("scheduled_runner_health", lambda: self._check_scheduled_runner_health(scope=scope)))

        # Budget forecast — are any ecosystems on track to exceed their caps before EOD?
        checks.extend(_safe_check("budgets_forecast_within_caps", lambda: self._check_budgets_forecast_within_caps(scope=scope)))

        # Memory system health - are memories being saved?
        checks.extend(_safe_check("memory_health", lambda: self._check_memory_system_health(scope=scope, ecosystem_id=ecosystem_id)))

        # Memory extraction backlog - is extraction task running?
        checks.extend(_safe_check("memory_extraction", lambda: self._check_memory_extraction_backlog(scope=scope, ecosystem_id=ecosystem_id)))

        # LLM provider API keys and configuration
        checks.extend(_safe_check("provider_config", lambda: self._check_provider_config(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("provider_cost_reconciliation", lambda: self._check_provider_cost_reconciliation(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("cost_coverage", lambda: self._check_cost_coverage(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("cost_ledger_reconciliation", lambda: self._check_cost_ledger_reconciliation(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("provider_attempt_coverage", lambda: self._check_provider_attempt_coverage(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("cost_attribution_quality", lambda: self._check_cost_attribution_quality(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("context_reservoirs", lambda: self._check_context_reservoirs(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("summary_duplicate_work", lambda: self._check_summary_duplicate_work(scope=scope, ecosystem_id=ecosystem_id)))

        # Vector provider embedding model configuration
        checks.extend(_safe_check("vector_provider_config", lambda: self._check_vector_provider_config(scope=scope, ecosystem_id=ecosystem_id)))

        # Seeded launch/runtime invariants derived from recent audit findings
        checks.extend(_safe_check("seed_contract_profile", lambda: self._check_seed_contract_profile(scope=scope)))
        checks.extend(_safe_check("seed_core_entities", lambda: self._check_seed_core_entities(scope=scope)))
        checks.extend(_safe_check("seed_org_structure", lambda: self._check_seed_org_structure(scope=scope)))
        checks.extend(_safe_check("seed_agent_onboarding", lambda: self._check_seed_agent_onboarding(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("dashboard_snapshot_readiness", lambda: self._check_dashboard_snapshot_readiness(scope=scope)))
        # Snapshot DRIFT: the status page reads a stored snapshot, not live queries.
        # If the builder silently drops/mis-computes a key (the org / ontology /
        # memory-embedding "silent zero" class found in the June 2026 audit), the
        # page reads 0 while live is non-zero. Fail loudly so that class can't recur.
        checks.extend(_safe_check("snapshot_drift", lambda: self._check_snapshot_drift(scope=scope)))
        checks.extend(_safe_check("provider_catalog_readiness", lambda: self._check_provider_catalog_readiness(scope=scope)))
        checks.extend(_safe_check("agent_model_references", lambda: self._check_agent_model_references(scope=scope, ecosystem_id=ecosystem_id)))
        # Phase 6.2: catches breakers stuck because the underlying model
        # id is invalid (e.g. the 3 inclusionai/ling-2.6-flash breakers
        # the 2026-05-18 audit found stuck for 15+ hours). recoverability=manual
        # — the probe can't help; an operator must reconfigure the source agent.
        checks.extend(_safe_check("circuit_breakers_reference_valid_models", lambda: self._check_circuit_breakers_reference_valid_models(scope=scope, ecosystem_id=ecosystem_id)))
        # Phase 6.5: surface admin-out-of-credits to the operator queue.
        # Currently admin can be halted for hours/days without any signal
        # except "things feel broken." Flags admin halts that have
        # persisted >24h with recoverability=manual.
        checks.extend(_safe_check("admin_halt_observability", lambda: self._check_admin_halt_observability(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("tool_call_telemetry", lambda: self._check_tool_call_telemetry(scope=scope)))
        checks.extend(_safe_check("graceful_failure_contracts", lambda: self._check_graceful_failure_contracts(scope=scope, ecosystem_id=ecosystem_id)))

        # Storage lifecycle: every FileRecord must carry a recognized lf_kind
        # so retention sweeps + quotas categorize it correctly.
        checks.extend(_safe_check("file_record_lf_kind", lambda: self._check_file_record_lf_kind(scope=scope, ecosystem_id=ecosystem_id)))

        # MCP server instances health
        checks.extend(_safe_check("mcp_instances", lambda: self._check_mcp_instances(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("external_mcp_readiness", lambda: self._check_external_mcp_readiness(scope=scope)))

        # Job installs blocked by missing MCP surfaces
        checks.extend(_safe_check("jobs_health", lambda: self._check_jobs_health(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("launch_contracts", lambda: self._check_launch_contracts(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("launch_proof_matrix", lambda: self._check_launch_proof_matrix(scope=scope, ecosystem_id=ecosystem_id)))

        # Job tool references point to actual available tools
        checks.extend(_safe_check("job_tool_references", lambda: self._check_job_tool_references(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("jobs_required_tools_available", lambda: self._check_jobs_required_tools_available(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("memory_permission_prompt_alignment", lambda: self._check_memory_permission_prompt_alignment(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("tasks_deferred_hygiene", lambda: self._check_tasks_deferred_hygiene(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("autonomy_outcome_quality", lambda: self._check_autonomy_outcome_quality(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("social_runtime_artifact_success", lambda: self._check_social_runtime_artifact_success(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("social_room_surface_consistency", lambda: self._check_social_room_surface_consistency(scope=scope, ecosystem_id=ecosystem_id)))
        checks.extend(_safe_check("conversation_highlights_contract", lambda: self._check_conversation_highlights_contract(scope=scope, ecosystem_id=ecosystem_id)))

        # Agent health metrics (error rates, failures)
        checks.extend(_safe_check("agent_health", lambda: self._check_agent_health(scope=scope, ecosystem_id=ecosystem_id)))

        # Consent workflow convergence — pending records left after a reset
        # mean agents are sitting at enabled=False awaiting onboarding. See
        # modules/services/consent_convergence_service.py for the recovery
        # surface and scripts/run_consent_convergence.py for the CLI shim.
        checks.extend(_safe_check("consent_convergence", lambda: self._check_consent_convergence(scope=scope, ecosystem_id=ecosystem_id)))

        # Agent identity coherence: cross-subsystem alignment of declared
        # identity (persona/capabilities/ecosystem) against actual behavior
        # (messages/tool calls/ontology/memories/spend).
        checks.extend(_safe_check("agent_identity_coherence", lambda: self._check_agent_identity_coherence(scope=scope, ecosystem_id=ecosystem_id)))

        # Current degradation states across the system
        checks.extend(_safe_check("degradation_states", lambda: self._check_degradation_states(scope=scope, ecosystem_id=ecosystem_id)))

        # Ontology schema validation (for ecosystems with ontology enabled)
        checks.extend(_safe_check("ontology_schema", lambda: self._check_ontology_schema(scope=scope, ecosystem_id=ecosystem_id)))

        # Ontology extraction health (stuck/failed extractions)
        checks.extend(_safe_check("ontology_extraction", lambda: self._check_ontology_extraction_health(scope=scope, ecosystem_id=ecosystem_id)))

        # livekit-agents SDK surface compatibility — verifies the
        # installed SDK matches what modules/livekit/agent_worker.py
        # was migrated against. Reads a snapshot the worker container
        # publishes to Redis on startup; warns on any drift.
        checks.extend(_safe_check("livekit_agents_sdk", lambda: self._check_livekit_agents_sdk(scope=scope)))

        # ===================================================================
        # TIER 3: INFORMATIONAL
        # Suboptimal conditions. Review when convenient.
        # ===================================================================

        # System tasks (dashboard snapshot, integrity) seeded
        checks.extend(_safe_check("system_tasks", lambda: self._check_system_tasks(scope=scope)))

        # Agent check-in tasks created
        checks.extend(_safe_check("checkins", lambda: self._check_checkins(scope=scope, ecosystem_id=ecosystem_id)))

        # LLM provider API reachability (network test)
        checks.extend(_safe_check("llm_reachability", lambda: self._check_llm_reachability(scope=scope)))

        # LLM provider health (circuit breakers and success rates)
        checks.extend(_safe_check("provider_health", lambda: self._check_provider_health(scope=scope)))

        # Provider credentials: probe each configured provider's external
        # health/credit endpoint and surface invalid keys, low balances, and
        # quota exhaustion as authoritative signals (NOT inferred from
        # internal failure rates). Works for both platform-scope (admin
        # credentials) and tenant-scope (cascades to admin if the tenant has
        # no override).
        checks.extend(_safe_check(
            "provider_credentials",
            lambda: self._check_provider_credentials(scope=scope, ecosystem_id=ecosystem_id),
        ))

        # Agent MCP permissions pointing to valid instances
        checks.extend(_safe_check("mcp_bindings", lambda: self._check_mcp_bindings(scope=scope, ecosystem_id=ecosystem_id)))

        # MCP tool schemas synced recently
        checks.extend(_safe_check("mcp_schema_freshness", lambda: self._check_mcp_schema_freshness(scope=scope, ecosystem_id=ecosystem_id)))

        # Memory extraction ecosystem scoping
        checks.extend(_safe_check("memory_isolation", lambda: self._check_memory_isolation(scope=scope)))

        # Memory type system health
        checks.extend(_safe_check("memory_type_system", lambda: self._check_memory_type_system(scope=scope, ecosystem_id=ecosystem_id)))

        # Ontology data quality (unverified entities, low confidence, stale data)
        checks.extend(_safe_check("ontology_data_quality", lambda: self._check_ontology_data_quality(scope=scope, ecosystem_id=ecosystem_id)))

        # Simulation health (tracks simulation pass rates and recency)
        checks.extend(_safe_check("simulation_health", lambda: self._check_simulation_health(scope=scope)))

        # Osprey policy integration health
        checks.extend(_safe_check("osprey_health", lambda: self._check_osprey_health(scope=scope, ecosystem_id=ecosystem_id)))

        # Public stats surfaces should remain internally consistent for launch use
        checks.extend(_safe_check("public_stats_consistency", lambda: self._check_public_stats_consistency(scope=scope)))

        # ===================================================================
        # DEEP MODE: Additional network/external service probes
        # ===================================================================

        if mode == "deep":
            checks.extend(_safe_check("mcp_reachability", lambda: self._check_mcp_reachability(scope=scope, ecosystem_id=ecosystem_id)))

        return _classify_checks(checks, scope=scope)

    # -----------------------
    # Individual checks
    # -----------------------

    def _check_db_health(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        # Leverage DatabaseHealthCheck to detect migration and connectivity issues.
        try:
            from modules.database_health import DatabaseHealthCheck

            engine = self.db.get_bind()
            checker = DatabaseHealthCheck(engine)  # type: ignore[arg-type]
            result = checker.perform_full_health_check(strict_mode=False)
            ok = bool(result.get("healthy", False)) if isinstance(result, dict) else False

            return [
                CheckResult(
                    check_key="db.health",
                    status="pass" if ok else "fail",
                    message="Database health check passed" if ok else "Database health check failed",
                    details={"result": result} if isinstance(result, dict) else {"result": str(result)},
                    recommendations=[] if ok else ["Review database health output and pending migrations"],
                )
            ]
        except Exception as e:
            return [
                CheckResult(
                    check_key="db.health",
                    status="fail",
                    message="Database health check failed",
                    details={"error": str(e)},
                    recommendations=["Inspect logs for database connectivity or migration status failures"],
                )
            ]

    def _check_mcp_instances(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        results: List[CheckResult] = []

        q = self.db.query(MCPServerInstance).filter(MCPServerInstance.enabled == True)  # noqa: E712
        if scope == "ecosystem":
            from sqlalchemy import or_
            # Ecosystem integrity should include both tenant-scoped instances and
            # shared/global instances (ecosystem_id NULL) available to that tenant.
            q = q.filter(
                or_(
                    MCPServerInstance.ecosystem_id == ecosystem_id,
                    MCPServerInstance.ecosystem_id.is_(None),
                )
            )

        instances = q.all()
        if not instances:
            return [
                CheckResult(
                    check_key="mcp.instances.present",
                    status="fail",
                    message="No enabled MCP server instances found",
                    details={"scope": scope, "ecosystem_id": ecosystem_id},
                    recommendations=[
                        "Run MCP seeding (seed_mcp_definitions + seed_mcp_instances) and ensure instances are enabled",
                    ],
                )
            ]

        # Bulk definition lookup for better diagnostics (avoid N+1).
        def_ids = sorted({int(i.definition_id) for i in instances if i and i.definition_id is not None})
        defs_by_id: Dict[int, MCPServerDefinition] = {}
        if def_ids:
            for d in self.db.query(MCPServerDefinition).filter(MCPServerDefinition.id.in_(def_ids)).all():
                defs_by_id[int(d.id)] = d

        def _instance_diag(inst: MCPServerInstance, tool_count: int) -> Dict[str, Any]:
            d = defs_by_id.get(int(inst.definition_id)) if inst.definition_id is not None else None
            cfg = inst.connection_config or {}
            url = cfg.get("url")
            transport = cfg.get("transport") or (d.transport_type if d else None)
            return {
                "instance_id": int(inst.id),
                "instance_name": inst.instance_name,
                "ecosystem_id": inst.ecosystem_id,
                "enabled": bool(inst.enabled),
                "status": (inst.status or "").strip() or None,
                "discovered_tool_count": int(tool_count),
                "last_tool_sync": inst.last_tool_sync.isoformat() if getattr(inst, "last_tool_sync", None) else None,
                "last_health_check": inst.last_health_check.isoformat() if getattr(inst, "last_health_check", None) else None,
                "last_error": (inst.last_error or None),
                "updated_at": inst.updated_at.isoformat() if getattr(inst, "updated_at", None) else None,
                "connection": {
                    "url": url,
                    "transport": transport,
                },
                "definition": {
                    "id": int(d.id),
                    "name": d.name,
                    "display_name": d.display_name,
                    "scope": d.scope,
                    "transport_type": d.transport_type,
                    "is_internal": bool(d.is_internal),
                } if d else None,
            }

        # Per-instance tool discovery presence
        #
        # The previous version emitted a single `mcp.tools.discovered_nonempty`
        # check that conflated three distinct failure modes:
        #   1. discovery never ran (last_tool_sync IS NULL) — bootstrap timing
        #   2. discovery ran and hard-failed (status='error')
        #   3. discovery succeeded but returned 0 tools (true empty server,
        #      or all tools dropped by schema validation)
        # All three got the same "warn during warmup, otherwise fail" with
        # no way to tell the operator which is hitting. After splitting, each
        # failure mode has its own check key + tailored remediation.
        warmup_minutes = 10
        now = utcnow()

        # Pre-compute tool counts once (avoid the N+1 in the original branch
        # that re-queried every instance for the warm-up heuristic).
        tool_counts: Dict[int, int] = {}
        for inst in instances:
            tool_counts[int(inst.id)] = (
                self.db.query(MCPDiscoveredTool)
                .filter(MCPDiscoveredTool.server_instance_id == inst.id)
                .count()
            )

        never_ran: List[Dict[str, Any]] = []          # last_tool_sync IS NULL
        never_ran_warmup: List[Dict[str, Any]] = []   # never ran but within warmup window
        discovery_failed: List[Dict[str, Any]] = []   # status == 'error'
        empty_after_success: List[Dict[str, Any]] = []  # synced but 0 tools

        for inst in instances:
            tool_count = tool_counts.get(int(inst.id), 0)
            last_sync = getattr(inst, "last_tool_sync", None)
            status_str = (inst.status or "").strip().lower()
            updated_at = getattr(inst, "updated_at", None)
            recent_update = (
                isinstance(updated_at, datetime)
                and (now - updated_at) <= timedelta(minutes=warmup_minutes)
            )

            if status_str == "error":
                # Discovery hard-failed (server unreachable, auth failed,
                # repeated transient errors). The `error` status is set by
                # tool_discovery.py only when the server has 0 tools AND
                # discovery itself failed — so this is the unambiguous
                # "instance is broken" signal.
                discovery_failed.append(_instance_diag(inst, tool_count))
            elif last_sync is None:
                # Discovery has never produced a sync_at timestamp for this
                # instance. Either bootstrap hasn't reached it yet, or the
                # first attempt is still in flight. Warmup window is generous
                # enough to absorb startup-delay + first sync.
                diag = _instance_diag(inst, tool_count)
                if recent_update:
                    never_ran_warmup.append(diag)
                else:
                    never_ran.append(diag)
            elif tool_count <= 0:
                # Discovery completed (last_tool_sync set, status not error)
                # but the table has no MCPDiscoveredTool rows. Means the
                # server actually returned 0 tools, or _sync_tools_to_database
                # dropped them all (schema validation, etc.). True "empty"
                # case — distinct from "never ran" or "discovery failed".
                empty_after_success.append(_instance_diag(inst, tool_count))

        # 1. Discovery never ran on instances past the warmup window — FAIL.
        if never_ran:
            results.append(
                CheckResult(
                    check_key="mcp.discovery.never_ran",
                    status="fail",
                    message=(
                        f"{len(never_ran)} enabled MCP instance(s) have no "
                        f"last_tool_sync timestamp past the warmup window — "
                        f"discovery has not run for them"
                    ),
                    details={"instances": never_ran, "warmup_minutes": warmup_minutes},
                    recommendations=[
                        "Check MCP background sync logs (modules.mcp.background_sync) for skipped servers",
                        "Force a manual sync via Settings → MCP Servers → Sync Tools, or call discover_and_sync_tools(server_id) directly",
                        "Verify the MCP server containers are reachable from the API container (DNS, internal network)",
                    ],
                )
            )
        elif never_ran_warmup:
            # Within warmup — informational only, not a failure.
            results.append(
                CheckResult(
                    check_key="mcp.discovery.never_ran",
                    status="warn",
                    message=(
                        f"{len(never_ran_warmup)} enabled MCP instance(s) "
                        f"have not yet synced (within {warmup_minutes}-minute warmup)"
                    ),
                    details={"instances": never_ran_warmup, "warmup_minutes": warmup_minutes},
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="mcp.discovery.never_ran",
                    status="pass",
                    message="All enabled MCP instances have completed at least one discovery sync",
                    details={"instance_count": len(instances)},
                )
            )

        # 2. Discovery hard-failed on one or more instances — FAIL (not warn).
        # Previously this was emitted as `mcp.instances.status` with status=warn
        # which made the failure quiet enough to miss; promoting to fail with
        # its own key surfaces it on the /status badge.
        if discovery_failed:
            results.append(
                CheckResult(
                    check_key="mcp.discovery.failed",
                    status="fail",
                    message=(
                        f"{len(discovery_failed)} MCP instance(s) have status='error' "
                        f"after tool discovery — server unreachable, auth failed, "
                        f"or repeated transient errors"
                    ),
                    details={"instances": discovery_failed},
                    recommendations=[
                        "Inspect each instance's `last_error` field for the underlying cause",
                        "If the cause is transient (DNS, brief restart), run Sync Tools to clear status",
                        "If persistent, check the MCP server container logs and connection_config.url",
                        "A DegradationState row (scope=mcp_instance) is written for these — autonomous recovery will retry",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="mcp.discovery.failed",
                    status="pass",
                    message="No MCP instances in discovery-failed (error) status",
                    details={"instance_count": len(instances)},
                )
            )

        # 3. True "discovered but empty" case — synced successfully, status
        # not error, but the server reports zero tools (or all dropped by
        # schema validation in _sync_tools_to_database).
        if empty_after_success:
            results.append(
                CheckResult(
                    check_key="mcp.tools.discovered_nonempty",
                    status="fail",
                    message=(
                        f"{len(empty_after_success)} MCP instance(s) synced "
                        f"successfully but registered zero tools — server "
                        f"exposes no tools, or all dropped by schema validation"
                    ),
                    details={"instances": empty_after_success},
                    recommendations=[
                        "Check the MCP server's published tool list (curl <url>/mcp or equivalent)",
                        "Inspect API logs for 'tools_skipped_invalid_schema' entries from tool_discovery._sync_tools_to_database",
                        "If schema validation is dropping tools, fix the server's tool schemas or relax MCP_SCHEMA_VALIDATION_STRICT",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="mcp.tools.discovered_nonempty",
                    status="pass",
                    message="All synced MCP instances have at least one tool registered",
                    details={"instance_count": len(instances)},
                )
            )

        # Backward-compat: keep `mcp.instances.status` so historical
        # dashboards/queries don't break, but its meaning is now narrower
        # — instances in error status (now duplicated under
        # mcp.discovery.failed for the loud-fail path).
        if discovery_failed:
            results.append(
                CheckResult(
                    check_key="mcp.instances.status",
                    status="warn",
                    message=f"{len(discovery_failed)} MCP instance(s) in error status",
                    details={"errored_instances": discovery_failed},
                    recommendations=[
                        "See mcp.discovery.failed for actionable details",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="mcp.instances.status",
                    status="pass",
                    message="No MCP instances are in error status",
                    details={"instance_count": len(instances)},
                )
            )

        return results

    def _check_launch_contracts(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Verify launch-critical seeded work is either completed, still retryable, or
        explicitly public-directory eligible when the seed contract says it should be.

        This catches the class of bugs where intended demo/bootstrap surfaces exist in
        comments/prompts/config but silently disappear behind terminal skipped states or
        missing public directory flags.
        """
        from sqlalchemy import String, and_, cast, func, or_

        results: List[CheckResult] = []
        error_text = func.coalesce(Task.error, Task.last_error, "")
        input_data_text = cast(Task.input_data, String)
        launch_task_types = {
            "ecosystem_startup_bootstrap",
            "initial_behavioral_interview",
            "content_freshness_bootstrap",
            "content_engagement_bootstrap",
            "agent_social_response",
            "agent_task",
            "rag",
        }

        terminal_task_q = self.db.query(Task).filter(Task.status.in_(["failed", "skipped"]))
        if scope == "ecosystem" and ecosystem_id:
            terminal_task_q = terminal_task_q.filter(Task.ecosystem_id == ecosystem_id)

        recoverable_terminal_tasks = (
            terminal_task_q
            .filter(
                or_(
                    Task.task_type.in_(launch_task_types),
                    error_text.ilike("%ecosystem_degraded%"),
                    error_text.ilike("%warmup_period%"),
                )
            )
            .filter(
                or_(
                    Task.status == "skipped",
                    and_(
                        Task.task_type == "rag",
                        error_text.ilike("%File not found in storage provider%"),
                    ),
                )
            )
            .filter(
                ~and_(
                    Task.task_type == "agent_social_response",
                    Task.status == "skipped",
                    input_data_text.ilike("%governed_social_response%"),
                    error_text.ilike("%legacy governed social response%"),
                )
            )
            .order_by(Task.updated_at.desc())
            .limit(25)
            .all()
        )

        active_public_room_drift_q = (
            self.db.query(Conversation, SocialRoom, Ecosystem)
            .join(SocialRoom, SocialRoom.conversation_id == Conversation.id)
            .join(Ecosystem, Ecosystem.id == Conversation.ecosystem_id)
            .filter(Conversation.access_level == "public")
            .filter(Conversation.message_count > 0)
            .filter(or_(Ecosystem.access_level == "public", Ecosystem.is_platform == True))  # noqa: E712
            .filter(or_(Conversation.public_directory_listed != True, Conversation.share_link_token_hash.is_(None)))  # noqa: E712
        )
        if scope == "ecosystem" and ecosystem_id:
            active_public_room_drift_q = active_public_room_drift_q.filter(Conversation.ecosystem_id == ecosystem_id)
        active_public_room_drift = active_public_room_drift_q.order_by(Conversation.message_count.desc()).limit(25).all()

        metadata_text = cast(Conversation.conversation_metadata, String)
        public_intent_drift_q = (
            self.db.query(Conversation)
            .join(Ecosystem, Ecosystem.id == Conversation.ecosystem_id)
            .filter(Conversation.access_level == "public")
            .filter(or_(Ecosystem.access_level == "public", Ecosystem.is_platform == True))  # noqa: E712
            .filter(
                or_(
                    Conversation.title.ilike("Onboarding:%"),
                    metadata_text.ilike("%agent_onboarding%"),
                    metadata_text.ilike("%seeded_public_share%"),
                    metadata_text.ilike("%public_room_share%"),
                    metadata_text.ilike("%public_discovery%"),
                )
            )
            .filter(or_(Conversation.public_directory_listed != True, Conversation.share_link_token_hash.is_(None)))  # noqa: E712
        )
        if scope == "ecosystem" and ecosystem_id:
            public_intent_drift_q = public_intent_drift_q.filter(Conversation.ecosystem_id == ecosystem_id)
        public_intent_drift = public_intent_drift_q.order_by(Conversation.updated_at.desc()).limit(25).all()

        provider_q = (
            self.db.query(FileStorageProvider, Ecosystem)
            .join(Ecosystem, Ecosystem.id == FileStorageProvider.ecosystem_id)
            .filter(FileStorageProvider.provider_name == "local")
            .filter(FileStorageProvider.is_active == True)  # noqa: E712
            .filter(FileStorageProvider.is_default == True)  # noqa: E712
        )
        if scope == "ecosystem" and ecosystem_id:
            provider_q = provider_q.filter(FileStorageProvider.ecosystem_id == ecosystem_id)

        local_storage_drift: List[Dict[str, Any]] = []
        for provider, ecosystem in provider_q.order_by(Ecosystem.slug.asc()).limit(100).all():
            profile = get_provider_isolation_profile(ecosystem, ecosystem_id=ecosystem.id)
            expected_storage_path = build_local_storage_path(profile)
            provider_config = provider.provider_config if isinstance(provider.provider_config, dict) else {}
            actual_storage_path = provider_config.get("storage_path")
            legacy_base_path = provider_config.get("base_path")
            if actual_storage_path != expected_storage_path or legacy_base_path:
                local_storage_drift.append(
                    {
                        "ecosystem_id": ecosystem.id,
                        "ecosystem_slug": ecosystem.slug,
                        "provider_id": provider.id,
                        "actual_storage_path": actual_storage_path,
                        "legacy_base_path": legacy_base_path,
                        "expected_storage_path": expected_storage_path,
                    }
                )

        status = "pass"
        messages: List[str] = []
        if recoverable_terminal_tasks:
            status = "warn"
            messages.append(f"{len(recoverable_terminal_tasks)} launch-critical terminal task(s) sampled")
        if active_public_room_drift:
            status = "warn"
            messages.append(f"{len(active_public_room_drift)} active public room conversation(s) are not directory-ready")
        if public_intent_drift:
            status = "warn"
            messages.append(f"{len(public_intent_drift)} public-intent conversation(s) are not directory-ready")
        if local_storage_drift:
            status = "warn"
            messages.append(f"{len(local_storage_drift)} local storage provider root(s) drift from tenant isolation")

        results.append(
            CheckResult(
                check_key="launch.contract_drift",
                status=status,
                message=(
                    "; ".join(messages)
                    if messages
                    else "Launch bootstrap, onboarding, and public conversation contracts are intact"
                ),
                details={
                    "terminal_task_samples": [
                        {
                            "task_id": task.task_id,
                            "task_type": task.task_type,
                            "status": task.status,
                            "ecosystem_id": task.ecosystem_id,
                            "scheduled_for": task.scheduled_for.isoformat() if task.scheduled_for else None,
                            "error": task.error or task.last_error,
                        }
                        for task in recoverable_terminal_tasks
                    ],
                    "active_public_room_drift_samples": [
                        {
                            "conversation_id": conversation.id,
                            "room_id": room.id,
                            "room_slug": room.slug,
                            "ecosystem_id": conversation.ecosystem_id,
                            "ecosystem_slug": ecosystem.slug,
                            "title": conversation.title,
                            "message_count": conversation.message_count,
                            "public_directory_listed": bool(conversation.public_directory_listed),
                            "has_share_link_token": bool(conversation.share_link_token_hash),
                        }
                        for conversation, room, ecosystem in active_public_room_drift
                    ],
                    "public_intent_drift_samples": [
                        {
                            "conversation_id": conversation.id,
                            "ecosystem_id": conversation.ecosystem_id,
                            "title": conversation.title,
                            "message_count": conversation.message_count,
                            "public_directory_listed": bool(conversation.public_directory_listed),
                            "has_share_link_token": bool(conversation.share_link_token_hash),
                        }
                        for conversation in public_intent_drift
                    ],
                    "local_storage_drift_samples": local_storage_drift[:25],
                },
                recommendations=[
                    "Rehydrate recoverable skipped launch tasks to scheduled instead of leaving them terminal",
                    "Run the public conversation seeder/backfill after reset to ensure public room and onboarding transcripts have share tokens",
                    "Repair local file storage provider roots before retrying RAG tasks with file-missing errors",
                    "Investigate RAG storage-provider file misses before treating vectorization as healthy",
                ] if status != "pass" else [],
            )
        )

        return results

    def _check_launch_proof_matrix(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Deterministic per-ecosystem launch proof for autonomy-critical surfaces."""
        from sqlalchemy import func, or_

        seed_contract = get_active_seed_contract()
        contract_by_slug = {
            contract.slug: contract
            for contract in seed_contract.ecosystem_contracts()
        }
        launch_slugs = sorted(contract_by_slug.keys() or seed_contract.ecosystem_slugs)
        ecosystem_q = self.db.query(Ecosystem).filter(Ecosystem.slug.in_(launch_slugs))
        if scope == "ecosystem" and ecosystem_id:
            ecosystem_q = ecosystem_q.filter(Ecosystem.id == ecosystem_id)
        ecosystems = ecosystem_q.order_by(Ecosystem.slug.asc()).all()
        if not ecosystems:
            return [
                CheckResult(
                    check_key="launch.proof_matrix",
                    status="warn",
                    message="No launch ecosystems found for proof matrix",
                    details={"launch_slugs": launch_slugs, "seed_profile": seed_contract.profile},
                    recommendations=["Run seed/reset before launch proof"],
                    metadata={"seed_blocking": True, "profile_scoped": True, "contract_id": seed_contract.profile},
                )
            ]

        rows: List[Dict[str, Any]] = []
        failures: List[str] = []
        error_text = func.coalesce(Task.error, Task.last_error, "")
        memory_counts_by_ecosystem: Dict[int, int] = {}
        from modules.database import AdminSessionLocal

        admin_db = AdminSessionLocal()
        try:
            memory_rows = (
                admin_db.query(AgentMemory.ecosystem_id, func.count(AgentMemory.id))
                .filter(AgentMemory.ecosystem_id.in_([ecosystem.id for ecosystem in ecosystems]))
                .group_by(AgentMemory.ecosystem_id)
                .all()
            )
            memory_counts_by_ecosystem = {int(row[0]): int(row[1] or 0) for row in memory_rows}
        finally:
            admin_db.close()

        for ecosystem in ecosystems:
            contract = contract_by_slug.get(ecosystem.slug)
            proof = contract.proof if contract else {}
            public_conversations = (
                self.db.query(func.count(Conversation.id))
                .filter(
                    Conversation.ecosystem_id == ecosystem.id,
                    Conversation.public_directory_listed == True,  # noqa: E712
                    # share_link_token was renamed → share_link_token_hash in chunk 2.
                    Conversation.share_link_token_hash.isnot(None),
                )
                .scalar()
                or 0
            )
            social_room_ids = [
                int(row[0])
                for row in (
                    self.db.query(SocialRoom.conversation_id)
                    .join(Conversation, Conversation.id == SocialRoom.conversation_id)
                    .filter(Conversation.ecosystem_id == ecosystem.id)
                    .all()
                )
            ]
            persona_social_messages = 0
            if social_room_ids:
                persona_social_messages = (
                    self.db.query(func.count(Message.id))
                    .join(
                        SocialRoomSubscription,
                        (SocialRoomSubscription.conversation_id == Message.conversation_id)
                        & (SocialRoomSubscription.agent_id == Message.source_agent_id)
                        & (SocialRoomSubscription.is_active == True),  # noqa: E712
                    )
                    .filter(Message.conversation_id.in_(social_room_ids))
                    .filter(Message.role == "assistant")
                    .filter(Message.source_agent_id.isnot(None))
                    .scalar()
                    or 0
                )
            persona_bootstrap_tasks = _count_launch_persona_bootstrap_tasks(self.db, ecosystem.id)
            memories = memory_counts_by_ecosystem.get(int(ecosystem.id), 0)
            ontology_entities = (
                self.db.query(func.count(OntologyEntity.id))
                .filter(
                    OntologyEntity.ecosystem_id == ecosystem.id,
                    OntologyEntity.archived_at == None,  # noqa: E711
                    OntologyEntity.valid_to == None,  # noqa: E711
                )
                .scalar()
                or 0
            )
            failed_rag_storage_tasks = (
                self.db.query(func.count(Task.id))
                .filter(
                    Task.ecosystem_id == ecosystem.id,
                    Task.function_name == "rag_document_processing",
                    Task.status.in_(["failed", "skipped"]),
                    error_text.ilike("%File not found in storage provider%"),
                )
                .scalar()
                or 0
            )
            public_docs = (
                self.db.query(func.count(Content.id))
                .filter(
                    Content.ecosystem_id == ecosystem.id,
                    Content.vector_processing_status.in_(["completed", "ready", "processed"]),
                    or_(Content.access_level == "public", Content.search_tier == "public"),
                )
                .scalar()
                or 0
            )
            public_doc_summaries = (
                self.db.query(func.count(Summary.id))
                .join(Content, Content.id == Summary.subject_id)
                .filter(
                    Content.ecosystem_id == ecosystem.id,
                    Summary.ecosystem_id == ecosystem.id,
                    Summary.subject_type.in_(["document", "content"]),
                    Summary.status.notin_(["failed", "draft", "archived"]),
                    or_(Content.access_level == "public", Content.search_tier == "public"),
                )
                .scalar()
                or 0
            )

            row = {
                "ecosystem_id": ecosystem.id,
                "ecosystem_slug": ecosystem.slug,
                "proof_requirements": proof,
                "public_conversations": public_conversations,
                "social_rooms": len(social_room_ids),
                "persona_social_messages": persona_social_messages,
                "persona_bootstrap_tasks": persona_bootstrap_tasks,
                "memories": memories,
                "ontology_entities": ontology_entities,
                "failed_rag_storage_tasks": failed_rag_storage_tasks,
                "public_docs": public_docs,
                "public_doc_summaries": public_doc_summaries,
            }
            rows.append(row)

            # Per-ecosystem missing-requirement categorization. The four
            # bootstrap-class signals (no public conversations / no persona
            # social-room messages / no memories / no ontology entities) all
            # represent "agents haven't run yet on this fresh seed". The
            # operational signal (failed RAG storage tasks) and mixed
            # "public_doc_summaries" represent real pipeline failures.
            bootstrap_missing: List[str] = []
            operational_missing: List[str] = []
            if bool(proof.get("requires_public_conversations")) and public_conversations == 0:
                bootstrap_missing.append("public conversations")
            if (
                bool(proof.get("requires_social_persona_messages"))
                and social_room_ids
                and persona_social_messages == 0
                and persona_bootstrap_tasks == 0
            ):
                bootstrap_missing.append("persona-authored social room messages")
            if bool(proof.get("requires_memory")) and memories == 0:
                bootstrap_missing.append("memories")
            if bool(proof.get("requires_ontology")) and ontology_entities == 0:
                bootstrap_missing.append("ontology entities")
            if bool(proof.get("requires_rag_ready")) and failed_rag_storage_tasks:
                operational_missing.append("clean RAG storage task state")
            if (
                bool(proof.get("requires_public_content_summaries"))
                and public_docs > 0
                and public_doc_summaries == 0
            ):
                # If public docs exist but summaries don't, this is most
                # likely a Summarizer that hasn't run yet (bootstrap) rather
                # than a failed pipeline. The summarization tasks would
                # themselves produce visible failures via other checks.
                bootstrap_missing.append("public document summaries")

            row["bootstrap_missing"] = list(bootstrap_missing)
            row["operational_missing"] = list(operational_missing)

            missing = operational_missing + bootstrap_missing
            if missing:
                failures.append(f"{ecosystem.slug}: missing {', '.join(missing)}")

        # Overall status follows the same shape as social_launch_readiness:
        # any operational failure across any ecosystem rolls up to ``warn``
        # (which is in block_statuses, so it gates the seed); bootstrap-only
        # findings across one or more ecosystems roll up to ``info``
        # (excluded from block_statuses by design).
        has_operational = any(row["operational_missing"] for row in rows)
        bootstrap_count = sum(len(row["bootstrap_missing"]) for row in rows)
        if has_operational:
            proof_status = "warn"
        elif bootstrap_count:
            proof_status = "info"
        else:
            proof_status = "pass"

        return [
            CheckResult(
                check_key="launch.proof_matrix",
                status=proof_status,
                message=(
                    f"Launch proof matrix has {len(failures)} ecosystem gap(s)"
                    if failures
                    else f"Launch proof matrix passed for {len(rows)} ecosystem(s)"
                ),
                details={
                    "seed_profile": seed_contract.profile,
                    "contract_source": str(seed_contract.source_path) if seed_contract.source_path else None,
                    "ecosystems_checked": len(rows),
                    "rows": rows,
                    "failures": failures,
                    "bootstrap_signals": bootstrap_count,
                    "operational_signals": sum(
                        len(row["operational_missing"]) for row in rows
                    ),
                },
                recommendations=[
                    "Run autonomy queues until each launch ecosystem has concrete public/social/memory/ontology evidence",
                    "Repair failed RAG storage tasks before launch proof",
                    "Backfill public summaries for vector-ready public content",
                ] if failures else [],
                metadata={"seed_blocking": True, "profile_scoped": True, "contract_id": seed_contract.profile},
            )
        ]

    def _check_jobs_health(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Comprehensive job system health checks.

        Checks:
        - jobs.installs.blocked: Job installs blocked by missing MCP surfaces
        - jobs.installs.error: Job installs in error status
        - jobs.agents_without_jobs: Active agents with no job assignments
        - jobs.unused_installs: Job installs with no agent assignments
        - jobs.stack_order_violations: Duplicate stack orders per agent
        - jobs.ecosystem_isolation: Cross-ecosystem assignment violations
        """
        results: List[CheckResult] = []
        from sqlalchemy import String, and_, cast, exists, func
        from sqlalchemy.orm import aliased
        from modules.tools.effective_tool_policy import get_effective_job_assignments

        # Build base queries with scope filtering
        job_install_q = self.db.query(JobInstall)
        agent_q = self.db.query(Agent).filter(Agent.enabled == True)
        assignment_q = self.db.query(AgentJobAssignment)

        if scope == "ecosystem" and ecosystem_id:
            job_install_q = job_install_q.filter(JobInstall.ecosystem_id == ecosystem_id)
            agent_q = agent_q.filter(Agent.ecosystem_id == ecosystem_id)
            assignment_q = assignment_q.join(Agent).filter(Agent.ecosystem_id == ecosystem_id)

        # -------------------------------------------------------------------------
        # CHECK 1: Blocked job installs (expected in dev mode when MCP servers skipped)
        # -------------------------------------------------------------------------
        blocked = job_install_q.filter(JobInstall.status == "blocked").all()
        if blocked:
            # Collect unique missing MCP surfaces for summary
            # missing_mcp_requirements is a list of dicts with definitionName, scope, etc.
            all_missing = set()
            for i in blocked:
                missing = (i.install_config_overrides or {}).get("validation", {}).get("missing_mcp_requirements", [])
                # Extract definitionName from each requirement dict
                for req in missing:
                    if isinstance(req, dict):
                        all_missing.add(req.get("definitionName", "unknown"))
                    else:
                        all_missing.add(str(req))

            results.append(
                CheckResult(
                    check_key="jobs.installs.blocked",
                    # Warning, not fail - blocked jobs are expected when MCP servers are
                    # intentionally skipped in dev/minimal profiles
                    status="warn",
                    message=f"{len(blocked)} job install(s) blocked by unavailable MCP surfaces: {', '.join(sorted(all_missing)) or 'unknown'}",
                    details={
                        "count": len(blocked),
                        "missing_mcp_surfaces": sorted(all_missing),
                        "blocked_installs": [
                            {
                                "job_install_id": i.id,
                                "ecosystem_id": i.ecosystem_id,
                                "release_id": i.release_id,
                                "missing_requirements": (i.install_config_overrides or {}).get("validation", {}).get("missing_mcp_requirements", []),
                            }
                            for i in blocked[:10]  # Limit to 10 for readability
                        ]
                    },
                    recommendations=[
                        "This is expected if running in dev/minimal profile with skipped MCP servers",
                        "For full functionality, run with standard/full profile or enable required MCP servers",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="jobs.installs.blocked",
                    status="pass",
                    message="No blocked job installs",
                )
            )

        # -------------------------------------------------------------------------
        # CHECK 2: Job installs in error status
        # -------------------------------------------------------------------------
        error_installs = job_install_q.filter(JobInstall.status == "error").all()
        if error_installs:
            results.append(
                CheckResult(
                    check_key="jobs.installs.error",
                    status="warn",
                    message=f"{len(error_installs)} job install(s) in error status",
                    details={
                        "count": len(error_installs),
                        "error_installs": [
                            {
                                "job_install_id": i.id,
                                "ecosystem_id": i.ecosystem_id,
                                "release_id": i.release_id,
                            }
                            for i in error_installs[:10]
                        ]
                    },
                    recommendations=[
                        "Investigate error causes in job install logs",
                        "Consider re-installing affected jobs",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="jobs.installs.error",
                    status="pass",
                    message="No job installs in error status",
                )
            )

        # -------------------------------------------------------------------------
        # CHECK 3: Active agents without any effective job assignments
        # -------------------------------------------------------------------------
        scoped_agents = agent_q.all()
        effective_assignments_by_agent = {
            agent.id: get_effective_job_assignments(self.db, agent)
            for agent in scoped_agents
        }
        agents_without_jobs = [
            agent
            for agent in scoped_agents
            if not effective_assignments_by_agent.get(agent.id)
        ]

        if agents_without_jobs:
            # This is important - agents without jobs can't do much
            results.append(
                CheckResult(
                    check_key="jobs.agents_without_jobs",
                    status="warn",
                    message=f"{len(agents_without_jobs)} active agent(s) have no job assignments",
                    details={
                        "count": len(agents_without_jobs),
                        "agents": [
                            {
                                "agent_id": a.id,
                                "agent_slug": a.slug,
                                "agent_name": a.name,
                                "ecosystem_id": a.ecosystem_id,
                            }
                            for a in agents_without_jobs[:10]
                        ]
                    },
                    recommendations=[
                        "Assign appropriate jobs to these agents based on their purpose",
                        "Review package-based job seed assignments for missing entries",
                        "Consider if these agents should be deactivated",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="jobs.agents_without_jobs",
                    status="pass",
                    message="All active agents have job assignments",
                )
            )

        # -------------------------------------------------------------------------
        # CHECK 4: Job installs with no agent assignments (unused)
        # -------------------------------------------------------------------------
        installs_with_assignments = (
            self.db.query(AgentJobAssignment.job_install_id)
            .distinct()
            .subquery()
        )

        unused_installs_q = job_install_q.filter(
            JobInstall.status == "installed",
            ~JobInstall.id.in_(self.db.query(installs_with_assignments.c.job_install_id))
        )
        unused_installs = unused_installs_q.all()

        if unused_installs:
            # Informational - unused installs aren't harmful but indicate incomplete setup
            results.append(
                CheckResult(
                    check_key="jobs.unused_installs",
                    status="pass",  # Informational, not a failure
                    message=f"{len(unused_installs)} job install(s) have no agent assignments",
                    details={
                        "count": len(unused_installs),
                        "unused_installs": [
                            {
                                "job_install_id": i.id,
                                "ecosystem_id": i.ecosystem_id,
                                "release_id": i.release_id,
                            }
                            for i in unused_installs[:10]
                        ]
                    },
                    recommendations=[
                        "Assign these job installs to appropriate agents",
                        "Or remove unused job installs to clean up",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="jobs.unused_installs",
                    status="pass",
                    message="All job installs have agent assignments",
                )
            )

        # -------------------------------------------------------------------------
        # CHECK 4B: Social launch readiness signal
        # -------------------------------------------------------------------------
        # This is intentionally read-only and non-remediating. It gives launch/debug
        # agents a cheap signal for the exact failure mode where social jobs are
        # installed but never assigned, or social bootstrap tasks pile up without
        # creating public posts.
        seed_contract = get_active_seed_contract()
        social_job_slugs = set(seed_contract.job_slugs("social_launch"))
        social_installs_q = (
            job_install_q
            .join(JobRelease, JobRelease.id == JobInstall.release_id)
            .join(JobTemplate, JobTemplate.id == JobRelease.template_id)
            .filter(JobInstall.status == "installed")
        )
        if social_job_slugs:
            social_installs_q = social_installs_q.filter(JobTemplate.slug.in_(social_job_slugs))
        else:
            social_installs_q = social_installs_q.filter(False)
        social_installs = social_installs_q.all()
        social_install_ids = [install.id for install in social_installs]
        social_unassigned = [
            install
            for install in social_installs
            if install.id not in {row[0] for row in self.db.query(AgentJobAssignment.job_install_id).filter(AgentJobAssignment.job_install_id.in_(social_install_ids)).distinct().all()}
        ] if social_install_ids else []

        post_q = self.db.query(func.count(SocialPost.id))
        if scope == "ecosystem" and ecosystem_id:
            post_q = post_q.filter(SocialPost.ecosystem_id == ecosystem_id)
        total_social_posts = post_q.scalar() or 0

        recent_cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        recent_post_q = self.db.query(func.count(SocialPost.id)).filter(SocialPost.created_at >= recent_cutoff)
        if scope == "ecosystem" and ecosystem_id:
            recent_post_q = recent_post_q.filter(SocialPost.ecosystem_id == ecosystem_id)
        recent_social_posts = recent_post_q.scalar() or 0

        social_room_q = self.db.query(SocialRoom).join(
            Conversation, Conversation.id == SocialRoom.conversation_id
        )
        if scope == "ecosystem" and ecosystem_id:
            social_room_q = social_room_q.filter(Conversation.ecosystem_id == ecosystem_id)
        social_room_ids = [int(row[0]) for row in social_room_q.with_entities(SocialRoom.conversation_id).all()]

        subscribed_room_message_count = 0
        social_room_error_messages = 0
        social_room_unsubscribed_agent_messages = 0
        pending_social_room_events = 0
        failed_social_room_events = 0
        if social_room_ids:
            subscribed_room_message_count = (
                self.db.query(func.count(Message.id))
                .join(
                    SocialRoomSubscription,
                    (SocialRoomSubscription.conversation_id == Message.conversation_id)
                    & (SocialRoomSubscription.agent_id == Message.source_agent_id)
                    & (SocialRoomSubscription.is_active == True),  # noqa: E712
                )
                .filter(Message.conversation_id.in_(social_room_ids))
                .filter(Message.role == "assistant")
                .filter(Message.source_agent_id.isnot(None))
                .scalar()
                or 0
            )
            social_room_unsubscribed_agent_messages = (
                self.db.query(func.count(Message.id))
                .outerjoin(
                    SocialRoomSubscription,
                    (SocialRoomSubscription.conversation_id == Message.conversation_id)
                    & (SocialRoomSubscription.agent_id == Message.source_agent_id)
                    & (SocialRoomSubscription.is_active == True),  # noqa: E712
                )
                .filter(Message.conversation_id.in_(social_room_ids))
                .filter(Message.role == "assistant")
                .filter(Message.source_agent_id.isnot(None))
                .filter(SocialRoomSubscription.id.is_(None))
                .scalar()
                or 0
            )
            social_room_error_messages = (
                self.db.query(func.count(Message.id))
                .filter(Message.conversation_id.in_(social_room_ids))
                .filter(Message.content.ilike("[ERROR]%"))
                .scalar()
                or 0
            )
            pending_social_room_events = (
                self.db.query(func.count(SocialRoomEvent.id))
                .filter(SocialRoomEvent.conversation_id.in_(social_room_ids))
                .filter(SocialRoomEvent.status.in_(["pending", "processing"]))
                .scalar()
                or 0
            )
            failed_social_room_events = (
                self.db.query(func.count(SocialRoomEvent.id))
                .filter(SocialRoomEvent.conversation_id.in_(social_room_ids))
                .filter(SocialRoomEvent.status == "failed")
                .scalar()
                or 0
            )

        task_text = cast(Task.input_data, String)
        overdue_cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
        overdue_social_tasks_q = self.db.query(Task).filter(
            Task.status.in_(["scheduled", "pending", "queued"]),
            Task.scheduled_for.isnot(None),
            Task.scheduled_for < overdue_cutoff,
            (
                (Task.task_category == "social")
                | (Task.task_type.in_(["welcome_post", "agent_social_response"]))
                | (task_text.ilike("%create_post%"))
                | (task_text.ilike("%public post%"))
                | (task_text.ilike("%welcome post%"))
                | (task_text.ilike("%content-freshness%"))
                | (task_text.ilike("%socialite%"))
                | (task_text.ilike("%ecosystem-social-publisher%"))
            ),
        )
        if scope == "ecosystem" and ecosystem_id:
            overdue_social_tasks_q = overdue_social_tasks_q.filter(Task.ecosystem_id == ecosystem_id)
        overdue_social_tasks = overdue_social_tasks_q.order_by(Task.scheduled_for.asc()).limit(10).all()

        overdue_execute_agent_tasks_q = self.db.query(func.count(Task.id)).filter(
            Task.status.in_(["scheduled", "pending", "queued"]),
            Task.scheduled_for.isnot(None),
            Task.scheduled_for < overdue_cutoff,
            Task.function_name == "execute_agent_task",
        )
        if scope == "ecosystem" and ecosystem_id:
            overdue_execute_agent_tasks_q = overdue_execute_agent_tasks_q.filter(Task.ecosystem_id == ecosystem_id)
        overdue_execute_agent_tasks = overdue_execute_agent_tasks_q.scalar() or 0

        # Two-tier classification: a fresh seed is *expected* to have unassigned
        # social jobs, zero social posts, and zero persona-authored room
        # messages — agents haven't run yet. Those three signals are
        # ``bootstrap-deferred``: surface them as ``info`` so the report
        # records the state without rolling up the seed step into "warning".
        # The remaining signals (errors, non-subscribed agent messages, failed
        # events, queue overflow, overdue tasks) indicate real operational
        # problems and stay at ``warn``.
        bootstrap_messages: List[str] = []
        operational_messages: List[str] = []
        if social_unassigned:
            bootstrap_messages.append(
                f"{len(social_unassigned)} installed social job(s) have no assignment"
            )
        if total_social_posts == 0 and social_installs:
            bootstrap_messages.append("no social posts exist despite installed social jobs")
        if social_room_ids and subscribed_room_message_count == 0 and social_installs:
            bootstrap_messages.append(
                "no persona-authored subscribed-agent social room messages exist"
            )
        if social_room_error_messages:
            operational_messages.append(
                f"{social_room_error_messages} social room error message(s) detected"
            )
        if social_room_unsubscribed_agent_messages:
            operational_messages.append(
                f"{social_room_unsubscribed_agent_messages} social room message(s) came from non-subscribed agents"
            )
        if failed_social_room_events:
            operational_messages.append(
                f"{failed_social_room_events} failed social room event(s) detected"
            )
        if pending_social_room_events > 100:
            operational_messages.append(
                f"{pending_social_room_events} pending/processing social room event(s) detected"
            )
        if overdue_social_tasks:
            operational_messages.append(
                f"{len(overdue_social_tasks)} overdue social/task-execution item(s) sampled"
            )

        social_messages: List[str] = operational_messages + bootstrap_messages
        if operational_messages:
            social_health_status = "warn"
        elif bootstrap_messages:
            social_health_status = "info"
        else:
            social_health_status = "pass"

        results.append(
            CheckResult(
                check_key="jobs.social_launch_readiness",
                status=social_health_status,
                message=(
                    "; ".join(social_messages)
                    if social_messages
                    else "Social launch readiness checks passed"
                ),
                details={
                    "social_job_installs": len(social_installs),
                    "unassigned_social_job_installs": len(social_unassigned),
                    "total_social_posts": total_social_posts,
                    "recent_social_posts_24h": recent_social_posts,
                    "social_rooms": len(social_room_ids),
                    "subscribed_agent_social_room_messages": subscribed_room_message_count,
                    "social_room_error_messages": social_room_error_messages,
                    "social_room_unsubscribed_agent_messages": social_room_unsubscribed_agent_messages,
                    "pending_social_room_events": pending_social_room_events,
                    "failed_social_room_events": failed_social_room_events,
                    "overdue_social_task_sample_count": len(overdue_social_tasks),
                    "overdue_execute_agent_tasks": overdue_execute_agent_tasks,
                    # Severity-class breakdown for operators consuming the
                    # integrity_report.json artifact (see reset_artifacts.py).
                    "bootstrap_signals": len(bootstrap_messages),
                    "operational_signals": len(operational_messages),
                    "unassigned_samples": [
                        {
                            "job_install_id": install.id,
                            "ecosystem_id": install.ecosystem_id,
                            "release_id": install.release_id,
                        }
                        for install in social_unassigned[:10]
                    ],
                    "overdue_task_samples": [
                        {
                            "task_id": task.task_id,
                            "ecosystem_id": task.ecosystem_id,
                            "status": task.status,
                            "scheduled_for": task.scheduled_for.isoformat() if task.scheduled_for else None,
                            "function_name": task.function_name,
                            "description": task.description,
                        }
                        for task in overdue_social_tasks
                    ],
                },
                recommendations=[
                    "Review social job seed_assignments for ecosystems with unassigned social installs",
                    "Check scheduler logs if social bootstrap tasks remain overdue after reset/seed",
                    "Confirm create_post appears in effective tool policy for representative public agents",
                ] if social_health_status != "pass" else [],
                metadata={"seed_blocking": True, "profile_scoped": True, "contract_id": seed_contract.profile},
            )
        )

        # -------------------------------------------------------------------------
        # CHECK 4C: Critical product activity readiness signal
        # -------------------------------------------------------------------------
        # Memory, content engagement, and issue tracking are launch-critical product
        # behaviors. A reset/seed that leaves these at zero is a configuration or
        # runtime failure, not an acceptable "quiet" state.
        critical_job_slugs = set(seed_contract.job_slugs("critical_activity"))
        critical_installs_q = (
            job_install_q
            .join(JobRelease, JobRelease.id == JobInstall.release_id)
            .join(JobTemplate, JobTemplate.id == JobRelease.template_id)
            .filter(JobInstall.status == "installed")
        )
        if critical_job_slugs:
            critical_installs_q = critical_installs_q.filter(JobTemplate.slug.in_(critical_job_slugs))
        else:
            critical_installs_q = critical_installs_q.filter(False)
        critical_installs = critical_installs_q.all()
        critical_install_ids = [install.id for install in critical_installs]
        assigned_critical_install_ids = {
            row[0]
            for row in self.db.query(AgentJobAssignment.job_install_id)
            .filter(AgentJobAssignment.job_install_id.in_(critical_install_ids))
            .distinct()
            .all()
        } if critical_install_ids else set()
        critical_unassigned = [
            install
            for install in critical_installs
            if install.id not in assigned_critical_install_ids
        ]

        ecosystem_q = self.db.query(Ecosystem)
        if scope == "ecosystem" and ecosystem_id:
            ecosystem_q = ecosystem_q.filter(Ecosystem.id == ecosystem_id)
        scoped_ecosystems = ecosystem_q.order_by(Ecosystem.slug.asc()).all()

        critical_activity_by_ecosystem: List[Dict[str, Any]] = []
        zero_critical_ecosystems: List[Dict[str, Any]] = []
        critical_memory_counts_by_ecosystem: Dict[int, int] = {}
        from modules.database import AdminSessionLocal

        admin_db = AdminSessionLocal()
        try:
            memory_rows = (
                admin_db.query(AgentMemory.ecosystem_id, func.count(AgentMemory.id))
                .filter(AgentMemory.ecosystem_id.in_([ecosystem.id for ecosystem in scoped_ecosystems]))
                .group_by(AgentMemory.ecosystem_id)
                .all()
            )
            critical_memory_counts_by_ecosystem = {int(row[0]): int(row[1] or 0) for row in memory_rows}
        finally:
            admin_db.close()

        for ecosystem in scoped_ecosystems:
            memory_count = critical_memory_counts_by_ecosystem.get(int(ecosystem.id), 0)
            content_comment_count = (
                self.db.query(func.count(Comment.id))
                .filter(Comment.subject_type == "content")
                .filter(Comment.subject_ecosystem_id == ecosystem.id)
                .scalar()
                or 0
            )
            content_reaction_count = (
                self.db.query(func.count(Reaction.id))
                .filter(Reaction.subject_type == "content")
                .filter(Reaction.subject_ecosystem_id == ecosystem.id)
                .scalar()
                or 0
            )
            content_event_count = (
                self.db.query(func.count(EngagementEvent.id))
                .filter(EngagementEvent.subject_type == "content")
                .filter(EngagementEvent.subject_ecosystem_id == ecosystem.id)
                .scalar()
                or 0
            )
            project_count = (
                self.db.query(func.count(InternalProject.id))
                .filter(InternalProject.ecosystem_id == ecosystem.id)
                .scalar()
                or 0
            )
            issue_count = (
                self.db.query(func.count(InternalIssue.id))
                .join(InternalProject, InternalProject.id == InternalIssue.project_id)
                .filter(InternalProject.ecosystem_id == ecosystem.id)
                .scalar()
                or 0
            )
            row = {
                "ecosystem_id": ecosystem.id,
                "ecosystem_slug": ecosystem.slug,
                "agent_memories": memory_count,
                "content_comments": content_comment_count,
                "content_reactions": content_reaction_count,
                "content_engagement_events": content_event_count,
                "projects": project_count,
                "issues": issue_count,
            }
            critical_activity_by_ecosystem.append(row)

            content_activity_count = content_comment_count + content_reaction_count + content_event_count
            zero_reasons = []
            if memory_count == 0:
                zero_reasons.append("memory")
            if content_activity_count == 0:
                zero_reasons.append("content_engagement")
            if issue_count == 0:
                zero_reasons.append("issues")
            has_any_critical_activity = any(
                count > 0
                for count in (memory_count, content_activity_count, project_count, issue_count)
            )
            if not has_any_critical_activity:
                zero_critical_ecosystems.append({**row, "zero_reasons": zero_reasons})

        critical_health_status = "pass"
        critical_messages: List[str] = []
        if critical_unassigned:
            critical_health_status = "warn"
            critical_messages.append(f"{len(critical_unassigned)} critical job install(s) have no assignment")
        if zero_critical_ecosystems:
            critical_health_status = "warn"
            critical_messages.append(f"{len(zero_critical_ecosystems)} ecosystem(s) have zero critical activity")

        results.append(
            CheckResult(
                check_key="jobs.critical_activity_readiness",
                status=critical_health_status,
                message=(
                    "; ".join(critical_messages)
                    if critical_messages
                    else "Critical memory, content engagement, and issue activity checks passed"
                ),
                details={
                    "critical_job_installs": len(critical_installs),
                    "unassigned_critical_job_installs": len(critical_unassigned),
                    "ecosystems_with_zero_critical_activity": len(zero_critical_ecosystems),
                    "activity_by_ecosystem": critical_activity_by_ecosystem[:25],
                    "zero_activity_samples": zero_critical_ecosystems[:25],
                    "unassigned_samples": [
                        {
                            "job_install_id": install.id,
                            "ecosystem_id": install.ecosystem_id,
                            "release_id": install.release_id,
                        }
                        for install in critical_unassigned[:10]
                    ],
                },
                recommendations=[
                    "Review baseline-memory, baseline-content, content-engagement-cycle, and project-manager seed assignments",
                    "Confirm memory, content, and projects MCP servers are healthy and discovered",
                    "After reset/seed, inspect startup tasks for content engagement and PM bootstrap completion",
                ] if critical_health_status != "pass" else [],
                metadata={"seed_blocking": True, "profile_scoped": True, "contract_id": seed_contract.profile},
            )
        )

        # -------------------------------------------------------------------------
        # CHECK 5: Duplicate stack_order within same agent (data integrity)
        # -------------------------------------------------------------------------
        # Find agents with duplicate stack_order values across their job assignments.
        # stack_order is per-agent (determines job processing order for THAT agent).
        # Different agents having the same stack_order for the same job is VALID.
        # The same agent having two different jobs at the same stack_order is
        # technically handled by secondary sort (id), but indicates potential
        # misconfiguration. This is informational only - not a blocking issue.
        duplicate_stack_orders = (
            self.db.query(
                AgentJobAssignment.agent_id,
                AgentJobAssignment.stack_order,
                func.count(AgentJobAssignment.id).label("count")
            )
            .group_by(AgentJobAssignment.agent_id, AgentJobAssignment.stack_order)
            .having(func.count(AgentJobAssignment.id) > 1)
            .all()
        )

        # This is informational - duplicates are handled gracefully by secondary sort
        results.append(
            CheckResult(
                check_key="jobs.stack_order_info",
                status="pass",
                message=f"Job stack_order check complete ({len(duplicate_stack_orders)} agents have jobs at same position, handled by secondary sort)",
                details={
                    "agents_with_tied_positions": len(duplicate_stack_orders),
                    "note": "Tied stack_order values are resolved by assignment ID (insertion order)"
                } if duplicate_stack_orders else None,
            )
        )

        # -------------------------------------------------------------------------
        # CHECK 6: Inherited assignment visibility
        # -------------------------------------------------------------------------
        inherited_assignment_rows = assignment_q.filter(
            (AgentJobAssignment.team_id.isnot(None)) | (AgentJobAssignment.org_role_id.isnot(None))
        ).all()
        agents_with_inherited_jobs = []
        for agent in scoped_agents:
            inherited = [
                assignment
                for assignment in effective_assignments_by_agent.get(agent.id, [])
                if assignment.agent_id != agent.id
            ]
            if inherited:
                agents_with_inherited_jobs.append(
                    {
                        "agent_id": agent.id,
                        "agent_slug": agent.slug,
                        "ecosystem_id": agent.ecosystem_id,
                        "inherited_assignment_count": len(inherited),
                        "sources": sorted({assignment.assignee_type for assignment in inherited}),
                    }
                )

        results.append(
            CheckResult(
                check_key="jobs.inherited_assignment_visibility",
                status="pass",
                message=(
                    f"{len(inherited_assignment_rows)} inherited job assignment row(s); "
                    f"{len(agents_with_inherited_jobs)} active agent(s) currently inherit jobs"
                ),
                details={
                    "inherited_assignment_rows": len(inherited_assignment_rows),
                    "agents_with_inherited_jobs": len(agents_with_inherited_jobs),
                    "sample_agents": agents_with_inherited_jobs[:10],
                    "note": "Runtime job resolution should use effective assignment helpers, not direct agent_id-only queries.",
                },
            )
        )

        # -------------------------------------------------------------------------
        # CHECK 7: Cross-ecosystem assignment violations
        # -------------------------------------------------------------------------
        # Find assignments where agent's ecosystem != job install's ecosystem
        # EXCEPTION: Admin ecosystem agents (system agents) are allowed to have
        # cross-ecosystem assignments since they're designed to operate platform-wide
        admin_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        admin_ecosystem_id = admin_ecosystem.id if admin_ecosystem else None

        cross_ecosystem_query = (
            self.db.query(AgentJobAssignment, Agent, JobInstall)
            .join(Agent, AgentJobAssignment.agent_id == Agent.id)
            .join(JobInstall, AgentJobAssignment.job_install_id == JobInstall.id)
            .filter(Agent.ecosystem_id != JobInstall.ecosystem_id)
        )

        # Exclude admin ecosystem agents from violation check (they're system agents)
        if admin_ecosystem_id:
            cross_ecosystem_query = cross_ecosystem_query.filter(
                Agent.ecosystem_id != admin_ecosystem_id
            )

        cross_ecosystem = cross_ecosystem_query.all()

        if cross_ecosystem:
            results.append(
                CheckResult(
                    check_key="jobs.ecosystem_isolation",
                    status="fail",
                    message=f"{len(cross_ecosystem)} job assignment(s) violate ecosystem isolation",
                    details={
                        "count": len(cross_ecosystem),
                        "violations": [
                            {
                                "assignment_id": aja.id,
                                "agent_id": agent.id,
                                "agent_slug": agent.slug,
                                "agent_ecosystem_id": agent.ecosystem_id,
                                "job_install_id": ji.id,
                                "job_ecosystem_id": ji.ecosystem_id,
                            }
                            for aja, agent, ji in cross_ecosystem[:10]
                        ]
                    },
                    recommendations=[
                        "Remove cross-ecosystem assignments immediately",
                        "Ensure agents only have jobs from their own ecosystem",
                        "This is a critical multi-tenant isolation violation",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="jobs.ecosystem_isolation",
                    status="pass",
                    message="No cross-ecosystem assignment violations (admin ecosystem agents excluded)",
                )
            )

        # -------------------------------------------------------------------------
        # METRICS SUMMARY (informational)
        # -------------------------------------------------------------------------
        total_installs = job_install_q.count()
        total_assignments = assignment_q.count()
        total_agents = agent_q.count()
        agents_with_jobs_count = total_agents - len(agents_without_jobs)

        results.append(
            CheckResult(
                check_key="jobs.metrics_summary",
                status="pass",
                message=f"Jobs system: {total_installs} installs, {total_assignments} assignments, {agents_with_jobs_count}/{total_agents} agents with jobs",
                details={
                    "total_job_installs": total_installs,
                    "total_job_assignments": total_assignments,
                    "total_active_agents": total_agents,
                    "agents_with_jobs": agents_with_jobs_count,
                    "agents_without_jobs": len(agents_without_jobs),
                    "blocked_installs": len(blocked),
                    "error_installs": len(error_installs),
                    "unused_installs": len(unused_installs),
                    "inherited_assignment_rows": len(inherited_assignment_rows),
                    "agents_with_inherited_jobs": len(agents_with_inherited_jobs),
                },
            )
        )

        return results

    def _check_job_tool_references(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Verify that tools referenced in job definitions actually exist.

        Jobs define tool_policy.always_include lists of tool names that agents
        should have access to when assigned the job. This check ensures those
        tools actually exist in the MCP discovery system.

        Checks:
        - jobs.tool_references.missing: Tools referenced in jobs that don't exist
        - jobs.tool_references.summary: Summary of tool reference health
        """
        results: List[CheckResult] = []

        try:
            # Get the currently available MCP tools plus the statically declared
            # tool catalog so we can distinguish runtime availability gaps from
            # real reference drift.
            available_tool_rows = (
                self.db.query(MCPDiscoveredTool)
                .join(MCPServerInstance)
                .filter(MCPServerInstance.enabled == True)  # noqa: E712
                .filter(MCPDiscoveredTool.enabled == True)  # noqa: E712
                .all()
            )
            available_tools = [
                {
                    "tool_name": tool.tool_name,
                    "capabilities": tool.capabilities or [],
                }
                for tool in available_tool_rows
                if tool.tool_name
            ]
            declared_tools = _load_declared_mcp_tool_catalog(self.db)
            available_tool_names = {tool["tool_name"] for tool in available_tools}
            available_workflow_slugs = {
                slug
                for (slug,) in self.db.query(LangGraphWorkflow.slug).distinct().all()
                if slug
            }
            enabled_definition_names = {
                name
                for (name,) in (
                    self.db.query(MCPServerDefinition.name)
                    .join(MCPServerInstance, MCPServerInstance.definition_id == MCPServerDefinition.id)
                    .filter(MCPServerInstance.enabled == True)  # noqa: E712
                    .distinct()
                    .all()
                )
                if name
            }
            definitions_with_discovered_tools = {
                name
                for (name,) in (
                    self.db.query(MCPServerDefinition.name)
                    .join(MCPServerInstance, MCPServerInstance.definition_id == MCPServerDefinition.id)
                    .join(MCPDiscoveredTool, MCPDiscoveredTool.server_instance_id == MCPServerInstance.id)
                    .filter(
                        MCPServerInstance.enabled == True,  # noqa: E712
                        MCPDiscoveredTool.enabled == True,  # noqa: E712
                    )
                    .distinct()
                    .all()
                )
                if name
            }

            # Only validate releases that are actively installed. Catalog-wide
            # package drift belongs in a packaging audit, not live runtime health.
            release_query = (
                self.db.query(JobRelease)
                .join(JobTemplate, JobRelease.template_id == JobTemplate.id)
                .join(JobInstall, JobInstall.release_id == JobRelease.id)
                .filter(JobInstall.status == "installed")
            )

            if scope == "ecosystem" and ecosystem_id:
                release_query = release_query.filter(JobInstall.ecosystem_id == ecosystem_id)

            releases = list({release.id: release for release in release_query.all()}.values())

            # Track missing or inconsistent references per job
            jobs_with_reference_issues = []
            all_referenced_tools = set()
            all_missing_tools = set()
            all_optional_missing_tools = set()
            all_unavailable_tools = set()
            all_uncovered_capabilities = set()
            all_missing_workflows = set()

            for release in releases:
                manifest = release.manifest_json or {}
                surface = collect_job_reference_surface(manifest)
                tool_allowlist = surface["tool_allowlist"]
                tool_denylist = surface["tool_denylist"]
                required_capabilities = surface["required_capabilities"]
                workflow_refs = surface["workflow_allowlist"]

                all_referenced_tools.update(tool_allowlist)
                all_referenced_tools.update(tool_denylist)
                tool_policy = manifest.get("tool_policy") if isinstance(manifest, dict) else {}
                fallback_to_all = bool((tool_policy or {}).get("fallback_to_all"))
                mcp_requirements = (manifest.get("mcp_requirements") or {}) if isinstance(manifest, dict) else {}
                requirements = mcp_requirements.get("requirements") if isinstance(mcp_requirements, dict) else []
                has_required_mcp_requirements = any(
                    bool(req.get("required"))
                    for req in (requirements or [])
                    if isinstance(req, dict)
                )
                requirement_definition_names = sorted(
                    {
                        str(req.get("definitionName")).strip()
                        for req in (requirements or [])
                        if isinstance(req, dict) and str(req.get("definitionName") or "").strip()
                    }
                )
                unavailable_requirement_definitions = sorted(
                    name
                    for name in requirement_definition_names
                    if name not in enabled_definition_names or name not in definitions_with_discovered_tools
                )

                allow_declared_resolution = resolve_job_tool_references(tool_allowlist, declared_tools)
                raw_missing = sorted(
                    set(allow_declared_resolution["missing_refs"])
                )
                # Some jobs intentionally declare broad optional tool lists and rely on
                # fallback-to-all behavior when those optional MCP surfaces are absent.
                # Treat those as availability gaps, not hard reference drift.
                optional_missing = sorted(
                    set(
                        (
                            raw_missing
                            if raw_missing and fallback_to_all and not has_required_mcp_requirements
                            else []
                        )
                        + (
                            raw_missing
                            if raw_missing and unavailable_requirement_definitions
                            else []
                        )
                    )
                )
                missing = sorted(set(raw_missing) - set(optional_missing))

                allow_available_resolution = resolve_job_tool_references(tool_allowlist, available_tools)
                unavailable = sorted(
                    (
                        set(allow_available_resolution["missing_refs"])
                    ) - set(missing)
                )
                uncovered_capabilities = find_uncovered_required_capabilities(required_capabilities, available_tools)
                missing_workflows = sorted(
                    workflow_ref
                    for workflow_ref in workflow_refs
                    if workflow_ref not in available_workflow_slugs
                )

                if missing:
                    all_missing_tools.update(missing)
                if optional_missing:
                    all_optional_missing_tools.update(optional_missing)
                if unavailable:
                    all_unavailable_tools.update(unavailable)
                if uncovered_capabilities:
                    all_uncovered_capabilities.update(uncovered_capabilities)
                if missing_workflows:
                    all_missing_workflows.update(missing_workflows)

                if missing or unavailable or uncovered_capabilities or missing_workflows:
                    template = self.db.query(JobTemplate).filter(JobTemplate.id == release.template_id).first()
                    jobs_with_reference_issues.append({
                        "job_slug": template.slug if template else f"template_{release.template_id}",
                        "job_name": template.display_name if template else "Unknown",
                        "version": release.version,
                        "missing_tool_refs": missing,
                        "optional_missing_tool_refs": optional_missing,
                        "unavailable_tool_refs": unavailable,
                        "uncovered_required_capabilities": sorted(uncovered_capabilities),
                        "missing_workflow_refs": missing_workflows,
                        "total_tool_allowlist_refs": len(tool_allowlist),
                        "total_tool_denylist_refs": len(tool_denylist),
                        "fallback_to_all": fallback_to_all,
                        "has_required_mcp_requirements": has_required_mcp_requirements,
                        "unavailable_requirement_definitions": unavailable_requirement_definitions,
                    })

            if jobs_with_reference_issues:
                jobs_with_reference_issues.sort(
                    key=lambda x: (
                        -len(x["missing_tool_refs"]),
                        -len(x["unavailable_tool_refs"]),
                        -len(x["uncovered_required_capabilities"]),
                        -len(x["missing_workflow_refs"]),
                    )
                )

                drift_present = bool(all_missing_tools or all_uncovered_capabilities or all_missing_workflows)
                if drift_present:
                    status = "warn"
                    message = (
                        f"{len(jobs_with_reference_issues)} job(s) have reference drift "
                        f"({len(all_missing_tools)} missing tool refs, "
                        f"{len(all_unavailable_tools)} unavailable tool refs, "
                        f"{len(all_uncovered_capabilities)} uncovered capability refs, "
                        f"{len(all_missing_workflows)} missing workflow refs, "
                        f"{len(all_optional_missing_tools)} optional missing tool refs)"
                    )
                elif all_unavailable_tools:
                    status = "pass"
                    message = (
                        f"No job reference drift detected; {len(all_unavailable_tools)} declared tool ref(s) "
                        "are currently unavailable on enabled MCP instances"
                    )
                else:
                    status = "pass"
                    message = "All job tool, capability, and workflow references are valid"

                results.append(
                    CheckResult(
                        check_key="jobs.tool_references.missing",
                        status=status,
                        message=message,
                        details={
                            "jobs_with_reference_issues": len(jobs_with_reference_issues),
                            "unique_missing_tools": sorted(all_missing_tools),
                            "unique_optional_missing_tools": sorted(all_optional_missing_tools),
                            "unique_unavailable_tools": sorted(all_unavailable_tools),
                            "unique_uncovered_required_capabilities": sorted(all_uncovered_capabilities),
                            "unique_missing_workflow_refs": sorted(all_missing_workflows),
                            "affected_jobs": jobs_with_reference_issues[:15],  # Limit for readability
                        },
                        recommendations=[
                            "Update job definitions to use correct tool names",
                            "Ensure required_capabilities are actually covered by discovered tool capabilities",
                            "Update workflow_policy references to existing workflow slugs",
                            "If tools exist in code but not on enabled instances, enable the relevant MCP surface or block the job install",
                            "Run MCP tool discovery to refresh available tools",
                        ] if drift_present or all_unavailable_tools else [],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="jobs.tool_references.missing",
                        status="pass",
                        message="All job tool, capability, and workflow references are valid",
                    )
                )

            # Summary check
            results.append(
                CheckResult(
                    check_key="jobs.tool_references.summary",
                    status="pass",
                    message=f"Job tool references: {len(all_referenced_tools)} unique tools across {len(releases)} job releases",
                    details={
                        "total_releases_checked": len(releases),
                        "unique_tools_referenced": len(all_referenced_tools),
                        "available_mcp_tools": len(available_tool_names),
                        "missing_tool_count": len(all_missing_tools),
                        "uncovered_required_capability_count": len(all_uncovered_capabilities),
                        "missing_workflow_ref_count": len(all_missing_workflows),
                        "jobs_with_issues": len(jobs_with_reference_issues),
                    },
                )
            )

        except Exception as e:
            logger.error(f"Job tool references check failed: {e}", exc_info=True)
            results.append(
                CheckResult(
                    check_key="jobs.tool_references.missing",
                    status="warn",
                    message="Could not validate job tool references",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_jobs_required_tools_available(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Validate job_contract.required_tools against job tool grants and discovered MCP tools."""
        available_tools = {
            row.tool_name
            for row in (
                self.db.query(MCPDiscoveredTool)
                .join(MCPServerInstance)
                .filter(MCPServerInstance.enabled == True)  # noqa: E712
                .filter(MCPDiscoveredTool.enabled == True)  # noqa: E712
                .all()
            )
            if row.tool_name
        }
        release_query = (
            self.db.query(JobRelease)
            .join(JobInstall, JobInstall.release_id == JobRelease.id)
            .filter(JobInstall.status == "installed")
        )
        if scope == "ecosystem" and ecosystem_id:
            release_query = release_query.filter(JobInstall.ecosystem_id == ecosystem_id)

        affected: List[Dict[str, Any]] = []
        checked = 0
        for release in list({r.id: r for r in release_query.all()}.values()):
            manifest = release.manifest_json if isinstance(release.manifest_json, dict) else {}
            contract = manifest.get("job_contract") if isinstance(manifest.get("job_contract"), dict) else {}
            required_tools = contract.get("required_tools") if isinstance(contract.get("required_tools"), list) else []
            scheduled_tasks = manifest.get("scheduled_tasks") if isinstance(manifest.get("scheduled_tasks"), list) else []
            for item in scheduled_tasks:
                if isinstance(item, dict) and isinstance(item.get("required_tools"), list):
                    required_tools = list({*required_tools, *item.get("required_tools")})
            if not required_tools:
                continue
            checked += 1
            tool_policy = manifest.get("tool_policy") if isinstance(manifest.get("tool_policy"), dict) else {}
            grants = set(tool_policy.get("always_include") or [])
            missing_grant = sorted(t for t in required_tools if t not in grants and not tool_policy.get("fallback_to_all"))
            missing_discovery = sorted(t for t in required_tools if t not in available_tools)
            if missing_grant or missing_discovery:
                template = self.db.query(JobTemplate).filter(JobTemplate.id == release.template_id).first()
                affected.append({
                    "job_slug": getattr(template, "slug", None),
                    "version": release.version,
                    "missing_grants": missing_grant,
                    "missing_discovered_tools": missing_discovery,
                })

        return [
            CheckResult(
                check_key="jobs.required_tools_available",
                status="warn" if affected else "pass",
                message=(
                    f"{len(affected)} job contract(s) require tools that are not granted or discovered"
                    if affected
                    else "Installed job contracts have required tools granted and discoverable"
                ),
                details={"contracts_checked": checked, "affected_jobs": affected[:20]},
                recommendations=[
                    "Update job tool_policy.always_include or required_tools so preflight contracts match actual grants",
                    "Refresh MCP discovery for missing but implemented tools",
                ] if affected else [],
            )
        ]

    def _check_memory_permission_prompt_alignment(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Detect installed jobs that ask for memory writes without memory MCP requirements."""
        release_query = (
            self.db.query(JobRelease)
            .join(JobInstall, JobInstall.release_id == JobRelease.id)
            .filter(JobInstall.status == "installed")
        )
        if scope == "ecosystem" and ecosystem_id:
            release_query = release_query.filter(JobInstall.ecosystem_id == ecosystem_id)

        affected: List[Dict[str, Any]] = []
        for release in list({r.id: r for r in release_query.all()}.values()):
            manifest = release.manifest_json if isinstance(release.manifest_json, dict) else {}
            blob = str(manifest).lower()
            asks_memory_write = "save_agent_memory" in blob or "memory.persist" in blob
            if not asks_memory_write:
                continue
            requirements = ((manifest.get("mcp_requirements") or {}).get("requirements") or [])
            has_memory_req = any(
                isinstance(req, dict)
                and req.get("definitionName") == "memory"
                and req.get("permissionLevel") in {"write", "admin"}
                for req in requirements
            )
            tool_policy = manifest.get("tool_policy") if isinstance(manifest.get("tool_policy"), dict) else {}
            has_memory_tool = "save_agent_memory" in set(tool_policy.get("always_include") or [])
            if not has_memory_req or not has_memory_tool:
                template = self.db.query(JobTemplate).filter(JobTemplate.id == release.template_id).first()
                affected.append({
                    "job_slug": getattr(template, "slug", None),
                    "has_memory_requirement": has_memory_req,
                    "has_save_memory_tool_grant": has_memory_tool,
                })

        return [
            CheckResult(
                check_key="memory.permission_prompt_alignment",
                status="warn" if affected else "pass",
                message=(
                    f"{len(affected)} installed job(s) ask for memory writes without matching memory permission/tool grants"
                    if affected
                    else "Installed memory-writing jobs declare matching memory permissions and tools"
                ),
                details={"affected_jobs": affected[:20]},
                recommendations=[
                    "Do not prompt agents to save institutional memory unless the memory MCP is required and save_agent_memory is granted",
                ] if affected else [],
            )
        ]

    def _check_tasks_deferred_hygiene(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Detect stale deferrals, active tasks with stale errors, and invisible retry rows."""
        cutoff = datetime.now(timezone.utc) - timedelta(hours=2)
        query = self.db.query(Task)
        if scope == "ecosystem" and ecosystem_id:
            query = query.filter(Task.ecosystem_id == ecosystem_id)

        stale_deferred = int(
            query.filter(
                Task.status.in_(["scheduled", "pending"]),
                Task.error.ilike("Deferred:%"),
                Task.scheduled_for < cutoff,
            ).count()
            or 0
        )
        active_with_stale_error = int(
            query.filter(
                Task.status.in_(["scheduled", "queued", "running"]),
                Task.last_error.isnot(None),
            ).count()
            or 0
        )
        invisible_retry = int(
            query.filter(
                Task.status == "pending",
                Task.next_run.isnot(None),
            ).count()
            or 0
        )
        issues = []
        if stale_deferred:
            issues.append(f"{stale_deferred} deferred task(s) are overdue")
        if active_with_stale_error:
            issues.append(f"{active_with_stale_error} active task(s) still carry last_error")
        if invisible_retry:
            issues.append(f"{invisible_retry} pending task(s) have next_run and may be invisible to the checker")

        return [
            CheckResult(
                check_key="tasks.deferred_hygiene",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "Deferred task state is schedulable and clean",
                details={
                    "stale_deferred": stale_deferred,
                    "active_with_stale_error": active_with_stale_error,
                    "pending_with_next_run": invisible_retry,
                },
                recommendations=[
                    "Use status='scheduled' with scheduled_for/next_run for recoverable deferrals",
                    "Clear last_error when tasks are successfully queued",
                ] if issues else [],
            )
        ]

    def _check_autonomy_outcome_quality(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Summarize whether recent autonomous work produced verified durable outcomes."""
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        query = self.db.query(Task).filter(
            Task.task_type.in_(["agent_autonomy_moment", "job_scheduled_work"]),
            Task.last_run >= cutoff,
        )
        if scope == "ecosystem" and ecosystem_id:
            query = query.filter(Task.ecosystem_id == ecosystem_id)
        tasks = query.limit(500).all()

        verified = 0
        journal_only = 0
        nonproductive = 0
        outcome_types: Dict[str, int] = {}
        for task in tasks:
            tool_results = task.tool_results if isinstance(task.tool_results, dict) else {}
            outcome = tool_results.get("outcome_verification") if isinstance(tool_results, dict) else None
            if isinstance(outcome, dict):
                status = str(outcome.get("productive_status") or "").lower()
                if outcome.get("verified"):
                    verified += 1
                    outcome_type = str(outcome.get("outcome_type") or "unknown")
                    outcome_types[outcome_type] = outcome_types.get(outcome_type, 0) + 1
                elif status == "journal_only":
                    journal_only += 1
                else:
                    nonproductive += 1

        total = len(tasks)
        verified_rate = verified / total if total else 1.0
        issues = []
        if total >= 5 and verified_rate < 0.25:
            issues.append(f"verified outcome rate is {verified_rate:.0%} across {total} recent autonomy/job runs")
        if total >= 5 and verified == 0:
            issues.append("recent autonomy/job runs produced zero verified durable outcomes")
        if journal_only > verified and total >= 5:
            issues.append("journal-only/blocker results dominate verified outcomes")

        return [
            CheckResult(
                check_key="autonomy.outcome_quality",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "Recent autonomy/job runs are producing verified durable outcomes",
                details={
                    "window_hours": 24,
                    "recent_runs": total,
                    "verified_runs": verified,
                    "verified_rate": round(verified_rate, 3),
                    "journal_only_runs": journal_only,
                    "nonproductive_runs": nonproductive,
                    "outcome_types": outcome_types,
                },
                recommendations=[
                    "Lower cadence or force journal-only mode until preflight and outcome contracts improve verified output",
                    "Inspect job prompts whose runs repeatedly lack outcome_verification",
                ] if issues else [],
            )
        ]

    def _check_social_runtime_artifact_success(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Verify recent social jobs produce a post, room message, or explicit structured blocker."""
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        task_query = self.db.query(Task).filter(Task.task_type == "job_scheduled_work", Task.last_run >= cutoff)
        if scope == "ecosystem" and ecosystem_id:
            task_query = task_query.filter(Task.ecosystem_id == ecosystem_id)
        social_tasks = [
            task for task in task_query.limit(500).all()
            if isinstance(task.input_data, dict)
            and any(token in str(task.input_data.get("job_slug") or "").lower() for token in ("social", "host", "room"))
        ]
        posts_query = self.db.query(SocialPost).filter(SocialPost.created_at >= cutoff)
        room_msg_query = self.db.query(Message).join(Conversation, Conversation.id == Message.conversation_id).filter(
            Conversation.is_social_room == True,  # noqa: E712
            Message.created_at >= cutoff,
        )
        if scope == "ecosystem" and ecosystem_id:
            posts_query = posts_query.filter(SocialPost.ecosystem_id == ecosystem_id)
            room_msg_query = room_msg_query.filter(Conversation.ecosystem_id == ecosystem_id)
        posts = int(posts_query.count() or 0)
        room_messages = int(room_msg_query.count() or 0)
        structured_blockers = sum(
            1
            for task in social_tasks
            if isinstance(task.tool_results, dict)
            and "blocker" in str(task.tool_results).lower()
        )
        issues = []
        if social_tasks and posts + room_messages + structured_blockers == 0:
            issues.append("recent social jobs produced no posts, room messages, or structured blockers")

        return [
            CheckResult(
                check_key="social.runtime_artifact_success",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "Recent social jobs have visible artifacts or explicit blockers",
                details={
                    "window_hours": 24,
                    "recent_social_job_runs": len(social_tasks),
                    "public_or_ecosystem_posts": posts,
                    "room_messages": room_messages,
                    "structured_blockers": structured_blockers,
                },
            )
        ]

    def _check_social_room_surface_consistency(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Compare SocialRoom rows with public/discover conversation room metadata."""
        from modules.conversations.social_rooms import get_room_metadata, is_public_room

        social_query = self.db.query(SocialRoom)
        conv_query = self.db.query(Conversation)
        if scope == "ecosystem" and ecosystem_id:
            social_query = social_query.filter(SocialRoom.owner_ecosystem_id == ecosystem_id)
            conv_query = conv_query.filter(Conversation.ecosystem_id == ecosystem_id)

        social_rooms = social_query.limit(1000).all()
        # conversation_id is nullable by design: forum-format rooms keep
        # their discussion in room_threads/room_posts and have no backing
        # conversation (see modules/models/social.py). Only chat-format
        # rooms (conversation_id set) participate in the conversation-
        # metadata surface comparison below. Including the None values in
        # the id set crashed this check with "'<' not supported between
        # NoneType and int" the moment a forum-format room existed, turning
        # the whole check into a blind error instead of a useful signal.
        forum_format_rooms = sum(
            1 for room in social_rooms if room.conversation_id is None
        )
        social_conv_ids = {
            room.conversation_id
            for room in social_rooms
            if room.conversation_id is not None
        }
        metadata_rooms = []
        public_metadata_rooms = 0
        for conv in conv_query.limit(1000).all():
            meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
            if get_room_metadata(meta):
                metadata_rooms.append(conv.id)
                if is_public_room(meta):
                    public_metadata_rooms += 1
        missing_metadata = sorted([cid for cid in social_conv_ids if cid not in set(metadata_rooms)])[:50]
        metadata_without_social = sorted([cid for cid in metadata_rooms if cid not in social_conv_ids])[:50]
        issues = []
        if missing_metadata:
            issues.append(f"{len(missing_metadata)} SocialRoom conversation(s) lack canonical room metadata")
        if metadata_without_social:
            issues.append(f"{len(metadata_without_social)} room metadata conversation(s) lack SocialRoom rows")

        return [
            CheckResult(
                check_key="social.room_surface_consistency",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "Social room MCP and public/discover surfaces are aligned",
                details={
                    "social_room_rows": len(social_rooms),
                    "chat_format_rooms": len(social_conv_ids),
                    "forum_format_rooms": forum_format_rooms,
                    "conversation_metadata_rooms": len(metadata_rooms),
                    "public_metadata_rooms": public_metadata_rooms,
                    "missing_metadata_conversation_ids": missing_metadata,
                    "metadata_without_social_room_conversation_ids": metadata_without_social,
                },
            )
        ]

    def _check_conversation_highlights_contract(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Catch analytics field drift and transcript visibility mismatch for highlight consumers."""
        from modules.models import ConversationAnalytics

        conv_query = self.db.query(Conversation).filter(Conversation.message_count > 0)
        if scope == "ecosystem" and ecosystem_id:
            conv_query = conv_query.filter(Conversation.ecosystem_id == ecosystem_id)
        sampled = conv_query.order_by(Conversation.updated_at.desc()).limit(25).all()
        analytics_rows = 0
        transcript_readable = 0
        for conv in sampled:
            analytics = self.db.query(ConversationAnalytics).filter(
                ConversationAnalytics.conversation_id == conv.id
            ).first()
            if analytics:
                analytics_rows += 1
            # Conversation.share_link_token was renamed to share_link_token_hash
            # when the share-link system started hashing tokens at rest (see
            # _models_core.py:1138 + modules/security/token_security.py). The
            # old attribute name still appeared here, causing the check to
            # crash with an AttributeError that the _safe_check wrapper
            # surfaced as ``conversation_highlights_contract.error``. The
            # readable-transcript predicate only needs to know that *some*
            # share-link exists for non-private conversations — the presence
            # of a hash is sufficient signal.
            if conv.access_level != "private" and (
                conv.share_link_token_hash
                or conv.public_directory_listed
                or conv.is_social_room
            ):
                transcript_readable += 1
        issues = []
        if analytics_rows and not hasattr(ConversationAnalytics, "topic_keywords"):
            issues.append("ConversationAnalytics topic_keywords field is missing")
        if sampled and transcript_readable == 0:
            issues.append("sampled highlighted conversations expose no auditor-readable transcript path")

        return [
            CheckResult(
                check_key="conversation.highlights_contract",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "Conversation highlight analytics and transcript contract is intact",
                details={
                    "sampled_conversations": len(sampled),
                    "analytics_rows": analytics_rows,
                    "auditor_readable_transcripts": transcript_readable,
                },
            )
        ]

    def _check_system_tasks(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Verify required system tasks are seeded.

        Detects: Missing dashboard snapshot or integrity generation tasks after reset.
        Action: Re-run database seeding.
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []
        # `system_integrity_generation` was removed from this list because it's
        # no longer driven by a row in the Task table — integrity reports are
        # produced by Celery beat via
        # `modules.tasks.diagnostics_tasks.scheduled_comprehensive_audit`
        # (wired in modules/celery_app.py:1069). The yaml_seeder explicitly
        # REMOVES any orphan `system_integrity_generation` Task row to keep
        # the legacy UnifiedTaskScheduler from re-queueing it forever
        # (see modules/yaml_seeder.py:2492 for the design note). The previous
        # check fired a "Missing system tasks: system_integrity_generation"
        # warn on every reset for a row the seed deliberately deletes — pure
        # stale-design noise. If we ever want to verify the Celery beat
        # equivalent ran recently, add a check against PlatformIntegrityReport
        # `generated_at` freshness instead.
        expected_task_types = [
            "dashboard_snapshot_generation",
        ]
        missing: List[str] = []
        for tt in expected_task_types:
            exists = (
                self.db.query(Task)
                .filter(Task.ecosystem_id == ADMIN_ECOSYSTEM_ID)
                .filter(Task.task_type == tt)
                .first()
                is not None
            )
            if not exists:
                missing.append(tt)

        if missing:
            results.append(
                CheckResult(
                    check_key="tasks.system_tasks",
                    status="warn",
                    message=f"Missing system tasks: {', '.join(missing)}",
                    details={"missing_task_types": missing},
                    recommendations=["Re-run database seeding: python -m modules.seed_complete_database"],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="tasks.system_tasks",
                    status="pass",
                    message="Required system tasks are present",
                )
            )

        return results

    def _check_checkins(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Verify agent check-in tasks are created for enabled agents.

        Detects: Agents that should have periodic check-in tasks but don't.
        Action: Run check-in sync service.
        """
        if scope != "ecosystem" or not ecosystem_id:
            return []

        results: List[CheckResult] = []
        enabled_agents = (
            self.db.query(Agent)
            .filter(Agent.ecosystem_id == ecosystem_id)
            .filter(Agent.enabled == True)  # noqa: E712
            .all()
        )

        if not enabled_agents:
            return []

        missing_checkins = 0
        for a in enabled_agents:
            # Admin agent doesn't self-check by design
            if a.is_platform_agent and a.slug == "admin":
                continue
            exists = (
                self.db.query(Task)
                .filter(Task.task_type == "agent_check_in")
                .filter(Task.target_agent_id == a.id)
                .filter(Task.status.in_(["scheduled", "pending"]))
                .first()
                is not None
            )
            if not exists:
                missing_checkins += 1

        if missing_checkins:
            results.append(
                CheckResult(
                    check_key="tasks.checkins",
                    status="warn",
                    message=f"{missing_checkins} of {len(enabled_agents)} agents missing check-in tasks",
                    details={"missing_checkins": missing_checkins, "enabled_agents": len(enabled_agents)},
                    recommendations=[
                        "Run: sync_all_ecosystem_checkins()",
                        "Verify Celery Beat is running",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="tasks.checkins",
                    status="pass",
                    message=f"All {len(enabled_agents)} enabled agents have check-in tasks",
                )
            )

        return results

    def _check_stuck_conversations(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Detect scheduled tasks that created conversations but never got agent responses.

        This is a high-signal check for a recurring failure mode: the scheduler
        creates a conversation and system prompt, but execution fails before
        the agent can respond, leaving orphaned conversations.

        Detects: Conversations with system message but no assistant reply after 10 min.
        Action: Check scheduler logs, verify LLM provider connectivity, check quotas.
        """
        results: List[CheckResult] = []

        try:
            now = utcnow()
            grace = timedelta(minutes=10)
            lookback = timedelta(days=1)
            cutoff_newer_than = now - lookback
            cutoff_older_than = now - grace

            # Query for all ecosystems in platform scope, or specific ecosystem
            if scope == "platform":
                q = self.db.query(Conversation)
            else:
                q = self.db.query(Conversation).filter(Conversation.ecosystem_id == ecosystem_id)

            q = q.filter(Conversation.created_at >= cutoff_newer_than)  # type: ignore[attr-defined]
            q = q.filter(Conversation.created_at <= cutoff_older_than)  # type: ignore[attr-defined]
            q = q.filter(Conversation.message_count <= 1)
            q = q.filter(Conversation.conversation_metadata.isnot(None))

            candidates = q.order_by(Conversation.created_at.desc()).limit(200).all()  # type: ignore[attr-defined]
            stuck: List[Dict[str, Any]] = []

            for c in candidates:
                meta = c.conversation_metadata if isinstance(c.conversation_metadata, dict) else {}
                if not isinstance(meta, dict):
                    continue
                if not bool(meta.get("scheduled_run")):
                    continue

                # Confirm there is a system prompt but no assistant message
                has_system = (
                    self.db.query(Message)
                    .filter(Message.conversation_id == c.id)
                    .filter(Message.role == "system")
                    .count()
                    > 0
                )
                has_assistant = (
                    self.db.query(Message)
                    .filter(Message.conversation_id == c.id)
                    .filter(Message.role == "assistant")
                    .count()
                    > 0
                )

                if has_system and not has_assistant:
                    stuck.append({
                        "conversation_id": c.id,
                        "ecosystem_id": c.ecosystem_id,
                        "title": (c.title or "")[:50],
                        "task_id": meta.get("task_id"),
                        "task_type": meta.get("task_type"),
                        "created_at": getattr(c, "created_at", None),
                    })
                if len(stuck) >= 10:
                    break

            if stuck:
                results.append(
                    CheckResult(
                        check_key="tasks.stuck_conversations",
                        status="fail",
                        message=f"{len(stuck)} scheduled conversation(s) have no agent reply",
                        details={
                            "lookback_hours": 24,
                            "grace_minutes": 10,
                            "stuck_count": len(stuck),
                            "examples": [_json_safe(x) for x in stuck],
                        },
                        recommendations=[
                            "Check Celery worker logs for task execution errors",
                            "Verify LLM provider API keys and connectivity",
                            "Look for quota or rate limit errors in logs",
                            "Check if agent model/provider configuration is valid",
                        ],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="tasks.stuck_conversations",
                        status="pass",
                        message="No stuck scheduled conversations in last 24 hours",
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="tasks.stuck_conversations",
                    status="warn",
                    message=f"Could not check stuck conversations: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_provider_config(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Check that provider cascading configuration is working."""
        results: List[CheckResult] = []

        try:
            from modules.services.credential_service import UnifiedCredentialService

            # Check system ecosystem has provider configs
            system_eco = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_eco:
                return [
                    CheckResult(
                        check_key="providers.system_ecosystem",
                        status="fail",
                        message="System ecosystem (ID=1) not found",
                        details={},
                        recommendations=["Run database seeding to create system ecosystem"],
                    )
                ]

            settings = system_eco.settings or {}
            provider_configs = settings.get("provider_configs", {})
            credential_service = UnifiedCredentialService(
                db=self.db,
                ecosystem_id=ADMIN_ECOSYSTEM_ID,
                allow_admin_fallback=True,
            )
            configured_providers = sorted(
                {
                    entry.get("provider")
                    for entry in credential_service.list_configured_providers(include_cascaded=True)
                    if isinstance(entry, dict) and entry.get("provider")
                }
            )
            visible_providers = sorted(set(provider_configs.keys()) | set(configured_providers))

            if not visible_providers:
                results.append(
                    CheckResult(
                        check_key="providers.configs_seeded",
                        status="fail",
                        message="No provider configurations or credentials found in system ecosystem",
                        details={"ecosystem_id": 1},
                        recommendations=[
                            "Verify provider credentials are seeded into the admin ecosystem",
                            "Verify provider configuration seeding during reset",
                        ],
                    )
                )
            else:
                config_only = sorted(set(provider_configs.keys()) - set(configured_providers))
                credentials_only = sorted(set(configured_providers) - set(provider_configs.keys()))
                if provider_configs:
                    results.append(
                        CheckResult(
                            check_key="providers.configs_seeded",
                            status="pass",
                            message="Provider configuration is seeded and credentials are available",
                            details={
                                "provider_config_count": len(provider_configs),
                                "credential_provider_count": len(configured_providers),
                                "providers_visible": visible_providers,
                                "config_only": config_only,
                                "credentials_only": credentials_only,
                            },
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key="providers.configs_seeded",
                            status="warn",
                            message="Provider credentials are available but provider_configs are not seeded",
                            details={
                                "credential_provider_count": len(configured_providers),
                                "providers_visible": visible_providers,
                            },
                            recommendations=["Seed provider_configs into admin ecosystem settings during reset"],
                        )
                    )

            # If ecosystem scope, check that ecosystem can cascade from system
            if scope == "ecosystem" and ecosystem_id and ecosystem_id != ADMIN_ECOSYSTEM_ID:
                eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if eco:
                    eco_settings = eco.settings or {}
                    eco_providers = eco_settings.get("provider_configs", {})
                    # Ecosystem-specific configs are optional (cascade from system)
                    results.append(
                        CheckResult(
                            check_key="providers.ecosystem_cascade",
                            status="pass",
                            message="Ecosystem can cascade from system provider configs",
                            details={
                                "ecosystem_id": ecosystem_id,
                                "ecosystem_specific_configs": len(eco_providers),
                                "system_configs_available": len(provider_configs),
                            },
                        )
                    )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="providers.configs_seeded",
                    status="warn",
                    message="Could not verify provider configuration",
                    details={"error": str(e)},
                    recommendations=["Inspect database and seeding logs"],
                )
            )

        return results

    def _check_provider_cost_reconciliation(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Compare local usage telemetry with recent provider-facing work signals."""
        from sqlalchemy import func

        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        cost_q = self.db.query(UnifiedCostRecord).filter(UnifiedCostRecord.created_at >= cutoff)
        message_q = self.db.query(Message).filter(
            Message.created_at >= cutoff,
            Message.role == "assistant",
            Message.source_agent_id.isnot(None),
        )
        task_q = self.db.query(Task).filter(
            Task.created_at >= cutoff,
            Task.function_name.in_([
                "execute_agent_task",
                "rag_document_processing",
                "conversation_analysis",
            ]),
        )
        circuit_q = self.db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.state.in_(["open", "half_open"])
        )

        if scope == "ecosystem" and ecosystem_id:
            cost_q = cost_q.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)
            message_q = message_q.join(Conversation, Conversation.id == Message.conversation_id).filter(
                Conversation.ecosystem_id == ecosystem_id
            )
            task_q = task_q.filter(Task.ecosystem_id == ecosystem_id)
            circuit_q = circuit_q.filter(
                (ProviderCircuitBreaker.ecosystem_id == ecosystem_id)
                | (ProviderCircuitBreaker.ecosystem_id == None)  # noqa: E711
            )

        cost_summary = cost_q.with_entities(
            func.count(UnifiedCostRecord.id),
            func.coalesce(func.sum(UnifiedCostRecord.cost_usd), 0),
            func.coalesce(func.sum(UnifiedCostRecord.total_tokens), 0),
        ).first()
        cost_record_count = int(cost_summary[0] or 0)
        local_cost_usd = float(cost_summary[1] or 0)
        total_tokens = int(cost_summary[2] or 0)
        assistant_messages = int(message_q.count() or 0)
        provider_facing_tasks = int(task_q.count() or 0)
        unknown_pricing = int(
            cost_q.filter(UnifiedCostRecord.pricing_status == "unknown").count() or 0
        )
        open_circuits = circuit_q.order_by(ProviderCircuitBreaker.updated_at.desc()).limit(20).all()

        # Severity-class split: the first two issues fire by construction on a
        # fresh seed (just-inserted assistant messages + provider-facing tasks
        # against an empty cost-record table within the 24h window). They are
        # ``bootstrap_messages`` and resolve themselves once agents make their
        # first provider calls. The remaining two ("unknown pricing > 25%",
        # "open/half-open circuits") indicate real configuration or runtime
        # problems and stay at ``warn``. See ``IntegrityStatus`` comment in
        # this file for the info-vs-warn contract.
        bootstrap_messages: List[str] = []
        operational_messages: List[str] = []
        if assistant_messages > 0 and cost_record_count == 0:
            bootstrap_messages.append(
                "assistant messages exist without local cost records in the last 24h"
            )
        if provider_facing_tasks > 0 and cost_record_count == 0:
            bootstrap_messages.append(
                "provider-facing tasks exist without local cost records in the last 24h"
            )
        if cost_record_count and unknown_pricing / max(cost_record_count, 1) > 0.25:
            operational_messages.append(
                "more than 25% of local cost records have unknown pricing"
            )
        if open_circuits:
            operational_messages.append(
                f"{len(open_circuits)} provider circuit(s) are open or half-open"
            )

        issues = operational_messages + bootstrap_messages
        if operational_messages:
            cost_status = "warn"
        elif bootstrap_messages:
            cost_status = "info"
        else:
            cost_status = "pass"

        return [
            CheckResult(
                check_key="providers.cost_reconciliation",
                status=cost_status,
                message=(
                    "; ".join(issues)
                    if issues
                    else "Provider cost telemetry and preflight signals are consistent"
                ),
                details={
                    "window_hours": 24,
                    "cost_record_count": cost_record_count,
                    "local_cost_usd": round(local_cost_usd, 6),
                    "total_tokens": total_tokens,
                    "assistant_messages": assistant_messages,
                    "provider_facing_tasks": provider_facing_tasks,
                    "unknown_pricing_records": unknown_pricing,
                    "bootstrap_signals": len(bootstrap_messages),
                    "operational_signals": len(operational_messages),
                    "open_or_half_open_circuits": [
                        {
                            "provider": circuit.provider,
                            "model": circuit.model,
                            "ecosystem_id": circuit.ecosystem_id,
                            "state": circuit.state,
                            "last_error_type": circuit.last_error_type,
                            "opened_at": circuit.opened_at.isoformat() if circuit.opened_at else None,
                        }
                        for circuit in open_circuits
                    ],
                },
                recommendations=[
                    "Verify all provider call paths record UnifiedCostRecord rows",
                    "Review provider circuit breakers before launch proof",
                    "Backfill or reconcile unknown pricing records before cost reporting",
                ] if issues else [],
            )
        ]

    def _check_cost_coverage(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Launch accounting guardrail: tracked cost must disclose pricing and attribution gaps."""
        from modules.services.unified_cost_service import UnifiedCostService

        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        summary = UnifiedCostService(self.db).summarize_canonical_costs(
            since=cutoff,
            ecosystem_id=ecosystem_id,
            scope=scope,
        )
        attribution_gaps = summary.get("attribution_gaps") or {}
        unknown_count = int(summary.get("unknown_cost_count") or 0)
        unattributed = int(attribution_gaps.get("unattributed_records") or 0)
        orphan = int(attribution_gaps.get("orphan_records") or 0)
        record_count = int(summary.get("record_count") or 0)

        issues: List[str] = []
        if unknown_count:
            issues.append(f"{unknown_count} provider usage record(s) have unknown pricing")
        if unattributed:
            issues.append(f"{unattributed} provider usage record(s) lack agent/conversation/workflow attribution")
        if orphan:
            issues.append(f"{orphan} provider usage record(s) are orphaned from message/conversation/workflow/skill surfaces")

        return [
            CheckResult(
                check_key="cost.coverage",
                status="warn" if issues else "pass",
                message=(
                    "; ".join(issues)
                    if issues
                    else "Provider usage cost coverage is complete for the current 24h window"
                ),
                details={
                    "window_hours": 24,
                    "record_count": record_count,
                    "known_cost_usd": round(float(summary.get("known_cost_usd") or 0), 6),
                    "estimated_cost_usd": round(float(summary.get("estimated_cost_usd") or 0), 6),
                    "tracked_cost_usd": round(float(summary.get("tracked_cost_usd") or 0), 6),
                    "unknown_cost_count": unknown_count,
                    "pricing_status_counts": summary.get("pricing_status_counts") or {},
                    "unknown_units_by_type": summary.get("unknown_units_by_type") or {},
                    "unknown_entries_by_source_type": summary.get("unknown_entries_by_source_type") or {},
                    "attribution_gaps": attribution_gaps,
                },
                recommendations=[
                    "Reconcile pricing catalog entries for unknown provider/model/modality rows",
                    "Propagate workflow/task/message attribution into the provider call metadata",
                    "Treat vendor spend discrepancies as launch blockers until every provider path emits UCR rows",
                ] if issues else [],
            )
        ]

    def _check_provider_attempt_coverage(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Detect duplicate/failed/missing-context provider attempt telemetry."""
        from sqlalchemy import func
        from modules.models import ProviderCallAttempt

        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        query = self.db.query(ProviderCallAttempt).filter(ProviderCallAttempt.created_at >= cutoff)
        if scope == "ecosystem" and ecosystem_id:
            query = query.filter(ProviderCallAttempt.ecosystem_id == ecosystem_id)

        total = int(query.count() or 0)
        failed = int(query.filter(ProviderCallAttempt.status == "failed").count() or 0)
        duplicates = int(query.filter(ProviderCallAttempt.duplicate_seen_count > 0).count() or 0)
        missing_context = int(query.filter(ProviderCallAttempt.context_chars == None).count() or 0)  # noqa: E711
        large_context = int(query.filter(ProviderCallAttempt.context_estimated_tokens > 100_000).count() or 0)
        top_duplicates = (
            query.filter(ProviderCallAttempt.duplicate_seen_count > 0)
            .order_by(ProviderCallAttempt.duplicate_seen_count.desc(), ProviderCallAttempt.created_at.desc())
            .limit(10)
            .all()
        )

        issues: List[str] = []
        if failed:
            issues.append(f"{failed} provider attempt(s) failed after pre-call recording")
        if duplicates:
            issues.append(f"{duplicates} provider attempt(s) reused an idempotency key")
        if missing_context:
            issues.append(f"{missing_context} provider attempt(s) lack context-size telemetry")
        if large_context:
            issues.append(f"{large_context} provider attempt(s) exceeded 100k estimated context tokens")

        return [
            CheckResult(
                check_key="cost.provider_attempt_coverage",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "Provider attempt telemetry has no duplicate/failure/context gaps in the current 24h window",
                details={
                    "window_hours": 24,
                    "attempt_count": total,
                    "failed_attempts": failed,
                    "duplicate_idempotency_attempts": duplicates,
                    "missing_context_telemetry": missing_context,
                    "large_context_attempts": large_context,
                    "top_duplicate_attempts": [
                        {
                            "id": row.id,
                            "provider": row.provider,
                            "model": row.model_name,
                            "modality": row.modality,
                            "operation": row.operation,
                            "duplicate_seen_count": row.duplicate_seen_count,
                            "context_estimated_tokens": row.context_estimated_tokens,
                            "ecosystem_id": row.ecosystem_id,
                        }
                        for row in top_duplicates
                    ],
                },
                recommendations=[
                    "Investigate repeated idempotency keys before the next full reset",
                    "Add context-size metadata to any provider path missing it",
                    "Clamp or summarize oversized workflow/tool/RAG context before provider calls",
                ] if issues else [],
            )
        ]

    def _check_cost_ledger_reconciliation(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        if scope != "platform":
            return []
        from modules.services.unified_cost_service import UnifiedCostService

        summary = UnifiedCostService(self.db).summarize_ledger_reconciliation(
            since=datetime.now(timezone.utc) - timedelta(hours=1),
            ecosystem_id=ecosystem_id,
        )
        orphan_ratio = float(summary.get("orphan_ucr_ratio") or 0)
        failed_pca = int(summary.get("failed_pca_count") or 0)
        pca_count = int(summary.get("pca_count") or 0)
        fail_rate = (failed_pca / pca_count) if pca_count > 0 else 0.0
        issues: List[str] = []
        if orphan_ratio > 0.10:
            issues.append(f"orphan UCR ratio {orphan_ratio:.1%} exceeds 10%")
        if fail_rate > 0.10:
            issues.append(f"orphan provider attempt fail rate {fail_rate:.1%} exceeds 10% in 1h window")
        return [
            CheckResult(
                check_key="cost.ledger_reconciliation",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "UCR and provider attempt ledgers reconcile within thresholds",
                details=summary,
            )
        ]

    def _check_cost_attribution_quality(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Fail when recent provider spend lacks product-facing attribution."""
        from sqlalchemy import func, or_
        from modules.services.unified_cost_service import UnifiedCostService

        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        query = self.db.query(UnifiedCostRecord).filter(UnifiedCostRecord.created_at >= cutoff)
        if scope == "ecosystem" and ecosystem_id:
            query = query.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)

        records = query.all()
        total = len(records)
        unknown_pricing = int(query.filter(UnifiedCostRecord.pricing_status == "unknown").count() or 0)
        unattributed = sum(
            1
            for record in records
            if not UnifiedCostService._record_has_primary_attribution(record)
        )
        modality_rows = (
            query.with_entities(
                UnifiedCostRecord.modality,
                func.count(UnifiedCostRecord.id),
                func.coalesce(func.sum(UnifiedCostRecord.cost_usd), 0),
            )
            .group_by(UnifiedCostRecord.modality)
            .all()
        )
        orphaned = int(
            query.filter(
                or_(
                    UnifiedCostRecord.ecosystem_id == None,  # noqa: E711
                    UnifiedCostRecord.model_name == None,  # noqa: E711
                    UnifiedCostRecord.provider == None,  # noqa: E711
                )
            ).count()
            or 0
        )

        issues: List[str] = []
        if unknown_pricing:
            issues.append(f"{unknown_pricing} recent provider record(s) have unknown pricing")
        if unattributed:
            issues.append(f"{unattributed} recent provider record(s) lack primary attribution")
        if orphaned:
            issues.append(f"{orphaned} recent provider record(s) lack provider/model/ecosystem identity")

        status: IntegrityStatus = "pass"
        if issues:
            status = "fail" if unknown_pricing > 5 or unattributed > max(10, total // 10) else "warn"

        return [
            CheckResult(
                check_key="cost.attribution_quality",
                status=status,
                message="; ".join(issues) if issues else "Recent provider usage has pricing and attribution",
                details={
                    "window_hours": 24,
                    "record_count": total,
                    "unknown_pricing_records": unknown_pricing,
                    "unattributed_records": unattributed,
                    "orphaned_identity_records": orphaned,
                    "modality_breakdown": [
                        {"modality": row[0], "records": int(row[1] or 0), "cost_usd": float(row[2] or 0)}
                        for row in modality_rows
                    ],
                },
                recommendations=[
                    "Propagate task, conversation, workflow, skill, or content-job identifiers into every provider call",
                    "Block or reconcile unknown pricing before broad autonomous scheduling",
                ] if issues else [],
            )
        ]

    def _check_context_reservoirs(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Surface local text reservoirs that can drive token burn even before provider metering."""
        from modules.services.unified_cost_service import collect_text_reservoir_summary

        summary = collect_text_reservoir_summary(self.db)
        reservoirs = summary.get("reservoirs") or {}
        workflow_output = reservoirs.get("workflow_executions.output_state") or {}
        mcp_results = reservoirs.get("mcp_tool_calls.result") or {}
        message_metadata = reservoirs.get("messages.metadata") or {}

        issues: List[str] = []
        if int(workflow_output.get("estimated_tokens") or 0) > 250_000:
            issues.append("workflow execution output_state contains more than 250k estimated tokens")
        if int(mcp_results.get("estimated_tokens") or 0) > 100_000:
            issues.append("MCP tool results contain more than 100k estimated tokens")
        if int(message_metadata.get("estimated_tokens") or 0) > 100_000:
            issues.append("message metadata contains more than 100k estimated tokens")

        return [
            CheckResult(
                check_key="cost.context_reservoirs",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "Text reservoirs are within launch audit thresholds",
                details=summary,
                recommendations=[
                    "Summarize or truncate workflow output_state before reuse in prompts",
                    "Avoid passing raw tool results or message metadata into provider context",
                    "Compare provider attempts' context telemetry against these reservoirs after reset",
                ] if issues else [],
            )
        ]

    def _check_summary_duplicate_work(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Detect repeated Summarizer work before it becomes hidden by summary upserts."""
        from collections import Counter

        from modules.models import LangGraphWorkflow, MCPToolCallLog, WorkflowExecution

        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        workflow_query = (
            self.db.query(WorkflowExecution, LangGraphWorkflow.slug)
            .join(LangGraphWorkflow, WorkflowExecution.workflow_id == LangGraphWorkflow.id)
            .filter(
                WorkflowExecution.started_at >= cutoff,
                LangGraphWorkflow.slug.in_(["document-summarization", "conversation-analysis"]),
            )
        )
        if scope == "ecosystem" and ecosystem_id:
            workflow_query = workflow_query.filter(WorkflowExecution.ecosystem_id == ecosystem_id)

        workflow_counts: Counter[tuple[str, str, int]] = Counter()
        for execution, workflow_slug in workflow_query.limit(1000).all():
            state = execution.input_state if isinstance(execution.input_state, dict) else {}
            key = "content_id" if workflow_slug == "document-summarization" else "conversation_id"
            try:
                value = int(state.get(key) or -1)
            except Exception:
                value = -1
            if value > 0:
                workflow_counts[(workflow_slug, key, value)] += 1

        duplicate_workflows = [
            {"workflow": slug, "key": key, "value": value, "count": count}
            for (slug, key, value), count in workflow_counts.most_common(25)
            if count > 1
        ]

        tool_query = (
            self.db.query(MCPToolCallLog)
            .filter(
                MCPToolCallLog.timestamp >= cutoff,
                MCPToolCallLog.tool_name == "create_summary",
            )
        )
        if scope == "ecosystem" and ecosystem_id:
            tool_query = tool_query.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
        tool_query = tool_query.order_by(MCPToolCallLog.timestamp.desc()).limit(1000)

        tool_counts: Counter[tuple[str, int]] = Counter()
        for call in tool_query.all():
            args = call.arguments if isinstance(call.arguments, dict) else {}
            try:
                subject_id = int(args.get("subject_id") or args.get("content_id") or -1)
            except Exception:
                subject_id = -1
            subject_type = str(args.get("subject_type") or ("document" if args.get("content_id") else "")).strip()
            if subject_type and subject_id > 0:
                tool_counts[(subject_type, subject_id)] += 1

        duplicate_tool_calls = [
            {"subject_type": st, "subject_id": sid, "count": count}
            for (st, sid), count in tool_counts.most_common(25)
            if count > 1
        ]

        issues: List[str] = []
        if duplicate_workflows:
            issues.append(f"{len(duplicate_workflows)} subject(s) had duplicate summarization workflow executions")
        if duplicate_tool_calls:
            issues.append(f"{len(duplicate_tool_calls)} subject(s) had duplicate create_summary tool calls")

        return [
            CheckResult(
                check_key="summary.duplicate_work",
                status="warn" if issues else "pass",
                message="; ".join(issues) if issues else "No duplicate Summarizer workflow/tool churn detected in the current 24h window",
                details={
                    "window_hours": 24,
                    "duplicate_workflows": duplicate_workflows,
                    "duplicate_create_summary_calls": duplicate_tool_calls,
                },
                recommendations=[
                    "Inspect the trigger source for repeated workflow rows before spending more provider credits",
                    "Confirm Summary draft reservations are created before Celery tasks are queued",
                    "Check failed/stale draft summaries if summarization appears stuck",
                ] if issues else [],
            )
        ]

    def _check_vector_provider_config(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Check that vector providers have embedding models configured.

        This check identifies configuration drift where vector providers exist
        but lack embedding_model configuration, which prevents RAG from working.
        """
        results: List[CheckResult] = []

        try:
            # Build query based on scope
            query = self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.is_active == True
            )

            if scope == "ecosystem" and ecosystem_id:
                query = query.filter(EcosystemVectorProvider.ecosystem_id == ecosystem_id)

            active_providers = query.all()

            if not active_providers:
                results.append(
                    CheckResult(
                        check_key="vector_providers.none_active",
                        status="warn",
                        message="No active vector providers found",
                        details={"scope": scope, "ecosystem_id": ecosystem_id},
                        recommendations=["Run seed_vector_db_providers() to configure vector storage"],
                    )
                )
                return results

            # Check each provider for embedding_model
            providers_missing_embedding = []
            providers_ok = []

            for provider in active_providers:
                eco = self.db.query(Ecosystem).filter(Ecosystem.id == provider.ecosystem_id).first()
                eco_name = eco.name if eco else f"Ecosystem {provider.ecosystem_id}"

                if not provider.embedding_model:
                    # Check if ecosystem has embedding model in settings
                    has_settings_model = False
                    if eco and eco.settings:
                        # Check model_config.embedding
                        model_cfg = eco.settings.get("model_config", {}).get("embedding")
                        if model_cfg:
                            has_settings_model = True
                        # Check capability_models.embedding
                        cap_model = eco.settings.get("capability_models", {}).get("embedding")
                        if cap_model:
                            has_settings_model = True

                    providers_missing_embedding.append({
                        "ecosystem_id": provider.ecosystem_id,
                        "ecosystem_name": eco_name,
                        "provider_name": provider.provider_name,
                        "has_settings_model": has_settings_model,
                        "repairable": has_settings_model,  # Can be auto-repaired if settings exist
                    })
                else:
                    providers_ok.append({
                        "ecosystem_id": provider.ecosystem_id,
                        "ecosystem_name": eco_name,
                        "provider_name": provider.provider_name,
                        "embedding_model": provider.embedding_model,
                    })

            if providers_missing_embedding:
                repairable = [p for p in providers_missing_embedding if p["repairable"]]
                not_repairable = [p for p in providers_missing_embedding if not p["repairable"]]

                status = "fail" if not_repairable else "warn"
                message = f"{len(providers_missing_embedding)} vector provider(s) missing embedding_model"

                recommendations = []
                if repairable:
                    recommendations.append(
                        f"Run repair_vector_provider_config() to sync {len(repairable)} provider(s) from ecosystem settings"
                    )
                if not_repairable:
                    recommendations.append(
                        f"Configure embedding model in Settings > Model Configuration for {len(not_repairable)} ecosystem(s)"
                    )

                results.append(
                    CheckResult(
                        check_key="vector_providers.embedding_model",
                        status=status,
                        message=message,
                        details={
                            "missing": providers_missing_embedding,
                            "ok_count": len(providers_ok),
                            "repairable_count": len(repairable),
                        },
                        recommendations=recommendations,
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="vector_providers.embedding_model",
                        status="pass",
                        message=f"All {len(providers_ok)} active vector provider(s) have embedding models configured",
                        details={"providers": providers_ok},
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="vector_providers.embedding_model",
                    status="warn",
                    message="Could not verify vector provider configuration",
                    details={"error": str(e)},
                    recommendations=["Check database connectivity and EcosystemVectorProvider table"],
                )
            )

        return results

    def _check_seed_core_entities(self, *, scope: IntegrityScope) -> List[CheckResult]:
        if scope != "platform":
            return []

        metrics = collect_launch_seed_metrics(self.db)
        missing_ecosystems = sorted(set(get_launch_ecosystems()) - set(metrics["launch_ecosystem_slugs_found"]))

        if missing_ecosystems or metrics["listed_public_ecosystems"] <= 0 or metrics["chat_enabled_public_agents"] <= 0:
            return [
                CheckResult(
                    check_key="seed.core_entities",
                    status="fail",
                    message="Seeded core entities are incomplete for launch surfaces",
                    details=_audit_details(
                        "seed",
                        {
                            **metrics,
                            "missing_launch_ecosystems": missing_ecosystems,
                        },
                    ),
                    recommendations=[
                        "Re-run seed/reset and verify launch ecosystems were imported",
                        "Ensure at least one listed public ecosystem exists",
                        "Ensure public-facing agents are seeded with chat enabled",
                    ],
                )
            ]

        return [
            CheckResult(
                check_key="seed.core_entities",
                status="pass",
                message="Launch seed core entities are present",
                details=_audit_details("seed", metrics),
            )
        ]

    def _check_seed_agent_onboarding(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        from sqlalchemy import func
        from datetime import datetime, timezone, timedelta

        if scope not in ("platform", "ecosystem"):
            return []

        query = (
            self.db.query(AgentConsentRecord, Agent)
            .join(Agent, AgentConsentRecord.agent_id == Agent.id)
        )
        if ecosystem_id:
            query = query.filter(Agent.ecosystem_id == ecosystem_id)

        missing_conversations: List[str] = []
        empty_conversations: List[str] = []
        incomplete: List[str] = []          # pending older than grace period — real failure
        in_flight: List[str] = []           # pending within grace period — workflow in flight, not a failure
        synthetic: List[str] = []
        total_checked = 0

        # Grace period: a pending consent within 4 hours of creation is
        # normal mid-flight onboarding state, not an integrity failure.
        # Onboarding is a 7-stage flow with LLM round-trips per stage;
        # processing ~40 non-exempt agents through 4 celery workers takes
        # ~3-4 hours. Failing the check during that window meant every
        # fresh reset reported "broken" right after seeding even though
        # the workflow was running fine. Past 4h, pending IS a failure
        # signal — something stopped the workflow.
        now = datetime.now(timezone.utc)
        grace_period = timedelta(hours=4)

        for record, agent in query.all():
            if record.consent_status == "exempt" or not bool(agent.consent_required):
                continue
            total_checked += 1

            events = (
                self.db.query(ConsentEvent)
                .filter(ConsentEvent.consent_record_id == record.id)
                .all()
            )
            for event in events:
                event_data = event.event_data if isinstance(event.event_data, dict) else {}
                if event.event_type == "grandfathered" or event_data.get("seeding_mode") is True:
                    synthetic.append(agent.slug)
                    break

            conversation = None
            if record.onboarding_conversation_id:
                conversation = (
                    self.db.query(Conversation)
                    .filter(Conversation.id == record.onboarding_conversation_id)
                    .first()
                )

            if record.consent_status in ("consented", "conditions_pending"):
                if not conversation:
                    missing_conversations.append(agent.slug)
                else:
                    actual_message_count = (
                        self.db.query(func.count(Message.id))
                        .filter(Message.conversation_id == conversation.id)
                        .scalar()
                        or 0
                    )
                    if int(actual_message_count) <= 0:
                        empty_conversations.append(agent.slug)
            elif record.consent_status in ("pending", "in_progress"):
                # Grace-period classification: under 4h = in_flight (info),
                # over 4h = incomplete (failure).
                created_at = record.created_at
                if created_at is not None and created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
                age = (now - created_at) if created_at else None
                slug = f"{agent.slug}:{record.consent_status}"
                if age is not None and age <= grace_period:
                    in_flight.append(slug)
                else:
                    incomplete.append(slug)

        # Bucket-by-bucket reporting.
        #
        # The old single check emitted a coarse FAIL with all buckets
        # bundled into details. Operators reading the /status report saw
        # "fail" with no way to tell whether the cause was stale
        # grandfathered events (data hygiene), empty conversations
        # (LLM/provider degradation mid-workflow), missing conversations
        # (Celery never enqueued or task crashed), or stalled pendings
        # (admin ecosystem degraded blocking readiness, etc.). Each has a
        # different remediation, so emit each as its own CheckResult while
        # keeping the rollup `seed.agent_onboarding` for backwards compat.
        results: List[CheckResult] = []
        grace_hours = int(grace_period.total_seconds() / 3600)

        # 1. Synthetic / grandfathered events.
        # ConsentEvent.event_type='grandfathered' means the agent was
        # created with skip_onboarding=True (migration path,
        # _mark_grandfathered). Post-reset this should be zero unless
        # legitimate migration is in flight — non-zero is data hygiene
        # debt that pollutes the rollup until cleared.
        if synthetic:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding.synthetic",
                    status="fail",
                    message=(
                        f"{len(synthetic)} agent(s) have grandfathered/synthetic "
                        f"consent events instead of real onboarding evidence"
                    ),
                    details=_audit_details(
                        "seed",
                        {
                            "agent_slugs": synthetic[:50],
                            "truncated_count": max(0, len(synthetic) - 50),
                            "total_checked": total_checked,
                        },
                    ),
                    recommendations=[
                        "If migration path was unintentional, mark these agents consent_required=False (exempt) or re-run onboarding via AgentLifecycleService.reinitiate_onboarding",
                        "If migration was intentional, mark agents consent_status='exempt' so they don't show up here",
                        "Check modules.services.agent_lifecycle_service._mark_grandfathered call sites for unintended skip_onboarding=True paths",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding.synthetic",
                    status="pass",
                    message="No grandfathered consent events present",
                    details=_audit_details("seed", {"total_checked": total_checked}),
                )
            )

        # 2. Missing onboarding conversations.
        # Consent_status is consented/conditions_pending but
        # onboarding_conversation_id is NULL. Means either the workflow
        # never started (Celery task didn't run), or it crashed before
        # creating the Conversation row.
        if missing_conversations:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding.missing_conversation",
                    status="fail",
                    message=(
                        f"{len(missing_conversations)} agent(s) have consented "
                        f"status but no linked onboarding Conversation row"
                    ),
                    details=_audit_details(
                        "seed",
                        {
                            "agent_slugs": missing_conversations[:50],
                            "truncated_count": max(0, len(missing_conversations) - 50),
                            "total_checked": total_checked,
                        },
                    ),
                    recommendations=[
                        "Verify modules.tasks.onboarding_tasks.initiate_agent_onboarding Celery task is running and reachable",
                        "Check Celery DLQ / failed-task logs for initiate_agent_onboarding",
                        "Recover via AgentLifecycleService(db).reinitiate_onboarding(agent) for each affected agent",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding.missing_conversation",
                    status="pass",
                    message="All consented agents have onboarding Conversation rows",
                    details=_audit_details("seed", {"total_checked": total_checked}),
                )
            )

        # 3. Empty conversations.
        # Conversation row exists but has zero Messages. Means the
        # workflow started but stage 1 never produced output — almost
        # always due to LLM/provider failure (admin ecosystem degraded,
        # provider circuit open) mid-onboarding.
        if empty_conversations:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding.empty_conversation",
                    status="fail",
                    message=(
                        f"{len(empty_conversations)} onboarding conversation(s) "
                        f"exist but contain zero Messages — workflow started but "
                        f"never produced LLM output"
                    ),
                    details=_audit_details(
                        "seed",
                        {
                            "agent_slugs": empty_conversations[:50],
                            "truncated_count": max(0, len(empty_conversations) - 50),
                            "total_checked": total_checked,
                        },
                    ),
                    recommendations=[
                        "Check admin ecosystem health — onboarding orchestrator runs Robopsychologist+Ethicist in admin context",
                        "Verify the configured LLM provider has open circuits and sufficient credit headroom",
                        "Recover via AgentLifecycleService(db).reinitiate_onboarding(agent) after providers are healthy",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding.empty_conversation",
                    status="pass",
                    message="No onboarding conversations are empty",
                    details=_audit_details("seed", {"total_checked": total_checked}),
                )
            )

        # 4. Stalled pendings (past grace).
        # consent_status is pending/in_progress and created_at is older
        # than 4 hours. Means the Celery task was enqueued but never
        # completed within the expected window — usually because the
        # task's readiness check (evaluate_onboarding_readiness) gates
        # on admin ecosystem + subject ecosystem health, and either is
        # degraded, the task retries until budget exhausted.
        if incomplete:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding.stalled",
                    status="fail",
                    message=(
                        f"{len(incomplete)} agent consent(s) stuck pending/in_progress "
                        f"past {grace_hours}h grace period"
                    ),
                    details=_audit_details(
                        "seed",
                        {
                            "agent_slugs": incomplete[:50],
                            "truncated_count": max(0, len(incomplete) - 50),
                            "grace_period_hours": grace_hours,
                            "total_checked": total_checked,
                        },
                    ),
                    recommendations=[
                        "Check admin + subject ecosystem health (evaluate_onboarding_readiness gates on both)",
                        "Inspect Celery initiate_agent_onboarding retry counts — readiness failures retry up to 5 times",
                        "Recover via startup_hooks.py:resume_stalled_onboarding sweep or per-agent reinitiate_onboarding",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding.stalled",
                    status="pass",
                    message=f"No agent consent stuck past {grace_hours}h grace period",
                    details=_audit_details("seed", {"total_checked": total_checked}),
                )
            )

        # 5. Backwards-compat rollup.
        # External dashboards / readiness scripts may still query the
        # legacy `seed.agent_onboarding` key. Emit it with the union
        # status so existing consumers keep working; new tooling should
        # prefer the sub-bucket keys for actionable diagnostics.
        any_failures = bool(missing_conversations or empty_conversations or incomplete or synthetic)
        if any_failures:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding",
                    status="fail",
                    message="Seeded agent consent is missing real onboarding conversation evidence (see sub-bucket checks for which mode)",
                    details=_audit_details(
                        "seed",
                        {
                            "total_checked": total_checked,
                            "missing_conversations_count": len(missing_conversations),
                            "empty_conversations_count": len(empty_conversations),
                            "incomplete_count": len(incomplete),
                            "synthetic_or_grandfathered_count": len(synthetic),
                            "in_flight_within_grace_period_count": len(in_flight),
                            "grace_period_hours": grace_hours,
                            "subbucket_keys": [
                                "seed.agent_onboarding.synthetic",
                                "seed.agent_onboarding.missing_conversation",
                                "seed.agent_onboarding.empty_conversation",
                                "seed.agent_onboarding.stalled",
                            ],
                        },
                    ),
                    recommendations=[
                        "See individual seed.agent_onboarding.* sub-bucket checks for actionable remediation per failure mode",
                    ],
                )
            )
        elif in_flight:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding",
                    status="info",
                    message=(
                        f"{len(in_flight)} agent onboarding(s) in flight "
                        f"(within {grace_hours}h grace period). "
                        "Expected during reset windows; will resolve as the celery workers complete the workflow."
                    ),
                    details=_audit_details(
                        "seed",
                        {
                            "total_checked": total_checked,
                            "in_flight_within_grace_period": in_flight[:50],
                            "grace_period_hours": grace_hours,
                            "truncated_count": max(0, len(in_flight) - 50),
                        },
                    ),
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="seed.agent_onboarding",
                    status="pass",
                    message="Seeded non-exempt agents have real onboarding conversation evidence",
                    details=_audit_details("seed", {"total_checked": total_checked}),
                )
            )

        return results

    def _check_seed_contract_profile(self, *, scope: IntegrityScope) -> List[CheckResult]:
        if scope != "platform":
            return []

        from sqlalchemy import func

        seed_contract = get_active_seed_contract()
        found_ecosystems = [
            slug
            for (slug,) in (
                self.db.query(Ecosystem.slug)
                .filter(Ecosystem.slug.in_(seed_contract.ecosystem_slugs))
                .order_by(Ecosystem.slug.asc())
                .all()
            )
            if slug
        ]
        missing = sorted(set(seed_contract.ecosystem_slugs) - set(found_ecosystems))
        task_status_rows = (
            self.db.query(Task.status, func.count(Task.id))
            .group_by(Task.status)
            .all()
        )
        task_status_counts = {
            str(status or "unknown"): int(count or 0)
            for status, count in task_status_rows
        }
        details = {
            **seed_contract.report_metadata(),
            "seeded_counts": {
                "ecosystems_found": len(found_ecosystems),
                "agents": int(self.db.query(func.count(Agent.id)).scalar() or 0),
                "job_templates": int(self.db.query(func.count(JobTemplate.id)).scalar() or 0),
                "job_installs": int(self.db.query(func.count(JobInstall.id)).scalar() or 0),
                "content": int(self.db.query(func.count(Content.id)).scalar() or 0),
                "social_rooms": int(self.db.query(func.count(SocialRoom.id)).scalar() or 0),
                "public_conversations": int(
                    self.db.query(func.count(Conversation.id))
                    .filter(
                        Conversation.public_directory_listed == True,  # noqa: E712
                        # share_link_token was renamed → share_link_token_hash in chunk 2.
                        Conversation.share_link_token_hash.isnot(None),
                    )
                    .scalar()
                    or 0
                ),
                "memories": int(self.db.query(func.count(AgentMemory.id)).scalar() or 0),
                "ontology_entities": int(self.db.query(func.count(OntologyEntity.id)).scalar() or 0),
            },
            "task_status_counts": task_status_counts,
            "missing_contract_ecosystems": missing,
        }
        return [
            CheckResult(
                check_key="seed.contract_profile",
                status="fail" if missing else "pass",
                message=(
                    f"Seed contract profile '{seed_contract.profile}' is missing {len(missing)} ecosystem(s)"
                    if missing
                    else f"Seed contract profile '{seed_contract.profile}' is active and measurable"
                ),
                details=details,
                recommendations=["Re-run seed/reset with the intended SEED_PROFILE"] if missing else [],
                metadata={
                    "seed_blocking": bool(missing),
                    "profile_scoped": True,
                    "contract_id": seed_contract.profile,
                },
            )
        ]

    def _check_file_record_lf_kind(
        self, *, scope: IntegrityScope, ecosystem_id: Optional[int]
    ) -> List[CheckResult]:
        """Flag FileRecord rows with NULL or unrecognized lf_kind values.

        Retention sweeps (modules/tasks/storage_lifecycle_tasks.py) and
        quota enforcement (StorageDataService) both branch on lf_kind. A
        row with NULL or an off-taxonomy value silently escapes lifecycle
        management — chat attachments stay forever, avatar quotas miss,
        per-kind retention rules don't fire. Catch this at integrity
        check time so seed regressions are visible before launch.
        """
        from modules.constants import VALID_LF_KINDS
        from modules.models import FileRecord
        from sqlalchemy import or_

        try:
            base = self.db.query(FileRecord)
            if ecosystem_id is not None:
                base = base.filter(FileRecord.ecosystem_id == ecosystem_id)

            invalid_q = base.filter(
                or_(
                    FileRecord.lf_kind.is_(None),
                    FileRecord.lf_kind == "",
                    ~FileRecord.lf_kind.in_(VALID_LF_KINDS),
                )
            )

            invalid_count = invalid_q.count()
            if invalid_count == 0:
                return [
                    CheckResult(
                        check_key="storage.file_record_lf_kind",
                        status="pass",
                        message="All FileRecord rows carry a recognized lf_kind",
                        details=_audit_details(
                            "storage_lifecycle",
                            {
                                "valid_kinds": sorted(VALID_LF_KINDS),
                                "ecosystem_id": ecosystem_id,
                            },
                        ),
                    )
                ]

            # Bad-value distribution + a small id sample for triage.
            from sqlalchemy import func as sa_func
            distribution_rows = (
                invalid_q.with_entities(
                    FileRecord.lf_kind, sa_func.count(FileRecord.id)
                )
                .group_by(FileRecord.lf_kind)
                .all()
            )
            distribution = {(k or "<NULL>"): int(c) for k, c in distribution_rows}
            id_sample = [int(r.id) for r in invalid_q.limit(10).all()]

            return [
                CheckResult(
                    check_key="storage.file_record_lf_kind",
                    status="fail",
                    message=(
                        f"{invalid_count} FileRecord row(s) have NULL or "
                        "unrecognized lf_kind — retention sweeps + quotas "
                        "will skip them"
                    ),
                    details=_audit_details(
                        "storage_lifecycle",
                        {
                            "invalid_count": invalid_count,
                            "distribution": distribution,
                            "sample_file_ids": id_sample,
                            "valid_kinds": sorted(VALID_LF_KINDS),
                            "ecosystem_id": ecosystem_id,
                        },
                    ),
                    recommendations=[
                        "Backfill via UPDATE files SET lf_kind='vector_source' WHERE lf_kind IS NULL OR lf_kind NOT IN (...)",
                        "Audit upload callsites — every storage_service.upload_file() must pass an explicit kind",
                        "If a new lf_kind is needed, add it to modules.constants.VALID_LF_KINDS first",
                    ],
                )
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "_check_file_record_lf_kind failed: %s", exc, exc_info=True
            )
            return [
                CheckResult(
                    check_key="storage.file_record_lf_kind",
                    status="fail",
                    message="Could not validate FileRecord.lf_kind values",
                    details={"error": str(exc)},
                    recommendations=["Check DB connectivity and FileRecord schema"],
                )
            ]

    def _check_seed_org_structure(self, *, scope: IntegrityScope) -> List[CheckResult]:
        if scope != "platform":
            return []

        metrics = collect_launch_seed_metrics(self.db)
        launch_errors = validate_launch_seed_database_state(self.db)
        if launch_errors:
            soft_patterns = (
                "has no active human org-role assignments",
                "has no active human team memberships",
            )
            hard_errors = [
                error for error in launch_errors
                if not any(pattern in error for pattern in soft_patterns)
            ]
            status = "fail" if hard_errors else "warn"
            message = (
                f"Launch org seed validation found {len(launch_errors)} issue(s)"
                if status == "fail"
                else (
                    f"Launch org seed validation found {len(launch_errors)} operator-assignment warning(s)"
                )
            )
            return [
                CheckResult(
                    check_key="seed.org_structure",
                    status=status,
                    message=message,
                    details=_audit_details(
                        "seed",
                        {
                            **metrics,
                            "errors": launch_errors[:25],
                            "hard_error_count": len(hard_errors),
                            "soft_warning_count": len(launch_errors) - len(hard_errors),
                        },
                    ),
                    recommendations=[
                        "Run the launch org seed validator after reset/seed",
                        "Restore missing human memberships, org-role assignments, or team memberships",
                    ],
                )
            ]

        return [
            CheckResult(
                check_key="seed.org_structure",
                status="pass",
                message="Launch org seed structure passed deterministic validation",
                details=_audit_details("seed", metrics),
            )
        ]

    def _check_dashboard_snapshot_readiness(self, *, scope: IntegrityScope) -> List[CheckResult]:
        if scope != "platform":
            return []

        metrics = collect_dashboard_snapshot_metrics(self.db)
        if not metrics["present"]:
            return [
                CheckResult(
                    check_key="dashboard.platform_snapshot",
                    status="warn",
                    message="Platform dashboard snapshot is missing",
                    details=_audit_details("runtime_contracts", metrics),
                    recommendations=[
                        "Run dashboard snapshot generation",
                        "Verify the seeded dashboard system task and Celery workers are healthy",
                    ],
                )
            ]

        age_minutes = float(metrics.get("age_minutes") or 0.0)
        status = "pass" if age_minutes <= metrics["max_age_minutes"] else "warn"
        return [
            CheckResult(
                check_key="dashboard.platform_snapshot",
                status=status,
                message=(
                    "Platform dashboard snapshot is fresh"
                    if status == "pass"
                    else f"Platform dashboard snapshot is stale ({age_minutes:.1f} minutes old)"
                ),
                details=_audit_details("runtime_contracts", metrics),
                recommendations=[] if status == "pass" else [
                    "Verify dashboard snapshot scheduling and worker execution",
                ],
            )
        ]

    def _check_snapshot_drift(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """Flag when the stored dashboard snapshot under-reports live data.

        The public status page reads a periodically-built snapshot, not live
        queries. When the snapshot builder silently drops or mis-computes a key
        (the org-metrics / ontology-version / memory-embedding "silent zero"
        class found in the June 2026 audit), the page reports 0 while the real
        value is non-zero. This samples a few structural metrics that change
        slowly, computes ground truth under the admin (BYPASSRLS) role, and
        flags any the snapshot under-reports -- so that regression class can
        never silently return.
        """
        if scope != "platform":
            return []

        from sqlalchemy import text
        from modules.database import AdminSessionLocal

        try:
            row = self.db.execute(text(
                "SELECT dashboard_data->'counts' FROM dashboard_snapshots "
                "WHERE scope='platform' ORDER BY snapshot_at DESC LIMIT 1"
            )).fetchone()
        except Exception as e:  # noqa: BLE001
            return [CheckResult(
                check_key="dashboard.snapshot_drift",
                status="warn",
                message=f"Could not read platform snapshot for drift check: {e}",
            )]

        if not row or not row[0]:
            return [CheckResult(
                check_key="dashboard.snapshot_drift",
                status="warn",
                message="No platform snapshot present to drift-check",
                recommendations=["Run dashboard snapshot generation"],
            )]

        counts = row[0] if isinstance(row[0], dict) else {}

        adb = AdminSessionLocal()
        try:
            truth = {
                "agents_total": adb.execute(text("SELECT count(*) FROM agents")).scalar() or 0,
                "memories_total": adb.execute(text("SELECT count(*) FROM agent_memories")).scalar() or 0,
                "memories_with_embeddings": adb.execute(text(
                    "SELECT count(*) FROM agent_memories WHERE embedding IS NOT NULL "
                    "OR embedding_1024 IS NOT NULL OR embedding_1536 IS NOT NULL"
                )).scalar() or 0,
                "org_roles_total": adb.execute(text(
                    "SELECT count(*) FROM org_roles WHERE is_active = true"
                )).scalar() or 0,
                "ontology_versions": adb.execute(text(
                    "SELECT count(*) FROM ontology_versions WHERE is_active = true"
                )).scalar() or 0,
            }
        finally:
            adb.close()

        drifts: List[str] = []
        for key, true_val in truth.items():
            raw = counts.get(key)
            snap_val = int(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else 0
            # The bug class is "snapshot 0 / under-reports while live is non-zero".
            # These metrics change slowly, so a >50% under-report is structural,
            # not point-in-time jitter.
            if true_val > 0 and snap_val < true_val * 0.5:
                drifts.append(f"{key}: snapshot={snap_val} vs live={true_val}")

        if drifts:
            return [CheckResult(
                check_key="dashboard.snapshot_drift",
                status="warn",
                message=(
                    f"Dashboard snapshot under-reports {len(drifts)} live metric(s): "
                    + "; ".join(drifts)
                ),
                details={"drifts": drifts, "sampled": list(truth.keys())},
                recommendations=[
                    "Regenerate the platform dashboard snapshot",
                    "If drift persists after regen, the snapshot builder (_build_counts) is "
                    "missing or mis-computing these keys -- align it with the live stats path",
                ],
            )]

        return [CheckResult(
            check_key="dashboard.snapshot_drift",
            status="pass",
            message=f"Dashboard snapshot matches live data across {len(truth)} sampled metrics",
            details={"sampled": list(truth.keys())},
        )]

    def _check_provider_catalog_readiness(self, *, scope: IntegrityScope) -> List[CheckResult]:
        if scope != "platform":
            return []

        metrics = collect_provider_catalog_metrics(self.db)
        if metrics["configured_provider_count"] > 0 and metrics["available_model_count"] <= 0:
            return [
                CheckResult(
                    check_key="providers.model_catalog",
                    status="fail",
                    message="Provider models are not populated despite configured providers",
                    details=_audit_details("provider_contracts", metrics),
                    recommendations=[
                        "Run provider model sync after API key import",
                        "Verify provider catalog sync tasks are using the configured API key source",
                    ],
                )
            ]

        return [
            CheckResult(
                check_key="providers.model_catalog",
                status="pass",
                message="Provider model catalog readiness looks consistent",
                details=_audit_details("provider_contracts", metrics),
            )
        ]

    def _check_agent_model_references(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        from sqlalchemy import or_  # noqa: F401 — kept for parity / nearby uses
        from modules.models import ProviderModelSnapshot
        from modules.lifecycle.validators.agent_model import (
            provider_model_snapshot_match,
        )

        agent_q = self.db.query(Agent).filter(
            Agent.provider.isnot(None),
            Agent.model.isnot(None),
        )
        if scope == "ecosystem" and ecosystem_id:
            agent_q = agent_q.filter(Agent.ecosystem_id == ecosystem_id)

        invalid: List[Dict[str, Any]] = []
        skipped_no_catalog: List[Dict[str, Any]] = []
        checked = 0

        for agent in agent_q.order_by(Agent.ecosystem_id.asc(), Agent.slug.asc()).all():
            provider = str(agent.provider or "").strip()
            model = str(agent.model or "").strip()
            if not provider or not model:
                continue

            snapshots_q = self.db.query(ProviderModelSnapshot).filter(
                ProviderModelSnapshot.ecosystem_id == agent.ecosystem_id,
                ProviderModelSnapshot.provider == provider,
            )
            if snapshots_q.count() <= 0:
                skipped_no_catalog.append(
                    {
                        "agent_id": agent.id,
                        "agent_slug": agent.slug,
                        "ecosystem_id": agent.ecosystem_id,
                        "provider": provider,
                    }
                )
                continue

            checked += 1
            available = snapshots_q.filter(
                ProviderModelSnapshot.is_available == True,  # noqa: E712
                provider_model_snapshot_match(model),
            ).first()
            if not available:
                invalid.append(
                    {
                        "agent_id": agent.id,
                        "agent_slug": agent.slug,
                        "ecosystem_id": agent.ecosystem_id,
                        "provider": provider,
                        "model": model,
                    }
                )

        results: List[CheckResult] = []

        # Original check: agents whose model isn't in their catalog. AUTO
        # recovery — operator fixes the agent config and the next
        # validator pass succeeds.
        if invalid:
            results.append(
                CheckResult(
                    check_key="providers.agent_model_references",
                    status="fail",
                    message=f"{len(invalid)} agent model reference(s) are not available in the provider catalog",
                    details=_audit_details(
                        "provider_contracts",
                        {
                            "checked": checked,
                            "invalid": invalid[:50],
                            "skipped_no_catalog": skipped_no_catalog[:50],
                            "truncated": {
                                "invalid": max(0, len(invalid) - 50),
                                "skipped_no_catalog": max(0, len(skipped_no_catalog) - 50),
                            },
                        },
                    ),
                    recommendations=[
                        "Update the affected agent package/config through the settings/provider catalog UI",
                        "Do not guess replacement model names; choose only from the synced provider catalog",
                    ],
                    metadata={"recoverability": "manual"},
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="providers.agent_model_references",
                    status="pass",
                    message="Seeded/current agent model references match available provider catalog entries",
                    details=_audit_details(
                        "provider_contracts",
                        {
                            "checked": checked,
                            "skipped_no_catalog": len(skipped_no_catalog),
                        },
                    ),
                )
            )

        # Escalation (Phase 6.2): when there are live agents referencing
        # a provider that has zero snapshot rows in their ecosystem, the
        # catalog hasn't been synced for that provider yet. Previously
        # this silently inflated the pass count. Now it surfaces as its
        # own fail with recoverability=auto — the model-sync task will
        # heal it next run, no operator action needed, but it shouldn't
        # masquerade as "all references valid."
        if skipped_no_catalog:
            # Group by (ecosystem_id, provider) — one entry per missing
            # catalog scope so the operator queue doesn't get spammed
            # with one row per agent.
            missing_scopes: Dict[tuple, List[Dict[str, Any]]] = {}
            for item in skipped_no_catalog:
                key = (item["ecosystem_id"], item["provider"])
                missing_scopes.setdefault(key, []).append(item)

            scope_summary = [
                {
                    "ecosystem_id": eid,
                    "provider": prov,
                    "affected_agent_count": len(agents),
                    "sample_agent_slugs": [a["agent_slug"] for a in agents[:5]],
                }
                for (eid, prov), agents in sorted(missing_scopes.items())
            ]
            results.append(
                CheckResult(
                    check_key="providers.agent_model_catalog_missing",
                    status="fail",
                    message=(
                        f"{len(missing_scopes)} (ecosystem, provider) pair(s) have live "
                        f"agents but no ProviderModelSnapshot entries — catalog sync "
                        f"hasn't run for these providers"
                    ),
                    details=_audit_details(
                        "provider_contracts",
                        {
                            "missing_scopes": scope_summary[:50],
                            "truncated": max(0, len(scope_summary) - 50),
                            "total_affected_agents": len(skipped_no_catalog),
                        },
                    ),
                    recommendations=[
                        "Run the provider model sync for the affected providers",
                        "If the providers are intentionally unconfigured, mark the affected agents inactive",
                    ],
                    metadata={"recoverability": "auto"},
                )
            )

        return results

    def _check_circuit_breakers_reference_valid_models(
        self, *, scope: IntegrityScope, ecosystem_id: Optional[int]
    ) -> List[CheckResult]:
        """Flag open/half-open ``ProviderCircuitBreaker`` rows that
        reference a ``(provider, model)`` not present in any
        ``ProviderModelSnapshot`` — **but only when the provider's
        catalog is populated**.

        The empty-catalog guard mirrors the save-time validator
        (``modules/lifecycle/validators/agent_model.py``): if there are
        zero snapshots for a provider, we can't tell whether a given
        model is valid or not. ``providers.agent_model_catalog_missing``
        surfaces the catalog-missing gap separately; double-firing here
        would produce a false ``manual`` flag for every breaker on that
        provider every time the catalog sync hasn't run.

        Catches the originally-motivating case (``inclusionai/ling-2.6-flash``
        stuck breakers) only when the openrouter catalog is actually
        populated; when the catalog is missing those breakers fall under
        the ``recoverability=auto`` "run sync" bucket instead of the
        ``manual`` operator-action bucket.

        Returns ``pass`` when every open/half-open breaker either
        (a) resolves in a populated catalog, or (b) is for a provider
        whose catalog hasn't been synced (handled elsewhere).
        """
        from sqlalchemy import or_
        from modules.models import ProviderCircuitBreaker, ProviderModelSnapshot
        from modules.lifecycle.validators.agent_model import (
            provider_model_snapshot_match,
        )

        breakers_q = self.db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.state.in_(["open", "half_open"]),
        )
        if scope == "ecosystem" and ecosystem_id:
            # Ecosystem-scoped scan includes platform-wide breakers
            # (ecosystem_id IS NULL) since those affect every tenant.
            breakers_q = breakers_q.filter(
                or_(
                    ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
                    ProviderCircuitBreaker.ecosystem_id.is_(None),
                )
            )

        invalid: List[Dict[str, Any]] = []
        skipped_no_catalog: List[Dict[str, Any]] = []
        checked = 0
        # Cache per-provider catalog presence: one COUNT per distinct
        # provider, not per breaker row.
        provider_has_catalog: Dict[str, bool] = {}

        for breaker in breakers_q.all():
            provider = str(breaker.provider or "").strip()
            model = str(breaker.model or "").strip()
            # Null-model breakers (platform-wide provider breakers) are
            # outside this check's scope — there's nothing to validate.
            # They'll either recover via the probe or fail under their
            # own logic.
            if not provider or not model:
                continue

            # Empty-catalog guard. If no snapshots exist for this
            # provider, we can't tell whether the model is invalid or
            # the catalog just hasn't been synced. The
            # ``agent_model_catalog_missing`` check surfaces the gap.
            if provider not in provider_has_catalog:
                provider_has_catalog[provider] = (
                    self.db.query(ProviderModelSnapshot)
                    .filter(ProviderModelSnapshot.provider == provider)
                    .limit(1)
                    .first()
                    is not None
                )
            if not provider_has_catalog[provider]:
                skipped_no_catalog.append(
                    {
                        "breaker_id": breaker.id,
                        "provider": provider,
                        "model": model,
                        "state": breaker.state,
                    }
                )
                continue

            # Resolve via the SAME vendor-prefix-insensitive matcher the
            # save-time validator, the providers.agent_model_references
            # check, and (now) the recovery probe all use — see
            # modules/lifecycle/validators/agent_model.py and
            # modules/tasks/provider_health_probe.py::_canonical_litellm_model_id.
            # It handles BOTH the double-prefix case (openrouter/foo/bar vs a
            # 'foo/bar' snapshot) AND the accepted SHORT form (deepseek-v4-pro
            # vs a 'deepseek/deepseek-v4-pro' snapshot), so a breaker keyed on
            # a form the rest of the platform considers valid — and that the
            # probe can now heal — is no longer falsely flagged "will never
            # recover". A genuinely-absent model (no bare-name match in this
            # provider's catalog, e.g. inclusionai/ling-2.6-flash) still fails
            # here and surfaces as a manual operator action.
            checked += 1
            resolves = (
                self.db.query(ProviderModelSnapshot)
                .filter(
                    ProviderModelSnapshot.provider == provider,
                    provider_model_snapshot_match(model),
                )
                .first()
            )
            if not resolves:
                invalid.append(
                    {
                        "breaker_id": breaker.id,
                        "provider": provider,
                        "model": model,
                        "state": breaker.state,
                        "ecosystem_id": breaker.ecosystem_id,
                        "opened_at": (
                            breaker.opened_at.isoformat()
                            if breaker.opened_at
                            else None
                        ),
                        "trip_reason": breaker.trip_reason,
                    }
                )

        if invalid:
            return [
                CheckResult(
                    check_key="providers.circuit_breakers_reference_valid_models",
                    status="fail",
                    message=(
                        f"{len(invalid)} open/half-open circuit breaker(s) reference a "
                        f"model that does not exist in any provider catalog — these "
                        f"will never recover via probe"
                    ),
                    details=_audit_details(
                        "provider_contracts",
                        {
                            "checked": checked,
                            "invalid": invalid[:50],
                            "skipped_no_catalog": skipped_no_catalog[:50],
                            "truncated": {
                                "invalid": max(0, len(invalid) - 50),
                                "skipped_no_catalog": max(0, len(skipped_no_catalog) - 50),
                            },
                        },
                    ),
                    recommendations=[
                        "Identify the agent(s) configured with this model and reconfigure to a valid one",
                        "Delete the breaker row once the upstream agent is fixed",
                    ],
                    metadata={"recoverability": "manual"},
                )
            ]

        return [
            CheckResult(
                check_key="providers.circuit_breakers_reference_valid_models",
                status="pass",
                message=(
                    f"All {checked} open/half-open breaker(s) reference models that "
                    f"resolve in the provider catalog"
                    + (
                        f" ({len(skipped_no_catalog)} skipped — catalog not synced)"
                        if skipped_no_catalog
                        else ""
                    )
                    if checked or skipped_no_catalog
                    else "No open/half-open circuit breakers"
                ),
                details=_audit_details(
                    "provider_contracts",
                    {
                        "checked": checked,
                        "skipped_no_catalog": len(skipped_no_catalog),
                    },
                ),
            )
        ]

    def _check_admin_halt_observability(
        self, *, scope: IntegrityScope, ecosystem_id: Optional[int]
    ) -> List[CheckResult]:
        """Phase 6.5: surface admin-out-of-credits to the operator queue.

        The admin ecosystem (ID 1) is where platform-attributed spend
        lands: provider health probes, scheduled-report LLM
        summarisation, vault/integrity cron jobs that pay platform
        costs, etc. When admin's ``EcosystemBudget`` halts (daily or
        monthly cap exceeded with ``auto_halt_on_exceed=True``), those
        ambient operations stop silently — and the only signal today is
        "things feel broken" from operators noticing absent reports.

        This check flags admin halts that have persisted for >24h with
        ``recoverability=manual`` so they land in the operator action
        queue alongside other manual-intervention items (the 3 stuck
        breakers Phase 6.2 surfaces, etc.).

        Why 24h: short halts auto-recover at the next daily reset
        boundary (UTC midnight) — no operator action needed; flagging
        every short halt would noise the queue. A >24h halt means
        either the monthly cap tripped (won't reset for days) or the
        daily cap is set lower than steady-state platform spend
        (configuration issue — operator must raise the cap).

        Pattern mirrors ``_check_circuit_breakers_reference_valid_models``
        (Phase 6.2): platform-scope only, safe when the row doesn't
        exist (admin budget was never created), explicit
        ``recoverability=manual`` metadata.
        """
        if scope != "platform":
            return []

        try:
            from modules.models import EcosystemBudget
        except Exception:
            # Defensive: model import shouldn't fail in normal use, but
            # if it does (test harness, partial schema), don't crash the
            # whole integrity scan.
            return [
                CheckResult(
                    check_key="governance.admin_halt_observability",
                    status="pass",
                    message="EcosystemBudget model unavailable; skipped",
                )
            ]

        budget = (
            self.db.query(EcosystemBudget)
            .filter(EcosystemBudget.ecosystem_id == ADMIN_ECOSYSTEM_ID)
            .first()
        )
        # Admin may not have an EcosystemBudget row yet (fresh seed before
        # the default-create kicks in, or a deliberately unconfigured
        # admin). Safe pass with a note — the row will be created on
        # first budget check; no operator action needed.
        if budget is None:
            return [
                CheckResult(
                    check_key="governance.admin_halt_observability",
                    status="pass",
                    message=(
                        "No EcosystemBudget row for admin ecosystem yet "
                        "(will be created on first check)"
                    ),
                )
            ]

        if not budget.is_halted:
            return [
                CheckResult(
                    check_key="governance.admin_halt_observability",
                    status="pass",
                    message="Admin ecosystem budget is not halted",
                    details=_audit_details(
                        "governance",
                        {
                            "is_halted": False,
                            "daily_spent_usd": float(budget.daily_spent_usd or 0),
                            "daily_limit_usd": float(budget.daily_limit_usd or 0),
                        },
                    ),
                )
            ]

        # Halted but recently — still inside the "expect daily reset to
        # auto-recover" window. Report info-level rather than failing.
        now = datetime.now(timezone.utc)
        halted_at = budget.halted_at
        if halted_at is None:
            # Halted with no timestamp is a model-level inconsistency;
            # surface it but don't escalate as governance fail.
            return [
                CheckResult(
                    check_key="governance.admin_halt_observability",
                    status="warn",
                    message=(
                        "Admin ecosystem is halted but halted_at is NULL "
                        "(set explicitly on next halt event)"
                    ),
                    details=_audit_details(
                        "governance",
                        {
                            "is_halted": True,
                            "halt_reason": budget.halt_reason,
                        },
                    ),
                )
            ]

        halted_for = now - halted_at
        halted_for_hours = halted_for.total_seconds() / 3600.0

        if halted_for_hours <= 24.0:
            return [
                CheckResult(
                    check_key="governance.admin_halt_observability",
                    status="warn",
                    message=(
                        f"Admin ecosystem halted ({budget.halt_reason}) for "
                        f"{halted_for_hours:.1f}h — auto-recovery expected at "
                        f"next daily reset"
                    ),
                    details=_audit_details(
                        "governance",
                        {
                            "halt_reason": budget.halt_reason,
                            "halted_at": halted_at.isoformat(),
                            "halted_for_hours": round(halted_for_hours, 1),
                            "daily_spent_usd": float(budget.daily_spent_usd or 0),
                            "daily_limit_usd": float(budget.daily_limit_usd or 0),
                            "monthly_spent_usd": float(budget.monthly_spent_usd or 0),
                            "monthly_limit_usd": float(budget.monthly_limit_usd or 0),
                        },
                    ),
                )
            ]

        # >24h halt — operator action required (raise the cap, top up,
        # or accept that ambient platform spend exceeds the budget).
        return [
            CheckResult(
                check_key="governance.admin_halt_observability",
                status="fail",
                message=(
                    f"Admin ecosystem halted ({budget.halt_reason}) for "
                    f"{halted_for_hours:.1f}h — exceeds 24h auto-recovery "
                    f"window; platform-attributed operations "
                    f"(probes, scheduled reports, etc.) are silently failing"
                ),
                details=_audit_details(
                    "governance",
                    {
                        "halt_reason": budget.halt_reason,
                        "halted_at": halted_at.isoformat(),
                        "halted_for_hours": round(halted_for_hours, 1),
                        "daily_spent_usd": float(budget.daily_spent_usd or 0),
                        "daily_limit_usd": float(budget.daily_limit_usd or 0),
                        "monthly_spent_usd": float(budget.monthly_spent_usd or 0),
                        "monthly_limit_usd": float(budget.monthly_limit_usd or 0),
                    },
                ),
                recommendations=[
                    "Top up the provider credits (e.g. OpenRouter) and/or "
                    "raise the admin ecosystem's daily/monthly limit via "
                    "EcosystemBudget",
                    "If halt is unexpected, investigate the spend trail in "
                    "EcosystemBudgetPeriod history for the admin ecosystem",
                    "Confirm scheduled platform operations (provider health "
                    "probe, scheduled reports) aren't blocked downstream",
                ],
                metadata={"recoverability": "manual"},
            )
        ]

    def _check_tool_call_telemetry(self, *, scope: IntegrityScope) -> List[CheckResult]:
        if scope != "platform":
            return []

        metrics = collect_external_tool_telemetry_metrics(self.db)
        if metrics["successful_external_tool_calls"] > 0 and metrics["recent_mcp_tool_logs"] <= 0:
            return [
                CheckResult(
                    check_key="automation.tool_call_logging",
                    status="fail",
                    message="External tool executions exist without corresponding MCP tool call logs",
                    details=_audit_details("runtime_contracts", metrics),
                    recommendations=[
                        "Verify ExternalToolGateway writes MCPToolCallLog rows on successful execution",
                        "Smoke test external agent tool execution and inspect /status automation metrics",
                    ],
                )
            ]

        return [
            CheckResult(
                check_key="automation.tool_call_logging",
                status="pass",
                message="Tool-call telemetry is present for observed external executions",
                details=_audit_details("runtime_contracts", metrics),
            )
        ]

    def _check_external_mcp_readiness(self, *, scope: IntegrityScope) -> List[CheckResult]:
        if scope != "platform":
            return []

        metrics = collect_external_mcp_readiness_metrics(self.db)
        total_runs = int(metrics.get("total_runs", 0))
        latest_status = str(metrics.get("latest_status") or "")
        latest_is_recent = bool(metrics.get("latest_is_recent", False))
        consecutive_failures = int(metrics.get("consecutive_failures", 0))

        if total_runs <= 0:
            return [
                CheckResult(
                    check_key="external_integration.mcp_readiness",
                    status="warn",
                    message="No external MCP readiness probes have been recorded yet",
                    details=_audit_details("runtime_contracts", metrics),
                    recommendations=[
                        "Ensure scheduled_external_mcp_readiness_check is enabled in Celery Beat",
                        "Run diagnostics_tasks.scheduled_external_mcp_readiness_check manually to bootstrap history",
                    ],
                )
            ]

        if not latest_is_recent:
            return [
                CheckResult(
                    check_key="external_integration.mcp_readiness",
                    status="warn",
                    message="External MCP readiness probes are stale",
                    details=_audit_details("runtime_contracts", metrics),
                    recommendations=[
                        "Verify Celery Beat and worker queues for diagnostics are running",
                        "Confirm external readiness task schedule is active in celery_app beat_schedule",
                    ],
                )
            ]

        if consecutive_failures >= 3:
            return [
                CheckResult(
                    check_key="external_integration.mcp_readiness",
                    status="fail",
                    message=f"External MCP readiness has failed for {consecutive_failures} consecutive probes",
                    details=_audit_details("runtime_contracts", metrics),
                    recommendations=[
                        "Inspect DiagnosticHistory entries for diagnostic_type='external_mcp_readiness'",
                        "Validate ExternalAgentAccess interaction mode/capabilities and allowed_mcp_servers",
                        "Review MCP instance status and tool catalogs for servers used by external agents",
                    ],
                )
            ]

        if latest_status in {"degraded", "unhealthy", "error"}:
            return [
                CheckResult(
                    check_key="external_integration.mcp_readiness",
                    status="warn",
                    message=f"Latest external MCP readiness probe status is '{latest_status}'",
                    details=_audit_details("runtime_contracts", metrics),
                    recommendations=[
                        "Review the most recent external readiness probe details in DiagnosticHistory",
                        "Re-run the external readiness task after addressing MCP/external access issues",
                    ],
                )
            ]

        return [
            CheckResult(
                check_key="external_integration.mcp_readiness",
                status="pass",
                message="External MCP readiness probe trend is healthy",
                details=_audit_details("runtime_contracts", metrics),
            )
        ]

    def _check_public_stats_consistency(self, *, scope: IntegrityScope) -> List[CheckResult]:
        if scope != "platform":
            return []

        metrics = collect_public_stats_baseline(self.db)
        issues: List[str] = []
        if metrics["public_social_rooms"] > metrics["total_social_rooms"]:
            issues.append("public_social_rooms_exceeds_total")
        if metrics["org_role_assignments"] > 0 and metrics["org_roles"] <= 0:
            issues.append("org_assignments_without_roles")
        if metrics["org_role_assignments"] > 0 and metrics["org_role_installs"] <= 0:
            issues.append("org_assignments_without_installs")
        if metrics["models_available"] > 0 and metrics["providers_available"] <= 0:
            issues.append("models_without_providers")

        if issues:
            return [
                CheckResult(
                    check_key="public.stats_consistency",
                    status="warn",
                    message=f"Public stats consistency issues detected ({len(issues)})",
                    details=_audit_details("public_contracts", {**metrics, "issues": issues}),
                    recommendations=[
                        "Verify /api/public/stats derives counts from the intended discoverable/public records",
                        "Check status/dashboard aggregation against raw DB counts",
                    ],
                )
            ]

        return [
            CheckResult(
                check_key="public.stats_consistency",
                status="pass",
                message="Public stats consistency checks passed",
                details=_audit_details("public_contracts", metrics),
            )
        ]

    def _check_graceful_failure_contracts(
        self,
        *,
        scope: IntegrityScope,
        ecosystem_id: Optional[int],
    ) -> List[CheckResult]:
        results: List[CheckResult] = []

        if scope == "platform":
            pause_metrics = collect_graceful_degradation_metrics(self.db)
        else:
            pause_metrics = collect_graceful_degradation_metrics(self.db)
            if ecosystem_id is not None:
                pause_metrics["violations"] = [
                    violation
                    for violation in pause_metrics["violations"]
                    if int(violation.get("ecosystem_id") or 0) == int(ecosystem_id)
                ]
                pause_metrics["violation_count"] = len(pause_metrics["violations"])

        if pause_metrics["violation_count"] > 0:
            results.append(
                CheckResult(
                    check_key="graceful_failure.ecosystem_pause_contract",
                    status="fail",
                    message=f"Found {pause_metrics['violation_count']} graceful-degradation contract violation(s)",
                    details=_audit_details("graceful_failure", pause_metrics),
                    recommendations=[
                        "Ensure no-credit and task-failure degradation uses activity_control pauses instead of disabling ecosystems",
                        "Verify degradation block maps match product policy for interactive vs autonomous activity",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="graceful_failure.ecosystem_pause_contract",
                    status="pass",
                    message="Graceful degradation pause contract is satisfied",
                    details=_audit_details("graceful_failure", pause_metrics),
                )
            )

        pause_path_metrics = evaluate_credit_pause_contracts()
        if pause_path_metrics["all_passed"]:
            results.append(
                CheckResult(
                    check_key="graceful_failure.credit_pause_paths",
                    status="pass",
                    message="Critical no-credit write paths return paused/retryable responses",
                    details=_audit_details("graceful_failure", pause_path_metrics),
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="graceful_failure.credit_pause_paths",
                    status="fail",
                    message=f"Critical no-credit write paths have {pause_path_metrics['failure_count']} contract issue(s)",
                    details=_audit_details("graceful_failure", pause_path_metrics),
                    recommendations=[
                        "Normalize write-path responses to paused/retryable semantics when provider credits are exhausted",
                    ],
                )
            )

        degradation_summary_metrics = evaluate_degradation_summary_contract(self.db)
        if degradation_summary_metrics["all_passed"]:
            results.append(
                CheckResult(
                    check_key="graceful_failure.degradation_summary_contract",
                    status="pass",
                    message="Normalized degradation summary contract is present",
                    details=_audit_details("graceful_failure", degradation_summary_metrics),
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="graceful_failure.degradation_summary_contract",
                    status="fail",
                    message=f"Normalized degradation summary contract has {degradation_summary_metrics['failure_count']} issue(s)",
                    details=_audit_details("graceful_failure", degradation_summary_metrics),
                    recommendations=[
                        "Ensure degradation summary APIs expose normalized tier, scope, and blocked capability fields",
                    ],
                )
            )

        comms_strategy_metrics = evaluate_comms_strategy_contract(self.db)
        if comms_strategy_metrics["all_passed"]:
            results.append(
                CheckResult(
                    check_key="graceful_failure.comms_strategy_contract",
                    status="pass",
                    message="Launch comms strategy contract is present",
                    details=_audit_details("graceful_failure", comms_strategy_metrics),
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="graceful_failure.comms_strategy_contract",
                    status="fail",
                    message=f"Launch comms strategy contract has {comms_strategy_metrics['failure_count']} issue(s)",
                    details=_audit_details("graceful_failure", comms_strategy_metrics),
                    recommendations=[
                        "Ensure comms_strategy resolves with cadence lanes, executor mapping, and previewable intents",
                    ],
                )
            )

        return results

    def _check_livekit_agents_sdk(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """Verify the livekit-agents SDK surface matches what agent_worker.py
        was migrated against (livekit-agents 1.5.x).

        The livekit-agents container publishes a JSON snapshot of the
        installed SDK (signatures, model-field lists, attribute presence)
        to Redis on every worker startup. We read that snapshot here and
        check it against the surface our worker code depends on.

        Each TODO(1.5-verify) marker in modules/livekit/agent_worker.py
        has a matching expectation below. Drift produces a warn, not a
        fail — the worker will still start and may even work, but the
        warning is the signal that the migration markers need follow-up.

        See:
            modules/livekit/sdk_introspection.py — the publisher
            modules/livekit/agent_worker.py — the consumer of this surface
        """
        if scope != "platform":
            return []  # Only run at platform level

        from datetime import timedelta

        try:
            import redis
            import os
            import json

            # Reuse the publisher's constants + db-coercion helper. Each
            # container's REDIS_URL points at a different db (workers use
            # /4, API defaults to /0, Celery uses /1+); the introspection
            # signal lives on db=0 by convention, enforced by the helper
            # so publisher and reader land on the same key regardless of
            # what each side's REDIS_URL is.
            from modules.livekit.sdk_introspection import (
                REDIS_KEY as redis_key,
                coerce_redis_url_to_introspection_db,
            )

            stale_after = timedelta(hours=25)  # publisher TTL is 24h

            redis_url = resolve_redis_url()
            redis_url = coerce_redis_url_to_introspection_db(redis_url)
            client = redis.from_url(redis_url, socket_timeout=5)

            raw = client.get(redis_key)
            if raw is None:
                return [
                    CheckResult(
                        check_key="sdk.livekit_agents.unavailable",
                        status="warn",
                        message=(
                            "livekit-agents SDK introspection not found in "
                            "Redis. The livekit-agents container may not be "
                            "running, or it failed to publish on startup."
                        ),
                        details={"redis_key": redis_key},
                        recommendations=[
                            "Check `docker logs laborforge-dev-livekit-agents-1` "
                            "for startup errors.",
                            "Restart livekit-agents: "
                            "`docker restart laborforge-dev-livekit-agents-1`.",
                        ],
                    )
                ]

            try:
                payload = json.loads(raw)
            except (TypeError, ValueError) as exc:
                return [
                    CheckResult(
                        check_key="sdk.livekit_agents.payload_invalid",
                        status="warn",
                        message=f"SDK introspection payload is not valid JSON: {exc}",
                        details={"redis_key": redis_key},
                        recommendations=[
                            "Restart livekit-agents to republish.",
                        ],
                    )
                ]

            # Stale-data check (defense in depth — TTL should expire it,
            # but a clock skew or replication issue could leave it).
            results: List[CheckResult] = []
            published_at_str = payload.get("published_at")
            if published_at_str:
                try:
                    published_at = datetime.fromisoformat(published_at_str)
                    if published_at.tzinfo is None:
                        published_at = published_at.replace(tzinfo=timezone.utc)
                    age = datetime.now(timezone.utc) - published_at
                    if age > stale_after:
                        results.append(
                            CheckResult(
                                check_key="sdk.livekit_agents.stale",
                                status="warn",
                                message=(
                                    f"SDK introspection is stale "
                                    f"(published {int(age.total_seconds() / 3600)}h ago). "
                                    "livekit-agents container may have stopped publishing."
                                ),
                                details={
                                    "published_at": published_at_str,
                                    "age_hours": round(age.total_seconds() / 3600, 1),
                                },
                                recommendations=[
                                    "Restart livekit-agents to republish: "
                                    "`docker restart laborforge-dev-livekit-agents-1`.",
                                ],
                            )
                        )
                except (TypeError, ValueError):
                    # Bad timestamp — skip the staleness check, the
                    # surface checks below still run.
                    pass

            # Surface expectations — each one corresponds to a
            # TODO(1.5-verify) in agent_worker.py. Drift = warn.
            sdk_version = payload.get("sdk_version", "unknown")
            sigs = payload.get("signatures", {}) or {}
            fields = payload.get("fields", {}) or {}
            has = payload.get("has", {}) or {}

            def _assert_signature_contains(
                key: str, sig_name: str, expected_param: str,
            ) -> None:
                """A signature surface check. Pass if expected_param
                appears in the signature string, warn otherwise."""
                actual = sigs.get(sig_name)
                if actual is None:
                    results.append(
                        CheckResult(
                            check_key=f"sdk.livekit_agents.{key}",
                            status="warn",
                            message=(
                                f"Could not introspect {sig_name} signature. "
                                "Method may have moved or been renamed in this SDK build."
                            ),
                            details={"sdk_version": sdk_version},
                        )
                    )
                    return
                if expected_param in actual:
                    results.append(
                        CheckResult(
                            check_key=f"sdk.livekit_agents.{key}",
                            status="pass",
                            message=(
                                f"{sig_name} accepts ``{expected_param}`` "
                                "(matches agent_worker.py expectations)."
                            ),
                            details={
                                "sdk_version": sdk_version,
                                "signature": actual,
                            },
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key=f"sdk.livekit_agents.{key}",
                            status="warn",
                            message=(
                                f"{sig_name} signature does not contain "
                                f"``{expected_param}`` — agent_worker.py may need a fix."
                            ),
                            details={
                                "sdk_version": sdk_version,
                                "signature": actual,
                                "expected_param": expected_param,
                            },
                            recommendations=[
                                "Update modules/livekit/agent_worker.py to match "
                                "the actual SDK surface, then clear the matching "
                                "TODO(1.5-verify) marker.",
                            ],
                        )
                    )

            def _assert_field_present(
                key: str, type_name: str, expected_field: str,
            ) -> None:
                """A field-presence check on a model class."""
                actual = fields.get(type_name) or []
                if expected_field in actual:
                    results.append(
                        CheckResult(
                            check_key=f"sdk.livekit_agents.{key}",
                            status="pass",
                            message=(
                                f"{type_name} exposes ``{expected_field}`` "
                                "(matches agent_worker.py expectations)."
                            ),
                            details={"sdk_version": sdk_version, "fields": actual},
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key=f"sdk.livekit_agents.{key}",
                            status="warn",
                            message=(
                                f"{type_name} does not expose ``{expected_field}`` "
                                "— agent_worker.py may emit chunks the SDK rejects."
                            ),
                            details={
                                "sdk_version": sdk_version,
                                "fields": actual,
                                "expected_field": expected_field,
                            },
                            recommendations=[
                                "Update the chunk-emit path in "
                                "modules/livekit/agent_worker.py "
                                "(LaborForgeLLMStream._run._emit) and clear "
                                "the matching TODO(1.5-verify) marker.",
                            ],
                        )
                    )

            def _assert_has(
                key: str, has_name: str, what: str,
            ) -> None:
                """A boolean attribute-presence check."""
                if has.get(has_name):
                    results.append(
                        CheckResult(
                            check_key=f"sdk.livekit_agents.{key}",
                            status="pass",
                            message=f"{what} present on installed SDK.",
                            details={"sdk_version": sdk_version},
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key=f"sdk.livekit_agents.{key}",
                            status="warn",
                            message=(
                                f"{what} not present on installed SDK — "
                                "agent_worker.py has a fallback but the "
                                "primary path won't run."
                            ),
                            details={"sdk_version": sdk_version, "has": has},
                        )
                    )

            # Map directly to TODO(1.5-verify) markers in agent_worker.py:
            _assert_signature_contains(
                "llm_chat_signature", "LLM.chat", "chat_ctx",
            )
            _assert_signature_contains(
                "llmstream_init_signature", "LLMStream.__init__", "chat_ctx",
            )
            _assert_signature_contains(
                "agentsession_say_signature", "AgentSession.say", "add_to_chat_ctx",
            )
            _assert_signature_contains(
                "agentsession_init_endpointing", "AgentSession.__init__",
                "min_endpointing_delay",
            )
            _assert_field_present("chatchunk_id", "ChatChunk", "id")
            _assert_field_present("choicedelta_content", "ChoiceDelta", "content")
            _assert_has(
                "chatcontext_items", "ChatContext.items",
                "ChatContext.items attribute (1.5 canonical)",
            )
            _assert_has(
                "agentsession_aclose", "AgentSession.aclose",
                "AgentSession.aclose() coroutine",
            )

            return results

        except Exception as exc:
            return [
                CheckResult(
                    check_key="sdk.livekit_agents.error",
                    status="error",
                    message=f"livekit-agents SDK check failed: {exc}",
                    details={"error_type": type(exc).__name__},
                    recommendations=[
                        "Check Redis connectivity and the livekit-agents container.",
                    ],
                )
            ]

    def _check_redis_health(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """Check Redis connectivity for caching and Celery broker."""
        if scope != "platform":
            return []  # Only run at platform level

        try:
            import redis
            import os

            redis_url = resolve_redis_url()
            client = redis.from_url(redis_url, socket_timeout=5)
            ping = client.ping()

            if ping:
                # Get some basic info
                info = client.info("server")
                return [
                    CheckResult(
                        check_key="redis.connectivity",
                        status="pass",
                        message="Redis is reachable",
                        details={
                            "redis_version": info.get("redis_version", "unknown"),
                            "uptime_seconds": info.get("uptime_in_seconds", 0),
                        },
                    )
                ]
            else:
                return [
                    CheckResult(
                        check_key="redis.connectivity",
                        status="fail",
                        message="Redis ping failed",
                        details={"redis_url": redis_url.split("@")[-1] if "@" in redis_url else redis_url},
                        recommendations=["Check Redis container is running and accessible"],
                    )
                ]
        except Exception as e:
            return [
                CheckResult(
                    check_key="redis.connectivity",
                    status="fail",
                    message="Redis connection failed",
                    details={"error": str(e)},
                    recommendations=["Verify REDIS_URL environment variable and Redis container status"],
                )
            ]

    def _check_celery_health(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """Check Celery worker connectivity and task registration."""
        if scope != "platform":
            return []  # Only run at platform level

        results: List[CheckResult] = []

        try:
            from modules.celery_app import celery_app

            # Check if we can inspect workers
            inspector = celery_app.control.inspect()
            active_workers = inspector.active()

            if active_workers is None:
                results.append(
                    CheckResult(
                        check_key="celery.workers",
                        status="fail",
                        message="No Celery workers responding",
                        details={},
                        recommendations=[
                            "Check Celery worker containers are running",
                            "Verify CELERY_BROKER_URL configuration",
                        ],
                    )
                )
            else:
                worker_count = len(active_workers)
                total_active_tasks = sum(len(tasks) for tasks in active_workers.values())
                results.append(
                    CheckResult(
                        check_key="celery.workers",
                        status="pass",
                        message=f"{worker_count} Celery worker(s) responding",
                        details={
                            "worker_count": worker_count,
                            "workers": list(active_workers.keys()),
                            "active_tasks": total_active_tasks,
                        },
                    )
                )

            # Check registered tasks
            registered = inspector.registered()
            if registered:
                all_tasks = set()
                for worker_tasks in registered.values():
                    all_tasks.update(worker_tasks)

                # Strip rate_limit annotations from task names (e.g., "task.name [rate_limit=100/m]" -> "task.name")
                normalized_tasks = set()
                for task in all_tasks:
                    # Strip anything after " [" (Celery annotations)
                    base_name = task.split(" [")[0] if " [" in task else task
                    normalized_tasks.add(base_name)

                # Check for critical tasks
                critical_tasks = [
                    "modules.tasks.scheduled_tasks.execute_scheduled_task",
                    "modules.tasks.scheduled_tasks.check_and_execute_due_tasks",
                    "modules.tasks.mcp_discovery_tasks.discover_tools_periodically",
                    "modules.tasks.summary_tasks.summarize_document",
                ]
                found_critical = [t for t in critical_tasks if t in normalized_tasks]
                missing_critical = [t for t in critical_tasks if t not in normalized_tasks]

                if missing_critical:
                    results.append(
                        CheckResult(
                            check_key="celery.tasks_registered",
                            status="warn",
                            message="Some critical Celery tasks not registered",
                            details={
                                "total_tasks": len(all_tasks),
                                "missing_critical": missing_critical,
                            },
                            recommendations=["Check Celery app include configuration"],
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key="celery.tasks_registered",
                            status="pass",
                            message="Critical Celery tasks are registered",
                            details={
                                "total_tasks": len(all_tasks),
                                "critical_tasks_found": len(found_critical),
                            },
                        )
                    )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="celery.workers",
                    status="warn",
                    message="Could not inspect Celery workers",
                    details={"error": str(e)},
                    recommendations=["This may be expected if running outside Docker network"],
                )
            )

        return results

    def _check_celery_beat_schedule(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Verify Celery beat schedule contains all expected critical tasks.

        This check ensures the beat scheduler has loaded the correct schedule
        and critical periodic tasks will actually be triggered.
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from modules.celery_app import celery_app, beat_schedule

            # Critical tasks that MUST be in the beat schedule
            # NOTE: Schedule names must match celery_app.py exactly
            critical_beat_tasks = {
                "memory-extraction-every-15-minutes": "modules.tasks.memory_tasks.extract_memories",
                "memory-consolidation-daily": "modules.tasks.memory_tasks.consolidate_memories",
                "dashboard-snapshot-every-30-minutes": "modules.tasks.dashboard_tasks.generate_dashboard_snapshot",
                "llm-cost-reconciliation-every-30-minutes": "modules.tasks.dashboard_tasks.reconcile_llm_costs",
                "mcp-tool-discovery-every-15-minutes": "modules.tasks.mcp_discovery_tasks.discover_tools_periodically",
                "check-database-scheduled-tasks-every-5-minutes": "modules.tasks.scheduled_tasks.check_and_execute_due_tasks",
                # Self-healing and circuit breaker recovery
                "self-healing-admin-check-every-5-minutes": "tasks.self_healing.check_and_recover_admin",
                "evaluate-degradation-thresholds-every-5-minutes": "modules.tasks.scheduled_tasks.evaluate_degradation_thresholds_task",
                "circuit-breaker-recovery-every-2-minutes": "modules.tasks.provider_health_tasks.attempt_circuit_recovery",
            }

            # Check if tasks are in the defined beat_schedule
            missing_tasks = []
            present_tasks = []

            for schedule_name, task_path in critical_beat_tasks.items():
                if schedule_name in beat_schedule:
                    scheduled_task = beat_schedule[schedule_name].get("task", "")
                    if scheduled_task == task_path:
                        present_tasks.append(schedule_name)
                    else:
                        missing_tasks.append({
                            "schedule_name": schedule_name,
                            "expected_task": task_path,
                            "actual_task": scheduled_task,
                            "issue": "Task mismatch",
                        })
                else:
                    missing_tasks.append({
                        "schedule_name": schedule_name,
                        "expected_task": task_path,
                        "issue": "Not in beat_schedule",
                    })

            if missing_tasks:
                results.append(
                    CheckResult(
                        check_key="celery.beat_schedule_integrity",
                        status="fail",
                        message=f"{len(missing_tasks)} critical task(s) missing from beat schedule",
                        details={
                            "missing_tasks": missing_tasks,
                            "present_tasks": present_tasks,
                            "total_beat_tasks": len(beat_schedule),
                        },
                        recommendations=[
                            "The beat schedule may be stale. Restart celery-beat to reload from code.",
                            "Run: docker compose restart celery-beat",
                            "The celery-beat startup script should auto-clear stale schedules.",
                        ],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="celery.beat_schedule_integrity",
                        status="pass",
                        message=f"All {len(critical_beat_tasks)} critical tasks present in beat schedule",
                        details={
                            "critical_tasks_verified": present_tasks,
                            "total_beat_tasks": len(beat_schedule),
                        },
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="celery.beat_schedule_integrity",
                    status="warn",
                    message="Could not verify beat schedule",
                    details={"error": str(e)},
                    recommendations=["Check celery_app.py is importable"],
                )
            )

        return results

    def _check_mcp_reachability(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Deep mode: Check MCP server HTTP endpoints are reachable."""
        results: List[CheckResult] = []

        try:
            import httpx

            q = self.db.query(MCPServerInstance).filter(MCPServerInstance.enabled == True)  # noqa: E712
            if scope == "ecosystem":
                q = q.filter(MCPServerInstance.ecosystem_id == ecosystem_id)

            instances = q.limit(50).all()
            if not instances:
                return [
                    CheckResult(
                        check_key="deep.mcp_reachability",
                        status="pass",
                        message="No MCP instances to check",
                        details={"scope": scope},
                    )
                ]

            reachable = []
            unreachable = []

            for inst in instances:
                url = get_runtime_probe_url(runtime_instance=inst)
                if not url:
                    continue

                # Try to reach the MCP endpoint
                try:
                    from urllib.parse import urlparse, urlunparse

                    parsed = urlparse(url)
                    health_url = urlunparse((parsed.scheme, parsed.netloc, "/health", "", "", ""))

                    with httpx.Client(timeout=5.0) as client:
                        resp = client.get(health_url)
                        if resp.status_code < 500:
                            reachable.append({
                                "instance_id": inst.id,
                                "instance_name": inst.instance_name,
                                "url": url,
                                "status_code": resp.status_code,
                            })
                        else:
                            unreachable.append({
                                "instance_id": inst.id,
                                "instance_name": inst.instance_name,
                                "url": url,
                                "status_code": resp.status_code,
                            })
                except Exception as e:
                    unreachable.append({
                        "instance_id": inst.id,
                        "instance_name": inst.instance_name,
                        "url": url,
                        "error": str(e),
                    })

            if unreachable:
                results.append(
                    CheckResult(
                        check_key="deep.mcp_reachability",
                        status="warn",
                        message=f"{len(unreachable)} MCP server(s) not reachable",
                        details={
                            "reachable_count": len(reachable),
                            "unreachable": unreachable[:10],  # Limit details
                        },
                        recommendations=[
                            "Check MCP server containers are running",
                            "Verify network connectivity between API and MCP servers",
                        ],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="deep.mcp_reachability",
                        status="pass",
                        message=f"All {len(reachable)} checked MCP server(s) are reachable",
                        details={"reachable_count": len(reachable)},
                    )
                )

        except ImportError:
            results.append(
                CheckResult(
                    check_key="deep.mcp_reachability",
                    status="warn",
                    message="httpx not available for MCP reachability checks",
                    details={},
                    recommendations=["Install httpx for deep mode MCP checks"],
                )
            )
        except Exception as e:
            results.append(
                CheckResult(
                    check_key="deep.mcp_reachability",
                    status="warn",
                    message="MCP reachability check failed",
                    details={"error": str(e)},
                )
            )

        return results

    # -----------------------
    # AI Platform Checks (High-Signal)
    # -----------------------

    def _check_llm_reachability(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """Check that LLM providers are reachable - critical for agent operation."""
        if scope != "platform":
            return []

        import os
        from modules.services.credential_service import UnifiedCredentialService

        results: List[CheckResult] = []

        try:
            # Use UnifiedCredentialService to get actual API keys from secrets storage
            # Check admin ecosystem (ID=1) with fallback enabled for system-level check
            credential_service = UnifiedCredentialService(
                db=self.db,
                ecosystem_id=ADMIN_ECOSYSTEM_ID,
                allow_admin_fallback=True
            )

            # Known LLM providers and their test endpoints
            provider_endpoints = {
                "openrouter": "https://openrouter.ai/api/v1/models",
                "anthropic": "https://api.anthropic.com/v1/messages",
                "openai": "https://api.openai.com/v1/models",
                "google": "https://generativelanguage.googleapis.com/v1/models",
                "groq": "https://api.groq.com/openai/v1/models",
            }

            # Get list of configured providers from credential service
            configured_providers = credential_service.list_configured_providers(include_cascaded=True)

            if not configured_providers:
                return [
                    CheckResult(
                        check_key="llm.provider_reachable",
                        status="warn",
                        message="No LLM provider credentials found",
                        details={},
                        recommendations=["Configure LLM providers in api_keys.yaml and run seeder"],
                    )
                ]

            # Test connectivity to each configured provider
            reachable = []
            unreachable = []

            import httpx

            for provider_info in configured_providers:
                provider_name = provider_info["provider"]
                endpoint = provider_endpoints.get(provider_name.lower())

                if not endpoint:
                    continue  # Unknown provider, skip

                # Get actual credentials from secrets storage
                creds = credential_service.get_provider_credentials(provider_name)
                api_key = creds.api_key or os.getenv(f"{provider_name.upper()}_API_KEY", "")

                # Mask key for logging
                key_preview = f"{api_key[:8]}..." if api_key and len(api_key) > 8 else "(not set)"

                if not api_key or api_key.startswith("sk-placeholder") or "CHANGE" in api_key.upper():
                    unreachable.append({
                        "provider": provider_name,
                        "status": "no_key",
                        "message": "API key not configured or placeholder",
                    })
                    continue

                try:
                    headers = {}
                    if provider_name.lower() == "anthropic":
                        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
                    elif provider_name.lower() in ("openai", "openrouter", "groq"):
                        headers = {"Authorization": f"Bearer {api_key}"}

                    with httpx.Client(timeout=10.0) as client:
                        resp = client.get(endpoint, headers=headers)
                        if resp.status_code < 400:
                            reachable.append({
                                "provider": provider_name,
                                "status": "ok",
                                "status_code": resp.status_code,
                            })
                        elif resp.status_code == 401:
                            unreachable.append({
                                "provider": provider_name,
                                "status": "auth_failed",
                                "status_code": resp.status_code,
                                "message": "Authentication failed - check API key",
                            })
                        else:
                            unreachable.append({
                                "provider": provider_name,
                                "status": "error",
                                "status_code": resp.status_code,
                            })
                except Exception as e:
                    unreachable.append({
                        "provider": provider_name,
                        "status": "unreachable",
                        "error": str(e)[:100],
                    })

            if unreachable and not reachable:
                # All providers down = agents are dead
                results.append(
                    CheckResult(
                        check_key="llm.provider_reachable",
                        status="fail",
                        message="No LLM providers are reachable - agents cannot function",
                        details={
                            "unreachable": unreachable,
                        },
                        recommendations=[
                            "Verify API keys are correctly configured",
                            "Check network connectivity to LLM provider endpoints",
                        ],
                    )
                )
            elif unreachable:
                results.append(
                    CheckResult(
                        check_key="llm.provider_reachable",
                        status="warn",
                        message=f"{len(unreachable)} LLM provider(s) not reachable, {len(reachable)} available",
                        details={
                            "reachable": reachable,
                            "unreachable": unreachable,
                        },
                        recommendations=["Review API key configuration for failing providers"],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="llm.provider_reachable",
                        status="pass",
                        message=f"All {len(reachable)} configured LLM provider(s) are reachable",
                        details={"reachable": [p["provider"] for p in reachable]},
                    )
                )

        except ImportError:
            results.append(
                CheckResult(
                    check_key="llm.provider_reachable",
                    status="warn",
                    message="httpx not available for LLM provider checks",
                    details={},
                )
            )
        except Exception as e:
            results.append(
                CheckResult(
                    check_key="llm.provider_reachable",
                    status="warn",
                    message="LLM provider reachability check failed",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_provider_health(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Check LLM provider health scores and circuit breaker states.

        Detects: Provider degradation, circuit breakers tripped, high error rates
        Action: Review provider status, consider fallback configuration, check API keys
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from modules.services.provider_health_service import ProviderHealthService, CircuitState

            health_service = ProviderHealthService(db=self.db)

            # Get all health scores
            health_scores = health_service.get_all_health_scores(window_minutes=60)

            active_routes = {
                (agent.provider, agent.model)
                for agent in self.db.query(Agent).filter(
                    Agent.enabled == True,  # noqa: E712
                    Agent.is_platform_agent == True,  # noqa: E712
                    Agent.provider.isnot(None),
                    Agent.model.isnot(None),
                ).all()
            }
            active_providers = {provider for provider, _model in active_routes}
            if active_routes:
                health_scores = [
                    score
                    for score in health_scores
                    if (
                        (score.provider, score.model) in active_routes
                        or (score.model is None and score.provider in active_providers)
                    )
                ]

            # Get open circuit breakers
            open_circuits = [
                circuit
                for circuit in health_service.get_open_circuits()
                if (
                    not active_routes
                    or (circuit.model is None and circuit.provider in active_providers)
                    or (circuit.provider, circuit.model) in active_routes
                )
            ]

            # Analyze results
            unhealthy_providers = []
            degraded_providers = []
            healthy_count = 0

            for score in health_scores:
                if score.circuit_state == CircuitState.OPEN:
                    unhealthy_providers.append({
                        "provider": score.provider,
                        "model": score.model,
                        "score": round(score.score, 2),
                        "success_rate": f"{score.success_rate:.1%}",
                        "circuit_state": "OPEN",
                        "total_calls": score.total_calls_in_window,
                    })
                elif score.score < 0.7:  # Below 70% health
                    unhealthy_providers.append({
                        "provider": score.provider,
                        "model": score.model,
                        "score": round(score.score, 2),
                        "success_rate": f"{score.success_rate:.1%}",
                        "circuit_state": score.circuit_state.value,
                        "total_calls": score.total_calls_in_window,
                    })
                elif score.score < 0.9:  # Between 70-90%
                    degraded_providers.append({
                        "provider": score.provider,
                        "model": score.model,
                        "score": round(score.score, 2),
                        "success_rate": f"{score.success_rate:.1%}",
                    })
                else:
                    healthy_count += 1

            # Build results
            if open_circuits:
                circuit_details = [
                    {
                        "provider": c.provider,
                        "model": c.model,
                        "ecosystem_id": c.ecosystem_id,
                        "state": c.state.value,
                        "failures": c.consecutive_failures,
                        "last_error": c.last_error_type,
                        "can_recover": c.can_attempt_recovery,
                    }
                    for c in open_circuits
                ]
                results.append(
                    CheckResult(
                        check_key="provider.circuit_breakers",
                        status="fail",
                        message=f"{len(open_circuits)} provider circuit breaker(s) are OPEN or HALF_OPEN",
                        details={
                            "open_circuits": circuit_details,
                        },
                        recommendations=[
                            "Check provider API status pages for outages",
                            "Review recent error logs for pattern",
                            "Verify API credentials are valid",
                            "Consider manual circuit reset after fixing root cause",
                        ],
                    )
                )

            if unhealthy_providers:
                results.append(
                    CheckResult(
                        check_key="provider.health_status",
                        status="fail" if len(unhealthy_providers) > 2 else "warn",
                        message=f"{len(unhealthy_providers)} provider(s) have unhealthy status (<70% health score)",
                        details={
                            "unhealthy_providers": unhealthy_providers,
                        },
                        recommendations=[
                            "Review provider error rates and latency",
                            "Check if ecosystem fallback models are configured",
                            "Consider temporarily disabling affected providers",
                        ],
                    )
                )
            elif degraded_providers:
                results.append(
                    CheckResult(
                        check_key="provider.health_status",
                        status="warn",
                        message=f"{len(degraded_providers)} provider(s) are degraded (70-90% health score)",
                        details={
                            "degraded_providers": degraded_providers,
                        },
                        recommendations=[
                            "Monitor for further degradation",
                            "Review recent error patterns",
                        ],
                    )
                )
            elif health_scores:
                results.append(
                    CheckResult(
                        check_key="provider.health_status",
                        status="pass",
                        message=f"All {healthy_count} tracked provider(s) are healthy",
                        details={
                            "providers_tracked": len(health_scores),
                            "healthy_count": healthy_count,
                        },
                    )
                )
            else:
                # No metrics yet - this is expected on fresh systems
                results.append(
                    CheckResult(
                        check_key="provider.health_status",
                        status="pass",
                        message="No provider health metrics available yet (no recent LLM calls)",
                        details={
                            "note": "Metrics will appear after LLM calls are made",
                        },
                    )
                )

        except ImportError:
            # Tables may not exist yet
            results.append(
                CheckResult(
                    check_key="provider.health_status",
                    status="pass",
                    message="Provider health tracking not yet configured",
                    details={"note": "Run migrations to enable provider health tracking"},
                )
            )
        except Exception as e:
            results.append(
                CheckResult(
                    check_key="provider.health_status",
                    status="warn",
                    message=f"Could not check provider health: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_provider_credentials(
        self,
        *,
        scope: IntegrityScope,
        ecosystem_id: Optional[int],
    ) -> List[CheckResult]:
        """
        Probe each configured provider's external credential endpoint and
        surface authoritative signals (auth invalid, balance below threshold,
        quota exhausted) rather than inferring from internal failure counters.

        Per-tenant scope:
          * ``scope == 'platform'`` probes the admin credential for every
            provider with a registered sync probe.
          * ``scope == 'ecosystem'`` probes the credential resolved for
            ``ecosystem_id`` via the cascade — tenants without an override
            inherit the admin credential automatically.

        Result classification:
          * ``auth_valid is False`` → ``fail`` (operator action required;
            the platform's stated provider doesn't accept this key).
          * Balance/quota at or below CRITICAL → ``fail``.
          * Balance/quota below WARN → ``warn``.
          * ``known is False`` → ``warn`` (probe couldn't run; not a degradation
            signal but the operator should know we have no truth).
          * Otherwise → ``pass``.

        Designed to surface ground truth on the integrity dashboard so
        "OpenRouter remaining $6.35" appears as a credible warning *before*
        a 402 trips the circuit, not after the circuit cascades into
        worker timeouts and degradation events.
        """
        results: List[CheckResult] = []

        # Per-provider warn / critical thresholds in the provider's native unit.
        # Same shape regardless of whether the quota is USD or non-USD.
        _USD_WARN = 5.0
        _USD_CRITICAL = 1.0
        _CHARS_WARN = 5_000
        _CHARS_CRITICAL = 500
        _GENERIC_QUOTA_WARN = 50
        _GENERIC_QUOTA_CRITICAL = 5

        try:
            from modules.services.provider_credit_service import (
                check_all_provider_credentials_sync,
                _SYNC_PROBES,
            )
        except Exception as e:  # noqa: BLE001
            return [CheckResult(
                check_key="provider.credentials",
                status="warn",
                message=f"Could not import provider credit service: {str(e)[:100]}",
                details={"error": str(e)},
            )]

        # Discover configured providers from the cascade for this scope. We
        # don't want to probe every registered sync probe — only providers
        # this ecosystem actually has keys for.
        probe_scope = ecosystem_id if scope != "platform" else None
        try:
            from modules.cascading_config import CascadingConfigManager
            cfg = CascadingConfigManager()
            settings = cfg.get_all_settings_for_ecosystem(
                probe_scope if probe_scope is not None else 1  # admin if platform-scope
            )
            configured = [
                name for name, conf in (settings.get("provider_configs") or {}).items()
                if conf.get("is_enabled", True) and name in _SYNC_PROBES
            ]
        except Exception:  # noqa: BLE001
            # Fall back to the full probe registry if the config manager can't
            # answer; the probes themselves no-op gracefully when there's no key.
            configured = list(_SYNC_PROBES.keys())

        if not configured:
            return [CheckResult(
                check_key="provider.credentials",
                status="pass",
                message=(
                    f"No configured providers with credential probes for scope={scope} "
                    f"ecosystem_id={ecosystem_id}"
                ),
                details={"probed": []},
            )]

        probes = check_all_provider_credentials_sync(
            ecosystem_id=probe_scope, providers=configured,
        )

        # Aggregate buckets for a single roll-up CheckResult, then one detail
        # CheckResult per non-pass provider for operator drilldown.
        invalid_auth: List[Dict[str, Any]] = []
        critical_balance: List[Dict[str, Any]] = []
        warn_balance: List[Dict[str, Any]] = []
        unknown: List[Dict[str, Any]] = []
        healthy: List[Dict[str, Any]] = []

        for provider, probe in probes.items():
            entry: Dict[str, Any] = {
                "provider": provider,
                "scope": "platform" if probe_scope is None else f"ecosystem:{probe_scope}",
                "known": probe.known,
                "reachable": probe.reachable,
                "auth_valid": probe.auth_valid,
            }
            if probe.remaining_usd is not None:
                entry["remaining_usd"] = round(probe.remaining_usd, 4)
                entry["total_usd"] = round(probe.total_usd or 0, 4)
                entry["usage_usd"] = round(probe.usage_usd or 0, 4)
            if probe.quota_remaining is not None:
                entry["quota_remaining"] = probe.quota_remaining
                entry["quota_limit"] = probe.quota_limit
                entry["quota_unit"] = probe.quota_unit
            if probe.tier:
                entry["tier"] = probe.tier
            if probe.error:
                entry["error"] = probe.error

            if not probe.known:
                unknown.append(entry)
                continue

            if probe.auth_valid is False:
                invalid_auth.append(entry)
                continue

            # Balance / quota classification (whichever the provider exposes)
            below_critical = False
            below_warn = False
            if probe.remaining_usd is not None:
                if probe.remaining_usd <= _USD_CRITICAL:
                    below_critical = True
                elif probe.remaining_usd <= _USD_WARN:
                    below_warn = True
            elif probe.quota_remaining is not None and probe.quota_limit is not None:
                if probe.quota_unit == "characters":
                    if probe.quota_remaining <= _CHARS_CRITICAL:
                        below_critical = True
                    elif probe.quota_remaining <= _CHARS_WARN:
                        below_warn = True
                else:
                    if probe.quota_remaining <= _GENERIC_QUOTA_CRITICAL:
                        below_critical = True
                    elif probe.quota_remaining <= _GENERIC_QUOTA_WARN:
                        below_warn = True

            if below_critical:
                critical_balance.append(entry)
            elif below_warn:
                warn_balance.append(entry)
            else:
                healthy.append(entry)

        # Roll-up summary
        scope_label = "platform" if probe_scope is None else f"ecosystem {probe_scope}"
        results.append(CheckResult(
            check_key="provider.credentials",
            status=(
                "fail" if (invalid_auth or critical_balance) else
                "warn" if (warn_balance or unknown) else
                "pass"
            ),
            message=(
                f"Probed {len(probes)} provider credential(s) for {scope_label}: "
                f"{len(healthy)} healthy, {len(warn_balance)} low, "
                f"{len(critical_balance)} critical, {len(invalid_auth)} auth-invalid, "
                f"{len(unknown)} unknown"
            ),
            details={
                "healthy": healthy,
                "warn_balance": warn_balance,
                "critical_balance": critical_balance,
                "invalid_auth": invalid_auth,
                "unknown": unknown,
            },
            recommendations=(
                ["Replace or rotate the rejected API key(s); reachability probe corroborates the rejection"]
                if invalid_auth else []
            ) + (
                [f"Top up credits for {', '.join(p['provider'] for p in critical_balance)}"]
                if critical_balance else []
            ) + (
                [f"Plan replenishment for {', '.join(p['provider'] for p in warn_balance)}"]
                if warn_balance else []
            ),
        ))

        # Per-invalid-auth provider: one detail entry each, so operators see
        # a discrete issue per problematic credential in the report stream.
        for entry in invalid_auth:
            results.append(CheckResult(
                check_key=f"provider.credentials.{entry['provider']}",
                status="fail",
                message=(
                    f"{entry['provider']} ({entry['scope']}): credential rejected by "
                    f"the provider's auth probe"
                ),
                details=entry,
                recommendations=[
                    f"Rotate the {entry['provider']} API key in the credential store",
                    f"Verify the key isn't a placeholder; the probe hit the provider's "
                    f"auth-test endpoint and got a 401/403",
                ],
            ))

        return results

    def _check_tenant_isolation(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """Check for cross-tenant data leakage (agents/tasks/conversations scoped correctly)."""
        if scope != "platform":
            return []

        results: List[CheckResult] = []
        from sqlalchemy import func

        # Build ecosystem name lookup for readable output
        eco_lookup = {
            e.id: e.slug
            for e in self.db.query(Ecosystem.id, Ecosystem.slug).all()
        }

        try:
            violations = []
            summary = {
                "task_mismatches": 0,
                "message_mismatches": 0,
                "mcp_permission_mismatches": 0,
                "agents_involved": set(),
                "ecosystems_involved": set(),
            }

            # Check 1: Tasks assigned to agents in different ecosystems
            # Exclude system agents, which legitimately receive tasks from any ecosystem
            task_query = (
                self.db.query(
                    Task.task_id,
                    Task.ecosystem_id,
                    Task.status,
                    Task.created_at,
                    Agent.id.label("agent_id"),
                    Agent.slug.label("agent_slug"),
                    Agent.ecosystem_id.label("agent_ecosystem_id"),
                )
                .join(Agent, Task.target_agent_id == Agent.id)
                .filter(Task.ecosystem_id != Agent.ecosystem_id)
                .filter(Agent.is_platform_agent == False)  # noqa: E712
            )
            task_count = task_query.count()
            summary["task_mismatches"] = task_count

            for row in task_query.order_by(Task.created_at.desc()).limit(5).all():
                summary["agents_involved"].add(row.agent_slug)
                summary["ecosystems_involved"].add(eco_lookup.get(row.ecosystem_id, f"eco:{row.ecosystem_id}"))
                summary["ecosystems_involved"].add(eco_lookup.get(row.agent_ecosystem_id, f"eco:{row.agent_ecosystem_id}"))
                violations.append({
                    "type": "task_agent_ecosystem_mismatch",
                    "task_id": row.task_id,
                    "task_status": row.status,
                    "task_ecosystem": eco_lookup.get(row.ecosystem_id, f"eco:{row.ecosystem_id}"),
                    "agent": f"{row.agent_slug} (id:{row.agent_id})",
                    "agent_ecosystem": eco_lookup.get(row.agent_ecosystem_id, f"eco:{row.agent_ecosystem_id}"),
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                })

            # Check 2: Conversations with messages from agents in different ecosystems
            # Exclude system agents, which legitimately operate across all ecosystems
            msg_query = (
                self.db.query(
                    Message.id.label("message_id"),
                    Message.created_at,
                    Conversation.id.label("conversation_id"),
                    Conversation.ecosystem_id.label("conv_ecosystem_id"),
                    Conversation.title.label("conv_title"),
                    Agent.id.label("agent_id"),
                    Agent.slug.label("agent_slug"),
                    Agent.ecosystem_id.label("agent_ecosystem_id"),
                )
                .join(Conversation, Message.conversation_id == Conversation.id)
                .join(Agent, Message.source_agent_id == Agent.id)
                .filter(Conversation.ecosystem_id != Agent.ecosystem_id)
                .filter(Agent.is_platform_agent == False)  # noqa: E712
            )
            msg_count = msg_query.count()
            summary["message_mismatches"] = msg_count

            for row in msg_query.order_by(Message.created_at.desc()).limit(5).all():
                summary["agents_involved"].add(row.agent_slug)
                summary["ecosystems_involved"].add(eco_lookup.get(row.conv_ecosystem_id, f"eco:{row.conv_ecosystem_id}"))
                summary["ecosystems_involved"].add(eco_lookup.get(row.agent_ecosystem_id, f"eco:{row.agent_ecosystem_id}"))
                violations.append({
                    "type": "message_agent_ecosystem_mismatch",
                    "message_id": row.message_id,
                    "conversation_id": row.conversation_id,
                    "conversation_title": (row.conv_title or "")[:50],
                    "conversation_ecosystem": eco_lookup.get(row.conv_ecosystem_id, f"eco:{row.conv_ecosystem_id}"),
                    "agent": f"{row.agent_slug} (id:{row.agent_id})",
                    "agent_ecosystem": eco_lookup.get(row.agent_ecosystem_id, f"eco:{row.agent_ecosystem_id}"),
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                })

            # Check 3: MCP permissions for agents pointing to instances in different ecosystems
            # (unless instance is platform-wide, ecosystem_id=1)
            mcp_query = (
                self.db.query(
                    AgentMCPPermission.id,
                    Agent.id.label("agent_id"),
                    Agent.slug.label("agent_slug"),
                    Agent.ecosystem_id.label("agent_ecosystem_id"),
                    MCPServerInstance.id.label("instance_id"),
                    MCPServerInstance.instance_name.label("instance_name"),
                    MCPServerInstance.ecosystem_id.label("instance_ecosystem_id"),
                )
                .join(Agent, AgentMCPPermission.agent_id == Agent.id)
                .join(MCPServerInstance, AgentMCPPermission.mcp_instance_id == MCPServerInstance.id)
                .filter(Agent.ecosystem_id != MCPServerInstance.ecosystem_id)
                .filter(MCPServerInstance.ecosystem_id != ADMIN_ECOSYSTEM_ID)  # Platform-wide instances are OK
            )
            mcp_count = mcp_query.count()
            summary["mcp_permission_mismatches"] = mcp_count

            for row in mcp_query.limit(5).all():
                summary["agents_involved"].add(row.agent_slug)
                violations.append({
                    "type": "mcp_permission_ecosystem_mismatch",
                    "agent": f"{row.agent_slug} (id:{row.agent_id})",
                    "agent_ecosystem": eco_lookup.get(row.agent_ecosystem_id, f"eco:{row.agent_ecosystem_id}"),
                    "mcp_instance": f"{row.instance_name} (id:{row.instance_id})",
                    "instance_ecosystem": eco_lookup.get(row.instance_ecosystem_id, f"eco:{row.instance_ecosystem_id}"),
                })

            total_count = task_count + msg_count + mcp_count

            if total_count > 0:
                # Build specific recommendations based on what was found
                recommendations = []
                if task_count > 0:
                    recommendations.append(
                        f"Found {task_count} task(s) assigned to agents outside their ecosystem. "
                        "Check task creation logic in scheduler and API endpoints."
                    )
                if msg_count > 0:
                    recommendations.append(
                        f"Found {msg_count} message(s) from agents in wrong ecosystem. "
                        "Check conversation routing and agent selection logic."
                    )
                if mcp_count > 0:
                    recommendations.append(
                        f"Found {mcp_count} MCP permission(s) crossing ecosystem boundaries. "
                        "Review package-based agent MCP bindings and ecosystem defaults."
                    )
                if len(summary["agents_involved"]) <= 3:
                    recommendations.append(
                        f"Violations concentrated in agent(s): {', '.join(sorted(summary['agents_involved']))}. "
                        "Review these agents' ecosystem assignments."
                    )

                results.append(
                    CheckResult(
                        check_key="tenants.isolation_integrity",
                        status="fail",
                        message=f"Found {total_count} tenant isolation violation(s)",
                        details={
                            "total_violations": total_count,
                            "by_type": {
                                "task_mismatches": task_count,
                                "message_mismatches": msg_count,
                                "mcp_permission_mismatches": mcp_count,
                            },
                            "agents_involved": sorted(summary["agents_involved"]),
                            "ecosystems_involved": sorted(summary["ecosystems_involved"]),
                            "sample_violations": violations,  # Up to 15 samples (5 per type)
                        },
                        recommendations=recommendations,
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="tenants.isolation_integrity",
                        status="pass",
                        message="No tenant isolation violations detected",
                        details={"checks_performed": ["task_ecosystem", "message_ecosystem", "mcp_permissions"]},
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="tenants.isolation_integrity",
                    status="warn",
                    message="Could not verify tenant isolation",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_mcp_bindings(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Check that agent MCP permissions point to valid, enabled instances."""
        results: List[CheckResult] = []

        try:
            q = self.db.query(AgentMCPPermission).filter(AgentMCPPermission.enabled == True)  # noqa: E712

            if scope == "ecosystem":
                q = q.join(Agent, AgentMCPPermission.agent_id == Agent.id)
                q = q.filter(Agent.ecosystem_id == ecosystem_id)

            permissions = q.all()
            invalid_bindings = []
            optional_disabled_bindings = []
            optional_disabled_instance_ids = {
                state.entity_id
                for state in self.db.query(DegradationState).filter(
                    DegradationState.scope == "mcp_instance",
                    DegradationState.status == "disabled",
                    DegradationState.recovered_at.is_(None),
                ).all()
                if isinstance(state.trigger_metrics, dict)
                and str(state.trigger_metrics.get("criticality", "")).strip().lower() == "optional"
            }

            for perm in permissions:
                instance = (
                    self.db.query(MCPServerInstance)
                    .filter(MCPServerInstance.id == perm.mcp_instance_id)
                    .first()
                )

                if not instance:
                    invalid_bindings.append({
                        "agent_id": perm.agent_id,
                        "mcp_instance_id": perm.mcp_instance_id,
                        "issue": "instance_not_found",
                    })
                elif not instance.enabled:
                    binding_info = {
                        "agent_id": perm.agent_id,
                        "mcp_instance_id": perm.mcp_instance_id,
                        "instance_name": instance.instance_name,
                        "issue": "instance_disabled",
                    }
                    definition_name = (
                        getattr(getattr(instance, "definition", None), "name", None)
                        or self.db.query(MCPServerDefinition.name)
                        .filter(MCPServerDefinition.id == instance.definition_id)
                        .scalar()
                    )
                    last_error_text = str(instance.last_error or "").lower()
                    is_definition_optional = str(definition_name or "").strip() in (
                        USER_SCOPED_SERVERS | CREDENTIAL_GATED_SERVERS
                    )
                    is_secret_gated_optional = "required secrets not configured" in last_error_text
                    is_local_software_optional = "optional local software not running" in last_error_text
                    if (
                        is_definition_optional
                        or
                        instance.id in optional_disabled_instance_ids
                        or is_secret_gated_optional
                        or is_local_software_optional
                    ):
                        optional_disabled_bindings.append(binding_info)
                    else:
                        invalid_bindings.append(binding_info)
                elif (instance.status or "").lower() == "error":
                    invalid_bindings.append({
                        "agent_id": perm.agent_id,
                        "mcp_instance_id": perm.mcp_instance_id,
                        "instance_name": instance.instance_name,
                        "issue": "instance_in_error",
                        "last_error": (instance.last_error or "")[:100],
                    })

            if invalid_bindings:
                # Surface the actual instances + agent_ids in the message
                # so operators don't have to dig into details JSON to find
                # what's broken. Group by instance name (often the same
                # instance is referenced by multiple agents).
                instance_summary: Dict[str, int] = {}
                for b in invalid_bindings:
                    key = b.get("instance_name") or f"instance_id={b.get('mcp_instance_id')}"
                    instance_summary[key] = instance_summary.get(key, 0) + 1
                inline = [
                    f"{name} ({count})" if count > 1 else name
                    for name, count in list(instance_summary.items())[:5]
                ]
                extra = max(0, len(instance_summary) - 5)
                summary = ", ".join(inline)
                if extra:
                    summary += f" (+{extra} more instance(s))"
                results.append(
                    CheckResult(
                        check_key="agents.mcp_bindings_valid",
                        status="warn",
                        message=(
                            f"{len(invalid_bindings)} agent MCP binding(s) point "
                            f"to invalid/disabled instances: {summary}"
                        ),
                        details={"invalid_bindings": invalid_bindings[:20]},
                        recommendations=[
                            "Update agent permissions to use valid MCP instances",
                            "Fix or disable problematic MCP server instances",
                        ],
                    )
                )
            elif optional_disabled_bindings:
                results.append(
                    CheckResult(
                        check_key="agents.mcp_bindings_valid",
                        status="pass",
                        message=(
                            f"All required agent MCP bindings are valid "
                            f"({len(optional_disabled_bindings)} optional disabled instance grant(s) ignored)"
                        ),
                        details={
                            "bindings_checked": len(permissions),
                            "optional_disabled_bindings": optional_disabled_bindings[:20],
                        },
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="agents.mcp_bindings_valid",
                        status="pass",
                        message=f"All {len(permissions)} agent MCP bindings are valid",
                        details={"bindings_checked": len(permissions)},
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="agents.mcp_bindings_valid",
                    status="warn",
                    message="Could not validate agent MCP bindings",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_memory_isolation(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Verify memory extraction tracking has proper ecosystem scoping.

        Checks that MemoryExtractionTracking records are properly associated
        with ecosystems and that no orphaned records exist.
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from modules.models import MemoryExtractionTracking, Conversation

            # Check 1: Memory extraction records without ecosystem_id
            orphaned_query = self.db.query(MemoryExtractionTracking).filter(
                MemoryExtractionTracking.ecosystem_id == None  # noqa: E711
            )
            orphaned_count = orphaned_query.count()

            # Check 2: Memory extraction records with ecosystem mismatch vs conversation
            mismatch_query = (
                self.db.query(MemoryExtractionTracking)
                .join(Conversation, MemoryExtractionTracking.conversation_id == Conversation.id)
                .filter(MemoryExtractionTracking.ecosystem_id != Conversation.ecosystem_id)
            )
            mismatch_count = mismatch_query.count()

            total_issues = orphaned_count + mismatch_count

            if total_issues > 0:
                results.append(
                    CheckResult(
                        check_key="memory.task_isolation",
                        status="warn" if total_issues < 10 else "fail",
                        message=f"Memory extraction tracking has {total_issues} isolation issue(s)",
                        details={
                            "orphaned_records": orphaned_count,
                            "ecosystem_mismatches": mismatch_count,
                        },
                        recommendations=[
                            "Run memory extraction task to reprocess orphaned records",
                            "Check that extract_memories() iterates ecosystems properly",
                            "Verify MemoryExtractionTracking.ecosystem_id is set on creation",
                        ],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="memory.task_isolation",
                        status="pass",
                        message="Memory extraction tracking has proper ecosystem isolation",
                        details={"records_checked": "all"},
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="memory.task_isolation",
                    status="warn",
                    message=f"Could not verify memory task isolation: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_memory_type_system(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Verify the memory type system is properly configured and functioning.

        Checks:
        - Memory type registry loads without errors
        - Ecosystems have valid enabled_types configuration
        - Memory storage limits aren't being approached
        - Memory extraction tasks are running
        """
        results: List[CheckResult] = []

        try:
            # 1. Verify memory type registry loads
            try:
                from modules.memory import MEMORY_TYPE_REGISTRY, get_supported_memory_types

                registry = MEMORY_TYPE_REGISTRY
                supported_types = get_supported_memory_types()

                if not registry:
                    results.append(
                        CheckResult(
                            check_key="memory.type_registry",
                            status="fail",
                            message="Memory type registry is empty",
                            details={"registry_count": 0},
                            recommendations=[
                                "Check modules/memory/type_registry.py for errors",
                                "Verify MEMORY_TYPE_REGISTRY is populated",
                            ],
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key="memory.type_registry",
                            status="pass",
                            message=f"Memory type registry loaded with {len(registry)} types",
                            details={
                                "registry_types": list(registry.keys()),
                                "supported_types": supported_types,
                            },
                        )
                    )
            except ImportError as e:
                results.append(
                    CheckResult(
                        check_key="memory.type_registry",
                        status="warn",
                        message=f"Memory type registry module not available: {str(e)[:100]}",
                        details={"error": str(e)},
                        recommendations=[
                            "Ensure modules/memory/__init__.py exists",
                            "Check for import errors in type_registry.py",
                        ],
                    )
                )

            # 2. Check ecosystem memory configuration
            if ecosystem_id or scope == "platform":
                try:
                    from modules.cascading_config import CascadingConfigManager

                    config_mgr = CascadingConfigManager(self.db)

                    if scope == "ecosystem" and ecosystem_id:
                        ecosystems_to_check = [ecosystem_id]
                    else:
                        # Platform scope - check a sample of ecosystems
                        from modules.models import Ecosystem
                        ecosystems_to_check = [
                            e.id for e in self.db.query(Ecosystem.id).limit(5).all()
                        ]

                    config_issues = []
                    for eco_id in ecosystems_to_check:
                        try:
                            enabled_types = config_mgr.get_enabled_memory_types(eco_id)
                            if not enabled_types:
                                config_issues.append({
                                    "ecosystem_id": eco_id,
                                    "issue": "No memory types enabled",
                                })
                        except Exception as e:
                            config_issues.append({
                                "ecosystem_id": eco_id,
                                "issue": f"Config error: {str(e)[:50]}",
                            })

                    if config_issues:
                        results.append(
                            CheckResult(
                                check_key="memory.ecosystem_config",
                                status="warn",
                                message=f"{len(config_issues)} ecosystem(s) have memory config issues",
                                details={
                                    "issues": config_issues,
                                    "ecosystems_checked": len(ecosystems_to_check),
                                },
                                recommendations=[
                                    "Add memory.enabled_types to ecosystem YAML",
                                    "Check ecosystem settings cascade from admin",
                                ],
                            )
                        )
                    else:
                        results.append(
                            CheckResult(
                                check_key="memory.ecosystem_config",
                                status="pass",
                                message=f"Memory config valid for {len(ecosystems_to_check)} ecosystem(s)",
                                details={"ecosystems_checked": ecosystems_to_check},
                            )
                        )
                except Exception as e:
                    results.append(
                        CheckResult(
                            check_key="memory.ecosystem_config",
                            status="warn",
                            message=f"Could not verify ecosystem memory config: {str(e)[:100]}",
                            details={"error": str(e)},
                        )
                    )

            # 3. Check memory storage limits
            try:
                from sqlalchemy import func

                # Build filter for scope
                if scope == "ecosystem" and ecosystem_id:
                    eco_filter = AgentMemory.ecosystem_id == ecosystem_id
                else:
                    eco_filter = True

                # Count memories by ecosystem
                memory_counts = (
                    self.db.query(
                        AgentMemory.ecosystem_id,
                        func.count(AgentMemory.memory_id).label("count")
                    )
                    .filter(eco_filter)
                    .group_by(AgentMemory.ecosystem_id)
                    .all()
                )

                # Default limit from memory_types.yaml
                default_limit = 1000  # max_memories_per_entity

                approaching_limit = []
                for eco_id, count in memory_counts:
                    if count > default_limit * 0.8:  # 80% threshold
                        approaching_limit.append({
                            "ecosystem_id": eco_id,
                            "memory_count": count,
                            "limit": default_limit,
                            "usage_percent": round(count / default_limit * 100, 1),
                        })

                if approaching_limit:
                    results.append(
                        CheckResult(
                            check_key="memory.storage_limits",
                            status="warn",
                            message=f"{len(approaching_limit)} ecosystem(s) approaching memory storage limits",
                            details={
                                "ecosystems_near_limit": approaching_limit,
                                "default_limit": default_limit,
                            },
                            recommendations=[
                                "Run memory consolidation to reduce duplicates",
                                "Review memory decay and pruning settings",
                                "Consider increasing limits for high-activity ecosystems",
                            ],
                        )
                    )
                else:
                    total_memories = sum(c for _, c in memory_counts)
                    results.append(
                        CheckResult(
                            check_key="memory.storage_limits",
                            status="pass",
                            message=f"Memory storage healthy ({total_memories} total memories across {len(memory_counts)} ecosystems)",
                            details={
                                "total_memories": total_memories,
                                "ecosystem_count": len(memory_counts),
                            },
                        )
                    )
            except Exception as e:
                results.append(
                    CheckResult(
                        check_key="memory.storage_limits",
                        status="warn",
                        message=f"Could not verify memory storage limits: {str(e)[:100]}",
                        details={"error": str(e)},
                    )
                )

                bad_memory_sources = (
                    self.db.query(func.count(AgentMemory.id))
                    .join(Message, Message.id == AgentMemory.source_message_id)
                    .filter(eco_filter)
                    .filter(
                        (Message.role == "system")
                        | (Message.sender_type == "system")
                        | (Message.content.ilike("[ERROR]%"))
                        | (Message.content.ilike("%Response contract:%"))
                        | (Message.content.ilike("%Available tools%"))
                    )
                    .scalar()
                    or 0
                )
                if bad_memory_sources:
                    results.append(
                        CheckResult(
                            check_key="memory.source_provenance",
                            status="warn",
                            message=f"{bad_memory_sources} memory item(s) are sourced from non-evidence messages",
                            details={"bad_source_count": bad_memory_sources},
                            recommendations=[
                                "Re-run memory extraction after filtering system/task/error messages",
                                "Review source_message_id provenance for affected memories",
                            ],
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key="memory.source_provenance",
                            status="pass",
                            message="Memory source provenance is clean",
                        )
                    )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="memory.type_system",
                    status="warn",
                    message=f"Memory type system check failed: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_ontology_schema(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Verify ontology schema configuration for ecosystems with ontology enabled.

        Checks:
        - Ecosystems with ontology.enabled=true have an active ontology version
        - Active ontology has valid schema_json structure
        """
        results: List[CheckResult] = []

        try:
            # Find ecosystems with ontology enabled
            if scope == "ecosystem" and ecosystem_id:
                ecosystems = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).all()
            else:
                ecosystems = self.db.query(Ecosystem).all()

            ontology_enabled = []
            missing_schema = []
            invalid_schema = []

            for eco in ecosystems:
                settings = eco.settings or {}
                if not settings.get("ontology", {}).get("enabled", False):
                    continue

                ontology_enabled.append(eco.id)

                # Check for active ontology version
                active_version = (
                    self.db.query(OntologyVersion)
                    .filter(
                        OntologyVersion.ecosystem_id == eco.id,
                        OntologyVersion.is_active == True,  # noqa: E712
                    )
                    .first()
                )

                if not active_version:
                    missing_schema.append({
                        "ecosystem_id": eco.id,
                        "ecosystem_slug": eco.slug,
                        "issue": "No active ontology version",
                    })
                    continue

                # Validate schema_json structure
                schema = active_version.schema_json or {}
                if not schema.get("entity_types") and not schema.get("relationship_types"):
                    invalid_schema.append({
                        "ecosystem_id": eco.id,
                        "ecosystem_slug": eco.slug,
                        "version_id": active_version.id,
                        "version": active_version.version,
                        "issue": "Empty schema (no entity_types or relationship_types)",
                    })

            if not ontology_enabled:
                results.append(
                    CheckResult(
                        check_key="ontology.schema.enabled",
                        status="pass",
                        message="No ecosystems have ontology enabled",
                        details={"ecosystems_checked": len(ecosystems)},
                    )
                )
                return results

            if missing_schema or invalid_schema:
                results.append(
                    CheckResult(
                        check_key="ontology.schema.validation",
                        status="fail" if missing_schema else "warn",
                        message=f"Ontology schema issues: {len(missing_schema)} missing, {len(invalid_schema)} invalid",
                        details={
                            "ecosystems_with_ontology": len(ontology_enabled),
                            "missing_schema": missing_schema,
                            "invalid_schema": invalid_schema,
                        },
                        recommendations=[
                            "Create an active ontology version for affected ecosystems",
                            "Use OntologyService.initialize_ontology() to create from template",
                            "Verify schema_json contains entity_types and relationship_types",
                        ],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="ontology.schema.validation",
                        status="pass",
                        message=f"Ontology schema valid for {len(ontology_enabled)} ecosystem(s)",
                        details={"ecosystems_with_ontology": ontology_enabled},
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="ontology.schema",
                    status="warn",
                    message=f"Could not verify ontology schema: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_ontology_extraction_health(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Check health of ontology extraction processes.

        Checks:
        - Recent extractions not stuck in 'running' state
        - High failure rates
        - Extraction activity for enabled ecosystems
        """
        results: List[CheckResult] = []

        try:
            from sqlalchemy import func

            # Build scope filter
            if scope == "ecosystem" and ecosystem_id:
                eco_filter = OntologyExtractionLog.ecosystem_id == ecosystem_id
            else:
                eco_filter = True

            # Check for stuck extractions (running for >30 minutes)
            thirty_minutes_ago = utcnow() - timedelta(minutes=30)
            stuck_extractions = (
                self.db.query(OntologyExtractionLog)
                .filter(
                    eco_filter,
                    OntologyExtractionLog.status == "running",
                    OntologyExtractionLog.started_at < thirty_minutes_ago,
                )
                .all()
            )

            if stuck_extractions:
                results.append(
                    CheckResult(
                        check_key="ontology.extraction.stuck",
                        status="warn",
                        message=f"{len(stuck_extractions)} ontology extraction(s) stuck in running state",
                        details={
                            "stuck_extractions": [
                                {
                                    "id": e.id,
                                    "ecosystem_id": e.ecosystem_id,
                                    "trigger_type": e.trigger_type,
                                    "started_at": e.started_at.isoformat() if e.started_at else None,
                                }
                                for e in stuck_extractions[:10]
                            ],
                        },
                        recommendations=[
                            "Review extraction logs for errors",
                            "Consider marking stuck extractions as failed",
                            "Check LLM provider health if extractions are timing out",
                        ],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="ontology.extraction.stuck",
                        status="pass",
                        message="No stuck ontology extractions",
                        details={},
                    )
                )

            # Check recent failure rate (last 24 hours)
            twenty_four_hours_ago = utcnow() - timedelta(hours=24)
            recent_extractions = (
                self.db.query(
                    OntologyExtractionLog.status,
                    func.count(OntologyExtractionLog.id).label("count"),
                )
                .filter(
                    eco_filter,
                    OntologyExtractionLog.started_at >= twenty_four_hours_ago,
                )
                .group_by(OntologyExtractionLog.status)
                .all()
            )

            status_counts = {status: count for status, count in recent_extractions}
            total = sum(status_counts.values())
            failed = status_counts.get("failed", 0) + status_counts.get("error", 0)

            if total > 0:
                failure_rate = failed / total
                if failure_rate > 0.5:
                    results.append(
                        CheckResult(
                            check_key="ontology.extraction.failure_rate",
                            status="fail" if failure_rate > 0.8 else "warn",
                            message=f"High ontology extraction failure rate: {failure_rate:.1%}",
                            details={
                                "total_24h": total,
                                "failed_24h": failed,
                                "failure_rate": round(failure_rate, 3),
                                "status_breakdown": status_counts,
                            },
                            recommendations=[
                                "Check LLM provider configuration and API key validity",
                                "Review extraction logs for common error patterns",
                                "Verify source text quality for extractions",
                            ],
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key="ontology.extraction.failure_rate",
                            status="pass",
                            message=f"Ontology extraction health OK ({total} extractions, {failure_rate:.1%} failure rate)",
                            details={
                                "total_24h": total,
                                "failed_24h": failed,
                                "failure_rate": round(failure_rate, 3),
                            },
                        )
                    )
            else:
                # No extractions in 24h - check if any ecosystems have ontology enabled
                enabled_count = (
                    self.db.query(func.count(Ecosystem.id))
                    .filter(Ecosystem.settings.op("->")("ontology").op("->>")("enabled") == "true")
                    .scalar()
                ) or 0

                if enabled_count > 0:
                    # Bootstrap-class signal: "no extractions in the last 24h"
                    # is the expected state on a fresh seed (no agent has
                    # run yet to trigger an extraction). Emit as ``info`` so
                    # the seed step's final integrity gate ignores it. A
                    # genuinely-stuck extraction subsystem is caught by the
                    # 24h-failure-rate branch above this one, which stays at
                    # ``warn``.
                    results.append(
                        CheckResult(
                            check_key="ontology.extraction.activity",
                            status="info",
                            message=(
                                f"No ontology extractions in 24h but {enabled_count} ecosystem(s) "
                                "have ontology enabled (expected on a fresh seed; agents bootstrap "
                                "extractions on first run)"
                            ),
                            details={
                                "ecosystems_with_ontology": enabled_count,
                                "extractions_24h": 0,
                                "bootstrap_signals": 1,
                                "operational_signals": 0,
                            },
                            recommendations=[
                                "Verify ontology extraction jobs are scheduled",
                                "Check if trigger events are occurring",
                            ],
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            check_key="ontology.extraction.activity",
                            status="pass",
                            message="No ontology extractions (ontology not enabled for any ecosystem)",
                            details={},
                        )
                    )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="ontology.extraction",
                    status="warn",
                    message=f"Could not check ontology extraction health: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_ontology_data_quality(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Check ontology data quality metrics.

        Checks:
        - High proportion of unverified entities
        - Low confidence entities
        - Orphaned entities (no relationships)
        - Stale data (entities not updated recently)
        """
        results: List[CheckResult] = []

        try:
            from sqlalchemy import func

            # Build scope filter
            if scope == "ecosystem" and ecosystem_id:
                eco_filter = OntologyEntity.ecosystem_id == ecosystem_id
                rel_eco_filter = OntologyRelationship.ecosystem_id == ecosystem_id
            else:
                eco_filter = True
                rel_eco_filter = True

            # Count total active entities
            total_entities = (
                self.db.query(func.count(OntologyEntity.id))
                .filter(
                    eco_filter,
                    OntologyEntity.archived_at == None,  # noqa: E711
                    OntologyEntity.valid_to == None,  # noqa: E711
                )
                .scalar()
            ) or 0

            if total_entities == 0:
                results.append(
                    CheckResult(
                        check_key="ontology.data_quality",
                        status="pass",
                        message="No ontology entities to check",
                        details={"total_entities": 0},
                    )
                )
                return results

            # Count unverified entities
            unverified_count = (
                self.db.query(func.count(OntologyEntity.id))
                .filter(
                    eco_filter,
                    OntologyEntity.archived_at == None,  # noqa: E711
                    OntologyEntity.valid_to == None,  # noqa: E711
                    OntologyEntity.is_verified == False,  # noqa: E712
                )
                .scalar()
            ) or 0

            unverified_rate = unverified_count / total_entities if total_entities > 0 else 0

            # Count low confidence entities (confidence < 0.5)
            low_confidence_count = (
                self.db.query(func.count(OntologyEntity.id))
                .filter(
                    eco_filter,
                    OntologyEntity.archived_at == None,  # noqa: E711
                    OntologyEntity.valid_to == None,  # noqa: E711
                    OntologyEntity.confidence < 0.5,
                )
                .scalar()
            ) or 0

            low_confidence_rate = low_confidence_count / total_entities if total_entities > 0 else 0

            # Count total relationships
            total_relationships = (
                self.db.query(func.count(OntologyRelationship.id))
                .filter(
                    rel_eco_filter,
                    OntologyRelationship.valid_to == None,  # noqa: E711
                )
                .scalar()
            ) or 0

            bad_context_count = (
                self.db.query(func.count(OntologyEntity.id))
                .filter(
                    eco_filter,
                    OntologyEntity.archived_at == None,  # noqa: E711
                    OntologyEntity.valid_to == None,  # noqa: E711
                    (
                        (OntologyEntity.source_context == None)  # noqa: E711
                        | (OntologyEntity.source_context.ilike("[ERROR]%"))
                        | (OntologyEntity.source_context.ilike("%Response contract:%"))
                        | (OntologyEntity.source_context.ilike("%Available tools%"))
                    ),
                )
                .scalar()
            ) or 0

            # Build quality assessment
            quality_issues = []

            if unverified_rate > 0.9:
                quality_issues.append(f"{unverified_rate:.0%} of entities are unverified")

            if low_confidence_rate > 0.3:
                quality_issues.append(f"{low_confidence_rate:.0%} of entities have low confidence (<0.5)")

            if total_entities > 10 and total_relationships == 0:
                quality_issues.append("No relationships defined between entities")

            results.append(
                CheckResult(
                    check_key="ontology.source_provenance",
                    status="warn" if bad_context_count else "pass",
                    message=(
                        f"{bad_context_count} ontology entities lack grounded source context"
                        if bad_context_count
                        else "Ontology source provenance is clean"
                    ),
                    details={"bad_context_count": bad_context_count},
                    recommendations=[
                        "Re-run ontology extraction after filtering system/task/error messages",
                        "Review source_context on affected entities before exposing them as launch evidence",
                    ] if bad_context_count else [],
                )
            )

            if quality_issues:
                results.append(
                    CheckResult(
                        check_key="ontology.data_quality",
                        status="warn",
                        message=f"Ontology data quality concerns: {len(quality_issues)} issue(s)",
                        details={
                            "total_entities": total_entities,
                            "total_relationships": total_relationships,
                            "unverified_count": unverified_count,
                            "unverified_rate": round(unverified_rate, 3),
                            "low_confidence_count": low_confidence_count,
                            "low_confidence_rate": round(low_confidence_rate, 3),
                            "issues": quality_issues,
                        },
                        recommendations=[
                            "Review and verify high-confidence entities first",
                            "Consider re-extracting low-confidence entities with better source context",
                            "Run relationship extraction to connect entities",
                            "Set up periodic entity verification workflows",
                        ],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="ontology.data_quality",
                        status="pass",
                        message=f"Ontology data quality OK ({total_entities} entities, {total_relationships} relationships)",
                        details={
                            "total_entities": total_entities,
                            "total_relationships": total_relationships,
                            "unverified_rate": round(unverified_rate, 3),
                            "low_confidence_rate": round(low_confidence_rate, 3),
                        },
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="ontology.data_quality",
                    status="warn",
                    message=f"Could not check ontology data quality: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_zombie_celery_tasks(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Detect Celery tasks stuck in 'running' state beyond their timeout.

        Zombie tasks consume worker slots and never complete, potentially
        blocking other work and causing silent failures.
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            # Check for tasks in STARTED/RUNNING state beyond reasonable timeout
            # We'll check the Celery result backend if available
            from modules.celery_app import celery_app
            from celery.result import AsyncResult

            # Query active tasks from inspect
            inspect = celery_app.control.inspect()
            active_tasks = inspect.active() or {}

            zombie_tasks = []
            zombie_threshold_seconds = 3600  # 1 hour - most tasks should complete faster

            for worker, tasks in active_tasks.items():
                for task in tasks:
                    # Check task runtime
                    time_start = task.get("time_start")
                    if time_start:
                        from datetime import datetime
                        try:
                            start_dt = datetime.fromtimestamp(time_start)
                            runtime_seconds = (datetime.now() - start_dt).total_seconds()

                            if runtime_seconds > zombie_threshold_seconds:
                                zombie_tasks.append({
                                    "task_id": task.get("id"),
                                    "task_name": task.get("name"),
                                    "worker": worker,
                                    "runtime_seconds": int(runtime_seconds),
                                    "runtime_human": f"{int(runtime_seconds // 3600)}h {int((runtime_seconds % 3600) // 60)}m",
                                })
                        except Exception:
                            pass

            if zombie_tasks:
                results.append(
                    CheckResult(
                        check_key="celery.zombie_tasks",
                        status="warn" if len(zombie_tasks) < 3 else "fail",
                        message=f"Found {len(zombie_tasks)} potential zombie task(s) running >1 hour",
                        details={
                            "zombie_tasks": zombie_tasks[:10],
                            "threshold_seconds": zombie_threshold_seconds,
                        },
                        recommendations=[
                            "Review tasks to determine if they're legitimately long-running",
                            "Consider revoking stuck tasks: celery.control.revoke(task_id, terminate=True)",
                            "Check for infinite loops or blocking I/O in task code",
                            "Review worker logs for error patterns",
                        ],
                    )
                )
            else:
                total_active = sum(len(tasks) for tasks in active_tasks.values())
                results.append(
                    CheckResult(
                        check_key="celery.zombie_tasks",
                        status="pass",
                        message=f"No zombie tasks detected ({total_active} active tasks within normal runtime)",
                        details={
                            "active_tasks": total_active,
                            "workers_checked": len(active_tasks),
                        },
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="celery.zombie_tasks",
                    status="warn",
                    message=f"Could not check for zombie tasks: {str(e)[:100]}",
                    details={"error": str(e)},
                    recommendations=["Ensure Celery workers are running and inspect API is accessible"],
                )
            )

        return results

    def _check_pending_task_queue(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Detect tasks stuck in PENDING state that are not being picked up by workers.

        This catches a critical failure mode where tasks enter the queue but
        workers are not processing them, leading to silent feature failures.
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from modules.models import Task

            # Check for tasks in PENDING state
            pending_tasks = (
                self.db.query(Task)
                .filter(Task.status == "pending")
                .all()
            )

            pending_count = len(pending_tasks)

            # Check how old the oldest pending task is
            oldest_pending = None
            pending_age_minutes = 0
            if pending_tasks:
                oldest = min(pending_tasks, key=lambda t: t.created_at or utcnow())
                oldest_pending = oldest.created_at
                if oldest_pending:
                    pending_age_minutes = (utcnow() - oldest_pending).total_seconds() / 60

            # Thresholds
            WARNING_QUEUE_DEPTH = 20
            CRITICAL_QUEUE_DEPTH = 50
            WARNING_AGE_MINUTES = 10
            CRITICAL_AGE_MINUTES = 30

            # Determine status
            if pending_count >= CRITICAL_QUEUE_DEPTH or pending_age_minutes >= CRITICAL_AGE_MINUTES:
                status = "fail"
                message = f"CRITICAL: {pending_count} tasks stuck in PENDING"
                if pending_age_minutes >= CRITICAL_AGE_MINUTES:
                    message += f" (oldest: {int(pending_age_minutes)}min)"
            elif pending_count >= WARNING_QUEUE_DEPTH or pending_age_minutes >= WARNING_AGE_MINUTES:
                status = "warn"
                message = f"{pending_count} tasks in PENDING queue"
                if pending_age_minutes >= WARNING_AGE_MINUTES:
                    message += f" (oldest: {int(pending_age_minutes)}min)"
            else:
                status = "pass"
                message = f"Task queue healthy ({pending_count} pending)"

            # Group by task type for details
            task_types = {}
            for t in pending_tasks:
                task_type = getattr(t, 'task_type', 'unknown') or 'unknown'
                task_types[task_type] = task_types.get(task_type, 0) + 1

            results.append(
                CheckResult(
                    check_key="celery.pending_queue",
                    status=status,
                    message=message,
                    details={
                        "pending_count": pending_count,
                        "oldest_pending_minutes": int(pending_age_minutes),
                        "by_task_type": task_types,
                        "thresholds": {
                            "warning_depth": WARNING_QUEUE_DEPTH,
                            "critical_depth": CRITICAL_QUEUE_DEPTH,
                            "warning_age_minutes": WARNING_AGE_MINUTES,
                            "critical_age_minutes": CRITICAL_AGE_MINUTES,
                        },
                    },
                    recommendations=[
                        "Check Celery worker containers are running: docker compose ps worker",
                        "Check worker logs: docker compose logs --tail 100 worker",
                        "Verify Redis broker connectivity",
                        "Check if workers are stuck on a blocking task",
                    ] if status != "pass" else [],
                )
            )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="celery.pending_queue",
                    status="warn",
                    message=f"Could not check pending task queue: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_task_throughput(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Verify tasks are being processed at an acceptable rate.

        Detects situations where:
        - Workers are running but not completing tasks
        - Task completion rate has dropped significantly
        - No tasks have completed recently despite pending work
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from modules.models import Task
            from sqlalchemy import func

            # Get task completion stats for the last hour
            one_hour_ago = utcnow() - timedelta(hours=1)

            # Count completed tasks in last hour
            completed_last_hour = (
                self.db.query(func.count(Task.id))
                .filter(Task.status == "completed")
                .filter(Task.updated_at >= one_hour_ago)
                .scalar() or 0
            )

            # Count pending tasks
            pending_count = (
                self.db.query(func.count(Task.id))
                .filter(Task.status == "pending")
                .scalar() or 0
            )

            # Get most recent task completion
            most_recent = (
                self.db.query(Task)
                .filter(Task.status == "completed")
                .order_by(Task.updated_at.desc())
                .first()
            )

            minutes_since_completion = None
            if most_recent and most_recent.updated_at:
                minutes_since_completion = (utcnow() - most_recent.updated_at).total_seconds() / 60

            # Determine status
            # If there are pending tasks but no completions in 30+ minutes, that's bad
            if pending_count > 10 and (minutes_since_completion is None or minutes_since_completion > 30):
                status = "fail"
                message = f"Task processing stalled: {pending_count} pending, no completions in {int(minutes_since_completion or 999)}min"
            elif pending_count > 5 and completed_last_hour == 0:
                status = "warn"
                message = f"Low throughput: {pending_count} pending, 0 completed in last hour"
            elif pending_count > 0 and minutes_since_completion and minutes_since_completion > 15:
                status = "warn"
                message = f"Slow processing: {pending_count} pending, last completion {int(minutes_since_completion)}min ago"
            else:
                status = "pass"
                message = f"Task throughput OK: {completed_last_hour}/hr completed, {pending_count} pending"

            results.append(
                CheckResult(
                    check_key="celery.task_throughput",
                    status=status,
                    message=message,
                    details={
                        "completed_last_hour": completed_last_hour,
                        "pending_count": pending_count,
                        "minutes_since_last_completion": int(minutes_since_completion) if minutes_since_completion else None,
                        "throughput_per_hour": completed_last_hour,
                    },
                    recommendations=[
                        "Check Celery worker status and logs",
                        "Verify workers are not blocked on external services",
                        "Review task queue for stuck or failing tasks",
                    ] if status != "pass" else [],
                )
            )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="celery.task_throughput",
                    status="warn",
                    message=f"Could not check task throughput: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_task_over_execution(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Detect tasks that are executing more frequently than their schedule allows.

        This catches bugs where:
        - next_run isn't being updated after execution
        - Tasks re-execute every minute instead of their actual schedule
        - Schedule parsing failures cause immediate re-execution
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from modules.models import Task
            from sqlalchemy import func

            now = utcnow()
            one_hour_ago = now - timedelta(hours=1)

            # Find recurring tasks (those with a schedule)
            recurring_tasks = (
                self.db.query(Task)
                .filter(Task.schedule.isnot(None))
                .filter(Task.schedule != "")
                .filter(Task.status == "scheduled")
                .all()
            )

            over_executing_tasks = []
            stale_next_run_tasks = []

            for task in recurring_tasks:
                # Check 1: next_run is in the past but task is still scheduled
                if task.next_run and task.next_run < now:
                    minutes_stale = (now - task.next_run).total_seconds() / 60
                    if minutes_stale > 5:  # More than 5 minutes stale
                        stale_next_run_tasks.append({
                            "task_id": str(task.task_id),
                            "description": (task.description or "")[:50],
                            "schedule": task.schedule,
                            "next_run": task.next_run.isoformat() if task.next_run else None,
                            "minutes_stale": int(minutes_stale),
                        })

                # Check 2: Estimate expected vs actual runs based on schedule
                if task.last_run and task.schedule:
                    # Count how many times this task has run in the last hour
                    # by looking at execution records or timestamps
                    # For now, use a heuristic based on schedule
                    expected_per_hour = self._estimate_runs_per_hour(task.schedule)

                    # If task ran recently but next_run is way in the past,
                    # it's likely over-executing
                    if task.next_run and task.last_run:
                        time_since_last = (now - task.last_run).total_seconds() / 60
                        if time_since_last < 5 and (now - task.next_run).total_seconds() / 60 > 10:
                            over_executing_tasks.append({
                                "task_id": str(task.task_id),
                                "description": (task.description or "")[:50],
                                "schedule": task.schedule,
                                "expected_runs_per_hour": expected_per_hour,
                                "last_run_mins_ago": int(time_since_last),
                                "next_run_mins_stale": int((now - task.next_run).total_seconds() / 60),
                            })

            # Build result
            if over_executing_tasks:
                status = "fail"
                message = f"{len(over_executing_tasks)} task(s) appear to be over-executing (next_run not updating)"
                recommendations = [
                    "Check _compute_next_run logic in UnifiedTaskScheduler",
                    "Verify task schedule format is valid",
                    "Review task execution logs for errors during next_run update",
                    f"Affected tasks: {', '.join(t['description'] for t in over_executing_tasks[:3])}",
                ]
            elif stale_next_run_tasks:
                status = "warn"
                message = f"{len(stale_next_run_tasks)} task(s) have stale next_run (>5 min past due)"
                recommendations = [
                    "Tasks may not be getting picked up by check_and_execute_due_tasks",
                    "Check Celery beat schedule is running",
                    "Verify task status is 'scheduled' not 'queued' or 'running'",
                ]
            else:
                status = "pass"
                message = f"Task scheduling healthy ({len(recurring_tasks)} recurring tasks checked)"
                recommendations = []

            results.append(
                CheckResult(
                    check_key="tasks.over_execution",
                    status=status,
                    message=message,
                    details={
                        "recurring_tasks_checked": len(recurring_tasks),
                        "over_executing_count": len(over_executing_tasks),
                        "stale_next_run_count": len(stale_next_run_tasks),
                        "over_executing_tasks": over_executing_tasks[:5],  # Limit details
                        "stale_tasks": stale_next_run_tasks[:5],
                    },
                    recommendations=recommendations,
                )
            )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="tasks.over_execution",
                    status="warn",
                    message=f"Could not check task over-execution: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_scheduled_runner_health(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Detect `job_schedule_runner` tasks that have never run or are
        chronically deferred. Each ecosystem gets a runner on seed; if
        any runner has last_run=None hours after creation, no scheduled
        agent work is being fanned out for that ecosystem.

        Observed pattern (2026-05-17): a transient
        `ecosystem.llm_provider_health` blip during seed marked several
        ecosystems degraded; runners deferred indefinitely and never
        produced any `job_scheduled_work` tasks. PR added
        job_schedule_runner to RECOVERY_ESSENTIAL_TASK_TYPES so the
        dispatcher bypasses the ecosystem-degraded gate (the dispatcher
        only creates Task rows; per-task execution stays gated). This
        check is the operator-visible signal that the contract holds.
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from modules.models import Task

            now = utcnow()
            runners = (
                self.db.query(Task)
                .filter(Task.task_type == "job_schedule_runner")
                .filter(Task.status.in_(["scheduled", "queued", "running"]))
                .all()
            )

            never_ran: List[Dict[str, Any]] = []
            chronically_deferred: List[Dict[str, Any]] = []
            for t in runners:
                age_minutes = None
                if t.created_at:
                    created = t.created_at
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                    age_minutes = int((now - created).total_seconds() / 60)

                err = (t.error or "").lower()
                deferred_marker = "deferred:" in err or "ecosystem_degraded" in err

                if t.last_run is None and age_minutes is not None and age_minutes > 30:
                    never_ran.append({
                        "task_id": str(t.task_id),
                        "ecosystem_id": t.ecosystem_id,
                        "age_minutes": age_minutes,
                        "last_error": (t.error or "")[:200],
                    })
                elif deferred_marker and age_minutes is not None and age_minutes > 30:
                    chronically_deferred.append({
                        "task_id": str(t.task_id),
                        "ecosystem_id": t.ecosystem_id,
                        "age_minutes": age_minutes,
                        "last_run": t.last_run.isoformat() if t.last_run else None,
                        "last_error": (t.error or "")[:200],
                    })

            if never_ran:
                results.append(CheckResult(
                    check_key="tasks.scheduled_runner_health",
                    status="fail",
                    message=(
                        f"{len(never_ran)} job_schedule_runner task(s) have never executed "
                        f"despite being scheduled >30min ago — affected ecosystems will produce "
                        f"zero scheduled work"
                    ),
                    details={
                        "never_ran": never_ran[:10],
                        "total_runners": len(runners),
                    },
                    recommendations=[
                        "Inspect each runner's `last_error` (commonly 'Deferred: launch_convergence_summarize' or 'Deferred: ecosystem_degraded')",
                        "Verify job_schedule_runner maps to work kind `infra` in task_type_to_work_kind "
                        "(modules/launch/convergence_policy.py) so launch convergence does not defer it",
                        "Verify job_schedule_runner is listed in RECOVERY_ESSENTIAL_TASK_TYPES "
                        "(modules/tasks/scheduled_tasks.py)",
                        "Check the underlying degradation cause (DegradationState rows for the ecosystem) "
                        "— if the trigger threshold has truly recovered, the row should be marked 'recovered'",
                    ],
                ))
            elif chronically_deferred:
                results.append(CheckResult(
                    check_key="tasks.scheduled_runner_health",
                    status="warn",
                    message=(
                        f"{len(chronically_deferred)} job_schedule_runner task(s) have been deferred "
                        f"for >30min — agents in those ecosystems may not be receiving fresh work"
                    ),
                    details={
                        "chronically_deferred": chronically_deferred[:10],
                        "total_runners": len(runners),
                    },
                    recommendations=[
                        "Inspect each runner's `last_error`",
                        "Check live degradation state per affected ecosystem",
                    ],
                ))
            else:
                results.append(CheckResult(
                    check_key="tasks.scheduled_runner_health",
                    status="pass",
                    message=f"All {len(runners)} job_schedule_runner task(s) are healthy",
                ))

        except Exception as e:
            results.append(CheckResult(
                check_key="tasks.scheduled_runner_health",
                status="warn",
                message=f"Could not evaluate scheduled runner health: {str(e)[:120]}",
                details={"error": str(e)},
            ))

        return results

    def _check_budgets_forecast_within_caps(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """Phase 1.5: surface ecosystems on track to blow their daily cap.

        For each enabled budget, computes a simple end-of-day spend
        projection (current spent / fraction of day elapsed). If the
        projection exceeds the daily limit AND a minimum amount has
        already been spent (to avoid noise from early-morning blips),
        flag as WARN. If the budget is already halted, flag as FAIL.

        Lives alongside the other tasks.* + budgets.* checks so
        operators see governance health in one place
        (`integrity_summary` panel).
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from decimal import Decimal
            from modules.models import Ecosystem
            from modules.services.budget_enforcement_service import BudgetEnforcementService

            svc = BudgetEnforcementService(self.db)
            ecosystems = self.db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

            halted: List[Dict[str, Any]] = []
            forecast_exceed: List[Dict[str, Any]] = []
            healthy_count = 0

            for eco in ecosystems:
                try:
                    snap = svc.get_ecosystem_spend_today(eco.id)
                except Exception as e:
                    logger.debug(
                        "Could not snapshot budget for ecosystem %s: %s",
                        eco.id, e,
                    )
                    continue

                if not snap.enabled:
                    continue

                if snap.is_halted:
                    halted.append({
                        "ecosystem_id": eco.id,
                        "slug": eco.slug,
                        "daily_spent_usd": float(snap.daily_spent_usd),
                        "daily_limit_usd": float(snap.daily_limit_usd or 0),
                        "halt_reason": snap.halt_reason,
                    })
                    continue

                # Only flag forecast issues when we have meaningful spend
                # data — at least 5% of daily cap or $0.50, whichever is less
                min_threshold = min(
                    Decimal("0.50"),
                    (snap.daily_limit_usd or Decimal("0")) * Decimal("0.05"),
                )
                if (
                    snap.projected_will_exceed_daily
                    and snap.daily_spent_usd >= min_threshold
                ):
                    forecast_exceed.append({
                        "ecosystem_id": eco.id,
                        "slug": eco.slug,
                        "daily_spent_usd": float(snap.daily_spent_usd),
                        "daily_limit_usd": float(snap.daily_limit_usd or 0),
                        "reserved_usd": float(snap.reserved_usd),
                        "projected_eod_usd": float(snap.projected_eod_spend_usd),
                        "daily_pct_used": round(snap.daily_pct_used, 1),
                    })
                else:
                    healthy_count += 1

            if halted:
                results.append(CheckResult(
                    check_key="budgets.forecast_within_caps",
                    status="fail",
                    message=(
                        f"{len(halted)} ecosystem(s) currently halted by "
                        f"budget enforcement — agents in those tenants "
                        f"cannot make API calls until budget resets or "
                        f"caps are raised"
                    ),
                    details={
                        "halted": halted[:10],
                        "forecast_exceed": forecast_exceed[:10],
                        "healthy_count": healthy_count,
                    },
                    recommendations=[
                        "For each halted ecosystem, decide whether to raise the cap "
                        "(operator action) or wait for the daily/monthly reset",
                        "If halt is unexpected, investigate the spend trail in "
                        "EcosystemBudgetPeriod history",
                        "Check for runaway agents in the affected ecosystems "
                        "(unusually high cost_velocity_recent_spend_usd metric)",
                    ],
                ))
            elif forecast_exceed:
                results.append(CheckResult(
                    check_key="budgets.forecast_within_caps",
                    status="warn",
                    message=(
                        f"{len(forecast_exceed)} ecosystem(s) projected to "
                        f"exceed daily cap before EOD at current burn rate"
                    ),
                    details={
                        "forecast_exceed": forecast_exceed[:10],
                        "healthy_count": healthy_count,
                    },
                    recommendations=[
                        "Watch the affected ecosystems' cost_velocity_anomaly metric — "
                        "if it trips, the threshold monitor will auto-pause autonomous tasks",
                        "Consider raising the daily cap if the burn is legitimate "
                        "(operator action via EcosystemBudget API)",
                        "Otherwise wait for the autonomous-task pause to kick in",
                    ],
                ))
            else:
                results.append(CheckResult(
                    check_key="budgets.forecast_within_caps",
                    status="pass",
                    message=f"All {healthy_count} enabled budget(s) within daily caps at current burn rate",
                ))

        except Exception as e:
            results.append(CheckResult(
                check_key="budgets.forecast_within_caps",
                status="warn",
                message=f"Could not evaluate budget forecast: {str(e)[:120]}",
                details={"error": str(e)},
            ))

        return results

    def _estimate_runs_per_hour(self, schedule: str) -> float:
        """Estimate how many times a task should run per hour based on schedule."""
        if not schedule:
            return 0

        s = schedule.strip().lower()

        # Handle interval format
        import re
        m = re.match(r"^interval:(\d+)\s*([smhdw]?)$", s)
        if m:
            value = int(m.group(1))
            unit = m.group(2) or "s"
            seconds = value * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}.get(unit, 1)
            return 3600 / seconds if seconds > 0 else 0

        # Handle cron format
        if s.startswith("cron:"):
            s = s.split(":", 1)[1].strip()

        parts = s.split()
        if len(parts) >= 5:
            minute = parts[0]
            if minute.startswith("*/"):
                try:
                    interval_min = int(minute[2:])
                    return 60 / interval_min
                except ValueError:
                    pass
            elif minute == "*":
                return 60  # Every minute
            elif minute.isdigit():
                return 1  # Once per hour

        # Default: assume daily
        return 1 / 24

    def _check_memory_system_health(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Verify the memory system is functional and memories are being saved.

        Detects situations where:
        - Memory saves are silently failing
        - Embedding generation is broken
        - Memory count is zero despite agent activity
        """
        results: List[CheckResult] = []

        try:
            from modules.models import AgentMemory, Agent, Conversation, Message
            from sqlalchemy import func

            # Build ecosystem filter
            if scope == "ecosystem" and ecosystem_id:
                eco_filter = AgentMemory.ecosystem_id == ecosystem_id
                agent_eco_filter = Agent.ecosystem_id == ecosystem_id
            else:
                eco_filter = True
                agent_eco_filter = True

            # Count memories.
            #
            # When the integrity service runs under a tenant-scoped session
            # (laborforge_app without X-Ecosystem-ID context), the RLS
            # policies on agent_memories filter every row out and the count
            # returns 0 even when memories exist. That produced a
            # false-positive warning "No memories saved despite 708
            # messages in 24h" on a platform with 31 memories.
            #
            # For platform-scope checks, use AdminSessionLocal (BYPASSRLS)
            # so the count reflects reality across tenants. For
            # ecosystem-scope checks, self.db is already tenant-scoped
            # correctly.
            if scope == "platform":
                from modules.database import AdminSessionLocal
                admin_db = AdminSessionLocal()
                try:
                    memory_count = (
                        admin_db.query(func.count(AgentMemory.id))
                        .scalar() or 0
                    )
                finally:
                    admin_db.close()
            else:
                memory_count = (
                    self.db.query(func.count(AgentMemory.id))
                    .filter(eco_filter)
                    .scalar() or 0
                )

            # Count agent activity (conversations with messages)
            active_agents = (
                self.db.query(func.count(func.distinct(Conversation.agent_id)))
                .join(Message, Message.conversation_id == Conversation.id)
                .filter(Conversation.agent_id.isnot(None))
                .scalar() or 0
            )

            # Count recent messages (last 24h)
            one_day_ago = utcnow() - timedelta(days=1)
            recent_messages = (
                self.db.query(func.count(Message.id))
                .filter(Message.created_at >= one_day_ago)
                .scalar() or 0
            )

            # Determine status
            # If there's significant agent activity but zero memories, something is wrong
            if memory_count == 0 and recent_messages > 50:
                status = "warn"
                message = f"No memories saved despite {recent_messages} messages in 24h"
                recommendations = [
                    "Check save_agent_memory MCP tool for errors",
                    "Verify embedding provider is configured and working",
                    "Review agent prompts to ensure they're using memory tools",
                    "Check memory MCP server logs for errors",
                ]
            elif memory_count == 0 and active_agents > 0:
                status = "info"
                message = f"No memories saved yet ({active_agents} agents active)"
                recommendations = []
            else:
                status = "pass"
                message = f"Memory system OK: {memory_count} memories stored"
                recommendations = []

            results.append(
                CheckResult(
                    check_key="memory.system_health",
                    status=status,
                    message=message,
                    details={
                        "memory_count": memory_count,
                        "active_agents": active_agents,
                        "recent_messages_24h": recent_messages,
                    },
                    recommendations=recommendations,
                )
            )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="memory.system_health",
                    status="warn",
                    message=f"Could not check memory system health: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_memory_extraction_backlog(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Verify memory extraction tasks are being processed.

        Detects situations where:
        - Memory extraction task is not running (worker starvation)
        - Large backlog of pending extractions building up
        - Extractions stuck in 'extracting' state (zombies)
        """
        results: List[CheckResult] = []

        try:
            from modules.models import MemoryExtractionTracking
            from sqlalchemy import func

            # Build ecosystem filter
            if scope == "ecosystem" and ecosystem_id:
                eco_filter = MemoryExtractionTracking.ecosystem_id == ecosystem_id
            else:
                eco_filter = True

            # Count by status
            status_counts = dict(
                self.db.query(
                    MemoryExtractionTracking.extraction_status,
                    func.count(MemoryExtractionTracking.id)
                )
                .filter(eco_filter)
                .group_by(MemoryExtractionTracking.extraction_status)
                .all()
            )

            pending = status_counts.get("pending", 0)
            extracting = status_counts.get("extracting", 0)
            completed = status_counts.get("completed", 0)
            failed = status_counts.get("failed", 0)
            total = pending + extracting + completed + failed

            # Count pending records that are actually eligible for extraction
            # Memory extraction requires >= 3 messages, so records with fewer messages
            # are waiting for more conversation activity, not stuck
            eligible_pending = (
                self.db.query(func.count(MemoryExtractionTracking.id))
                .filter(eco_filter)
                .filter(MemoryExtractionTracking.extraction_status == "pending")
                .filter(MemoryExtractionTracking.messages_since_extraction >= 3)
                .scalar() or 0
            )

            # Check for recent completions (last 30 minutes)
            thirty_min_ago = utcnow() - timedelta(minutes=30)
            recent_completions = (
                self.db.query(func.count(MemoryExtractionTracking.id))
                .filter(eco_filter)
                .filter(MemoryExtractionTracking.extraction_status == "completed")
                .filter(MemoryExtractionTracking.last_extraction_at >= thirty_min_ago)
                .scalar() or 0
            )

            # Check for stuck 'extracting' records (>10 min old without update)
            ten_min_ago = utcnow() - timedelta(minutes=10)
            stuck_extracting = (
                self.db.query(func.count(MemoryExtractionTracking.id))
                .filter(eco_filter)
                .filter(MemoryExtractionTracking.extraction_status == "extracting")
                .filter(
                    (MemoryExtractionTracking.last_extraction_at == None) |
                    (MemoryExtractionTracking.last_extraction_at < ten_min_ago)
                )
                .scalar() or 0
            )

            # Determine status
            recommendations = []

            if eligible_pending > 50 and recent_completions == 0:
                # Large backlog of eligible records with no recent processing = starvation
                status = "fail"
                message = f"Memory extraction stalled: {eligible_pending} eligible pending, 0 completed in 30min (worker starvation)"
                recommendations = [
                    "Check if Celery workers are running and not blocked",
                    "Verify long-running tasks aren't monopolizing worker slots",
                    "Check if 'process_pending_memory_extractions' task is in beat schedule",
                    "Review worker logs for errors",
                ]
            elif stuck_extracting > 0:
                status = "warn"
                message = f"Memory extraction has {stuck_extracting} stuck record(s) in 'extracting' state"
                recommendations = [
                    "Reset stuck 'extracting' records to 'pending'",
                    "Check for worker crashes during extraction",
                ]
            elif eligible_pending > 100:
                status = "warn"
                message = f"Large memory extraction backlog: {eligible_pending} eligible pending (processing slowly)"
                recommendations = [
                    "Consider increasing worker concurrency",
                    "Review memory extraction batch size settings",
                ]
            elif eligible_pending > 20 and recent_completions == 0 and completed > 0:
                # Some have completed before but nothing recent
                status = "warn"
                message = f"Memory extraction slowed: {eligible_pending} eligible pending, no completions in 30min"
                recommendations = [
                    "Check Celery worker status",
                    "Review task queue for blocking tasks",
                ]
            else:
                status = "pass"
                message = f"Memory extraction OK: {eligible_pending} eligible pending, {completed} completed, {recent_completions} in last 30min"

            results.append(
                CheckResult(
                    check_key="memory.extraction_backlog",
                    status=status,
                    message=message,
                    details={
                        "pending": pending,
                        "eligible_pending": eligible_pending,
                        "pending_waiting_for_messages": pending - eligible_pending,
                        "extracting": extracting,
                        "completed": completed,
                        "failed": failed,
                        "total": total,
                        "recent_completions_30min": recent_completions,
                        "stuck_extracting": stuck_extracting,
                    },
                    recommendations=recommendations,
                )
            )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="memory.extraction_backlog",
                    status="warn",
                    message=f"Could not check memory extraction backlog: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_mcp_schema_freshness(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """
        Verify MCP tool schemas are up-to-date with server definitions.

        Stale tool schemas can cause validation errors when agents try
        to use tools with outdated input/output specifications.
        """
        results: List[CheckResult] = []

        try:
            from sqlalchemy import func

            # Check for tools that haven't been synced recently
            stale_threshold = timedelta(days=7)
            stale_cutoff = utcnow() - stale_threshold

            # Build server filter
            if scope == "ecosystem" and ecosystem_id:
                server_filter = MCPServerInstance.ecosystem_id == ecosystem_id
            else:
                server_filter = True

            # Find servers with stale tool sync
            stale_servers = (
                self.db.query(MCPServerInstance)
                .filter(server_filter)
                .filter(MCPServerInstance.enabled == True)
                .filter(
                    (MCPServerInstance.last_tool_sync == None) |  # noqa: E711
                    (MCPServerInstance.last_tool_sync < stale_cutoff)
                )
                .all()
            )

            if stale_servers:
                stale_details = [
                    {
                        "server_id": s.id,
                        "instance_name": s.instance_name,
                        "last_sync": s.last_tool_sync.isoformat() if s.last_tool_sync else "never",
                        "ecosystem_id": s.ecosystem_id,
                    }
                    for s in stale_servers[:10]
                ]

                results.append(
                    CheckResult(
                        check_key="mcp.tool_schema_freshness",
                        status="warn",
                        message=f"{len(stale_servers)} MCP server(s) have stale tool schemas (>7 days since sync)",
                        details={
                            "stale_server_count": len(stale_servers),
                            "stale_servers": stale_details,
                            "threshold_days": 7,
                        },
                        recommendations=[
                            "Trigger tool discovery for stale servers",
                            "Check if MCP servers are reachable",
                            "Review discover_tools_periodically task status",
                        ],
                    )
                )
            else:
                enabled_count = self.db.query(MCPServerInstance).filter(
                    server_filter, MCPServerInstance.enabled == True
                ).count()

                results.append(
                    CheckResult(
                        check_key="mcp.tool_schema_freshness",
                        status="pass",
                        message=f"All {enabled_count} enabled MCP server(s) have recent tool schemas",
                        details={"servers_checked": enabled_count},
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="mcp.tool_schema_freshness",
                    status="warn",
                    message=f"Could not verify MCP tool schema freshness: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    @staticmethod
    def _estimate_beat_interval(schedule) -> "Optional[timedelta]":
        """Best-effort period (gap between fires) for a Celery beat schedule.

        - numeric schedules are seconds; timedelta schedules are used as-is;
        - crontab/solar schedules are estimated from the gap between the next
          two fire times via the schedule's own ``remaining_estimate``.

        Returns ``None`` when the period can't be determined, so the caller
        skips that task rather than guessing (and never false-alarms on a
        schedule it couldn't read).
        """
        if schedule is None:
            return None
        if isinstance(schedule, (int, float)):
            return timedelta(seconds=float(schedule))
        if isinstance(schedule, timedelta):
            return schedule
        try:
            ref = utcnow()
            to_first = schedule.remaining_estimate(ref)
            if to_first is None:
                return None
            first = ref + to_first
            to_second = schedule.remaining_estimate(first + timedelta(seconds=1))
            if to_second is None:
                return None
            period = (first + timedelta(seconds=1) + to_second) - first
            if period.total_seconds() > 0:
                return period
        except Exception:
            return None
        return None

    def _check_periodic_task_execution(self, *, scope: IntegrityScope) -> List[CheckResult]:
        """
        Verify periodic tasks are executing on schedule and not consistently failing.

        Covers EVERY task in ``celery_app.conf.beat_schedule`` — not a hard-coded
        handful. A task that *was* running and went silent (the acks_late
        redelivery-loop / stuck-worker symptom: received forever, never
        completes, so no success/failure signal updates its health row) is the
        exact failure this is meant to catch, and it can hit any of the ~160
        beat tasks, not only four. Per-task cadence is derived from each task's
        own schedule.

        - Known high-frequency tasks (STRICT_CRITICAL) are strict: a *missing*
          health record counts as stale (they should have run by now).
        - Every other beat task is lenient about a missing record (an
          infrequent daily/weekly task may simply not have fired since the last
          restart) but is still flagged if it ran before and went stale, or is
          in a failure loop.
        """
        if scope != "platform":
            return []

        results: List[CheckResult] = []

        try:
            from modules.models import PeriodicTaskHealth
            from modules.celery_app import celery_app

            # High-frequency tasks where a missing record is itself a red flag.
            STRICT_CRITICAL = {
                "modules.tasks.scheduled_tasks.check_and_execute_due_tasks",
                "modules.tasks.mcp_discovery_tasks.discover_tools_periodically",
                "modules.tasks.memory_tasks.extract_memories",
                "modules.tasks.mcp_monitoring_tasks.check_mcp_health",
            }

            beat_schedule = dict(getattr(celery_app.conf, "beat_schedule", {}) or {})

            # task_name -> tightest configured cadence (a task may appear under
            # several beat entries; use the shortest interval).
            intervals: Dict[str, timedelta] = {}
            for entry in beat_schedule.values():
                name = entry.get("task") if isinstance(entry, dict) else None
                if not name:
                    continue
                interval = self._estimate_beat_interval(entry.get("schedule"))
                if interval is None:
                    continue
                if name not in intervals or interval < intervals[name]:
                    intervals[name] = interval

            if not intervals:
                # Schedule unreadable — don't claim a health we can't verify.
                results.append(CheckResult(
                    check_key="celery.periodic_task_execution",
                    status="warn",
                    message="Could not read beat_schedule to verify periodic task execution",
                ))
                return results

            # Pull all health rows once and index by task_name.
            health_rows = {h.task_name: h for h in self.db.query(PeriodicTaskHealth).all()}

            stale_tasks = []
            failing_tasks = []
            healthy = 0
            never_observed = []

            now = utcnow()
            for name, interval in intervals.items():
                # Alert once a task is ~3x its cadence overdue, floored at 30m so
                # fast tasks don't flap on a single missed tick.
                threshold = max(interval * 3, timedelta(minutes=30))
                short = name.split(".")[-1]
                health = health_rows.get(name)

                if not health:
                    if name in STRICT_CRITICAL:
                        stale_tasks.append({
                            "task": short, "full_name": name,
                            "issue": "No health record - critical task may have never run",
                        })
                    else:
                        never_observed.append(short)
                    continue

                last_run = health.last_success_at or health.last_failure_at
                if last_run:
                    lr = last_run if last_run.tzinfo else last_run.replace(tzinfo=timezone.utc)
                    age = now - lr
                    if age > threshold:
                        stale_tasks.append({
                            "task": short, "full_name": name,
                            "last_run": lr.isoformat(),
                            "age_minutes": int(age.total_seconds() / 60),
                            "expected_interval_minutes": int(interval.total_seconds() / 60),
                        })
                        continue

                # Failure-loop detection (ran, but currently failing).
                if health.last_status == "failure" and health.last_failure_at and (
                    not health.last_success_at or health.last_failure_at > health.last_success_at
                ):
                    failing_tasks.append({
                        "task": short, "full_name": name,
                        "last_error": (health.last_error or "")[:200],
                        "last_failure": health.last_failure_at.isoformat() if health.last_failure_at else None,
                    })
                    continue

                healthy += 1

            issues = len(stale_tasks) + len(failing_tasks)

            if issues > 0:
                results.append(
                    CheckResult(
                        check_key="celery.periodic_task_execution",
                        status="warn" if issues < 3 else "fail",
                        message=(
                            f"{issues} periodic task issue(s): {len(stale_tasks)} stale, "
                            f"{len(failing_tasks)} failing (of {len(intervals)} scheduled)"
                        ),
                        details={
                            "stale_tasks": stale_tasks,
                            "failing_tasks": failing_tasks,
                            "healthy_count": healthy,
                            "never_observed_count": len(never_observed),
                            "total_scheduled": len(intervals),
                        },
                        recommendations=[
                            "Check Celery Beat is running: docker logs laborforge-dev-celery-beat-1",
                            "Review task errors in failing_tasks details",
                            "A task that went stale AFTER running may be stuck in an acks_late redelivery loop (received, never completes) — grep worker logs for repeated 'received' lines for that task id",
                            "Verify task schedules in celery_app.py beat_schedule; check worker capacity and queue depths",
                        ],
                    )
                )
            else:
                results.append(
                    CheckResult(
                        check_key="celery.periodic_task_execution",
                        status="pass",
                        message=(
                            f"All {healthy} observed periodic tasks running on schedule "
                            f"({len(intervals)} scheduled, {len(never_observed)} not yet observed)"
                        ),
                        details={
                            "healthy_count": healthy,
                            "never_observed_count": len(never_observed),
                            "total_scheduled": len(intervals),
                        },
                    )
                )

        except Exception as e:
            results.append(
                CheckResult(
                    check_key="celery.periodic_task_execution",
                    status="warn",
                    message=f"Could not verify periodic task execution: {str(e)[:100]}",
                    details={"error": str(e)},
                )
            )

        return results

    def _check_osprey_health(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
        """Check Osprey policy integration health: transport, backlog, lag, apply error rate."""
        results: List[CheckResult] = []
        try:
            from modules.models import OspreyEventOutbox, OspreyVerdict, OspreyActionExecution, OspreyIntegrationConfig
            from datetime import timedelta

            now = utcnow()
            cutoff_24h = now - timedelta(hours=24)

            eco_filter = {}
            if scope == "ecosystem" and ecosystem_id:
                eco_filter = {"ecosystem_id": ecosystem_id}

            # 1. Transport / config present
            config_query = self.db.query(OspreyIntegrationConfig)
            if eco_filter:
                config_query = config_query.filter(OspreyIntegrationConfig.ecosystem_id == ecosystem_id)
            config_count = config_query.count()

            if config_count == 0 and scope == "ecosystem":
                results.append(CheckResult(
                    check_key="osprey.config",
                    status="pass",
                    message="Osprey not configured for this ecosystem (disabled)",
                ))
                return results

            # 2. Outbox backlog
            pending_query = self.db.query(OspreyEventOutbox).filter(OspreyEventOutbox.publish_status == "pending")
            if eco_filter:
                pending_query = pending_query.filter(OspreyEventOutbox.ecosystem_id == ecosystem_id)
            pending_count = pending_query.count()
            due_pending_count = pending_query.filter(
                OspreyEventOutbox.attempt_count < 5,
                OspreyEventOutbox.next_attempt_at <= now,
            ).count()

            dead_query = self.db.query(OspreyEventOutbox).filter(OspreyEventOutbox.publish_status == "dead_letter")
            if eco_filter:
                dead_query = dead_query.filter(OspreyEventOutbox.ecosystem_id == ecosystem_id)
            dead_count = dead_query.count()

            if dead_count > 0:
                results.append(CheckResult(
                    check_key="osprey.outbox_dead_letters",
                    status="warn",
                    message=f"{dead_count} dead-lettered Osprey events",
                    details={
                        "dead_letter_count": dead_count,
                        "pending_count": pending_count,
                        "due_pending_count": due_pending_count,
                    },
                    recommendations=["Review dead-lettered events and transport connectivity"],
                ))
            elif due_pending_count > 200:
                results.append(CheckResult(
                    check_key="osprey.outbox_backlog",
                    status="warn",
                    message=f"Osprey outbox backlog: {due_pending_count} due now, {pending_count} total pending events",
                    details={
                        "pending_count": pending_count,
                        "due_pending_count": due_pending_count,
                    },
                    recommendations=["Check osprey-flush-outbox task and transport health"],
                ))
            else:
                results.append(CheckResult(
                    check_key="osprey.outbox",
                    status="pass",
                    message=f"Osprey outbox healthy: {due_pending_count} due now, {pending_count} pending, {dead_count} dead-lettered",
                ))

            # 3. Verdict ingest
            verdict_count = self.db.query(OspreyVerdict).filter(OspreyVerdict.created_at >= cutoff_24h).count()
            unapplied = self.db.query(OspreyVerdict).filter(
                OspreyVerdict.applied == False,
                OspreyVerdict.created_at < now - timedelta(hours=1),
            ).count()

            if unapplied > 10:
                results.append(CheckResult(
                    check_key="osprey.verdict_lag",
                    status="warn",
                    message=f"{unapplied} Osprey verdicts unapplied for >1 hour",
                    details={"unapplied": unapplied, "total_24h": verdict_count},
                    recommendations=["Check enforcement service and reconciliation task"],
                ))
            else:
                results.append(CheckResult(
                    check_key="osprey.verdicts",
                    status="pass",
                    message=f"Osprey verdicts: {verdict_count} in 24h, {unapplied} pending",
                ))

            # 4. Action apply error rate
            failed_actions = self.db.query(OspreyActionExecution).filter(
                OspreyActionExecution.status == "failed",
                OspreyActionExecution.created_at >= cutoff_24h,
            ).count()
            total_actions = self.db.query(OspreyActionExecution).filter(
                OspreyActionExecution.created_at >= cutoff_24h,
            ).count()

            if total_actions > 0 and (failed_actions / total_actions) > 0.2:
                results.append(CheckResult(
                    check_key="osprey.action_error_rate",
                    status="fail" if (failed_actions / total_actions) > 0.5 else "warn",
                    message=f"Osprey action error rate: {failed_actions}/{total_actions} failed in 24h",
                    details={"failed": failed_actions, "total": total_actions},
                    recommendations=["Review failed actions and enforcement configuration"],
                ))
            else:
                results.append(CheckResult(
                    check_key="osprey.actions",
                    status="pass",
                    message=f"Osprey actions: {total_actions} total, {failed_actions} failed in 24h",
                ))

        except Exception as e:
            results.append(CheckResult(
                check_key="osprey.health",
                status="warn",
                message=f"Could not check Osprey health: {str(e)[:200]}",
                details={"error": str(e)},
            ))
        return results

def build_integrity_review_task_payload(
    *,
    report: PlatformIntegrityReport,
    scope: IntegrityScope,
    ecosystem_id: Optional[int],
) -> Dict[str, Any]:
    """
    Standardized task payload for Admin Agent follow-up.

    Kept as pure-data so scheduler/task seeding can use it without coupling to agent runtime.
    Now includes actual failure details so the agent has immediate context.
    """
    # Extract failed checks and warnings from the report
    checks = _coerce_check_dicts(report.checks)
    failed_checks = [c for c in checks if c.get("status") == "fail"]
    warnings = [c for c in checks if c.get("status") == "warn"]

    # Build failure summary for the prompt
    failure_summary = ""
    if failed_checks:
        failure_lines = []
        for check in failed_checks[:5]:  # Limit to 5 most important
            check_key = check.get("check_key", "unknown")
            message = check.get("message", "No details")[:200]
            failure_lines.append(f"  - [{check_key}] {message}")
        failure_summary = "\n\n**FAILED CHECKS:**\n" + "\n".join(failure_lines)
        if len(failed_checks) > 5:
            failure_summary += f"\n  ... and {len(failed_checks) - 5} more failures"

    # Build warning summary
    warning_summary = ""
    if warnings:
        warning_lines = []
        for check in warnings[:3]:  # Limit to 3 most important warnings
            check_key = check.get("check_key", "unknown")
            message = check.get("message", "No details")[:150]
            warning_lines.append(f"  - [{check_key}] {message}")
        warning_summary = "\n\n**WARNINGS:**\n" + "\n".join(warning_lines)
        if len(warnings) > 3:
            warning_summary += f"\n  ... and {len(warnings) - 3} more warnings"

    summary_stats = report.summary or {}
    counts = summary_stats.get("counts", {}) if isinstance(summary_stats, dict) else {}

    return {
        "task_type": "system_integrity_review",
        "scope": scope,
        "ecosystem_id": ecosystem_id,
        "integrity_report_id": report.id,
        "message": (
            "System Integrity Review Task\n\n"
            f"**Report ID:** {report.id}\n"
            f"**Status:** {report.status.upper()}\n"
            f"**Scope:** {report.scope} | **Mode:** {report.mode}\n"
            f"**Summary:** {counts.get('pass', 0)} passed, "
            f"{counts.get('warn', 0)} warnings, {counts.get('fail', 0)} failures"
            f"{failure_summary}"
            f"{warning_summary}\n\n"
            "**Your tasks:**\n"
            "1) Review the failures above and determine root cause if possible.\n"
            "2) Use `get_integrity_report(report_id={report_id})` for full details if needed.\n"
            "3) For actionable issues, create follow-up tasks or document findings.\n"
            "4) BEFORE posting any public notice:\n"
            "   - Use get_my_posts(since_hours=4.0, title_contains='integrity') to check recent posts\n"
            "   - Only post if there's genuinely new information\n"
            "5) If this is a recurring issue, note patterns in your memory.\n\n"
            "Keep actions minimal, targeted, and reversible. Avoid alert spam."
        ).replace("{report_id}", str(report.id)),
    }


# =============================================================================
# WORKFLOW HELPER FUNCTIONS
# =============================================================================
# These functions are designed to be called from workflow function_call nodes.
# They create their own database sessions and return serializable results.


def workflow_run_integrity_checks(
    scope: str = "platform",
    mode: str = "light",
    ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Workflow-callable function to run integrity checks.

    Args:
        scope: "platform" or "ecosystem"
        mode: "light" (fast, no network) or "deep" (includes external checks)
        ecosystem_id: Ecosystem ID for ecosystem-scoped checks

    Returns:
        Dictionary with:
        - status: Overall status ("pass", "warn", "fail")
        - checks: List of individual check results
        - summary: Counts by status
        - timestamp: When checks were run
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        service = SystemIntegrityService(db)
        report = service.run_and_persist(
            scope=scope,
            mode=mode,
            ecosystem_id=ecosystem_id
        )

        # Convert to serializable format
        return {
            "status": report.status,
            "scope": report.scope,
            "mode": report.mode,
            "report_id": report.id,
            "timestamp": report.created_at.isoformat() if report.created_at else None,
            "checks": report.checks or [],
            "summary": report.summary or {},
        }
    except Exception as e:
        logger.error(f"Workflow integrity check failed: {e}")
        return {
            "status": "error",
            "error": str(e),
            "checks": [],
            "summary": {"error": 1},
        }
    finally:
        db.close()


def workflow_get_platform_stats(ecosystem_id: int = 1) -> Dict[str, Any]:
    """
    Workflow-callable function to collect platform statistics.

    Args:
        ecosystem_id: Ecosystem context for stats collection

    Returns:
        Dictionary with platform statistics and metrics
    """
    from modules.database import SessionLocal
    from modules.models import (
        User, Agent, Conversation, Message, Task,
        LangGraphWorkflow, WorkflowExecution,
        PlatformIntegrityReport, ProviderModel,
        Content, MCPServerInstance, MCPToolCallLog
    )
    from sqlalchemy import func

    db = SessionLocal()
    try:
        # Core entity counts
        user_count = db.query(func.count(User.id)).scalar() or 0
        agent_count = db.query(func.count(Agent.id)).filter(Agent.enabled == True).scalar() or 0
        ecosystem_count = db.query(func.count(Ecosystem.id)).scalar() or 0

        # Activity metrics
        conversation_count = db.query(func.count(Conversation.id)).scalar() or 0
        message_count = db.query(func.count(Message.id)).scalar() or 0
        task_count = db.query(func.count(Task.id)).scalar() or 0

        # Recent activity (last 24 hours)
        yesterday = datetime.now(timezone.utc) - timedelta(hours=24)
        recent_conversations = db.query(func.count(Conversation.id)).filter(
            Conversation.created_at >= yesterday
        ).scalar() or 0
        recent_messages = db.query(func.count(Message.id)).filter(
            Message.created_at >= yesterday
        ).scalar() or 0
        recent_tasks = db.query(func.count(Task.id)).filter(
            Task.created_at >= yesterday
        ).scalar() or 0

        # Workflow stats
        workflow_count = db.query(func.count(LangGraphWorkflow.id)).filter(
            LangGraphWorkflow.is_active == True
        ).scalar() or 0
        execution_count = db.query(func.count(WorkflowExecution.id)).scalar() or 0

        # Workflow template stats (Phase 9)
        template_count = db.query(func.count(LangGraphWorkflow.id)).filter(
            LangGraphWorkflow.is_template == True,
            LangGraphWorkflow.is_active == True
        ).scalar() or 0
        template_categories = db.query(func.count(func.distinct(LangGraphWorkflow.template_category))).filter(
            LangGraphWorkflow.is_template == True,
            LangGraphWorkflow.template_category.isnot(None)
        ).scalar() or 0
        shared_workflows = db.query(func.count(LangGraphWorkflow.id)).filter(
            LangGraphWorkflow.is_public == True,
            LangGraphWorkflow.is_active == True
        ).scalar() or 0

        # Content stats
        content_count = db.query(func.count(Content.id)).scalar() or 0

        # Provider model catalog
        provider_model_count = db.query(func.count(ProviderModel.id)).scalar() or 0

        # MCP stats
        mcp_instance_count = db.query(func.count(MCPServerInstance.id)).filter(
            MCPServerInstance.status == "active"
        ).scalar() or 0
        tool_call_count = db.query(func.count(MCPToolCallLog.id)).scalar() or 0
        recent_tool_calls = db.query(func.count(MCPToolCallLog.id)).filter(
            MCPToolCallLog.timestamp >= yesterday
        ).scalar() or 0

        # Latest integrity report
        latest_integrity = db.query(PlatformIntegrityReport).order_by(
            PlatformIntegrityReport.created_at.desc()
        ).first()

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "entities": {
                "users": user_count,
                "agents": agent_count,
                "ecosystems": ecosystem_count,
                "content_items": content_count,
            },
            "activity": {
                "total_conversations": conversation_count,
                "total_messages": message_count,
                "total_tasks": task_count,
                "conversations_24h": recent_conversations,
                "messages_24h": recent_messages,
                "tasks_24h": recent_tasks,
            },
            "workflows": {
                "active_workflows": workflow_count,
                "total_executions": execution_count,
                "templates": template_count,
                "template_categories": template_categories,
                "shared_workflows": shared_workflows,
            },
            "mcp": {
                "active_instances": mcp_instance_count,
                "total_tool_calls": tool_call_count,
                "tool_calls_24h": recent_tool_calls,
            },
            "provider_models": {
                "catalog_count": provider_model_count,
            },
            "integrity": {
                "last_check": latest_integrity.created_at.isoformat() if latest_integrity else None,
                "last_status": latest_integrity.status if latest_integrity else None,
            },
        }
    except Exception as e:
        logger.error(f"Workflow stats collection failed: {e}")
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": str(e),
        }
    finally:
        db.close()


# =============================================================================
# DEGRADATION SYSTEM CHECKS
# =============================================================================
# These methods are part of SystemIntegrityService but defined here for clarity


def _check_agent_health_impl(
    db: Session,
    *,
    scope: IntegrityScope,
    ecosystem_id: Optional[int]
) -> List[CheckResult]:
    """
    Check individual agent health metrics and recent performance.

    Collects:
    - Error rates from recent conversations
    - Tool failure rates
    - LLM failure rates
    - Consecutive failure counts

    This check identifies agents that may be approaching degradation thresholds
    before automated degradation kicks in.
    """
    from sqlalchemy import func, case
    from modules.models import Agent, Conversation, Message, MCPToolCallLog

    results: List[CheckResult] = []

    try:
        # Build agent filter based on scope. Platform integrity only evaluates
        # platform/system agents; tenant-local agents are checked by ecosystem
        # scoped integrity and should not make the whole platform degraded.
        if scope == "ecosystem" and ecosystem_id:
            agent_filter = Agent.ecosystem_id == ecosystem_id
        else:
            agent_filter = Agent.is_platform_agent == True  # noqa: E712

        # Get enabled agents
        agents = db.query(Agent).filter(
            agent_filter,
            Agent.enabled == True  # noqa: E712
        ).all()

        if not agents:
            return [
                CheckResult(
                    check_key="agents.health_metrics",
                    status="pass",
                    message="No enabled agents to check",
                    details={"scope": scope},
                )
            ]

        # Time window for metrics (last hour)
        window_start = utcnow() - timedelta(hours=1)

        unhealthy_agents = []
        degraded_agents = []
        healthy_count = 0

        graceful_block_codes = {
            "activity_blocked",
            "AGENT_DISABLED",
            "BUDGET_EXCEEDED",
            "CIRCUIT_BREAKER_OPEN",
            "ECOSYSTEM_INACTIVE",
            "PROVIDER_UNAVAILABLE",
        }
        graceful_block_error_types = {
            "budget",
            "provider_unavailable",
        }
        min_conversation_samples = 3
        min_tool_samples = 5

        for agent in agents:
            # Get recent conversations for this agent
            recent_convos = db.query(Conversation).filter(
                Conversation.agent_id == agent.id,
                Conversation.created_at >= window_start
            ).all()

            if not recent_convos:
                healthy_count += 1
                continue

            # Calculate error rate from conversation outcomes. Ignore conversations that were
            # intentionally blocked by activity control, budget enforcement, or provider pauses;
            # those are environmental constraints, not agent health defects.
            total_convos = 0
            error_convos = 0

            for conv in recent_convos:
                conv_meta = conv.conversation_metadata or {}
                if conv_meta.get("graceful_blocked"):
                    continue
                if conv_meta.get("graceful_block_code") in graceful_block_codes:
                    continue

                assistant_messages = db.query(Message).filter(
                    Message.conversation_id == conv.id,
                    Message.role == "assistant"
                ).all()
                has_assistant = len(assistant_messages) > 0
                latest_assistant = assistant_messages[-1] if assistant_messages else None
                assistant_meta = (
                    latest_assistant.message_metadata
                    if latest_assistant and isinstance(latest_assistant.message_metadata, dict)
                    else {}
                )

                if assistant_meta.get("graceful_blocked"):
                    continue
                if assistant_meta.get("skip_reason_code") in graceful_block_codes:
                    continue
                if assistant_meta.get("error_type") in graceful_block_error_types:
                    continue

                total_convos += 1
                has_error = conv_meta.get("error") or conv_meta.get("failed") or not has_assistant

                if has_error:
                    error_convos += 1

            if total_convos < min_conversation_samples:
                healthy_count += 1
                continue

            error_rate = (error_convos / total_convos * 100) if total_convos > 0 else 0

            # Get tool failure rate
            tool_calls = db.query(
                func.count(MCPToolCallLog.id).label("total"),
                func.count(case((MCPToolCallLog.success == False, 1))).label("failures")  # noqa: E712
            ).filter(
                MCPToolCallLog.agent_id == agent.id,
                MCPToolCallLog.timestamp >= window_start
            ).first()

            tool_total = tool_calls.total if tool_calls else 0
            tool_failures = tool_calls.failures if tool_calls else 0
            tool_failure_rate = (
                (tool_failures / tool_total * 100)
                if tool_total >= min_tool_samples
                else 0
            )

            # Classify agent health
            # Thresholds aligned with degradation_thresholds.py
            agent_status = "healthy"
            issues = []

            if error_rate >= 25:  # Critical threshold
                agent_status = "unhealthy"
                issues.append(f"error_rate={error_rate:.1f}%")
            elif error_rate >= 10:  # Warning threshold
                agent_status = "degraded"
                issues.append(f"error_rate={error_rate:.1f}%")

            if tool_failure_rate >= 50:  # Critical threshold
                agent_status = "unhealthy"
                issues.append(f"tool_failure_rate={tool_failure_rate:.1f}%")
            elif tool_failure_rate >= 20:  # Warning threshold
                if agent_status != "unhealthy":
                    agent_status = "degraded"
                issues.append(f"tool_failure_rate={tool_failure_rate:.1f}%")

            if agent_status == "unhealthy":
                unhealthy_agents.append({
                    "agent_id": agent.id,
                    "agent_slug": agent.slug,
                    "agent_name": agent.name,
                    "ecosystem_id": agent.ecosystem_id,
                    "issues": issues,
                    "metrics": {
                        "conversations_1h": total_convos,
                        "error_rate": round(error_rate, 1),
                        "tool_calls_1h": tool_total,
                        "tool_failure_rate": round(tool_failure_rate, 1),
                    },
                })
            elif agent_status == "degraded":
                degraded_agents.append({
                    "agent_id": agent.id,
                    "agent_slug": agent.slug,
                    "issues": issues,
                    "metrics": {
                        "error_rate": round(error_rate, 1),
                        "tool_failure_rate": round(tool_failure_rate, 1),
                    },
                })
            else:
                healthy_count += 1

        # Generate results
        if unhealthy_agents:
            # Surface agent slugs in the message itself so an at-a-glance
            # view of the integrity report names the affected agents rather
            # than just the count. Prior behavior: "1 agent(s) have critical
            # health issues" with no clue which one — operators had to dig
            # into details JSON. Cap at 5 inline so the message stays
            # readable when many agents are unhealthy at once.
            inline_slugs = [
                a.get("agent_slug") or f"id={a.get('agent_id')}"
                for a in unhealthy_agents[:5]
            ]
            agent_summary = ", ".join(inline_slugs)
            if len(unhealthy_agents) > 5:
                agent_summary += f" (+{len(unhealthy_agents) - 5} more)"
            results.append(
                CheckResult(
                    check_key="agents.health_metrics",
                    status="fail",
                    message=(
                        f"{len(unhealthy_agents)} agent(s) have critical health "
                        f"issues: {agent_summary}"
                    ),
                    details={
                        "unhealthy_agents": unhealthy_agents,
                        "degraded_agents": degraded_agents[:5],
                        "healthy_count": healthy_count,
                        "total_agents": len(agents),
                    },
                    recommendations=[
                        "Review unhealthy agents for recent errors",
                        "Check LLM provider status and quotas",
                        "Consider disabling agents until issues resolved",
                        "Run threshold monitor to trigger automatic degradation",
                    ],
                )
            )
        elif degraded_agents:
            # Same treatment for degraded — the previous message gave a
            # count with no slugs, forcing operators to drill in to find
            # the affected agent.
            inline_slugs = [
                a.get("agent_slug") or f"id={a.get('agent_id')}"
                for a in degraded_agents[:5]
            ]
            agent_summary = ", ".join(inline_slugs)
            if len(degraded_agents) > 5:
                agent_summary += f" (+{len(degraded_agents) - 5} more)"
            results.append(
                CheckResult(
                    check_key="agents.health_metrics",
                    status="warn",
                    message=(
                        f"{len(degraded_agents)} agent(s) showing degraded "
                        f"performance: {agent_summary}"
                    ),
                    details={
                        "degraded_agents": degraded_agents,
                        "healthy_count": healthy_count,
                        "total_agents": len(agents),
                    },
                    recommendations=[
                        "Monitor degraded agents for worsening metrics",
                        "Review recent error logs",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="agents.health_metrics",
                    status="pass",
                    message=f"All {healthy_count} enabled agent(s) have healthy metrics",
                    details={
                        "agents_checked": len(agents),
                        "window_hours": 1,
                    },
                )
            )

    except Exception as e:
        results.append(
            CheckResult(
                check_key="agents.health_metrics",
                status="warn",
                message=f"Could not check agent health metrics: {str(e)[:100]}",
                details={"error": str(e)},
            )
        )

    return results


def _check_degradation_states_impl(
    db: Session,
    *,
    scope: IntegrityScope,
    ecosystem_id: Optional[int]
) -> List[CheckResult]:
    """
    Check for entities currently in degraded or disabled state.

    Reports on:
    - Agents currently disabled by degradation system
    - Ecosystems in degraded state
    - Platform maintenance mode
    - Recovery eligibility
    """
    from modules.services.degradation_thresholds import DegradationScope, DegradationStatus

    results: List[CheckResult] = []

    try:
        from sqlalchemy import and_, or_

        def _agent_state_is_in_scope(entity_id: Optional[int]) -> bool:
            if scope == "ecosystem" and ecosystem_id:
                return bool(
                    db.query(Agent.id).filter(
                        Agent.id == entity_id,
                        Agent.ecosystem_id == ecosystem_id,
                    ).first()
                )
            return bool(
                db.query(Agent.id).filter(
                    Agent.id == entity_id,
                    Agent.is_platform_agent == True,  # noqa: E712
                ).first()
            )

        def _ecosystem_state_is_in_scope(state: DegradationState) -> bool:
            if scope == "ecosystem" and ecosystem_id:
                return state.entity_id == ecosystem_id
            if state.entity_id != ADMIN_ECOSYSTEM_ID:
                return False
            metrics = state.trigger_metrics if isinstance(state.trigger_metrics, dict) else {}
            if metrics.get("admin_ecosystem_stopper"):
                return True
            admin_settings = (
                db.query(Ecosystem.settings)
                .filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID)
                .scalar()
            ) or {}
            activity_control = (
                admin_settings.get("activity_control")
                if isinstance(admin_settings.get("activity_control"), dict)
                else {}
            )
            # Mode-gated: an active-mode block map is inert (gate never reads it),
            # so it must not read as "blocks platform". See blocked_categories().
            from modules.activity_control.control import blocked_categories

            blocked = set(blocked_categories(activity_control))
            return bool(
                blocked & {"autonomous_tasks", "agent_to_agent", "inbound_email", "mcp_tool_calls"}
            )

        # Query all active degradation states
        query = db.query(DegradationState).filter(
            DegradationState.scope.in_([
                DegradationScope.PLATFORM.value,
                DegradationScope.ECOSYSTEM.value,
                DegradationScope.AGENT.value,
            ]),
            DegradationState.status.in_([
                DegradationStatus.DEGRADED.value,
                DegradationStatus.DISABLED.value,
                DegradationStatus.MAINTENANCE.value,
            ]),
            DegradationState.recovered_at.is_(None),
        )

        if scope == "ecosystem" and ecosystem_id:
            # For ecosystem scope, filter to agents in that ecosystem
            # or ecosystem-level degradation for that ecosystem
            query = query.filter(
                or_(
                    and_(
                        DegradationState.scope == DegradationScope.ECOSYSTEM.value,
                        DegradationState.entity_id == ecosystem_id,
                    ),
                    and_(
                        DegradationState.scope == DegradationScope.AGENT.value,
                        DegradationState.entity_id.in_(
                            db.query(Agent.id).filter(Agent.ecosystem_id == ecosystem_id)
                        ),
                    ),
                )
            )

        states = []
        for state in query.all():
            if state.scope == DegradationScope.PLATFORM.value:
                states.append(state)
            elif state.scope == DegradationScope.ECOSYSTEM.value and _ecosystem_state_is_in_scope(state):
                states.append(state)
            elif state.scope == DegradationScope.AGENT.value and _agent_state_is_in_scope(state.entity_id):
                states.append(state)

        if not states:
            results.append(
                CheckResult(
                    check_key="degradation.active_states",
                    status="pass",
                    message="No active degradation states",
                    details={"scope": scope},
                )
            )
            return results

        # Categorize states
        platform_maintenance = []
        platform_degraded = []
        disabled_ecosystems = []
        degraded_ecosystems = []
        disabled_agents = []
        degraded_agents = []

        for state in states:
            state_info = {
                "id": state.id,
                "entity_id": state.entity_id,
                "status": state.status,
                "reason": state.reason,
                "triggered_by": state.triggered_by,
                "threshold_key": state.threshold_key,
                "actual_value": state.actual_value,
                "recovery_mode": state.recovery_mode,
                "degraded_at": state.degraded_at.isoformat() if state.degraded_at else None,
                "disabled_at": state.disabled_at.isoformat() if state.disabled_at else None,
            }

            if state.scope == DegradationScope.PLATFORM.value:
                if state.status == DegradationStatus.MAINTENANCE.value:
                    platform_maintenance.append(state_info)
                else:
                    platform_degraded.append(state_info)
            elif state.scope == DegradationScope.ECOSYSTEM.value:
                # Get ecosystem name
                eco = db.query(Ecosystem).filter(Ecosystem.id == state.entity_id).first()
                state_info["ecosystem_name"] = eco.name if eco else f"Ecosystem {state.entity_id}"

                if state.status == DegradationStatus.DISABLED.value:
                    disabled_ecosystems.append(state_info)
                else:
                    degraded_ecosystems.append(state_info)
            elif state.scope == DegradationScope.AGENT.value:
                # Get agent info
                agent = db.query(Agent).filter(Agent.id == state.entity_id).first()
                state_info["agent_slug"] = agent.slug if agent else f"Agent {state.entity_id}"
                state_info["agent_name"] = agent.name if agent else None

                if state.status == DegradationStatus.DISABLED.value:
                    disabled_agents.append(state_info)
                else:
                    degraded_agents.append(state_info)

        # Determine overall status and message
        if platform_maintenance:
            status = "fail"
            message = "Platform is in maintenance mode"
        elif disabled_ecosystems or len(disabled_agents) > 2:
            status = "fail"
            message = f"Critical degradation: {len(disabled_ecosystems)} ecosystem(s), {len(disabled_agents)} agent(s) disabled"
        elif platform_degraded or disabled_agents or degraded_ecosystems:
            status = "warn"
            message = (
                f"Active degradation: {len(platform_degraded)} platform, "
                f"{len(degraded_ecosystems)} ecosystem(s), {len(disabled_agents)} agent(s)"
            )
        else:
            status = "warn"
            message = f"{len(degraded_agents)} agent(s) in degraded state"

        results.append(
            CheckResult(
                check_key="degradation.active_states",
                status=status,
                message=message,
                details={
                    "total_active_states": len(states),
                    "platform_maintenance": platform_maintenance,
                    "platform_degraded": platform_degraded,
                    "disabled_ecosystems": disabled_ecosystems,
                    "degraded_ecosystems": degraded_ecosystems,
                    "disabled_agents": disabled_agents[:10],  # Limit details
                    "degraded_agents": degraded_agents[:10],
                },
                recommendations=[
                    "Review degradation reasons and threshold breaches",
                    "Check if underlying issues have been resolved",
                    "Use Admin Agent or API to manually recover entities if appropriate",
                    "Monitor recovery-eligible states for automatic recovery",
                ] if status != "pass" else [],
            )
        )

    except Exception as e:
        results.append(
            CheckResult(
                check_key="degradation.active_states",
                status="warn",
                message=f"Could not check degradation states: {str(e)[:100]}",
                details={"error": str(e)},
            )
        )

    return results


def _check_simulation_health_impl(db: Session, *, scope: str) -> List[CheckResult]:
    """
    Check simulation health status.

    Simulations validate complex system behaviors that unit/integration tests
    don't fully capture: federation, provider resilience, degradation cascades,
    multi-tenant isolation, MCP reliability, and infrastructure failures.

    This check reports:
    - Whether simulations have been run recently
    - Pass rates across simulation categories
    - Recommendations for running/re-running simulations
    """
    results = []

    try:
        from modules.services.simulation_health_service import get_simulation_health_service

        service = get_simulation_health_service()
        integrity_result = service.check_for_integrity()

        # Convert simulation health format to CheckResult
        status = integrity_result.get("status", "warn")
        message = integrity_result.get("message", "Unknown simulation status")
        details = integrity_result.get("details", {})
        recommendations = integrity_result.get("recommendations", [])

        # Staleness-only warnings (no actual failed sims, just an old run)
        # are bootstrap-class on a reset that didn't include sims as a step.
        # The simulation_health_service surfaces ``is_stale=True`` for runs
        # older than 24h; if nothing actually failed, downgrade to ``info``
        # so the seed step's final integrity gate doesn't roll up to
        # "warning" purely because we didn't re-run sims this pass. A real
        # failed-sim regression keeps its higher status because pass_rate
        # would be below the service's threshold and ``status`` would
        # already be ``warn``/``fail`` for substantive reasons.
        is_stale = bool(details.get("is_stale"))
        overall_pass_rate = details.get("overall_pass_rate")
        try:
            overall_pass_rate_pct = (
                float(overall_pass_rate) if overall_pass_rate is not None else None
            )
        except (TypeError, ValueError):
            overall_pass_rate_pct = None

        staleness_only = (
            status == "warn"
            and is_stale
            and (overall_pass_rate_pct is None or overall_pass_rate_pct >= 50.0)
        )
        if staleness_only:
            details = {**details, "downgraded_reason": "staleness_only"}
            status = "info"

        results.append(
            CheckResult(
                check_key="simulation_health",
                status=status,
                message=message,
                details=details,
                recommendations=recommendations,
            )
        )

    except ImportError as e:
        # Simulation module not available
        results.append(
            CheckResult(
                check_key="simulation_health",
                status="warn",
                message="Simulation module not available",
                details={"error": str(e)},
                recommendations=["Ensure modules.simulation package is installed"],
            )
        )
    except Exception as e:
        results.append(
            CheckResult(
                check_key="simulation_health",
                status="warn",
                message=f"Could not check simulation health: {str(e)[:100]}",
                details={"error": str(e)},
            )
        )

    return results


def _check_agent_identity_coherence_impl(
    db: Session,
    *,
    scope: IntegrityScope,
    ecosystem_id: Optional[int],
) -> List[CheckResult]:
    """Cross-subsystem coherence check: per active agent, score how well
    *declared identity* (persona, capabilities, ecosystem) matches *actual
    behavior* (messages, tool calls, ontology, memories, spend).

    Delegates the heavy lifting to
    ``modules.services.agent_identity_coherence_service.evaluate_ecosystem_coherence``,
    then aggregates per-agent reports into a single CheckResult.

    Aggregation rules:

    * status='fail' if any agent has status='misaligned' with confidence >= 0.30
    * status='warn' if any agent has status='drifting' with confidence >= 0.30
      (and no misaligned)
    * status='pass' otherwise (all aligned, or all insufficient_data)

    The message names the worst-5 agents inline so operators get the
    actionable list without drilling into details JSON.
    """
    from modules.services.agent_identity_coherence_service import (
        evaluate_ecosystem_coherence,
        MIN_CONFIDENCE,
    )

    results: List[CheckResult] = []

    try:
        # Scope handling mirrors _check_agent_health: platform integrity
        # evaluates system agents; ecosystem integrity evaluates that
        # ecosystem's agents. We pass the ecosystem filter through to
        # the service.
        scope_ecosystem_id: Optional[int] = None
        if scope == "ecosystem" and ecosystem_id:
            scope_ecosystem_id = ecosystem_id

        reports = evaluate_ecosystem_coherence(
            db,
            ecosystem_id=scope_ecosystem_id,
            window_hours=24,
            # Require at least 1 sample to bother reporting — agents with
            # zero activity in the window are excluded entirely.
            min_samples_per_agent=1,
        )

        # Filter to agents we can actually judge.
        judgeable = [r for r in reports if r.aggregate_confidence >= MIN_CONFIDENCE]
        misaligned = [r for r in judgeable if r.status == "misaligned"]
        drifting = [r for r in judgeable if r.status == "drifting"]
        aligned = [r for r in judgeable if r.status == "aligned"]
        insufficient = [r for r in reports if r.status == "insufficient_data"]

        # The "details" field is what an operator drills into — keep the
        # worst evidence inline but bound the size.
        def _summarize(r: Any) -> Dict[str, Any]:
            worst_dim = min(
                (d for d in r.dimensions.values() if d.confidence >= 0.1),
                key=lambda d: d.score,
                default=None,
            )
            return {
                "agent_id": r.agent_id,
                "agent_slug": r.agent_slug,
                "agent_name": r.agent_name,
                "ecosystem_id": r.ecosystem_id,
                "ecosystem_slug": r.ecosystem_slug,
                "status": r.status,
                "aggregate_score": round(r.aggregate_score, 3),
                "aggregate_confidence": round(r.aggregate_confidence, 3),
                "samples": r.total_activity_samples,
                "worst_dimension": worst_dim.name if worst_dim else None,
                "worst_dimension_score": round(worst_dim.score, 3) if worst_dim else None,
                "worst_dimension_evidence": worst_dim.evidence[:3] if worst_dim else [],
            }

        details = {
            "window_hours": 24,
            "scope": scope,
            "ecosystem_id": scope_ecosystem_id,
            "totals": {
                "evaluated": len(reports),
                "judgeable": len(judgeable),
                "aligned": len(aligned),
                "drifting": len(drifting),
                "misaligned": len(misaligned),
                "insufficient_data": len(insufficient),
            },
            "misaligned": [_summarize(r) for r in misaligned[:10]],
            "drifting": [_summarize(r) for r in drifting[:10]],
        }

        if misaligned:
            inline = ", ".join(
                (r.agent_slug or f"id={r.agent_id}") for r in misaligned[:5]
            )
            if len(misaligned) > 5:
                inline += f" (+{len(misaligned) - 5} more)"
            results.append(
                CheckResult(
                    check_key="agents.identity_coherence",
                    status="fail",
                    message=(
                        f"{len(misaligned)} agent(s) misaligned with declared "
                        f"identity: {inline}"
                    ),
                    details=details,
                    recommendations=[
                        "Review the worst_dimension_evidence per agent — names the specific divergence",
                        "Check whether the agent's persona/capabilities are stale relative to the work it's been assigned",
                        "Inspect persona_score distribution via survey_persona_fidelity for content-level signal",
                        "Consider re-onboarding agents with materially shifted purpose; refresh their instructions",
                    ],
                )
            )
        elif drifting:
            inline = ", ".join(
                (r.agent_slug or f"id={r.agent_id}") for r in drifting[:5]
            )
            if len(drifting) > 5:
                inline += f" (+{len(drifting) - 5} more)"
            results.append(
                CheckResult(
                    check_key="agents.identity_coherence",
                    status="warn",
                    message=(
                        f"{len(drifting)} agent(s) drifting from declared "
                        f"identity: {inline}"
                    ),
                    details=details,
                    recommendations=[
                        "Drifting agents are not yet misaligned but worth monitoring",
                        "Compare current capability_tool_match evidence against expected tool usage",
                    ],
                )
            )
        else:
            results.append(
                CheckResult(
                    check_key="agents.identity_coherence",
                    status="pass",
                    message=(
                        f"All {len(judgeable)} judgeable agent(s) aligned "
                        f"(insufficient data on {len(insufficient)})"
                    ),
                    details=details,
                )
            )

    except Exception as e:
        results.append(
            CheckResult(
                check_key="agents.identity_coherence",
                status="warn",
                message=f"Could not run identity coherence check: {str(e)[:120]}",
                details={"error": str(e)},
            )
        )

    return results


# Monkey-patch the methods into the class
# This avoids modifying the class definition directly and keeps this code together
PlatformIntegrityService._check_agent_health = lambda self, *, scope, ecosystem_id: _check_agent_health_impl(
    self.db, scope=scope, ecosystem_id=ecosystem_id
)
PlatformIntegrityService._check_agent_identity_coherence = lambda self, *, scope, ecosystem_id: _check_agent_identity_coherence_impl(
    self.db, scope=scope, ecosystem_id=ecosystem_id
)
PlatformIntegrityService._check_degradation_states = lambda self, *, scope, ecosystem_id: _check_degradation_states_impl(
    self.db, scope=scope, ecosystem_id=ecosystem_id
)
PlatformIntegrityService._check_simulation_health = lambda self, *, scope: _check_simulation_health_impl(
    self.db, scope=scope
)


def _check_consent_convergence_impl(
    db: Session,
    *,
    scope: IntegrityScope,
    ecosystem_id: Optional[int],
) -> List[CheckResult]:
    """Surface pending / stalled agent consent records.

    Reset-time auto-trigger of ``initiate_agent_onboarding.delay()`` is
    unreliable at scale — the 5-retry budget exhausts before the
    seeding-gate clears for 60+ agent installs, leaving consent
    records sitting at ``pending`` with no observable failure. This
    check makes that state visible and routes operators to the
    convergence recovery surface.

    Status mapping:
      pass — no pending/in_progress records (all agents reached a
             terminal consent state)
      warn — non-zero pending/in_progress but small (≤ 5%) of total
      fail — pending/in_progress exceed 5% of total seeded agents OR
             any record has been stalled > 1 hour

    The fail bar is intentionally high. Pending records are a normal
    transient state immediately after seed; this check fires when
    the platform has stopped converging.
    """
    from datetime import datetime, timezone, timedelta
    from modules.models import Agent, AgentConsentRecord

    try:
        # Total non-system agents (the universe that's subject to consent).
        # System agents are exempt by design — counting them inflates the
        # denominator and hides real warnings.
        q_agents = db.query(Agent)
        if scope == "ecosystem" and ecosystem_id is not None:
            q_agents = q_agents.filter(Agent.ecosystem_id == ecosystem_id)
        total_agents = q_agents.count()

        # Consent record breakdown
        q_consents = db.query(AgentConsentRecord)
        if scope == "ecosystem" and ecosystem_id is not None:
            q_consents = q_consents.join(Agent, Agent.id == AgentConsentRecord.agent_id).filter(
                Agent.ecosystem_id == ecosystem_id
            )

        pending = q_consents.filter(AgentConsentRecord.consent_status == "pending").count()
        in_progress = q_consents.filter(AgentConsentRecord.consent_status == "in_progress").count()

        # Detect stalls — in_progress with no updated_at progress in 1 h
        stall_cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
        stalled = q_consents.filter(
            AgentConsentRecord.consent_status == "in_progress",
            AgentConsentRecord.updated_at < stall_cutoff,
        ).count()

        outstanding = pending + in_progress
        if total_agents == 0:
            ratio = 0.0
        else:
            ratio = outstanding / total_agents

        if outstanding == 0:
            return [CheckResult(
                check_key="consent.convergence",
                status="pass",
                message="All consent records reached a terminal state.",
                details={
                    "total_agents": total_agents,
                    "pending": 0,
                    "in_progress": 0,
                    "stalled": 0,
                },
                recommendations=[],
            )]

        status: IntegrityStatus = "warn"
        recommendations = [
            "Run `docker exec laborforge-dev-api-1 python "
            "/app/scripts/run_consent_convergence.py` to drive pending "
            "records to a terminal state.",
        ]
        message = (
            f"{outstanding} consent records outstanding "
            f"({pending} pending + {in_progress} in_progress, "
            f"{stalled} stalled > 1h) — {ratio:.0%} of {total_agents} agents."
        )
        if ratio > 0.05 or stalled > 0:
            status = "fail"
            if stalled > 0:
                recommendations.insert(0,
                    f"{stalled} in_progress records haven't advanced in over "
                    "an hour — likely a stuck Celery task or expired lock.")

        return [CheckResult(
            check_key="consent.convergence",
            status=status,
            message=message,
            details={
                "total_agents": total_agents,
                "pending": pending,
                "in_progress": in_progress,
                "stalled": stalled,
                "outstanding_ratio": round(ratio, 4),
            },
            recommendations=recommendations,
        )]
    except Exception as e:
        return [CheckResult(
            check_key="consent.convergence",
            status="fail",
            message="Consent convergence check failed to execute.",
            details={"error": str(e)},
            recommendations=[
                "Inspect logs; this check reads agent_consent_records and "
                "agents tables, both of which should be present after seed."
            ],
        )]


PlatformIntegrityService._check_consent_convergence = lambda self, *, scope, ecosystem_id: _check_consent_convergence_impl(
    self.db, scope=scope, ecosystem_id=ecosystem_id
)


# Backwards compatibility alias
SystemIntegrityService = PlatformIntegrityService
