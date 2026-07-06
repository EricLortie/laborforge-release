"""
Agent Task Delegation Workflow Helpers

Functions to support intelligent task delegation to appropriate agents
using A2A for capability matching.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def match_agents_to_task(
    task_description: str,
    required_capabilities: Optional[List[str]] = None,
    preferred_role: Optional[str] = None,
    available_agents: Optional[List[Dict[str, Any]]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Match a task to the most suitable agents based on capabilities.

    Args:
        task_description: Description of the task to delegate
        required_capabilities: List of required capability names
        preferred_role: Preferred agent role (e.g., "researcher", "writer")
        available_agents: Pre-fetched list of agents (from A2A discovery)

    Returns:
        Dict with ranked agent matches
    """
    if not available_agents:
        return {
            "matches": [],
            "match_count": 0,
            "reason": "No agents available for matching",
        }

    scored_agents = []
    task_lower = task_description.lower()

    for agent in available_agents:
        score = 0.0
        match_reasons = []

        # Score based on capabilities
        agent_capabilities = agent.get("capabilities", [])
        if required_capabilities:
            matched_caps = set(agent_capabilities) & set(required_capabilities)
            cap_score = len(matched_caps) / len(required_capabilities)
            score += cap_score * 0.4
            if matched_caps:
                match_reasons.append(f"Capabilities: {', '.join(matched_caps)}")

        # Score based on role match
        agent_role = agent.get("role", "").lower()
        if preferred_role and preferred_role.lower() in agent_role:
            score += 0.3
            match_reasons.append(f"Role match: {agent_role}")

        # Score based on persona/description relevance
        agent_desc = (agent.get("description", "") + " " + agent.get("persona", "")).lower()
        task_words = set(task_lower.split())
        desc_words = set(agent_desc.split())
        overlap = len(task_words & desc_words)
        if overlap > 2:
            score += min(0.2, overlap * 0.02)
            match_reasons.append(f"Description relevance: {overlap} keyword matches")

        # Score based on availability/workload (if provided)
        workload = agent.get("current_workload", 0)
        if workload < 5:
            score += 0.1
            match_reasons.append("Low workload")

        if score > 0:
            scored_agents.append({
                "agent_id": agent.get("id"),
                "agent_name": agent.get("name"),
                "agent_slug": agent.get("slug"),
                "ecosystem_id": agent.get("ecosystem_id"),
                "is_platform_agent": agent.get("is_platform_agent", False),
                "score": round(score, 3),
                "match_reasons": match_reasons,
            })

    # Sort by score descending
    scored_agents.sort(key=lambda x: x["score"], reverse=True)

    return {
        "matches": scored_agents[:5],  # Top 5 matches
        "match_count": len(scored_agents),
        "total_agents_evaluated": len(available_agents),
    }


def select_delegation_target(
    matches: List[Dict[str, Any]],
    strategy: str = "best_match",
    exclude_agent_ids: Optional[List[int]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Select the target agent for delegation from matches.

    Args:
        matches: List of agent matches with scores
        strategy: Selection strategy (best_match, round_robin, load_balanced)
        exclude_agent_ids: Agent IDs to exclude from selection

    Returns:
        Dict with selected agent or None
    """
    if not matches:
        return {
            "selected": None,
            "reason": "No matching agents available",
        }

    # Filter out excluded agents
    if exclude_agent_ids:
        matches = [m for m in matches if m.get("agent_id") not in exclude_agent_ids]

    if not matches:
        return {
            "selected": None,
            "reason": "All matching agents are excluded",
        }

    if strategy == "best_match":
        # Simply take the highest scoring match
        selected = matches[0]
        reason = f"Best match with score {selected['score']}"

    elif strategy == "round_robin":
        # Would need state tracking for true round robin
        # For now, just pick first available
        selected = matches[0]
        reason = "Round robin selection (first available)"

    elif strategy == "load_balanced":
        # Sort by workload (lowest first), then by score
        # Note: requires workload data in matches
        matches_with_load = [m for m in matches if "workload" in m]
        if matches_with_load:
            matches_with_load.sort(key=lambda x: (x.get("workload", 0), -x["score"]))
            selected = matches_with_load[0]
            reason = f"Load balanced selection (workload: {selected.get('workload', 'unknown')})"
        else:
            selected = matches[0]
            reason = "Load balanced (no workload data, using best match)"

    else:
        selected = matches[0]
        reason = f"Unknown strategy '{strategy}', using best match"

    return {
        "selected": selected,
        "reason": reason,
        "alternatives_count": len(matches) - 1,
    }


def format_task_for_delegation(
    task_description: str,
    context: Optional[str] = None,
    deadline: Optional[str] = None,
    priority: str = "normal",
    expected_output: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Format a task for delegation to another agent.

    Args:
        task_description: What needs to be done
        context: Background information
        deadline: When the task should be completed
        priority: Task priority
        expected_output: What the output should look like

    Returns:
        Dict with formatted task payload
    """
    task_payload = {
        "description": task_description,
        "priority": priority,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    if context:
        task_payload["context"] = context

    if deadline:
        task_payload["deadline"] = deadline

    if expected_output:
        task_payload["expected_output"] = expected_output

    # Generate a task summary for the receiving agent
    summary_parts = [f"**Task:** {task_description}"]
    if priority != "normal":
        summary_parts.append(f"**Priority:** {priority.upper()}")
    if deadline:
        summary_parts.append(f"**Deadline:** {deadline}")
    if context:
        summary_parts.append(f"\n**Context:**\n{context}")
    if expected_output:
        summary_parts.append(f"\n**Expected Output:**\n{expected_output}")

    task_payload["formatted_summary"] = "\n".join(summary_parts)

    return task_payload


def assess_delegation_result(
    result: Dict[str, Any],
    expected_output: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Assess the result of a delegated task.

    Args:
        result: The result returned by the delegated agent
        expected_output: What was expected

    Returns:
        Dict with assessment
    """
    status = result.get("status", "unknown")
    response = result.get("response", "")

    assessment = {
        "task_completed": status == "success" or bool(response),
        "has_response": bool(response),
        "response_length": len(response) if response else 0,
    }

    # Basic quality check
    if response:
        # Check if response seems substantive
        word_count = len(response.split())
        assessment["word_count"] = word_count
        assessment["seems_substantive"] = word_count > 20

        # Check for error indicators
        error_phrases = ["i cannot", "i'm unable", "error", "failed", "sorry"]
        has_error = any(phrase in response.lower() for phrase in error_phrases)
        assessment["may_contain_error"] = has_error

    assessment["overall_success"] = (
        assessment["task_completed"] and
        assessment.get("seems_substantive", False) and
        not assessment.get("may_contain_error", False)
    )

    return assessment


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_match_agents(
    task_description: str,
    required_capabilities: Optional[List[str]] = None,
    preferred_role: Optional[str] = None,
    available_agents: Optional[List[Dict[str, Any]]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for agent matching."""
    return match_agents_to_task(
        task_description=task_description,
        required_capabilities=required_capabilities,
        preferred_role=preferred_role,
        available_agents=available_agents,
    )


def workflow_select_target(
    matches: List[Dict[str, Any]],
    strategy: str = "best_match",
    exclude_agent_ids: Optional[List[int]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for target selection."""
    return select_delegation_target(
        matches=matches,
        strategy=strategy,
        exclude_agent_ids=exclude_agent_ids,
    )


def workflow_format_task(
    task_description: str,
    context: Optional[str] = None,
    deadline: Optional[str] = None,
    priority: str = "normal",
    expected_output: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for task formatting."""
    return format_task_for_delegation(
        task_description=task_description,
        context=context,
        deadline=deadline,
        priority=priority,
        expected_output=expected_output,
    )


def workflow_assess_result(
    result: Dict[str, Any],
    expected_output: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for result assessment."""
    return assess_delegation_result(
        result=result,
        expected_output=expected_output,
    )


def resolve_agent_by_slug(
    slug: str,
    ecosystem_id: Optional[int] = None,
    fallback_to_admin: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """
    Resolve an agent by slug for workflow function_call nodes.

    Looks up the agent in the supplied ecosystem first; falls back to the
    admin ecosystem when ``fallback_to_admin`` is true and the agent is a
    system agent (the canonical case for ``bot``, ``orchestrator``, etc.).

    Returns:
        {"agent_id": int, "agent_slug": str, "ecosystem_id": int, "found": bool}
        or {"found": False, "error": str} on miss.
    """
    from modules.database import SessionLocal
    from modules.models import Agent, Ecosystem
    from modules.constants import ADMIN_ECOSYSTEM_ID

    db = SessionLocal()
    try:
        q = db.query(Agent).filter(Agent.slug == slug, Agent.enabled.is_(True))
        if ecosystem_id is not None:
            agent = q.filter(Agent.ecosystem_id == ecosystem_id).first()
            if agent is not None:
                return {
                    "found": True,
                    "agent_id": agent.id,
                    "agent_slug": agent.slug,
                    "ecosystem_id": agent.ecosystem_id,
                }

        if fallback_to_admin:
            agent = (
                q.filter(Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID)
                .filter(Agent.is_platform_agent.is_(True))
                .first()
            )
            if agent is not None:
                return {
                    "found": True,
                    "agent_id": agent.id,
                    "agent_slug": agent.slug,
                    "ecosystem_id": agent.ecosystem_id,
                }

        return {
            "found": False,
            "error": f"agent {slug!r} not found in ecosystem {ecosystem_id} (fallback_to_admin={fallback_to_admin})",
        }
    finally:
        db.close()
