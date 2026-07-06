"""
Multi-Agent Conversation Nodes for LangGraph Workflows

These nodes enable multi-agent conversation patterns in workflows:
- OrchestratorNode: Coordinates agent turns using system orchestrator
- ParticipantNode: Individual agent in multi-party conversation
- JudgeNode: Evaluates and resolves conflicts
- NetworkRouterNode: Peer-to-peer agent routing

All nodes use configuration-driven behavior and system agents from ecosystem 1.
"""

import logging
from typing import Dict, Any, Optional, Literal
from datetime import datetime, timezone
from langgraph.types import Command
from langgraph.graph import END

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError
from modules.workflows.state import WorkflowState
from modules.workflows.state_size import MAX_WORKFLOW_MESSAGES
from modules.conversations.agent_discovery import AgentDiscoveryService
from modules.conversations.config_loader import load_conversation_pattern
from modules.conversations.persona_audit import normalize_leading_speaker_label
from modules.models import Conversation, Message
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def _get_system_user(db):
    """System user is required for canonical ConversationGraphExecutor execution."""
    from modules.constants import get_system_user

    return get_system_user(db)


class ProviderUnavailableError(Exception):
    """Raised when LLM provider is unavailable (circuit breaker open)."""
    pass


class OutputValidationError(Exception):
    """Raised when agent output fails validation."""
    pass


def validate_agent_output(
    output: str,
    agent_id: int,
    validation_config: Optional[Dict[str, Any]] = None,
) -> tuple:
    """
    Validate agent output before passing to next agent.

    Args:
        output: The agent's response text
        agent_id: ID of the agent that produced the output
        validation_config: Validation configuration dict with:
            - mode: "none" | "length" | "blocklist" | "all"
            - max_length: Maximum output length (default: 50000)
            - min_length: Minimum output length (default: 0)
            - patterns: List of regex patterns to block (PII, secrets)
            - fail_action: "truncate" | "reject" | "warn"

    Returns:
        Tuple of (is_valid, sanitized_output, warnings)
    """
    import re

    if not validation_config:
        return True, output, []

    mode = validation_config.get("mode", "none")
    if mode == "none":
        return True, output, []

    warnings = []
    sanitized = output
    is_valid = True

    # Length validation
    if mode in ("length", "all"):
        max_length = validation_config.get("max_length", 50000)
        min_length = validation_config.get("min_length", 0)

        if len(output) > max_length:
            warnings.append(f"Output from agent {agent_id} exceeds max length ({len(output)} > {max_length})")
            fail_action = validation_config.get("fail_action", "truncate")
            if fail_action == "truncate":
                sanitized = output[:max_length]
                logger.warning(f"Truncated output from agent {agent_id} to {max_length} chars")
            elif fail_action == "reject":
                is_valid = False
            # "warn" just logs

        if len(output) < min_length:
            warnings.append(f"Output from agent {agent_id} below min length ({len(output)} < {min_length})")
            # Short outputs usually just get a warning

    # Blocklist validation
    if mode in ("blocklist", "all"):
        patterns = validation_config.get("patterns", [])
        # Default PII/secret patterns if none provided
        if not patterns and mode == "all":
            patterns = [
                r"password\s*[:=]\s*['\"]?\S+",
                r"api[_-]?key\s*[:=]\s*['\"]?\S+",
                r"secret\s*[:=]\s*['\"]?\S+",
                r"token\s*[:=]\s*['\"]?\S+",
                r"sk-[a-zA-Z0-9]{20,}",  # OpenAI keys
                r"[a-zA-Z0-9]{32}",  # Generic API keys (32+ char strings)
            ]

        for pattern in patterns:
            try:
                if re.search(pattern, output, re.IGNORECASE):
                    warnings.append(f"Output from agent {agent_id} contains blocked pattern")
                    fail_action = validation_config.get("fail_action", "warn")
                    if fail_action == "reject":
                        is_valid = False
                        break
                    elif fail_action == "redact":
                        sanitized = re.sub(pattern, "[REDACTED]", sanitized, flags=re.IGNORECASE)
            except re.error as e:
                logger.warning(f"Invalid regex pattern '{pattern}': {e}")

    return is_valid, sanitized, warnings


async def _run_canonical_agent_turn(
    *,
    db,
    agent_id: int,
    ecosystem_id: int,
    prompt_override: Optional[str],
    user_message: str,
    disable_tools: bool,
    metadata: Optional[Dict[str, Any]] = None,
    persist_conversation: bool = True,
) -> str:
    """
    Run a single agent turn through the canonical ConversationGraphExecutor runtime.

    This is used by workflow orchestration nodes to avoid the legacy UnifiedAgent stream.

    Args:
        persist_conversation: When ``True`` (default, backwards-compat), the inner
            Conversation + system Message + assistant Message rows persist after
            the call returns — useful when the caller wants the turn to appear
            as a standalone conversation an operator can read.

            When ``False``, the inner conversation + messages are cleaned up
            after the LLM response is captured. Cost-attribution rows
            (``unified_cost_records``, ``provider_call_attempts``) are re-
            anchored to ``metadata["workflow_conversation_id"]`` first when that
            key is set, so the audit story still rolls up under the parent
            workflow conversation. Use this from workflow orchestration nodes
            whose "thinking turn" is logically ephemeral — the orchestrator's
            decision is consumed by the workflow state, not by an operator
            reading a conversation list later. Closes the orphan-conversation
            spam pattern (~33 dead rows/hour observed during multi-agent
            workflow seeding).

    Raises ProviderUnavailableError if the agent's LLM provider is unhealthy
    (e.g., circuit breaker open due to budget exhaustion).
    """
    import uuid
    from datetime import datetime

    from modules.models import Conversation, Message, Agent, Ecosystem
    from modules.conversations.graph_executor import ConversationGraphExecutor
    from modules.providers.llm_priority import LLMPriority
    from modules.services.provider_health_service import ProviderHealthService

    # PRE-FLIGHT CHECK: Verify LLM provider is healthy before creating conversation
    # This prevents creating empty conversations when LLM is known to be unavailable
    # NOTE: The agent.provider field is often a voice provider (e.g., elevenlabs)
    # The actual LLM provider comes from ecosystem.settings.model_config.text_generation
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent:
        # Get the effective LLM provider from ecosystem settings
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        llm_provider = None
        llm_model = None

        if ecosystem and ecosystem.settings:
            model_config = ecosystem.settings.get("model_config", {})
            text_gen = model_config.get("text_generation", {})
            # text_generation is polymorphic: flat {provider,model} OR cascade
            # {primary,fallbacks}. A raw .get("provider") returns None on the
            # cascade shape (the platform steady state), silently skipping this
            # circuit-breaker pre-check. Normalize both shapes.
            from modules.services.entity_management.agent_service import resolve_text_generation_provider_model
            llm_provider, llm_model = resolve_text_generation_provider_model(text_gen)

        if llm_provider:
            health_service = ProviderHealthService(db)

            # Check multiple circuit breaker scopes to catch provider outages
            # A provider might be globally down (e.g., budget exhausted) even if
            # this specific ecosystem hasn't hit the error yet
            checks_to_perform = [
                (ecosystem_id, llm_model, f"ecosystem {ecosystem_id}"),  # Ecosystem + model specific
                (None, llm_model, "global model"),  # Global provider + model
                (None, None, "global provider"),  # Global provider (any model)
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
                        f"Skipping agent turn for {agent_id}: LLM provider {llm_provider}/{llm_model} "
                        f"circuit breaker OPEN ({error_type}) at {scope} scope"
                    )
                    raise ProviderUnavailableError(
                        f"LLM provider {llm_provider} is unavailable: {error_type}. "
                        f"Circuit breaker opened at {circuit_info.opened_at}"
                    )

    system_user = _get_system_user(db)

    conversation_metadata: Dict[str, Any] = {
        "source": "workflow_multi_agent_node",
        "agent_id": agent_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if metadata:
        conversation_metadata.update(metadata)
    if prompt_override:
        conversation_metadata["improved_prompt"] = prompt_override

    conversation = Conversation(
        title="Workflow multi-agent node execution",
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        conversation_type="user-agent",
        langgraph_thread_id=str(uuid.uuid4()),
        participants=[{"id": agent_id, "type": "agent", "role": "agent"}],
        created_by_user_id=None,
        conversation_metadata=conversation_metadata,
        conversation_rules={"disable_tools": bool(disable_tools)} if disable_tools else None,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)

    system_message = Message(
        conversation_id=conversation.id,
        sender="system",
        sender_type="system",
        content=user_message,
        role="system",
        message_metadata={
            **(metadata or {}),
            "message_type": "workflow_multi_agent_node",
            "initiator": "workflow",
            "expected_format": "text",
        },
    )
    db.add(system_message)
    # message_count is maintained by the after_insert listener on commit;
    # don't hand-increment — the separate second commit made this a guaranteed
    # double-count (listener sets the real count, then this added one more).
    db.commit()

    executor = ConversationGraphExecutor(db)
    async for _chunk in executor.execute_turn(
        conversation=conversation,
        user_message=user_message,
        user=system_user,
        metadata=metadata or {},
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
    response_text = agent_response.content if agent_response else ""

    if not persist_conversation:
        # Re-anchor cost-attribution rows to the outer workflow
        # conversation so the audit trail still rolls up correctly
        # under the parent. Without this, deleting the inner conv
        # would SET NULL on these rows' conversation_id (per the
        # schema's ON DELETE rules), which makes per-conversation
        # cost views miss the orchestrator's spend.
        outer_conv_id = (metadata or {}).get("workflow_conversation_id")
        if outer_conv_id:
            try:
                from modules.models import UnifiedCostRecord, ProviderCallAttempt
                outer_id = int(outer_conv_id)
                inner_id = conversation.id
                db.query(UnifiedCostRecord).filter(
                    UnifiedCostRecord.conversation_id == inner_id
                ).update(
                    {"conversation_id": outer_id},
                    synchronize_session=False,
                )
                db.query(ProviderCallAttempt).filter(
                    ProviderCallAttempt.conversation_id == inner_id
                ).update(
                    {"conversation_id": outer_id},
                    synchronize_session=False,
                )
            except Exception as exc:  # noqa: BLE001
                # Re-attribution is best-effort. If a model isn't
                # importable in this env (test fakes, etc.) or the
                # update fails, fall through — cost rows will end up
                # with NULL conversation_id after the delete below,
                # which is still attributed to agent_id + ecosystem_id
                # via the surrounding columns.
                logger.warning(
                    "_run_canonical_agent_turn: cost re-attribution to "
                    "outer conversation %s failed (%s); rows will land "
                    "with conversation_id=NULL after cleanup",
                    outer_conv_id, exc,
                )

        # Tear down the inner conversation + its messages. Cascade
        # delete on messages.conversation_id handles the system +
        # assistant message rows automatically (per the FK
        # definition).
        try:
            db.query(Message).filter(
                Message.conversation_id == conversation.id
            ).delete(synchronize_session=False)
            db.query(Conversation).filter(
                Conversation.id == conversation.id
            ).delete(synchronize_session=False)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning(
                "_run_canonical_agent_turn: cleanup of inner "
                "conversation %s failed (%s); the orphan row will "
                "linger but the response is still returned",
                conversation.id, exc,
            )

    return response_text


class OrchestratorNode(WorkflowNode):
    """
    Orchestrator node that coordinates multi-agent conversations.

    Uses system orchestrator agent from ecosystem 1 with dynamic prompts.
    Routes messages between participant agents based on orchestrator's decisions.

    Supports two routing patterns:
    1. Traditional (default): Returns state updates, uses conditional edges for routing
    2. Command API (opt-in): Returns Command objects for explicit routing

    Config:
        conversation_type: Pattern type (e.g., "supervised_group")
        mode: Orchestration mode ("supervised", "network", "broadcast")
        system_agent_slug: Slug of system agent (default from pattern config)
        prompt_key: Key for orchestration prompt (default from pattern config)
        max_iterations: Maximum turns (default from pattern config)
        use_command_routing: Enable Command API routing (default: False)
        participant_node_id: Node ID to route to when continuing (required if use_command_routing)

    Output State:
        routing_decision: Orchestrator's routing decision
        next_agent_id: ID of agent to route to
        is_complete: Whether conversation is complete

    Command Routing (when enabled):
        - Routes to participant_node_id when continuing conversation
        - Routes to END when conversation is complete
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "multi_agent_orchestrator", config, label)
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Execute orchestrator logic and determine routing."""
        
        from modules.database import SessionLocal
        
        db = SessionLocal()
        
        try:
            # Get configuration
            conversation_type = self._get_config_value("conversation_type", required=True)
            ecosystem_id = state.ecosystem_id  # Direct attribute access
            
            if not ecosystem_id:
                raise NodeExecutionError(
                    self.node_id,
                    "ecosystem_id not found in workflow state"
                )
            
            # Get conversation context from dynamic state
            conversation_id = state.state.get("conversation_id")
            messages = state.state.get("messages", [])
            participants = state.state.get("participants", [])
            if not isinstance(participants, list):
                participants = []

            # Fallback: if only participant_agent_ids are provided, synthesize minimal participant records.
            if not participants:
                ids = state.state.get("participant_agent_ids", [])
                if isinstance(ids, list):
                    synthesized = []
                    for v in ids:
                        try:
                            synthesized.append({"id": int(v), "type": "agent"})
                        except Exception:
                            continue
                    participants = synthesized
            
            # Load cascading config for group conversations
            from modules.cascading_config import CascadingConfigManager
            from modules.conversations.prompt_resolver import OrchestrationPromptResolver
            
            ecosystem_settings = CascadingConfigManager().get_all_settings_for_ecosystem(ecosystem_id)
            group_conv_config = ecosystem_settings.get("group_conversations", {})
            pattern_config = load_conversation_pattern(conversation_type)
            
            # Build conversation context for prompt.
            # `conversation_context` (inner dict key) is the orchestrator
            # prompt-template variable; its value comes from the
            # `multi_agent_context` state key (renamed from the original
            # `conversation_context` state key to avoid collision with the
            # prompt section of the same name).
            conversation_context = {
                "conversation_type": conversation_type,
                "conversation_objective": state.state.get("conversation_objective", "Collaborate on task"),
                "conversation_context": state.state.get(
                    "multi_agent_context",
                    state.state.get("conversation_context", ""),  # legacy fallback
                ),
                "participant_list": self._format_participant_list(participants, db),
                "current_task": state.state.get("current_task", ""),
                "conversation_history": self._format_conversation_history(messages),
                "routing_guidelines": state.state.get("routing_guidelines", ""),
            }
            
            # Resolve orchestrator agent slug (pattern default + ecosystem override)
            orchestration_config = pattern_config.get("orchestration", {}) or {}
            system_agent_slug = orchestration_config.get("system_agent")

            ecosystem_override = CascadingConfigManager().get_setting(
                ecosystem_id,
                "system_agents.orchestrator",
            )
            if isinstance(ecosystem_override, dict) and ecosystem_override.get("agent_slug"):
                system_agent_slug = ecosystem_override.get("agent_slug")

            if not system_agent_slug:
                raise NodeExecutionError(self.node_id, "No orchestrator system_agent slug configured for this conversation_type")

            # Load orchestrator agent from ecosystem 1 (system)
            from modules.models import Agent
            orchestrator_agent = (
                db.query(Agent)
                .filter(Agent.slug == system_agent_slug, Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID, Agent.is_platform_agent == True, Agent.enabled == True)
                .first()
            )
            if not orchestrator_agent:
                raise NodeExecutionError(self.node_id, f"System orchestrator agent '{system_agent_slug}' not found in ecosystem 1")

            # Resolve dynamic orchestrator prompt.
            # Different patterns use different keys; support common variants.
            prompts_cfg = (pattern_config.get("prompts") or {}) if isinstance(pattern_config, dict) else {}
            prompt_key = (
                prompts_cfg.get("orchestrator_system_prompt_key")
                or prompts_cfg.get("supervisor_system_prompt_key")
                or prompts_cfg.get("orchestrator_guidance_key")     # network_group
                or prompts_cfg.get("routing_decision_key")          # network_group
                or prompts_cfg.get("moderator_system_prompt_key")   # mixed_group
            )
            if not prompt_key:
                raise NodeExecutionError(self.node_id, f"Conversation pattern '{conversation_type}' missing orchestrator prompt key")

            prompt_resolver = OrchestrationPromptResolver(ecosystem_id)
            resolved_instructions = prompt_resolver.resolve_prompt(prompt_key, conversation_context)
            
            # Invoke orchestrator
            start_time = datetime.now(timezone.utc)
            # Filter out None messages, structure mismatches, AND empties.
            # Empty content is the failure mode that produced the "What's
            # the objective, Eric?" stub-conversation spam: with no real
            # input the orchestrator generates a confused "tell me what
            # you need" response that no caller is listening for. Guard
            # before the LLM call rather than at the post-processing
            # layer so we don't burn tokens to discover the input was
            # bad.
            valid_messages = [
                m for m in messages[-5:]
                if m and isinstance(m, dict) and (m.get("content") or "").strip()
            ]
            if not valid_messages:
                logger.warning(
                    "[%s] OrchestratorNode invoked with no message content; "
                    "returning no-op routing decision to avoid an empty-input "
                    "LLM call. conversation_id=%s participants=%s",
                    self.node_id, conversation_id,
                    [p.get("id") for p in participants if isinstance(p, dict)],
                )
                return {
                    "routing_decision": None,
                    "next_agent_id": None,
                    "is_complete": False,
                    "no_op_reason": "empty_input",
                }

            input_text = "\n".join([f"{m.get('role', 'user')}: {m.get('content', '')}" for m in valid_messages])

            try:
                result = await _run_canonical_agent_turn(
                    db=db,
                    agent_id=orchestrator_agent.id,
                    ecosystem_id=ADMIN_ECOSYSTEM_ID,
                    prompt_override=resolved_instructions,
                    user_message=input_text,
                    disable_tools=True,
                    metadata={
                        "node_id": self.node_id,
                        "conversation_type": conversation_type,
                        "workflow_conversation_id": conversation_id,
                    },
                    # Orchestrator's "thinking turn" is ephemeral — its
                    # output is consumed by the workflow state, not by
                    # an operator reading a conversation list later.
                    # The cleanup re-anchors cost records to the outer
                    # workflow_conversation_id before deleting the row.
                    persist_conversation=False,
                )
            except ProviderUnavailableError as e:
                # Provider circuit breaker is open - skip gracefully
                logger.warning(f"[{self.node_id}] Orchestrator skipped: {e}")
                return {
                    "state": {
                        "is_complete": True,
                        "routing_decision": {"action": "COMPLETE", "reason": f"Provider unavailable: {e}"},
                        "provider_unavailable": True,
                    },
                    "logs": [f"Orchestrator skipped: provider unavailable"],
                }

            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # Parse routing decision from orchestrator response
            routing_decision = self._parse_routing_decision(result, participants, db)
            
            # Check completion
            is_complete = (
                routing_decision.get("action") == "COMPLETE" or
                state.state.get("iteration_count", 0) >= self._get_config_value("max_iterations", default=20)
            )
            
            # Save orchestrator message to conversation
            if conversation_id:
                self._save_message(
                    conversation_id=conversation_id,
                    content=result,
                    sender_type="agent",
                    sender_id=orchestrator_agent.id,
                    routing_decision=routing_decision,
                    db=db
                )

            # Append to in-flight workflow message history so subsequent nodes see context.
            # Cap at MAX_WORKFLOW_MESSAGES so the shared ``messages`` channel
            # doesn't grow unboundedly across iterations — every consumer in
            # this module reads ``messages[-5:]`` or ``messages[-10:]``, so
            # the tail beyond the cap is pure persistence bloat.
            prev_msgs = state.state.get("messages", [])
            if not isinstance(prev_msgs, list):
                prev_msgs = []
            updated_msgs = (prev_msgs + [
                {
                    "role": "assistant",
                    "content": result,
                    "sender": "agent",
                    "sender_type": "agent",
                    "sender_id": orchestrator_agent.id,
                    "metadata": {
                        "node_id": self.node_id,
                        "orchestrator": True,
                        "routing_decision": routing_decision,
                    },
                }
            ])[-MAX_WORKFLOW_MESSAGES:]

            prev_iter = state.state.get("iteration_count", 0)
            try:
                prev_iter_int = int(prev_iter)
            except Exception:
                prev_iter_int = 0

            # Build state update payload
            state_update = {
                "routing_decision": routing_decision,
                "next_agent_id": routing_decision.get("agent_id"),
                "is_complete": is_complete,
                "iteration_count": prev_iter_int + 1,
                "last_orchestrator_message": result,
                "messages": updated_msgs,
            }
            logs = [
                f"Orchestrator routed to: {routing_decision.get('agent_id', 'COMPLETE')}",
                f"Orchestrator response time: {duration_ms}ms"
            ]

            # Check if Command-based routing is configured (modern LangGraph pattern)
            participant_node_id = self._get_config_value("participant_node_id")
            use_command_routing = self._get_config_value("use_command_routing", default=False)

            if use_command_routing and participant_node_id:
                # Use Command API for explicit routing (LangGraph v0.6+ pattern)
                # This eliminates the need for conditional edge router functions
                if is_complete:
                    logger.info(f"[{self.node_id}] Command routing: conversation complete -> END")
                    return Command(
                        goto=END,
                        update={
                            "state": state_update,
                            "logs": logs,
                        }
                    )
                else:
                    logger.info(f"[{self.node_id}] Command routing: -> {participant_node_id}")
                    return Command(
                        goto=participant_node_id,
                        update={
                            "state": state_update,
                            "logs": logs,
                        }
                    )

            # Traditional dict return (backward compatible with conditional edges)
            return {
                "state": state_update,
                "logs": logs,
            }

        finally:
            db.close()
    
    def _format_participant_list(self, participants: list, db) -> str:
        """Format participant list for prompts."""
        from modules.models import Agent, User
        
        formatted = []
        for p in participants:
            if p["type"] == "agent":
                agent = db.query(Agent).get(p["id"])
                if agent:
                    formatted.append(f"- {agent.name}: {agent.persona} (Agent)")
            elif p["type"] == "user":
                user = db.query(User).get(p["id"])
                if user:
                    formatted.append(f"- {user.email} (Human)")
        
        return "\n".join(formatted)
    
    def _format_specialist_list(self, participants: list, db) -> str:
        """Format specialist agent list for prompts."""
        from modules.models import Agent
        
        specialists = []
        for p in participants:
            if p["type"] == "agent":
                agent = db.query(Agent).get(p["id"])
                if agent:
                    caps = ", ".join(agent.capabilities or ["general"])
                    specialists.append(f"- {agent.name} ({caps})")
        
        return "\n".join(specialists)
    
    def _format_conversation_history(self, messages: list) -> str:
        """Format conversation history for prompts."""
        if not messages:
            return "(No previous messages)"
        
        # Take last N messages, filter out None/invalid
        recent_messages = [m for m in messages[-10:] if m and isinstance(m, dict)]
        
        if not recent_messages:
            return "(No valid messages)"
        
        formatted = []
        for msg in recent_messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            sender = msg.get("sender", "unknown")
            
            formatted.append(f"{role} ({sender}): {content}")
        
        return "\n".join(formatted)
    
    def _parse_routing_decision(self, response: str, participants: list, db) -> Dict[str, Any]:
        """
        Parse orchestrator's routing decision from response.
        
        Supports formats:
        - AGENT: <id_or_slug>
        - COMPLETE
        - ESCALATE
        """
        import re
        
        response_lines = response.strip().split('\n')
        
        # Look for structured response
        action = None
        reasoning = None
        agent_target = None
        
        for line in response_lines:
            line_stripped = line.strip()
            
            # Check for AGENT: decision
            agent_match = re.match(r'^AGENT:\s*(.+)', line_stripped, re.IGNORECASE)
            if agent_match:
                action = "ROUTE"
                agent_target = agent_match.group(1).strip()
                continue
            
            # Check for COMPLETE
            if re.match(r'^COMPLETE\s*$', line_stripped, re.IGNORECASE):
                action = "COMPLETE"
                continue
            
            # Check for ESCALATE
            if re.match(r'^ESCALATE\s*$', line_stripped, re.IGNORECASE):
                action = "ESCALATE"
                continue
            
            # Check for REASONING
            reasoning_match = re.match(r'^REASONING:\s*(.+)', line_stripped, re.IGNORECASE)
            if reasoning_match:
                reasoning = reasoning_match.group(1).strip()
                continue
        
        # Build routing decision based on parsed action
        if action == "ROUTE" and agent_target:
            # Try to match agent by ID, slug, or name
            matched_agent_id = None

            normalized = agent_target.strip().lower()
            if normalized.startswith("@"):
                normalized = normalized[1:].strip()

            # 1) Match by numeric ID (exact or embedded)
            for p in participants:
                if p.get("type") == "agent" and p.get("id") is not None:
                    pid = str(p["id"])
                    if pid == normalized or pid in normalized:
                        matched_agent_id = p["id"]
                        break

            # 2) Match by slug/name by looking up participant agents
            if not matched_agent_id:
                from modules.models import Agent
                for p in participants:
                    if p.get("type") != "agent" or p.get("id") is None:
                        continue
                    agent = db.query(Agent).get(p["id"])
                    if not agent:
                        continue
                    if normalized in {agent.slug.lower(), agent.name.lower()}:
                        matched_agent_id = agent.id
                        break

            if matched_agent_id:
                return {
                    "action": "ROUTE",
                    "agent_id": matched_agent_id,
                    "reason": reasoning or f"Orchestrator selected agent {matched_agent_id}"
                }
            else:
                logger.warning(f"Could not match agent target: {agent_target}")
        
        elif action == "COMPLETE":
            return {
                "action": "COMPLETE",
                "reason": reasoning or "Orchestrator signaled completion"
            }
        
        elif action == "ESCALATE":
            return {
                "action": "ESCALATE",
                "reason": reasoning or "Orchestrator requested human escalation"
            }
        
        # Fallback: try to detect completion signals in natural language
        response_lower = response.lower()
        if any(signal in response_lower for signal in ["task complete", "conversation complete", "finished", "all done"]):
            return {
                "action": "COMPLETE",
                "reason": "Detected completion signal in response"
            }
        
        # Default: route to first agent if no clear decision
        agent_participants = [p for p in participants if p["type"] == "agent"]
        if agent_participants:
            logger.warning("Could not parse clear routing decision, defaulting to first agent")
            return {
                "action": "ROUTE",
                "agent_id": agent_participants[0]["id"],
                "reason": "Default routing (orchestrator response unclear)"
            }
        
        # No agents available
        return {
            "action": "COMPLETE",
            "reason": "No valid routing found"
        }
    
    def _save_message(
        self,
        conversation_id: int,
        content: str,
        sender_type: str,
        sender_id: int,
        routing_decision: Dict,
        db
    ):
        """Save message to conversation."""
        content_metadata = {}
        if sender_type == "agent" and sender_id:
            try:
                from modules.models import Agent

                agent = db.query(Agent).filter(Agent.id == sender_id).first()
                content, content_metadata = normalize_leading_speaker_label(content, agent)
            except Exception as exc:
                logger.debug("Could not normalize orchestrator speaker label: %s", exc)

        message = Message(
            conversation_id=conversation_id,
            content=content,
            sender=sender_type,
            sender_type=sender_type,
            sender_id=sender_id,
            # IMPORTANT: Set source_agent_id for agent senders to ensure proper attribution
            source_agent_id=sender_id if sender_type == "agent" else None,
            role="assistant",
            routing_decision=routing_decision,
            message_metadata=content_metadata or None,
        )

        db.add(message)
        db.commit()


class ParticipantNode(WorkflowNode):
    """
    Participant agent node in multi-agent conversation.

    Invokes an agent with dynamic participant context from conversation pattern.
    Can operate in supervised or network mode.

    Supports two routing patterns:
    1. Traditional (default): Returns state updates, uses conditional edges for routing
    2. Command API (opt-in): Returns Command objects to route back to orchestrator

    Config:
        agent_id: ID of participant agent (can use {{state.next_agent_id}})
        conversation_type: Pattern type for context resolution
        include_routing: Whether agent decides next speaker (network mode)
        output_key: Key to store response (default: "agent_response")
        use_command_routing: Enable Command API routing (default: False)
        orchestrator_node_id: Node ID to route back to (required if use_command_routing)

    Output State:
        <output_key>: Agent's response
        next_decision: Agent's routing decision (if include_routing=true)
        participant_metadata: Execution metadata

    Command Routing (when enabled):
        - Routes back to orchestrator_node_id after each agent turn
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "multi_agent_participant", config, label)
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Execute participant agent with conversation context."""
        
        from modules.database import SessionLocal
        
        db = SessionLocal()
        
        try:
            # Get configuration
            agent_id_str = self._get_config_value("agent_id", required=True)
            agent_id = int(self._interpolate(str(agent_id_str), state))
            
            conversation_type = self._get_config_value("conversation_type", required=True)
            include_routing = self._get_config_value("include_routing", default=False)
            output_key = self._get_config_value("output_key", default="agent_response")
            
            ecosystem_id = state.ecosystem_id  # Direct attribute access
            if not ecosystem_id:
                raise NodeExecutionError(
                    self.node_id,
                    "ecosystem_id not found in workflow state"
                )
            
            # Build conversation context
            conversation_context = {
                "conversation_type": conversation_type,
                "participant_list": state.state.get("participant_list", ""),
                "conversation_context": state.state.get("conversation_objective", ""),
                "task_context": state.state.get("current_task", "")
            }
            
            # Load participant agent
            from modules.models import Agent
            participant_agent = db.query(Agent).filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,  # noqa: E712
            ).first()
            if not participant_agent:
                raise NodeExecutionError(self.node_id, f"Agent {agent_id} not found or not enabled in ecosystem {ecosystem_id}")

            # Resolve participant context prompt (if configured by conversation pattern)
            from modules.conversations.prompt_resolver import OrchestrationPromptResolver
            pattern_config = load_conversation_pattern(conversation_type)
            prompt_key = (pattern_config.get("prompts") or {}).get("participant_context_key")

            if prompt_key:
                full_context = {
                    **conversation_context,
                    "agent_role": participant_agent.persona,
                    "agent_expertise": ", ".join(participant_agent.capabilities or []),
                    "agent_name": participant_agent.name,
                }
                participant_context = OrchestrationPromptResolver(ecosystem_id).resolve_prompt(prompt_key, full_context)
                full_instructions = f"{participant_agent.instructions or participant_agent.persona or ''}\n\n{participant_context}".strip()
            else:
                full_instructions = (participant_agent.instructions or participant_agent.persona or "").strip()
            
            # Get recent messages from dynamic state
            messages = state.state.get("messages", [])
            # Filter out None/invalid messages
            valid_messages = [m for m in messages[-10:] if m and isinstance(m, dict)]
            recent_messages = "\n".join([
                f"{m.get('role', 'user')}: {m.get('content', '')}"
                for m in valid_messages
            ])
            
            # Invoke agent
            start_time = datetime.now(timezone.utc)

            try:
                response = await _run_canonical_agent_turn(
                    db=db,
                    agent_id=participant_agent.id,
                    ecosystem_id=ecosystem_id,
                    prompt_override=full_instructions or None,
                    user_message=recent_messages,
                    disable_tools=False,
                    metadata={
                        "node_id": self.node_id,
                        "conversation_type": conversation_type,
                        "workflow_conversation_id": state.state.get("conversation_id"),
                        "participant_agent_id": participant_agent.id,
                    },
                    # Participant turn's text is returned to workflow
                    # state + appended to the OUTER multi-agent
                    # conversation; the inner conv is throwaway.
                    persist_conversation=False,
                )
            except ProviderUnavailableError as e:
                # Provider circuit breaker is open - skip gracefully
                logger.warning(f"[{self.node_id}] Participant agent {agent_id} skipped: {e}")
                return {
                    "state": {
                        "agent_response": "",
                        "provider_unavailable": True,
                        "skip_reason": str(e),
                    },
                    "logs": [f"Participant agent {agent_id} skipped: provider unavailable"],
                }

            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

            # =================================================================
            # INTER-AGENT OUTPUT VALIDATION
            # Validate and sanitize output before passing to next agent
            # =================================================================
            output_validation_config = self._get_config_value("output_validation")
            validation_warnings = []
            if output_validation_config:
                is_valid, sanitized_response, validation_warnings = validate_agent_output(
                    output=response,
                    agent_id=agent_id,
                    validation_config=output_validation_config,
                )
                if not is_valid:
                    logger.error(f"[{self.node_id}] Agent {agent_id} output validation failed: {validation_warnings}")
                    raise OutputValidationError(
                        f"Agent {agent_id} output validation failed: {', '.join(validation_warnings)}"
                    )
                response = sanitized_response  # Use sanitized version

            # Parse routing decision if network mode
            next_decision = None
            if include_routing:
                next_decision = self._extract_next_decision(response)

            # Best-effort: resolve next agent id from the decision (used by network-style loops).
            next_agent_id = None
            if include_routing and next_decision:
                next_agent_id = self._resolve_next_agent_id(
                    next_decision,
                    participants=state.state.get("participants", []),
                    participant_agent_ids=state.state.get("participant_agent_ids", []),
                    last_agent_id=agent_id,
                )
            
            # Save message to conversation
            conversation_id = state.state.get("conversation_id")
            if conversation_id:
                self._save_message(
                    conversation_id=conversation_id,
                    content=response,
                    sender_type="agent",
                    sender_id=agent_id,
                    routing_decision={"next": next_decision} if next_decision else None,
                    db=db
                )

            # Append to in-flight workflow message history so subsequent nodes see context.
            # Cap at MAX_WORKFLOW_MESSAGES — see OrchestratorNode for rationale.
            prev_msgs = state.state.get("messages", [])
            if not isinstance(prev_msgs, list):
                prev_msgs = []
            updated_msgs = (prev_msgs + [
                {
                    "role": "assistant",
                    "content": response,
                    "sender": "agent",
                    "sender_type": "agent",
                    "sender_id": agent_id,
                    "metadata": {
                        "node_id": self.node_id,
                        "participant_agent_id": agent_id,
                        "next_decision": next_decision,
                    },
                }
            ])[-MAX_WORKFLOW_MESSAGES:]
            
            # Build result
            result_data = {
                output_key: response,
                "last_participant_id": agent_id,
                "messages": updated_msgs,
            }
            
            if next_decision:
                result_data["next_decision"] = next_decision
            if next_agent_id:
                result_data["next_agent_id"] = next_agent_id
            
            result_data["participant_metadata"] = {
                "agent_id": agent_id,
                "execution_time_ms": duration_ms,
                "response_length": len(response),
                "validation_warnings": validation_warnings if validation_warnings else None,
            }

            logs = [f"Participant agent {agent_id} responded in {duration_ms}ms"]

            # Check if Command-based routing is configured (modern LangGraph pattern)
            orchestrator_node_id = self._get_config_value("orchestrator_node_id")
            use_command_routing = self._get_config_value("use_command_routing", default=False)

            if use_command_routing and orchestrator_node_id:
                # Use Command API to route back to orchestrator
                # This creates an explicit routing loop without conditional edges
                logger.info(f"[{self.node_id}] Command routing: -> {orchestrator_node_id}")
                return Command(
                    goto=orchestrator_node_id,
                    update={
                        "state": result_data,
                        "logs": logs,
                    }
                )

            # Traditional dict return (backward compatible)
            return {
                "state": result_data,
                "logs": logs,
            }

        finally:
            db.close()
    
    def _extract_next_decision(self, response: str) -> Optional[str]:
        """Extract [NEXT: <choice>] from response."""
        
        import re
        match = re.search(r'\[NEXT:\s*([^\]]+)\]', response, re.IGNORECASE)
        
        if match:
            decision = match.group(1).strip()
            return decision
        
        return None

    def _resolve_next_agent_id(
        self,
        decision: str,
        *,
        participants: Any,
        participant_agent_ids: Any,
        last_agent_id: int,
    ) -> Optional[int]:
        """
        Map a model decision string to a concrete next agent id.

        Supported formats (best-effort):
        - Numeric: "12"
        - Slug/name: "summarizer", "Admin Agent"
        - Keywords: "round_robin", "next", "random"
        """
        try:
            d = (decision or "").strip()
            if not d:
                return None

            # 1) direct numeric
            try:
                return int(d)
            except Exception:
                pass

            parts = participants if isinstance(participants, list) else []
            ids = participant_agent_ids if isinstance(participant_agent_ids, list) else []
            ids = [int(x) for x in ids if isinstance(x, (int, str)) and str(x).isdigit()]

            # If ids not provided, derive from participants
            if not ids and parts:
                for p in parts:
                    if isinstance(p, dict) and p.get("type") == "agent" and isinstance(p.get("id"), int):
                        ids.append(int(p["id"]))

            dl = d.lower()
            if dl in ("round_robin", "round-robin", "next", "next_agent", "next-agent"):
                if not ids:
                    return None
                if last_agent_id not in ids:
                    return ids[0]
                idx = ids.index(last_agent_id)
                return ids[(idx + 1) % len(ids)]

            if dl in ("random", "any"):
                if not ids:
                    return None
                for i in ids:
                    if i != last_agent_id:
                        return i
                return ids[0]

            # slug/name match
            for p in parts:
                if not isinstance(p, dict):
                    continue
                pid = p.get("id")
                if not isinstance(pid, int):
                    continue
                if str(p.get("slug", "")).lower() == dl:
                    return pid
                if str(p.get("name", "")).lower() == dl:
                    return pid
        except Exception:
            return None
        return None
    
    def _save_message(
        self,
        conversation_id: int,
        content: str,
        sender_type: str,
        sender_id: int,
        routing_decision: Optional[Dict],
        db
    ):
        """Save participant message to conversation."""
        content_metadata = {}
        if sender_type == "agent" and sender_id:
            try:
                from modules.models import Agent

                agent = db.query(Agent).filter(Agent.id == sender_id).first()
                content, content_metadata = normalize_leading_speaker_label(content, agent)
            except Exception as exc:
                logger.debug("Could not normalize participant speaker label: %s", exc)

        message = Message(
            conversation_id=conversation_id,
            content=content,
            sender=sender_type,
            sender_type=sender_type,
            sender_id=sender_id,
            # IMPORTANT: Set source_agent_id for agent senders to ensure proper attribution
            source_agent_id=sender_id if sender_type == "agent" else None,
            role="assistant",
            routing_decision=routing_decision,
            message_metadata=content_metadata or None,
        )

        db.add(message)
        db.commit()


class JudgeNode(WorkflowNode):
    """
    Judge agent node for evaluating contributions and resolving conflicts.
    
    Uses system judge agent from ecosystem 1 to evaluate agent responses.
    
    Config:
        conversation_type: Pattern type
        evaluation_context: Context for evaluation
        agents_to_evaluate: List of agent IDs to evaluate
        output_key: Key to store judgment (default: "judge_decision")
    
    Output State:
        <output_key>: Judge's decision
        judge_metadata: Evaluation metadata
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "multi_agent_judge", config, label)
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Execute judge evaluation."""
        
        from modules.database import SessionLocal
        
        db = SessionLocal()
        
        try:
            # Get configuration
            conversation_type = self._get_config_value("conversation_type", required=True)
            output_key = self._get_config_value("output_key", default="judge_decision")
            
            ecosystem_id = state.ecosystem_id  # Direct attribute access
            if not ecosystem_id:
                raise NodeExecutionError(
                    self.node_id,
                    "ecosystem_id not found in workflow state"
                )
            
            # Build evaluation context from dynamic state
            # Filter out None/invalid messages
            messages = state.state.get("messages", [])
            valid_messages = [m for m in messages[-5:] if m and isinstance(m, dict)]
            
            evaluation_context = {
                "conversation_type": conversation_type,
                "evaluation_context": state.state.get("evaluation_context", "Evaluate contributions"),
                "agents_evaluated": state.state.get("agents_to_evaluate", []),
                "evaluation_criteria": state.state.get("evaluation_criteria", "Quality and relevance"),
                "conversation_history": "\n".join([
                    f"{m.get('role')}: {m.get('content')}"
                    for m in valid_messages
                ])
            }
            
            pattern_config = load_conversation_pattern(conversation_type)
            orchestration_config = (pattern_config.get("orchestration") or {}) if isinstance(pattern_config, dict) else {}

            if not orchestration_config.get("requires_judge"):
                logger.info("Judge not required for this conversation type; skipping evaluation")
                return {
                    "state": {output_key: {"decision": "NO_JUDGE", "reason": "Judge not required"}},
                    "logs": ["Judge not required"],
                }

            # Resolve judge agent slug (pattern default + ecosystem override)
            judge_slug = orchestration_config.get("judge_agent", "judge_agent")
            from modules.cascading_config import CascadingConfigManager
            ecosystem_override = CascadingConfigManager().get_setting(ecosystem_id, "system_agents.judge")
            if isinstance(ecosystem_override, dict):
                if ecosystem_override.get("enabled", True) is False:
                    logger.info("Judge disabled for this ecosystem; skipping evaluation")
                    return {
                        "state": {output_key: {"decision": "NO_JUDGE", "reason": "Judge disabled"}},
                        "logs": ["Judge disabled"],
                    }
                judge_slug = ecosystem_override.get("agent_slug", judge_slug)

            from modules.models import Agent
            judge_agent = (
                db.query(Agent)
                .filter(Agent.slug == judge_slug, Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID, Agent.is_platform_agent == True, Agent.enabled == True)
                .first()
            )
            if not judge_agent:
                logger.warning("Judge agent '%s' not found in ecosystem 1; skipping evaluation", judge_slug)
                return {
                    "state": {output_key: {"decision": "NO_JUDGE", "reason": "Judge not available"}},
                    "logs": ["Judge agent not available"],
                }

            # Resolve dynamic judge prompt
            from modules.conversations.prompt_resolver import OrchestrationPromptResolver
            resolved_instructions = OrchestrationPromptResolver(ecosystem_id).resolve_prompt(
                "judge_evaluation_prompt",
                evaluation_context,
            )
            
            # Invoke judge
            start_time = datetime.now(timezone.utc)

            try:
                judgment = await _run_canonical_agent_turn(
                    db=db,
                    agent_id=judge_agent.id,
                    ecosystem_id=ADMIN_ECOSYSTEM_ID,
                    prompt_override=resolved_instructions,
                    user_message=evaluation_context["conversation_history"],
                    disable_tools=True,
                    metadata={
                        "node_id": self.node_id,
                        "conversation_type": conversation_type,
                        "workflow_conversation_id": state.state.get("conversation_id"),
                        "judge_agent_id": judge_agent.id,
                    },
                    # Judgment text is captured by the workflow caller;
                    # the inner conversation is throwaway.
                    persist_conversation=False,
                )
            except ProviderUnavailableError as e:
                # Provider circuit breaker is open - skip gracefully
                logger.warning(f"[{self.node_id}] Judge skipped: {e}")
                return {
                    "state": {
                        output_key: {"decision": "NO_JUDGE", "reason": f"Provider unavailable: {e}"},
                        "provider_unavailable": True,
                    },
                    "logs": ["Judge skipped: provider unavailable"],
                }

            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # Parse judgment
            decision = {
                "decision": judgment,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "evaluation_time_ms": duration_ms
            }
            
            return {
                "state": {
                    output_key: decision,
                    "judge_metadata": {
                        "evaluation_time_ms": duration_ms,
                        "judgment_length": len(judgment)
                    }
                },
                "logs": [
                    f"Judge evaluated in {duration_ms}ms"
                ]
            }
            
        finally:
            db.close()


# Node registry for compiler
MULTI_AGENT_NODE_REGISTRY = {
    "multi_agent_orchestrator": {
        "class": OrchestratorNode,
        "category": "multi_agent",
        "description": "Orchestrates multi-agent conversations using system orchestrator agent",
        "config_schema": {
            "conversation_type": {"type": "string", "required": True},
            "mode": {"type": "string", "enum": ["supervised", "network", "broadcast"]},
            "max_iterations": {"type": "integer", "default": 20}
        },
        "uses_system_agent": True,
        "system_agent_slug": "orchestrator"
    },
    "multi_agent_participant": {
        "class": ParticipantNode,
        "category": "multi_agent",
        "description": "Participant agent in multi-party conversation",
        "config_schema": {
            "agent_id": {"type": "integer", "required": True},
            "conversation_type": {"type": "string", "required": True},
            "include_routing": {"type": "boolean", "default": False}
        }
    },
    "multi_agent_judge": {
        "class": JudgeNode,
        "category": "multi_agent",
        "description": "Judge agent for conflict resolution and evaluation",
        "config_schema": {
            "conversation_type": {"type": "string", "required": True},
            "evaluation_context": {"type": "string"}
        },
        "uses_system_agent": True,
        "system_agent_slug": "judge_agent"
    }
}



