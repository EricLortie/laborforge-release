"""
Analysis Context Formatter - Prepare conversation data for Summarizer agent.

This module formats conversation data into a structure optimized for
LLM-based analysis and summarization.
"""

import logging
from typing import Dict, Any, List
from datetime import datetime

logger = logging.getLogger(__name__)


async def prepare_analysis_context(
    conversation_data: Dict[str, Any],
    analyze_full_history: bool,
    trigger_reason: str
) -> Dict[str, Any]:
    """
    Format conversation data for Summarizer agent consumption.
    
    This function transforms raw conversation data into a structured format
    that's optimized for LLM analysis, including:
    - Formatted message history (with role labels)
    - Participant context
    - Timing and metadata
    - Analysis hints based on trigger reason
    
    Args:
        conversation_data: Raw conversation data from conversation_loader
        analyze_full_history: Whether to include all messages or just recent
        trigger_reason: Why this analysis was triggered (first_reply, completion, etc.)
    
    Returns:
        Dictionary containing:
        - conversation_id: ID of conversation
        - messages_formatted: Human-readable message history
        - participants: Formatted participant names
        - message_count: Total message count
        - duration_minutes: Conversation duration
        - trigger_reason: Why analysis was triggered
        - analysis_hints: Suggested focus areas based on trigger
        - metadata: Additional context
    
    Example:
        context = await prepare_analysis_context(
            conversation_data={...},
            analyze_full_history=True,
            trigger_reason="first_reply"
        )
        # Returns formatted context ready for LLM prompt
    """
    try:
        logger.debug(
            f"Preparing analysis context for conversation "
            f"{conversation_data.get('conversation_id')} "
            f"(trigger={trigger_reason}, full_history={analyze_full_history})"
        )
        
        conversation_id = conversation_data.get("conversation_id")
        messages = conversation_data.get("messages", [])
        
        # Determine message selection strategy
        if not analyze_full_history and len(messages) > 10:
            # For quick analysis, take first 3 and last 7 messages
            selected_messages = messages[:3] + messages[-7:]
            analysis_scope = "partial"
        else:
            selected_messages = messages
            analysis_scope = "full"
        
        # Format messages for LLM consumption
        messages_formatted = _format_messages_for_llm(selected_messages)
        
        # Extract participant information
        participants_data = conversation_data.get("participants", {})
        participants_formatted = conversation_data.get("participants_formatted", {})
        
        # Generate analysis hints based on trigger reason
        analysis_hints = _generate_analysis_hints(
            trigger_reason=trigger_reason,
            message_count=conversation_data.get("message_count", 0),
            duration_minutes=conversation_data.get("duration_minutes", 0),
            is_system_only=conversation_data.get("is_system_only", False)
        )
        
        # Build result
        result = {
            "conversation_id": conversation_id,
            "messages_formatted": messages_formatted,
            "message_count": len(selected_messages),
            "total_message_count": len(messages),
            "analysis_scope": analysis_scope,
            "participants": participants_formatted,
            "participants_details": participants_data,
            "duration_minutes": conversation_data.get("duration_minutes", 0),
            "trigger_reason": trigger_reason,
            "analysis_hints": analysis_hints,
            "created_at": conversation_data.get("created_at"),
            "updated_at": conversation_data.get("updated_at"),
            "is_system_only": conversation_data.get("is_system_only", False),
            "status": conversation_data.get("status", "active"),
        }
        
        logger.info(
            f"Prepared analysis context for conversation {conversation_id}: "
            f"{result['message_count']}/{result['total_message_count']} messages, "
            f"scope={analysis_scope}"
        )
        
        return result
    
    except Exception as e:
        logger.error(
            f"Failed to prepare analysis context: {e}",
            exc_info=True
        )
        raise RuntimeError(f"Failed to prepare analysis context: {str(e)}")


def _format_messages_for_llm(messages: List[Dict[str, Any]]) -> str:
    """
    Format messages into a readable conversation transcript.
    
    Args:
        messages: List of message dictionaries
    
    Returns:
        Formatted string suitable for LLM prompt
    """
    if not messages:
        return "(No messages in conversation)"
    
    formatted_lines = []
    
    for i, msg in enumerate(messages, 1):
        role = msg.get("role", "unknown").upper()
        content = msg.get("content", "").strip()
        timestamp = msg.get("created_at", "")
        
        # Format timestamp if available
        time_str = ""
        if timestamp:
            try:
                dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                time_str = f" [{dt.strftime('%H:%M:%S')}]"
            except:
                pass
        
        # Truncate very long messages
        if len(content) > 2000:
            content = content[:1997] + "..."
        
        formatted_lines.append(f"{i}. {role}{time_str}:")
        formatted_lines.append(f"   {content}")
        formatted_lines.append("")  # Blank line between messages
    
    return "\n".join(formatted_lines)


def _generate_analysis_hints(
    trigger_reason: str,
    message_count: int,
    duration_minutes: float,
    is_system_only: bool
) -> List[str]:
    """
    Generate analysis hints based on conversation characteristics.
    
    Args:
        trigger_reason: Why analysis was triggered
        message_count: Number of messages
        duration_minutes: Conversation duration
        is_system_only: Whether only system messages exist
    
    Returns:
        List of hints for the Summarizer agent
    """
    hints = []
    
    # Trigger-specific hints
    if trigger_reason == "first_reply":
        hints.append("This is an early assessment after the first agent reply")
        hints.append("Focus on initial user intent and agent's approach")
    elif trigger_reason == "conversation_complete":
        hints.append("This conversation has completed - provide comprehensive analysis")
        hints.append("Evaluate overall effectiveness and user satisfaction")
    elif trigger_reason == "manual":
        hints.append("Manual analysis requested - be thorough")
    elif trigger_reason == "retroactive":
        hints.append("Retroactive analysis of existing conversation")
    
    # Message count hints
    if message_count < 3:
        hints.append("Very brief conversation - may be incomplete")
    elif message_count > 20:
        hints.append("Extended conversation - focus on overall arc and key outcomes")
    
    # Duration hints
    if duration_minutes < 2:
        hints.append("Quick exchange - likely simple query or single-turn interaction")
    elif duration_minutes > 30:
        hints.append("Long conversation - user may have had complex needs or frustrations")
    
    # System-only warning
    if is_system_only:
        hints.append("WARNING: This appears to be a system-only conversation with no user messages")
        hints.append("Analysis may be limited or not relevant")
    
    # Always include quality check hint
    hints.append("Assess whether user's needs were met and agent performed effectively")
    
    return hints

