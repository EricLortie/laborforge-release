"""
MCP Agent Control Server Implementation

This server provides tools for agent orchestration, enabling agents to spawn
sub-agents for task delegation with context isolation.

Follows 2026 best practices from:
- Claude Code's Task tool and subagent system
- LangGraph subagents pattern
- OpenAI Agents SDK handoff patterns

Key capabilities:
- summon_bot: Spawn a sub-agent (Bot) to execute a task
- check_sub_agent: Check status of a running sub-agent
- resume_sub_agent: Resume a previous sub-agent execution
- cancel_sub_agent: Cancel a running sub-agent
- list_sub_agents: List recent sub-agent executions

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Annotations for behavior hints
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone, timedelta

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class AgentControlServer(BaseMCPServer):
    """
    MCP Server for agent orchestration and sub-agent spawning.

    Provides tools for:
    - Spawning sub-agents to execute delegated tasks
    - Managing sub-agent lifecycle (status, resume, cancel)
    - Listing recent sub-agent executions

    Multi-tenancy:
    - All executions are scoped to the parent agent's ecosystem
    - Sub-agents can only be spawned within the same ecosystem
    - System agents (like Bot) from admin ecosystem are accessible
    """

    SERVER_NAME = "agent-control-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Agent orchestration tools for sub-agent spawning and management"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the agent control server."""
        super().__init__(config)
        logger.info(f"AgentControlServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")

    @staticmethod
    def _get_db_session(db: Optional[Any]) -> tuple[Any, bool]:
        """Return a usable DB session, creating one when tool context omitted it."""
        if db is not None:
            return db, False
        from modules.database import SessionLocal
        return SessionLocal(), True

    @staticmethod
    def _close_db_session(db: Optional[Any], should_close: bool) -> None:
        """Close locally-created DB session."""
        if should_close and db is not None:
            db.close()

    # ========================================================================
    # CORE TOOLS
    # ========================================================================

    @mcp_tool(
        name="summon_bot",
        title="Summon Sub-Agent",
        description="""
Summon a sub-agent (Bot) to execute a specific task in an isolated context.

Use this when you need to:
- Delegate exploratory work to preserve your context window
- Run parallel research tasks that produce verbose output
- Execute tool-intensive operations with focused expertise
- Get specialized help from Bot for specific domains

The sub-agent runs in its own context window and returns only the relevant
results. You can optionally restrict which tools the sub-agent can use.

BEST PRACTICES:
- Provide clear, specific task descriptions
- Use tool restrictions when the task doesn't need all tools
- For complex multi-step tasks, break into separate sub-agent calls
- Resume sub-agents using their agent_id for follow-up work

EXAMPLES:
- "Search the codebase for all API endpoints and summarize their purposes"
- "Read the configuration files and explain the current settings"
- "Analyze the test failures and suggest fixes"
""",
        action_cost=5,
        progress=True,
        estimated_duration=DurationEstimate.SLOW,
    )
    async def summon_bot(
        self,
        task: str,
        tools: Optional[List[str]] = None,
        disallowed_tools: Optional[List[str]] = None,
        max_iterations: int = 10,
        execution_mode: str = "foreground",
        priority: str = "normal",
        context: Optional[Dict[str, Any]] = None,
        resume_agent_id: Optional[str] = None,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Summon a sub-agent (Bot) to execute a task.

        Args:
            task: The task description for the sub-agent to execute
            tools: Allowlist of tools (only these tools available to sub-agent)
            disallowed_tools: Denylist of tools (exclude these from sub-agent)
            max_iterations: Maximum tool iterations allowed (default: 10)
            execution_mode: "foreground" (blocking) or "background" (async)
            priority: "high", "normal", or "low"
            context: Additional context to pass to the sub-agent
            resume_agent_id: Resume a previous sub-agent execution by ID

        Returns:
            Dict containing:
            - success: bool - Whether execution succeeded
            - result: str - Sub-agent's response/summary
            - agent_id: str - ID for resuming this sub-agent
            - execution_id: str - Trace ID for debugging
            - iterations: int - Tool iterations used
            - tools_used: List[str] - Tools actually called
            - error: Optional[str] - Error message if failed
        """
        db, close_db = self._get_db_session(db)

        if not ecosystem_id:
            self._close_db_session(db, close_db)
            return {
                "success": False,
                "error": "Ecosystem ID not available. Tool must be called within an ecosystem context.",
            }

        if not agent_id:
            self._close_db_session(db, close_db)
            return {
                "success": False,
                "error": "Agent ID not available. Tool must be called by an agent.",
            }

        try:
            from modules.conversations.sub_agent_executor import (
                SubAgentExecutor,
                SubAgentContext,
                SubAgentRecursionError,
                SubAgentNotFoundError,
                SubAgentPermissionError,
                SubAgentExecutionError,
            )
            from modules.models import SubAgentExecution

            # Check current spawn depth if we're being called from another sub-agent
            current_spawn_depth = 0
            parent_execution_id = None

            if conversation_id:
                # Check if the calling conversation is itself a sub-agent
                from modules.models import Conversation
                conversation = db.query(Conversation).get(conversation_id)
                if conversation and conversation.conversation_metadata:
                    meta = conversation.conversation_metadata
                    if meta.get("sub_agent_execution"):
                        current_spawn_depth = meta.get("spawn_depth", 0)
                        parent_execution_id = meta.get("parent_execution_id")

                        # Also look up the parent execution to get its DB ID
                        if parent_execution_id:
                            parent_exec = db.query(SubAgentExecution).filter(
                                SubAgentExecution.execution_id == parent_execution_id
                            ).first()
                            if parent_exec:
                                parent_execution_id = parent_exec.id

            # Build parent context
            parent_context = SubAgentContext(
                ecosystem_id=ecosystem_id,
                parent_agent_id=agent_id,
                parent_conversation_id=conversation_id,
                parent_user_id=user_id,
                parent_execution_id=parent_execution_id,
                spawn_depth=current_spawn_depth,
                max_spawn_depth=3,  # Maximum nesting depth
            )

            # Create executor and run
            executor = SubAgentExecutor(db)

            result = await executor.execute(
                task=task,
                parent_context=parent_context,
                sub_agent_slug="bot",  # Always use Bot for now
                tools_allowed=tools,
                tools_disallowed=disallowed_tools,
                max_iterations=max_iterations,
                execution_mode=execution_mode,
                priority=priority,
                task_context=context,
                resume_execution_id=resume_agent_id,
            )

            return {
                "success": result.success,
                "result": result.result_summary,
                "agent_id": result.execution_id,
                "execution_id": result.execution_id,
                "iterations": result.iterations_used,
                "tools_used": result.tools_used,
                "duration_ms": result.duration_ms,
                "sub_conversation_id": result.sub_conversation_id,
                "error": result.error_message,
            }

        except SubAgentRecursionError as e:
            logger.warning(f"Sub-agent recursion limit: {e}")
            return {
                "success": False,
                "error": str(e),
                "error_type": "recursion_limit",
            }

        except SubAgentNotFoundError as e:
            logger.warning(f"Sub-agent not found: {e}")
            return {
                "success": False,
                "error": str(e),
                "error_type": "agent_not_found",
            }

        except SubAgentPermissionError as e:
            logger.warning(f"Sub-agent permission denied: {e}")
            return {
                "success": False,
                "error": str(e),
                "error_type": "permission_denied",
            }

        except SubAgentExecutionError as e:
            logger.error(f"Sub-agent execution failed: {e}")
            return {
                "success": False,
                "error": str(e),
                "error_type": "execution_error",
            }

        except Exception as e:
            logger.exception(f"Unexpected error in summon_bot: {e}")
            return {
                "success": False,
                "error": f"Unexpected error: {str(e)}",
                "error_type": "internal_error",
            }
        finally:
            self._close_db_session(db, close_db)

    @mcp_tool(
        name="consult_instinct",
        title="Consult an Instinct",
        description="""
Consult an Instinct — a constrained-output reflex agent — and get a validated
verdict back. Unlike summon_bot (which spawns a full tool-using sub-agent in
its own conversation), this is a single cheap LLM call with NO conversation,
NO tools, and NO memory: a fast "stepping point" inside your turn.

Each Instinct has a fixed output contract. Pass its slug and a typed input:

- gonogo      -> {"decision": "go"|"no_go", "reason"}        (action gate)
- gatekeeper  -> {"verdict": "allow"|"block", "category", "reason"}
- onvoice     -> {"in_voice", "fidelity_score", "failure_modes"}
- shipit      -> {"passed", "score", "reasoning"}            (publish gate)
- router      -> {"label"}  (REQUIRES a `labels` list of allowed choices)
- loveit      -> {"reaction"}        tldr -> {"gist"}
- sentiment   -> {"polarity", "confidence"}
- duplicate   -> {"novel", "dupe_of"}

EXAMPLES:
- consult_instinct(slug="gonogo", input={"action": "publish post X", "context": "..."})
- consult_instinct(slug="router", input={"text": "..."}, labels=["bug","feature","question"])

Returns {ok, kind, slug, output, error, latency_ms, tier, model}. On any
failure (unknown slug, disabled instinct, unparseable output, contract
violation) ok is false and error explains — it never throws.
""",
        action_cost=2,
        estimated_duration=DurationEstimate.FAST,
    )
    async def consult_instinct(
        self,
        slug: str,
        input: Optional[Dict[str, Any]] = None,
        labels: Optional[List[str]] = None,
        tier: Optional[str] = None,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Invoke a reflex Instinct and return its validated contract output.

        Args:
            slug: the Instinct's slug (e.g. "gonogo", "router").
            input: the typed input to judge/route/react-to.
            labels: allowed labels for the `router` instinct (merged into input).
            tier: optional model-tier override (default: the instinct's tier).

        Returns:
            InstinctResult.to_dict() — {ok, kind, slug, output, error, ...}.
        """
        payload: Dict[str, Any] = dict(input or {})
        if labels:
            payload.setdefault("labels", labels)

        # Run the (synchronous) reflex off the event loop with its own DB
        # session — the call makes a blocking LLM round-trip, and a fresh
        # session keeps it thread-safe versus the framework-injected one.
        def _run() -> Dict[str, Any]:
            from modules.database import SessionLocal
            from modules.services.instinct_service import invoke_instinct

            session = SessionLocal()
            try:
                result = invoke_instinct(
                    session,
                    slug,
                    payload,
                    caller_agent_id=agent_id,
                    caller_conversation_id=conversation_id,
                    tier=tier,
                )
                return result.to_dict()
            finally:
                session.close()

        try:
            return await asyncio.to_thread(_run)
        except Exception as e:
            logger.exception(f"consult_instinct failed for {slug!r}: {e}")
            return {"ok": False, "slug": slug, "kind": None, "error": f"internal_error: {e}"}

    @mcp_tool(
        name="list_instincts",
        title="List Available Instincts",
        description="""
List the Instincts (constrained-output reflex agents) your ecosystem can use,
plus the named gutcheck profiles available to you. This is the discovery half of
running a gutcheck: call it first to see what you can select.

Returns {instincts: [{slug, kind, description}], profiles: [name, ...],
default_profile}. The set is tenant-scoped: it includes platform instincts (which
cascade to every ecosystem) and any owned by your own ecosystem — never another
tenant's private instincts.
""",
        action_cost=1,
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def list_instincts(
        self,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """List the instincts + gutcheck profiles available to the caller's ecosystem."""
        if ecosystem_id is None:
            return {"error": "no_ecosystem_context", "instincts": [], "profiles": []}

        def _run() -> Dict[str, Any]:
            from modules.database import SessionLocal
            from modules.services.gutcheck_service import GutcheckService

            session = SessionLocal()
            try:
                return GutcheckService(session, ecosystem_id).list_available()
            finally:
                session.close()

        try:
            return await asyncio.to_thread(_run)
        except Exception as e:
            logger.exception(f"list_instincts failed: {e}")
            return {"error": f"internal_error: {e}", "instincts": [], "profiles": []}

    @mcp_tool(
        name="gutcheck",
        title="Run a Gutcheck",
        description="""
Run a curated panel of Instincts against one target and get back a panel of
verdicts — your "gut" on a draft, a decision, an output, or a policy. Each
instinct is a single cheap constrained-output reflex call (see consult_instinct);
a gutcheck runs several in parallel and aggregates them.

Pick what runs in one of three ways:
- instincts=["shipit","onvoice"]  -> an explicit set (validated against what your
  ecosystem can access; anything unavailable is reported in `skipped`).
- profile="output-quality"        -> a named profile (see list_instincts).
- neither                         -> your ecosystem's default profile.

`target` is the thing to judge — pass a dict (used as each instinct's input) or a
string (wrapped automatically). The SAME target is fed to every selected
instinct. Note: the `router` instinct needs a `labels` list inside the target;
without it that one verdict fails gracefully and the rest still run.

EXAMPLES:
- gutcheck(target={"text": "<draft post>"}, profile="output-quality")
- gutcheck(target="Ship the v2 redesign now?", instincts=["gonogo","gatekeeper"])

Returns {verdicts: [{slug, kind, ok, output, error, latency_ms, cached}], ran,
cached, skipped, profile, selected, available_count, error}. Cost is billed to
your ecosystem. It never throws — a failed instinct comes back as an ok=false
verdict in the panel.
""",
        action_cost=4,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def gutcheck(
        self,
        target: Any = None,
        instincts: Optional[List[str]] = None,
        profile: Optional[str] = None,
        tier: Optional[str] = None,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Run a gutcheck panel and return the aggregated verdicts."""
        if ecosystem_id is None:
            return {"error": "no_ecosystem_context", "verdicts": []}
        if target is None:
            return {"error": "missing_target", "verdicts": []}

        def _run() -> Dict[str, Any]:
            from modules.database import SessionLocal
            from modules.services.gutcheck_service import GutcheckService

            session = SessionLocal()
            try:
                svc = GutcheckService(session, ecosystem_id)
                result = svc.run(
                    target=target,
                    instincts=instincts,
                    profile=profile,
                    tier=tier,
                    caller_agent_id=agent_id,
                    caller_conversation_id=conversation_id,
                )
                return result.to_dict()
            finally:
                session.close()

        try:
            return await asyncio.to_thread(_run)
        except Exception as e:
            logger.exception(f"gutcheck failed: {e}")
            return {"error": f"internal_error: {e}", "verdicts": []}

    @mcp_tool(
        name="check_sub_agent",
        title="Check Sub-Agent Status",
        description="""
Check the status of a sub-agent execution.

Use this to:
- Monitor background sub-agent progress
- Check if a sub-agent completed or failed
- Get the result from a completed sub-agent
""",
        action_cost=1,
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def check_sub_agent(
        self,
        agent_id: str,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Check the status of a sub-agent execution.

        Args:
            agent_id: The execution ID returned by summon_bot

        Returns:
            Dict with execution status and results
        """
        db, close_db = self._get_db_session(db)

        try:
            from modules.models import SubAgentExecution

            execution = db.query(SubAgentExecution).filter(
                SubAgentExecution.execution_id == agent_id
            ).first()

            if not execution:
                return {
                    "success": False,
                    "error": f"Sub-agent execution '{agent_id}' not found.",
                }

            # Verify ecosystem access
            if ecosystem_id and execution.ecosystem_id != ecosystem_id:
                return {
                    "success": False,
                    "error": "Access denied: execution belongs to different ecosystem.",
                }

            return {
                "success": True,
                "execution_id": execution.execution_id,
                "status": execution.status,
                "task": execution.task[:200] if execution.task else None,
                "result": execution.result_summary,
                "execution_error": execution.error_message,
                "iterations_used": execution.iterations_used,
                "max_iterations": execution.max_iterations,
                "tools_used": execution.tools_used,
                "spawn_depth": execution.spawn_depth,
                "duration_ms": execution.duration_ms,
                "created_at": execution.created_at.isoformat() if execution.created_at else None,
                "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,
                "can_resume": execution.status in ("completed", "suspended", "failed"),
            }

        except Exception as e:
            logger.exception(f"Error checking sub-agent: {e}")
            return {
                "success": False,
                "error": f"Error checking sub-agent: {str(e)}",
            }
        finally:
            self._close_db_session(db, close_db)

    @mcp_tool(
        name="resume_sub_agent",
        title="Resume Sub-Agent",
        description="""
Resume a previous sub-agent execution with additional instructions.

Use this to:
- Continue work from a completed sub-agent
- Retry a failed sub-agent with modifications
- Add follow-up tasks to a previous execution
""",
        action_cost=5,
        progress=True,
        estimated_duration=DurationEstimate.SLOW,
    )
    async def resume_sub_agent(
        self,
        agent_id: str,
        additional_task: Optional[str] = None,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id_caller: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Resume a previous sub-agent execution.

        Args:
            agent_id: The execution ID to resume
            additional_task: Optional additional instructions for the sub-agent

        Returns:
            Dict with resumed execution results
        """
        db, close_db = self._get_db_session(db)

        try:
            from modules.conversations.sub_agent_executor import (
                SubAgentExecutor,
                SubAgentNotFoundError,
                SubAgentExecutionError,
            )

            executor = SubAgentExecutor(db)

            result = await executor._resume_execution(
                execution_id=agent_id,
                additional_task=additional_task,
            )

            return {
                "success": result.success,
                "result": result.result_summary,
                "agent_id": result.execution_id,
                "iterations": result.iterations_used,
                "tools_used": result.tools_used,
                "error": result.error_message,
            }

        except SubAgentNotFoundError as e:
            return {
                "success": False,
                "error": str(e),
            }

        except SubAgentExecutionError as e:
            return {
                "success": False,
                "error": str(e),
            }

        except Exception as e:
            logger.exception(f"Error resuming sub-agent: {e}")
            return {
                "success": False,
                "error": f"Error resuming sub-agent: {str(e)}",
            }
        finally:
            self._close_db_session(db, close_db)

    @mcp_tool(
        name="cancel_sub_agent",
        title="Cancel Sub-Agent",
        description="Cancel a running sub-agent execution.",
        action_cost=1,
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def cancel_sub_agent(
        self,
        agent_id: str,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Cancel a running sub-agent execution.

        Args:
            agent_id: The execution ID to cancel

        Returns:
            Dict indicating success or failure
        """
        db, close_db = self._get_db_session(db)

        try:
            from modules.conversations.sub_agent_executor import SubAgentExecutor

            executor = SubAgentExecutor(db)
            cancelled = await executor.cancel_execution(agent_id)

            if cancelled:
                return {
                    "success": True,
                    "message": f"Sub-agent execution '{agent_id}' cancelled.",
                }
            else:
                return {
                    "success": False,
                    "error": f"Could not cancel execution '{agent_id}'. "
                            "It may not exist or is not in a cancellable state.",
                }

        except Exception as e:
            logger.exception(f"Error cancelling sub-agent: {e}")
            return {
                "success": False,
                "error": f"Error cancelling sub-agent: {str(e)}",
            }
        finally:
            self._close_db_session(db, close_db)

    @mcp_tool(
        name="list_sub_agents",
        title="List Sub-Agents",
        description="""
List recent sub-agent executions for this agent.

Use this to:
- See history of delegated tasks
- Find execution IDs for resumption
- Monitor sub-agent usage patterns
""",
        action_cost=1,
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def list_sub_agents(
        self,
        status: Optional[str] = None,
        limit: int = 10,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        List recent sub-agent executions.

        Args:
            status: Filter by status (pending, running, completed, failed)
            limit: Maximum number of results (default: 10)

        Returns:
            Dict with list of recent executions
        """
        db, close_db = self._get_db_session(db)

        try:
            from modules.models import SubAgentExecution

            query = db.query(SubAgentExecution)

            # Filter by ecosystem
            if ecosystem_id:
                query = query.filter(SubAgentExecution.ecosystem_id == ecosystem_id)

            # Filter by parent agent if available
            if agent_id:
                query = query.filter(SubAgentExecution.parent_agent_id == agent_id)

            # Filter by status
            if status:
                query = query.filter(SubAgentExecution.status == status)

            # Order by recency and limit
            executions = query.order_by(
                SubAgentExecution.created_at.desc()
            ).limit(limit).all()

            return {
                "success": True,
                "executions": [
                    {
                        "execution_id": ex.execution_id,
                        "task": ex.task[:100] + "..." if len(ex.task) > 100 else ex.task,
                        "status": ex.status,
                        "spawn_depth": ex.spawn_depth,
                        "iterations_used": ex.iterations_used,
                        "created_at": ex.created_at.isoformat() if ex.created_at else None,
                        "completed_at": ex.completed_at.isoformat() if ex.completed_at else None,
                        "can_resume": ex.status in ("completed", "suspended", "failed"),
                    }
                    for ex in executions
                ],
                "count": len(executions),
            }

        except Exception as e:
            logger.exception(f"Error listing sub-agents: {e}")
            return {
                "success": False,
                "error": f"Error listing sub-agents: {str(e)}",
            }
        finally:
            self._close_db_session(db, close_db)

    # ========================================================================
    # SESSION LIFECYCLE TOOLS
    # ========================================================================

    @mcp_tool(
        name="end_session",
        title="End Session",
        description="""
End the current conversation session with a specified reason and optional summary.

Use this when:
- The user's request has been fully resolved
- The user explicitly wants to end the conversation
- You've reached a natural conclusion to the interaction
- The conversation cannot productively continue

IMPORTANT: Only use this tool when you're certain the conversation should end.
For voice calls, this is equivalent to "hanging up the phone."

Reasons:
- resolved: User's goal was achieved (most common)
- user_ended: User explicitly asked to end
- agent_ended: You determined the conversation should end
- error: Unrecoverable error occurred

After calling this, no further messages should be sent in this session.
""",
        action_cost=2,
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def end_session(
        self,
        reason: str = "resolved",
        summary: Optional[str] = None,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        End the current conversation session.

        Args:
            reason: Why the session is ending (resolved, user_ended, agent_ended, error)
            summary: Optional summary of what was accomplished

        Returns:
            Dict indicating success and session summary
        """
        db, close_db = self._get_db_session(db)

        if not conversation_id:
            self._close_db_session(db, close_db)
            return {
                "success": False,
                "error": "No active conversation to end.",
            }

        try:
            from modules.models import Conversation
            from modules.services.session_manager import SessionManager, EndReason

            # Validate reason
            valid_reasons = [e.value for e in EndReason]
            if reason not in valid_reasons:
                return {
                    "success": False,
                    "error": f"Invalid reason '{reason}'. Must be one of: {valid_reasons}",
                }

            # Get conversation
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()

            if not conversation:
                return {
                    "success": False,
                    "error": f"Conversation {conversation_id} not found.",
                }

            # Check if session config allows agent termination
            session_manager = SessionManager(db)
            config = session_manager.get_session_config(conversation)

            if not config.get("allow_agent_termination", True):
                return {
                    "success": False,
                    "error": "Agent-initiated session termination is not allowed for this conversation.",
                }

            # Check if summary is required
            if config.get("termination_requires_summary", True) and not summary:
                return {
                    "success": False,
                    "error": "A summary is required when ending the session. Please provide a summary.",
                }

            # End the session
            session_manager.end_session(
                conversation=conversation,
                reason=reason,
                summary=summary,
                ended_by_type="agent",
                ended_by_id=agent_id,
            )

            return {
                "success": True,
                "message": "Session ended successfully.",
                "session_id": conversation_id,
                "session_status": conversation.session_status,
                "ended_reason": reason,
                "summary": summary,
            }

        except Exception as e:
            logger.exception(f"Error ending session: {e}")
            return {
                "success": False,
                "error": f"Error ending session: {str(e)}",
            }
        finally:
            self._close_db_session(db, close_db)

    @mcp_tool(
        name="transfer_session",
        title="Transfer Session",
        description="""
Transfer the current conversation session to another agent or human.

Use this when:
- The user needs help from a different specialist agent
- Human intervention is required (complex issues, policy decisions)
- The request is outside your capabilities or permissions
- Escalation is appropriate

Target types:
- agent: Transfer to another AI agent (specify agent slug)
- human: Transfer to a human support agent
- queue: Place in a support queue (specify queue name)

The transfer includes context about the conversation so the receiving party
can continue seamlessly.

IMPORTANT: After calling this, the session ends for you. The target will
receive the handoff context and continue the conversation.
""",
        action_cost=3,
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def transfer_session(
        self,
        target_type: str,
        target_id: str,
        reason: Optional[str] = None,
        context_notes: Optional[str] = None,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Transfer the current session to another agent or human.

        Args:
            target_type: Type of target (agent, human, queue)
            target_id: ID of target (agent slug, queue name, etc.)
            reason: Why the transfer is happening
            context_notes: Additional context for the receiving party

        Returns:
            Dict indicating success and transfer details
        """
        db, close_db = self._get_db_session(db)

        if not conversation_id:
            self._close_db_session(db, close_db)
            return {
                "success": False,
                "error": "No active conversation to transfer.",
            }

        try:
            from modules.models import Conversation, Agent
            from modules.services.session_manager import SessionManager, HandoffTargetType

            # Validate target_type
            valid_types = [t.value for t in HandoffTargetType]
            if target_type not in valid_types:
                return {
                    "success": False,
                    "error": f"Invalid target_type '{target_type}'. Must be one of: {valid_types}",
                }

            # Get conversation
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()

            if not conversation:
                return {
                    "success": False,
                    "error": f"Conversation {conversation_id} not found.",
                }

            # If target is an agent, verify it exists
            target_agent = None
            if target_type == "agent":
                target_agent = db.query(Agent).filter(
                    Agent.slug == target_id,
                    Agent.ecosystem_id == ecosystem_id,
                    Agent.enabled == True,
                ).first()

                if not target_agent:
                    # Check admin ecosystem for system agents
                    from modules.constants import ADMIN_ECOSYSTEM_ID
                    target_agent = db.query(Agent).filter(
                        Agent.slug == target_id,
                        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                        Agent.is_platform_agent == True,
                        Agent.enabled == True,
                    ).first()

                if not target_agent:
                    return {
                        "success": False,
                        "error": f"Agent '{target_id}' not found or not available.",
                    }

            # Build handoff context
            session_manager = SessionManager(db)
            handoff_context = {
                "transfer_reason": reason,
                "context_notes": context_notes,
                "original_agent_id": agent_id,
                "message_count": conversation.message_count,
                "session_summary": session_manager.get_session_summary(conversation),
            }

            # Perform transfer
            session_manager.transfer_session(
                conversation=conversation,
                target_type=target_type,
                target_id=target_id,
                context=handoff_context,
                summary=context_notes,
                transferred_by_type="agent",
                transferred_by_id=agent_id,
            )

            return {
                "success": True,
                "message": f"Session transferred to {target_type}:{target_id}.",
                "session_id": conversation_id,
                "target_type": target_type,
                "target_id": target_id,
                "target_agent_name": target_agent.name if target_agent else None,
            }

        except Exception as e:
            logger.exception(f"Error transferring session: {e}")
            return {
                "success": False,
                "error": f"Error transferring session: {str(e)}",
            }
        finally:
            self._close_db_session(db, close_db)

    @mcp_tool(
        name="get_session_status",
        title="Get Session Status",
        description="""
Get the current session status and configuration.

Use this to:
- Check how many turns remain before session limits
- Verify session is still active
- Get session configuration (timeouts, limits)
- See session duration and message counts
""",
        action_cost=1,
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_session_status(
        self,
        # Context injected by framework
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        db: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Get the current session status and configuration.

        Returns:
            Dict with session status, config, and limits
        """
        db, close_db = self._get_db_session(db)

        if not conversation_id:
            self._close_db_session(db, close_db)
            return {
                "success": False,
                "error": "No active conversation.",
            }

        try:
            from modules.models import Conversation
            from modules.services.session_manager import SessionManager

            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()

            if not conversation:
                return {
                    "success": False,
                    "error": f"Conversation {conversation_id} not found.",
                }

            session_manager = SessionManager(db)
            config = session_manager.get_session_config(conversation)
            summary = session_manager.get_session_summary(conversation)

            # Check limits
            should_end, end_reason, end_message = session_manager.check_session_limits(conversation)

            # Calculate remaining capacity
            max_turns = config.get("max_turns", 100)
            remaining_turns = max(0, max_turns - conversation.message_count)

            return {
                "success": True,
                "session_id": conversation_id,
                "session_status": conversation.session_status,
                "is_active": conversation.session_status == "active",
                "message_count": conversation.message_count,
                "remaining_turns": remaining_turns,
                "max_turns": max_turns,
                "idle_timeout_seconds": config.get("idle_timeout_seconds", 300),
                "max_duration_seconds": config.get("max_duration_seconds", 3600),
                "allow_agent_termination": config.get("allow_agent_termination", True),
                "approaching_limit": should_end,
                "limit_reason": end_reason,
                "limit_message": end_message,
                "summary": summary,
            }

        except Exception as e:
            logger.exception(f"Error getting session status: {e}")
            return {
                "success": False,
                "error": f"Error getting session status: {str(e)}",
            }
        finally:
            self._close_db_session(db, close_db)

    # ========================================================================
    # MCP TASKS PRIMITIVE (SEP-1686 alignment)
    # ========================================================================
    #
    # These tools present a subset of the same backing data as the
    # *_sub_agent tools above, but in the shape the MCP Tasks primitive
    # expects. Clients following SEP-1686 will read these directly;
    # agents using the classic summon_bot flow can keep using the
    # legacy tool names. Field names mirror the spec exactly:
    # task.{id,status,progress,result,error,createdAt,completedAt}.

    @mcp_tool(
        name="task_get",
        title="Get task status (MCP Tasks primitive)",
        description=(
            "Return SEP-1686-shaped task status for a sub-agent execution. "
            "Status values are normalized to working/completed/failed/cancelled. "
            "Progress includes percent (0-1) and message when the execution is "
            "emitting progress updates."
        ),
        read_only=True,
        idempotent=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _mcp_task_get(
        self,
        task_id: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        from modules.models import SubAgentExecution

        db, close_db = self._get_db_session(kwargs.get("db"))
        try:
            query = db.query(SubAgentExecution).filter(
                SubAgentExecution.execution_id == task_id
            )
            if ecosystem_id is not None:
                query = query.filter(SubAgentExecution.ecosystem_id == ecosystem_id)
            execution = query.first()
            if execution is None:
                return {"status": "error", "error": f"Task {task_id} not found"}
            return execution.to_task_dict()
        finally:
            self._close_db_session(db, close_db)

    @mcp_tool(
        name="task_list",
        title="List tasks (MCP Tasks primitive)",
        description=(
            "List recent sub-agent executions in SEP-1686-shaped form. "
            "Filter by status (working/completed/failed/cancelled) and limit."
        ),
        read_only=True,
        idempotent=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_task_list(
        self,
        status: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        from modules.models import SubAgentExecution

        # Map spec statuses back to our internal values.
        reverse_status_map = {
            "working": ["pending", "running", "suspended"],
            "completed": ["completed"],
            "failed": ["failed", "timeout"],
            "cancelled": ["cancelled"],
        }

        db, close_db = self._get_db_session(kwargs.get("db"))
        try:
            query = db.query(SubAgentExecution)
            if ecosystem_id is not None:
                query = query.filter(SubAgentExecution.ecosystem_id == ecosystem_id)
            if status and status in reverse_status_map:
                query = query.filter(
                    SubAgentExecution.status.in_(reverse_status_map[status])
                )
            elif status:
                query = query.filter(SubAgentExecution.status == status)

            query = query.order_by(SubAgentExecution.created_at.desc()).limit(
                max(1, min(int(limit or 20), 100))
            )
            rows = query.all()
            return {
                "tasks": [row.to_task_dict()["task"] for row in rows],
                "count": len(rows),
            }
        finally:
            self._close_db_session(db, close_db)

    @mcp_tool(
        name="task_cancel",
        title="Cancel task (MCP Tasks primitive)",
        description=(
            "Request cancellation of a running sub-agent execution. "
            "Sets the cooperative cancel_requested flag; the execution "
            "halts at its next safe step boundary."
        ),
        destructive=True,
        idempotent=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _mcp_task_cancel(
        self,
        task_id: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        from modules.conversations.sub_agent_executor import SubAgentExecutor

        db, close_db = self._get_db_session(kwargs.get("db"))
        try:
            executor = SubAgentExecutor(db)
            ok = await executor.cancel_execution(task_id)
            return {
                "status": "accepted" if ok else "not_cancellable",
                "taskId": task_id,
            }
        finally:
            self._close_db_session(db, close_db)

    # ========================================================================
    # HEALTH CHECK OVERRIDE
    # ========================================================================

    async def _health_check(self, **kwargs) -> Dict[str, Any]:
        """Custom health check for agent control server."""
        db, close_db = self._get_db_session(kwargs.get("db"))

        health_data = {
            "status": "healthy",
            "service": self.SERVER_NAME,
            "version": self.SERVER_VERSION,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tools_count": len(self._tool_definitions),
        }

        try:
            from modules.models import SubAgentExecution

            # Get recent execution stats
            one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)

            recent_count = db.query(SubAgentExecution).filter(
                SubAgentExecution.created_at >= one_hour_ago
            ).count()

            running_count = db.query(SubAgentExecution).filter(
                SubAgentExecution.status == "running"
            ).count()

            health_data["stats"] = {
                "executions_last_hour": recent_count,
                "currently_running": running_count,
            }

        except Exception as e:
            health_data["stats_error"] = str(e)
        finally:
            self._close_db_session(db, close_db)

        return health_data
