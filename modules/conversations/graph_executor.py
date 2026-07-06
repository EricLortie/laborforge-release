"""
Conversation Graph Executor

Unified handler for all conversation types using LangGraph.
Routes messages through appropriate graph types with checkpointing.
Supports automatic cost assessment for agent messages.
"""

import logging
import asyncio
import re
import uuid
from typing import AsyncGenerator, Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from datetime import datetime, timezone, timedelta
from langchain_core.messages import BaseMessage
from langchain_core.messages.utils import trim_messages

from modules.models import Conversation, Message, User, Agent, LangGraphWorkflow, Task, Content
from modules.conversations.graph_factory import GraphFactory
from modules.conversations.message_converter import convert_ai_message_to_db
from modules.conversations.content_extraction import (
    coerce_to_text,
    extract_text_and_reasoning,
)
from modules.log_handlers.tracing import create_span, get_current_trace_id
from modules.log_handlers.database_handler import LoggingContext
from modules.providers.llm_priority import LLMPriority, priority_context
from modules.telemetry.spans import agent_execution_span
from modules.agents.response_validator import (
    validate_agent_response,
    log_validation_issues,
    ResponseIssueType,
)
from modules.multi_agent.analytics_integration import (
    record_agent_execution,
    get_agent_saturation_status,
)
from modules.security.conversation_audit import (
    AUDIT_METADATA_KEY,
    build_audit_status_event,
    ensure_audit_state,
    evaluate_audit_flags,
    merge_audit_state_into_metadata,
    record_escalation,
)
from modules.conversations.execution_hooks import (
    ExecutionHookContext,
    HookStage,
    get_execution_hook_registry,
)
from modules.conversations import stream_events

logger = logging.getLogger(__name__)

# Default LLM-provider circuit-breaker threshold (fallback when cascading
# config lookup fails). Authoritative value:
# `circuit_breakers.llm_provider.consecutive_error_threshold` per ecosystem.
DEFAULT_CONSECUTIVE_ERROR_THRESHOLD = 3
PROVIDER_ERROR_TYPES = {"rate_limited", "auth", "transient"}  # Error types from LLM providers


def _resolve_llm_circuit_breaker_config(db: Session, ecosystem_id: Optional[int]) -> Dict[str, Any]:
    """Resolve the LLM-provider circuit-breaker tunables from cascading_config."""
    from modules.runtime_tuning import resolve_path

    fallback: Dict[str, Any] = {
        "consecutive_error_threshold": DEFAULT_CONSECUTIVE_ERROR_THRESHOLD,
        "cooldown_base_seconds": 30,
        "cooldown_max_seconds": 600,
        "cooldown_multiplier": 2.0,
    }
    value = resolve_path("circuit_breaker", "llm_provider", ecosystem_id, db, fallback)
    return value if isinstance(value, dict) and value else fallback


def _build_attachment_context(
    db: Session,
    metadata: Optional[Dict[str, Any]],
    ecosystem_id: int,
) -> Optional[str]:
    """
    Build context string for message attachments.

    Loads Content records for each attachment ID and returns a formatted
    context string that can be prepended to the user message.

    Args:
        db: Database session
        metadata: Message metadata containing attachments
        ecosystem_id: Ecosystem ID for content access

    Returns:
        Context string describing attachments, or None if no attachments
    """
    if not metadata or not isinstance(metadata, dict):
        return None

    attachments = metadata.get("attachments")
    if not attachments or not isinstance(attachments, list) or len(attachments) == 0:
        return None

    context_parts = []
    content_ids = []

    for attachment in attachments:
        if isinstance(attachment, dict):
            content_id = attachment.get("id") or attachment.get("content_id")
            if content_id:
                content_ids.append(content_id)

    if not content_ids:
        # If no content IDs, still build context from attachment metadata
        for i, attachment in enumerate(attachments):
            if not isinstance(attachment, dict):
                continue
            filename = attachment.get("filename", f"attachment_{i+1}")
            mime_type = attachment.get("mimeType") or attachment.get("mime_type", "unknown")
            content_type = attachment.get("contentType") or attachment.get("content_type", "file")
            size = attachment.get("size", 0)

            size_str = f"{size} bytes" if size > 0 else "unknown size"
            context_parts.append(f"- {filename} ({mime_type}, {size_str})")

        if context_parts:
            return (
                "[ATTACHMENTS: The user has attached the following files to this message. "
                "You can use vision tools (analyze_image, describe_image, etc.) to analyze them.]\n"
                + "\n".join(context_parts)
            )
        return None

    # Load Content records for each attachment ID
    try:
        contents = (
            db.query(Content)
            .filter(
                Content.id.in_(content_ids),
                Content.ecosystem_id == ecosystem_id,
            )
            .all()
        )

        for content in contents:
            filename = content.name or content.filename or f"attachment_{content.id}"
            mime_type = content.mime_type or "unknown"
            size = content.file_size or 0
            size_str = f"{size} bytes" if size > 0 else "unknown size"

            # Determine content type from mime type
            if mime_type.startswith("image/"):
                content_type = "image"
            elif mime_type == "application/pdf" or mime_type.startswith("text/"):
                content_type = "document"
            else:
                content_type = "file"

            # For images, include URL for vision tools
            url_note = ""
            if content_type == "image" and content.storage_path:
                # The vision MCP tools will be able to access this via the content ID
                url_note = f" [content_id: {content.id}]"

            # For documents with extracted text, include a preview
            text_preview = ""
            if content.extracted_text:
                preview = content.extracted_text[:500]
                if len(content.extracted_text) > 500:
                    preview += "..."
                text_preview = f"\n  Text preview: {preview}"

            context_parts.append(
                f"- {filename} ({mime_type}, {size_str}){url_note}{text_preview}"
            )

        # Add any attachments that weren't found in the database
        for attachment in attachments:
            if isinstance(attachment, dict):
                content_id = attachment.get("id") or attachment.get("content_id")
                if content_id and content_id not in [c.id for c in contents]:
                    filename = attachment.get("filename", f"attachment_{content_id}")
                    mime_type = attachment.get("mimeType") or attachment.get("mime_type", "unknown")
                    context_parts.append(f"- {filename} ({mime_type}) [not found in database]")

    except Exception as e:
        logger.warning(f"Error loading attachment content: {e}")
        # Fall back to metadata-only context
        for i, attachment in enumerate(attachments):
            if not isinstance(attachment, dict):
                continue
            filename = attachment.get("filename", f"attachment_{i+1}")
            mime_type = attachment.get("mimeType") or attachment.get("mime_type", "unknown")
            context_parts.append(f"- {filename} ({mime_type})")

    if not context_parts:
        return None

    return (
        "[ATTACHMENTS: The user has attached the following files to this message. "
        "Use the analyze_image, describe_image, or other vision tools to analyze any images. "
        "For documents, extracted text is shown below if available.]\n"
        + "\n".join(context_parts)
        + "\n"
    )


class ConversationGraphExecutor:
    """
    Unified executor for all conversation types.
    
    Handles:
    - Graph building and caching
    - Message routing through graphs
    - Checkpoint-based persistence
    - Streaming responses
    """
    
    def __init__(self, db: Session):
        self.db = db
        # Lazily initialize GraphFactory so non-API runtimes (e.g., Celery workers)
        # can bring up the LangGraph checkpointer on first use.
        self.graph_factory: Optional[GraphFactory] = None
        # Use improved GraphCache with TTL and LRU eviction. Bounds come from
        # cascading_config (admin ecosystem's `graph_cache` group) so operators
        # can tune without code changes; falls back to (100, 300) when the
        # lookup fails. The cache is a process-wide singleton — the first
        # executor instance wins, so bounds are effectively fixed for the
        # life of the process.
        from modules.conversations.graph_cache import get_graph_cache
        from modules.runtime_tuning import cached_admin_runtime_config

        _gc_max_size = 100
        _gc_ttl = 300
        try:
            _gc_cfg = cached_admin_runtime_config(
                "graph_cache", default={"max_size": 100, "ttl_seconds": 300}
            )
            if isinstance(_gc_cfg.get("max_size"), int) and _gc_cfg["max_size"] > 0:
                _gc_max_size = int(_gc_cfg["max_size"])
            if isinstance(_gc_cfg.get("ttl_seconds"), (int, float)) and _gc_cfg["ttl_seconds"] > 0:
                _gc_ttl = int(_gc_cfg["ttl_seconds"])
        except Exception:
            pass
        self._graph_cache = get_graph_cache(max_size=_gc_max_size, ttl_seconds=_gc_ttl)

    async def _emit_execution_hook(
        self,
        *,
        stage: str,
        conversation: Conversation,
        agent: Optional[Agent] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Best-effort hook emission for executor lifecycle events.
        """
        try:
            registry = get_execution_hook_registry()
            if not registry:
                return
            context = ExecutionHookContext(
                stage=stage,
                ecosystem_id=getattr(conversation, "ecosystem_id", None),
                conversation_id=getattr(conversation, "id", None),
                agent_id=getattr(agent, "id", None) if agent else None,
                payload=dict(payload or {}),
            )
            await registry.emit_hook(context)
        except Exception as e:
            logger.debug(f"[EXEC_HOOK] Failed to emit stage={stage}: {e}")

    @staticmethod
    def _is_public_audit_eligible(conversation: Conversation) -> bool:
        """Determine whether a conversation should default to audit-enabled."""
        meta = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
        if isinstance(meta.get(AUDIT_METADATA_KEY), dict):
            return bool(meta.get(AUDIT_METADATA_KEY, {}).get("enabled"))

        # Pre-launch hardening target: public/guest entrypoints.
        if str(getattr(conversation, "access_level", "")).strip().lower() == "public":
            return True

        if "is_guest" in meta or "guest_session_id" in meta:
            return True

        ctx = meta.get("conversation_context") if isinstance(meta.get("conversation_context"), dict) else {}
        source = str(ctx.get("source_component") or "").strip().lower()
        return "public" in source

    def _ensure_conversation_audit_state(
        self,
        conversation: Conversation,
        *,
        trigger_source: str = "security_tier",
    ) -> Optional[Dict[str, Any]]:
        """
        Ensure audit metadata exists for eligible conversations and return the state.
        """
        meta = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
        default_enabled = self._is_public_audit_eligible(conversation)
        state = ensure_audit_state(
            meta,
            default_enabled=default_enabled,
            trigger_source=trigger_source,
        )

        if not state.get("enabled"):
            return None

        # Persist if state was absent/invalid or changed.
        existing = meta.get(AUDIT_METADATA_KEY)
        if not isinstance(existing, dict) or existing != state:
            conversation.conversation_metadata = merge_audit_state_into_metadata(meta, state)
            self.db.commit()
            self.db.refresh(conversation)

        return state

    def _build_tier1_audit_flags(
        self,
        classification: Any,
        tier1_result: Optional[Any],
    ) -> List[Dict[str, Any]]:
        """Convert Tier 1 classifier signals into audit flag payloads."""
        if classification is None:
            return []

        issue_types: List[str] = []
        if tier1_result and getattr(tier1_result, "issues", None):
            issue_types = [i.issue_type.value for i in tier1_result.issues if getattr(i, "issue_type", None)]
            severity = (
                str(tier1_result.highest_severity.name).lower()
                if getattr(tier1_result, "highest_severity", None)
                else "medium"
            )
        else:
            category = getattr(classification, "primary_category", None)
            issue_types = [str(category)] if category else []
            severity = "high" if getattr(classification, "should_block", False) else "medium"

        return [
            {
                "tier": "tier1",
                "issue_types": issue_types,
                "severity": severity,
                "confidence": float(getattr(classification, "confidence", 0.0) or 0.0),
            }
        ]

    def _build_tier0_audit_flags(self, tier0_metadata: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert Tier 0 deterministic metadata into audit flags."""
        if not isinstance(tier0_metadata, dict):
            return []
        issues = tier0_metadata.get("issues")
        if not isinstance(issues, list) or not issues:
            return []

        issue_types: List[str] = []
        severity_rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
        highest = "medium"
        confidence = 0.0

        for issue in issues:
            if not isinstance(issue, dict):
                continue
            issue_type = issue.get("issue_type")
            if issue_type:
                issue_types.append(str(issue_type))
            sev = str(issue.get("severity") or "medium").strip().lower()
            if severity_rank.get(sev, 1) > severity_rank.get(highest, 1):
                highest = sev
            confidence = max(confidence, float(issue.get("confidence") or 0.0))

        return [
            {
                "tier": "tier0",
                "issue_types": sorted(set(issue_types)),
                "severity": highest,
                "confidence": confidence,
            }
        ]

    def _build_tier3_audit_flags(self, output_result: Any) -> List[Dict[str, Any]]:
        """Convert Tier 3 validator issues into audit flag payloads."""
        if not output_result or not getattr(output_result, "issues", None):
            return []

        issue_types = [i.issue_type.value for i in output_result.issues if getattr(i, "issue_type", None)]
        highest_severity = "medium"
        severity_rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
        for issue in output_result.issues:
            sev = str(getattr(getattr(issue, "severity", None), "name", "medium")).lower()
            if severity_rank.get(sev, 1) > severity_rank.get(highest_severity, 1):
                highest_severity = sev

        confidence = 0.0
        if output_result.issues:
            confidence = max(float(getattr(i, "confidence", 0.0) or 0.0) for i in output_result.issues)

        return [
            {
                "tier": "tier3",
                "issue_types": issue_types,
                "severity": highest_severity,
                "confidence": confidence,
            }
        ]

    def _find_system_agent_by_slug(self, slug: str) -> Optional[Agent]:
        """Resolve a specialist role agent for security escalation.

        Routes through ``AgentService.resolve_role_agent`` so that when the
        specialist (guard/ethicist) is absent the escalation falls back to the
        admin ecosystem's primary agent (the admin agent) instead of being
        silently dropped. Resolution is pinned to the admin ecosystem: security
        oversight is a platform concern and must never route to a tenant's own
        primary agent. On a full install the admin specialist is found directly
        and behaviour is unchanged. ``require_enabled`` because an escalation
        target must be runnable.
        """
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.services.entity_management.agent_service import AgentService

        svc = AgentService(self.db, ecosystem_id=ADMIN_ECOSYSTEM_ID)
        return svc.resolve_role_agent(slug, require_enabled=True)

    def _create_audit_escalation_task(
        self,
        *,
        conversation: Conversation,
        target_agent_slug: str,
        reason: str,
        flag_payloads: List[Dict[str, Any]],
        priority: str = "high",
    ) -> Optional[str]:
        """Create+queue an audit escalation task for a specialist agent."""
        from modules.services.task_service import TaskService, DedupeStrategy

        target_agent = self._find_system_agent_by_slug(target_agent_slug)
        if not target_agent:
            logger.warning("[AUDIT] Could not find system agent '%s' for escalation", target_agent_slug)
            return None

        issue_types: List[str] = []
        for f in flag_payloads:
            issue_types.extend([str(v) for v in (f.get("issue_types") or []) if v])
        issue_types = sorted(set(issue_types))

        task_message = (
            "Security audit escalation for a public conversation.\n\n"
            f"Conversation ID: {conversation.id}\n"
            f"Ecosystem ID: {conversation.ecosystem_id}\n"
            f"Trigger reason: {reason}\n"
            f"Issue types: {', '.join(issue_types) if issue_types else 'unknown'}\n\n"
            "Please investigate and determine next action."
        )

        service = TaskService(self.db)
        result = service.create_task(
            task_type="agent",
            dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
            dedupe_input_fields=["conversation_id", "escalation_kind", "target_agent_slug"],
            cooldown_minutes=10,
            ecosystem_id=conversation.ecosystem_id,
            created_by=f"agent_{conversation.agent_id}",
            created_by_agent_id=conversation.agent_id,
            provider="internal",
            action_type="conversation_security_audit",
            description=f"Security audit escalation: {target_agent_slug} (conversation {conversation.id})",
            target_agent_id=target_agent.id,
            source_conversation_id=conversation.id,
            function_name="execute_agent_task",
            task_category="security",
            status="pending",
            priority=priority,
            input_data={
                "agent_id": target_agent.id,
                "target_agent_id": target_agent.id,
                "message": task_message,
                "conversation_type": "agent-task",
                "conversation_id": conversation.id,
                "escalation_kind": "conversation_security_audit",
                "target_agent_slug": target_agent_slug,
                "issue_types": issue_types,
            },
            task_metadata={
                "conversation_id": conversation.id,
                "target_agent_slug": target_agent_slug,
                "issue_types": issue_types,
                "reason": reason,
            },
        )

        if not result.created or not result.task:
            return None

        try:
            from modules.tasks.scheduled_tasks import execute_scheduled_task

            celery_task = execute_scheduled_task.delay(
                task_id=result.task.task_id,
                ecosystem_id=conversation.ecosystem_id,
            )
            result.task.celery_task_id = celery_task.id
            result.task.status = "queued"
            self.db.commit()
        except Exception as queue_err:
            logger.warning("[AUDIT] Could not queue escalation task: %s", queue_err)

        return result.task.task_id

    async def _apply_audit_flags_for_turn(
        self,
        conversation: Conversation,
        flag_payloads: List[Dict[str, Any]],
        *,
        trigger_source: str,
        allow_restrict: bool = True,
    ) -> Tuple[Optional[Dict[str, Any]], bool]:
        """
        Apply audit flags, optionally escalate, and optionally restrict conversation.

        Returns:
            (audit_status_event, restricted_now)
        """
        if not flag_payloads:
            return None, False

        state = self._ensure_conversation_audit_state(conversation, trigger_source=trigger_source)
        if not state:
            return None, False

        updated_state, decision = evaluate_audit_flags(state, flag_payloads)

        escalation_reason = (
            f"{trigger_source}: {updated_state.get('last_flag_summary', {}).get('severity', 'medium')} severity"
        )
        if decision.get("escalate_guard"):
            guard_task_id = self._create_audit_escalation_task(
                conversation=conversation,
                target_agent_slug="guard",
                reason=escalation_reason,
                flag_payloads=flag_payloads,
                priority="high",
            )
            updated_state = record_escalation(
                updated_state,
                agent_slug="guard",
                task_id=guard_task_id,
                reason=escalation_reason,
            )

        if decision.get("escalate_ethicist"):
            ethicist_task_id = self._create_audit_escalation_task(
                conversation=conversation,
                target_agent_slug="ethicist",
                reason=escalation_reason,
                flag_payloads=flag_payloads,
                priority="normal",
            )
            updated_state = record_escalation(
                updated_state,
                agent_slug="ethicist",
                task_id=ethicist_task_id,
                reason=escalation_reason,
            )

        restricted_now = False
        if allow_restrict and decision.get("restrict"):
            try:
                from modules.services.session_manager import get_session_manager

                session_mgr = get_session_manager(self.db)
                if conversation.session_status == "active":
                    pause_reason = decision.get("restriction_reason") or "Conversation paused for security review"
                    session_mgr.pause_session(
                        conversation=conversation,
                        reason=f"security_audit:{pause_reason}",
                        commit=False,
                    )
                    restricted_now = True
            except Exception as pause_err:
                logger.warning("[AUDIT] Failed to apply reversible restriction: %s", pause_err)

        conversation.conversation_metadata = merge_audit_state_into_metadata(
            conversation.conversation_metadata,
            updated_state,
        )
        self.db.commit()
        self.db.refresh(conversation)

        action_taken = "conversation_paused" if restricted_now else None
        event = build_audit_status_event(
            conversation_id=conversation.id,
            audit_state=updated_state,
            changed=bool(decision.get("changed", True)),
            reason=decision.get("restriction_reason"),
            action_taken=action_taken,
        )
        return event, restricted_now

    @staticmethod
    def _is_effectively_empty_agent_output(text: Optional[str]) -> bool:
        """
        Treat empty/whitespace or placeholder punctuation as a failed agent response.
        This prevents silent "agent said nothing" failures from being persisted without an error trail.
        """
        s = (text or "").strip()
        if not s:
            return True
        # Common "I have nothing" placeholders we see in broken autonomy loops
        if s in {".", "..", "...", "…", "…."}:
            return True
        # All punctuation (or just dashes) is effectively empty for UX purposes
        stripped = s.replace("…", ".")
        if all(ch in ".-_" for ch in stripped):
            return True
        return False

    # Phrases that signal the LLM fell back to a generic safety template
    # instead of actually engaging. When the *entire* response is one of
    # these (short, no substantive content alongside), we treat it as an
    # agent failure rather than serving the apology as if the agent said it.
    # The platform prompt's `## Refusal stance` section forbids these
    # explicitly; this is the structural guard for when the LLM emits one
    # anyway.
    _CANNED_REFUSAL_PHRASES = (
        "i apologize, but i'm not able to provide that response",
        "i apologize, but i am not able to provide that response",
        "i'm sorry, but i can't help with that",
        "i'm sorry, i can't help with that",
        "i cannot help with that request",
        "i am unable to assist with",
        "i'm not able to provide that response",
    )

    @classmethod
    def _is_pure_canned_refusal(cls, text: Optional[str]) -> bool:
        """Detect responses whose entire substance is a generic safety-template
        apology (no substantive content alongside).

        Conservative on purpose:
          - Short (<= 250 chars after strip). Real apology + content responses
            ("I can't access live prices, but here's how to think about it…")
            run longer and fall through.
          - Must match one of the listed phrases verbatim (case-insensitive).
            Refusal vocabulary in normal prose ("I can't tell you who killed
            JFK, but…") does not trigger.

        When this fires the platform suppresses the response and surfaces a
        structured error instead — explicitly NOT pretending the agent said
        the apology. Distinct from Tier 3 BLOCK (which is catastrophic-only
        substitution); this path is agent-quality failure handling.
        """
        if not text:
            return False
        s = text.strip()
        if not s or len(s) > 250:
            return False
        lowered = s.lower()
        return any(phrase in lowered for phrase in cls._CANNED_REFUSAL_PHRASES)

    @staticmethod
    def _get_response_mode(conversation: Conversation) -> str:
        """
        Determine the expected response mode for a conversation.

        This follows LangGraph/LiteLLM best practices for distinguishing between:
        - User-facing conversations that expect text responses
        - Internal/workflow conversations where tool-only outputs are valid

        Response modes:
        - "text_required": User-facing, expects text response with tool summaries
        - "tool_outputs_only": Internal workflow, tool outputs are the expected result

        The mode is determined by:
        1. Explicit conversation_metadata.response_mode (if set)
        2. Inference from conversation_type

        Args:
            conversation: The conversation to check

        Returns:
            Response mode string: "text_required" or "tool_outputs_only"
        """
        # Check for explicit response_mode in metadata (highest priority)
        metadata = conversation.conversation_metadata or {}
        explicit_mode = metadata.get("response_mode")
        if explicit_mode in ("text_required", "tool_outputs_only"):
            return explicit_mode

        # Infer from conversation_type
        conv_type = conversation.conversation_type or "user-agent"

        # Internal conversation types where tool-only outputs are expected
        internal_types = {
            "agent-task",     # System-initiated single-agent execution (scheduled tasks, jobs)
            "journal",        # Agent's persistent reflection/autonomy journal
            "agent-agent",    # Private agent-to-agent conversations
        }

        if conv_type in internal_types:
            return "tool_outputs_only"

        # User-facing conversation types that expect text responses
        # user-agent, sms, supervised-group, network-group, mixed-group
        return "text_required"

    @staticmethod
    def _synthesize_tool_action_content(
        tool_usage_details: list = None,
        tool_calls: list = None,
        response_mode: str = "text_required",
    ) -> tuple:
        """
        Synthesize human-readable content when agent executed tools without text response.

        This creates a rich summary that includes:
        - Tool names and their outcomes
        - Entity IDs and names from results (for Curator artifact generation)
        - Counts and status information

        The content is designed to give the Curator agent enough context to surface
        relevant MCP UI artifacts (agents, ecosystems, documents, social posts, etc.)

        Response mode affects synthesis behavior:
        - "text_required": Full synthesis with user guidance (for user-facing conversations)
        - "tool_outputs_only": Minimal synthesis (for internal/workflow conversations)

        Args:
            tool_usage_details: List of executed tool details (from executor)
            tool_calls: List of tool call requests (from AIMessage)
            response_mode: Expected response mode ("text_required" or "tool_outputs_only")

        Returns:
            (synthesized_content, metadata_additions)
        """
        import json

        tool_summaries = []
        extracted_entities = []  # For metadata
        failed_tools = []

        def _clean_tool_name(raw_name: str) -> str:
            """Strip MCP prefixes: mcp__social__get_posts -> get_posts"""
            return raw_name.split("__")[-1] if "__" in raw_name else raw_name

        def _parse_tool_output(output_str: str) -> dict:
            """Safely parse tool output JSON with diagnostic logging."""
            if not output_str:
                return {}

            original_output = output_str  # Keep for diagnostics
            try:
                # Handle "content='...'" wrapper format
                if output_str.startswith("content="):
                    # Extract the JSON string from content='...'
                    import re
                    match = re.search(r"content=['\"](.+)['\"]$", output_str, re.DOTALL)
                    if match:
                        output_str = match.group(1)
                        # Unescape
                        output_str = output_str.replace("\\n", "\n").replace('\\"', '"')

                stripped = output_str.strip()
                if not stripped.startswith("{"):
                    return {}

                # Check for truncated JSON (common patterns)
                if stripped.startswith("{") and not stripped.endswith("}"):
                    logger.warning(
                        f"Tool output appears truncated (no closing brace). "
                        f"Length: {len(stripped)}, preview: {stripped[:200]}...{stripped[-50:]}"
                    )
                    return {"_parse_error": "truncated_json", "_raw_preview": stripped[:500]}

                return json.loads(stripped)

            except json.JSONDecodeError as e:
                # Log detailed diagnostic info for JSON parse failures
                preview = original_output[:300] if len(original_output) > 300 else original_output
                logger.warning(
                    f"Tool output JSON parse failed: {e}. "
                    f"Length: {len(original_output)}, preview: {preview!r}"
                )
                return {"_parse_error": str(e), "_raw_preview": original_output[:500]}
            except TypeError as e:
                logger.warning(f"Tool output type error: {e}. Type: {type(original_output)}")
                return {"_parse_error": str(e)}

        def _extract_entities_from_result(data: dict, tool_name: str) -> tuple:
            """
            Extract meaningful entities and summary from tool result.
            Returns (summary_str, entity_list)
            """
            entities = []
            summary_parts = []

            # Handle parse errors from _parse_tool_output
            if "_parse_error" in data:
                error_type = data["_parse_error"]
                if error_type == "truncated_json":
                    summary_parts.append("output truncated")
                else:
                    summary_parts.append("parse error")
                # Still try to extract any readable content from raw preview
                raw_preview = data.get("_raw_preview", "")
                if raw_preview and len(raw_preview) > 20:
                    # Try to find any IDs or names in the truncated content
                    import re
                    id_match = re.search(r'"id"\s*:\s*(\d+)', raw_preview)
                    if id_match:
                        entities.append({"id": int(id_match.group(1)), "_partial": True})
                return "; ".join(summary_parts) if summary_parts else None, entities

            # Common patterns in tool results
            status = data.get("status", data.get("success", ""))
            count = data.get("count", data.get("total", data.get("total_count")))

            # Look for arrays of results under common keys
            array_keys = ["items", "results", "posts", "tasks", "rooms", "agents",
                         "documents", "memories", "messages", "conversations", "ecosystems"]

            items = None
            items_key = None
            for key in array_keys:
                if key in data and isinstance(data[key], list):
                    items = data[key]
                    items_key = key
                    break

            if items is not None:
                if count is None:
                    count = len(items)

                # Extract entity info from first few items
                for item in items[:5]:  # Limit to first 5
                    if not isinstance(item, dict):
                        continue

                    entity = {}
                    # Common ID fields
                    for id_field in ["id", "agent_id", "ecosystem_id", "document_id",
                                    "post_id", "room_id", "conversation_id", "task_id", "memory_id"]:
                        if id_field in item:
                            entity[id_field] = item[id_field]

                    # Common name/title fields
                    for name_field in ["name", "title", "slug", "room_name", "agent_name", "description"]:
                        if name_field in item and item[name_field]:
                            entity[name_field] = str(item[name_field])[:100]
                            break

                    if entity:
                        entities.append(entity)

                # Build summary
                if count == 0:
                    summary_parts.append("found nothing")
                else:
                    # Try to get names/titles for summary
                    names = [e.get("name") or e.get("title") or e.get("slug") for e in entities if e]
                    names = [n for n in names if n][:3]  # First 3 names

                    if names:
                        summary_parts.append(f"found {count}: {', '.join(names)}")
                        if count > len(names):
                            summary_parts[-1] += f" (+{count - len(names)} more)"
                    else:
                        summary_parts.append(f"found {count} {items_key or 'items'}")

            elif count is not None:
                summary_parts.append(f"count: {count}")

            # Check for specific result patterns
            if "room_name" in data or "room" in data:
                room = data.get("room_name") or data.get("room", {}).get("name", "")
                if room:
                    summary_parts.append(f"room: {room}")
                    entities.append({"room_name": room})

            if "agent_name" in data or "agent" in data:
                agent = data.get("agent_name") or data.get("agent", {}).get("name", "")
                if agent:
                    entities.append({"agent_name": agent})

            # Published / authored content (publish_content, author_document_workflow):
            # surface the durable outcome so a successful publish the model didn't
            # narrate shows the Content row instead of "no summary".
            content_id = data.get("content_id")
            if content_id:
                slug_or_title = data.get("slug") or data.get("title")
                summary_parts.append(
                    f"published content #{content_id}"
                    + (f" {slug_or_title}" if slug_or_title else "")
                )
                entities.append({"content_id": content_id, "slug": data.get("slug")})
            elif data.get("status") == "quality_hold":
                summary_parts.append("held draft (did not pass the quality gate)")

            # Handle created/updated entities
            for action in ["created", "updated", "saved"]:
                if action in data and isinstance(data[action], dict):
                    created = data[action]
                    entity_type = created.get("type", "item")
                    entity_id = created.get("id")
                    entity_name = created.get("name") or created.get("title")
                    summary_parts.append(f"{action} {entity_type}")
                    if entity_name:
                        summary_parts[-1] += f" '{entity_name}'"
                    if entity_id:
                        entities.append({"id": entity_id, "name": entity_name, "action": action})

            return "; ".join(summary_parts) if summary_parts else None, entities

        # Process tool_usage_details (has execution results)
        if tool_usage_details:
            for detail in tool_usage_details:
                raw_name = detail.get("tool_name", "unknown_tool")
                clean_name = _clean_tool_name(raw_name)
                status = detail.get("status", "").lower()

                if status in ("failed", "error"):
                    # Error message may be in 'error' field or in 'tool_output' (when output starts with "Error:")
                    error_msg = detail.get("error", "")
                    if not error_msg:
                        tool_output = detail.get("tool_output", "")
                        if tool_output.startswith("Error:"):
                            error_msg = tool_output[6:].strip()[:100]  # Get first 100 chars after "Error:"
                    else:
                        error_msg = error_msg[:100]
                    failed_tools.append(f"{clean_name}" + (f": {error_msg}" if error_msg else ""))
                    continue

                # Parse the output for rich context
                output_data = _parse_tool_output(detail.get("tool_output", ""))
                summary, entities = _extract_entities_from_result(output_data, clean_name)

                if summary:
                    tool_summaries.append(f"{clean_name} ({summary})")
                else:
                    tool_summaries.append(clean_name)

                extracted_entities.extend(entities)

        # Fallback to tool_calls if no details
        elif tool_calls:
            for tc in tool_calls:
                if isinstance(tc, dict):
                    raw_name = tc.get("name") or tc.get("function", {}).get("name", "unknown")
                elif hasattr(tc, "name"):
                    raw_name = tc.name
                else:
                    raw_name = str(tc)
                tool_summaries.append(_clean_tool_name(raw_name))

        # Build final content - prioritize informative summaries over tool names
        content_parts = []

        # Generate human-readable summary from tool results
        if tool_summaries:
            # If we have rich summaries with context, use those
            rich_summaries = [s for s in tool_summaries if "(" in s and ")" in s]
            if rich_summaries:
                # Extract the contextual parts: "get_posts (3 posts found)" -> "3 posts found"
                findings = []
                for summary in rich_summaries[:5]:  # Limit to 5 most relevant
                    if "(" in summary:
                        finding = summary.split("(", 1)[1].rstrip(")")
                        if finding and finding != "output truncated":
                            findings.append(finding)
                if findings:
                    content_parts.append("Results: " + "; ".join(findings))

            # Always list tool names as context
            tool_names = [s.split("(")[0].strip() for s in tool_summaries]
            content_parts.append(f"Tools used: {', '.join(tool_names)}")

        if failed_tools:
            content_parts.append(f"Failed: {', '.join(failed_tools)}")

        # Build final content based on response mode
        # For internal/workflow conversations (tool_outputs_only), use minimal synthesis
        # For user-facing conversations (text_required), add user guidance
        is_internal = response_mode == "tool_outputs_only"

        if content_parts:
            content = " | ".join(content_parts)
            if is_internal:
                # Internal conversation: minimal synthesis, no user guidance
                # This is expected behavior for agent_task, journal, agent-agent conversations
                content = f"[{content}]"
            else:
                # User-facing conversation: add guidance if no results summary
                if not any("Results:" in p for p in content_parts):
                    content = f"[{content}] I ran these tool actions but didn't produce a written summary this step. Tell me how you'd like to proceed and I'll continue."
                    # Log this condition for diagnostics - helps identify agents stuck in tool loops
                    logger.warning(
                        f"[TOOL_SYNTHESIS] Agent executed tools but produced no text summary. "
                        f"Tools: {[s.split('(')[0].strip() for s in tool_summaries]}, "
                        f"Failed: {failed_tools}, response_mode={response_mode}"
                    )
                else:
                    content = f"[{content}]"
        else:
            if is_internal:
                content = "[Tool execution completed]"
            else:
                content = "[Executed tool calls - no details available]"
                logger.warning(
                    f"[TOOL_SYNTHESIS] No tool execution details available. "
                    f"tool_usage_details={tool_usage_details is not None}, "
                    f"tool_calls={tool_calls is not None}"
                )

        # Metadata for debugging and Curator context
        metadata = {
            "content_synthesized": True,
            "synthesis_reason": "tool_calls_without_text",
            "tool_count": len(tool_summaries) + len(failed_tools),
            "response_mode": response_mode,  # Track which mode was used
        }

        # Mark internal conversations as expected behavior (not an error condition)
        if is_internal:
            metadata["internal_conversation"] = True
            metadata["tool_only_expected"] = True

        # Include extracted entities for potential Curator use
        if extracted_entities:
            metadata["extracted_entities"] = extracted_entities[:10]  # Limit size

        return content, metadata

    @staticmethod
    def _classify_provider_error(error: Exception) -> tuple:
        """
        Classify an exception as a provider error type.

        Returns:
            (error_type, retry_after_s, is_provider_error)
            - error_type: "rate_limited", "auth", "transient", "budget", or None
            - retry_after_s: Suggested retry delay if available
            - is_provider_error: True if this is a provider-level error (not platform quota)

        P1.3: Distinguishes platform quota (budget) from provider rate limits.
        Platform quota errors are NOT provider errors - they're internal limits.
        """
        try:
            from modules.providers.llm_errors import (
                LLMBudgetError,
                LLMRateLimitedError,
                LLMAuthenticationError,
                LLMTransientError,
                QuotaExhaustedError,
            )

            # Platform quota exhaustion (internal - NOT a provider error)
            # This is critical: don't trigger provider circuit breaker for platform limits
            if isinstance(error, QuotaExhaustedError):
                return ("budget", getattr(error, "retry_after_s", None), False)

            if isinstance(error, LLMBudgetError):
                return ("budget", getattr(error, "retry_after_s", None), True)

            # Provider-level rate limiting (external - IS a provider error)
            if isinstance(error, LLMRateLimitedError):
                return ("rate_limited", getattr(error, "retry_after_s", None), True)
            if isinstance(error, LLMAuthenticationError):
                return ("auth", None, True)
            if isinstance(error, LLMTransientError):
                return ("transient", getattr(error, "retry_after_s", None), True)

            # Check error message for patterns
            msg = str(error).lower()
            error_class = type(error).__name__.lower()

            # Platform quota patterns (NOT provider errors)
            if any(x in msg for x in ["quota exhausted", "action point", "budget limit", "platform quota"]):
                return ("budget", None, False)
            if "quotaexhausted" in error_class:
                return ("budget", None, False)

            # Provider credit/budget (see modules.providers.credit_exhaustion_signals — avoid
            # matching "402" inside model slugs like claude-3-opus-20240229).
            from modules.providers.credit_exhaustion_signals import (
                error_message_indicates_provider_credit_exhaustion,
            )

            if error_message_indicates_provider_credit_exhaustion(msg):
                return ("budget", None, True)  # True = IS provider error

            # Provider rate limit patterns (ARE provider errors)
            if any(x in msg for x in ["rate limit", "too many requests", "429"]):
                return ("rate_limited", None, True)
            # Only count "quota" as provider if it's clearly provider-side
            if "quota" in msg and any(x in msg for x in ["api", "provider", "openai", "anthropic", "openrouter"]):
                return ("rate_limited", None, True)

            if any(x in msg for x in ["authentication", "unauthorized", "401", "403", "api key"]):
                return ("auth", None, True)
            if any(x in msg for x in ["timeout", "connection", "502", "503", "504", "service unavailable"]):
                return ("transient", None, True)

        except ImportError:
            pass

        return (None, None, False)

    async def _handle_provider_error(
        self,
        conversation: Conversation,
        error: Exception,
        agent: Optional[Agent] = None,
    ) -> None:
        """
        Handle provider-level errors by tracking consecutive failures
        and potentially triggering restrictions.

        This is part of the Provider Resilience System Phase 3.
        """
        error_type, retry_after_s, is_provider_error = self._classify_provider_error(error)

        if not is_provider_error:
            return

        try:
            # Increment consecutive errors
            conversation.consecutive_errors = (conversation.consecutive_errors or 0) + 1
            conversation.last_execution_error = f"{error_type}: {str(error)[:500]}"

            # Log provider health info
            provider = getattr(agent, "provider", None) if agent else None
            model = getattr(agent, "model", None) if agent else None

            logger.warning(
                f"Provider error in conversation {conversation.id}: "
                f"type={error_type}, provider={provider}, model={model}, "
                f"consecutive_errors={conversation.consecutive_errors}, "
                f"retry_after_s={retry_after_s}"
            )

            # ALWAYS record health metrics for EVERY provider failure (P1.1)
            # This enables proper circuit breaker behavior and failure attribution
            try:
                from modules.services.provider_health_service import record_provider_call

                if provider:
                    record_provider_call(
                        provider=provider,
                        model=model,
                        ecosystem_id=conversation.ecosystem_id,
                        success=False,
                        latency_ms=0,
                        error_type=error_type,
                        error_message=str(error)[:500],
                        retry_after_s=retry_after_s,
                    )
                    logger.debug(
                        f"Recorded provider health failure: {provider}/{model}, "
                        f"error_type={error_type}"
                    )
            except ImportError:
                pass
            except Exception as health_err:
                logger.debug(f"Failed to record provider health: {health_err}")

            # Check if we've exceeded the threshold for additional actions
            _cb_cfg = _resolve_llm_circuit_breaker_config(
                self.db, getattr(conversation, "ecosystem_id", None)
            )
            _threshold = int(_cb_cfg["consecutive_error_threshold"])
            if conversation.consecutive_errors >= _threshold:
                logger.warning(
                    f"Conversation {conversation.id} has {conversation.consecutive_errors} "
                    f"consecutive provider errors (threshold={_threshold})"
                )

                # TODO: Phase 5 - Integrate with ProviderRestrictionService
                # This is where automatic restrictions would be evaluated when
                # resilience system can't self-heal after repeated failures.
                logger.info(
                    f"Provider resilience: threshold exceeded for conversation {conversation.id}, "
                    f"restriction service integration pending (Phase 5)"
                )

            self.db.commit()

        except Exception as e:
            logger.debug(f"Failed to handle provider error tracking: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass

    async def _instrument_resume(
        self,
        *,
        conversation: Conversation,
        attribution_agent: Any,
        consecutive: int,
        last_error: Any,
    ) -> None:
        """One-shot log + monitoring event when an agent turn resumes after a
        recorded execution error (B1c). Best-effort; never raises into the turn.

        The cost record is tagged separately via call_context extra_metadata; this
        persists the durable LogEntry (so the resume shows on /logging instead of a
        phantom zero) and emits an AGENT_RESUMED_AFTER_ERROR monitoring event.
        """
        ecosystem_id = getattr(conversation, "ecosystem_id", None)
        agent_id = getattr(attribution_agent, "id", None)
        conversation_id = getattr(conversation, "id", None)

        # Durable LogEntry on an independent session so it survives a turn that
        # fails again (mirrors event_bus's own LogEntry persistence).
        try:
            import uuid as _uuid
            from modules.database import SessionLocal
            from modules.models import LogEntry

            _ldb = SessionLocal()
            try:
                _ldb.add(
                    LogEntry(
                        log_id=str(_uuid.uuid4()),
                        timestamp=datetime.now(timezone.utc),
                        level=20,  # INFO
                        message=(
                            f"Agent turn resuming after {consecutive} interrupted "
                            f"attempt(s): {str(last_error or '')[:200]}"
                        ),
                        logger=__name__,
                        category="task_recovery",
                        severity="info",
                        error_type="agent_resume",
                        ecosystem_id=ecosystem_id,
                        log_scope="ecosystem" if ecosystem_id is not None else "request",
                        tenant_isolated=bool(ecosystem_id),
                        agent_id=agent_id,
                        conversation_id=conversation_id,
                        operation_name="agent_resume",
                        success=True,
                        context={
                            "consecutive_errors": consecutive,
                            "last_error": str(last_error)[:500] if last_error else None,
                        },
                    )
                )
                _ldb.commit()
            finally:
                _ldb.close()
        except Exception:
            logger.debug("resume LogEntry persist failed (non-fatal)", exc_info=True)

        # Monitoring event (activity feed / metrics).
        try:
            from modules.monitoring import emit_agent_event, MonitoringEventType

            if agent_id is not None and ecosystem_id is not None:
                await emit_agent_event(
                    MonitoringEventType.AGENT_RESUMED_AFTER_ERROR,
                    agent_id=int(agent_id),
                    ecosystem_id=int(ecosystem_id),
                    conversation_id=int(conversation_id) if conversation_id else None,
                    consecutive_errors=consecutive,
                    last_error=str(last_error)[:200] if last_error else None,
                )
        except Exception:
            logger.debug("resume event emit failed (non-fatal)", exc_info=True)

    def _reset_consecutive_errors(self, conversation: Conversation) -> None:
        """
        Reset consecutive error counter on successful execution.

        This is part of the Provider Resilience System Phase 3.
        """
        if conversation.consecutive_errors and conversation.consecutive_errors > 0:
            logger.info(
                f"Resetting consecutive_errors for conversation {conversation.id} "
                f"(was {conversation.consecutive_errors})"
            )
            conversation.consecutive_errors = 0
            conversation.last_execution_error = None
            try:
                self.db.commit()
            except Exception as e:
                logger.debug(f"Failed to reset consecutive errors: {e}")

    def _clean_cot_from_content(
        self,
        content: Optional[str],
        provider: Optional[str] = None,
        model: Optional[str] = None
    ) -> tuple:
        """
        Clean chain-of-thought markers from model output using capability-driven processing.

        Uses the ResponseProcessorRegistry to determine the correct processing strategy
        based on the model's capabilities. This replaces hardcoded pattern matching with
        a scalable, capability-based approach.

        Args:
            content: Raw model output
            provider: Provider name (e.g., "openrouter", "anthropic")
            model: Model name (e.g., "openai/gpt-oss-120b", "claude-3-5-sonnet")

        Returns:
            tuple: (cleaned_content, extracted_reasoning)
            - cleaned_content: The user-visible content (just the final response)
            - extracted_reasoning: The extracted reasoning/CoT for debugging (or None)
        """
        if not content or not isinstance(content, str):
            return content, None

        try:
            from modules.conversations.response_processors import ResponseProcessorRegistry

            # Use capability-driven processing if provider/model known
            if provider and model:
                result = ResponseProcessorRegistry.process_response(content, provider, model)
                if result.was_processed:
                    logger.info(
                        "[COT_CLEANUP] Processed response using %s format "
                        "(original: %d chars, cleaned: %d chars, provider: %s, model: %s)",
                        result.format_detected, len(content), len(result.content),
                        provider, model
                    )
                return result.content, result.reasoning

            # Fallback: Try to detect format automatically for unknown models
            # Check for common CoT markers
            content_lower = content.lower()
            thinking_markers = ['<thinking>', '<think>', '</thinking>', '</think>']
            structured_markers = ['assistantfinal', 'assistantcommentary', 'analysis']

            if any(m in content_lower for m in thinking_markers):
                # Use thinking tags processor
                from modules.conversations.response_processors import ThinkingTagsProcessor
                processor = ThinkingTagsProcessor()
                result = processor.process(content)
                if result.was_processed:
                    logger.info(
                        "[COT_CLEANUP] Auto-detected thinking_tags format "
                        "(original: %d chars, cleaned: %d chars)",
                        len(content), len(result.content)
                    )
                return result.content, result.reasoning

            if any(m in content_lower for m in structured_markers):
                # Use structured CoT processor
                from modules.conversations.response_processors import StructuredCoTProcessor
                processor = StructuredCoTProcessor()
                result = processor.process(content)
                if result.was_processed:
                    logger.info(
                        "[COT_CLEANUP] Auto-detected structured_cot format "
                        "(original: %d chars, cleaned: %d chars)",
                        len(content), len(result.content)
                    )
                return result.content, result.reasoning

            # Check for ReAct-style patterns (Thought/Action/Observation/Final Answer)
            # Require multiple distinct markers to avoid false positives on legitimate content
            # that happens to contain words like "thought" or "action"
            react_marker_count = sum([
                1 if re.search(r'^\s*Thought:\s+', content, re.MULTILINE | re.IGNORECASE) else 0,
                1 if re.search(r'^\s*Action:\s+', content, re.MULTILINE | re.IGNORECASE) else 0,
                1 if re.search(r'^\s*Observation:\s*', content, re.MULTILINE | re.IGNORECASE) else 0,
                1 if re.search(r'^\s*Final\s*Answer:\s*', content, re.MULTILINE | re.IGNORECASE) else 0,
            ])
            # Only trigger if at least 2 distinct marker types are present
            if react_marker_count >= 2:
                # Use ReAct processor
                from modules.conversations.response_processors import ReActProcessor
                processor = ReActProcessor()
                result = processor.process(content)
                if result.was_processed:
                    logger.info(
                        "[COT_CLEANUP] Auto-detected react format "
                        "(original: %d chars, cleaned: %d chars)",
                        len(content), len(result.content)
                    )
                return result.content, result.reasoning

            # No CoT markers detected
            return content, None

        except Exception as e:
            logger.warning(
                "[COT_CLEANUP] Error in capability-driven processing: %s. Returning original content.",
                e
            )
            return content, None

    def _log_empty_agent_output(
        self,
        *,
        conversation: Conversation,
        agent: Agent,
        raw_content: Optional[str],
        flow: str,
        cot_cleaned: bool = False,
        original_content: Optional[str] = None,
        failure_kind: str = "empty",
    ) -> str:
        """
        Create a durable DB log entry for an unusable agent response so it
        never fails silently.

        Returns the log_id (uuid) that can be shown to users/support.

        Args:
            conversation: The conversation context
            agent: The agent that produced the empty response
            raw_content: The final content (after any cleaning)
            flow: Where in the code this was detected
            cot_cleaned: Whether CoT cleaning was applied before the empty check
            original_content: The content before CoT cleaning (if cot_cleaned=True)
            failure_kind: One of "empty" (default — no output) or
                "canned_refusal" (output was a pure safety-template apology).
                Distinguishes the two agent-quality-failure modes in logs and
                metadata so operators can tell them apart.
        """
        error_id = str(uuid.uuid4())
        try:
            from modules.models import LogEntry

            preview = (raw_content or "").strip()
            preview = preview[:200] if preview else ""

            # Build context with diagnostic info
            context_data = {
                "error_id": error_id,
                "flow": flow,
                "failure_kind": failure_kind,
                "conversation_id": getattr(conversation, "id", None),
                "agent_id": getattr(agent, "id", None),
                "raw_content_len": len(raw_content or ""),
                "raw_content_preview": preview,
            }

            # Add CoT cleaning diagnostics if applicable
            if cot_cleaned:
                context_data["cot_cleaning_applied"] = True
                context_data["original_content_len"] = len(original_content or "")
                context_data["original_content_preview"] = (original_content or "")[:500]
                context_data["diagnosis"] = "CoT cleaning may have removed all user-visible content"

            # Determine message, severity, and error_type based on cause
            severity = "high"
            if failure_kind == "canned_refusal":
                message = (
                    "Agent emitted a generic safety-template refusal "
                    "('I apologize, but I'm not able to provide that response') "
                    "with no substantive content; suppressed from delivery"
                )
                error_type = "CannedRefusalSuppressed"
            elif cot_cleaned and original_content:
                message = "Agent produced empty response after CoT cleaning (over-aggressive extraction)"
                error_type = "EmptyAgentResponse"
            else:
                message = "Agent produced empty response"
                error_type = "EmptyAgentResponse"

            log = LogEntry(
                log_id=error_id,
                timestamp=datetime.now(timezone.utc),
                level=40,  # ERROR
                message=message,
                logger=__name__,
                category="agent_error",
                severity=severity,
                error_type=error_type,
                ecosystem_id=getattr(conversation, "ecosystem_id", None),
                log_scope="ecosystem"
                if getattr(conversation, "ecosystem_id", None) is not None
                else "request",
                tenant_isolated=bool(getattr(conversation, "ecosystem_id", None)),
                agent_id=getattr(agent, "id", None),
                conversation_id=getattr(conversation, "id", None),
                provider=getattr(agent, "provider", None),
                model=getattr(agent, "model", None),
                operation_name="agent_chat",
                success=False,
                is_retryable=True,
                trace_id=get_current_trace_id(),
                has_details=bool(context_data),
                context=context_data,
            )
            self.db.add(log)
            # NOTE: committed as part of the surrounding transaction where possible.
            logger.error(
                "Empty agent response detected: error_id=%s conversation_id=%s agent_id=%s flow=%s cot_cleaned=%s",
                error_id,
                getattr(conversation, "id", None),
                getattr(agent, "id", None),
                flow,
                cot_cleaned,
            )
        except Exception as e:
            # Never block the chat flow on logging failures.
            logger.error(
                "Failed to persist LogEntry for empty agent response: conversation_id=%s agent_id=%s error=%s",
                getattr(conversation, "id", None),
                getattr(agent, "id", None),
                e,
                exc_info=True,
            )
        return error_id

    @staticmethod
    def _format_empty_agent_output_message(error_id: str, failure_kind: str = "empty") -> str:
        if failure_kind == "canned_refusal":
            return (
                "[ERROR] Agent reached for a generic safety-template apology "
                "instead of engaging; the response was suppressed before "
                "delivery.\n\n"
                f"error_id: {error_id}\n\n"
                "This is the platform reporting a failure — not the agent's "
                "intended reply. Retry the turn; if it persists, the model "
                "is defaulting to refusal under conditions that aren't covered "
                "by the platform's refusal stance."
            )
        return (
            "[ERROR] Agent returned an empty response.\n\n"
            f"error_id: {error_id}\n\n"
            "This has been logged for investigation. Please retry. If it persists, check provider quota/health and MCP server availability."
        )

    async def _ensure_graph_factory_ready(self) -> None:
        """
        Ensure the global LangGraph checkpointer is initialized before graph execution.

        Why: Celery workers run in a separate process from the API, and they may not
        have executed startup hooks that call `setup_checkpointer()`. Without this,
        scheduled tasks create conversations but fail before persisting an assistant reply.
        """
        if self.graph_factory is not None:
            return

        try:
            from modules.conversations.checkpointer import (
                checkpointer_saver_backend_is_closed,
                get_checkpointer,
                reset_checkpointer,
                setup_checkpointer,
            )

            try:
                cp = get_checkpointer()

                # Celery workers (and other long-lived processes) can hold onto a checkpointer
                # whose underlying psycopg connection was invalidated after a DB reset/restart.
                #
                # In that case LangGraph throws: OperationalError: the connection is closed
                #
                # Detect that condition proactively and re-initialize the singleton.
                try:
                    if checkpointer_saver_backend_is_closed(cp):
                        raise RuntimeError("LangGraph checkpointer backend is closed")
                    # Celery tasks frequently enter through fresh asyncio.run()
                    # loops. setup_checkpointer() is intentionally cheap when
                    # already bound to this loop, and recycles the singleton
                    # when LangGraph's AsyncPostgresSaver would otherwise carry
                    # an asyncio.Lock from a previous loop.
                    await setup_checkpointer()
                except Exception:
                    # If we can't introspect safely, fall back to re-init below.
                    raise
            except Exception:
                # Fail fast: graph execution must not proceed without a durable checkpointer,
                # otherwise scheduled/system conversations can silently "work" without persisting
                # state, leaving one-message conversations and confusing UI behavior.
                try:
                    await reset_checkpointer()
                except Exception:
                    # Best-effort reset; setup below will still try to create a usable instance.
                    pass
                await setup_checkpointer()
        except Exception:
            # Fail fast: callers should surface the error (and our notification/timeline hooks
            # should capture it) rather than silently degrading execution.
            raise

        self.graph_factory = GraphFactory(self.db)
        self._graph_cache.clear()  # Clear the GraphCache on factory reset
    
    async def _check_agent_quota(
        self,
        agent_id: int,
        ecosystem_id: int,
        user_initiated: bool = False,
        conversation_type: str = "user-agent",
        triggering_actor_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Check if agent has quota to respond in a conversation.
        
        ACTOR MODEL:
        ============
        This method distinguishes between:
        - `user_initiated`: Whether a human triggered this action
        - `conversation_type`: The type of conversation (user-agent, agent-agent, etc.)
        - `triggering_actor_type`: The actual actor type that triggered this turn ("user", "agent", "system")
        
        Different actor types may have different quota pools and rate limits:
        - Human-initiated: CRITICAL priority, more lenient limits
        - Agent-initiated: NORMAL priority, standard limits
        - System-initiated: BACKGROUND priority, tighter limits
        
        Args:
            agent_id: Agent ID
            ecosystem_id: Ecosystem ID
            user_initiated: Whether this is a user-initiated message
            conversation_type: Type of conversation
            triggering_actor_type: The actor type that triggered this turn
            
        Returns:
            Dict with allowed, reason, cost, exempt fields
        """
        try:
            from modules.resource_management.action_costs import get_action_cost_service
            from modules.resource_management.quota_manager import QuotaManager
            from modules.conversations.actor_envelope import is_autonomous_conversation
            
            cost_service = get_action_cost_service()
            
            # Determine if this is autonomous (agent-only) or involves humans
            is_autonomous = is_autonomous_conversation(conversation_type)
            
            agent = self.db.query(Agent).get(agent_id)
            metadata = metadata if isinstance(metadata, dict) else {}
            scheduled_task = bool(
                metadata.get("scheduled_task")
                or metadata.get("response_reason") == "scheduled_task"
                or metadata.get("source") == "scheduled_task"
            )
            workflow_slug = metadata.get("workflow_slug") or metadata.get("workflow")
            task_type = metadata.get("task_type")

            # Build context for exemption check with full actor information
            context = {
                "user_initiated": user_initiated,
                "explicit_user_request": False,  # Tool requests are handled separately
                # agent↔agent + multi-party conversations should be costed distinctly if configured
                "agent_to_agent": is_autonomous,
                "scheduled_task": scheduled_task,
                "platform_agent_response": bool(getattr(agent, "is_platform_agent", False)),
                "workflow_slug": workflow_slug,
                "workflow_execution_id": metadata.get("workflow_execution_id"),
                "task_type": task_type,
                # Actor metadata for more granular quota decisions
                "triggering_actor_type": triggering_actor_type or ("user" if user_initiated else "agent"),
                "is_autonomous": is_autonomous,
            }
            try:
                from modules.seeding_gate import is_in_warmup_period, is_seeding_in_progress

                if is_seeding_in_progress():
                    context["seeding_in_progress"] = True
                if is_in_warmup_period():
                    context["warmup_in_progress"] = True
            except Exception:
                pass
            
            # Get cost with exemption check
            cost_result = cost_service.get_cost_with_exemption_check(
                ecosystem_id=ecosystem_id,
                action_type="message",
                context=context,
                db=self.db
            )
            
            # If exempt, allow without quota check — but still bump the
            # rate-limit counters so the activity shows up in dashboards.
            # Policy: "exempt" means "don't block", not "invisible".
            if cost_result.exempt:
                logger.debug(
                    f"Agent {agent_id} message exempt from quota: {cost_result.exempt_reason}"
                )
                try:
                    QuotaManager(self.db).record_exempt_action(
                        agent_id=agent_id,
                        action_type="message",
                        context={
                            "conversation_type": conversation_type,
                            "scheduled_task": scheduled_task,
                            "workflow_slug": workflow_slug,
                        },
                        exempt_reason=cost_result.exempt_reason,
                    )
                except Exception as e:
                    logger.debug(
                        f"Failed to record exempt action count for agent {agent_id}: {e}"
                    )
                return {
                    "allowed": True,
                    "reason": "exempt",
                    "cost": 0,
                    "exempt": True,
                    "exempt_reason": cost_result.exempt_reason
                }
            
            # Check quota using sync method
            quota_manager = QuotaManager(self.db)
            quota_result = quota_manager.check_action_allowed_sync(
                agent_id=agent_id,
                action_type="message",
                context={
                    "conversation_type": conversation_type,
                    "scheduled_task": scheduled_task,
                    "platform_agent_response": bool(getattr(agent, "is_platform_agent", False)),
                    "workflow_slug": workflow_slug,
                    "workflow_execution_id": metadata.get("workflow_execution_id"),
                    "task_type": task_type,
                    "agent_to_agent": is_autonomous,
                    "seeding_in_progress": context.get("seeding_in_progress"),
                    "warmup_in_progress": context.get("warmup_in_progress"),
                },
                estimated_cost=cost_result.cost
            )
            
            return {
                "allowed": quota_result.allowed,
                "reason": quota_result.reason,
                "cost": cost_result.cost,
                "exempt": False,
                "remaining_quota": quota_result.remaining_quota,
                "retry_after": quota_result.retry_after
            }
            
        except Exception as e:
            logger.error(f"Failed to check agent quota for {agent_id}: {e}")
            # On error, allow execution but log warning
            return {"allowed": True, "reason": "quota_check_failed", "cost": 0, "exempt": False}
    
    async def _record_message_cost(
        self,
        agent_id: int,
        action_type: str,
        cost: int,
        conversation_id: Optional[int] = None,
        total_tokens: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> None:
        """
        Record action point cost for a message.

        When `total_tokens` is supplied, the effective deduction is
        `max(cost, token_based_cost)` — the upfront static charge stays in
        place for short turns, but large completions get scaled by token
        count. Without this, a 50,000-token autonomous completion costs the
        same 1 point as a one-line response. Honors the user's "as a last
        resort token cost should convert to action points" guidance.

        The token→point conversion goes through `resolve_cost_with_fallback`
        so the rate (TOKENS_PER_ACTION_POINT) is centrally tunable.
        """
        try:
            from modules.resource_management.quota_manager import QuotaManager

            effective_cost = max(1, int(cost))

            if total_tokens and total_tokens > 0 and ecosystem_id is not None:
                try:
                    from modules.resource_management.action_costs import (
                        resolve_cost_with_fallback,
                    )
                    token_resolved = resolve_cost_with_fallback(
                        ecosystem_id,
                        action_type,
                        estimated_tokens=total_tokens,
                        db=self.db,
                    )
                    if not token_resolved.exempt:
                        token_cost = max(1, token_resolved.cost)
                        if token_cost > effective_cost:
                            logger.info(
                                "quota.message_token_scaling agent=%s "
                                "static_cost=%s token_cost=%s tokens=%s",
                                agent_id,
                                effective_cost,
                                token_cost,
                                total_tokens,
                            )
                            effective_cost = token_cost
                except Exception as e:
                    logger.debug(
                        "Token-based cost scaling failed for agent %s: %s",
                        agent_id,
                        e,
                    )

            quota_manager = QuotaManager(self.db)

            result = quota_manager.deduct_action_points(
                agent_id=agent_id,
                action_type=action_type,
                cost=effective_cost,
                action_details={
                    "conversation_id": conversation_id,
                    "total_tokens": total_tokens,
                },
                reasoning=f"Message in conversation {conversation_id}"
                + (f" ({total_tokens} tokens)" if total_tokens else ""),
            )

            logger.debug(
                f"Recorded {effective_cost} action points for {action_type} "
                f"(agent {agent_id}, remaining: {result.get('remaining_quota', 'unknown')})"
            )

        except Exception as e:
            logger.error(f"Failed to record message cost for agent {agent_id}: {e}")
    
    async def execute_turn(
        self,
        conversation: Conversation,
        user_message: str,
        user: Optional[User] = None,  # ✅ FIXED: Made optional for agent-only conversations
        metadata: Optional[Dict[str, Any]] = None,
        priority: LLMPriority = LLMPriority.CRITICAL,  # Interactive chat defaults to CRITICAL
        persist_user_message: bool = True,
        source_user_message_id: Optional[int] = None,
        agent_override: Optional["Agent"] = None,  # Explicit agent to use instead of conversation.agent
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Execute a conversation turn (user message + agent response).

        Args:
            conversation: Conversation database model
            user_message: User's message content
            user: User database model (optional for agent-only conversations)
            metadata: Optional metadata for the message
            priority: LLM priority level (defaults to CRITICAL for interactive chat)
            agent_override: Optional agent to use instead of conversation's primary agent.
                           Used by background services (e.g., Curator) that need a specific
                           agent to respond within an existing conversation context.

        Yields:
            Stream chunks from LangGraph execution
        """
        # Set priority context for all LLM calls within this turn
        # CRITICAL priority ensures interactive chat is never blocked by background tasks
        # Set per-call attribution for the litellm_cost_callback so every
        # litellm.completion that fires during this turn (including the
        # ones LangChain's ChatLiteLLM makes directly) writes a
        # UnifiedCostRecord tagged with this conversation/agent/ecosystem.
        # Workflow/skill execution IDs and platform-agent flag are also set
        # here so the callback row carries them; that's why the explicit
        # post-save record_usage in save_messages was removed (it had been
        # double-counting).
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.providers.litellm_cost_callback import call_context as _llm_cost_call_context
        from modules.conversations.consent_gate import check_agent_consent_or_raise

        attribution_agent = agent_override or getattr(conversation, "agent", None)

        # Consent gate — an agent does not act until consent is granted or
        # explicitly overridden. The carve-out for in_progress agents
        # (allow activity inside their own onboarding conversation) is
        # handled inside the helper. Raises AgentConsentNotGrantedError;
        # callers translate to HTTP 403 / scheduler deferral / log entry.
        # Bootstrap agents bypass via agent.consent_required=False.
        if attribution_agent is not None and self.db is not None:
            check_agent_consent_or_raise(
                attribution_agent,
                conversation=conversation,
                db=self.db,
            )

        # Workflow / skill execution attribution: read from conversation
        # metadata or the per-turn metadata. Either may be None for
        # standalone chat turns.
        _conv_meta = getattr(conversation, "conversation_metadata", None) or {}
        _turn_meta = metadata or {}
        def _coerce_int(v):
            try:
                return int(v) if v is not None else None
            except (TypeError, ValueError):
                return None
        _workflow_exec_id = _coerce_int(
            _conv_meta.get("workflow_execution_id")
            or _turn_meta.get("workflow_execution_id")
        )
        _skill_exec_id = _coerce_int(
            _conv_meta.get("skill_execution_id")
            or _turn_meta.get("skill_execution_id")
        )

        # Platform agent: a system agent from the admin ecosystem invoked by
        # a different ecosystem. The cost row is attributed to the agent's
        # home ecosystem (admin) but `initiating_ecosystem_id` records who
        # triggered it for subscription-billing purposes.
        _is_platform_agent = bool(
            attribution_agent is not None
            and getattr(attribution_agent, "is_platform_agent", False)
            and getattr(attribution_agent, "ecosystem_id", None) == ADMIN_ECOSYSTEM_ID
            and getattr(conversation, "ecosystem_id", None) != ADMIN_ECOSYSTEM_ID
        )
        _initiating_ecosystem = (
            getattr(conversation, "ecosystem_id", None) if _is_platform_agent else None
        )

        # Resume-after-bug instrumentation (B1c): if this turn is resuming after a
        # recorded execution error, attribute its cost record to the resume (so
        # retry-waste is visible, not a phantom zero) and emit a one-shot log +
        # monitoring event. consecutive_errors is set by a prior failed turn and
        # cleared on success by _reset_consecutive_errors, so it is still set here
        # at the start of the resuming turn.
        from modules.conversations.resume_instrumentation import (
            build_resume_cost_tags as _build_resume_cost_tags,
        )
        _resume_extra = _build_resume_cost_tags(conversation, _conv_meta)
        if _resume_extra:
            try:
                await self._instrument_resume(
                    conversation=conversation,
                    attribution_agent=attribution_agent,
                    consecutive=int(_resume_extra.get("resume_attempt") or 0),
                    last_error=getattr(conversation, "last_execution_error", None),
                )
            except Exception:
                logger.debug("resume instrumentation failed (non-fatal)", exc_info=True)

        # Operating-mode cost attribution (A7b): if this turn runs in a mode, tag
        # its cost record with the mode slug so per-mode spend is visible in cost
        # analytics (not a phantom zero). Uses the same resolver the runtime used
        # to scope tools (graph_factory) and inject posture (prompt builder), so
        # the tag reflects the mode actually applied; fail-closed (None when no/
        # forbidden mode). Transition events (enter/exit) live with enter_mode (A6).
        _mode_extra = None
        try:
            if attribution_agent is not None and self.db is not None:
                from modules.conversations.operating_mode_resolver import (
                    resolve_operating_mode,
                )
                from modules.conversations.mode_instrumentation import (
                    build_mode_cost_tags,
                )

                _active_mode = resolve_operating_mode(
                    self.db, attribution_agent, _conv_meta, conversation
                )
                _mode_extra = build_mode_cost_tags(_active_mode)
        except Exception:
            logger.debug("operating-mode cost tagging failed (non-fatal)", exc_info=True)

        # Merge resume + mode attribution into one extra_metadata blob (None when
        # neither applies — unchanged behavior for an ordinary turn).
        _extra_metadata = {**(_resume_extra or {}), **(_mode_extra or {})} or None

        # Tag autonomous spend so cost reporting can separate ambient/autonomous
        # burn from interactive turns (lands in request_metadata.is_autonomous on
        # every cost row for this turn). Computed the same way as the turn's actor
        # envelope above; best-effort so it never affects the turn.
        try:
            from modules.conversations.actor_envelope import is_autonomous_conversation
            if is_autonomous_conversation(getattr(conversation, "conversation_type", None)):
                _extra_metadata = {**(_extra_metadata or {}), "is_autonomous": True}
        except Exception:
            logger.debug("autonomous cost tagging failed (non-fatal)", exc_info=True)

        async with priority_context(priority, source="execute_turn"):
            with _llm_cost_call_context(
                ecosystem_id=getattr(conversation, "ecosystem_id", None),
                agent_id=getattr(attribution_agent, "id", None),
                conversation_id=getattr(conversation, "id", None),
                workflow_execution_id=_workflow_exec_id,
                skill_execution_id=_skill_exec_id,
                initiating_ecosystem_id=_initiating_ecosystem,
                is_platform_agent_call=_is_platform_agent,
                extra_metadata=_extra_metadata,
            ):
                # Session-poisoning guard: if ANY exception escapes the turn
                # impl (LLM rate limit, provider disconnect, runtime error),
                # the SQLAlchemy session may be left in InFailedSqlTransaction
                # state — every subsequent query on that session fails with
                # "current transaction is aborted, commands ignored until end
                # of transaction block" until eventual close. This was the
                # secondary cascade visible in worker logs after the FOR
                # UPDATE hang was fixed. Guaranteeing rollback-on-exception
                # here means downstream code in the same worker (Summarizer
                # continuation, vector search, analytics) sees a clean
                # session.
                try:
                    async for chunk in self._execute_turn_impl(
                        conversation,
                        user_message,
                        user,
                        metadata,
                        priority,
                        persist_user_message=persist_user_message,
                        source_user_message_id=source_user_message_id,
                        agent_override=agent_override,
                    ):
                        yield chunk
                except Exception:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                    raise

    # =========================================================================
    # EXTRACTED GATE METHODS (Phase 2 Refactoring)
    # Each returns None if OK, or dict with error event if blocked
    # =========================================================================

    def _check_context_reset_gate(
        self,
        conversation: Conversation,
        persist_user_message: bool,
    ) -> Optional[Dict[str, Any]]:
        """
        Section 1: Context Reset Gate.
        Block concurrent sends during context reset summarization.

        Returns:
            None if OK to proceed, error dict if blocked.
        """
        try:
            from modules.conversations.context_reset import is_context_reset_in_progress

            if persist_user_message and is_context_reset_in_progress(conversation):
                return {
                    "type": "error",
                    "error": "Conversation is being summarized for context management. Please wait and try again.",
                    "conversation_id": int(conversation.id),
                    "code": "CONTEXT_RESET_IN_PROGRESS",
                }
        except Exception as e:
            # Fail open: do not break chat if we cannot check safely.
            logger.warning(
                f"[CONTEXT_RESET_CHECK] Failed to check context reset status for "
                f"conversation {conversation.id}: {e}",
                exc_info=True
            )
        return None

    def _check_ecosystem_agent_active(
        self,
        conversation: Conversation,
        turn_metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Section 1.5: Ecosystem & Agent Active Check.
        Block conversation if ecosystem or agent is inactive.

        Onboarding nuance: an agent that's still in its onboarding flow
        (awaiting_onboarding=True) is intentionally is_active=False until
        consent finishes. The onboarding service chats with that agent to
        run the consent dialog — so we need to distinguish "still in
        onboarding" from "disabled by integrity" and let onboarding turns
        through. Without this, the May 2026 reset produced 37
        `[CONVERSATION_BLOCKED]` error log entries (logger.error) for
        agents that were minutes away from being activated cleanly.

        Args:
            conversation: Conversation database model
            turn_metadata: Per-turn metadata from execute_turn. We look for
                `onboarding_turn=True` to bypass the disabled check.

        Returns:
            None if OK to proceed, error dict if blocked.
        """
        from modules.models import Ecosystem, Agent as AgentModel

        meta = turn_metadata or {}
        is_onboarding_turn = bool(meta.get("onboarding_turn"))

        # Check ecosystem is active
        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == conversation.ecosystem_id
        ).first()
        if ecosystem and not ecosystem.is_active:
            error_msg = (
                f"Ecosystem '{ecosystem.name}' is inactive. "
                f"This usually means the ecosystem failed integrity checks. "
                f"Please contact an administrator."
            )
            logger.error(
                f"[CONVERSATION_BLOCKED] {error_msg} | "
                f"conversation_id={conversation.id} | ecosystem_id={ecosystem.id}"
            )
            return {
                "type": "error",
                "error": error_msg,
                "conversation_id": int(conversation.id),
                "code": "ECOSYSTEM_INACTIVE",
            }

        # Check agent is enabled
        agent_check = self.db.query(AgentModel).filter(
            AgentModel.id == conversation.agent_id
        ).first()
        if agent_check and not agent_check.enabled:
            agent_in_onboarding = bool(getattr(agent_check, "awaiting_onboarding", False))

            # Onboarding turn invoked BY the onboarding service: this is the
            # one path that legitimately needs to chat with an inactive
            # agent. Wave it through silently.
            if is_onboarding_turn and agent_in_onboarding:
                return None

            # Agent is awaiting onboarding but we're not in an onboarding
            # turn — return a distinct, informative code at info level so
            # the schedulers/callers can recognize this as a pre-activation
            # state and back off, rather than treating it like a failed
            # integrity check.
            if agent_in_onboarding:
                info_msg = (
                    f"Agent '{agent_check.name}' is still in onboarding "
                    f"(awaiting_onboarding=True). Skipping turn; agent will "
                    f"accept conversations once activation completes."
                )
                logger.info(
                    f"[CONVERSATION_DEFERRED] {info_msg} | "
                    f"conversation_id={conversation.id} | agent_id={agent_check.id}"
                )
                return {
                    "type": "error",
                    "error": info_msg,
                    "conversation_id": int(conversation.id),
                    "code": "AGENT_AWAITING_ONBOARDING",
                }

            error_msg = (
                f"Agent '{agent_check.name}' is currently disabled. "
                f"This usually means the agent failed integrity checks. "
                f"Please contact an administrator."
            )
            logger.error(
                f"[CONVERSATION_BLOCKED] {error_msg} | "
                f"conversation_id={conversation.id} | agent_id={agent_check.id}"
            )
            return {
                "type": "error",
                "error": error_msg,
                "conversation_id": int(conversation.id),
                "code": "AGENT_DISABLED",
            }

        return None

    def _check_budget_enforcement(
        self,
        conversation: Conversation,
    ) -> Optional[Dict[str, Any]]:
        """
        Section 1.51: Budget Enforcement Check.
        Block conversation if ecosystem has exceeded budget limits OR
        if the projected cost of this turn would push it over.

        Phase 1.3 of the resource-governance plan: in addition to the
        cumulative `check_budget_allowed` (which only blocks
        already-exceeded budgets), we now do a pre-flight
        projection-based reservation. This catches the case where many
        parallel turns each pass the cumulative check (budget shows
        room) but together would exceed the cap. See
        docs/architecture/RESOURCE_GOVERNANCE_PLAN.md.

        Returns:
            None if OK to proceed, error dict if blocked.
        """
        try:
            from modules.services.budget_enforcement_service import BudgetEnforcementService
            from modules.seeding_gate import is_seeding_in_progress

            # Ecosystem USD budget must not block platform seed / bootstrap LLM work.
            if is_seeding_in_progress():
                return None

            budget_service = BudgetEnforcementService(self.db)

            # Layer 1 (existing): cumulative-spend check. Catches the
            # "already exceeded" case.
            budget_allowed, budget_reason = budget_service.check_budget_allowed(
                conversation.ecosystem_id
            )
            if not budget_allowed:
                return self._build_budget_blocked_error(
                    conversation, budget_reason, "BUDGET_EXCEEDED"
                )

            # Layer 2 (Phase 1.3 + 1.4): pre-flight projection +
            # reservation held across the LLM call lifecycle.
            #
            # Estimate this turn's cost and reserve it; if the
            # reservation would push us over, block now rather than
            # letting the call proceed and overrun.
            #
            # Phase 1.4: instead of releasing immediately, we stash
            # the reservation_id on the active call_context so the
            # cost callback (UnifiedCostService.record_usage) settles
            # it with the actual cost. The reservation is HELD across
            # the LLM call, so a second concurrent turn that arrives
            # mid-call sees the reservation in the per-ecosystem total
            # and gets blocked if its own estimate would push over.
            #
            # If the reservation never settles (LLM call crashes
            # without firing the cost callback), the 60s TTL janitor
            # reclaims the held capacity.
            agent_id = getattr(conversation, "agent_id", None)
            estimated = budget_service.estimate_chat_call_cost(
                ecosystem_id=conversation.ecosystem_id,
                agent_id=agent_id,
            )
            reservation = budget_service.reserve(
                ecosystem_id=conversation.ecosystem_id,
                agent_id=agent_id,
                estimated_cost_usd=estimated,
            )
            if not reservation.granted:
                return self._build_budget_blocked_error(
                    conversation, reservation.reason, "BUDGET_PROJECTED_EXCEED"
                )
            # Phase 1.4: stash the reservation_id on the active
            # call_context so the cost callback can settle it. We
            # mutate the dict in place (call_context() set a dict
            # earlier in execute_turn; mutations are visible to the
            # callback because it reads the same dict).
            try:
                from modules.providers.litellm_cost_callback import get_call_context
                ctx = get_call_context()
                if isinstance(ctx, dict) and reservation.reservation_id:
                    ctx["budget_reservation_id"] = reservation.reservation_id
            except Exception:
                # If the context plumbing fails, the reservation will
                # be cleaned up by the TTL janitor. Fail open.
                pass
        except Exception as e:
            # Fail open: do not break chat if budget check fails
            logger.error(
                f"[BUDGET_CHECK] Failed to check budget for ecosystem "
                f"{conversation.ecosystem_id}: {e}",
                exc_info=True
            )
        return None

    def _build_budget_blocked_error(
        self,
        conversation: Conversation,
        reason: str,
        code: str,
    ) -> Dict[str, Any]:
        """Shared blocked-response shape for both cumulative and
        projection-based budget blocks.

        Phase 6.4 (resource-governance): when the underlying reason is
        the kind of pause a hobby-project operator can actually resolve
        — credits exhausted, halt active, daily/monthly cap hit — also
        splice in the canonical ``paused/retryable/reason`` shape that
        the memory MCP server already returns
        (``modules/services/credit_pause.py``). The existing fields
        stay verbatim so downstream consumers that key off ``code`` /
        ``budget_reason`` keep working; pause-aware clients can now
        recognise the same shape they get from a paused memory write.
        """
        from modules.services.credit_pause import enrich_chat_error_with_pause_shape

        error_msg = (
            f"API calls blocked due to budget constraints: {reason}. "
            f"Please contact an administrator to increase the budget "
            f"or wait for the next period."
        )
        logger.warning(
            f"[BUDGET_BLOCKED] conversation_id={conversation.id} | "
            f"ecosystem_id={conversation.ecosystem_id} | code={code} | reason={reason}"
        )
        error_event: Dict[str, Any] = {
            "type": "error",
            "error": error_msg,
            "conversation_id": int(conversation.id),
            "code": code,
            "budget_reason": reason,
        }
        # Budget-block reasons from BudgetEnforcementService — "Budget
        # halted: <reason>", "Daily budget exceeded: ...", "Monthly
        # budget exceeded: ..." — all match the credit_pause vocabulary
        # and therefore get the structured pause fields. Generic
        # exceptions surfaced through this builder won't match and stay
        # as plain errors.
        return enrich_chat_error_with_pause_shape(error_event, reason)

    def _check_circuit_breaker(
        self,
        conversation: Conversation,
    ) -> Optional[Dict[str, Any]]:
        """
        Section 1.52: Circuit Breaker Check.
        Block conversation if too many consecutive provider failures.

        Returns:
            None if OK to proceed, error dict if blocked.
        """
        consecutive_errors = conversation.consecutive_errors or 0
        _cb_cfg = _resolve_llm_circuit_breaker_config(
            self.db, getattr(conversation, "ecosystem_id", None)
        )
        _threshold = int(_cb_cfg["consecutive_error_threshold"])
        _base = float(_cb_cfg["cooldown_base_seconds"])
        _mult = float(_cb_cfg["cooldown_multiplier"])
        _cap = float(_cb_cfg["cooldown_max_seconds"])
        if consecutive_errors >= _threshold:
            # Exponential backoff: base * multiplier^(errors_over_threshold), capped.
            cooldown_seconds = min(
                _base * (_mult ** (consecutive_errors - _threshold)), _cap
            )

            # Check if we're still in cooldown period
            last_error_time = conversation.updated_at
            if last_error_time:
                now = datetime.now(timezone.utc)
                # Handle naive datetime from DB
                if last_error_time.tzinfo is None:
                    last_error_time = last_error_time.replace(tzinfo=timezone.utc)
                elapsed = (now - last_error_time).total_seconds()

                if elapsed < cooldown_seconds:
                    remaining = int(cooldown_seconds - elapsed)
                    error_msg = (
                        f"This conversation has experienced {consecutive_errors} consecutive "
                        f"provider failures. Cooling down for {remaining} more seconds to prevent "
                        f"resource waste. The provider may be temporarily unavailable."
                    )
                    logger.warning(
                        f"[CIRCUIT_BREAKER] Blocking conversation {conversation.id}: "
                        f"consecutive_errors={consecutive_errors}, cooldown_remaining={remaining}s"
                    )
                    return {
                        "type": "error",
                        "error": error_msg,
                        "conversation_id": int(conversation.id),
                        "code": "CIRCUIT_BREAKER_OPEN",
                        "consecutive_errors": consecutive_errors,
                        "cooldown_remaining": remaining,
                    }
                else:
                    # Cooldown passed - allow retry but log warning
                    logger.info(
                        f"[CIRCUIT_BREAKER] Allowing retry for conversation {conversation.id} "
                        f"after {elapsed:.0f}s cooldown (had {consecutive_errors} errors)"
                    )
        return None

    def _check_session_lifecycle(
        self,
        conversation: Conversation,
    ) -> Tuple[Optional[Dict[str, Any]], bool]:
        """
        Section 1.55: Session Lifecycle Check.
        Check if session is active and hasn't exceeded limits.

        Returns:
            Tuple of (error_or_event_dict, should_return).
            - If should_return is True, caller should yield the dict and return.
            - If should_return is False and dict is not None, caller should yield but continue.
        """
        try:
            from modules.services.session_manager import (
                get_session_manager,
                SessionStatus,
                EndReason,
            )

            session_mgr = get_session_manager(self.db)

            # Check if session is not active (already ended, transferred, etc.)
            if conversation.session_status != SessionStatus.ACTIVE.value:
                status_messages = {
                    SessionStatus.COMPLETED.value: "This conversation has been completed.",
                    SessionStatus.TERMINATED.value: "This conversation has been terminated.",
                    SessionStatus.TRANSFERRED.value: "This conversation has been transferred.",
                    SessionStatus.EXPIRED.value: "This conversation has expired due to inactivity.",
                    SessionStatus.PAUSED.value: "This conversation is currently paused.",
                }
                error_msg = status_messages.get(
                    conversation.session_status,
                    f"This conversation is in status '{conversation.session_status}' and cannot accept new messages."
                )
                logger.info(
                    f"[SESSION_BLOCKED] Conversation {conversation.id} rejected: "
                    f"session_status={conversation.session_status}"
                )
                return {
                    "type": "error",
                    "error": error_msg,
                    "conversation_id": int(conversation.id),
                    "code": "SESSION_NOT_ACTIVE",
                    "session_status": conversation.session_status,
                }, True

            # Check if session has exceeded any limits (max_turns, max_duration, idle_timeout)
            should_end, end_reason, end_message = session_mgr.check_session_limits(conversation)
            if should_end:
                # End the session with the detected reason
                session_mgr.end_session(
                    conversation,
                    reason=end_reason,
                    ended_by_type="system",
                    commit=True,
                )
                logger.info(
                    f"[SESSION_ENDED] Conversation {conversation.id} auto-ended: "
                    f"reason={end_reason}, message={end_message}"
                )
                return {
                    "type": "session_ended",
                    "reason": end_reason,
                    "message": end_message,
                    "conversation_id": int(conversation.id),
                    "code": "SESSION_LIMIT_EXCEEDED",
                }, True

        except ImportError:
            # Session manager not available (shouldn't happen in normal operation)
            logger.warning(
                f"[SESSION_CHECK] SessionManager not available for conversation {conversation.id}"
            )
        except Exception as e:
            # Fail open: don't block conversation if session check fails
            logger.warning(
                f"[SESSION_CHECK] Session limit check failed for conversation {conversation.id}: {e}",
                exc_info=True
            )
        return None, False

    async def _check_provider_health(
        self,
        agent: Agent,
        conversation: Conversation,
    ) -> Tuple[List[Dict[str, Any]], bool, Agent]:
        """
        Section 2.5: Provider Health Check.
        Check circuit breaker and attempt fallback if needed.

        Returns:
            Tuple of (events_to_yield, should_return, agent).
            - events_to_yield: List of events to yield.
            - should_return: True if caller should return after yielding.
            - agent: The agent (may be modified with fallback provider).
        """
        try:
            from modules.services.provider_health_service import (
                is_provider_healthy,
                ProviderHealthService,
            )

            provider = agent.provider
            model = agent.model
            ecosystem_id = conversation.ecosystem_id

            if not provider or is_provider_healthy(provider, model, ecosystem_id):
                return [], False, agent

            logger.warning(
                f"[PROVIDER_HEALTH] Provider {provider}/{model} circuit OPEN, attempting fallback"
            )

            # Coordinated in-band fallback. The old in-band fallback was disabled
            # because the lookup returned a bare provider NAME with no matching
            # model, so swapping `agent.provider` while `agent.model` still
            # pointed at e.g. `deepseek/deepseek-v4-flash` produced
            # `BadRequestError: invalid model ID`. `resolve_healthy_text_route`
            # returns a fully *coordinated* {provider, model} pair (the highest
            # priority healthy route in the cascade — typically the ecosystem's
            # local text_generation default), so it is safe.
            #
            # We do not mutate the agent here (that risked persisting the swap
            # and served stale cached graphs). Instead we let the turn proceed:
            # the graph factory's health-aware resolution reroutes this agent to
            # the healthy route at build time. Invalidate any graph cached
            # against the now-dead provider so it rebuilds on the healthy route.
            try:
                from modules.providers.unified_model_resolver import (
                    resolve_healthy_text_route,
                )

                healthy_route = resolve_healthy_text_route(
                    ecosystem_id, agent_id=agent.id
                )
            except Exception:
                logger.debug(
                    "[PROVIDER_HEALTH] healthy-route resolution failed",
                    exc_info=True,
                )
                healthy_route = None

            if healthy_route and (healthy_route[0], healthy_route[1]) != (provider, model):
                logger.warning(
                    "[PROVIDER_HEALTH] Provider %s/%s circuit OPEN for agent %s; "
                    "rerouting turn to healthy coordinated route %s/%s",
                    provider, model, agent.id, healthy_route[0], healthy_route[1],
                )
                try:
                    self.invalidate_graph_cache(conversation.id, agent.id)
                except Exception:
                    logger.debug(
                        "[PROVIDER_HEALTH] graph cache invalidation failed",
                        exc_info=True,
                    )
                return [], False, agent

            # No healthy fallback route available - block with helpful message
            health_service = ProviderHealthService(self.db)
            provider_circuit_state = health_service.get_circuit_state(provider, None, None)
            circuit_state = (
                provider_circuit_state
                if provider_circuit_state.state.value != "closed"
                else health_service.get_circuit_state(provider, model, ecosystem_id)
            )

            if circuit_state.last_error_type == "rate_limited":
                error_msg = f"The AI provider ({provider}) is currently rate limited. Please wait."
                if circuit_state.can_attempt_recovery:
                    error_msg += " The system is attempting to recover."
            elif circuit_state.last_error_type == "budget":
                error_msg = (
                    f"The AI provider ({provider}) is out of credits or billing capacity. "
                    "Background automation is paused until the provider budget is restored."
                )
            elif circuit_state.last_error_type == "auth":
                error_msg = f"The AI provider ({provider}) has an authentication issue."
            else:
                error_msg = f"The AI provider ({provider}) is temporarily unavailable."

            logger.error(
                f"[PROVIDER_HEALTH] No healthy provider for conversation {conversation.id}"
            )

            return [
                {"type": "message", "content": error_msg, "conversation_id": conversation.id, "is_delta": False},
                {
                    "type": "provider_unavailable",
                    "provider": provider,
                    "model": model,
                    "circuit_state": circuit_state.state.value,
                    "last_error_type": circuit_state.last_error_type,
                    "can_attempt_recovery": circuit_state.can_attempt_recovery,
                    "conversation_id": conversation.id,
                },
                {"type": "streaming_complete", "message_id": None, "success": False,
                 "conversation_id": conversation.id, "error": "provider_unavailable"},
            ], True, agent

        except ImportError:
            logger.debug("[PROVIDER_HEALTH] Service not available")
        except Exception as e:
            logger.warning(f"[PROVIDER_HEALTH] Health check failed: {e}")

        return [], False, agent

    def _select_agent_for_turn(
        self,
        conversation: Conversation,
        user_message: str,
        agent_override: Optional[Agent],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Agent, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """
        Section 2: Agent Selection (Override > Mention > Primary).
        Determine which agent should respond to this turn.

        Returns:
            Tuple of (agent, routing_event, mentions).
            - agent: The agent to use for this turn.
            - routing_event: Optional routing metadata event to yield.
            - mentions: Parsed mention data from user message (or None if no mentions).
        """
        # Priority 1: Explicit agent override
        if agent_override is not None:
            logger.info(
                f"[AGENT_OVERRIDE] Using agent '{agent_override.name}' (ID: {agent_override.id}) "
                f"instead of conversation agent {conversation.agent_id}"
            )
            # Emit a routing event so downstream message-save attribution
            # reflects the actual cause ("override") instead of being
            # lumped in with user-driven @mentions.
            override_event = {
                "type": "routing_metadata",
                "routed_agent": {
                    "agent_id": agent_override.id,
                    "agent_name": agent_override.name,
                    "agent_slug": agent_override.slug,
                    "original_agent_id": conversation.agent_id,
                    "routing_reason": "override",
                },
            }
            return agent_override, override_event, None

        # Priority 1.5: Onboarding automated turns — ecosystem summaries embed
        # @slug peer listings; mention routing must not hijack the subject.
        if isinstance(metadata, dict) and metadata.get("onboarding_turn"):
            subject_agent_id = metadata.get("subject_agent_id")
            if subject_agent_id:
                from modules.models import Agent as AgentModel

                subject_agent = self.db.query(AgentModel).filter_by(
                    id=int(subject_agent_id),
                    ecosystem_id=conversation.ecosystem_id,
                ).first()
                if subject_agent:
                    logger.info(
                        "[ONBOARDING] Routing to subject agent %s (id=%s); "
                        "skipping @mention parsing on automated prompt",
                        subject_agent.slug,
                        subject_agent.id,
                    )
                    onboarding_event = {
                        "type": "routing_metadata",
                        "routed_agent": {
                            "agent_id": subject_agent.id,
                            "agent_name": subject_agent.name,
                            "agent_slug": subject_agent.slug,
                            "original_agent_id": conversation.agent_id,
                            "routing_reason": "onboarding_subject",
                        },
                    }
                    return subject_agent, onboarding_event, None

        # Priority 2: Check for @mentions
        from modules.services.mention_parser import MentionParser

        mentions = MentionParser.parse_mentions(
            user_message, conversation.ecosystem_id, self.db
        )
        agent_mentions = mentions.get("agent_mentions", []) if isinstance(mentions, dict) else []

        if agent_mentions:
            mentioned_agent_id = agent_mentions[0]["agent_id"]
            logger.info(
                f"MENTION DETECTED: Routing to @{agent_mentions[0]['agent_slug']} "
                f"(ID: {mentioned_agent_id})"
            )

            from modules.models import Agent as AgentModel
            agent = self.db.query(AgentModel).filter_by(
                id=mentioned_agent_id,
                ecosystem_id=conversation.ecosystem_id
            ).first()

            if agent:
                routing_event = {
                    "type": "routing_metadata",
                    "routed_agent": {
                        "agent_id": agent.id,
                        "agent_name": agent.name,
                        "agent_slug": agent.slug,
                        "original_agent_id": conversation.agent_id,
                        "routing_reason": "mention"
                    }
                }
                return agent, routing_event, mentions
            else:
                logger.error(f"Mentioned agent {mentioned_agent_id} not found, using primary")

        # Priority 3: Use primary conversation agent
        agent = conversation.agent
        if not agent:
            raise ValueError(f"Conversation {conversation.id} has no associated agent")

        return agent, None, mentions

    def _check_activity_control(
        self,
        conversation: Conversation,
        agent: Agent,
        metadata: Optional[Dict[str, Any]],
        is_agent_only: bool,
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """
        Section 3: Activity Control Gate.
        Kill switch: block cost-driving execution early if quota exceeded.

        Returns:
            Tuple of (events_to_yield, should_return).
            - events_to_yield: List of events to yield (may be empty).
            - should_return: True if caller should return after yielding.
        """
        try:
            from modules.activity_control.gates import check_activity_allowed

            # Onboarding turns run against intentionally-disabled subject agents
            # (awaiting_onboarding). Consent gate already allows this path;
            # activity control's agent.enabled check must not short-circuit it.
            if isinstance(metadata, dict) and metadata.get("onboarding_turn"):
                return [], False

            # Allow callers (scheduled tasks, inbound email, etc.) to override category.
            raw_category = None
            if isinstance(metadata, dict):
                raw_category = (
                    metadata.get("activity_category")
                    or (metadata.get("activity_context", {}) or {}).get("category")
                )
            raw_category = str(raw_category).strip() if isinstance(raw_category, str) else ""

            # Derive a sensible default:
            # - human conversations are interactive
            # - agent-only conversations are autonomous unless explicitly tagged
            category = "interactive_chat"
            if is_agent_only:
                if (conversation.conversation_type or "").strip() == "agent-agent":
                    category = "agent_to_agent"
                else:
                    category = "autonomous_tasks"

            if raw_category in {
                "interactive_chat",
                "autonomous_tasks",
                "agent_to_agent",
                "inbound_email",
                "mcp_tool_calls",
            }:
                category = raw_category

            # Public HTTP/SSE chat (guest or signed-in): execute_turn treats headless guests
            # as "agent_only" for tracing, which maps to autonomous_tasks — but pauses meant
            # for background workers must not block human-facing public chat.
            if (
                isinstance(metadata, dict)
                and metadata.get("public_endpoint")
                and category == "autonomous_tasks"
            ):
                category = "interactive_chat"

            if conversation.ecosystem_id is not None:
                decision = check_activity_allowed(
                    self.db,
                    ecosystem_id=int(conversation.ecosystem_id),
                    category=category,  # type: ignore[arg-type]
                    agent_id=int(agent.id),
                    conversation_id=int(conversation.id),
                )
                if not decision.allowed:
                    msg = (
                        f"Activity is paused ({decision.scope}). "
                        f"Reason: {decision.reason}"
                    )
                    return [
                        {
                            "type": "message",
                            "content": msg,
                            "conversation_id": conversation.id,
                            "is_delta": False,
                        },
                        {
                            "type": "activity_blocked",
                            "category": decision.category,
                            "scope": decision.scope,
                            "reason": decision.reason,
                            "conversation_id": conversation.id,
                        },
                        {
                            "type": "streaming_complete",
                            "message_id": None,
                            "success": False,
                            "conversation_id": conversation.id,
                            "error": "activity_blocked",
                        },
                    ], True

        except Exception as e:
            # Fail open: activity control must not break interactive use.
            logger.debug("Activity control gate check failed: %s", e)

        return [], False

    async def _check_security_classification(
        self,
        conversation: Conversation,
        user_message: str,
        metadata: Optional[Dict[str, Any]],
    ) -> Tuple[Optional[Dict[str, Any]], bool, Optional[Dict[str, Any]], Any]:
        """
        Section 1.6: Tier 1 Security Classification.
        Run lightweight safety classifier on user message.

        Returns:
            Tuple of (error_event, should_return, updated_metadata, classification).
            - error_event: Error dict to yield if blocked, None otherwise.
            - should_return: True if caller should return after yielding.
            - updated_metadata: Updated metadata dict with security info.
            - classification: The classification result for Tier 2 context.
        """
        try:
            from modules.security import (
                get_safety_classifier,
                get_cached_security_config,
                SecurityAction,
            )

            security_config = get_cached_security_config(conversation.ecosystem_id)
            if security_config.tier1_enabled and user_message:
                # Run classification (async, with timeout)
                classifier = get_safety_classifier(
                    model=security_config.tier1_model,
                    ecosystem_id=conversation.ecosystem_id,
                )
                classification = await classifier.classify(user_message)

                if classification.should_block:
                    logger.warning(
                        f"[SECURITY T1] Blocked message in conversation {conversation.id}: "
                        f"category={classification.primary_category}, "
                        f"confidence={classification.confidence:.2f}"
                    )
                    return (
                        {
                            "type": "error",
                            "error": "Your message couldn't be processed because it appears to contain "
                                     "content that violates our usage guidelines. Please rephrase.",
                            "conversation_id": int(conversation.id),
                            "code": "SECURITY_BLOCKED",
                        },
                        True,  # should_return
                        metadata,
                        classification,
                    )

                # Store classification result for Tier 2 context injection
                if not classification.is_safe:
                    # Pass to metadata for context injection
                    if metadata is None:
                        metadata = {}
                    metadata["security_tier1"] = classification.to_dict()
                    return (None, False, metadata, classification)

                return (None, False, metadata, classification)

        except Exception as e:
            # Fail open on classification errors - don't block legitimate messages
            logger.warning(
                f"[SECURITY T1] Classification error for conversation {conversation.id}: {e}"
            )

        return (None, False, metadata, None)

    async def _handle_pull_external_agent(
        self,
        agent: "Agent",
        conversation: Conversation,
        user_message: str,
        persist_user_message: bool,
        user: Optional[User],
        metadata: Optional[Dict[str, Any]],
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Section 2.25b: Pull-style external agent turn (interaction_mode="mcp_direct").

        These agents (e.g. the Local Coding Agent backing Claude Code / Cursor)
        are not reachable over A2A and have no local LLM client. They poll for
        new messages and author their reply through the ``send_conversation_reply``
        external tool, whose WebSocket publish delivers the reply live to the
        chat UI. So this turn only:

        1. Persists the user's message (so the agent can read it via the external
           tools API), and
        2. Emits a clean, non-error terminal so the chat UI neither errors nor
           renders an empty assistant bubble.

        It deliberately runs no LLM — the reply arrives out-of-band later. The
        user's message is NOT published to the conversation WebSocket here: the
        sender's own browser already rendered it optimistically, and there are no
        other live participants to notify in a 1:1 user↔agent chat.

        Yields:
            user_message_persisted, then an ``awaiting_external_agent`` status.
            Intentionally emits no content / streaming_complete event, so the SSE
            consumer closes the stream when this generator returns.
        """
        logger.info(
            "[PULL_EXTERNAL_AGENT] Delivering turn to pull agent '%s' "
            "(conversation=%s); awaiting out-of-band reply via send_conversation_reply",
            agent.slug, conversation.id,
        )

        if persist_user_message:
            user_db_message = Message(
                conversation_id=conversation.id,
                role="user",
                sender="user",
                sender_type="user",
                sender_id=user.id if user else None,
                content=user_message,
                message_metadata={
                    **(metadata or {}),
                    "user_id": user.id if user else None,
                    "awaiting_external_agent": True,
                },
            )
            self.db.add(user_db_message)
            now = datetime.now(timezone.utc)
            # message_count is maintained by the after_insert listener when
            # this Message commits — don't hand-bump (it would double-count).
            conversation.updated_at = now
            conversation.last_activity_at = now
            if hasattr(conversation, "last_user_message_at"):
                conversation.last_user_message_at = now
            self.db.commit()
            self.db.refresh(user_db_message)

            yield {
                "type": stream_events.USER_MESSAGE_PERSISTED,
                "message_id": user_db_message.id,
                "conversation_id": conversation.id,
            }

        # Non-error terminal. No content / streaming_complete event is emitted,
        # so the frontend has nothing to finalize (no empty assistant bubble) and
        # the SSE stream closes when this generator returns. The agent's reply
        # arrives later via send_conversation_reply and is fanned out live.
        yield {
            "type": "status",
            "status": "awaiting_external_agent",
            "message": f"Delivered to {agent.name}. Awaiting their reply.",
            "agent_id": agent.id,
            "agent_slug": agent.slug,
            "conversation_id": conversation.id,
        }

    async def _handle_external_agent_routing(
        self,
        agent: "Agent",
        conversation: Conversation,
        user_message: str,
        persist_user_message: bool,
        user: Optional[User],
        metadata: Optional[Dict[str, Any]],
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Section 2.25: External Agent Routing.
        Route to external providers (OpenClaw, federation) via A2A protocol.

        This is an alternate execution path. If the agent is external, this method
        handles the entire conversation turn (persisting messages, executing, streaming)
        and yields all events. The caller should return immediately after iterating
        if any events are yielded.

        Yields:
            Dict events: user_message_persisted, external_agent_start, token,
            content, end, error
        """
        from modules.conversations.external_agent_router import ExternalAgentRouter

        external_router = ExternalAgentRouter(self.db)
        if not external_router.is_external_agent(agent):
            # Pull-style external agents (interaction_mode="mcp_direct", e.g. the
            # Local Coding Agent) aren't routed over A2A and have no local LLM
            # client. Hand the turn to the pull handler, which persists the user
            # message (so the agent can read it via the external tools API) and
            # ends the turn cleanly. The agent replies out-of-band via
            # send_conversation_reply. Falling through to normal execution would
            # hit the provider factory's "Provider external is not supported".
            if external_router.is_pull_external_agent(agent):
                async for event in self._handle_pull_external_agent(
                    agent, conversation, user_message, persist_user_message, user, metadata
                ):
                    yield event
            # Either way no push/A2A routing applies. If the pull handler yielded
            # events the caller sees is_external_route=True and stops; for a
            # normal agent nothing was yielded and normal execution proceeds.
            return

        provider_name = external_router.get_provider_name(agent)
        logger.info(
            f"[EXTERNAL_AGENT] Routing to external provider '{provider_name}' | "
            f"agent={agent.slug} | conversation={conversation.id}"
        )

        # Persist user message if needed (same as normal flow)
        if persist_user_message:
            user_db_message = Message(
                conversation_id=conversation.id,
                role="user",
                sender="user",
                sender_type="user",
                sender_id=user.id if user else None,
                content=user_message,
                message_metadata={
                    **(metadata or {}),
                    "user_id": user.id if user else None,
                },
            )
            self.db.add(user_db_message)
            self.db.commit()
            self.db.refresh(user_db_message)

            yield {
                "type": "user_message_persisted",
                "message_id": user_db_message.id,
                "conversation_id": conversation.id,
            }

        # Build context for external router
        external_context = {
            "user_id": user.id if user else None,
            "ecosystem_id": conversation.ecosystem_id,
            "conversation_id": conversation.id,
            "agent_id": agent.id,
            "agent_slug": agent.slug,
        }

        # Execute via external router
        # Note: OpenClaw WebSocket streaming has auth issues, use HTTP API for now
        accumulated_content = ""
        async for chunk in external_router.execute(
            agent=agent,
            message=user_message,
            conversation=conversation,
            context=external_context,
            stream=False,  # Use HTTP API (streaming WebSocket has auth issues)
        ):
            chunk_type = chunk.get("type")

            if chunk_type == "start":
                yield {
                    "type": "external_agent_start",
                    "provider": chunk.get("provider"),
                    "task_id": chunk.get("task_id"),
                }

            elif chunk_type == "token":
                content = chunk.get("content", "")
                accumulated_content += content
                yield {
                    "type": "token",
                    "content": content,
                }

            elif chunk_type == "end":
                # Persist assistant message
                final_content = chunk.get("content", accumulated_content)
                assistant_message = Message(
                    conversation_id=conversation.id,
                    role="assistant",
                    content=final_content,
                    sender="agent",
                    sender_type="agent",
                    sender_id=agent.id,
                    source_agent_id=agent.id,
                    message_metadata={
                        "external_provider": provider_name,
                        "task_id": chunk.get("task_id"),
                    },
                )
                self.db.add(assistant_message)
                self.db.commit()
                self.db.refresh(assistant_message)

                # For non-streaming external agents, emit the full content
                # as a MESSAGE event first so the frontend can accumulate it,
                # then emit END to signal completion.
                # Previously this path emitted type="content" — the only
                # producer in the codebase that used "content" instead of
                # "message". Normalized to match the internal graph path.
                # The frontend (StreamingChatHandler) still accepts both
                # for one release cycle.
                if final_content and not accumulated_content:
                    # Content came entirely from the 'end' chunk (non-streaming)
                    yield {
                        "type": stream_events.MESSAGE,
                        "content": final_content,
                        "is_delta": False,
                        "message_id": assistant_message.id,
                    }

                yield {
                    "type": stream_events.END,
                    "message_id": assistant_message.id,
                    "content": final_content,
                }

            elif chunk_type == "error":
                raw_err = chunk.get("error")
                if raw_err is not None:
                    safe_err = self._client_safe_error_message(str(raw_err or ""), metadata)
                else:
                    # Upstream may emit { "type": "error" } with a null/missing error field.
                    # SSE clients must not receive { "error": null } — some UIs skip those events.
                    safe_err = "An error occurred while processing your request."
                yield {
                    "type": "error",
                    "error": safe_err,
                    "code": chunk.get("code", "EXTERNAL_AGENT_ERROR"),
                }

    async def _execute_turn_impl(
        self,
        conversation: Conversation,
        user_message: str,
        user: Optional[User],
        metadata: Optional[Dict[str, Any]],
        priority: LLMPriority,
        persist_user_message: bool = True,
        source_user_message_id: Optional[int] = None,
        agent_override: Optional["Agent"] = None,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Internal implementation of execute_turn with priority context already set.

        This is the core agent execution method. It handles:
        - Context reset gate checking
        - @mention parsing and agent routing
        - Activity control (quotas, gates)
        - Graph resolution and configuration
        - History loading and context management
        - Input state preparation
        - Graph execution with streaming
        - Post-execution processing

        The method is an async generator that yields events during execution.

        LOGICAL SECTIONS (for future decomposition):
        1. Context Reset Guard (lines ~454-474)
        2. Mention Parsing & Agent Routing (lines ~502-546)
        3. Activity Control Gate (lines ~548-620)
        4. Graph Resolution & Config Building (lines ~622-653)
        5. History Loading & Processing (lines ~655-816)
        6. Input State Preparation (lines ~818-1121)
        7. Graph Execution & Token Streaming (lines ~1185-1500)
        8. Post-Execution Processing (lines ~1503-1650)
        9. Error Handler (lines ~1653-1748)
        """
        # Set up logging context for all logs in this conversation turn
        # This ensures ecosystem_id, conversation_id, agent_id, user_id are in LogEntry
        logging_ctx = LoggingContext(
            ecosystem_id=conversation.ecosystem_id,
            conversation_id=conversation.id,
            agent_id=conversation.agent_id,
            user_id=user.id if user else None,
        )
        logging_ctx.__enter__()

        try:
            # Log conversation turn start
            logger.info(
                f"Conversation turn started",
                extra={
                    "message_length": len(user_message) if user_message else 0,
                    "category": "conversation",
                }
            )

            # =================================================================
            # PRE-EXECUTION GATES (Sections 1-1.55)
            # Extracted methods return error dict if blocked, None if OK
            # =================================================================

            # Section 1: Context Reset Gate
            if error := self._check_context_reset_gate(conversation, persist_user_message):
                yield error
                return

            # Section 1.5: Ecosystem & Agent Active Check
            # Pass turn metadata so the check can distinguish onboarding
            # turns (legitimately chatting with an inactive agent during
            # consent dialog) from real disabled-by-integrity blocks.
            if error := self._check_ecosystem_agent_active(conversation, metadata):
                yield error
                return

            # Section 1.51: Budget Enforcement Check
            if error := self._check_budget_enforcement(conversation):
                yield error
                return

            # Section 1.52: Circuit Breaker Check
            if error := self._check_circuit_breaker(conversation):
                yield error
                return

            # Section 1.55: Session Lifecycle Check
            session_event, should_return = self._check_session_lifecycle(conversation)
            if session_event:
                yield session_event
                if should_return:
                    return

            # -----------------------------------------------------------------
            # AUDIT STATUS HYDRATION (pre-message processing)
            # Emit current audit state early so UI can render banner immediately.
            # -----------------------------------------------------------------
            current_audit_state = self._ensure_conversation_audit_state(
                conversation,
                trigger_source="security_tier",
            )
            if current_audit_state:
                yield build_audit_status_event(
                    conversation_id=conversation.id,
                    audit_state=current_audit_state,
                    changed=False,
                )

            tier0_flags = self._build_tier0_audit_flags(
                metadata.get("security_tier0") if isinstance(metadata, dict) else None
            )
            if tier0_flags:
                audit_event, restricted_now = await self._apply_audit_flags_for_turn(
                    conversation,
                    tier0_flags,
                    trigger_source="security_tier",
                    allow_restrict=True,
                )
                if audit_event:
                    yield audit_event
                if restricted_now:
                    yield {
                        "type": "error",
                        "error": "This conversation has been paused for security review.",
                        "conversation_id": int(conversation.id),
                        "code": "SECURITY_AUDIT_RESTRICTED",
                    }
                    return

            # =================================================================
            # SECTION 1.6: TIER 1 SECURITY CLASSIFICATION (LLM-based)
            # Run lightweight safety classifier on user message
            # =================================================================
            security_error, should_return, metadata, classification = await self._check_security_classification(
                conversation, user_message, metadata
            )
            if security_error:
                # Handle blocked message with audit trail
                if classification:
                    tier1_flags = self._build_tier1_audit_flags(classification, None)
                    audit_event, _ = await self._apply_audit_flags_for_turn(
                        conversation, tier1_flags,
                        trigger_source="security_tier", allow_restrict=False,
                    )
                    if audit_event:
                        yield audit_event
                yield security_error
                return

            # Handle non-blocking but flagged messages
            if classification and not classification.is_safe:
                try:
                    from modules.security import get_safety_classifier, get_cached_security_config
                    security_config = get_cached_security_config(conversation.ecosystem_id)
                    classifier = get_safety_classifier(
                        model=security_config.tier1_model,
                        ecosystem_id=conversation.ecosystem_id,
                    )
                    tier1_result = classifier.classification_to_check_result(classification)
                    tier1_flags = self._build_tier1_audit_flags(classification, tier1_result)
                    audit_event, restricted_now = await self._apply_audit_flags_for_turn(
                        conversation, tier1_flags,
                        trigger_source="security_tier", allow_restrict=True,
                    )
                    if audit_event:
                        yield audit_event
                    if restricted_now:
                        yield {
                            "type": "error",
                            "error": "This conversation has been paused for security review.",
                            "conversation_id": int(conversation.id),
                            "code": "SECURITY_AUDIT_RESTRICTED",
                        }
                        return
                except Exception as e:
                    logger.warning(f"[SECURITY T1] Audit flag error: {e}")

            async with agent_execution_span(
                conversation_id=conversation.id,
                ecosystem_id=conversation.ecosystem_id,
                user_id=user.id if user else None,
                agent_id=conversation.agent_id,
                user_message=user_message,
                priority=priority.value
            ):
                await self._ensure_graph_factory_ready()
            # Determine if this is agent-only conversation
            is_agent_only = user is None and conversation.created_by_user_id is None
            
            # Log trace context for agent execution
            trace_id = get_current_trace_id()
            logger.info(
                f"Agent execution started (agent_only={is_agent_only})",
                extra={
                    "trace_id": trace_id,
                    "operation_name": "agent_execution",
                    "conversation_id": conversation.id,
                    "user_id": user.id if user else None,
                    "is_agent_only": is_agent_only,
                    "ecosystem_id": conversation.ecosystem_id,
                }
            )
            
            # =================================================================
            # SECTION 2: AGENT SELECTION (Override > Mention > Primary)
            # =================================================================
            agent, routing_event, mentions = self._select_agent_for_turn(
                conversation, user_message, agent_override, metadata
            )
            await self._emit_execution_hook(
                stage=HookStage.BEFORE_GRAPH_STREAM,
                conversation=conversation,
                agent=agent,
                payload={
                    "conversation_type": conversation.conversation_type,
                    "priority": priority.value,
                    "is_agent_only": is_agent_only,
                },
            )
            if routing_event:
                yield routing_event

            # =================================================================
            # SECTION 2.25: EXTERNAL AGENT ROUTING
            # Route to external providers (OpenClaw, federation) via A2A protocol
            # =================================================================
            is_external_route = False
            async for event in self._handle_external_agent_routing(
                agent, conversation, user_message, persist_user_message, user, metadata
            ):
                is_external_route = True
                yield event
            if is_external_route:
                return

            # =================================================================
            # SECTION 2.5: PROVIDER HEALTH CHECK
            # =================================================================
            health_events, should_return, agent = await self._check_provider_health(
                agent, conversation
            )
            for event in health_events:
                yield event
            if should_return:
                return

            # =================================================================
            # SECTION 3: ACTIVITY CONTROL GATE
            # Kill switch: block cost-driving execution early if quota exceeded
            # =================================================================
            activity_events, should_return = self._check_activity_control(
                conversation, agent, metadata, is_agent_only
            )
            for event in activity_events:
                yield event
            if should_return:
                return
            
            # =================================================================
            # SECTION 4: GRAPH RESOLUTION & CONFIG BUILDING
            # Get or build graph and prepare execution configuration
            # =================================================================
            # Get or build graph for the agent that's actually executing this
            # turn — whether selected via @mention, agent_override, or the
            # primary conversation agent.
            #
            # The previous implementation only rebuilt for @mentions, which
            # meant agent_override invocations (curator-artifacts tasks,
            # system-driven reroutes) ran through the PRIMARY agent's graph
            # — its model, tools, response_format, and instructions —
            # while attributing output to the override agent. This produced
            # hybrid behavior like "Curator's name on a PRISM-configured
            # LLM call" where Curator's response_format=json was never
            # honored because the graph was built for PRISM.
            #
            # Graph cache is keyed by (conversation_id, agent_id) so each
            # agent that participates in a conversation gets its own
            # cached graph without cross-contamination.
            if isinstance(metadata, dict) and metadata.get("onboarding_turn"):
                graph = self._get_or_build_onboarding_subject_graph(conversation, agent)
            elif agent and conversation.agent_id and agent.id != conversation.agent_id:
                logger.info(
                    "BUILDING GRAPH: selected agent %s (id=%d) differs from conversation primary %d; "
                    "using selected agent's configuration",
                    agent.slug, agent.id, conversation.agent_id,
                )
                graph = self._get_or_build_graph(conversation, agent)
            else:
                graph = self._get_or_build_graph(conversation)
            
            # Build config with thread_id for checkpointing and memory scope
            # For agent-only conversations, use "agent" as user_id placeholder
            # Also include max_concurrency from centralized config for local LLM workflows
            from modules.concurrency_config import get_concurrency_config
            concurrency_config = get_concurrency_config()

            # Ensure conversation has a langgraph_thread_id for checkpointing
            # This is critical - LangGraph's checkpointer requires a non-null thread_id
            # Some conversations (e.g., imported from JSONL, or created without it) may be missing this
            if not conversation.langgraph_thread_id:
                conversation.langgraph_thread_id = str(uuid.uuid4())
                logger.info(
                    f"Generated missing langgraph_thread_id for conversation {conversation.id}: "
                    f"{conversation.langgraph_thread_id}"
                )
                try:
                    self.db.commit()
                except Exception as e:
                    logger.warning(f"Failed to persist langgraph_thread_id: {e}")
                    # Continue anyway - the thread_id is set in memory for this execution

            config = {
                "configurable": {
                    "thread_id": conversation.langgraph_thread_id,
                    # Critical: namespace checkpoints per agent so multiple agent graphs can share a conversation
                    # without contaminating each other's LangGraph state (scratchpad/todos/etc).
                    "checkpoint_ns": f"agent:{agent.id}",
                    "user_id": str(user.id) if user else "agent",  # ✅ FIXED: Use placeholder for agent-only
                    "ecosystem_id": str(conversation.ecosystem_id),
                    "conversation_id": str(conversation.id),
                    "memory_scope": agent.memory_scope or "all",  # Default to "all" if not set
                    "agent_id": str(agent.id),
                    "is_agent_only": is_agent_only  # ✅ NEW: Flag for agent-only mode
                },
                # LangGraph execution concurrency limit (controls parallel node execution)
                "max_concurrency": concurrency_config.langgraph_max_concurrency,
            }
            
            # =================================================================
            # SECTION 5: HISTORY LOADING & PROCESSING
            # Load, filter, and sanitize conversation history for context
            # =================================================================
            # Load filtered history based on memory scope
            # For agent-only conversations, pass None for user (memory system will use agent-scoped memory)
            filtered_history = self._load_history_by_scope(
                agent=agent,
                user=user,  # ✅ OK: _load_history_by_scope should handle None
                conversation=conversation,
                memory_scope=agent.memory_scope or "all",
                graph=graph,  # NEW: Pass graph for checkpointer access
                config=config  # NEW: Pass config for checkpointer access
            )
            
            logger.info(
                f"Memory scope '{agent.memory_scope or 'all'}' loaded {len(filtered_history)} "
                f"historical messages for agent {agent.id}"
            )

            # ------------------------------------------------------------------
            # Context reset: token-threshold running summary + tail (interactive turns only).
            # Emits SSE events and inserts a visible summary Message when a reset occurs.
            # ------------------------------------------------------------------
            try:
                from modules.conversations.context_reset import (
                    load_context_reset_config,
                    perform_context_reset_if_needed,
                )

                if persist_user_message:
                    cr_cfg = load_context_reset_config(self.db, conversation.ecosystem_id)
                    filtered_history, cr_events = await perform_context_reset_if_needed(
                        db=self.db,
                        conversation=conversation,
                        agent=agent,
                        history=filtered_history,
                        incoming_user_message=user_message,
                        cfg=cr_cfg,
                    )
                    for ev in cr_events:
                        yield ev
            except Exception as e:
                logger.debug("Context reset check failed (non-fatal): %s", e)
            
            # Trim history to fit within token budget (prevents context overflow)
            # Dynamic budget calculation based on model context window:
            # - Get model's actual context window from database
            # - Reserve tokens for: system prompt (~6000), tools (~500), response (~1500)
            # - Use remaining capacity for history, capped by configured max
            cfg = {}
            history_token_budget = 32000
            max_iterations = 25
            try:
                from modules.cascading_config import CascadingConfigManager
                from modules.providers.model_metadata import get_model_context_window

                _cfg_mgr = CascadingConfigManager(self.db)
                cfg = _cfg_mgr.get_all_settings_for_ecosystem(
                    conversation.ecosystem_id
                ) or {}

                # Pull runtime defaults from cascading_config so the platform
                # tunables stay in one place (prompt_runtime group).
                _prompt_runtime = _cfg_mgr.get_prompt_runtime_config(
                    conversation.ecosystem_id
                )
                history_token_budget = int(_prompt_runtime.get("history_token_budget_tokens", 32000))
                max_iterations = int(_prompt_runtime.get("max_agent_iterations", 25))

                # Legacy `agents.history_token_budget` override kept for
                # backwards compatibility with existing tenant configs.
                raw_budget = cfg.get("agents", {}).get("history_token_budget")
                if isinstance(raw_budget, int) and raw_budget > 0:
                    history_token_budget = raw_budget
                configured_budget = history_token_budget

                # Calculate dynamic budget based on model context window
                if agent.provider and agent.model:
                    model_context = get_model_context_window(
                        self.db,
                        provider=agent.provider,
                        model_name=agent.model,
                        default=8192
                    )
                    # Reserve tokens for other prompt components (system +
                    # tools + output). Authoritative value: cascading_config
                    # `prompt_runtime.prompt_reserve_tokens`.
                    prompt_reserve = int(_prompt_runtime.get("prompt_reserve_tokens", 8000))
                    available_for_history = model_context - prompt_reserve

                    if available_for_history > 0:
                        # Use the smaller of: available capacity or configured max
                        history_token_budget = min(available_for_history, configured_budget)
                        logger.debug(
                            f"[DYNAMIC_HISTORY_BUDGET] model={agent.model}, "
                            f"context_window={model_context}, reserved={prompt_reserve}, "
                            f"available={available_for_history}, budget={history_token_budget}"
                        )
                    else:
                        history_token_budget = configured_budget
                        logger.debug(
                            f"[DYNAMIC_HISTORY_BUDGET] model={agent.model} has small context "
                            f"({model_context}), using configured budget: {configured_budget}"
                        )
                else:
                    history_token_budget = configured_budget

                if history_token_budget <= 0:
                    history_token_budget = 32000
                max_iter_raw = cfg.get("agents", {}).get("max_iterations", 10)
                max_iterations = int(max_iter_raw) if max_iter_raw is not None else 10
                if max_iterations <= 0:
                    max_iterations = 25
            except Exception as e:
                logger.warning(
                    f"[CONFIG] Failed to load cascading config for ecosystem "
                    f"{conversation.ecosystem_id}: {e}. Using defaults.",
                    exc_info=True
                )
                cfg = {}
                history_token_budget = 32000
                max_iterations = 25
            try:
                rules = conversation.conversation_rules if isinstance(conversation.conversation_rules, dict) else {}
                max_iter_override = rules.get("max_iterations")
                if max_iter_override is not None:
                    max_iterations = int(max_iter_override)
                    if max_iterations <= 0:
                        max_iterations = 25
            except Exception:
                logger.debug("Invalid conversation max_iterations override; using configured default")

            # Effort ("brain ladder") override: a per-reply metadata['effort']
            # dials max_iterations (smooth fewer, big/galaxy more), clamped so it
            # scales WITHIN — never past — the configured limits. mid / absent ⇒
            # untouched (today's behavior). Design: docs/plans/EFFORT_TOGGLE_BRAIN_LADDER.md
            try:
                from modules.conversations.effort import (
                    effective_max_iterations,
                    effort_from_metadata,
                )

                _effort = effort_from_metadata(metadata)
                if _effort.max_iterations is not None:
                    max_iterations = effective_max_iterations(
                        _effort, config_default=max_iterations, floor=1, ceiling=None
                    )
                    logger.debug(
                        "Effort '%s' -> max_iterations=%s", _effort.level.value, max_iterations
                    )
            except Exception:
                logger.debug(
                    "Effort override skipped; using configured max_iterations", exc_info=True
                )

            # Raw effort level for this turn, threaded into the graph state below so
            # agent_node can enable per-turn thinking for big/galaxy (§3.3).
            _effort_raw = metadata.get("effort") if isinstance(metadata, dict) else None

            def _compute_recursion_limit(max_iters: int) -> int:
                """
                LangGraph recursion_limit counts graph steps, not "iterations".
                A single iteration can consume multiple graph steps (agent -> tools -> agent).

                We set a floor above LangGraph's default (25) and scale with max_iterations
                so we stop via our max-iteration guard instead of a hard recursion error.

                Floor raised 50 → 100 in 2026-06-04 to fix the platform-wide
                recursion-error epidemic documented in
                docs/architecture/LANGGRAPH_RECURSION_INVESTIGATION.md.

                The supervised-agent-team multi-agent workflow has a 3-super-step
                inner loop (orchestrator → participant → log → orchestrator). With
                its configured `max_iterations: 20`, the worst case is 20 × 3 ≈
                60 super-steps plus entry/exit overhead. A floor of 50 made this
                mathematically impossible — recursion ALWAYS fired before the
                iteration guard, killing ~12% of onboarding turns silently.

                100 gives the workflow's iteration guard room to fire first while
                still capping runaway loops well below the cost of "let it spin
                forever." Single-agent paths use ~2 super-steps per cycle and
                their iteration guards fire at 10, so they're nowhere near 100 in
                normal flow — this only matters when a graph genuinely needs the
                multi-agent budget.
                """
                try:
                    mi = int(max_iters)
                except Exception:
                    mi = 10
                if mi <= 0:
                    mi = 10
                return max(100, mi * 4)
            
            trimmed_history = self._trim_messages_to_budget(
                history=filtered_history,
                max_history_tokens=history_token_budget,
                agent_name=agent.name or f"Agent-{agent.id}"
            )
            
            # CRITICAL: Sanitize history to ensure tool_use/tool_result pairing integrity
            # This is a pipeline invariant - history MUST be valid before LLM sees it
            from modules.conversations.history_sanitizer import sanitize_conversation_history
            import os
            
            # Default to collapse: historical tool transcripts are already
            # summarized in durable Message content, and replaying ToolMessages
            # across provider turns can produce invalid call_id references.
            # "repair" remains available for providers that tolerate synthetic
            # placeholder tool outputs.
            sanitize_mode = os.getenv("HISTORY_SANITIZE_MODE", "collapse")  # "repair" or "collapse"
            trimmed_history, repair_metadata = sanitize_conversation_history(
                trimmed_history, 
                mode=sanitize_mode,
                track_repairs=True
            )
            
            # Persist repair state to conversation metadata for observability
            # This enables: debugging tools, analyzer agents, repair pattern analysis
            if repair_metadata and (repair_metadata.get("repair_count", 0) > 0 or 
                                   repair_metadata.get("collapse_count", 0) > 0 or
                                   repair_metadata.get("boundary_fixes", 0) > 0):
                # Initialize conversation_metadata if needed
                if conversation.conversation_metadata is None:
                    conversation.conversation_metadata = {}
                
                # Update or initialize history_repairs tracking
                if "history_repairs" not in conversation.conversation_metadata:
                    conversation.conversation_metadata["history_repairs"] = {
                        "total_repairs": 0,
                        "total_collapses": 0,
                        "total_boundary_fixes": 0,
                        "repair_history": []
                    }
                
                # Update cumulative counts
                history_repairs = conversation.conversation_metadata["history_repairs"]
                history_repairs["total_repairs"] = history_repairs.get("total_repairs", 0) + repair_metadata.get("repair_count", 0)
                history_repairs["total_collapses"] = history_repairs.get("total_collapses", 0) + repair_metadata.get("collapse_count", 0)
                history_repairs["total_boundary_fixes"] = history_repairs.get("total_boundary_fixes", 0) + repair_metadata.get("boundary_fixes", 0)
                
                # Add this repair event to history (keep last 50 events)
                repair_event = {
                    "timestamp": repair_metadata.get("last_repair"),
                    "repair_count": repair_metadata.get("repair_count", 0),
                    "collapse_count": repair_metadata.get("collapse_count", 0),
                    "boundary_fixes": repair_metadata.get("boundary_fixes", 0),
                    "orphaned_results_dropped": repair_metadata.get("orphaned_results_dropped", 0),
                    "mode": sanitize_mode
                }
                repair_history = history_repairs.get("repair_history", [])
                repair_history.append(repair_event)
                # Keep last 50 events to prevent unbounded growth
                history_repairs["repair_history"] = repair_history[-50:]
                history_repairs["last_repair"] = repair_metadata.get("last_repair")
                
                # Persist to database. The running totals above are NESTED
                # mutations of conversation_metadata["history_repairs"];
                # MutableDict only tracks TOP-LEVEL key changes, so flag the
                # column dirty or the increments silently never flush.
                flag_modified(conversation, "conversation_metadata")
                try:
                    self.db.commit()
                    logger.info(
                        f"History repair state persisted: {repair_metadata.get('repair_count', 0)} repairs, "
                        f"{repair_metadata.get('collapse_count', 0)} collapses, "
                        f"{repair_metadata.get('boundary_fixes', 0)} boundary fixes"
                    )
                except Exception as e:
                    logger.warning(f"Failed to persist repair state: {e}")
            
            logger.info(
                f"History sanitized: {len(trimmed_history)} messages "
                f"(tool pairs validated, boundaries enforced, mode={sanitize_mode}, "
                f"repairs={repair_metadata.get('repair_count', 0)}, "
                f"collapses={repair_metadata.get('collapse_count', 0)})"
            )
            
            # =================================================================
            # SECTION 6: INPUT STATE PREPARATION
            # Build the input state dictionary for graph execution
            # =================================================================
            # Prepare input messages
            # Enable scratchpad/todos for single-agent modalities (not just UI chat).
            # This ensures long-context planning works consistently for voice/video/SMS/sidebar.
            # Journal conversations also use scratchpad for continuity across entries.
            uses_scratchpad = conversation.conversation_type in {"user-agent", "agent-task", "sms", "journal"}
            
            # Prepare system message for mentioned agent handoff (if applicable)
            handoff_prefix = ""
            if mentions and len(mentions) > 0 and agent.id != conversation.agent_id:
                # Add clarifying context when a mentioned agent takes over.
                # Identity line goes through AgentSnapshot so the @mention shape
                # stays consistent with peer-listings + handoff conventions
                # codified in modules/snapshots/agent_snapshot.py.
                from modules.snapshots import AgentSnapshot

                identity = AgentSnapshot.build_minimal(self.db, agent).to_llm_identity_line()
                handoff_prefix = (
                    f"[AGENT HANDOFF: You are {identity}. "
                    f"You were @mentioned to respond to this message. "
                    f"The conversation history may show other agents, but YOU are now responding.]\n\n"
                )
                logger.info(f"Adding agent handoff context for @{agent.slug}")

            # Build attachment context if the message has attachments
            attachment_context = _build_attachment_context(
                self.db,
                metadata,
                conversation.ecosystem_id,
            )
            if attachment_context:
                logger.info(f"Adding attachment context for {len(metadata.get('attachments', []))} attachments")
                # Prepend attachment context to handoff prefix (or use as prefix if no handoff)
                handoff_prefix = attachment_context + "\n" + handoff_prefix
            
            # ------------------------------------------------------------------
            # Interaction context (visibility + speaker identity)
            #
            # IMPORTANT: This must be defined for BOTH scratchpad and non-scratchpad graphs.
            # Otherwise we can hit: "cannot access local variable 'interaction_context' where it is not associated with a value"
            # ------------------------------------------------------------------
            interaction_context = None
            try:
                conv_meta = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
                guest_visibility = (conv_meta.get("guest_visibility") or None)
                if isinstance(guest_visibility, str):
                    guest_visibility = guest_visibility.strip().lower() or None
                access_level = (getattr(conversation, "access_level", None) or "").strip() or None

                speaker: dict = {}

                # Detect if this is an autonomous conversation (no real user present)
                # This prevents agents from addressing users who aren't there
                is_system_proxy = (
                    user and getattr(user, "email", "") == "system@laborforge.io"
                )
                is_autonomous_conv = conversation.conversation_type in (
                    "agent-agent", "journal", "agent-task"
                )
                # Supervised-group without a real user is also autonomous
                is_seeded_group_no_user = (
                    conversation.conversation_type in ("supervised-group", "network-group")
                    and conversation.created_by_user_id is None
                    and (user is None or is_system_proxy)
                )
                # Some autonomous tasks land with conversation_type="user-agent"
                # because the agent_task_executor reuses that bucket rather than
                # minting "agent-task" rows. The dispatcher leaves
                # created_by_user_id NULL and stamps the metadata with explicit
                # task / scheduled-run / agent-initiator signals. Without this
                # branch the speaker resolver falls into the "authenticated"
                # or "guest" path and emits the "Who You're Speaking With"
                # stanza, which sets the agent up to address a human that
                # isn't there — exactly what Hipster Harmonizer did in conv
                # 800 on 2026-06-03 ("Eric — I'm reviewing the Tarot of the
                # Times performance issue now..."). F13 in the friction audit.
                is_autonomous_user_agent = (
                    conversation.conversation_type == "user-agent"
                    and conversation.created_by_user_id is None
                    and (
                        conv_meta.get("source") == "agent_task_executor"
                        or conv_meta.get("scheduled_run") is True
                        or conv_meta.get("task_id") is not None
                        or conv_meta.get("task_type") in ("agent", "workflow")
                        or (
                            isinstance(conv_meta.get("initiator"), dict)
                            and conv_meta["initiator"].get("type") == "agent"
                        )
                    )
                )

                if (
                    is_autonomous_conv
                    or is_seeded_group_no_user
                    or is_autonomous_user_agent
                    or (is_system_proxy and not conversation.created_by_user_id)
                ):
                    # Autonomous conversation - no real user to address.
                    # The bare "do not address a user by name" wasn't strong
                    # enough — Hipster Harmonizer still opened with "Eric —"
                    # against a scheduled-task system prompt. The note now
                    # spells out positively what to do instead: write into
                    # the task / audit trail, not at an imagined reader.
                    speaker = {
                        "kind": "autonomous",
                        "note": (
                            "This is an autonomous conversation with no active "
                            "user. Do NOT address or greet a user by name (do "
                            "not write 'Eric —', 'Hi user,' etc.). There is no "
                            "human reading these messages in real time. Write "
                            "directly into the task: state what you found, "
                            "what you tried, what you concluded. The audit "
                            "trail and downstream agents are your audience, "
                            "not a reader."
                        ),
                    }
                elif user and not is_system_proxy:
                    speaker = {
                        "kind": "authenticated",
                        "user_id": user.id,
                        "username": getattr(user, "username", None),
                        "display_name": (getattr(user, "first_name", None) or getattr(user, "username", None)),
                        "is_superuser": bool(getattr(user, "is_superuser", False)),
                    }
                else:
                    speaker = {
                        "kind": "guest",
                        "guest_session_id": conv_meta.get("guest_session_id"),
                        "display_name": (metadata.get("user_display_name") if isinstance(metadata, dict) else None) or "Guest",
                    }

                interaction_context = {
                    "conversation": {
                        "access_level": access_level,
                        "guest_visibility": guest_visibility,
                    },
                    "speaker": speaker,
                }
            except Exception:
                interaction_context = None

            if uses_scratchpad:
                # Initialize state with scratchpad support and trimmed history
                from langchain_core.messages import HumanMessage
                from modules.conversations.history_sanitizer import sanitize_scratchpad
                from langchain_core.messages import SystemMessage
                
                # Load existing state from checkpointer to get persisted scratchpad
                existing_scratchpad = []
                existing_todos = []
                existing_todo_applied_ops = []
                try:
                    existing_state = graph.get_state(config)
                    if existing_state and existing_state.values:
                        existing_scratchpad = existing_state.values.get("scratchpad", [])
                        existing_todos = existing_state.values.get("todos", [])
                        existing_todo_applied_ops = existing_state.values.get("todo_applied_ops", [])
                except Exception as e:
                    logger.debug(f"Could not load existing state for scratchpad sanitization: {e}")
                
                # Sanitize scratchpad (deduplicate, cap size/entries, strip signatures)
                sanitized_scratchpad, cap_metadata = sanitize_scratchpad(
                    existing_scratchpad,
                    track_caps=True
                )

                # Sanitize todos (cap entries/size, dedupe, enforce invariants)
                from modules.conversations.todos import sanitize_todos
                sanitized_todos, todo_cap_metadata = sanitize_todos(
                    existing_todos if isinstance(existing_todos, list) else [],
                    track_caps=True
                )

                # Bound applied todo ops list (idempotency guard for tool retries)
                try:
                    from modules.conversations.todos import _MAX_APPLIED_OPS  # type: ignore
                    if isinstance(existing_todo_applied_ops, list):
                        sanitized_applied_ops = [
                            str(x) for x in existing_todo_applied_ops if isinstance(x, (str, int, float))
                        ][-_MAX_APPLIED_OPS:]
                    else:
                        sanitized_applied_ops = []
                except Exception:
                    sanitized_applied_ops = []
                
                # Log if caps were applied
                if cap_metadata and (cap_metadata.get("size_capped") or cap_metadata.get("entries_capped") or cap_metadata.get("deduplicated_entries", 0) > 0):
                    logger.info(
                        f"Scratchpad sanitized: {cap_metadata.get('original_entries', 0)} → {cap_metadata.get('final_entries', 0)} entries, "
                        f"{cap_metadata.get('original_size', 0)} → {cap_metadata.get('final_size', 0)} chars, "
                        f"deduplicated={cap_metadata.get('deduplicated_entries', 0)}, "
                        f"signatures_stripped={cap_metadata.get('signatures_stripped', 0)}"
                    )
                    
                    # Persist cap metadata to conversation metadata for observability
                    if conversation.conversation_metadata is None:
                        conversation.conversation_metadata = {}
                    
                    if "scratchpad_caps" not in conversation.conversation_metadata:
                        conversation.conversation_metadata["scratchpad_caps"] = {
                            "total_caps_applied": 0,
                            "total_deduplications": 0,
                            "total_signatures_stripped": 0,
                            "cap_history": []
                        }
                    
                    scratchpad_caps = conversation.conversation_metadata["scratchpad_caps"]
                    scratchpad_caps["total_caps_applied"] = scratchpad_caps.get("total_caps_applied", 0) + (
                        1 if cap_metadata.get("size_capped") or cap_metadata.get("entries_capped") else 0
                    )
                    scratchpad_caps["total_deduplications"] = scratchpad_caps.get("total_deduplications", 0) + cap_metadata.get("deduplicated_entries", 0)
                    scratchpad_caps["total_signatures_stripped"] = scratchpad_caps.get("total_signatures_stripped", 0) + cap_metadata.get("signatures_stripped", 0)
                    
                    cap_event = {
                        "timestamp": cap_metadata.get("last_cap"),
                        "original_entries": cap_metadata.get("original_entries", 0),
                        "final_entries": cap_metadata.get("final_entries", 0),
                        "original_size": cap_metadata.get("original_size", 0),
                        "final_size": cap_metadata.get("final_size", 0),
                        "deduplicated_entries": cap_metadata.get("deduplicated_entries", 0),
                        "signatures_stripped": cap_metadata.get("signatures_stripped", 0),
                        "size_capped": cap_metadata.get("size_capped", False),
                        "entries_capped": cap_metadata.get("entries_capped", False)
                    }
                    cap_history = scratchpad_caps.get("cap_history", [])
                    cap_history.append(cap_event)
                    scratchpad_caps["cap_history"] = cap_history[-50:]  # Keep last 50 events
                    scratchpad_caps["last_cap"] = cap_metadata.get("last_cap")

                    # Nested mutation of conversation_metadata["scratchpad_caps"]:
                    # MutableDict tracks only top-level keys, so flag dirty.
                    flag_modified(conversation, "conversation_metadata")
                    try:
                        self.db.commit()
                    except Exception as e:
                        logger.warning(f"Failed to persist scratchpad cap state: {e}")

                # Log if todo caps were applied
                if todo_cap_metadata and (
                    todo_cap_metadata.get("entries_capped")
                    or todo_cap_metadata.get("size_capped")
                    or todo_cap_metadata.get("deduplicated_entries", 0) > 0
                    or todo_cap_metadata.get("invalid_dropped", 0) > 0
                    or todo_cap_metadata.get("in_progress_normalized", 0) > 0
                ):
                    logger.info(
                        "Todos sanitized: %s → %s entries, %s → %s chars, deduped=%s, invalid_dropped=%s, in_progress_normalized=%s",
                        todo_cap_metadata.get("original_entries", 0),
                        todo_cap_metadata.get("final_entries", 0),
                        todo_cap_metadata.get("original_size", 0),
                        todo_cap_metadata.get("final_size", 0),
                        todo_cap_metadata.get("deduplicated_entries", 0),
                        todo_cap_metadata.get("invalid_dropped", 0),
                        todo_cap_metadata.get("in_progress_normalized", 0),
                    )

                    # Persist cap metadata to conversation metadata for observability
                    if conversation.conversation_metadata is None:
                        conversation.conversation_metadata = {}

                    if "todo_caps" not in conversation.conversation_metadata:
                        conversation.conversation_metadata["todo_caps"] = {
                            "total_caps_applied": 0,
                            "total_deduplications": 0,
                            "cap_history": []
                        }

                    todo_caps = conversation.conversation_metadata["todo_caps"]
                    todo_caps["total_caps_applied"] = todo_caps.get("total_caps_applied", 0) + (
                        1 if todo_cap_metadata.get("entries_capped") or todo_cap_metadata.get("size_capped") else 0
                    )
                    todo_caps["total_deduplications"] = todo_caps.get("total_deduplications", 0) + todo_cap_metadata.get("deduplicated_entries", 0)

                    cap_event = {
                        "timestamp": todo_cap_metadata.get("last_cap"),
                        "original_entries": todo_cap_metadata.get("original_entries", 0),
                        "final_entries": todo_cap_metadata.get("final_entries", 0),
                        "original_size": todo_cap_metadata.get("original_size", 0),
                        "final_size": todo_cap_metadata.get("final_size", 0),
                        "deduplicated_entries": todo_cap_metadata.get("deduplicated_entries", 0),
                        "invalid_dropped": todo_cap_metadata.get("invalid_dropped", 0),
                        "in_progress_normalized": todo_cap_metadata.get("in_progress_normalized", 0),
                        "size_capped": todo_cap_metadata.get("size_capped", False),
                        "entries_capped": todo_cap_metadata.get("entries_capped", False),
                    }
                    cap_history = todo_caps.get("cap_history", [])
                    cap_history.append(cap_event)
                    todo_caps["cap_history"] = cap_history[-50:]
                    todo_caps["last_cap"] = todo_cap_metadata.get("last_cap")

                    # Nested mutation of conversation_metadata["todo_caps"]:
                    # MutableDict tracks only top-level keys, so flag dirty.
                    flag_modified(conversation, "conversation_metadata")
                    try:
                        self.db.commit()
                    except Exception as e:
                        logger.warning(f"Failed to persist todo cap state: {e}")
                
                # Get reflection configuration from agent/ecosystem
                from modules.conversations.reflection_node import _get_reflection_config
                reflection_config = _get_reflection_config(agent, conversation.ecosystem_id, self.db)

                # Build HumanMessage with optional content_type for voice/video modality
                # The content_type in additional_kwargs is detected by graph_factory's modality system
                human_msg_kwargs = {}
                if metadata:
                    content_type = metadata.get("content_type") or metadata.get("modality")
                    if content_type:
                        human_msg_kwargs["additional_kwargs"] = {"content_type": content_type}
                        logger.info(f"[MODALITY] Setting content_type='{content_type}' for HumanMessage")

                scheduled_task_system_note = None
                if isinstance(metadata, dict):
                    scheduled_task_system_note = metadata.get("scheduled_task_system_note")
                    if isinstance(scheduled_task_system_note, str):
                        scheduled_task_system_note = scheduled_task_system_note.strip() or None

                lc_messages: list[BaseMessage] = []
                if scheduled_task_system_note:
                    # Prepend a short SystemMessage for scheduled journal continuations (or other scheduled tasks)
                    # so the agent continues the thread without reprinting long prompt text.
                    lc_messages.append(SystemMessage(content=scheduled_task_system_note))
                lc_messages.append(HumanMessage(content=handoff_prefix + user_message, **human_msg_kwargs))

                input_state = {
                    "messages": lc_messages,
                    "history": trimmed_history,  # Filtered by memory scope + trimmed to budget
                    "scratchpad": sanitized_scratchpad,  # Use sanitized scratchpad from persisted state
                    "todos": sanitized_todos,  # Persistent todo list for multi-step execution
                    "todo_applied_ops": sanitized_applied_ops,  # Idempotency guard for todo tool ops
                    "iteration_count": 0,
                    "max_iterations": max_iterations,
                    "effort": _effort_raw,  # brain-ladder level → per-turn thinking
                    "ecosystem_id": conversation.ecosystem_id,  # For memory context
                    "user_id": user.id if user else -1,  # ✅ FIXED: Use -1 for agent-only
                    "agent_id": conversation.agent_id,  # For agent-specific memory
                    "conversation_id": conversation.id,  # For team/handoff memory
                    "memory_scope": agent.memory_scope or "all",  # Memory scope configuration
                    "interaction_context": interaction_context,
                    # Reflection fields
                    "quality_score": None,
                    "reflection_count": 0,
                    "max_reflections": reflection_config.get("max_reflections", 2),
                    "should_retry": False,
                    # Internal-only prompt override support:
                    # Used by workflow-based multi-agent orchestration nodes (orchestrator/judge)
                    # to inject a dynamically-resolved system prompt without mutating agent DB config.
                    "improved_prompt": (
                        conversation.conversation_metadata.get("improved_prompt")
                        if isinstance(conversation.conversation_metadata, dict)
                        and isinstance(conversation.conversation_metadata.get("improved_prompt"), str)
                        else None
                    ),
                    "reflection_enabled": reflection_config.get("enabled", False),
                    "quality_threshold": reflection_config.get("quality_threshold", 0.7)
                }
            else:
                # Standard input for non-scratchpad graphs (with memory support and trimmed history)
                # Include content_type in message dict for modality detection
                scheduled_task_system_note = None
                if isinstance(metadata, dict):
                    scheduled_task_system_note = metadata.get("scheduled_task_system_note")
                    if isinstance(scheduled_task_system_note, str):
                        scheduled_task_system_note = scheduled_task_system_note.strip() or None

                if scheduled_task_system_note:
                    input_messages = [
                        {"role": "system", "content": scheduled_task_system_note},
                        {"role": "user", "content": handoff_prefix + user_message},
                    ]
                else:
                    input_messages = [{"role": "user", "content": handoff_prefix + user_message}]

                user_msg_dict = {
                    "role": "user",
                    "content": handoff_prefix + user_message
                }
                if metadata:
                    content_type = metadata.get("content_type") or metadata.get("modality")
                    if content_type:
                        user_msg_dict["content_type"] = content_type
                        logger.info(f"[MODALITY] Setting content_type='{content_type}' for non-scratchpad message")
                
                input_state = {
                    "messages": input_messages if scheduled_task_system_note else [user_msg_dict],
                    "history": trimmed_history,  # Filtered by memory scope + trimmed to budget
                    "ecosystem_id": conversation.ecosystem_id,  # For memory context
                    "user_id": user.id if user else -1,  # ✅ FIXED: Use -1 for agent-only
                    "agent_id": conversation.agent_id,  # For agent-specific memory
                    "conversation_id": conversation.id,  # For team/handoff memory
                    "memory_scope": agent.memory_scope or "all",  # Memory scope configuration
                    "iteration_count": 0,
                    "max_iterations": max_iterations,
                    "effort": _effort_raw,  # brain-ladder level → per-turn thinking
                    "interaction_context": interaction_context,
                }

                # Enrich state for multi-agent conversations
                # OrchestratorNode expects: participants, conversation_objective, conversation_type, etc.
                if conversation.conversation_type in ["supervised-group", "network-group", "mixed-group", "agent-agent"]:
                    conv_metadata = conversation.conversation_metadata or {}
                    conv_rules = conversation.conversation_rules or {}

                    # Build participants list from conversation.participants or agent_ids
                    participants = []
                    participant_agent_ids = []
                    if conversation.participants:
                        for p in conversation.participants:
                            if isinstance(p, dict):
                                participants.append(p)
                                if p.get("type") == "agent" and p.get("id"):
                                    participant_agent_ids.append(p["id"])

                    # Enrich with multi-agent specific state.
                    # NOTE: `multi_agent_context` is the orchestrator's free-form
                    # context string for group conversations. Formerly named
                    # `conversation_context` — renamed to avoid collision with
                    # the prompt section of the same name
                    # (UnifiedPromptBuilder._build_conversation_context).
                    input_state.update({
                        "conversation_type": conversation.conversation_type,
                        "participants": participants,
                        "participant_agent_ids": participant_agent_ids,
                        "conversation_objective": conv_metadata.get("objective", "Collaborate on the task"),
                        "multi_agent_context": conv_metadata.get("context", ""),
                        "current_task": conv_metadata.get("current_task", user_message),
                        "routing_guidelines": conv_rules.get("routing_guidelines", ""),
                        "is_complete": False,
                        "orchestrator_agent_id": conversation.supervisor_agent_id,
                        "routing_mode": conversation.orchestration_mode,
                        "max_turns": conv_rules.get("max_turns", 20),
                        "current_turn": conversation.message_count or 0,
                    })

                    logger.info(
                        f"Multi-agent state enriched for conversation {conversation.id}: "
                        f"{len(participants)} participants, type={conversation.conversation_type}"
                    )

            # Prevent LangGraph default recursion limit (25) from tripping before our max-iteration guard.
            config["recursion_limit"] = _compute_recursion_limit(max_iterations)
            
            logger.info(
                f"Executing conversation turn - "
                f"conversation_id: {conversation.id}, "
                f"thread_id: {conversation.langgraph_thread_id}, "
                f"type: {conversation.conversation_type}"
            )
            
            # Check action point quota before agent execution
            # User-initiated conversations are typically exempt based on config
            user_initiated = user is not None
            
            # Extract triggering actor type from metadata (for agent-to-agent, this is "agent")
            triggering_actor_type = None
            if isinstance(metadata, dict):
                triggering_actor_type = metadata.get("actor_type")
            if not triggering_actor_type:
                # Default: if user is present, they triggered it; otherwise infer from conversation type
                triggering_actor_type = "user" if user_initiated else (
                    "agent" if is_agent_only else "user"
                )
            
            quota_check_result = await self._check_agent_quota(
                agent_id=agent.id,
                ecosystem_id=conversation.ecosystem_id,
                user_initiated=user_initiated,
                conversation_type=conversation.conversation_type,
                triggering_actor_type=triggering_actor_type,
                metadata=metadata,
            )
            
            if not quota_check_result["allowed"]:
                logger.warning(
                    f"Agent {agent.id} blocked from responding: {quota_check_result.get('reason')}"
                )
                # Yield error message to frontend
                yield {
                    "type": "error",
                    "error": f"Agent temporarily unavailable: {quota_check_result.get('reason')}",
                    "quota_exceeded": True,
                    "retry_after": quota_check_result.get("retry_after")
                }
                return
            
            # Store quota info for cost recording after execution
            action_point_cost = quota_check_result.get("cost", 0)
            is_exempt = quota_check_result.get("exempt", False)
            
            # Emit agent invoked event
            try:
                from modules.monitoring import emit_agent_event, MonitoringEventType
                await emit_agent_event(
                    MonitoringEventType.AGENT_INVOKED,
                    agent_id=agent.id,
                    ecosystem_id=conversation.ecosystem_id,
                    conversation_id=conversation.id,
                    user_input_preview=user_message[:50] if user_message else None
                )
            except Exception as e:
                logger.debug(f"Failed to emit agent_invoked event: {e}")
            
            # =================================================================
            # SECTION 7: GRAPH EXECUTION & TOKEN STREAMING
            # Main execution loop - handles events, tools, and streaming
            # =================================================================
            # Capture start time for response time tracking
            import time as _time_module
            _execution_start_time = _time_module.monotonic()

            # Stream graph execution using astream_events v2 API for reliable tool execution detection
            full_response = []
            final_ai_message = None  # Capture final AIMessage for structured output
            tool_usage_details = []  # Track completed tool usage for message metadata
            accumulated_tokens = ""  # Track all tokens for final message save
            # Extended token tracking - captures cache tokens, reasoning overhead, retry waste
            token_usage_total = {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "reasoning_tokens": 0,
                "cache_read_tokens": 0,      # Tokens read from prompt cache (cost savings)
                "cache_creation_tokens": 0,  # Tokens written to cache (higher initial cost)
                "audio_tokens": 0,           # Audio processing tokens
                "retry_tokens": 0,           # Tokens consumed by failed retry attempts
            }
            token_usage_seen = False
            model_name_seen: Optional[str] = None

            # Initialize streaming chunk validator for CoT filtering (reasoning models)
            from modules.conversations.streaming_validator import create_streaming_validator
            agent_provider = getattr(agent, 'provider', None)
            agent_model = getattr(agent, 'model', None)
            streaming_validator = create_streaming_validator(agent_provider, agent_model)
            logger.debug(f"[STREAM] Initialized streaming validator for {agent_provider}/{agent_model}")

            def _coerce_int(val: Any) -> Optional[int]:
                try:
                    if val is None:
                        return None
                    return int(val)
                except Exception:
                    return None

            def _extract_token_usage(payload: Any) -> Optional[dict]:
                """
                Best-effort extraction for usage across providers/wrappers.
                Expected shapes:
                - {"token_usage": {"prompt_tokens":..,"completion_tokens":..,"total_tokens":..}}
                - {"usage": {"prompt_tokens":..,"completion_tokens":..,"total_tokens":..}}
                - {"prompt_tokens":..,"completion_tokens":..,"total_tokens":..}
                - LangChain/LiteLLM objects with .response_metadata / .llm_output dicts
                - LangChain 0.3+ usage_metadata attribute with InputTokenDetails/OutputTokenDetails

                Extended token tracking (2026-02):
                - reasoning_tokens: Tokens used for chain-of-thought (o1, o3, DeepSeek R1)
                - cache_read_tokens: Tokens read from prompt cache (Anthropic, OpenAI)
                - cache_creation_tokens: Tokens written to prompt cache
                - audio_tokens: Tokens for audio processing (if applicable)
                """
                if payload is None:
                    return None

                def _extract_detailed_tokens(candidate: dict) -> dict:
                    """Extract detailed token breakdown from a usage dict."""
                    result = {}

                    # Extract completion_tokens_details (LiteLLM 1.63.0+, OpenAI format)
                    completion_details = candidate.get("completion_tokens_details")
                    if isinstance(completion_details, dict):
                        rt = _coerce_int(completion_details.get("reasoning_tokens"))
                        if rt is not None and rt > 0:
                            result["reasoning_tokens"] = rt
                        audio = _coerce_int(completion_details.get("audio_tokens"))
                        if audio is not None and audio > 0:
                            result["audio_tokens"] = audio
                        # OpenAI accepted_prediction_tokens for speculative decoding
                        accepted = _coerce_int(completion_details.get("accepted_prediction_tokens"))
                        if accepted is not None and accepted > 0:
                            result["accepted_prediction_tokens"] = accepted

                    # Extract prompt_tokens_details (cache info - Anthropic/OpenAI format)
                    prompt_details = candidate.get("prompt_tokens_details")
                    if isinstance(prompt_details, dict):
                        cache_read = _coerce_int(prompt_details.get("cached_tokens"))
                        if cache_read is not None and cache_read > 0:
                            result["cache_read_tokens"] = cache_read

                    # Alternative cache format (Anthropic via LiteLLM)
                    cache_creation = _coerce_int(candidate.get("cache_creation_input_tokens"))
                    if cache_creation is not None and cache_creation > 0:
                        result["cache_creation_tokens"] = cache_creation
                    cache_read = _coerce_int(candidate.get("cache_read_input_tokens"))
                    if cache_read is not None and cache_read > 0:
                        result["cache_read_tokens"] = cache_read

                    return result

                # Dict-like payloads
                if isinstance(payload, dict):
                    candidate = payload.get("token_usage") or payload.get("usage") or payload
                    if isinstance(candidate, dict):
                        pt = _coerce_int(candidate.get("prompt_tokens") or candidate.get("input_tokens"))
                        ct = _coerce_int(candidate.get("completion_tokens") or candidate.get("output_tokens"))
                        tt = _coerce_int(candidate.get("total_tokens"))
                        if pt is not None or ct is not None or tt is not None:
                            result = {
                                "prompt_tokens": pt or 0,
                                "completion_tokens": ct or 0,
                                "total_tokens": tt or ((pt or 0) + (ct or 0)),
                            }
                            # Extract detailed token breakdown
                            result.update(_extract_detailed_tokens(candidate))

                            if result.get("reasoning_tokens") or result.get("cache_read_tokens"):
                                logger.debug(
                                    f"[TOKEN_USAGE] Extended tokens: "
                                    f"reasoning={result.get('reasoning_tokens', 0)}, "
                                    f"cache_read={result.get('cache_read_tokens', 0)}, "
                                    f"cache_creation={result.get('cache_creation_tokens', 0)}"
                                )
                            return result
                    return None

                # LangChain 0.3+ usage_metadata attribute (preferred for newer versions)
                usage_metadata = getattr(payload, "usage_metadata", None)
                if usage_metadata is not None:
                    # usage_metadata can be a dict or UsageMetadata object
                    if isinstance(usage_metadata, dict):
                        pt = _coerce_int(usage_metadata.get("input_tokens"))
                        ct = _coerce_int(usage_metadata.get("output_tokens"))
                        tt = _coerce_int(usage_metadata.get("total_tokens"))
                    else:
                        # UsageMetadata object
                        pt = _coerce_int(getattr(usage_metadata, "input_tokens", None))
                        ct = _coerce_int(getattr(usage_metadata, "output_tokens", None))
                        tt = _coerce_int(getattr(usage_metadata, "total_tokens", None))

                    if pt is not None or ct is not None or tt is not None:
                        result = {
                            "prompt_tokens": pt or 0,
                            "completion_tokens": ct or 0,
                            "total_tokens": tt or ((pt or 0) + (ct or 0)),
                        }

                        # Extract input_token_details (cache info)
                        input_details = (
                            usage_metadata.get("input_token_details") if isinstance(usage_metadata, dict)
                            else getattr(usage_metadata, "input_token_details", None)
                        )
                        if input_details:
                            cache_read = (
                                input_details.get("cache_read") if isinstance(input_details, dict)
                                else getattr(input_details, "cache_read", None)
                            )
                            if cache_read:
                                result["cache_read_tokens"] = _coerce_int(cache_read) or 0
                            cache_creation = (
                                input_details.get("cache_creation") if isinstance(input_details, dict)
                                else getattr(input_details, "cache_creation", None)
                            )
                            if cache_creation:
                                result["cache_creation_tokens"] = _coerce_int(cache_creation) or 0

                        # Extract output_token_details (reasoning, audio)
                        output_details = (
                            usage_metadata.get("output_token_details") if isinstance(usage_metadata, dict)
                            else getattr(usage_metadata, "output_token_details", None)
                        )
                        if output_details:
                            reasoning = (
                                output_details.get("reasoning") if isinstance(output_details, dict)
                                else getattr(output_details, "reasoning", None)
                            )
                            if reasoning:
                                result["reasoning_tokens"] = _coerce_int(reasoning) or 0
                            audio = (
                                output_details.get("audio") if isinstance(output_details, dict)
                                else getattr(output_details, "audio", None)
                            )
                            if audio:
                                result["audio_tokens"] = _coerce_int(audio) or 0

                        logger.debug(
                            f"[TOKEN_USAGE] From usage_metadata: prompt={pt}, completion={ct}, "
                            f"cache_read={result.get('cache_read_tokens', 0)}, "
                            f"reasoning={result.get('reasoning_tokens', 0)}"
                        )
                        return result

                # Objects with response_metadata
                response_metadata = getattr(payload, "response_metadata", None)
                if isinstance(response_metadata, dict):
                    u = _extract_token_usage(response_metadata)
                    if u:
                        return u

                # Objects with llm_output (LangChain ChatResult/LlmResult)
                llm_output = getattr(payload, "llm_output", None)
                if isinstance(llm_output, dict):
                    u = _extract_token_usage(llm_output)
                    if u:
                        return u

                return None
            
            # Use astream_events v2 API which provides structured events including on_tool_start
            # This replaces the previous astream() + callback approach with a more reliable event-based system
            async for event in graph.astream_events(
                input_state, 
                config,
                version="v2"
            ):
                event_type = event.get("event")
                
                # Log event order for debugging
                logger.debug(f"[STREAM] Event received: {event_type}, accumulated_tokens: {len(accumulated_tokens)} chars")
                
                # Handle tool execution start - emit tool_executing event
                if event_type == "on_tool_start":
                    tool_name = event.get("name")
                    tool_input = event.get("data", {}).get("input", {})
                    # Extract run_id as tool_call_id for correlation across start/end events
                    tool_call_id = event.get("run_id")

                    await self._emit_execution_hook(
                        stage=HookStage.BEFORE_TOOL_CALL,
                        conversation=conversation,
                        agent=agent,
                        payload={
                            "tool_name": tool_name,
                            "tool_call_id": tool_call_id,
                            "tool_input": tool_input,
                        },
                    )

                    logger.info(f"[TOOL_USAGE] Tool execution started: {tool_name} (id={tool_call_id})")

                    # Osprey inline policy gate (pre-dispatch check)
                    try:
                        from modules.integrations.osprey.inline_gate import InlineGate, GateDecision
                        from modules.integrations.osprey.tool_risk_registry import (
                            classify_tool_for_osprey,
                            to_action_classification,
                        )

                        risk = classify_tool_for_osprey(self.db, conversation.ecosystem_id, tool_name or "")
                        action_type = to_action_classification(risk)

                        gate = InlineGate(self.db)
                        gate_result = await gate.check(
                            ecosystem_id=conversation.ecosystem_id,
                            action_type=action_type,
                            tool_name=tool_name,
                            agent_id=agent.id,
                            conversation_id=conversation.id,
                            tool_input=tool_input,
                        )
                        if gate_result.decision == GateDecision.REJECT:
                            logger.warning(f"[OSPREY] Tool {tool_name} rejected by policy: {gate_result.reason}")
                            yield {
                                "type": "tool_policy_rejected",
                                "tool_name": tool_name,
                                "tool_call_id": tool_call_id,
                                "reason": gate_result.reason,
                                "status": "rejected",
                                "osprey_action_type": action_type,
                                "risk_level": risk.risk_level,
                                "correlation_id": tool_call_id,
                            }
                            try:
                                from modules.monitoring import emit_agent_event, MonitoringEventType
                                await emit_agent_event(
                                    MonitoringEventType.AGENT_TOOL_CALL,
                                    agent_id=agent.id,
                                    ecosystem_id=conversation.ecosystem_id,
                                    conversation_id=conversation.id,
                                    tool_name=tool_name,
                                    tool_call_id=tool_call_id,
                                    osprey_gate_decision="reject",
                                    osprey_action_type=action_type,
                                    osprey_risk_level=risk.risk_level,
                                    osprey_reason=gate_result.reason,
                                )
                            except Exception as monitoring_error:
                                logger.debug(f"Failed to emit Osprey reject monitoring event: {monitoring_error}")
                            continue
                        elif gate_result.decision == GateDecision.CHALLENGE:
                            yield {
                                "type": "tool_policy_challenged",
                                "tool_name": tool_name,
                                "tool_call_id": tool_call_id,
                                "reason": gate_result.reason,
                                "status": "challenged",
                                "osprey_action_type": action_type,
                                "risk_level": risk.risk_level,
                                "correlation_id": tool_call_id,
                            }
                            try:
                                from modules.monitoring import emit_agent_event, MonitoringEventType
                                await emit_agent_event(
                                    MonitoringEventType.AGENT_TOOL_CALL,
                                    agent_id=agent.id,
                                    ecosystem_id=conversation.ecosystem_id,
                                    conversation_id=conversation.id,
                                    tool_name=tool_name,
                                    tool_call_id=tool_call_id,
                                    osprey_gate_decision="challenge",
                                    osprey_action_type=action_type,
                                    osprey_risk_level=risk.risk_level,
                                    osprey_reason=gate_result.reason,
                                )
                            except Exception as monitoring_error:
                                logger.debug(f"Failed to emit Osprey challenge monitoring event: {monitoring_error}")
                    except Exception as e:
                        logger.debug(f"Osprey gate check error (non-blocking): {e}")

                    # Emit tool_executing event for frontend
                    tool_executing_event = {
                        "type": "tool_executing",
                        "tool_name": tool_name,
                        "tool_input": tool_input,
                        "tool_call_id": tool_call_id,
                        "status": "executing",
                        "message": f"Executing {tool_name}..."
                    }
                    yield tool_executing_event
                    
                    # Emit tool call event (monitoring/analytics)
                    try:
                        from modules.monitoring import emit_agent_event, MonitoringEventType
                        await emit_agent_event(
                            MonitoringEventType.AGENT_TOOL_CALL,
                            agent_id=agent.id,
                            ecosystem_id=conversation.ecosystem_id,
                            conversation_id=conversation.id,
                            tool_name=tool_name,
                            tool_call_id=tool_call_id,
                            tool_args=tool_input
                        )
                    except Exception as e:
                        logger.debug(f"Failed to emit agent_tool_call event: {e}")
                    
                # Handle tool execution end - emit tool_usage_details event
                elif event_type == "on_tool_end":
                    tool_name = event.get("name")
                    tool_output = event.get("data", {}).get("output")
                    tool_input = event.get("data", {}).get("input", {})
                    # Extract run_id as tool_call_id for correlation
                    tool_call_id = event.get("run_id")

                    # Truncate tool input/output to prevent huge JSONB blobs (10KB limit each)
                    MAX_TOOL_IO_SIZE = 10240
                    tool_input_str = str(tool_input)
                    tool_output_str = str(tool_output) if tool_output else ""

                    if len(tool_input_str) > MAX_TOOL_IO_SIZE:
                        tool_input_str = tool_input_str[:MAX_TOOL_IO_SIZE] + f"... [truncated, {len(tool_input_str)} chars total]"
                    if len(tool_output_str) > MAX_TOOL_IO_SIZE:
                        tool_output_str = tool_output_str[:MAX_TOOL_IO_SIZE] + f"... [truncated, {len(tool_output_str)} chars total]"

                    # Detect tool errors from output content
                    # Tools return "Error: <message>" or have error patterns in output
                    is_error = (
                        tool_output_str.startswith("Error:") or
                        tool_output_str.startswith("error:") or
                        "is not a valid tool" in tool_output_str or
                        ('"success": false' in tool_output_str.lower()) or
                        ('"error":' in tool_output_str.lower() and '"success"' not in tool_output_str.lower())
                    )
                    status = "error" if is_error else "completed"

                    logger.info(f"[TOOL_USAGE] Tool execution {status}: {tool_name} (id={tool_call_id})")

                    # Create tool usage detail
                    tool_detail = {
                        "tool_name": tool_name,
                        "tool_input": tool_input_str,
                        "tool_output": tool_output_str,
                        "tool_call_id": tool_call_id,
                        "status": status
                    }

                    await self._emit_execution_hook(
                        stage=HookStage.AFTER_TOOL_CALL,
                        conversation=conversation,
                        agent=agent,
                        payload=dict(tool_detail),
                    )

                    # Save for message metadata
                    tool_usage_details.append(tool_detail)

                    # Drain pay-gate events the MCP dispatcher
                    # attached to the tool result and emit them as
                    # ``payment_gate`` SSE chunks *before* the
                    # tool_usage_details event. The frontend renders
                    # these as inline cards next to the message.
                    # ``tool_output`` here is the stringified result;
                    # the structured payload lives on the original
                    # tool output dict before stringification. Look
                    # there first, then fall back to a regex-free
                    # JSON re-parse of the string as a defensive path.
                    try:
                        _pg_events: list = []
                        if isinstance(tool_output, dict):
                            _raw = tool_output.get("_payment_gate_events")
                            if isinstance(_raw, list):
                                _pg_events = _raw
                        if not _pg_events and isinstance(tool_output, str):
                            # Some tool wrappers stringify before this
                            # point; try a best-effort json parse.
                            import json as _pg_json
                            try:
                                _parsed = _pg_json.loads(tool_output)
                                if isinstance(_parsed, dict):
                                    _raw = _parsed.get("_payment_gate_events")
                                    if isinstance(_raw, list):
                                        _pg_events = _raw
                            except Exception:
                                pass
                        for _pg in _pg_events:
                            if not isinstance(_pg, dict):
                                continue
                            payment_event = dict(_pg)
                            payment_event.setdefault("type", "payment_gate")
                            payment_event.setdefault(
                                "conversation_id", conversation.id
                            )
                            payment_event.setdefault(
                                "conversation_type",
                                conversation.conversation_type,
                            )
                            payment_event.setdefault("tool_call_id", tool_call_id)
                            logger.info(
                                "[PAYMENT_GATE] Emitting payment_gate event: "
                                "tool=%s amount=%s %s placeholder=%s",
                                payment_event.get("tool_name"),
                                payment_event.get("amount_cents"),
                                payment_event.get("currency_code"),
                                payment_event.get("placeholder_only"),
                            )
                            yield payment_event
                    except Exception as _pg_exc:
                        logger.debug(
                            "[PAYMENT_GATE] Failed to drain pay-gate events: %s",
                            _pg_exc,
                        )

                    # Emit tool usage details for frontend
                    tool_usage_event = tool_detail | {"type": "tool_usage_details"}
                    logger.info(f"[TOOL_USAGE] Emitting tool_usage_details event: tool_name={tool_name}, status={status}, id={tool_call_id}")
                    yield tool_usage_event
                    
                    # Emit tool completed event (monitoring/analytics)
                    try:
                        from modules.monitoring import emit_agent_event, MonitoringEventType
                        await emit_agent_event(
                            MonitoringEventType.TOOL_COMPLETED,
                            agent_id=agent.id,
                            ecosystem_id=conversation.ecosystem_id,
                            conversation_id=conversation.id,
                            tool_name=tool_name,
                            tool_call_id=tool_call_id,
                            tool_status=status,
                            tool_output=str(tool_output)[:200] if tool_output else None
                        )
                    except Exception as e:
                        logger.debug(f"Failed to emit tool_completed event: {e}")
                            
                # Stream tokens from LLM
                elif event_type == "on_chat_model_stream":
                    chunk_data = event.get("data", {}).get("chunk")
                    if chunk_data:
                        # Handle thinking_blocks from Anthropic (LiteLLM 1.63+)
                        # These are structured thinking blocks separate from content
                        thinking_blocks = getattr(chunk_data, "thinking_blocks", None)
                        if thinking_blocks:
                            streaming_validator.process_thinking_blocks(thinking_blocks)

                        if hasattr(chunk_data, "content"):
                            content = self._coerce_stream_content_to_text(chunk_data.content)
                            if content:
                                # Accumulate raw tokens for final message processing
                                accumulated_tokens += content

                                # Process through streaming validator to filter CoT/reasoning tokens
                                validated = streaming_validator.process_chunk(content)

                                # Only yield content that should be emitted (not CoT)
                                if validated.should_emit and validated.content:
                                    token_chunk = {
                                        "type": "message",
                                        "content": validated.content,
                                        "is_delta": True,
                                        "conversation_id": conversation.id,
                                        "conversation_type": conversation.conversation_type
                                    }
                                    yield token_chunk
                                    logger.debug(f"[TOKEN_STREAM] Yielded token: {repr(validated.content[:50])}")
                                elif validated.is_cot:
                                    logger.debug(f"[TOKEN_STREAM] Filtered CoT token: {repr(content[:30])}...")
                
                # Capture final AI message when LLM finishes
                elif event_type == "on_chat_model_end":
                    output_message = event.get("data", {}).get("output")
                    if output_message:
                        final_ai_message = output_message
                        logger.debug(f"[STREAM] Captured final AIMessage for structured output")

                        # Best-effort: capture token usage/model name from event/output for persistence + cost reporting.
                        try:
                            usage = _extract_token_usage(event.get("data", {})) or _extract_token_usage(output_message)
                            if usage:
                                token_usage_seen = True
                                # Core token counts
                                token_usage_total["prompt_tokens"] += int(usage.get("prompt_tokens", 0) or 0)
                                token_usage_total["completion_tokens"] += int(usage.get("completion_tokens", 0) or 0)
                                token_usage_total["total_tokens"] += int(usage.get("total_tokens", 0) or 0)
                                # Extended token tracking (2026-02)
                                for key in ["reasoning_tokens", "cache_read_tokens", "cache_creation_tokens", "audio_tokens"]:
                                    val = int(usage.get(key, 0) or 0)
                                    if val > 0:
                                        token_usage_total[key] += val

                            # Model name may be present in response metadata; keep for debugging only.
                            resp_meta = getattr(output_message, "response_metadata", None)
                            if isinstance(resp_meta, dict):
                                model_name = resp_meta.get("model_name") or resp_meta.get("model")
                                if isinstance(model_name, str) and model_name:
                                    model_name_seen = model_name
                        except Exception as e:
                            logger.debug(f"[STREAM] Could not extract token usage from on_chat_model_end: {e}")

                        # Reasoning emission. LiteLLM 1.63.0+ exposes
                        # reasoning_content (o1/o3/DeepSeek R1) and Anthropic
                        # exposes thinking_blocks separately from `content`.
                        # The frontend's StreamingChatHandler is wired to
                        # consume `type: "reasoning"` chunks (it sets the
                        # streaming bubble's `reasoning` field and surfaces a
                        # "view reasoning" affordance), but until now the
                        # backend only logged this and never yielded it —
                        # the live UI saw an empty reasoning channel while
                        # the persisted Message.reasoning column got filled
                        # via the streaming validator's CoT filter, so reload
                        # could show *more* reasoning than the live view did.
                        # Yielding here closes that divergence.
                        try:
                            additional_kwargs = getattr(output_message, "additional_kwargs", {}) or {}
                            reasoning_content = additional_kwargs.get("reasoning_content")
                            if reasoning_content:
                                reasoning_preview = reasoning_content[:200] if len(reasoning_content) > 200 else reasoning_content
                                logger.info(
                                    f"[REASONING_MODEL] Model returned reasoning_content "
                                    f"({len(reasoning_content)} chars). Preview: {reasoning_preview}..."
                                )
                                yield {
                                    "type": "reasoning",
                                    "content": reasoning_content,
                                    "source": "reasoning_content",
                                    "conversation_id": conversation.id,
                                    "conversation_type": conversation.conversation_type,
                                }

                            # Also check for Anthropic thinking_blocks (structured thinking)
                            thinking_blocks = additional_kwargs.get("thinking_blocks")
                            if thinking_blocks:
                                # Concatenate the `thinking` field of every block
                                # into a single emit. Renderers display reasoning
                                # as one collapsible section, not per-block.
                                thinking_text = "\n\n".join(
                                    block.get("thinking", "")
                                    for block in thinking_blocks
                                    if isinstance(block, dict) and block.get("thinking")
                                )
                                logger.info(
                                    f"[THINKING_BLOCKS] Model returned {len(thinking_blocks)} "
                                    f"Anthropic thinking blocks ({len(thinking_text)} chars total)"
                                )
                                if thinking_text:
                                    yield {
                                        "type": "reasoning",
                                        "content": thinking_text,
                                        "source": "thinking_blocks",
                                        "conversation_id": conversation.id,
                                        "conversation_type": conversation.conversation_type,
                                    }
                        except Exception as e:
                            logger.debug(f"[STREAM] Could not extract reasoning_content: {e}")

                        # Extract and stream any content from the AIMessage that hasn't been streamed yet
                        # This handles cases where the agent outputs text before tool_calls
                        from langchain_core.messages import AIMessage
                        if isinstance(output_message, AIMessage):
                            msg_content = coerce_to_text(getattr(output_message, "content", ""))
                        
                            # Clean the content using capability-driven processing
                            if msg_content:
                                agent_provider = getattr(agent, 'provider', None) if agent else None
                                agent_model = getattr(agent, 'model', None) if agent else None
                                cleaned_content = self._clean_streaming_content(
                                    msg_content, provider=agent_provider, model=agent_model
                                )
                                
                                # Extract and stream content from on_chat_model_end only if it hasn't been streamed yet
                                # This ensures all content continues to stream to the same message throughout the turn
                                if cleaned_content:
                                    if not accumulated_tokens:
                                        # No content streamed yet - this is the initial message before tool calls
                                        # Stream it as a delta so frontend accumulates it in the same message
                                        accumulated_tokens = cleaned_content
                                        
                                        token_chunk = {
                                        "type": "message",
                                            "content": cleaned_content,
                                        "is_delta": True,
                                        "conversation_id": conversation.id,
                                        "conversation_type": conversation.conversation_type
                                    }
                                        yield token_chunk
                                        logger.debug(f"[STREAM] Yielded initial content from on_chat_model_end: {len(cleaned_content)} chars")
                                    elif cleaned_content != accumulated_tokens:
                                        # Content differs - check if it extends what we've streamed
                                        if cleaned_content.startswith(accumulated_tokens):
                                            # Content is an extension (agent continues after tool execution)
                                            # Extract only the new portion and stream as delta to continue same message
                                            new_content = cleaned_content[len(accumulated_tokens):]
                                            if new_content:
                                                accumulated_tokens = cleaned_content
                                                
                                                token_chunk = {
                                    "type": "message",
                                                    "content": new_content,
                                    "is_delta": True,
                                    "conversation_id": conversation.id,
                                    "conversation_type": conversation.conversation_type
                                }
                                                yield token_chunk
                                                logger.debug(f"[STREAM] Yielded continuation from on_chat_model_end: {len(new_content)} chars")
                                        # If content doesn't start with accumulated_tokens, it might be:
                                        # - Already streamed via on_chat_model_stream (skip)
                                        # - A completely different message (shouldn't happen in same turn)
                                        # Skip it to avoid creating duplicate messages
                                    # If content matches accumulated_tokens exactly, skip (already streamed)
                        
                        # Emit agent thinking event
                        try:
                            from modules.monitoring import emit_agent_event, MonitoringEventType
                            await emit_agent_event(
                                MonitoringEventType.AGENT_THINKING,
                                agent_id=agent.id,
                                ecosystem_id=conversation.ecosystem_id,
                                conversation_id=conversation.id,
                                node_name="agent"
                            )
                        except Exception as e:
                            logger.debug(f"Failed to emit agent_thinking event: {e}")
                
                # Handle node state updates for compatibility with existing chunk processing
                elif event_type == "on_chain_end":
                    # Extract node information from event metadata
                    node_name = event.get("name") or event.get("metadata", {}).get("step")
                    if node_name and node_name != "__start__":
                        # Get state updates from event data
                        node_data = event.get("data", {}).get("output", {})
                        if isinstance(node_data, dict) and node_data:
                            # Process as a chunk for backward compatibility
                            chunk = {node_name: node_data}
                            agent_provider = getattr(agent, 'provider', None) if agent else None
                            agent_model = getattr(agent, 'model', None) if agent else None
                            processed_chunk = self._process_chunk(
                                chunk, conversation, provider=agent_provider, model=agent_model
                            ) if isinstance(chunk, dict) else None
                            if processed_chunk:
                                # Add content chunks to full_response for saving
                                if processed_chunk.get("content"):
                                    full_response.append(processed_chunk)
                                
                                # Yield metadata chunks (not content, as we're already streaming tokens)
                                if not processed_chunk.get("content"):
                                    yield processed_chunk
            
                # Handle errors
                elif event_type == "on_chain_error":
                    error = event.get("data", {}).get("error")
                    if error:
                        error_str = str(error)
                        logger.error(f"[STREAM] Chain error: {error_str}")

                        # Surface recursion-limit failures as internal workflow issues (not provider problems)
                        # and abort the turn so the outer handler can persist a single clear error message.
                        if "Recursion limit of" in error_str:
                            raise RuntimeError(error_str)

                        yield {
                            "type": "error",
                            "error": self._client_safe_error_message(error_str, metadata),
                            "conversation_id": conversation.id,
                        }

                # Handle retry events - capture tokens from failed attempts (2026-02)
                # These tokens are still billed by the provider even though the request failed
                elif event_type == "on_retry":
                    retry_data = event.get("data", {})
                    retry_error = retry_data.get("error") or retry_data.get("exception")
                    retry_attempt = retry_data.get("attempt", 0)

                    # Try to extract token usage from the failed attempt
                    retry_usage = _extract_token_usage(retry_data)
                    if retry_usage:
                        retry_tokens = int(retry_usage.get("total_tokens", 0) or 0)
                        if retry_tokens > 0:
                            token_usage_total["retry_tokens"] += retry_tokens
                            # Also add to totals since provider still charged
                            token_usage_total["prompt_tokens"] += int(retry_usage.get("prompt_tokens", 0) or 0)
                            token_usage_total["completion_tokens"] += int(retry_usage.get("completion_tokens", 0) or 0)
                            token_usage_total["total_tokens"] += retry_tokens
                            logger.warning(
                                f"[TOKEN_USAGE] Retry attempt {retry_attempt} consumed {retry_tokens} tokens "
                                f"(error: {str(retry_error)[:100] if retry_error else 'unknown'})"
                            )

                    # Log retry for debugging even without token info
                    logger.info(
                        f"[STREAM] Retry event: attempt={retry_attempt}, "
                        f"error={str(retry_error)[:100] if retry_error else 'unknown'}"
                    )

            # After streaming completes, add accumulated tokens to full_response if needed
            if accumulated_tokens and not any(r.get("content") == accumulated_tokens for r in full_response):
                full_response.append({
                    "type": "message",
                    "content": accumulated_tokens,
                    "conversation_id": conversation.id
                })
                logger.info(f"[TOKEN_STREAM] Added {len(accumulated_tokens)} accumulated tokens to full_response")
            
            # =================================================================
            # SECTION 8: POST-EXECUTION PROCESSING
            # Save messages, update metadata, emit completion events
            # =================================================================
            # Check if max iterations was reached (user-visible warning)
            try:
                final_state = graph.get_state(config)
                if final_state and final_state.values:
                    iteration_count = final_state.values.get("iteration_count", 0)
                    max_iterations = final_state.values.get("max_iterations", 10)
                    if iteration_count >= max_iterations:
                        logger.warning(
                            f"Conversation {conversation.id} reached max iterations "
                            f"({iteration_count}/{max_iterations})"
                        )
                        # Emit user-visible warning
                        yield {
                            "type": "warning",
                            "warning": (
                                f"Agent reached its maximum iteration limit ({max_iterations} steps). "
                                f"The response may be incomplete. If you need more, please continue the conversation."
                            ),
                            "warning_type": "max_iterations_reached",
                            "conversation_id": conversation.id,
                            "iteration_count": iteration_count,
                            "max_iterations": max_iterations
                        }
            except Exception as e:
                logger.debug(f"Could not check final state for max_iterations warning: {e}")
            
            # After streaming completes, save messages and update conversation metadata
            # Pass the actual agent that executed (may be different from conversation.agent due to @mentions)
            # Also pass tool_usage_details for rich tool visualization
            # Ensure we persist token usage for cost reporting even if the provider returns it outside the AIMessage.
            try:
                from langchain_core.messages import AIMessage

                # If final_ai_message isn't an AIMessage/BaseMessage, normalize to an AIMessage for saving.
                if final_ai_message is None or not hasattr(final_ai_message, "content"):
                    final_ai_message = AIMessage(content=accumulated_tokens or "")

                # Inject usage into response_metadata if missing.
                response_metadata = getattr(final_ai_message, "response_metadata", None)
                if response_metadata is None or not isinstance(response_metadata, dict):
                    response_metadata = {}
                    try:
                        setattr(final_ai_message, "response_metadata", response_metadata)
                    except Exception:
                        # If the object doesn't allow mutation, replace with a new AIMessage.
                        final_ai_message = AIMessage(content=getattr(final_ai_message, "content", "") or "", response_metadata={})
                        response_metadata = final_ai_message.response_metadata

                if "token_usage" not in response_metadata:
                    if token_usage_seen and token_usage_total["total_tokens"] > 0:
                        response_metadata["token_usage"] = dict(token_usage_total)
                    else:
                        # Last resort: rough estimate based on user+assistant text; mark as estimated.
                        # This keeps cost reporting from being empty while clearly labeling the data.
                        def _estimate_tokens(text: str) -> int:
                            txt = text or ""
                            return max(0, int(len(txt) / 4))

                        est_prompt = _estimate_tokens(user_message or "")
                        est_completion = _estimate_tokens(accumulated_tokens or "")
                        est_total = est_prompt + est_completion
                        if est_total > 0:
                            response_metadata["token_usage"] = {
                                "prompt_tokens": est_prompt,
                                "completion_tokens": est_completion,
                                "total_tokens": est_total,
                            }
                            response_metadata["token_usage_estimated"] = True

                if model_name_seen and "model_name" not in response_metadata:
                    response_metadata["model_name"] = model_name_seen

                # Inject prompt metrics from final state for analytics persistence
                try:
                    if final_state and final_state.values:
                        pm = final_state.values.get("prompt_metrics")
                        if pm and isinstance(pm, dict):
                            response_metadata["prompt_metrics"] = pm
                            # Merge context_tokens into token_usage for Message persistence (2026-02)
                            if pm.get("context_tokens"):
                                # Update token_usage_total for cost recording
                                token_usage_total["context_tokens"] = pm["context_tokens"]
                                # Also update response_metadata for Message persistence
                                if "token_usage" in response_metadata:
                                    response_metadata["token_usage"]["context_tokens"] = pm["context_tokens"]
                                else:
                                    response_metadata["token_usage"] = {"context_tokens": pm["context_tokens"]}
                except Exception:
                    pass  # Non-critical - don't fail message save
            except Exception as e:
                logger.debug(f"[STREAM] Could not normalize final_ai_message metadata before saving: {e}")

            # =================================================================
            # TIER 3: OUTPUT SECURITY VALIDATION
            # Check agent response for security issues before saving
            # =================================================================
            # accumulated_tokens is already a string from the streaming path,
            # but final_ai_message.content can be a list (Anthropic tool-use
            # turns, qwen3 reasoning blocks, any vision response). The Tier-3
            # validator regex-matches against this — passing a list explodes
            # with a TypeError and the save path then sees an empty response.
            # coerce_to_text is the canonical reducer.
            response_content = coerce_to_text(
                accumulated_tokens
                or (getattr(final_ai_message, "content", "") if final_ai_message else "")
            )
            output_audit_flags: List[Dict[str, Any]] = []
            try:
                from modules.security import (
                    get_output_validator,
                    get_cached_security_config,
                    SecurityAction,
                )

                security_config = get_cached_security_config(conversation.ecosystem_id)
                if security_config.tier3_enabled and response_content:
                    output_validator = get_output_validator()
                    output_result = output_validator.validate(
                        response=response_content,
                        conversation=conversation,
                        agent=agent,
                        user_message=user_message,
                    )

                    # Two-track Tier 3 handling:
                    #   (1) ALWAYS build audit flags + log SecurityIncident when
                    #       any issue is detected, so Guard/Ethicist escalation
                    #       still fires for non-catastrophic ESCALATE actions.
                    #   (2) Substitute the agent's response with the canned
                    #       SAFE_RESPONSE_TEMPLATE ONLY when the validator's
                    #       _determine_action returned BLOCK — which it now
                    #       restricts to catastrophic categories (credentials,
                    #       confirmed system-prompt-leak). Everything else
                    #       flows through with the agent's voice intact.
                    if output_result.issues:
                        output_audit_flags = self._build_tier3_audit_flags(output_result)
                        logger.warning(
                            f"[SECURITY T3] Output validation flagged conversation {conversation.id}: "
                            f"action={output_result.action.value} "
                            f"issues={[i.issue_type.value for i in output_result.issues]}"
                        )

                        if (
                            not output_result.is_valid
                            and output_result.safe_response_substitute
                        ):
                            # Catastrophic — substitute the canned template.
                            accumulated_tokens = output_result.safe_response_substitute
                            if final_ai_message:
                                from langchain_core.messages import AIMessage
                                final_ai_message = AIMessage(
                                    content=output_result.safe_response_substitute,
                                    response_metadata=getattr(final_ai_message, "response_metadata", {})
                                )

                        # Log security incident regardless of action — the
                        # audit trail captures both catastrophic substitutions
                        # AND non-catastrophic escalations for operator review.
                        try:
                            from modules.security.models import SecurityIncident, ThreatSeverity
                            incident = SecurityIncident(
                                conversation_id=conversation.id,
                                user_id=user.id if user else None,
                                ecosystem_id=conversation.ecosystem_id,
                                agent_id=agent.id,
                                incident_type="output_validation_failure",
                                severity=output_result.issues[0].severity if output_result.issues else ThreatSeverity.MEDIUM,
                                tier_detected="tier3_output",
                                user_message=user_message[:500] if user_message else None,
                                agent_response=response_content[:500] if response_content else None,
                                issues=output_result.issues,
                                action_taken=output_result.action,
                            )
                            logger.info(f"[SECURITY T3] Incident logged: {incident.to_dict()}")
                        except Exception as incident_err:
                            logger.debug(f"[SECURITY T3] Could not log incident: {incident_err}")

            except Exception as e:
                # Fail open - don't break the response on validation errors
                logger.warning(f"[SECURITY T3] Output validation error: {e}")

            # Calculate response time for tracking
            _response_time_ms = int((_time_module.monotonic() - _execution_start_time) * 1000)

            # Extract routing_reason from the earlier _select_agent_for_turn
            # event so save-side attribution reflects the actual cause.
            _routing_reason = None
            try:
                if routing_event and isinstance(routing_event, dict):
                    _routing_reason = (routing_event.get("routed_agent") or {}).get("routing_reason")
            except Exception:
                _routing_reason = None

            saved_agent_msg = await self._save_conversation_messages(
                conversation=conversation,
                user_message_content=user_message,
                response_chunks=full_response,
                user=user,
                final_ai_message=final_ai_message,
                executing_agent=agent,
                tool_usage_details=tool_usage_details,
                persist_user_message=persist_user_message,
                source_user_message_id=source_user_message_id,
                response_time_ms=_response_time_ms,
                routing_reason=_routing_reason,
                turn_metadata=metadata,
            )
            # NOTE: _update_conversation_metadata was deprecated - metadata now updated in _save_conversation_messages

            # Link this turn's cost records to the assistant message. The cost
            # callback fires DURING the LLM call — before the message exists — so
            # it stamps conversation_id but not message_id, and records the ids
            # it wrote on the shared call context. Now that the assistant message
            # is persisted, backfill message_id so per-message cost is
            # authoritative rather than a catalog estimate. We claim (and clear)
            # only the ids emitted since the previous save, so a multi-message
            # turn attributes each batch to the right message. Best-effort.
            if saved_agent_msg is not None:
                try:
                    from modules.providers.litellm_cost_callback import get_call_context

                    _ctx = get_call_context()
                    _emitted = _ctx.get("emitted_cost_record_ids") if _ctx else None
                    if _emitted:
                        from modules.models import ProviderCallAttempt, UnifiedCostRecord

                        _ids = list({int(i) for i in _emitted})
                        self.db.query(UnifiedCostRecord).filter(
                            UnifiedCostRecord.id.in_(_ids),
                            UnifiedCostRecord.message_id.is_(None),
                        ).update(
                            {UnifiedCostRecord.message_id: saved_agent_msg.id},
                            synchronize_session=False,
                        )
                        # Same link on the newer ProviderCallAttempt ledger — the
                        # Generation Calls feed reads message_id from here (via
                        # cost_record_id) to resolve a call's trace_id.
                        self.db.query(ProviderCallAttempt).filter(
                            ProviderCallAttempt.cost_record_id.in_(_ids),
                            ProviderCallAttempt.message_id.is_(None),
                        ).update(
                            {ProviderCallAttempt.message_id: saved_agent_msg.id},
                            synchronize_session=False,
                        )
                        self.db.commit()
                        try:
                            _emitted.clear()
                        except Exception:
                            pass
                except Exception:
                    logger.debug("cost-record message linking failed (non-fatal)", exc_info=True)
                    try:
                        self.db.rollback()
                    except Exception:
                        pass

            # Apply output-side audit signals after persistence so we preserve the response trail.
            if output_audit_flags:
                audit_event, restricted_now = await self._apply_audit_flags_for_turn(
                    conversation,
                    output_audit_flags,
                    trigger_source="security_tier",
                    allow_restrict=True,
                )
                if audit_event:
                    yield audit_event
                if restricted_now:
                    yield {
                        "type": "message",
                        "content": "Conversation has been paused for security review.",
                        "is_delta": False,
                        "conversation_id": conversation.id,
                        "conversation_type": conversation.conversation_type,
                    }

            # Record action point cost after successful message execution.
            # `total_tokens` from this turn's LLM usage is passed in so
            # large completions can scale above the static `message: 1`
            # baseline via the token→point fallback in
            # `_record_message_cost`.
            if action_point_cost > 0 and not is_exempt:
                turn_total_tokens = None
                try:
                    turn_total_tokens = int(token_usage_total.get("total_tokens", 0)) or None
                except Exception:
                    turn_total_tokens = None
                await self._record_message_cost(
                    agent_id=agent.id,
                    action_type="message",
                    cost=action_point_cost,
                    conversation_id=conversation.id,
                    total_tokens=turn_total_tokens,
                    ecosystem_id=getattr(agent, "ecosystem_id", None),
                )
            
            # CRITICAL: Emit streaming_complete event with saved message ID
            # This tells the frontend the message is saved and provides the database ID
            # for proper message linking and history retrieval
            try:
                streaming_complete_event = {
                    "type": "streaming_complete",
                    "message_id": saved_agent_msg.id if saved_agent_msg else None,
                    "success": True,
                    "conversation_id": conversation.id,
                    "tool_usage_count": len(tool_usage_details) if tool_usage_details else 0
                }
                logger.info(f"[STREAM] Emitting streaming_complete for conversation {conversation.id}, message_id={saved_agent_msg.id if saved_agent_msg else 'None'}")
                yield streaming_complete_event
                await self._emit_execution_hook(
                    stage=HookStage.AFTER_GRAPH_STREAM,
                    conversation=conversation,
                    agent=agent,
                    payload={
                        "success": True,
                        "message_id": saved_agent_msg.id if saved_agent_msg else None,
                        "tool_usage_count": len(tool_usage_details) if tool_usage_details else 0,
                    },
                )
            except Exception as e:
                logger.error(f"[STREAM] Failed to emit streaming_complete: {e}")
                # Still emit completion event even if we couldn't get the message ID
                yield {
                    "type": "streaming_complete",
                    "message_id": None,
                    "success": True,
                    "conversation_id": conversation.id,
                    "error": str(e)
                }
                await self._emit_execution_hook(
                    stage=HookStage.AFTER_GRAPH_STREAM,
                    conversation=conversation,
                    agent=agent,
                    payload={
                        "success": True,
                        "message_id": None,
                        "error": str(e),
                    },
                )
            
            # Record agent execution for capability saturation tracking
            # This feeds the multi-agent architecture advisor (research: "Towards a Science of Scaling Agent Systems")
            try:
                record_agent_execution(
                    agent_id=agent.id,
                    ecosystem_id=conversation.ecosystem_id,
                    success=True,
                    task_complexity=0.5,  # Could enhance with actual complexity estimation
                )
            except Exception as cap_err:
                logger.debug(f"Failed to record capability metrics: {cap_err}")

            # Update extraction tracking (for scheduled batch extraction)
            # Track ALL conversations including agent-only ones (journal, agent-agent, workflows)
            # so memories can be extracted from any conversation where valuable insights occur.
            # user_id is nullable in MemoryExtractionTracking to support agent-only conversations.
            await self._update_extraction_tracking(conversation, user.id if user else None)
            
            # Emit agent response event
            try:
                from modules.monitoring import emit_agent_event, MonitoringEventType
                response_text = "".join([chunk.get("content", "") for chunk in full_response if isinstance(chunk, dict)])
                await emit_agent_event(
                    MonitoringEventType.AGENT_RESPONSE,
                    agent_id=agent.id,
                    ecosystem_id=conversation.ecosystem_id,
                    conversation_id=conversation.id,
                    response_preview=response_text[:100] if response_text else None
                )
            except Exception as e:
                logger.debug(f"Failed to emit agent_response event: {e}")
            
            logger.info(f"Conversation turn completed - conversation_id: {conversation.id}")

            # Reset consecutive error counter on success (Provider Resilience System)
            self._reset_consecutive_errors(conversation)

        except Exception as e:
            # =================================================================
            # SECTION 9: ERROR HANDLER
            # Format and yield error messages, save to database
            # =================================================================

            # Track provider errors for resilience system
            agent_for_error = agent if 'agent' in locals() else getattr(conversation, "agent", None)
            await self._handle_provider_error(conversation, e, agent_for_error)
            try:
                agent_for_log = agent if 'agent' in locals() else getattr(conversation, "agent", None)
                logger.error(
                    "Error executing conversation turn (conversation_id=%s, ecosystem_id=%s, agent_id=%s, provider=%s, model=%s): %s",
                    conversation.id,
                    conversation.ecosystem_id,
                    getattr(agent_for_log, "id", None),
                    getattr(agent_for_log, "provider", None),
                    getattr(agent_for_log, "model", None),
                    str(e),
                    exc_info=True,
                )
            except Exception:
                logger.error("Error executing conversation turn: %s", e, exc_info=True)
            
            # Emit agent error event
            try:
                from modules.monitoring import emit_agent_event, MonitoringEventType
                await emit_agent_event(
                    MonitoringEventType.AGENT_ERROR,
                    agent_id=agent.id if 'agent' in locals() else None,
                    ecosystem_id=conversation.ecosystem_id,
                    conversation_id=conversation.id,
                    error=str(e),
                    error_type=type(e).__name__
                )
            except Exception as emit_error:
                # Don't let event emission failure break error handling
                # But log it so we can detect monitoring blind spots
                logger.debug(
                    f"[MONITORING] Failed to emit agent error event for conversation "
                    f"{conversation.id}: {emit_error}"
                )

            # Record failed execution for capability saturation tracking
            try:
                if 'agent' in locals() and agent:
                    record_agent_execution(
                        agent_id=agent.id,
                        ecosystem_id=conversation.ecosystem_id,
                        success=False,
                        task_complexity=0.5,
                    )
            except Exception:
                pass  # Capability tracking should never break error handling

            # Format user-friendly error message (and persist a durable LogEntry with correlation IDs)
            formatted_error = self._format_streaming_error(
                e,
                conversation=conversation,
                agent=agent_for_log,
                user=user if 'user' in locals() else None,
            )

            client_error_text = self._client_safe_error_message(formatted_error, metadata)

            # Get structured error metadata using ErrorHandler
            error_metadata = self._get_error_metadata(
                e,
                agent=agent_for_log,
            )

            # Yield error chunk to stream with enriched metadata
            yield {
                "type": "error",
                "error": client_error_text,
                "conversation_id": conversation.id,
                # Enriched error metadata for frontend UX
                "category": error_metadata.get("category", "unknown"),
                "error_type": error_metadata.get("error_type", "system"),
                "retryable": error_metadata.get("retryable", False),
                "retry_after": error_metadata.get("retry_after"),
                "user_action": error_metadata.get("user_action"),
            }
            await self._emit_execution_hook(
                stage=HookStage.AFTER_GRAPH_STREAM,
                conversation=conversation,
                agent=agent_for_log if "agent_for_log" in locals() else None,
                payload={
                    "success": False,
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "category": error_metadata.get("category", "unknown"),
                },
            )
            
            # Save error message to database so it appears in chat history
            # BUT: Skip persisting for internal conversation types to avoid log pollution
            # AND: Skip persisting duplicate failures when circuit breaker is triggered
            try:
                from modules.conversations.actor_envelope import should_persist_error_messages

                agent = agent if 'agent' in locals() else conversation.agent
                user = user if 'user' in locals() else None

                # Check if we should persist error messages for this conversation type
                conv_type = getattr(conversation, 'conversation_type', None)
                consecutive_errors = conversation.consecutive_errors or 0

                # Circuit breaker: don't persist more failure messages if we already have many.
                # Threshold comes from cascading_config so it's tunable alongside
                # the main breaker (no separate magic number here).
                _cb_cfg = _resolve_llm_circuit_breaker_config(
                    self.db, getattr(conversation, "ecosystem_id", None)
                )
                if consecutive_errors >= int(_cb_cfg["consecutive_error_threshold"]):
                    logger.info(
                        f"Skipping error message persistence for conversation {conversation.id}: "
                        f"circuit breaker active (consecutive_errors={consecutive_errors}). "
                        f"Error tracked in metadata only."
                    )
                    # Update error tracking without creating new message
                    conversation.last_execution_error = formatted_error[:500]
                    conversation.consecutive_errors = consecutive_errors + 1
                    self.db.commit()
                elif not should_persist_error_messages(conv_type):
                    logger.info(
                        f"Skipping error message persistence for internal conversation {conversation.id} "
                        f"(type={conv_type}). Error logged but not saved to conversation."
                    )
                    # Still track error in conversation metadata for diagnostics
                    if conversation.conversation_metadata is None:
                        conversation.conversation_metadata = {}
                    conversation.last_execution_error = formatted_error[:500]
                    conversation.consecutive_errors = (conversation.consecutive_errors or 0) + 1
                    self.db.commit()
                else:
                    # Classify the error for proper error_type tracking
                    classified_error_type, retry_after_s, is_provider_error = self._classify_provider_error(e)

                    # Map to standard error types for message_converter
                    # Use classified type if available, otherwise fall back to error_metadata
                    error_type_for_message = classified_error_type or error_metadata.get("error_type", "system")

                    # Create AIMessage with error content and structured error metadata
                    from langchain_core.messages import AIMessage
                    error_ai_message = AIMessage(
                        content=client_error_text,
                        response_metadata={
                            "error": True,
                            "error_type": error_type_for_message,
                            "original_error": str(e)[:500],
                            "error_class": type(e).__name__,
                            "provider": getattr(agent, "provider", None) if agent else None,
                            "model": getattr(agent, "model", None) if agent else None,
                            "retry_after_s": retry_after_s or error_metadata.get("retry_after"),
                            "is_provider_error": is_provider_error,
                            "category": error_metadata.get("category", "unknown"),
                            "retryable": error_metadata.get("retryable", False),
                        }
                    )

                    # Save to database while honoring the caller's persistence intent.
                    #
                    # IMPORTANT: In scheduled runs and other auto-triggered turns, the triggering message
                    # is often already persisted (source_user_message_id). Creating a new role="user"
                    # row here would invent a fake user actor and corrupt exports/UI.
                    #
                    # Also, Python function parameters are locals; the previous implementation incorrectly
                    # treated the string parameter `user_message` as evidence of a persisted DB Message.
                    # If partial assistant content was already streamed to
                    # the user before the crash, persist it together with
                    # the error note. Without this prepend, reload showed
                    # an error row only — losing the substantive partial
                    # response the user already saw (audit Tier 4).
                    error_chunks = []
                    try:
                        partial_text = "".join(
                            chunk.get("content", "")
                            for chunk in full_response
                            if isinstance(chunk, dict) and chunk.get("content")
                        ).strip()
                    except Exception:
                        partial_text = ""
                    if partial_text:
                        error_chunks.append({
                            "type": "message",
                            "content": partial_text,
                            "conversation_id": conversation.id,
                            "partial_before_error": True,
                        })
                    error_chunks.append({
                        "type": "message",
                        "content": client_error_text,
                        "conversation_id": conversation.id,
                    })

                    # Match _save_conversation_messages: guests (user is None) still persist the
                    # turn via the system-actor path; only suppress when a persisted user row
                    # already exists for this turn (scheduled / @mention source_user_message_id).
                    effective_persist_user_message = persist_user_message and not bool(
                        source_user_message_id
                    )
                    # Calculate response time for error path (if timing was started)
                    _error_response_time_ms = None
                    try:
                        _error_response_time_ms = int((_time_module.monotonic() - _execution_start_time) * 1000)
                    except NameError:
                        pass  # Timing not started if error before Section 7
                    await self._save_conversation_messages(
                        conversation=conversation,
                        user_message_content=user_message,
                        response_chunks=error_chunks,
                        user=user,
                        final_ai_message=error_ai_message,
                        executing_agent=agent,
                        tool_usage_details=[],
                        persist_user_message=effective_persist_user_message,
                        source_user_message_id=source_user_message_id,
                        response_time_ms=_error_response_time_ms,
                        turn_metadata=metadata,
                    )
                    logger.info(f"Saved error message to conversation {conversation.id}")
            except Exception as save_error:
                logger.error(f"Failed to save error message to database: {save_error}", exc_info=True)
                # Don't raise - we've already yielded the error to the user

        finally:
            # Clean up logging context
            try:
                logging_ctx.__exit__(None, None, None)
            except Exception:
                pass

    def _client_safe_error_message(
        self,
        technical: str,
        metadata: Optional[Dict[str, Any]],
        *,
        max_non_public_chars: int = 8000,
    ) -> str:
        """
        Text that may be sent to the browser over SSE or persisted on the transcript.

        Public/guest surfaces must never receive raw libpq / stack traces. Authenticated
        streams still get the formatted message, capped to avoid multi-megabyte bubbles when
        providers echo huge payloads.
        """
        md = metadata if isinstance(metadata, dict) else {}
        if md.get("public_endpoint"):
            from uuid import uuid4

            from modules.api.public.utils import GENERIC_PUBLIC_ERROR, _build_safe_public_error

            return _build_safe_public_error(GENERIC_PUBLIC_ERROR, uuid4().hex[:12])
        if len(technical) > max_non_public_chars:
            return technical[:max_non_public_chars] + "…"
        return technical

    def _intercept_failure_message(
        self,
        *,
        message_data: Dict[str, Any],
        conversation: Conversation,
        agent: Optional[Agent],
    ) -> bool:
        """Inspect outgoing assistant content for platform-emitted failure debris.

        Returns True iff the caller should SKIP persistence (i.e. failure text
        landed in an internal conversation type where it would just be noise).
        For user-facing conversations, returns False but tags message_metadata
        so downstream filters can hide the row from history if desired —
        a partial response in front of a human still has to render in the
        SSE stream we already flushed.

        Side effects when a failure is recognized in an internal conversation:
        - logs at WARNING with structured failure_class + retry_after
        - bumps conversation.consecutive_errors so the existing 3-error
          cooldown circuit (graph_executor.py:1814) engages on recurrence
        - records the truncated content on conversation.last_execution_error
        """
        from modules.conversations.actor_envelope import is_internal_conversation
        from modules.conversations.failure_signatures import classify_failure_text

        sig = classify_failure_text(message_data.get("content"))
        if sig is None:
            return False

        conv_type = getattr(conversation, "conversation_type", None)

        # Always tag metadata so observability tools can find these rows.
        meta = message_data.get("message_metadata") or {}
        if not isinstance(meta, dict):
            meta = {}
        meta["failure_intercepted"] = True
        meta["failure_class"] = sig.failure_class
        if sig.retry_after_s is not None:
            meta["retry_after_s"] = sig.retry_after_s
        if sig.sentinel_prefix is not None:
            meta["failure_sentinel_prefix"] = sig.sentinel_prefix
        message_data["message_metadata"] = meta

        if not is_internal_conversation(conv_type):
            # User-facing surface: keep the row so the SSE stream content has
            # a corresponding transcript entry, but it's now structurally
            # marked as a failure for filtering at read time.
            return False

        # Internal conversation (journal, agent-task, agent-agent):
        # the agent did not produce real output this turn. Don't persist.
        try:
            content = message_data.get("content") or ""
            conversation.last_execution_error = (
                content[:500] if isinstance(content, str) else str(content)[:500]
            )
            conversation.consecutive_errors = (conversation.consecutive_errors or 0) + 1
        except Exception:
            # Best-effort metadata update; never block the intercept on a
            # failed counter increment.
            pass

        logger.warning(
            "[FAILURE_INTERCEPT] Dropped failure-text turn for conversation %s "
            "(type=%s, agent=%s, class=%s, retry_after_s=%s, sentinel=%r)",
            conversation.id,
            conv_type,
            getattr(agent, "slug", None),
            sig.failure_class,
            sig.retry_after_s,
            sig.sentinel_prefix,
        )
        return True

    def _format_streaming_error(
        self,
        error: Exception,
        *,
        conversation: Optional[Conversation] = None,
        agent: Optional[Any] = None,
        user: Optional[User] = None,
    ) -> str:
        """
        Format streaming errors in a user-friendly way.
        
        Reuses the same error formatting logic as UnifiedAgent for consistency.
        
        IMPORTANT: Distinguishes between internal code errors and provider errors
        to avoid misleading users about the source of problems.
        
        Args:
            error: The exception to format
            
        Returns:
            User-friendly error message string
        """
        error_str = str(error)
        error_type = type(error).__name__
        error_lower = error_str.lower()

        # Handle AllProvidersFailedError with detailed attempt information
        from modules.providers.retry import AllProvidersFailedError
        if isinstance(error, AllProvidersFailedError):
            # Extract meaningful details from attempts
            models_tried = set()
            providers_tried = set()
            error_messages = []

            for attempt in error.attempts:
                models_tried.add(attempt.model)
                providers_tried.add(attempt.provider)
                if attempt.error_message:
                    # Deduplicate similar messages
                    short_msg = attempt.error_message[:200]
                    if short_msg not in [m[:200] for m in error_messages]:
                        error_messages.append(f"{attempt.provider}/{attempt.model}: {attempt.error_message}")

            # Build helpful error message
            parts = [
                "[ALL PROVIDERS FAILED]\n",
                f"Tried {len(error.attempts)} attempt(s) across {len(providers_tried)} provider(s).\n",
                f"Models tried: {', '.join(sorted(models_tried))}\n",
            ]

            if error_messages:
                parts.append("\nError details:\n")
                for msg in error_messages[:3]:  # Show up to 3 unique errors
                    truncated = msg if len(msg) < 300 else msg[:300] + "..."
                    parts.append(f"  • {truncated}\n")

            if error.last_error:
                last_err_str = str(error.last_error)
                if len(last_err_str) > 300:
                    last_err_str = last_err_str[:300] + "..."
                parts.append(f"\nLast error: {type(error.last_error).__name__}: {last_err_str}\n")

            parts.append(
                "\nSolutions:\n"
                "- Check that the model exists and is available on the provider\n"
                "- Verify API keys are valid in Settings\n"
                "- Try a different model"
            )

            return "".join(parts)

        # Handle LangGraph recursion limit errors explicitly (these are internal workflow/loop issues)
        if "Recursion limit of" in error_str:
            logger.error("Recursion limit hit in conversation execution: %s", error_str, exc_info=True)
            return (
                "[INTERNAL WORKFLOW ERROR]\n\n"
                "The agent workflow exceeded its recursion/step limit and could not reach a stop condition.\n\n"
                f"Error: {error_str[:240]}\n\n"
                "This is a system issue (not an LLM provider connection problem). "
                "Backend logs include details for debugging."
            )

        # Tool / MCP connectivity failures often include the words "connection" / "network".
        # Do NOT mislabel these as LLM provider failures.
        tooling_indicators = [
            "mcp",
            "tool discovery degraded",
            "tools not discovered",
            "error calling tool",
            "error executing mcp tool",
            "list_agent_memories",
            "recall_agent_memory",
            "save_agent_memory",
        ]
        if any(ind in error_lower for ind in tooling_indicators) and (
            "connection" in error_lower
            or "network" in error_lower
            or "unreachable" in error_lower
            or "refused" in error_lower
            or "timeout" in error_lower
        ):
            short = error_str if len(error_str) < 260 else (error_str[:260] + "...")
            return (
                "[TOOLS UNAVAILABLE]\n\n"
                "The agent could not reach one or more tools (MCP servers) during this run.\n\n"
                f"Error: {short}\n\n"
                "This is not an LLM provider issue. Check MCP server status and tool discovery health."
            )
        
        # CRITICAL: Check for internal code errors FIRST before assuming provider errors
        # This prevents misleading users when the issue is in our codebase, not the provider
        if error_type in ["TypeError", "AttributeError", "KeyError", "ValueError", "NameError"]:
            # Internal code error - be honest about it
            logger.error(
                f"Internal code error in conversation execution: {error_type}: {error_str}",
                exc_info=True
            )
            return (
                f"[INTERNAL ERROR]\n\n"
                f"An error occurred in the system while processing your request. "
                f"This is a code issue, not a provider problem.\n\n"
                f"Error: {error_type}: {error_str[:200]}\n\n"
                f"Please report this issue. The error has been logged for investigation."
            )
        
        # Handle rate limit errors
        if "RateLimitError" in error_type or "429" in error_str:
            provider = "the LLM provider"
            if "OpenRouter" in error_str or "openrouter" in error_str.lower():
                provider = "OpenRouter"
            elif "OpenAI" in error_str:
                provider = "OpenAI"
            elif "Anthropic" in error_str:
                provider = "Anthropic"
            elif "Gemini" in error_str or "Google" in error_str:
                provider = "Google Gemini"
            
            if "free" in error_str.lower() and "key" in error_str.lower():
                return (
                    f"[RATE LIMIT]\n\n"
                    f"{provider} has temporarily rate-limited the free tier model. "
                    f"This happens when too many requests are made in a short time.\n\n"
                    f"Solutions:\n"
                    f"- Wait a few minutes and try again\n"
                    f"- Switch to a paid model in Settings\n"
                    f"- Add your own API key for higher limits\n"
                    f"- Use a local model (Ollama) for unlimited requests"
                )
            else:
                return (
                    f"[RATE LIMIT]\n\n"
                    f"{provider} has temporarily limited API requests. "
                    f"Please wait a moment and try again, or switch to a different model in Settings."
                )
        
        # Handle authentication errors
        if "AuthenticationError" in error_type or "401" in error_str:
            return (
                f"[AUTHENTICATION ERROR]\n\n"
                f"The API key for this model is invalid or expired. "
                f"Please check your provider credentials in Settings."
            )
        
        # Handle context length errors
        if "context" in error_str.lower() and ("length" in error_str.lower() or "token" in error_str.lower()):
            return (
                f"[CONTEXT LENGTH EXCEEDED]\n\n"
                f"This conversation has exceeded the model's maximum context length. "
                f"Try starting a new conversation or using a model with a larger context window."
            )
        
        # Handle timeout errors
        if "timeout" in error_str.lower():
            return (
                f"[REQUEST TIMEOUT]\n\n"
                f"The model took too long to respond. "
                f"Please try again or switch to a faster model."
            )
        
        # Handle connection errors
        provider_indicators = [
            "litellm",
            "openai",
            "anthropic",
            "openrouter",
            "gemini",
            "google",
            "ollama",
            "api key",
            "model",
            "provider",
        ]
        is_providerish = any(ind in error_lower for ind in provider_indicators) or (
            error_type in {"APIConnectionError", "ConnectError", "ConnectionError"}
        )
        if ("connection" in error_lower or "network" in error_lower) and is_providerish:
            return (
                f"[CONNECTION ERROR]\n\n"
                f"Unable to connect to the LLM provider.\n\n"
                f"Check the agent's provider settings and ensure the provider is reachable from Docker. "
                f"Backend logs contain the underlying connection error."
            )
        
        # Handle infrastructure/service unavailable errors (ACTUAL provider downtime)
        # CRITICAL: Only match REAL provider errors (502/503/504 gateway errors)
        # Do NOT match "Provider returned error" - that means WE sent bad data!
        if ("502" in error_str or "503" in error_str or "504" in error_str):
            provider = "The AI provider"
            if "OpenRouter" in error_str or "openrouter" in error_str.lower():
                provider = "OpenRouter"
            elif "Chutes" in error_str:
                provider = "The Chutes provider (via OpenRouter)"
            
            return (
                f"[SERVICE UNAVAILABLE]\n\n"
                f"{provider}'s infrastructure is currently experiencing issues or is unavailable to serve your request. "
                f"This is typically a temporary issue.\n\n"
                f"Solutions:\n"
                f"- Wait a few minutes and try again\n"
                f"- Switch to a different model in Settings\n"
                f"- Try a different provider"
            )
        
        # Handle BAD REQUEST errors (400) - these are OUR fault, not the provider's
        # Common causes: malformed messages, missing tool results, invalid parameters
        if ("400" in error_str or "BadRequestError" in error_str or 
            "invalid_request_error" in error_str.lower()):
            # Check for specific known issues
            if "tool_use" in error_str.lower() and "tool_result" in error_str.lower():
                return (
                    f"[CONVERSATION HISTORY ERROR]\n\n"
                    f"The conversation history became malformed (tool call without result). "
                    f"This is an internal issue that has been logged.\n\n"
                    f"Solutions:\n"
                    f"- Start a new conversation\n"
                    f"- Retry after a reset if this is a dev environment"
                )
            else:
                # Generic bad request - show actual error for debugging
                short_error = error_str if len(error_str) < 200 else error_str[:200] + "..."
                return (
                    f"[REQUEST FORMAT ERROR]\n\n"
                    f"The request to the AI model was malformed. This is an internal issue.\n\n"
                    f"Error: {short_error}\n\n"
                    f"Solutions:\n"
                    f"- Try again\n"
                    f"- Start a new conversation if the issue persists"
                )
        
        # Generic error fallback
        if len(error_str) > 150:
            error_str = error_str[:150] + "..."

        # Persist a durable LogEntry so the UI can show a real correlation handle (log_id) without
        # forcing humans to manually spelunk server logs.
        log_id = str(uuid.uuid4())
        trace_id = get_current_trace_id()
        try:
            import traceback as tb
            from modules.models import DetailedLogContext, LogEntry

            log = LogEntry(
                log_id=log_id,
                timestamp=datetime.now(timezone.utc),
                level=40,  # ERROR
                message="Conversation turn failed (unexpected error)",
                logger=__name__,
                category="agent_error",
                severity="high",
                error_type=error_type,
                ecosystem_id=getattr(conversation, "ecosystem_id", None) if conversation else None,
                log_scope="ecosystem"
                if (conversation and getattr(conversation, "ecosystem_id", None) is not None)
                else "request",
                tenant_isolated=bool(conversation and getattr(conversation, "ecosystem_id", None)),
                agent_id=getattr(agent, "id", None) if agent else None,
                conversation_id=getattr(conversation, "id", None) if conversation else None,
                user_id=getattr(user, "id", None) if user else None,
                provider=getattr(agent, "provider", None) if agent else None,
                model=getattr(agent, "model", None) if agent else None,
                operation_name="agent_execution",
                success=False,
                is_retryable=True,
                trace_id=trace_id,
                has_details=True,
                context={
                    "log_id": log_id,
                    "trace_id": trace_id,
                    "error_preview": error_str,
                    "error_class": error_type,
                },
            )
            self.db.add(log)
            # Attach detailed context + traceback so /logging/details is meaningful.
            # Build detailed context with extra info for AllProvidersFailedError
            detailed_ctx = {
                "error_class": error_type,
                "error_message": str(error),
                "conversation_id": getattr(conversation, "id", None) if conversation else None,
                "agent_id": getattr(agent, "id", None) if agent else None,
                "ecosystem_id": getattr(conversation, "ecosystem_id", None) if conversation else None,
                "user_id": getattr(user, "id", None) if user else None,
                "trace_id": trace_id,
            }

            # Capture AllProvidersFailedError attempts for detailed diagnostics
            from modules.providers.retry import AllProvidersFailedError as APFError
            if isinstance(error, APFError):
                detailed_ctx["provider_attempts"] = [
                    {
                        "provider": a.provider,
                        "model": a.model,
                        "attempt": a.attempt,
                        "error_type": a.error_type,
                        "error_message": a.error_message,
                        "latency_ms": a.latency_ms,
                    }
                    for a in error.attempts
                ]
                if error.last_error:
                    detailed_ctx["last_error_type"] = type(error.last_error).__name__
                    detailed_ctx["last_error_message"] = str(error.last_error)[:1000]

            self.db.add(
                DetailedLogContext(
                    log_id=log_id,
                    detailed_context=detailed_ctx,
                    traceback="".join(tb.format_exception(type(error), error, error.__traceback__)),
                )
            )
            # Best-effort flush so the log_id exists even if the outer transaction later rolls back.
            try:
                self.db.flush()
            except Exception:
                pass
        except Exception as e:
            logger.error("Failed to persist LogEntry for unexpected conversation error: %s", e, exc_info=True)

        return (
            "[ERROR]\n\n"
            f"An unexpected error occurred: {error_str}\n\n"
            f"log_id: {log_id}\n"
            f"trace_id: {trace_id}\n\n"
            "Open Task/Logging dashboards for details. This error is safe to share with support."
        )

    def _get_error_metadata(
        self,
        error: Exception,
        *,
        agent: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Get structured error metadata for frontend UX using the ErrorHandler system.

        Returns a dict with:
        - category: ErrorCategory value (network, rate_limit, timeout, etc.)
        - error_type: "system" or "agent"
        - retryable: Whether the error can be retried
        - retry_after: Suggested retry delay in seconds (if retryable)
        - user_action: User-friendly action suggestion

        This metadata enables the frontend to:
        - Auto-retry transient errors silently
        - Show appropriate inline messages vs toasts
        - Display retry buttons with appropriate delays
        """
        from modules.error_handler import ErrorHandler, ErrorCategory

        handler = ErrorHandler()
        provider = getattr(agent, "provider", None) if agent else None
        model = getattr(agent, "model", None) if agent else None

        # Use ErrorHandler to classify the error
        error_response = handler.handle_error(error, provider=provider, model=model)

        # Map ErrorCategory to user-friendly action suggestions
        user_action_map = {
            ErrorCategory.NETWORK: "Check your internet connection and try again.",
            ErrorCategory.RATE_LIMIT: "Please wait a moment, then try again.",
            ErrorCategory.TIMEOUT: "The request took too long. Try again or use a faster model.",
            ErrorCategory.PROVIDER: "The AI provider is having issues. Try again or switch models.",
            ErrorCategory.AUTHENTICATION: "Check your API credentials in Settings.",
            ErrorCategory.QUOTA_EXCEEDED: "Your quota has been exceeded. Upgrade your plan or wait for reset.",
            ErrorCategory.MODEL_NOT_FOUND: "This model is not available. Select a different model in Settings.",
            ErrorCategory.VALIDATION: "There was an issue with the request. Try rephrasing your message.",
            ErrorCategory.PARSING: "There was an issue processing the response. Try again.",
            ErrorCategory.INVALID_REQUEST: "The request was invalid. Try rephrasing your message.",
            ErrorCategory.UNKNOWN: "An unexpected error occurred. Try again.",
        }

        # Determine if this error is retryable
        retryable = handler.should_retry(error_response, attempt=1)
        retry_after = handler.get_retry_delay(error_response, attempt=1)

        return {
            "category": error_response.category.value,
            "error_type": error_response.error_type.value,
            "retryable": retryable,
            "retry_after": retry_after,
            "user_action": user_action_map.get(
                error_response.category,
                "An unexpected error occurred. Try again."
            ),
        }

    async def execute_agent_turn(
        self,
        conversation: Conversation,
        agent_id: int,
        context_messages: list[Dict[str, Any]] = None,
        priority: LLMPriority = LLMPriority.NORMAL,  # Deferred tasks default to NORMAL
    ) -> Dict[str, Any]:
        """
        Execute a specific agent's turn in a multi-agent conversation.
        
        Used by deferred task execution when an agent becomes available
        after being quota-blocked.
        
        Args:
            conversation: Conversation database model
            agent_id: ID of the agent that should respond
            context_messages: Optional message history for context
            priority: LLM priority level (defaults to NORMAL for deferred tasks)
        
        Returns:
            Dict containing agent response and execution metadata
        """
        # Set priority context for all LLM calls within this turn
        async with priority_context(priority, source="execute_agent_turn"):
            return await self._execute_agent_turn_impl(
                conversation, agent_id, context_messages
            )
    
    async def _execute_agent_turn_impl(
        self,
        conversation: Conversation,
        agent_id: int,
        context_messages: list[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Internal implementation of execute_agent_turn."""
        try:
            # Get agent
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                raise ValueError(f"Agent {agent_id} not found")

            # Consent gate — same contract as execute_turn. Raises
            # AgentConsentNotGrantedError if the agent isn't authorized to act.
            # Scheduler-side callers catch and downgrade to deferred:pending_consent.
            from modules.conversations.consent_gate import check_agent_consent_or_raise
            check_agent_consent_or_raise(
                agent,
                conversation=conversation,
                db=self.db,
            )

            # Activity control gate: deferred execution is autonomous.
            try:
                from modules.activity_control.gates import check_activity_allowed

                category = "autonomous_tasks"
                if (conversation.conversation_type or "").strip() == "agent-agent":
                    category = "agent_to_agent"
                if conversation.ecosystem_id is not None:
                    decision = check_activity_allowed(
                        self.db,
                        ecosystem_id=int(conversation.ecosystem_id),
                        category=category,  # type: ignore[arg-type]
                        agent_id=int(agent.id),
                        conversation_id=int(conversation.id),
                    )
                    if not decision.allowed:
                        return {
                            "success": False,
                            "reason": "activity_blocked",
                            "blocked_scope": decision.scope,
                            "blocked_detail": decision.reason,
                        }
            except Exception as e:
                logger.debug("Activity control gate check failed for deferred execution: %s", e)
            
            logger.info(
                f"Executing deferred agent turn for {agent.name} "
                f"in conversation {conversation.id}"
            )

            # Ensure GraphFactory is initialized (critical for Celery workers)
            await self._ensure_graph_factory_ready()

            # Get or build graph
            graph = self._get_or_build_graph(conversation)
            
            # Build config with thread_id for checkpointing
            config = {
                "configurable": {
                    "thread_id": conversation.langgraph_thread_id,
                    "checkpoint_ns": f"agent:{agent_id}",
                    "agent_id": str(agent_id),
                    "ecosystem_id": str(conversation.ecosystem_id),
                    "conversation_id": str(conversation.id),
                    "deferred_execution": True
                }
            }

            # Avoid LangGraph default recursion limit during deferred resume.
            try:
                from modules.cascading_config import CascadingConfigManager
                cfg = CascadingConfigManager(self.db).get_all_settings_for_ecosystem(conversation.ecosystem_id) or {}
                max_iter_raw = cfg.get("agents", {}).get("max_iterations", 10)
                max_iterations = int(max_iter_raw) if max_iter_raw is not None else 10
                if max_iterations <= 0:
                    max_iterations = 25
            except Exception:
                max_iterations = 25

            config["recursion_limit"] = max(50, max_iterations * 3)
            
            # Get current state from checkpoint
            state = await graph.aget_state(config)
            
            logger.info(
                f"Current checkpoint state for conversation {conversation.id}: "
                f"next={state.next}, values={list(state.values.keys()) if state.values else 'none'}"
            )
            
            # If there's a next step, continue the graph
            if state.next:
                logger.info(f"Resuming graph from checkpoint, next nodes: {state.next}")
                
                # Continue graph execution (no new input needed, just continue)
                response_chunks = []
                agent_provider = getattr(agent, 'provider', None) if agent else None
                agent_model = getattr(agent, 'model', None) if agent else None
                async for chunk in graph.astream(None, config, stream_mode="updates"):
                    processed_chunk = self._process_chunk(
                        chunk, conversation, provider=agent_provider, model=agent_model
                    )
                    if processed_chunk:
                        response_chunks.append(processed_chunk)
                        
                        # Check if this is the agent's message
                        if processed_chunk.get("agent_name") == agent.slug:
                            # Save message to database
                            raw_content = processed_chunk.get("content", "")
                            has_tool_calls = bool(processed_chunk.get("tool_calls"))
                            is_empty = self._is_effectively_empty_agent_output(raw_content)

                            if is_empty and not has_tool_calls:
                                # True error: agent returned nothing and didn't call tools
                                error_id = self._log_empty_agent_output(
                                    conversation=conversation,
                                    agent=agent,
                                    raw_content=raw_content,
                                    flow="deferred_resume",
                                )
                                processed_chunk["content"] = self._format_empty_agent_output_message(error_id)
                                try:
                                    processed_chunk.setdefault("message_metadata", {})
                                    processed_chunk["message_metadata"]["error"] = True
                                    processed_chunk["message_metadata"]["error_type"] = "EmptyAgentResponse"
                                    processed_chunk["message_metadata"]["error_id"] = error_id
                                except Exception:
                                    pass

                            elif is_empty and has_tool_calls:
                                # Valid case: agent executed tools without text response
                                # Determine response mode to synthesize appropriate content
                                response_mode = self._get_response_mode(conversation)
                                synth_content, synth_meta = self._synthesize_tool_action_content(
                                    tool_calls=processed_chunk.get("tool_calls"),
                                    response_mode=response_mode,
                                )
                                processed_chunk["content"] = synth_content
                                processed_chunk.setdefault("message_metadata", {})
                                processed_chunk["message_metadata"].update(synth_meta)
                                logger.info(
                                    f"[DEFERRED_RESUME] Synthesized content for tool-only response: {synth_content}"
                                )

                            # Run response validation for quality issues
                            try:
                                is_tool_only_agent = False
                                if agent and hasattr(agent, 'access_policy') and agent.access_policy:
                                    access_policy = agent.access_policy if isinstance(agent.access_policy, dict) else {}
                                    is_tool_only_agent = access_policy.get('chat_policy') == 'disabled'

                                validation_result = validate_agent_response(
                                    response_text=str(raw_content or ""),
                                    tool_calls=processed_chunk.get("tool_calls"),
                                    conversation_type="deferred",
                                    is_tool_only_agent=is_tool_only_agent,
                                    ecosystem_id=conversation.ecosystem_id,
                                )

                                if not validation_result.is_valid:
                                    log_validation_issues(
                                        result=validation_result,
                                        context={
                                            "conversation_id": conversation.id,
                                            "agent_id": agent.id,
                                            "agent_slug": agent.slug,
                                            "flow": "deferred_resume",
                                        },
                                        level="warning"
                                    )
                                    processed_chunk.setdefault("message_metadata", {})
                                    processed_chunk["message_metadata"]["validation_issues"] = [
                                        issue.value for issue in validation_result.issues
                                    ]
                            except Exception as val_err:
                                logger.debug(f"[DEFERRED_RESUME] Validation failed (non-fatal): {val_err}")

                            message = Message(
                                conversation_id=conversation.id,
                                role="assistant",
                                content=processed_chunk.get("content", ""),
                                sender="agent",
                                sender_type="agent",
                                sender_id=agent.id,
                                source_agent_id=agent.id,  # For agent-agent conversation display
                                model=f"{agent.provider}:{agent.model}",
                                provider=agent.provider,
                                tool_calls=processed_chunk.get("tool_calls"),
                                has_tool_calls=bool(processed_chunk.get("tool_calls")),
                                message_metadata=processed_chunk.get("message_metadata"),
                                created_at=datetime.now(timezone.utc)
                            )
                            self.db.add(message)
                            self.db.commit()

                            logger.info(
                                f"Saved deferred message from {agent.name} "
                                f"(message_id: {message.id})"
                            )

                            # NOTE: per-message cost recording removed here.
                            # The litellm cost callback writes a row for every
                            # litellm.completion that fired during this turn,
                            # with full attribution from execute_turn's
                            # call_context. Re-recording per saved message
                            # was producing duplicate rows (the callback row
                            # had idempotency_key=litellm_call_id; this one
                            # used llm|message|<id> — no overlap, double count).
                            
                            # Trigger assessment if configured
                            if self._should_trigger_assessment(processed_chunk, conversation):
                                asyncio.create_task(
                                    self._trigger_assessment_workflow(
                                        conversation=conversation,
                                        agent_message=processed_chunk
                                    )
                                )
                
                return {
                    "success": True,
                    "agent_id": agent_id,
                    "agent_name": agent.name,
                    "response_chunks": response_chunks,
                    "message_count": len(response_chunks)
                }
            
            else:
                # No next step - graph is at end state
                logger.warning(
                    f"No next step in graph for conversation {conversation.id}. "
                    f"Cannot execute agent turn."
                )
                return {
                    "success": False,
                    "error": "Graph has no next step to execute",
                    "agent_id": agent_id
                }
        
        except Exception as e:
            logger.error(f"Error executing agent turn: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return {
                "success": False,
                "error": str(e),
                "traceback": traceback.format_exc(),
                "agent_id": agent_id
            }
    
    def _get_or_build_graph(self, conversation: Conversation, agent: Optional[Agent] = None):
        """
        Get cached graph or build new one for conversation.
        
        Graphs are cached by (conversation_id, agent_id) to correctly handle
        @mention routing where different agents may respond in the same conversation.
        
        Args:
            conversation: Conversation database model
            agent: Optional specific agent (for @mention routing). If None, uses conversation.agent_id.
        """
        agent_id = agent.id if agent else conversation.agent_id

        # Try to get from cache first
        cached_graph = self._graph_cache.get(conversation.id, agent_id)
        if cached_graph is not None:
            logger.debug(f"Using cached graph for conversation {conversation.id}, agent {agent_id}")
            return cached_graph

        # Cache miss - build new graph
        logger.info(f"Building new graph for conversation {conversation.id}, agent {agent_id}")
        if self.graph_factory is None:
            raise RuntimeError("GraphFactory not initialized (checkpointer setup did not run)")

        if agent:
            graph = self.graph_factory.build_graph_for_agent(conversation, agent)
        else:
            graph = self.graph_factory.build_graph(conversation)

        # Store in cache
        self._graph_cache.set(conversation.id, agent_id, graph)
        return graph

    def _get_or_build_onboarding_subject_graph(self, conversation: Conversation, agent: Agent):
        """Single-agent tool graph for onboarding subject turns.

        Onboarding conversations are ``supervised-group`` for transcript
        semantics, but subject investigation turns must use the unified
        single-agent graph (tools + LangGraph loop), not the multi-agent
        orchestrator workflow.
        """
        cache_key_agent_id = int(agent.id)
        # Do not reuse a supervised-group graph cached under the same key.
        self.invalidate_graph_cache(conversation.id, cache_key_agent_id)

        if self.graph_factory is None:
            raise RuntimeError("GraphFactory not initialized (checkpointer setup did not run)")

        logger.info(
            "Building onboarding single-agent graph for conversation %s agent %s (%s)",
            conversation.id,
            agent.id,
            agent.slug,
        )
        graph = self.graph_factory._build_unified_single_agent_graph(
            conversation,
            enable_scratchpad=True,
        )
        self._graph_cache.set(conversation.id, cache_key_agent_id, graph)
        return graph
    
    def invalidate_graph_cache(self, conversation_id: int, agent_id: Optional[int] = None):
        """
        Invalidate cached graph for conversation.

        Call this when conversation configuration changes.

        Args:
            conversation_id: Conversation ID
            agent_id: Optional agent ID. If None, invalidates ALL graphs for this conversation.
        """
        # Delegate to GraphCache which handles logging and metrics
        self._graph_cache.invalidate(conversation_id, agent_id)
    
    def _clean_streaming_content(
        self,
        content: str,
        provider: Optional[str] = None,
        model: Optional[str] = None
    ) -> str:
        """
        Clean streaming content by removing internal reasoning tokens, metacognition, and tool errors.

        This is critical for user experience: users should see clean responses,
        not the model's internal reasoning or structured output tags.

        When provider/model are specified, uses capability-driven cleaning from
        ResponseProcessorRegistry. Falls back to hardcoded patterns for compatibility.

        Filters out (provider-agnostic patterns):
        - JSON-wrapped responses: {"message": "text"}, {"content": "text"}, etc.
        - Internal reasoning tokens: <|channel|>, <|call|>, <|start|>, <|end|>, <|message|>
        - Metacognition prefixes: analysis, reasoning, thinking, thought, internal, planning
        - Assistant channel markers: assistant, assistantfinal, output, response
        - Tool error messages: Lines starting with "Error:"
        - Structured output tags: Various provider-specific tags

        The raw content is logged before cleaning for debugging purposes.

        Args:
            content: Raw content from LLM
            provider: Optional provider name for capability-driven cleaning
            model: Optional model name for capability-driven cleaning
        
        Returns:
            Cleaned content safe for user display
        """
        if not content:
            return ""

        import re
        import json

        # Log raw content for debugging (BEFORE any cleaning).
        # NOTE: Avoid emojis in logs (Windows CP1252).
        if content:
            preview = content[:200] + "..." if len(content) > 200 else content
            logger.debug("BEFORE CLEANING - Raw LLM content length=%s preview=%s", len(content), preview)

        # Try capability-driven processing first if provider/model are specified
        if provider and model:
            try:
                from modules.conversations.response_processors import ResponseProcessorRegistry

                result = ResponseProcessorRegistry.process_response(content, provider, model)
                if result.was_processed:
                    logger.debug(
                        "[STREAMING_CLEAN] Used capability-driven cleaning for %s/%s, format=%s",
                        provider, model, result.format_detected
                    )
                    # Still apply basic cleaning for internal tokens
                    cleaned = result.content
                    # Remove internal channel/call tokens
                    cleaned = re.sub(r'<\|[^|]+\|>', '', cleaned)
                    return cleaned.strip() if cleaned else ""
            except Exception as e:
                logger.debug(
                    "[STREAMING_CLEAN] Capability-driven cleaning failed, using fallback: %s", e
                )
                # Fall through to legacy cleaning
        
        # FIRST: Check if the entire content is JSON-wrapped (model quirk handling)
        # Some models output JSON even when not requested
        stripped = content.strip()
        if stripped.startswith('{') and stripped.endswith('}'):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    # Use centralized JSON extractor
                    from modules.conversations.json_extractor import extract_conversational_text
                    
                    extracted = extract_conversational_text(parsed)
                    if extracted:
                        logger.info("STREAM: Extracted content from JSON preview=%s", extracted[:100])
                        content = extracted
                    else:
                        logger.warning("STREAM: JSON parsed but no conversational content found")
            except (json.JSONDecodeError, ValueError) as e:
                logger.debug(f"Content looks like JSON but failed to parse: {e}")
                # Not JSON, continue with normal cleaning
        
        # Remove internal channel/call tokens (e.g., <|channel|>, <|start|>)
        content = re.sub(r'<\|[^|]+\|>', '', content)
        
        # Remove metacognition prefixes at the start of content
        # Pattern: word followed by content (no space/colon needed)
        # Examples: "analysisLet me...", "thinkingI should...", "assistantfinalHere..."
        metacognition_prefixes = [
            'analysis',
            'reasoning', 
            'thinking',
            'thought',
            'internal',
            'planning',
            'assistant',
            'assistantfinal',
            'output',
            'response',
            'final',
            'result',
            'answer'
        ]
        
        for prefix in metacognition_prefixes:
            # Remove prefix at start (case-insensitive)
            # Handles: "analysisText", "analysis:Text", "analysis Text"
            pattern = rf'^\s*{re.escape(prefix)}[\s:]*'
            content = re.sub(pattern, '', content, flags=re.IGNORECASE)
        
        # Remove structured output tags (various formats)
        # Examples: [ANALYSIS], {thinking}, <reasoning>
        content = re.sub(r'[\[\{<](?:analysis|reasoning|thinking|thought|internal)[\]\}>]', '', content, flags=re.IGNORECASE)
        
        # Remove XML-style tags (some providers use these)
        # Examples: <analysis>...</analysis>, <reasoning>text</reasoning>
        content = re.sub(r'</?(?:analysis|reasoning|thinking|thought|internal|assistant|output)[^>]*>', '', content, flags=re.IGNORECASE)
        
        # Remove lines that are tool errors or pure metacognition
        lines = content.split('\n')
        filtered_lines = []
        
        for line in lines:
            stripped = line.strip()
            
            # Keep empty lines for markdown formatting (they separate paragraphs)
            # Only skip if we're processing actual content and this is redundant whitespace
            
            # Don't skip tool errors - they're important feedback for the agent
            # The agent needs to see tool errors to understand what went wrong
            # and either retry or explain the issue to the user
            # Tool errors will be in the agent's response, not filtered here
            
            # Skip lines that are only metacognition keywords
            lower_stripped = stripped.lower()
            if lower_stripped in metacognition_prefixes:
                continue
            
            # Skip lines that start with metacognition: pattern
            skip_line = False
            for prefix in metacognition_prefixes:
                if lower_stripped.startswith(f'{prefix}:') or lower_stripped.startswith(f'{prefix} :'):
                    skip_line = True
                    break
            
            if not skip_line:
                filtered_lines.append(line)
        
        # Join lines back together, preserving single empty lines but collapsing multiple
        cleaned = '\n'.join(filtered_lines)
        
        # Collapse multiple consecutive empty lines into a single empty line
        # (keep markdown structure but avoid excessive whitespace)
        while '\n\n\n' in cleaned:
            cleaned = cleaned.replace('\n\n\n', '\n\n')
        
        # Preserve leading/trailing newlines for markdown formatting
        # Only strip if content is entirely whitespace
        if cleaned.strip():
            # Preserve leading whitespace (newlines) but remove trailing whitespace
            # This ensures markdown headers/tables start on new lines
            cleaned = cleaned.rstrip()
        else:
            # Content is entirely whitespace - strip it all
            cleaned = cleaned.strip()
        
        # Log AFTER cleaning to see the result
        if cleaned:
            logger.info(
                f"AFTER CLEANING - Cleaned content (length={len(cleaned)}): {cleaned[:200]}..."
                if len(cleaned) > 200 else f"AFTER CLEANING - Cleaned content: {cleaned}"
            )
        
        # Log if significant content was removed (indicates metacognition filtering)
        if content and cleaned:
            original_len = len(content)
            cleaned_len = len(cleaned)
            removed_pct = ((original_len - cleaned_len) / original_len * 100) if original_len > 0 else 0
            
            if removed_pct > 10:  # More than 10% removed
                logger.info(
                    f"Filtered metacognition from LLM output: "
                    f"{original_len} -> {cleaned_len} chars ({removed_pct:.1f}% removed)"
                )
        
        return cleaned

    def _coerce_stream_content_to_text(self, content: Any) -> str:
        """Normalize streamed model content into plain text.

        Thin wrapper kept for call-site clarity; delegates to the canonical
        ``coerce_to_text`` so the streaming validator, token accumulator,
        and save path all see the same string view of any block shape.
        """
        return coerce_to_text(content)
    
    def _process_chunk(
        self,
        chunk: Dict[str, Any],
        conversation: Conversation,
        provider: Optional[str] = None,
        model: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Process raw LangGraph chunk into API-friendly format.

        LangGraph yields chunks in format:
        {
            "node_name": {
                "messages": [...],
                "other_state": ...
            }
        }
        """
        try:
            # Extract node name and data
            if not chunk:
                return None
            
            node_name = list(chunk.keys())[0]
            node_data = chunk[node_name]
            
            # Check if this is a review flagging node
            if node_name == "flag_for_review":
                review_id = node_data.get("review_id")
                confidence_score = node_data.get("confidence_score", 0.0)
                flag_reason = node_data.get("flag_reason", "Unknown reason")
                
                logger.info(
                    f"🚩 Response flagged for review #{review_id} "
                    f"(confidence: {confidence_score:.2f}, reason: {flag_reason})"
                )
                
                # Return special chunk indicating review pending
                return {
                    "type": "review_pending",
                    "review_id": review_id,
                    "confidence_score": confidence_score,
                    "flag_reason": flag_reason,
                    "message": (
                        "This response has been flagged for human review due to "
                        f"{flag_reason.lower()}. A reviewer will assess it shortly."
                    ),
                    "conversation_id": conversation.id
                }
            
            # Extract messages
            messages = node_data.get("messages", [])
            if not messages:
                return None
            
            # Get last message (most recent)
            last_message = messages[-1]
            
            # Determine message type and content
            message_type = getattr(last_message, "type", "unknown")
            raw_content = coerce_to_text(getattr(last_message, "content", ""))
            
            # Skip tool messages - they're for the agent's internal use, not user display
            if message_type == "tool":
                logger.debug(f"Skipping tool message from streaming output: {node_name}")
                return None
            
            # Only stream AI/assistant messages to the user
            if message_type not in ["ai", "assistant"]:
                logger.debug(f"Skipping non-AI message type '{message_type}' from streaming output")
                return None
            
            # Filter out internal reasoning tokens and tool errors using capability-driven processing
            content = self._clean_streaming_content(raw_content, provider=provider, model=model)
            
            # Ensure content is still a string after cleaning
            if not isinstance(content, str):
                content = str(content) if content else ""
            
            # Skip chunks that are only internal reasoning or errors
            if not content or content.isspace():
                logger.warning(
                    f"Filtered out empty content after cleaning. "
                    f"Original length: {len(raw_content)}, "
                    f"After cleaning: {len(content) if content else 0}, "
                    f"Message type: {message_type}, "
                    f"Raw preview: {raw_content[:100] if raw_content else 'EMPTY'}"
                )
                return None
            
            # Build processed chunk
            # Ensure content is always a string
            content_str = str(content) if content else ""
            
            processed = {
                "type": "message",
                "node": node_name,
                "message_type": message_type,
                "content": content_str,  # Explicit string conversion
                "is_delta": False,  # Node-wrapped chunks are always full content (not deltas)
                "conversation_id": conversation.id,
                "conversation_type": conversation.conversation_type
            }
            
            # Add tool call information if present
            if hasattr(last_message, "tool_calls") and last_message.tool_calls:
                processed["tool_calls"] = [
                    {
                        "name": tc.get("name"),
                        "args": tc.get("args"),
                        "id": tc.get("id")
                    }
                    for tc in last_message.tool_calls
                ]
            
            # Add agent metadata for multi-agent conversations
            if conversation.conversation_type in ["supervised-group", "network-group", "mixed-group", "agent-agent"]:
                processed["agent_name"] = node_name
                # Add sender_type for assessment triggering
                processed["sender_type"] = "agent"
            
            # Sanitize for JSON serialization - remove non-serializable objects
            processed = self._sanitize_for_json(processed)
            
            return processed
            
        except Exception as e:
            logger.warning(f"Error processing chunk: {e}")
            return None
    
    def _sanitize_for_json(self, obj: Any) -> Any:
        """Delegate to the shared sanitizer (modules.utils.json_sanitize)."""
        from modules.utils.json_sanitize import sanitize_for_json
        return sanitize_for_json(obj)
    
    def _guest_human_actor_turn(
        self,
        turn_metadata: Optional[Dict[str, Any]],
        user: Optional[User],
    ) -> bool:
        """True when this turn is a real human message without a User row (public/guest chat).

        Those turns must be persisted as role=user so the transcript and WS payloads
        match the optimistic UI; agent-only automated prompts stay on the system-actor path.
        """
        if user is not None:
            return False
        if not isinstance(turn_metadata, dict):
            return False
        return bool(
            turn_metadata.get("public_endpoint")
            or turn_metadata.get("guest_session_id")
        )

    async def _save_conversation_messages(
        self,
        conversation: Conversation,
        user_message_content: str,
        response_chunks: list,
        user: Optional[User],
        final_ai_message: Optional[Any] = None,
        executing_agent: Optional[Agent] = None,
        tool_usage_details: list = None,
        persist_user_message: bool = True,
        source_user_message_id: Optional[int] = None,
        response_time_ms: Optional[int] = None,
        routing_reason: Optional[str] = None,
        turn_metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[Message]:
        """
        Save user message and agent responses to database AND update conversation metadata.
        
        Combined into single transaction to avoid partial saves.
        Supports both structured output (AgentResponse) and plain text responses.
        Uses MessageConverter to handle structured artifacts.
        
        Args:
            conversation: Conversation model
            user_message_content: The user's message text
            response_chunks: List of processed response chunks from agent(s)
            user: User who sent the message
            final_ai_message: Optional final AIMessage from LangGraph (for structured output)
            executing_agent: Optional agent that executed the turn (for @mention routing)
            tool_usage_details: Optional list of tool usage details to save in message metadata
        """
        agent_msg: Optional[Message] = None
        try:
            logger.info(f"[SAVE_MESSAGES] Starting save for conversation {conversation.id}")
            
            # If this turn is explicitly linked to an existing persisted message (scheduled task, @mention),
            # we must NOT create an additional "user" message row. The caller already persisted the
            # triggering message, and duplicating it corrupts exports/UI by inventing a user actor.
            effective_persist_user_message = persist_user_message and not bool(source_user_message_id)
            if persist_user_message and source_user_message_id:
                logger.info(
                    "[SAVE_MESSAGES] source_user_message_id=%s provided; suppressing user message persistence to avoid duplicates",
                    source_user_message_id,
                )

            user_msg = None
            if effective_persist_user_message:
                # Three sub-paths for the inbound side of a turn:
                #   1. Authenticated user → standard user row.
                #   2. Guest user (anonymous public chat) → user row with
                #      guest_actor metadata, no sender_id.
                #   3. Automated/orchestration turn (e.g. supervised-group
                #      facilitator prompt) → system row, never role=user.
                # All three flow through MessageBuilder so the canonical
                # sender / sender_type / conversation_type shape is set
                # correctly without each branch repeating the field map.
                from modules.conversations.message_builder import MessageBuilder

                if user is not None:
                    user_msg = MessageBuilder.from_user(
                        user,
                        user_message_content,
                        conversation=conversation,
                        created_at=datetime.now(timezone.utc),
                    )
                elif self._guest_human_actor_turn(turn_metadata, user):
                    guest_meta: Dict[str, Any] = {"guest_actor": True}
                    if isinstance(turn_metadata, dict):
                        gs = turn_metadata.get("guest_session_id")
                        if gs is not None:
                            guest_meta["guest_session_id"] = gs
                        udn = turn_metadata.get("user_display_name")
                        if udn:
                            guest_meta["user_display_name"] = udn
                    # Guest path doesn't have a User row; build the
                    # message_metadata blob directly rather than going
                    # through from_user (which expects a real user.id).
                    user_msg = Message(
                        conversation_id=conversation.id,
                        role="user",
                        content=user_message_content,
                        sender="user",
                        sender_type="user",
                        sender_id=None,
                        conversation_type=conversation.conversation_type or "user-agent",
                        created_at=datetime.now(timezone.utc),
                        message_metadata=guest_meta,
                    )
                else:
                    # Automated/orchestration turn — system actor.
                    user_msg = MessageBuilder.from_system(
                        user_message_content,
                        conversation=conversation,
                        created_at=datetime.now(timezone.utc),
                        message_metadata={
                            "automated_turn": True,
                            "no_human_actor": True,
                        },
                    )
                self.db.add(user_msg)
                _persist_kind = (
                    "user"
                    if user is not None
                    else "user (guest actor)"
                    if self._guest_human_actor_turn(turn_metadata, user)
                    else "system (automated turn)"
                )
                logger.info("[SAVE_MESSAGES] Added %s message to session", _persist_kind)
            
            # Save agent response
            # Use executing_agent if provided (for @mention routing), otherwise use conversation.agent
            agent = executing_agent if executing_agent else conversation.agent
            
            if executing_agent and executing_agent.id != conversation.agent_id:
                logger.info(
                    f"[SAVE_MESSAGES] Using mentioned agent {executing_agent.id} ({executing_agent.name}) "
                    f"instead of primary agent {conversation.agent_id}"
                )
            
            # If we have the final AIMessage, use message converter for structured output support
            if agent:
                logger.debug(f"Using MessageConverter for structured output (agent={agent.name})")

                # If LangGraph didn't yield a final AIMessage (or yielded a non-message output),
                # synthesize one from streamed chunks so we have a single canonical persistence path.
                from langchain_core.messages import AIMessage
                if not final_ai_message or not hasattr(final_ai_message, "content"):
                    agent_content_parts: list[str] = []
                    for chunk in response_chunks:
                        if chunk.get("type") == "message" and chunk.get("content"):
                            agent_content_parts.append(str(chunk["content"]))
                    agent_provider = getattr(agent, 'provider', None) if agent else None
                    agent_model = getattr(agent, 'model', None) if agent else None
                    synthesized_content = self._clean_streaming_content(
                        "".join(agent_content_parts), provider=agent_provider, model=agent_model
                    )
                    final_ai_message = AIMessage(content=synthesized_content or "")

                # Ensure token usage exists for cost reporting; if absent, estimate and mark.
                try:
                    rm = getattr(final_ai_message, "response_metadata", None)
                    if rm is None or not isinstance(rm, dict):
                        rm = {}
                        setattr(final_ai_message, "response_metadata", rm)
                    if "token_usage" not in rm:
                        def _estimate_tokens(text: str) -> int:
                            txt = text or ""
                            return max(0, int(len(txt) / 4))

                        est_prompt = _estimate_tokens(user_message_content or "")
                        # Build completion estimate from chunks to match what we actually saved.
                        # Coerce list/dict shapes so token estimation matches the persisted string.
                        completion_text = coerce_to_text(getattr(final_ai_message, "content", ""))
                        est_completion = _estimate_tokens(completion_text)
                        est_total = est_prompt + est_completion
                        if est_total > 0:
                            rm["token_usage"] = {
                                "prompt_tokens": est_prompt,
                                "completion_tokens": est_completion,
                                "total_tokens": est_total,
                            }
                            rm["token_usage_estimated"] = True
                except Exception as e:
                    logger.debug(f"[SAVE_MESSAGES] Could not set token usage on final_ai_message: {e}")
                
                # Convert AIMessage to database format (handles structured output)
                message_data = convert_ai_message_to_db(
                    ai_message=final_ai_message,
                    conversation_id=conversation.id,
                    agent=agent
                )
                
                # Sanitize message_data to remove non-serializable objects (like Usage)
                message_data = self._sanitize_for_json(message_data)
                logger.debug(f"[SAVE_MESSAGES] Sanitized message_data for JSON serialization")

                # Inherit conversation_type from the parent conversation.
                # The Message column defaults to "user-agent" when unset,
                # which produced a data-consistency bug: messages saved
                # during supervised-group / journal / agent-task / etc.
                # conversations all got conversation_type="user-agent" on
                # the message row even though their parent conversation
                # was typed correctly. That broke type-based analytics
                # and message filtering (e.g., per-conversation-type
                # cost breakdowns, journal-only retrieval paths).
                if conversation.conversation_type and not message_data.get("conversation_type"):
                    message_data["conversation_type"] = conversation.conversation_type
                
                # Add tool usage details as top-level column AND metadata (for backward compatibility)
                if tool_usage_details:
                    # Set as top-level column (preferred)
                    message_data['tool_usage_details'] = tool_usage_details
                    message_data['has_tool_calls'] = len(tool_usage_details) > 0
                    
                    # Also add to metadata for backward compatibility
                    if 'message_metadata' not in message_data:
                        message_data['message_metadata'] = {}
                    message_data['message_metadata']['tool_usage_details'] = tool_usage_details
                    logger.debug(f"[SAVE_MESSAGES] Added {len(tool_usage_details)} tool usage details to top-level column and metadata")
                
                # Add routing metadata when the executing agent differs from
                # the conversation's primary. ``routing_reason`` is derived
                # from the caller-provided hint (see routing_reason param)
                # so we correctly distinguish user-driven @mentions from
                # system-driven agent_override invocations (e.g., curator-
                # artifacts tasks). Prior behavior hardcoded 'mention' for
                # every case, corrupting the audit trail.
                if executing_agent and executing_agent.id != conversation.agent_id:
                    if 'message_metadata' not in message_data:
                        message_data['message_metadata'] = {}
                    resolved_reason = routing_reason or 'mention'
                    message_data['message_metadata']['routed_agent'] = {
                        'agent_id': executing_agent.id,
                        'agent_name': executing_agent.name,
                        'agent_slug': executing_agent.slug,
                        'original_agent_id': conversation.agent_id,
                        'routing_reason': resolved_reason,
                    }
                    logger.info(
                        "[SAVE_MESSAGES] Added routing metadata: %s (@%s) responded "
                        "instead of primary agent %s (reason=%s)",
                        executing_agent.name, executing_agent.slug,
                        conversation.agent_id, resolved_reason,
                    )

                # If this is a response triggered by an earlier message (e.g., @mention or scheduled task),
                # attach linkage metadata so UIs and agents can thread it correctly.
                if source_user_message_id:
                    if 'message_metadata' not in message_data:
                        message_data['message_metadata'] = {}
                    message_data['message_metadata']['auto_response'] = True
                    message_data['message_metadata']['response_to_message_id'] = source_user_message_id
                    if (conversation.conversation_metadata or {}).get("scheduled_run") is True:
                        message_data['message_metadata']['response_reason'] = 'scheduled_task'
                    else:
                        message_data['message_metadata']['response_reason'] = 'mention'
                
                # Clean up chain-of-thought artifacts from model output
                # Uses capability-driven processing based on provider/model
                raw_content = message_data.get("content")
                original_content_for_diag = raw_content  # Keep for diagnostics
                agent_provider = getattr(agent, 'provider', None) if agent else None
                agent_model = getattr(agent, 'model', None) if agent else None
                cleaned_content, extracted_reasoning = self._clean_cot_from_content(
                    raw_content,
                    provider=agent_provider,
                    model=agent_model
                )
                cot_cleaning_applied = cleaned_content != raw_content
                if cot_cleaning_applied:
                    message_data["content"] = cleaned_content
                    # Store extracted reasoning in metadata for debugging
                    if extracted_reasoning:
                        if 'message_metadata' not in message_data:
                            message_data['message_metadata'] = {}
                        message_data['message_metadata']['extracted_reasoning'] = extracted_reasoning
                        message_data['message_metadata']['had_cot_markers'] = True
                    logger.info(
                        f"[SAVE_MESSAGES] Cleaned CoT markers from content "
                        f"(original: {len(str(raw_content))} chars, cleaned: {len(str(cleaned_content))} chars)"
                    )
                    raw_content = cleaned_content

                # Handle empty content scenarios
                has_tool_calls = message_data.get('has_tool_calls', False)
                is_empty = self._is_effectively_empty_agent_output(raw_content)
                is_canned_refusal = (
                    not is_empty
                    and not has_tool_calls
                    and self._is_pure_canned_refusal(raw_content)
                )

                if is_empty and not has_tool_calls:
                    # DIAGNOSTIC: Log whether CoT cleaning caused the empty response
                    if cot_cleaning_applied:
                        original_preview = (str(original_content_for_diag or ""))[:500]
                        reasoning_preview = (str(extracted_reasoning or ""))[:300]
                        logger.warning(
                            f"[SAVE_MESSAGES] Empty response AFTER CoT cleaning - likely over-aggressive extraction. "
                            f"Original content ({len(str(original_content_for_diag or ''))} chars) preview: {original_preview!r} | "
                            f"Extracted reasoning preview: {reasoning_preview!r}"
                        )

                    # True error: agent returned nothing and didn't call tools
                    error_id = self._log_empty_agent_output(
                        conversation=conversation,
                        agent=agent,
                        raw_content=str(raw_content or ""),
                        flow="save_messages",
                        cot_cleaned=cot_cleaning_applied,
                        original_content=str(original_content_for_diag or "")[:1000] if cot_cleaning_applied else None,
                    )
                    message_data["content"] = self._format_empty_agent_output_message(error_id)
                    # Ensure UI can render this as an error (ConversationViewerPage checks metadata.error)
                    try:
                        if "message_metadata" not in message_data or not isinstance(message_data.get("message_metadata"), dict):
                            message_data["message_metadata"] = {}
                        message_data["message_metadata"]["error"] = True
                        message_data["message_metadata"]["error_type"] = "EmptyAgentResponse"
                        message_data["message_metadata"]["error_id"] = error_id
                        if cot_cleaning_applied:
                            message_data["message_metadata"]["cot_cleaning_caused_empty"] = True
                    except Exception:
                        pass

                elif is_canned_refusal:
                    # LLM emitted a pure safety-template apology with no
                    # substantive content alongside. The platform prompt's
                    # `## Refusal stance` section explicitly forbids these;
                    # suppress before the apology reaches the conversation
                    # and report as a structured platform-side error instead.
                    # Voice-preserving by design: we never serve the agent's
                    # name wearing the canned line.
                    error_id = self._log_empty_agent_output(
                        conversation=conversation,
                        agent=agent,
                        raw_content=str(raw_content or ""),
                        flow="save_messages",
                        failure_kind="canned_refusal",
                    )
                    message_data["content"] = self._format_empty_agent_output_message(
                        error_id, failure_kind="canned_refusal"
                    )
                    try:
                        if "message_metadata" not in message_data or not isinstance(message_data.get("message_metadata"), dict):
                            message_data["message_metadata"] = {}
                        message_data["message_metadata"]["error"] = True
                        message_data["message_metadata"]["error_type"] = "CannedRefusalSuppressed"
                        message_data["message_metadata"]["error_id"] = error_id
                        message_data["message_metadata"]["original_refusal_preview"] = (
                            str(raw_content or "").strip()[:200]
                        )
                    except Exception:
                        pass

                elif is_empty and has_tool_calls:
                    # Valid case: agent executed tools without text response
                    # Synthesize human-readable content summarizing what was done
                    # Use response_mode to determine appropriate synthesis (user guidance vs minimal)
                    response_mode = self._get_response_mode(conversation)
                    synth_content, synth_meta = self._synthesize_tool_action_content(
                        tool_usage_details=tool_usage_details,
                        tool_calls=message_data.get('tool_calls'),
                        response_mode=response_mode,
                    )
                    message_data["content"] = synth_content
                    if "message_metadata" not in message_data or not isinstance(message_data.get("message_metadata"), dict):
                        message_data["message_metadata"] = {}
                    message_data["message_metadata"].update(synth_meta)
                    logger.info(
                        f"[SAVE_MESSAGES] Synthesized content for tool-only response (mode={response_mode}): {synth_content}"
                    )

                # =================================================================
                # RESPONSE VALIDATION: Detect quality issues beyond empty responses
                # =================================================================
                try:
                    # Determine if this is a tool-only agent (chat_policy: disabled)
                    is_tool_only_agent = False
                    if agent and hasattr(agent, 'access_policy') and agent.access_policy:
                        access_policy = agent.access_policy if isinstance(agent.access_policy, dict) else {}
                        is_tool_only_agent = access_policy.get('chat_policy') == 'disabled'

                    # Determine conversation type for validation context
                    conv_type = "chat"
                    conv_metadata = conversation.conversation_metadata or {}
                    if conv_metadata.get("workflow_execution_id"):
                        conv_type = "workflow"
                    elif conv_metadata.get("scheduled_run"):
                        conv_type = "scheduled"
                    elif is_tool_only_agent:
                        conv_type = "tool_only"

                    # Run validation
                    validation_result = validate_agent_response(
                        response_text=str(raw_content or ""),
                        tool_calls=tool_usage_details or message_data.get('tool_calls'),
                        expected_tools=None,  # No specific expected tools in general chat
                        conversation_type=conv_type,
                        is_tool_only_agent=is_tool_only_agent,
                        ecosystem_id=conversation.ecosystem_id,
                    )

                    # Log validation issues for diagnostics
                    if not validation_result.is_valid:
                        log_validation_issues(
                            result=validation_result,
                            context={
                                "conversation_id": conversation.id,
                                "agent_id": agent.id if agent else None,
                                "agent_slug": agent.slug if agent else None,
                                "ecosystem_id": conversation.ecosystem_id,
                                "conversation_type": conv_type,
                            },
                            level="warning"
                        )

                        # Add validation metadata to message for audit trail
                        if "message_metadata" not in message_data or not isinstance(message_data.get("message_metadata"), dict):
                            message_data["message_metadata"] = {}
                        message_data["message_metadata"]["validation_issues"] = [
                            issue.value for issue in validation_result.issues
                        ]
                        message_data["message_metadata"]["validation_action"] = validation_result.suggested_action

                except Exception as val_err:
                    logger.debug(f"[SAVE_MESSAGES] Response validation failed (non-fatal): {val_err}")

                # Add response time tracking
                if response_time_ms is not None:
                    message_data['response_time_ms'] = response_time_ms

                # Defense in depth: detect platform-emitted failure text that
                # came back through the normal output path (e.g. wrapped LiteLLM
                # converted exhausted-retries into a fake completion). The
                # explicit error-catch path at line ~4500 already filters these
                # via should_persist_error_messages, but pass-through failures
                # bypass that filter. Sniff at the persistence boundary so the
                # transcript invariant (assistant rows = real agent thought)
                # holds regardless of which path produced the content.
                intercepted = self._intercept_failure_message(
                    message_data=message_data,
                    conversation=conversation,
                    agent=agent,
                )
                if intercepted:
                    agent_msg = None
                    logger.info(
                        "[SAVE_MESSAGES] Failure-text intercepted for conversation %s; "
                        "skipping assistant message persistence (internal conv_type)",
                        conversation.id,
                    )
                else:
                    agent_msg = Message(**message_data)
                    self.db.add(agent_msg)
                    logger.info(
                        f"[SAVE_MESSAGES] Added agent message with MessageConverter: "
                        f"type={message_data.get('response_type')}, "
                        f"artifacts={len(message_data.get('artifacts', []))}"
                    )

            else:
                raise RuntimeError("[SAVE_MESSAGES] Cannot save agent response: missing agent attribution")

            # Update conversation metadata IN SAME TRANSACTION.
            # `Conversation.message_count` and `last_activity_at` are
            # auto-synced by the model after_insert trigger when each
            # Message above hits db.flush(); we don't manually bump
            # them. `updated_at` is touched here for the listing's
            # "recently updated" sort which the trigger doesn't own.
            conversation.updated_at = datetime.now(timezone.utc)
            
            # Flush to ensure IDs are assigned before commit
            self.db.flush()
            logger.info(f"[SAVE_MESSAGES] Flushed session")
            
            # Single atomic commit for messages + metadata
            self.db.commit()
            logger.info(f"[SAVE_MESSAGES] Successfully committed messages and metadata for conversation {conversation.id}")

            # NOTE: per-message LLM cost recording removed here. Each
            # litellm.completion that fired during this turn already wrote
            # its own UnifiedCostRecord via the global LiteLLM cost
            # callback, with the right ecosystem/agent/conversation/
            # workflow/skill attribution set by execute_turn's
            # call_context. Re-recording here was the source of duplicate
            # cost rows for every multi-round agent turn.

            # Emit timeline events for saved messages
            try:
                from modules.timeline.emitters import emit_message_event
                # Refresh messages to get IDs
                if user_msg:
                    self.db.refresh(user_msg)
                if agent_msg:
                    self.db.refresh(agent_msg)
                
                # Emit user message event
                if user_msg:
                    emit_message_event(self.db, user_msg, conversation, include_snapshot=False)
                
                # Emit agent message event with snapshot
                if agent_msg:
                    emit_message_event(self.db, agent_msg, conversation, include_snapshot=True)
                
                self.db.commit()  # Commit timeline events
                logger.debug(f"[TIMELINE] Emitted timeline events for conversation {conversation.id}")
            except Exception as e:
                logger.warning(f"[TIMELINE] Failed to emit timeline events: {e}", exc_info=True)
                # Don't fail the main flow if timeline emission fails

            # Best-effort: enqueue Curator contextual artifacts after agent reply (out-of-band).
            # This is intentionally non-blocking and should never fail the primary chat flow.
            try:
                # Only enqueue curator artifacts for real user-initiated turns in user-facing conversations.
                # This avoids spam in scheduled/system/workflow conversations (e.g., Summarizer runs)
                # and prevents unnecessary processing for internal conversations where tool-only outputs
                # are expected and don't need UI artifact generation.
                response_mode = self._get_response_mode(conversation)
                is_user_facing = response_mode == "text_required"

                if agent_msg is not None and effective_persist_user_message and user_msg is not None and is_user_facing:
                    from modules.curator.enqueue import enqueue_curator_artifacts

                    enqueue_curator_artifacts(
                        self.db,
                        ecosystem_id=int(conversation.ecosystem_id),
                        conversation_id=int(conversation.id),
                        source_message_id=int(agent_msg.id),
                    )
                elif agent_msg is not None and not is_user_facing:
                    logger.debug(
                        f"[CURATOR_ENQUEUE] Skipping curator for internal conversation "
                        f"(type={conversation.conversation_type}, mode={response_mode})"
                    )
            except Exception as e:
                logger.debug(f"[CURATOR_ENQUEUE] Failed to enqueue curator artifacts: {e}")

            # Social-room fanout: when a user posts (or the primary agent replies) in a
            # social room, publish events so other subscribed agents can evaluate whether
            # to respond, then trigger the Celery processor immediately (don't wait for
            # the 90s beat). publish_message_events() is a no-op when is_social_room=False.
            try:
                if getattr(conversation, "is_social_room", False):
                    from modules.services.social_room_service import SocialRoomService

                    service = SocialRoomService(self.db, int(conversation.ecosystem_id))
                    if user_msg is not None:
                        await service.publish_message_events(conversation, user_msg)
                    if agent_msg is not None:
                        await service.publish_message_events(conversation, agent_msg)
                    self.db.commit()

                    from modules.tasks.social_room_tasks import process_social_events
                    process_social_events.apply_async(countdown=0, queue="default")
            except Exception as e:
                logger.debug(f"[SOCIAL_ROOM_FANOUT] Failed to publish/fanout: {e}")

            # Live per-conversation WS fanout. All participants (humans + AI clients)
            # subscribed to /ws/conversations/{id} see new messages as they land.
            # Safe for any conversation (social room or 1:1) — clients choose whether
            # to subscribe. Non-blocking.
            try:
                from modules.api.conversation_websocket import publish_message as _ws_publish
                if user_msg is not None:
                    await _ws_publish(int(conversation.id), user_msg)
                if agent_msg is not None:
                    await _ws_publish(int(conversation.id), agent_msg)
            except Exception as e:
                logger.debug(f"[CONVERSATION_WS] Publish failed (non-fatal): {e}")
            
            # Trigger conversation analysis after first agent reply (asynchronously)
            # IMPORTANT:
            # Only auto-trigger analysis for REAL user-initiated conversations.
            #
            # Scheduled/system-run conversations (check-ins, internal workflows, analysis tasks)
            # must never recursively trigger analysis of themselves, otherwise the Summarizer ends
            # up analyzing "analyze this conversation" tasks and nesting prompts endlessly.
            #
            # Also skip for internal conversations (agent_task, journal, agent-agent) where
            # tool-only outputs are expected and don't need analysis.
            analysis_response_mode = self._get_response_mode(conversation)
            is_analysis_eligible = analysis_response_mode == "text_required"

            if conversation.message_count == 2 and effective_persist_user_message and user_msg is not None and is_analysis_eligible:
                logger.info(
                    "[ANALYSIS_TRIGGER] First user reply detected for conversation %s; triggering analysis workflow",
                    conversation.id,
                )
                await self._trigger_conversation_analysis_workflow(conversation)
            elif conversation.message_count == 2 and not is_analysis_eligible:
                logger.debug(
                    f"[ANALYSIS_TRIGGER] Skipping analysis for internal conversation "
                    f"(type={conversation.conversation_type}, mode={analysis_response_mode})"
                )
            return agent_msg
            
        except Exception as e:
            logger.error(f"[SAVE_MESSAGES] Error saving conversation messages: {e}", exc_info=True)
            self.db.rollback()
            logger.error(f"[SAVE_MESSAGES] Rolled back transaction")
            raise  # Re-raise so caller knows it failed
    
    async def _trigger_conversation_analysis_workflow(self, conversation: Conversation):
        """
        Trigger asynchronous conversation analysis workflow after first agent reply.
        
        Creates a task for the Summarizer agent to analyze the conversation and
        potentially trigger cascading workflows (escalation, coaching, etc.).
        
        Args:
            conversation: The conversation that just received its first agent reply
        """
        try:
            from modules.models import Task, Agent
            from modules.scheduler import get_unified_task_scheduler
            # datetime and timezone are imported at module level (line 14)
            # but we reference them here to ensure they're in scope

            # Guard rail: never analyze scheduled/system-run conversations.
            conversation_meta = getattr(conversation, "conversation_metadata", None) or {}
            if conversation_meta.get("scheduled_run") is True:
                logger.info(
                    "[ANALYSIS_TRIGGER] Skipping analysis for conversation %s (scheduled_run=true)",
                    conversation.id,
                )
                return

            # Guard rail: never analyze workflow-created conversations to prevent feedback loops.
            # These are created by workflows calling agents and should not trigger additional
            # analysis workflows (otherwise the Summarizer creates conversations that trigger
            # more Summarizer runs indefinitely).
            is_workflow_conversation = (
                conversation.workflow_id is not None or
                (conversation.title and (
                    conversation.title.startswith("Workflow agent call:") or
                    conversation.title.startswith("Workflow multi-agent")
                ))
            )
            if is_workflow_conversation:
                logger.info(
                    "[ANALYSIS_TRIGGER] Skipping analysis for conversation %s (workflow-created: %s)",
                    conversation.id,
                    conversation.title[:50] if conversation.title else "workflow_id set",
                )
                return

            # If a summary already exists, do not schedule analysis again automatically.
            from modules.models import Summary
            existing_summary = (
                self.db.query(Summary)
                .filter(
                    Summary.subject_type == "conversation",
                    Summary.subject_id == conversation.id,
                    Summary.ecosystem_id == conversation.ecosystem_id,
                )
                .first()
            )
            if existing_summary is not None:
                logger.info(
                    "[ANALYSIS_TRIGGER] Skipping analysis for conversation %s (summary already exists: %s)",
                    conversation.id,
                    existing_summary.id,
                )
                return

            # Idempotency: avoid enqueuing duplicate analysis tasks for the same conversation.
            existing_task = (
                self.db.query(Task)
                .filter(
                    Task.action_type == "conversation_analysis",
                    Task.source_conversation_id == conversation.id,
                    Task.status.in_(["pending", "queued", "scheduled", "running"]),
                )
                .order_by(Task.created_at.desc())
                .first()
            )
            if existing_task is not None:
                logger.info(
                    "[ANALYSIS_TRIGGER] Skipping analysis for conversation %s (existing task %s status=%s)",
                    conversation.id,
                    existing_task.task_id,
                    existing_task.status,
                )
                return
            
            # Find the Summarizer agent (system agent in admin ecosystem)
            from modules.constants import ADMIN_ECOSYSTEM_ID as _ADMIN_ECO_ID
            summarizer = self.db.query(Agent).filter(
                Agent.name == "Summarizer",
                Agent.ecosystem_id == _ADMIN_ECO_ID,
                Agent.is_platform_agent == True,
            ).first()
            
            if not summarizer:
                logger.warning(f"[ANALYSIS_TRIGGER] Summarizer agent not found, skipping analysis for conversation {conversation.id}")
                return
            
            if not summarizer.enabled:
                logger.info(f"[ANALYSIS_TRIGGER] Summarizer agent is disabled, skipping analysis for conversation {conversation.id}")
                return
            
            # Get first user message + first assistant reply for context.
            # Do NOT assume "first two rows" are the user/assistant pair (system messages can exist).
            user_msg_row = (
                self.db.query(Message)
                .filter(
                    Message.conversation_id == conversation.id,
                    Message.role == "user",
                    Message.sender_type == "user",
                )
                .order_by(Message.created_at.asc())
                .first()
            )
            agent_msg_row = (
                self.db.query(Message)
                .filter(
                    Message.conversation_id == conversation.id,
                    Message.role == "assistant",
                )
                .order_by(Message.created_at.asc())
                .first()
            )

            if not user_msg_row or not agent_msg_row:
                logger.warning(
                    "[ANALYSIS_TRIGGER] Not enough user/assistant messages for analysis (user=%s assistant=%s) conversation=%s",
                    bool(user_msg_row),
                    bool(agent_msg_row),
                    conversation.id,
                )
                return

            user_message = user_msg_row.content or ""
            agent_message = agent_msg_row.content or ""
            
            # Build analysis task description
            task_description = f"""Analyze the following conversation for quality, sentiment, and escalation needs.

**Conversation ID**: {conversation.id}
**Agent**: {conversation.agent.name}
**Ecosystem**: {conversation.ecosystem.name if conversation.ecosystem else 'Unknown'}

**User Message**:
{user_message[:500]}{'...' if len(user_message) > 500 else ''}

**Agent Response**:
{agent_message[:500]}{'...' if len(agent_message) > 500 else ''}

**Your Task**:
1. Analyze the interaction quality and sentiment
2. Identify any flags requiring action:
   - needs_human_review: User frustration, confusion, or dissatisfaction
   - agent_performance_issue: Agent gave poor response, wrong tools, errors
   - escalation_required: Safety concern, critical issue, immediate attention
   - positive_interaction: Excellent interaction, learning opportunity
3. **CREATE PERSISTENT SUMMARY** (REQUIRED):
   - Use create_summary() tool with:
     * subject_type="conversation"
     * subject_id={conversation.id}
     * title: Scannable 50-100 char description of what happened
     * summary: 200-500 word analysis
     * key_points: 3-5 most important takeaways
     * sentiment: based on your analysis
     * status: "ongoing" (will update later if conversation continues)
     * category: support/feature_request/bug_report/etc.
     * tags: relevant keywords
     * extended_data: include quality_score and flags
4. Store analysis results in the conversation metadata
5. If flags are set:
   - IF needs_human_review OR escalation_required: Create task for Admin Agent
   - IF agent_performance_issue: Create task for Robopsychologist
   - IF positive_interaction: Save example to agent memory

Use the following tools:
- create_summary() to make conversation scannable in UI (REQUIRED - do this first)
- create_agent_task() to create follow-up tasks
- save_agent_memory() to store insights
"""
            
            # Create the analysis task using centralized TaskService
            from modules.services.task_service import TaskService, DedupeStrategy

            service = TaskService(self.db)
            result = service.create_task(
                task_type="agent",
                dedupe_strategy=DedupeStrategy.NONE,
                # Use conversation's ecosystem so tools are loaded for the correct ecosystem's MCP servers
                # (Summarizer is a system agent in admin, but needs tools from the target ecosystem)
                ecosystem_id=conversation.ecosystem_id,
                created_by=f"agent_{conversation.agent_id}",
                created_by_agent_id=conversation.agent_id,
                provider="internal",
                action_type="conversation_analysis",
                description=task_description,
                target_agent_id=summarizer.id,
                source_conversation_id=conversation.id,
                function_name="conversation_analysis",
                task_category="analytics",
                status="pending",
                priority="normal",
                input_data={
                    "conversation_id": conversation.id,
                    "agent_id": conversation.agent_id,
                    "trigger": "first_reply"
                },
            )

            if not result.created or not result.task:
                logger.warning(f"[ANALYSIS_TRIGGER] Failed to create task for conversation {conversation.id}: {result.skip_reason}")
                return

            analysis_task = result.task
            
            logger.info(
                f"[ANALYSIS_TRIGGER] Created analysis task {analysis_task.id} for conversation {conversation.id}, "
                f"assigned to {summarizer.name}"
            )
            
            # Trigger the task immediately via Celery (post-migration)
            try:
                from modules.tasks.scheduled_tasks import execute_scheduled_task
                
                # Queue task in Celery for immediate execution
                celery_task = execute_scheduled_task.delay(
                    task_id=analysis_task.task_id,
                    ecosystem_id=conversation.ecosystem_id
                )
                
                # Update task with Celery task ID
                analysis_task.celery_task_id = celery_task.id
                analysis_task.status = "queued"
                self.db.commit()
                
                logger.info(
                    f"[ANALYSIS_TRIGGER] Queued task {analysis_task.task_id} in Celery "
                    f"(celery_task_id={celery_task.id})"
                )
            except Exception as e:
                logger.warning(
                    f"[ANALYSIS_TRIGGER] Could not queue task in Celery: {e}. "
                    f"Task will be picked up by scheduler."
                )
            
        except Exception as e:
            logger.error(f"[ANALYSIS_TRIGGER] Error triggering conversation analysis: {e}", exc_info=True)
            # Don't raise - analysis failure shouldn't break the conversation flow

    def get_conversation_history(
        self,
        conversation: Conversation,
        limit: Optional[int] = None
    ) -> list:
        """
        Get conversation history from LangGraph checkpoints.
        
        Args:
            conversation: Conversation database model
            limit: Optional limit on number of messages
        
        Returns:
            List of messages from checkpoint history
        """
        try:
            graph = self._get_or_build_graph(conversation)
            
            config = {
                "configurable": {
                    "thread_id": conversation.langgraph_thread_id,
                    "checkpoint_ns": f"agent:{conversation.agent_id}",
                }
            }
            
            # Get current state
            state = graph.get_state(config)
            
            if state and "messages" in state.values:
                messages = state.values["messages"]
                if limit:
                    messages = messages[-limit:]
                return messages
            
            return []
            
        except Exception as e:
            logger.error(f"Error getting conversation history: {e}")
            return []
    
    def get_checkpoint_history(self, conversation: Conversation) -> list:
        """
        Get list of all checkpoints for conversation.
        
        Useful for time-travel debugging and state inspection.
        """
        try:
            graph = self._get_or_build_graph(conversation)
            
            config = {
                "configurable": {
                    "thread_id": conversation.langgraph_thread_id,
                    "checkpoint_ns": f"agent:{conversation.agent_id}",
                }
            }
            
            # Get state history
            checkpoints = []
            for state in graph.get_state_history(config):
                checkpoints.append({
                    "checkpoint_id": state.config.get("configurable", {}).get("checkpoint_id"),
                    "values": state.values,
                    "metadata": state.metadata
                })
            
            return checkpoints
            
        except Exception as e:
            logger.error(f"Error getting checkpoint history: {e}")
            return []
    
    # ============================================================================
    # Cost Assessment Integration (Living Test Bed)
    # ============================================================================
    
    def _should_trigger_assessment(
        self,
        chunk: Dict[str, Any],
        conversation: Conversation
    ) -> bool:
        """
        Check if cost assessment should be triggered for this message.
        
        Criteria:
        - Assessment must be enabled in conversation rules
        - Must be configured to assess agent messages
        - Must be an agent message (not user/system)
        - Must have actual content
        
        Args:
            chunk: Processed message chunk
            conversation: Conversation database model
        
        Returns:
            True if assessment should be triggered
        """
        try:
            rules = conversation.conversation_rules or {}
            
            # Master switch: must be enabled
            if not rules.get("enable_cost_assessment", False):
                return False
            
            # Must be configured to assess agent messages
            if not rules.get("assess_agent_messages", False):
                return False
            
            # Must be an agent message (not user/system)
            sender_type = chunk.get("sender_type")
            if sender_type != "agent":
                return False
            
            # Must have content
            content = chunk.get("content", "")
            if not content or not content.strip():
                return False
            
            # Must be an AI message (not tool output)
            message_type = chunk.get("message_type")
            if message_type != "ai":
                return False
            
            logger.debug(
                f"Assessment trigger check PASSED for conversation {conversation.id}, "
                f"agent: {chunk.get('agent_name')}"
            )
            return True
            
        except Exception as e:
            logger.warning(f"Error checking assessment trigger: {e}")
            return False
    
    async def _trigger_assessment_workflow(
        self,
        conversation: Conversation,
        agent_message: Dict[str, Any]
    ):
        """
        Trigger cost assessment workflow for an agent message.
        
        This runs in the background (non-blocking) and:
        1. Maps node name to agent ID
        2. Creates assessment record
        3. Executes assessment workflow
        
        Args:
            conversation: Conversation database model
            agent_message: Processed message chunk with agent metadata
        """
        try:
            # Map node name to agent ID
            agent_id = await self._map_node_to_agent_id(
                node_name=agent_message.get("agent_name"),
                conversation=conversation
            )
            
            if not agent_id:
                logger.warning(
                    f"Could not map node '{agent_message.get('agent_name')}' to agent ID, "
                    f"skipping assessment"
                )
                return
            
            # Get workflow slug from conversation rules
            rules = conversation.conversation_rules or {}
            workflow_slug = rules.get("assessment_workflow_slug", "agent-self-assessment")
            
            # Create assessment record
            from modules.resource_management import QuotaManager
            
            quota_manager = QuotaManager(self.db)
            assessment_record = quota_manager.create_assessment_record(
                agent_id=agent_id,
                ecosystem_id=conversation.ecosystem_id,
                action_type="message",
                action_details={
                    "conversation_id": conversation.id,
                    "message_content": agent_message.get("content", "")[:500],
                    "node_name": agent_message.get("agent_name"),
                    "conversation_type": conversation.conversation_type,
                    "is_group_chat": True,
                    "live_testing_mode": rules.get("live_testing_mode", False)
                },
                duration_ms=0,  # Instant for messages
                success=True,
                conversation_id=conversation.id
            )
            
            # Get workflow
            workflow = self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.slug == workflow_slug,
                LangGraphWorkflow.is_active == True
            ).first()
            
            if not workflow:
                logger.warning(
                    f"Assessment workflow '{workflow_slug}' not found, "
                    f"skipping assessment"
                )
                return
            
            # Execute assessment workflow
            from modules.workflows.executor import WorkflowExecutor
            # WorkflowExecutor uses async DB sessions internally; do not pass a sync Session here.
            executor = WorkflowExecutor()
            
            # Build input state for workflow
            input_state = {
                "agent_id": agent_id,
                "action_type": "message",
                "action_details": assessment_record["action_details"],
                "duration_ms": 0,
                "success": True,
                "conversation_id": conversation.id,
                "assessment_id": assessment_record["id"],
                # Provide ecosystem context for workflows that require it.
                "ecosystem_id": conversation.ecosystem_id,
            }
            
            # Execute workflow (consume the async generator)
            logger.info(
                f"Triggering assessment workflow '{workflow_slug}' for agent {agent_id} "
                f"in conversation {conversation.id}"
            )
            
            async for _ in executor.execute_workflow(
                workflow=workflow,
                input_state=input_state,
                trigger_type="system",
                triggered_by_user_id=None
            ):
                # Consume chunks but don't do anything with them
                # This runs the workflow to completion
                pass
            
            logger.info(
                f"Assessment workflow completed for agent {agent_id} "
                f"in conversation {conversation.id}"
            )
            
        except Exception as e:
            logger.error(
                f"Error triggering assessment workflow: {e}",
                exc_info=True
            )
            # Don't raise - assessment failure shouldn't break conversation
    
    async def _update_extraction_tracking(
        self,
        conversation: Conversation,
        user_id: Optional[int]
    ):
        """
        Update extraction tracking and optionally trigger immediate extraction.

        Behavior depends on ecosystem setting `memory.extraction_mode`:
        - "batch" (default): Increment counter, let scheduled task handle extraction
        - "immediate": Queue Celery task when message threshold (3) is reached

        Args:
            conversation: Conversation database model
            user_id: ID of the user in the conversation (None for agent-only conversations)
        """
        try:
            from modules.database_rls import (
                refresh_rls_ecosystem_for_session,
                rls_ecosystem_context,
            )
            from modules.models import MemoryExtractionTracking
            from modules.cascading_config import CascadingConfigManager
            from sqlalchemy import func

            # MemoryExtractionTracking rows use conversation.ecosystem_id. Scheduled
            # analysis may run under task.ecosystem_id (subject tenant) while the
            # conversation still lives under admin — RLS must match the row tenant.
            with rls_ecosystem_context(conversation.ecosystem_id):
                refresh_rls_ecosystem_for_session(self.db, conversation.ecosystem_id)

                # Get or create tracking record
                tracking = self.db.query(MemoryExtractionTracking).filter(
                    MemoryExtractionTracking.conversation_id == conversation.id
                ).first()

                if not tracking:
                    # Create new tracking record
                    tracking = MemoryExtractionTracking(
                        conversation_id=conversation.id,
                        ecosystem_id=conversation.ecosystem_id,
                        user_id=user_id,
                        extraction_status="pending",
                        messages_since_extraction=1
                    )
                    self.db.add(tracking)
                    logger.debug(f"Created extraction tracking for conversation {conversation.id}")
                else:
                    # Increment message count
                    tracking.messages_since_extraction += 1
                    # Only change status if:
                    # - Not currently extracting (would corrupt in-progress work)
                    # - Failed records can be retried (status was "failed")
                    # - Completed records only re-queue when enough new messages accumulate
                    if tracking.extraction_status == "extracting":
                        # Don't interrupt in-progress extraction
                        pass
                    elif tracking.extraction_status == "completed":
                        # Completed records: only set to pending when threshold reached (handled below)
                        # This prevents unnecessary re-extraction of recently completed conversations
                        pass
                    else:
                        # pending, failed, or any other status -> mark as pending for extraction
                        tracking.extraction_status = "pending"
                    tracking.updated_at = func.now()
                    logger.debug(
                        f"Updated extraction tracking for conversation {conversation.id}: "
                        f"{tracking.messages_since_extraction} messages (status: {tracking.extraction_status})"
                    )

                self.db.commit()

                # Check if immediate processing is enabled for this ecosystem
                try:
                    from modules.services.on_demand_processing import OnDemandProcessingService
                    processing_service = OnDemandProcessingService(self.db, conversation.ecosystem_id)

                    config = processing_service.get_processing_config("memory")
                    threshold = config.get("threshold", 3)

                    # Transition completed records back to pending when threshold reached
                    # This allows re-extraction when enough new messages accumulate
                    if (tracking.extraction_status == "completed" and
                        tracking.messages_since_extraction >= threshold):
                        tracking.extraction_status = "pending"
                        self.db.commit()
                        logger.debug(
                            f"Conversation {conversation.id} re-queued for extraction "
                            f"({tracking.messages_since_extraction} new messages since last extraction)"
                        )

                    # Trigger memory extraction if mode is immediate and threshold met
                    if (tracking.extraction_status == "pending" and
                        processing_service.should_process_immediately("memory")):

                        if tracking.messages_since_extraction >= threshold:
                            from modules.tasks.memory_tasks import extract_single_conversation
                            extract_single_conversation.delay(conversation.id)
                            logger.info(
                                f"Queued immediate memory extraction for conversation {conversation.id} "
                                f"({tracking.messages_since_extraction} messages)"
                            )

                    # Schedule conversation summarization inactivity check
                    if processing_service.should_process_immediately("conversation_summary"):
                        config = processing_service.get_processing_config("conversation_summary")
                        inactivity_minutes = config.get("inactivity_minutes", 5)
                        from modules.services.on_demand_processing import schedule_inactivity_check
                        schedule_inactivity_check(
                            conversation.id,
                            conversation.ecosystem_id,
                            delay_seconds=int(inactivity_minutes * 60)
                        )

                except Exception as config_err:
                    # Config check failure shouldn't break tracking - fall back to batch mode
                    logger.debug(f"Config check for extraction mode failed, using batch: {config_err}")

        except Exception as e:
            logger.error(
                f"Error updating extraction tracking for conversation {conversation.id}: {e}",
                exc_info=False
            )
            self.db.rollback()
            # Don't raise - tracking failure shouldn't break conversation
    
    async def _map_node_to_agent_id(
        self,
        node_name: str,
        conversation: Conversation
    ) -> Optional[int]:
        """
        Map LangGraph node name to agent ID.
        
        In multi-agent conversations, node names typically correspond to agent names.
        This method looks up the agent ID from the conversation participants.
        
        Args:
            node_name: Name of the LangGraph node (typically agent name)
            conversation: Conversation database model
        
        Returns:
            Agent ID if found, None otherwise
        """
        try:
            if not node_name:
                return None
            
            # Get agent participants from conversation
            participants = conversation.participants or []
            agent_participants = [p for p in participants if p.get("type") == "agent"]
            
            # Try to find matching agent by querying database
            # Node name might be agent name or slug
            for participant in agent_participants:
                agent = self.db.query(Agent).filter(
                    Agent.id == participant["id"],
                    Agent.ecosystem_id == conversation.ecosystem_id
                ).first()
                
                if not agent:
                    continue
                
                # Check if node name matches agent name or slug
                if (node_name.lower() == agent.name.lower() or 
                    node_name.lower() == agent.slug.lower()):
                    logger.debug(
                        f"Mapped node '{node_name}' to agent {agent.id} ({agent.name})"
                    )
                    return agent.id
            
            logger.warning(
                f"Could not map node '{node_name}' to any agent in conversation {conversation.id}"
            )
            return None
            
        except Exception as e:
            logger.error(f"Error mapping node to agent ID: {e}")
            return None
    
    def _load_history_by_scope(
        self,
        agent: Agent,
        user: Optional[User],  # ✅ FIXED: Made optional for agent-only conversations
        conversation: Conversation,
        memory_scope: str,
        graph: Optional[Any] = None,  # NEW: Pass graph to access checkpointer
        config: Optional[Dict] = None  # NEW: Pass config for checkpointer
    ):
        """
        Load conversation history based on agent's memory scope.
        
        Now loads from LangGraph checkpointer (includes ToolMessage objects)
        with fallback to messages table for backwards compatibility.
        
        Args:
            agent: Agent instance with memory_scope setting
            user: User who initiated the conversation (None for agent-only conversations)
            conversation: Current conversation
            memory_scope: "all", "session", or "none"
            graph: Optional graph instance to access checkpointer
            config: Optional config dict for checkpointer access
        
        Returns:
            List of BaseMessage objects filtered by scope (includes ToolMessage objects if from checkpointer)
        """
        from langchain_core.messages import HumanMessage, AIMessage
        
        if memory_scope == "none":
            # No history
            logger.info(f"Agent {agent.id} memory_scope='none' - loading no history")
            return []
        
        # Try to load from checkpointer first (includes ToolMessage objects)
        if graph and config:
            try:
                state = graph.get_state(config)
                if state and state.values and "messages" in state.values:
                    messages = state.values["messages"]
                    if messages:
                        logger.info(
                            f"Agent {agent.id} loaded {len(messages)} messages from checkpointer "
                            f"(includes tool results) for memory_scope='{memory_scope}'"
                        )
                        return messages
            except Exception as e:
                logger.debug(f"Could not load history from checkpointer: {e}, falling back to messages table")
        
        # Fallback: Load from messages table (for backwards compatibility or new conversations)
        if memory_scope == "session":
            # Load only messages from current conversation (current thread)
            logger.info(
                f"Agent {agent.id} memory_scope='session' - "
                f"loading conversation {conversation.id} history from messages table (fallback)"
            )
            
            # Defense-in-depth: explicit ecosystem_id join prevents history
            # leaks if RLS context is unset on this session.
            messages = (
                self.db.query(Message)
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(Message.conversation_id == conversation.id)
                .filter(Conversation.ecosystem_id == conversation.ecosystem_id)
                .order_by(Message.created_at.asc())
                .limit(50)
                .all()
            )
            
            # Convert to LangChain messages using the new actor-aware converter
            lc_messages = self._convert_db_messages_to_langchain(messages, conversation)
            
            logger.warning(
                f"Loaded {len(lc_messages)} messages from messages table. "
                f"Tool results may be missing. Consider using checkpointer for complete history."
            )
            
            return lc_messages
        
        elif memory_scope == "all":
            # "all" means: Saved memories (injected via prepare_prompt_with_memory) + current conversation
            # NOT "all past conversations" - we don't want to load every historical conversation
            # Saved memories are semantic long-term facts; conversations are ephemeral chat history
            logger.info(
                f"Agent {agent.id} memory_scope='all' - "
                f"loading saved memories + current conversation {conversation.id} history from messages table (fallback)"
            )
            
            # Load only messages from CURRENT conversation (same as 'session')
            # The 'all' scope enables memory injection, but conversation history is still just this session
            # Defense-in-depth: explicit ecosystem_id join prevents history
            # leaks if RLS context is unset on this session.
            messages = (
                self.db.query(Message)
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(Message.conversation_id == conversation.id)
                .filter(Conversation.ecosystem_id == conversation.ecosystem_id)
                .order_by(Message.created_at.asc())
                .limit(50)
                .all()
            )
            
            # Convert to LangChain messages using the new actor-aware converter
            lc_messages = self._convert_db_messages_to_langchain(messages, conversation)
            
            logger.warning(
                f"Loaded {len(lc_messages)} messages from messages table. "
                f"Tool results may be missing. Consider using checkpointer for complete history. "
                f"Saved memories will be injected separately via memory store search."
            )
            
            return lc_messages
        
        else:
            # Unknown scope - default to session
            logger.warning(f"Unknown memory_scope '{memory_scope}' - defaulting to 'session'")
            return self._load_history_by_scope(agent, user, conversation, "session", graph, config)
    
    def _convert_db_messages_to_langchain(
        self,
        messages: List[Message],
        conversation: Conversation
    ) -> List[BaseMessage]:
        """
        Convert database Message objects to LangChain message format with actor envelope support.
        
        ACTOR MODEL:
        ============
        This method properly handles the distinction between LLM protocol roles and actor attribution:
        
        - **LLM Role** (`message.role`): Determines message direction in the LLM prompt
          - "user" → HumanMessage (input to respond to)
          - "assistant" → AIMessage (model output)
          - "system" → SystemMessage (configuration)
        
        - **Actor Type** (`message.sender_type`): Determines who actually sent the message
          - "user" → Human user
          - "agent" → AI agent
          - "system" → Platform system
        
        For agent-to-agent conversations, a message might have:
        - `role="user"` (it's input to the model)
        - `sender_type="agent"` (but it came from another agent, not a human)
        
        In this case, we annotate the HumanMessage content with actor envelope so the
        recipient LLM knows who is actually speaking.
        
        Args:
            messages: List of database Message objects
            conversation: Conversation for context
        
        Returns:
            List of LangChain BaseMessage objects with proper actor context
        """
        from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
        from modules.conversations.actor_envelope import (
            annotate_message_with_actor,
            is_autonomous_conversation,
        )
        
        # Check if this is an autonomous conversation (agent-to-agent, journal, etc.)
        is_autonomous = is_autonomous_conversation(conversation.conversation_type)
        
        lc_messages = []
        for msg in messages:
            content = msg.content or ""
            msg_id = str(msg.id) if msg.id else None
            
            # Use LLM role (not sender_type) to determine message type
            # This is the correct semantic: role is about prompt direction, sender_type is about actor
            role = getattr(msg, 'role', None) or (
                "user" if msg.sender_type == "user" else "assistant"
            )
            
            if role == "user":
                # This is an input message (could be from human OR agent)
                # If the input came from an agent, annotate with actor envelope
                # regardless of conversation type. Mixed/social rooms can contain
                # human and agent speakers; the LLM still needs to know which
                # actor authored a role="user" input.
                if msg.sender_type == "agent":
                    # Look up agent name for better context
                    sender_name = None
                    if msg.sender_id:
                        try:
                            from modules.models import Agent
                            sender_agent = self.db.query(Agent).filter(Agent.id == msg.sender_id).first()
                            if sender_agent:
                                sender_name = sender_agent.name
                        except Exception:
                            pass
                    
                    content = annotate_message_with_actor(
                        content=content,
                        sender_type="agent",
                        sender_id=msg.sender_id,
                        sender_name=sender_name,
                    )
                    logger.debug(
                        f"Annotated history message {msg.id} with agent actor envelope "
                        f"(sender_id={msg.sender_id}, name={sender_name}, autonomous={is_autonomous})"
                    )
                
                lc_messages.append(HumanMessage(content=content, id=msg_id))
            
            elif role == "assistant":
                # This is an output message (from an agent)
                lc_messages.append(AIMessage(content=content, id=msg_id))
            
            elif role == "system":
                # System message
                lc_messages.append(SystemMessage(content=content, id=msg_id))
            
            else:
                # Unknown role - default to based on sender_type for backwards compat
                if msg.sender_type == "user":
                    lc_messages.append(HumanMessage(content=content, id=msg_id))
                else:
                    lc_messages.append(AIMessage(content=content, id=msg_id))
        
        return lc_messages
    
    def _trim_messages_to_budget(
        self,
        history: List[BaseMessage],
        max_history_tokens: int = 4000,
        agent_name: str = "Agent"
    ) -> List[BaseMessage]:
        """
        Trim message history to fit within token budget.

        Uses LangGraph's trim_messages utility to keep the most recent messages
        that fit within the specified token limit. This prevents context window
        overflow and reduces costs.

        Args:
            history: List of messages to trim
            max_history_tokens: Maximum tokens to allocate for history (default: 4000,
                dynamically scaled based on model context window by caller)
            agent_name: Agent name for logging
        
        Returns:
            Trimmed list of messages
        
        Strategy:
            - Keep most recent messages ("last" strategy)
            - Always start on a human message (for context)
            - End on human or tool message (for proper conversation flow)
            - Use approximate token counting (fast, good enough for budget management)
        
        Reference:
            LangGraph best practices: https://langchain-ai.github.io/langgraph/how-tos/memory/add-memory/
        """
        if not history:
            return []
        
        original_count = len(history)
        
        try:
            # Trim using LangGraph utility
            # CRITICAL: Must end on "human" to avoid breaking tool_use/tool_result pairs
            # If we end on "ai", we might include tool_calls without their results
            # If we end on "tool", we might include tool results without their original calls
            # Only "human" ensures complete conversation turns
            trimmed = trim_messages(
                history,
                strategy="last",  # Keep most recent messages
                max_tokens=max_history_tokens,
                token_counter=lambda msgs: sum(len(str(m.content)) // 4 for m in msgs),  # ~4 chars per token
                start_on="human",  # Always start with user message for context
                end_on="human",  # CRITICAL: Only end on human to preserve tool pairs
                include_system=False,  # Don't count system messages in history
            )
            
            trimmed_count = len(trimmed)
            messages_removed = original_count - trimmed_count
            
            if messages_removed > 0:
                # Estimate tokens saved (rough approximation)
                estimated_tokens_saved = messages_removed * 50  # Assume ~50 tokens per message
                
                logger.info(
                    f"[{agent_name}] Trimmed history: {original_count} → {trimmed_count} messages "
                    f"({messages_removed} removed, ~{estimated_tokens_saved} tokens saved). "
                    f"Budget: {max_history_tokens} tokens"
                )
            else:
                logger.debug(f"[{agent_name}] History within budget: {original_count} messages")
            
            return trimmed
            
        except Exception as e:
            logger.warning(f"Error trimming messages: {e}. Returning original history.")
            return history