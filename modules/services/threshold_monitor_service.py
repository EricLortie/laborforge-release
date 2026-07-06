"""
Threshold Monitor Service

Evaluates system metrics against configured thresholds and triggers degradation actions.
Runs on a schedule (every 5 minutes) to continuously monitor:
- Agent error rates and failures
- Ecosystem health aggregates
- Platform infrastructure status

The service also checks for recovery conditions to restore degraded entities.

Grace Period Feature:
After a reset/seed operation, the system enters a grace period where degradation
actions are skipped. This prevents false positives from transient failures during
system startup (e.g., RAG tasks failing before vector DB is ready).
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field

from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_

from modules.activity_control.cost_velocity_defaults import DEFAULT_COST_VELOCITY_GUARDRAILS
from modules.models import (
    Agent,
    Ecosystem,
    Conversation,
    Message,
    MCPToolCallLog,
    WorkflowExecution,
    Task,
    DegradationState,
    DegradationEvent,
    RecoveryEvaluation,
    ProviderCircuitBreaker,
)
from modules.services.degradation_thresholds import (
    DegradationScope,
    DegradationStatus,
    RecoveryMode,
    ThresholdConfig,
    AGENT_THRESHOLDS,
    ECOSYSTEM_THRESHOLDS,
    PLATFORM_THRESHOLDS,
    evaluate_threshold,
    check_recovery_eligible,
)
from modules.services.degradation_causality import build_threshold_cause_context
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

_GRACEFUL_MESSAGE_ERROR_TYPES = {"budget", "rate_limit", "transient"}
_GRACEFUL_PROVIDER_PATTERNS = [
    "insufficient credits",
    "payment required",
    "quota exceeded",
    "rate limit",
    "too many requests",
    "provider credits exhausted",
    "temporarily disabled due to",
    "workspace is temporarily unavailable",
    "ecosystem unavailable",
    "platform background processing is paused",
    "platform automation is paused",
    "admin ecosystem is degraded",
]

_ADMIN_PLATFORM_STOPPER_THRESHOLD_KEYS = {
    "ecosystem.llm_provider_health",
    "ecosystem.overall_error_rate",
    "ecosystem.workflow_failure_rate",
    "ecosystem.task_failure_rate",
    "ecosystem.budget_utilization",
    "ecosystem.agent_degradation_rate",
}

# Agent symptom-rate metrics whose failure signal is dominated by the shared LLM
# backbone. When the platform-wide provider circuit is open/half_open these
# reflect a *container* outage, not the agent's own health — so evaluating them
# would let an infrastructure outage hard-disable agents (which then cascades up
# to ecosystem disable via agent_degradation_rate). Gated by top-down
# attribution in _evaluate_agent. Structural defects (missing_tool_access) and
# the MCP tool surface (tool_failure_rate) are intentionally excluded: they are
# independent of the LLM backbone and must keep evaluating.
_BACKBONE_CONTAMINATED_AGENT_METRICS = frozenset({
    "error_rate",
    "llm_failure_rate",
    "consecutive_failures",
    "response_timeout_rate",
})

# Ecosystem metrics likewise dominated by the shared LLM backbone: agent
# failures roll up into agent_degradation_rate; overall_error_rate and the
# workflow/task failure rates are LLM-driven. Gated in _evaluate_ecosystem when
# the backbone is down. llm_provider_health is intentionally NOT here — it IS
# the correct top-level signal and must still fire (as a reversible pause).
# Cost/budget metrics are independent of the backbone and must still fire.
_BACKBONE_CONTAMINATED_ECOSYSTEM_METRICS = frozenset({
    "agent_degradation_rate",
    "overall_error_rate",
    "workflow_failure_rate",
    "task_failure_rate",
})

# Grace period duration after reset/seed (in minutes)
# Extended to 30 minutes to allow infrastructure stabilization with multiple ecosystems
DEGRADATION_GRACE_PERIOD_MINUTES = 30
COST_ANOMALY_WARMUP_MINUTES = 120

# Setting key for storing grace period end time in admin ecosystem settings
GRACE_PERIOD_SETTING_KEY = "degradation_grace_period_end"
SEED_COST_WARMUP_END_SETTING_KEY = "seed_cost_anomaly_warmup_end"


def set_degradation_grace_period(
    db: Session,
    minutes: int = DEGRADATION_GRACE_PERIOD_MINUTES,
    cost_anomaly_warmup_minutes: int = COST_ANOMALY_WARMUP_MINUTES,
) -> bool:
    """
    Set a grace period during which degradation actions will be skipped.

    This should be called at the end of a reset/seed operation to prevent
    false positives from transient failures during system startup.

    Args:
        db: Database session
        minutes: Duration of grace period in minutes (default: 15)

    Returns:
        True if grace period was set successfully, False otherwise
    """
    try:
        admin_eco = db.query(Ecosystem).filter(
            Ecosystem.id == ADMIN_ECOSYSTEM_ID
        ).first()

        if not admin_eco:
            logger.warning("Admin ecosystem not found - cannot set grace period")
            return False

        # Calculate grace period and post-seed cost warmup end times.
        grace_end = datetime.now(timezone.utc) + timedelta(minutes=minutes)
        cost_warmup_end = datetime.now(timezone.utc) + timedelta(
            minutes=cost_anomaly_warmup_minutes
        )

        # Update settings
        settings = dict(admin_eco.settings or {})
        settings[GRACE_PERIOD_SETTING_KEY] = grace_end.isoformat()
        settings[SEED_COST_WARMUP_END_SETTING_KEY] = cost_warmup_end.isoformat()
        admin_eco.settings = settings
        db.commit()

        logger.info(
            f"Degradation grace period set: {minutes} minutes "
            f"(ends at {grace_end.isoformat()})"
        )
        logger.info(
            "Seed cost anomaly warmup set: %s minutes (ends at %s)",
            cost_anomaly_warmup_minutes,
            cost_warmup_end.isoformat(),
        )
        return True

    except Exception as e:
        logger.error(f"Failed to set degradation grace period: {e}")
        db.rollback()
        return False


def clear_degradation_grace_period(db: Session) -> bool:
    """
    Clear any active grace period, re-enabling degradation actions.

    Args:
        db: Database session

    Returns:
        True if cleared successfully, False otherwise
    """
    try:
        admin_eco = db.query(Ecosystem).filter(
            Ecosystem.id == ADMIN_ECOSYSTEM_ID
        ).first()

        if not admin_eco or not admin_eco.settings:
            return True  # Nothing to clear

        settings = dict(admin_eco.settings or {})
        if GRACE_PERIOD_SETTING_KEY in settings:
            del settings[GRACE_PERIOD_SETTING_KEY]
        if SEED_COST_WARMUP_END_SETTING_KEY in settings:
            del settings[SEED_COST_WARMUP_END_SETTING_KEY]

        admin_eco.settings = settings
        db.commit()
        logger.info("Degradation grace period and seed cost warmup cleared")

        return True

    except Exception as e:
        logger.error(f"Failed to clear degradation grace period: {e}")
        db.rollback()
        return False


@dataclass
class MetricsSnapshot:
    """Collected metrics for an entity at a point in time."""
    scope: DegradationScope
    entity_id: Optional[int]
    entity_name: Optional[str]
    metrics: Dict[str, float] = field(default_factory=dict)
    sample_sizes: Dict[str, int] = field(default_factory=dict)
    collected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class DegradationAction:
    """An action to take based on threshold evaluation."""
    scope: DegradationScope
    entity_id: Optional[int]
    entity_name: Optional[str]
    action: str  # "degrade", "disable", "recover", "maintain"
    threshold: Optional[ThresholdConfig]
    actual_value: Optional[float]
    sample_size: int = 0
    reason: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MonitoringResult:
    """Result of a monitoring run."""
    started_at: datetime
    finished_at: Optional[datetime] = None
    platform_result: Optional[DegradationAction] = None
    ecosystem_results: List[DegradationAction] = field(default_factory=list)
    agent_results: List[DegradationAction] = field(default_factory=list)
    actions_taken: int = 0
    errors: List[str] = field(default_factory=list)

    @property
    def actions(self) -> List[DegradationAction]:
        """All actions from this monitoring run."""
        all_actions = []
        if self.platform_result:
            all_actions.append(self.platform_result)
        all_actions.extend(self.ecosystem_results)
        all_actions.extend(self.agent_results)
        return all_actions


class ThresholdMonitorService:
    """
    Monitors system metrics against thresholds and triggers degradation.

    Usage:
        service = ThresholdMonitorService(db)
        result = await service.run_evaluation()
    """

    def __init__(self, db: Session):
        self.db = db
        self._action_service = None  # Lazy load to avoid circular imports
        self._resolver = None  # Lazy load to avoid hitting cascade at import-time

    @property
    def action_service(self):
        """Lazy load the action service to avoid circular imports."""
        if self._action_service is None:
            from modules.services.degradation_action_service import DegradationActionService
            self._action_service = DegradationActionService(self.db)
        return self._action_service

    @property
    def resolver(self):
        """Lazy-load the cascading-config-aware threshold resolver.

        Replaces the static AGENT_/ECOSYSTEM_/PLATFORM_THRESHOLDS dicts
        and the RECOVERY_HYSTERESIS_MINUTES / PROVIDER_RECOVERY_HEALTH_THRESHOLD
        class attributes as the source of truth for tuning. Tenants can
        override via `settings.thresholds` in the cascade; falls back to
        the hardcoded defaults whenever no override is set or values fail
        coercion. See modules/services/threshold_resolver.py.
        """
        if self._resolver is None:
            from modules.services.threshold_resolver import ThresholdResolver
            self._resolver = ThresholdResolver(self.db)
        return self._resolver

    def _ecosystem_id_for_state(self, state: "DegradationState") -> int:
        """Map a DegradationState to the ecosystem whose cascade we should read.

        - agent scope: read the home ecosystem of the agent (so an agent's
          tenant can tune agent-level thresholds for its own agents).
        - ecosystem scope: the ecosystem itself.
        - platform scope (or anything else): admin ecosystem holds the
          platform-wide cascade.
        """
        from modules.models import Agent

        scope = getattr(state, "scope", None)
        entity_id = getattr(state, "entity_id", None)
        if scope == DegradationScope.AGENT.value and entity_id:
            agent = self.db.query(Agent).filter(Agent.id == entity_id).first()
            if agent and agent.ecosystem_id:
                return int(agent.ecosystem_id)
        if scope == DegradationScope.ECOSYSTEM.value and entity_id:
            return int(entity_id)
        return ADMIN_ECOSYSTEM_ID

    def _hysteresis_minutes_for_state(self, state: "DegradationState") -> int:
        """Resolve recovery hysteresis (minutes) for the ecosystem behind a state."""
        return self.resolver.hysteresis_minutes(self._ecosystem_id_for_state(state))

    def _build_action_evidence(
        self,
        *,
        scope: DegradationScope,
        entity_id: Optional[int],
        entity_name: Optional[str],
        threshold: Optional[ThresholdConfig],
        actual_value: Optional[float],
        sample_size: int = 0,
    ) -> Dict[str, Any]:
        if threshold is None:
            return {}
        return build_threshold_cause_context(
            self.db,
            scope=scope.value,
            entity_id=entity_id,
            entity_name=entity_name,
            threshold_key=threshold.key,
            actual_value=actual_value,
            sample_size=sample_size,
        )

    # Recovery hysteresis period in minutes
    RECOVERY_HYSTERESIS_MINUTES = 5

    # Provider health threshold for recovery (0.0-1.0)
    PROVIDER_RECOVERY_HEALTH_THRESHOLD = 0.85

    def _get_admin_platform_stopper(self) -> Optional[Dict[str, Any]]:
        """Return admin-ecosystem degradation details when platform agents are effectively blocked."""
        admin_state = self._get_current_state(DegradationScope.ECOSYSTEM, ADMIN_ECOSYSTEM_ID)
        if not admin_state or admin_state.status == DegradationStatus.HEALTHY.value:
            return None

        admin_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        settings = dict(admin_ecosystem.settings or {}) if admin_ecosystem and isinstance(admin_ecosystem.settings, dict) else {}
        activity_control = settings.get("activity_control") if isinstance(settings.get("activity_control"), dict) else {}
        # Mode-gated: an active-mode block map is inert (gate never reads it),
        # so it must not read as "blocks platform agents". See blocked_categories().
        from modules.activity_control.control import blocked_categories

        blocked = set(blocked_categories(activity_control))
        blocks_platform_agents = bool(
            blocked & {"autonomous_tasks", "agent_to_agent", "inbound_email", "mcp_tool_calls"}
        )

        threshold_key = admin_state.threshold_key or ""
        if threshold_key not in _ADMIN_PLATFORM_STOPPER_THRESHOLD_KEYS and not blocks_platform_agents:
            return None

        provider_budget_active = False
        try:
            from modules.models import ProviderCircuitBreaker

            provider_budget_active = (
                self.db.query(ProviderCircuitBreaker)
                .filter(
                    ProviderCircuitBreaker.model.is_(None),
                    ProviderCircuitBreaker.ecosystem_id.is_(None),
                    ProviderCircuitBreaker.state.in_(["open", "half_open"]),
                    ProviderCircuitBreaker.last_error_type == "budget",
                )
                .first()
                is not None
            )
        except Exception:
            provider_budget_active = False

        blocked_capabilities = sorted(
            blocked
            or {
                "autonomous_tasks",
                "agent_to_agent",
                "inbound_email",
                "mcp_tool_calls",
            }
        )

        reason = admin_state.reason or activity_control.get("reason") or "Admin ecosystem degradation is preventing platform agents from operating normally."
        if provider_budget_active and "credit" not in reason.lower():
            reason = f"Provider credits are exhausted for the admin ecosystem. {reason}"

        return {
            "ecosystem_id": ADMIN_ECOSYSTEM_ID,
            "ecosystem_name": admin_ecosystem.name if admin_ecosystem else "Admin Ecosystem",
            "reason": reason,
            "threshold_key": threshold_key,
            "status": admin_state.status,
            "actual_value": admin_state.actual_value,
            "provider_budget_active": provider_budget_active,
            "blocked_capabilities": blocked_capabilities,
        }

    def _log_recovery_evaluation(
        self,
        scope: str,
        entity_id: int,
        entity_name: str,
        eligible: bool,
        blocking_reason: Optional[str],
        state: Optional[DegradationState] = None,
        provider_health: Optional[float] = None,
        provider_states: Optional[Dict[str, Any]] = None,
        threshold_key: Optional[str] = None,
        threshold_current_value: Optional[float] = None,
        threshold_recovery_value: Optional[float] = None,
        evaluated_by: str = "threshold_monitor"
    ) -> None:
        """
        Log a recovery evaluation to the RecoveryEvaluation table for debugging.

        This creates a persistent record of every recovery evaluation, making it
        easy to understand why recovery keeps getting blocked.

        Also sends a notification if recovery has been blocked repeatedly.
        """
        try:
            # Extract hysteresis info from state
            hysteresis_elapsed = None
            hysteresis_stable_since = None

            if state and state.trigger_metrics:
                # Check for internal metric hysteresis
                stable_since_str = state.trigger_metrics.get("recovery_stable_since")
                if not stable_since_str:
                    # Check for provider-based hysteresis
                    stable_since_str = state.trigger_metrics.get("provider_recovery_stable_since")

                if stable_since_str:
                    try:
                        hysteresis_stable_since = datetime.fromisoformat(stable_since_str)
                        hysteresis_elapsed = (
                            datetime.now(timezone.utc) - hysteresis_stable_since
                        ).total_seconds() / 60
                    except (ValueError, TypeError):
                        pass

            # Resolve hysteresis from the cascade for the entity's home
            # ecosystem so the logged "required minutes" matches what the
            # recovery check is actually waiting for.
            hysteresis_required = (
                self._hysteresis_minutes_for_state(state)
                if state is not None
                else self.resolver.hysteresis_minutes(ADMIN_ECOSYSTEM_ID)
            )

            evaluation = RecoveryEvaluation(
                scope=scope,
                entity_id=entity_id,
                entity_name=entity_name,
                eligible=eligible,
                blocking_reason=blocking_reason,
                recovery_mode=state.recovery_mode if state else None,
                current_status=state.status if state else None,
                provider_health=provider_health,
                provider_states=provider_states or {},
                hysteresis_required_minutes=hysteresis_required,
                hysteresis_elapsed_minutes=hysteresis_elapsed,
                hysteresis_stable_since=hysteresis_stable_since,
                threshold_key=threshold_key or (state.threshold_key if state else None),
                threshold_current_value=threshold_current_value,
                threshold_recovery_value=threshold_recovery_value,
                evaluated_by=evaluated_by,
            )

            self.db.add(evaluation)
            self.db.commit()

            # Check if we should send a notification about persistent recovery blocking
            if not eligible:
                self._check_and_notify_persistent_blocking(
                    scope, entity_id, entity_name, blocking_reason
                )

        except Exception as e:
            logger.debug(f"Failed to log recovery evaluation (best-effort): {e}")
            self.db.rollback()

    def _check_and_notify_persistent_blocking(
        self,
        scope: str,
        entity_id: int,
        entity_name: str,
        blocking_reason: Optional[str],
    ) -> None:
        """
        Check if recovery has been blocked repeatedly and send notification if so.

        Sends a notification when:
        - Recovery has been blocked 3+ times in the last hour
        - No notification was sent for this entity in the last 2 hours
        """
        try:
            # Count blocked evaluations in last hour
            one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
            blocked_count = self.db.query(RecoveryEvaluation).filter(
                RecoveryEvaluation.scope == scope,
                RecoveryEvaluation.entity_id == entity_id,
                RecoveryEvaluation.eligible == False,
                RecoveryEvaluation.evaluated_at >= one_hour_ago,
            ).count()

            # Only notify on exactly the 3rd block (not every subsequent one)
            if blocked_count != 3:
                return

            # Check if we already sent a notification recently (2 hours)
            from modules.models import Notification
            two_hours_ago = datetime.now(timezone.utc) - timedelta(hours=2)
            recent_notif = self.db.query(Notification).filter(
                Notification.type == "recovery_blocked",
                Notification.data["scope"].astext == scope,
                Notification.data["entity_id"].astext == str(entity_id),
                Notification.created_at >= two_hours_ago,
            ).first()

            if recent_notif:
                return  # Already notified recently

            # Send notification to admins
            try:
                from modules.services.notification_service import NotificationService
                from modules.constants import ADMIN_ECOSYSTEM_ID

                notification_service = NotificationService(self.db, ecosystem_id=ADMIN_ECOSYSTEM_ID)
                admin_user_ids = notification_service.get_ecosystem_admin_user_ids()

                import asyncio
                for user_id in admin_user_ids:
                    try:
                        asyncio.get_event_loop().run_until_complete(
                            notification_service.create_notification(
                                user_id=user_id,
                                notification_type="recovery_blocked",
                                title=f"Recovery Blocked: {entity_name}",
                                message=f"{scope.title()} '{entity_name}' has been blocked from recovery 3 times. Reason: {blocking_reason or 'Unknown'}",
                                data={
                                    "scope": scope,
                                    "entity_id": entity_id,
                                    "entity_name": entity_name,
                                    "blocking_reason": blocking_reason,
                                    "blocked_count": blocked_count,
                                },
                                priority="high",
                                group_key=f"recovery_blocked:{scope}:{entity_id}",
                                dedupe_key=f"recovery_blocked:{scope}:{entity_id}",
                            )
                        )
                    except RuntimeError:
                        # No event loop - try creating one
                        asyncio.run(
                            notification_service.create_notification(
                                user_id=user_id,
                                notification_type="recovery_blocked",
                                title=f"Recovery Blocked: {entity_name}",
                                message=f"{scope.title()} '{entity_name}' has been blocked from recovery 3 times. Reason: {blocking_reason or 'Unknown'}",
                                data={
                                    "scope": scope,
                                    "entity_id": entity_id,
                                    "entity_name": entity_name,
                                    "blocking_reason": blocking_reason,
                                    "blocked_count": blocked_count,
                                },
                                priority="high",
                                group_key=f"recovery_blocked:{scope}:{entity_id}",
                                dedupe_key=f"recovery_blocked:{scope}:{entity_id}",
                            )
                        )

                logger.info(
                    f"[RECOVERY] Sent notification: {scope} '{entity_name}' recovery blocked {blocked_count} times"
                )

            except Exception as e:
                logger.debug(f"Failed to send recovery blocked notification: {e}")

        except Exception as e:
            logger.debug(f"Failed to check persistent blocking (best-effort): {e}")

    def is_in_grace_period(self) -> bool:
        """
        Check if the system is currently in a post-reset grace period.

        During the grace period, degradation actions should be skipped to avoid
        false positives from transient startup failures.

        Returns:
            True if still within grace period, False otherwise
        """
        try:
            admin_eco = self.db.query(Ecosystem).filter(
                Ecosystem.id == ADMIN_ECOSYSTEM_ID
            ).first()

            if not admin_eco or not admin_eco.settings:
                return False

            grace_end_str = admin_eco.settings.get(GRACE_PERIOD_SETTING_KEY)
            if not grace_end_str:
                return False

            # Parse the ISO format timestamp
            grace_end = datetime.fromisoformat(grace_end_str.replace("Z", "+00:00"))
            now = datetime.now(timezone.utc)

            if now < grace_end:
                remaining = (grace_end - now).total_seconds() / 60
                logger.info(
                    f"System in degradation grace period - {remaining:.1f} minutes remaining. "
                    f"Degradation actions will be skipped."
                )
                return True

            return False

        except Exception as e:
            logger.warning(f"Error checking grace period: {e}")
            return False

    def is_in_seed_cost_anomaly_warmup(self) -> bool:
        """Return True while seeded ecosystems are still in their post-seed cost warmup window."""
        try:
            admin_eco = self.db.query(Ecosystem).filter(
                Ecosystem.id == ADMIN_ECOSYSTEM_ID
            ).first()

            if not admin_eco or not admin_eco.settings:
                return False

            warmup_end_str = admin_eco.settings.get(SEED_COST_WARMUP_END_SETTING_KEY)
            if not warmup_end_str:
                return False

            warmup_end = datetime.fromisoformat(warmup_end_str.replace("Z", "+00:00"))
            return datetime.now(timezone.utc) < warmup_end
        except Exception as e:
            logger.warning("Error checking seed cost warmup: %s", e)
            return False

    async def run_evaluation(
        self,
        scope: Optional[str] = None,
        dry_run: bool = False
    ) -> MonitoringResult:
        """
        Main entry point - evaluate all scopes and trigger actions.

        Args:
            scope: Optional scope to evaluate ("agent", "ecosystem", "platform", or None for all)
            dry_run: If True, collect actions but do not execute them.

        Returns a MonitoringResult with all evaluation outcomes.
        """
        result = MonitoringResult(started_at=datetime.now(timezone.utc))

        try:
            # Check if we're in a post-reset grace period
            in_grace_period = self.is_in_grace_period()

            # Evaluate based on scope (or all if not specified)
            # We still collect metrics during grace period for visibility,
            # but skip degradation actions.
            if scope is None or scope == "platform":
                result.platform_result = await self._evaluate_platform()

            if scope is None or scope == "ecosystem":
                result.ecosystem_results = await self._evaluate_all_ecosystems()

                # CRITICAL: Also evaluate DISABLED ecosystems for provider-based recovery
                # This breaks the catch-22 where disabled ecosystems can't generate
                # internal metrics to prove they're healthy enough to recover.
                disabled_recovery_actions = await self._evaluate_disabled_ecosystems_for_recovery()
                result.ecosystem_results.extend(disabled_recovery_actions)

            if scope is None or scope == "agent":
                result.agent_results = await self._evaluate_all_agents()

            # Execute any degradation/recovery actions (unless dry_run or in grace period)
            all_actions = [result.platform_result] if result.platform_result else []
            all_actions.extend(result.ecosystem_results)
            all_actions.extend(result.agent_results)

            for action in all_actions:
                if action and action.action in ("degrade", "disable", "recover"):
                    if in_grace_period and action.action != "recover":
                        # Skip new degradations during grace period, but still allow recovery
                        logger.info(
                            f"[GRACE_PERIOD] Skipping action: {action.scope.value}:{action.entity_id} -> {action.action}"
                        )
                        continue
                    if dry_run:
                        # Track that we would have taken action
                        result.actions_taken += 1
                        logger.info(f"[DRY_RUN] Would execute action: {action.scope.value}:{action.entity_id} -> {action.action}")
                    else:
                        try:
                            await self.action_service.execute_action(action)
                            result.actions_taken += 1
                            # Send cost-specific alerts if this was a cost threshold
                            self._send_cost_alert_if_applicable(action)
                        except Exception as e:
                            error_msg = f"Failed to execute action for {action.scope.value}:{action.entity_id}: {e}"
                            logger.error(error_msg)
                            result.errors.append(error_msg)

        except Exception as e:
            logger.exception(f"Error in threshold monitoring: {e}")
            result.errors.append(str(e))

        result.finished_at = datetime.now(timezone.utc)
        return result

    # =========================================================================
    # AGENT EVALUATION
    # =========================================================================

    async def _evaluate_all_agents(self) -> List[DegradationAction]:
        """Evaluate all enabled agents."""
        agents = self.db.query(Agent).filter(
            Agent.enabled == True,
            Agent.is_platform_agent == False,  # Skip system agents for now
        ).all()

        actions = []
        for agent in agents:
            try:
                action = await self._evaluate_agent(agent)
                if action:
                    actions.append(action)
            except Exception as e:
                logger.warning(f"Error evaluating agent {agent.id}: {e}")

        return actions

    async def _evaluate_agent(self, agent: Agent) -> Optional[DegradationAction]:
        """Evaluate a single agent against thresholds."""
        metrics = self._collect_agent_metrics(agent)

        # Resolve thresholds from the agent's home ecosystem cascade so a
        # tenant can tune agent-level windows/recovery without code changes.
        # Top-down cause attribution: while the shared LLM backbone is down, an
        # agent's symptom-rate metrics reflect that container outage, not the
        # agent's own health. Skip them so a provider-level outage cannot
        # hard-disable agents (which would cascade to ecosystem disable via
        # agent_degradation_rate). Structural defects (missing_tool_access) and
        # the tool surface still evaluate — they are independent of the backbone.
        backbone_down = self._provider_backbone_unavailable()

        for key, threshold in self.resolver.iter_for_scope(
            DegradationScope.AGENT.value, agent.ecosystem_id or ADMIN_ECOSYSTEM_ID,
        ):
            if backbone_down and key in _BACKBONE_CONTAMINATED_AGENT_METRICS:
                continue

            value = metrics.metrics.get(key)
            sample_size = metrics.sample_sizes.get(key, 0)

            if value is None:
                continue

            status = evaluate_threshold(threshold, value, sample_size)

            if status == DegradationStatus.DISABLED:
                return DegradationAction(
                    scope=DegradationScope.AGENT,
                    entity_id=agent.id,
                    entity_name=agent.name,
                    action="disable",
                    threshold=threshold,
                    actual_value=value,
                    sample_size=sample_size,
                    reason=f"Critical: {threshold.description} ({value:.1f}% exceeds {threshold.critical_threshold}%)",
                    evidence=self._build_action_evidence(
                        scope=DegradationScope.AGENT,
                        entity_id=agent.id,
                        entity_name=agent.name,
                        threshold=threshold,
                        actual_value=value,
                        sample_size=sample_size,
                    ),
                )
            elif status == DegradationStatus.DEGRADED:
                # Check if already degraded
                current_state = self._get_current_state(DegradationScope.AGENT, agent.id)
                if not current_state or current_state.status == DegradationStatus.HEALTHY.value:
                    return DegradationAction(
                        scope=DegradationScope.AGENT,
                        entity_id=agent.id,
                        entity_name=agent.name,
                        action="degrade",
                        threshold=threshold,
                        actual_value=value,
                        sample_size=sample_size,
                        reason=f"Warning: {threshold.description} ({value:.1f}% exceeds {threshold.warning_threshold}%)",
                        evidence=self._build_action_evidence(
                            scope=DegradationScope.AGENT,
                            entity_id=agent.id,
                            entity_name=agent.name,
                            threshold=threshold,
                            actual_value=value,
                            sample_size=sample_size,
                        ),
                    )

        # Check for recovery if currently degraded/disabled
        current_state = self._get_current_state(DegradationScope.AGENT, agent.id)
        if current_state and current_state.status in (
            DegradationStatus.DEGRADED.value,
            DegradationStatus.DISABLED.value
        ):
            if self._check_recovery_conditions(current_state, metrics):
                return DegradationAction(
                    scope=DegradationScope.AGENT,
                    entity_id=agent.id,
                    entity_name=agent.name,
                    action="recover",
                    threshold=None,
                    actual_value=None,
                    reason="Metrics have returned to healthy levels",
                )

        return None

    def _collect_agent_metrics(self, agent: Agent) -> MetricsSnapshot:
        """Collect metrics for threshold evaluation."""
        window = timedelta(hours=1)
        cutoff = datetime.now(timezone.utc) - window

        snapshot = MetricsSnapshot(
            scope=DegradationScope.AGENT,
            entity_id=agent.id,
            entity_name=agent.name,
        )

        # Get message stats
        messages = self.db.query(Message).join(Conversation).filter(
            Conversation.agent_id == agent.id,
            Message.created_at >= cutoff,
            Message.role == "assistant",
        ).all()

        total_messages = len(messages)
        # Detection (_is_error_message) surfaces credit/rate-limit failures for
        # observability; the degradation counter excludes graceful provider
        # backpressure so billing/quota issues never trip the disable threshold.
        error_messages = sum(
            1 for m in messages
            if self._counts_toward_degradation(self._is_error_message(m), m)
        )

        if total_messages > 0:
            snapshot.metrics["error_rate"] = (error_messages / total_messages) * 100
            snapshot.sample_sizes["error_rate"] = total_messages

        # Get tool call stats
        tool_calls = self.db.query(MCPToolCallLog).filter(
            MCPToolCallLog.agent_id == agent.id,
            MCPToolCallLog.timestamp >= cutoff,
        ).all()

        total_tools = len(tool_calls)
        failed_tools = sum(1 for t in tool_calls if not t.success)

        if total_tools > 0:
            snapshot.metrics["tool_failure_rate"] = (failed_tools / total_tools) * 100
            snapshot.sample_sizes["tool_failure_rate"] = total_tools

        # Get tool-loop incidents: conversations where the same tool was called
        # 3+ times (mirrors GENERAL_TOOL_LOOP_BREAK_THRESHOLD in graph_factory's
        # safe_tool_node circuit breaker). Reuses the tool_calls query above —
        # MCPToolCallLog already carries conversation_id + tool_name per call, so
        # no new tracking is needed, just a group-by over data already collected.
        loop_pair_counts: Dict[Tuple[Optional[int], str], int] = {}
        for t in tool_calls:
            if t.conversation_id is None:
                continue
            pair_key = (t.conversation_id, t.tool_name)
            loop_pair_counts[pair_key] = loop_pair_counts.get(pair_key, 0) + 1
        tool_loop_incidents = sum(1 for count in loop_pair_counts.values() if count >= 3)
        snapshot.metrics["tool_loop_incidents"] = tool_loop_incidents
        snapshot.sample_sizes["tool_loop_incidents"] = 1  # count metric, always evaluable

        # Get consecutive failures
        snapshot.metrics["consecutive_failures"] = self._get_consecutive_failures(agent.id)
        snapshot.sample_sizes["consecutive_failures"] = 1  # Always valid

        # Get LLM failure rate (from messages with provider errors).
        # Graceful credit/rate-limit failures are detected by _is_llm_failure
        # (observability) but excluded from this degradation metric.
        llm_failures = sum(
            1 for m in messages
            if self._counts_toward_degradation(self._is_llm_failure(m), m)
        )
        if total_messages > 0:
            snapshot.metrics["llm_failure_rate"] = (llm_failures / total_messages) * 100
            snapshot.sample_sizes["llm_failure_rate"] = total_messages

        # Get timeout rate
        timeout_messages = sum(1 for m in messages if self._is_timeout(m))
        if total_messages > 0:
            snapshot.metrics["response_timeout_rate"] = (timeout_messages / total_messages) * 100
            snapshot.sample_sizes["response_timeout_rate"] = total_messages

        return snapshot

    def _is_error_message(self, message: Message) -> bool:
        """
        Check if a message represents an error response.

        This is a pure *detection* predicate for observability: a provider
        credit/rate-limit failure IS an error and must be detectable here. The
        separate question of whether that error should count toward the
        degradation circuit-breaker (which disables agents) is answered by
        `_counts_toward_degradation` — graceful provider backpressure is
        excluded there, NOT here. Keeping the graceful short-circuit out of
        this predicate is what lets operators/diagnostics still see billing and
        rate-limit failures while agents are not wrongly disabled for them.

        Uses structured error_type field (Phase 4 intelligent detection).
        Falls back to heuristic text matching for legacy messages without error_type.
        """
        # Primary: Use structured error_type if available
        if hasattr(message, 'error_type') and message.error_type:
            return message.error_type in (
                "rate_limit", "auth", "transient", "budget", "tool_error"
            )

        # Check metadata for error info (intermediate approach)
        if message.message_metadata and message.message_metadata.get("error"):
            return True

        # Legacy fallback: heuristic text matching for old messages
        # TODO: Remove after all messages have error_type populated
        return self._legacy_heuristic_error_check(message)

    def _legacy_heuristic_error_check(self, message: Message) -> bool:
        """
        Legacy heuristic error detection for messages without structured error_type.

        DEPRECATED: This will be removed once error_type is populated for all messages.

        This heuristic aims to detect actual agent failures vs informational messages.
        It avoids false positives from:
        - Messages displaying error info to users (e.g., "Last error: ...")
        - Polite agent phrases (e.g., "I apologize for the delay")
        - Normal search results (e.g., "Failed to find any matching...")
        """
        if not message.content:
            return False

        content = message.content
        content_lower = content.lower()

        # NOTE: graceful provider backpressure (credit/rate-limit) is intentionally
        # NOT short-circuited here. This is a detection predicate; those messages
        # ARE errors and must be observable. Excluding them from the degradation
        # circuit-breaker happens in `_counts_toward_degradation`, not here.

        # Strong error indicators - these are definitive system errors
        # These patterns indicate the agent/system failed, not just discussing errors
        strong_error_patterns = [
            # Provider failure indicators
            "all providers failed",
            "allprovidersfailederror",
            "llm provider",
            "temporarily disabled due to",
            # Authentication/credit errors
            "authentication failure",
            "api key",
            "insufficient credits",
            "payment required",
            # Rate limiting
            "rate limit exceeded",
            "rate limit",
            "ratelimit",
            "quota exceeded",
            "too many requests",
            # Server errors
            "internal server error",
            "connection refused",
            "timeout exceeded",
            "connection error",
            # Model errors
            "model not found",
            "context length exceeded",
            # LiteLLM error patterns (no spaces in class names)
            "apierror",
            "badrequest",
            "openrouterexception",
            "litellm.",
        ]

        # Check for strong patterns first
        if any(pattern in content_lower for pattern in strong_error_patterns):
            return True

        # Weak indicators that need additional context
        # Only count as errors if message is short (actual error response)
        # or starts with the error phrase (not buried in explanatory text)
        weak_error_patterns = [
            ("exception:", 200),  # (pattern, max_length_for_weak_match)
            ("internal error", 300),
            ("unable to complete your request", 300),
        ]

        for pattern, max_length in weak_error_patterns:
            if pattern in content_lower:
                # Short messages with error patterns are likely actual errors
                if len(content) < max_length:
                    return True
                # Or if pattern is near the start of message
                idx = content_lower.find(pattern)
                if idx < 50:
                    return True

        return False

    def _is_llm_failure(self, message: Message) -> bool:
        """
        Check if a message represents an LLM provider failure.

        This is a pure *detection* predicate for observability. A credit or
        rate-limit exhaustion IS a provider failure and must be detectable here
        so operators and diagnostics can see it. Whether such a failure should
        trip the degradation circuit-breaker (retrying/disabling won't fix a
        billing problem) is decided separately in `_counts_toward_degradation`,
        which excludes graceful provider backpressure. Do NOT re-add a graceful
        short-circuit here — that would make billing/rate-limit failures
        invisible to detection.

        Uses structured error_type field for accurate detection.
        Falls back to heuristic matching for legacy messages.
        """
        if not message.content:
            return True  # Empty response is a failure

        # Primary: Use structured error_type
        if hasattr(message, 'error_type') and message.error_type:
            return message.error_type in ("rate_limit", "auth", "transient", "budget")

        # Legacy fallback: heuristic text matching
        content_lower = message.content.lower()
        llm_error_indicators = [
            # Rate limiting
            "rate limit",
            "ratelimit",
            "quota exceeded",
            "too many requests",
            # Provider errors (including litellm patterns without spaces)
            "apierror",
            "api error",
            "all providers failed",
            "allprovidersfailederror",
            "openrouterexception",
            "badrequest",
            "litellm.",
            # Credit/payment
            "insufficient credits",
            "payment required",
            # Auth
            "authentication failed",
            "invalid api key",
            "unauthorized",
            # Model issues
            "model not available",
            "model not found",
            "context length exceeded",
            # Connection
            "connection error",
            "connection refused",
            "timeout",
        ]
        return any(ind in content_lower for ind in llm_error_indicators)

    def _is_graceful_message_block(self, message: Message) -> bool:
        """Return True when a message reflects intentional provider backpressure/pause."""
        error_type = getattr(message, "error_type", None)
        if error_type in _GRACEFUL_MESSAGE_ERROR_TYPES:
            return True

        details_parts = [
            getattr(message, "content", None),
        ]
        error_details = getattr(message, "error_details", None)
        if error_details:
            details_parts.append(str(error_details))
        metadata = getattr(message, "message_metadata", None)
        if metadata:
            details_parts.append(str(metadata))

        details = " ".join(str(part) for part in details_parts if part).lower()
        if not details:
            return False
        return any(pattern in details for pattern in _GRACEFUL_PROVIDER_PATTERNS)

    def _counts_toward_degradation(self, is_failure: bool, message: Message) -> bool:
        """Gate a detected failure through the degradation circuit-breaker.

        This is the *product decision* boundary between detection and the
        degradation circuit-breaker. `_is_error_message` / `_is_llm_failure`
        answer "is this a failure?" (observability — a credit/rate-limit
        exhaustion IS a provider failure and must be detectable). This method
        answers the different question "should this failure be allowed to
        degrade/disable the entity?" — pass in the already-computed detection
        result for the specific metric being counted so each metric keeps its
        own predicate.

        Graceful provider backpressure (insufficient credits, rate limits,
        intentional pauses) is a failure but must NOT trip the breaker:
        retrying or disabling the agent will not fix a billing/quota problem,
        and disabling would wrongly take the agent offline for an operator
        billing issue. So such failures are counted for observability but
        excluded from the degradation rate metrics (error_rate,
        llm_failure_rate, overall_error_rate) that feed the disable thresholds.
        """
        if not is_failure:
            return False
        return not self._is_graceful_message_block(message)

    def _is_timeout(self, message: Message) -> bool:
        """Check if a message represents a timeout."""
        if message.response_time_ms and message.response_time_ms > 120000:  # 2 minutes
            return True

        # Check structured error_type first
        if hasattr(message, 'error_type') and message.error_type == "transient":
            # Check error_details for timeout indicator
            if hasattr(message, 'error_details') and message.error_details:
                if message.error_details.get("timeout"):
                    return True

        if message.content and "timeout" in message.content.lower():
            return True
        return False

    def _is_graceful_task_block(self, task: Task) -> bool:
        """
        Ignore failures caused by intentional pause/backpressure states.

        These should not contribute to ecosystem task-failure degradation because the
        platform is already failing gracefully and waiting for recovery/config changes.
        """
        if not task or getattr(task, "status", None) != "failed":
            return False

        details = " ".join(
            str(value)
            for value in (
                getattr(task, "error", None),
                getattr(task, "last_error", None),
                getattr(task, "result", None),
            )
            if value
        ).lower()
        if not details:
            return False

        if (
            "failed to get or create collection" in details
            and self._has_active_provider_budget_circuit()
        ):
            return True

        graceful_patterns = [
            "ecosystem unavailable",
            "workspace is temporarily unavailable",
            "ecosystem is inactive",
            "no active vector provider configured",
            "no vector provider configured",
            "no embedding model or provider configured",
            "no default embedding model configured",
            "chromadb not reachable",
            "provider unavailable",
            "activity_blocked",
            *_GRACEFUL_PROVIDER_PATTERNS,
        ]
        return any(pattern in details for pattern in graceful_patterns)

    def _is_graceful_workflow_block(self, workflow: WorkflowExecution) -> bool:
        """Ignore workflow failures caused by provider backpressure or paused activity."""
        if not workflow or getattr(workflow, "status", None) != "failed":
            return False

        details = " ".join(
            str(value)
            for value in (
                getattr(workflow, "error_message", None),
                getattr(workflow, "output_state", None),
                getattr(workflow, "execution_trace", None),
            )
            if value
        ).lower()
        if not details:
            return False

        if (
            "failed to get or create collection" in details
            and self._has_active_provider_budget_circuit()
        ):
            return True

        graceful_patterns = [
            "activity_blocked",
            "provider unavailable",
            "workspace is temporarily unavailable",
            # Pre-flight breaker check at workflows/nodes/agents.py raises with
            # this exact phrase when an LLM circuit is open. That's provider
            # backpressure, not a workflow defect — exclude from the failure
            # rate the same way "provider unavailable" is excluded.
            "workflow cannot proceed until provider is restored",
            # Workflow definition bugs (compile errors, contract violations)
            # should NOT contribute to ecosystem health degradation. The
            # `workflow_failure_rate` threshold is meant to catch runtime
            # health regressions, not deterministic broken-by-design YAML or
            # function signatures. Surface those through workflow validation
            # tooling instead so they don't auto-disable an ecosystem and
            # mask the actual problem.
            "failed to compile workflow",
            "without a summary_id",
            *_GRACEFUL_PROVIDER_PATTERNS,
        ]
        return any(pattern in details for pattern in graceful_patterns)

    def _has_active_provider_budget_circuit(self) -> bool:
        """Return True when a provider-wide credit/budget circuit is active."""
        try:
            return (
                self.db.query(ProviderCircuitBreaker)
                .filter(
                    ProviderCircuitBreaker.model.is_(None),
                    ProviderCircuitBreaker.ecosystem_id.is_(None),
                    ProviderCircuitBreaker.state.in_(["open", "half_open"]),
                    ProviderCircuitBreaker.last_error_type == "budget",
                )
                .first()
                is not None
            )
        except Exception:
            return False

    def _provider_backbone_unavailable(self) -> bool:
        """Return True when the platform-wide LLM backbone is not serving.

        A platform-wide provider circuit breaker (``model IS NULL`` and
        ``ecosystem_id IS NULL``) in ``open`` or ``half_open`` means the shared
        LLM layer is down or not yet recovered. That is an *infrastructure*
        condition, not a per-agent or per-ecosystem fault. Callers use it to
        suppress symptom-rate degradation of descendants so a platform-level
        outage cannot be mis-attributed downward — top-down cause attribution:
        a starved child is inherited-unavailable, not self-failed.

        Deliberately does NOT filter on ``last_error_type``. A recovery probe
        overwrites ``last_error_type`` with ``probe_failure``, so keying on
        ``== 'budget'`` (as ``_has_active_provider_budget_circuit`` does) makes
        the signal silently vanish mid-outage — exactly when it is needed. The
        circuit being open/half_open *at all* is the authoritative "not serving"
        signal regardless of the most recent error class.

        Single-signal by design: any open platform-wide backbone circuit gates
        all descendants. With multiple providers this errs toward not-penalizing
        (the safe direction for this invariant); a per-provider refinement can be
        layered later if tenants run divergent backbones.
        """
        try:
            return (
                self.db.query(ProviderCircuitBreaker)
                .filter(
                    ProviderCircuitBreaker.model.is_(None),
                    ProviderCircuitBreaker.ecosystem_id.is_(None),
                    ProviderCircuitBreaker.state.in_(["open", "half_open"]),
                )
                .first()
                is not None
            )
        except Exception:
            logger.debug("provider backbone availability check failed", exc_info=True)
            return False

    def _get_consecutive_failures(self, agent_id: int) -> int:
        """Get count of consecutive recent conversation failures."""
        # Get recent conversations ordered by creation time
        recent_convos = self.db.query(Conversation).filter(
            Conversation.agent_id == agent_id,
        ).order_by(Conversation.created_at.desc()).limit(10).all()

        consecutive = 0
        for conv in recent_convos:
            # Check if conversation has any successful assistant messages
            has_success = self.db.query(Message).filter(
                Message.conversation_id == conv.id,
                Message.role == "assistant",
            ).first() is not None

            if not has_success:
                consecutive += 1
            else:
                break

        return consecutive

    # =========================================================================
    # ECOSYSTEM EVALUATION
    # =========================================================================

    async def _evaluate_all_ecosystems(self) -> List[DegradationAction]:
        """Evaluate all active ecosystems."""
        ecosystems = self.db.query(Ecosystem).filter(
            Ecosystem.is_active == True,
        ).all()

        actions = []
        for ecosystem in ecosystems:
            try:
                action = await self._evaluate_ecosystem(ecosystem)
                if action:
                    actions.append(action)
            except Exception as e:
                logger.warning(f"Error evaluating ecosystem {ecosystem.id}: {e}")

        return actions

    async def _evaluate_ecosystem(self, ecosystem: Ecosystem) -> Optional[DegradationAction]:
        """Evaluate a single ecosystem against thresholds."""
        metrics = self._collect_ecosystem_metrics(ecosystem)
        current_state = self._get_current_state(DegradationScope.ECOSYSTEM, ecosystem.id)
        cost_warmup_active = self.is_in_seed_cost_anomaly_warmup()
        cost_velocity_guardrails = self._get_cost_velocity_guardrails(ecosystem.id)
        cost_velocity_floor_reason = self._get_cost_velocity_floor_reason(ecosystem.id, metrics)

        if not cost_velocity_guardrails.get("enabled", True):
            if (
                current_state
                and current_state.status in (
                    DegradationStatus.DEGRADED.value,
                    DegradationStatus.DISABLED.value,
                )
                and current_state.threshold_key == "ecosystem.cost_velocity_anomaly"
            ):
                return DegradationAction(
                    scope=DegradationScope.ECOSYSTEM,
                    entity_id=ecosystem.id,
                    entity_name=ecosystem.name,
                    action="recover",
                    threshold=None,
                    actual_value=metrics.metrics.get("cost_velocity_anomaly"),
                    reason=(
                        "Cost velocity monitoring is disabled "
                        "(activity_control.cost_guardrails.cost_velocity.enabled=false)"
                    ),
                )

        if (
            cost_warmup_active
            and current_state
            and current_state.status in (
                DegradationStatus.DEGRADED.value,
                DegradationStatus.DISABLED.value,
            )
            and current_state.threshold_key == "ecosystem.cost_velocity_anomaly"
        ):
            return DegradationAction(
                scope=DegradationScope.ECOSYSTEM,
                entity_id=ecosystem.id,
                entity_name=ecosystem.name,
                action="recover",
                threshold=None,
                actual_value=metrics.metrics.get("cost_velocity_anomaly"),
                reason="Post-seed cost anomaly warmup active",
            )

        if (
            cost_velocity_floor_reason
            and current_state
            and current_state.status in (
                DegradationStatus.DEGRADED.value,
                DegradationStatus.DISABLED.value,
            )
            and current_state.threshold_key == "ecosystem.cost_velocity_anomaly"
        ):
            return DegradationAction(
                scope=DegradationScope.ECOSYSTEM,
                entity_id=ecosystem.id,
                entity_name=ecosystem.name,
                action="recover",
                threshold=None,
                actual_value=metrics.metrics.get("cost_velocity_anomaly"),
                reason=cost_velocity_floor_reason,
            )

        if (
            cost_velocity_guardrails.get("enabled", True)
            and not cost_warmup_active
            and current_state
            and current_state.status in (
                DegradationStatus.DEGRADED.value,
                DegradationStatus.DISABLED.value,
            )
            and current_state.threshold_key == "ecosystem.cost_velocity_anomaly"
            and metrics.metrics.get("cost_velocity_anomaly") is None
        ):
            return DegradationAction(
                scope=DegradationScope.ECOSYSTEM,
                entity_id=ecosystem.id,
                entity_name=ecosystem.name,
                action="recover",
                threshold=None,
                actual_value=None,
                reason=(
                    "Cost velocity anomaly cleared: current spend sample does not meet "
                    "minimum confidence gates (absolute USD and per-window record counts)"
                ),
            )

        # Resolve via the per-ecosystem cascade so tenants can tune their
        # own ecosystem-level thresholds. The resolver returns a fresh
        # ThresholdConfig per call (overrides applied via dataclasses.replace),
        # so reassembling the keyed dict here is safe.
        ecosystem_thresholds: Dict[str, ThresholdConfig] = dict(
            self.resolver.iter_for_scope(
                DegradationScope.ECOSYSTEM.value, int(ecosystem.id),
            )
        )
        threshold_keys = list(ecosystem_thresholds.keys())
        if "llm_provider_health" in threshold_keys:
            threshold_keys.remove("llm_provider_health")
            threshold_keys.insert(0, "llm_provider_health")
        if cost_warmup_active and "cost_velocity_anomaly" in threshold_keys:
            threshold_keys.remove("cost_velocity_anomaly")
        if not cost_velocity_guardrails.get("enabled", True) and "cost_velocity_anomaly" in threshold_keys:
            threshold_keys.remove("cost_velocity_anomaly")
        if cost_velocity_floor_reason and "cost_velocity_anomaly" in threshold_keys:
            threshold_keys.remove("cost_velocity_anomaly")

        # Top-down cause attribution: while the shared LLM backbone is down, an
        # ecosystem's symptom-rate metrics reflect that container outage, not the
        # ecosystem's own health. Skip them so the outage cannot hard-disable the
        # ecosystem via agent_degradation_rate / overall_error_rate (neither is
        # pause-only) or flap its pause reason. llm_provider_health stays in play
        # — it IS the correct top-level signal and pauses reversibly. Cost/budget
        # metrics are independent of the backbone and keep firing.
        backbone_down = self._provider_backbone_unavailable()

        for key in threshold_keys:
            if backbone_down and key in _BACKBONE_CONTAMINATED_ECOSYSTEM_METRICS:
                continue

            threshold = ecosystem_thresholds[key]
            value = metrics.metrics.get(key)
            sample_size = metrics.sample_sizes.get(key, 0)

            if value is None:
                continue

            status = evaluate_threshold(threshold, value, sample_size)

            if status == DegradationStatus.DISABLED:
                # Idempotency: do not re-issue the disable/pause every cycle when
                # the ecosystem is already in a degraded-or-disabled state for
                # THIS metric. Pause-only disables (e.g. llm_provider_health) map
                # to a reversible pause stored as status 'degraded', so an
                # already-paused ecosystem reads as DEGRADED here — both count as
                # "already handled". Mirrors the DEGRADED branch guard below and
                # stops the per-cycle degradation_pause event flapping. A
                # DIFFERENT metric going critical still escalates (different key).
                if (
                    current_state
                    and current_state.threshold_key == threshold.key
                    and current_state.status in (
                        DegradationStatus.DEGRADED.value,
                        DegradationStatus.DISABLED.value,
                    )
                ):
                    continue
                return DegradationAction(
                    scope=DegradationScope.ECOSYSTEM,
                    entity_id=ecosystem.id,
                    entity_name=ecosystem.name,
                    action="disable",
                    threshold=threshold,
                    actual_value=value,
                    sample_size=sample_size,
                    reason=f"Critical: {threshold.description}",
                    evidence=self._build_action_evidence(
                        scope=DegradationScope.ECOSYSTEM,
                        entity_id=ecosystem.id,
                        entity_name=ecosystem.name,
                        threshold=threshold,
                        actual_value=value,
                        sample_size=sample_size,
                    ),
                )
            elif status == DegradationStatus.DEGRADED:
                if not current_state or current_state.status == DegradationStatus.HEALTHY.value:
                    return DegradationAction(
                        scope=DegradationScope.ECOSYSTEM,
                        entity_id=ecosystem.id,
                        entity_name=ecosystem.name,
                        action="degrade",
                        threshold=threshold,
                        actual_value=value,
                        sample_size=sample_size,
                        reason=f"Warning: {threshold.description}",
                        evidence=self._build_action_evidence(
                            scope=DegradationScope.ECOSYSTEM,
                            entity_id=ecosystem.id,
                            entity_name=ecosystem.name,
                            threshold=threshold,
                            actual_value=value,
                            sample_size=sample_size,
                        ),
                    )

        # Check recovery
        if current_state and current_state.status in (
            DegradationStatus.DEGRADED.value,
            DegradationStatus.DISABLED.value
        ):
            if self._check_recovery_conditions(current_state, metrics):
                return DegradationAction(
                    scope=DegradationScope.ECOSYSTEM,
                    entity_id=ecosystem.id,
                    entity_name=ecosystem.name,
                    action="recover",
                    threshold=None,
                    actual_value=None,
                    reason="Ecosystem metrics have stabilized",
                )

        return None

    def _get_cost_velocity_guardrails(self, ecosystem_id: int) -> Dict[str, Any]:
        """Return cascaded cost-velocity guardrails from activity_control settings."""
        config: Dict[str, Any] = dict(DEFAULT_COST_VELOCITY_GUARDRAILS)
        try:
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager(self.db)
            activity_control, _, _ = config_manager.get_activity_control_config(ecosystem_id)
            raw = {}
            if isinstance(activity_control, dict):
                cost_guardrails = activity_control.get("cost_guardrails")
                if isinstance(cost_guardrails, dict):
                    cost_velocity = cost_guardrails.get("cost_velocity")
                    if isinstance(cost_velocity, dict):
                        raw = cost_velocity

            if "enabled" in raw:
                config["enabled"] = bool(raw["enabled"])
            for key in ("minimum_recent_spend_usd", "minimum_baseline_spend_usd"):
                if key in raw and raw[key] is not None:
                    config[key] = max(0.0, float(raw[key]))
            for key in ("minimum_recent_record_count", "minimum_baseline_record_count"):
                if key in raw and raw[key] is not None:
                    config[key] = max(0, int(raw[key]))
        except Exception as exc:
            logger.warning(
                "Failed to load cost velocity guardrails for ecosystem %s: %s",
                ecosystem_id,
                exc,
            )

        return config

    def _get_cost_velocity_floor_reason(
        self,
        ecosystem_id: int,
        metrics: MetricsSnapshot,
    ) -> Optional[str]:
        """Return a suppression reason when cost velocity is below configured spend floors."""
        velocity_ratio = metrics.metrics.get("cost_velocity_anomaly")
        if velocity_ratio is None:
            return None

        guardrails = self._get_cost_velocity_guardrails(ecosystem_id)
        if not guardrails.get("enabled", True):
            return None

        recent_cost = float(metrics.metrics.get("cost_velocity_recent_spend_usd", 0.0) or 0.0)
        baseline_cost = float(metrics.metrics.get("cost_velocity_baseline_spend_usd", 0.0) or 0.0)
        minimum_recent = float(guardrails.get("minimum_recent_spend_usd", 0.0) or 0.0)
        minimum_baseline = float(guardrails.get("minimum_baseline_spend_usd", 0.0) or 0.0)

        below_recent = recent_cost < minimum_recent
        below_baseline = baseline_cost < minimum_baseline
        if not (below_recent or below_baseline):
            return None

        blockers = []
        if below_recent:
            blockers.append(f"recent spend ${recent_cost:.6f} is below floor ${minimum_recent:.6f}")
        if below_baseline:
            blockers.append(f"baseline spend ${baseline_cost:.6f} is below floor ${minimum_baseline:.6f}")

        return (
            "Cost velocity anomaly suppressed by configured spend floor: "
            + "; ".join(blockers)
        )

    def _collect_ecosystem_metrics(self, ecosystem: Ecosystem) -> MetricsSnapshot:
        """Collect aggregate metrics for an ecosystem."""
        window = timedelta(hours=1)
        cutoff = datetime.now(timezone.utc) - window
        agent_scope_filters = [Agent.ecosystem_id == ecosystem.id]
        if ecosystem.id == ADMIN_ECOSYSTEM_ID:
            # The admin ecosystem can contain ordinary tenant/dev agents. Those
            # agents should not trip platform-facing admin ecosystem thresholds.
            agent_scope_filters.append(Agent.is_platform_agent == True)  # noqa: E712

        snapshot = MetricsSnapshot(
            scope=DegradationScope.ECOSYSTEM,
            entity_id=ecosystem.id,
            entity_name=ecosystem.name,
        )

        # Count agents in degraded/disabled state
        total_agents = self.db.query(Agent).filter(
            *agent_scope_filters,
            Agent.enabled == True,
        ).count()

        degraded_agents = self.db.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.AGENT.value,
            DegradationState.status.in_([
                DegradationStatus.DEGRADED.value,
                DegradationStatus.DISABLED.value
            ]),
        ).join(
            Agent, DegradationState.entity_id == Agent.id
        ).filter(
            *agent_scope_filters,
        ).count()

        if total_agents > 0:
            snapshot.metrics["agent_degradation_rate"] = (degraded_agents / total_agents) * 100
            snapshot.sample_sizes["agent_degradation_rate"] = total_agents

        # Overall ecosystem error rate
        # Explicit join condition to avoid ambiguity (Conversation has multiple FK to Agent)
        messages = self.db.query(Message).join(
            Conversation, Message.conversation_id == Conversation.id
        ).join(
            Agent, Conversation.agent_id == Agent.id
        ).filter(
            *agent_scope_filters,
            Message.created_at >= cutoff,
            Message.role == "assistant",
        ).all()

        total_messages = len(messages)
        # Exclude graceful provider backpressure from the degradation counter;
        # such failures are still detectable via _is_error_message for reporting.
        error_messages = sum(
            1 for m in messages
            if self._counts_toward_degradation(self._is_error_message(m), m)
        )

        if total_messages > 0:
            snapshot.metrics["overall_error_rate"] = (error_messages / total_messages) * 100
            snapshot.sample_sizes["overall_error_rate"] = total_messages

        # Workflow failure rate
        workflows = self.db.query(WorkflowExecution).filter(
            WorkflowExecution.ecosystem_id == ecosystem.id,
            WorkflowExecution.started_at >= cutoff,
            WorkflowExecution.status.in_(["completed", "failed"]),
        ).all()

        actionable_workflows = [w for w in workflows if not self._is_graceful_workflow_block(w)]
        total_workflows = len(actionable_workflows)
        failed_workflows = sum(1 for w in actionable_workflows if w.status == "failed")

        if total_workflows > 0:
            snapshot.metrics["workflow_failure_rate"] = (failed_workflows / total_workflows) * 100
            snapshot.sample_sizes["workflow_failure_rate"] = total_workflows

        # Task failure rate
        tasks = self.db.query(Task).filter(
            Task.ecosystem_id == ecosystem.id,
            Task.updated_at >= cutoff,
            Task.status.in_(["completed", "failed"]),
        ).all()

        actionable_tasks = [t for t in tasks if not self._is_graceful_task_block(t)]
        total_tasks = len(actionable_tasks)
        failed_tasks = sum(1 for t in actionable_tasks if t.status == "failed")

        if total_tasks > 0:
            snapshot.metrics["task_failure_rate"] = (failed_tasks / total_tasks) * 100
            snapshot.sample_sizes["task_failure_rate"] = total_tasks

        # Cost metrics (2026-03)
        self._collect_ecosystem_cost_metrics(ecosystem, snapshot, cutoff)

        # LLM Provider health metric
        # This enables proactive degradation when providers are unhealthy
        self._collect_ecosystem_provider_health_metric(ecosystem, snapshot)

        return snapshot

    def _provider_served_by_donated_pool(self, provider: str, ecosystem_id: int) -> bool:
        """True when a healthy donated pool key is serving ``provider`` for this
        ecosystem — so the provider is effectively healthy for degradation
        purposes even if the primary circuit is open.

        Mirrors ``provider_health_tasks._donated_key_bypasses_cooldown`` and the
        recovery probe's key resolution: openrouter-scoped, per-ecosystem (the
        platform uses the admin ecosystem's pool), and **fail-closed** — any
        error returns False, so a pool bug can never mask a genuinely-dead
        provider as healthy.

        Delegates to the canonical helper in ``provider_key_pool_service`` so the
        dispatcher, threshold monitor, and degradation summary share one definition.
        """
        from modules.services.provider_key_pool_service import provider_served_by_donated_pool

        return provider_served_by_donated_pool(provider, ecosystem_id)

    def _collect_ecosystem_provider_health_metric(
        self,
        ecosystem: Ecosystem,
        snapshot: MetricsSnapshot,
    ) -> None:
        """
        Collect LLM provider health metric for threshold evaluation.

        This metric is critical for:
        1. Proactive degradation when providers are down
        2. Enabling recovery when disabled ecosystems' providers come back

        The llm_provider_health metric is inverted (higher = better):
        - 1.0 = all providers healthy
        - 0.5 = degraded (triggers warning)
        - 0.0 = all providers down (triggers disable)
        """
        try:
            from modules.services.provider_health_service import (
                ProviderHealthService,
                CircuitState,
            )
            from modules.providers.routing_provider import (
                collect_agent_routing_providers_for_ecosystem,
            )

            system_agents_only = ecosystem.id == ADMIN_ECOSYSTEM_ID
            provider_names = collect_agent_routing_providers_for_ecosystem(
                self.db,
                ecosystem.id,
                system_agents_only=system_agents_only,
            )

            if not provider_names:
                # No providers to check - skip metric
                return

            provider_service = ProviderHealthService(self.db)
            health_scores = []

            for provider in provider_names:
                try:
                    # Check provider-level circuit first
                    circuit = provider_service.get_circuit_state(
                        provider=provider,
                        model=None,
                        ecosystem_id=None,
                    )

                    if circuit.state == CircuitState.OPEN:
                        score = 0.0
                    else:
                        # CLOSED or HALF_OPEN: score from the provider's ACTUAL
                        # recent-call health, not the bare circuit state. A
                        # half-open circuit is RECOVERING, not down — and the
                        # platform-wide (model=None) circuit can stay half-open
                        # indefinitely because the recovery probe has no concrete
                        # model to probe it with (see provider_health_probe
                        # _compose_litellm_model_id, which skips model=None). The
                        # old hard-coded 0.5 for half-open is exactly the disable
                        # threshold (health_score_unhealthy), so a single stuck
                        # platform-wide circuit flap-degraded EVERY ecosystem while
                        # the provider was answering at >90%. Use the measured
                        # success rate as the floor for half-open so a provider
                        # that is actually serving scores healthy, while one that
                        # is genuinely failing still scores low and degrades.
                        hs = provider_service.get_health_score(provider)
                        score = (
                            max(hs.score, hs.success_rate)
                            if circuit.state == CircuitState.HALF_OPEN
                            else hs.score
                        )

                    # Donated-key failover: when the primary provider is degraded
                    # but a healthy donated pool key is serving this ecosystem's
                    # traffic, the provider is effectively healthy. Without this,
                    # the 5-min beat re-measures the (broke) primary circuit and
                    # re-degrades on every restart, undoing the donate-time clear
                    # — the restart flicker. Mirrors the probe / circuit-recovery
                    # donated-key awareness (fail-closed).
                    if score < 1.0 and self._provider_served_by_donated_pool(
                        provider, ecosystem.id
                    ):
                        score = 1.0

                    health_scores.append(score)

                except Exception as e:
                    logger.debug(f"Error checking provider {provider} health: {e}")
                    health_scores.append(0.5)  # Assume degraded on error

            if health_scores:
                avg_health = sum(health_scores) / len(health_scores)

                # Local-first pause guard: this metric drives the ecosystem
                # activity pause (llm_provider_health is pause-only). Averaging
                # per-provider circuit health means one dead cloud provider
                # (openrouter out of credits → score 0.0) drags the average to
                # the critical threshold and pauses the WHOLE ecosystem — even
                # when a healthy provider can still serve. Worse, the average
                # only covers providers named on agent rows, so it can't even
                # see the ecosystem's configured local text_generation default
                # (e.g. ollama) when no agent column names it.
                #
                # The real question this pause guards is "can this ecosystem
                # serve any text generation at all?" Answer it with the
                # health-filtered resolver: if a healthy *coordinated* route
                # exists, report healthy so the ecosystem stays active. Agents
                # then route to that healthy provider via the graph factory's
                # health-aware resolution. When NO provider is healthy the
                # resolver returns None and the low average stands → the pause
                # still fires exactly when it should (nothing can serve).
                recovery_floor = ECOSYSTEM_THRESHOLDS[
                    "llm_provider_health"
                ].recovery_threshold
                if avg_health < recovery_floor:
                    from modules.providers.unified_model_resolver import (
                        resolve_healthy_text_route,
                    )

                    if resolve_healthy_text_route(ecosystem.id) is not None:
                        logger.info(
                            "[PROVIDER_HEALTH] ecosystem %s avg provider health "
                            "%.2f, but a healthy coordinated text route still "
                            "exists — reporting healthy (no activity pause)",
                            ecosystem.id, avg_health,
                        )
                        # Preserve the raw average for observability/debugging.
                        snapshot.metrics["llm_provider_health_raw"] = avg_health
                        avg_health = 1.0

                snapshot.metrics["llm_provider_health"] = avg_health
                snapshot.sample_sizes["llm_provider_health"] = len(health_scores)

        except Exception as e:
            logger.warning(
                f"Error collecting provider health metric for ecosystem {ecosystem.id}: {e}"
            )

    def _collect_ecosystem_cost_metrics(
        self,
        ecosystem: Ecosystem,
        snapshot: MetricsSnapshot,
        cutoff: datetime,
    ) -> None:
        """
        Collect cost-related metrics for threshold evaluation.

        Adds:
        - cost_velocity_anomaly: Ratio of recent-window spend to prior equal-length window,
          only when monitoring is enabled and both windows meet USD + record-count gates.
        - budget_utilization: Percentage of daily budget consumed
        """
        from modules.models import UnifiedCostRecord, EcosystemBudget

        try:
            guardrails = self._get_cost_velocity_guardrails(ecosystem.id)

            # Cost velocity anomaly: compare recent window to previous window
            recent_start = cutoff
            window = datetime.now(timezone.utc) - cutoff
            baseline_start = cutoff - window

            # Recent period cost
            recent_cost = self.db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
                UnifiedCostRecord.ecosystem_id == ecosystem.id,
                UnifiedCostRecord.created_at >= recent_start,
                UnifiedCostRecord.cost_usd.isnot(None),
            ).scalar() or 0
            recent_record_count = self.db.query(UnifiedCostRecord.id).filter(
                UnifiedCostRecord.ecosystem_id == ecosystem.id,
                UnifiedCostRecord.created_at >= recent_start,
                UnifiedCostRecord.cost_usd.isnot(None),
            ).count() or 0

            # Baseline period cost
            baseline_cost = self.db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
                UnifiedCostRecord.ecosystem_id == ecosystem.id,
                UnifiedCostRecord.created_at >= baseline_start,
                UnifiedCostRecord.created_at < recent_start,
                UnifiedCostRecord.cost_usd.isnot(None),
            ).scalar() or 0
            baseline_record_count = self.db.query(UnifiedCostRecord.id).filter(
                UnifiedCostRecord.ecosystem_id == ecosystem.id,
                UnifiedCostRecord.created_at >= baseline_start,
                UnifiedCostRecord.created_at < recent_start,
                UnifiedCostRecord.cost_usd.isnot(None),
            ).count() or 0

            snapshot.metrics["cost_velocity_recent_spend_usd"] = float(recent_cost)
            snapshot.metrics["cost_velocity_baseline_spend_usd"] = float(baseline_cost)
            snapshot.sample_sizes["cost_velocity_recent_spend_usd"] = recent_record_count
            snapshot.sample_sizes["cost_velocity_baseline_spend_usd"] = baseline_record_count

            if guardrails.get("enabled", True):
                min_recent_usd = float(guardrails.get("minimum_recent_spend_usd", 0.0) or 0.0)
                min_baseline_usd = float(guardrails.get("minimum_baseline_spend_usd", 0.0) or 0.0)
                min_recent_records = int(guardrails.get("minimum_recent_record_count", 0) or 0)
                min_baseline_records = int(guardrails.get("minimum_baseline_record_count", 0) or 0)

                recent_ok = (
                    recent_record_count >= min_recent_records
                    and float(recent_cost) >= min_recent_usd
                )
                baseline_ok = (
                    baseline_record_count >= min_baseline_records
                    and float(baseline_cost) >= min_baseline_usd
                )
                if recent_ok and baseline_ok and float(baseline_cost) > 0:
                    velocity_ratio = float(recent_cost) / float(baseline_cost)
                    snapshot.metrics["cost_velocity_anomaly"] = velocity_ratio
                    # Tie sample size to the weaker window so threshold min_sample_size reflects both halves.
                    snapshot.sample_sizes["cost_velocity_anomaly"] = min(
                        recent_record_count,
                        baseline_record_count,
                    )

            # Budget utilization
            budget = self.db.query(EcosystemBudget).filter(
                EcosystemBudget.ecosystem_id == ecosystem.id,
                EcosystemBudget.enabled == True,  # noqa: E712
            ).first()

            if budget and budget.daily_limit_usd and budget.daily_limit_usd > 0:
                spent = float(budget.daily_spent_usd or 0)
                limit = float(budget.daily_limit_usd)
                utilization = spent / limit
                snapshot.metrics["budget_utilization"] = utilization
                snapshot.sample_sizes["budget_utilization"] = 1  # Single budget record

        except Exception as e:
            logger.warning(f"Error collecting cost metrics for ecosystem {ecosystem.id}: {e}")

    def _send_cost_alert_if_applicable(self, action: DegradationAction) -> None:
        """
        Send a cost-specific alert if the action was triggered by a cost threshold.

        This provides visibility into cost anomalies through the alerting system.
        """
        if action.threshold is None:
            return

        threshold_key = action.threshold.key

        # Check if this is a cost-related threshold
        cost_threshold_keys = [
            "ecosystem.cost_velocity_anomaly",
            "ecosystem.budget_utilization",
        ]

        if threshold_key not in cost_threshold_keys:
            return

        try:
            from modules.services.diagnostic_alert_service import send_cost_anomaly_alert

            # Get ecosystem name
            ecosystem_name = action.entity_name
            if not ecosystem_name and action.entity_id:
                eco = self.db.query(Ecosystem).filter(
                    Ecosystem.id == action.entity_id
                ).first()
                ecosystem_name = eco.name if eco else f"Ecosystem {action.entity_id}"

            # Determine anomaly type and severity based on threshold
            if threshold_key == "ecosystem.cost_velocity_anomaly":
                if action.action == "disable":
                    anomaly_type = "velocity_spike"
                    severity = "critical"
                else:
                    anomaly_type = "velocity_elevated"
                    severity = "warning"

                details = {
                    "velocity_ratio": action.actual_value,
                    "warning_threshold": action.threshold.warning_threshold,
                    "critical_threshold": action.threshold.critical_threshold,
                }

            elif threshold_key == "ecosystem.budget_utilization":
                if action.action == "disable" or action.actual_value >= 0.95:
                    anomaly_type = "budget_critical"
                    severity = "critical"
                else:
                    anomaly_type = "budget_warning"
                    severity = "warning"

                details = {
                    "utilization_pct": round((action.actual_value or 0) * 100, 1),
                    "warning_threshold": action.threshold.warning_threshold * 100,
                    "critical_threshold": action.threshold.critical_threshold * 100,
                }
            else:
                return  # Unknown cost threshold

            send_cost_anomaly_alert(
                anomaly_type=anomaly_type,
                severity_level=severity,
                ecosystem_id=action.entity_id,
                ecosystem_name=ecosystem_name,
                details=details,
            )

            logger.info(
                f"Sent cost anomaly alert: {anomaly_type} for ecosystem {action.entity_id}"
            )

        except Exception as e:
            logger.warning(f"Failed to send cost anomaly alert: {e}")

    # =========================================================================
    # PLATFORM EVALUATION
    # =========================================================================

    async def _evaluate_platform(self) -> Optional[DegradationAction]:
        """Evaluate platform-level health."""
        metrics = self._collect_platform_metrics()
        admin_stopper = self._get_admin_platform_stopper()

        # Platform thresholds are tuned via the admin ecosystem cascade —
        # they're not tenant-scoped.
        for key, threshold in self.resolver.iter_for_scope(
            DegradationScope.PLATFORM.value, ADMIN_ECOSYSTEM_ID,
        ):
            value = metrics.metrics.get(key)
            sample_size = metrics.sample_sizes.get(key, 0)

            if value is None:
                continue

            status = evaluate_threshold(threshold, value, sample_size)

            if status == DegradationStatus.DISABLED:
                return DegradationAction(
                    scope=DegradationScope.PLATFORM,
                    entity_id=None,
                    entity_name="Platform",
                    action="maintain",  # Platform goes to maintenance, not disabled
                    threshold=threshold,
                    actual_value=value,
                    sample_size=sample_size,
                    reason=f"Critical platform issue: {threshold.description}",
                    evidence=self._build_action_evidence(
                        scope=DegradationScope.PLATFORM,
                        entity_id=None,
                        entity_name="Platform",
                        threshold=threshold,
                        actual_value=value,
                        sample_size=sample_size,
                    ),
                )
            elif status == DegradationStatus.DEGRADED:
                current_state = self._get_current_state(DegradationScope.PLATFORM, None)
                if not current_state or current_state.status == DegradationStatus.HEALTHY.value:
                    return DegradationAction(
                        scope=DegradationScope.PLATFORM,
                        entity_id=None,
                        entity_name="Platform",
                        action="degrade",
                        threshold=threshold,
                        actual_value=value,
                        sample_size=sample_size,
                        reason=(
                            admin_stopper["reason"]
                            if key == "admin_ecosystem_stopper" and admin_stopper
                            else f"Platform warning: {threshold.description}"
                        ),
                        evidence=self._build_action_evidence(
                            scope=DegradationScope.PLATFORM,
                            entity_id=None,
                            entity_name="Platform",
                            threshold=threshold,
                            actual_value=value,
                            sample_size=sample_size,
                        ),
                    )

        # Check recovery
        current_state = self._get_current_state(DegradationScope.PLATFORM, None)
        if current_state and current_state.status in (
            DegradationStatus.DEGRADED.value,
            DegradationStatus.MAINTENANCE.value
        ):
            if self._check_recovery_conditions(current_state, metrics):
                return DegradationAction(
                    scope=DegradationScope.PLATFORM,
                    entity_id=None,
                    entity_name="Platform",
                    action="recover",
                    threshold=None,
                    actual_value=None,
                    reason="Platform health has been restored",
                )

        return None

    def _collect_platform_metrics(self) -> MetricsSnapshot:
        """Collect platform-wide metrics including infrastructure health."""
        window = timedelta(hours=1)
        cutoff = datetime.now(timezone.utc) - window

        snapshot = MetricsSnapshot(
            scope=DegradationScope.PLATFORM,
            entity_id=None,
            entity_name="Platform",
        )

        # Infrastructure health from PlatformIntegrityService
        try:
            from modules.services.platform_integrity_service import PlatformIntegrityService
            integrity = PlatformIntegrityService(self.db)
            quick_check = integrity.run_quick_check()

            # Convert boolean health to failure counts (0 = healthy, 1 = failure)
            # These thresholds expect failure counts, not health booleans
            snapshot.metrics["db_health"] = 0 if quick_check.database_ok else 1
            snapshot.sample_sizes["db_health"] = 1

            snapshot.metrics["redis_health"] = 0 if quick_check.redis_ok else 1
            snapshot.sample_sizes["redis_health"] = 1

            snapshot.metrics["celery_health"] = 0 if quick_check.celery_ok else 1
            snapshot.sample_sizes["celery_health"] = 1

            logger.debug(
                f"[THRESHOLD] Infrastructure health: db={quick_check.database_ok}, "
                f"redis={quick_check.redis_ok}, celery={quick_check.celery_ok}"
            )
        except Exception as e:
            logger.warning(f"[THRESHOLD] Failed to collect infrastructure metrics: {e}")
            # On failure to check, mark as degraded (1 failure)
            snapshot.metrics["db_health"] = 1
            snapshot.metrics["redis_health"] = 1
            snapshot.metrics["celery_health"] = 1
            snapshot.sample_sizes["db_health"] = 1
            snapshot.sample_sizes["redis_health"] = 1
            snapshot.sample_sizes["celery_health"] = 1

        # Ecosystem degradation rate
        total_ecosystems = self.db.query(Ecosystem).filter(
            Ecosystem.is_active == True,
        ).count()

        degraded_ecosystems = self.db.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.ECOSYSTEM.value,
            DegradationState.status.in_([
                DegradationStatus.DEGRADED.value,
                DegradationStatus.DISABLED.value
            ]),
        ).count()

        if total_ecosystems > 0:
            snapshot.metrics["ecosystem_degradation_rate"] = (degraded_ecosystems / total_ecosystems) * 100
            snapshot.sample_sizes["ecosystem_degradation_rate"] = total_ecosystems

        admin_stopper = self._get_admin_platform_stopper()
        snapshot.metrics["admin_ecosystem_stopper"] = 1.0 if admin_stopper else 0.0
        snapshot.sample_sizes["admin_ecosystem_stopper"] = 1

        # Platform-wide API error rate (from messages)
        messages = self.db.query(Message).filter(
            Message.created_at >= cutoff,
            Message.role == "assistant",
        ).all()

        total_messages = len(messages)
        # Exclude graceful provider backpressure from the degradation counter;
        # such failures are still detectable via _is_error_message for reporting.
        error_messages = sum(
            1 for m in messages
            if self._counts_toward_degradation(self._is_error_message(m), m)
        )

        if total_messages > 0:
            snapshot.metrics["api_error_rate"] = (error_messages / total_messages) * 100
            snapshot.sample_sizes["api_error_rate"] = total_messages

        try:
            from modules.services.mcp_fleet_health import (
                apply_fleet_metrics_to_snapshot,
                collect_mcp_fleet_health,
            )

            fleet = collect_mcp_fleet_health(self.db)
            apply_fleet_metrics_to_snapshot(
                snapshot.metrics,
                snapshot.sample_sizes,
                fleet,
            )
            logger.debug(
                "[THRESHOLD] MCP fleet: enabled=%s unhealthy_rate=%.1f tools=%s absent=%s suppressed=%s",
                fleet.enabled_instances,
                fleet.unhealthy_rate,
                fleet.tools_discovered,
                fleet.mcp_tools_absent,
                fleet.evaluation_suppressed,
            )
        except Exception as e:
            logger.warning("[THRESHOLD] Failed to collect MCP fleet metrics: %s", e)

        return snapshot

    # =========================================================================
    # HELPER METHODS
    # =========================================================================

    def _get_current_state(
        self,
        scope: DegradationScope,
        entity_id: Optional[int]
    ) -> Optional[DegradationState]:
        """Get current degradation state for an entity."""
        query = self.db.query(DegradationState).filter(
            DegradationState.scope == scope.value,
        )

        if entity_id is not None:
            query = query.filter(DegradationState.entity_id == entity_id)
        else:
            query = query.filter(DegradationState.entity_id.is_(None))

        return query.first()

    def _check_recovery_conditions(
        self,
        state: DegradationState,
        metrics: MetricsSnapshot
    ) -> bool:
        """
        Check if an entity can recover based on current metrics.

        Implements hysteresis: requires metric to stay below recovery threshold
        for RECOVERY_HYSTERESIS_MINUTES before allowing recovery.
        """
        # Must have auto or agent recovery mode
        if state.recovery_mode not in (RecoveryMode.AUTO.value, RecoveryMode.AGENT.value):
            return False

        # Check the threshold that caused degradation
        if not state.threshold_key:
            return False

        # Find the threshold via the resolver so any per-ecosystem
        # override (window, recovery_threshold, min_sample_size) takes
        # effect for the recovery check, not just the disable check.
        threshold = None
        if "." in state.threshold_key:
            scope_label, _, unqualified = state.threshold_key.partition(".")
            if scope_label in (
                DegradationScope.AGENT.value,
                DegradationScope.ECOSYSTEM.value,
                DegradationScope.PLATFORM.value,
            ):
                threshold = self.resolver.get(
                    scope_label,
                    unqualified,
                    ecosystem_id=self._ecosystem_id_for_state(state),
                )
        # Fall back to the static dicts for scopes the resolver doesn't
        # cover (e.g., mcp_instance) — preserves previous behaviour.
        if threshold is None:
            for thresholds in [AGENT_THRESHOLDS, ECOSYSTEM_THRESHOLDS, PLATFORM_THRESHOLDS]:
                for key, t in thresholds.items():
                    if t.key == state.threshold_key:
                        threshold = t
                        break

        if not threshold:
            return False

        # Get current value for this metric
        metric_key = state.threshold_key.split(".")[-1]  # e.g., "agent.error_rate" -> "error_rate"
        value = metrics.metrics.get(metric_key)
        sample_size = metrics.sample_sizes.get(metric_key, 0)

        if value is None:
            # Rate-based degradation can pause the work that would otherwise
            # produce fresh completed/failed samples. Treat a quiet window as a
            # zero-failure recovery signal so auto-recovery is not self-blocking.
            if state.threshold_key in {
                "ecosystem.overall_error_rate",
                "ecosystem.workflow_failure_rate",
                "ecosystem.task_failure_rate",
            }:
                value = 0.0
                sample_size = threshold.min_sample_size
            else:
                return False

        if (
            state.threshold_key in {
                "ecosystem.overall_error_rate",
                "ecosystem.workflow_failure_rate",
                "ecosystem.task_failure_rate",
            }
            and value <= 0
            and sample_size < threshold.min_sample_size
        ):
            sample_size = threshold.min_sample_size

        # Check if metric is eligible for recovery
        if not check_recovery_eligible(threshold, value, sample_size):
            # Metric is still above recovery threshold - reset stability tracking
            self._clear_recovery_stability(state)
            return False

        # Consecutive-failure counters are self-stabilizing: once the latest
        # conversation succeeds, the counter returns to 0 and we can recover
        # immediately without waiting through a generic hysteresis window.
        if threshold.key in {
            "agent.consecutive_failures",
            "mcp_instance.consecutive_failures",
        }:
            self._clear_recovery_stability(state)
            return True

        # Metric IS below recovery threshold - check hysteresis
        return self._check_recovery_hysteresis(state, value)

    def _check_recovery_hysteresis(self, state: DegradationState, current_value: float) -> bool:
        """
        Check if recovery conditions have been stable long enough.

        Uses trigger_metrics JSON to track when recovery conditions were
        first met. Hysteresis duration resolves per-ecosystem via the
        cascade so a high-traffic tenant can use a tighter recovery
        window than the platform-wide default.
        """
        now = datetime.now(timezone.utc)
        hysteresis_minutes = self._hysteresis_minutes_for_state(state)

        # Get or initialize trigger_metrics dict
        trigger_metrics = dict(state.trigger_metrics or {})

        # Check if we're tracking stability
        recovery_stable_since_str = trigger_metrics.get("recovery_stable_since")

        if recovery_stable_since_str:
            try:
                recovery_stable_since = datetime.fromisoformat(recovery_stable_since_str)
                elapsed_minutes = (now - recovery_stable_since).total_seconds() / 60

                if elapsed_minutes >= hysteresis_minutes:
                    logger.info(
                        f"[THRESHOLD] Recovery hysteresis passed: {state.scope}:{state.entity_id} "
                        f"stable for {elapsed_minutes:.1f} minutes"
                    )
                    return True
                else:
                    logger.debug(
                        f"[THRESHOLD] Recovery pending: {state.scope}:{state.entity_id} "
                        f"stable for {elapsed_minutes:.1f}/{hysteresis_minutes} minutes"
                    )
                    return False
            except (ValueError, TypeError):
                # Invalid timestamp - reset
                pass

        # First time metric is below threshold - start tracking
        trigger_metrics["recovery_stable_since"] = now.isoformat()
        trigger_metrics["recovery_value_at_stable"] = current_value
        state.trigger_metrics = trigger_metrics

        try:
            self.db.commit()
            logger.info(
                f"[THRESHOLD] Started recovery tracking: {state.scope}:{state.entity_id} "
                f"value={current_value:.1f}%"
            )
        except Exception as e:
            logger.warning(f"[THRESHOLD] Failed to save recovery tracking: {e}")
            self.db.rollback()

        return False

    def _clear_recovery_stability(self, state: DegradationState) -> None:
        """Clear recovery stability tracking when metric goes back above threshold."""
        trigger_metrics = dict(state.trigger_metrics or {})

        if "recovery_stable_since" in trigger_metrics:
            trigger_metrics.pop("recovery_stable_since", None)
            trigger_metrics.pop("recovery_value_at_stable", None)
            state.trigger_metrics = trigger_metrics

            try:
                self.db.commit()
                logger.debug(f"[THRESHOLD] Cleared recovery tracking: {state.scope}:{state.entity_id}")
            except Exception as e:
                logger.warning(f"[THRESHOLD] Failed to clear recovery tracking: {e}")
                self.db.rollback()


    # =========================================================================
    # DISABLED ECOSYSTEM RECOVERY (Provider-Based)
    # =========================================================================
    #
    # Disabled ecosystems can't generate internal metrics (catch-22), so we use
    # external signals (provider circuit breaker health) to determine recovery.
    #
    # This breaks the cycle:
    #   Disabled → Can't generate activity → Can't prove health → Never recovers
    #
    # With provider-based recovery:
    #   Provider circuit CLOSED → Check ecosystem's providers → All healthy → Recover

    async def _evaluate_disabled_ecosystems_for_recovery(self) -> List[DegradationAction]:
        """
        Evaluate disabled ecosystems for recovery based on provider health.

        Unlike active ecosystems which are evaluated by their internal metrics,
        disabled ecosystems are checked against external signals:
        - Provider circuit breaker states
        - Provider health scores

        This allows ecosystems to recover when the external issue (like LLM
        credits exhausted) is resolved, without requiring internal activity.
        """
        from modules.services.provider_health_service import ProviderHealthService

        actions = []

        # Find disabled ecosystems that have auto-recovery mode
        disabled_states = self.db.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.ECOSYSTEM.value,
            DegradationState.status == DegradationStatus.DISABLED.value,
            DegradationState.recovery_mode.in_([
                RecoveryMode.AUTO.value,
                RecoveryMode.AGENT.value,
            ]),
        ).all()

        if not disabled_states:
            return actions

        logger.info(
            f"[RECOVERY] Evaluating {len(disabled_states)} disabled ecosystem(s) for provider-based recovery"
        )

        provider_service = ProviderHealthService(self.db)

        for state in disabled_states:
            try:
                ecosystem_id = state.entity_id
                ecosystem = self.db.query(Ecosystem).filter(
                    Ecosystem.id == ecosystem_id
                ).first()

                if not ecosystem:
                    continue

                # Check if ecosystem's providers are now healthy
                provider_health = self._get_ecosystem_provider_health(
                    ecosystem, provider_service
                )

                if provider_health is None:
                    # No provider data available - skip
                    continue

                # Resolve recovery thresholds against this ecosystem's
                # cascade so a tenant that wants tighter (or looser)
                # recovery semantics can configure it.
                provider_recovery_threshold = self.resolver.provider_recovery_health_threshold(
                    ecosystem_id
                )
                hysteresis_required = self.resolver.hysteresis_minutes(ecosystem_id)

                if provider_health >= provider_recovery_threshold:
                    # Provider is healthy - check hysteresis before recovering
                    if self._check_provider_recovery_hysteresis(state, provider_health):
                        logger.info(
                            f"[RECOVERY] Ecosystem {ecosystem.name} (ID: {ecosystem_id}) "
                            f"eligible for recovery: provider health {provider_health:.2f}"
                        )
                        # Log successful recovery evaluation
                        self._log_recovery_evaluation(
                            scope="ecosystem",
                            entity_id=ecosystem_id,
                            entity_name=ecosystem.name,
                            eligible=True,
                            blocking_reason=None,
                            state=state,
                            provider_health=provider_health,
                            threshold_recovery_value=provider_recovery_threshold,
                        )
                        actions.append(DegradationAction(
                            scope=DegradationScope.ECOSYSTEM,
                            entity_id=ecosystem_id,
                            entity_name=ecosystem.name,
                            action="recover",
                            threshold=None,
                            actual_value=provider_health,
                            reason=f"Provider health restored ({provider_health:.1%})",
                            evidence={
                                **build_threshold_cause_context(
                                    self.db,
                                    scope=DegradationScope.ECOSYSTEM.value,
                                    entity_id=ecosystem_id,
                                    entity_name=ecosystem.name,
                                    threshold_key=state.threshold_key,
                                    actual_value=provider_health,
                                    sample_size=0,
                                ),
                                "recovery_evaluation": {
                                    "provider_health": provider_health,
                                    "threshold": provider_recovery_threshold,
                                },
                            },
                        ))
                    else:
                        # Provider healthy but hysteresis pending
                        self._log_recovery_evaluation(
                            scope="ecosystem",
                            entity_id=ecosystem_id,
                            entity_name=ecosystem.name,
                            eligible=False,
                            blocking_reason=f"Hysteresis pending ({hysteresis_required} min required)",
                            state=state,
                            provider_health=provider_health,
                            threshold_recovery_value=provider_recovery_threshold,
                        )
                else:
                    # Provider still unhealthy - clear any hysteresis tracking
                    self._clear_recovery_stability(state)
                    # Log blocked recovery evaluation
                    self._log_recovery_evaluation(
                        scope="ecosystem",
                        entity_id=ecosystem_id,
                        entity_name=ecosystem.name,
                        eligible=False,
                        blocking_reason=f"Provider health {provider_health:.0%} < {provider_recovery_threshold:.0%}",
                        state=state,
                        provider_health=provider_health,
                        threshold_recovery_value=provider_recovery_threshold,
                    )
                    logger.debug(
                        f"[RECOVERY] Ecosystem {ecosystem.name} (ID: {ecosystem_id}) "
                        f"not yet recoverable: provider health {provider_health:.2f} "
                        f"< {provider_recovery_threshold:.2f}"
                    )

            except Exception as e:
                logger.warning(
                    f"[RECOVERY] Error evaluating disabled ecosystem {state.entity_id}: {e}"
                )

        return actions

    def _get_ecosystem_provider_health(
        self,
        ecosystem: Ecosystem,
        provider_service: "ProviderHealthService"
    ) -> Optional[float]:
        """
        Get the aggregate provider health for an ecosystem.

        Checks all providers used by agents in this ecosystem and returns
        the average health score. Uses circuit breaker state as primary signal.

        Returns:
            Health score from 0.0 to 1.0, or None if no provider data
        """
        from modules.services.provider_health_service import CircuitState

        # Get distinct providers used by agents in this ecosystem
        providers = self.db.query(Agent.provider).filter(
            Agent.ecosystem_id == ecosystem.id,
            Agent.provider.isnot(None),
        ).distinct().all()

        if not providers:
            return None

        provider_names = [p[0] for p in providers if p[0]]
        if not provider_names:
            return None

        health_scores = []

        for provider in provider_names:
            try:
                # Check provider-level circuit first (model=None, ecosystem_id=None)
                circuit = provider_service.get_circuit_state(
                    provider=provider,
                    model=None,  # Provider-level
                    ecosystem_id=None,  # Global
                )

                if circuit.state == CircuitState.OPEN:
                    score = 0.0
                elif circuit.state == CircuitState.HALF_OPEN:
                    score = 0.5
                else:
                    # Provider circuit is closed - get detailed health score
                    score = provider_service.get_health_score(provider).score

                # Donated-key failover: a healthy donated pool key serving this
                # provider makes it effectively healthy, so a disabled ecosystem
                # can recover even while the primary circuit is open (mirror of
                # the degrade-side measurement). Fail-closed.
                if score < 1.0 and self._provider_served_by_donated_pool(
                    provider, ecosystem.id
                ):
                    score = 1.0

                health_scores.append(score)

            except Exception as e:
                logger.debug(f"Error checking provider {provider} health: {e}")
                # On error, assume degraded
                health_scores.append(0.5)

        if not health_scores:
            return None

        # Return average health across all providers
        return sum(health_scores) / len(health_scores)

    def _check_provider_recovery_hysteresis(
        self,
        state: DegradationState,
        current_health: float
    ) -> bool:
        """
        Check if provider health has been stable long enough for recovery.

        Uses the same hysteresis mechanism as internal metrics, but with
        provider health score instead. Hysteresis duration resolves
        per-ecosystem via the cascade.
        """
        now = datetime.now(timezone.utc)
        hysteresis_minutes = self._hysteresis_minutes_for_state(state)

        trigger_metrics = dict(state.trigger_metrics or {})
        recovery_stable_since_str = trigger_metrics.get("provider_recovery_stable_since")

        if recovery_stable_since_str:
            try:
                recovery_stable_since = datetime.fromisoformat(recovery_stable_since_str)
                elapsed_minutes = (now - recovery_stable_since).total_seconds() / 60

                if elapsed_minutes >= hysteresis_minutes:
                    logger.info(
                        f"[RECOVERY] Provider recovery hysteresis passed: "
                        f"ecosystem {state.entity_id} stable for {elapsed_minutes:.1f} minutes"
                    )
                    return True
                else:
                    logger.debug(
                        f"[RECOVERY] Provider recovery pending: ecosystem {state.entity_id} "
                        f"stable for {elapsed_minutes:.1f}/{hysteresis_minutes} minutes"
                    )
                    return False
            except (ValueError, TypeError):
                pass

        # First time provider health is above threshold - start tracking
        trigger_metrics["provider_recovery_stable_since"] = now.isoformat()
        trigger_metrics["provider_health_at_stable"] = current_health
        state.trigger_metrics = trigger_metrics

        try:
            self.db.commit()
            logger.info(
                f"[RECOVERY] Started provider recovery tracking: ecosystem {state.entity_id} "
                f"provider_health={current_health:.2f}"
            )
        except Exception as e:
            logger.warning(f"[RECOVERY] Failed to save provider recovery tracking: {e}")
            self.db.rollback()

        return False

    # =========================================================================
    # PROVIDER CORRELATION DETECTION
    # =========================================================================

    async def _check_provider_correlation(
        self,
        agent_actions: List[DegradationAction]
    ) -> Optional[Dict[str, Any]]:
        """
        Check if agent failures are correlated to a single provider.

        If 3+ agents using the same provider fail, this indicates a provider-level
        issue rather than individual agent problems.

        Args:
            agent_actions: List of agent degradation actions (degrade/disable only)

        Returns:
            Dict with provider correlation info, or None if no correlation found
        """
        from collections import defaultdict

        # Filter to only degradation/disable actions
        failure_actions = [
            a for a in agent_actions
            if a.action in ("degrade", "disable") and a.entity_id
        ]

        if len(failure_actions) < 3:
            return None

        # Group failures by provider
        provider_failures = defaultdict(list)

        for action in failure_actions:
            agent = self.db.query(Agent).filter(Agent.id == action.entity_id).first()
            if agent and agent.provider:
                provider_failures[agent.provider].append({
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "reason": action.reason,
                    "threshold": action.threshold.key if action.threshold else None,
                })

        # Check if any provider has 3+ failures
        for provider, failures in provider_failures.items():
            if len(failures) >= 3:
                logger.warning(
                    f"[THRESHOLD] Provider correlation detected: {provider} has {len(failures)} agent failures"
                )
                return {
                    "provider": provider,
                    "failure_count": len(failures),
                    "affected_agents": failures,
                    "recommendation": f"Consider switching agents to fallback provider or checking {provider} status",
                }

        return None

    async def _evaluate_with_provider_awareness(
        self,
        scope: Optional[str] = None,
        dry_run: bool = False
    ) -> MonitoringResult:
        """
        Enhanced evaluation that includes provider correlation detection.

        This wraps the standard evaluation and adds provider-aware analysis.
        """
        # Run standard evaluation
        result = await self.run_evaluation(scope=scope, dry_run=dry_run)

        # Check for provider correlation in agent failures
        if result.agent_results:
            correlation = await self._check_provider_correlation(result.agent_results)
            if correlation:
                # Log provider-level issue for admin notification
                logger.error(
                    f"[THRESHOLD] Provider-level failure detected: "
                    f"{correlation['provider']} affecting {correlation['failure_count']} agents. "
                    f"Recommendation: {correlation['recommendation']}"
                )

                # Store correlation in result metadata for downstream handling
                # (Future: trigger provider fallback automatically)

        return result


# =============================================================================
# SCHEDULED TASK FUNCTION
# =============================================================================

async def run_threshold_monitor() -> Dict[str, Any]:
    """
    Entry point for scheduled task execution.

    Called by the scheduler every 5 minutes to evaluate system health.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        service = ThresholdMonitorService(db)
        result = await service.run_evaluation()

        return {
            "started_at": result.started_at.isoformat(),
            "finished_at": result.finished_at.isoformat() if result.finished_at else None,
            "actions_taken": result.actions_taken,
            "errors": result.errors,
            "platform_action": result.platform_result.action if result.platform_result else None,
            "ecosystem_actions": len(result.ecosystem_results),
            "agent_actions": len(result.agent_results),
        }
    finally:
        db.close()


def run_threshold_monitor_sync() -> Dict[str, Any]:
    """Synchronous wrapper for scheduled task execution."""
    import asyncio
    return asyncio.run(run_threshold_monitor())
