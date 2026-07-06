"""
Public Chat Quota Service

Manages global (user-agnostic) quotas for agent public chat.

This is separate from per-user rate limits:
- Per-user rate limits: Each user/guest can send X messages per hour
- Global quota: The agent can receive X messages per hour total (across ALL users)

Use cases:
- Protect agents from excessive token costs when opened to public chat
- Limit total API usage per agent regardless of who's chatting
- Allow ecosystem admins to control agent availability
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple, Dict, Any
from dataclasses import dataclass

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class QuotaCheckResult:
    """Result of a quota check."""
    allowed: bool
    reason: Optional[str] = None
    remaining_messages: Optional[int] = None
    remaining_tokens: Optional[int] = None
    reset_at: Optional[datetime] = None
    quota_enabled: bool = False


class PublicChatQuotaService:
    """
    Service for managing global public chat quotas per agent.
    
    This enforces total usage limits across all users:
    - Messages per hour (count-based)
    - Tokens per hour (cost-based)
    
    Quotas reset on a rolling hourly basis.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def check_quota(self, agent_id: int) -> QuotaCheckResult:
        """
        Check if agent has available quota for public chat.
        
        Returns QuotaCheckResult indicating whether chat is allowed.
        Does NOT consume quota - use increment_usage after message is sent.
        """
        from modules.models import Agent
        
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return QuotaCheckResult(
                allowed=False,
                reason="Agent not found",
                quota_enabled=False
            )
        
        # If quota not enabled, always allow
        if not agent.public_chat_quota_enabled:
            return QuotaCheckResult(
                allowed=True,
                quota_enabled=False
            )
        
        # Check if quota needs to be reset (hourly rolling window)
        self._maybe_reset_quota(agent)
        
        # Check message limit
        messages_remaining = agent.public_chat_messages_per_hour - (agent.public_chat_messages_today or 0)
        tokens_remaining = agent.public_chat_tokens_per_hour - (agent.public_chat_tokens_today or 0)
        
        if messages_remaining <= 0:
            return QuotaCheckResult(
                allowed=False,
                reason=f"Agent has reached its hourly message limit ({agent.public_chat_messages_per_hour} messages/hour)",
                remaining_messages=0,
                remaining_tokens=max(0, tokens_remaining),
                reset_at=agent.public_chat_quota_reset_at,
                quota_enabled=True
            )
        
        if tokens_remaining <= 0:
            return QuotaCheckResult(
                allowed=False,
                reason=f"Agent has reached its hourly token limit ({agent.public_chat_tokens_per_hour} tokens/hour)",
                remaining_messages=max(0, messages_remaining),
                remaining_tokens=0,
                reset_at=agent.public_chat_quota_reset_at,
                quota_enabled=True
            )
        
        return QuotaCheckResult(
            allowed=True,
            remaining_messages=messages_remaining,
            remaining_tokens=tokens_remaining,
            reset_at=agent.public_chat_quota_reset_at,
            quota_enabled=True
        )
    
    def increment_usage(
        self, 
        agent_id: int, 
        messages: int = 1, 
        tokens: int = 0
    ) -> bool:
        """
        Record usage against agent's global quota.
        
        Should be called after a message is successfully processed.
        
        Args:
            agent_id: Agent ID
            messages: Number of messages (usually 1)
            tokens: Number of tokens used in this exchange
        
        Returns:
            True if usage was recorded, False if agent not found
        """
        from modules.models import Agent
        
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return False
        
        # If quota not enabled, no need to track
        if not agent.public_chat_quota_enabled:
            return True
        
        # Ensure quota window is current
        self._maybe_reset_quota(agent)
        
        # Increment counters
        agent.public_chat_messages_today = (agent.public_chat_messages_today or 0) + messages
        agent.public_chat_tokens_today = (agent.public_chat_tokens_today or 0) + tokens
        
        self.db.commit()
        
        logger.debug(
            f"Agent {agent_id} public chat usage: "
            f"{agent.public_chat_messages_today}/{agent.public_chat_messages_per_hour} messages, "
            f"{agent.public_chat_tokens_today}/{agent.public_chat_tokens_per_hour} tokens"
        )
        
        return True
    
    def get_quota_status(self, agent_id: int) -> Dict[str, Any]:
        """
        Get current quota status for display/debugging.
        """
        from modules.models import Agent
        
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return {"error": "Agent not found"}
        
        if not agent.public_chat_quota_enabled:
            return {
                "enabled": False,
                "message": "Global public chat quota is not enabled for this agent"
            }
        
        # Check if reset needed
        self._maybe_reset_quota(agent)
        
        messages_used = agent.public_chat_messages_today or 0
        tokens_used = agent.public_chat_tokens_today or 0
        
        return {
            "enabled": True,
            "messages": {
                "used": messages_used,
                "limit": agent.public_chat_messages_per_hour,
                "remaining": max(0, agent.public_chat_messages_per_hour - messages_used),
                "percentage_used": round((messages_used / agent.public_chat_messages_per_hour) * 100, 1)
            },
            "tokens": {
                "used": tokens_used,
                "limit": agent.public_chat_tokens_per_hour,
                "remaining": max(0, agent.public_chat_tokens_per_hour - tokens_used),
                "percentage_used": round((tokens_used / agent.public_chat_tokens_per_hour) * 100, 1) if agent.public_chat_tokens_per_hour > 0 else 0
            },
            "reset_at": agent.public_chat_quota_reset_at.isoformat() if agent.public_chat_quota_reset_at else None,
            "seconds_until_reset": self._seconds_until_reset(agent)
        }
    
    def _maybe_reset_quota(self, agent) -> None:
        """Reset quota if the hourly window has passed."""
        now = datetime.now(timezone.utc)
        
        # If no reset time set, or reset time has passed, reset the counters
        if agent.public_chat_quota_reset_at is None or agent.public_chat_quota_reset_at <= now:
            agent.public_chat_messages_today = 0
            agent.public_chat_tokens_today = 0
            agent.public_chat_quota_reset_at = now + timedelta(hours=1)
            self.db.commit()
            
            logger.debug(f"Reset public chat quota for agent {agent.id}, next reset at {agent.public_chat_quota_reset_at}")
    
    def _seconds_until_reset(self, agent) -> Optional[int]:
        """Calculate seconds until quota resets."""
        if not agent.public_chat_quota_reset_at:
            return None
        
        now = datetime.now(timezone.utc)
        if agent.public_chat_quota_reset_at <= now:
            return 0
        
        delta = agent.public_chat_quota_reset_at - now
        return int(delta.total_seconds())


def check_agent_public_quota(db: Session, agent_id: int) -> QuotaCheckResult:
    """
    Convenience function to check agent public chat quota.
    
    Usage in endpoints:
        quota_result = check_agent_public_quota(db, agent_id)
        if not quota_result.allowed:
            raise HTTPException(503, detail=quota_result.reason)
    """
    service = PublicChatQuotaService(db)
    return service.check_quota(agent_id)


def record_agent_public_usage(db: Session, agent_id: int, messages: int = 1, tokens: int = 0) -> bool:
    """
    Convenience function to record public chat usage.
    
    Call after successful message processing.
    """
    service = PublicChatQuotaService(db)
    return service.increment_usage(agent_id, messages, tokens)
