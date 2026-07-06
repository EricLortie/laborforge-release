"""
Action Cost Service

Centralized service for looking up action point costs with cascading configuration.
Costs are loaded from ecosystem settings -> admin ecosystem -> defaults.

Usage:
    from modules.resource_management.action_costs import ActionCostService, get_action_cost_service
    
    # Get singleton instance
    cost_service = get_action_cost_service()
    
    # Get cost for an action
    cost = cost_service.get_action_cost(ecosystem_id, "tool_call", tool_name="generate_image")
    
    # Check if action is exempt
    is_exempt = cost_service.is_action_exempt(ecosystem_id, "tool_call", context={"user_initiated": True})
"""

import logging
import math
from typing import Dict, Any, Optional
from dataclasses import dataclass
from enum import Enum
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.cascading_config import CascadingConfigManager

logger = logging.getLogger(__name__)

# Token / USD → action-point conversion rates for the last-resort fallback path.
# Used by `resolve_cost_with_fallback()` when no entry exists in the
# action-cost table or tool-cost table. Calibrated so the cheapest LLM turn
# (~500 tokens) still costs at least 1 point and an expensive turn
# (~20,000 tokens) costs ~20 points — broadly in line with the
# action-type defaults (`mcp_call: 3`, `scheduled_task: 5`).
TOKENS_PER_ACTION_POINT = 1000
USD_PER_ACTION_POINT = 0.01  # 1 point per cent — keeps a $1 call at 100 points


class ActionType(Enum):
    """Standard action types that consume action points."""
    MESSAGE = "message"
    TOOL_CALL = "tool_call"
    MCP_CALL = "mcp_call"
    SCHEDULED_TASK = "scheduled_task"
    WORKFLOW_NODE = "workflow_node"
    SOCIAL_POST = "social_post"
    SOCIAL_COMMENT = "social_comment"
    SOCIAL_REACTION = "social_reaction"
    SOCIAL_ROOM_JOIN = "social_room_join"
    AGENT_TO_AGENT = "agent_to_agent"


@dataclass
class ActionCostResult:
    """Result of cost lookup."""
    cost: int
    action_type: str
    tool_name: Optional[str] = None
    is_override: bool = False  # True if using tool-specific override
    source: str = "defaults"  # 'ecosystem', 'admin', or 'defaults'
    exempt: bool = False
    exempt_reason: Optional[str] = None


# Default action costs (matches ResourceManagementConfig defaults)
DEFAULT_ACTION_COSTS = {
    "message": 1,
    "tool_call": 2,
    "mcp_call": 3,
    "scheduled_task": 5,
    "workflow_node": 1,
    "social_post": 3,
    "social_comment": 2,
    "social_reaction": 1,
    "social_room_join": 1,
    "agent_to_agent": 3,  # Inter-agent messaging (outreach, collaboration)
}

# Default per-tool cost overrides for expensive operations.
#
# Naming convention: keys are the literal `name=` strings from the
# `@mcp_tool(name=...)` decorator on each tool. Adding an entry here only
# has effect if a tool with that exact name exists somewhere in
# `modules/mcp_servers/`. Greppable by `grep -rn 'name="<key>"' modules/mcp_servers/`.
DEFAULT_TOOL_COSTS = {
    # --- Generative / external-provider tools (placeholder costs;
    # these names need to match the actual MCP tool names when those
    # capabilities are wired. Keeping them in the table preserves the
    # cost model for when they land.) ---
    "generate_image": 15,
    "generate_video": 25,
    "send_email": 10,
    "execute_code": 20,

    # --- Memory writes (real tools in mcp_servers/memory/server.py).
    # Writes embed text via the LLM provider — slightly above the
    # default `mcp_call: 3` to reflect the embedding round-trip cost. ---
    "save_agent_memory": 4,
    "save_institutional_knowledge": 5,
    "update_agent_memory": 4,   # re-embeds
    "add_research_note": 4,     # writes + embedding
    "mark_memory_contradiction": 3,  # metadata-only, default cost is fine
    "verify_memory": 3,         # metadata-only
    "delete_agent_memory": 2,   # delete is cheap

    # --- Federation tools (real tools in mcp_servers/federation/server.py).
    # `invoke_remote_agent` runs a full LLM turn on a remote instance —
    # that's a much larger external cost than a local mcp_call. ---
    "invoke_remote_agent": 8,
    "federated_search": 5,      # fan-out to peers
    "search_remote_agents": 4,
    # Local-cache federation ops stay at default 3 (list_federated_peers,
    # get_peer_info, refresh_peer_cache, get_cache_stats, get_invocation_trace).

    # --- Internal system housekeeping tools (0 cost). Used by Summarizer
    # and other system agents for platform operations. The 0 here is an
    # intentional exemption — `ActionCostResult.exempt=True` is set on
    # the lookup, so the cost service caller knows to skip the deduction
    # entirely instead of charging 0. ---
    "create_summary": 0,
    "get_summary": 0,
    "list_summaries": 0,
    "upsert_conversation_summarization_status": 0,
    "upsert_conversation_summary_update_artifact": 0,
    "upsert_seo_metadata": 0,
    "notify_ecosystem_admin": 0,
}

# Default exemption settings
# System agents doing scheduled platform tasks should not be rate limited
DEFAULT_EXEMPTIONS = {
    "user_conversations": True,
    "explicit_user_requests": True,
    "platform_agent_responses": True,   # System agents bypass action cost limits
    "scheduled_tasks": True,           # Scheduled tasks bypass action cost limits
    "agent_to_agent": False,
    # Platform load: while Redis seeding gate is active, workflow/scheduled LLM
    # work is infrastructure bootstrap — do not burn down action points.
    "during_seeding": True,
    # Short window after seed completes: same for workflow-scoped runs only.
    "warmup_workflow_runs": True,
}


class ActionCostService:
    """
    Service for looking up action point costs.
    
    Implements cascading configuration:
    1. Ecosystem-specific settings
    2. Admin ecosystem settings (id=1)
    3. Hardcoded defaults
    
    Caches configurations to avoid repeated database lookups.
    """
    
    def __init__(self):
        self._config_cache: Dict[int, Dict[str, Any]] = {}
        self._cache_ttl = 300  # 5 minutes
        self._cache_timestamps: Dict[int, float] = {}
    
    def _get_config(self, ecosystem_id: int, db: Optional[Session] = None) -> Dict[str, Any]:
        """
        Get resource management config for ecosystem with caching.
        
        Returns merged config dict with action_costs, tool_costs, exemptions.
        """
        import time
        
        # Check cache
        now = time.time()
        if ecosystem_id in self._config_cache:
            if now - self._cache_timestamps.get(ecosystem_id, 0) < self._cache_ttl:
                return self._config_cache[ecosystem_id]
        
        # Create session if not provided
        close_session = False
        if db is None:
            db = SessionLocal()
            close_session = True
        
        try:
            config = self._load_config_from_db(ecosystem_id, db)
            self._config_cache[ecosystem_id] = config
            self._cache_timestamps[ecosystem_id] = now
            return config
        finally:
            if close_session:
                db.close()
    
    def _load_config_from_db(self, ecosystem_id: int, db: Session) -> Dict[str, Any]:
        """Load config from database with cascading fallback."""
        result = {
            "enabled": True,
            "action_costs": DEFAULT_ACTION_COSTS.copy(),
            "tool_costs": DEFAULT_TOOL_COSTS.copy(),
            "exemptions": DEFAULT_EXEMPTIONS.copy(),
            "exempt_workflows": [
                "conversation-analysis",
                "memory-consolidation",
                "document-summarization",
                "activity-report",
            ],
            "quota_profile": "standard",
            "quota_profiles": {},
            "autonomy": {},
            "source": "defaults",
        }

        try:
            config_manager = CascadingConfigManager(db)
            rm_config, source, _ = config_manager.get_resource_management_config(ecosystem_id)
            if isinstance(rm_config, dict):
                result = self._merge_config(result, rm_config)
                result["source"] = source
        except Exception as e:
            logger.warning("Failed to load cascading resource config for ecosystem %s: %s", ecosystem_id, e)

        return result
    
    def _merge_config(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """Merge override config into base config."""
        result = base.copy()
        
        if "enabled" in override:
            result["enabled"] = override["enabled"]
        
        if "action_costs" in override:
            result["action_costs"] = {**base["action_costs"], **override["action_costs"]}
        
        if "tool_costs" in override:
            result["tool_costs"] = {**base["tool_costs"], **override["tool_costs"]}
        
        if "exemptions" in override:
            result["exemptions"] = {**base["exemptions"], **override["exemptions"]}
        
        if "exempt_workflows" in override:
            result["exempt_workflows"] = override["exempt_workflows"]

        if "quota_profile" in override:
            result["quota_profile"] = override["quota_profile"]

        if "quota_profiles" in override and isinstance(override["quota_profiles"], dict):
            result["quota_profiles"] = {**base.get("quota_profiles", {}), **override["quota_profiles"]}

        if "autonomy" in override and isinstance(override["autonomy"], dict):
            result["autonomy"] = {**base.get("autonomy", {}), **override["autonomy"]}
        
        return result
    
    def get_action_cost(
        self,
        ecosystem_id: int,
        action_type: str,
        tool_name: Optional[str] = None,
        db: Optional[Session] = None
    ) -> ActionCostResult:
        """
        Get the action point cost for an action.
        
        Args:
            ecosystem_id: Ecosystem ID
            action_type: Type of action (message, tool_call, mcp_call, etc.)
            tool_name: Optional tool name for tool-specific overrides
            db: Optional database session
            
        Returns:
            ActionCostResult with cost and metadata
        """
        config = self._get_config(ecosystem_id, db)
        
        # Check if resource management is enabled
        if not config.get("enabled", True):
            return ActionCostResult(
                cost=0,
                action_type=action_type,
                tool_name=tool_name,
                exempt=True,
                exempt_reason="resource_management_disabled",
                source=config["source"]
            )
        
        # Check for tool-specific override first
        if tool_name and tool_name in config.get("tool_costs", {}):
            tool_cost = config["tool_costs"][tool_name]
            # Zero-cost tools (system housekeeping) are effectively exempt
            is_exempt = tool_cost == 0
            return ActionCostResult(
                cost=tool_cost,
                action_type=action_type,
                tool_name=tool_name,
                is_override=True,
                source=config["source"],
                exempt=is_exempt,
                exempt_reason="zero_cost_system_tool" if is_exempt else None
            )
        
        # Get base cost for action type
        action_costs = config.get("action_costs", DEFAULT_ACTION_COSTS)
        cost = action_costs.get(action_type, 1)  # Default to 1 if unknown
        
        return ActionCostResult(
            cost=cost,
            action_type=action_type,
            tool_name=tool_name,
            source=config["source"]
        )
    
    def is_action_exempt(
        self,
        ecosystem_id: int,
        action_type: str,
        context: Optional[Dict[str, Any]] = None,
        db: Optional[Session] = None
    ) -> tuple[bool, Optional[str]]:
        """
        Check if an action is exempt from quota enforcement.
        
        Args:
            ecosystem_id: Ecosystem ID
            action_type: Type of action
            context: Context dict with keys like:
                - user_initiated: bool (direct user conversation)
                - explicit_user_request: bool (user asked for tool use)
                - agent_to_agent: bool (inter-agent conversation)
                - scheduled_task: bool (autonomous task)
                - workflow_slug: str (workflow being executed)
                
        Returns:
            Tuple of (is_exempt, reason)
        """
        config = self._get_config(ecosystem_id, db)
        context = context or {}
        
        # Check if resource management is disabled
        if not config.get("enabled", True):
            return True, "resource_management_disabled"
        
        exemptions = config.get("exemptions", DEFAULT_EXEMPTIONS)
        
        # User-initiated conversations
        if context.get("user_initiated") and exemptions.get("user_conversations", True):
            return True, "user_conversation"
        
        # Explicit user requests (e.g., "generate an image for me")
        if context.get("explicit_user_request") and exemptions.get("explicit_user_requests", True):
            return True, "explicit_user_request"
        
        # System agent responses
        if context.get("platform_agent_response") and exemptions.get("platform_agent_responses", False):
            return True, "platform_agent_response"
        
        # Scheduled tasks
        if context.get("scheduled_task") and exemptions.get("scheduled_tasks", False):
            return True, "scheduled_task"

        # Seeding gate (Redis): workflows and scheduler tasks are part of bootstrap
        if context.get("seeding_in_progress") and exemptions.get("during_seeding", True):
            if context.get("workflow_execution_id") or context.get("scheduled_task"):
                return True, "seeding_gate_platform_load"

        # Post-seed warmup: only workflow executions (avoids exempting interactive chat)
        if (
            context.get("warmup_in_progress")
            and exemptions.get("warmup_workflow_runs", True)
            and context.get("workflow_execution_id")
        ):
            return True, "post_seed_warmup_workflow"
        
        # Agent-to-agent conversations
        if context.get("agent_to_agent") and exemptions.get("agent_to_agent", False):
            return True, "agent_to_agent"
        
        # Exempt workflows
        workflow_slug = context.get("workflow_slug")
        if workflow_slug and workflow_slug in config.get("exempt_workflows", []):
            return True, f"exempt_workflow:{workflow_slug}"
        
        return False, None
    
    def resolve_cost_with_fallback(
        self,
        ecosystem_id: int,
        action_type: str,
        tool_name: Optional[str] = None,
        *,
        estimated_tokens: Optional[int] = None,
        estimated_cost_usd: Optional[float] = None,
        context: Optional[Dict[str, Any]] = None,
        db: Optional[Session] = None,
    ) -> ActionCostResult:
        """
        Resolve a cost with cascading fallback. The "doesn't shit out 0s" path.

        Order of resolution:
          1. Exemption check — if exempt, returns `cost=0, exempt=True`. The
             caller MUST honor `exempt` and skip the deduction.
          2. Tool-specific override (configured per-ecosystem with admin
             cascade). Caller-passed `tool_name` is looked up first.
          3. Action-type default (also configured + cascaded). Returns the
             standard `mcp_call: 3` / `social_post: 3` / etc.
          4. Token fallback: `max(1, ceil(estimated_tokens / TOKENS_PER_ACTION_POINT))`
             — for LLM completions and other measurable-but-uncategorized
             work where we have a token count but the action type isn't in
             the table.
          5. USD fallback: `max(1, ceil(estimated_cost_usd / USD_PER_ACTION_POINT))`
             — last resort when we have a dollar figure but no tokens. Used
             by image / video / audio generation paths where the only
             concrete measurement is provider cost.
          6. Hardcoded 1 — universal floor when nothing else has signal.

        Invariant: when `exempt=False`, `cost >= 1`. The action point system
        never silently charges 0 for a real action.

        Args:
            ecosystem_id: Tenant the action runs in.
            action_type: Required for exemption check + table lookup. Use
                a known action type from `ActionType` enum, or invent a new
                one (it'll cascade through to the token/USD fallback).
            tool_name: Optional tool identifier for per-tool overrides.
            estimated_tokens: Token count if known (LLM responses).
            estimated_cost_usd: Dollar cost if known (image gen, provider
                quotes).
            context: Passed to the exemption check (e.g. user_initiated).
            db: Optional session for cascading-config reads.

        Returns:
            ActionCostResult. Inspect `.exempt` before using `.cost`.
        """
        # Step 1: exemption check — early return with cost=0 + exempt=True
        is_exempt, exempt_reason = self.is_action_exempt(
            ecosystem_id, action_type, context, db
        )
        if is_exempt:
            return ActionCostResult(
                cost=0,
                action_type=action_type,
                tool_name=tool_name,
                exempt=True,
                exempt_reason=exempt_reason,
                source=self._get_config(ecosystem_id, db)["source"],
            )

        config = self._get_config(ecosystem_id, db)

        # Step 2: tool-specific override (may be 0 for system housekeeping tools,
        # which is a separate intentional exemption — propagate as-is)
        if tool_name and tool_name in config.get("tool_costs", {}):
            tool_cost = config["tool_costs"][tool_name]
            is_zero_cost_system = tool_cost == 0
            return ActionCostResult(
                cost=max(0, int(tool_cost)) if is_zero_cost_system else max(1, int(tool_cost)),
                action_type=action_type,
                tool_name=tool_name,
                is_override=True,
                exempt=is_zero_cost_system,
                exempt_reason="zero_cost_system_tool" if is_zero_cost_system else None,
                source=config["source"],
            )

        # Step 3: action-type table
        action_costs = config.get("action_costs", DEFAULT_ACTION_COSTS)
        if action_type in action_costs:
            return ActionCostResult(
                cost=max(1, int(action_costs[action_type])),
                action_type=action_type,
                tool_name=tool_name,
                source=config["source"],
            )

        # Step 4: token fallback
        if estimated_tokens is not None and estimated_tokens > 0:
            token_cost = max(1, math.ceil(estimated_tokens / TOKENS_PER_ACTION_POINT))
            logger.info(
                "action_cost.resolved_via_token_fallback ecosystem=%s action_type=%s tokens=%s cost=%s",
                ecosystem_id,
                action_type,
                estimated_tokens,
                token_cost,
            )
            return ActionCostResult(
                cost=token_cost,
                action_type=action_type,
                tool_name=tool_name,
                source=f"{config['source']}+token_fallback",
            )

        # Step 5: USD fallback
        if estimated_cost_usd is not None and estimated_cost_usd > 0:
            usd_cost = max(1, math.ceil(estimated_cost_usd / USD_PER_ACTION_POINT))
            logger.info(
                "action_cost.resolved_via_usd_fallback ecosystem=%s action_type=%s usd=%.4f cost=%s",
                ecosystem_id,
                action_type,
                estimated_cost_usd,
                usd_cost,
            )
            return ActionCostResult(
                cost=usd_cost,
                action_type=action_type,
                tool_name=tool_name,
                source=f"{config['source']}+usd_fallback",
            )

        # Step 6: hardcoded floor
        logger.warning(
            "action_cost.fell_through_to_floor ecosystem=%s action_type=%s tool=%s — "
            "no entry in action_costs / tool_costs and no token/USD signal. "
            "Charging 1 point. Add this action to the cost table.",
            ecosystem_id,
            action_type,
            tool_name,
        )
        return ActionCostResult(
            cost=1,
            action_type=action_type,
            tool_name=tool_name,
            source=f"{config['source']}+hardcoded_floor",
        )

    def get_cost_with_exemption_check(
        self,
        ecosystem_id: int,
        action_type: str,
        tool_name: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        db: Optional[Session] = None
    ) -> ActionCostResult:
        """
        Get action cost with exemption check combined.
        
        Convenience method that checks exemption first, then returns cost.
        If exempt, returns cost=0 with exempt=True.
        """
        # Check exemption first
        is_exempt, exempt_reason = self.is_action_exempt(ecosystem_id, action_type, context, db)
        
        if is_exempt:
            return ActionCostResult(
                cost=0,
                action_type=action_type,
                tool_name=tool_name,
                exempt=True,
                exempt_reason=exempt_reason,
                source=self._get_config(ecosystem_id, db)["source"]
            )
        
        # Get actual cost
        return self.get_action_cost(ecosystem_id, action_type, tool_name, db)
    
    def invalidate_cache(self, ecosystem_id: Optional[int] = None):
        """
        Invalidate cached configuration.
        
        Args:
            ecosystem_id: If provided, only invalidate that ecosystem's cache.
                         If None, invalidate all caches.
        """
        if ecosystem_id is not None:
            self._config_cache.pop(ecosystem_id, None)
            self._cache_timestamps.pop(ecosystem_id, None)
        else:
            self._config_cache.clear()
            self._cache_timestamps.clear()
    
    def is_enabled(self, ecosystem_id: int, db: Optional[Session] = None) -> bool:
        """Check if resource management is enabled for ecosystem."""
        config = self._get_config(ecosystem_id, db)
        return config.get("enabled", True)


# Singleton instance
_action_cost_service: Optional[ActionCostService] = None


def get_action_cost_service() -> ActionCostService:
    """Get singleton ActionCostService instance."""
    global _action_cost_service
    if _action_cost_service is None:
        _action_cost_service = ActionCostService()
    return _action_cost_service


# Convenience functions for common operations
def get_action_cost(
    ecosystem_id: int,
    action_type: str,
    tool_name: Optional[str] = None,
    db: Optional[Session] = None
) -> int:
    """
    Quick function to get action cost.
    
    Returns just the cost integer for simple use cases.
    """
    service = get_action_cost_service()
    result = service.get_action_cost(ecosystem_id, action_type, tool_name, db)
    return result.cost


def is_action_exempt(
    ecosystem_id: int,
    action_type: str,
    context: Optional[Dict[str, Any]] = None,
    db: Optional[Session] = None
) -> bool:
    """
    Quick function to check if action is exempt.

    Returns just the boolean for simple use cases.
    """
    service = get_action_cost_service()
    is_exempt, _ = service.is_action_exempt(ecosystem_id, action_type, context, db)
    return is_exempt


def resolve_cost_with_fallback(
    ecosystem_id: int,
    action_type: str,
    tool_name: Optional[str] = None,
    *,
    estimated_tokens: Optional[int] = None,
    estimated_cost_usd: Optional[float] = None,
    context: Optional[Dict[str, Any]] = None,
    db: Optional[Session] = None,
) -> ActionCostResult:
    """
    Module-level convenience for ActionCostService.resolve_cost_with_fallback.

    Use this from call sites that have only loose signal about the action:
    a tool name, a token count, or a dollar estimate. The result obeys the
    "no silent zeros" invariant — if `exempt=False`, `cost >= 1`.
    """
    service = get_action_cost_service()
    return service.resolve_cost_with_fallback(
        ecosystem_id,
        action_type,
        tool_name,
        estimated_tokens=estimated_tokens,
        estimated_cost_usd=estimated_cost_usd,
        context=context,
        db=db,
    )


__all__ = [
    "ActionType",
    "ActionCostResult",
    "ActionCostService",
    "get_action_cost_service",
    "get_action_cost",
    "is_action_exempt",
    "resolve_cost_with_fallback",
    "DEFAULT_ACTION_COSTS",
    "DEFAULT_TOOL_COSTS",
    "DEFAULT_EXEMPTIONS",
    "TOKENS_PER_ACTION_POINT",
    "USD_PER_ACTION_POINT",
]

