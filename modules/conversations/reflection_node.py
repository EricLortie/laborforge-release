"""
Reflection Node for Conversation Graphs

Evaluates response quality and decides if retry is needed.
Integrates with quality evaluation service for self-correction loops.
"""

import logging
from typing import Dict, Any, Optional
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.conversations.extended_state import LaborForgeAgentState
from modules.conversations.quality_evaluation import (
    evaluate_response_quality,
    should_retry_response,
    generate_improved_prompt,
    extract_user_query
)

logger = logging.getLogger(__name__)


async def reflection_node(
    state: LaborForgeAgentState,
    config: Dict[str, Any],
    db: Session,
    agent: Agent,
    conversation: Conversation
) -> Dict[str, Any]:
    """
    Reflection node: Evaluate response quality and decide if retry is needed.
    
    This node:
    1. Extracts the last AI message (agent's response)
    2. Evaluates quality using QualityEvaluationService
    3. Decides if retry is needed based on quality threshold
    4. Generates improved prompt if retry is needed
    5. Updates state with quality score and retry decision
    
    Args:
        state: Current graph state
        config: LangGraph config
        db: Database session
        agent: Agent database model
        conversation: Conversation database model
    
    Returns:
        State updates with:
        - quality_score: float (0.0-1.0)
        - reflection_count: int (incremented)
        - should_retry: bool
        - improved_prompt: Optional[str] (if retry needed)
    """
    messages = state.get("messages", [])
    if not messages:
        logger.warning("Reflection node called with no messages")
        return {}
    
    # Get last AI message (agent's response)
    last_message = messages[-1]
    if not isinstance(last_message, AIMessage):
        logger.warning(f"Reflection node: Last message is not AIMessage, got {type(last_message)}")
        return {}
    
    # Skip reflection if message has tool calls (tools will be executed first)
    if hasattr(last_message, "tool_calls") and last_message.tool_calls:
        logger.debug("Reflection node: Message has tool calls, skipping reflection (will reflect after tools)")
        return {}
    
    # Get current reflection count
    reflection_count = state.get("reflection_count", 0)
    max_reflections = state.get("max_reflections", 2)  # Default: 2 retries max
    agent_threshold = state.get("quality_threshold", 0.7)  # Default: 0.7
    
    # Get configuration from agent/ecosystem settings
    reflection_config = _get_reflection_config(agent, conversation.ecosystem_id, db)
    if not reflection_config.get("enabled", False):
        logger.debug(f"Reflection disabled for agent {agent.id}, skipping")
        return {}
    
    # Override defaults from config
    max_reflections = reflection_config.get("max_reflections", max_reflections)
    agent_threshold = reflection_config.get("quality_threshold", agent_threshold)
    
    # Extract user query from conversation history
    user_query = extract_user_query(messages)

    # Determine response mode from conversation type
    # Internal conversations (agent-task, journal, agent-agent) expect tool-only outputs
    conv_type = conversation.conversation_type or "user-agent"
    conv_metadata = conversation.conversation_metadata or {}
    response_mode = conv_metadata.get("response_mode")
    if not response_mode:
        internal_types = {"agent-task", "journal", "agent-agent"}
        response_mode = "tool_outputs_only" if conv_type in internal_types else "text_required"

    # Evaluate response quality
    try:
        quality_metrics = evaluate_response_quality(
            response=last_message,
            user_query=user_query,
            conversation_history=messages,
            agent_provider=agent.provider or "unknown",
            response_mode=response_mode
        )
        
        quality_score = quality_metrics.overall_quality / 10.0  # Convert to 0-1 scale
        
        logger.info(
            f"Reflection node: Quality evaluation for agent {agent.id}: "
            f"overall={quality_score:.2f}, accuracy={quality_metrics.accuracy:.1f}/10, "
            f"completeness={quality_metrics.completeness:.1f}/10, "
            f"clarity={quality_metrics.clarity:.1f}/10, relevance={quality_metrics.relevance:.1f}/10"
        )
        
        # Decide if retry is needed
        should_retry, retry_reason = should_retry_response(
            quality_metrics=quality_metrics,
            reflection_count=reflection_count,
            max_reflections=max_reflections,
            agent_threshold=agent_threshold,
            response=last_message,
            response_mode=response_mode
        )
        
        if should_retry:
            logger.info(
                f"Reflection node: Retry needed (attempt {reflection_count + 1}/{max_reflections}): {retry_reason}"
            )
            
            # Generate improved prompt
            original_prompt = agent.instructions or agent.persona or f"You are {agent.name}."
            improved_prompt = generate_improved_prompt(
                original_prompt=original_prompt,
                quality_metrics=quality_metrics,
                user_query=user_query,
                previous_response=last_message.content if hasattr(last_message, "content") else str(last_message)
            )
            
            # Increment reflection count
            new_reflection_count = reflection_count + 1
            
            return {
                "quality_score": quality_score,
                "reflection_count": new_reflection_count,
                "should_retry": True,
                "improved_prompt": improved_prompt,
                "quality_metrics": quality_metrics.dict() if hasattr(quality_metrics, "dict") else quality_metrics.model_dump(),
                "retry_reason": retry_reason
            }
        else:
            logger.info(
                f"Reflection node: Quality acceptable (score: {quality_score:.2f}, threshold: {agent_threshold:.2f}). "
                f"Reason: {retry_reason}"
            )
            
            # Quality is acceptable, no retry needed
            return {
                "quality_score": quality_score,
                "reflection_count": reflection_count,  # Don't increment if not retrying
                "should_retry": False,
                "improved_prompt": None,
                "quality_metrics": quality_metrics.dict() if hasattr(quality_metrics, "dict") else quality_metrics.model_dump(),
                "retry_reason": retry_reason
            }
    
    except Exception as e:
        logger.error(f"Reflection node: Error evaluating quality: {e}", exc_info=True)
        # On error, don't retry (fail gracefully)
        return {
            "quality_score": None,
            "reflection_count": reflection_count,
            "should_retry": False,
            "improved_prompt": None,
            "retry_reason": f"Error during quality evaluation: {str(e)}"
        }


def _get_reflection_config(agent: Agent, ecosystem_id: int, db: Session) -> Dict[str, Any]:
    """
    Get reflection configuration from agent and ecosystem settings using cascading config pattern.
    
    Follows the platform's cascading configuration system where ecosystem settings inherit
    from the admin ecosystem (id=1) unless overridden.
    
    Hierarchy (following platform cascading config system):
    1. Hardcoded defaults (lowest priority, opt-in disabled by default)
    2. System ecosystem (id=1) settings - Admin ecosystem provides defaults for all ecosystems
    3. Ecosystem-level settings (ecosystem.settings.reflection) - Overrides system defaults
    4. Agent-level settings (agent.settings.reflection) - Highest priority, overrides all
    
    Args:
        agent: Agent database model
        ecosystem_id: Ecosystem ID
        db: Database session
    
    Returns:
        Reflection configuration dict with merged settings from all levels
    """
    from modules.models import Ecosystem
    
    # Hardcoded default configuration (opt-in, disabled by default)
    # This is the baseline that all ecosystems inherit from
    default_config = {
        "enabled": False,
        "quality_threshold": 0.7,
        "max_reflections": 2,
        "evaluation_dimensions": ["accuracy", "completeness", "clarity", "relevance"]
    }
    
    # Start with hardcoded defaults
    config = default_config.copy()
    
    # 1. Apply system ecosystem (id=1) defaults (admin ecosystem)
    # All ecosystems inherit from admin ecosystem unless overridden
    try:
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if system_ecosystem and system_ecosystem.settings:
            system_reflection = system_ecosystem.settings.get("reflection", {})
            if system_reflection:
                config.update(system_reflection)
                logger.debug("Applied system ecosystem (admin) reflection defaults: %s", system_reflection)
    except Exception as e:
        logger.warning("Failed to get system ecosystem reflection config: %s", e)
    
    # 2. Apply ecosystem-level overrides (if not system ecosystem itself)
    # This allows individual ecosystems to override admin ecosystem defaults
    if ecosystem_id != ADMIN_ECOSYSTEM_ID:
        try:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                ecosystem_reflection = ecosystem.settings.get("reflection", {})
                if ecosystem_reflection:
                    config.update(ecosystem_reflection)
                    logger.debug("Applied ecosystem %s reflection override: %s", ecosystem_id, ecosystem_reflection)
        except Exception as e:
            logger.warning("Failed to get ecosystem reflection config: %s", e)
    
    # 3. Apply agent-level overrides (highest priority)
    # Agents can override both ecosystem and system defaults
    try:
        if agent.settings:
            agent_reflection = agent.settings.get("reflection", {})
            if agent_reflection:
                config.update(agent_reflection)
                logger.debug("Applied agent %s reflection override: %s", agent.id, agent_reflection)
    except Exception as e:
        logger.warning("Failed to get agent reflection config: %s", e)
    
    return config


def create_reflection_node(
    db: Session,
    conversation: Conversation,
    agent: Agent
):
    """
    Create a reflection node function for a specific conversation/agent.
    
    This is a factory function that returns a node function with the
    necessary context (db, conversation, agent) bound.
    
    Args:
        db: Database session
        conversation: Conversation database model
        agent: Agent database model
    
    Returns:
        Node function that can be added to a LangGraph StateGraph
    """
    async def reflection_node_func(
        state: LaborForgeAgentState,
        config: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """
        Reflection node function with bound context.
        
        Args:
            state: Current graph state
            config: LangGraph config
        
        Returns:
            State updates
        """
        return await reflection_node(
            state=state,
            config=config or {},
            db=db,
            agent=agent,
            conversation=conversation
        )
    
    return reflection_node_func

