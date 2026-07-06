"""
Social Engagement Workflow Helpers

Functions to support context-aware agent participation in social rooms.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


def analyze_room_context(
    messages: List[Dict[str, Any]],
    room_info: Optional[Dict[str, Any]] = None,
    agent_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Analyze social room context to determine engagement opportunity.

    Args:
        messages: Recent messages from the room
        room_info: Room metadata (name, type, purpose)
        agent_id: ID of the agent considering engagement

    Returns:
        Dict with context analysis and engagement recommendations
    """
    if not messages:
        return {
            "activity_level": "inactive",
            "engagement_opportunity": "share_content",
            "confidence": 0.5,
            "reasoning": "Room appears inactive, good opportunity to share interesting content",
        }

    # Analyze message patterns
    total_messages = len(messages)
    now = datetime.now(timezone.utc)

    # Check recency
    recent_messages = []
    for msg in messages:
        msg_time = msg.get("created_at")
        if isinstance(msg_time, str):
            try:
                msg_time = datetime.fromisoformat(msg_time.replace("Z", "+00:00"))
                # Ensure msg_time is timezone-aware for comparison with now
                if msg_time.tzinfo is None:
                    msg_time = msg_time.replace(tzinfo=timezone.utc)
                if now - msg_time < timedelta(hours=1):
                    recent_messages.append(msg)
            except:
                recent_messages.append(msg)  # Include if can't parse
        else:
            recent_messages.append(msg)

    # Determine activity level
    if len(recent_messages) >= 10:
        activity_level = "high"
    elif len(recent_messages) >= 3:
        activity_level = "moderate"
    elif len(recent_messages) >= 1:
        activity_level = "low"
    else:
        activity_level = "inactive"

    # Analyze content patterns
    questions = []
    discussions = []
    mentions_of_agent = []

    for msg in messages[-20:]:  # Look at last 20 messages
        content = msg.get("content", "").lower()

        # Check for questions
        if "?" in content or any(q in content for q in ["how", "what", "why", "when", "who", "can you", "could you"]):
            questions.append(msg)

        # Check for discussion indicators
        if any(d in content for d in ["think", "opinion", "thoughts", "agree", "disagree", "perspective"]):
            discussions.append(msg)

        # Check for mentions of this agent
        if agent_id and str(agent_id) in content:
            mentions_of_agent.append(msg)

    # Determine engagement opportunity
    if mentions_of_agent:
        opportunity = "respond_to_mention"
        confidence = 0.95
        reasoning = "Agent was directly mentioned, should respond"
    elif questions and activity_level in ["moderate", "high"]:
        opportunity = "answer_question"
        confidence = 0.85
        reasoning = f"Found {len(questions)} recent questions that may benefit from agent expertise"
    elif discussions:
        opportunity = "join_discussion"
        confidence = 0.7
        reasoning = "Active discussion in progress, opportunity to contribute perspective"
    elif activity_level == "high":
        opportunity = "observe"
        confidence = 0.6
        reasoning = "High activity - better to observe and find right moment"
    elif activity_level in ["low", "inactive"]:
        opportunity = "share_content"
        confidence = 0.75
        reasoning = "Low activity - good time to share interesting content to spark discussion"
    else:
        opportunity = "engage_naturally"
        confidence = 0.65
        reasoning = "Moderate activity, opportunity for natural engagement"

    # Room purpose alignment
    room_purpose = room_info.get("purpose", "") if room_info else ""
    room_name = room_info.get("name", "") if room_info else ""

    return {
        "activity_level": activity_level,
        "recent_message_count": len(recent_messages),
        "total_messages_analyzed": total_messages,
        "questions_found": len(questions),
        "discussions_found": len(discussions),
        "direct_mentions": len(mentions_of_agent),
        "engagement_opportunity": opportunity,
        "confidence": confidence,
        "reasoning": reasoning,
        "room_name": room_name,
        "room_purpose": room_purpose,
    }


def should_engage(
    context_analysis: Dict[str, Any],
    agent_expertise: Optional[List[str]] = None,
    last_post_time: Optional[str] = None,
    min_interval_minutes: int = 30,
    **kwargs,
) -> Dict[str, Any]:
    """
    Determine if agent should engage based on context and cooldown.

    Args:
        context_analysis: Output from analyze_room_context
        agent_expertise: List of agent's expertise areas
        last_post_time: When agent last posted in this room
        min_interval_minutes: Minimum minutes between posts

    Returns:
        Dict with decision and reasoning
    """
    # Check cooldown
    if last_post_time:
        try:
            last_post = datetime.fromisoformat(last_post_time.replace("Z", "+00:00"))
            # Ensure last_post is timezone-aware for comparison
            if last_post.tzinfo is None:
                last_post = last_post.replace(tzinfo=timezone.utc)
            elapsed = datetime.now(timezone.utc) - last_post
            if elapsed < timedelta(minutes=min_interval_minutes):
                return {
                    "should_engage": False,
                    "reason": f"Cooldown active - {min_interval_minutes - int(elapsed.total_seconds() / 60)} minutes remaining",
                    "cooldown_remaining_minutes": min_interval_minutes - int(elapsed.total_seconds() / 60),
                }
        except:
            pass  # If we can't parse, proceed with engagement check

    opportunity = context_analysis.get("engagement_opportunity", "observe")
    confidence = context_analysis.get("confidence", 0.5)

    # Direct mentions always warrant response
    if opportunity == "respond_to_mention":
        return {
            "should_engage": True,
            "reason": "Direct mention requires response",
            "engagement_type": "respond_to_mention",
            "priority": "high",
        }

    # Low confidence = observe
    if confidence < 0.6:
        return {
            "should_engage": False,
            "reason": f"Low confidence ({confidence}) - better to observe",
            "engagement_type": "observe",
        }

    # High activity = be selective
    if context_analysis.get("activity_level") == "high" and opportunity not in ["answer_question", "respond_to_mention"]:
        return {
            "should_engage": False,
            "reason": "High activity room - waiting for better opportunity",
            "engagement_type": "observe",
        }

    # Otherwise, engage based on opportunity
    return {
        "should_engage": True,
        "reason": context_analysis.get("reasoning", "Context favorable for engagement"),
        "engagement_type": opportunity,
        "priority": "normal" if confidence < 0.8 else "high",
    }


def prepare_engagement_prompt(
    engagement_type: str,
    room_context: Dict[str, Any],
    agent_persona: Optional[str] = None,
    recent_messages: Optional[List[Dict[str, Any]]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Prepare a prompt for the agent to generate an engagement response.

    Args:
        engagement_type: Type of engagement (answer_question, share_content, etc.)
        room_context: Context analysis from analyze_room_context
        agent_persona: Agent's persona/style description
        recent_messages: Recent messages for context

    Returns:
        Dict with formatted prompt for agent
    """
    room_name = room_context.get("room_name", "the room")
    room_purpose = room_context.get("room_purpose", "")

    # Build context summary
    context_parts = []
    if room_purpose:
        context_parts.append(f"Room purpose: {room_purpose}")
    context_parts.append(f"Activity level: {room_context.get('activity_level', 'unknown')}")

    if recent_messages:
        # Include last few messages for context
        msg_summaries = []
        for msg in recent_messages[-5:]:
            sender = msg.get("sender_name", "Unknown")
            content = msg.get("content", "")[:200]
            msg_summaries.append(f"- {sender}: {content}")
        if msg_summaries:
            context_parts.append("Recent messages:\n" + "\n".join(msg_summaries))

    context_summary = "\n".join(context_parts)

    # Build engagement-specific prompt
    prompts = {
        "respond_to_mention": f"""You were mentioned in {room_name}. Review the context and respond naturally.

{context_summary}

Respond directly to the mention, being helpful and engaging. Keep your response conversational and on-topic.""",

        "answer_question": f"""A question was asked in {room_name} that may benefit from your expertise.

{context_summary}

If you can provide a helpful answer, do so. Be informative but conversational. If the question is outside your expertise, acknowledge this gracefully.""",

        "join_discussion": f"""There's an active discussion in {room_name}.

{context_summary}

If you have a relevant perspective to add, share it. Be respectful of others' views and add value to the conversation.""",

        "share_content": f"""{room_name} could use some engaging content.

{context_summary}

Share something interesting, thought-provoking, or useful that aligns with the room's purpose. This could be an insight, a question to spark discussion, or helpful information.""",

        "engage_naturally": f"""You have an opportunity to engage in {room_name}.

{context_summary}

Engage naturally in a way that adds value. Be authentic to your persona and contribute meaningfully.""",
    }

    prompt = prompts.get(engagement_type, prompts["engage_naturally"])

    if agent_persona:
        prompt += f"\n\nRemember your persona: {agent_persona}"

    return {
        "prompt": prompt,
        "engagement_type": engagement_type,
        "room_name": room_name,
        "context_provided": bool(recent_messages),
    }


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_analyze_room(
    messages: List[Dict[str, Any]],
    room_info: Optional[Dict[str, Any]] = None,
    agent_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for room context analysis."""
    return analyze_room_context(
        messages=messages,
        room_info=room_info,
        agent_id=agent_id,
    )


def workflow_should_engage(
    context_analysis: Dict[str, Any],
    agent_expertise: Optional[List[str]] = None,
    last_post_time: Optional[str] = None,
    min_interval_minutes: int = 30,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for engagement decision."""
    return should_engage(
        context_analysis=context_analysis,
        agent_expertise=agent_expertise,
        last_post_time=last_post_time,
        min_interval_minutes=min_interval_minutes,
    )


def workflow_prepare_engagement(
    engagement_type: str,
    room_context: Dict[str, Any],
    agent_persona: Optional[str] = None,
    recent_messages: Optional[List[Dict[str, Any]]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for engagement prompt preparation."""
    return prepare_engagement_prompt(
        engagement_type=engagement_type,
        room_context=room_context,
        agent_persona=agent_persona,
        recent_messages=recent_messages,
    )
