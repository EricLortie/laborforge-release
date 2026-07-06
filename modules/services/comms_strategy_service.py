"""
Communications strategy resolution, preview, and execution helpers.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from croniter import croniter
from sqlalchemy import and_
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.constants import ADMIN_ECOSYSTEM_ID, UserEcosystemRole
from modules.models import (
    CommsStrategyDispatchLog,
    Ecosystem,
    LangGraphWorkflow,
    User,
    UserEcosystemMembership,
    WorkflowExecution,
)
from modules.services.degradation_message_service import get_degradation_summary
from modules.services.notification_service import NotificationService

logger = logging.getLogger(__name__)

_DIRECT_SERVICE_CHANNELS = {"notifications"}


def _clip(value: Optional[str], max_len: int) -> Optional[str]:
    """Trim a string to the target column width, preserving None.

    Used at audit-log insert sites where compound identifiers can exceed the
    declared VARCHAR length. Logs at debug when trimming actually fires so
    operators can spot when a column is consistently too narrow without
    paying the price of a DataError + session rollback.
    """
    if value is None:
        return None
    text = str(value)
    if len(text) <= max_len:
        return text
    logger.debug(
        "[COMMS] Trimming value of length %d to %d chars: %s...",
        len(text),
        max_len,
        text[: max_len - 3],
    )
    return text[:max_len]

# Per-ecosystem cap on cadence-driven lane dispatches per beat cycle.
# Backstops storm scenarios where many lanes happen to come due at once.
# Conservative — most ecos fire 1-2 lanes per cycle in normal operation.
# Tunable per-config via config['cadence_lanes_max_per_cycle'] but the
# default catches pathological cases without operator action.
_DEFAULT_LANES_PER_CYCLE_CAP = 3

# Lane schedule types that are now driven by transition hooks (DegradationEvent
# emission) instead of the cadence beat. The cadence cycle skips these so
# we don't double-fire them when a transition also occurred this window.
_TRANSITION_DRIVEN_SCHEDULE_TYPES = frozenset({"event_or_threshold", "event_only"})

# Debounce window (seconds) for event-driven lane dispatches. The threshold
# monitor emits a fresh DegradationEvent every cycle a state stays degraded, so
# keying the dispatch window on the event id fired one incident/operator comms
# workflow PER EVENT — ~13/min of 0-token incident_update runs during a steady
# outage. Bucketing the window by this interval collapses repeated transition
# events for the same (lane, transition) into one slot via the existing unique
# constraint. 1h is ample for transition comms; per-lane override lives in
# `lane['schedule']['min_interval_seconds']` (0 restores strict per-event).
_EVENT_DEBOUNCE_DEFAULT_SECONDS = 3600


class WorkflowNotSeededError(LookupError):
    """Raised when a cadence lane references a workflow slug that isn't in the DB.

    Caught in ``_dispatch_intent`` and turned into a ``deferred`` outcome
    rather than a failure, so operators aren't spammed with errors during
    reset windows or partial workflow installs.
    """

    def __init__(self, workflow_slug: str):
        super().__init__(f"Workflow '{workflow_slug}' not found")
        self.workflow_slug = workflow_slug


from modules.base import utc_now


class CommsStrategyService:
    """Resolve and execute launch communications strategy behavior."""

    def __init__(self, db: Session):
        self.db = db
        self.config_manager = CascadingConfigManager(db)

    def get_config(self, ecosystem_id: int) -> Dict[str, Any]:
        config, source, inherited = self.config_manager.get_comms_strategy_config(ecosystem_id)
        return {
            "config": config,
            "source": source,
            "is_inherited": inherited,
            "ecosystem_id": ecosystem_id,
        }

    def get_channel_executor_registry(self) -> Dict[str, Dict[str, Any]]:
        return {
            "notifications": {
                "delivery_mode": "direct_service",
                "executor": "modules.services.notification_service.NotificationService",
                "notes": "Creates in-app notifications and respects digest/email preferences.",
            },
            "social": {
                "delivery_mode": "workflow_or_agent_tool",
                "executor": "multi-channel and ecosystem update workflows + social MCP tools",
                "notes": "Routes through workflow orchestration and social MCP/server tools.",
            },
            "content": {
                "delivery_mode": "workflow_or_agent_tool",
                "executor": "content workflows + content MCP tools",
                "notes": "Uses content creation/publication surfaces for durable launch artifacts.",
            },
            "email": {
                "delivery_mode": "workflow_or_agent_tool",
                "executor": "communication MCP server / email providers",
                "notes": "Can use notification fallback or communication MCP email tools.",
            },
            "sms": {
                "delivery_mode": "workflow_or_agent_tool",
                "executor": "communication MCP server",
                "notes": "Best-effort channel that should honor quiet hours and provider availability.",
            },
            "voice": {
                "delivery_mode": "workflow_or_agent_tool",
                "executor": "communication MCP server / voice providers",
                "notes": "Reserved for higher-touch launches or urgent outreach.",
            },
            "federation": {
                "delivery_mode": "workflow_or_hook",
                "executor": "federation settings and outbound hooks",
                "notes": "Launch-ready as an orchestration surface even when peer delivery is sparse.",
            },
        }

    def get_summary(self, ecosystem_id: int, now: Optional[datetime] = None) -> Dict[str, Any]:
        now = now or utc_now()
        config_response = self.get_config(ecosystem_id)
        config = config_response["config"]
        degradation = get_degradation_summary(self.db, ecosystem_id=ecosystem_id)
        preview = self.preview_due_intents(ecosystem_id=ecosystem_id, now=now)

        return {
            **config_response,
            "degradation": degradation,
            "executors": self.get_channel_executor_registry(),
            "preview": preview,
            "recent_executions": self.list_recent_execution_records(ecosystem_id=ecosystem_id, limit=10),
        }

    def preview_due_intents(self, ecosystem_id: int, now: Optional[datetime] = None) -> Dict[str, Any]:
        now = now or utc_now()
        config, _, _ = self.config_manager.get_comms_strategy_config(ecosystem_id)
        degradation = get_degradation_summary(self.db, ecosystem_id=ecosystem_id)
        intents: List[Dict[str, Any]] = []

        for lane_key, lane in (config.get("cadence_lanes") or {}).items():
            if not lane.get("enabled", False):
                continue
            intent = self._build_lane_intent(
                ecosystem_id=ecosystem_id,
                strategy=config,
                lane_key=lane_key,
                lane=lane,
                degradation=degradation,
                now=now,
                preview_only=True,
            )
            intents.append(intent)

        due_count = sum(1 for intent in intents if intent.get("is_due"))
        return {
            "generated_at": now.isoformat(),
            "ecosystem_id": ecosystem_id,
            "phase": config.get("phase"),
            "due_count": due_count,
            "intents": intents,
        }

    async def run_due_strategies(
        self,
        *,
        ecosystem_ids: Optional[List[int]] = None,
        now: Optional[datetime] = None,
        dispatch: bool = True,
    ) -> Dict[str, Any]:
        now = now or utc_now()
        ecosystems = self._get_target_ecosystems(ecosystem_ids)
        results: List[Dict[str, Any]] = []

        for ecosystem in ecosystems:
            config, _, _ = self.config_manager.get_comms_strategy_config(ecosystem.id)
            if not config.get("enabled", False):
                continue

            # Defensive filter: skip ecosystems that have no seeded
            # ``job_schedule_runner`` task. Such ecosystems produce no
            # activity (the runner is the fan-out entry point), so
            # periodic comms about their state is wasted compute. See
            # ``_ecosystem_has_real_activity`` for the rationale.
            if not self._ecosystem_has_real_activity(ecosystem.id):
                logger.debug(
                    "[COMMS] Skipping ecosystem %s in cadence dispatch: "
                    "no job_schedule_runner task — produces no activity to comm about",
                    ecosystem.id,
                )
                continue

            # Per-ecosystem cap: backstops the storm scenario where multiple
            # cron lanes come due in the same cycle. Configurable per
            # strategy; falls back to the conservative platform default.
            per_eco_cap = int(config.get("cadence_lanes_max_per_cycle") or _DEFAULT_LANES_PER_CYCLE_CAP)
            eco_dispatched = 0

            degradation = get_degradation_summary(self.db, ecosystem_id=ecosystem.id)
            for lane_key, lane in (config.get("cadence_lanes") or {}).items():
                if not lane.get("enabled", False):
                    continue

                # Transition-driven lanes (event_or_threshold, event_only)
                # are now fired from `dispatch_for_event` on each
                # DegradationEvent transition rather than polled here every
                # 15 min. Skipping them in the cadence cycle prevents the
                # double-fire pattern that produced 700+ rows per lane
                # during a single flap day pre-refactor.
                schedule_type = (lane.get("schedule") or {}).get("type", "").strip().lower()
                if schedule_type in _TRANSITION_DRIVEN_SCHEDULE_TYPES:
                    continue

                if dispatch and eco_dispatched >= per_eco_cap:
                    # Hit the per-eco cap. Remaining lanes are deferred to
                    # the next cycle — the dedup window key on a cron lane
                    # carries the cron timestamp, so the next cycle will
                    # find the same window unfilled and fire it. No work is
                    # lost; we just smooth the dispatch curve.
                    logger.debug(
                        "[COMMS] Rate cap (%s/cycle) reached for ecosystem %s; "
                        "skipping remaining lanes",
                        per_eco_cap, ecosystem.id,
                    )
                    break

                intent = self._build_lane_intent(
                    ecosystem_id=ecosystem.id,
                    strategy=config,
                    lane_key=lane_key,
                    lane=lane,
                    degradation=degradation,
                    now=now,
                    preview_only=not dispatch,
                )

                if not intent.get("is_due"):
                    continue

                if dispatch:
                    execution = await self._dispatch_intent(
                        intent=intent, strategy=config, degradation=degradation, now=now,
                        triggered_by="cadence",
                    )
                    results.append(execution)
                    eco_dispatched += 1
                else:
                    results.append(intent)

        return {
            "generated_at": now.isoformat(),
            "dispatch": dispatch,
            "result_count": len(results),
            "results": results,
        }

    async def dispatch_for_event(self, event: Any) -> Dict[str, Any]:
        """Fire transition-driven comms lanes for a single DegradationEvent.

        Replaces the prior pattern where `event_or_threshold` / `event_only`
        lanes fired on every 15-min `run_due_strategies` cycle while
        degradation was *active*. That polled-state pattern produced 704+
        rows for `incident_update` and `operator_alert` lanes during a single
        admin-eco flap day, because the lanes kept firing each cycle the
        ecosystem stayed in the `degraded` state.

        With this method, each DegradationEvent (one per transition) triggers
        at most one dispatch per matching lane per ecosystem. The window_key
        uses the event id so a started/recovered cycle produces exactly two
        dispatches (start + recovery), not 2N.

        Called from the `dispatch_event_driven_comms` celery task, which is
        enqueued by `DegradationActionService._record_event`.
        """
        # Map degradation event_type → transition trigger kind.
        # `degradation_pause` is what the threshold monitor emits when a
        # threshold trips; `degradation` is generic; `recovery` is the
        # transition back to healthy. Manual overrides and escalations are
        # not auto-dispatched (operators run those explicitly).
        event_type = (getattr(event, "event_type", None) or "").lower()
        if event_type in ("degradation", "degradation_pause"):
            triggered_by = "degradation_started"
        elif event_type == "recovery":
            triggered_by = "degradation_recovered"
        else:
            return {
                "skipped": True,
                "reason": f"event_type_not_dispatchable:{event_type}",
                "event_id": getattr(event, "id", None),
            }

        # Resolve which ecosystems should evaluate.
        scope = (getattr(event, "scope", None) or "").lower()
        entity_id = getattr(event, "entity_id", None)
        if scope == "ecosystem" and entity_id:
            eco_ids = [int(entity_id)]
        elif scope == "agent" and entity_id:
            from modules.models import Agent
            agent = self.db.query(Agent).filter(Agent.id == entity_id).first()
            if not agent or not agent.ecosystem_id:
                return {"skipped": True, "reason": "agent_or_eco_missing", "event_id": getattr(event, "id", None)}
            eco_ids = [int(agent.ecosystem_id)]
        elif scope == "platform":
            # Platform-level transitions notify every active ecosystem's
            # configured operator-alert lanes. Per-eco rate caps + the unique
            # constraint prevent storms; quiet ecos with no event lanes
            # configured cost nothing.
            #
            # Additionally filter to ecosystems that completed the
            # job-schedule-runner seed step. Without that filter, a
            # platform-scope event (chat-provider down, etc.) fans out to
            # ecosystems that have no agents firing — wasting comms work
            # on phantoms. See ``_ecosystem_has_real_activity`` for why
            # the runner Task is the right signal.
            eco_ids = [
                eco.id
                for eco in self.db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712
                if self._ecosystem_has_real_activity(eco.id)
            ]
        else:
            return {"skipped": True, "reason": f"unsupported_scope:{scope}", "event_id": getattr(event, "id", None)}

        now = utc_now()
        results: List[Dict[str, Any]] = []
        for eco_id in eco_ids:
            config, _, _ = self.config_manager.get_comms_strategy_config(eco_id)
            if not config.get("enabled", False):
                continue
            degradation = get_degradation_summary(self.db, ecosystem_id=eco_id)

            for lane_key, lane in (config.get("cadence_lanes") or {}).items():
                if not lane.get("enabled", False):
                    continue
                schedule_type = (lane.get("schedule") or {}).get("type", "").strip().lower()
                # Only fire event-driven lanes from this path; cron lanes are
                # still handled by the cadence beat. `manual_or_phase` lanes
                # are never event-driven.
                if schedule_type not in ("event_or_threshold", "event_only"):
                    continue

                intent = self._build_event_driven_intent(
                    ecosystem_id=eco_id,
                    strategy=config,
                    lane_key=lane_key,
                    lane=lane,
                    degradation=degradation,
                    event=event,
                    triggered_by=triggered_by,
                    now=now,
                )
                if not intent.get("is_due"):
                    continue

                outcome = await self._dispatch_intent(
                    intent=intent,
                    strategy=config,
                    degradation=degradation,
                    now=now,
                    triggered_by=triggered_by,
                    triggered_event_id=int(getattr(event, "id", 0)) or None,
                )
                results.append(outcome)

        return {
            "event_id": getattr(event, "id", None),
            "triggered_by": triggered_by,
            "scope": scope,
            "ecosystems_evaluated": len(eco_ids),
            "lanes_dispatched": len(results),
            "results": results,
        }

    def _build_event_driven_intent(
        self,
        *,
        ecosystem_id: int,
        strategy: Dict[str, Any],
        lane_key: str,
        lane: Dict[str, Any],
        degradation: Dict[str, Any],
        event: Any,
        triggered_by: str,
        now: datetime,
    ) -> Dict[str, Any]:
        """Build an intent for a transition-driven lane fire.

        Differs from `_build_lane_intent` in two ways:
        - `window_key` is bucketed by the lane's debounce interval and the
          transition direction, so repeated transition events for the same
          (lane, transition) collapse into one dispatch per window (a 0 interval
          falls back to one slot per event id). This stops a steadily-degraded
          entity from firing one comms workflow per monitor cycle.
        - `is_due` is True iff the dedup row doesn't already exist; the
          schedule's `_evaluate_due_reason` is bypassed because we *are*
          the trigger.
        """
        channels = lane.get("channels") or []
        dispatch_mode = self._resolve_dispatch_mode(lane=lane, channels=channels)
        defer_channels = set((((strategy.get("fallbacks") or {}).get("degraded_mode") or {}).get("defer_channels") or []))
        continue_channels = set((((strategy.get("fallbacks") or {}).get("degraded_mode") or {}).get("continue_channels") or []))

        blocked_channels = [c for c in channels if degradation.get("active") and c in defer_channels]
        allowed_channels = [c for c in channels if c not in blocked_channels]
        if degradation.get("active") and continue_channels:
            allowed_channels = [c for c in allowed_channels if c in continue_channels or c in _DIRECT_SERVICE_CHANNELS]

        event_id = getattr(event, "id", None)
        # window_key dedups dispatches via the unique constraint on
        # (ecosystem_id, lane_key, window_key). Bucket it by the lane's debounce
        # interval so a flapping / steadily-degraded entity — which emits one
        # DegradationEvent per monitor cycle — collapses to ONE dispatch per
        # (lane, transition) per window instead of one per event. A 0 interval
        # restores strict per-event behaviour (window keyed by the event id).
        debounce_s = self._event_debounce_seconds(lane)
        if debounce_s > 0:
            bucket = int(now.timestamp()) // debounce_s
            window_key = f"event:{lane_key}:{triggered_by}:w{debounce_s}:{bucket}"
        else:
            window_key = f"event:{lane_key}:{triggered_by}:{event_id}"
        already_executed = self._has_window_execution(
            ecosystem_id=ecosystem_id, lane_key=lane_key, window_key=window_key,
        )

        return {
            "intent_id": f"{ecosystem_id}:{lane_key}:{window_key}",
            "ecosystem_id": ecosystem_id,
            "strategy_slug": strategy.get("strategy_slug"),
            "phase": strategy.get("phase"),
            "lane_key": lane_key,
            "display_name": lane.get("message_class", lane_key).replace("_", " ").title(),
            "message_class": lane.get("message_class", lane_key),
            "audience": lane.get("audience"),
            "channels": channels,
            "allowed_channels": allowed_channels,
            "blocked_channels": blocked_channels,
            "dispatch_mode": dispatch_mode,
            "workflow_slug": lane.get("workflow_slug"),
            "orchestration_mode": lane.get("orchestration_mode"),
            "window_key": window_key,
            "is_due": not already_executed,
            "due_reason": triggered_by if not already_executed else None,
            "already_executed": already_executed,
            "next_run": None,
            "preview_only": False,
            "degraded": bool(degradation.get("active")),
            "defer_reason": "platform_or_ecosystem_degraded" if blocked_channels else None,
        }

    def _event_debounce_seconds(self, lane: Dict[str, Any]) -> int:
        """Debounce window (seconds) for this lane's event-driven dispatches.

        Per-lane override via ``lane['schedule']['min_interval_seconds']``; falls
        back to :data:`_EVENT_DEBOUNCE_DEFAULT_SECONDS`. ``0`` disables debouncing
        (strict one-dispatch-per-event). Fail-safe to the default on bad config.
        """
        try:
            sched = lane.get("schedule") if isinstance(lane.get("schedule"), dict) else {}
            raw = sched.get("min_interval_seconds")
            if raw is not None:
                return max(int(raw), 0)
        except Exception:
            pass
        return _EVENT_DEBOUNCE_DEFAULT_SECONDS

    def list_recent_execution_records(self, *, ecosystem_id: Optional[int] = None, limit: int = 25) -> List[Dict[str, Any]]:
        """Return the most recent comms strategy lane dispatches.

        Reads from the dedicated `comms_strategy_dispatch_log` audit table
        (replaces the prior pattern of querying the Tasks table with
        action_type='comms_strategy_lane'). Response shape preserves the
        fields the operator UI consumes: lane_key, status, channels,
        dispatch_mode, workflow_slug, deferred_reason, outcome, etc.
        Drops Task-specific fields that were never meaningful for an
        immutable audit record (next_run, updated_at, last_run).
        """
        query = self.db.query(CommsStrategyDispatchLog)
        if ecosystem_id is not None:
            query = query.filter(CommsStrategyDispatchLog.ecosystem_id == ecosystem_id)

        rows = query.order_by(CommsStrategyDispatchLog.created_at.desc()).limit(limit).all()
        results: List[Dict[str, Any]] = []
        for row in rows:
            display_name = (row.message_class or row.lane_key or "execution").replace("_", " ").title()
            results.append(
                {
                    # `id` is the new canonical key; `task_id` retained for
                    # frontend backwards-compat (used as React key in
                    # CommsExecutionCard) but populated from the dispatch_log id.
                    "id": row.id,
                    "task_id": f"dispatch:{row.id}",
                    "ecosystem_id": row.ecosystem_id,
                    "status": row.status,
                    "display_name": display_name,
                    "description": display_name,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "strategy_slug": row.strategy_slug,
                    "lane_key": row.lane_key,
                    "message_class": row.message_class,
                    "phase": row.phase,
                    "window_key": row.window_key,
                    "audience": row.audience,
                    "channels": row.channels or [],
                    "blocked_channels": row.blocked_channels or [],
                    "dispatch_mode": row.dispatch_mode,
                    "workflow_slug": row.workflow_slug,
                    "workflow_execution_id": row.workflow_execution_id,
                    "deferred_reason": row.deferred_reason,
                    "error": row.error,
                    "outcome": row.outcome,
                    "triggered_by": row.triggered_by,
                    "triggered_event_id": row.triggered_event_id,
                    "intent_id": row.intent_id,
                    "recipient_count": row.recipient_count,
                }
            )
        return results

    def build_watch_notification_payload(self, ecosystem_id: int, event_payload: Dict[str, Any]) -> Dict[str, Any]:
        config, _, _ = self.config_manager.get_comms_strategy_config(ecosystem_id)
        watch_cfg = (config.get("watch_events") or {})
        title = event_payload.get("title") or event_payload.get("event_type") or "Integration Watch Event"
        provider_name = event_payload.get("provider_name") or "integration"
        resource_type = event_payload.get("resource_type") or "resource"
        message = event_payload.get("message") or (
            f"{provider_name} reported a watch event for {resource_type}. "
            "Review the operator queue for details."
        )
        return {
            "title": title,
            "message": message,
            "category": watch_cfg.get("notification_category", "system"),
            "dedupe_key": event_payload.get("dedupe_key"),
            "group_key": f"watch:{provider_name}:{resource_type}",
            "workflow_slug": watch_cfg.get("workflow_slug"),
        }

    def _get_target_ecosystems(self, ecosystem_ids: Optional[List[int]]) -> List[Ecosystem]:
        query = self.db.query(Ecosystem).filter(Ecosystem.is_active == True)  # noqa: E712
        if ecosystem_ids:
            query = query.filter(Ecosystem.id.in_(ecosystem_ids))
        return query.order_by(Ecosystem.id.asc()).all()

    def _ecosystem_has_real_activity(self, ecosystem_id: int) -> bool:
        """Return True if this ecosystem has any seeded
        ``job_schedule_runner`` task.

        The runner is the entry point that fans out all per-agent
        scheduled work. An ecosystem without one produces no activity,
        and periodic incident-comms about its (lack of) activity is
        wasted compute — observed on the 2026-05-23 reset window where
        59 leaked test ecosystems drove 61% of
        ``incident-degradation-comms`` workflow executions over a
        2-hour span.

        Always returns True for the admin ecosystem: platform-level
        incident alerts (chat-provider down, mass agent flap, etc.)
        route through admin even though admin doesn't own per-agent
        scheduled work the way tenant ecosystems do.

        Note the choice of "has a runner Task" over "has at least one
        active Agent". Agent rows are present even for ecosystems
        whose runner never made it through seeding (e.g. PR #409 race),
        so an agent-only check would still let phantom comms fire.
        The runner Task row is the load-bearing signal that the
        ecosystem has been completed-as-seeded.
        """
        if int(ecosystem_id) == int(ADMIN_ECOSYSTEM_ID):
            return True
        from modules.models import Task
        return (
            self.db.query(Task.id)
            .filter(
                Task.task_type == "job_schedule_runner",
                Task.ecosystem_id == ecosystem_id,
            )
            .first()
            is not None
        )

    def _build_lane_intent(
        self,
        *,
        ecosystem_id: int,
        strategy: Dict[str, Any],
        lane_key: str,
        lane: Dict[str, Any],
        degradation: Dict[str, Any],
        now: datetime,
        preview_only: bool,
    ) -> Dict[str, Any]:
        schedule = lane.get("schedule") or {}
        window_key = self._build_window_key(schedule, strategy=strategy, lane_key=lane_key, degradation=degradation, now=now)
        already_executed = self._has_window_execution(ecosystem_id=ecosystem_id, lane_key=lane_key, window_key=window_key)
        next_run = self._compute_next_run(schedule=schedule, now=now)
        due_reason = self._evaluate_due_reason(schedule=schedule, strategy=strategy, degradation=degradation, now=now)
        channels = lane.get("channels") or []
        dispatch_mode = self._resolve_dispatch_mode(lane=lane, channels=channels)
        defer_channels = set((((strategy.get("fallbacks") or {}).get("degraded_mode") or {}).get("defer_channels") or []))
        continue_channels = set((((strategy.get("fallbacks") or {}).get("degraded_mode") or {}).get("continue_channels") or []))

        blocked_channels = [channel for channel in channels if degradation.get("active") and channel in defer_channels]
        allowed_channels = [channel for channel in channels if channel not in blocked_channels]
        if degradation.get("active") and continue_channels:
            allowed_channels = [channel for channel in allowed_channels if channel in continue_channels or channel in _DIRECT_SERVICE_CHANNELS]

        return {
            "intent_id": f"{ecosystem_id}:{lane_key}:{window_key}",
            "ecosystem_id": ecosystem_id,
            "strategy_slug": strategy.get("strategy_slug"),
            "phase": strategy.get("phase"),
            "lane_key": lane_key,
            "display_name": lane.get("message_class", lane_key).replace("_", " ").title(),
            "message_class": lane.get("message_class", lane_key),
            "audience": lane.get("audience"),
            "channels": channels,
            "allowed_channels": allowed_channels,
            "blocked_channels": blocked_channels,
            "dispatch_mode": dispatch_mode,
            "workflow_slug": lane.get("workflow_slug"),
            "orchestration_mode": lane.get("orchestration_mode"),
            "window_key": window_key,
            "is_due": bool(due_reason) and not already_executed,
            "due_reason": None if already_executed else due_reason,
            "already_executed": already_executed,
            "next_run": next_run.isoformat() if next_run else None,
            "preview_only": preview_only,
            "degraded": bool(degradation.get("active")),
            "defer_reason": "platform_or_ecosystem_degraded" if blocked_channels else None,
        }

    def _resolve_dispatch_mode(self, *, lane: Dict[str, Any], channels: List[str]) -> str:
        requested = lane.get("orchestration_mode") or "workflow"
        if requested == "direct_service" and all(channel in _DIRECT_SERVICE_CHANNELS for channel in channels):
            return "direct_service"
        if requested == "direct_or_workflow" and all(channel in _DIRECT_SERVICE_CHANNELS for channel in channels):
            return "direct_service"
        return "workflow"

    def _evaluate_due_reason(
        self,
        *,
        schedule: Dict[str, Any],
        strategy: Dict[str, Any],
        degradation: Dict[str, Any],
        now: datetime,
    ) -> Optional[str]:
        schedule_type = (schedule.get("type") or "").strip().lower()
        phase = (strategy.get("phase") or "").strip().lower()

        if schedule_type == "cron":
            cron = schedule.get("cron")
            if not cron:
                return None
            previous_run = croniter(cron, now).get_prev(datetime)
            return f"cron_window:{previous_run.isoformat()}"

        if schedule_type == "manual_or_phase" and phase == str(schedule.get("phase", "")).strip().lower():
            return f"phase:{phase}"

        if schedule_type in {"event_or_threshold", "event_only"} and degradation.get("active"):
            return f"degradation:{degradation.get('summary', {}).get('active_scope', 'ecosystem')}"

        return None

    def _build_window_key(
        self,
        schedule: Dict[str, Any],
        *,
        strategy: Dict[str, Any],
        lane_key: str,
        degradation: Dict[str, Any],
        now: datetime,
    ) -> str:
        schedule_type = (schedule.get("type") or "").strip().lower()
        if schedule_type == "cron":
            cron = schedule.get("cron")
            if cron:
                previous_run = croniter(cron, now).get_prev(datetime)
                return previous_run.replace(second=0, microsecond=0).isoformat()
        if schedule_type == "manual_or_phase":
            return f"phase:{strategy.get('phase', 'steady_state')}"
        if schedule_type in {"event_or_threshold", "event_only"}:
            active_scope = ((degradation.get("summary") or {}).get("active_scope")) or "ecosystem"
            return f"event:{lane_key}:{active_scope}:{now.strftime('%Y-%m-%dT%H')}"
        return now.strftime("%Y-%m-%dT%H:%M")

    def _compute_next_run(self, *, schedule: Dict[str, Any], now: datetime) -> Optional[datetime]:
        schedule_type = (schedule.get("type") or "").strip().lower()
        if schedule_type == "cron" and schedule.get("cron"):
            return croniter(schedule["cron"], now).get_next(datetime)
        return None

    def _has_window_execution(self, *, ecosystem_id: int, lane_key: str, window_key: str) -> bool:
        """Return True iff this (ecosystem, lane, window) was already dispatched.

        Used at intent-build time to mark `is_due=False` when we'd otherwise
        re-evaluate a lane the strategy already fired in this window.

        Note: this is the cooperative pre-check. The hard guarantee is the
        DB unique constraint on (ecosystem_id, lane_key, window_key); see
        `_record_intent_dispatch`. Two concurrent beat workers can both pass
        this check and only the first will succeed at insert time.
        """
        return (
            self.db.query(CommsStrategyDispatchLog.id)
            .filter(
                CommsStrategyDispatchLog.ecosystem_id == ecosystem_id,
                CommsStrategyDispatchLog.lane_key == lane_key,
                CommsStrategyDispatchLog.window_key == window_key,
            )
            .first()
            is not None
        )

    async def _dispatch_intent(
        self,
        *,
        intent: Dict[str, Any],
        strategy: Dict[str, Any],
        degradation: Dict[str, Any],
        now: datetime,
        triggered_by: str = "cadence",
        triggered_event_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Dispatch a built lane intent and record the outcome.

        `triggered_by` distinguishes cadence ticks (the default beat path)
        from transition-driven dispatches (degradation_started/recovered)
        and manual operator runs. Persisted on the dispatch_log row so
        downstream analytics can split state-poll noise from real signal.
        """
        outcome: Dict[str, Any]

        if intent.get("blocked_channels") and not intent.get("allowed_channels"):
            outcome = {
                **intent,
                "status": "deferred",
                "deferred_reason": intent.get("defer_reason") or "degraded_mode",
                "outcome": {"status": "deferred", "reason": intent.get("defer_reason") or "degraded_mode"},
            }
            self._record_intent_dispatch(
                intent=outcome,
                triggered_by=triggered_by,
                triggered_event_id=triggered_event_id,
            )
            return outcome

        try:
            if intent.get("dispatch_mode") == "direct_service":
                direct_result = await self._dispatch_direct_notifications(intent=intent, strategy=strategy)
                outcome = {**intent, "status": "completed", "outcome": direct_result}
            else:
                workflow_result = await self._queue_workflow_intent(intent=intent)
                outcome = {**intent, "status": "queued", "outcome": workflow_result}
        except WorkflowNotSeededError as missing:
            # The cadence lane references a workflow slug that hasn't been
            # seeded yet. Treat this as a soft defer (not a failure) so reset
            # windows and partial installs don't produce error-stream noise.
            logger.warning(
                "[COMMS] Workflow '%s' not seeded yet; deferring intent %s",
                missing.workflow_slug,
                intent.get("intent_id"),
            )
            outcome = {
                **intent,
                "status": "deferred",
                "deferred_reason": "workflow_unseeded",
                "outcome": {
                    "status": "deferred",
                    "reason": "workflow_unseeded",
                    "workflow_slug": missing.workflow_slug,
                },
            }
        except Exception as exc:
            # The session may be in a failed-transaction state here — e.g.
            # `_queue_workflow_intent` commits a WorkflowExecution row at its
            # tail and a DataError there leaves the connection unusable until
            # the next rollback. Without this, the subsequent
            # `_record_intent_dispatch` call below raises PendingRollbackError
            # on its first add() and the audit-log write is lost (and the
            # cascade keeps poisoning every later intent in the same task run).
            # `Session.rollback()` is a safe no-op on a clean session.
            self.db.rollback()
            logger.error("Failed to dispatch comms intent %s: %s", intent.get("intent_id"), exc, exc_info=True)
            outcome = {
                **intent,
                "status": "failed",
                "outcome": {"status": "failed", "error": str(exc)},
            }

        self._record_intent_dispatch(
            intent=outcome,
            triggered_by=triggered_by,
            triggered_event_id=triggered_event_id,
        )
        return outcome

    async def _dispatch_direct_notifications(self, *, intent: Dict[str, Any], strategy: Dict[str, Any]) -> Dict[str, Any]:
        audience = intent.get("audience")
        recipients = self._resolve_recipient_users(ecosystem_id=int(intent["ecosystem_id"]), audience_key=audience)
        notification_service = NotificationService(self.db, int(intent["ecosystem_id"]))
        deliveries = []

        for user in recipients:
            notification = await notification_service.create_notification(
                user_id=user.id,
                notification_type="comms_strategy_lane",
                title=intent["display_name"],
                message=(
                    f"{strategy.get('display_name', 'Communications strategy')} queued a "
                    f"{intent.get('message_class')} communication for {audience}."
                ),
                data={
                    "lane_key": intent.get("lane_key"),
                    "strategy_slug": intent.get("strategy_slug"),
                    "channels": intent.get("allowed_channels"),
                    "phase": intent.get("phase"),
                },
                priority="high" if intent.get("message_class") in {"incident", "operator_alert"} else "normal",
                group_key=f"comms:{intent.get('lane_key')}:{audience}",
                dedupe_key=intent.get("intent_id"),
            )
            deliveries.append({"user_id": user.id, "notification_id": notification.id})

        return {
            "status": "completed",
            "mode": "direct_service",
            "delivery_count": len(deliveries),
            "deliveries": deliveries,
        }

    async def _queue_workflow_intent(self, *, intent: Dict[str, Any]) -> Dict[str, Any]:
        workflow_slug = intent.get("workflow_slug")
        if not workflow_slug:
            raise ValueError("Workflow-backed comms intent is missing workflow_slug")

        workflow = (
            self.db.query(LangGraphWorkflow)
            .filter(
                LangGraphWorkflow.slug == workflow_slug,
                LangGraphWorkflow.is_active == True,  # noqa: E712
            )
            .first()
        )
        if not workflow:
            raise WorkflowNotSeededError(workflow_slug)

        input_state = {
            "ecosystem_id": intent["ecosystem_id"],
            "strategy_slug": intent["strategy_slug"],
            "phase": intent["phase"],
            "lane_key": intent["lane_key"],
            "message_class": intent["message_class"],
            "audience": intent["audience"],
            "channels": intent["allowed_channels"] or intent["channels"],
            "intent_id": intent["intent_id"],
            "window_key": intent["window_key"],
        }

        execution = WorkflowExecution(
            workflow_id=workflow.id,
            ecosystem_id=intent["ecosystem_id"],
            status="pending",
            trigger_type="scheduled",
            triggered_by_user_id=None,
            input_state=input_state,
        )
        self.db.add(execution)
        self.db.commit()
        self.db.refresh(execution)

        from modules.workflows.queue import QueuePriority, get_execution_queue

        queue = get_execution_queue()
        queue_item_id = await queue.enqueue(
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            input_state=input_state,
            trigger_type="scheduled",
            triggered_by_user_id=None,
            priority=QueuePriority.NORMAL,
            max_retries=workflow.max_retries or 0,
            existing_execution_id=execution.id,
        )

        return {
            "status": "queued",
            "mode": "workflow",
            "workflow_slug": workflow.slug,
            "workflow_execution_id": execution.id,
            "queue_item_id": queue_item_id,
        }

    def _resolve_recipient_users(self, *, ecosystem_id: int, audience_key: Optional[str]) -> List[User]:
        if audience_key == "operators":
            memberships = (
                self.db.query(User)
                .join(UserEcosystemMembership, UserEcosystemMembership.user_id == User.id)
                .filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id,
                    UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles()),
                )
                .all()
            )
            if memberships:
                return memberships
            return self.db.query(User).filter(User.is_superuser == True).all()  # noqa: E712

        if audience_key == "ecosystem_members":
            return (
                self.db.query(User)
                .join(UserEcosystemMembership, UserEcosystemMembership.user_id == User.id)
                .filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
                .all()
            )

        if audience_key == "platform_public":
            return self.db.query(User).filter(User.is_superuser == True).all()  # noqa: E712

        return []

    def _record_intent_dispatch(
        self,
        *,
        intent: Dict[str, Any],
        triggered_by: str = "cadence",
        triggered_event_id: Optional[int] = None,
    ) -> Optional[CommsStrategyDispatchLog]:
        """Append a row to comms_strategy_dispatch_log for this intent outcome.

        Idempotent on (ecosystem_id, lane_key, window_key) via the unique
        constraint. If two beat workers raced this exact window, only the
        first INSERT wins and the loser swallows the IntegrityError. This
        replaces the old SELECT-then-INSERT pattern (`_has_window_execution`
        + `_record_intent_task`) which had a real race window in concurrent
        scheduler runs.

        Returns the inserted row, or None if a duplicate already existed
        (legitimate dedup outcome — caller proceeds without raising).

        Replaces `_record_intent_task`, which wrote to the Tasks table and
        caused the four bugs documented on the migration:
          - schedule="comms_strategy" crashed the recovery system
          - phantom-queued rows with NULL scheduled_for invisible to recovery
          - failed→revived→failed zombie loop
          - threshold monitor false-positives on cleanup spikes
        """
        outcome = intent.get("outcome") or {}
        workflow_exec_id: Optional[int] = None
        recipient_count: Optional[int] = None
        if isinstance(outcome, dict):
            we = outcome.get("workflow_execution_id")
            if isinstance(we, int):
                workflow_exec_id = we
            dc = outcome.get("delivery_count")
            if isinstance(dc, int):
                recipient_count = dc

        # Channels: prefer `allowed_channels` (post-degradation filter), fall
        # back to the lane's full configured channel list.
        channels = intent.get("allowed_channels") or intent.get("channels") or []
        blocked_channels = intent.get("blocked_channels") or []

        # Error text only persisted when the dispatch genuinely failed; for
        # deferred outcomes the reason lives in `deferred_reason`.
        error_text: Optional[str] = None
        if intent.get("status") == "failed" and isinstance(outcome, dict):
            err = outcome.get("error")
            if err:
                error_text = str(err)[:1000]

        # Defensively cap string fields to the column widths declared on
        # CommsStrategyDispatchLog. The `intent_id` column was widened from
        # String(64) to String(255) after degradation-churn compound keys
        # (e.g. "8:incident_update:event:incident_update:degradation_recovered:676")
        # spilled past 64 chars, raised DataError, and poisoned the session
        # for every subsequent insert in the same task run. The cap stays as
        # belt-and-braces against future pathological intent shapes.
        record = CommsStrategyDispatchLog(
            ecosystem_id=int(intent["ecosystem_id"]),
            strategy_slug=_clip(intent.get("strategy_slug") or "unknown", 128),
            lane_key=_clip(intent["lane_key"], 128),
            window_key=_clip(intent["window_key"], 255),
            message_class=_clip(intent.get("message_class"), 64),
            phase=_clip(intent.get("phase"), 64),
            status=_clip(intent.get("status", "completed"), 32),
            dispatch_mode=_clip(intent.get("dispatch_mode"), 32),
            workflow_slug=_clip(intent.get("workflow_slug"), 255),
            workflow_execution_id=workflow_exec_id,
            audience=_clip(intent.get("audience"), 64),
            channels=list(channels),
            blocked_channels=list(blocked_channels),
            triggered_by=_clip(triggered_by, 64),
            triggered_event_id=triggered_event_id,
            deferred_reason=_clip(
                intent.get("deferred_reason") or intent.get("defer_reason"), 255
            ),
            error=error_text,
            outcome=outcome if isinstance(outcome, dict) else {"value": outcome},
            intent_id=_clip(intent.get("intent_id"), 255),
            recipient_count=recipient_count,
        )

        try:
            self.db.add(record)
            self.db.commit()
            self.db.refresh(record)
            return record
        except IntegrityError:
            # Window-dedup race: another worker beat us to this
            # (ecosystem, lane, window). The other write is the canonical
            # outcome. Roll back and return None — caller treats as success.
            self.db.rollback()
            logger.debug(
                "[COMMS] Dispatch dedup race on (%s, %s, %s); ignoring duplicate",
                intent.get("ecosystem_id"),
                intent.get("lane_key"),
                intent.get("window_key"),
            )
            return None
        except DataError as exc:
            # Belt-and-braces: a column width we didn't anticipate could still
            # overflow on future intent shapes. Roll back so the session stays
            # usable for the next dispatch in the same task; the _clip() helper
            # already protects the known-narrow columns.
            self.db.rollback()
            logger.warning(
                "[COMMS] DataError persisting dispatch log for (%s, %s, %s); "
                "dropping audit row to keep session alive: %s",
                intent.get("ecosystem_id"),
                intent.get("lane_key"),
                intent.get("window_key"),
                exc,
            )
            return None


__all__ = ["CommsStrategyService"]
