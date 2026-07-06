"""
Conversation Analysis Task Factory

Factory functions for creating conversation analysis tasks with proper configuration.
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session
import uuid

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Task, TaskStatus, TaskPriority, TaskType, TaskCategory, Agent, Conversation
from modules.conversations.analysis_templates import get_analysis_prompt
from modules.conversations.analysis_config import AnalysisConfigManager

logger = logging.getLogger(__name__)


def create_analysis_task(
    db: Session,
    conversation_id: int,
    user_message: str,
    agent_message: str,
    trigger_reason: str = "Scheduled analysis",
    analysis_depth: Optional[str] = None,
    priority: str = TaskPriority.NORMAL.value,
    requires_approval: bool = False
) -> Optional[Task]:
    """
    Factory function for creating conversation analysis tasks.
    
    This creates a properly configured task that will be executed by the
    Summarizer agent via _execute_agent_task().
    
    Args:
        db: Database session
        conversation_id: Conversation to analyze
        user_message: User's message
        agent_message: Agent's response
        trigger_reason: Why analysis was triggered
        analysis_depth: 'quick', 'standard', or 'deep' (None = use ecosystem config)
        priority: Task priority
        requires_approval: Whether task requires approval before execution
    
    Returns:
        Created Task or None if failed
    """
    try:
        # Get conversation and agent info
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            logger.error(f"Conversation {conversation_id} not found")
            return None
        
        agent = conversation.agent
        ecosystem_id = conversation.ecosystem_id
        
        # Get analysis config for ecosystem
        config = AnalysisConfigManager.get_config(db, ecosystem_id)
        
        # Determine analysis depth
        if analysis_depth is None:
            analysis_depth = config.analysis_depth
        
        # Resolve the Summarizer (admin system agent), falling back to the
        # admin ecosystem's primary agent on single-agent / solo installs.
        from modules.services.entity_management.agent_service import AgentService

        summarizer = AgentService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID).resolve_role_agent(
            "summarizer"
        )

        if not summarizer:
            logger.error("Summarizer agent not found - cannot create analysis task")
            return None
        
        # Get appropriate prompt template
        template_name = analysis_depth  # 'quick', 'standard', or 'deep'
        
        # Count messages in conversation
        from modules.models import Message
        message_count = db.query(Message).filter(Message.conversation_id == conversation_id).count()
        
        # Generate analysis prompt
        analysis_prompt = get_analysis_prompt(
            template_name=template_name,
            conversation_id=conversation_id,
            agent_name=agent.name,
            ecosystem_name=conversation.ecosystem.name if conversation.ecosystem else "Unknown",
            ecosystem_id=ecosystem_id,  # Pass ecosystem_id for cascading config
            message_count=message_count,
            user_message=user_message,
            agent_message=agent_message,
            trigger_reason=trigger_reason
        )
        
        # Create task using centralized TaskService
        from modules.services.task_service import TaskService, DedupeStrategy

        service = TaskService(db)
        result = service.create_task(
            task_type=TaskType.AGENT.value,
            dedupe_strategy=DedupeStrategy.NONE,  # Allow multiple analyses
            ecosystem_id=ecosystem_id,
            created_by="system",
            description=f"Analyze conversation {conversation_id} ({analysis_depth} analysis)",
            provider="system",
            action_type="conversation_analysis",
            priority=priority,
            task_category=TaskCategory.ANALYSIS.value,
            source_conversation_id=conversation_id,
            function_name="conversation_analysis",
            function_params={},
            input_data={
                "agent_id": summarizer.id,
                "message": analysis_prompt,
                "conversation_type": "conversation_analysis",
                "source_conversation_id": conversation_id,
                "analysis_depth": analysis_depth,
                "trigger_reason": trigger_reason
            },
            task_metadata={
                "source_conversation_id": conversation_id,
                "source_agent_id": agent.id,
                "source_agent_name": agent.name,
                "analysis_depth": analysis_depth,
                "trigger_reason": trigger_reason,
                "auto_escalate_to_admin": config.auto_escalate_to_admin,
                "auto_escalate_to_robopsychologist": config.auto_escalate_to_robopsychologist
            },
        )

        if not result.created or not result.task:
            logger.error(f"Failed to create analysis task: {result.skip_reason}")
            return None

        task = result.task
        
        logger.info(
            f"[ANALYSIS_FACTORY] Created analysis task | "
            f"task_id={task.task_id} | conversation_id={conversation_id} | "
            f"depth={analysis_depth} | summarizer_id={summarizer.id}"
        )
        
        return task
        
    except Exception as e:
        logger.error(f"Failed to create analysis task for conversation {conversation_id}: {e}", exc_info=True)
        return None


def create_performance_review_task(
    db: Session,
    conversation_id: int,
    agent_id: int,
    user_message: str,
    agent_message: str,
    trigger_reason: str = "Performance issue detected",
    priority: str = TaskPriority.HIGH.value
) -> Optional[Task]:
    """
    Create a performance review task for an agent.
    
    This is typically triggered when agent_performance_issue flag is set
    during conversation analysis.
    
    Args:
        db: Database session
        conversation_id: Conversation with performance issue
        agent_id: Agent that needs review
        user_message: User's message
        agent_message: Agent's problematic response
        trigger_reason: Why review was triggered
        priority: Task priority (default HIGH)
    
    Returns:
        Created Task or None if failed
    """
    try:
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            logger.error(f"Agent {agent_id} not found")
            return None
        
        # Resolve the Robopsychologist (admin system agent), falling back to
        # the admin ecosystem's primary agent on single-agent / solo installs
        # (where the one agent self-reviews). Replaces the old manual
        # robopsychologist -> summarizer -> None fallback chain.
        from modules.services.entity_management.agent_service import AgentService

        robopsychologist = AgentService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID).resolve_role_agent(
            "robopsychologist"
        )

        if not robopsychologist:
            logger.error("No system agent available for performance review")
            return None
        
        # Generate performance review prompt
        review_prompt = get_analysis_prompt(
            template_name="performance_review",
            conversation_id=conversation_id,
            agent_name=agent.name,
            user_message=user_message,
            agent_message=agent_message,
            trigger_reason=trigger_reason
        )
        
        # Create task using centralized TaskService
        from modules.services.task_service import TaskService, DedupeStrategy

        service = TaskService(db)
        result = service.create_task(
            task_type=TaskType.AGENT.value,
            dedupe_strategy=DedupeStrategy.NONE,
            ecosystem_id=agent.ecosystem_id,
            created_by="system",
            description=f"Performance review for {agent.name} (Conversation {conversation_id})",
            provider="system",
            action_type="agent_performance_review",
            priority=priority,
            task_category=TaskCategory.ANALYSIS.value,
            source_conversation_id=conversation_id,
            function_name="conversation_analysis",
            function_params={},
            input_data={
                "agent_id": robopsychologist.id,
                "message": review_prompt,
                "conversation_type": "agent-agent",
                "source_conversation_id": conversation_id,
                "reviewed_agent_id": agent_id,
                "trigger_reason": trigger_reason
            },
            task_metadata={
                "source_conversation_id": conversation_id,
                "reviewed_agent_id": agent_id,
                "reviewed_agent_name": agent.name,
                "review_type": "performance",
                "trigger_reason": trigger_reason
            },
        )

        if not result.created or not result.task:
            logger.error(f"Failed to create performance review task: {result.skip_reason}")
            return None

        task = result.task
        
        logger.info(
            f"[ANALYSIS_FACTORY] Created performance review task | "
            f"task_id={task.task_id} | agent={agent.name} | "
            f"reviewer={robopsychologist.name}"
        )
        
        return task
        
    except Exception as e:
        logger.error(f"Failed to create performance review task: {e}", exc_info=True)
        return None


def create_escalation_task(
    db: Session,
    conversation_id: int,
    user_message: str,
    agent_message: str,
    escalation_reason: str,
    severity: str = "medium",
    priority: str = TaskPriority.HIGH.value
) -> Optional[Task]:
    """
    Create an escalation task for Admin Agent.
    
    This is triggered when escalation_required flag is set during analysis.
    
    Args:
        db: Database session
        conversation_id: Conversation requiring escalation
        user_message: User's message
        agent_message: Agent's response
        escalation_reason: Why escalation is needed
        severity: 'low', 'medium', 'high', 'critical'
        priority: Task priority (default HIGH)
    
    Returns:
        Created Task or None if failed
    """
    try:
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            logger.error(f"Conversation {conversation_id} not found")
            return None
        
        # Get Admin Agent
        admin_agent = db.query(Agent).filter(
            Agent.slug == "admin-agent",
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Agent.is_platform_agent == True,
        ).first()
        
        if not admin_agent:
            logger.error("Admin Agent not found - cannot create escalation task")
            return None
        
        # Generate escalation prompt
        escalation_prompt = get_analysis_prompt(
            template_name="escalation_check",
            conversation_id=conversation_id,
            agent_name=conversation.agent.name,
            user_message=user_message,
            agent_message=agent_message,
            trigger_reason=escalation_reason
        )
        
        # Map severity to priority
        severity_priority_map = {
            "low": TaskPriority.NORMAL.value,
            "medium": TaskPriority.HIGH.value,
            "high": TaskPriority.URGENT.value,
            "critical": TaskPriority.URGENT.value
        }
        task_priority = severity_priority_map.get(severity, priority)
        
        # Create task using centralized TaskService
        from modules.services.task_service import TaskService, DedupeStrategy

        service = TaskService(db)
        result = service.create_task(
            task_type=TaskType.AGENT.value,
            dedupe_strategy=DedupeStrategy.NONE,
            ecosystem_id=conversation.ecosystem_id,
            created_by="system",
            description=f"ESCALATION ({severity}): Conversation {conversation_id} - {escalation_reason[:100]}",
            provider="system",
            action_type="escalation_review",
            priority=task_priority,
            task_category=TaskCategory.ESCALATION.value,
            source_conversation_id=conversation_id,
            function_name="conversation_analysis",
            function_params={},
            input_data={
                "agent_id": admin_agent.id,
                "message": escalation_prompt,
                "conversation_type": "agent-agent",
                "source_conversation_id": conversation_id,
                "escalation_reason": escalation_reason,
                "severity": severity
            },
            task_metadata={
                "source_conversation_id": conversation_id,
                "escalation_reason": escalation_reason,
                "severity": severity,
                "requires_immediate_attention": severity in ["high", "critical"]
            },
        )

        if not result.created or not result.task:
            logger.error(f"Failed to create escalation task: {result.skip_reason}")
            return None

        task = result.task
        
        logger.info(
            f"[ANALYSIS_FACTORY] Created escalation task | "
            f"task_id={task.task_id} | conversation_id={conversation_id} | "
            f"severity={severity} | admin_agent_id={admin_agent.id}"
        )
        
        return task
        
    except Exception as e:
        logger.error(f"Failed to create escalation task: {e}", exc_info=True)
        return None

