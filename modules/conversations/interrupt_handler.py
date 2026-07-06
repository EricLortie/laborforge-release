"""
Interrupt Handler for Human and Agent-in-the-Loop Approvals

Wraps tool execution with interrupt logic for high-risk operations.
Supports configurable routing to humans, agents, or both.
"""

import logging
from typing import Dict, Any, List
from datetime import datetime, timezone
from langgraph.types import interrupt
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.conversations.interrupt_config import (
    tool_requires_approval,
    get_approval_routing,
    HIGH_RISK_TOOLS
)
from modules.services.notification_service import NotificationService
from modules.models import Agent, Conversation, Ecosystem, UserEcosystemMembership, Notification

logger = logging.getLogger(__name__)


async def create_approval_notifications(
    tool_name: str,
    tool_input: Dict[str, Any],
    state: Dict[str, Any],
    config: Dict[str, Any],
    db: Session,
    routing_config: Dict[str, Any]
) -> List[int]:
    """
    Create approval notifications based on routing configuration.
    
    Args:
        tool_name: Name of the tool requiring approval
        tool_input: Tool input arguments
        state: Current graph state
        config: LangGraph config
        db: Database session
        routing_config: Approval routing configuration from get_approval_routing()
        
    Returns:
        List of notification IDs created
    """
    ecosystem_id = state.get("ecosystem_id") or config.get("configurable", {}).get("ecosystem_id")
    conversation_id = config.get("configurable", {}).get("conversation_id")
    requesting_agent_id = state.get("agent_id") or config.get("configurable", {}).get("agent_id")
    user_id = state.get("user_id") or config.get("configurable", {}).get("user_id")
    thread_id = config.get("configurable", {}).get("thread_id")
    
    route = routing_config.get("route", "human")
    strategy = routing_config.get("strategy", "first_approval")
    agent_criteria = routing_config.get("agent_reviewer_criteria", {})
    
    notification_service = NotificationService(db, ecosystem_id)
    notification_ids = []

    # Get ecosystem slug for frontend URLs
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else str(ecosystem_id)

    # Get tool config for reason/category
    tool_config = HIGH_RISK_TOOLS.get(tool_name, {})
    reason = tool_config.get("reason", "Requires approval")
    approval_category = tool_config.get("approval_category", "general")
    
    # Build approval request data
    approval_request_data = {
        "tool_name": tool_name,
        "tool_input": tool_input,
        "reason": reason,
        "category": approval_category,
        "thread_id": thread_id,
        "conversation_id": conversation_id,
        "requesting_agent_id": requesting_agent_id,
        "ecosystem_id": ecosystem_id,
        "route": route,
        "strategy": strategy,
        "approval_status": "pending",
        "notification_ids": []  # Will be populated below
    }
    
    # Determine recipients based on route
    if route in ("human", "both"):
        # Best-in-class recipient selection:
        # - Always notify the initiating user (if known)
        # - Also notify ecosystem admins (for shared operational approvals)
        recipient_user_ids = set()

        if user_id:
            recipient_user_ids.add(user_id)
        else:
            # Get conversation owner (best-effort)
            conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
            if conversation and conversation.created_by_user_id:
                recipient_user_ids.add(conversation.created_by_user_id)

        for admin_uid in notification_service.get_ecosystem_admin_user_ids():
            recipient_user_ids.add(admin_uid)

        if recipient_user_ids:
            for recipient_user_id in sorted(recipient_user_ids):
                notification = await notification_service.create_notification(
                    user_id=recipient_user_id,
                    agent_id=None,
                    notification_type="tool_approval_required",
                    title=f"Approval required: {tool_name}",
                    message=f"Agent wants to execute: {tool_name}\n\nReason: {reason}\n\nInput: {tool_input}",
                    action_buttons=[
                        {"label": "Approve", "action": "approve", "value": thread_id, "style": "primary"},
                        {"label": "Deny", "action": "deny", "value": thread_id, "style": "danger"},
                    ],
                    action_url=f"/ecosystem/{ecosystem_slug}/conversation/{conversation_id}",
                    priority="high",
                    data=approval_request_data.copy(),
                    # Collapse repeated approvals for the same thread into one row per recipient
                    group_key=f"tool_approval_required:conversation:{conversation_id}",
                    dedupe_key=f"tool_approval_required:thread:{thread_id}:user:{recipient_user_id}",
                )
                notification_ids.append(notification.id)
            logger.info("Created %d human approval notifications for tool %s", len(recipient_user_ids), tool_name)
    
    if route in ("agent", "both"):
        # Create agent notification(s)
        reviewer_agent_ids = await _find_agent_reviewers(
            agent_criteria,
            ecosystem_id,
            requesting_agent_id,
            db
        )
        
        if not reviewer_agent_ids:
            logger.warning(
                f"No agent reviewers found for tool {tool_name}. "
                f"Criteria: {agent_criteria}"
            )
        else:
            for reviewer_agent_id in reviewer_agent_ids:
                # Get reviewer agent name
                reviewer_agent = db.query(Agent).filter(Agent.id == reviewer_agent_id).first()
                agent_name = reviewer_agent.name if reviewer_agent else f"Agent {reviewer_agent_id}"
                
                # Get requesting agent name
                requesting_agent = db.query(Agent).filter(Agent.id == requesting_agent_id).first()
                requesting_agent_name = requesting_agent.name if requesting_agent else f"Agent {requesting_agent_id}"
                
                notification = await notification_service.create_notification(
                    user_id=None,  # Agent notification
                    agent_id=reviewer_agent_id,
                    notification_type="tool_approval_required",
                    title=f"Agent approval required: {tool_name}",
                    message=(
                        f"Agent '{requesting_agent_name}' (ID: {requesting_agent_id}) requests approval to execute: {tool_name}\n\n"
                        f"Reason: {reason}\n\n"
                        f"Input: {tool_input}\n\n"
                        f"Please review and approve or deny using the review_tool_approval tool."
                    ),
                    action_buttons=[
                        {
                            "label": "Review via Tool",
                            "action": "agent_review",
                            "value": thread_id,
                            "style": "primary"
                        }
                    ],
                    action_url=None,  # Agents don't use web UI
                    priority="high",
                    data={
                        **approval_request_data.copy(),
                        "requesting_agent_id": requesting_agent_id,
                        "requesting_agent_name": requesting_agent_name,
                        "reviewer_agent_id": reviewer_agent_id,
                        "reviewer_agent_name": agent_name
                    },
                    group_key=f"tool_approval_required:thread:{thread_id}",
                    dedupe_key=f"tool_approval_required:thread:{thread_id}:agent:{reviewer_agent_id}",
                )
                notification_ids.append(notification.id)
                logger.info(
                    f"Created agent approval notification {notification.id} for tool {tool_name} "
                    f"(reviewer: {agent_name}, requesting: {requesting_agent_name})"
                )
    
    # Update all notifications with complete notification_ids list
    if notification_ids:
        for notif_id in notification_ids:
            notif = db.query(Notification).filter(Notification.id == notif_id).first()
            if notif:
                notif.data["notification_ids"] = notification_ids
        db.commit()
    
    return notification_ids


async def _find_agent_reviewers(
    criteria: Dict[str, Any],
    ecosystem_id: int,
    requesting_agent_id: int,
    db: Session
) -> List[int]:
    """
    Find agent reviewers based on criteria.
    
    Args:
        criteria: Agent reviewer criteria (role, capabilities, ecosystem_scope, etc.)
        ecosystem_id: Ecosystem scope
        requesting_agent_id: Agent requesting approval (exclude self)
        db: Database session
        
    Returns:
        List of agent IDs that match criteria
    """
    # Check for explicit agent ID first (highest priority)
    explicit_agent_id = criteria.get("agent_id")
    if explicit_agent_id:
        agent = db.query(Agent).filter(
            Agent.id == explicit_agent_id,
            Agent.enabled == True,
            Agent.id != requesting_agent_id
        ).first()
        if agent:
            # Verify agent is accessible for this ecosystem
            if agent.ecosystem_id == ecosystem_id or agent.is_platform_agent:
                logger.info(f"Found explicit reviewer agent: {agent.name} (ID: {agent.id})")
                return [agent.id]
            else:
                logger.warning(
                    f"Explicit reviewer agent {explicit_agent_id} is not accessible "
                    f"for ecosystem {ecosystem_id}"
                )
        return []
    
    # Determine ecosystem scope
    ecosystem_scope = criteria.get("ecosystem_scope", "same")
    
    # Build base queries based on scope
    queries = []
    
    if ecosystem_scope in ("same", "both"):
        # Ecosystem agents (same ecosystem)
        ecosystem_query = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.id != requesting_agent_id,
            Agent.enabled == True
        )
        queries.append(("ecosystem", ecosystem_query))
    
    if ecosystem_scope in ("system_only", "both", "any"):
        # System agents (can review across ecosystems)
        system_query = db.query(Agent).filter(
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,  # Admin ecosystem
            Agent.is_platform_agent == True,
            Agent.id != requesting_agent_id,
            Agent.enabled == True
        )
        queries.append(("system", system_query))
    
    if ecosystem_scope == "any":
        # All agents (any ecosystem)
        any_query = db.query(Agent).filter(
            Agent.id != requesting_agent_id,
            Agent.enabled == True
        )
        queries.append(("any", any_query))
    
    # Apply filters to each query
    filtered_queries = []
    for scope_name, query in queries:
        filtered_query = query
        
        # Filter by required role
        required_role = criteria.get("role")
        if required_role:
            if required_role == "admin":
                # Filter for admin agents: system agents or agents with "admin" in name
                filtered_query = filtered_query.filter(
                    (Agent.is_platform_agent == True) |
                    (Agent.name.ilike(f"%admin%"))
                )
            elif required_role == "system":
                # Only system agents
                filtered_query = filtered_query.filter(Agent.is_platform_agent == True)
            # Add more role filters as needed
        
        # Filter by required capabilities
        required_capabilities = criteria.get("capabilities", [])
        if required_capabilities and isinstance(required_capabilities, list):
            # Agents must have at least one of the required capabilities
            # capabilities is a JSON column (array of strings)
            from sqlalchemy import or_, cast
            from sqlalchemy.dialects.postgresql import JSONB
            capability_filters = []
            for cap in required_capabilities:
                # Check if capability is in the JSON array
                # PostgreSQL JSONB array containment: capabilities @> '["capability"]'
                capability_filters.append(
                    cast(Agent.capabilities, JSONB).contains(cast([cap], JSONB))
                )
            if capability_filters:
                filtered_query = filtered_query.filter(or_(*capability_filters))
        
        # Filter by minimum confidence if specified
        min_confidence = criteria.get("min_confidence")
        if min_confidence is not None:
            filtered_query = filtered_query.filter(Agent.confidence >= min_confidence)
        
        filtered_queries.append((scope_name, filtered_query))
    
    # Collect all matching agents
    all_reviewer_agents = []
    seen_agent_ids = set()
    
    for scope_name, query in filtered_queries:
        agents = query.all()
        for agent in agents:
            if agent.id not in seen_agent_ids:
                all_reviewer_agents.append(agent)
                seen_agent_ids.add(agent.id)
                logger.debug(
                    f"Found reviewer agent: {agent.name} (ID: {agent.id}, "
                    f"scope: {scope_name}, ecosystem: {agent.ecosystem_id})"
                )
    
    # Sort by priority: system agents first, then by confidence
    all_reviewer_agents.sort(
        key=lambda a: (not a.is_platform_agent, -a.confidence if a.confidence else 0),
        reverse=False
    )
    
    # Limit number of reviewers
    max_reviewers = criteria.get("max_reviewers", 5)
    selected_agents = all_reviewer_agents[:max_reviewers]
    
    if not selected_agents:
        logger.warning(
            f"No agent reviewers found for ecosystem {ecosystem_id} with criteria: {criteria}"
        )
        return []
    
    reviewer_ids = [agent.id for agent in selected_agents]
    logger.info(
        f"Selected {len(reviewer_ids)} agent reviewer(s) for ecosystem {ecosystem_id}: "
        f"{[a.name for a in selected_agents]}"
    )
    
    return reviewer_ids


def _update_notifications_approved(notification_ids: List[int], db: Session):
    """Update notifications to indicate approval."""
    from modules.models import Notification
    for notif_id in notification_ids:
        notif = db.query(Notification).filter(Notification.id == notif_id).first()
        if notif:
            notif.data = {**(notif.data or {}), "approved": True, "approved_at": datetime.now(timezone.utc).isoformat()}
    db.commit()


def _update_notifications_denied(notification_ids: List[int], db: Session):
    """Update notifications to indicate denial."""
    from modules.models import Notification
    for notif_id in notification_ids:
        notif = db.query(Notification).filter(Notification.id == notif_id).first()
        if notif:
            notif.data = {**(notif.data or {}), "denied": True, "denied_at": datetime.now(timezone.utc).isoformat()}
    db.commit()


def create_approval_check_node(db: Session, conversation: Conversation):
    """
    Create a node function that checks for tool approvals before execution.
    
    This node should be added to the graph AFTER the agent node but BEFORE tool execution.
    
    Args:
        db: Database session
        conversation: Conversation database model (for context)
        
    Returns:
        Node function that can be added to a LangGraph StateGraph
    """
    async def approval_check_node(
        state: Dict[str, Any],
        config: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """
        Check if any tool calls in the agent's response require approval.
        
        If approval is needed:
        1. Create approval notifications (human and/or agent)
        2. Interrupt graph execution
        3. Wait for approval/denial
        4. Return state updates based on approval result
        
        Args:
            state: Current graph state
            config: LangGraph config (contains thread_id, conversation_id, etc.)
            
        Returns:
            State updates (empty dict if proceeding, or denial message if denied)
        """
        from langchain_core.messages import AIMessage
        
        messages = state.get("messages", [])
        if not messages:
            return {}
        
        # Get last AI message (agent's response)
        last_message = messages[-1]
        
        # Check if message has tool calls
        tool_calls = None
        if hasattr(last_message, "tool_calls"):
            tool_calls = last_message.tool_calls
        elif isinstance(last_message, dict) and "tool_calls" in last_message:
            tool_calls = last_message["tool_calls"]
        
        if not tool_calls:
            # No tool calls, proceed normally
            return {}
        
        # Extract context from state and config
        configurable = config.get("configurable", {}) if config else {}
        ecosystem_id = state.get("ecosystem_id") or configurable.get("ecosystem_id") or conversation.ecosystem_id
        agent_id = state.get("agent_id") or configurable.get("agent_id") or conversation.agent_id
        thread_id = configurable.get("thread_id")
        conversation_id = configurable.get("conversation_id") or conversation.id
        
        # Check each tool call for approval requirement
        tools_requiring_approval = []
        
        for tool_call in tool_calls:
            tool_name = None
            if isinstance(tool_call, dict):
                tool_name = tool_call.get("name")
                tool_input = tool_call.get("args", {})
                tool_call_id = tool_call.get("id")
            else:
                tool_name = getattr(tool_call, "name", None)
                tool_input = getattr(tool_call, "args", {})
                tool_call_id = getattr(tool_call, "id", None)
            
            if tool_name and tool_requires_approval(tool_name, ecosystem_id, db):
                tools_requiring_approval.append({
                    "name": tool_name,
                    "input": tool_input,
                    "id": tool_call_id
                })
        
        if not tools_requiring_approval:
            # No tools require approval, proceed normally
            return {}
        
        # At least one tool requires approval - handle it
        logger.info(
            f"Tools requiring approval detected: {[t['name'] for t in tools_requiring_approval]} "
            f"(conversation: {config.get('configurable', {}).get('conversation_id') if config else None})"
        )
        
        # Get routing configuration for first tool (we'll handle multiple tools later)
        tool_info = tools_requiring_approval[0]
        tool_name = tool_info["name"]
        tool_input = tool_info["input"]
        
        routing_config = get_approval_routing(
            tool_name=tool_name,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            db=db
        )
        
        # Validate we have required context
        if not thread_id:
            logger.error("thread_id not found in config for approval check")
            return {}  # Cannot proceed without thread_id
        
        if not conversation_id:
            logger.error("conversation_id not found in config for approval check")
            return {}  # Cannot proceed without conversation_id
        
        # Prepare config with conversation context
        graph_config = config.copy() if config else {}
        graph_config["configurable"] = configurable.copy()
        graph_config["configurable"]["thread_id"] = thread_id
        graph_config["configurable"]["conversation_id"] = conversation_id
        graph_config["configurable"]["ecosystem_id"] = ecosystem_id
        
        # Create approval notifications
        notification_ids = await create_approval_notifications(
            tool_name=tool_name,
            tool_input=tool_input,
            state=state,
            config=graph_config,
            db=db,
            routing_config=routing_config
        )
        
        if not notification_ids:
            logger.warning(f"No approval notifications created for tool {tool_name}. Proceeding without approval.")
            return {}  # Proceed without approval (log warning)
        
        route = routing_config.get("route", "human")
        strategy = routing_config.get("strategy", "first_approval")
        
        # Interrupt execution - wait for approval
        # The interrupt value will contain approval information
        approval_response = interrupt({
            "type": "tool_approval",
            "notification_ids": notification_ids,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "thread_id": thread_id,
            "conversation_id": conversation_id,
            "route": route,
            "strategy": strategy,
            "tools_requiring_approval": tools_requiring_approval
        })
        
        # Graph execution resumes here after approval/denial
        # approval_response will be a dict with approval status
        
        if isinstance(approval_response, dict):
            approval_status = approval_response.get("status")
            if approval_status == "denied":
                # Denied - add denial message and prevent tool execution
                denial_reason = approval_response.get("reason", "Tool execution denied by reviewer")
                denial_message = AIMessage(
                    content=f"Tool execution denied: {denial_reason}"
                )
                _update_notifications_denied(notification_ids, db)
                return {
                    "messages": [denial_message],
                    "should_continue": False  # Signal to end execution
                }
            elif approval_status == "approved":
                # Approved - proceed with tool execution
                _update_notifications_approved(notification_ids, db)
                return {}  # Return empty to proceed
        elif isinstance(approval_response, str):
            # String response (legacy format)
            if approval_response == "denied":
                denial_message = AIMessage(content="Tool execution denied by reviewer")
                _update_notifications_denied(notification_ids, db)
                return {"messages": [denial_message], "should_continue": False}
            else:
                # Approved
                _update_notifications_approved(notification_ids, db)
                return {}
        
        # Default: proceed (shouldn't reach here)
        logger.warning(f"Unexpected approval response format: {approval_response}")
        return {}
    
    return approval_check_node

