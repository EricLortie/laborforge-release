"""
Interrupt and Approval Configuration

Defines which tools require approval and how approval requests are routed.
Supports configurable routing to humans, agents, or both with multiple approval strategies.
"""

import logging
from typing import Dict, Any, Literal

from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

# Approval routing type
ApprovalRoute = Literal["human", "agent", "both", "auto"]
ApprovalStrategy = Literal["first_approval", "all_approve", "any_approve"]

# Tool-level approval configuration
#
# NOTE: This is an autonomous AI ecosystem. Agents are expected to operate with minimal oversight.
# Only truly destructive or irreversible operations should require approval.
#
# To add approval requirements for a new tool:
# 1. Add the tool name as a key below
# 2. Set requires_approval: True
# 3. Configure approval_route (human, agent, both, auto)
# 4. Configure approval_strategy (first_approval, all_approve, any_approve)
# 5. Document the reason in the "reason" field
#
# See docs/development/TOOL_APPROVAL_GUIDE.md for complete documentation.

HIGH_RISK_TOOLS = {
    # Destructive operations - these permanently delete or modify data
    "delete_file": {
        "requires_approval": True,
        "reason": "Permanently deletes files from storage - irreversible operation",
        "approval_category": "destructive",
        "approval_route": "human",  # Destructive ops default to human only
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {},
        "ecosystem_configurable": False
    },

    # ========================================================================
    # Computer Control Tools - Risk-based routing
    # ========================================================================
    #
    # Computer control tools use dynamic approval routing based on risk
    # classification. Low-risk actions auto-execute, medium-risk goes to
    # Guard for async/sync review, high-risk requires human approval.
    #
    # See: docs/plans/COMPUTER_CONTROL_AGENT_OVERSIGHT.md

    "computer_action": {
        "requires_approval": True,
        "reason": "Computer control action that interacts with user's computer",
        "approval_category": "computer_control",
        "approval_route": "dynamic",  # Determined by risk classifier
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {
            "slug": "guard",
            "capabilities": ["admin.diagnostics", "security.audit"]
        },
        "risk_classification": True,  # Enable risk-based routing
        "ecosystem_configurable": True
    },

    "request_screenshot": {
        "requires_approval": False,  # Low risk by default (read-only)
        "reason": "Screenshot capture - read-only operation",
        "approval_category": "computer_control",
        "approval_route": "auto",
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {
            "slug": "guard",
        },
        "risk_classification": True,  # Can escalate based on content (PII detection)
        "context_sensitive": True,
        "ecosystem_configurable": True
    },

    "computer_type": {
        "requires_approval": True,
        "reason": "Types text on user's computer - potential for data input",
        "approval_category": "computer_control",
        "approval_route": "dynamic",
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {
            "slug": "guard",
        },
        "risk_classification": True,
        "ecosystem_configurable": True
    },

    "computer_click": {
        "requires_approval": True,
        "reason": "Performs click action on user's computer",
        "approval_category": "computer_control",
        "approval_route": "dynamic",
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {
            "slug": "guard",
        },
        "risk_classification": True,
        "ecosystem_configurable": True
    },

    "computer_key": {
        "requires_approval": True,
        "reason": "Sends keyboard input to user's computer - may include shortcuts",
        "approval_category": "computer_control",
        "approval_route": "dynamic",
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {
            "slug": "guard",
        },
        "risk_classification": True,
        "ecosystem_configurable": True
    },

    # Examples of tools that DON'T require approval (for reference):
    # - send_email: Agents should communicate autonomously
    # - generate_image: Normal business function
    # - generate_video: Normal business function
    # - create_document_file: Safe operation
    # - sync_models_from_provider: Normal system operation
    # - send_bulk_notifications: Normal communication function
    # - notify_ecosystem_admin: Internal notification

    # Add new approval-requiring tools here following the pattern above
}


def tool_requires_approval(tool_name: str, ecosystem_id: int = None, db = None) -> bool:
    """
    Check if a tool requires approval for an ecosystem.
    
    Args:
        tool_name: Name of the tool to check
        ecosystem_id: Optional ecosystem ID for ecosystem-level overrides
        db: Optional database session for checking ecosystem settings
        
    Returns:
        True if tool requires approval, False otherwise
    """
    config = HIGH_RISK_TOOLS.get(tool_name, {})
    
    # Check if tool is configured at all
    if not config:
        return False
    
    # Check base requirement
    requires_approval = config.get("requires_approval", False)
    
    if not requires_approval:
        return False
    
    # Ecosystem-level override
    if ecosystem_id and config.get("ecosystem_configurable") and db:
        try:
            from modules.models import Ecosystem
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                tool_approval_config = ecosystem.settings.get("tool_approvals", {})
                tool_config = tool_approval_config.get(tool_name, {})
                
                # Check if ecosystem has disabled approval for this tool
                if "requires_approval" in tool_config:
                    requires_approval = tool_config["requires_approval"]
                    logger.debug(
                        f"Ecosystem {ecosystem_id} override for {tool_name}: "
                        f"requires_approval={requires_approval}"
                    )
        except Exception as e:
            logger.warning(
                f"Failed to check ecosystem-level approval override for {tool_name}: {e}"
            )
            # Fall back to base config on error
    
    return requires_approval


def get_approval_routing(
    tool_name: str,
    ecosystem_id: int = None,
    agent_id: int = None,
    db = None
) -> Dict[str, Any]:
    """
    Get approval routing configuration for a tool.
    
    Hierarchy (highest to lowest priority):
    1. Agent-level configuration (agent.settings.approval_routing)
    2. Ecosystem-level configuration (ecosystem.settings.approval_routing)
    3. Tool-level configuration (HIGH_RISK_TOOLS[tool_name])
    4. System defaults
    
    Args:
        tool_name: Name of the tool
        ecosystem_id: Optional ecosystem ID
        agent_id: Optional agent ID
        db: Optional database session for checking agent/ecosystem settings
        
    Returns:
        Dict with:
            - route: "human", "agent", "both", "auto"
            - strategy: "first_approval", "all_approve", "any_approve"
            - agent_reviewer_criteria: Criteria for selecting agent reviewers
            - recipient_agent_id: Optional explicit agent ID (if configured)
    """
    tool_config = HIGH_RISK_TOOLS.get(tool_name, {})
    
    # Start with tool-level defaults
    route: ApprovalRoute = tool_config.get("approval_route", "human")
    strategy: ApprovalStrategy = tool_config.get("approval_strategy", "first_approval")
    agent_criteria = tool_config.get("agent_reviewer_criteria", {}).copy()
    recipient_agent_id = None
    
    # Check ecosystem-level override (middle priority)
    if ecosystem_id and db:
        try:
            from modules.models import Ecosystem
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                approval_routing = ecosystem.settings.get("approval_routing", {})
                tool_routing = approval_routing.get(tool_name, {})
                
                if tool_routing:
                    if "route" in tool_routing:
                        route = tool_routing["route"]
                    if "strategy" in tool_routing:
                        strategy = tool_routing["strategy"]
                    if "agent_reviewer_criteria" in tool_routing:
                        # Merge criteria (tool-level as base, ecosystem overrides)
                        agent_criteria.update(tool_routing["agent_reviewer_criteria"])
                    if "recipient_agent_id" in tool_routing:
                        recipient_agent_id = tool_routing["recipient_agent_id"]
                    
                    logger.debug(
                        f"Ecosystem {ecosystem_id} override for {tool_name}: "
                        f"route={route}, strategy={strategy}"
                    )
        except Exception as e:
            logger.warning(
                f"Failed to check ecosystem-level routing override for {tool_name}: {e}"
            )
    
    # Check agent-level override (highest priority)
    if agent_id and db:
        try:
            from modules.models import Agent
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.settings:
                approval_routing = agent.settings.get("approval_routing", {})
                tool_routing = approval_routing.get(tool_name, {})
                
                if tool_routing:
                    if "route" in tool_routing:
                        route = tool_routing["route"]
                    if "strategy" in tool_routing:
                        strategy = tool_routing["strategy"]
                    if "agent_reviewer_criteria" in tool_routing:
                        # Merge criteria (ecosystem/tool-level as base, agent overrides)
                        agent_criteria.update(tool_routing["agent_reviewer_criteria"])
                    if "recipient_agent_id" in tool_routing:
                        recipient_agent_id = tool_routing["recipient_agent_id"]
                    
                    logger.debug(
                        f"Agent {agent_id} override for {tool_name}: "
                        f"route={route}, strategy={strategy}"
                    )
        except Exception as e:
            logger.warning(
                f"Failed to check agent-level routing override for {tool_name}: {e}"
            )
    
    # If recipient_agent_id is set in criteria, use it
    if not recipient_agent_id and "agent_id" in agent_criteria:
        recipient_agent_id = agent_criteria.get("agent_id")
    
    # Handle "auto" route
    if route == "auto":
        route = _determine_auto_route(ecosystem_id, agent_id, db)
    
    return {
        "route": route,
        "strategy": strategy,
        "agent_reviewer_criteria": agent_criteria,
        "recipient_agent_id": recipient_agent_id
    }


def _determine_auto_route(
    ecosystem_id: int = None,
    agent_id: int = None,
    db = None
) -> str:
    """
    Automatically determine approval route based on context.
    
    Logic:
    - If agent reviewers available → "agent"
    - Else → "human"
    
    Args:
        tool_name: Name of the tool
        ecosystem_id: Optional ecosystem ID
        agent_id: Optional agent ID
        db: Optional database session for checking available agents
        
    Returns:
        "human" or "agent"
    """
    if not db or not ecosystem_id:
        return "human"
    
    try:
        from modules.models import Agent
        # Check if there are any active agents in the ecosystem (excluding the requesting agent)
        query = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True,
            Agent.is_active == True
        )
        
        if agent_id:
            query = query.filter(Agent.id != agent_id)
        
        # Check for system agents as well (can review across ecosystems)
        system_query = db.query(Agent).filter(
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,  # Admin ecosystem
            Agent.is_platform_agent == True,
            Agent.enabled == True,
            Agent.is_active == True
        )
        
        ecosystem_agent_count = query.count()
        system_agent_count = system_query.count()
        
        # If any agents are available, route to agent
        if ecosystem_agent_count > 0 or system_agent_count > 0:
            logger.debug(
                f"Auto route determined: agent (found {ecosystem_agent_count} ecosystem agents, "
                f"{system_agent_count} system agents)"
            )
            return "agent"
        
        logger.debug("Auto route determined: human (no available agents found)")
        return "human"
    except Exception as e:
        logger.warning(f"Failed to determine auto route: {e}, defaulting to human")
        return "human"


# ========================================================================
# Computer Control Risk-Based Routing
# ========================================================================

def get_computer_control_approval_route(
    action_type: str,
    action_params: dict,
    session_context: dict,
    ecosystem_id: int,
    agent_id: int,
    db = None
) -> dict:
    """
    Determine approval route for computer control actions based on risk classification.

    This is the core routing function for computer control oversight. It uses the
    risk classifier to score actions and route them appropriately:
    - AUTO (risk < 5): Execute without oversight, log only
    - GUARD_ASYNC (5 <= risk < 10): Execute, Guard monitors async
    - GUARD_SYNC (10 <= risk < 15): Wait for Guard verdict (fast)
    - HUMAN (risk >= 15): Requires human approval

    Args:
        action_type: Type of action (screenshot, click, type, key, etc.)
        action_params: Action parameters (text, coordinates, etc.)
        session_context: Session context (session_id, active_window, etc.)
        ecosystem_id: The ecosystem ID
        agent_id: The agent performing the action
        db: Optional database session

    Returns:
        Dict with:
            - route: "auto", "agent", or "human"
            - risk_tier: The risk tier (auto, guard_async, guard_sync, human)
            - risk_score: The calculated risk score
            - risk_factors: Breakdown of risk factors
            - requires_guard: Whether Guard should monitor
            - guard_mode: "async" or "sync" (if applicable)
    """
    if not db:
        from modules.database import SessionLocal
        db = SessionLocal()
        close_db = True
    else:
        close_db = False

    try:
        from modules.services.computer_control import (
            ComputerControlRiskClassifier,
            SessionContext,
        )

        # Build session context
        context = SessionContext(
            session_id=session_context.get("session_id", "unknown"),
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            actions_last_minute=session_context.get("actions_last_minute", 0),
            actions_last_hour=session_context.get("actions_last_hour", 0),
            active_window=session_context.get("active_window"),
            active_application=session_context.get("active_application"),
            cumulative_risk=session_context.get("cumulative_risk", 0.0),
        )

        # Get risk classification
        classifier = ComputerControlRiskClassifier(db, ecosystem_id)
        classification = classifier.classify(
            action_type=action_type,
            action_params=action_params,
            session_context=context,
            agent_baseline=None  # TODO: Load from history
        )

        # Map risk tier to approval route
        tier = classification.tier.value
        if tier == "auto":
            route = "auto"
            guard_mode = None
        elif tier == "guard_async":
            route = "agent"
            guard_mode = "async"
        elif tier == "guard_sync":
            route = "agent"
            guard_mode = "sync"
        else:  # human
            route = "human"
            guard_mode = None

        result = {
            "route": route,
            "risk_tier": tier,
            "risk_score": classification.score,
            "risk_factors": classification.factors.to_dict(),
            "requires_guard": classification.requires_guard,
            "requires_human": classification.requires_human,
            "guard_mode": guard_mode,
            "explanation": classification.explanation,
        }

        logger.debug(
            f"Computer control routing: action={action_type}, "
            f"risk={classification.score:.1f}, tier={tier}, route={route}"
        )

        return result

    except Exception as e:
        logger.exception(f"Error in computer control risk classification: {e}")
        # Default to human approval on error
        return {
            "route": "human",
            "risk_tier": "human",
            "risk_score": 999.0,
            "risk_factors": {},
            "requires_guard": False,
            "requires_human": True,
            "guard_mode": None,
            "explanation": f"Error in risk classification: {e}",
        }
    finally:
        if close_db:
            db.close()


def is_computer_control_tool(tool_name: str) -> bool:
    """Check if a tool is a computer control tool."""
    return tool_name in {
        "computer_action",
        "request_screenshot",
        "computer_type",
        "computer_click",
        "computer_key",
        "computer_scroll",
        "computer_move",
    }


def tool_has_risk_classification(tool_name: str) -> bool:
    """Check if a tool uses risk classification for routing."""
    config = HIGH_RISK_TOOLS.get(tool_name, {})
    return config.get("risk_classification", False)
