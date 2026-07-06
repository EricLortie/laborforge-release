"""
Conversation Daily Limits Reset Task

Resets daily turn and cost counters for conversations.
"""

import logging
import asyncio
from datetime import datetime, timezone
from typing import Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.database import SessionLocal
from modules.models import Conversation

logger = logging.getLogger(__name__)


async def reset_daily_conversation_limits():
    """
    Reset daily turn and cost counters for all conversations.
    
    Runs daily at midnight UTC.
    """
    logger.info("Resetting daily conversation limits")
    
    db = SessionLocal()
    
    try:
        # Reset all conversations
        count = db.query(Conversation).update({
            "turns_executed_today": 0,
            "execution_cost_today": 0.0
        })
        
        # Un-pause conversations that hit daily limits
        unpause_count = db.query(Conversation).filter(
            and_(
                Conversation.execution_paused == True,
                Conversation.execution_paused_reason.in_([
                    "Daily turn limit reached",
                    "Daily cost limit reached"
                ])
            )
        ).update({
            "execution_paused": False,
            "execution_paused_reason": None
        })
        
        db.commit()
        
        logger.info(
            f"Reset daily limits for {count} conversations, "
            f"un-paused {unpause_count} conversations"
        )
    
    except Exception as e:
        logger.error(f"Error resetting daily conversation limits: {e}", exc_info=True)
        db.rollback()
    
    finally:
        db.close()


# NOTE: APScheduler registration removed - these tasks now run via Celery Beat:
# - execute_multi_agent_conversations (every 5 minutes)
# - reset_conversation_daily_limits (daily at midnight UTC)
# See modules/celery_app.py beat_schedule for configuration.

