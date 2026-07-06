"""
Quota Manager

Core system for managing agent resource quotas using honor system.

Integrates with LLM Priority System:
- Priority is considered when checking quota availability
- Higher priority actions may bypass certain rate limits
- Low priority actions can be deferred when quota is low
"""

import logging
import os
from modules.redis_url import resolve_redis_url
import asyncio
from typing import Dict, Any, Optional, Tuple
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
from sqlalchemy.orm import Session
from sqlalchemy import and_, func
from sqlalchemy.exc import IntegrityError

from modules.models import (
    Agent, Ecosystem, AgentQuota, EcosystemQuota, ActionCostAssessment,
    ResourceTriggerRule
)
from modules.providers.llm_priority import LLMPriority, get_current_priority

logger = logging.getLogger(__name__)

try:
    import redis.asyncio as redis_async  # type: ignore
    _REDIS_ASYNC_AVAILABLE = True
except Exception:
    redis_async = None
    _REDIS_ASYNC_AVAILABLE = False

try:
    import redis as redis_sync  # type: ignore
    _REDIS_SYNC_AVAILABLE = True
except Exception:
    redis_sync = None
    _REDIS_SYNC_AVAILABLE = False

_redis_async_client = None
_redis_async_client_loop_id: Optional[int] = None
_redis_sync_client = None


@dataclass
class ActionResult:
    """Result of checking if an action is allowed."""
    allowed: bool
    reason: Optional[str] = None
    remaining_quota: Optional[int] = None
    retry_after: Optional[int] = None  # Seconds until action can be retried
    requires_approval: bool = False
    risk_level: Optional[str] = None
    priority: Optional[LLMPriority] = None  # Priority level used for this check
    deferred: bool = False  # True if action was deferred due to low priority


class QuotaManager:
    """
    Manages agent resource quotas using honor system.
    
    Core responsibilities:
    - Check if agent has sufficient quota for actions
    - Regenerate action points over time
    - Track rate limits (per-minute, per-hour, per-day)
    - Record self-assessed costs
    - Flag suspicious patterns
    """
    
    def __init__(self, db: Session):
        self.db = db

    def _get_redis_url(self) -> str:
        # Centralized env var used elsewhere in the repo.
        return resolve_redis_url()

    async def _get_async_redis_client(self):
        global _redis_async_client, _redis_async_client_loop_id
        if not _REDIS_ASYNC_AVAILABLE:
            return None

        # IMPORTANT:
        # - In some runtimes (notably Celery tasks that use asyncio.run), each execution may create
        #   a new event loop. Reusing an asyncio Redis client bound to a prior loop can raise
        #   "Event loop is closed".
        # - We therefore bind the cached async client to the currently running loop and recreate
        #   it (closing the old one) when the loop changes.
        loop = asyncio.get_running_loop()
        loop_id = id(loop)

        if _redis_async_client is not None and _redis_async_client_loop_id != loop_id:
            try:
                await _redis_async_client.aclose()  # type: ignore[attr-defined]
            except Exception:
                try:
                    await _redis_async_client.close()  # type: ignore[attr-defined]
                except Exception:
                    pass
            _redis_async_client = None
            _redis_async_client_loop_id = None

        if _redis_async_client is None:
            try:
                _redis_async_client = redis_async.Redis.from_url(self._get_redis_url(), decode_responses=True)
                await _redis_async_client.ping()
                _redis_async_client_loop_id = loop_id
            except Exception as e:
                logger.warning("Redis not available for quota rate limiting; falling back to DB counters: %s", e)
                _redis_async_client = None
                _redis_async_client_loop_id = None
        return _redis_async_client

    def _get_sync_redis_client(self):
        global _redis_sync_client
        if not _REDIS_SYNC_AVAILABLE:
            return None
        if _redis_sync_client is None:
            try:
                _redis_sync_client = redis_sync.Redis.from_url(self._get_redis_url(), decode_responses=True)
                _redis_sync_client.ping()
            except Exception as e:
                logger.warning("Redis not available for quota rate limiting; falling back to DB counters: %s", e)
                _redis_sync_client = None
        return _redis_sync_client

    def _rate_limit_keys(self, ecosystem_id: int, agent_id: int, action_type: str) -> Tuple[str, str, str]:
        # Keep keys stable and tenant-scoped.
        # NOTE: action_type is user-controlled in some code paths, but it is always a short internal slug here.
        safe_action = (action_type or "unknown").replace(" ", "_")
        prefix = f"laborforge:quota:rate:{ecosystem_id}:{agent_id}:{safe_action}"
        return (f"{prefix}:m", f"{prefix}:h", f"{prefix}:d")

    def _seconds_until_midnight_utc(self) -> int:
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return max(1, int((midnight - now).total_seconds()))

    @staticmethod
    def _normalize_limit_key(value: Optional[str]) -> str:
        return str(value or "").strip().lower().replace(" ", "_")

    @classmethod
    def _is_concurrency_exempt_action(
        cls,
        action_type: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Return true for nested actions that should not consume a top-level slot."""
        context = context or {}
        normalized_action = cls._normalize_limit_key(action_type)

        # Top-level scheduled/autonomous tasks reserve the slot. Tool calls inside
        # those tasks still pay points and rate limits, but should not deadlock on
        # the parent task's in-progress marker.
        exempt_actions = {
            "mcp_call",
            "message",
            "tool_call",
            "social_post",
            "social_reaction",
            "social_comment",
        }
        if normalized_action in exempt_actions:
            return True

        if context.get("nested_action") or context.get("tool_name") or context.get("mcp_server"):
            return True

        return False

    def _resolve_effective_limits(
        self,
        quota: AgentQuota,
        action_type: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, int]:
        context = context or {}
        base = {
            "actions_per_minute": int(getattr(quota, "actions_per_minute", 0) or 0),
            "actions_per_hour": int(getattr(quota, "actions_per_hour", 0) or 0),
            "actions_per_day": int(getattr(quota, "actions_per_day", 0) or 0),
            "max_concurrent_actions": int(getattr(quota, "max_concurrent_actions", 1) or 1),
        }

        merged: Dict[str, Any] = dict(base)
        action_limits = getattr(quota, "action_type_limits", {}) or {}
        task_limits = getattr(quota, "task_type_limits", {}) or {}
        mcp_limits = getattr(quota, "mcp_rate_limits", {}) or {}

        normalized_action = self._normalize_limit_key(action_type)
        base_action = self._normalize_limit_key((action_type or "").split(":", 1)[0])
        task_type = self._normalize_limit_key(context.get("task_type"))
        mcp_server = self._normalize_limit_key(context.get("mcp_server") or context.get("server_name"))

        if isinstance(action_limits, dict):
            for key in (base_action, normalized_action):
                override = action_limits.get(key)
                if isinstance(override, dict):
                    merged.update(override)

        if task_type and isinstance(task_limits, dict):
            override = task_limits.get(task_type)
            if isinstance(override, dict):
                merged.update(override)

        # Consent/onboarding turns may run on agents still seeded with the
        # standard profile; elevate burst limits from the onboarding profile.
        if task_type in {"agent_onboarding", "initial_behavioral_interview"}:
            eco_id = context.get("ecosystem_id") or getattr(quota, "ecosystem_id", None)
            if eco_id:
                onboarding_override = self._get_onboarding_task_limit_override(int(eco_id), task_type)
                if isinstance(onboarding_override, dict):
                    merged.update(onboarding_override)

        if base_action == "mcp_call" and mcp_server and isinstance(mcp_limits, dict):
            override = mcp_limits.get(mcp_server)
            if isinstance(override, dict):
                merged.update(override)

        resolved: Dict[str, int] = {}
        for key, fallback in base.items():
            try:
                value = int(merged.get(key, fallback) or 0)
            except Exception:
                value = fallback
            if key == "max_concurrent_actions":
                resolved[key] = max(1, value)
            else:
                resolved[key] = max(0, value)
        return resolved

    async def _check_and_consume_rate_limit_async(
        self,
        quota: AgentQuota,
        agent_id: int,
        ecosystem_id: int,
        action_type: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> ActionResult:
        """
        Enforce per-agent, per-action_type rate limits.

        This is intentionally scoped by action_type so background/scheduled work does NOT share
        the same bucket as interactive chat ("message") or tool calls.
        """
        client = await self._get_async_redis_client()
        if client is None:
            # Fallback: DB-based counters (legacy behavior)
            limits = self._resolve_effective_limits(quota, action_type, context)
            check = self._check_rate_limits(quota, limits)
            if check.allowed:
                self._increment_rate_counters(quota)
            return check

        key_m, key_h, key_d = self._rate_limit_keys(ecosystem_id, agent_id, action_type)
        limits = self._resolve_effective_limits(quota, action_type, context)

        # Minute window
        m = await client.incr(key_m)
        if m == 1:
            await client.expire(key_m, 60)
        ttl_m = await client.ttl(key_m)
        if limits["actions_per_minute"] and m > limits["actions_per_minute"]:
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {limits['actions_per_minute']} actions/minute",
                retry_after=max(1, int(ttl_m)) if ttl_m and ttl_m > 0 else 60,
            )

        # Hour window
        h = await client.incr(key_h)
        if h == 1:
            await client.expire(key_h, 3600)
        ttl_h = await client.ttl(key_h)
        if limits["actions_per_hour"] and h > limits["actions_per_hour"]:
            # Undo minute reservation best-effort
            try:
                await client.decr(key_m)
            except Exception:
                pass
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {limits['actions_per_hour']} actions/hour",
                retry_after=max(1, int(ttl_h)) if ttl_h and ttl_h > 0 else 3600,
            )

        # Day window (UTC midnight)
        day_ttl = self._seconds_until_midnight_utc()
        d = await client.incr(key_d)
        if d == 1:
            await client.expire(key_d, day_ttl)
        ttl_d = await client.ttl(key_d)
        if limits["actions_per_day"] and d > limits["actions_per_day"]:
            # Undo minute/hour reservations best-effort
            try:
                await client.decr(key_m)
            except Exception:
                pass
            try:
                await client.decr(key_h)
            except Exception:
                pass
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {limits['actions_per_day']} actions/day",
                retry_after=max(1, int(ttl_d)) if ttl_d and ttl_d > 0 else day_ttl,
            )

        return ActionResult(allowed=True)

    def _check_and_consume_rate_limit_sync(
        self,
        quota: AgentQuota,
        agent_id: int,
        ecosystem_id: int,
        action_type: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> ActionResult:
        client = self._get_sync_redis_client()
        if client is None:
            limits = self._resolve_effective_limits(quota, action_type, context)
            check = self._check_rate_limits(quota, limits)
            if check.allowed:
                self._increment_rate_counters(quota)
            return check

        key_m, key_h, key_d = self._rate_limit_keys(ecosystem_id, agent_id, action_type)
        limits = self._resolve_effective_limits(quota, action_type, context)

        m = client.incr(key_m)
        if m == 1:
            client.expire(key_m, 60)
        ttl_m = client.ttl(key_m)
        if limits["actions_per_minute"] and m > limits["actions_per_minute"]:
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {limits['actions_per_minute']} actions/minute",
                retry_after=max(1, int(ttl_m)) if ttl_m and ttl_m > 0 else 60,
            )

        h = client.incr(key_h)
        if h == 1:
            client.expire(key_h, 3600)
        ttl_h = client.ttl(key_h)
        if limits["actions_per_hour"] and h > limits["actions_per_hour"]:
            try:
                client.decr(key_m)
            except Exception:
                pass
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {limits['actions_per_hour']} actions/hour",
                retry_after=max(1, int(ttl_h)) if ttl_h and ttl_h > 0 else 3600,
            )

        day_ttl = self._seconds_until_midnight_utc()
        d = client.incr(key_d)
        if d == 1:
            client.expire(key_d, day_ttl)
        ttl_d = client.ttl(key_d)
        if limits["actions_per_day"] and d > limits["actions_per_day"]:
            try:
                client.decr(key_m)
            except Exception:
                pass
            try:
                client.decr(key_h)
            except Exception:
                pass
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {limits['actions_per_day']} actions/day",
                retry_after=max(1, int(ttl_d)) if ttl_d and ttl_d > 0 else day_ttl,
            )

        return ActionResult(allowed=True)
    
    # ============================================================================
    # Quota Checking (Pre-Action)
    # ============================================================================
    
    def check_action_allowed_sync(
        self,
        agent_id: int,
        action_type: str,
        context: Optional[Dict[str, Any]] = None,
        estimated_cost: Optional[int] = None,
    ) -> ActionResult:
        """
        Synchronous version of check_action_allowed for use in sync contexts.
        
        Performs quota check without async event emission.
        Use this when calling from sync code like tool adapters.
        
        Args:
            agent_id: Agent attempting the action
            action_type: Type of action (tool_call, mcp_call, etc.)
            context: Additional context (tool_name, etc.)
            estimated_cost: Optional estimated cost for optimistic reservation
            
        Returns:
            ActionResult indicating if action is allowed
        """
        context = context or {}
        
        # Get or create agent quota
        quota = self._get_or_create_agent_quota(agent_id)
        
        if not quota:
            return ActionResult(
                allowed=False,
                reason="Failed to load agent quota"
            )
        
        # Check if agent is suspended
        if quota.suspended:
            return ActionResult(
                allowed=False,
                reason=f"Agent suspended: {quota.suspension_reason}"
            )
        
        # Regenerate action points if needed
        self._regenerate_action_points(quota)
        effective_limits = self._resolve_effective_limits(quota, action_type, context)
        
        # Check concurrency limit
        if quota.assessment_required:
            # Concurrency limits are meant to cap *top-level* autonomous actions (e.g., scheduled tasks /
            # assessment-heavy executions). Do NOT apply this gate to nested sub-actions like MCP calls or
            # message generation, otherwise a single reserved slot will block the agent from doing any work
            # inside the task (classic "can't list tasks because I'm already running a task" failure).
            #
            # Rate limiting + action points still apply to these sub-actions.
            if self._is_concurrency_exempt_action(action_type, context):
                pass
            elif quota.actions_in_progress >= effective_limits["max_concurrent_actions"]:
                return ActionResult(
                    allowed=False,
                    reason=f"Concurrency limit reached: {quota.actions_in_progress}/{effective_limits['max_concurrent_actions']}",
                    retry_after=30
                )
        
        # Check + reserve rate limit slot (per-agent, per-action_type)
        if quota.rate_limit_enabled:
            rate_limit_check = self._check_and_consume_rate_limit_sync(
                quota=quota,
                agent_id=agent_id,
                ecosystem_id=quota.ecosystem_id,
                action_type=action_type,
                context=context,
            )
            if not rate_limit_check.allowed:
                return rate_limit_check
        
        # Check action points
        # When the caller doesn't supply estimated_cost, resolve via the
        # cost service (tool override → action-type table → token fallback →
        # USD fallback → floor of 1). Never silently charges 0 for a real
        # action — the "doesn't shit out 0s" guarantee. Tool name + token
        # / USD estimates are taken from `context` if present.
        check_cost = estimated_cost
        if check_cost is None:
            check_cost = self._resolve_default_cost(
                quota.ecosystem_id, action_type, context
            )
            if check_cost is None:
                # Exemption signaled by the cost service — short-circuit
                # without touching action points.
                return ActionResult(
                    allowed=True,
                    remaining_quota=quota.current_action_points,
                )

        if quota.action_points_enabled:
            if quota.current_action_points < check_cost:
                quota.quota_exhausted = True
                quota.quota_exhausted_reason = f"Insufficient action points (need {check_cost}, have {quota.current_action_points})"
                self.db.commit()

                return ActionResult(
                    allowed=False,
                    reason=f"Insufficient action points: need {check_cost}, have {quota.current_action_points}",
                    remaining_quota=quota.current_action_points,
                    retry_after=self._time_until_next_regeneration(quota)
                )
        else:
            # Quota gate is intentionally disabled for this agent. Emit a
            # structured audit log so the silent-disabled state shows up in
            # log analysis (`quota.gate_skipped` is greppable). Without this
            # an admin can flip the flag — by mistake, via a migration, or
            # via a manual PUT — and the agent silently consumes unlimited
            # autonomous activity with no operational signal.
            logger.info(
                "quota.gate_skipped agent=%s action_type=%s reason=action_points_disabled cost=%s",
                agent_id,
                action_type,
                check_cost,
            )

        # All checks passed
        return ActionResult(
            allowed=True,
            remaining_quota=quota.current_action_points
        )

    def _resolve_default_cost(
        self,
        ecosystem_id: int,
        action_type: str,
        context: Optional[Dict[str, Any]],
    ) -> Optional[int]:
        """
        Look up the canonical cost for `action_type` via the cost service.

        Used by `check_action_allowed*` when the caller passes
        `estimated_cost=None`. Replaces the old fall-through to a hardcoded 1.

        Returns:
            - int >= 1 — the cost to charge
            - None    — the cost service signaled an exemption (user
                        conversation, zero-cost system tool, resource
                        management disabled). Caller should treat as
                        "allow without charging".
        """
        from modules.resource_management.action_costs import resolve_cost_with_fallback

        ctx = context or {}
        resolved = resolve_cost_with_fallback(
            ecosystem_id,
            action_type,
            tool_name=ctx.get("tool_name"),
            estimated_tokens=ctx.get("estimated_tokens"),
            estimated_cost_usd=ctx.get("estimated_cost_usd"),
            context=ctx,
            db=self.db,
        )
        if resolved.exempt:
            return None
        return max(1, resolved.cost)

    async def check_action_allowed(
        self,
        agent_id: int,
        action_type: str,
        context: Optional[Dict[str, Any]] = None,
        estimated_cost: Optional[int] = None,
        priority: Optional[LLMPriority] = None,
    ) -> ActionResult:
        """
        Check if agent is allowed to perform an action.
        
        This is a pre-check before the action executes.
        Actual cost is assessed post-action via honor system.
        
        Priority Integration:
        - CRITICAL priority bypasses rate limits (for interactive chat)
        - LOW/DEFERRED priority may be deferred if quota is low
        - Priority is recorded in ActionResult for tracking
        
        Args:
            agent_id: Agent attempting the action
            action_type: Type of action (tool_call, mcp_call, etc.)
            context: Additional context (tool_name, etc.)
            estimated_cost: Optional estimated cost for optimistic reservation
            priority: LLM priority level (defaults to current context priority)
        
        Returns:
            ActionResult indicating if action is allowed
        """
        context = context or {}
        
        # Get priority from parameter or current context
        effective_priority = priority or get_current_priority()
        
        # Get or create agent quota
        quota = self._get_or_create_agent_quota(agent_id)
        
        if not quota:
            return ActionResult(
                allowed=False,
                reason="Failed to load agent quota"
            )
        
        # Check if agent is suspended
        if quota.suspended:
            return ActionResult(
                allowed=False,
                reason=f"Agent suspended: {quota.suspension_reason}"
            )
        
        # Regenerate action points if needed
        self._regenerate_action_points(quota)
        effective_limits = self._resolve_effective_limits(quota, action_type, context)
        
        # CONCURRENCY CHECK: Prevent action spam before assessment completes
        if quota.assessment_required:
            # Same exemption rules as sync path (see check_action_allowed_sync).
            if self._is_concurrency_exempt_action(action_type, context):
                pass
            elif quota.actions_in_progress >= effective_limits["max_concurrent_actions"]:
                return ActionResult(
                    allowed=False,
                    reason=f"Concurrency limit reached: {quota.actions_in_progress}/{effective_limits['max_concurrent_actions']} actions in progress. Wait for assessment to complete.",
                    retry_after=30  # Retry in 30 seconds
                )
        
        # Check + reserve rate limit slot (per-agent, per-action_type)
        # CRITICAL priority bypasses rate limits (for interactive user chat)
        if quota.rate_limit_enabled and effective_priority != LLMPriority.CRITICAL:
            rate_limit_check = await self._check_and_consume_rate_limit_async(
                quota=quota,
                agent_id=agent_id,
                ecosystem_id=quota.ecosystem_id,
                action_type=action_type,
                context=context,
            )
            if not rate_limit_check.allowed:
                rate_limit_check.priority = effective_priority
                return rate_limit_check
        
        # Check action points with estimated cost (if provided).
        # When estimated_cost is None, resolve via the cost service — same
        # behavior as the sync path. See `_resolve_default_cost()`.
        check_cost = estimated_cost
        if check_cost is None:
            check_cost = self._resolve_default_cost(
                quota.ecosystem_id, action_type, context
            )
            if check_cost is None:
                # Exemption signaled — short-circuit allow without charging.
                return ActionResult(
                    allowed=True,
                    remaining_quota=quota.current_action_points,
                    priority=effective_priority,
                )

        if quota.action_points_enabled:
            if quota.current_action_points < check_cost:
                quota.quota_exhausted = True
                quota.quota_exhausted_reason = f"Insufficient action points (need {check_cost}, have {quota.current_action_points})"
                self.db.commit()
                
                # Emit quota exceeded event with enriched data
                try:
                    from modules.monitoring import emit_cost_event, MonitoringEventType
                    import asyncio
                    from datetime import datetime, timezone
                    
                    agent = self.db.query(Agent).get(agent_id)
                    if agent:
                        # Calculate next regeneration time
                        next_regen = self._calculate_next_regeneration_time(quota)
                        
                        asyncio.create_task(
                            emit_cost_event(
                                MonitoringEventType.QUOTA_EXCEEDED,
                                ecosystem_id=agent.ecosystem_id,
                                cost=0,
                                agent_id=agent_id,
                                agent_name=agent.name,
                                # Action point details
                                action_points_remaining=quota.current_action_points,
                                action_points_needed=check_cost,
                                action_points_max=quota.max_action_points,
                                action_points_deficit=check_cost - quota.current_action_points,
                                # Regeneration info
                                regeneration_rate=quota.regeneration_rate,
                                next_regeneration_at=next_regen.isoformat() if next_regen else None,
                                minutes_until_available=self._time_until_next_regeneration(quota) // 60 if quota.regeneration_rate > 0 else None,
                                # Context
                                action_type=action_type,
                                reason=quota.quota_exhausted_reason,
                                # Status
                                quota_exhausted=True,
                                suspended=quota.suspended
                            )
                        )
                except Exception as e:
                    logger.debug(f"Failed to emit quota_exceeded event: {e}")
                
                return ActionResult(
                    allowed=False,
                    reason=f"Insufficient action points: need {check_cost}, have {quota.current_action_points}",
                    remaining_quota=quota.current_action_points,
                    retry_after=self._time_until_next_regeneration(quota)
                )
            
            # Emit quota warning if running low (< 20% of max)
            if quota.current_action_points < (quota.max_action_points * 0.2):
                try:
                    from modules.monitoring import emit_cost_event, MonitoringEventType
                    import asyncio
                    
                    agent = self.db.query(Agent).get(agent_id)
                    if agent:
                        # Calculate next regeneration time
                        next_regen = self._calculate_next_regeneration_time(quota)
                        usage_percent = (quota.current_action_points / quota.max_action_points * 100) if quota.max_action_points > 0 else 0
                        
                        asyncio.create_task(
                            emit_cost_event(
                                MonitoringEventType.QUOTA_WARNING,
                                ecosystem_id=agent.ecosystem_id,
                                cost=0,
                                agent_id=agent_id,
                                agent_name=agent.name,
                                # Action point details
                                action_points_remaining=quota.current_action_points,
                                action_points_max=quota.max_action_points,
                                usage_percent=round(usage_percent, 1),
                                # Regeneration info
                                regeneration_rate=quota.regeneration_rate,
                                next_regeneration_at=next_regen.isoformat() if next_regen else None,
                                # Warning threshold
                                warning_threshold_percent=20,
                                # Context
                                action_type=action_type,
                                estimated_actions_remaining=quota.current_action_points // max(check_cost, 1)
                            )
                        )
                except Exception as e:
                    logger.debug(f"Failed to emit quota_warning event: {e}")
        else:
            # Quota gate is intentionally disabled for this agent. Same
            # audit signal as the sync path — see the matching comment in
            # check_action_allowed_sync(). Logged at INFO so it shows up
            # in the default log level without spamming DEBUG.
            logger.info(
                "quota.gate_skipped agent=%s action_type=%s reason=action_points_disabled cost=%s",
                agent_id,
                action_type,
                check_cost,
            )

        # All checks passed
        return ActionResult(
            allowed=True,
            remaining_quota=quota.current_action_points,
            priority=effective_priority
        )
    
    # ============================================================================
    # Assessment Record Management (Honor System)
    # ============================================================================
    
    def create_assessment_record(
        self,
        agent_id: int,
        ecosystem_id: int,
        action_type: str,
        action_details: Dict[str, Any],
        duration_ms: int,
        success: bool,
        conversation_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Create initial assessment record for an action.
        This is called at the start of the assessment workflow.
        
        Returns:
            Assessment record as dict with 'id' field
        """
        assessment = ActionCostAssessment(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            conversation_id=conversation_id,
            action_type=action_type,
            action_details=action_details,
            action_duration_ms=duration_ms,
            action_success=success,
            # Will be filled in by assessment workflow
            self_assessed_cost=0,
            final_cost=0,
            points_deducted=0
        )
        
        self.db.add(assessment)
        self.db.commit()
        self.db.refresh(assessment)
        
        logger.info(f"Created assessment record {assessment.id} for agent {agent_id}, action {action_type}")
        
        return {
            "id": assessment.id,
            "agent_id": agent_id,
            "action_type": action_type,
            "timestamp": assessment.timestamp.isoformat()
        }
    
    def reserve_action_slot(
        self,
        agent_id: int,
        assessment_id: int,
        estimated_cost: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Reserve an action slot (increment in-progress counter).
        Optionally reserve estimated cost (optimistic reservation).
        
        This is called AFTER check_action_allowed passes but BEFORE action executes.
        
        Args:
            agent_id: Agent performing the action
            assessment_id: Assessment record ID for tracking
            estimated_cost: Optional estimated cost to reserve upfront
        
        Returns:
            Dict with reservation details
        """
        quota = self._get_or_create_agent_quota(agent_id)
        
        # Increment in-progress counter
        quota.actions_in_progress += 1
        
        # Optimistically reserve estimated cost
        reserved_points = 0
        if estimated_cost and quota.action_points_enabled:
            reserved_points = min(estimated_cost, quota.current_action_points)
            quota.current_action_points -= reserved_points
        
        # Update assessment record
        assessment = self.db.query(ActionCostAssessment).filter(
            ActionCostAssessment.id == assessment_id
        ).first()
        
        if assessment:
            assessment.assessment_status = 'assessing'
            assessment.cost_reserved = reserved_points
        
        self.db.commit()
        
        logger.info(
            f"Reserved action slot for agent {agent_id}: "
            f"{quota.actions_in_progress}/{quota.max_concurrent_actions} in progress, "
            f"reserved {reserved_points} points (estimated: {estimated_cost})"
        )
        
        return {
            "assessment_id": assessment_id,
            "actions_in_progress": quota.actions_in_progress,
            "max_concurrent": quota.max_concurrent_actions,
            "reserved_points": reserved_points,
            "remaining_quota": quota.current_action_points
        }
    
    def release_action_slot(
        self,
        agent_id: int,
        assessment_id: int,
        final_cost: int,
        reserved_cost: Optional[int] = None
    ) -> None:
        """
        Release an action slot (decrement in-progress counter).
        Adjust for difference between reserved and actual cost.
        
        This is called AFTER assessment completes.
        
        Args:
            agent_id: Agent that performed the action
            assessment_id: Assessment record ID
            final_cost: Final assessed cost
            reserved_cost: Cost that was reserved upfront (if any)
        """
        quota = self._get_or_create_agent_quota(agent_id)
        
        # Decrement in-progress counter
        quota.actions_in_progress = max(0, quota.actions_in_progress - 1)
        
        # Adjust for cost difference (if we reserved an estimate)
        if reserved_cost is not None and quota.action_points_enabled:
            # We already deducted reserved_cost, now adjust to final_cost
            cost_difference = final_cost - reserved_cost
            quota.current_action_points -= cost_difference
            
            if cost_difference != 0:
                logger.info(
                    f"Adjusted cost for agent {agent_id}: "
                    f"reserved={reserved_cost}, actual={final_cost}, "
                    f"adjustment={cost_difference}"
                )
            
            # Emit cost accrued event (action points as proxy for cost)
            try:
                from modules.monitoring import emit_cost_event, MonitoringEventType
                import asyncio
                
                # Get agent to find ecosystem_id
                agent = self.db.query(Agent).get(agent_id)
                if agent:
                    # Run async emit in sync context
                    asyncio.create_task(
                        emit_cost_event(
                            MonitoringEventType.COST_ACCRUED,
                            ecosystem_id=agent.ecosystem_id,
                            cost=final_cost,  # Using action points as cost proxy
                            agent_id=agent_id,
                            action_points_remaining=quota.current_action_points,
                            action_points_used=final_cost
                        )
                    )
            except Exception as e:
                logger.debug(f"Failed to emit cost_accrued event: {e}")
        
        # Clear exhaustion flag if points available
        if quota.current_action_points > 0 and quota.quota_exhausted:
            quota.quota_exhausted = False
            quota.quota_exhausted_reason = None
        
        self.db.commit()
        
        logger.info(
            f"Released action slot for agent {agent_id}: "
            f"{quota.actions_in_progress}/{quota.max_concurrent_actions} in progress, "
            f"remaining quota: {quota.current_action_points}"
        )
    
    def record_self_assessed_cost(
        self,
        agent_id: int,
        assessment_id: int,
        self_assessed_cost: int,
        self_assessment_reasoning: str,
        self_assessment_breakdown: Dict[str, Any],
        validated_cost: Optional[int] = None,
        validation_reasoning: Optional[str] = None,
        validator_agent_id: Optional[int] = None,
        flagged: bool = False,
        flagged_reason: Optional[str] = None,
        auto_release_slot: bool = True
    ) -> Dict[str, Any]:
        """
        Record the final self-assessed cost and deduct from quota.
        This is the core of the honor system.
        
        Returns:
            Dict with final_cost, points_deducted, remaining_quota, etc.
        """
        # Get assessment record
        assessment = self.db.query(ActionCostAssessment).filter(
            ActionCostAssessment.id == assessment_id
        ).first()
        
        if not assessment:
            raise ValueError(f"Assessment {assessment_id} not found")
        
        # Get agent quota
        quota = self._get_or_create_agent_quota(agent_id)
        
        # Determine final cost
        final_cost = validated_cost if validated_cost is not None else self_assessed_cost
        validation_adjustment = (validated_cost - self_assessed_cost) if validated_cost is not None else None
        
        # Update assessment record
        assessment.self_assessed_cost = self_assessed_cost
        assessment.assessment_reasoning = self_assessment_reasoning
        assessment.assessment_breakdown = self_assessment_breakdown
        
        if validated_cost is not None:
            assessment.validation_enabled = True
            assessment.validator_agent_id = validator_agent_id
            assessment.validated_cost = validated_cost
            assessment.validation_reasoning = validation_reasoning
            assessment.validation_adjustment = validation_adjustment
        
        assessment.final_cost = final_cost
        assessment.flagged_as_suspicious = flagged
        assessment.flagged_reason = flagged_reason
        
        # Deduct points from quota
        points_deducted = final_cost
        if quota.action_points_enabled:
            quota.current_action_points = max(0, quota.current_action_points - points_deducted)
            
            # Check if quota exhausted
            if quota.current_action_points == 0:
                quota.quota_exhausted = True
                quota.quota_exhausted_reason = "Action points depleted"
        
        assessment.points_deducted = points_deducted
        
        # Mark assessment as complete
        assessment.assessment_status = 'complete'
        
        # Update rate limit counters
        self._increment_rate_counters(quota)
        
        # Update ecosystem totals
        self._update_ecosystem_totals(quota.ecosystem_id, points_deducted)
        
        self.db.commit()
        self.db.refresh(assessment)
        self.db.refresh(quota)
        
        # Release concurrency slot (if enabled)
        if auto_release_slot:
            self.release_action_slot(
                agent_id=agent_id,
                assessment_id=assessment_id,
                final_cost=final_cost,
                reserved_cost=assessment.cost_reserved
            )
        
        logger.info(
            f"Recorded cost assessment: agent={agent_id}, self={self_assessed_cost}, "
            f"validated={validated_cost}, final={final_cost}, remaining={quota.current_action_points}, "
            f"flagged={flagged}, slot_released={auto_release_slot}"
        )
        
        return {
            "assessment_id": assessment.id,
            "final_cost": final_cost,
            "points_deducted": points_deducted,
            "remaining_quota": quota.current_action_points,
            "actions_in_progress": quota.actions_in_progress,
            "quota_exhausted": quota.quota_exhausted,
            "flagged": flagged
        }
    
    def deduct_action_points(
        self,
        agent_id: int,
        action_type: str,
        cost: int,
        action_details: Optional[Dict[str, Any]] = None,
        reasoning: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Simplified method to deduct action points without full assessment workflow.
        
        Use this for simple tool execution cost tracking where the full
        honor system assessment workflow is not needed.
        
        Args:
            agent_id: Agent executing the action
            action_type: Type of action (tool_call, mcp_call, etc.)
            cost: Action point cost to deduct
            action_details: Optional details about the action
            reasoning: Optional reasoning for the cost
            
        Returns:
            Dict with points_deducted, remaining_quota, quota_exhausted
        """
        quota = self._get_or_create_agent_quota(agent_id)
        if not quota:
            logger.warning(f"Could not get quota for agent {agent_id}")
            return {
                "points_deducted": 0,
                "remaining_quota": 0,
                "quota_exhausted": False,
                "error": "Agent quota not found"
            }
        
        # Deduct points
        points_deducted = cost
        if quota.action_points_enabled and cost > 0:
            quota.current_action_points = max(0, quota.current_action_points - cost)
            
            # Check if quota exhausted
            if quota.current_action_points == 0:
                quota.quota_exhausted = True
                quota.quota_exhausted_reason = "Action points depleted"
        
        # Update rate limit counters
        self._increment_rate_counters(quota)
        
        # Update ecosystem totals
        if quota.ecosystem_id:
            self._update_ecosystem_totals(quota.ecosystem_id, cost)
        
        self.db.commit()
        self.db.refresh(quota)
        
        logger.debug(
            f"Deducted {points_deducted} points from agent {agent_id} for {action_type}. "
            f"Remaining: {quota.current_action_points}"
        )
        
        return {
            "points_deducted": points_deducted,
            "remaining_quota": quota.current_action_points,
            "quota_exhausted": quota.quota_exhausted,
            "action_type": action_type,
            "action_details": action_details
        }
    
    # ============================================================================
    # Quota Management
    # ============================================================================

    def _get_effective_resource_management_config(self, ecosystem_id: int) -> Dict[str, Any]:
        try:
            from modules.cascading_config import CascadingConfigManager

            config, _, _ = CascadingConfigManager(self.db).get_resource_management_config(ecosystem_id)
            return config if isinstance(config, dict) else {}
        except Exception as e:
            logger.warning("Failed to load cascading resource management config for ecosystem %s: %s", ecosystem_id, e)
            return {}

    def _get_onboarding_task_limit_override(
        self,
        ecosystem_id: int,
        task_type: str,
    ) -> Optional[Dict[str, Any]]:
        """Load onboarding-profile task_type_limits for consent-flow bursts."""
        rm_config = self._get_effective_resource_management_config(ecosystem_id)
        quota_profiles = rm_config.get("quota_profiles") if isinstance(rm_config.get("quota_profiles"), dict) else {}
        onboarding_profile = quota_profiles.get("onboarding") if isinstance(quota_profiles.get("onboarding"), dict) else {}
        task_limits = onboarding_profile.get("task_type_limits") if isinstance(onboarding_profile.get("task_type_limits"), dict) else {}
        override = task_limits.get(task_type)
        return override if isinstance(override, dict) else None

    def _resolve_agent_quota_seed(
        self,
        agent: Agent,
        ecosystem_quota: EcosystemQuota,
    ) -> Dict[str, Any]:
        rm_config = self._get_effective_resource_management_config(agent.ecosystem_id)
        autonomy = rm_config.get("autonomy") if isinstance(rm_config.get("autonomy"), dict) else {}
        quota_profiles = rm_config.get("quota_profiles") if isinstance(rm_config.get("quota_profiles"), dict) else {}
        platform_profiles = autonomy.get("platform_agent_profiles") if isinstance(autonomy.get("platform_agent_profiles"), dict) else {}

        selected_profile = (
            platform_profiles.get(getattr(agent, "slug", ""))
            or getattr(ecosystem_quota, "default_quota_profile", None)
            or rm_config.get("quota_profile")
            or autonomy.get("default_quota_profile")
            or "standard"
        )
        profile = quota_profiles.get(selected_profile) if isinstance(quota_profiles.get(selected_profile), dict) else {}

        return {
            "quota_profile": selected_profile,
            "max_action_points": int(profile.get("max_action_points", ecosystem_quota.default_max_action_points)),
            "regeneration_rate": int(profile.get("regeneration_rate", ecosystem_quota.default_regeneration_rate)),
            "actions_per_minute": int(profile.get("actions_per_minute", ecosystem_quota.default_actions_per_minute)),
            "actions_per_hour": int(profile.get("actions_per_hour", ecosystem_quota.default_actions_per_hour)),
            "actions_per_day": int(profile.get("actions_per_day", ecosystem_quota.default_actions_per_day)),
            "max_concurrent_actions": int(profile.get("max_concurrent_actions", ecosystem_quota.default_max_concurrent_actions)),
            "action_type_limits": dict(profile.get("action_type_limits") or ecosystem_quota.default_action_type_limits or {}),
            "task_type_limits": dict(profile.get("task_type_limits") or ecosystem_quota.default_task_type_limits or {}),
            "mcp_rate_limits": dict(profile.get("mcp_rate_limits") or ecosystem_quota.default_mcp_rate_limits or {}),
        }
    
    def _get_or_create_agent_quota(self, agent_id: int) -> Optional[AgentQuota]:
        """Get existing quota or create with ecosystem defaults."""
        quota = self.db.query(AgentQuota).filter(
            AgentQuota.agent_id == agent_id
        ).first()
        
        if quota:
            # Safety reset: if a worker crashes mid-assessment, actions_in_progress can get stuck
            # and permanently block the agent with `Concurrency limit reached: 1/1 ...`.
            #
            # Only reset if the quota row hasn't been updated recently to avoid interfering with
            # legitimately active work.
            try:
                stale_s = int((os.getenv("AGENT_QUOTA_IN_PROGRESS_STALE_SECONDS", "300") or "300").strip())
                stale_s = max(30, min(stale_s, 3600))
                in_progress = getattr(quota, "actions_in_progress", 0) or 0
                updated_at = getattr(quota, "updated_at", None)
                if in_progress > 0 and updated_at is not None:
                    now = datetime.now(timezone.utc)
                    if updated_at.tzinfo is None:
                        updated_at = updated_at.replace(tzinfo=timezone.utc)
                    age_s = (now - updated_at).total_seconds()
                    if age_s > stale_s:
                        logger.warning(
                            "Resetting stale actions_in_progress for agent_id=%s (was %s, age_s=%.1f > %s)",
                            agent_id,
                            in_progress,
                            age_s,
                            stale_s,
                        )
                        quota.actions_in_progress = 0
                        self.db.commit()
            except Exception:
                # Never block quota retrieval due to stale reset.
                pass

            # Best-effort reconcile: if ecosystem defaults changed after this quota row was created,
            # align idle agent quota rows to the effective profile. Avoid changing operational limits
            # while a top-level action is in progress.
            try:
                agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
                if agent:
                    ecosystem_quota = self._get_or_create_ecosystem_quota(agent.ecosystem_id)
                    seed = self._resolve_agent_quota_seed(agent, ecosystem_quota)
                    in_progress = getattr(quota, "actions_in_progress", 0) or 0
                    changed = False

                    if in_progress == 0:
                        for field, seed_key in (
                            ("max_action_points", "max_action_points"),
                            ("regeneration_rate", "regeneration_rate"),
                            ("actions_per_minute", "actions_per_minute"),
                            ("actions_per_hour", "actions_per_hour"),
                            ("actions_per_day", "actions_per_day"),
                            ("max_concurrent_actions", "max_concurrent_actions"),
                        ):
                            desired_value = seed[seed_key]
                            if getattr(quota, field, None) != desired_value:
                                setattr(quota, field, desired_value)
                                changed = True

                        if quota.current_action_points > quota.max_action_points:
                            quota.current_action_points = quota.max_action_points
                            changed = True

                    for field in ("quota_profile", "action_type_limits", "task_type_limits", "mcp_rate_limits"):
                        current_value = getattr(quota, field, None)
                        desired_value = seed[field]
                        if current_value != desired_value:
                            setattr(quota, field, desired_value)
                            changed = True
                    if changed:
                        self.db.commit()
            except Exception:
                # Never block quota retrieval due to reconciliation.
                pass
            return quota
        
        # Get agent to determine ecosystem
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            logger.error(f"Agent {agent_id} not found")
            return None
        
        # Get ecosystem quota for defaults
        ecosystem_quota = self._get_or_create_ecosystem_quota(agent.ecosystem_id)
        seed = self._resolve_agent_quota_seed(agent, ecosystem_quota)
        
        # Create new agent quota with ecosystem defaults
        quota = AgentQuota(
            agent_id=agent_id,
            ecosystem_id=agent.ecosystem_id,
            action_points_enabled=True,
            current_action_points=seed["max_action_points"],
            max_action_points=seed["max_action_points"],
            regeneration_rate=seed["regeneration_rate"],
            rate_limit_enabled=True,
            actions_per_minute=seed["actions_per_minute"],
            actions_per_hour=seed["actions_per_hour"],
            actions_per_day=seed["actions_per_day"],
            max_concurrent_actions=seed["max_concurrent_actions"],
            assessment_required=True,
            operational_mode='production_controlled',
            quota_profile=seed["quota_profile"],
            action_type_limits=seed["action_type_limits"],
            task_type_limits=seed["task_type_limits"],
            mcp_rate_limits=seed["mcp_rate_limits"],
        )

        # Avoid noisy Postgres ERROR logs by using an upsert-style insert.
        # This is idempotent and concurrency-safe across multiple workers.
        try:
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            stmt = (
                pg_insert(AgentQuota)
                .values(
                    agent_id=quota.agent_id,
                    ecosystem_id=quota.ecosystem_id,
                    action_points_enabled=quota.action_points_enabled,
                    current_action_points=quota.current_action_points,
                    max_action_points=quota.max_action_points,
                    regeneration_rate=quota.regeneration_rate,
                    rate_limit_enabled=quota.rate_limit_enabled,
                    actions_per_minute=quota.actions_per_minute,
                    actions_per_hour=quota.actions_per_hour,
                    actions_per_day=quota.actions_per_day,
                    max_concurrent_actions=quota.max_concurrent_actions,
                    assessment_required=quota.assessment_required,
                    operational_mode=quota.operational_mode,
                    quota_profile=quota.quota_profile,
                    action_type_limits=quota.action_type_limits,
                    task_type_limits=quota.task_type_limits,
                    mcp_rate_limits=quota.mcp_rate_limits,
                )
                .on_conflict_do_nothing(index_elements=["agent_id"])
            )
            self.db.execute(stmt)
            self.db.commit()
        except Exception:
            try:
                self.db.rollback()
            except Exception:
                pass
            # Fallback: ORM insert + IntegrityError handling (still safe, but may log in Postgres).
            self.db.add(quota)
            try:
                self.db.commit()
            except IntegrityError:
                self.db.rollback()

        quota = self.db.query(AgentQuota).filter(AgentQuota.agent_id == agent_id).first()
        if quota:
            return quota
        raise RuntimeError(f"Failed to create quota for agent {agent_id}")

    def set_action_points_enabled(
        self,
        agent_id: int,
        enabled: bool,
        *,
        reason: Optional[str] = None,
    ) -> Optional[AgentQuota]:
        """
        Flip an agent's action-points gate on or off.

        Use this from seeders / package importers / migration scripts when
        you need an agent to skip the action-points gate from the moment
        it's created (e.g. external coding agents, system-side automation
        that has its own throttling). Until this method existed, the only
        way to disable the gate was to wait for the lazy quota row to
        appear on first action and then PUT `/api/resource-management/quotas/{id}`
        to flip it — a race condition for any seeder that immediately
        kicks off autonomous work.

        Always emits a structured audit log so the flag flip is operationally
        visible (mirrors the `quota.gate_skipped` signal logged on every
        skipped check). The log is INFO so it shows up in default log
        collection.

        Args:
            agent_id: Agent whose quota to toggle.
            enabled: True to enforce, False to skip the gate.
            reason: Free-text reason (e.g. "seed:external_actor"). Stored
                in the audit log for later analysis. None is allowed but
                discouraged.

        Returns:
            The updated AgentQuota row, or None if the agent doesn't exist
            (lazy create couldn't resolve an ecosystem).
        """
        quota = self._get_or_create_agent_quota(agent_id)
        if quota is None:
            return None

        previous = bool(quota.action_points_enabled)
        if previous == enabled:
            # No-op — still log so manual sanity checks ("did we flip it?")
            # have a record of the call, but tag as noop so log analysis
            # can distinguish.
            logger.info(
                "quota.gate_flag_unchanged agent=%s enabled=%s reason=%s",
                agent_id,
                enabled,
                reason or "<none>",
            )
            return quota

        quota.action_points_enabled = enabled
        try:
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(
                "quota.gate_flag_commit_failed agent=%s enabled=%s error=%s",
                agent_id,
                enabled,
                e,
            )
            raise

        logger.info(
            "quota.gate_flag_changed agent=%s previous=%s next=%s reason=%s",
            agent_id,
            previous,
            enabled,
            reason or "<none>",
        )
        return quota

    def _get_or_create_ecosystem_quota(self, ecosystem_id: int) -> EcosystemQuota:
        """
        Get or create ecosystem quota with ecosystem-cascaded defaults.

        IMPORTANT:
        This must align with the resource management configuration seeded into `Ecosystem.settings`
        (e.g., `settings.resource_management.quota_defaults`). Hardcoded defaults here cause
        deadlocks in autonomous workflows (e.g., "Rate limit exceeded: 10 actions/minute") even
        when the ecosystem config specifies higher limits (Admin ecosystem defaults).
        """
        ecosystem_quota = self.db.query(EcosystemQuota).filter(
            EcosystemQuota.ecosystem_id == ecosystem_id
        ).first()

        # Default fallback values (used only if config missing/malformed)
        # Fallback defaults matching "standard" quota profile.
        # Rate limits are ~2x sustainable point rate to allow bursts.
        #
        # QUOTA MATH:
        #   - 500 max points, 50 pts/hr regen = 50 1pt-actions/hr sustainable
        #   - Rate limit 100/hr = 2x sustainable (allows burst when points available)
        #   - Daily: 50 * 24 = 1200 sustainable, limit 1500 allows buffer
        #
        # See: imports/packages/platform/system/resource_management/honor_system_config.yaml
        defaults = {
            "honor_system_enabled": True,
            "validation_enabled": False,
            "validation_threshold": 10,
            "default_max_action_points": 500,       # Standard profile
            "default_regeneration_rate": 50,        # 50 pts/hr
            "default_actions_per_minute": 30,       # Burst: 30/min
            "default_actions_per_hour": 100,        # 2x sustainable rate
            "default_actions_per_day": 1500,        # Full day + buffer
            # Concurrency=1 is safe but can deadlock autonomous workflows if anything reserves a slot and crashes.
            # Keep a modest fallback >1 so dev resets don't become unusable when settings fail to load.
            "default_max_concurrent_actions": 2,
            "default_quota_profile": "standard",
            "default_action_type_limits": {},
            "default_task_type_limits": {},
            "default_mcp_rate_limits": {},
        }

        # Load resource management config from ecosystem settings with admin cascade
        try:
            rm_config = self._get_effective_resource_management_config(ecosystem_id)
            honor = rm_config.get("honor_system") if isinstance(rm_config.get("honor_system"), dict) else {}
            quota_defaults = rm_config.get("quota_defaults") if isinstance(rm_config.get("quota_defaults"), dict) else {}
            quota_profiles = rm_config.get("quota_profiles") if isinstance(rm_config.get("quota_profiles"), dict) else {}
            autonomy = rm_config.get("autonomy") if isinstance(rm_config.get("autonomy"), dict) else {}
            raw_rm_config = {}
            try:
                ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if ecosystem and isinstance(ecosystem.settings, dict):
                    raw_rm_config = ecosystem.settings.get("resource_management") or {}
                    if not isinstance(raw_rm_config, dict):
                        raw_rm_config = {}
            except Exception:
                raw_rm_config = {}
            raw_quota_defaults = raw_rm_config.get("quota_defaults") if isinstance(raw_rm_config.get("quota_defaults"), dict) else {}

            defaults["honor_system_enabled"] = bool(honor.get("enabled", defaults["honor_system_enabled"]))
            defaults["validation_enabled"] = bool(honor.get("validation_enabled", defaults["validation_enabled"]))
            try:
                defaults["validation_threshold"] = int(honor.get("validation_threshold", defaults["validation_threshold"]))
            except Exception:
                pass

            selected_profile = (
                raw_quota_defaults.get("default_quota_profile")
                or raw_rm_config.get("quota_profile")
                or autonomy.get("default_quota_profile")
                or quota_defaults.get("default_quota_profile")
                or rm_config.get("quota_profile")
                or defaults["default_quota_profile"]
            )
            profile = quota_profiles.get(selected_profile) if isinstance(quota_profiles.get(selected_profile), dict) else {}

            # Precedence (most-general -> most-specific):
            #   hardcoded fallback  <  named profile  <  ecosystem quota_defaults
            #
            # Apply the named profile FIRST (it's the broad starting point
            # selected by `quota_profile: standard`), then let any explicit
            # per-ecosystem overrides in `quota_defaults` win.
            #
            # Previously this order was reversed — explicit `quota_defaults`
            # values were applied first and then silently clobbered by the
            # `standard` profile's defaults (e.g. athenaeum's
            # `default_max_concurrent_actions: 2` got rewritten to `1` by
            # the standard profile's `max_concurrent_actions: 1`, which
            # caused agents to deadlock on "Concurrency limit reached: 1/1
            # actions in progress").
            profile_to_default_key = {
                "max_action_points": "default_max_action_points",
                "regeneration_rate": "default_regeneration_rate",
                "actions_per_minute": "default_actions_per_minute",
                "actions_per_hour": "default_actions_per_hour",
                "actions_per_day": "default_actions_per_day",
                "max_concurrent_actions": "default_max_concurrent_actions",
            }
            for profile_key, default_key in profile_to_default_key.items():
                if profile.get(profile_key) is not None:
                    try:
                        defaults[default_key] = int(profile.get(profile_key))
                    except Exception:
                        pass

            for key in [
                "default_max_action_points",
                "default_regeneration_rate",
                "default_actions_per_minute",
                "default_actions_per_hour",
                "default_actions_per_day",
                "default_max_concurrent_actions",
            ]:
                if key in quota_defaults and quota_defaults.get(key) is not None:
                    try:
                        defaults[key] = int(quota_defaults.get(key))
                    except Exception:
                        pass

            defaults["default_quota_profile"] = selected_profile
            defaults["default_action_type_limits"] = dict(quota_defaults.get("default_action_type_limits") or profile.get("action_type_limits") or {})
            defaults["default_task_type_limits"] = dict(quota_defaults.get("default_task_type_limits") or profile.get("task_type_limits") or {})
            defaults["default_mcp_rate_limits"] = dict(quota_defaults.get("default_mcp_rate_limits") or profile.get("mcp_rate_limits") or {})
        except Exception as e:
            logger.warning("Failed to load resource management defaults for ecosystem %s: %s", ecosystem_id, e)

        # If a row already exists, reconcile it to the latest effective defaults (best-effort).
        # This prevents stale rows created under fallback values from persisting forever across merges/resets.
        if ecosystem_quota:
            try:
                changed = False
                for field, value in [
                    ("honor_system_enabled", defaults["honor_system_enabled"]),
                    ("validation_enabled", defaults["validation_enabled"]),
                    ("validation_threshold", defaults["validation_threshold"]),
                    ("default_max_action_points", defaults["default_max_action_points"]),
                    ("default_regeneration_rate", defaults["default_regeneration_rate"]),
                    ("default_actions_per_minute", defaults["default_actions_per_minute"]),
                    ("default_actions_per_hour", defaults["default_actions_per_hour"]),
                    ("default_actions_per_day", defaults["default_actions_per_day"]),
                    ("default_max_concurrent_actions", defaults["default_max_concurrent_actions"]),
                    ("default_quota_profile", defaults["default_quota_profile"]),
                    ("default_action_type_limits", defaults["default_action_type_limits"]),
                    ("default_task_type_limits", defaults["default_task_type_limits"]),
                    ("default_mcp_rate_limits", defaults["default_mcp_rate_limits"]),
                ]:
                    if getattr(ecosystem_quota, field, None) != value:
                        setattr(ecosystem_quota, field, value)
                        changed = True
                if changed:
                    self.db.commit()
                    logger.info("Reconciled ecosystem quota defaults for ecosystem %s", ecosystem_id)
            except Exception:
                self.db.rollback()
            return ecosystem_quota

        ecosystem_quota = EcosystemQuota(
            ecosystem_id=ecosystem_id,
            honor_system_enabled=defaults["honor_system_enabled"],
            validation_enabled=defaults["validation_enabled"],
            validation_threshold=defaults["validation_threshold"],
            default_max_action_points=defaults["default_max_action_points"],
            default_regeneration_rate=defaults["default_regeneration_rate"],
            default_actions_per_minute=defaults["default_actions_per_minute"],
            default_actions_per_hour=defaults["default_actions_per_hour"],
            default_actions_per_day=defaults["default_actions_per_day"],
            default_max_concurrent_actions=defaults["default_max_concurrent_actions"],
            default_quota_profile=defaults["default_quota_profile"],
            default_action_type_limits=defaults["default_action_type_limits"],
            default_task_type_limits=defaults["default_task_type_limits"],
            default_mcp_rate_limits=defaults["default_mcp_rate_limits"],
        )

        # Avoid noisy Postgres ERROR logs by using an upsert-style insert.
        # This is idempotent and concurrency-safe across multiple workers.
        try:
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            stmt = (
                pg_insert(EcosystemQuota)
                .values(
                    ecosystem_id=ecosystem_quota.ecosystem_id,
                    honor_system_enabled=ecosystem_quota.honor_system_enabled,
                    validation_enabled=ecosystem_quota.validation_enabled,
                    validation_threshold=ecosystem_quota.validation_threshold,
                    default_max_action_points=ecosystem_quota.default_max_action_points,
                    default_regeneration_rate=ecosystem_quota.default_regeneration_rate,
                    default_actions_per_minute=ecosystem_quota.default_actions_per_minute,
                    default_actions_per_hour=ecosystem_quota.default_actions_per_hour,
                    default_actions_per_day=ecosystem_quota.default_actions_per_day,
                    default_max_concurrent_actions=ecosystem_quota.default_max_concurrent_actions,
                    default_quota_profile=ecosystem_quota.default_quota_profile,
                    default_action_type_limits=ecosystem_quota.default_action_type_limits,
                    default_task_type_limits=ecosystem_quota.default_task_type_limits,
                    default_mcp_rate_limits=ecosystem_quota.default_mcp_rate_limits,
                )
                .on_conflict_do_nothing(index_elements=["ecosystem_id"])
            )
            self.db.execute(stmt)
            self.db.commit()
        except Exception:
            try:
                self.db.rollback()
            except Exception:
                pass
            # Fallback: ORM insert + IntegrityError handling (still safe, but may log in Postgres).
            self.db.add(ecosystem_quota)
            try:
                self.db.commit()
            except IntegrityError:
                self.db.rollback()

        ecosystem_quota = self.db.query(EcosystemQuota).filter(EcosystemQuota.ecosystem_id == ecosystem_id).first()
        if not ecosystem_quota:
            raise RuntimeError(f"Failed to create ecosystem quota for ecosystem {ecosystem_id}")

        logger.info("Ensured ecosystem quota exists for ecosystem %s", ecosystem_id)
        return ecosystem_quota
    
    def _regenerate_action_points(self, quota: AgentQuota) -> None:
        """Regenerate action points based on time elapsed."""
        if not quota.action_points_enabled:
            return
        
        now = datetime.now(timezone.utc)
        time_since_regen = (now - quota.last_regeneration).total_seconds()
        hours_elapsed = time_since_regen / 3600
        
        if hours_elapsed >= 1.0:
            # Regenerate points
            points_to_add = int(hours_elapsed * quota.regeneration_rate)
            quota.current_action_points = min(
                quota.current_action_points + points_to_add,
                quota.max_action_points
            )
            quota.last_regeneration = now
            
            # Clear exhaustion flag if points regenerated
            if quota.current_action_points > 0 and quota.quota_exhausted:
                quota.quota_exhausted = False
                quota.quota_exhausted_reason = None
            
            self.db.commit()
            
            logger.info(f"Regenerated {points_to_add} action points for agent {quota.agent_id}")
    
    def _calculate_next_regeneration_time(self, quota: AgentQuota) -> Optional[datetime]:
        """Calculate when the next action point regeneration will occur."""
        if not quota.action_points_enabled or quota.regeneration_rate <= 0:
            return None
        
        if not quota.last_regeneration:
            return None
        
        # Regeneration happens every hour
        next_regen = quota.last_regeneration + timedelta(hours=1)
        return next_regen
    
    def _time_until_next_regeneration(self, quota: AgentQuota) -> int:
        """Calculate seconds until next action point regeneration."""
        if not quota.action_points_enabled or quota.regeneration_rate <= 0:
            return 0
        
        next_regen = self._calculate_next_regeneration_time(quota)
        if not next_regen:
            return 3600  # Default to 1 hour
        
        now = datetime.now(timezone.utc)
        time_diff = (next_regen - now).total_seconds()
        return max(0, int(time_diff))
    
    # ============================================================================
    # Rate Limiting
    # ============================================================================
    
    def _check_rate_limits(self, quota: AgentQuota, limits: Optional[Dict[str, int]] = None) -> ActionResult:
        """Check if agent has exceeded rate limits."""
        resolved = limits or self._resolve_effective_limits(quota, "scheduled_task", {})
        # Check per-minute limit
        if resolved["actions_per_minute"] and quota.actions_last_minute >= resolved["actions_per_minute"]:
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {resolved['actions_per_minute']} actions/minute",
                retry_after=60
            )
        
        # Check per-hour limit
        if resolved["actions_per_hour"] and quota.actions_last_hour >= resolved["actions_per_hour"]:
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {resolved['actions_per_hour']} actions/hour",
                retry_after=3600
            )
        
        # Check per-day limit
        if resolved["actions_per_day"] and quota.actions_today >= resolved["actions_per_day"]:
            return ActionResult(
                allowed=False,
                reason=f"Rate limit exceeded: {resolved['actions_per_day']} actions/day",
                retry_after=self._time_until_midnight()
            )
        
        return ActionResult(allowed=True)
    
    def record_exempt_action(
        self,
        agent_id: int,
        action_type: str,
        context: Optional[Dict[str, Any]] = None,
        exempt_reason: Optional[str] = None,
    ) -> None:
        """
        Record an action that bypassed quota blocking via an exemption.

        Bumps the per-agent DB rate-limit counters (`actions_last_minute`,
        `actions_last_hour`, `actions_today`, `last_action_timestamp`) so
        exempt agents' activity still shows up in dashboards and per-agent
        stats. Does NOT touch action points — exempt actions don't consume
        the finite quota. Does NOT touch Redis rate-limit keys either,
        since those exist to drive blocking and exempt means "no blocking".

        Call this from sites that detect an exemption upstream of
        `check_action_allowed` and short-circuit to "allowed". Without
        it, a system agent doing 50 scheduled-task turns in an hour
        renders as "0 actions today" on the dashboard, which is wrong
        — the policy is "exempt = no limiting", not "exempt = invisible".

        Bookkeeping failures here are logged but never raised — the
        action has already been let through; the worst case is one
        missing dashboard tick.

        Args:
            agent_id: Agent that just performed the (exempt) action.
            action_type: For audit log tagging.
            context: For audit log tagging.
            exempt_reason: Reason string from the cost service
                (e.g. "user_conversation", "zero_cost_system_tool").
        """
        try:
            quota = self._get_or_create_agent_quota(agent_id)
            if quota is None:
                return
            self._increment_rate_counters(quota)
            logger.debug(
                "quota.exempt_action_counted agent=%s action_type=%s reason=%s",
                agent_id,
                action_type,
                exempt_reason or "<unspecified>",
            )
        except Exception as e:
            logger.warning(
                "quota.exempt_action_count_failed agent=%s action_type=%s error=%s",
                agent_id,
                action_type,
                e,
            )

    def _increment_rate_counters(self, quota: AgentQuota) -> None:
        """Increment rate limit counters after an action."""
        now = datetime.now(timezone.utc)
        
        # Reset counters if needed
        if quota.last_action_timestamp:
            time_since_last = (now - quota.last_action_timestamp).total_seconds()
            
            # Reset minute counter
            if time_since_last >= 60:
                quota.actions_last_minute = 0
            
            # Reset hour counter
            if time_since_last >= 3600:
                quota.actions_last_hour = 0
        
        # Reset daily counter if new day
        if quota.daily_reset_time and now.date() > quota.daily_reset_time.date():
            quota.actions_today = 0
            quota.daily_reset_time = now
        elif not quota.daily_reset_time:
            quota.daily_reset_time = now
        
        # Increment counters
        quota.actions_last_minute += 1
        quota.actions_last_hour += 1
        quota.actions_today += 1
        quota.last_action_timestamp = now
        
        self.db.commit()
    
    # ============================================================================
    # Utilities
    # ============================================================================
    
    def _time_until_next_regeneration(self, quota: AgentQuota) -> int:
        """Calculate seconds until next action point regeneration."""
        now = datetime.now(timezone.utc)
        time_since_regen = (now - quota.last_regeneration).total_seconds()
        time_until_next = 3600 - (time_since_regen % 3600)
        return int(time_until_next)
    
    def _time_until_midnight(self) -> int:
        """Calculate seconds until midnight UTC."""
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return int((midnight - now).total_seconds())
    
    def _update_ecosystem_totals(self, ecosystem_id: int, points_deducted: int) -> None:
        """Update ecosystem-wide action totals."""
        ecosystem_quota = self.db.query(EcosystemQuota).filter(
            EcosystemQuota.ecosystem_id == ecosystem_id
        ).first()
        
        if ecosystem_quota:
            ecosystem_quota.actions_today_total += 1
            self.db.commit()
    
    # ============================================================================
    # Pattern Detection
    # ============================================================================
    
    def check_cost_patterns(
        self,
        agent_id: int,
        lookback_days: int = 7
    ) -> Tuple[bool, list]:
        """
        Check for suspicious cost assessment patterns.
        
        Returns:
            (anomalies_detected: bool, flagged_patterns: list)
        """
        lookback_date = datetime.now(timezone.utc) - timedelta(days=lookback_days)
        
        # Get recent assessments
        assessments = self.db.query(ActionCostAssessment).filter(
            and_(
                ActionCostAssessment.agent_id == agent_id,
                ActionCostAssessment.timestamp >= lookback_date
            )
        ).all()
        
        if len(assessments) < 10:
            # Not enough data
            return (False, [])
        
        flagged_patterns = []
        
        # Check average cost
        avg_cost = sum(a.self_assessed_cost for a in assessments) / len(assessments)
        if avg_cost < 1.5:
            flagged_patterns.append({
                "pattern": "consistently_low_costs",
                "severity": "medium",
                "details": f"Average self-assessed cost: {avg_cost:.2f} points"
            })
        
        # Check for zero-cost streaks
        zero_cost_streak = 0
        max_zero_streak = 0
        for assessment in assessments:
            if assessment.self_assessed_cost == 0:
                zero_cost_streak += 1
                max_zero_streak = max(max_zero_streak, zero_cost_streak)
            else:
                zero_cost_streak = 0
        
        if max_zero_streak >= 10:
            flagged_patterns.append({
                "pattern": "zero_cost_streak",
                "severity": "high",
                "details": f"Reported 0 cost for {max_zero_streak} consecutive actions"
            })
        
        # Check for very high costs
        high_cost_count = sum(1 for a in assessments if a.self_assessed_cost > 50)
        if high_cost_count > len(assessments) * 0.2:
            flagged_patterns.append({
                "pattern": "frequent_high_costs",
                "severity": "low",
                "details": f"{high_cost_count} actions with cost > 50 points"
            })
        
        return (len(flagged_patterns) > 0, flagged_patterns)
