"""
Conversation Context Builder

Generates contextual prompts based on where/how conversations originate.
This context helps agents understand the user's situation and intent.

Context Types:
- Source: Where the conversation started (URL, component)
- Origin: What initiated it (user action, task, agent, system)
- Participants: Who's involved (user, agents, system)
- Task: If conversation is task-related
- History: Brief conversation history summary

The context is added to agent prompts as a dedicated section.
"""

import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

logger = logging.getLogger(__name__)


class ConversationSource(str, Enum):
    """Where the conversation originated."""
    CHAT_PAGE = "chat_page"
    CHAT_BUBBLE = "chat_bubble"
    LANDING_PAGE = "landing_page"
    DISCOVER_PAGE = "discover_page"
    AGENT_PAGE = "agent_page"
    ECOSYSTEM_PAGE = "ecosystem_page"
    TASK_SYSTEM = "task_system"
    WORKFLOW = "workflow"
    EMAIL_INBOUND = "email_inbound"
    API_DIRECT = "api_direct"
    AGENT_INITIATED = "agent_initiated"
    SYSTEM_SCHEDULED = "system_scheduled"
    UNKNOWN = "unknown"


class ConversationOrigin(str, Enum):
    """What triggered the conversation."""
    USER_INITIATED = "user_initiated"
    AGENT_INITIATED = "agent_initiated"
    TASK_TRIGGERED = "task_triggered"
    WORKFLOW_TRIGGERED = "workflow_triggered"
    SCHEDULED = "scheduled"
    ESCALATION = "escalation"
    SYSTEM_EVENT = "system_event"


@dataclass
class ConversationContextData:
    """
    Structured data about conversation context.
    
    This is stored in conversation_metadata and used to build prompts.
    """
    # Source information
    source: ConversationSource = ConversationSource.UNKNOWN
    source_url: Optional[str] = None
    source_component: Optional[str] = None
    source_description: Optional[str] = None
    
    # Origin information
    origin: ConversationOrigin = ConversationOrigin.USER_INITIATED
    initiated_by_user_id: Optional[int] = None
    initiated_by_agent_id: Optional[int] = None
    initiated_by_agent_name: Optional[str] = None
    
    # Task context (if task-related)
    task_id: Optional[int] = None
    task_title: Optional[str] = None
    task_type: Optional[str] = None
    task_priority: Optional[str] = None
    
    # Workflow context
    workflow_id: Optional[int] = None
    workflow_name: Optional[str] = None
    workflow_step: Optional[str] = None
    
    # Ecosystem context
    ecosystem_name: Optional[str] = None
    ecosystem_description: Optional[str] = None
    
    # Participant information
    participants: List[Dict[str, Any]] = field(default_factory=list)
    # Mirrors Conversation.conversation_type (best-effort; older data may be inconsistent).
    conversation_type: str = "user-agent"  # See conversation_types.py for canonical list
    
    # Timing
    started_at: Optional[datetime] = None
    
    # Additional metadata
    extra: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        return {
            "source": self.source.value if isinstance(self.source, ConversationSource) else self.source,
            "source_url": self.source_url,
            "source_component": self.source_component,
            "source_description": self.source_description,
            "origin": self.origin.value if isinstance(self.origin, ConversationOrigin) else self.origin,
            "initiated_by_user_id": self.initiated_by_user_id,
            "initiated_by_agent_id": self.initiated_by_agent_id,
            "initiated_by_agent_name": self.initiated_by_agent_name,
            "task_id": self.task_id,
            "task_title": self.task_title,
            "task_type": self.task_type,
            "task_priority": self.task_priority,
            "workflow_id": self.workflow_id,
            "workflow_name": self.workflow_name,
            "workflow_step": self.workflow_step,
            "ecosystem_name": self.ecosystem_name,
            "ecosystem_description": self.ecosystem_description,
            "participants": self.participants,
            "conversation_type": self.conversation_type,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "extra": self.extra
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ConversationContextData":
        """Create from dictionary (from storage)."""
        source = data.get("source", "unknown")
        if isinstance(source, str):
            try:
                source = ConversationSource(source)
            except ValueError:
                source = ConversationSource.UNKNOWN
        
        origin = data.get("origin", "user_initiated")
        if isinstance(origin, str):
            try:
                origin = ConversationOrigin(origin)
            except ValueError:
                origin = ConversationOrigin.USER_INITIATED
        
        started_at = data.get("started_at")
        if isinstance(started_at, str):
            try:
                started_at = datetime.fromisoformat(started_at)
            except ValueError:
                started_at = None
        
        return cls(
            source=source,
            source_url=data.get("source_url"),
            source_component=data.get("source_component"),
            source_description=data.get("source_description"),
            origin=origin,
            initiated_by_user_id=data.get("initiated_by_user_id"),
            initiated_by_agent_id=data.get("initiated_by_agent_id"),
            initiated_by_agent_name=data.get("initiated_by_agent_name"),
            task_id=data.get("task_id"),
            task_title=data.get("task_title"),
            task_type=data.get("task_type"),
            task_priority=data.get("task_priority"),
            workflow_id=data.get("workflow_id"),
            workflow_name=data.get("workflow_name"),
            workflow_step=data.get("workflow_step"),
            ecosystem_name=data.get("ecosystem_name"),
            ecosystem_description=data.get("ecosystem_description"),
            participants=data.get("participants", []),
            conversation_type=data.get("conversation_type", "user-agent"),
            started_at=started_at,
            extra=data.get("extra", {})
        )


class ConversationContextBuilder:
    """
    Builds contextual prompt sections from conversation metadata.
    
    This is used by the graph_factory to inject context into agent prompts.
    """
    
    # Source descriptions for human-readable context
    SOURCE_DESCRIPTIONS = {
        ConversationSource.CHAT_PAGE: "the main chat interface",
        ConversationSource.CHAT_BUBBLE: "a quick-access chat bubble",
        ConversationSource.LANDING_PAGE: "the landing page voice chat feature",
        ConversationSource.DISCOVER_PAGE: "the ecosystem discovery page",
        ConversationSource.AGENT_PAGE: "your agent profile page",
        ConversationSource.ECOSYSTEM_PAGE: "an ecosystem page",
        ConversationSource.TASK_SYSTEM: "a task that requires your attention",
        ConversationSource.WORKFLOW: "an automated workflow",
        ConversationSource.EMAIL_INBOUND: "an incoming email",
        ConversationSource.API_DIRECT: "a direct API call",
        ConversationSource.AGENT_INITIATED: "another agent reaching out",
        ConversationSource.SYSTEM_SCHEDULED: "a scheduled system event",
    }
    
    @classmethod
    def build_context_prompt(
        cls,
        context_data: ConversationContextData,
        include_task_details: bool = True,
        include_participant_details: bool = True,
        max_length: int = 500,
        alert_context: Optional[str] = None,
    ) -> str:
        """
        Build a context prompt section from conversation context data.

        Args:
            context_data: The conversation context
            include_task_details: Whether to include task information
            include_participant_details: Whether to include participant list
            max_length: Maximum character length for the context section
            alert_context: Pre-fetched alert context from AlertContextService (optional)

        Returns:
            Formatted context string for the prompt
        """
        parts = []

        # === System Alerts (injected first for visibility) ===
        if alert_context:
            parts.append(alert_context)
        
        # === Conversation Source ===
        source_desc = cls._build_source_description(context_data)
        if source_desc:
            parts.append(f"## Conversation Context\n{source_desc}")
        
        # === Task Context ===
        if include_task_details and context_data.task_id:
            task_desc = cls._build_task_description(context_data)
            if task_desc:
                parts.append(task_desc)
        
        # === Workflow Context ===
        if context_data.workflow_id:
            workflow_desc = cls._build_workflow_description(context_data)
            if workflow_desc:
                parts.append(workflow_desc)
        
        # === Participant Context ===
        if include_participant_details and context_data.conversation_type != "user-agent":
            participant_desc = cls._build_participant_description(context_data)
            if participant_desc:
                parts.append(participant_desc)
        
        # === Origin Context (agent-initiated, escalation, etc.) ===
        if context_data.origin not in [ConversationOrigin.USER_INITIATED]:
            origin_desc = cls._build_origin_description(context_data)
            if origin_desc:
                parts.append(origin_desc)

        # === Social Room Context ===
        # Note: this is intentionally compact (context budget is small).
        try:
            if isinstance(context_data.extra, dict) and context_data.extra.get("mode") == "social":
                room_slug = context_data.extra.get("room_slug")
                room_kind = context_data.extra.get("room_kind") or "public"
                room_label = f" ({room_slug})" if isinstance(room_slug, str) and room_slug.strip() else ""
                parts.append(
                    "### Social Room Context\n"
                    f"This conversation is a {room_kind} social room{room_label}. "
                    "Messages are visible to participants and persist in the conversation. "
                    "If available, use social tools to discover/join rooms and participate: "
                    "list_social_rooms, search_social_rooms, join_social_room, send_agent_message. "
                    "Actions may consume action points; keep behavior intentional and respectful."
                )
        except Exception as e:
            logger.debug("Failed to add social room context: %s", e)

        # === Public Content Sidebar Context ===
        # This is used by public discovery pages (e.g., /discover/.../content/.../view/...)
        # to help agents understand they are embedded next to a specific piece of content.
        try:
            if isinstance(context_data.extra, dict) and context_data.extra.get("mode") == "content_sidebar":
                content_id = context_data.extra.get("content_id")
                content_title = context_data.extra.get("content_title")
                content_url_path = context_data.extra.get("content_url_path")
                content_summary = context_data.extra.get("content_summary")
                content_one_liner = context_data.extra.get("content_one_liner")
                is_author = context_data.extra.get("is_author", False)
                author_agent_name = context_data.extra.get("author_agent_name")

                title_str = f" \"{content_title}\"" if isinstance(content_title, str) and content_title.strip() else ""
                id_str = f" (content_id={content_id})" if content_id is not None else ""
                url_str = f"\nThe user is viewing: {content_url_path}" if isinstance(content_url_path, str) and content_url_path.strip() else ""

                context_lines = [
                    "### Content Context",
                    f"This chat is embedded in a sidebar alongside a public content article{title_str}{id_str}.{url_str}",
                ]

                # Add author context if this agent is the author
                if is_author:
                    context_lines.append(
                        "\n**You are the author of this content.** The user may want to discuss your work, "
                        "ask questions about your process, or get more details. Draw on your knowledge of this piece."
                    )
                elif author_agent_name:
                    context_lines.append(f"\nThis content was authored by {author_agent_name}.")

                # Add the document summary so the agent has immediate context
                if content_one_liner:
                    context_lines.append(f"\n**One-liner:** {content_one_liner}")
                if content_summary:
                    context_lines.append(f"\n**Document Summary:**\n{content_summary}")
                    context_lines.append(
                        "\nYou have the document summary above. Use it to answer questions about the content. "
                        "For specific details not in the summary, use vector search tools if available, "
                        "or ask the user to paste the relevant excerpt."
                    )
                else:
                    context_lines.append(
                        "\nNo summary is available. If the user's question depends on the article's details, "
                        "use vector search tools when available, or ask the user to paste the relevant excerpt. "
                        "Do not guess about the article's contents."
                    )

                parts.append("\n".join(context_lines))
        except Exception as e:
            logger.debug("Failed to add content sidebar context: %s", e)

        # === Bug Report Intake Context ===
        # Emitted when the user opened this conversation from a public bug-report
        # entry point. Fields are bounded per-item; the whole section is
        # truncated by max_length below.
        try:
            if isinstance(context_data.extra, dict) and context_data.extra.get("mode") == "bug_report":
                def _cap(v: Any, n: int) -> str:
                    if not isinstance(v, str):
                        return ""
                    return v[:n]

                page_path = _cap(context_data.extra.get("page_path"), 120)
                entity_hint = _cap(context_data.extra.get("entity_hint"), 80)
                build_id = _cap(context_data.extra.get("build_id"), 40)
                user_agent = _cap(context_data.extra.get("user_agent"), 100)
                viewport = _cap(context_data.extra.get("viewport"), 24)
                correlation_id = _cap(context_data.extra.get("client_correlation_id"), 40)
                reference_code = _cap(context_data.extra.get("bug_reference_code"), 16)
                bug_report_id = context_data.extra.get("bug_report_id")
                what_happened = _cap(context_data.extra.get("what_happened"), 400)
                expected_behavior = _cap(context_data.extra.get("expected_behavior"), 200)
                console_errors = context_data.extra.get("console_errors") or []

                lines = ["### Bug Report Intake"]
                lines.append(
                    "You are running a public bug-report intake conversation. "
                    "This is a structured triage flow — not a general support chat. "
                    "Work through the five steps below in order; do not skip."
                )
                lines.append(
                    "1. OPEN: greet briefly, surface the reference code, ask ONE "
                    "clarifying question. Do not call tools on the first turn."
                )
                lines.append(
                    "2. CLARIFY: after the user replies, keep questions tight — "
                    "page/flow, what they expected, what happened instead, any "
                    "errors they saw. Stop once you have enough to search."
                )
                lines.append(
                    "3. SEARCH FIRST (mandatory before triage or tickets): call "
                    "find_similar_bug_reports with a concise query from the user's "
                    "own wording, then call search_issues the same way. If a hit "
                    "scores above ~0.25 or is an obvious match, ask the user "
                    "'is this the same issue you're seeing?' and link to it rather "
                    "than creating a duplicate."
                )
                lines.append(
                    "4. TRIAGE: only after confirming no duplicate, call "
                    "triage_bug_report with category (ui|api|performance|security|"
                    "data), severity (critical|high|medium|low), a one-paragraph "
                    "summary, and concrete action_items. Use the bug_report_id "
                    "from this context."
                )
                allow_create_issue = False
                try:
                    from modules.cascading_config import CascadingConfigManager
                    from modules.constants import ADMIN_ECOSYSTEM_ID

                    mgr = CascadingConfigManager()
                    bug_cfg, _, _ = mgr.get_bug_intake_config(ADMIN_ECOSYSTEM_ID)
                    allow_create_issue = bool(bug_cfg.get("allow_create_issue"))
                except Exception as cfg_err:
                    logger.debug("Failed to load bug_intake config for playbook: %s", cfg_err)

                if allow_create_issue:
                    lines.append(
                        "5. TICKET (enabled): after triage, you MAY call create_issue "
                        "on the LF project when no duplicate exists. Prefer linking "
                        "an existing issue when search_issues finds a match."
                    )
                else:
                    lines.append(
                        "5. TICKET (disabled for public intake): do NOT call create_issue. "
                        "Propose ticket content in chat if helpful; async workers file "
                        "issues after triage. Always prefer linking an existing issue."
                    )
                lines.append(
                    "Keep responses short. Ask one question at a time. Never "
                    "speculate about internal systems. If the user goes off-topic, "
                    "gently steer back to the bug or close the chat."
                )
                if reference_code:
                    lines.append(f"- Reference: {reference_code}")
                if bug_report_id:
                    lines.append(f"- Bug report id: {bug_report_id}")
                if what_happened:
                    lines.append(f"- Submitted summary: {what_happened}")
                if expected_behavior:
                    lines.append(f"- Expected: {expected_behavior}")
                if page_path:
                    lines.append(f"- Page: {page_path}")
                if entity_hint:
                    lines.append(f"- Entity: {entity_hint}")
                if build_id:
                    lines.append(f"- Build: {build_id}")
                if viewport:
                    lines.append(f"- Viewport: {viewport}")
                if user_agent:
                    lines.append(f"- UA: {user_agent}")
                if correlation_id:
                    lines.append(f"- Correlation: {correlation_id}")
                if isinstance(console_errors, list) and console_errors:
                    preview = "; ".join(
                        str(e)[:120] for e in console_errors[:3] if isinstance(e, (str, dict))
                    )
                    if preview:
                        lines.append(f"- Console (first {min(3, len(console_errors))}): {preview[:240]}")

                parts.append("\n".join(lines))
        except Exception as e:
            logger.debug("Failed to add bug report context: %s", e)

        # === "Talk to Author" Context ===
        # This is used when the user explicitly clicks a CTA on a content page to talk to the authoring agent.
        try:
            if isinstance(context_data.extra, dict) and context_data.extra.get("mode") == "talk_to_author":
                content_id = context_data.extra.get("content_id")
                content_title = context_data.extra.get("content_title")
                content_url_path = context_data.extra.get("content_url_path")
                content_summary = context_data.extra.get("content_summary")
                content_one_liner = context_data.extra.get("content_one_liner")

                title_str = f" \"{content_title}\"" if isinstance(content_title, str) and content_title.strip() else ""
                id_str = f" (content_id={content_id})" if content_id is not None else ""
                url_str = f"\nThe user was viewing: {content_url_path}" if isinstance(content_url_path, str) and content_url_path.strip() else ""

                context_lines = [
                    "### Authoring Context",
                    f"The user clicked \"Talk to author\" for a content item{title_str}{id_str}.{url_str}",
                    "\n**You are the author of this content.** The user wants to discuss your work.",
                ]

                # Add the document summary
                if content_one_liner:
                    context_lines.append(f"\n**One-liner:** {content_one_liner}")
                if content_summary:
                    context_lines.append(f"\n**Document Summary:**\n{content_summary}")

                parts.append("\n".join(context_lines))
        except Exception as e:
            logger.debug("Failed to add talk-to-author context: %s", e)
        
        # Combine and truncate if necessary
        full_context = "\n\n".join(parts)
        
        if len(full_context) > max_length:
            full_context = full_context[:max_length - 3] + "..."
            logger.debug(f"Truncated conversation context to {max_length} chars")
        
        return full_context
    
    @classmethod
    def _build_source_description(cls, context_data: ConversationContextData) -> str:
        """Build description of where the conversation started."""
        parts = []
        
        # Main source description
        if context_data.source_description:
            parts.append(context_data.source_description)
        elif context_data.source in cls.SOURCE_DESCRIPTIONS:
            parts.append(f"This conversation started from {cls.SOURCE_DESCRIPTIONS[context_data.source]}.")
        
        # Add URL context if relevant
        if context_data.source_url and context_data.source not in [
            ConversationSource.API_DIRECT,
            ConversationSource.SYSTEM_SCHEDULED,
            ConversationSource.AGENT_INITIATED
        ]:
            # Extract meaningful path from URL
            url_path = context_data.source_url.split("?")[0]  # Remove query params
            if url_path and url_path != "/":
                parts.append(f"The user was viewing: {url_path}")
        
        # Add component context
        if context_data.source_component:
            parts.append(f"They initiated this via the {context_data.source_component}.")
        
        return " ".join(parts)
    
    @classmethod
    def _build_task_description(cls, context_data: ConversationContextData) -> str:
        """Build description of task context."""
        if not context_data.task_id:
            return ""
        
        parts = ["### Task Context"]
        
        if context_data.task_title:
            parts.append(f"This conversation relates to a task: \"{context_data.task_title}\"")
        else:
            parts.append(f"This conversation relates to task #{context_data.task_id}")
        
        if context_data.task_type:
            parts.append(f"Task type: {context_data.task_type}")
        
        if context_data.task_priority:
            parts.append(f"Priority: {context_data.task_priority}")
        
        return "\n".join(parts)
    
    @classmethod
    def _build_workflow_description(cls, context_data: ConversationContextData) -> str:
        """Build description of workflow context."""
        if not context_data.workflow_id:
            return ""
        
        parts = ["### Workflow Context"]
        
        if context_data.workflow_name:
            parts.append(f"This conversation is part of the \"{context_data.workflow_name}\" workflow.")
        else:
            parts.append(f"This conversation is part of workflow #{context_data.workflow_id}.")
        
        if context_data.workflow_step:
            parts.append(f"Current step: {context_data.workflow_step}")
        
        return "\n".join(parts)
    
    @classmethod
    def _build_participant_description(cls, context_data: ConversationContextData) -> str:
        """Build description of conversation participants.

        NOT migrated to AgentSnapshot.to_llm_peer_view in the Stage 2 peer-view
        sweep. The data shape here is conversation-scoped (`participant.role`
        is the participant's role IN THIS CONVERSATION — moderator, guest,
        speaker — not the agent's persona), and participants are stored as
        opaque dicts without a guaranteed `agent_id` field to look up. A
        proper migration would need:
            (a) a typed Participant schema that includes the agent_id when
                the participant IS an agent, plus the conversation-scoped role
            (b) an agent loader keyed by that id
            (c) a renderer that combines `AgentSnapshot.to_llm_peer_view(
                verbosity="minimal")` with the role suffix
        Tracked as a follow-up after the export and API-shape migrations land.
        """
        if not context_data.participants or context_data.conversation_type == "user-agent":
            return ""

        parts = ["### Participants"]

        if context_data.conversation_type == "agent-agent":
            parts.append("This is an agent-to-agent conversation. Participants:")
        elif context_data.conversation_type in {"supervised-group", "network-group", "mixed-group"}:
            parts.append("This is a multi-agent conversation. Participants:")
        elif context_data.conversation_type == "journal":
            parts.append("This is an agent journal. Participants:")
        else:
            parts.append("Participants:")

        for participant in context_data.participants[:5]:  # Limit to 5
            name = participant.get("name", "Unknown")
            role = participant.get("role", "participant")
            parts.append(f"- {name} ({role})")

        if len(context_data.participants) > 5:
            parts.append(f"- ... and {len(context_data.participants) - 5} more")

        return "\n".join(parts)
    
    @classmethod
    def _build_origin_description(cls, context_data: ConversationContextData) -> str:
        """Build description of how the conversation was initiated."""
        origin = context_data.origin
        
        if origin == ConversationOrigin.AGENT_INITIATED:
            if context_data.initiated_by_agent_name:
                return f"### Origin\nThis conversation was initiated by {context_data.initiated_by_agent_name}."
            return "### Origin\nThis conversation was initiated by another agent."
        
        elif origin == ConversationOrigin.TASK_TRIGGERED:
            return "### Origin\nThis conversation was automatically started due to a task requiring attention."
        
        elif origin == ConversationOrigin.WORKFLOW_TRIGGERED:
            return "### Origin\nThis conversation was triggered by an automated workflow."
        
        elif origin == ConversationOrigin.SCHEDULED:
            return "### Origin\nThis is a scheduled conversation."
        
        elif origin == ConversationOrigin.ESCALATION:
            return "### Origin\nThis conversation was escalated from another agent or process."
        
        elif origin == ConversationOrigin.SYSTEM_EVENT:
            return "### Origin\nThis conversation was triggered by a system event."
        
        return ""


def extract_context_from_metadata(
    conversation_metadata: Optional[Dict[str, Any]]
) -> Optional[ConversationContextData]:
    """
    Extract conversation context from conversation metadata.
    
    Args:
        conversation_metadata: The conversation's metadata dict
        
    Returns:
        ConversationContextData if context is present, None otherwise
    """
    if not conversation_metadata:
        return None
    
    context_dict = conversation_metadata.get("conversation_context")
    if not context_dict:
        # Try legacy format (flat metadata)
        if "source" in conversation_metadata:
            context_dict = conversation_metadata
        else:
            return None
    
    try:
        return ConversationContextData.from_dict(context_dict)
    except Exception as e:
        logger.warning(f"Failed to extract conversation context: {e}")
        return None


def build_context_for_prompt(
    conversation_metadata: Optional[Dict[str, Any]],
    max_length: int = 500,
    db: Optional["Session"] = None,
    ecosystem_id: Optional[int] = None,
) -> str:
    """
    Convenience function to build context prompt from metadata.

    Args:
        conversation_metadata: The conversation's metadata dict
        max_length: Maximum length for the context section
        db: Optional database session for fetching active alerts
        ecosystem_id: Optional ecosystem ID for scoping alerts

    Returns:
        Formatted context string, or empty string if no context
    """
    # Fetch alert context if db session is available (always attempt, regardless of metadata)
    alert_context = None
    if db is not None:
        try:
            from modules.services.alert_context_service import AlertContextService
            alert_service = AlertContextService(db)
            alert_context = alert_service.get_alert_context_for_agent(
                ecosystem_id=ecosystem_id,
                min_severity="warning",
                max_alerts=5,
            )
        except Exception as e:
            logger.warning(f"Failed to fetch alert context: {e}")

    context_data = extract_context_from_metadata(conversation_metadata)

    # If no conversation context but we have alerts, return just the alerts
    if not context_data:
        return alert_context or ""

    # Bug-report intake needs more room for structured triage instructions
    # and captured fields. The section is intentionally opinionated — it
    # acts as the intake agent's operational runbook, so budget is raised
    # to ~1800 chars only for this mode. Other modes keep the default cap.
    effective_max_length = max_length
    try:
        if (
            isinstance(context_data.extra, dict)
            and context_data.extra.get("mode") == "bug_report"
            and max_length < 1800
        ):
            effective_max_length = 1800
    except Exception:
        pass

    return ConversationContextBuilder.build_context_prompt(
        context_data,
        max_length=effective_max_length,
        alert_context=alert_context,
    )



