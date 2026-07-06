"""
Agent Nodes for LangGraph Workflows

These nodes interact with AI agents, enabling workflows to leverage
LLM capabilities for reasoning, tool use, and content generation.
"""

import hashlib
import json
import logging
from typing import Dict, Any, List, Optional, Union
from datetime import datetime, timezone

from modules.workflows.nodes.base import AgentAwareNode, NodeExecutionError
from modules.workflows.state import WorkflowState
from modules.agents.response_validator import (
    validate_agent_response,
    log_validation_issues,
)
from modules.constants import get_system_user_or_raise
from modules.workflows.loop_detection import LoopDetector, record_tool_call

logger = logging.getLogger(__name__)


def _get_workflow_ctx(state: Union[WorkflowState, Dict[str, Any], Any]) -> Dict[str, Any]:
    """
    Best-effort extraction of workflow execution context from either:
    - a raw dict state (LangGraph "channel_values" style)
    - a WorkflowState-like object that has `.state` dict plus top-level fields
    """
    state_dict: Dict[str, Any] = {}
    try:
        if isinstance(state, WorkflowState):
            state_dict = state.model_dump()
        elif isinstance(state, dict):
            state_dict = state
        elif hasattr(state, "model_dump"):
            # Defensive: accept Pydantic-like objects
            state_dict = state.model_dump()
        else:
            state_dict = {}
    except Exception:
        state_dict = {}

    # WorkflowState model stores dynamic data in state["state"], and identifiers at top-level.
    workflow_id = state_dict.get("workflow_id")
    execution_id = state_dict.get("execution_id")
    ecosystem_id = state_dict.get("ecosystem_id")
    inner = state_dict.get("state") if isinstance(state_dict.get("state"), dict) else {}

    # IMPORTANT: Prefer the ecosystem_id that the workflow is actually operating on (from inner input state)
    # over the workflow record's owning ecosystem. Many "system" workflows are stored in admin but run
    # against other ecosystems.
    inner_ecosystem_id = inner.get("ecosystem_id") if isinstance(inner, dict) else None
    if inner_ecosystem_id is not None:
        ecosystem_id = inner_ecosystem_id
    elif ecosystem_id is None and isinstance(inner, dict):
        ecosystem_id = inner.get("ecosystem_id")

    workflow_slug = None
    if isinstance(inner, dict):
        workflow_slug = inner.get("workflow_slug")
    if workflow_slug is None:
        workflow_slug = state_dict.get("workflow_slug")

    return {
        "workflow_id": workflow_id,
        "execution_id": execution_id,
        "ecosystem_id": ecosystem_id,
        "workflow_slug": workflow_slug,
        "inner_state": inner if isinstance(inner, dict) else {},
    }


class AgentCallNode(AgentAwareNode):
    """
    Call an AI agent with a message and get a response.

    Config:
        agent_id: ID of the agent to call (can use {{state.agent_id}})
        agent_slug: OR agent slug to resolve (e.g., "summarizer", requires ecosystem_id)
        ecosystem_id: Ecosystem ID (required when using agent_slug, can use {{input.ecosystem_id}})
        message: Message to send (supports {{state.key}} interpolation)
        temperature: Optional temperature override
        max_tokens: Optional max tokens override
        tools: Optional list of tool names to enable
        tool_choice: Tool calling mode ("auto", "required", "none")
        parallel_tool_calls: Whether to allow parallel tool execution
        output_key: Key to store the response in state (default: "agent_response")
        include_metadata: Whether to include execution metadata (default: true)
        reuse_conversation_id: Optional conversation ID to reuse instead of creating new.
            Use this for session-based execution where multiple agent calls should
            share context (e.g., summarization sessions). Pass from previous node
            output: {{session_info.session_conversation_id}}

    Output State:
        <output_key>: The agent's response content
        agent_metadata: Dict with model, tokens, duration (if include_metadata=true)
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "agent_call", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Import here to avoid circular dependencies
        from modules.database import get_async_session_local, SessionLocal
        from modules.models import Agent
        from sqlalchemy import select
        import uuid
        
        # Get async database session for agent lookups
        async_session_factory = get_async_session_local()
        async_db = async_session_factory()
        
        # Also get sync session for helper methods (they use sync queries)
        sync_db = SessionLocal()
        self.db = sync_db  # Set for helper methods that expect sync
        
        try:
            # Get configuration - support both agent_id and agent_slug
            agent_id_str = self._get_config_value("agent_id", required=False)
            agent_slug_str = self._get_config_value("agent_slug", required=False)
            
            if not agent_id_str and not agent_slug_str:
                raise NodeExecutionError(
                    self.node_id,
                    "Either 'agent_id' or 'agent_slug' must be provided in config"
                )
            
            # Resolve agent
            if agent_id_str:
                agent_id = int(self._interpolate(str(agent_id_str), state))
            else:
                # Resolve agent by slug
                agent_slug = self._interpolate(str(agent_slug_str), state)
                ecosystem_id_config = self._get_config_value("ecosystem_id", required=False)
                if ecosystem_id_config:
                    ecosystem_id = int(self._interpolate(str(ecosystem_id_config), state))
                else:
                    # Try to get from state
                    ecosystem_id = state.state.get("ecosystem_id") if hasattr(state, 'state') else state.get("ecosystem_id")
                
                if not ecosystem_id:
                    raise NodeExecutionError(
                        self.node_id,
                        "ecosystem_id must be in config or state when using agent_slug"
                    )
                
                # Query agent by slug with ecosystem-local override, then fallback to system agent.
                result = await async_db.execute(
                    select(Agent).filter(
                        Agent.slug == agent_slug,
                        Agent.ecosystem_id == ecosystem_id,
                    )
                )
                agent = result.scalar_one_or_none()

                if not agent:
                    # Fallback to global system agent (admin-cascaded)
                    result = await async_db.execute(
                        select(Agent).filter(
                            Agent.slug == agent_slug,
                            Agent.is_platform_agent == True,
                        )
                    )
                    agent = result.scalar_one_or_none()

                if not agent:
                    # Final fallback: the ecosystem's primary agent. On a
                    # single-agent / solo install no agent carries this role
                    # slug, so the workflow routes to the one agent that exists
                    # instead of hard-failing. include_system=False because the
                    # admin system-agent cascade was already attempted above.
                    from modules.services.entity_management.agent_service import AgentService

                    agent = AgentService(sync_db, ecosystem_id=ecosystem_id).resolve_role_agent(
                        agent_slug, include_system=False
                    )

                if not agent:
                    raise NodeExecutionError(
                        self.node_id,
                        f"Agent with slug '{agent_slug}' not found (ecosystem {ecosystem_id} override missing; system + primary fallback missing)"
                    )

                agent_id = agent.id

                # CRITICAL: Track if we're using a system agent from a different ecosystem
                # This affects tool resolution - system agents need their home ecosystem's tools
                used_system_agent_fallback = agent.is_platform_agent and agent.ecosystem_id != ecosystem_id
                if used_system_agent_fallback:
                    logger.warning(
                        "[CROSS_ECOSYSTEM_AGENT] Using system agent '%s' (ecosystem %d) for "
                        "workflow in ecosystem %d. Tool resolution will use agent's home ecosystem.",
                        agent.name,
                        agent.ecosystem_id,
                        ecosystem_id,
                    )

                logger.info(
                    "Resolved agent_slug '%s' to agent_id %s (%s, ecosystem=%d, is_system=%s)",
                    agent_slug,
                    agent_id,
                    agent.name,
                    agent.ecosystem_id,
                    agent.is_platform_agent,
                )
            
            message = self._get_config_value("message", required=True)
            message = self._interpolate(message, state)
            
            temperature = self._get_config_value("temperature")
            max_tokens = self._get_config_value("max_tokens")
            tools = self._get_config_value("tools")
            # tool_choice controls whether the model MUST call tools:
            # - "auto" (default): Model decides whether to call tools
            # - "required": Model MUST call at least one tool (use for tool-only agents)
            # - "none": Model won't call any tools
            # - {"type": "function", "function": {"name": "X"}}: Force specific tool
            tool_choice = self._get_config_value("tool_choice")
            # parallel_tool_calls controls concurrent tool execution:
            # - true (default): Model can call multiple tools in parallel
            # - false: Model calls tools sequentially (prevents race conditions)
            # Use false for tools that modify shared state (create_summary, update_document, etc.)
            parallel_tool_calls = self._get_config_value("parallel_tool_calls")
            output_key = self._get_config_value("output_key", default="agent_response")
            include_metadata = self._get_config_value("include_metadata", default=True)
            # C-1 orchestration: optionally scope this agent invocation to an operating mode.
            operating_mode = self._get_config_value("operating_mode")

            # Session reuse: optionally reuse an existing conversation instead of creating a new one
            # This reduces conversation spam for background tasks like summarization
            reuse_conversation_id_raw = self._get_config_value("reuse_conversation_id")
            reuse_conversation_id = None
            if reuse_conversation_id_raw:
                try:
                    interpolated = self._interpolate(str(reuse_conversation_id_raw), state)
                    if interpolated and str(interpolated).strip() and str(interpolated).strip().lower() not in ('none', 'null', ''):
                        reuse_conversation_id = int(interpolated)
                except (ValueError, TypeError):
                    pass  # Invalid ID, will create new conversation

            # Get agent from database (async)
            result = await async_db.execute(select(Agent).filter(Agent.id == agent_id))
            agent = result.scalar_one_or_none()
            if not agent:
                raise NodeExecutionError(
                    self.node_id,
                    f"Agent with ID {agent_id} not found"
                )
            
            ctx = _get_workflow_ctx(state)
            workflow_ecosystem_id = ctx.get("ecosystem_id")
            if not workflow_ecosystem_id:
                ctx_keys: List[str] = []
                try:
                    if isinstance(state, WorkflowState):
                        ctx_keys = ["workflow_id", "execution_id", "ecosystem_id"] + list((state.state or {}).keys())
                    elif isinstance(state, dict):
                        ctx_keys = list(state.keys())
                except Exception:
                    ctx_keys = []
                raise NodeExecutionError(
                    self.node_id,
                    f"ecosystem_id not found in workflow state (available_keys={sorted(set(ctx_keys))})",
                )

            # CRITICAL FIX: For system agents, use the agent's home ecosystem for tool resolution
            # This ensures system agents (e.g., Summarizer in admin) have access to their configured tools
            # when processing content from other ecosystems.
            #
            # The workflow's target ecosystem is preserved in metadata for context.
            if agent.is_platform_agent and agent.ecosystem_id != workflow_ecosystem_id:
                conversation_ecosystem_id = agent.ecosystem_id
                logger.info(
                    "[TOOL_RESOLUTION] System agent '%s': using agent's home ecosystem %d "
                    "(not workflow ecosystem %d) for conversation/tool resolution",
                    agent.name,
                    agent.ecosystem_id,
                    workflow_ecosystem_id,
                )
            else:
                conversation_ecosystem_id = workflow_ecosystem_id

            # PRE-FLIGHT CHECK: Verify LLM provider is healthy before creating conversation
            # This prevents creating empty conversations when LLM is known to be unavailable
            # (e.g., circuit breaker open due to budget exhaustion)
            from modules.models import Ecosystem
            from modules.services.provider_health_service import ProviderHealthService

            eco_for_check = sync_db.query(Ecosystem).filter(
                Ecosystem.id == conversation_ecosystem_id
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
                health_service = ProviderHealthService(sync_db)

                # Pre-flight breaker check — scoped to the capability we're
                # about to use (text_generation, the agent's chat model).
                #
                # We deliberately do NOT consult the global `(provider, NULL,
                # NULL)` breaker here: that breaker can be tripped by a
                # transient failure on a completely unrelated capability
                # (e.g., a single embedding 401 from `openai/text-embedding-
                # 3-small`), and gating chat workflows on it caused a cascade
                # where one cred-cache hiccup at worker boot killed every
                # summarization workflow until the breaker recovered. A
                # provider-wide outage will already manifest as a tripped
                # `(NULL, model)` breaker for the chat model in use, so the
                # second check below is sufficient.
                checks_to_perform = [
                    (conversation_ecosystem_id, llm_model, f"ecosystem {conversation_ecosystem_id}"),
                    (None, llm_model, "global model"),
                ]

                for check_eco, check_model, scope in checks_to_perform:
                    circuit_info = health_service.get_circuit_state(
                        provider=llm_provider,
                        model=check_model,
                        ecosystem_id=check_eco,
                    )
                    if circuit_info.state.value == "open":
                        error_type = circuit_info.last_error_type or "unknown"
                        logger.warning(
                            f"[AGENT_CALL] Skipping workflow agent call for {agent.name}: "
                            f"LLM provider {llm_provider}/{llm_model} circuit breaker OPEN "
                            f"({error_type}) at {scope} scope"
                        )
                        raise NodeExecutionError(
                            self.node_id,
                            f"LLM provider {llm_provider} is unavailable: {error_type}. "
                            f"Circuit breaker opened at {circuit_info.opened_at}. "
                            f"Workflow cannot proceed until provider is restored."
                        )

            # Node-level tool restriction:
            # - If tools is a non-empty list, treat as an explicit allowlist for this invocation.
            # - If tools is empty/None, allow the agent's normal policy surface.
            tool_allowlist: Optional[List[str]] = None
            if tools is not None:
                if isinstance(tools, list):
                    normalized = [str(t).strip() for t in tools if str(t).strip()]
                    tool_allowlist = normalized if normalized else None
                else:
                    v = str(tools).strip()
                    tool_allowlist = [v] if v else None

            # Canonical runtime: create a workflow-scoped conversation and execute via ConversationGraphExecutor.
            #
            # This ensures workflows inherit the same tool policy resolution, MCP discovery, quotas, and persistence
            # semantics as interactive chat.
            from modules.models import Conversation, Message, User
            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority

            # System user is required for the executor signature.
            try:
                system_user = get_system_user_or_raise(sync_db)
            except RuntimeError as e:
                raise NodeExecutionError(self.node_id, str(e))

            # Session Reuse: Check if we should reuse an existing conversation
            conversation = None
            reused_session = False

            # Defensive guard for `reuse_conversation_id`. The session-reuse
            # path is currently NOT used by any platform workflow (see
            # modules/services/summarization_session_service.py — module
            # docstring lists re-instate criteria). If a future workflow
            # change wires it back in without first adding history
            # truncation/compaction, this guard prevents the bloated-
            # history failure mode that took down the Summarizer
            # (orphan tool_call_ids → AllProvidersFailedError on every
            # turn). Threshold is intentionally low — even 20 retained
            # system prompts is a strong signal something is wrong.
            SESSION_REUSE_MAX_MESSAGES = 20

            if reuse_conversation_id:
                conversation = sync_db.query(Conversation).filter(
                    Conversation.id == reuse_conversation_id
                ).first()

                if conversation:
                    existing_msg_count = conversation.message_count or 0
                    if existing_msg_count > SESSION_REUSE_MAX_MESSAGES:
                        logger.error(
                            "[SESSION_REUSE_GUARD] Refusing to reuse conversation %d "
                            "for agent %s — existing message_count=%d exceeds "
                            "SESSION_REUSE_MAX_MESSAGES=%d. Falling back to a "
                            "fresh conversation. This usually indicates the "
                            "session-reuse path was wired into a workflow "
                            "without the history-compaction prerequisites (see "
                            "SummarizationSessionService docstring).",
                            conversation.id,
                            agent.name,
                            existing_msg_count,
                            SESSION_REUSE_MAX_MESSAGES,
                        )
                        conversation = None  # fall through to fresh-create path
                    else:
                        reused_session = True
                        logger.info(
                            "[SESSION_REUSE] Reusing conversation %d for agent %s (messages: %d)",
                            conversation.id,
                            agent.name,
                            existing_msg_count,
                        )

                        # Update conversation rules for this invocation if specified
                        if tool_allowlist or tool_choice or parallel_tool_calls:
                            current_rules = conversation.conversation_rules or {}
                            if tool_allowlist:
                                current_rules["tool_allowlist"] = tool_allowlist
                            if tool_choice:
                                current_rules["tool_choice"] = tool_choice
                            if parallel_tool_calls is not None:
                                current_rules["parallel_tool_calls"] = parallel_tool_calls
                            conversation.conversation_rules = current_rules
                            sync_db.commit()
                else:
                    logger.warning(
                        "[SESSION_REUSE] Conversation %d not found, creating new conversation",
                        reuse_conversation_id,
                    )

            # Create new conversation if not reusing
            if not conversation:
                # Build a dedicated conversation for this node invocation.
                # NOTE: conversation_ecosystem_id may differ from workflow_ecosystem_id for system agents
                conversation = Conversation(
                    title=f"Workflow agent call: {agent.name}",
                    agent_id=agent.id,
                    ecosystem_id=int(conversation_ecosystem_id),
                    # A workflow invoking an agent is a system execution, not a
                    # human chat. The sibling creation branches in this file
                    # already use "workflow"; this one was mislabeled
                    # "user-agent", which inflated user-agent conversation counts
                    # and made these scratch conversations eligible for
                    # conversation summarization (wasted tokens).
                    conversation_type="workflow",
                    langgraph_thread_id=str(uuid.uuid4()),
                    participants=[{"id": agent.id, "type": "agent", "role": "agent"}],
                    conversation_metadata={
                        "source": "workflow_agent_call_node",
                        "workflow_id": ctx.get("workflow_id"),
                        "workflow_execution_id": ctx.get("execution_id"),
                        "node_id": self.node_id,
                        "agent_id": agent.id,
                        "agent_home_ecosystem_id": agent.ecosystem_id,
                        "workflow_ecosystem_id": int(workflow_ecosystem_id),
                        "conversation_ecosystem_id": int(conversation_ecosystem_id),
                        "cross_ecosystem_call": (conversation_ecosystem_id != workflow_ecosystem_id),
                        # Best-effort capture of the instruction so exports/debugging remain useful even
                        # if Message persistence fails in a degraded environment.
                        "workflow_instruction": (message[:4000] if isinstance(message, str) else None),
                    },
                    # IMPORTANT: per-conversation tool/enforcement hooks
                    # - tool_allowlist: restricts available tools (enforced in GraphFactory._get_agent_tools)
                    # - tool_choice: controls whether model MUST call tools (enforced in bind_tools)
                    # - parallel_tool_calls: controls concurrent tool execution (enforced in bind_tools)
                    conversation_rules=(
                        {
                            k: v for k, v in {
                                "tool_allowlist": tool_allowlist,
                                "tool_choice": tool_choice,
                                "parallel_tool_calls": parallel_tool_calls,
                            }.items() if v is not None
                        } or None
                    ),
                )
                sync_db.add(conversation)
                sync_db.commit()
                sync_db.refresh(conversation)

            # C-1 orchestration: scope this agent invocation to an operating mode (pinned,
            # so the scoping holds). Gated by the agent's mode_policy; fail-closed — do NOT
            # run the agent unscoped when a scope was requested but is forbidden/invalid.
            if operating_mode and conversation is not None:
                from modules.conversations.mode_activation import set_operating_mode

                _mode_res = set_operating_mode(sync_db, agent, conversation, operating_mode, pinned=True)
                if not _mode_res.get("success"):
                    raise ValueError(
                        f"AgentCallNode: cannot scope agent '{getattr(agent, 'slug', getattr(agent, 'id', '?'))}' "
                        f"to operating mode '{operating_mode}': {_mode_res.get('error')}"
                    )

            def _has_tool_call(tool_events: Any, required_tool: str) -> bool:
                if not tool_events:
                    return False
                if not isinstance(tool_events, list):
                    tool_events = [tool_events]
                for event in tool_events:
                    tool_name = None
                    if isinstance(event, dict):
                        tool_name = event.get("tool") or event.get("name") or event.get("tool_name")
                    else:
                        tool_name = getattr(event, "tool", None) or getattr(event, "name", None)
                    if tool_name == required_tool or (tool_name and str(tool_name).endswith(f"_{required_tool}")):
                        return True
                return False

            async def _execute_agent_turn(instruction_text: str, *, message_type: str, retry_attempt: int = 0):
                system_message = Message(
                    conversation_id=conversation.id,
                    sender="system",
                    sender_type="system",
                    content=instruction_text,
                    role="system",
                    message_metadata={
                        "workflow_id": ctx.get("workflow_id"),
                        "workflow_execution_id": ctx.get("execution_id"),
                        "node_id": self.node_id,
                        "message_type": message_type,
                        "initiator": "workflow",
                        "tool_allowlist": tool_allowlist,
                        "retry_attempt": retry_attempt,
                    },
                )
                sync_db.add(system_message)
                # message_count is maintained by the after_insert listener on
                # commit; don't hand-increment — the separate second commit
                # made this a guaranteed double-count.
                sync_db.commit()

                start_time = datetime.now(timezone.utc)
                executor = ConversationGraphExecutor(sync_db)
                async for _chunk in executor.execute_turn(
                    conversation=conversation,
                    user_message=instruction_text,
                    user=system_user,
                    metadata={
                        "workflow_id": ctx.get("workflow_id"),
                        "workflow_execution_id": ctx.get("execution_id"),
                        "workflow_slug": ctx.get("workflow_slug"),
                        "node_id": self.node_id,
                        "message_type": message_type,
                        "tool_allowlist": tool_allowlist,
                        "workflow_ecosystem_id": int(workflow_ecosystem_id),
                        "conversation_ecosystem_id": int(conversation_ecosystem_id),
                        "cross_ecosystem_call": (conversation_ecosystem_id != workflow_ecosystem_id),
                        "retry_attempt": retry_attempt,
                        # Preserve legacy knobs for observability; canonical runtime may ignore them.
                        "temperature_override": temperature,
                        "max_tokens_override": max_tokens,
                    },
                    priority=LLMPriority.NORMAL,
                    persist_user_message=False,
                    source_user_message_id=system_message.id,
                ):
                    pass
                duration = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
                latest_response = (
                    sync_db.query(Message)
                    .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
                    .order_by(Message.created_at.desc())
                    .first()
                )
                return latest_response, duration

            agent_response, duration_ms = await _execute_agent_turn(
                message,
                message_type="workflow_instruction",
                retry_attempt=0,
            )

            response_text = agent_response.content if agent_response else ""
            response_tool_calls = getattr(agent_response, "tool_calls", None) if agent_response else None
            response_tool_usage = getattr(agent_response, "tool_usage_details", None) if agent_response else None

            response_structured = {
                "response": response_text,
                "tool_calls": response_tool_calls,
                "tools_used": getattr(agent_response, "tools_used", None) if agent_response else None,
                "tool_usage_details": response_tool_usage,
                "conversation_id": conversation.id,
            }

            # =================================================================
            # WORKFLOW-LEVEL RESPONSE VALIDATION
            # Validate agent response, especially when specific tools were expected
            # =================================================================
            validation_issues = []
            try:
                # Determine if agent is tool-only
                is_tool_only = False
                if agent and hasattr(agent, 'access_policy') and agent.access_policy:
                    access_policy = agent.access_policy if isinstance(agent.access_policy, dict) else {}
                    is_tool_only = access_policy.get('chat_policy') == 'disabled'

                # Run validation with expected tools if configured
                validation_result = validate_agent_response(
                    response_text=response_text,
                    tool_calls=response_tool_usage or response_tool_calls,
                    expected_tools=tool_allowlist,  # Tools configured for this node
                    conversation_type="workflow",
                    is_tool_only_agent=is_tool_only,
                    ecosystem_id=workflow_ecosystem_id,
                )

                if not validation_result.is_valid:
                    validation_issues = [issue.value for issue in validation_result.issues]
                    log_validation_issues(
                        result=validation_result,
                        context={
                            "workflow_id": ctx.get("workflow_id"),
                            "execution_id": ctx.get("execution_id"),
                            "node_id": self.node_id,
                            "agent_id": agent_id,
                            "agent_name": agent.name,
                            "expected_tools": tool_allowlist,
                        },
                        level="warning"
                    )
                    response_structured["validation_issues"] = validation_issues
                    response_structured["validation_action"] = validation_result.suggested_action

                requires_create_summary = bool(tool_allowlist and "create_summary" in tool_allowlist)
                missing_create_summary = requires_create_summary and not (
                    _has_tool_call(response_tool_usage, "create_summary")
                    or _has_tool_call(response_tool_calls, "create_summary")
                )
                should_retry_missing_required_tool = (
                    missing_create_summary and tool_choice == "required"
                )

                if should_retry_missing_required_tool:
                    retry_instruction = (
                        f"{message}\n\n"
                        "CORRECTION: Your previous response did not complete the task because it never "
                        "called `create_summary`.\n"
                        "You must now finish the task by calling `create_summary` for the current document. "
                        "Reading or analyzing alone is insufficient. Persist the summary now."
                    )
                    logger.warning(
                        "[AGENT_CALL_NODE] Retrying workflow agent call for %s because create_summary was not called",
                        agent.name,
                    )
                    retry_response, retry_duration_ms = await _execute_agent_turn(
                        retry_instruction,
                        message_type="workflow_retry_instruction",
                        retry_attempt=1,
                    )
                    duration_ms += retry_duration_ms
                    agent_response = retry_response
                    response_text = agent_response.content if agent_response else ""
                    response_tool_calls = getattr(agent_response, "tool_calls", None) if agent_response else None
                    response_tool_usage = getattr(agent_response, "tool_usage_details", None) if agent_response else None
                    response_structured = {
                        "response": response_text,
                        "tool_calls": response_tool_calls,
                        "tools_used": getattr(agent_response, "tools_used", None) if agent_response else None,
                        "tool_usage_details": response_tool_usage,
                        "conversation_id": conversation.id,
                        "retry_attempted": True,
                    }

                    validation_result = validate_agent_response(
                        response_text=response_text,
                        tool_calls=response_tool_usage or response_tool_calls,
                        expected_tools=tool_allowlist,
                        conversation_type="workflow",
                        is_tool_only_agent=is_tool_only,
                        ecosystem_id=workflow_ecosystem_id,
                    )
                    if not validation_result.is_valid:
                        validation_issues = [issue.value for issue in validation_result.issues]
                        response_structured["validation_issues"] = validation_issues
                        response_structured["validation_action"] = validation_result.suggested_action
                    elif missing_create_summary and not (
                        _has_tool_call(response_tool_usage, "create_summary")
                        or _has_tool_call(response_tool_calls, "create_summary")
                    ):
                        response_structured["validation_issues"] = ["tool_call_missing"]
                        response_structured["validation_action"] = "retry_exhausted"

            except Exception as val_err:
                logger.debug(f"[AGENT_CALL_NODE] Validation failed (non-fatal): {val_err}")

            # =================================================================
            # LOOP DETECTION: Track tool calls for loop detection
            # =================================================================
            tool_call_updates = []
            if response_tool_usage or response_tool_calls:
                tools_to_record = response_tool_usage or response_tool_calls or []
                if isinstance(tools_to_record, list):
                    for tc in tools_to_record:
                        if isinstance(tc, dict):
                            tool_name = tc.get("tool") or tc.get("name") or tc.get("function", {}).get("name")
                            tool_params = tc.get("params") or tc.get("arguments") or tc.get("input", {})
                            if tool_name:
                                # Hash params for comparison
                                try:
                                    params_str = json.dumps(tool_params, sort_keys=True, default=str) if isinstance(tool_params, dict) else str(tool_params)
                                    params_hash = hashlib.sha256(params_str.encode()).hexdigest()[:12]
                                except Exception:
                                    params_hash = "unhashable"

                                tool_call_updates.append({
                                    "tool": tool_name,
                                    "params_hash": params_hash,
                                    "timestamp": datetime.now(timezone.utc).isoformat(),
                                    "node_id": self.node_id,
                                })

            result_data = {
                output_key: response_structured
            }

            if include_metadata:
                result_data["agent_metadata"] = {
                    "agent_id": agent_id,
                    "agent_name": agent.name,
                    "model_used": getattr(agent_response, "model_used", None) if agent_response else None,
                    "provider_used": getattr(agent_response, "provider_used", None) if agent_response else None,
                    "execution_time_ms": duration_ms,
                    "conversation_id": conversation.id,
                    "tool_allowlist": tool_allowlist,
                }
            
            # Build return with tool call history for loop detection
            return_data = {
                "state": result_data,
                "logs": [
                    f"Agent '{agent.name}' responded in {duration_ms}ms",
                    "Executed via ConversationGraphExecutor (canonical runtime)"
                ]
            }

            # Add tool call history for loop detection (appends via operator.add)
            if tool_call_updates:
                return_data["tool_call_history"] = tool_call_updates

            return return_data

        finally:
            # Close both sessions
            sync_db.close()
            await async_db.close()


class AgentStreamNode(AgentAwareNode):
    """
    Stream responses from an AI agent in real-time.
    
    This node is useful for long-running agent tasks where you want to
    provide incremental updates to the user.
    
    Config:
        agent_id: ID of the agent to call
        message: Message to send (supports interpolation)
        temperature: Optional temperature override
        max_tokens: Optional max tokens override
        tools: Optional list of tool names to enable
        output_key: Key to store the final response (default: "agent_response")
        stream_key: Key to store stream chunks (default: "agent_stream")
    
    Output State:
        <output_key>: The complete agent response
        <stream_key>: List of stream chunks with timestamps
        agent_metadata: Execution metadata
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "agent_stream", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Import here to avoid circular dependencies
        from modules.database import SessionLocal
        from modules.models import Agent, Conversation, Message, User
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.providers.llm_priority import LLMPriority
        import uuid
        
        # Get configuration
        agent_id_str = self._get_config_value("agent_id", required=True)
        agent_id = int(self._interpolate(str(agent_id_str), state))
        
        message = self._get_config_value("message", required=True)
        message = self._interpolate(message, state)
        
        temperature = self._get_config_value("temperature")
        max_tokens = self._get_config_value("max_tokens")
        tools = self._get_config_value("tools")
        output_key = self._get_config_value("output_key", default="agent_response")
        stream_key = self._get_config_value("stream_key", default="agent_stream")
        
        # Get agent from database
        db = SessionLocal()
        try:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                raise NodeExecutionError(
                    self.node_id,
                    f"Agent with ID {agent_id} not found"
                )
            
            ecosystem_id = state.get("ecosystem_id")
            if not ecosystem_id:
                raise NodeExecutionError(
                    self.node_id,
                    "ecosystem_id not found in workflow state"
                )

            ctx = _get_workflow_ctx(state)

            # Node-level tool restriction: only apply if a non-empty allowlist is provided.
            tool_allowlist: Optional[List[str]] = None
            if tools is not None:
                if isinstance(tools, list):
                    normalized = [str(t).strip() for t in tools if str(t).strip()]
                    tool_allowlist = normalized if normalized else None
                else:
                    v = str(tools).strip()
                    tool_allowlist = [v] if v else None

            try:
                system_user = get_system_user_or_raise(db)
            except RuntimeError as e:
                raise NodeExecutionError(self.node_id, str(e))

            conversation = Conversation(
                title=f"Workflow agent stream: {agent.name}",
                agent_id=agent.id,
                ecosystem_id=int(ecosystem_id),
                conversation_type="user-agent",
                langgraph_thread_id=str(uuid.uuid4()),
                participants=[{"id": agent.id, "type": "agent", "role": "agent"}],
                conversation_metadata={
                    "source": "workflow_agent_stream_node",
                    "workflow_id": ctx.get("workflow_id"),
                    "workflow_execution_id": ctx.get("execution_id"),
                    "node_id": self.node_id,
                    "agent_id": agent.id,
                },
                conversation_rules=({"tool_allowlist": tool_allowlist} if tool_allowlist else None),
            )
            db.add(conversation)
            db.commit()
            db.refresh(conversation)

            system_message = Message(
                conversation_id=conversation.id,
                sender="system",
                sender_type="system",
                content=message,
                role="system",
                message_metadata={
                    "workflow_id": ctx.get("workflow_id"),
                    "workflow_execution_id": ctx.get("execution_id"),
                    "node_id": self.node_id,
                    "message_type": "workflow_instruction",
                    "initiator": "workflow",
                    "tool_allowlist": tool_allowlist,
                },
            )
            db.add(system_message)
            # message_count is maintained by the after_insert listener on
            # commit; don't hand-increment — the separate second commit
            # made this a guaranteed double-count.
            db.commit()

            start_time = datetime.now(timezone.utc)
            stream_chunks: List[Dict[str, Any]] = []
            executor = ConversationGraphExecutor(db)
            async for chunk in executor.execute_turn(
                conversation=conversation,
                user_message=message,
                user=system_user,
                metadata={
                    "workflow_id": ctx.get("workflow_id"),
                    "workflow_execution_id": ctx.get("execution_id"),
                    "node_id": self.node_id,
                    "message_type": "workflow_instruction",
                    "tool_allowlist": tool_allowlist,
                    "temperature_override": temperature,
                    "max_tokens_override": max_tokens,
                },
                priority=LLMPriority.NORMAL,
                persist_user_message=False,
                source_user_message_id=system_message.id,
            ):
                if isinstance(chunk, dict) and chunk.get("type") == "message":
                    chunk_time = datetime.now(timezone.utc)
                    stream_chunks.append(
                        {
                            "content": chunk.get("content", ""),
                            "is_delta": bool(chunk.get("is_delta", False)),
                            "timestamp": chunk_time.isoformat(),
                            "delta_ms": int((chunk_time - start_time).total_seconds() * 1000),
                        }
                    )

            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            agent_response = (
                db.query(Message)
                .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
                .order_by(Message.created_at.desc())
                .first()
            )
            full_response = agent_response.content if agent_response else ""
            response_tool_calls = getattr(agent_response, "tool_calls", None) if agent_response else None
            response_tool_usage = getattr(agent_response, "tool_usage_details", None) if agent_response else None

            # Validate response when expected tools are configured
            validation_info = {}
            try:
                is_tool_only = False
                if agent and hasattr(agent, 'access_policy') and agent.access_policy:
                    access_policy = agent.access_policy if isinstance(agent.access_policy, dict) else {}
                    is_tool_only = access_policy.get('chat_policy') == 'disabled'

                validation_result = validate_agent_response(
                    response_text=full_response,
                    tool_calls=response_tool_usage or response_tool_calls,
                    expected_tools=tool_allowlist,
                    conversation_type="workflow",
                    is_tool_only_agent=is_tool_only,
                    ecosystem_id=ecosystem_id,
                )

                if not validation_result.is_valid:
                    validation_info = {
                        "validation_issues": [issue.value for issue in validation_result.issues],
                        "validation_action": validation_result.suggested_action,
                    }
                    log_validation_issues(
                        result=validation_result,
                        context={
                            "workflow_id": ctx.get("workflow_id"),
                            "execution_id": ctx.get("execution_id"),
                            "node_id": self.node_id,
                            "agent_id": agent_id,
                            "agent_name": agent.name,
                        },
                        level="warning"
                    )
            except Exception as val_err:
                logger.debug(f"[AGENT_STREAM_NODE] Validation failed (non-fatal): {val_err}")

            # Build result
            result_data = {
                output_key: full_response,
                stream_key: stream_chunks,
                "agent_metadata": {
                    "agent_id": agent_id,
                    "agent_name": agent.name,
                    "model_used": getattr(agent_response, "model_used", None) if agent_response else None,
                    "provider_used": getattr(agent_response, "provider_used", None) if agent_response else None,
                    "execution_time_ms": duration_ms,
                    "chunks_count": len(stream_chunks),
                    "conversation_id": conversation.id,
                    "tool_allowlist": tool_allowlist,
                    **validation_info,
                }
            }
            
            return {
                "state": result_data,
                "logs": [
                    f"Agent '{agent.name}' streamed {len(stream_chunks)} chunks in {duration_ms}ms",
                    "Executed via ConversationGraphExecutor (canonical runtime)"
                ]
            }
            
        finally:
            db.close()


class MultiAgentDebateNode(AgentAwareNode):
    """
    Orchestrate a debate between multiple agents.
    
    This node runs multiple agents in sequence, with each agent seeing
    the responses of previous agents. Useful for multi-perspective analysis,
    consensus building, or adversarial review.
    
    Config:
        agent_ids: List of agent IDs to participate in debate
        initial_prompt: The question/topic to debate
        rounds: Number of debate rounds (default: 1)
        output_key: Key to store debate results (default: "debate_results")
        include_synthesis: Whether to synthesize a final answer (default: true)
        synthesis_agent_id: Agent to use for synthesis (uses first agent if not specified)
    
    Output State:
        <output_key>: Dict with debate structure
            rounds: List of rounds, each with agent responses
            synthesis: Final synthesized answer (if enabled)
        debate_metadata: Execution metadata
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "multi_agent_debate", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Import here to avoid circular dependencies
        from modules.database import SessionLocal
        from modules.models import Agent, Conversation, Message, User
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.providers.llm_priority import LLMPriority
        import uuid
        
        # Get configuration
        agent_ids = self._get_config_value("agent_ids", required=True)
        if not isinstance(agent_ids, list) or len(agent_ids) < 2:
            raise NodeExecutionError(
                self.node_id,
                "agent_ids must be a list with at least 2 agent IDs"
            )
        
        initial_prompt = self._get_config_value("initial_prompt", required=True)
        initial_prompt = self._interpolate(initial_prompt, state)
        
        rounds = self._get_config_value("rounds", default=1)
        output_key = self._get_config_value("output_key", default="debate_results")
        include_synthesis = self._get_config_value("include_synthesis", default=True)
        synthesis_agent_id = self._get_config_value("synthesis_agent_id", default=agent_ids[0])
        
        # Get agents from database
        db = SessionLocal()
        try:
            agents = db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
            if len(agents) != len(agent_ids):
                raise NodeExecutionError(
                    self.node_id,
                    f"Could not find all specified agents. Found {len(agents)}, expected {len(agent_ids)}"
                )
            
            ecosystem_id = state.get("ecosystem_id")
            if not ecosystem_id:
                raise NodeExecutionError(
                    self.node_id,
                    "ecosystem_id not found in workflow state"
                )

            ctx = _get_workflow_ctx(state)
            try:
                system_user = get_system_user_or_raise(db)
            except RuntimeError as e:
                raise NodeExecutionError(self.node_id, str(e))

            agent_map = {a.id: a for a in agents}
            executor = ConversationGraphExecutor(db)
            
            # Run debate rounds
            start_time = datetime.now(timezone.utc)
            debate_rounds = []
            
            for round_num in range(rounds):
                round_responses = []
                
                for agent_id in agent_ids:
                    agent = agent_map[agent_id]
                    
                    # Build context from previous responses
                    if round_num == 0 and not round_responses:
                        # First agent in first round
                        message = initial_prompt
                    else:
                        # Include context from previous responses
                        context = self._build_debate_context(
                            initial_prompt,
                            debate_rounds,
                            round_responses,
                            agent.name
                        )
                        message = context

                    # Execute canonical runtime for this agent's turn (isolated conversation per response)
                    conversation = Conversation(
                        title=f"Workflow debate: {agent.name}",
                        agent_id=agent.id,
                        ecosystem_id=int(ecosystem_id),
                        conversation_type="user-agent",
                        langgraph_thread_id=str(uuid.uuid4()),
                        participants=[{"id": agent.id, "type": "agent", "role": "agent"}],
                        conversation_metadata={
                            "source": "workflow_multi_agent_debate_node",
                            "workflow_id": ctx.get("workflow_id"),
                            "workflow_execution_id": ctx.get("execution_id"),
                            "node_id": self.node_id,
                            "round": round_num + 1,
                            "agent_id": agent.id,
                        },
                    )
                    db.add(conversation)
                    db.commit()
                    db.refresh(conversation)

                    system_message = Message(
                        conversation_id=conversation.id,
                        sender="system",
                        sender_type="system",
                        content=message,
                        role="system",
                        message_metadata={
                            "workflow_id": ctx.get("workflow_id"),
                            "workflow_execution_id": ctx.get("execution_id"),
                            "node_id": self.node_id,
                            "round": round_num + 1,
                            "message_type": "workflow_debate_prompt",
                            "initiator": "workflow",
                        },
                    )
                    db.add(system_message)
                    # message_count is maintained by the after_insert listener
                    # on commit; don't hand-increment — the separate second
                    # commit made this a guaranteed double-count.
                    db.commit()

                    async for _chunk in executor.execute_turn(
                        conversation=conversation,
                        user_message=message,
                        user=system_user,
                        metadata={
                            "workflow_id": ctx.get("workflow_id"),
                            "workflow_execution_id": ctx.get("execution_id"),
                            "node_id": self.node_id,
                            "round": round_num + 1,
                            "message_type": "workflow_debate_prompt",
                        },
                        priority=LLMPriority.NORMAL,
                        persist_user_message=False,
                        source_user_message_id=system_message.id,
                    ):
                        pass

                    agent_response = (
                        db.query(Message)
                        .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
                        .order_by(Message.created_at.desc())
                        .first()
                    )
                    response_content = agent_response.content if agent_response else ""
                    
                    round_responses.append({
                        "agent_id": agent_id,
                        "agent_name": agent.name,
                        "response": response_content,
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    })
                
                debate_rounds.append({
                    "round": round_num + 1,
                    "responses": round_responses
                })
            
            # Synthesize final answer if requested
            synthesis = None
            if include_synthesis:
                synthesis_agent = agent_map[synthesis_agent_id]
                synthesis_prompt = self._build_synthesis_prompt(initial_prompt, debate_rounds)

                conversation = Conversation(
                    title=f"Workflow debate synthesis: {synthesis_agent.name}",
                    agent_id=synthesis_agent.id,
                    ecosystem_id=int(ecosystem_id),
                    conversation_type="user-agent",
                    langgraph_thread_id=str(uuid.uuid4()),
                    participants=[{"id": synthesis_agent.id, "type": "agent", "role": "agent"}],
                    conversation_metadata={
                        "source": "workflow_multi_agent_debate_synthesis",
                        "workflow_id": ctx.get("workflow_id"),
                        "workflow_execution_id": ctx.get("execution_id"),
                        "node_id": self.node_id,
                        "agent_id": synthesis_agent.id,
                    },
                )
                db.add(conversation)
                db.commit()
                db.refresh(conversation)

                system_message = Message(
                    conversation_id=conversation.id,
                    sender="system",
                    sender_type="system",
                    content=synthesis_prompt,
                    role="system",
                    message_metadata={
                        "workflow_id": ctx.get("workflow_id"),
                        "workflow_execution_id": ctx.get("execution_id"),
                        "node_id": self.node_id,
                        "message_type": "workflow_debate_synthesis_prompt",
                        "initiator": "workflow",
                    },
                )
                db.add(system_message)
                # message_count is maintained by the after_insert listener on
                # commit; don't hand-increment — the separate second commit
                # made this a guaranteed double-count.
                db.commit()

                async for _chunk in executor.execute_turn(
                    conversation=conversation,
                    user_message=synthesis_prompt,
                    user=system_user,
                    metadata={
                        "workflow_id": ctx.get("workflow_id"),
                        "workflow_execution_id": ctx.get("execution_id"),
                        "node_id": self.node_id,
                        "message_type": "workflow_debate_synthesis_prompt",
                    },
                    priority=LLMPriority.NORMAL,
                    persist_user_message=False,
                    source_user_message_id=system_message.id,
                ):
                    pass

                synthesis_msg = (
                    db.query(Message)
                    .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
                    .order_by(Message.created_at.desc())
                    .first()
                )
                synthesis = synthesis_msg.content if synthesis_msg else None
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # Build result
            result_data = {
                output_key: {
                    "initial_prompt": initial_prompt,
                    "rounds": debate_rounds,
                    "synthesis": synthesis
                },
                "debate_metadata": {
                    "agent_count": len(agent_ids),
                    "rounds": rounds,
                    "execution_time_ms": duration_ms,
                    "total_responses": len(agent_ids) * rounds,
                    "used_prompt_assembly": True
                }
            }
            
            return {
                "state": result_data,
                "logs": [
                    f"Debate completed: {len(agent_ids)} agents, {rounds} rounds, {duration_ms}ms",
                    "All agents executed via ConversationGraphExecutor (canonical runtime)"
                ]
            }
            
        finally:
            db.close()
    
    def _build_debate_context(
        self,
        initial_prompt: str,
        previous_rounds: List[Dict],
        current_round: List[Dict],
        agent_name: str
    ) -> str:
        """Build context message for an agent in the debate"""
        context = f"Initial Question: {initial_prompt}\n\n"
        
        # Add previous rounds
        for round_data in previous_rounds:
            context += f"=== Round {round_data['round']} ===\n"
            for response in round_data["responses"]:
                context += f"{response['agent_name']}: {response['response']}\n\n"
        
        # Add current round responses so far
        if current_round:
            context += "=== Current Round ===\n"
            for response in current_round:
                context += f"{response['agent_name']}: {response['response']}\n\n"
        
        context += f"Now it's your turn, {agent_name}. Provide your perspective on the question, "
        context += "taking into account what others have said. Be constructive and add new insights."
        
        return context
    
    def _build_synthesis_prompt(self, initial_prompt: str, debate_rounds: List[Dict]) -> str:
        """Build prompt for synthesizing the debate into a final answer"""
        synthesis = f"Question: {initial_prompt}\n\n"
        synthesis += "Multiple experts have provided their perspectives. Here's the debate:\n\n"
        
        for round_data in debate_rounds:
            synthesis += f"=== Round {round_data['round']} ===\n"
            for response in round_data["responses"]:
                synthesis += f"{response['agent_name']}: {response['response']}\n\n"
        
        synthesis += "\nBased on all these perspectives, provide a comprehensive, synthesized answer "
        synthesis += "to the original question. Identify areas of agreement, acknowledge different "
        synthesis += "viewpoints, and provide a balanced conclusion."
        
        return synthesis
