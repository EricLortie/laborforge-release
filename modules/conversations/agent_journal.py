"""
Agent Journal System

Manages persistent journal conversations for agents, enabling:
- Ongoing self-reflection threads (check-ins, autonomy moments)
- Cross-conversation context accumulation
- Reduced conversation fragmentation

LangGraph Best Practice (2024/2025):
- Reuse thread_ids for continuity across invocations
- Journals are long-running threads that accumulate agent thoughts
- Each journal type (reflection, planning, social) is a separate thread

Usage:
    journal = AgentJournalManager(db, ecosystem_id)
    
    # Find or create a journal for an agent
    conversation = journal.get_or_create_journal(
        agent_id=agent.id,
        journal_type="reflection"
    )
    
    # Add an entry to the journal
    journal.add_journal_entry(
        conversation_id=conversation.id,
        content="Weekly reflection...",
        entry_type="check_in"
    )
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List

from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from modules.models import Conversation, Message, Agent
from modules.utils.slug_generator import generate_conversation_slug

logger = logging.getLogger(__name__)


# Journal session configuration - journals should never expire during normal operation
# These are long-running threads that accumulate entries over time
JOURNAL_SESSION_CONFIG = {
    "max_duration_seconds": 31536000,  # 1 year (essentially unlimited)
    "idle_timeout_seconds": 31536000,  # 1 year (essentially unlimited)
    "max_turns": None,  # No turn limit
    "allow_continuation": True,  # Always allow resuming
}


# Journal types and their purposes
JOURNAL_TYPES = {
    "reflection": {
        "title_template": "{agent_name}'s Reflection Journal",
        "description": "Ongoing self-reflection, check-ins, and introspection",
        "max_age_days": None,  # Never expires
    },
    "planning": {
        "title_template": "{agent_name}'s Planning Journal",
        "description": "Task planning, goal tracking, and work coordination",
        "max_age_days": None,
    },
    "social": {
        "title_template": "{agent_name}'s Social Log",
        "description": "Social interactions, relationship notes, and community engagement",
        "max_age_days": 90,  # Archive after 90 days
    },
    "autonomy": {
        "title_template": "{agent_name}'s Autonomy Log",
        "description": "Autonomous actions, decisions, and initiative records",
        "max_age_days": None,
    },
}


def get_journal_config(journal_type: str) -> dict:
    """
    Get configuration for a journal type, supporting both predefined and dynamic types.

    Dynamic types (prefixed with 'task_') are used for scheduled job isolation,
    ensuring each scheduled task has its own journal thread.

    Args:
        journal_type: Type name (e.g., "reflection", "task_daily_entity_extraction")

    Returns:
        Journal config dict with title_template, description, max_age_days
    """
    # Check predefined types first
    if journal_type in JOURNAL_TYPES:
        return JOURNAL_TYPES[journal_type]

    # Handle dynamic task-based journal types (e.g., "task_daily_entity_extraction")
    if journal_type.startswith("task_"):
        # Extract the task name and make it human-readable
        task_name = journal_type[5:].replace("_", " ").title()
        return {
            "title_template": "{agent_name}'s " + task_name + " Journal",
            "description": f"Scheduled task execution log: {task_name}",
            "max_age_days": 30,  # Task journals can be archived after 30 days
        }

    # Fallback to reflection config for unknown types
    logger.warning(f"[JOURNAL] Unknown journal type '{journal_type}', using reflection config")
    return JOURNAL_TYPES["reflection"]


class AgentJournalManager:
    """
    Manages persistent journal conversations for agents.
    
    Journals are long-running conversations that accumulate entries over time,
    providing context continuity across scheduled tasks and autonomous actions.
    """
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    def get_or_create_journal(
        self,
        agent_id: int,
        journal_type: str = "reflection"
    ) -> Optional[Conversation]:
        """
        Find an existing journal or create a new one.
        
        Args:
            agent_id: The agent who owns the journal
            journal_type: Type of journal (reflection, planning, social, autonomy)
            
        Returns:
            Conversation object for the journal, or None on error
        """
        try:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                logger.error(f"[JOURNAL] Agent {agent_id} not found")
                return None
            
            journal_config = get_journal_config(journal_type)
            logger.info(
                f"[JOURNAL] Looking for {journal_type} journal for agent {agent.name} (ID: {agent_id})"
            )
            
            # Look for existing journal conversation
            # CRITICAL: Filter by conversation_type="journal" AND metadata contains journal_type
            # This ensures we find journals created by this system, not regular conversations
            # NOTE: conversation_type="journal" is required - regular conversations use "user-agent"
            existing = self.db.query(Conversation).filter(
                Conversation.agent_id == agent_id,
                Conversation.ecosystem_id == self.ecosystem_id,
                Conversation.status == "active",
                Conversation.conversation_type == "journal",  # CRITICAL: Only match journal conversations
                Conversation.conversation_metadata.contains({"journal_type": journal_type})
            ).order_by(Conversation.created_at.desc()).first()
            
            if existing:
                logger.info(
                    f"[JOURNAL] Found existing {journal_type} journal for {agent.name}: "
                    f"conversation_id={existing.id}, thread_id={existing.langgraph_thread_id}"
                )
                return existing
            
            logger.info(
                f"[JOURNAL] No existing {journal_type} journal found for {agent.name}, creating new journal"
            )
            
            # Create new journal conversation
            title = journal_config["title_template"].format(agent_name=agent.name)
            
            journal = Conversation(
                slug=generate_conversation_slug(),
                title=title,
                agent_id=agent_id,
                ecosystem_id=self.ecosystem_id,
                conversation_type="journal",  # CRITICAL: Must be "journal" type
                status="active",
                langgraph_thread_id=str(uuid.uuid4()),
                access_level="private",  # Journals are private by default
                participants=[{"id": agent_id, "type": "agent", "role": "owner"}],
                session_config=JOURNAL_SESSION_CONFIG,  # Never expire journal sessions
                session_status="active",
                conversation_metadata={
                    "journal_type": journal_type,
                    "journal_description": journal_config["description"],
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "is_journal": True,
                    "owner_agent_id": agent_id,
                    "entry_count": 0,
                }
            )
            
            self.db.add(journal)
            self.db.flush()  # Get journal ID
            
            logger.info(
                f"[JOURNAL] Created new {journal_type} journal for {agent.name}: "
                f"conversation_id={journal.id}, thread_id={journal.langgraph_thread_id}"
            )
            
            # Add initial system message
            init_message = Message(
                conversation_id=journal.id,
                sender="system",
                sender_type="system",
                role="system",
                content=(
                    f"This is your {journal_type} journal. "
                    f"{journal_config['description']}. "
                    f"Entries will accumulate here over time, providing context for future reflections."
                ),
                message_metadata={
                    "message_type": "journal_init",
                    "journal_type": journal_type,
                }
            )
            self.db.add(init_message)
            journal.message_count = 1
            self.db.commit()
            self.db.refresh(journal)
            
            logger.info(
                f"[JOURNAL] Successfully created {journal_type} journal for {agent.name} "
                f"with initial message (conversation_id={journal.id})"
            )
            
            return journal
            
        except Exception as e:
            logger.error(f"[JOURNAL] Failed to get/create journal for agent {agent_id}, type {journal_type}: {e}", exc_info=True)
            try:
                self.db.rollback()
            except Exception:
                pass
            return None


# Convenience function for scheduler integration
def find_or_create_agent_journal(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    journal_type: str = "reflection"
) -> Optional[Conversation]:
    """
    Convenience function to find or create an agent journal.
    
    This is a module-level wrapper around AgentJournalManager for use by
    the scheduler and other systems that need quick journal access.
    
    Args:
        db: Database session
        agent_id: The agent who owns the journal
        ecosystem_id: The ecosystem context
        journal_type: Type of journal (reflection, planning, social, autonomy)
        
    Returns:
        Conversation object for the journal, or None on error
    """
    manager = AgentJournalManager(db, ecosystem_id)
    return manager.get_or_create_journal(agent_id, journal_type)


def find_recent_conversations(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    status: Optional[str] = "active",
    conversation_type: Optional[str] = None,
    exclude_journals: bool = False,
    limit: int = 10,
    max_age_hours: Optional[int] = None
) -> List[Conversation]:
    """
    Find recent conversations for an agent.
    
    Used by agents to find conversations they can continue instead of starting new ones.
    
    Args:
        db: Database session
        agent_id: The agent to find conversations for
        ecosystem_id: The ecosystem context
        status: Filter by conversation status (default: active)
        conversation_type: Filter by type (user-agent, agent-agent, journal, etc.)
        exclude_journals: If True, exclude journal conversations
        limit: Maximum number of conversations to return
        max_age_hours: Only include conversations updated within this many hours
        
    Returns:
        List of Conversation objects, ordered by last update (most recent first)
    """
    try:
        from sqlalchemy import desc
        
        query = db.query(Conversation).filter(
            Conversation.agent_id == agent_id,
            Conversation.ecosystem_id == ecosystem_id
        )
        
        if status:
            query = query.filter(Conversation.status == status)
        
        if conversation_type:
            query = query.filter(Conversation.conversation_type == conversation_type)
        
        if exclude_journals:
            query = query.filter(Conversation.conversation_type != "journal")
        
        if max_age_hours:
            from datetime import timedelta
            cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
            query = query.filter(Conversation.updated_at >= cutoff)
        
        return query.order_by(desc(Conversation.updated_at)).limit(limit).all()
        
    except Exception as e:
        logger.error(f"[JOURNAL] Failed to find recent conversations for agent {agent_id}: {e}")
        return []


def get_conversation_summary_for_continuation(
    db: Session,
    conversation_id: int
) -> Optional[Dict[str, Any]]:
    """
    Get a summary of a conversation suitable for deciding whether to continue it.
    
    Returns key metadata and recent message context to help agents decide
    if this is the right conversation to continue.
    
    Args:
        db: Database session
        conversation_id: The conversation to summarize
        
    Returns:
        Dict with conversation metadata and recent context, or None on error
    """
    try:
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id
        ).first()
        
        if not conversation:
            return None
        
        # Get recent messages for context (last 5)
        recent_messages = db.query(Message).filter(
            Message.conversation_id == conversation_id
        ).order_by(Message.created_at.desc()).limit(5).all()
        
        # Build message previews
        message_previews = []
        for msg in reversed(recent_messages):  # Chronological order
            preview = {
                "role": msg.role,
                "sender_type": msg.sender_type,
                "content_preview": (msg.content[:200] + "...") if len(msg.content or "") > 200 else msg.content,
                "timestamp": msg.created_at.isoformat() if msg.created_at else None
            }
            message_previews.append(preview)
        
        return {
            "conversation_id": conversation.id,
            "title": conversation.title,
            "conversation_type": conversation.conversation_type,
            "status": conversation.status,
            "message_count": conversation.message_count,
            "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
            "updated_at": conversation.updated_at.isoformat() if conversation.updated_at else None,
            "recent_messages": message_previews,
            "metadata": {
                "is_journal": conversation.conversation_metadata.get("is_journal", False) if conversation.conversation_metadata else False,
                "journal_type": conversation.conversation_metadata.get("journal_type") if conversation.conversation_metadata else None,
            }
        }
        
    except Exception as e:
        logger.error(f"[JOURNAL] Failed to get conversation summary for {conversation_id}: {e}")
        return None
