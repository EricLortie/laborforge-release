"""
Sub-Agent Executor

Manages sub-agent execution with context isolation for agent orchestration.
Enables agents to spawn specialized sub-agents (like Bot) to execute tasks
in isolated contexts, following 2026 agentic patterns from Claude Code,
LangGraph subagents, and OpenAI Agents SDK.

Key capabilities:
- Context isolation (sub-agent gets own conversation/context window)
- Tool restrictions (allowlist/denylist for sub-agent)
- Resume capability (continue previous sub-agent work)
- Recursion prevention (spawn_depth tracking)
- Multi-tenancy (ecosystem-scoped)
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, AsyncGenerator

from dataclasses import dataclass
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Conversation,
    Ecosystem,
    User,
    SubAgentExecution,
)

logger = logging.getLogger(__name__)


# =============================================================================
# EXCEPTIONS
# =============================================================================

class SubAgentError(Exception):
    """Base exception for sub-agent errors."""
    pass


class SubAgentRecursionError(SubAgentError):
    """Raised when spawn depth exceeds maximum."""
    pass


class SubAgentNotFoundError(SubAgentError):
    """Raised when the specified sub-agent cannot be found."""
    pass


class SubAgentPermissionError(SubAgentError):
    """Raised when the parent agent lacks permission to spawn sub-agent."""
    pass


class SubAgentExecutionError(SubAgentError):
    """Raised when sub-agent execution fails."""
    pass


# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class SubagentSpec:
    """
    Named, curated blueprint for spawning a sub-agent.

    Loaded from ``imports/packages/platform/system/subagent_specs.yaml``
    at process startup. The registry is read-only at runtime. Parent
    agents invoke specs by slug and the executor translates the spec
    into a concrete summon_bot call.
    """
    slug: str
    name: str
    description: str
    agent_slug: Optional[str] = None
    required_capabilities: List[str] = None
    tools_allowed: Optional[List[str]] = None
    tools_disallowed: Optional[List[str]] = None
    max_iterations: int = 10
    priority: str = "normal"
    execution_mode: str = "foreground"
    default_task_prefix: Optional[str] = None

    def __post_init__(self):
        if self.required_capabilities is None:
            self.required_capabilities = []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "agent_slug": self.agent_slug,
            "required_capabilities": list(self.required_capabilities),
            "tools_allowed": list(self.tools_allowed) if self.tools_allowed else None,
            "tools_disallowed": (
                list(self.tools_disallowed) if self.tools_disallowed else None
            ),
            "max_iterations": self.max_iterations,
            "priority": self.priority,
            "execution_mode": self.execution_mode,
            "default_task_prefix": self.default_task_prefix,
        }


class SubagentSpecRegistry:
    """
    Lazy-loaded, process-singleton registry of SubagentSpec entries.

    Spec YAML path (default):
        imports/packages/platform/system/subagent_specs.yaml

    Override with env var ``LABORFORGE_SUBAGENT_SPECS_PATH`` when
    shipping ecosystem-specific spec overlays.
    """

    _instance: Optional["SubagentSpecRegistry"] = None

    def __init__(self):
        self._specs: Dict[str, SubagentSpec] = {}
        self._loaded = False

    @classmethod
    def instance(cls) -> "SubagentSpecRegistry":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def _default_path(self) -> str:
        import os
        override = os.environ.get("LABORFORGE_SUBAGENT_SPECS_PATH")
        if override:
            return override
        # Platform default — resolve relative to project root.
        here = os.path.dirname(os.path.abspath(__file__))
        # modules/conversations → project root is two levels up
        project_root = os.path.abspath(os.path.join(here, os.pardir, os.pardir))
        return os.path.join(
            project_root,
            "imports", "packages", "platform", "system", "subagent_specs.yaml",
        )

    def load(self, path: Optional[str] = None) -> int:
        """Load specs from YAML. Returns count loaded."""
        import os
        import yaml as _yaml

        resolved = path or self._default_path()
        if not os.path.exists(resolved):
            logger.info("No subagent specs file at %s, registry is empty", resolved)
            self._loaded = True
            return 0

        with open(resolved, "r", encoding="utf-8") as fh:
            data = _yaml.safe_load(fh) or {}

        raw_specs = data.get("specs") or []
        count = 0
        for raw in raw_specs:
            try:
                spec = SubagentSpec(
                    slug=raw["slug"],
                    name=raw.get("name", raw["slug"]),
                    description=raw.get("description", ""),
                    agent_slug=raw.get("agent_slug"),
                    required_capabilities=list(raw.get("required_capabilities") or []),
                    tools_allowed=raw.get("tools_allowed"),
                    tools_disallowed=raw.get("tools_disallowed"),
                    max_iterations=int(raw.get("max_iterations", 10)),
                    priority=raw.get("priority", "normal"),
                    execution_mode=raw.get("execution_mode", "foreground"),
                    default_task_prefix=raw.get("default_task_prefix"),
                )
                self._specs[spec.slug] = spec
                count += 1
            except KeyError as e:
                logger.warning("Skipping invalid subagent spec: missing %s", e)

        self._loaded = True
        logger.info("Loaded %d subagent specs from %s", count, resolved)
        return count

    def get(self, slug: str) -> Optional[SubagentSpec]:
        if not self._loaded:
            self.load()
        return self._specs.get(slug)

    def list_specs(self) -> List[SubagentSpec]:
        if not self._loaded:
            self.load()
        return list(self._specs.values())


@dataclass
class SubAgentContext:
    """Context passed from parent to sub-agent."""
    ecosystem_id: int
    parent_agent_id: int
    parent_conversation_id: int
    parent_user_id: Optional[int]
    parent_execution_id: Optional[int]  # For nested sub-agents
    spawn_depth: int
    max_spawn_depth: int = 3


@dataclass
class SubAgentResult:
    """Result from sub-agent execution."""
    success: bool
    execution_id: str
    result_summary: Optional[str] = None
    result_full: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    iterations_used: int = 0
    tools_used: List[str] = None
    duration_ms: Optional[int] = None
    sub_conversation_id: Optional[int] = None

    def __post_init__(self):
        if self.tools_used is None:
            self.tools_used = []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "execution_id": self.execution_id,
            "result": self.result_summary,
            "error": self.error_message,
            "iterations": self.iterations_used,
            "tools_used": self.tools_used,
            "duration_ms": self.duration_ms,
            "sub_conversation_id": self.sub_conversation_id,
        }


# =============================================================================
# PROGRESS TRACKING
# =============================================================================


class ProgressTracker:
    """
    Lightweight progress updater for sub-agent executions.

    Aligned with the MCP Tasks primitive (SEP-1686) which expects
    ``progress: {percent, message, updatedAt}`` on in-flight tasks. The
    tracker persists updates to ``SubAgentExecution.progress_*`` columns
    so clients can poll via the Tasks-shape API, and also checks the
    cooperative ``cancel_requested`` flag so long-running executions can
    halt gracefully at step boundaries.

    Create one per execution and pass to the graph executor / any long-
    running step. Call ``tracker.update(pct, message)`` whenever the step
    boundary changes. Call ``tracker.check_cancelled()`` at safe unwind
    points — it raises ``SubAgentError`` when cancellation was requested.

    The tracker uses a short-lived DB session per update to avoid holding
    an open transaction across long-running LLM calls.
    """

    def __init__(self, execution_id: str):
        self.execution_id = execution_id
        self._last_pct: Optional[float] = None
        self._last_message: Optional[str] = None

    def update(
        self,
        percent: Optional[float] = None,
        message: Optional[str] = None,
    ) -> None:
        """
        Persist a progress update.

        Args:
            percent: Progress as 0.0–1.0. None keeps prior value.
            message: Short free-form label. None keeps prior value.

        Skips the write entirely when neither value changed — avoids
        DB chatter in tight loops.
        """
        if percent is None and message is None:
            return

        if (
            percent == self._last_pct
            and message == self._last_message
        ):
            return

        # Clamp percent defensively.
        if percent is not None:
            percent = max(0.0, min(1.0, float(percent)))

        # Short-lived session to avoid mixing with the outer executor's tx.
        from modules.database import SessionLocal

        session = SessionLocal()
        try:
            execution = session.query(SubAgentExecution).filter(
                SubAgentExecution.execution_id == self.execution_id
            ).first()
            if not execution:
                return

            if percent is not None:
                execution.progress_pct = percent
                self._last_pct = percent
            if message is not None:
                execution.progress_message = message
                self._last_message = message
            execution.progress_updated_at = datetime.now(timezone.utc)
            session.commit()
        except Exception as e:
            logger.warning(
                "Failed to update progress for execution %s: %s",
                self.execution_id[:8], e,
            )
            session.rollback()
        finally:
            session.close()

    def check_cancelled(self) -> bool:
        """
        Return True if cancellation was requested for this execution.

        Callers at safe step boundaries should check and abort cleanly
        (e.g. raise, or break out of a loop) when this returns True.
        """
        from modules.database import SessionLocal

        session = SessionLocal()
        try:
            cancelled = (
                session.query(SubAgentExecution.cancel_requested)
                .filter(SubAgentExecution.execution_id == self.execution_id)
                .scalar()
            )
            return bool(cancelled)
        except Exception:
            return False
        finally:
            session.close()


# =============================================================================
# SUB-AGENT EXECUTOR
# =============================================================================

class SubAgentExecutor:
    """
    Manages sub-agent execution with context isolation.

    Key responsibilities:
    - Create isolated conversation for sub-agent
    - Apply tool restrictions
    - Execute via existing GraphExecutor
    - Track state for resumption
    - Summarize results for parent

    Example:
        executor = SubAgentExecutor(db)
        result = await executor.execute(
            task="Search for all API endpoints",
            parent_context=SubAgentContext(
                ecosystem_id=1,
                parent_agent_id=5,
                parent_conversation_id=100,
                parent_user_id=1,
                parent_execution_id=None,
                spawn_depth=1,
            ),
            sub_agent_slug="bot",
            tools_allowed=["grep", "glob", "read"],
        )
    """

    MAX_SPAWN_DEPTH = 3  # Maximum nesting depth for sub-agents
    DEFAULT_MAX_ITERATIONS = 10  # Default tool iteration limit

    def __init__(self, db: Session):
        """
        Initialize the sub-agent executor.

        Args:
            db: Database session (must remain open for duration of execution)
        """
        self.db = db
        self._graph_executor = None  # Lazy-loaded

    @property
    def graph_executor(self):
        """Lazy-load GraphExecutor to avoid circular imports."""
        if self._graph_executor is None:
            from modules.conversations.graph_executor import ConversationGraphExecutor
            self._graph_executor = ConversationGraphExecutor(self.db)
        return self._graph_executor

    async def execute(
        self,
        task: str,
        parent_context: SubAgentContext,
        sub_agent_slug: str = "bot",
        tools_allowed: Optional[List[str]] = None,
        tools_disallowed: Optional[List[str]] = None,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        execution_mode: str = "foreground",
        priority: str = "normal",
        task_context: Optional[Dict[str, Any]] = None,
        resume_execution_id: Optional[str] = None,
    ) -> SubAgentResult:
        """
        Execute a task using a sub-agent.

        Args:
            task: The task description to give to the sub-agent
            parent_context: Context from the parent agent
            sub_agent_slug: Slug of the agent to use as sub-agent (default: "bot")
            tools_allowed: Allowlist of tools (only these tools available)
            tools_disallowed: Denylist of tools (these tools excluded)
            max_iterations: Maximum tool iterations allowed
            execution_mode: "foreground" (sync) or "background" (async)
            priority: "high", "normal", or "low"
            task_context: Additional context to pass to sub-agent
            resume_execution_id: Resume a previous execution by ID

        Returns:
            SubAgentResult with execution outcome

        Raises:
            SubAgentRecursionError: If spawn depth exceeds maximum
            SubAgentNotFoundError: If sub-agent cannot be found
            SubAgentPermissionError: If parent lacks permission
            SubAgentExecutionError: If execution fails
        """
        start_time = datetime.now(timezone.utc)

        # Handle resumption
        if resume_execution_id:
            return await self._resume_execution(resume_execution_id, task)

        # Validate spawn depth
        if parent_context.spawn_depth >= parent_context.max_spawn_depth:
            raise SubAgentRecursionError(
                f"Maximum spawn depth ({parent_context.max_spawn_depth}) exceeded. "
                f"Current depth: {parent_context.spawn_depth}. "
                "Sub-agents cannot spawn additional sub-agents at this depth."
            )

        # Find the sub-agent
        sub_agent = await self._get_sub_agent(
            sub_agent_slug,
            parent_context.ecosystem_id
        )

        # Create execution record
        execution = self._create_execution_record(
            task=task,
            parent_context=parent_context,
            sub_agent=sub_agent,
            tools_allowed=tools_allowed,
            tools_disallowed=tools_disallowed,
            max_iterations=max_iterations,
            execution_mode=execution_mode,
            priority=priority,
            task_context=task_context,
        )

        try:
            # Create isolated conversation for sub-agent
            sub_conversation = self._create_sub_conversation(
                execution=execution,
                sub_agent=sub_agent,
                parent_context=parent_context,
                task=task,
            )
            execution.sub_conversation_id = sub_conversation.id
            self.db.commit()

            # Update status to running
            execution.status = "running"
            execution.started_at = datetime.now(timezone.utc)
            self.db.commit()

            # Execute the sub-agent
            result = await self._execute_sub_agent(
                execution=execution,
                sub_conversation=sub_conversation,
                sub_agent=sub_agent,
                task=task,
                tools_allowed=tools_allowed,
                tools_disallowed=tools_disallowed,
                max_iterations=max_iterations,
                parent_context=parent_context,
            )

            # Update execution record with results
            end_time = datetime.now(timezone.utc)
            execution.status = "completed" if result.success else "failed"
            execution.completed_at = end_time
            execution.duration_ms = int((end_time - start_time).total_seconds() * 1000)
            execution.result_summary = result.result_summary
            execution.result_full = result.result_full
            execution.iterations_used = result.iterations_used
            execution.tools_used = result.tools_used
            execution.error_message = result.error_message
            self.db.commit()

            result.duration_ms = execution.duration_ms
            return result

        except Exception as e:
            # Log and update execution record
            logger.exception(f"Sub-agent execution failed: {e}")
            execution.status = "failed"
            execution.completed_at = datetime.now(timezone.utc)
            execution.error_message = str(e)
            execution.error_traceback = self._get_traceback()
            self.db.commit()

            raise SubAgentExecutionError(str(e)) from e

    async def _get_sub_agent(
        self,
        sub_agent_slug: str,
        ecosystem_id: int,
    ) -> Agent:
        """
        Get the sub-agent by slug.

        For Bot specifically, we look in the admin ecosystem since Bot
        is a system-level agent. For other agents, we check the current
        ecosystem first, then admin.

        Args:
            sub_agent_slug: Agent slug to find
            ecosystem_id: Current ecosystem ID

        Returns:
            Agent model instance

        Raises:
            SubAgentNotFoundError: If agent not found
        """
        # Get admin ecosystem ID
        admin_ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        admin_ecosystem_id = admin_ecosystem.id if admin_ecosystem else 1

        # For "bot", always look in admin ecosystem
        if sub_agent_slug.lower() == "bot":
            agent = self.db.query(Agent).filter(
                Agent.slug == "bot",
                Agent.ecosystem_id == admin_ecosystem_id,
                Agent.enabled == True,
            ).first()
        else:
            # Try current ecosystem first
            agent = self.db.query(Agent).filter(
                Agent.slug == sub_agent_slug,
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            ).first()

            # Fall back to admin ecosystem for system agents
            if not agent:
                agent = self.db.query(Agent).filter(
                    Agent.slug == sub_agent_slug,
                    Agent.ecosystem_id == admin_ecosystem_id,
                    Agent.enabled == True,
                ).first()

        if not agent:
            raise SubAgentNotFoundError(
                f"Sub-agent '{sub_agent_slug}' not found or not enabled. "
                f"Checked ecosystems: {ecosystem_id}, {admin_ecosystem_id}"
            )

        return agent

    def _create_execution_record(
        self,
        task: str,
        parent_context: SubAgentContext,
        sub_agent: Agent,
        tools_allowed: Optional[List[str]],
        tools_disallowed: Optional[List[str]],
        max_iterations: int,
        execution_mode: str,
        priority: str,
        task_context: Optional[Dict[str, Any]],
    ) -> SubAgentExecution:
        """Create and persist a sub-agent execution record."""
        execution = SubAgentExecution(
            execution_id=str(uuid.uuid4()),
            ecosystem_id=parent_context.ecosystem_id,
            parent_agent_id=parent_context.parent_agent_id,
            parent_conversation_id=parent_context.parent_conversation_id,
            parent_user_id=parent_context.parent_user_id,
            parent_execution_id=parent_context.parent_execution_id,
            sub_agent_id=sub_agent.id,
            task=task,
            task_context=task_context or {},
            execution_mode=execution_mode,
            priority=priority,
            tools_allowed=tools_allowed,
            tools_disallowed=tools_disallowed,
            spawn_depth=parent_context.spawn_depth + 1,
            max_spawn_depth=parent_context.max_spawn_depth,
            max_iterations=max_iterations,
            status="pending",
        )
        self.db.add(execution)
        self.db.commit()
        self.db.refresh(execution)

        logger.info(
            f"Created sub-agent execution {execution.execution_id[:8]}... "
            f"for task: {task[:50]}... "
            f"(parent_agent={parent_context.parent_agent_id}, "
            f"sub_agent={sub_agent.slug}, "
            f"depth={execution.spawn_depth})"
        )

        return execution

    def _create_sub_conversation(
        self,
        execution: SubAgentExecution,
        sub_agent: Agent,
        parent_context: SubAgentContext,
        task: str,
    ) -> Conversation:
        """
        Create an isolated conversation for the sub-agent.

        The conversation is scoped to the parent's ecosystem but uses
        the sub-agent for execution. Metadata tracks the parent context
        for debugging and cost attribution.
        """
        # PRE-FLIGHT CHECK: Verify LLM provider is healthy before creating conversation
        # This prevents creating empty conversations when LLM is known to be unavailable
        from modules.models import Ecosystem
        from modules.services.provider_health_service import ProviderHealthService

        eco_for_check = self.db.query(Ecosystem).filter(
            Ecosystem.id == parent_context.ecosystem_id
        ).first()
        llm_provider = None
        llm_model = None

        if eco_for_check and eco_for_check.settings:
            model_config = eco_for_check.settings.get("model_config", {})
            text_gen = model_config.get("text_generation", {})
            # text_generation is polymorphic: flat {provider,model} OR cascade
            # {primary,fallbacks}. A raw .get("provider") returns None on the
            # cascade shape (the platform steady state), silently skipping this
            # circuit-breaker pre-check. Normalize both shapes.
            from modules.services.entity_management.agent_service import resolve_text_generation_provider_model
            llm_provider, llm_model = resolve_text_generation_provider_model(text_gen)

        if llm_provider:
            health_service = ProviderHealthService(self.db)
            circuit_info = health_service.get_circuit_state(
                provider=llm_provider,
                model=llm_model,
                ecosystem_id=parent_context.ecosystem_id,
            )
            if circuit_info.state.value == "open":
                error_type = circuit_info.last_error_type or "unknown"
                logger.warning(
                    f"[SUB_AGENT] Skipping sub-agent conversation creation: "
                    f"LLM provider {llm_provider}/{llm_model} circuit breaker OPEN ({error_type})"
                )
                raise RuntimeError(
                    f"LLM provider {llm_provider} unavailable: {error_type}. "
                    f"Cannot execute sub-agent task."
                )

        conversation = Conversation(
            agent_id=sub_agent.id,
            ecosystem_id=parent_context.ecosystem_id,
            title=f"[Sub-Agent] {task[:50]}...",
            status="active",
            conversation_type="agent-task",  # Agent-initiated task
            conversation_metadata={
                "sub_agent_execution": True,
                "parent_execution_id": execution.execution_id,
                "parent_agent_id": parent_context.parent_agent_id,
                "parent_conversation_id": parent_context.parent_conversation_id,
                "spawn_depth": execution.spawn_depth,
                "task_preview": task[:200],
            },
            created_by_user_id=parent_context.parent_user_id,
        )
        self.db.add(conversation)
        self.db.commit()
        self.db.refresh(conversation)

        logger.debug(
            f"Created sub-agent conversation {conversation.id} "
            f"for execution {execution.execution_id[:8]}..."
        )

        return conversation

    async def _execute_sub_agent(
        self,
        execution: SubAgentExecution,
        sub_conversation: Conversation,
        sub_agent: Agent,
        task: str,
        tools_allowed: Optional[List[str]],
        tools_disallowed: Optional[List[str]],
        max_iterations: int,
        parent_context: SubAgentContext,
    ) -> SubAgentResult:
        """
        Execute the sub-agent with the given task.

        This integrates with the existing GraphExecutor but applies
        tool restrictions for the sub-agent context.
        """
        from modules.providers.llm_priority import LLMPriority

        # Get the parent user if available (for context)
        parent_user = None
        if parent_context.parent_user_id:
            parent_user = self.db.query(User).get(parent_context.parent_user_id)

        # Build the task message with context
        task_message = self._build_task_message(
            task=task,
            execution=execution,
            parent_context=parent_context,
        )

        # Map priority string to LLMPriority
        priority_map = {
            "high": LLMPriority.HIGH,
            "normal": LLMPriority.NORMAL,
            "low": LLMPriority.LOW,
        }
        llm_priority = priority_map.get(execution.priority, LLMPriority.NORMAL)

        # Track tools used and iterations
        tools_used = set()
        iterations = 0
        full_response = []

        try:
            # Execute via GraphExecutor with tool restrictions
            # Note: Tool restrictions are applied via conversation metadata
            # which the graph_factory reads when building the graph
            sub_conversation.conversation_metadata = {
                **sub_conversation.conversation_metadata,
                "tool_restrictions": {
                    "allowed": tools_allowed,
                    "disallowed": tools_disallowed,
                },
                "max_iterations": max_iterations,
            }
            self.db.commit()

            async for chunk in self.graph_executor.execute_turn(
                conversation=sub_conversation,
                user_message=task_message,
                user=parent_user,
                priority=llm_priority,
            ):
                # Track tool usage
                if chunk.get("type") == "tool_call":
                    tool_name = chunk.get("tool_name", chunk.get("name", "unknown"))
                    tools_used.add(tool_name)
                    iterations += 1

                # Collect response tokens
                if chunk.get("type") == "token":
                    full_response.append(chunk.get("content", ""))

                # Check iteration limit
                if iterations >= max_iterations:
                    logger.warning(
                        f"Sub-agent execution {execution.execution_id[:8]}... "
                        f"hit iteration limit ({max_iterations})"
                    )
                    break

            # Build result summary from collected response
            result_text = "".join(full_response)

            # Summarize if response is too long
            if len(result_text) > 2000:
                result_summary = result_text[:1900] + "... [truncated]"
            else:
                result_summary = result_text

            # Track provider/model used
            if sub_agent.provider:
                execution.provider_used = sub_agent.provider
            if sub_agent.model:
                execution.model_used = sub_agent.model

            return SubAgentResult(
                success=True,
                execution_id=execution.execution_id,
                result_summary=result_summary,
                result_full={"full_response": result_text, "chunks": len(full_response)},
                iterations_used=iterations,
                tools_used=list(tools_used),
                sub_conversation_id=sub_conversation.id,
            )

        except Exception as e:
            logger.exception(f"Sub-agent execution error: {e}")
            return SubAgentResult(
                success=False,
                execution_id=execution.execution_id,
                error_message=str(e),
                iterations_used=iterations,
                tools_used=list(tools_used),
                sub_conversation_id=sub_conversation.id,
            )

    def _build_task_message(
        self,
        task: str,
        execution: SubAgentExecution,
        parent_context: SubAgentContext,
    ) -> str:
        """
        Build the task message for the sub-agent.

        Includes context about the parent agent and any restrictions.
        """
        parts = [task]

        # Add context about restrictions if any
        if execution.tools_allowed:
            parts.append(
                f"\n\n[System: You have access to the following tools only: "
                f"{', '.join(execution.tools_allowed)}]"
            )
        if execution.tools_disallowed:
            parts.append(
                f"\n\n[System: The following tools are not available: "
                f"{', '.join(execution.tools_disallowed)}]"
            )

        # Add iteration context
        parts.append(
            f"\n\n[System: You have a maximum of {execution.max_iterations} "
            f"tool iterations to complete this task. Focus on efficiency.]"
        )

        return "".join(parts)

    async def _resume_execution(
        self,
        execution_id: str,
        additional_task: Optional[str] = None,
    ) -> SubAgentResult:
        """
        Resume a previous sub-agent execution.

        Args:
            execution_id: The execution ID to resume
            additional_task: Optional additional instructions

        Returns:
            SubAgentResult with resumed execution outcome
        """
        execution = self.db.query(SubAgentExecution).filter(
            SubAgentExecution.execution_id == execution_id
        ).first()

        if not execution:
            raise SubAgentNotFoundError(
                f"Sub-agent execution '{execution_id}' not found"
            )

        if execution.status not in ("completed", "suspended", "failed"):
            raise SubAgentExecutionError(
                f"Cannot resume execution in status '{execution.status}'. "
                "Only completed, suspended, or failed executions can be resumed."
            )

        # Get the sub-conversation
        sub_conversation = self.db.query(Conversation).get(execution.sub_conversation_id)
        if not sub_conversation:
            raise SubAgentExecutionError(
                f"Sub-agent conversation {execution.sub_conversation_id} not found"
            )

        # Get the sub-agent
        sub_agent = self.db.query(Agent).get(execution.sub_agent_id)
        if not sub_agent:
            raise SubAgentNotFoundError(
                f"Sub-agent {execution.sub_agent_id} no longer exists"
            )

        # Build resume message
        resume_message = additional_task or "Continue with the previous task."
        if execution.status == "failed":
            resume_message = f"Previous attempt failed with: {execution.error_message}. {resume_message}"

        # Update execution for resumption
        execution.status = "running"
        execution.started_at = datetime.now(timezone.utc)
        self.db.commit()

        # Build parent context for resumption
        parent_context = SubAgentContext(
            ecosystem_id=execution.ecosystem_id,
            parent_agent_id=execution.parent_agent_id,
            parent_conversation_id=execution.parent_conversation_id,
            parent_user_id=execution.parent_user_id,
            parent_execution_id=execution.parent_execution_id,
            spawn_depth=execution.spawn_depth - 1,  # Original spawn depth
            max_spawn_depth=execution.max_spawn_depth,
        )

        # Execute with resume
        return await self._execute_sub_agent(
            execution=execution,
            sub_conversation=sub_conversation,
            sub_agent=sub_agent,
            task=resume_message,
            tools_allowed=execution.tools_allowed,
            tools_disallowed=execution.tools_disallowed,
            max_iterations=execution.max_iterations - execution.iterations_used,
            parent_context=parent_context,
        )

    def _get_traceback(self) -> str:
        """Get current exception traceback as string."""
        import traceback
        return traceback.format_exc()

    async def get_execution_status(
        self,
        execution_id: str,
    ) -> Optional[Dict[str, Any]]:
        """
        Get the status of a sub-agent execution.

        Args:
            execution_id: The execution ID to check

        Returns:
            Execution status dict or None if not found
        """
        execution = self.db.query(SubAgentExecution).filter(
            SubAgentExecution.execution_id == execution_id
        ).first()

        if not execution:
            return None

        return execution.to_dict()

    async def cancel_execution(
        self,
        execution_id: str,
    ) -> bool:
        """
        Cancel a running sub-agent execution.

        For pending executions, this sets the final status directly.
        For running executions, this sets ``cancel_requested=True``
        so the graph executor halts gracefully at the next safe step
        boundary (cooperative cancellation). The terminal status is
        then set by whoever observes the flag.

        Args:
            execution_id: The execution ID to cancel

        Returns:
            True if a cancel was accepted, False if not found or
            already terminal.
        """
        execution = self.db.query(SubAgentExecution).filter(
            SubAgentExecution.execution_id == execution_id
        ).first()

        if not execution:
            return False

        if execution.status not in ("pending", "running", "suspended"):
            return False

        if execution.status == "pending":
            # Not started yet — just terminate.
            execution.status = "cancelled"
            execution.completed_at = datetime.now(timezone.utc)
            execution.error_message = "Cancelled before start"
        else:
            # Running: ask cooperatively; final status set when the
            # graph step notices the flag and unwinds.
            execution.cancel_requested = True

        self.db.commit()

        logger.info(f"Requested cancel for sub-agent execution {execution_id[:8]}...")
        return True
