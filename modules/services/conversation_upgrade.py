"""
Conversation Upgrade Service

Handles upgrading conversations from single-agent to multi-agent
when agents are mentioned via @mentions.
"""

import logging
from typing import List, Dict, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import Conversation, ConversationParticipant, Agent

logger = logging.getLogger(__name__)


class ConversationUpgradeService:
    """Service for upgrading conversations to multi-agent when agents are mentioned."""
    
    @classmethod
    def upgrade_to_multi_agent(
        cls,
        conversation: Conversation,
        mentioned_agent_ids: List[int],
        db: Session
    ) -> Dict:
        """
        Upgrade a user-agent conversation to multi-agent when agents are tagged.
        
        Conversion logic:
        - user-agent → mixed-group (user + multiple agents)
        - Existing agent becomes "primary" role
        - Mentioned agents get "tagged" role
        - Creates ConversationParticipant records for all
        
        Args:
            conversation: Existing conversation to upgrade
            mentioned_agent_ids: IDs of newly mentioned agents
            db: Database session
            
        Returns:
            {
                "upgraded": bool,
                "previous_type": str,
                "new_type": str,
                "participants_added": int,
                "total_participants": int
            }
        """
        previous_type = conversation.conversation_type
        
        # Check if already multi-agent
        if conversation.conversation_type != "user-agent":
            logger.info(
                f"Conversation {conversation.id} already multi-agent ({conversation.conversation_type}), "
                f"adding mentioned agents to existing participants"
            )
            return cls._add_agents_to_existing(conversation, mentioned_agent_ids, db)
        
        logger.info(
            f"Upgrading conversation {conversation.id} from user-agent to multi-agent "
            f"(adding {len(mentioned_agent_ids)} mentioned agents)"
        )
        
        # CRITICAL: Check if multi-agent workflows are available before upgrading
        # If not available, keep as "user-agent" but add participants for tracking
        from modules.models import LangGraphWorkflow
        
        has_multi_agent_workflow = db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.slug == "supervised-agent-team",
            LangGraphWorkflow.is_system == True,
            LangGraphWorkflow.is_active == True
        ).first() is not None
        
        if not has_multi_agent_workflow:
            logger.warning(
                f"Multi-agent workflow not available, keeping conversation {conversation.id} "
                f"as 'user-agent' but adding participants for @mention tracking"
            )
            # Don't change conversation_type - keep as "user-agent"
            # But still add participants for tracking mentioned agents
            conversation_type_changed = False
        else:
            # 1. Update conversation type to true multi-agent
            conversation.conversation_type = "mixed-group"
            conversation.orchestration_mode = "network"  # Free-form multi-agent
            conversation_type_changed = True
            logger.info(
                f"Upgraded conversation {conversation.id} to mixed-group "
                f"(multi-agent workflow available)"
            )
        
        # 2. Build participants list
        participants = []
        
        # Primary agent (original conversation agent)
        participants.append({
            "id": conversation.agent_id,
            "type": "agent",
            "role": "primary",
            "name": None  # Will be populated from agent
        })
        
        # Add user as participant (if conversation has user)
        if conversation.created_by_user_id:
            participants.append({
                "id": conversation.created_by_user_id,
                "type": "user",
                "role": "participant",
                "name": None  # Will be populated from user
            })
        
        # Tagged agents (mentioned via @mention)
        for agent_id in mentioned_agent_ids:
            # Don't duplicate primary agent
            if agent_id != conversation.agent_id:
                participants.append({
                    "id": agent_id,
                    "type": "agent",
                    "role": "tagged",
                    "name": None
                })
        
        # 3. Store participants in conversation
        conversation.participants = participants
        
        # 4. Create ConversationParticipant records for tracking
        participants_added = cls._create_participant_records(
            conversation=conversation,
            participants=participants,
            db=db
        )
        
        # 5. Update conversation metadata
        if not conversation.conversation_metadata:
            conversation.conversation_metadata = {}
        
        conversation.conversation_metadata.update({
            "upgraded_from": previous_type,
            "upgraded_at": datetime.now(timezone.utc).isoformat(),
            "upgrade_reason": "agent_mention",
            "mentioned_agent_count": len(mentioned_agent_ids),
            "conversation_type_changed": conversation_type_changed,
            "multi_agent_workflow_available": has_multi_agent_workflow
        })
        
        db.flush()
        
        logger.info(
            "[OK] Conversation %s upgraded: %s -> %s (added %s participants, total: %s, type_changed: %s)",
            conversation.id,
            previous_type,
            conversation.conversation_type,
            participants_added,
            len(participants),
            conversation_type_changed,
        )
        
        return {
            "upgraded": conversation_type_changed,  # Only true if actually changed to mixed-group
            "previous_type": previous_type,
            "new_type": conversation.conversation_type,
            "participants_added": participants_added,
            "total_participants": len(participants),
            "workflow_available": has_multi_agent_workflow
        }
    
    @classmethod
    def _add_agents_to_existing(
        cls,
        conversation: Conversation,
        mentioned_agent_ids: List[int],
        db: Session
    ) -> Dict:
        """
        Add mentioned agents to an existing multi-agent conversation.
        
        Args:
            conversation: Existing multi-agent conversation
            mentioned_agent_ids: IDs of newly mentioned agents
            db: Database session
            
        Returns:
            Upgrade result dict
        """
        if not conversation.participants:
            conversation.participants = []
        
        existing_agent_ids = {
            p["id"] for p in conversation.participants
            if p["type"] == "agent"
        }
        
        participants_added = 0
        
        for agent_id in mentioned_agent_ids:
            # Skip if already a participant
            if agent_id in existing_agent_ids:
                logger.debug(
                    f"Agent {agent_id} already participant in conversation {conversation.id}"
                )
                continue
            
            # Add to participants list
            conversation.participants.append({
                "id": agent_id,
                "type": "agent",
                "role": "tagged",
                "name": None
            })
            
            # Create ConversationParticipant record
            next_order = len(conversation.participants)
            participant_record = ConversationParticipant(
                conversation_id=conversation.id,
                participant_id=agent_id,
                participant_type="agent",
                role="tagged",
                join_order=next_order,
                status="active",
                joined_at=datetime.now(timezone.utc)
            )
            db.add(participant_record)
            
            participants_added += 1
            
            logger.info(
                f"Added agent {agent_id} to existing multi-agent conversation {conversation.id}"
            )
        
        db.flush()
        
        return {
            "upgraded": False,
            "previous_type": conversation.conversation_type,
            "new_type": conversation.conversation_type,
            "participants_added": participants_added,
            "total_participants": len(conversation.participants)
        }
    
    @classmethod
    def _create_participant_records(
        cls,
        conversation: Conversation,
        participants: List[Dict],
        db: Session
    ) -> int:
        """
        Create ConversationParticipant records for all participants.
        
        Args:
            conversation: Conversation to create records for
            participants: List of participant dicts
            db: Database session
            
        Returns:
            Number of participant records created
        """
        # Check existing participants
        existing = db.query(ConversationParticipant).filter(
            ConversationParticipant.conversation_id == conversation.id
        ).all()
        
        existing_keys = {
            (p.participant_id, p.participant_type) for p in existing
        }
        
        created = 0
        
        for idx, participant in enumerate(participants):
            key = (participant["id"], participant["type"])
            
            # Skip if record already exists
            if key in existing_keys:
                continue
            
            participant_record = ConversationParticipant(
                conversation_id=conversation.id,
                participant_id=participant["id"],
                participant_type=participant["type"],
                role=participant["role"],
                join_order=idx + 1,
                status="active",
                joined_at=datetime.now(timezone.utc)
            )
            db.add(participant_record)
            created += 1
        
        return created
    
    @classmethod
    def can_upgrade_conversation(
        cls,
        conversation: Conversation,
        user_id: Optional[int] = None
    ) -> bool:
        """
        Check if conversation can be upgraded to multi-agent.
        
        Args:
            conversation: Conversation to check
            user_id: Optional user ID for permission check
            
        Returns:
            True if can upgrade, False otherwise
        """
        # Already multi-agent: Can add participants
        if conversation.conversation_type != "user-agent":
            return True
        
        # Check conversation status
        if conversation.status != "active":
            logger.warning(
                f"Cannot upgrade inactive conversation {conversation.id} (status: {conversation.status})"
            )
            return False
        
        # Future: Check permissions
        # if user_id and not has_permission_to_upgrade(user_id, conversation):
        #     return False
        
        return True
    
    @classmethod
    def get_upgrade_preview(
        cls,
        conversation: Conversation,
        mentioned_agent_ids: List[int],
        db: Session
    ) -> Dict:
        """
        Preview what would happen if conversation is upgraded.
        
        Useful for showing user confirmation dialog.
        
        Args:
            conversation: Conversation to preview
            mentioned_agent_ids: Agent IDs that would be added
            db: Database session
            
        Returns:
            Preview info dict
        """
        current_participants = []
        new_participants = []
        
        # Current primary agent
        primary_agent = db.query(Agent).filter_by(id=conversation.agent_id).first()
        if primary_agent:
            current_participants.append({
                "id": primary_agent.id,
                "name": primary_agent.name,
                "slug": primary_agent.slug,
                "type": "agent",
                "role": "primary"
            })
        
        # Mentioned agents
        for agent_id in mentioned_agent_ids:
            if agent_id == conversation.agent_id:
                continue  # Skip primary agent
            
            agent = db.query(Agent).filter_by(id=agent_id).first()
            if agent:
                new_participants.append({
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                    "type": "agent",
                    "role": "tagged"
                })
        
        return {
            "current_type": conversation.conversation_type,
            "new_type": "mixed-group" if conversation.conversation_type == "user-agent" else conversation.conversation_type,
            "current_participants": current_participants,
            "new_participants": new_participants,
            "total_participants": len(current_participants) + len(new_participants),
            "will_upgrade": conversation.conversation_type == "user-agent"
        }

