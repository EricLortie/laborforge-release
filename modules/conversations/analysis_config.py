"""
Conversation Analysis Configuration

Manages configurable triggering rules for conversation analysis tasks.
Uses ecosystem.settings['analysis_triggers'] for storage (no migration needed).
"""

import logging
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.models import Ecosystem

logger = logging.getLogger(__name__)


class AnalysisTriggerConfig(BaseModel):
    """
    Configuration for when to trigger conversation analysis.
    
    Stored in ecosystem.settings['analysis_triggers'].
    """
    enabled: bool = Field(default=True, description="Enable/disable analysis for this ecosystem")
    
    # Frequency controls
    analyze_every_message: bool = Field(default=False, description="Analyze after every message (expensive!)")
    analyze_every_n_messages: Optional[int] = Field(default=None, description="Analyze every N messages in a conversation")
    analyze_on_conversation_end: bool = Field(default=True, description="Analyze when conversation ends")
    
    # Content-based triggers
    trigger_on_keywords: List[str] = Field(default_factory=list, description="Keywords that trigger analysis (e.g., 'error', 'frustrated')")
    trigger_on_sentiment: List[str] = Field(default_factory=lambda: ["negative", "angry"], description="Sentiment types that trigger analysis")
    trigger_on_long_conversation: Optional[int] = Field(default=10, description="Trigger if conversation exceeds N messages")
    
    # Agent-specific triggers
    trigger_for_agent_ids: List[int] = Field(default_factory=list, description="Only analyze conversations with these agents (empty = all)")
    skip_system_agents: bool = Field(default=False, description="Skip analysis for system agent conversations")
    
    # Cost controls
    max_analyses_per_day: Optional[int] = Field(default=100, description="Max analyses per day per ecosystem (None = unlimited)")
    require_approval_for_high_cost: bool = Field(default=False, description="Require approval if estimated cost > threshold")
    
    # Analysis depth
    analysis_depth: str = Field(default="standard", description="Analysis depth: 'quick', 'standard', 'deep'")
    include_sentiment_analysis: bool = Field(default=True, description="Include sentiment analysis")
    include_intent_detection: bool = Field(default=True, description="Include intent detection")
    include_escalation_check: bool = Field(default=True, description="Check if escalation needed")
    
    # Cascading workflows
    auto_escalate_to_admin: bool = Field(default=True, description="Automatically create task for Admin Agent if escalation needed")
    auto_escalate_to_robopsychologist: bool = Field(default=True, description="Automatically create task for Robopsychologist if agent performance issue")
    
    class Config:
        json_schema_extra = {
            "example": {
                "enabled": True,
                "analyze_every_message": False,
                "analyze_every_n_messages": 5,
                "analyze_on_conversation_end": True,
                "trigger_on_keywords": ["error", "frustrated", "confused"],
                "trigger_on_sentiment": ["negative", "angry"],
                "trigger_on_long_conversation": 10,
                "max_analyses_per_day": 100,
                "analysis_depth": "standard",
                "auto_escalate_to_admin": True,
                "auto_escalate_to_robopsychologist": True
            }
        }


class AnalysisConfigManager:
    """Manages analysis trigger configuration for ecosystems."""
    
    @staticmethod
    def get_config(db: Session, ecosystem_id: int) -> AnalysisTriggerConfig:
        """
        Get analysis trigger config for an ecosystem.
        
        Falls back to defaults if not configured.
        """
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        
        if not ecosystem:
            logger.warning(f"Ecosystem {ecosystem_id} not found, using default analysis config")
            return AnalysisTriggerConfig()
        
        # Extract from ecosystem.settings['analysis_triggers']
        settings = ecosystem.settings or {}
        analysis_triggers = settings.get('analysis_triggers', {})
        
        try:
            return AnalysisTriggerConfig(**analysis_triggers)
        except Exception as e:
            logger.error(f"Failed to parse analysis config for ecosystem {ecosystem_id}: {e}")
            return AnalysisTriggerConfig()
    
    @staticmethod
    def set_config(db: Session, ecosystem_id: int, config: AnalysisTriggerConfig) -> bool:
        """
        Save analysis trigger config for an ecosystem.
        
        Returns:
            True if successful, False otherwise
        """
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        
        if not ecosystem:
            logger.error(f"Ecosystem {ecosystem_id} not found, cannot save analysis config")
            return False
        
        # Ensure settings dict exists
        if ecosystem.settings is None:
            ecosystem.settings = {}
        
        # Store in ecosystem.settings['analysis_triggers']
        ecosystem.settings['analysis_triggers'] = config.model_dump()
        
        # Mark as modified (SQLAlchemy doesn't auto-detect JSON changes)
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(ecosystem, 'settings')
        
        db.commit()
        logger.info(f"Saved analysis config for ecosystem {ecosystem_id}")
        return True
    
    @staticmethod
    def get_default_config() -> AnalysisTriggerConfig:
        """Get default analysis trigger configuration."""
        return AnalysisTriggerConfig()


def should_trigger_analysis(
    db: Session,
    ecosystem_id: int,
    conversation_id: int,
    message_count: int,
    agent_id: Optional[int] = None,
    is_platform_agent: bool = False,
    user_message_content: Optional[str] = None,
    agent_message_content: Optional[str] = None
) -> tuple[bool, str]:
    """
    Determine if conversation analysis should be triggered.
    
    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        conversation_id: Conversation ID
        message_count: Number of messages in conversation
        agent_id: Agent ID (optional)
        is_platform_agent: Whether agent is a system agent
        user_message_content: User message content for keyword matching
        agent_message_content: Agent message content for keyword matching
    
    Returns:
        Tuple of (should_trigger: bool, reason: str)
    """
    config = AnalysisConfigManager.get_config(db, ecosystem_id)
    
    # Check if analysis is enabled
    if not config.enabled:
        return False, "Analysis disabled for ecosystem"
    
    # Check daily limit using Redis counter
    if config.max_analyses_per_day:
        try:
            from modules.cache_manager import RedisCacheManager
            from datetime import date

            cache = RedisCacheManager()
            today = date.today().isoformat()
            counter_key = cache.build_key("analysis", "daily_count", str(ecosystem_id), today)

            current_count = cache.redis_client.get(counter_key)
            current_count = int(current_count) if current_count else 0

            if current_count >= config.max_analyses_per_day:
                return False, f"Daily analysis limit ({config.max_analyses_per_day}) reached for ecosystem"
        except Exception as e:
            # If Redis is unavailable, log and continue (don't block analysis)
            logger.warning(f"Failed to check daily analysis limit: {e}")
    
    # Skip system agents if configured
    if config.skip_system_agents and is_platform_agent:
        return False, "System agent analysis skipped by config"
    
    # Check agent whitelist
    if config.trigger_for_agent_ids and agent_id not in config.trigger_for_agent_ids:
        return False, f"Agent {agent_id} not in analysis whitelist"
    
    # Trigger on every message (expensive!)
    if config.analyze_every_message:
        return True, "Analyze every message enabled"
    
    # Trigger every N messages
    if config.analyze_every_n_messages and message_count % config.analyze_every_n_messages == 0:
        return True, f"Message count ({message_count}) is multiple of {config.analyze_every_n_messages}"
    
    # Trigger on long conversations
    if config.trigger_on_long_conversation and message_count >= config.trigger_on_long_conversation:
        return True, f"Conversation length ({message_count}) exceeds threshold ({config.trigger_on_long_conversation})"
    
    # Trigger on keywords
    if config.trigger_on_keywords:
        all_content = " ".join(filter(None, [user_message_content, agent_message_content])).lower()
        for keyword in config.trigger_on_keywords:
            if keyword.lower() in all_content:
                return True, f"Keyword trigger: '{keyword}' found in conversation"
    
    # Default: don't trigger
    return False, "No trigger conditions met"


def increment_daily_analysis_count(ecosystem_id: int) -> int:
    """
    Increment the daily analysis counter for an ecosystem.

    Call this after successfully triggering an analysis.

    Returns:
        The new count after incrementing.
    """
    try:
        from modules.cache_manager import RedisCacheManager
        from datetime import date

        cache = RedisCacheManager()
        today = date.today().isoformat()
        counter_key = cache.build_key("analysis", "daily_count", str(ecosystem_id), today)

        # Increment and set TTL to 48 hours (to ensure it persists through the day)
        new_count = cache.redis_client.incr(counter_key)
        cache.redis_client.expire(counter_key, 172800)  # 48 hours

        return new_count
    except Exception as e:
        logger.warning(f"Failed to increment daily analysis count: {e}")
        return -1


def get_daily_analysis_count(ecosystem_id: int) -> int:
    """
    Get the current daily analysis count for an ecosystem.

    Returns:
        Current count, or 0 if not set.
    """
    try:
        from modules.cache_manager import RedisCacheManager
        from datetime import date

        cache = RedisCacheManager()
        today = date.today().isoformat()
        counter_key = cache.build_key("analysis", "daily_count", str(ecosystem_id), today)

        count = cache.redis_client.get(counter_key)
        return int(count) if count else 0
    except Exception as e:
        logger.warning(f"Failed to get daily analysis count: {e}")
        return 0

