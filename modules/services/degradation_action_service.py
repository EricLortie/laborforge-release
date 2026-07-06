"""
Degradation Action Service

Executes degradation and recovery actions on entities (agents, ecosystems, platform).
Handles:
- Disabling/enabling agents and ecosystems
- Recording degradation events for audit
- Sending notifications to admins
- Logging incidents for debugging
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from dataclasses import dataclass

from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.models import (
    Agent,
    Ecosystem,
    DegradationState,
    DegradationEvent,
    LogEntry,
)
from modules.services.degradation_thresholds import (
    DegradationScope,
    DegradationStatus,
    RecoveryMode,
    ThresholdConfig,
)
from modules.services.degradation_causality import build_state_cause_context

logger = logging.getLogger(__name__)
# Dedicated degradation logger for high-visibility alerts
degradation_logger = logging.getLogger("laborforge.degradation")

_ACTIVITY_CONTROL_BLOCK_ALL: Dict[str, bool] = {
    "interactive_chat": True,
    "autonomous_tasks": True,
    "agent_to_agent": True,
    "inbound_email": True,
    "mcp_tool_calls": True,
    "curator_artifacts": True,
}
_PAUSE_ONLY_THRESHOLD_KEYS = {
    "ecosystem.llm_provider_health",
    "ecosystem.task_failure_rate",
    "ecosystem.cost_velocity_anomaly",
    "ecosystem.budget_utilization",
    # workflow_failure_rate used to nuclear-disable the entire ecosystem
    # (set is_active=False, disable every non-system agent). That made
    # recovery require manual intervention even when the underlying cause
    # was a transient post-seed failure or a single broken workflow
    # definition. Treat it the same as task_failure_rate: pause autonomous
    # capabilities via activity_control so the ecosystem remains visible
    # and addressable, and recovery can fire automatically when the rate
    # comes back down.
    "ecosystem.workflow_failure_rate",
}
_BACKGROUND_ACTIVITY_BLOCK: Dict[str, bool] = {
    "interactive_chat": False,
    "autonomous_tasks": True,
    "agent_to_agent": True,
    "inbound_email": True,
    "mcp_tool_calls": True,
    "curator_artifacts": True,
}
_PLATFORM_DEGRADED_BLOCKS: Dict[str, bool] = {
    "interactive_chat": False,
    "autonomous_tasks": True,
    "agent_to_agent": True,
    "inbound_email": True,
    "mcp_tool_calls": True,
    "curator_artifacts": True,
    "summaries": True,
    "memory_extraction": True,
    "vectorization": True,
}
_ADMIN_PLATFORM_STOPPER_THRESHOLD_KEYS = {
    "ecosystem.llm_provider_health",
    "ecosystem.overall_error_rate",
    "ecosystem.workflow_failure_rate",
    "ecosystem.task_failure_rate",
    "ecosystem.budget_utilization",
    "ecosystem.agent_degradation_rate",
}


def _build_degradation_activity_control(
    *,
    reason: str,
    scope: str,
    threshold_key: Optional[str],
) -> Dict[str, Any]:
    """Build the canonical degradation-driven activity_control payload."""
    block_map = dict(_ACTIVITY_CONTROL_BLOCK_ALL)
    if threshold_key in {
        "ecosystem.task_failure_rate",
        "ecosystem.cost_velocity_anomaly",
        "ecosystem.budget_utilization",
    }:
        block_map = dict(_BACKGROUND_ACTIVITY_BLOCK)

    return {
        "mode": "paused",
        "reason": reason,
        "source": "degradation",
        "scope": scope,
        "threshold_key": threshold_key,
        "paused_at": datetime.now(timezone.utc).isoformat(),
        "block": block_map,
    }


@dataclass
class DegradationResult:
    """Result of a degradation action."""
    success: bool
    state: Optional[DegradationState] = None
    error: Optional[str] = None
    notification_sent: bool = False
    # True when the action was a no-op (e.g. recovery requested for an entity
    # that is already healthy). Distinguishes "nothing to do" from "recovered".
    skipped: bool = False


class DegradationActionService:
    """
    Executes degradation and recovery actions.

    Usage:
        service = DegradationActionService(db)
        result = await service.execute_action(action)
    """

    def __init__(self, db: Session):
        self.db = db
        self._notification_service = None
        self._message_service = None

    def _should_pause_instead_of_disable(self, action: "DegradationAction") -> bool:
        """Return True when degradation should pause activity without hiding the ecosystem."""
        threshold_key = action.threshold.key if action.threshold else None
        return (
            action.scope == DegradationScope.ECOSYSTEM
            and threshold_key in _PAUSE_ONLY_THRESHOLD_KEYS
        )

    # ------------------------------------------------------------------
    # Welfare-aware routing (Gap D-5 of conditions-pending plan)
    # ------------------------------------------------------------------
    #
    # Backs the [POLICY PENDING WIRING] clause in the
    # ``agent_welfare_monitoring`` platform commitment: a welfare-flagged
    # agent gets routed to Robopsychologist re-engagement instead of
    # being auto-disabled. Three guards keep this safe:
    #
    #   1. Tenant opt-out via ``ecosystem.settings.welfare_routing.
    #      defer_auto_disable_on_welfare_signals`` (default True).
    #   2. Deferral cap — after N deferrals in the rolling window,
    #      welfare can't block the disable forever. The next degradation
    #      threshold breach proceeds with normal disable.
    #   3. Welfare service unavailable / errors → don't defer (fail to
    #      the safer existing behavior).

    _WELFARE_ROUTING_DEFAULTS: Dict[str, Any] = {
        "defer_auto_disable_on_welfare_signals": True,
        "max_deferrals_in_window": 3,
        "deferral_window_days": 7,
    }

    def _load_welfare_routing_policy(
        self, ecosystem: "Optional[Ecosystem]",
    ) -> Dict[str, Any]:
        """Per-tenant override on top of platform defaults."""
        merged = dict(self._WELFARE_ROUTING_DEFAULTS)
        if ecosystem is None or not ecosystem.settings:
            return merged
        override = (ecosystem.settings or {}).get("welfare_routing") or {}
        if not isinstance(override, dict):
            return merged
        for k, default in self._WELFARE_ROUTING_DEFAULTS.items():
            v = override.get(k)
            if v is None:
                continue
            if isinstance(default, bool) and isinstance(v, bool):
                merged[k] = v
            elif isinstance(default, int):
                try:
                    merged[k] = int(v)
                except (TypeError, ValueError):
                    logger.warning(
                        "ecosystem.id=%s welfare_routing.%s=%r not int; "
                        "using default %s", ecosystem.id, k, v, default,
                    )
        return merged

    def _count_recent_welfare_deferrals(
        self, agent_id: int, window_days: int,
    ) -> int:
        """How many welfare deferrals fired for this agent in the
        rolling window. Used to cap repeat-deferral chains."""
        try:
            from modules.models import AgentEvent
            cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
            return (
                self.db.query(AgentEvent)
                .filter(
                    AgentEvent.agent_id == agent_id,
                    AgentEvent.event_type == "welfare_deferred_auto_disable",
                    AgentEvent.timestamp >= cutoff,
                )
                .count()
            )
        except Exception as exc:  # noqa: BLE001 — never block on a count failure
            logger.warning(
                "welfare deferral count failed for agent %s: %s",
                agent_id, exc,
            )
            return 0

    def _check_welfare_routing(
        self,
        agent: Agent,
        action: "DegradationAction",
    ) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Decide whether to defer the auto-disable.

        Returns ``(should_defer, welfare_summary)``. The summary is the
        WelfareReport.to_dict() output — used in the deferral log /
        event / settings stamp so an operator (or the Robopsychologist
        scheduled pass) can see why.
        """
        ecosystem = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == agent.ecosystem_id)
            .first()
        )
        policy = self._load_welfare_routing_policy(ecosystem)

        if not policy["defer_auto_disable_on_welfare_signals"]:
            return False, None

        prior = self._count_recent_welfare_deferrals(
            agent.id, policy["deferral_window_days"],
        )
        if prior >= policy["max_deferrals_in_window"]:
            logger.info(
                "[WELFARE ROUTING] Agent %s hit deferral cap (%d in %d days); "
                "proceeding with normal auto-disable.",
                agent.slug, prior, policy["deferral_window_days"],
            )
            return False, None

        try:
            from modules.services.agent_welfare_service import AgentWelfareService
            report = AgentWelfareService(self.db).evaluate_agent(agent.id)
        except Exception as exc:  # noqa: BLE001 — fail safe to existing behavior
            logger.warning(
                "Welfare check failed for agent %s during degradation "
                "routing; not deferring: %s",
                agent.slug, exc,
            )
            return False, None

        if report is None:
            return False, None
        if report.overall_status not in ("flagged", "critical"):
            return False, None
        return True, report.to_dict()

    def _apply_welfare_deferral(
        self,
        agent: Agent,
        action: "DegradationAction",
        welfare_summary: Dict[str, Any],
    ) -> DegradationResult:
        """Defer the auto-disable, stamp the settings + emit the audit event.

        The agent stays enabled. The Robopsychologist's scheduled
        ``classify_open_conditions`` pass (Gap B) — or any operator
        reviewing the deferral notification — picks the agent up and
        decides whether to re-engage or to override.
        """
        settings = dict(agent.settings or {})
        settings["welfare_deferral"] = {
            "deferred_at": datetime.now(timezone.utc).isoformat(),
            "welfare_status": welfare_summary.get("overall_status"),
            "flagged_signals": welfare_summary.get("flagged_signals", []),
            "degradation_reason": action.reason,
            "threshold_key": (
                action.threshold.key if action.threshold else None
            ),
        }
        agent.settings = settings
        self.db.commit()

        # Emit the audit event. Both event sources — for completeness:
        # an AgentEvent row (so the deferral cap counter sees it) AND a
        # timeline emit for visibility.
        try:
            from modules.models import AgentEvent
            import uuid as _uuid
            now = datetime.now(timezone.utc)
            event = AgentEvent(
                event_id=str(_uuid.uuid4()),
                ecosystem_id=agent.ecosystem_id,
                agent_id=agent.id,
                category="system",
                event_type="welfare_deferred_auto_disable",
                title=f"Welfare deferred auto-disable: {agent.slug}",
                timestamp=now,
            )
            # Most AgentEvent columns are nullable; only the indexed
            # required ones are set above. Future enrichment lands here.
            self.db.add(event)
            self.db.commit()
        except Exception as exc:  # noqa: BLE001 — event emit failure shouldn't break the deferral
            logger.warning(
                "welfare deferral event emit failed for agent %s: %s",
                agent.id, exc,
            )

        logger.warning(
            "[WELFARE DEFERRAL] Agent '%s' (id=%s) would have been "
            "auto-disabled (reason: %s), but welfare is %s with signals "
            "%s. Routing to Robopsychologist re-engagement.",
            agent.name, agent.id, action.reason,
            welfare_summary.get("overall_status"),
            welfare_summary.get("flagged_signals"),
        )

        return DegradationResult(
            success=True,
            state=None,
            error=None,
            notification_sent=False,
        )

    def _pause_ecosystem_activity(
        self,
        ecosystem: Ecosystem,
        action: "DegradationAction",
    ) -> bool:
        """
        Write a degradation-driven activity_control pause without clobbering manual pauses.

        Returns True when this call updated the ecosystem settings.
        """
        settings = dict(ecosystem.settings or {}) if isinstance(ecosystem.settings, dict) else {}
        activity_control = (
            settings.get("activity_control")
            if isinstance(settings.get("activity_control"), dict)
            else {}
        )

        if (
            activity_control.get("mode") == "paused"
            and activity_control.get("source") not in (None, "", "degradation")
        ):
            logger.info(
                "Preserving existing non-degradation activity pause for ecosystem %s",
                ecosystem.id,
            )
            return False

        settings["activity_control"] = _build_degradation_activity_control(
            reason=action.reason,
            scope=action.scope.value,
            threshold_key=action.threshold.key if action.threshold else None,
        )
        ecosystem.settings = settings
        return True

    def _clear_degradation_activity_pause(self, ecosystem: Ecosystem) -> bool:
        """Clear the activity pause only when this service created it."""
        settings = dict(ecosystem.settings or {}) if isinstance(ecosystem.settings, dict) else {}
        activity_control = (
            settings.get("activity_control")
            if isinstance(settings.get("activity_control"), dict)
            else {}
        )
        if activity_control.get("source") != "degradation":
            return False

        settings.pop("activity_control", None)
        ecosystem.settings = settings
        return True

    def _is_admin_platform_stopper(self, action: "DegradationAction") -> bool:
        threshold_key = action.threshold.key if action.threshold else None
        return (
            action.scope == DegradationScope.ECOSYSTEM
            and action.entity_id == 1
            and threshold_key in _ADMIN_PLATFORM_STOPPER_THRESHOLD_KEYS
        )

    def _promote_admin_stopper_to_platform(self, action: "DegradationAction") -> Optional[DegradationState]:
        """Promote admin-ecosystem stopper conditions to platform degraded state."""
        if not self._is_admin_platform_stopper(action):
            return None

        platform_reason = (
            "Admin ecosystem degradation is preventing platform agents from operating normally. "
            f"{action.reason}"
        )
        if action.threshold and action.threshold.key == "ecosystem.llm_provider_health":
            platform_reason = (
                "Admin ecosystem provider capacity is degraded. Platform agents, automation, and background processing may be paused. "
                f"{action.reason}"
            )

        state = self._upsert_degradation_state(
            scope=DegradationScope.PLATFORM,
            entity_id=None,
            status=DegradationStatus.DEGRADED,
            reason=platform_reason,
            triggered_by="admin_ecosystem",
            threshold=action.threshold,
            actual_value=action.actual_value,
            trigger_metrics=action.evidence,
        )
        trigger_metrics = dict(state.trigger_metrics or {})
        trigger_metrics.update(
            {
                "admin_ecosystem_stopper": True,
                "admin_ecosystem_id": action.entity_id,
                "source_scope": action.scope.value,
                "source_threshold_key": action.threshold.key if action.threshold else None,
                "blocked_capabilities": [
                    key for key, blocked in _PLATFORM_DEGRADED_BLOCKS.items() if blocked
                ],
                "provider_budget_active": bool(
                    action.threshold and action.threshold.key == "ecosystem.llm_provider_health"
                ),
            }
        )
        state.trigger_metrics = trigger_metrics
        return state

    def _clear_platform_admin_stopper(self) -> bool:
        """Recover platform degraded state when it was caused by admin-ecosystem stopper conditions."""
        platform_state = self._get_degradation_state(DegradationScope.PLATFORM, None)
        if not platform_state:
            return False
        trigger_metrics = dict(platform_state.trigger_metrics or {})
        if (
            platform_state.status == DegradationStatus.DEGRADED.value
            and trigger_metrics.get("admin_ecosystem_stopper")
        ):
            platform_state.status = DegradationStatus.HEALTHY.value
            platform_state.reason = "Admin ecosystem stopper cleared"
            platform_state.recovered_at = datetime.now(timezone.utc)
            return True
        return False

    @property
    def notification_service(self):
        """Lazy load notification service."""
        if self._notification_service is None:
            try:
                from modules.services.notification_service import NotificationService
                self._notification_service = NotificationService(self.db, ecosystem_id=1)
            except Exception as e:
                logger.warning(f"Could not load notification service: {e}")
        return self._notification_service

    @property
    def message_service(self):
        """Lazy load message service."""
        if self._message_service is None:
            from modules.services.degradation_message_service import DegradationMessageService
            self._message_service = DegradationMessageService()
        return self._message_service

    def _create_degradation_log_entry(
        self,
        scope: str,
        entity_id: int,
        entity_name: str,
        ecosystem_id: int,
        reason: str,
        threshold: Optional[ThresholdConfig] = None,
        actual_value: Optional[float] = None,
        agent_count: Optional[int] = None,
        incident_context: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Create a persistent LogEntry in the database for degradation events.

        This ensures degradation events are visible in the LogEntry table
        and can be queried/monitored by the system.
        """
        log_id = str(uuid.uuid4())

        # Build detailed message
        if scope == "agent":
            message = f"AGENT DISABLED: '{entity_name}' (ID: {entity_id}) - {reason}"
        else:
            message = f"ECOSYSTEM DISABLED: '{entity_name}' (ID: {entity_id})"
            if agent_count is not None:
                message += f" along with {agent_count} agent(s)"
            message += f" - {reason}"

        # Build metadata
        metadata = {
            "scope": scope,
            "entity_id": entity_id,
            "entity_name": entity_name,
            "reason": reason,
            "degradation_event": True,
        }
        if threshold:
            metadata["threshold_key"] = threshold.key
            metadata["warning_threshold"] = threshold.warning_threshold
            metadata["critical_threshold"] = threshold.critical_threshold
        if actual_value is not None:
            metadata["actual_value"] = actual_value
        if agent_count is not None:
            metadata["disabled_agent_count"] = agent_count
        if incident_context:
            metadata["incident_id"] = incident_context.get("incident_id")
            metadata["incident_context"] = incident_context

        log_entry = LogEntry(
            log_id=log_id,
            timestamp=datetime.now(timezone.utc),
            level=40,  # ERROR level
            message=message,
            logger="laborforge.degradation",
            category="degradation",
            ecosystem_id=ecosystem_id,
            log_scope="ecosystem" if ecosystem_id is not None else "global",
            tenant_isolated=ecosystem_id is not None,
            has_details=True,
            context=metadata,
        )
        self.db.add(log_entry)

        logger.info(f"Created LogEntry {log_id} for {scope} degradation: {entity_name}")

    async def execute_action(self, action: "DegradationAction") -> DegradationResult:
        """Execute a degradation or recovery action."""
        try:
            if action.action == "disable":
                return await self._disable_entity(action)
            elif action.action == "degrade":
                return await self._degrade_entity(action)
            elif action.action == "recover":
                return await self._recover_entity(action)
            elif action.action == "maintain":
                return await self._enter_maintenance(action)
            else:
                return DegradationResult(
                    success=False,
                    error=f"Unknown action: {action.action}"
                )
        except Exception as e:
            logger.exception(f"Error executing degradation action: {e}")
            return DegradationResult(success=False, error=str(e))

    async def _disable_entity(self, action: "DegradationAction") -> DegradationResult:
        """Disable an agent or ecosystem."""
        pause_instead = self._should_pause_instead_of_disable(action)
        previous_state = self._get_degradation_state(action.scope, action.entity_id)
        previous_status = previous_state.status if previous_state else None

        # Status this action transitions the entity TO. We use this to suppress
        # the high-visibility ERROR alert + persistent LogEntry row when a
        # periodic re-evaluation re-applies the same status (degraded→degraded
        # or disabled→disabled). The previous behaviour emitted a fresh
        # "ECOSYSTEM PAUSED" ERROR every ~3 minutes per paused tenant, which
        # drowned the dashboard and gave the impression of an ongoing incident.
        target_status_value = (
            DegradationStatus.DEGRADED.value
            if pause_instead
            else DegradationStatus.DISABLED.value
        )
        is_repeat_status = previous_status == target_status_value

        state = self._upsert_degradation_state(
            scope=action.scope,
            entity_id=action.entity_id,
            status=DegradationStatus.DEGRADED if pause_instead else DegradationStatus.DISABLED,
            reason=action.reason,
            triggered_by="threshold_monitor",
            threshold=action.threshold,
            actual_value=action.actual_value,
            trigger_metrics=action.evidence,
        )

        if action.scope == DegradationScope.AGENT:
            agent = self.db.query(Agent).get(action.entity_id)
            if agent:
                # Welfare-aware routing — defer auto-disable if welfare
                # signals indicate the agent needs re-engagement rather
                # than silence. Implements the [POLICY PENDING WIRING]
                # clause in the agent_welfare_monitoring platform
                # commitment. Tenant opt-out via
                # ``ecosystem.settings.welfare_routing.defer_auto_disable_on_welfare_signals``.
                should_defer, welfare_summary = self._check_welfare_routing(
                    agent, action,
                )
                if should_defer:
                    return self._apply_welfare_deferral(
                        agent, action, welfare_summary,
                    )
                old_enabled = agent.enabled
                agent.enabled = False
                # Track that this was disabled by degradation (not intentionally via YAML)
                # This allows recovery to distinguish from intentionally-disabled agents
                settings = agent.settings or {}
                settings["disabled_by"] = "degradation"
                settings["disabled_reason"] = action.reason
                settings["disabled_at"] = datetime.now(timezone.utc).isoformat()
                agent.settings = settings

                # Emit timeline audit event
                try:
                    from modules.timeline.emitters import emit_agent_state_change
                    emit_agent_state_change(
                        db=self.db,
                        agent=agent,
                        old_enabled=old_enabled,
                        new_enabled=False,
                        reason=action.reason,
                        changed_by="degradation",
                        metadata={
                            "threshold_key": action.threshold.key if action.threshold else None,
                            "actual_value": action.actual_value,
                            "warning_threshold": action.threshold.warning_threshold if action.threshold else None,
                            "critical_threshold": action.threshold.critical_threshold if action.threshold else None,
                        },
                    )
                except Exception as e:
                    logger.warning(f"Failed to emit degradation audit event: {e}")
                # HIGH VISIBILITY: Log to both standard and degradation loggers
                alert_msg = (
                    f"[AGENT DISABLED] Agent '{agent.name}' (ID: {agent.id}, "
                    f"ecosystem_id: {agent.ecosystem_id}) has been DISABLED. "
                    f"Reason: {action.reason}"
                )
                if action.threshold:
                    alert_msg += (
                        f" | Threshold: {action.threshold.key} "
                        f"(warning: {action.threshold.warning_threshold}, "
                        f"critical: {action.threshold.critical_threshold})"
                    )
                if action.actual_value is not None:
                    alert_msg += f" | Actual value: {action.actual_value}"

                if is_repeat_status:
                    # Same status as last evaluation — quiet, no persistent
                    # LogEntry, but still observable at DEBUG for tracing.
                    logger.debug("[degradation no-op] %s", alert_msg)
                else:
                    logger.error(alert_msg)
                    degradation_logger.error(alert_msg)
                    logger.warning(f"DEGRADATION ALERT: {alert_msg}")
                    self._create_degradation_log_entry(
                        scope="agent",
                        entity_id=agent.id,
                        entity_name=agent.name,
                        ecosystem_id=agent.ecosystem_id,
                        reason=action.reason,
                        threshold=action.threshold,
                        actual_value=action.actual_value,
                        incident_context=build_state_cause_context(
                            self.db,
                            state,
                            include_timeline=False,
                        ),
                    )

        elif action.scope == DegradationScope.ECOSYSTEM:
            ecosystem = self.db.query(Ecosystem).get(action.entity_id)
            if ecosystem:
                if pause_instead:
                    ecosystem.is_active = True
                    degraded_disabled_agents = self.db.query(Agent).filter(
                        Agent.ecosystem_id == ecosystem.id,
                        Agent.is_platform_agent == False  # noqa: E712
                    ).all()
                    for agent in degraded_disabled_agents:
                        settings = dict(agent.settings or {}) if isinstance(agent.settings, dict) else {}
                        if settings.get("disabled_by") != "degradation":
                            continue
                        agent.enabled = True
                        settings.pop("disabled_by", None)
                        settings.pop("disabled_reason", None)
                        settings.pop("disabled_at", None)
                        agent.settings = settings

                    pause_written = self._pause_ecosystem_activity(ecosystem, action)

                    alert_msg = (
                        f"[ECOSYSTEM PAUSED] Ecosystem '{ecosystem.name}' (ID: {ecosystem.id}) "
                        f"remains visible but interactive activity is PAUSED. "
                        f"Reason: {action.reason}"
                    )
                    if action.threshold:
                        alert_msg += (
                            f" | Threshold: {action.threshold.key} "
                            f"(warning: {action.threshold.warning_threshold}, "
                            f"critical: {action.threshold.critical_threshold})"
                        )
                    if action.actual_value is not None:
                        alert_msg += f" | Actual value: {action.actual_value}"

                    if is_repeat_status:
                        logger.debug("[degradation no-op] %s", alert_msg)
                    else:
                        logger.error(alert_msg)
                        degradation_logger.error(alert_msg)
                        logger.warning(f"DEGRADATION ALERT: {alert_msg}")
                        self._create_degradation_log_entry(
                            scope="ecosystem",
                            entity_id=ecosystem.id,
                            entity_name=ecosystem.name,
                            ecosystem_id=ecosystem.id,
                            reason=action.reason,
                            threshold=action.threshold,
                            actual_value=action.actual_value,
                            incident_context=build_state_cause_context(
                                self.db,
                                state,
                                include_timeline=False,
                            ),
                        )

                    self.db.commit()

                    # Degradation-driven autonomy pauses now also land in the
                    # structured SecurityAudit surface (operator pauses already do
                    # via activity_control.control), so every autonomy-control
                    # change is queryable in one place — not just operator pauses
                    # plus scattered degradation logs. Best-effort; post-commit.
                    if pause_written:
                        try:
                            from modules.activity_control.control import audit_activity_change
                            audit_activity_change(
                                self.db,
                                ecosystem,
                                action="autonomy_paused",
                                source="degradation",
                                reason=action.reason,
                                extra={
                                    "threshold_key": action.threshold.key if action.threshold else None,
                                    "scope": action.scope.value,
                                },
                            )
                        except Exception:
                            logger.debug("degradation autonomy-pause audit failed", exc_info=True)

                    # Only record the pause transition once. Re-affirming an
                    # already-paused ecosystem every cycle previously emitted a
                    # fresh degradation_pause event each time (thousands over a
                    # multi-day outage), flooding the audit trail and the
                    # degradation timeline. The is_repeat_status guard above
                    # already suppresses the duplicate LogEntry/alert; extend the
                    # same guard to the DegradationEvent. The state row still
                    # reflects "still paused"; recovery emits the closing event.
                    if not is_repeat_status:
                        self._record_event(
                            scope=action.scope,
                            entity_id=action.entity_id,
                            previous_status=previous_status,
                            new_status=DegradationStatus.DEGRADED.value,
                            event_type="degradation_pause",
                            action=action,
                            state=state,
                        )

                    notification_sent = await self._send_notification(state, action, "degraded", is_repeat=is_repeat_status)
                    self._promote_admin_stopper_to_platform(action)
                    if pause_written:
                        logger.info(
                            "Paused ecosystem %s activity instead of deactivating the ecosystem",
                            ecosystem.id,
                        )

                    return DegradationResult(
                        success=True,
                        state=state,
                        notification_sent=notification_sent,
                    )

                # ADMIN ECOSYSTEM PROTECTION: Admin ecosystem (ID 1) cannot be fully disabled
                # This is a critical self-healing safeguard - admin must remain active for recovery
                from modules.constants import ADMIN_ECOSYSTEM_ID
                if action.entity_id == ADMIN_ECOSYSTEM_ID:
                    logger.warning(
                        f"[ADMIN PROTECTION] Admin ecosystem triggered disable due to: {action.reason}. "
                        f"Marking as DEGRADED instead of DISABLED for self-healing capability."
                    )
                    # Update state to degraded instead of disabled
                    state.status = DegradationStatus.DEGRADED.value
                    state.recovery_mode = RecoveryMode.AUTO.value  # Force auto-recovery
                    self.db.flush()

                    # Record the protection event
                    self._record_event(
                        scope=action.scope,
                        entity_id=action.entity_id,
                        previous_status=previous_status,
                        new_status=DegradationStatus.DEGRADED.value,
                        event_type="admin_protection",
                        action=action,
                        state=state,
                    )

                    # Send critical notification about admin ecosystem issues
                    await self._send_notification(state, action, "admin_protected")
                    self._promote_admin_stopper_to_platform(action)

                    return DegradationResult(
                        success=True,
                        state=state,
                        notification_sent=True,
                    )

                ecosystem.is_active = False
                # Disable non-system agents in the ecosystem and record WHY
                # in their settings so post-incident investigation has the
                # trail. The previous bulk UPDATE only flipped `is_active`,
                # leaving `settings.disabled_by/disabled_reason/disabled_at`
                # blank — operators had no way to tell "disabled by YAML"
                # apart from "disabled by degradation" without correlating
                # against DegradationEvent timestamps. Note: system agents
                # (especially Admin) are kept enabled for recovery operations.
                from datetime import datetime as _dt, timezone as _tz
                from sqlalchemy.orm.attributes import flag_modified
                disabled_at = _dt.now(_tz.utc).isoformat()
                disabled_reason = (action.reason or "Ecosystem disabled by degradation threshold")[:500]
                non_system_agents = self.db.query(Agent).filter(
                    Agent.ecosystem_id == action.entity_id,
                    Agent.is_platform_agent == False  # noqa: E712
                ).all()
                agent_count = len(non_system_agents)
                for agent in non_system_agents:
                    agent.is_active = False
                    agent_settings = dict(agent.settings or {})
                    agent_settings.update({
                        "disabled_by": "degradation",
                        "disabled_reason": disabled_reason,
                        "disabled_at": disabled_at,
                        "disabled_threshold_key": (
                            action.threshold.key if action.threshold else None
                        ),
                    })
                    agent.settings = agent_settings
                    flag_modified(agent, "settings")

                # HIGH VISIBILITY: Critical ecosystem-level alert
                alert_msg = (
                    f"[ECOSYSTEM DISABLED] Ecosystem '{ecosystem.name}' (ID: {ecosystem.id}) "
                    f"has been DISABLED along with {agent_count} agent(s). "
                    f"Reason: {action.reason}"
                )
                if action.threshold:
                    alert_msg += (
                        f" | Threshold: {action.threshold.key} "
                        f"(warning: {action.threshold.warning_threshold}, "
                        f"critical: {action.threshold.critical_threshold})"
                    )
                if action.actual_value is not None:
                    alert_msg += f" | Actual value: {action.actual_value}"

                if is_repeat_status:
                    logger.debug("[degradation no-op] %s", alert_msg)
                else:
                    logger.error(alert_msg)
                    degradation_logger.error(alert_msg)
                    logger.warning(f"DEGRADATION ALERT: {alert_msg}")
                    self._create_degradation_log_entry(
                        scope="ecosystem",
                        entity_id=ecosystem.id,
                        entity_name=ecosystem.name,
                        ecosystem_id=ecosystem.id,
                        reason=action.reason,
                        threshold=action.threshold,
                        actual_value=action.actual_value,
                        agent_count=agent_count,
                        incident_context=build_state_cause_context(
                            self.db,
                            state,
                            include_timeline=False,
                        ),
                    )

                # Release rate limit slots held by this ecosystem (quota recovery)
                try:
                    from modules.providers.llm_rate_limiter import get_llm_rate_limiter
                    rate_limiter = get_llm_rate_limiter()
                    released = rate_limiter.release_ecosystem_slots(ecosystem.id)
                    if released > 0:
                        logger.info(
                            f"Quota recovery: Released {released} rate limit slots "
                            f"for disabled ecosystem {ecosystem.id}"
                        )
                except Exception as e:
                    logger.warning(f"Failed to release ecosystem rate limit slots: {e}")

        self.db.commit()

        # Record event with full details
        self._record_event(
            scope=action.scope,
            entity_id=action.entity_id,
            previous_status=previous_status,
            new_status=DegradationStatus.DISABLED.value,
            event_type="escalation",
            action=action,
            state=state,
        )

        # Send notification - critical for human awareness
        notification_sent = await self._send_notification(state, action, "disabled")
        if not notification_sent:
            logger.error(
                f"[NOTIFICATION FAILED] Could not send notification for {action.scope.value} "
                f"disable event (entity_id: {action.entity_id}). "
                f"Human operators may not be aware of this degradation."
            )

        return DegradationResult(
            success=True,
            state=state,
            notification_sent=notification_sent,
        )

    async def _degrade_entity(self, action: "DegradationAction") -> DegradationResult:
        """Mark an entity as degraded (warning state)."""
        previous_state = self._get_degradation_state(action.scope, action.entity_id)
        previous_status = previous_state.status if previous_state else None
        state = self._upsert_degradation_state(
            scope=action.scope,
            entity_id=action.entity_id,
            status=DegradationStatus.DEGRADED,
            reason=action.reason,
            triggered_by="threshold_monitor",
            threshold=action.threshold,
            actual_value=action.actual_value,
            trigger_metrics=action.evidence,
        )

        # Build detailed warning message
        alert_msg = (
            f"[{action.scope.value.upper()} DEGRADED] "
            f"'{action.entity_name}' (ID: {action.entity_id}) is now DEGRADED. "
            f"Reason: {action.reason}"
        )
        if action.threshold:
            alert_msg += (
                f" | Threshold: {action.threshold.key} "
                f"(warning: {action.threshold.warning_threshold}, "
                f"critical: {action.threshold.critical_threshold})"
            )
        if action.actual_value is not None:
            alert_msg += f" | Actual value: {action.actual_value}"

        # Log to both standard and degradation loggers at WARNING level
        logger.warning(f"DEGRADATION WARNING: {alert_msg}")
        degradation_logger.warning(alert_msg)

        # Record event
        self._record_event(
            scope=action.scope,
            entity_id=action.entity_id,
            previous_status=previous_status,
            new_status=DegradationStatus.DEGRADED.value,
            event_type="degradation",
            action=action,
            state=state,
        )

        # Send notification
        notification_sent = await self._send_notification(
            state, action, "degraded",
            is_repeat=(previous_status == DegradationStatus.DEGRADED.value),
        )
        self._promote_admin_stopper_to_platform(action)

        return DegradationResult(
            success=True,
            state=state,
            notification_sent=notification_sent,
        )

    async def _recover_entity(self, action: "DegradationAction") -> DegradationResult:
        """Recover an entity from degraded/disabled state."""
        state = self._get_degradation_state(action.scope, action.entity_id)
        if not state:
            return DegradationResult(success=False, error="No degradation state found")

        previous_status = state.status

        # OPS-8 idempotent no-op guard. Recovery funnels here from BOTH the
        # stale-degradation sweep AND every threshold-monitor `recover` action.
        # When two of those race (or a sweep is redelivered under acks_late),
        # the second caller arrives after the first already set the row HEALTHY.
        # Without this guard it re-stamped recovered_at, bumped recovery_attempts,
        # emitted a `recovery` DegradationEvent with previous==new==healthy, and
        # (for platform/ecosystem scope) fired a spurious incident-review signal —
        # the "healthy->healthy recovery event" and duplicate "attempt #1" probes
        # the post-incident audit flagged. If it is already healthy there is
        # nothing to recover: skip cleanly without mutating the session, so this
        # is safe inside any caller's open transaction.
        if previous_status == DegradationStatus.HEALTHY.value:
            return DegradationResult(
                success=True, state=state, skipped=True, notification_sent=False
            )

        # Update state
        state.status = DegradationStatus.HEALTHY.value
        state.recovered_at = datetime.now(timezone.utc)
        state.recovered_by = "auto"
        state.recovery_attempts = (state.recovery_attempts or 0) + 1
        trigger_metrics = dict(state.trigger_metrics or {})
        trigger_metrics["last_transition_at"] = datetime.now(timezone.utc).isoformat()
        if action.evidence:
            trigger_metrics.update(action.evidence)
        state.trigger_metrics = trigger_metrics

        # Re-enable entity
        if action.scope == DegradationScope.AGENT:
            agent = self.db.query(Agent).get(action.entity_id)
            if agent:
                # Only re-enable if disabled by degradation, not intentionally via YAML
                settings = agent.settings or {}
                disabled_by = settings.get("disabled_by")

                if disabled_by == "seed":
                    # Agent was intentionally disabled in YAML - don't re-enable
                    alert_msg = (
                        f"[AGENT RECOVERY SKIPPED] Agent '{agent.name}' (ID: {agent.id}) "
                        f"was intentionally disabled via YAML config - not re-enabling."
                    )
                    logger.info(f"RECOVERY: {alert_msg}")
                    degradation_logger.info(alert_msg)
                else:
                    agent.enabled = True
                    # Clear degradation tracking from settings
                    settings.pop("disabled_by", None)
                    settings.pop("disabled_reason", None)
                    settings.pop("disabled_at", None)
                    agent.settings = settings
                    alert_msg = (
                        f"[AGENT RECOVERED] Agent '{agent.name}' (ID: {agent.id}) "
                        f"has been RE-ENABLED after recovery from '{previous_status}'. "
                        f"Reason: {action.reason}"
                    )
                    logger.info(f"RECOVERY: {alert_msg}")
                    degradation_logger.info(alert_msg)

        elif action.scope == DegradationScope.ECOSYSTEM:
            ecosystem = self.db.query(Ecosystem).get(action.entity_id)
            if ecosystem:
                pause_cleared = self._clear_degradation_activity_pause(ecosystem)
                platform_cleared = self._clear_platform_admin_stopper()
                ecosystem.is_active = True
                # Re-enable agents that were disabled by ecosystem degradation
                # Note: Only re-enable agents that don't have their own degradation state
                agent_count = self._reenable_ecosystem_agents(action.entity_id)
                alert_msg = (
                    f"[ECOSYSTEM RECOVERED] Ecosystem '{ecosystem.name}' (ID: {ecosystem.id}) "
                    f"has been RE-ACTIVATED after recovery from '{previous_status}'. "
                    f"{agent_count} agent(s) re-enabled. Reason: {action.reason}"
                )
                if pause_cleared:
                    alert_msg += " | Degradation activity pause cleared."
                if platform_cleared:
                    alert_msg += " | Platform degraded state cleared."
                logger.info(f"RECOVERY: {alert_msg}")
                degradation_logger.info(alert_msg)

        self.db.commit()

        # Record event
        self._record_event(
            scope=action.scope,
            entity_id=action.entity_id,
            previous_status=previous_status,
            new_status=DegradationStatus.HEALTHY.value,
            event_type="recovery",
            action=action,
            state=state,
        )

        # Send recovery notification
        notification_sent = await self._send_notification(state, action, "recovered")

        if action.scope in (DegradationScope.PLATFORM, DegradationScope.ECOSYSTEM):
            try:
                from modules.services.incident_review_service import (
                    IncidentReviewSignal,
                    create_incident_review_signal,
                )

                create_incident_review_signal(
                    self.db,
                    IncidentReviewSignal(
                        incident_type="degradation_recovery",
                        affected_subsystem=state.threshold_key or "degradation",
                        scope=action.scope.value,
                        entity_id=action.entity_id,
                        recovery_state="recovered",
                        severity="high" if previous_status == DegradationStatus.DISABLED.value else "medium",
                        title="Degradation recovery review",
                        summary=(
                            f"{action.scope.value} degradation recovered from {previous_status} "
                            f"to {DegradationStatus.HEALTHY.value}: {action.reason}"
                        ),
                        source_type="degradation_state",
                        source_id=int(state.id),
                        evidence={
                            "previous_status": previous_status,
                            "new_status": DegradationStatus.HEALTHY.value,
                            "reason": action.reason,
                            "threshold_key": state.threshold_key,
                            "threshold_value": state.threshold_value,
                            "actual_value": state.actual_value,
                            "trigger_metrics": state.trigger_metrics or {},
                            "recovery_attempts": state.recovery_attempts,
                            "recovered_by": state.recovered_by,
                        },
                        created_by="degradation_action_service",
                    ),
                )
            except Exception as review_error:
                logger.warning(
                    "Failed to create incident review signal for degradation recovery: %s",
                    review_error,
                )

        return DegradationResult(
            success=True,
            state=state,
            notification_sent=notification_sent,
        )

    async def _enter_maintenance(self, action: "DegradationAction") -> DegradationResult:
        """Put platform into maintenance mode."""
        previous_state = self._get_degradation_state(DegradationScope.PLATFORM, None)
        previous_status = previous_state.status if previous_state else None
        state = self._upsert_degradation_state(
            scope=DegradationScope.PLATFORM,
            entity_id=None,
            status=DegradationStatus.MAINTENANCE,
            reason=action.reason,
            triggered_by="threshold_monitor",
            threshold=action.threshold,
            actual_value=action.actual_value,
            trigger_metrics=action.evidence,
        )

        logger.critical(f"Platform entering maintenance mode: {action.reason}")

        # Record event
        self._record_event(
            scope=DegradationScope.PLATFORM,
            entity_id=None,
            previous_status=previous_status,
            new_status=DegradationStatus.MAINTENANCE.value,
            event_type="maintenance",
            action=action,
            state=state,
        )

        # Send critical notification
        notification_sent = await self._send_notification(state, action, "maintenance")

        return DegradationResult(
            success=True,
            state=state,
            notification_sent=notification_sent,
        )

    def _upsert_degradation_state(
        self,
        scope: DegradationScope,
        entity_id: Optional[int],
        status: DegradationStatus,
        reason: str,
        triggered_by: str,
        threshold: Optional[ThresholdConfig] = None,
        actual_value: Optional[float] = None,
        trigger_metrics: Optional[Dict[str, Any]] = None,
    ) -> DegradationState:
        """Create or update degradation state."""
        state = self._get_degradation_state(scope, entity_id)
        had_existing_state = state is not None

        now = datetime.now(timezone.utc)

        if state is None:
            state = DegradationState(
                scope=scope.value,
                entity_id=entity_id,
                status=status.value,
                reason=reason,
                triggered_by=triggered_by,
                threshold_key=threshold.key if threshold else None,
                threshold_value=threshold.critical_threshold if threshold else None,
                actual_value=actual_value,
                recovery_mode=threshold.recovery_mode.value if threshold else RecoveryMode.MANUAL.value,
                created_at=now,
            )
            self.db.add(state)
        else:
            state.status = status.value
            state.reason = reason
            state.triggered_by = triggered_by
            state.threshold_key = threshold.key if threshold else state.threshold_key
            state.threshold_value = threshold.critical_threshold if threshold else state.threshold_value
            state.actual_value = actual_value if actual_value is not None else state.actual_value
            state.updated_at = now

        threshold_key = threshold.key if threshold else state.threshold_key
        same_incident = (
            had_existing_state
            and state.status == status.value
            and state.threshold_key == threshold_key
            and state.triggered_by == triggered_by
        )
        if trigger_metrics and not same_incident:
            merged_trigger_metrics = dict(trigger_metrics)
        else:
            merged_trigger_metrics = dict(state.trigger_metrics or {})
            if trigger_metrics:
                merged_trigger_metrics.update(trigger_metrics)

        merged_trigger_metrics["incident_id"] = (
            merged_trigger_metrics.get("incident_id")
            if same_incident
            else str(uuid.uuid4())
        )
        merged_trigger_metrics["last_transition_at"] = now.isoformat()
        if threshold:
            merged_trigger_metrics["threshold"] = {
                "key": threshold.key,
                "actual_value": actual_value,
            }
        state.trigger_metrics = merged_trigger_metrics

        # Set timing fields
        if status == DegradationStatus.DEGRADED:
            state.degraded_at = now
        elif status == DegradationStatus.DISABLED:
            state.disabled_at = now

        self.db.flush()
        return state

    def _get_degradation_state(
        self,
        scope: DegradationScope,
        entity_id: Optional[int]
    ) -> Optional[DegradationState]:
        """Get the current active degradation state for an entity."""
        active = self._get_active_degradation_states(scope, entity_id)
        if active:
            return active[0]

        query = self.db.query(DegradationState).filter(
            DegradationState.scope == scope.value,
        )

        if entity_id is not None:
            query = query.filter(DegradationState.entity_id == entity_id)
        else:
            query = query.filter(DegradationState.entity_id.is_(None))

        return query.order_by(DegradationState.updated_at.desc()).first()

    def _get_active_degradation_states(
        self,
        scope: DegradationScope,
        entity_id: Optional[int],
    ) -> list[DegradationState]:
        """Return all non-recovered degraded/disabled/maintenance rows for an entity."""
        query = self.db.query(DegradationState).filter(
            DegradationState.scope == scope.value,
            DegradationState.recovered_at.is_(None),
            DegradationState.status.in_(
                [
                    DegradationStatus.DEGRADED.value,
                    DegradationStatus.DISABLED.value,
                    DegradationStatus.MAINTENANCE.value,
                ]
            ),
        )

        if entity_id is not None:
            query = query.filter(DegradationState.entity_id == entity_id)
        else:
            query = query.filter(DegradationState.entity_id.is_(None))

        return query.order_by(DegradationState.updated_at.desc()).all()

    def _record_event(
        self,
        scope: DegradationScope,
        entity_id: Optional[int],
        previous_status: Optional[str],
        new_status: str,
        event_type: str,
        action: "DegradationAction",
        state: Optional[DegradationState] = None,
    ) -> DegradationEvent:
        """Record a degradation event for audit."""
        metrics_snapshot = dict(state.trigger_metrics or {}) if state else {}
        if action.evidence:
            metrics_snapshot.update(action.evidence)
        metrics_snapshot["event_type"] = event_type
        metrics_snapshot["event_recorded_at"] = datetime.now(timezone.utc).isoformat()
        metrics_snapshot["incident_id"] = metrics_snapshot.get("incident_id") or str(uuid.uuid4())

        event = DegradationEvent(
            scope=scope.value,
            entity_id=entity_id,
            previous_status=previous_status,
            new_status=new_status,
            event_type=event_type,
            reason=action.reason,
            triggered_by=state.triggered_by if state else "threshold_monitor",
            threshold_key=action.threshold.key if action.threshold else (state.threshold_key if state else None),
            threshold_value=(
                action.threshold.critical_threshold
                if action.threshold
                else (state.threshold_value if state else None)
            ),
            actual_value=action.actual_value,
            metrics_snapshot=metrics_snapshot,
            actor_type="system",
            actor_id=None,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(event)
        self.db.flush()

        # Hook: fire transition-driven comms lanes on this event — but ONLY on a
        # genuine status TRANSITION (previous != new). The threshold monitor calls
        # _record_event every cycle a state STAYS degraded; without this guard each
        # repeat enqueued a fresh comms workflow, which was the source of the
        # incident_update churn (~13/min on a steady outage). #1112 deduped the
        # resulting workflow via a time-bucket; this stops the redundant dispatch
        # at the source. The event row above is still recorded every call so the
        # audit trail is unaffected. (event_type gates which transitions notify;
        # the comms_strategy_dispatch_log unique constraint still guards retries.)
        is_transition = previous_status != new_status
        if is_transition and event_type in ("degradation", "degradation_pause", "recovery"):
            try:
                from modules.tasks.comms_strategy_tasks import dispatch_event_driven_comms
                dispatch_event_driven_comms.apply_async(
                    args=[event.id],
                    countdown=2,
                    queue="low_priority",
                )
            except Exception as enqueue_err:  # noqa: BLE001
                # Comms is best-effort. Don't break degradation recording.
                logger.debug(
                    "[DEGRADATION] Failed to enqueue event-driven comms dispatch: %s",
                    enqueue_err,
                )

        return event

    def _reenable_ecosystem_agents(self, ecosystem_id: int) -> int:
        """
        Re-enable agents that were disabled by degradation.

        This method respects the disabled_by tracking:
        - Agents with disabled_by='seed' are NOT re-enabled (intentionally disabled via YAML)
        - Agents with disabled_by='degradation' or no disabled_by ARE re-enabled
        """
        # Get agents with their own degradation state (still degraded)
        degraded_agent_ids = self.db.query(DegradationState.entity_id).filter(
            DegradationState.scope == DegradationScope.AGENT.value,
            DegradationState.status.in_([
                DegradationStatus.DEGRADED.value,
                DegradationStatus.DISABLED.value,
            ]),
        ).all()
        degraded_ids = {row[0] for row in degraded_agent_ids}

        # Get disabled agents in this ecosystem
        disabled_agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == False,
            ~Agent.id.in_(degraded_ids) if degraded_ids else True,
        ).all()

        count = 0
        skipped_seed = 0

        for agent in disabled_agents:
            settings = agent.settings or {}
            disabled_by = settings.get("disabled_by")

            if disabled_by == "seed":
                # Intentionally disabled via YAML - don't re-enable
                skipped_seed += 1
                continue

            # Re-enable and clear degradation tracking
            agent.enabled = True
            settings.pop("disabled_by", None)
            settings.pop("disabled_reason", None)
            settings.pop("disabled_at", None)
            agent.settings = settings
            count += 1

        if skipped_seed > 0:
            logger.info(
                f"Re-enabled {count} agents in ecosystem {ecosystem_id}, "
                f"skipped {skipped_seed} intentionally disabled agents"
            )
        else:
            logger.info(f"Re-enabled {count} agents in ecosystem {ecosystem_id}")

        return count

    async def _send_notification(
        self,
        state: DegradationState,
        action: "DegradationAction",
        event_type: str,
        is_repeat: bool = False,
    ) -> bool:
        """Send notification about a degradation event.

        Suppresses the redundant re-notification when a periodic re-evaluation
        re-applies the SAME status (degraded->degraded) — i.e. not a transition.
        The threshold monitor re-runs the degrade action every cycle a state
        STAYS degraded; the notification *row* dedupes on dedupe_key, but each
        call still emitted a ``notification_updated`` activity event -- ~3k/day of
        degradation activity-stream churn during a steady provider outage.

        Callers pass the proven ``is_repeat_status`` signal (``previous_status ==
        target_status_value``, compared by string VALUE). The first cut compared
        ``previous_status`` against the live ``state.status`` — which is the
        DegradationStatus ENUM after the upsert, never equal to the string, so
        the guard never fired. Genuine transitions (``is_repeat=False``) notify.
        """
        # No-op re-notification guard (before any work): a re-applied identical
        # status is not a transition, so there is nothing new to tell operators.
        if is_repeat:
            logger.debug(
                "[DEGRADATION] Suppressing no-op '%s' re-notification for %s:%s",
                event_type,
                action.scope.value,
                action.entity_id,
            )
            return False

        if self.notification_service is None:
            return False

        try:
            notification_type = f"{action.scope.value}_{event_type}"
            priority = "critical" if event_type in ("disabled", "maintenance") else "high"

            title = self.message_service.get_notification_title(
                action.scope, event_type, action.entity_name
            )
            message = self.message_service.get_notification_message(
                action.scope, event_type, action.entity_name, action.reason
            )

            # Get admin user IDs to notify
            admin_user_ids = self.notification_service.get_ecosystem_admin_user_ids()

            for user_id in admin_user_ids:
                await self.notification_service.create_notification(
                    user_id=user_id,
                    notification_type=notification_type,
                    title=title,
                    message=message,
                    data={
                        "scope": action.scope.value,
                        "entity_id": action.entity_id,
                        "entity_name": action.entity_name,
                        "status": state.status,
                        "threshold_key": action.threshold.key if action.threshold else None,
                        "actual_value": action.actual_value,
                    },
                    priority=priority,
                    group_key=f"degradation:{action.scope.value}:{action.entity_id}",
                    dedupe_key=f"degradation:{action.scope.value}:{action.entity_id}:{event_type}",
                )

            state.notification_sent = True
            self.db.flush()
            return True

        except Exception as e:
            logger.warning(f"Failed to send degradation notification: {e}")
            return False

    # =========================================================================
    # MANUAL ACTIONS
    # =========================================================================

    async def manual_disable(
        self,
        scope: DegradationScope,
        entity_id: Optional[int],
        reason: str,
        actor_id: int,
    ) -> DegradationResult:
        """Manually disable an entity."""
        from modules.services.threshold_monitor_service import DegradationAction

        entity_name = self._get_entity_name(scope, entity_id)

        action = DegradationAction(
            scope=scope,
            entity_id=entity_id,
            entity_name=entity_name,
            action="disable",
            threshold=None,
            actual_value=None,
            reason=f"Manual disable by user {actor_id}: {reason}",
        )

        result = await self._disable_entity(action)

        # Update triggered_by to indicate manual action
        if result.state:
            result.state.triggered_by = "manual"
            result.state.recovered_by = None
            self.db.commit()

        return result

    async def manual_recover(
        self,
        scope: DegradationScope,
        entity_id: Optional[int],
        actor_id: int,
    ) -> DegradationResult:
        """Manually recover an entity."""
        from modules.services.threshold_monitor_service import DegradationAction

        active_states = self._get_active_degradation_states(scope, entity_id)
        if not active_states:
            return DegradationResult(success=False, error="No degradation state found")

        entity_name = self._get_entity_name(scope, entity_id)
        last_result: Optional[DegradationResult] = None

        for state in active_states:
            action = DegradationAction(
                scope=scope,
                entity_id=entity_id,
                entity_name=entity_name,
                action="recover",
                threshold=None,
                actual_value=None,
                reason=f"Manual recovery by user {actor_id}",
            )
            last_result = await self._recover_entity(action)
            if last_result.state:
                last_result.state.recovered_by = f"user:{actor_id}"

        if last_result:
            self.db.commit()
            return last_result

        return DegradationResult(success=False, error="Recovery failed")

    def _get_entity_name(
        self,
        scope: DegradationScope,
        entity_id: Optional[int]
    ) -> str:
        """Get the name of an entity."""
        if scope == DegradationScope.AGENT:
            agent = self.db.query(Agent).get(entity_id)
            return agent.name if agent else f"Agent {entity_id}"
        elif scope == DegradationScope.ECOSYSTEM:
            ecosystem = self.db.query(Ecosystem).get(entity_id)
            return ecosystem.name if ecosystem else f"Ecosystem {entity_id}"
        else:
            return "Platform"


def reconcile_pause_only_ecosystem_degradations(db: Session) -> Dict[str, int]:
    """
    Repair legacy pause-only degradation rows so ecosystems remain visible and usable.

    Earlier degradation runs could mark pause-only thresholds as disabled, deactivate the
    ecosystem, or leave behind non-canonical activity_control payloads. This normalizes
    those rows to the current pause contract.
    """
    tracked_states = (
        db.query(DegradationState)
        .filter(
            DegradationState.scope == DegradationScope.ECOSYSTEM.value,
            DegradationState.threshold_key.in_(list(_PAUSE_ONLY_THRESHOLD_KEYS)),
            DegradationState.status.in_(
                [
                    DegradationStatus.DEGRADED.value,
                    DegradationStatus.DISABLED.value,
                ]
            ),
        )
        .all()
    )
    if not tracked_states:
        return {
            "tracked_states": 0,
            "states_normalized": 0,
            "ecosystems_reactivated": 0,
            "pauses_written": 0,
            "agents_reenabled": 0,
        }

    protected_agent_ids = {
        entity_id
        for (entity_id,) in (
            db.query(DegradationState.entity_id)
            .filter(
                DegradationState.scope == DegradationScope.AGENT.value,
                DegradationState.status.in_(
                    [
                        DegradationStatus.DEGRADED.value,
                        DegradationStatus.DISABLED.value,
                        DegradationStatus.MAINTENANCE.value,
                    ]
                ),
            )
            .all()
        )
    }

    results = {
        "tracked_states": len(tracked_states),
        "states_normalized": 0,
        "ecosystems_reactivated": 0,
        "pauses_written": 0,
        "agents_reenabled": 0,
    }
    changed = False

    for state in tracked_states:
        ecosystem = db.query(Ecosystem).get(state.entity_id)
        if ecosystem is None:
            continue

        if state.status != DegradationStatus.DEGRADED.value:
            state.status = DegradationStatus.DEGRADED.value
            results["states_normalized"] += 1
            changed = True

        if ecosystem.is_active is not True:
            ecosystem.is_active = True
            results["ecosystems_reactivated"] += 1
            changed = True

        settings = dict(ecosystem.settings or {}) if isinstance(ecosystem.settings, dict) else {}
        activity_control = (
            settings.get("activity_control")
            if isinstance(settings.get("activity_control"), dict)
            else {}
        )
        if activity_control.get("source") in (None, "", "degradation"):
            desired = _build_degradation_activity_control(
                reason=state.reason or "Activity paused by degradation policy",
                scope=state.scope,
                threshold_key=state.threshold_key,
            )
            if activity_control != desired:
                settings["activity_control"] = desired
                ecosystem.settings = settings
                results["pauses_written"] += 1
                changed = True

        disabled_agents = (
            db.query(Agent)
            .filter(
                Agent.ecosystem_id == ecosystem.id,
                Agent.is_platform_agent == False,  # noqa: E712
                Agent.enabled == False,  # noqa: E712
            )
            .all()
        )
        for agent in disabled_agents:
            if agent.id in protected_agent_ids:
                continue
            agent.enabled = True
            agent_settings = agent.settings if isinstance(agent.settings, dict) else {}
            if agent_settings.get("disabled_by") == "degradation":
                agent_settings.pop("disabled_by", None)
                agent_settings.pop("disabled_reason", None)
                agent_settings.pop("disabled_at", None)
                agent.settings = agent_settings
            results["agents_reenabled"] += 1
            changed = True

    if changed:
        db.commit()

    return results


def reconcile_orphaned_degradation_activity_pauses(db: Session) -> Dict[str, int]:
    """
    Clear ``Ecosystem.settings.activity_control`` payloads with
    ``source: "degradation"`` whose backing ``DegradationState`` no longer
    indicates an active degradation.

    The normal recovery path in :meth:`DegradationActionService._recover_entity`
    calls :meth:`_clear_degradation_activity_pause` for the ecosystem whose
    state transitions to healthy. That path is the right one when the state
    row itself transitions cleanly. It is **not** the right one when the
    state row was deleted out of band (manual repair, force-reset, partial
    seed roll-back) or when the recovery handler crashed before clearing the
    payload — and in either case the ecosystem ends up "paused forever" with
    no degradation state to drive the recovery.

    This sweep is the defensive backstop. It iterates ecosystems carrying a
    degradation-sourced activity pause and clears any whose
    ``threshold_key`` is not represented by a ``degraded`` or ``disabled``
    state row for that ecosystem.

    Returns a count summary suitable for logging.
    """
    paused_ecosystems = (
        db.query(Ecosystem)
        .filter(
            Ecosystem.settings["activity_control"]["source"].astext == "degradation",
            Ecosystem.settings["activity_control"]["mode"].astext == "paused",
        )
        .all()
    )

    results = {
        "candidate_ecosystems": len(paused_ecosystems),
        "pauses_cleared": 0,
        "pauses_preserved": 0,
    }
    if not paused_ecosystems:
        return results

    changed = False
    for ecosystem in paused_ecosystems:
        settings = ecosystem.settings or {}
        activity_control = (
            settings.get("activity_control")
            if isinstance(settings.get("activity_control"), dict)
            else {}
        )
        threshold_key = activity_control.get("threshold_key")

        # If there's still an *unrecovered* degraded/disabled DegradationState
        # for the same ecosystem AND the same threshold, leave the pause alone —
        # it's correctly tracking a live problem.
        #
        # ``recovered_at`` is the source of truth for "is this still active", NOT
        # ``status``: the recovery path stamps ``recovered_at`` but can leave the
        # ``status`` field at its last value ('degraded'). Without the
        # ``recovered_at IS NULL`` guard, a recovered-but-stale-status row makes
        # this preserve the pause forever — the exact bug that left all
        # ecosystems paused after a restart re-tripped then recovered the
        # provider-health degradation (15 recovered rows still status='degraded',
        # 0 genuinely active).
        active_state_q = db.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.ECOSYSTEM.value,
            DegradationState.entity_id == ecosystem.id,
            DegradationState.recovered_at.is_(None),
            DegradationState.status.in_(
                [
                    DegradationStatus.DEGRADED.value,
                    DegradationStatus.DISABLED.value,
                ]
            ),
        )
        if threshold_key:
            active_state_q = active_state_q.filter(
                DegradationState.threshold_key == threshold_key
            )

        if active_state_q.first() is not None:
            results["pauses_preserved"] += 1
            continue

        # Orphan: clear it.
        new_settings = dict(settings)
        new_settings.pop("activity_control", None)
        ecosystem.settings = new_settings
        results["pauses_cleared"] += 1
        changed = True
        logger.info(
            "Cleared orphaned degradation activity pause on ecosystem %s "
            "(no active degradation state for threshold_key=%s)",
            ecosystem.id,
            threshold_key,
        )

    if changed:
        db.commit()

    return results


def reconcile_orphaned_deactivated_ecosystems(db: Session) -> Dict[str, int]:
    """Restore ``Ecosystem.is_active=True`` on ecosystems the degradation system
    DEACTIVATED but whose backing degradation has since fully recovered.

    The normal recovery path (:meth:`DegradationActionService._recover_entity`)
    flips ``is_active`` back to True in the same transaction that stamps
    ``recovered_at``. This sweep is the defensive backstop for when that update
    was lost (handler crashed mid-commit) or the state recovered out of band —
    leaving an ecosystem ``is_active=False`` forever with no live degradation to
    drive its recovery. Mirrors :func:`reconcile_orphaned_degradation_activity_pauses`.

    Safety — only reactivates an inactive ecosystem that BOTH:
      (a) has at least one *recovered* ecosystem DegradationState (evidence it was
          degradation-managed — a seed/intentionally-disabled ecosystem with no
          degradation history is left untouched), AND
      (b) has NO *active* (``recovered_at IS NULL``) degraded/disabled state.
    Skips intentional deactivations (soft-delete, billing suspension). As with the
    pause reconciler, ``recovered_at IS NULL`` — not ``status`` — is the source of
    truth for "still active".
    """
    from modules.models import Agent

    inactive_ecosystems = (
        db.query(Ecosystem).filter(Ecosystem.is_active.is_(False)).all()
    )
    results = {
        "candidate_ecosystems": len(inactive_ecosystems),
        "ecosystems_reactivated": 0,
        "skipped_intentional": 0,
        "skipped_active_degradation": 0,
        "skipped_no_degradation_history": 0,
    }
    if not inactive_ecosystems:
        return results

    changed = False
    for ecosystem in inactive_ecosystems:
        settings = ecosystem.settings if isinstance(ecosystem.settings, dict) else {}

        # Intentional deactivations are out of scope — never auto-reactivate.
        if settings.get("deactivated_by") == "delete" or settings.get("suspension_reason"):
            results["skipped_intentional"] += 1
            continue

        # Still actively degraded/disabled? Leave it to the degradation system.
        active_state = (
            db.query(DegradationState)
            .filter(
                DegradationState.scope == DegradationScope.ECOSYSTEM.value,
                DegradationState.entity_id == ecosystem.id,
                DegradationState.recovered_at.is_(None),
                DegradationState.status.in_(
                    [DegradationStatus.DEGRADED.value, DegradationStatus.DISABLED.value]
                ),
            )
            .first()
        )
        if active_state is not None:
            results["skipped_active_degradation"] += 1
            continue

        # Require evidence this was a DEGRADATION-driven deactivation: a recovered
        # ecosystem degradation. No degradation history => intentionally off (seed
        # draft / operator) => do not touch.
        recovered_state = (
            db.query(DegradationState)
            .filter(
                DegradationState.scope == DegradationScope.ECOSYSTEM.value,
                DegradationState.entity_id == ecosystem.id,
                DegradationState.recovered_at.isnot(None),
            )
            .first()
        )
        if recovered_state is None:
            results["skipped_no_degradation_history"] += 1
            continue

        # Orphan: degradation cleared but is_active was never flipped back.
        ecosystem.is_active = True
        # Mirror _reenable_ecosystem_agents: restore agents disabled by degradation
        # (never the ones intentionally disabled by seed).
        for agent in (
            db.query(Agent)
            .filter(Agent.ecosystem_id == ecosystem.id, Agent.enabled.is_(False))
            .all()
        ):
            agent_settings = agent.settings if isinstance(agent.settings, dict) else {}
            if agent_settings.get("disabled_by") == "seed":
                continue
            agent.enabled = True
            for _k in ("disabled_by", "disabled_reason", "disabled_at"):
                agent_settings.pop(_k, None)
            agent.settings = agent_settings

        results["ecosystems_reactivated"] += 1
        changed = True
        logger.info(
            "Reactivated orphaned-deactivated ecosystem %s (id=%s): degradation "
            "recovered but is_active was still False",
            ecosystem.name, ecosystem.id,
        )

    if changed:
        db.commit()
    return results


# Import at module level to avoid circular imports
from modules.services.threshold_monitor_service import DegradationAction
