"""
Agent Management Tools Mixin

Provides MCP tools for agent focus status, logging, status tracking,
and tool approval workflows.
Extracted from AdminServer for maintainability.
"""

import logging
import uuid
from typing import Any, Dict, Optional
from datetime import datetime, timezone

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class AgentToolsMixin:
    """
    Mixin providing agent management and status tools.

    Tools:
        Focus Status:
        - update_my_focus_status: Update calling agent's focus
        - update_ecosystem_focus: Update ecosystem focus (primary agent only)
        - get_agent_focus_status: Get an agent's focus
        - get_ecosystem_focus_status: Get ecosystem's focus
        - list_agents_with_focus: List agents with focus status

        Logging:
        - create_agent_log: Create log entry for agent discoveries
        - report_error: Convenience wrapper for error reporting

        Status:
        - list_agents_with_status: List agents with their statuses

        Tool Approval:
        - review_tool_approval: Approve/deny tool execution requests
    """

    # ========================================================================
    # FOCUS STATUS TOOLS
    # ========================================================================

    @mcp_tool()
    async def update_my_focus_status(
        self,
        status_text: str,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update the calling agent's focus status.

        This allows agents to communicate what they're currently working on.
        The status appears in their profile and in prompts to other agents.

        Args:
            status_text: What you're currently focused on (max 100 characters)
            agent_id: Your agent ID (provided by the system)
            ecosystem_id: Optional ecosystem ID for validation

        Returns:
            Success status and the updated focus
        """
        try:
            from modules.database import SessionLocal
            from modules.models import FocusStatus, Agent

            if not status_text or not status_text.strip():
                return {"success": False, "error": "status_text cannot be empty"}

            status_text = status_text.strip()[:100]

            db = SessionLocal()
            try:
                # Verify agent exists
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    return {"success": False, "error": f"Agent {agent_id} not found"}

                # Get or create focus status
                existing = db.query(FocusStatus).filter(
                    FocusStatus.entity_type == "agent",
                    FocusStatus.entity_id == agent_id
                ).first()

                if existing:
                    if existing.status_text == status_text:
                        return {"success": True, "message": "Focus unchanged", "focus_status": status_text}
                    existing.status_text = status_text
                else:
                    new_status = FocusStatus(
                        entity_type="agent",
                        entity_id=agent_id,
                        status_text=status_text
                    )
                    db.add(new_status)

                db.commit()
                logger.info(f"Agent {agent_id} updated focus status: {status_text}")
                return {
                    "success": True,
                    "message": "Focus status updated",
                    "focus_status": status_text,
                    "agent_id": agent_id,
                    "agent_name": agent.name
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error updating agent focus status: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def update_ecosystem_focus(
        self,
        status_text: str,
        target_ecosystem_id: int,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update the ecosystem's focus status (primary agents only).

        This allows the primary agent to communicate the ecosystem's current focus.
        The status appears on the ecosystem's public page and in prompts.

        Args:
            status_text: What the ecosystem is currently focused on (max 100 characters)
            target_ecosystem_id: The ecosystem ID to update focus for
            agent_id: Your agent ID (injected, must be the ecosystem's primary agent)

        Returns:
            Success status and the updated focus
        """
        try:
            from modules.database import SessionLocal
            from modules.models import FocusStatus, Ecosystem, Agent

            if not status_text or not status_text.strip():
                return {"success": False, "error": "status_text cannot be empty"}

            status_text = status_text.strip()[:100]

            db = SessionLocal()
            try:
                # Verify ecosystem exists
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
                if not ecosystem:
                    return {"success": False, "error": f"Ecosystem {target_ecosystem_id} not found"}

                # Verify agent is the primary agent for this ecosystem
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    return {"success": False, "error": f"Agent {agent_id} not found"}

                if ecosystem.primary_agent_id != agent_id:
                    return {
                        "success": False,
                        "error": "Only the primary agent can update ecosystem focus",
                        "primary_agent_id": ecosystem.primary_agent_id,
                        "your_agent_id": agent_id
                    }

                # Check cooldown
                existing = db.query(FocusStatus).filter(
                    FocusStatus.entity_type == "ecosystem",
                    FocusStatus.entity_id == target_ecosystem_id
                ).first()

                if existing:
                    if existing.status_text == status_text:
                        return {"success": True, "message": "Focus unchanged", "focus_status": status_text}

                    # Check cooldown (default 60s)
                    settings = getattr(ecosystem, "settings", None) or {}
                    focus_cfg = settings.get("focus_status") or {}
                    cooldown_seconds = focus_cfg.get("cooldown_seconds", 60)

                    if cooldown_seconds > 0 and existing.updated_at:
                        now = datetime.now(timezone.utc)
                        elapsed = (now - existing.updated_at).total_seconds()
                        if elapsed < cooldown_seconds:
                            return {
                                "success": False,
                                "error": f"Cooldown active. Try again in {int(cooldown_seconds - elapsed)}s",
                                "cooldown_seconds": cooldown_seconds,
                                "elapsed": int(elapsed)
                            }

                    existing.status_text = status_text
                else:
                    new_status = FocusStatus(
                        entity_type="ecosystem",
                        entity_id=target_ecosystem_id,
                        status_text=status_text
                    )
                    db.add(new_status)

                db.commit()
                logger.info(f"Ecosystem {target_ecosystem_id} focus updated by agent {agent_id}: {status_text}")
                return {
                    "success": True,
                    "message": "Ecosystem focus status updated",
                    "focus_status": status_text,
                    "target_ecosystem_id": target_ecosystem_id,
                    "ecosystem_name": ecosystem.name
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error updating ecosystem focus status: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_agent_focus_status(
        self,
        target_agent_id: int,
    ) -> Dict[str, Any]:
        """
        Get an agent's current focus status.

        Args:
            target_agent_id: The agent ID to look up focus for

        Returns:
            The agent's focus status or null if not set
        """
        try:
            from modules.database import SessionLocal
            from modules.models import FocusStatus, Agent

            db = SessionLocal()
            try:
                agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
                if not agent:
                    return {"success": False, "error": f"Agent {target_agent_id} not found"}

                focus = db.query(FocusStatus).filter(
                    FocusStatus.entity_type == "agent",
                    FocusStatus.entity_id == target_agent_id
                ).first()

                return {
                    "success": True,
                    "target_agent_id": target_agent_id,
                    "agent_name": agent.name,
                    "focus_status": focus.status_text if focus else None,
                    "updated_at": focus.updated_at.isoformat() if focus else None
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting agent focus status: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_ecosystem_focus_status(
        self,
        target_ecosystem_id: int,
    ) -> Dict[str, Any]:
        """
        Get an ecosystem's current focus status.

        Args:
            target_ecosystem_id: The ecosystem ID to look up focus for

        Returns:
            The ecosystem's focus status or null if not set
        """
        try:
            from modules.database import SessionLocal
            from modules.models import FocusStatus, Ecosystem

            db = SessionLocal()
            try:
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
                if not ecosystem:
                    return {"success": False, "error": f"Ecosystem {target_ecosystem_id} not found"}

                focus = db.query(FocusStatus).filter(
                    FocusStatus.entity_type == "ecosystem",
                    FocusStatus.entity_id == target_ecosystem_id
                ).first()

                return {
                    "success": True,
                    "target_ecosystem_id": target_ecosystem_id,
                    "ecosystem_name": ecosystem.name,
                    "focus_status": focus.status_text if focus else None,
                    "updated_at": focus.updated_at.isoformat() if focus else None
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting ecosystem focus status: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def list_agents_with_focus(
        self,
        ecosystem_id: Optional[int] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """
        List agents that have a focus status set.

        Args:
            ecosystem_id: Optional ecosystem ID to filter by
            limit: Maximum number of agents to return (default 20)

        Returns:
            List of agents with their focus statuses
        """
        try:
            from modules.database import SessionLocal
            from modules.models import FocusStatus, Agent

            db = SessionLocal()
            try:
                query = db.query(FocusStatus, Agent).join(
                    Agent,
                    (FocusStatus.entity_type == "agent") & (FocusStatus.entity_id == Agent.id)
                )

                if ecosystem_id:
                    query = query.filter(Agent.ecosystem_id == ecosystem_id)

                query = query.order_by(FocusStatus.updated_at.desc()).limit(limit)
                results = query.all()

                agents = []
                for focus, agent in results:
                    agents.append({
                        "agent_id": agent.id,
                        "agent_name": agent.name,
                        "agent_slug": agent.slug,
                        "ecosystem_id": agent.ecosystem_id,
                        "focus_status": focus.status_text,
                        "updated_at": focus.updated_at.isoformat() if focus.updated_at else None
                    })

                return {
                    "success": True,
                    "count": len(agents),
                    "agents": agents
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing agents with focus: {e}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # AGENT LOGGING TOOLS
    # ========================================================================

    @mcp_tool()
    async def create_agent_log(
        self,
        level: str,
        message: str,
        category: str = "agent_discovery",
        error_type: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        tool_name: Optional[str] = None,
        is_retryable: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a log entry to report issues, errors, or important findings.

        Use this tool when you discover issues during your work that should be logged
        for human review or system monitoring.

        Args:
            level: Log severity level (debug, info, warning, error, critical)
            message: Clear description of what was discovered or what happened
            category: Category for filtering (agent_discovery, tool_failure, configuration_error, etc.)
            error_type: Optional error classification (timeout, not_found, validation, permission, etc.)
            context: Optional additional context as key-value pairs
            tool_name: If the issue relates to a specific tool, provide its name
            is_retryable: Whether the operation that failed could be retried

        Returns:
            Confirmation with log_id for reference
        """
        try:
            from modules.database import SessionLocal
            from modules.models import LogEntry

            # Validate level
            valid_levels = {"debug": 10, "info": 20, "warning": 30, "error": 40, "critical": 50}
            level_lower = level.lower()
            if level_lower not in valid_levels:
                return {
                    "success": False,
                    "error": f"Invalid level '{level}'. Must be one of: {', '.join(valid_levels.keys())}"
                }

            db = SessionLocal()
            try:
                # Include source in context
                log_context = context.copy() if context else {}
                log_context["source"] = "mcp_admin_server"

                log_entry = LogEntry(
                    log_id=str(uuid.uuid4()),
                    timestamp=datetime.now(timezone.utc),
                    level=valid_levels[level_lower],
                    message=message,
                    logger="mcp.admin.agent_tools",
                    category=category,
                    error_type=error_type,
                    context=log_context,
                    tool_name=tool_name,
                    is_retryable=is_retryable,
                    ecosystem_id=ecosystem_id,
                    log_scope="ecosystem" if ecosystem_id else "request",
                    tenant_isolated=bool(ecosystem_id),
                    agent_id=agent_id,
                    conversation_id=conversation_id,
                    user_id=user_id,
                    has_details=bool(error_type) or bool(tool_name) or bool(log_context),
                )
                db.add(log_entry)
                db.commit()
                db.refresh(log_entry)

                logger.info(f"Agent log created: level={level_lower}, category={category}, agent_id={agent_id}")
                return {
                    "success": True,
                    "log_id": log_entry.id,
                    "level": level_lower,
                    "category": category,
                    "message": "Log entry created successfully",
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error creating agent log: {str(e)}", exc_info=True)
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def report_error(
        self,
        message: str,
        error_type: Optional[str] = None,
        category: str = "agent_error",
        context: Optional[Dict[str, Any]] = None,
        tool_name: Optional[str] = None,
        is_retryable: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Report an error encountered during agent operation.

        This is a convenience wrapper around create_agent_log specifically for
        reporting errors. Use this when you encounter issues that should be logged
        for human review or system monitoring.

        Args:
            message: Clear description of the error
            error_type: Error classification (timeout, not_found, validation, permission, etc.)
            category: Error category for filtering (default: agent_error)
            context: Additional context as key-value pairs
            tool_name: If error relates to a specific tool
            is_retryable: Whether the failed operation could be retried
            ecosystem_id: Ecosystem where error occurred
            agent_id: Agent that encountered the error
            conversation_id: Conversation context if applicable

        Returns:
            Confirmation with log_id for reference
        """
        return await self.create_agent_log(
            level="error",
            message=message,
            category=category,
            error_type=error_type,
            context=context,
            tool_name=tool_name,
            is_retryable=is_retryable,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
        )

    # ========================================================================
    # AGENT STATUS TOOLS
    # ========================================================================

    @mcp_tool()
    async def list_agents_with_status(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List all agents in your ecosystem with their current focus statuses.

        Returns:
            List of agents with their focus statuses
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent, FocusStatus

            if not ecosystem_id:
                return {
                    "success": False,
                    "error": "Ecosystem ID not found in context",
                    "agents_with_status": []
                }

            db = SessionLocal()
            try:
                agents = db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem_id,
                    Agent.enabled == True
                ).all()

                agent_list = []
                for agent in agents:
                    # Get focus status
                    focus_status = db.query(FocusStatus).filter(
                        FocusStatus.entity_type == "agent",
                        FocusStatus.entity_id == agent.id
                    ).first()

                    agent_data = {
                        "id": agent.id,
                        "name": agent.name,
                        "slug": agent.slug,
                        "enabled": agent.enabled,
                        "is_platform_agent": agent.is_platform_agent,
                        "capabilities": agent.capabilities or [],
                    }

                    if focus_status:
                        agent_data["focus_status"] = {
                            "status_text": focus_status.status_text,
                            "updated_at": focus_status.updated_at.isoformat() if focus_status.updated_at else None,
                        }
                    else:
                        agent_data["focus_status"] = None

                    agent_list.append(agent_data)

                return {
                    "success": True,
                    "count": len(agent_list),
                    "agents_with_status": agent_list,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to list agents with status: {str(e)}")
            return {"success": False, "error": str(e), "agents_with_status": []}

    # ========================================================================
    # TOOL APPROVAL TOOLS
    # ========================================================================

    @mcp_tool()
    async def review_tool_approval(
        self,
        notification_id: int,
        action: str,
        reason: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Review and approve/deny a tool execution request.

        Args:
            notification_id: ID of the approval notification
            action: "approve" or "deny"
            reason: Optional reason for approval/denial

        Returns:
            Dict with approval status and resume result
        """
        try:
            from modules.database import SessionLocal
            from modules.services.runtime_approval_service import ConversationApprovalDecisionService

            reviewer_agent_id = agent_id

            if not reviewer_agent_id:
                return {
                    "success": False,
                    "error": "Agent ID not found in context",
                    "message": "Cannot determine reviewer agent identity"
                }

            if action not in ("approve", "deny"):
                return {
                    "success": False,
                    "error": f"Invalid action: {action}. Must be 'approve' or 'deny'",
                    "message": "Action must be either 'approve' or 'deny'"
                }

            db = SessionLocal()
            try:
                service = ConversationApprovalDecisionService(db)
                result = await service.decide(
                    action=action,
                    ecosystem_id=int(ecosystem_id) if ecosystem_id is not None else 0,
                    notification_id=notification_id,
                    reviewer_agent_id=reviewer_agent_id,
                    reason=reason,
                )

                return {
                    "success": True,
                    "action": action,
                    "notification_id": notification_id,
                    "reason": reason,
                    "message": f"Tool execution {action}d successfully",
                    "result": result,
                }
            except Exception as exc:  # pylint: disable=broad-except
                return {
                    "success": False,
                    "error": getattr(exc, "detail", str(exc)),
                    "message": str(getattr(exc, "detail", exc)),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error in review_tool_approval: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "message": f"Failed to process approval: {str(e)}"
            }
