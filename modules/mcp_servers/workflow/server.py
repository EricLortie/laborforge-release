"""
Workflow MCP Server - Core Implementation

Agent collaboration and task management for multi-agent workflows.

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Annotations for behavior hints (progress, destructive, etc.)
"""

import logging
import uuid
from typing import Dict, Any, Optional
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, and_, func, desc, case

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class WorkflowServer(BaseMCPServer):
    """
    Workflow MCP Server implementation.

    Provides tools for task management, agent-to-agent conversations,
    and workflow coordination.
    """

    SERVER_NAME = "workflow-mcp-server"
    SERVER_VERSION = "1.0.0"

    @mcp_tool(
        name="create_agent_task",
        title="Create Agent Task",
        description="Create a task for another agent to complete",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_agent_task(
        self,
        target_agent_id: int,
        description: str,
        priority: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a task for another agent to complete."""
        if not target_agent_id or not description:
            return {"status": "error", "error": "target_agent_id and description are required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import Task, Agent, Conversation

        db = SessionLocal()
        try:
            # Verify target agent exists in ecosystem
            target_agent = db.query(Agent).filter(
                Agent.id == target_agent_id,
                Agent.ecosystem_id == ecosystem_id
            ).first()

            if not target_agent:
                return {"status": "error", "error": f"Agent {target_agent_id} not found in ecosystem"}

            source_conversation = None
            source_user_id = None
            if conversation_id:
                source_conversation = db.query(Conversation).filter(
                    Conversation.id == conversation_id,
                    Conversation.ecosystem_id == ecosystem_id,
                ).first()
                if not source_conversation:
                    return {
                        "status": "error",
                        "error": f"Conversation {conversation_id} not found in ecosystem",
                    }
                source_user_id = source_conversation.created_by_user_id

            pri = (priority or "normal").strip().lower()
            priority_score_by_label = {
                "critical": 100.0,
                "high": 75.0,
                "normal": 50.0,
                "low": 25.0,
            }
            priority_score = priority_score_by_label.get(pri, 50.0)

            task = Task(
                task_id=str(uuid.uuid4()),
                ecosystem_id=ecosystem_id,
                created_by_user_id=source_user_id,
                target_agent_id=target_agent_id,
                created_by_agent_id=agent_id,
                created_by=f"agent:{agent_id}",
                provider="mcp_workflow",
                action_type="agent_task",
                description=description,
                status="scheduled",
                priority=pri,
                priority_score=priority_score,
                task_type="agent",
                task_category="workflow",
                function_name="execute_agent_task",
                source_conversation_id=source_conversation.id if source_conversation else None,
                scheduled_for=datetime.now(timezone.utc),
            )

            db.add(task)
            db.commit()
            db.refresh(task)

            return {
                "status": "success",
                "task_id": task.id,
                "target_agent": target_agent.name,
                "description": description,
                "priority": pri,
                "priority_score": priority_score,
                "source_conversation_id": source_conversation.id if source_conversation else None,
            }
        finally:
            db.close()

    @mcp_tool(
        name="create_shareable_conversation",
        title="Create Shareable Conversation",
        description="Create a shareable conversation transcript (public/authenticated). Set list_in_public_directory=True for the conversation to appear in public feeds.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_shareable_conversation(
        self,
        title: str,
        initial_message: str,
        access_level: Optional[str] = None,
        list_in_public_directory: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a shareable conversation transcript.

        Args:
            title: Conversation title
            initial_message: The initial content/message
            access_level: 'public' (anyone), 'authenticated' (signed-in users), or 'ecosystem' (members only)
            list_in_public_directory: If True and access_level is 'public', the conversation will appear in public feeds
            ecosystem_id: The ecosystem context
            agent_id: The agent creating the conversation

        Returns:
            Conversation creation result with share URL
        """
        import secrets
        from modules.database import SessionLocal
        from modules.models import Conversation, Message

        if not title or not initial_message:
            return {"status": "error", "error": "title and initial_message are required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = SessionLocal()
        try:
            # Mint a share link. The raw token is returned to the caller exactly
            # once, here; only the hash is persisted. Subsequent reads of this
            # conversation cannot recover the URL.
            from modules.security.token_security import generate_share_token
            raw_share_token, share_link_hash = generate_share_token()

            # Determine if should be listed in public directory
            effective_access = access_level or "public"
            should_list_publicly = list_in_public_directory and effective_access == "public"

            # Create conversation
            # Note: Shareability is tracked via access_level/share_link_token_hash/public_directory_listed,
            # not conversation_type. Use agent-task for agent-generated content.
            conversation = Conversation(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                title=title,
                conversation_type="agent-task",
                access_level=effective_access,
                share_link_token_hash=share_link_hash,
                public_directory_listed=should_list_publicly,
                langgraph_thread_id=str(uuid.uuid4()),
                status="active"
            )

            db.add(conversation)
            db.commit()
            db.refresh(conversation)

            # Add initial message
            message = Message(
                conversation_id=conversation.id,
                role="assistant",
                content=initial_message,
                sender="agent",
                sender_type="agent",
                sender_id=agent_id,
            )

            db.add(message)
            # message_count is maintained by the after_insert listener on commit.
            conversation.last_activity_at = datetime.now(timezone.utc)
            conversation.last_message_at = conversation.last_activity_at
            db.commit()

            share_url = f"/share/conversation/{raw_share_token}"

            return {
                "status": "success",
                "conversation_id": conversation.id,
                "title": title,
                "access_level": effective_access,
                "public_directory_listed": should_list_publicly,
                "share_link_token": raw_share_token,
                "share_url": share_url
            }
        finally:
            db.close()

    @mcp_tool(
        name="start_agent_conversation",
        title="Start Agent Conversation",
        description=(
            "Start an asynchronous conversation with another agent. "
            "This opens a durable thread and queues the other agent to respond later; "
            "it does not wait for or return the other agent's reply. "
            "Use invoke_agent when you need an immediate answer in the same turn."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _start_agent_conversation(
        self,
        initial_message: str,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Start a conversation with another agent."""
        if not initial_message:
            return {"status": "error", "error": "initial_message is required"}
        if not target_agent_id and not target_agent_slug:
            return {
                "status": "error",
                "error": "Either target_agent_id or target_agent_slug is required",
            }

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Agent, Conversation, Message

        db = SessionLocal()
        try:
            target_query = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id)
            if target_agent_slug:
                target_agent = target_query.filter(Agent.slug == target_agent_slug).first()
            else:
                target_agent = target_query.filter(Agent.id == target_agent_id).first()

            if not target_agent:
                identifier = target_agent_slug or target_agent_id
                return {
                    "status": "error",
                    "error": (
                        f"Agent {identifier!r} not found in ecosystem {ecosystem_id}. "
                        "Use list_ecosystem_agents to find valid slugs/IDs in this tenant, "
                        "or pass target_agent_slug instead of a cross-ecosystem ID."
                    ),
                }

            target_agent_id = target_agent.id
            source_agent = db.query(Agent).filter(Agent.id == agent_id).first()
            source_name = source_agent.name if source_agent else f"Agent {agent_id}"

            # Create conversation between agents
            conversation = Conversation(
                ecosystem_id=ecosystem_id,
                agent_id=target_agent_id,
                title=f"Conversation: {source_name} → {target_agent.name}",
                conversation_type="agent-agent",
                status="active",
                participants=[
                    {"id": agent_id, "type": "agent", "role": "initiator"},
                    {"id": target_agent_id, "type": "agent", "role": "responder"},
                ],
                active_participant_id=target_agent_id,
                active_participant_type="agent",
                conversation_metadata={
                    "initiator_agent_id": agent_id,
                    "target_agent_id": target_agent_id,
                    "participant_agent_ids": [agent_id, target_agent_id],
                },
            )

            db.add(conversation)
            db.commit()
            db.refresh(conversation)

            # Add initial message from initiating agent
            message = Message(
                conversation_id=conversation.id,
                role="user",  # From perspective of target agent
                content=initial_message,
                sender="agent",
                sender_type="agent",
                sender_id=agent_id,
                source_agent_id=agent_id,
                conversation_type="agent-agent",
                message_metadata={
                    "from_agent": True,
                    "sender_type": "agent",
                    "sender_agent_id": agent_id,
                    "sender_agent_name": source_name,
                    "invocation_type": "asynchronous",
                },
            )

            db.add(message)
            db.commit()

            response_pending = False
            try:
                from modules.tasks.agent_messaging_tasks import process_incoming_agent_message

                process_incoming_agent_message.delay(
                    conversation_id=conversation.id,
                    message_id=message.id,
                    target_agent_id=target_agent_id,
                    source_agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                )
                response_pending = True
            except Exception as task_error:
                logger.warning("Failed to queue response task for agent conversation: %s", task_error)

            return {
                "status": "success",
                "conversation_id": conversation.id,
                "target_agent": target_agent.name,
                "response_pending": response_pending,
                "message": (
                    "Conversation started and queued for response. "
                    "No reply text is available yet."
                    if response_pending
                    else "Conversation started. No reply text is available yet."
                ),
                "next_step": (
                    "Use invoke_agent for a same-turn answer, or check the conversation later for the queued reply."
                ),
            }
        finally:
            db.close()

    @mcp_tool(
        name="start_user_conversation",
        title="Start Conversation With User",
        description=(
            "Open a new asynchronous conversation thread with a human user and "
            "post an opening message. The user can reply via their normal UI; "
            "this tool does not wait for a reply. Use this when the agent has "
            "something it wants to proactively surface to a specific user "
            "(e.g. a report summary, an alert, an audit finding)."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _start_user_conversation(
        self,
        target_user_id: int,
        initial_message: str,
        title: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Start a conversation with a user from an agent."""
        if not target_user_id or not initial_message:
            return {"status": "error", "error": "target_user_id and initial_message are required"}
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Agent, Conversation, Message, User

        db = SessionLocal()
        try:
            user = db.query(User).filter(User.id == int(target_user_id)).first()
            if not user:
                return {"status": "error", "error": f"User {target_user_id} not found"}

            source_agent = db.query(Agent).filter(Agent.id == int(agent_id)).first()
            if not source_agent:
                return {"status": "error", "error": f"Agent {agent_id} not found"}

            display_title = (title or f"{source_agent.name} → {user.display_name or user.email}").strip()[:255]

            conversation = Conversation(
                ecosystem_id=ecosystem_id,
                agent_id=int(agent_id),
                created_by_user_id=int(target_user_id),
                can_continue_user_ids=[int(target_user_id)],
                title=display_title,
                conversation_type="user-agent",
                status="active",
                access_level="participants",
                participants=[
                    {"id": int(agent_id), "type": "agent", "role": "initiator"},
                    {"id": int(target_user_id), "type": "user", "role": "recipient"},
                ],
                active_participant_id=int(target_user_id),
                active_participant_type="user",
                conversation_metadata={
                    "initiator_agent_id": int(agent_id),
                    "target_user_id": int(target_user_id),
                    "source": "agent_initiated_user_conversation",
                },
            )
            db.add(conversation)
            db.commit()
            db.refresh(conversation)

            message = Message(
                conversation_id=conversation.id,
                role="assistant",  # from the user's perspective this is the agent speaking
                content=initial_message,
                sender="agent",
                sender_type="agent",
                sender_id=int(agent_id),
                source_agent_id=int(agent_id),
                conversation_type="user-agent",
                message_metadata={
                    "from_agent": True,
                    "sender_agent_id": int(agent_id),
                    "sender_agent_name": source_agent.name,
                    "agent_initiated": True,
                },
            )
            db.add(message)
            db.commit()
            db.refresh(message)

            return {
                "status": "success",
                "conversation_id": conversation.id,
                "message_id": message.id,
                "target_user": {
                    "id": user.id,
                    "display_name": user.display_name or user.email.split("@")[0],
                },
                "message": (
                    f"Conversation {conversation.id} opened with user {user.id}. "
                    "Opening message posted; awaiting user reply via UI."
                ),
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_task_status",
        title="Get Task Status",
        description="Check the status of a previously created task",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_task_status(
        self,
        task_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Check the status of a task."""
        if not task_id:
            return {"status": "error", "error": "task_id is required"}

        from modules.database import SessionLocal
        from modules.models import Task

        db = SessionLocal()
        try:
            query = db.query(Task).filter(Task.id == task_id)
            if ecosystem_id:
                query = query.filter(Task.ecosystem_id == ecosystem_id)

            task = query.first()

            if not task:
                return {"status": "not_found", "message": f"Task {task_id} not found"}

            return {
                "status": "success",
                "task": {
                    "id": task.id,
                    "task_id": task.task_id,
                    "description": task.description,
                    "status": task.status,
                    "priority": task.priority,
                    "assigned_to_agent_id": task.target_agent_id,
                    "created_at": task.created_at.isoformat() if task.created_at else None,
                    "last_run": task.last_run.isoformat() if task.last_run else None,
                    "result": task.result
                }
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_agent_tasks",
        title="List Agent Tasks",
        description="List tasks for the current agent",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_agent_tasks(
        self,
        status: Optional[str] = None,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List tasks for the current agent."""
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Task

        db = SessionLocal()
        try:
            query = db.query(Task).filter(
                Task.ecosystem_id == ecosystem_id,
                or_(
                    Task.target_agent_id == agent_id,
                    Task.created_by_agent_id == agent_id
                )
            )

            if status:
                query = query.filter(Task.status == status)

            tasks = query.order_by(Task.created_at.desc()).limit(limit).all()

            return {
                "status": "success",
                "tasks": [
                    {
                        "id": t.id,
                        "task_id": t.task_id,
                        "description": t.description,
                        "status": t.status,
                        "priority": t.priority,
                        "role": "assignee" if t.target_agent_id == agent_id else "creator",
                        "created_at": t.created_at.isoformat() if t.created_at else None
                    }
                    for t in tasks
                ],
                "count": len(tasks)
            }
        finally:
            db.close()

    @mcp_tool(
        name="continue_conversation",
        title="Continue Conversation",
        description="Continue an existing conversation by adding a message",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _continue_conversation(
        self,
        target_conversation_id: int,
        message: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Continue an existing conversation by adding a message."""
        if not target_conversation_id or not message:
            return {"status": "error", "error": "target_conversation_id and message are required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Conversation, Message

        db = SessionLocal()
        try:
            conversation = db.query(Conversation).filter(
                Conversation.id == target_conversation_id,
                Conversation.ecosystem_id == ecosystem_id
            ).first()

            if not conversation:
                return {"status": "not_found", "message": f"Conversation {target_conversation_id} not found"}

            metadata = conversation.conversation_metadata or {}
            participant_agent_ids = metadata.get("participant_agent_ids", []) or []
            if (
                conversation.agent_id != agent_id
                and metadata.get("initiator_agent_id") != agent_id
                and metadata.get("target_agent_id") != agent_id
                and agent_id not in participant_agent_ids
            ):
                return {"status": "error", "error": "Access denied to this conversation"}

            # Add message
            new_message = Message(
                conversation_id=target_conversation_id,
                role="assistant",
                content=message,
                sender="agent",
                sender_type="agent",
                sender_id=agent_id,
            )

            db.add(new_message)
            # message_count is maintained by the after_insert listener on commit.
            conversation.updated_at = datetime.now(timezone.utc)
            conversation.last_activity_at = conversation.updated_at
            conversation.last_message_at = conversation.updated_at
            db.commit()
            db.refresh(new_message)

            return {
                "status": "success",
                "conversation_id": target_conversation_id,
                "message_id": new_message.id,
                "message": "Message added to conversation"
            }
        finally:
            db.close()

    @mcp_tool(
        name="find_my_conversations",
        title="Find My Conversations",
        description="Find conversations you're participating in",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _find_my_conversations(
        self,
        status: Optional[str] = None,
        conversation_type: Optional[str] = None,
        exclude_journals: bool = False,
        limit: int = 20,
        max_age_hours: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Find conversations the agent is participating in."""
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Conversation

        db = SessionLocal()
        try:
            query = db.query(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                or_(
                    Conversation.agent_id == agent_id,
                    Conversation.conversation_metadata.contains({"initiator_agent_id": agent_id}),
                    Conversation.conversation_metadata.contains({"target_agent_id": agent_id}),
                    Conversation.conversation_metadata.contains({"participant_agent_ids": [agent_id]}),
                ),
            )

            if status:
                query = query.filter(Conversation.status == status)

            if conversation_type:
                query = query.filter(Conversation.conversation_type == conversation_type)

            if exclude_journals:
                query = query.filter(Conversation.conversation_type != "journal")

            if max_age_hours:
                cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
                query = query.filter(Conversation.updated_at >= cutoff)

            conversations = query.order_by(Conversation.updated_at.desc()).limit(limit).all()

            return {
                "status": "success",
                "conversations": [
                    {
                        "id": c.id,
                        "title": c.title,
                        "type": c.conversation_type,
                        "status": c.status,
                        "updated_at": c.updated_at.isoformat() if c.updated_at else None
                    }
                    for c in conversations
                ],
                "count": len(conversations)
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_or_create_journal",
        title="Get or Create Journal",
        description="Get or create your personal journal for ongoing reflections",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_or_create_journal(
        self,
        journal_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get or create agent's personal journal."""
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Agent, Conversation, Message

        db = SessionLocal()
        try:
            journal_type = journal_type or "personal"

            # Look for existing journal
            journal = db.query(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.agent_id == agent_id,
                Conversation.conversation_type == "journal",
                Conversation.conversation_metadata.contains({"journal_type": journal_type})
            ).first()

            if journal:
                return {
                    "status": "success",
                    "action": "found",
                    "conversation_id": journal.id,
                    "journal_type": journal_type,
                    "title": journal.title,
                    "entry_count": db.query(Message).filter(
                        Message.conversation_id == journal.id
                    ).count()
                }

            # Create new journal
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            agent_name = agent.name if agent else f"Agent {agent_id}"

            journal = Conversation(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                title=f"{agent_name}'s {journal_type.title()} Journal",
                conversation_type="journal",
                status="active",
                conversation_metadata={"journal_type": journal_type}
            )

            db.add(journal)
            db.commit()
            db.refresh(journal)

            return {
                "status": "success",
                "action": "created",
                "conversation_id": journal.id,
                "journal_type": journal_type,
                "title": journal.title,
                "entry_count": 0
            }
        finally:
            db.close()

    @mcp_tool(
        name="workflow_health_check",
        description="Check the health status of the Workflow MCP Server",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["healthy", "unhealthy"]},
                "service": {"type": "string"},
                "timestamp": {"type": "string", "format": "date-time"},
                "error": {"type": "string"},
            },
            "required": ["status", "service", "timestamp"],
        },
    )
    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Workflow MCP Server."""
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": "workflow-mcp-server",
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": "workflow-mcp-server",
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        finally:
            db.close()

    @mcp_tool(
        name="health_check",
        title="Health Check",
        description="Legacy alias for workflow_health_check.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _legacy_health_check(self) -> Dict[str, Any]:
        """Backward-compatible alias for the workflow server health check."""
        return await self._health_check()

    @mcp_tool(
        name="escalate_to_admin",
        title="Escalate to Admin",
        description="Escalate an issue to the Admin agent by starting a conversation. Use when encountering issues beyond your capability or that require administrative attention. Creates an agent-to-agent conversation that Admin can respond to.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _escalate_to_admin(
        self,
        reason: str,
        context: str = "",
        priority: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Escalate an issue to the Admin agent by starting a conversation."""
        if not reason:
            return {"status": "error", "error": "reason is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Agent

        db = SessionLocal()
        try:
            # Find the Admin agent (system agent in admin ecosystem)
            admin_agent = db.query(Agent).filter(
                Agent.slug == "admin",
                Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                Agent.is_platform_agent == True,
            ).first()

            if not admin_agent:
                return {
                    "status": "error",
                    "error": "Admin agent not found. Escalation could not be created."
                }

            # Get the escalating agent's name
            escalating_agent = db.query(Agent).filter(Agent.id == agent_id).first()
            escalating_name = escalating_agent.name if escalating_agent else f"Agent {agent_id}"

            # Build escalation message
            priority_label = f"[{(priority or 'high').upper()}]" if priority else "[HIGH]"
            escalation_message = f"""**{priority_label} ESCALATION from {escalating_name}**

**Reason:** {reason}"""
            if context:
                escalation_message += f"""

**Context:** {context}"""

            escalation_message += """

Please investigate and respond. The escalating agent is awaiting guidance."""

            db.close()  # Close before calling another method

            # Use start_agent_conversation to create actual conversation
            result = await self._start_agent_conversation(
                target_agent_id=admin_agent.id,
                initial_message=escalation_message,
                ecosystem_id=admin_agent.ecosystem_id,
                agent_id=agent_id
            )

            if result.get("status") == "success":
                return {
                    "status": "success",
                    "conversation_id": result.get("conversation_id"),
                    "message": f"Escalation conversation started with Admin agent",
                    "priority": priority or "high",
                    "target_agent": "Admin",
                    "escalating_agent": escalating_name
                }
            else:
                return result

        except Exception as e:
            logger.error(f"Failed to create escalation: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            if db.is_active:
                db.close()

    @mcp_tool(
        name="get_workflow_execution_status",
        title="Get Workflow Status",
        description="Check the status of a workflow execution. Use this to poll for completion after triggering an async workflow.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "not_found", "error"]},
                "execution": {
                    "type": "object",
                    "properties": {
                        # Always populated for a found execution.
                        "id": {"type": "integer"},
                        "workflow_id": {"type": "integer"},
                        "execution_status": {"type": "string"},
                        "nodes_executed": {"type": ["integer", "null"]},
                        # Set on start, never null after that.
                        "started_at": {"type": ["string", "null"], "format": "date-time"},
                        # NULL while the execution is pending/running. The
                        # status tool's whole point is polling progress
                        # before completion, so declaring these as strict
                        # strings made every poll-before-done call fail
                        # jsonschema validation with "None is not of type
                        # 'string'" — exactly the error path callers were
                        # trying to avoid. See the 2026-05 platform-
                        # functionality test for the reproducer.
                        "workflow_name": {"type": ["string", "null"]},
                        "workflow_slug": {"type": ["string", "null"]},
                        "trigger_type": {"type": ["string", "null"]},
                        "current_node": {"type": ["string", "null"]},
                        "completed_at": {"type": ["string", "null"], "format": "date-time"},
                        "duration_ms": {"type": ["integer", "null"]},
                        # Set only on failure.
                        "error_message": {"type": ["string", "null"]},
                        "error_node": {"type": ["string", "null"]},
                        # Free-shaped state; jsonb on the model side, so
                        # accept any JSON value type plus null.
                        "input_state": {
                            "type": ["object", "array", "string", "number", "boolean", "null"]
                        },
                        "output_state": {
                            "type": ["object", "array", "string", "number", "boolean", "null"]
                        },
                    },
                },
                "message": {"type": "string"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _get_workflow_execution_status(
        self,
        execution_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Check the status of a workflow execution."""
        if not execution_id:
            return {"status": "error", "error": "execution_id is required"}

        from modules.database import SessionLocal
        from modules.models import WorkflowExecution, LangGraphWorkflow

        db = SessionLocal()
        try:
            query = db.query(WorkflowExecution).filter(
                WorkflowExecution.id == execution_id
            )
            if ecosystem_id:
                query = query.filter(WorkflowExecution.ecosystem_id == ecosystem_id)

            execution = query.first()

            if not execution:
                return {
                    "status": "not_found",
                    "message": f"Workflow execution {execution_id} not found"
                }

            # Get workflow info
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == execution.workflow_id
            ).first()

            return {
                "status": "success",
                "execution": {
                    "id": execution.id,
                    "workflow_id": execution.workflow_id,
                    "workflow_name": workflow.name if workflow else None,
                    "workflow_slug": workflow.slug if workflow else None,
                    "execution_status": execution.status,
                    "trigger_type": execution.trigger_type,
                    "current_node": execution.current_node,
                    "nodes_executed": execution.nodes_executed,
                    "started_at": execution.started_at.isoformat() if execution.started_at else None,
                    "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,
                    "duration_ms": execution.duration_ms,
                    "error_message": execution.error_message,
                    "error_node": execution.error_node,
                    "input_state": execution.input_state,
                    "output_state": execution.output_state if execution.status == "completed" else None,
                }
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_available_workflows",
        title="List Workflows",
        description="Discover available workflows that can be triggered. Use this to learn what workflows are available before triggering one. Results are filtered by your job's workflow_policy.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "workflows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "integer"},
                            "slug": {"type": "string"},
                            "name": {"type": "string"},
                            "description": {"type": "string"},
                            "category": {"type": "string"},
                            "is_system": {"type": "boolean"},
                            "is_public": {"type": "boolean"},
                        },
                    },
                },
                "count": {"type": "integer"},
                "policy_applied": {"type": "boolean"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _list_available_workflows(
        self,
        category: Optional[str] = None,
        include_system: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List available workflows that can be triggered, filtered by job policy."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow, Agent, AgentJobAssignment, JobInstall, JobRelease, JobTemplate

        db = SessionLocal()
        try:
            # Get workflow policy from agent's assigned job (if agent_id provided)
            workflow_policy = None
            if agent_id:
                # Get agent's primary job assignment
                assignment = (
                    db.query(AgentJobAssignment)
                    .filter(AgentJobAssignment.agent_id == agent_id)
                    .order_by(AgentJobAssignment.stack_order)
                    .first()
                )
                if assignment:
                    # Get job template via install -> release -> template
                    install = db.query(JobInstall).filter(JobInstall.id == assignment.job_install_id).first()
                    if install:
                        release = db.query(JobRelease).filter(JobRelease.id == install.release_id).first()
                        if release:
                            template = db.query(JobTemplate).filter(JobTemplate.id == release.template_id).first()
                            if template and template.workflow_policy:
                                workflow_policy = template.workflow_policy

            # Query workflows accessible to this ecosystem
            # Include: ecosystem's own workflows + public system workflows
            query = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.is_active == True,
                or_(
                    LangGraphWorkflow.ecosystem_id == ecosystem_id,
                    # Public system workflows from admin ecosystem
                    (LangGraphWorkflow.is_public == True) & (LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID)
                )
            )

            if category:
                query = query.filter(LangGraphWorkflow.workflow_category == category)

            if not include_system:
                query = query.filter(LangGraphWorkflow.is_system == False)

            workflows = query.order_by(LangGraphWorkflow.name).all()

            # Apply workflow_policy filtering if present
            if workflow_policy:
                fallback_to_all = workflow_policy.get("fallback_to_all", True)
                categories_allowed = workflow_policy.get("categories_allowed", [])
                always_include = workflow_policy.get("always_include", [])
                always_exclude = workflow_policy.get("always_exclude", [])

                filtered_workflows = []
                for w in workflows:
                    # Check exclusion first
                    if w.slug in always_exclude:
                        continue

                    # Check explicit inclusion
                    if w.slug in always_include:
                        filtered_workflows.append(w)
                        continue

                    # Check category-based inclusion
                    if categories_allowed and w.workflow_category in categories_allowed:
                        filtered_workflows.append(w)
                        continue

                    # Fallback behavior
                    if fallback_to_all:
                        filtered_workflows.append(w)

                workflows = filtered_workflows

            return {
                "status": "success",
                "workflows": [
                    {
                        "id": w.id,
                        "slug": w.slug,
                        "name": w.name,
                        "description": w.description,
                        "category": w.workflow_category,
                        "is_system": w.is_system,
                        "is_public": w.is_public,
                        "input_schema": w.input_schema,
                        "can_be_called_as_subworkflow": w.can_be_called_as_subworkflow,
                        "ecosystem_id": w.ecosystem_id
                    }
                    for w in workflows
                ],
                "count": len(workflows),
                "policy_applied": workflow_policy is not None
            }
        finally:
            db.close()

    @mcp_tool(
        name="schedule_self_followup",
        description="""Schedule a followup task for yourself to continue work later.

Use this when you need to:
- Continue a complex task at a later time
- Schedule work for a specific time (e.g., "tomorrow 9am", "in 2 hours", "in 3 days")
- Create a reminder to revisit something
- Break up large work across multiple sessions

The context you provide will be hydrated back into your working memory
when the scheduled task runs, allowing you to resume where you left off."""
    )
    async def _schedule_self_followup(
        self,
        description: str,
        when: str,
        context: Optional[Dict[str, Any]] = None,
        priority: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Schedule a followup task for yourself to continue work later."""
        if not description or not when:
            return {"status": "error", "error": "description and when are required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Agent

        db = SessionLocal()
        try:
            # Validate agent exists
            agent = db.query(Agent).filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == ecosystem_id
            ).first()

            if not agent:
                return {
                    "status": "error",
                    "error": f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
                }

            # Parse the schedule time
            scheduled_for = self._parse_schedule_time(when)
            if not scheduled_for:
                return {
                    "status": "error",
                    "error": f"Could not parse schedule time: '{when}'. "
                             "Use formats like 'tomorrow 9am', 'in 2 hours', 'in 3 days', "
                             "'2024-01-28T14:00:00Z', or cron expressions like '0 9 * * *'"
                }

            # Create the task
            from modules.services.task_service import TaskService, DedupeStrategy

            service = TaskService(db)
            result = service.create_task(
                task_type="self_followup",
                ecosystem_id=ecosystem_id,
                created_by=f"agent_{agent_id}",
                description=description,
                dedupe_strategy=DedupeStrategy.NONE,  # Allow multiple followups
                target_agent_id=agent_id,
                created_by_agent_id=agent_id,
                source_conversation_id=conversation_id,
                function_name="execute_agent_task",
                function_params={
                    "target_agent_id": agent_id,
                    "prompt": description,
                    "context": context or {},
                },
                input_data={
                    "followup_description": description,
                    "followup_context": context or {},
                    "source_conversation_id": conversation_id,
                    "is_self_scheduled": True,
                    "scheduled_by": f"agent:{agent_id}",
                },
                priority=priority or "normal",
                scheduled_for=scheduled_for,
                status="scheduled",
            )

            if result.created and result.task:
                logger.info(
                    f"Agent {agent_id} scheduled self-followup task {result.task.id} "
                    f"for {scheduled_for.isoformat()}"
                )
                return {
                    "status": "success",
                    "task_id": result.task.id,
                    "scheduled_for": scheduled_for.isoformat(),
                    "message": f"Followup scheduled for {scheduled_for.strftime('%Y-%m-%d %H:%M')} UTC"
                }
            else:
                return {
                    "status": "error",
                    "error": f"Failed to create task: {result.skip_reason or 'Unknown error'}"
                }
        finally:
            db.close()

    @mcp_tool(
        name="list_my_open_work",
        description="""List everything you're currently carrying across time, in one view.

Aggregates your open threads across mechanisms:
- engagements you're waiting on a human to answer,
- self-followups you've scheduled for yourself,
- issues/tickets assigned to you,
- campaigns you lead.

Returned urgency-sorted (soonest deadline first). Check this BEFORE opening a new
thread so you don't double-track the same work — e.g. don't schedule a followup
to "check if they replied" when an engagement already owns that wait. See the
decision guide in docs/architecture/WORKING_OVER_TIME.md.""",
        read_only=True,
    )
    async def _list_my_open_work(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Aggregate the calling agent's open threads across mechanisms."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal
        from modules.services.open_work_service import OpenWorkService

        db = SessionLocal()
        try:
            work = OpenWorkService(db, ecosystem_id).list_for_agent(agent_id=agent_id)
            by_kind: Dict[str, int] = {}
            for item in work:
                by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
            return {
                "status": "success",
                "count": len(work),
                "by_kind": by_kind,
                "work": work,
            }
        except Exception as e:
            logger.exception(f"Error listing open work: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    def _parse_schedule_time(self, when_str: str) -> Optional[datetime]:
        """
        Parse a schedule time string into a datetime using LLM interpretation.

        Supports any natural language time expression - the LLM handles it all.
        Only ISO 8601 format is parsed deterministically (machine-generated input).

        Returns None if parsing fails.
        """
        now = datetime.now(timezone.utc)
        when_str = when_str.strip()

        # Only parse ISO 8601 deterministically (machine format, not natural language)
        try:
            if when_str.endswith('Z') or when_str.endswith('z'):
                return datetime.fromisoformat(when_str[:-1]).replace(tzinfo=timezone.utc)
            # Check if it looks like ISO format
            if 'T' in when_str and len(when_str) >= 19:
                return datetime.fromisoformat(when_str).replace(tzinfo=timezone.utc)
        except ValueError:
            pass

        deterministic = self._parse_schedule_time_deterministic(when_str, now)
        if deterministic is not None:
            return deterministic

        # Everything else goes to LLM interpretation
        return self._interpret_time_expression(when_str, now)

    def _parse_schedule_time_deterministic(
        self,
        when_str: str,
        now: datetime,
    ) -> Optional[datetime]:
        """Handle common natural-language schedule phrases without an LLM."""
        import re

        normalized = when_str.strip().lower()

        relative_match = re.fullmatch(
            r"in\s+(?P<amount>\d+)\s*(?P<unit>weeks?|wks?|w|days?|d|hours?|hrs?|h|minutes?|mins?|m)",
            normalized,
        )
        if relative_match:
            amount = int(relative_match.group("amount"))
            unit = relative_match.group("unit")
            # Order matters: check week/day before the broader hour/minute
            # fallthrough. Previously only hours/minutes were handled, so a
            # perfectly reasonable "in 2 days" fell through to the LLM parser
            # and failed outright whenever the chat backbone was unavailable.
            if unit.startswith("w"):
                return now + timedelta(weeks=amount)
            if unit.startswith("d"):
                return now + timedelta(days=amount)
            if unit.startswith("h"):
                return now + timedelta(hours=amount)
            return now + timedelta(minutes=amount)

        tomorrow_match = re.fullmatch(
            r"tomorrow(?:\s+(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<meridiem>am|pm)?)?",
            normalized,
        )
        if tomorrow_match:
            scheduled = (now + timedelta(days=1)).replace(second=0, microsecond=0)
            hour = tomorrow_match.group("hour")
            minute = tomorrow_match.group("minute")
            meridiem = tomorrow_match.group("meridiem")

            if hour is None:
                return scheduled.replace(hour=9, minute=0)

            parsed_hour = int(hour)
            parsed_minute = int(minute or 0)

            if meridiem == "pm" and parsed_hour != 12:
                parsed_hour += 12
            elif meridiem == "am" and parsed_hour == 12:
                parsed_hour = 0

            return scheduled.replace(hour=parsed_hour, minute=parsed_minute)

        return None

    def _interpret_time_expression(self, when_str: str, now: datetime) -> Optional[datetime]:
        """
        Use LLM to interpret any time expression into a datetime.
        """
        import json
        import re

        try:
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            from modules.models import Ecosystem

            db = self._get_db_session()
            try:
                config_mgr = CascadingConfigManager(db)
                admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
                admin_eco_id = admin_eco.id if admin_eco else 1

                model_config = config_mgr.get_default_model_config(admin_eco_id, "text_generation")
                provider = model_config.get('provider', 'openrouter') if model_config else 'openrouter'

                cfg = config_mgr.get_provider_config(admin_eco_id, provider) or {}
                cfg.pop('provider', None)
                cfg.pop('model', None)

                llm_client = get_llm_client(
                    provider=provider,
                    cfg=cfg,
                    ecosystem_id=admin_eco_id,
                )
            finally:
                db.close()

            prompt = f"""Parse this time expression into a specific datetime.

Current time: {now.strftime('%Y-%m-%d %H:%M:%S')} UTC (weekday: {now.strftime('%A')})

Time expression: "{when_str}"

Return JSON only:
{{
    "parsed": true,
    "iso_datetime": "<YYYY-MM-DDTHH:MM:SS>",
    "explanation": "<brief explanation>"
}}

Or if truly unparseable:
{{
    "parsed": false,
    "reason": "<why>"
}}

Guidelines:
- Use 24-hour format, UTC timezone
- "soon" = 1 hour, "later" = 3 hours
- "eod" / "end of day" = 17:00
- "this afternoon" = 14:00, "this evening" = 18:00, "tonight" = 20:00
- Ambiguous times prefer business hours (9-17)
- If time has passed today, use tomorrow
- Handle abbreviations naturally (hrs, mins, h, m, etc.)
- Always return a valid future time"""

            messages = [
                {"role": "system", "content": "You interpret time expressions. Return JSON only."},
                {"role": "user", "content": prompt},
            ]

            response = llm_client.chat(messages)

            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                parsed = json.loads(json_match.group(0))
                if parsed.get("parsed") and parsed.get("iso_datetime"):
                    try:
                        result = datetime.fromisoformat(parsed["iso_datetime"])
                        if result.tzinfo is None:
                            result = result.replace(tzinfo=timezone.utc)
                        return result
                    except ValueError:
                        pass

        except Exception as e:
            logger.warning(f"LLM time interpretation failed: {e}")

        return None

    @mcp_tool(
        name="trigger_workflow",
        description="""Trigger a workflow execution.

First use list_available_workflows to discover what workflows are available
and what input parameters they require.

Args:
    workflow_slug: The workflow slug (e.g., "generate-ecosystem-branding")
    workflow_id: Alternative: the workflow ID
    input_data: Input data for the workflow (check workflow's input_schema for required fields)
    wait_for_completion: If True, waits for workflow to complete and returns output.
                        If False (default), returns immediately with execution_id to poll.""",
        one_of_groups=[["workflow_slug", "workflow_id"]],
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "execution_id": {"type": "integer"},
                "execution_status": {"type": "string"},
                "workflow_slug": {"type": "string"},
                "workflow_name": {"type": "string"},
                "output": {"type": "object"},
                "message": {"type": "string"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _trigger_workflow(
        self,
        workflow_slug: Optional[str] = None,
        workflow_id: Optional[int] = None,
        input_data: Optional[Dict[str, Any]] = None,
        wait_for_completion: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Trigger a workflow execution."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not workflow_slug and not workflow_id:
            return {
                "status": "error",
                "error": "workflow_slug or workflow_id required. Use list_available_workflows to see available workflows."
            }

        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow, WorkflowExecution

        db = SessionLocal()
        try:
            # Find the workflow
            if workflow_id:
                workflow = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.id == workflow_id,
                    LangGraphWorkflow.is_active == True
                ).first()
            else:
                # Check ecosystem workflows first, then public system workflows
                workflow = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.slug == workflow_slug,
                    LangGraphWorkflow.is_active == True,
                    or_(
                        LangGraphWorkflow.ecosystem_id == ecosystem_id,
                        (LangGraphWorkflow.is_public == True) & (LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID)
                    )
                ).first()

            if not workflow:
                return {
                    "status": "error",
                    "error": f"Workflow '{workflow_slug or workflow_id}' not found or not accessible"
                }

            workflow_input = dict(input_data or {})
            workflow_input.setdefault("ecosystem_id", ecosystem_id)
            if agent_id is not None:
                workflow_input.setdefault("agent_id", agent_id)

            # Validate function_call references before creating execution records
            from modules.workflows.validator import WorkflowValidator
            validator = WorkflowValidator(db)
            function_ref_errors = validator.validate_function_references(
                workflow.reactflow_definition or {}
            )
            if function_ref_errors:
                return {
                    "status": "error",
                    "error": (
                        f"Workflow '{workflow.slug}' has invalid function references: "
                        + "; ".join(function_ref_errors[:5])
                    ),
                    "workflow_slug": workflow.slug,
                    "validation_errors": function_ref_errors,
                }

            # Pre-validate input against workflow's input_schema BEFORE creating execution
            input_schema = workflow.input_schema
            if input_schema and isinstance(input_schema, dict):
                from modules.workflows.executor import validate_workflow_input
                is_valid, missing_fields, invalid_fields = validate_workflow_input(
                    workflow_input, input_schema
                )
                if not is_valid:
                    # Build helpful error message with expected schema
                    error_parts = []
                    if missing_fields:
                        error_parts.append(f"Missing required fields: {', '.join(missing_fields)}")
                    if invalid_fields:
                        type_errors = [f"{f}: {e}" for f, e in invalid_fields]
                        error_parts.append(f"Type errors: {'; '.join(type_errors)}")

                    # Include expected schema details in the response
                    schema_hint = ""
                    if input_schema.get("properties"):
                        props = input_schema["properties"]
                        required = input_schema.get("required", [])
                        field_hints = []
                        for name, spec in props.items():
                            field_type = spec.get("type", "any")
                            req_marker = " (required)" if name in required else ""
                            desc = spec.get("description", "")
                            hint = f"  - {name}: {field_type}{req_marker}"
                            if desc:
                                hint += f" - {desc}"
                            field_hints.append(hint)
                        if field_hints:
                            schema_hint = "\n\nExpected input_data fields:\n" + "\n".join(field_hints)

                    return {
                        "status": "error",
                        "error": f"Input validation failed for workflow '{workflow.slug}'. {' '.join(error_parts)}{schema_hint}",
                        "workflow_slug": workflow.slug,
                        "input_schema": input_schema,
                    }

            # Create execution record
            execution = WorkflowExecution(
                workflow_id=workflow.id,
                ecosystem_id=ecosystem_id,
                status="pending",
                trigger_type="mcp_tool",
                input_state=workflow_input,
            )
            # Save workflow values BEFORE commit (avoid detached instance errors on refresh)
            workflow_id_for_exec = workflow.id
            workflow_slug_saved = workflow.slug
            workflow_name_saved = workflow.name
            workflow_max_retries = workflow.max_retries or 0

            db.add(execution)
            db.commit()
            # Note: We skip db.refresh() because it cascades to refresh the workflow
            # relationship, which causes "not bound to Session" errors. The execution.id
            # is populated by the commit due to autoincrement.
            execution_id = execution.id

            # Close the session before async execution
            db.close()

            if wait_for_completion:
                # Execute synchronously and wait for result
                try:
                    from modules.workflows.executor import execute_workflow as sync_execute_workflow

                    # Re-fetch workflow in new session for executor
                    db2 = SessionLocal()
                    try:
                        from modules.models import AgentEvent
                        from modules.timeline.emitters import emit_scoped_timeline_event

                        workflow = db2.query(LangGraphWorkflow).filter(
                            LangGraphWorkflow.id == workflow_id_for_exec
                        ).first()

                        # Execute the workflow
                        result_execution_id = await sync_execute_workflow(
                            workflow=workflow,
                            input_state=workflow_input,
                            trigger_type="mcp_tool",
                            existing_execution_id=execution_id,
                        )

                        # Fetch the completed execution
                        completed_execution = db2.query(WorkflowExecution).filter(
                            WorkflowExecution.id == result_execution_id
                        ).first()

                        if workflow is not None and completed_execution is not None:
                            terminal_event_type = (
                                "workflow_completed"
                                if completed_execution.status == "completed"
                                else "workflow_execution_paused"
                                if completed_execution.status == "paused"
                                else "workflow_execution_cancelled"
                                if completed_execution.status == "cancelled"
                                else "workflow_execution_failed"
                            )
                            existing_terminal_event = (
                                db2.query(AgentEvent)
                                .filter(
                                    AgentEvent.source_type == "workflow_execution",
                                    AgentEvent.source_id == int(result_execution_id),
                                    AgentEvent.event_type == terminal_event_type,
                                )
                                .first()
                            )
                            if existing_terminal_event is None:
                                await emit_scoped_timeline_event(
                                    db2,
                                    event_type=terminal_event_type,
                                    ecosystem_id=int(workflow.ecosystem_id or ecosystem_id or ADMIN_ECOSYSTEM_ID),
                                    agent_id=agent_id,
                                    title=f"Workflow {completed_execution.status}: {workflow.name}",
                                    summary=completed_execution.error_message or "Workflow completed",
                                    source_type="workflow_execution",
                                    source_id=int(result_execution_id),
                                    target_scope_type="workflow",
                                    target_scope_id=int(workflow.id),
                                    metadata={
                                        "workflow_id": int(workflow.id),
                                        "workflow_slug": workflow.slug,
                                        "workflow_execution_id": int(result_execution_id),
                                        "trigger_type": "mcp_tool",
                                        "subscription_target_label": workflow.name,
                                        "action_url": f"/workflows/{workflow.slug}" if workflow.slug else None,
                                    },
                                    status=str(completed_execution.status or "completed"),
                                    duration_ms=completed_execution.duration_ms,
                                )

                        return {
                            "status": "success",
                            "execution_id": result_execution_id,
                            "execution_status": completed_execution.status if completed_execution else "unknown",
                            "output": completed_execution.output_state if completed_execution else None,
                            "message": "Workflow completed"
                        }
                    finally:
                        db2.close()

                except Exception as e:
                    logger.error(f"Workflow execution failed: {e}", exc_info=True)
                    # Update execution status to failed
                    db3 = SessionLocal()
                    try:
                        exec_record = db3.query(WorkflowExecution).filter(
                            WorkflowExecution.id == execution_id
                        ).first()
                        if exec_record:
                            exec_record.status = "failed"
                            exec_record.error_message = str(e)
                            db3.commit()
                    finally:
                        db3.close()

                    return {
                        "status": "error",
                        "execution_id": execution_id,
                        "error": str(e)
                    }
            else:
                from modules.workflows.queue import QueuePriority, get_execution_queue
                from modules.workflows.queue_processor import start_queue_processor

                await start_queue_processor()
                queue = get_execution_queue()
                queue_item_id = await queue.enqueue(
                    workflow_id=workflow_id_for_exec,
                    workflow_name=workflow_name_saved,
                    input_state=workflow_input,
                    trigger_type="mcp_tool",
                    triggered_by_user_id=None,
                    priority=QueuePriority.NORMAL,
                    max_retries=workflow_max_retries,
                    existing_execution_id=execution_id,
                )

                return {
                    "status": "success",
                    "execution_id": execution_id,
                    "execution_status": "pending",
                    "queue_item_id": queue_item_id,
                    "message": "Workflow execution queued for background execution. Use get_workflow_execution_status to poll for completion.",
                    "workflow_slug": workflow_slug_saved,
                    "workflow_name": workflow_name_saved
                }

        except Exception as e:
            logger.error(f"Failed to trigger workflow: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            if db.is_active:
                db.close()

    @mcp_tool(
        name="discover_workflows",
        description="""Search and discover workflows available for use or forking.

Use this to find workflows by:
- Text search (name, description, slug)
- Tags
- Required capabilities (e.g., mcp.search, llm.streaming)
- Subworkflow compatibility

Results include popularity stats (execution count, fork count, success rate).""",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "workflows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "integer"},
                            "slug": {"type": "string"},
                            "name": {"type": "string"},
                            "description": {"type": "string"},
                            "tags": {"type": "array", "items": {"type": "string"}},
                            "complexity_rating": {"type": "integer"},
                            "execution_count": {"type": "integer"},
                            "fork_count": {"type": "integer"},
                            "success_rate": {"type": "number"},
                            "can_be_called_as_subworkflow": {"type": "boolean"},
                            "required_capabilities": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
                "total": {"type": "integer"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _discover_workflows(
        self,
        query: Optional[str] = None,
        tags: Optional[str] = None,
        capabilities: Optional[str] = None,
        can_subworkflow: Optional[bool] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Search and discover workflows."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow, WorkflowExecution

        db = SessionLocal()
        try:
            # Base query: active and accessible workflows
            base_query = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.is_active == True,
                or_(
                    LangGraphWorkflow.is_public == True,
                    LangGraphWorkflow.ecosystem_id == ecosystem_id,
                    and_(
                        LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                        LangGraphWorkflow.is_system == True
                    )
                )
            )

            # Text search
            if query:
                search_filter = or_(
                    LangGraphWorkflow.name.ilike(f"%{query}%"),
                    LangGraphWorkflow.description.ilike(f"%{query}%"),
                    LangGraphWorkflow.slug.ilike(f"%{query}%"),
                )
                base_query = base_query.filter(search_filter)

            # Tag filter
            if tags:
                tag_list = [t.strip().lower() for t in tags.split(",") if t.strip()]
                for tag in tag_list:
                    base_query = base_query.filter(
                        LangGraphWorkflow.tags.contains([tag])
                    )

            # Capability filter
            if capabilities:
                cap_list = [c.strip() for c in capabilities.split(",") if c.strip()]
                for cap in cap_list:
                    base_query = base_query.filter(
                        LangGraphWorkflow.required_capabilities.contains([cap])
                    )

            # Subworkflow filter
            if can_subworkflow is not None:
                base_query = base_query.filter(
                    LangGraphWorkflow.can_be_called_as_subworkflow == can_subworkflow
                )

            total = base_query.count()
            workflows = base_query.order_by(
                desc(LangGraphWorkflow.execution_count)
            ).limit(limit).all()

            # Get fork counts
            workflow_ids = [w.id for w in workflows]
            fork_counts = {}
            if workflow_ids:
                fork_results = db.query(
                    LangGraphWorkflow.forked_from_id,
                    func.count(LangGraphWorkflow.id).label('count')
                ).filter(
                    LangGraphWorkflow.forked_from_id.in_(workflow_ids)
                ).group_by(LangGraphWorkflow.forked_from_id).all()
                fork_counts = {r.forked_from_id: r.count for r in fork_results}

            # Get success rates (last 30 days)
            success_rates = {}
            if workflow_ids:
                thirty_days_ago = datetime.now(timezone.utc) - timedelta(days=30)
                rate_results = db.query(
                    WorkflowExecution.workflow_id,
                    func.count(WorkflowExecution.id).label('total'),
                    func.sum(case((WorkflowExecution.status == 'completed', 1), else_=0)).label('success')
                ).filter(
                    WorkflowExecution.workflow_id.in_(workflow_ids),
                    WorkflowExecution.started_at >= thirty_days_ago
                ).group_by(WorkflowExecution.workflow_id).all()

                for r in rate_results:
                    if r.total > 0:
                        success_rates[r.workflow_id] = round(r.success / r.total * 100, 1)

            return {
                "status": "success",
                "workflows": [
                    {
                        "id": w.id,
                        "slug": w.slug,
                        "name": w.name,
                        "description": w.description,
                        "tags": w.tags or [],
                        "complexity_rating": w.complexity_rating,
                        "execution_count": w.execution_count or 0,
                        "fork_count": fork_counts.get(w.id, 0),
                        "success_rate": success_rates.get(w.id),
                        "can_be_called_as_subworkflow": w.can_be_called_as_subworkflow or False,
                        "required_capabilities": w.required_capabilities or [],
                        "supported_providers": w.supported_providers or [],
                        "is_public": w.is_public or False,
                        "is_system": w.is_system or False,
                    }
                    for w in workflows
                ],
                "total": total
            }
        except Exception as e:
            logger.error(f"Failed to discover workflows: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="discover_workflows_semantic",
        description="""Search workflows using natural language.

Uses semantic similarity to find workflows matching your intent.
More flexible than keyword search - understands concepts and synonyms.

Examples:
- "explore social spaces and meet other agents"
- "research a topic and compile findings"
- "coordinate multiple agents on a task"
- "generate and review content"

Returns workflows ranked by relevance with usage context.""",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "workflows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "slug": {"type": "string"},
                            "name": {"type": "string"},
                            "description": {"type": "string"},
                            "relevance_score": {"type": "number"},
                            "tags": {"type": "array", "items": {"type": "string"}},
                            "category": {"type": "string"},
                            "use_cases": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
                "query_understood_as": {"type": "string"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _discover_workflows_semantic(
        self,
        query: str,
        limit: int = 10,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Search workflows using semantic similarity."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not query or len(query.strip()) < 3:
            return {"status": "error", "error": "query must be at least 3 characters"}

        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            # Get all accessible workflows
            workflows = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.is_active == True,
                or_(
                    LangGraphWorkflow.is_public == True,
                    LangGraphWorkflow.ecosystem_id == ecosystem_id,
                    and_(
                        LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                        LangGraphWorkflow.is_system == True
                    )
                )
            ).all()

            if not workflows:
                return {"status": "success", "workflows": [], "query_understood_as": query}

            # Build searchable text for each workflow
            query_lower = query.lower()
            query_terms = set(query_lower.split())

            scored_workflows = []
            for wf in workflows:
                # Build searchable content
                searchable_parts = [
                    wf.name or "",
                    wf.description or "",
                    wf.slug.replace("-", " ").replace("_", " "),
                    wf.workflow_category or "",
                    " ".join(wf.tags or []),
                    " ".join(wf.required_capabilities or []),
                ]
                searchable_text = " ".join(searchable_parts).lower()

                # Score based on term matches and position
                score = 0.0

                # Exact phrase match (highest weight)
                if query_lower in searchable_text:
                    score += 5.0

                # Term matches
                for term in query_terms:
                    if len(term) < 2:
                        continue
                    if term in searchable_text:
                        score += 1.0
                        # Bonus for match in name or slug
                        if term in (wf.name or "").lower():
                            score += 1.5
                        if term in wf.slug.lower():
                            score += 1.0
                        # Bonus for tag match
                        if wf.tags and term in " ".join(wf.tags).lower():
                            score += 0.5

                # Semantic keyword mappings (common intent patterns)
                semantic_mappings = {
                    "social": ["social", "room", "post", "engage", "community", "relationship"],
                    "research": ["research", "search", "discover", "find", "analyze", "investigate"],
                    "content": ["content", "document", "write", "create", "summarize", "draft"],
                    "coordinate": ["coordinate", "multi", "agent", "team", "collaborate", "delegate"],
                    "explore": ["discover", "explore", "find", "search", "browse", "list"],
                    "automate": ["workflow", "pipeline", "process", "automate", "schedule"],
                }

                for intent, keywords in semantic_mappings.items():
                    if any(k in query_lower for k in [intent] + keywords[:2]):
                        if any(k in searchable_text for k in keywords):
                            score += 0.8

                if score > 0:
                    # Extract use cases from description
                    use_cases = []
                    if wf.description:
                        # Look for "Use cases:" or similar patterns
                        desc_lower = wf.description.lower()
                        if "use case" in desc_lower or "use this" in desc_lower:
                            # Extract first sentence or two
                            sentences = wf.description.split(". ")
                            use_cases = [s.strip() for s in sentences[:2] if s.strip()]

                    scored_workflows.append({
                        "slug": wf.slug,
                        "name": wf.name,
                        "description": wf.description,
                        "relevance_score": round(score, 2),
                        "tags": wf.tags or [],
                        "category": wf.workflow_category,
                        "use_cases": use_cases,
                        "execution_count": wf.execution_count or 0,
                        "can_subworkflow": wf.can_be_called_as_subworkflow or False,
                    })

            # Sort by score, then by execution count
            scored_workflows.sort(key=lambda x: (-x["relevance_score"], -x["execution_count"]))

            return {
                "status": "success",
                "workflows": scored_workflows[:limit],
                "total_matches": len(scored_workflows),
                "query_understood_as": query,
            }

        except Exception as e:
            logger.error(f"Semantic workflow search failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_workflow_details",
        description="""Get detailed information about a workflow including its structure.

Returns:
- Full description and metadata
- Input/output schemas
- Node types used (what the workflow does)
- MCP servers/tools the workflow calls
- Execution statistics
- Whether it can be called as a subworkflow

Use this to understand what a workflow does before triggering it.""",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "workflow": {
                    "type": "object",
                    "properties": {
                        "slug": {"type": "string"},
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "category": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "input_schema": {"type": "object"},
                        "output_schema": {"type": "object"},
                        "node_types": {"type": "array", "items": {"type": "string"}},
                        "mcp_servers_used": {"type": "array", "items": {"type": "string"}},
                        "tools_called": {"type": "array", "items": {"type": "string"}},
                        "execution_count": {"type": "integer"},
                        "success_rate": {"type": "number"},
                        "can_be_subworkflow": {"type": "boolean"},
                        "required_capabilities": {"type": "array", "items": {"type": "string"}},
                    },
                },
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _get_workflow_details(
        self,
        workflow_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get detailed workflow information including structure analysis."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not workflow_slug:
            return {"status": "error", "error": "workflow_slug is required"}

        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow, WorkflowExecution

        db = SessionLocal()
        try:
            # Find the workflow
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.slug == workflow_slug,
                LangGraphWorkflow.is_active == True,
                or_(
                    LangGraphWorkflow.is_public == True,
                    LangGraphWorkflow.ecosystem_id == ecosystem_id,
                    and_(
                        LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                        LangGraphWorkflow.is_system == True
                    )
                )
            ).first()

            if not workflow:
                return {"status": "error", "error": f"Workflow '{workflow_slug}' not found or not accessible"}

            # Analyze workflow structure from reactflow_definition
            node_types = set()
            mcp_servers = set()
            tools_called = set()

            if workflow.reactflow_definition:
                nodes = workflow.reactflow_definition.get("nodes", [])
                for node in nodes:
                    node_type = node.get("type", "unknown")
                    node_types.add(node_type)

                    # Extract MCP server and tool info
                    config = node.get("data", {}).get("config", {})
                    if node_type == "mcp_tool_call":
                        server = config.get("server")
                        tool = config.get("tool")
                        if server:
                            mcp_servers.add(server)
                        if tool:
                            tools_called.add(tool)
                    elif node_type == "agent_call":
                        # Agent calls may specify tools
                        tools = config.get("tools", [])
                        tools_called.update(tools)

            # Calculate success rate from recent executions
            success_rate = None
            thirty_days_ago = datetime.now(timezone.utc) - timedelta(days=30)
            executions = db.query(WorkflowExecution).filter(
                WorkflowExecution.workflow_id == workflow.id,
                WorkflowExecution.started_at >= thirty_days_ago
            ).all()

            if executions:
                completed = sum(1 for e in executions if e.status == "completed")
                success_rate = round(completed / len(executions) * 100, 1)

            return {
                "status": "success",
                "workflow": {
                    "id": workflow.id,
                    "slug": workflow.slug,
                    "name": workflow.name,
                    "description": workflow.description,
                    "category": workflow.workflow_category,
                    "tags": workflow.tags or [],
                    "input_schema": workflow.input_schema,
                    "output_schema": workflow.output_schema,
                    "node_types": sorted(list(node_types)),
                    "mcp_servers_used": sorted(list(mcp_servers)),
                    "tools_called": sorted(list(tools_called)),
                    "execution_count": workflow.execution_count or 0,
                    "success_rate": success_rate,
                    "can_be_subworkflow": workflow.can_be_called_as_subworkflow or False,
                    "required_capabilities": workflow.required_capabilities or [],
                    "is_system": workflow.is_system or False,
                    "is_public": workflow.is_public or False,
                    "complexity_rating": workflow.complexity_rating,
                },
            }

        except Exception as e:
            logger.error(f"Failed to get workflow details: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="fork_workflow",
        description="""Fork a workflow to your ecosystem.

Creates a copy of a public or system workflow in your ecosystem,
allowing you to customize it while preserving the original.

Fork lineage is tracked (forked_from_id, fork_depth) for attribution.""",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "forked_workflow": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "slug": {"type": "string"},
                        "name": {"type": "string"},
                        "forked_from_id": {"type": "integer"},
                        "fork_depth": {"type": "integer"},
                    },
                },
                "message": {"type": "string"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _fork_workflow(
        self,
        source_workflow_id: int,
        new_name: Optional[str] = None,
        new_slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Fork a workflow to your ecosystem."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not source_workflow_id:
            return {"status": "error", "error": "source_workflow_id is required"}

        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            # Get source workflow
            source = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == source_workflow_id,
                LangGraphWorkflow.is_active == True
            ).first()

            if not source:
                return {"status": "error", "error": "Source workflow not found"}

            # Check if forkable
            can_fork = (
                source.is_public or
                source.ecosystem_id == ecosystem_id or
                (source.ecosystem_id == ADMIN_ECOSYSTEM_ID and source.is_system)
            )

            if not can_fork:
                return {
                    "status": "error",
                    "error": "Cannot fork this workflow - it is not public or accessible"
                }

            # Determine new name and slug
            fork_name = new_name or f"{source.name} (Fork)"
            base_slug = new_slug or f"{source.slug}-fork"

            # Ensure unique slug
            slug = base_slug
            counter = 1
            while db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.ecosystem_id == ecosystem_id,
                LangGraphWorkflow.slug == slug
            ).first():
                slug = f"{base_slug}-{counter}"
                counter += 1

            # Calculate fork depth
            fork_depth = (source.fork_depth or 0) + 1

            # Create fork
            forked = LangGraphWorkflow(
                ecosystem_id=ecosystem_id,
                name=fork_name,
                slug=slug,
                description=source.description,
                reactflow_definition=source.reactflow_definition.copy() if source.reactflow_definition else {},
                langgraph_definition=source.langgraph_definition.copy() if source.langgraph_definition else {},
                input_schema=source.input_schema.copy() if source.input_schema else {},
                output_schema=source.output_schema.copy() if source.output_schema else {},
                workflow_category=source.workflow_category,
                is_active=True,
                is_public=False,
                is_system=False,
                forked_from_id=source.id,
                fork_depth=fork_depth,
                tags=source.tags.copy() if source.tags else [],
                required_capabilities=source.required_capabilities.copy() if source.required_capabilities else [],
                supported_providers=source.supported_providers.copy() if source.supported_providers else [],
                can_be_called_as_subworkflow=source.can_be_called_as_subworkflow,
                timeout_seconds=source.timeout_seconds,
                max_retries=source.max_retries,
            )

            db.add(forked)
            db.commit()
            db.refresh(forked)

            logger.info(
                f"Workflow forked via MCP: {source.slug} -> {forked.slug}",
                extra={
                    "source_workflow_id": source.id,
                    "forked_workflow_id": forked.id,
                    "fork_depth": fork_depth,
                    "ecosystem_id": ecosystem_id,
                    "agent_id": agent_id,
                }
            )

            return {
                "status": "success",
                "forked_workflow": {
                    "id": forked.id,
                    "slug": forked.slug,
                    "name": forked.name,
                    "forked_from_id": source.id,
                    "fork_depth": fork_depth,
                },
                "message": f"Workflow '{source.name}' forked successfully as '{forked.name}'"
            }
        except Exception as e:
            logger.error(f"Failed to fork workflow: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_workflow_lineage",
        description="Get the fork lineage of a workflow (ancestors and descendants).",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "workflow_id": {"type": "integer"},
                "name": {"type": "string"},
                "fork_depth": {"type": "integer"},
                "ancestors": {"type": "array"},
                "direct_forks": {"type": "array"},
                "total_fork_count": {"type": "integer"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _get_workflow_lineage(
        self,
        workflow_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get the fork lineage of a workflow."""
        if not workflow_id:
            return {"status": "error", "error": "workflow_id is required"}

        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id
            ).first()

            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            # Get ancestors
            ancestors = []
            current = workflow
            while current.forked_from_id:
                parent = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.id == current.forked_from_id
                ).first()
                if parent:
                    ancestors.append({
                        "id": parent.id,
                        "name": parent.name,
                        "slug": parent.slug,
                        "fork_depth": parent.fork_depth or 0,
                    })
                    current = parent
                else:
                    break

            # Get direct forks
            descendants = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.forked_from_id == workflow_id
            ).all()

            return {
                "status": "success",
                "workflow_id": workflow.id,
                "name": workflow.name,
                "slug": workflow.slug,
                "fork_depth": workflow.fork_depth or 0,
                "forked_from_id": workflow.forked_from_id,
                "ancestors": ancestors,
                "direct_forks": [
                    {
                        "id": d.id,
                        "name": d.name,
                        "slug": d.slug,
                        "ecosystem_id": d.ecosystem_id,
                        "fork_depth": d.fork_depth or 0,
                    }
                    for d in descendants
                ],
                "total_fork_count": len(descendants),
            }
        except Exception as e:
            logger.error(f"Failed to get workflow lineage: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # Workflow Analytics & Health Tools (Phase 7)
    # ========================================================================

    @mcp_tool(
        name="get_workflow_trends",
        description="Get execution trend analysis for workflows. Shows historical metrics with trend detection.",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "data_points": {"type": "array"},
                "summary": {"type": "object"},
                "trends": {"type": "object"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _get_workflow_trends(
        self,
        workflow_id: Optional[int] = None,
        period_type: str = "daily",
        periods: int = 30,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get workflow execution trend analysis."""
        from modules.database import SessionLocal
        from modules.services.workflow_metrics_service import WorkflowMetricsService

        db = SessionLocal()
        try:
            eco_id = ecosystem_id or self.config.get('ecosystem_id') or 1
            service = WorkflowMetricsService(db, ecosystem_id=eco_id)

            trends = service.get_trend_analysis(
                workflow_id=workflow_id,
                period_type=period_type,
                periods=periods,
            )

            return {
                "status": "success",
                "workflow_id": workflow_id,
                "ecosystem_id": eco_id,
                "period_type": period_type,
                **trends,
            }
        except Exception as e:
            logger.error(f"Failed to get workflow trends: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_workflow_health_report",
        description="Get comprehensive health report for a workflow including metrics, error breakdown, and recommendations.",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "health_status": {"type": "string", "enum": ["healthy", "warning", "critical", "unknown"]},
                "success_rate": {"type": "number"},
                "latest_metrics": {"type": "object"},
                "error_breakdown": {"type": "object"},
                "top_slow_nodes": {"type": "array"},
                "recommendations": {"type": "array"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _get_workflow_health(
        self,
        workflow_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get health report for a specific workflow."""
        if not workflow_id:
            return {"status": "error", "error": "workflow_id is required"}

        from modules.database import SessionLocal
        from modules.services.workflow_metrics_service import WorkflowMetricsService
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            eco_id = ecosystem_id or self.config.get('ecosystem_id') or 1

            # Get workflow info
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id
            ).first()

            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            service = WorkflowMetricsService(db, ecosystem_id=eco_id)
            health = service.get_workflow_health_report(workflow_id)

            return {
                "status": "success",
                "workflow_id": workflow_id,
                "workflow_name": workflow.name,
                "workflow_slug": workflow.slug,
                "health_status": health.get("status"),
                "success_rate": health.get("success_rate"),
                "latest_metrics": health.get("latest_metrics"),
                "error_breakdown": health.get("error_breakdown"),
                "top_slow_nodes": health.get("top_slow_nodes"),
                "recommendations": health.get("recommendations"),
            }
        except Exception as e:
            logger.error(f"Failed to get workflow health: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_workflow_health",
        title="Get Workflow Health",
        description="Legacy alias for get_workflow_health_report.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _legacy_get_workflow_health(
        self,
        workflow_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Backward-compatible alias for workflow health reports."""
        return await self._get_workflow_health(workflow_id=workflow_id, ecosystem_id=ecosystem_id)

    @mcp_tool(
        name="list_workflow_metrics",
        description="List workflow metrics snapshots for analysis. Shows historical aggregated metrics.",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "count": {"type": "integer"},
                "snapshots": {"type": "array"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _list_workflow_metrics(
        self,
        workflow_id: Optional[int] = None,
        period_type: str = "daily",
        limit: int = 14,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List workflow metrics snapshots."""
        from modules.database import SessionLocal
        from modules.models import WorkflowMetricsSnapshot

        db = SessionLocal()
        try:
            eco_id = ecosystem_id or self.config.get('ecosystem_id') or 1

            query = db.query(WorkflowMetricsSnapshot).filter(
                WorkflowMetricsSnapshot.ecosystem_id == eco_id,
                WorkflowMetricsSnapshot.period_type == period_type,
            )

            if workflow_id:
                query = query.filter(WorkflowMetricsSnapshot.workflow_id == workflow_id)
            else:
                query = query.filter(WorkflowMetricsSnapshot.workflow_id.is_(None))

            snapshots = (
                query
                .order_by(WorkflowMetricsSnapshot.period_start.desc())
                .limit(limit)
                .all()
            )

            return {
                "status": "success",
                "count": len(snapshots),
                "period_type": period_type,
                "snapshots": [
                    {
                        "period_start": s.period_start.isoformat(),
                        "period_end": s.period_end.isoformat(),
                        "total_executions": s.total_executions,
                        "successful": s.successful_executions,
                        "failed": s.failed_executions,
                        "success_rate": round(
                            s.successful_executions / s.total_executions * 100, 1
                        ) if s.total_executions > 0 else 0,
                        "avg_duration_ms": s.avg_duration_ms,
                        "total_cost_usd": float(s.total_cost_usd),
                        "trigger_breakdown": s.trigger_breakdown,
                    }
                    for s in snapshots
                ],
            }
        except Exception as e:
            logger.error(f"Failed to list workflow metrics: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # Workflow Version Management Tools (Phase 8)
    # Uses universal VersionService for consistency with other entity types
    # ========================================================================

    @mcp_tool(
        name="get_workflow_versions",
        description="Get version history for a workflow. Shows all snapshots with deployment status and change summaries.",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "workflow_id": {"type": "integer"},
                "workflow_name": {"type": "string"},
                "total_versions": {"type": "integer"},
                "versions": {"type": "array"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _get_workflow_versions(
        self,
        workflow_id: int,
        workspace: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get workflow version history using the universal versioning system."""
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            eco_id = ecosystem_id or self.config.get('ecosystem_id') or 1

            # Get workflow info
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id
            ).first()

            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            service = VersionService(db)
            versions = await service.get_history(
                entity_type="workflow",
                entity_id=workflow_id,
                workspace=workspace,
                limit=limit,
            )

            return {
                "status": "success",
                "workflow_id": workflow_id,
                "workflow_name": workflow.name,
                "workflow_slug": workflow.slug,
                "total_versions": len(versions),
                "versions": [
                    {
                        "version_number": v.version_number,
                        "version_label": v.version_label,
                        "workspace": v.workspace,
                        "is_active": v.is_active,
                        "change_summary": v.change_summary,
                        "changed_fields": v.changed_fields,
                        "created_at": v.created_at.isoformat() if v.created_at else None,
                        "deployed_at": v.deployed_at.isoformat() if v.deployed_at else None,
                    }
                    for v in versions
                ],
            }
        except Exception as e:
            logger.error(f"Failed to get workflow versions: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="deploy_workflow_version",
        description="Deploy a workflow version to a target workspace (development, staging, production).",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "deployment_id": {"type": "integer"},
                "from_version": {"type": "integer"},
                "to_version": {"type": "integer"},
                "target_workspace": {"type": "string"},
                "message": {"type": "string"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _deploy_workflow_version(
        self,
        workflow_id: int,
        version_number: int,
        target_workspace: str = "production",
        notes: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Deploy a workflow version to a workspace."""
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            eco_id = ecosystem_id or self.config.get('ecosystem_id') or 1
            user_id = self.config.get('user_id')

            # Get workflow info
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id
            ).first()

            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            service = VersionService(db, user_id=user_id, ecosystem_id=eco_id)
            deployment = await service.deploy_version(
                entity_type="workflow",
                entity_id=workflow_id,
                version_number=version_number,
                target_workspace=target_workspace,
                deployment_notes=notes,
            )

            return {
                "status": "success",
                "deployment_id": deployment.id,
                "workflow_id": workflow_id,
                "workflow_name": workflow.name,
                "from_version": deployment.from_version,
                "to_version": deployment.to_version,
                "target_workspace": target_workspace,
                "deployed_at": deployment.deployed_at.isoformat() if deployment.deployed_at else None,
                "message": f"Deployed {workflow.name} v{version_number} to {target_workspace}",
            }
        except Exception as e:
            logger.error(f"Failed to deploy workflow version: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="rollback_workflow",
        description="Rollback a workflow to a previous version. Creates audit trail with reason.",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "rolled_back_from": {"type": "integer"},
                "rolled_back_to": {"type": "integer"},
                "workspace": {"type": "string"},
                "reason": {"type": "string"},
                "message": {"type": "string"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _rollback_workflow(
        self,
        workflow_id: int,
        target_version: Optional[int] = None,
        workspace: str = "production",
        reason: str = "",
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Rollback a workflow to a previous version."""
        if not reason:
            return {"status": "error", "error": "Reason is required for rollback"}

        from modules.database import SessionLocal
        from modules.services.version_service import VersionService
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            user_id = self.config.get('user_id')

            # Get workflow info
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id
            ).first()

            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            service = VersionService(db, user_id=user_id)
            deployment = await service.rollback(
                entity_type="workflow",
                entity_id=workflow_id,
                target_version=target_version,
                workspace=workspace,
                reason=reason,
            )

            return {
                "status": "success",
                "workflow_id": workflow_id,
                "workflow_name": workflow.name,
                "rolled_back_from": deployment.from_version,
                "rolled_back_to": deployment.to_version,
                "workspace": workspace,
                "reason": reason,
                "message": f"Rolled back {workflow.name} from v{deployment.from_version} to v{deployment.to_version}",
            }
        except Exception as e:
            logger.error(f"Failed to rollback workflow: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="compare_workflow_versions",
        description="Compare two workflow versions and show field-by-field differences.",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "workflow_id": {"type": "integer"},
                "from_version": {"type": "integer"},
                "to_version": {"type": "integer"},
                "changed_fields": {"type": "array"},
                "diff": {"type": "object"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _compare_workflow_versions(
        self,
        workflow_id: int,
        from_version: int,
        to_version: int,
    ) -> Dict[str, Any]:
        """Compare two workflow versions."""
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            # Get workflow info
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id
            ).first()

            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            service = VersionService(db)
            diff = await service.compare_versions(
                entity_type="workflow",
                entity_id=workflow_id,
                from_version=from_version,
                to_version=to_version,
            )

            return {
                "status": "success",
                "workflow_id": workflow_id,
                "workflow_name": workflow.name,
                "from_version": diff.get("from_version"),
                "to_version": diff.get("to_version"),
                "from_label": diff.get("from_label"),
                "to_label": diff.get("to_label"),
                "type": diff.get("type"),
                "changed_fields": diff.get("changed_fields", []),
                "diff": diff.get("diff", {}),
            }
        except Exception as e:
            logger.error(f"Failed to compare workflow versions: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="fork_workflow_version",
        description="Fork a specific workflow version to create a new workflow with lineage tracking. Use this when you want to fork from a particular version rather than the current state.",
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "new_workflow_id": {"type": "integer"},
                "new_workflow_slug": {"type": "string"},
                "forked_from": {"type": "object"},
                "message": {"type": "string"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _fork_workflow(
        self,
        workflow_id: int,
        version_number: int,
        new_slug: str,
        target_ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Fork a workflow version to create a new workflow."""
        from modules.database import SessionLocal
        from modules.services.version_service import VersionService
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            user_id = self.config.get('user_id')
            eco_id = self.config.get('ecosystem_id') or 1

            # Get source workflow info
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id
            ).first()

            if not workflow:
                return {"status": "error", "error": "Source workflow not found"}

            # Check for duplicate slug
            target_eco = target_ecosystem_id or eco_id
            existing = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.ecosystem_id == target_eco,
                LangGraphWorkflow.slug == new_slug
            ).first()

            if existing:
                return {"status": "error", "error": f"Workflow with slug '{new_slug}' already exists"}

            service = VersionService(db, user_id=user_id, ecosystem_id=eco_id)
            result = await service.fork_version(
                entity_type="workflow",
                source_entity_id=workflow_id,
                source_version=version_number,
                new_slug=new_slug,
                target_ecosystem_id=target_eco,
            )

            return {
                "status": "success",
                "new_workflow_id": result["entity"].id,
                "new_workflow_slug": new_slug,
                "new_workflow_name": result["entity"].name,
                "forked_from": {
                    "workflow_id": workflow_id,
                    "workflow_name": workflow.name,
                    "version_number": version_number,
                },
                "message": f"Forked {workflow.name} v{version_number} to {new_slug}",
            }
        except Exception as e:
            logger.error(f"Failed to fork workflow: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ==========================================================================
    # WORKFLOW TEMPLATES (Phase 9)
    # ==========================================================================

    @mcp_tool(
        name="list_workflow_templates",
        description="List available workflow templates for discovery and instantiation"
    )
    async def _list_workflow_templates_tool(
        self,
        category: str = "",
        include_shared: bool = True,
    ) -> dict:
        """
        List available workflow templates.

        Returns templates from:
        1. Current ecosystem's templates (is_template=True)
        2. Admin ecosystem public templates (if include_shared)
        3. Shared workflows from other ecosystems (is_public=True)

        Args:
            category: Filter by template category (e.g., "automation", "analysis")
            include_shared: Include templates from other ecosystems

        Returns:
            List of available templates with metadata
        """
        return await self._list_workflow_templates(category, include_shared)

    async def _list_workflow_templates(
        self,
        category: str,
        include_shared: bool,
    ) -> dict:
        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow, Ecosystem
        from sqlalchemy import or_

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1

            # Build query for templates
            query = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.is_template == True
            )

            if include_shared:
                # Include templates from current ecosystem OR admin ecosystem OR public
                query = query.filter(
                    or_(
                        LangGraphWorkflow.ecosystem_id == eco_id,
                        LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                        LangGraphWorkflow.is_public == True,
                    )
                )
            else:
                query = query.filter(LangGraphWorkflow.ecosystem_id == eco_id)

            if category:
                query = query.filter(LangGraphWorkflow.template_category == category)

            templates = query.order_by(LangGraphWorkflow.name).all()

            return {
                "status": "success",
                "total": len(templates),
                "templates": [
                    {
                        "id": t.id,
                        "name": t.name,
                        "slug": t.slug,
                        "description": t.description,
                        "template_description": t.template_description,
                        "template_category": t.template_category,
                        "ecosystem_id": t.ecosystem_id,
                        "is_own": t.ecosystem_id == eco_id,
                        "is_public": t.is_public,
                        "workflow_category": t.workflow_category,
                        "node_count": len(t.nodes) if t.nodes else 0,
                        "created_at": t.created_at.isoformat() if t.created_at else None,
                    }
                    for t in templates
                ],
                "categories": list(set(t.template_category for t in templates if t.template_category)),
            }
        except Exception as e:
            logger.error(f"Failed to list templates: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="instantiate_workflow_template",
        description="Create a new workflow from a template by copying its structure"
    )
    async def _instantiate_workflow_template_tool(
        self,
        template_id: int,
        new_name: str,
        new_slug: str,
        description: str = "",
    ) -> dict:
        """
        Create a new workflow from a template.

        This copies the template's structure (nodes, edges, definitions)
        into a new workflow in the current ecosystem.

        Args:
            template_id: ID of the template workflow
            new_name: Name for the new workflow
            new_slug: Unique slug for the new workflow
            description: Optional description override

        Returns:
            Details of the newly created workflow
        """
        return await self._instantiate_workflow_template(
            template_id, new_name, new_slug, description
        )

    async def _instantiate_workflow_template(
        self,
        template_id: int,
        new_name: str,
        new_slug: str,
        description: str,
    ) -> dict:
        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow
        from modules.services.version_service import VersionService
        import copy

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            user_id = self.config.get('user_id')

            # Get template
            template = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == template_id,
                LangGraphWorkflow.is_template == True,
            ).first()

            if not template:
                return {"status": "error", "error": "Template not found or not a template"}

            # Check access - must be own ecosystem, admin ecosystem, or public
            if (template.ecosystem_id != eco_id and
                template.ecosystem_id != 1 and
                not template.is_public):
                return {"status": "error", "error": "Access denied to this template"}

            # Check for duplicate slug
            existing = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.ecosystem_id == eco_id,
                LangGraphWorkflow.slug == new_slug,
            ).first()

            if existing:
                return {"status": "error", "error": f"Workflow with slug '{new_slug}' already exists"}

            # Create new workflow from template
            new_workflow = LangGraphWorkflow(
                ecosystem_id=eco_id,
                name=new_name,
                slug=new_slug,
                description=description or template.description,
                workflow_category=template.workflow_category,
                reactflow_definition=copy.deepcopy(template.reactflow_definition) if template.reactflow_definition else None,
                langgraph_definition=copy.deepcopy(template.langgraph_definition) if template.langgraph_definition else None,
                input_schema=copy.deepcopy(template.input_schema) if template.input_schema else None,
                output_schema=copy.deepcopy(template.output_schema) if template.output_schema else None,
                required_capabilities=copy.deepcopy(template.required_capabilities) if template.required_capabilities else None,
                tags=copy.deepcopy(template.tags) if template.tags else None,
                participant_config=copy.deepcopy(template.participant_config) if template.participant_config else None,
                timeout_seconds=template.timeout_seconds,
                max_retries=template.max_retries,
                can_be_called_as_subworkflow=template.can_be_called_as_subworkflow,
                is_active=False,  # Start inactive
                is_template=False,  # Not a template
                is_public=False,  # Private by default
            )

            db.add(new_workflow)
            db.commit()
            db.refresh(new_workflow)

            # Create initial version
            try:
                service = VersionService(db, user_id=user_id, ecosystem_id=eco_id)
                await service.create_version(
                    entity_type="workflow",
                    entity_id=new_workflow.id,
                    change_summary=f"Created from template: {template.name}",
                    workspace="development",
                )
            except Exception as ve:
                logger.warning(f"Failed to create version for instantiated workflow: {ve}")

            return {
                "status": "success",
                "workflow": {
                    "id": new_workflow.id,
                    "name": new_workflow.name,
                    "slug": new_workflow.slug,
                    "description": new_workflow.description,
                    "workflow_category": new_workflow.workflow_category,
                    "node_count": len(new_workflow.nodes) if new_workflow.nodes else 0,
                },
                "source_template": {
                    "id": template.id,
                    "name": template.name,
                    "ecosystem_id": template.ecosystem_id,
                },
                "message": f"Created '{new_name}' from template '{template.name}'",
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Failed to instantiate template: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="publish_workflow_template",
        description="Publish a workflow as a reusable template for other ecosystems"
    )
    async def _publish_workflow_template_tool(
        self,
        workflow_id: int,
        template_category: str = "",
        template_description: str = "",
    ) -> dict:
        """
        Publish a workflow as a reusable template.

        Templates can be discovered and instantiated by other ecosystems
        (if public) or within the same ecosystem.

        Args:
            workflow_id: ID of the workflow to publish as template
            template_category: Category (e.g., "automation", "analysis", "content")
            template_description: Detailed description for template discovery

        Returns:
            Confirmation of template publication
        """
        return await self._publish_workflow_template(
            workflow_id, template_category, template_description
        )

    async def _publish_workflow_template(
        self,
        workflow_id: int,
        template_category: str,
        template_description: str,
    ) -> dict:
        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1

            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id,
                LangGraphWorkflow.ecosystem_id == eco_id,
            ).first()

            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            # Update to template
            workflow.is_template = True
            if template_category:
                workflow.template_category = template_category
            if template_description:
                workflow.template_description = template_description

            db.commit()

            return {
                "status": "success",
                "workflow_id": workflow.id,
                "name": workflow.name,
                "is_template": True,
                "template_category": workflow.template_category,
                "is_public": workflow.is_public,
                "message": f"Workflow '{workflow.name}' published as template",
                "tip": "Use share_workflow to make it available to other ecosystems",
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Failed to publish template: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="share_workflow",
        description="Share or unshare a workflow publicly with other ecosystems"
    )
    async def _share_workflow_tool(
        self,
        workflow_id: int,
        is_public: bool = True,
    ) -> dict:
        """
        Share or unshare a workflow publicly.

        Public workflows can be discovered and instantiated by other ecosystems.

        Args:
            workflow_id: ID of the workflow to share
            is_public: True to share publicly, False to make private

        Returns:
            Confirmation of sharing status
        """
        return await self._share_workflow(workflow_id, is_public)

    async def _share_workflow(
        self,
        workflow_id: int,
        is_public: bool,
    ) -> dict:
        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1

            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id,
                LangGraphWorkflow.ecosystem_id == eco_id,
            ).first()

            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            workflow.is_public = is_public
            db.commit()

            status = "shared publicly" if is_public else "made private"
            return {
                "status": "success",
                "workflow_id": workflow.id,
                "name": workflow.name,
                "is_public": is_public,
                "is_template": workflow.is_template,
                "message": f"Workflow '{workflow.name}' {status}",
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Failed to update sharing: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # PHASE 10: WORKFLOW GOLD STANDARD - TESTING TOOLS
    # =========================================================================

    @mcp_tool(
        name="test_workflow",
        description="Perform a dry-run test of a workflow without side effects. Validates structure, input, and previews execution path."
    )
    async def _test_workflow_tool(
        self,
        workflow_id: int,
        input_data: Optional[dict] = None,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Dry-run test of a workflow."""
        from modules.database import SessionLocal
        from modules.services.workflow_testing_service import WorkflowTestingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowTestingService(db, eco_id)

            result = await service.dry_run(
                workflow_id=workflow_id,
                input_data=input_data or {},
                triggered_by_agent_id=agent_id,
            )

            return {
                "status": "success",
                "test_run_id": result.id,
                "test_type": result.test_type,
                "result_status": result.status,
                "validation_passed": result.validation_passed,
                "structure_valid": result.structure_valid,
                "estimated_duration_ms": result.estimated_duration_ms,
                "estimated_cost_usd": float(result.estimated_cost_usd) if result.estimated_cost_usd else None,
                "estimated_tokens": result.estimated_tokens,
                "validation_errors": result.validation_errors,
                "warnings": result.warnings,
                "execution_preview": result.execution_preview,
                "node_issues": result.node_issues,
            }
        except Exception as e:
            logger.error(f"Test workflow failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="validate_workflow_definition",
        description="Validate a workflow's structure without executing. Checks nodes, edges, and configuration."
    )
    async def _validate_workflow_definition_tool(
        self,
        workflow_id: int,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Validate workflow structure."""
        from modules.database import SessionLocal
        from modules.services.workflow_testing_service import WorkflowTestingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowTestingService(db, eco_id)

            result = await service.validate_workflow_definition(
                workflow_id=workflow_id,
                triggered_by_agent_id=agent_id,
            )

            return {
                "status": "success",
                "test_run_id": result.id,
                "structure_valid": result.structure_valid,
                "validation_passed": result.validation_passed,
                "nodes_analyzed": result.nodes_analyzed,
                "validation_errors": result.validation_errors,
                "warnings": result.warnings,
                "node_issues": result.node_issues,
            }
        except Exception as e:
            logger.error(f"Validate workflow failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="preview_workflow_execution",
        description="Preview the expected execution path of a workflow without running it."
    )
    async def _preview_workflow_execution_tool(
        self,
        workflow_id: int,
        input_data: Optional[dict] = None,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Preview workflow execution path."""
        from modules.database import SessionLocal
        from modules.services.workflow_testing_service import WorkflowTestingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowTestingService(db, eco_id)

            result = await service.preview_execution(
                workflow_id=workflow_id,
                input_data=input_data,
                triggered_by_agent_id=agent_id,
            )

            return {
                "status": "success",
                "test_run_id": result.id,
                "execution_preview": result.execution_preview,
                "estimated_duration_ms": result.estimated_duration_ms,
                "estimated_cost_usd": float(result.estimated_cost_usd) if result.estimated_cost_usd else None,
                "estimated_tokens": result.estimated_tokens,
                "nodes_analyzed": result.nodes_analyzed,
                "warnings": result.warnings,
            }
        except Exception as e:
            logger.error(f"Preview workflow failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="inspect_workflow_nodes",
        description="Inspect a workflow's node structure for detailed understanding."
    )
    async def _inspect_workflow_nodes_tool(
        self,
        workflow_id: int,
    ) -> dict:
        """Inspect workflow node structure."""
        from modules.database import SessionLocal
        from modules.services.workflow_testing_service import WorkflowTestingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowTestingService(db, eco_id)

            result = service.inspect_workflow_nodes(workflow_id)
            return {"status": "success", **result}
        except Exception as e:
            logger.error(f"Inspect workflow failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # PHASE 10: WORKFLOW CREATION
    # =========================================================================

    @mcp_tool(
        name="create_workflow",
        description="Create a new workflow from scratch with nodes and edges definition."
    )
    async def _create_workflow_tool(
        self,
        name: str,
        description: str,
        nodes: list,
        edges: list,
        workflow_category: str = "standard",
        input_schema: Optional[dict] = None,
        output_schema: Optional[dict] = None,
        tags: Optional[list] = None,
        can_be_called_as_subworkflow: bool = False,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Create a new workflow."""
        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow
        import re

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1

            # Generate slug from name (canonical slugify, consistent with WorkflowService)
            from slugify import slugify
            slug = slugify(name) or "workflow"
            base_slug = slug

            # Ensure unique slug
            counter = 1
            while db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.ecosystem_id == eco_id,
                LangGraphWorkflow.slug == slug,
            ).first():
                slug = f"{base_slug}-{counter}"
                counter += 1

            # Build reactflow definition
            reactflow_def = {
                "nodes": nodes,
                "edges": edges,
            }

            # Build langgraph definition (basic - compiler will enhance)
            langgraph_def = {
                "nodes": [
                    {
                        "id": n.get("id"),
                        "type": n.get("data", {}).get("type"),
                        "name": n.get("data", {}).get("label", n.get("id")),
                        "config": n.get("data", {}).get("config", {}),
                    }
                    for n in nodes
                ],
                "edges": [
                    {
                        "source": e.get("source"),
                        "target": e.get("target"),
                        "condition": e.get("data", {}).get("condition"),
                    }
                    for e in edges
                ],
            }

            workflow = LangGraphWorkflow(
                ecosystem_id=eco_id,
                name=name,
                slug=slug,
                description=description,
                workflow_category=workflow_category,
                reactflow_definition=reactflow_def,
                langgraph_definition=langgraph_def,
                input_schema=input_schema,
                output_schema=output_schema,
                tags=tags or [],
                can_be_called_as_subworkflow=can_be_called_as_subworkflow,
                is_active=True,
                version=1,
            )

            db.add(workflow)
            db.commit()
            db.refresh(workflow)

            return {
                "status": "success",
                "workflow_id": workflow.id,
                "name": workflow.name,
                "slug": workflow.slug,
                "node_count": len(nodes),
                "edge_count": len(edges),
                "message": f"Workflow '{name}' created successfully",
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Create workflow failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="update_workflow",
        description="Update an existing workflow's metadata, description, tags, or active status."
    )
    async def _update_workflow_tool(
        self,
        workflow_id: int,
        name: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list] = None,
        is_active: Optional[bool] = None,
        can_be_called_as_subworkflow: Optional[bool] = None,
        workflow_category: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Update an existing workflow's properties."""
        from modules.database import SessionLocal
        from modules.models import LangGraphWorkflow

        db = SessionLocal()
        try:
            eco_id = ecosystem_id or self.config.get('ecosystem_id') or 1

            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id,
                LangGraphWorkflow.ecosystem_id == eco_id,
            ).first()

            if not workflow:
                return {"status": "error", "error": f"Workflow {workflow_id} not found in ecosystem"}

            # Update provided fields
            if name is not None:
                workflow.name = name
            if description is not None:
                workflow.description = description
            if tags is not None:
                workflow.tags = tags
            if is_active is not None:
                workflow.is_active = is_active
            if can_be_called_as_subworkflow is not None:
                workflow.can_be_called_as_subworkflow = can_be_called_as_subworkflow
            if workflow_category is not None:
                workflow.workflow_category = workflow_category

            db.commit()
            db.refresh(workflow)

            return {
                "status": "success",
                "workflow_id": workflow.id,
                "name": workflow.name,
                "slug": workflow.slug,
                "is_active": workflow.is_active,
                "message": f"Workflow '{workflow.name}' updated successfully",
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Update workflow failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="cancel_workflow",
        description="Cancel a running or pending workflow execution. Use when a workflow needs to be stopped."
    )
    async def _cancel_workflow_tool(
        self,
        execution_id: int,
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Cancel a workflow execution."""
        from modules.database import SessionLocal
        from modules.models import WorkflowExecution, LangGraphWorkflow
        from datetime import datetime, timezone

        db = SessionLocal()
        try:
            eco_id = ecosystem_id or self.config.get('ecosystem_id')

            query = db.query(WorkflowExecution).filter(
                WorkflowExecution.id == execution_id
            )
            if eco_id:
                query = query.filter(WorkflowExecution.ecosystem_id == eco_id)

            execution = query.first()

            if not execution:
                return {"status": "error", "error": f"Workflow execution {execution_id} not found"}

            # Only cancel if still running or pending
            if execution.status not in ['pending', 'running']:
                return {
                    "status": "error",
                    "error": f"Cannot cancel execution with status '{execution.status}'. Only pending or running executions can be cancelled."
                }

            # Get workflow info for response
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == execution.workflow_id
            ).first()

            # Update execution status
            execution.status = 'cancelled'
            execution.completed_at = datetime.now(timezone.utc)
            if execution.started_at:
                execution.duration_ms = int((execution.completed_at - execution.started_at).total_seconds() * 1000)
            if reason:
                execution.error_message = f"Cancelled: {reason}"

            db.commit()

            return {
                "status": "success",
                "execution_id": execution.id,
                "workflow_id": execution.workflow_id,
                "workflow_name": workflow.name if workflow else None,
                "previous_status": execution.status,
                "new_status": "cancelled",
                "reason": reason,
                "message": f"Workflow execution {execution_id} cancelled successfully",
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Cancel workflow failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # PHASE 10: APPROVAL WORKFLOW
    # =========================================================================

    @mcp_tool(
        name="request_workflow_approval",
        description="Request approval for a workflow action (deployment, publish, share, self-healing)."
    )
    async def _request_workflow_approval_tool(
        self,
        workflow_id: int,
        approval_type: str,
        request_reason: Optional[str] = None,
        target_workspace: Optional[str] = None,
        target_version: Optional[int] = None,
        priority: str = "normal",
        agent_id: Optional[int] = None,
    ) -> dict:
        """Request workflow approval."""
        from modules.database import SessionLocal
        from modules.services.workflow_approval_service import WorkflowApprovalService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowApprovalService(db, eco_id)

            result = await service.request_approval(
                workflow_id=workflow_id,
                approval_type=approval_type,
                target_workspace=target_workspace,
                target_version=target_version,
                request_reason=request_reason,
                requested_by_agent_id=agent_id,
                priority=priority,
            )

            return {
                "status": "success",
                "approval_id": result.id,
                "workflow_id": result.workflow_id,
                "approval_type": result.approval_type,
                "priority": result.priority,
                "expires_at": result.expires_at.isoformat() if result.expires_at else None,
                "message": "Approval request submitted",
            }
        except Exception as e:
            logger.error(f"Request approval failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_pending_approvals",
        description="Get pending workflow approval requests."
    )
    async def _get_pending_approvals_tool(
        self,
        workflow_id: Optional[int] = None,
        approval_type: Optional[str] = None,
    ) -> dict:
        """Get pending approvals."""
        from modules.database import SessionLocal
        from modules.services.workflow_approval_service import WorkflowApprovalService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowApprovalService(db, eco_id)

            approvals = service.get_pending_approvals(
                workflow_id=workflow_id,
                approval_type=approval_type,
            )

            return {
                "status": "success",
                "count": len(approvals),
                "approvals": [
                    {
                        "id": a.id,
                        "workflow_id": a.workflow_id,
                        "workflow_name": a.workflow.name if a.workflow else None,
                        "approval_type": a.approval_type,
                        "target_workspace": a.target_workspace,
                        "target_version": a.target_version,
                        "priority": a.priority,
                        "requested_at": a.requested_at.isoformat(),
                        "expires_at": a.expires_at.isoformat() if a.expires_at else None,
                        "request_reason": a.request_reason,
                    }
                    for a in approvals
                ],
            }
        except Exception as e:
            logger.error(f"Get pending approvals failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="cancel_approval_request",
        description="Cancel a pending approval request."
    )
    async def _cancel_approval_request_tool(
        self,
        approval_id: int,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Cancel an approval request."""
        from modules.database import SessionLocal
        from modules.services.workflow_approval_service import WorkflowApprovalService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowApprovalService(db, eco_id)

            result = await service.cancel(
                approval_id=approval_id,
                cancelled_by_agent_id=agent_id,
            )

            return {
                "status": "success",
                "approval_id": result.id,
                "message": "Approval request cancelled",
            }
        except Exception as e:
            logger.error(f"Cancel approval failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_pending_runtime_approval_requests",
        description="Get pending runtime workflow approval requests for paused workflow executions."
    )
    async def _get_pending_runtime_approval_requests_tool(
        self,
        workflow_id: Optional[int] = None,
        execution_id: Optional[int] = None,
    ) -> dict:
        """List pending runtime approval requests."""
        from modules.database import SessionLocal
        from modules.models import WorkflowApprovalRequest

        db = SessionLocal()
        try:
            eco_id = self.config.get("ecosystem_id") or 1
            query = db.query(WorkflowApprovalRequest).filter(
                WorkflowApprovalRequest.status == "pending"
            )
            if eco_id is not None:
                query = query.filter(WorkflowApprovalRequest.ecosystem_id == eco_id)
            if workflow_id is not None:
                query = query.filter(WorkflowApprovalRequest.workflow_id == workflow_id)
            if execution_id is not None:
                query = query.filter(WorkflowApprovalRequest.execution_id == execution_id)

            requests = query.order_by(WorkflowApprovalRequest.created_at.desc()).all()
            return {
                "status": "success",
                "count": len(requests),
                "requests": [
                    {
                        "request_id": row.request_id,
                        "workflow_id": row.workflow_id,
                        "execution_id": row.execution_id,
                        "ecosystem_id": row.ecosystem_id,
                        "node_id": row.node_id,
                        "request_type": row.request_type,
                        "message": row.message,
                        "approvers": row.approvers or [],
                        "created_at": row.created_at.isoformat() if row.created_at else None,
                        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                    }
                    for row in requests
                ],
            }
        except Exception as e:
            logger.error(f"Get pending runtime approvals failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="review_runtime_approval_request",
        description="Approve or deny a pending runtime workflow approval request and resume the paused execution when allowed."
    )
    async def _review_runtime_approval_request_tool(
        self,
        request_id: str,
        action: str,
        reason: Optional[str] = None,
        checkpoint_id: Optional[str] = None,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Review a runtime approval request as an agent approver."""
        from modules.database import SessionLocal
        from modules.services.runtime_approval_service import WorkflowRuntimeApprovalService

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = SessionLocal()
        try:
            service = WorkflowRuntimeApprovalService(db)
            result = await service.decide_request(
                request_id=request_id,
                action=action,
                reviewer_agent_id=agent_id,
                reason=reason,
                checkpoint_id=checkpoint_id,
            )
            return {"status": "success", **result}
        except Exception as e:
            logger.error(f"Review runtime approval failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # PHASE 10: AGENT WORKFLOW ASSIGNMENT
    # =========================================================================

    @mcp_tool(
        name="assign_workflow_to_agent",
        description="Directly assign a workflow to an agent for explicit access."
    )
    async def _assign_workflow_to_agent_tool(
        self,
        workflow_id: int,
        target_agent_id: int,
        can_execute: bool = True,
        can_modify: bool = False,
        can_deploy: bool = False,
        assignment_reason: Optional[str] = None,
        agent_id: Optional[int] = None,
    ) -> dict:
        """Assign workflow to agent."""
        from modules.database import SessionLocal
        from modules.models import AgentWorkflowAssignment, LangGraphWorkflow, Agent

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1

            # Verify workflow exists
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == workflow_id,
            ).first()
            if not workflow:
                return {"status": "error", "error": "Workflow not found"}

            # Verify target agent exists
            target_agent = db.query(Agent).filter(
                Agent.id == target_agent_id,
            ).first()
            if not target_agent:
                return {"status": "error", "error": "Target agent not found"}

            # Check for existing assignment
            existing = db.query(AgentWorkflowAssignment).filter(
                AgentWorkflowAssignment.agent_id == target_agent_id,
                AgentWorkflowAssignment.workflow_id == workflow_id,
            ).first()

            if existing:
                # Update existing
                existing.can_execute = can_execute
                existing.can_modify = can_modify
                existing.can_deploy = can_deploy
                existing.assignment_reason = assignment_reason
                db.commit()
                return {
                    "status": "success",
                    "assignment_id": existing.id,
                    "message": "Assignment updated",
                }

            # Create new assignment
            assignment = AgentWorkflowAssignment(
                agent_id=target_agent_id,
                workflow_id=workflow_id,
                can_execute=can_execute,
                can_modify=can_modify,
                can_deploy=can_deploy,
                assignment_reason=assignment_reason,
            )
            db.add(assignment)
            db.commit()
            db.refresh(assignment)

            return {
                "status": "success",
                "assignment_id": assignment.id,
                "workflow_name": workflow.name,
                "agent_name": target_agent.name,
                "message": f"Workflow '{workflow.name}' assigned to '{target_agent.name}'",
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Assign workflow failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_agent_workflows",
        description="List workflows directly assigned to an agent."
    )
    async def _list_agent_workflows_tool(
        self,
        target_agent_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> dict:
        """List agent's assigned workflows."""
        from modules.database import SessionLocal
        from modules.models import AgentWorkflowAssignment

        db = SessionLocal()
        try:
            # Use target_agent_id if provided, otherwise use calling agent
            lookup_agent_id = target_agent_id or agent_id

            if not lookup_agent_id:
                return {"status": "error", "error": "Agent ID required"}

            assignments = db.query(AgentWorkflowAssignment).filter(
                AgentWorkflowAssignment.agent_id == lookup_agent_id,
            ).all()

            return {
                "status": "success",
                "agent_id": lookup_agent_id,
                "count": len(assignments),
                "assignments": [
                    {
                        "assignment_id": a.id,
                        "workflow_id": a.workflow_id,
                        "workflow_name": a.workflow.name if a.workflow else None,
                        "workflow_slug": a.workflow.slug if a.workflow else None,
                        "can_execute": a.can_execute,
                        "can_modify": a.can_modify,
                        "can_deploy": a.can_deploy,
                        "execution_count": a.execution_count,
                        "last_executed_at": a.last_executed_at.isoformat() if a.last_executed_at else None,
                    }
                    for a in assignments
                ],
            }
        except Exception as e:
            logger.error(f"List agent workflows failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="remove_workflow_assignment",
        description="Remove a workflow assignment from an agent."
    )
    async def _remove_workflow_assignment_tool(
        self,
        workflow_id: int,
        target_agent_id: int,
    ) -> dict:
        """Remove workflow assignment."""
        from modules.database import SessionLocal
        from modules.models import AgentWorkflowAssignment

        db = SessionLocal()
        try:
            assignment = db.query(AgentWorkflowAssignment).filter(
                AgentWorkflowAssignment.agent_id == target_agent_id,
                AgentWorkflowAssignment.workflow_id == workflow_id,
            ).first()

            if not assignment:
                return {"status": "error", "error": "Assignment not found"}

            db.delete(assignment)
            db.commit()

            return {
                "status": "success",
                "message": "Assignment removed",
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Remove assignment failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # PHASE 10: SELF-HEALING
    # =========================================================================

    @mcp_tool(
        name="enable_auto_rollback",
        description="Enable automatic rollback for a workflow when failure rate exceeds threshold."
    )
    async def _enable_auto_rollback_tool(
        self,
        workflow_id: int,
        threshold: float = 0.3,
        window_minutes: int = 60,
    ) -> dict:
        """Enable auto-rollback."""
        from modules.database import SessionLocal
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowSelfHealingService(db, eco_id)

            workflow = service.enable_auto_rollback(
                workflow_id=workflow_id,
                threshold=threshold,
                window_minutes=window_minutes,
            )

            return {
                "status": "success",
                "workflow_id": workflow.id,
                "workflow_name": workflow.name,
                "auto_rollback_enabled": workflow.auto_rollback_enabled,
                "threshold": float(workflow.auto_rollback_threshold),
                "window_minutes": workflow.auto_rollback_window_minutes,
                "message": f"Auto-rollback enabled for '{workflow.name}'",
            }
        except Exception as e:
            logger.error(f"Enable auto-rollback failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="disable_auto_rollback",
        description="Disable automatic rollback for a workflow."
    )
    async def _disable_auto_rollback_tool(
        self,
        workflow_id: int,
    ) -> dict:
        """Disable auto-rollback."""
        from modules.database import SessionLocal
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowSelfHealingService(db, eco_id)

            workflow = service.disable_auto_rollback(workflow_id)

            return {
                "status": "success",
                "workflow_id": workflow.id,
                "message": "Auto-rollback disabled",
            }
        except Exception as e:
            logger.error(f"Disable auto-rollback failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="configure_circuit_breaker",
        description="Configure circuit breaker pattern for a workflow to prevent cascade failures."
    )
    async def _configure_circuit_breaker_tool(
        self,
        workflow_id: int,
        enabled: bool = True,
        max_failures: int = 5,
        reset_seconds: int = 300,
    ) -> dict:
        """Configure circuit breaker."""
        from modules.database import SessionLocal
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowSelfHealingService(db, eco_id)

            if enabled:
                workflow = service.enable_circuit_breaker(
                    workflow_id=workflow_id,
                    max_failures=max_failures,
                    reset_seconds=reset_seconds,
                )
            else:
                workflow = service.disable_circuit_breaker(workflow_id)

            return {
                "status": "success",
                "workflow_id": workflow.id,
                "workflow_name": workflow.name,
                "circuit_breaker_enabled": workflow.circuit_breaker_enabled,
                "circuit_breaker_state": workflow.circuit_breaker_state,
                "max_failures": workflow.circuit_breaker_max_failures,
                "reset_seconds": workflow.circuit_breaker_reset_seconds,
            }
        except Exception as e:
            logger.error(f"Configure circuit breaker failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="reset_circuit_breaker",
        description="Manually reset a tripped circuit breaker to closed state."
    )
    async def _reset_circuit_breaker_tool(
        self,
        workflow_id: int,
    ) -> dict:
        """Reset circuit breaker."""
        from modules.database import SessionLocal
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowSelfHealingService(db, eco_id)

            workflow = service.reset_circuit_breaker(workflow_id)

            return {
                "status": "success",
                "workflow_id": workflow.id,
                "circuit_breaker_state": workflow.circuit_breaker_state,
                "message": "Circuit breaker reset to closed state",
            }
        except Exception as e:
            logger.error(f"Reset circuit breaker failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_workflow_self_healing_status",
        description="Get self-healing status for a workflow including failure rates, circuit breaker state, and healing actions."
    )
    async def _get_workflow_health_status_tool(
        self,
        workflow_id: int,
    ) -> dict:
        """Get workflow health status."""
        from modules.database import SessionLocal
        from modules.services.workflow_self_healing_service import WorkflowSelfHealingService

        db = SessionLocal()
        try:
            eco_id = self.config.get('ecosystem_id') or 1
            service = WorkflowSelfHealingService(db, eco_id)

            health = service.get_workflow_health(workflow_id)

            return {"status": "success", **health}
        except Exception as e:
            logger.error(f"Get workflow health failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()
