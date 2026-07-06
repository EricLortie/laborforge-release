"""
Conversation Workflow Factory

Creates and links LangGraph workflows to multi-agent conversations.
Maps conversation types to workflow templates and instantiates them.
"""

import logging
import uuid
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session
from datetime import datetime

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Conversation, LangGraphWorkflow, Agent
from modules.workflows.compiler import WorkflowCompiler

logger = logging.getLogger(__name__)


# Map conversation types to workflow slugs
CONVERSATION_TYPE_TO_WORKFLOW = {
    "supervised-group": "supervised-agent-team",
    "network-group": "agent-network-conversation",
    "mixed-group": "mixed-human-agent-collaboration",
    "agent-agent": "supervised-agent-team",  # Use supervised for simple agent-agent
}


class ConversationWorkflowFactory:
    """
    Factory for creating workflows from conversations.
    
    Links multi-agent conversations to LangGraph workflows for proper orchestration.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def create_workflow_for_conversation(
        self,
        conversation: Conversation,
        agent_ids: List[int]
    ) -> Optional[LangGraphWorkflow]:
        """
        Create a workflow instance for a multi-agent conversation.
        
        Args:
            conversation: Conversation to create workflow for
            agent_ids: List of agent IDs participating
        
        Returns:
            Created LangGraphWorkflow instance
        """
        try:
            # Get workflow template slug
            workflow_slug = CONVERSATION_TYPE_TO_WORKFLOW.get(conversation.conversation_type)
            if not workflow_slug:
                logger.warning(
                    f"No workflow template for conversation type {conversation.conversation_type}"
                )
                return None
            
            # Get template workflow (from admin ecosystem - system workflows)
            template = self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                LangGraphWorkflow.slug == workflow_slug,
                LangGraphWorkflow.is_active == True
            ).first()

            if not template:
                logger.error(f"Workflow template '{workflow_slug}' not found in ecosystem {ADMIN_ECOSYSTEM_ID}")
                return None
            
            # Build initial state from conversation
            initial_state = self._build_initial_state(conversation, agent_ids)
            
            # Create workflow instance for this conversation's ecosystem
            # Note: initial_state stored in input_schema for workflow state initialization
            workflow = LangGraphWorkflow(
                ecosystem_id=conversation.ecosystem_id,
                name=f"{conversation.title} - Workflow",
                slug=f"conversation-{conversation.id}-workflow",
                description=f"Orchestration workflow for conversation {conversation.id}",
                reactflow_definition=template.reactflow_definition,
                langgraph_definition=template.langgraph_definition,
                is_active=True,
                is_public=False,  # Conversation-specific
                input_schema=initial_state,  # Store initial state as input schema
                timeout_seconds=template.timeout_seconds,
                max_retries=template.max_retries,
                created_by_user_id=conversation.created_by_user_id,
                version=1
            )
            
            self.db.add(workflow)
            self.db.flush()
            
            logger.info(
                f"Created workflow {workflow.id} for conversation {conversation.id} "
                f"using template '{workflow_slug}'"
            )
            
            return workflow
        
        except Exception as e:
            logger.error(
                f"Failed to create workflow for conversation {conversation.id}: {e}",
                exc_info=True
            )
            return None
    
    def _build_initial_state(
        self,
        conversation: Conversation,
        agent_ids: List[int]
    ) -> Dict[str, Any]:
        """
        Build initial workflow state from conversation.
        
        Args:
            conversation: Conversation to build state from
            agent_ids: List of participating agent IDs
        
        Returns:
            Initial state dict for workflow
        """
        # Get conversation metadata
        metadata = conversation.conversation_metadata or {}
        objective = metadata.get("objective", "Complete the conversation task")
        
        # Build participant info
        participants = []
        for agent_id in agent_ids:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent:
                participants.append({
                    "id": agent.id,
                    "type": "agent",
                    "name": agent.name,
                    "slug": agent.slug,
                    "persona": agent.persona
                })
        
        # Initial state for workflow
        state = {
            "conversation_id": conversation.id,
            "conversation_objective": objective,
            "conversation_type": conversation.conversation_type,
            "ecosystem_id": conversation.ecosystem_id,
            "participant_agent_ids": agent_ids,
            "participants": participants,
            "messages": [],
            "current_turn": 0,
            "max_turns": conversation.conversation_rules.get("max_turns", 20) if conversation.conversation_rules else 20,
            "is_complete": False,
            "orchestrator_agent_id": conversation.supervisor_agent_id,
            "routing_mode": conversation.orchestration_mode,
        }
        
        # Add conversation-specific config
        # Ensure conversation_rules is a dict (not a property or function)
        if conversation.conversation_rules:
            if isinstance(conversation.conversation_rules, dict):
                state["conversation_rules"] = conversation.conversation_rules
            else:
                # Try to convert to dict if it's not already
                try:
                    state["conversation_rules"] = dict(conversation.conversation_rules)
                except (TypeError, ValueError):
                    logger.warning(
                        f"conversation_rules is not a dict for conversation {conversation.id}, "
                        f"type: {type(conversation.conversation_rules)}"
                    )
                    state["conversation_rules"] = {}
        
        return state
    
    def link_workflow_to_conversation(
        self,
        conversation: Conversation,
        workflow: LangGraphWorkflow
    ):
        """
        Link a workflow to a conversation.
        
        Args:
            conversation: Conversation to link
            workflow: Workflow to link
        """
        conversation.workflow_id = workflow.id
        self.db.flush()
        
        logger.info(f"Linked workflow {workflow.id} to conversation {conversation.id}")
    
    def get_or_create_workflow(
        self,
        conversation: Conversation,
        agent_ids: List[int]
    ) -> Optional[LangGraphWorkflow]:
        """
        Get existing workflow or create new one for conversation.
        
        Args:
            conversation: Conversation to get/create workflow for
            agent_ids: List of participating agent IDs
        
        Returns:
            Workflow instance or None
        """
        # Check if conversation already has a workflow
        if conversation.workflow_id:
            workflow = self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == conversation.workflow_id
            ).first()
            if workflow:
                logger.info(f"Using existing workflow {workflow.id} for conversation {conversation.id}")
                return workflow
        
        # Create new workflow
        workflow = self.create_workflow_for_conversation(conversation, agent_ids)
        if workflow:
            self.link_workflow_to_conversation(conversation, workflow)
        
        return workflow

