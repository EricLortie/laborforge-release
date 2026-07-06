"""
Token Budget Service

Provides token budget management for agents based on leading-edge research:
- Token-Budget-Aware LLM Reasoning (ACL 2025)
- CoRL controllable budget modes
- AgentDiet context pruning principles

Usage:
    from modules.services.token_budget_service import TokenBudgetService

    service = TokenBudgetService(db)

    # Check budget before LLM call
    result = service.check_budget(agent_id, estimated_tokens=2000)
    if not result.allowed:
        if result.action == "defer":
            queue_for_later(task)
        elif result.action == "downgrade":
            use_smaller_model()
        else:
            skip_task()

    # Record usage after LLM call
    service.record_usage(agent_id, tokens_used=1500)

    # Reset daily budgets (called by Celery task)
    service.reset_daily_budgets()
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import func

logger = logging.getLogger(__name__)


@dataclass
class BudgetCheckResult:
    """Result of a budget check."""
    allowed: bool
    action: str  # "allow", "defer", "skip", "downgrade"
    reason: Optional[str] = None
    budget_remaining: Optional[int] = None
    suggested_max_tokens: Optional[int] = None
    complexity_tier: Optional[str] = None


# Task complexity tiers with token budgets (from research)
COMPLEXITY_BUDGETS = {
    "trivial": 500,       # Simple lookups, greetings
    "simple": 2000,       # Basic Q&A, short responses
    "moderate": 5000,     # Analysis, reasoning tasks
    "complex": 15000,     # Multi-step, creative tasks
    "unlimited": None,    # Critical user-facing tasks
}

# Keywords that suggest different complexity levels
COMPLEXITY_SIGNALS = {
    "trivial": [
        "hello", "hi ", "thanks", "bye", "ok", "yes", "no",
        "what time", "what day", "help",
    ],
    "simple": [
        "what is", "who is", "when was", "list", "show me",
        "tell me about", "define", "explain briefly",
    ],
    "complex": [
        "analyze", "compare", "evaluate", "design", "create",
        "write a", "develop", "implement", "plan", "strategy",
        "multi-step", "comprehensive", "detailed analysis",
    ],
}


class TokenBudgetService:
    """
    Manages token budgets for agents.

    Key features:
    1. Task complexity estimation before execution
    2. Dynamic budget allocation based on task type
    3. Budget enforcement with configurable actions (defer, skip, downgrade)
    4. Integration with AgentQuota model
    """

    def __init__(self, db: Session):
        self.db = db

    def check_budget(
        self,
        agent_id: int,
        estimated_tokens: int = 0,
        task_text: Optional[str] = None,
        complexity_override: Optional[str] = None,
    ) -> BudgetCheckResult:
        """
        Check if agent has budget for the estimated token usage.

        Args:
            agent_id: Agent ID
            estimated_tokens: Estimated tokens for the task (0 = auto-estimate)
            task_text: Optional task text for complexity estimation
            complexity_override: Override automatic complexity detection

        Returns:
            BudgetCheckResult with allowed flag and recommended action
        """
        from modules.models import AgentQuota

        try:
            quota = self.db.query(AgentQuota).filter(
                AgentQuota.agent_id == agent_id
            ).first()

            if not quota:
                # No quota record = no budget enforcement
                return BudgetCheckResult(
                    allowed=True,
                    action="allow",
                    reason="no_quota_record",
                )

            if not quota.token_budget_enabled:
                # Budget enforcement disabled for this agent
                return BudgetCheckResult(
                    allowed=True,
                    action="allow",
                    reason="budget_disabled",
                )

            # Determine complexity tier
            if complexity_override:
                complexity = complexity_override
            elif task_text:
                complexity = self.estimate_complexity(task_text)
            else:
                complexity = quota.default_complexity or "moderate"

            # Get budget for complexity tier
            tier_budget = COMPLEXITY_BUDGETS.get(complexity)

            # Use estimated tokens or tier budget
            if estimated_tokens == 0:
                estimated_tokens = tier_budget or 5000

            # Check daily budget
            daily_budget = quota.daily_token_budget
            tokens_used = quota.tokens_used_today or 0

            if daily_budget is None:
                # Unlimited daily budget
                budget_remaining = None
            else:
                budget_remaining = max(0, daily_budget - tokens_used)

            # Check if we have budget
            if budget_remaining is not None and estimated_tokens > budget_remaining:
                # Budget exceeded - determine action
                action = quota.budget_exceeded_action or "defer"

                if action == "downgrade":
                    # Suggest a smaller token limit
                    suggested_max = min(budget_remaining, tier_budget or budget_remaining)
                    if suggested_max < 500:
                        # Too little budget even for downgrade
                        action = "defer"
                        suggested_max = None
                else:
                    suggested_max = None

                return BudgetCheckResult(
                    allowed=False,
                    action=action,
                    reason=f"budget_exceeded (used: {tokens_used}, budget: {daily_budget}, estimated: {estimated_tokens})",
                    budget_remaining=budget_remaining,
                    suggested_max_tokens=suggested_max,
                    complexity_tier=complexity,
                )

            # Budget available
            return BudgetCheckResult(
                allowed=True,
                action="allow",
                reason="budget_available",
                budget_remaining=budget_remaining,
                suggested_max_tokens=tier_budget,
                complexity_tier=complexity,
            )

        except Exception as e:
            logger.warning(f"Error checking token budget for agent {agent_id}: {e}")
            # Fail open - allow on error
            return BudgetCheckResult(
                allowed=True,
                action="allow",
                reason=f"check_error: {e}",
            )

    def estimate_complexity(self, text: str) -> str:
        """
        Estimate task complexity from text using keyword analysis.

        This is a lightweight heuristic. Could be upgraded to use a small
        classifier model for more accurate estimation.

        Args:
            text: Task or message text

        Returns:
            Complexity tier: "trivial", "simple", "moderate", "complex", "unlimited"
        """
        text_lower = text.lower()
        text_len = len(text)

        # Very short messages are likely trivial
        if text_len < 20:
            return "trivial"

        # Check for complex task signals first (higher priority)
        for keyword in COMPLEXITY_SIGNALS["complex"]:
            if keyword in text_lower:
                return "complex"

        # Check for trivial signals
        for keyword in COMPLEXITY_SIGNALS["trivial"]:
            if keyword in text_lower:
                return "trivial"

        # Check for simple signals
        for keyword in COMPLEXITY_SIGNALS["simple"]:
            if keyword in text_lower:
                return "simple"

        # Long messages suggest moderate complexity
        if text_len > 500:
            return "moderate"

        # Default to simple for medium-length messages
        return "simple"

    def record_usage(
        self,
        agent_id: int,
        tokens_used: int,
        reset_if_needed: bool = True,
    ) -> bool:
        """
        Record token usage for an agent.

        Args:
            agent_id: Agent ID
            tokens_used: Number of tokens used
            reset_if_needed: Whether to reset daily counter if day changed

        Returns:
            True if recorded successfully
        """
        from modules.models import AgentQuota

        try:
            quota = self.db.query(AgentQuota).filter(
                AgentQuota.agent_id == agent_id
            ).first()

            if not quota:
                return False

            now = datetime.now(timezone.utc)

            # Check if we need to reset daily counter
            if reset_if_needed and quota.last_token_reset:
                last_reset = quota.last_token_reset
                if last_reset.tzinfo is None:
                    last_reset = last_reset.replace(tzinfo=timezone.utc)

                if (now - last_reset).total_seconds() > 86400:  # 24 hours
                    quota.tokens_used_today = 0
                    quota.last_token_reset = now

            # Record usage
            quota.tokens_used_today = (quota.tokens_used_today or 0) + tokens_used
            quota.tokens_used_this_hour = (quota.tokens_used_this_hour or 0) + tokens_used

            self.db.commit()
            return True

        except Exception as e:
            logger.warning(f"Error recording token usage for agent {agent_id}: {e}")
            self.db.rollback()
            return False

    def reset_daily_budgets(self) -> Dict[str, int]:
        """
        Reset daily token budgets for all agents.

        Called by Celery task at midnight UTC.

        Returns:
            Dict with count of agents reset
        """
        from modules.models import AgentQuota

        try:
            now = datetime.now(timezone.utc)

            # Reset all agents with token budgets enabled
            updated = self.db.query(AgentQuota).filter(
                AgentQuota.token_budget_enabled == True  # noqa: E712
            ).update({
                AgentQuota.tokens_used_today: 0,
                AgentQuota.tokens_used_this_hour: 0,
                AgentQuota.last_token_reset: now,
            })

            self.db.commit()

            logger.info(f"Reset daily token budgets for {updated} agents")
            return {"agents_reset": updated}

        except Exception as e:
            logger.error(f"Error resetting daily budgets: {e}")
            self.db.rollback()
            return {"error": str(e)}

    def reset_hourly_counters(self) -> Dict[str, int]:
        """
        Reset hourly token counters for burst detection.

        Called by Celery task every hour.

        Returns:
            Dict with count of agents reset
        """
        from modules.models import AgentQuota

        try:
            updated = self.db.query(AgentQuota).filter(
                AgentQuota.token_budget_enabled == True  # noqa: E712
            ).update({
                AgentQuota.tokens_used_this_hour: 0,
            })

            self.db.commit()
            return {"agents_reset": updated}

        except Exception as e:
            logger.error(f"Error resetting hourly counters: {e}")
            self.db.rollback()
            return {"error": str(e)}

    def get_budget_status(self, agent_id: int) -> Dict[str, Any]:
        """
        Get current budget status for an agent.

        Args:
            agent_id: Agent ID

        Returns:
            Dict with budget status
        """
        from modules.models import AgentQuota

        try:
            quota = self.db.query(AgentQuota).filter(
                AgentQuota.agent_id == agent_id
            ).first()

            if not quota:
                return {"enabled": False, "reason": "no_quota_record"}

            if not quota.token_budget_enabled:
                return {"enabled": False, "reason": "budget_disabled"}

            daily_budget = quota.daily_token_budget
            tokens_used = quota.tokens_used_today or 0
            hourly_used = quota.tokens_used_this_hour or 0

            if daily_budget is None:
                budget_remaining = None
                usage_percent = 0
            else:
                budget_remaining = max(0, daily_budget - tokens_used)
                usage_percent = (tokens_used / daily_budget * 100) if daily_budget > 0 else 0

            return {
                "enabled": True,
                "daily_budget": daily_budget,
                "tokens_used_today": tokens_used,
                "tokens_used_this_hour": hourly_used,
                "budget_remaining": budget_remaining,
                "usage_percent": round(usage_percent, 1),
                "budget_exceeded_action": quota.budget_exceeded_action,
                "default_complexity": quota.default_complexity,
                "last_reset": quota.last_token_reset.isoformat() if quota.last_token_reset else None,
            }

        except Exception as e:
            logger.warning(f"Error getting budget status for agent {agent_id}: {e}")
            return {"error": str(e)}

    def apply_budget_hint(self, prompt: str, budget: int) -> str:
        """
        Apply BudgetThinker-style budget hint to prompt.

        Based on research showing that including token budget in prompt
        helps models produce more concise, efficient responses.

        Args:
            prompt: Original prompt
            budget: Token budget for response

        Returns:
            Prompt with budget hint prepended
        """
        # Only add hint for reasonable budgets (not trivial or unlimited)
        if budget is None or budget < 500:
            return prompt

        budget_hint = f"[Response should be concise and efficient. Target: ~{budget} tokens max.]\n\n"
        return budget_hint + prompt

    def get_cascade_model(
        self,
        current_model: str,
        budget_result: BudgetCheckResult,
    ) -> Optional[str]:
        """
        Get a smaller/cheaper model for cascade routing.

        Based on CoRL's controllable budget modes - when budget is low,
        use smaller models; when budget is high, use larger models.

        Args:
            current_model: Current model being used
            budget_result: Result from budget check

        Returns:
            Suggested smaller model, or None if no downgrade available
        """
        logger.info(
            "No configured cascade target for %s; budget cascade skipped (reason: %s)",
            current_model,
            budget_result.reason,
        )
        return None

    def should_cascade(
        self,
        response_quality: float,
        quality_threshold: float = 0.7,
    ) -> bool:
        """
        Determine if response quality is sufficient or needs cascade to larger model.

        Based on BEST-Route research - generate with small model, escalate if needed.

        Args:
            response_quality: Quality score of response (0.0-1.0)
            quality_threshold: Minimum acceptable quality

        Returns:
            True if should cascade to larger model
        """
        return response_quality < quality_threshold


# Convenience functions for quick checks
def check_agent_budget(
    db: Session,
    agent_id: int,
    estimated_tokens: int = 0,
    task_text: Optional[str] = None,
) -> BudgetCheckResult:
    """
    Quick check if agent has budget for a task.

    Usage:
        result = check_agent_budget(db, agent_id, estimated_tokens=2000)
        if not result.allowed:
            handle_budget_exceeded(result.action)
    """
    service = TokenBudgetService(db)
    return service.check_budget(agent_id, estimated_tokens, task_text)


def record_agent_tokens(
    db: Session,
    agent_id: int,
    tokens_used: int,
) -> bool:
    """
    Quick record of token usage.

    Usage:
        record_agent_tokens(db, agent_id, tokens_used=response.usage.total_tokens)
    """
    service = TokenBudgetService(db)
    return service.record_usage(agent_id, tokens_used)
