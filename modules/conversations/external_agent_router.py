"""
External Agent Router

Routes messages to external agent providers (OpenClaw, ElevenLabs, federation)
via the A2A protocol. Integrates with the graph executor to handle external
agents transparently.

Features:
- Pre-flight health checks before routing to external providers
- Automatic fallback to local LLM execution when provider unavailable
- Audit logging with cost tracking
- Memory context injection for external agents

Usage:
    from modules.conversations.external_agent_router import ExternalAgentRouter

    router = ExternalAgentRouter(db)

    if router.is_external_agent(agent):
        async for chunk in router.execute(agent, message, context):
            yield chunk
    else:
        # Use normal LangGraph execution
        pass
"""

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, ExternalAgentAuditLog, Message

logger = logging.getLogger(__name__)

# External agent provider types that require routing
EXTERNAL_PROVIDERS = {"openclaw", "elevenlabs", "federation", "vertex_ai", "bedrock", "azure_ai"}

# Pull-style external agents call INTO LaborForge via the external tools API
# (/api/external/tools/execute, interaction_mode="mcp_direct") rather than being
# called OUT to over A2A like EXTERNAL_PROVIDERS. They read a conversation's
# messages and author their own replies through the send_conversation_reply
# tool, so a user-facing turn for one of these agents must persist the user
# message and end cleanly WITHOUT running a local LLM (there is no "external"
# provider client — the provider factory rejects it). The bootstrapped
# "Local Coding Agent" (provider="external") that backs Claude Code / Cursor is
# the canonical example.
PULL_EXTERNAL_PROVIDERS = {"external"}

# Maximum messages to include in conversation history for external agents
MAX_HISTORY_MESSAGES = 20


def build_agent_identity_context(
    agent: Agent,
    db: Optional[Session] = None,
) -> str:
    """
    Build comprehensive identity context from LaborForge agent configuration.

    This provides the external agent with its configured identity,
    persona, instructions, capabilities, and ecosystem context from LaborForge.
    The external agent (e.g., OpenClaw) needs this to understand its role
    within the LaborForge platform.

    Args:
        agent: Agent model with identity configuration
        db: Optional database session for loading related data

    Returns:
        Formatted identity context string
    """
    sections = []

    # Agent identity - include ID for cross-system reference
    sections.append("# Your Identity in LaborForge")
    sections.append(f"- Agent ID: {agent.id}")
    sections.append(f"- Name: {agent.name}")
    sections.append(f"- Slug: {agent.slug}")

    # Provider info
    if agent.provider:
        sections.append(f"- Provider: {agent.provider}")
    if agent.model:
        sections.append(f"- Model: {agent.model}")

    # Ecosystem context
    if agent.ecosystem_id:
        ecosystem_info = f"- Ecosystem ID: {agent.ecosystem_id}"
        if agent.ecosystem:
            ecosystem_info = f"- Ecosystem: {agent.ecosystem.name} (ID: {agent.ecosystem_id})"
            if agent.ecosystem.slug:
                ecosystem_info += f", Slug: {agent.ecosystem.slug}"
        sections.append(ecosystem_info)

    # System agent flag
    if agent.is_platform_agent:
        sections.append("- Role: System Agent (platform-wide access)")

    # Persona
    if agent.persona:
        sections.append(f"\n## Persona\n{agent.persona}")

    # Instructions (system prompt equivalent)
    if agent.instructions:
        sections.append(f"\n## Instructions\n{agent.instructions}")

    # Public description if available
    if agent.public_description:
        sections.append(f"\n## Public Description\n{agent.public_description}")

    # Capabilities from agent configuration
    capabilities = agent.capabilities or []
    if capabilities:
        sections.append("\n## Capabilities")
        for cap in capabilities:
            if isinstance(cap, str):
                sections.append(f"- {cap}")
            elif isinstance(cap, dict):
                cap_name = cap.get("name", cap.get("id", str(cap)))
                sections.append(f"- {cap_name}")

    # Tools available to this agent
    tools = agent.tools or []
    if tools:
        sections.append("\n## Available Tools")
        for tool in tools:
            if isinstance(tool, str):
                sections.append(f"- {tool}")
            elif isinstance(tool, dict):
                tool_name = tool.get("name", tool.get("id", str(tool)))
                sections.append(f"- {tool_name}")

    # MCP server access (if db provided)
    if db and agent.id:
        try:
            from modules.models import AgentMCPPermission, MCPServerInstance

            mcp_permissions = (
                db.query(AgentMCPPermission)
                .join(MCPServerInstance)
                .filter(
                    AgentMCPPermission.agent_id == agent.id,
                    AgentMCPPermission.enabled == True,
                )
                .all()
            )

            if mcp_permissions:
                sections.append("\n## MCP Server Access")
                for perm in mcp_permissions:
                    if perm.mcp_instance and perm.mcp_instance.definition:
                        server_name = perm.mcp_instance.definition.display_name
                        level = perm.permission_level or "read"
                        sections.append(f"- {server_name} ({level} access)")
        except Exception as e:
            logger.debug(f"[ExternalAgentRouter] Could not load MCP permissions: {e}")

    # Settings-based configuration hints
    settings = agent.settings or {}
    if settings.get("response_style"):
        sections.append(f"\n## Response Style\n{settings['response_style']}")
    try:
        from modules.agents.voice_profile import format_voice_profile_for_prompt
        voice_contract = format_voice_profile_for_prompt(settings)
        if voice_contract:
            sections.append(f"\n{voice_contract}")
    except Exception as e:
        logger.debug(f"[ExternalAgentRouter] Could not build voice profile context: {e}")

    return "\n".join(sections)


def build_conversation_history(
    db: Session,
    conversation: Conversation,
    max_messages: int = MAX_HISTORY_MESSAGES,
) -> List[Dict[str, str]]:
    """
    Build conversation history for external agent context.

    Args:
        db: Database session
        conversation: Conversation to get history from
        max_messages: Maximum number of messages to include

    Returns:
        List of message dicts in OpenAI format [{"role": "user"|"assistant", "content": "..."}]
    """
    if not conversation:
        return []

    try:
        # Defense-in-depth: explicitly join on Conversation.ecosystem_id so
        # history never leaks from a conversation in a different ecosystem,
        # even if RLS context is not set on this session.
        messages = (
            db.query(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .filter(Message.conversation_id == conversation.id)
            .filter(Conversation.ecosystem_id == conversation.ecosystem_id)
            .filter(Message.role.in_(["user", "assistant"]))
            .order_by(Message.created_at.desc())
            .limit(max_messages)
            .all()
        )

        # Reverse to get chronological order (oldest first)
        messages = list(reversed(messages))

        history = []
        for msg in messages:
            if msg.content:
                history.append({
                    "role": msg.role,
                    "content": msg.content,
                })

        logger.debug(
            f"[ExternalAgentRouter] Built history with {len(history)} messages "
            f"for conversation {conversation.id}"
        )
        return history

    except Exception as e:
        logger.warning(f"[ExternalAgentRouter] Error building conversation history: {e}")
        return []


def build_memory_context_for_external_agent(
    db: Session,
    agent: Agent,
    user_message: str,
    user_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> str:
    """
    Build memory context to send to external agents.

    This gives external agents access to LaborForge memories by including
    relevant memories in the message context.

    Args:
        db: Database session
        agent: External agent
        user_message: Current user message (for semantic search)
        user_id: Optional user ID for user memories
        ecosystem_id: Ecosystem ID for memory namespace

    Returns:
        Formatted memory context string, or empty string if no memories found
    """
    try:
        from modules.conversations.memory_store import get_memory_store

        ecosystem_id = ecosystem_id or agent.ecosystem_id
        if not ecosystem_id:
            return ""

        memory_store = get_memory_store(db, ecosystem_id=ecosystem_id)
        relevant_memories = []
        memory_header = ""

        # For user-initiated conversations, search user memories
        if user_id:
            namespace = (ecosystem_id, "user", user_id, "general")
            relevant_memories = memory_store.search(
                namespace,
                query=user_message or "conversation",
                limit=5,
                cross_category=True,
            )
            memory_header = "## What I Remember About You"
        # For agent-only conversations, search the agent's own memories
        else:
            namespace = (ecosystem_id, "agent", agent.id, "general")
            relevant_memories = memory_store.search(
                namespace,
                query=user_message or "conversation",
                limit=5,
                cross_category=True,
            )
            memory_header = "## Relevant Context From My Memory"

        if not relevant_memories:
            return ""

        # Format memory context
        lines = [memory_header]
        for mem in relevant_memories:
            category = mem.get("category", "general")
            text = mem.get("text", "")
            lines.append(f"- [{category}] {text}")

        # Add instructions for using memories
        lines.append("")
        lines.append(
            "Use these memories naturally in your response when relevant. "
            "You can also save new memories using the save_memory tool if available."
        )

        return "\n".join(lines)

    except Exception as e:
        logger.warning(f"[ExternalAgentRouter] Error building memory context: {e}")
        return ""


class ExternalAgentRouter:
    """
    Routes messages to external agent providers via A2A protocol.

    This router:
    1. Performs pre-flight health checks before routing
    2. Falls back to local LLM execution when provider unavailable
    3. Checks if an agent uses an external provider
    4. Gets the appropriate A2A client/adapter
    5. Translates messages and executes via A2A
    6. Logs all interactions for auditing
    """

    def __init__(self, db: Session, enable_fallback: bool = True):
        """
        Initialize the router.

        Args:
            db: Database session for audit logging
            enable_fallback: Whether to enable fallback to local LLM when provider unavailable
        """
        self.db = db
        self.enable_fallback = enable_fallback
        self._health_check_cache: Dict[str, Tuple[bool, datetime]] = {}
        self._health_check_ttl_seconds = 30

    def is_external_agent(self, agent: Agent) -> bool:
        """
        Check if an agent uses an external provider.

        Args:
            agent: Agent model

        Returns:
            True if agent should be routed to external provider
        """
        # Check provider field
        if agent.provider and agent.provider.lower() in EXTERNAL_PROVIDERS:
            return True

        # Check settings for external_agent_provider
        # Note: Agent model uses 'settings' column, not 'metadata'
        settings = agent.settings or {}
        if settings.get("external_agent_provider", "").lower() in EXTERNAL_PROVIDERS:
            return True

        return False

    def is_pull_external_agent(self, agent: Agent) -> bool:
        """
        Check if an agent is a *pull-style* external agent.

        Pull agents (interaction_mode="mcp_direct", e.g. the Local Coding Agent
        backing Claude Code / Cursor) connect by calling INTO LaborForge through
        the external tools API and author their own replies via
        ``send_conversation_reply``. Unlike :meth:`is_external_agent` providers,
        they are never routed to over A2A and they have no local LLM client — so
        a user-facing turn must skip LLM execution for them and instead just
        deliver the user's message for the agent to pick up out-of-band.

        Detection is two-tier:

        1. ``provider == "external"`` — the canonical shape the bootstrap
           writes. Free (no DB hit), and the common case for fresh rows.
        2. Provider **unset** → consult the ground truth: an enabled
           ``ExternalAgentAccess`` row in ``mcp_direct``/``hybrid`` mode.
           This covers rows bootstrapped before the bootstrap set a provider,
           and rows whose provider was cleared by
           ``heal_misconfigured_agent_providers`` (the self-healing sweep
           nulls any provider that isn't a text-generation LLM; "external"
           was collateral until that task learned to exempt external-agent
           providers — rows healed before that fix stay NULL forever).

        Agents with a real LLM provider short-circuit to False before the DB
        fallback, so normal chat turns never pay the extra query; a NULL
        provider would otherwise be headed for a provider-factory error
        anyway, so the one indexed lookup is effectively free.

        Args:
            agent: Agent model

        Returns:
            True if the agent is a pull-style external agent.
        """
        provider = (agent.provider or "").strip().lower()
        if provider in PULL_EXTERNAL_PROVIDERS:
            return True
        if provider:
            # Has a real provider (LLM or push/A2A) — not a pull agent.
            return False

        # Provider unset: fall back to the registration ground truth.
        try:
            from modules.models import ExternalAgentAccess

            access = (
                self.db.query(ExternalAgentAccess)
                .filter(
                    ExternalAgentAccess.agent_id == agent.id,
                    ExternalAgentAccess.enabled.is_(True),
                    ExternalAgentAccess.interaction_mode.in_(
                        ["mcp_direct", "hybrid"]
                    ),
                )
                .first()
            )
            return access is not None
        except Exception as e:
            logger.warning(
                f"[ExternalAgentRouter] Pull-agent access lookup failed for "
                f"agent {getattr(agent, 'slug', agent.id)}: {e}"
            )
            return False

    def get_provider_name(self, agent: Agent) -> Optional[str]:
        """
        Get the external provider name for an agent.

        Args:
            agent: Agent model

        Returns:
            Provider name or None if not external
        """
        if agent.provider and agent.provider.lower() in EXTERNAL_PROVIDERS:
            return agent.provider.lower()

        # Note: Agent model uses 'settings' column, not 'metadata'
        settings = agent.settings or {}
        ext_provider = settings.get("external_agent_provider", "").lower()
        if ext_provider in EXTERNAL_PROVIDERS:
            return ext_provider

        return None

    async def check_provider_health(self, provider_name: str, force: bool = False) -> Tuple[bool, str]:
        """
        Check if an external provider is healthy and available.

        Uses cached results to avoid excessive health checks.

        Args:
            provider_name: Name of the provider (e.g., "openclaw")
            force: Force fresh health check, bypassing cache

        Returns:
            Tuple of (is_available, status_message)
        """
        # Check cache first
        if not force and provider_name in self._health_check_cache:
            is_healthy, check_time = self._health_check_cache[provider_name]
            age = (datetime.now(timezone.utc) - check_time).total_seconds()
            if age < self._health_check_ttl_seconds:
                status = "healthy" if is_healthy else "unavailable"
                return is_healthy, f"Provider {provider_name} is {status} (cached)"

        # Perform fresh health check based on provider
        if provider_name == "openclaw":
            is_healthy, message = await self._check_openclaw_health()
        else:
            # For other providers, try basic health check via client
            is_healthy, message = await self._check_generic_provider_health(provider_name)

        # Update cache
        self._health_check_cache[provider_name] = (is_healthy, datetime.now(timezone.utc))

        return is_healthy, message

    async def _check_openclaw_health(self) -> Tuple[bool, str]:
        """
        Check OpenClaw-specific health using the health service.

        Returns:
            Tuple of (is_available, status_message)
        """
        try:
            from modules.services.openclaw_health_service import openclaw_health_service

            report = await openclaw_health_service.check_health()

            if report.can_route_messages:
                return True, f"OpenClaw is {report.status.value}"
            else:
                return False, f"OpenClaw unavailable: {report.message}"

        except Exception as e:
            logger.warning(f"[ExternalAgentRouter] OpenClaw health check failed: {e}")
            return False, f"Health check failed: {e}"

    async def _check_generic_provider_health(self, provider_name: str) -> Tuple[bool, str]:
        """
        Check health of a generic external provider via its A2A client.

        Args:
            provider_name: Name of the provider

        Returns:
            Tuple of (is_available, status_message)
        """
        try:
            from modules.providers.external_agents import get_external_agent_client

            client = get_external_agent_client(provider_name)
            if not client:
                return False, f"Provider '{provider_name}' client not available"

            # Try health check if available
            if hasattr(client, "health_check"):
                is_healthy = await client.health_check()
                if is_healthy:
                    return True, f"Provider {provider_name} is healthy"
                else:
                    return False, f"Provider {provider_name} health check failed"

            # No health check available, assume healthy if client exists
            return True, f"Provider {provider_name} client available (no health check)"

        except Exception as e:
            return False, f"Provider health check error: {e}"

    def should_fallback_to_local(self, agent: Agent) -> bool:
        """
        Check if agent should fallback to local LLM execution.

        Fallback is enabled when:
        1. enable_fallback is True (router-level)
        2. Agent settings don't explicitly disable fallback
        3. Agent has a valid provider and model configured for fallback

        Args:
            agent: Agent model

        Returns:
            True if fallback to local LLM is appropriate
        """
        if not self.enable_fallback:
            return False

        # Check settings for explicit fallback preference
        settings = agent.settings or {}
        fallback_enabled = settings.get("external_fallback_enabled", True)

        if not fallback_enabled:
            return False

        # Check if agent has valid fallback configuration
        # Prefer explicit fallback settings, fall back to agent.provider/model
        fallback_provider = settings.get("external_fallback_provider", agent.provider)
        fallback_model = settings.get("external_fallback_model", agent.model)

        if not fallback_provider or not fallback_model:
            logger.warning(
                f"[ExternalAgentRouter] Agent {agent.slug} has no fallback provider/model configured"
            )
            return False

        # Validate that the fallback model looks valid for the provider
        if fallback_provider == "openrouter":
            # OpenRouter models should have format: provider/model (e.g., anthropic/claude-3-5-sonnet)
            if "/" not in fallback_model:
                logger.warning(
                    f"[ExternalAgentRouter] Agent {agent.slug} fallback model '{fallback_model}' "
                    f"may not be valid for OpenRouter (expected format: provider/model)"
                )
                # Still allow fallback, but warn

        return True

    def get_fallback_config(self, agent: Agent) -> Tuple[str, str]:
        """
        Get the fallback provider and model for an agent.

        Args:
            agent: Agent model

        Returns:
            Tuple of (provider, model) for fallback execution
        """
        settings = agent.settings or {}
        provider = settings.get("external_fallback_provider", agent.provider)
        model = settings.get("external_fallback_model", agent.model)
        return provider, model

    async def execute(
        self,
        agent: Agent,
        message: str,
        conversation: Optional[Conversation] = None,
        context: Optional[Dict[str, Any]] = None,
        stream: bool = True,
        include_memory_context: bool = True,
        skip_health_check: bool = False,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Execute an external agent call via A2A.

        Performs pre-flight health check and falls back to local LLM if provider
        is unavailable and fallback is enabled.

        Args:
            agent: Agent model
            message: User message
            conversation: Optional conversation for context
            context: Additional context (user_id, etc.)
            stream: Whether to stream response
            include_memory_context: Whether to include LaborForge memories in the message
            skip_health_check: Skip pre-flight health check (use with caution)

        Yields:
            Response chunks in graph executor format
        """
        provider_name = self.get_provider_name(agent)
        if not provider_name:
            yield {
                "type": "error",
                "error": f"Agent {agent.slug} is not configured for external execution",
                "code": "NOT_EXTERNAL_AGENT",
            }
            return

        # Pre-flight health check
        if not skip_health_check:
            is_healthy, health_message = await self.check_provider_health(provider_name)

            if not is_healthy:
                logger.warning(
                    f"[ExternalAgentRouter] Provider {provider_name} unavailable: {health_message}"
                )

                # Check if fallback is appropriate
                if self.should_fallback_to_local(agent):
                    logger.info(
                        f"[ExternalAgentRouter] Falling back to local LLM for agent {agent.slug}"
                    )

                    # Emit a warning event so the user knows what's happening
                    yield {
                        "type": "status",
                        "status": "fallback",
                        "message": f"External provider unavailable, using local model",
                        "provider": provider_name,
                        "fallback_model": agent.model,
                    }

                    # Execute via local LLM (delegate to graph executor)
                    async for chunk in self._execute_local_fallback(
                        agent=agent,
                        message=message,
                        conversation=conversation,
                        context=context,
                        stream=stream,
                    ):
                        yield chunk
                    return

                # No fallback, return error
                yield {
                    "type": "error",
                    "error": f"External provider '{provider_name}' is unavailable: {health_message}",
                    "code": "PROVIDER_UNAVAILABLE",
                    "health_status": health_message,
                }
                return

        # Get the A2A client
        from modules.providers.external_agents import get_external_agent_client
        from modules.providers.external_agents.types import A2AMessage, A2AMessagePart

        client = get_external_agent_client(provider_name)
        if not client:
            # Try fallback if client not available
            if self.should_fallback_to_local(agent):
                logger.info(
                    f"[ExternalAgentRouter] No client for {provider_name}, falling back to local LLM"
                )
                yield {
                    "type": "status",
                    "status": "fallback",
                    "message": "External provider client not configured, using local model",
                    "provider": provider_name,
                    "fallback_model": agent.model,
                }
                async for chunk in self._execute_local_fallback(
                    agent=agent,
                    message=message,
                    conversation=conversation,
                    context=context,
                    stream=stream,
                ):
                    yield chunk
                return

            yield {
                "type": "error",
                "error": f"External agent provider '{provider_name}' is not available",
                "code": "PROVIDER_UNAVAILABLE",
            }
            return

        # Build message with optional memory context
        # This gives external agents access to LaborForge memories
        full_message = message
        memory_context_included = False

        if include_memory_context:
            user_id = context.get("user_id") if context else None
            ecosystem_id = context.get("ecosystem_id") if context else agent.ecosystem_id
            memory_context = build_memory_context_for_external_agent(
                db=self.db,
                agent=agent,
                user_message=message,
                user_id=user_id,
                ecosystem_id=ecosystem_id,
            )
            if memory_context:
                # Prepend memory context to the message
                full_message = f"{memory_context}\n\n---\n\n{message}"
                memory_context_included = True
                logger.info(
                    f"[ExternalAgentRouter] Including memory context for agent {agent.slug} "
                    f"(user_id={user_id}, ecosystem_id={ecosystem_id})"
                )

        # Build A2A message with memory-enriched content
        a2a_message = A2AMessage(
            role="user",
            parts=[A2AMessagePart(type="text", text=full_message)],
        )

        # Determine context ID (maps to conversation)
        context_id = None
        if conversation:
            # Use conversation ID or existing A2A context
            conv_meta = conversation.conversation_metadata or {}
            context_id = conv_meta.get("a2a_context_id", str(conversation.id))

        # Build configuration
        configuration = {
            "agent_id": agent.slug,
            "skill_id": agent.slug,
        }
        if context:
            configuration.update(context)

        # Build callback context for external agent to call back into LaborForge
        # This enables the external agent to execute LaborForge tools
        callback_context = self._build_callback_context(agent)
        if callback_context:
            configuration["laborforge_callback"] = callback_context
            logger.info(
                f"[ExternalAgentRouter] Including callback context for agent {agent.slug} "
                f"with {len(callback_context.get('available_tools', []))} available tools"
            )

        # Build agent identity context from LaborForge configuration
        # This gives external agents their configured identity/persona/capabilities
        identity_context = build_agent_identity_context(agent, db=self.db)

        # Build conversation history for context
        # This gives external agents awareness of the conversation
        history = []

        # Include identity as system message at the start
        if identity_context:
            history.append({
                "role": "system",
                "content": identity_context,
            })
            logger.info(
                f"[ExternalAgentRouter] Including identity context for agent {agent.slug}"
            )

        # Add conversation history
        conv_history = build_conversation_history(self.db, conversation) if conversation else []
        if conv_history:
            history.extend(conv_history)
            logger.info(
                f"[ExternalAgentRouter] Including {len(conv_history)} messages of conversation history "
                f"for agent {agent.slug}"
            )

        # Start timing for audit
        start_time = time.time()
        task_id = str(uuid.uuid4())

        try:
            # Emit start event
            yield {
                "type": "start",
                "agent_id": agent.id,
                "agent_name": agent.name,
                "provider": provider_name,
                "task_id": task_id,
            }

            if stream:
                # Streaming execution
                accumulated_text = ""
                end_emitted = False
                async for event in client.send_streaming_message(
                    a2a_message,
                    context_id=context_id,
                    configuration=configuration,
                ):
                    if event.type == "artifact_update":
                        # Extract text from artifact
                        parts = event.data.get("parts", [])
                        for part in parts:
                            if part.get("type") == "text":
                                text = part.get("text", "")
                                accumulated_text += text
                                yield {
                                    "type": "token",
                                    "content": text,
                                    "task_id": task_id,
                                }

                    elif event.type == "status_update":
                        state = event.data.get("state", "")
                        if state == "completed":
                            yield {
                                "type": "end",
                                "content": accumulated_text,
                                "task_id": task_id,
                            }
                            end_emitted = True
                        elif state == "failed":
                            yield {
                                "type": "error",
                                "error": event.data.get("statusMessage", "External agent failed"),
                                "task_id": task_id,
                            }
                            end_emitted = True  # Error is terminal

                # Safety net: If stream ended without explicit end event, emit one now
                # This ensures the graph_executor always receives an end event to persist
                if not end_emitted and accumulated_text:
                    logger.warning(
                        f"[ExternalAgentRouter] Stream ended without explicit completion, "
                        f"emitting implicit end event ({len(accumulated_text)} chars)"
                    )
                    yield {
                        "type": "end",
                        "content": accumulated_text,
                        "task_id": task_id,
                    }

                # Persist session ID for conversation continuity
                # This enables the external agent to maintain context across messages
                self._persist_session_id(conversation, context_id, provider_name)

                # For streaming, estimate tokens from character counts
                # (rough estimate: ~4 characters per token for English text)
                input_chars = len(message)
                output_chars = len(accumulated_text)
                streaming_usage_data = {
                    "prompt_tokens": max(1, input_chars // 4),
                    "completion_tokens": max(1, output_chars // 4),
                    "total_tokens": max(1, (input_chars + output_chars) // 4),
                    "estimated": True,
                    "model": agent.model or "openclaw",
                }

                # Log successful execution with estimated usage
                self._log_audit(
                    provider_name=provider_name,
                    agent=agent,
                    conversation=conversation,
                    context=context,
                    action="send_streaming_message",
                    task_id=task_id,
                    context_id=context_id,
                    success=True,
                    duration_ms=int((time.time() - start_time) * 1000),
                    request_size=len(message),
                    response_size=len(accumulated_text),
                    usage_data=streaming_usage_data,
                )

            else:
                # Non-streaming execution
                task = await client.send_message(
                    a2a_message,
                    context_id=context_id,
                    configuration=configuration,
                    history=history,
                )

                # Check if task failed
                from modules.providers.external_agents.types import A2ATaskState
                if task.state == A2ATaskState.FAILED:
                    error_msg = task.status_message or "External agent task failed"
                    logger.warning(
                        f"[ExternalAgentRouter] Task failed for {agent.slug}: {error_msg}"
                    )

                    yield {
                        "type": "error",
                        "error": error_msg,
                        "code": "EXTERNAL_TASK_FAILED",
                        "task_id": task.id,
                    }

                    # Log failed execution
                    self._log_audit(
                        provider_name=provider_name,
                        agent=agent,
                        conversation=conversation,
                        context=context,
                        action="send_message",
                        task_id=task.id,
                        context_id=task.context_id,
                        success=False,
                        duration_ms=int((time.time() - start_time) * 1000),
                        request_size=len(message),
                        response_size=0,
                        error_message=error_msg,
                    )
                    return

                # Extract response from artifacts
                response_text = ""
                for artifact in task.artifacts:
                    for part in artifact.parts:
                        if part.text:
                            response_text += part.text

                yield {
                    "type": "end",
                    "content": response_text,
                    "task_id": task.id,
                    "context_id": task.context_id,
                }

                # Persist session ID for conversation continuity
                # Use the returned context_id from the task (may differ from initial)
                returned_context_id = task.context_id or context_id
                self._persist_session_id(conversation, returned_context_id, provider_name)

                # Extract usage data from task metadata for cost tracking
                usage_data = task.metadata.get("usage") if task.metadata else None

                # Log successful execution with usage data
                self._log_audit(
                    provider_name=provider_name,
                    agent=agent,
                    conversation=conversation,
                    context=context,
                    action="send_message",
                    task_id=task.id,
                    context_id=task.context_id,
                    success=True,
                    duration_ms=int((time.time() - start_time) * 1000),
                    request_size=len(message),
                    response_size=len(response_text),
                    usage_data=usage_data,
                )

        except Exception as e:
            logger.exception(f"[ExternalAgentRouter] Execution failed: {e}")

            # Log failed execution
            self._log_audit(
                provider_name=provider_name,
                agent=agent,
                conversation=conversation,
                context=context,
                action="send_message",
                task_id=task_id,
                context_id=context_id,
                success=False,
                duration_ms=int((time.time() - start_time) * 1000),
                error_message=str(e),
            )

            yield {
                "type": "error",
                "error": f"External agent execution failed: {e}",
                "code": "EXTERNAL_EXECUTION_FAILED",
                "task_id": task_id,
            }

    def _build_callback_context(self, agent: Agent) -> Optional[Dict[str, Any]]:
        """
        Build callback context for external agent to call back into LaborForge.

        This enables external agents to execute LaborForge tools by providing
        them with authentication credentials and information about available tools.

        The available tools are discovered via the same MCP infrastructure that
        internal agents use, ensuring external agents have access to the full
        platform capability set.

        Args:
            agent: Agent model with external access configuration

        Returns:
            Callback context dict with URL, token, and available tools,
            or None if agent doesn't have external access configured
        """
        try:
            from modules.models import ExternalAgentAccess
            from modules.providers.external_agents.tool_gateway import ExternalToolGateway

            # Look up external access for this agent
            access = self.db.query(ExternalAgentAccess).filter(
                ExternalAgentAccess.agent_id == agent.id,
                ExternalAgentAccess.enabled == True,
            ).first()

            if not access:
                logger.debug(
                    f"[ExternalAgentRouter] No external access configured for agent {agent.slug}"
                )
                return None

            # Check if token is expired
            if access.token_expires_at:
                if access.token_expires_at < datetime.now(timezone.utc):
                    logger.warning(
                        f"[ExternalAgentRouter] Access token expired for agent {agent.slug}"
                    )
                    return None

            # Warn if callback URL looks internal in production
            import os
            env = os.getenv("ENVIRONMENT", "development")
            if env == "production" and access.callback_base_url and "api:8000" in access.callback_base_url:
                logger.warning(
                    f"[ExternalAgentRouter] External agent {agent.slug} has internal callback URL "
                    f"'{access.callback_base_url}' in production. Set LABORFORGE_API_URL to the "
                    f"public API URL (e.g., https://laborforge.io) and re-seed."
                )

            # Get available tools using the same discovery mechanism as internal agents
            # This uses ToolDiscoveryService + category filtering
            gateway = ExternalToolGateway(self.db)
            available_tools = gateway.get_available_tools(access)

            # Simplify tool list for the callback context (just name, category, description)
            tools_summary = [
                {
                    "name": t["name"],
                    "category": t["category"],
                    "description": t.get("description", "")[:100],  # Truncate long descriptions
                }
                for t in available_tools[:50]  # Limit to top 50 to avoid huge payloads
            ]

            # Return callback context
            return {
                "callback_url": f"{access.callback_base_url}/api/external/tools/execute" if access.callback_base_url else None,
                "available_tools_url": f"{access.callback_base_url}/api/external/tools/available" if access.callback_base_url else None,
                "agent_token": access.access_token,
                "allowed_categories": access.allowed_tool_categories or [],
                "available_tools": tools_summary,
                "total_tools_available": len(available_tools),
                "rate_limits": {
                    "requests_per_minute": access.requests_per_minute,
                    "requests_per_hour": access.requests_per_hour,
                },
                "instructions": (
                    "# LaborForge Tool Integration\n\n"
                    "You have access to LaborForge's MCP tools. To execute a tool:\n\n"
                    "```\n"
                    "POST {callback_url}\n"
                    "Authorization: Bearer {agent_token}\n"
                    "Content-Type: application/json\n\n"
                    '{"tool": "tool_name", "params": {...}, "context": {"reason": "..."}}\n'
                    "```\n\n"
                    "To get full tool list with schemas: GET {available_tools_url}\n\n"
                    f"You have access to {len(available_tools)} tools across categories: "
                    f"{', '.join(access.allowed_tool_categories or [])}.\n\n"
                    "Respect rate limits and include context.reason for audit logging."
                ),
            }

        except Exception as e:
            logger.warning(
                f"[ExternalAgentRouter] Error building callback context for {agent.slug}: {e}"
            )
            return None

    def _persist_session_id(
        self,
        conversation: Optional[Conversation],
        session_id: Optional[str],
        provider_name: str,
    ) -> None:
        """
        Persist the A2A session ID to conversation metadata for session continuity.

        This enables session persistence across conversation messages - the external
        agent (e.g., OpenClaw) can maintain context between messages in the same
        conversation by reusing the same session_id.

        Args:
            conversation: Conversation to update
            session_id: A2A session/context ID to persist
            provider_name: External provider name for logging
        """
        if not conversation or not session_id:
            return

        try:
            # Get or create conversation metadata
            conv_meta = conversation.conversation_metadata or {}

            # Only update if session ID changed
            existing_session = conv_meta.get("a2a_context_id")
            if existing_session == session_id:
                return

            # Store the session ID
            conv_meta["a2a_context_id"] = session_id
            conv_meta["a2a_provider"] = provider_name
            conv_meta["a2a_session_updated_at"] = datetime.now(timezone.utc).isoformat()

            # Update the conversation
            conversation.conversation_metadata = conv_meta
            self.db.add(conversation)
            self.db.commit()

            logger.info(
                f"[ExternalAgentRouter] Persisted A2A session {session_id} "
                f"for conversation {conversation.id} (provider={provider_name})"
            )

        except Exception as e:
            logger.warning(
                f"[ExternalAgentRouter] Failed to persist session ID: {e}"
            )
            # Don't fail the execution if session persistence fails
            try:
                self.db.rollback()
            except Exception:
                pass

    def _log_audit(
        self,
        provider_name: str,
        agent: Agent,
        conversation: Optional[Conversation],
        context: Optional[Dict[str, Any]],
        action: str,
        task_id: str,
        context_id: Optional[str],
        success: bool,
        duration_ms: int,
        request_size: int = 0,
        response_size: int = 0,
        error_message: Optional[str] = None,
        usage_data: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Log an audit entry for this execution and record costs."""
        try:
            # Determine provider type
            from modules.providers.external_agents.types import ExternalAgentProviderType

            provider_types = {
                "openclaw": "local_runtime",
                "elevenlabs": "managed_service",
                "federation": "a2a_native",
                "vertex_ai": "a2a_native",
                "bedrock": "a2a_native",
                "azure_ai": "a2a_native",
            }

            # Build details dict with token usage
            details = {
                "agent_slug": agent.slug,
                "agent_name": agent.name,
            }
            if usage_data:
                details["usage"] = usage_data

            audit_log = ExternalAgentAuditLog(
                provider_type=provider_types.get(provider_name, "unknown"),
                provider_name=provider_name,
                agent_id=str(agent.id),
                ecosystem_id=agent.ecosystem_id,
                action=action,
                a2a_task_id=task_id,
                context_id=context_id,
                user_id=context.get("user_id") if context else None,
                conversation_id=conversation.id if conversation else None,
                duration_ms=duration_ms,
                request_size_bytes=request_size,
                response_size_bytes=response_size,
                success=success,
                error_message=error_message,
                details=details,
            )
            self.db.add(audit_log)
            self.db.commit()

            # Record cost for external agent usage (if we have usage data)
            if success and usage_data and agent.ecosystem_id:
                self._record_external_agent_cost(
                    provider_name=provider_name,
                    agent=agent,
                    usage_data=usage_data,
                    conversation_id=conversation.id if conversation else None,
                )

        except Exception as e:
            logger.warning(f"[ExternalAgentRouter] Failed to log audit: {e}")
            # Don't fail the execution if audit logging fails

    def _record_external_agent_cost(
        self,
        provider_name: str,
        agent: Agent,
        usage_data: Dict[str, Any],
        conversation_id: Optional[int] = None,
    ) -> None:
        """Record cost for external agent token usage."""
        try:
            from modules.services.unified_cost_service import (
                UnifiedCostService,
                UsageRecord,
                MODALITY_LLM,
            )

            prompt_tokens = usage_data.get("prompt_tokens", 0)
            completion_tokens = usage_data.get("completion_tokens", 0)
            is_estimated = usage_data.get("estimated", False)

            # Get the model from usage data or agent config
            model_name = usage_data.get("model") or agent.model or "unknown"

            cost_record = UsageRecord(
                provider=provider_name,
                model_name=model_name,
                modality=MODALITY_LLM,
                ecosystem_id=agent.ecosystem_id,
                input_tokens=prompt_tokens,
                output_tokens=completion_tokens,
                conversation_id=conversation_id,
                request_metadata={
                    "external_agent": True,
                    "agent_id": agent.id,
                    "agent_slug": agent.slug,
                    "estimated_tokens": is_estimated,
                },
            )

            cost_service = UnifiedCostService(self.db)
            record_id = cost_service.record_usage(cost_record)
            if record_id:
                self.db.commit()  # Commit the cost record
                logger.debug(
                    f"[ExternalAgentRouter] Recorded cost for {provider_name}: "
                    f"{prompt_tokens} input, {completion_tokens} output tokens"
                )

        except Exception as e:
            logger.debug(f"[ExternalAgentRouter] Could not record external agent cost: {e}")
            # Don't fail if cost recording fails

    async def _execute_local_fallback(
        self,
        agent: Agent,
        message: str,
        conversation: Optional[Conversation] = None,
        context: Optional[Dict[str, Any]] = None,
        stream: bool = True,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Execute agent via local LLM as fallback when external provider unavailable.

        This creates a temporary agent configuration that uses the local LLM provider
        while preserving the agent's persona and instructions.

        Args:
            agent: Original agent model
            message: User message
            conversation: Optional conversation
            context: Additional context
            stream: Whether to stream

        Yields:
            Response chunks in graph executor format
        """
        try:
            # Import graph executor for local execution
            from modules.conversations.graph_executor import ConversationGraphExecutor

            # Get fallback configuration
            fallback_provider, fallback_model = self.get_fallback_config(agent)

            # Temporarily override agent's provider and model for fallback
            original_provider = agent.provider
            original_model = agent.model
            agent.provider = fallback_provider
            agent.model = fallback_model

            # CRITICAL: Also temporarily clear external_agent_provider from settings
            # to prevent ConversationGraphExecutor from detecting this as external and re-routing
            original_settings = agent.settings.copy() if agent.settings else {}
            if agent.settings and "external_agent_provider" in agent.settings:
                agent.settings = {k: v for k, v in agent.settings.items() if k != "external_agent_provider"}

            # Log fallback execution with explicit provider/model
            logger.info(
                f"[ExternalAgentRouter] Executing local fallback for agent {agent.slug} "
                f"using provider={fallback_provider}, model={fallback_model}"
            )

            # We need a conversation for the graph executor
            if not conversation:
                logger.warning(
                    f"[ExternalAgentRouter] No conversation for local fallback - "
                    f"cannot execute via ConversationGraphExecutor"
                )
                yield {
                    "type": "error",
                    "error": "No conversation available for fallback execution",
                    "fallback": True,
                }
                return

            # Create graph executor
            executor = ConversationGraphExecutor(db=self.db)

            # Execute via graph executor - execute_turn yields stream chunks
            try:
                async for chunk in executor.execute_turn(
                    conversation=conversation,
                    user_message=message,
                    user=None,  # No user for agent-only execution
                    persist_user_message=False,  # Message already exists
                ):
                    # Mark chunks as coming from fallback
                    if isinstance(chunk, dict):
                        chunk["fallback"] = True
                        chunk["fallback_provider"] = fallback_provider
                        chunk["fallback_model"] = fallback_model
                    yield chunk
            finally:
                # Restore original provider, model, and settings to avoid side effects
                agent.provider = original_provider
                agent.model = original_model
                agent.settings = original_settings

        except Exception as e:
            logger.exception(f"[ExternalAgentRouter] Local fallback execution failed: {e}")
            yield {
                "type": "error",
                "error": f"Local fallback execution failed: {e}",
                "code": "FALLBACK_EXECUTION_FAILED",
            }


async def route_to_external_agent(
    db: Session,
    agent: Agent,
    message: str,
    conversation: Optional[Conversation] = None,
    context: Optional[Dict[str, Any]] = None,
    stream: bool = True,
) -> AsyncIterator[Dict[str, Any]]:
    """
    Convenience function to route a message to an external agent.

    Args:
        db: Database session
        agent: Agent model
        message: User message
        conversation: Optional conversation
        context: Additional context
        stream: Whether to stream

    Yields:
        Response chunks
    """
    router = ExternalAgentRouter(db)
    async for chunk in router.execute(
        agent=agent,
        message=message,
        conversation=conversation,
        context=context,
        stream=stream,
    ):
        yield chunk
