"""
Conversation Loader - Fetch conversation data for analysis workflows.

This module provides functions to load conversations with all necessary context
for summarization and analysis workflows.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.exc import SQLAlchemyError

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Conversation, Message, User, Agent
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


async def fetch_conversation_for_analysis(
    conversation_id: int,
    ecosystem_id: int,
    include_messages: bool = True,
    include_participants: bool = True,
    include_agent_details: bool = True
) -> Dict[str, Any]:
    """
    Load conversation with all context needed for analysis.
    
    This function fetches a conversation and enriches it with:
    - Messages (chronologically ordered)
    - Participant information (users and agents)
    - Agent details (names, capabilities, system status)
    - Conversation metadata (message count, duration, status)
    
    Args:
        conversation_id: ID of conversation to load
        ecosystem_id: Ecosystem the conversation belongs to
        include_messages: Whether to load all messages
        include_participants: Whether to load participant details
        include_agent_details: Whether to load full agent information
    
    Returns:
        Dictionary containing:
        - conversation: Conversation model data
        - messages: List of message dicts (if include_messages=True)
        - participants: Dict of users and agents (if include_participants=True)
        - metadata: Computed metadata (duration, message_count, etc.)
        - is_system_only: Whether conversation only has system messages
        - analysis_status: Current analysis status
    
    Raises:
        ValueError: If conversation not found or belongs to different ecosystem
        SQLAlchemyError: On database errors
    
    Example:
        data = await fetch_conversation_for_analysis(
            conversation_id=123,
            ecosystem_id=1,
            include_messages=True
        )
        # Returns: {
        #   "conversation_id": 123,
        #   "title": "User support request",
        #   "messages": [...],
        #   "message_count": 8,
        #   "duration_minutes": 15,
        #   ...
        # }
    """
    db: Session = SessionLocal()
    
    try:
        logger.info(
            f"Fetching conversation {conversation_id} for analysis "
            f"(ecosystem={ecosystem_id})"
        )
        
        # Load conversation with eager loading for performance
        query = db.query(Conversation).filter(
            Conversation.id == conversation_id
        )
        
        if include_participants:
            query = query.options(
                joinedload(Conversation.agent),
                joinedload(Conversation.created_by_user)
            )
        
        conversation = query.first()
        
        # Validation
        if not conversation:
            raise ValueError(f"Conversation {conversation_id} not found")
        
        if conversation.ecosystem_id != ecosystem_id:
            raise ValueError(
                f"Conversation {conversation_id} belongs to ecosystem "
                f"{conversation.ecosystem_id}, not {ecosystem_id}"
            )
        
        # Build result dictionary
        result: Dict[str, Any] = {
            "conversation_id": conversation.id,
            "title": conversation.title or "Untitled Conversation",
            "ecosystem_id": conversation.ecosystem_id,
            "agent_id": conversation.agent_id,
            "user_id": conversation.created_by_user_id,
            "message_count": conversation.message_count or 0,
            "status": conversation.status or "active",
            "analysis_status": getattr(conversation, 'analysis_status', None),
            "is_system_only": False,
            "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
            "updated_at": conversation.updated_at.isoformat() if conversation.updated_at else None,
        }
        
        # Load messages if requested
        if include_messages:
            messages_query = db.query(Message).filter(
                Message.conversation_id == conversation_id
            ).order_by(Message.created_at.asc())
            
            messages = messages_query.all()
            
            result["messages"] = []
            has_user_message = False
            
            for msg in messages:
                message_dict = {
                    "id": msg.id,
                    "role": msg.role,
                    "content": msg.content,
                    "created_at": msg.created_at.isoformat() if msg.created_at else None,
                    "sender": msg.sender,
                    "source_agent_id": msg.source_agent_id,
                    "target_agent_id": msg.target_agent_id,
                }
                
                result["messages"].append(message_dict)
                
                # Track if any user messages exist
                if msg.role in ["user", "human"]:
                    has_user_message = True
            
            # Determine if system-only conversation
            result["is_system_only"] = not has_user_message
            
            logger.debug(
                f"Loaded {len(messages)} messages for conversation {conversation_id}"
            )
        
        # Calculate duration
        if result["created_at"] and result["updated_at"]:
            try:
                created = datetime.fromisoformat(result["created_at"].replace('Z', '+00:00'))
                updated = datetime.fromisoformat(result["updated_at"].replace('Z', '+00:00'))
                duration_seconds = (updated - created).total_seconds()
                result["duration_minutes"] = round(duration_seconds / 60, 1)
                result["duration_seconds"] = round(duration_seconds)
            except Exception as e:
                logger.warning(f"Failed to calculate duration: {e}")
                result["duration_minutes"] = 0
                result["duration_seconds"] = 0
        else:
            result["duration_minutes"] = 0
            result["duration_seconds"] = 0
        
        # Load participant details if requested
        if include_participants:
            participants = {
                "users": [],
                "agents": []
            }
            
            # User info
            if conversation.created_by_user:
                user_dict = {
                    "id": conversation.created_by_user.id,
                    "email": conversation.created_by_user.email,
                    "display_name": getattr(conversation.created_by_user, 'display_name', conversation.created_by_user.email),
                }
                participants["users"].append(user_dict)
            
            # Agent info
            if conversation.agent:
                agent_dict = {
                    "id": conversation.agent.id,
                    "name": conversation.agent.name,
                    "slug": conversation.agent.slug,
                    "persona": conversation.agent.persona,
                }
                
                if include_agent_details:
                    agent_dict["instructions"] = conversation.agent.instructions
                    agent_dict["model"] = conversation.agent.model
                    agent_dict["capabilities"] = conversation.agent.capabilities or []
                    # Note: is_system not in Agent model, determine from ecosystem_id
                    agent_dict["is_platform_agent"] = conversation.agent.ecosystem_id == ADMIN_ECOSYSTEM_ID
                
                participants["agents"].append(agent_dict)
            
            result["participants"] = participants
            
            # Create formatted participant strings for display
            user_names = [u["display_name"] for u in participants["users"]]
            agent_names = [a["name"] for a in participants["agents"]]
            
            result["participants_formatted"] = {
                "users": ", ".join(user_names) if user_names else "Unknown User",
                "agents": ", ".join(agent_names) if agent_names else "Unknown Agent"
            }
        
        logger.info(
            f"Successfully loaded conversation {conversation_id} "
            f"({result['message_count']} messages, {result['duration_minutes']}min)"
        )
        
        return result
    
    except ValueError:
        # Re-raise validation errors
        raise
    
    except SQLAlchemyError as e:
        logger.error(
            f"Database error fetching conversation {conversation_id}: {e}",
            exc_info=True
        )
        raise
    
    except Exception as e:
        logger.error(
            f"Unexpected error fetching conversation {conversation_id}: {e}",
            exc_info=True
        )
        raise RuntimeError(f"Failed to fetch conversation: {str(e)}")
    
    finally:
        db.close()

