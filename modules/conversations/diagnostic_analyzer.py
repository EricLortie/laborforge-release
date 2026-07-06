"""
Conversation Diagnostic Analyzer

Analyzes conversations to detect issues and anomalies.
Used by the diagnostic export endpoint to surface high-signal problems.

Design principles:
- Focus on actionable issues, not noise
- Aggregate patterns across conversations
- Provide severity levels for triage
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from modules.conversations.persona_audit import (
    MessageContentClass,
    classify_message_content,
    detect_speaker_label_mismatch,
    strict_persona_violation,
)

logger = logging.getLogger(__name__)


# =============================================================================
# ISSUE DEFINITIONS
# =============================================================================

@dataclass
class DiagnosticIssue:
    """A single diagnostic issue detected in a conversation."""
    severity: str  # "critical", "warning", "info"
    category: str  # "tool_loop", "validation_error", "no_text_output", etc.
    message: str
    details: Dict[str, Any] = field(default_factory=dict)
    count: int = 1


@dataclass
class ConversationDiagnostics:
    """Diagnostic results for a single conversation."""
    conversation_id: int
    agent_id: Optional[int]
    agent_name: Optional[str]
    conversation_type: str
    title: str
    created_at: Optional[datetime]
    message_count: int
    issues: List[DiagnosticIssue] = field(default_factory=list)

    # Computed metrics
    tool_call_count: int = 0
    unique_tools_used: Set[str] = field(default_factory=set)
    tool_error_count: int = 0
    total_latency_ms: int = 0
    total_tokens: int = 0
    turns_with_tools_only: int = 0

    @property
    def has_issues(self) -> bool:
        return len(self.issues) > 0

    @property
    def max_severity(self) -> str:
        if not self.issues:
            return "none"
        severities = {"critical": 3, "warning": 2, "info": 1, "none": 0}
        max_sev = max(severities.get(i.severity, 0) for i in self.issues)
        return {3: "critical", 2: "warning", 1: "info", 0: "none"}[max_sev]


@dataclass
class DiagnosticSummary:
    """Aggregate diagnostic summary across multiple conversations."""
    total_conversations: int = 0
    conversations_with_issues: int = 0

    # Issue counts by severity
    critical_count: int = 0
    warning_count: int = 0
    info_count: int = 0

    # Issue counts by category
    issues_by_category: Dict[str, int] = field(default_factory=lambda: defaultdict(int))

    # Affected agents
    issues_by_agent: Dict[str, Dict[str, int]] = field(default_factory=lambda: defaultdict(lambda: defaultdict(int)))

    # Top problematic patterns
    top_repeated_tools: List[Tuple[str, int]] = field(default_factory=list)

    # Time range
    earliest_conversation: Optional[datetime] = None
    latest_conversation: Optional[datetime] = None


# =============================================================================
# ANALYZER
# =============================================================================

class ConversationDiagnosticAnalyzer:
    """
    Analyzes conversations for diagnostic issues.

    Detection rules:
    1. Tool loops: Same tool called 5+ times in last 15 calls
    2. No text output: Agent response has tool_calls but empty/synthesized content
    3. Validation errors: Messages with error patterns (tool_call_id, validation)
    4. High latency: Response time > 30 seconds
    5. Tool failures: Tool calls with error status
    6. Provider errors: Auth, rate limit, timeout patterns in logs
    7. Persona/message hygiene: thinking leaks, strict persona violations,
       user-visible provider/runtime blobs, and attribution mismatches
    """

    # Thresholds (configurable)
    TOOL_LOOP_THRESHOLD = 5  # Same tool called N+ times
    TOOL_LOOP_WINDOW = 15  # In last N calls
    HIGH_LATENCY_MS = 30000  # 30 seconds
    PROBLEMATIC_TOOLS = {"search_available_tools", "list_available_workflows", "list_available_tools"}

    def __init__(self, db):
        self.db = db

    def analyze_conversation(
        self,
        conversation,
        messages: List[Any],
        mcp_logs: List[Dict[str, Any]] = None,
        diagnostic_logs: List[Dict[str, Any]] = None,
    ) -> ConversationDiagnostics:
        """
        Analyze a single conversation for diagnostic issues.

        Args:
            conversation: Conversation ORM object
            messages: List of Message ORM objects
            mcp_logs: Optional MCP tool call logs
            diagnostic_logs: Optional diagnostic log entries

        Returns:
            ConversationDiagnostics with detected issues
        """
        from modules.models import Agent

        # Get agent info
        agent = self.db.query(Agent).filter(Agent.id == conversation.agent_id).first()

        diag = ConversationDiagnostics(
            conversation_id=conversation.id,
            agent_id=conversation.agent_id,
            agent_name=agent.name if agent else None,
            conversation_type=conversation.conversation_type or "unknown",
            title=conversation.title or f"Conversation {conversation.id}",
            created_at=conversation.created_at,
            message_count=len(messages),
        )

        # Analyze messages
        self._analyze_messages(diag, messages)

        # Analyze MCP logs
        if mcp_logs:
            self._analyze_mcp_logs(diag, mcp_logs)

        # Analyze diagnostic logs
        if diagnostic_logs:
            self._analyze_diagnostic_logs(diag, diagnostic_logs)

        # Check for empty conversation
        if len(messages) == 0:
            diag.issues.append(DiagnosticIssue(
                severity="warning",
                category="empty_conversation",
                message="Conversation has no persisted messages",
            ))

        return diag

    def _analyze_messages(self, diag: ConversationDiagnostics, messages: List[Any]):
        """Analyze message-level issues."""
        tool_call_sequence: List[str] = []
        agent_cache: Dict[int, Any] = {}

        for msg in messages:
            role = getattr(msg, "role", None)
            content = getattr(msg, "content", "") or ""
            tool_calls = getattr(msg, "tool_calls", None) or []
            tool_usage = getattr(msg, "tool_usage_details", None) or []
            response_time = getattr(msg, "response_time_ms", None)
            tokens = getattr(msg, "tokens_used", None) or 0
            metadata = getattr(msg, "message_metadata", None) or {}

            # Track totals
            diag.total_tokens += tokens
            if response_time:
                diag.total_latency_ms += response_time

            # Only analyze assistant messages
            if role != "assistant":
                continue

            message_agent = self._resolve_message_agent(msg, agent_cache)

            # Check for mechanical content defects that should not be presented
            # as normal persona-authored speech.
            content_class = classify_message_content(content)
            if content_class == MessageContentClass.THINKING_LEAK:
                diag.issues.append(DiagnosticIssue(
                    severity="critical",
                    category="thinking_leak",
                    message="Assistant content appears to contain raw model thinking blocks",
                    details={
                        "message_id": getattr(msg, "id", None),
                        "agent_id": getattr(message_agent, "id", None),
                        "agent_name": getattr(message_agent, "name", None),
                        "content_preview": content[:300],
                    },
                ))
            elif content_class == MessageContentClass.PROVIDER_FAILURE:
                diag.issues.append(DiagnosticIssue(
                    severity="warning",
                    category="provider_failure_blob",
                    message="Provider failure blob was persisted as assistant content",
                    details={
                        "message_id": getattr(msg, "id", None),
                        "agent_id": getattr(message_agent, "id", None),
                        "agent_name": getattr(message_agent, "name", None),
                        "content_preview": content[:300],
                    },
                ))
            elif content_class == MessageContentClass.RUNTIME_ERROR_BLOB:
                diag.issues.append(DiagnosticIssue(
                    severity="warning",
                    category="runtime_error_blob",
                    message="Runtime error blob was persisted as assistant content",
                    details={
                        "message_id": getattr(msg, "id", None),
                        "agent_id": getattr(message_agent, "id", None),
                        "agent_name": getattr(message_agent, "name", None),
                        "content_preview": content[:300],
                    },
                ))
            elif content_class == MessageContentClass.TOOL_SUMMARY_ONLY:
                diag.issues.append(DiagnosticIssue(
                    severity="info",
                    category="tool_summary_only",
                    message="Assistant content is only a synthesized tool summary",
                    details={
                        "message_id": getattr(msg, "id", None),
                        "agent_id": getattr(message_agent, "id", None),
                        "agent_name": getattr(message_agent, "name", None),
                        "content_preview": content[:300],
                    },
                ))
            elif content_class == MessageContentClass.NO_RESPONSE_PLACEHOLDER:
                diag.issues.append(DiagnosticIssue(
                    severity="warning",
                    category="no_response_placeholder",
                    message="Assistant content is a no-response placeholder",
                    details={
                        "message_id": getattr(msg, "id", None),
                        "agent_id": getattr(message_agent, "id", None),
                        "agent_name": getattr(message_agent, "name", None),
                    },
                ))

            if getattr(msg, "sender", None) == "agent" and not getattr(msg, "source_agent_id", None):
                diag.issues.append(DiagnosticIssue(
                    severity="warning",
                    category="missing_agent_attribution",
                    message="Agent assistant message is missing source_agent_id",
                    details={"message_id": getattr(msg, "id", None)},
                ))

            persona_violation = strict_persona_violation(message_agent, content)
            if persona_violation:
                diag.issues.append(DiagnosticIssue(
                    severity="critical",
                    category="strict_persona_violation",
                    message=persona_violation,
                    details={
                        "message_id": getattr(msg, "id", None),
                        "agent_id": getattr(message_agent, "id", None),
                        "agent_name": getattr(message_agent, "name", None),
                        "content_preview": content[:300],
                    },
                ))

            label_mismatch = detect_speaker_label_mismatch(message_agent, content)
            if label_mismatch:
                diag.issues.append(DiagnosticIssue(
                    severity="warning",
                    category="speaker_label_mismatch",
                    message="Leading speaker label disagrees with stored agent attribution",
                    details={
                        "message_id": getattr(msg, "id", None),
                        "expected": label_mismatch.expected,
                        "observed": label_mismatch.observed,
                        "content_preview": content[:300],
                    },
                ))

            # Track tool calls
            if tool_calls:
                for tc in tool_calls:
                    tool_name = self._extract_tool_name(tc)
                    if tool_name:
                        tool_call_sequence.append(tool_name)
                        diag.tool_call_count += 1
                        diag.unique_tools_used.add(tool_name)

            # Check for tool-only response (no meaningful text)
            if tool_calls and self._is_synthesized_or_empty(content, metadata):
                diag.turns_with_tools_only += 1

            # Check for high latency
            if response_time and response_time > self.HIGH_LATENCY_MS:
                diag.issues.append(DiagnosticIssue(
                    severity="info",
                    category="high_latency",
                    message=f"Response took {response_time/1000:.1f}s",
                    details={"latency_ms": response_time},
                ))

            # Check for validation errors in content
            if "validation error" in content.lower() and "tool_call_id" in content.lower():
                diag.issues.append(DiagnosticIssue(
                    severity="critical",
                    category="tool_call_id_missing",
                    message="ToolMessage validation error: tool_call_id was None",
                    details={"content_preview": content[:200]},
                ))

            # Check for error patterns
            if content.startswith("[ERROR]"):
                diag.issues.append(DiagnosticIssue(
                    severity="warning",
                    category="execution_error",
                    message="Agent execution error",
                    details={"content_preview": content[:300]},
                ))

            # Track tool failures from usage details
            if tool_usage:
                for detail in tool_usage:
                    if isinstance(detail, dict):
                        status = detail.get("status", "").lower()
                        if status in ("failed", "error"):
                            diag.tool_error_count += 1

        # Detect tool loops
        self._detect_tool_loops(diag, tool_call_sequence)

        # Detect tool-only pattern (multiple turns with no text)
        if diag.turns_with_tools_only >= 1 and diag.message_count > 0:
            diag.issues.append(DiagnosticIssue(
                severity="warning",
                category="no_text_output",
                message=f"{diag.turns_with_tools_only} turn(s) executed tools but produced no text summary",
                details={
                    "turns_with_tools_only": diag.turns_with_tools_only,
                    "total_tool_calls": diag.tool_call_count,
                },
            ))

    def _resolve_message_agent(self, msg: Any, cache: Dict[int, Any]) -> Optional[Any]:
        """Resolve the actual speaker agent for a message when attribution is present."""
        agent_id = getattr(msg, "source_agent_id", None)
        if not agent_id and getattr(msg, "sender", None) == "agent":
            agent_id = getattr(msg, "sender_id", None)
        if not agent_id:
            return None
        if agent_id in cache:
            return cache[agent_id]

        try:
            from modules.models import Agent

            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        except Exception as e:
            logger.debug("Unable to resolve message agent %s: %s", agent_id, e)
            agent = None

        cache[agent_id] = agent
        return agent

    def _detect_tool_loops(self, diag: ConversationDiagnostics, tool_sequence: List[str]):
        """Detect repetitive tool calling patterns."""
        if len(tool_sequence) < self.TOOL_LOOP_THRESHOLD:
            return

        # Check last N tools for repetition
        window = tool_sequence[-self.TOOL_LOOP_WINDOW:] if len(tool_sequence) > self.TOOL_LOOP_WINDOW else tool_sequence
        tool_counts = Counter(window)

        for tool_name, count in tool_counts.most_common(3):
            if count >= self.TOOL_LOOP_THRESHOLD:
                # Higher severity for known problematic tools
                is_discovery_tool = tool_name in self.PROBLEMATIC_TOOLS
                severity = "warning" if is_discovery_tool else "info"

                diag.issues.append(DiagnosticIssue(
                    severity=severity,
                    category="tool_loop",
                    message=f"Tool '{tool_name}' called {count} times" +
                            (" (discovery loop)" if is_discovery_tool else ""),
                    details={
                        "tool_name": tool_name,
                        "call_count": count,
                        "window_size": len(window),
                        "is_discovery_tool": is_discovery_tool,
                    },
                ))

    def _analyze_mcp_logs(self, diag: ConversationDiagnostics, mcp_logs: List[Dict[str, Any]]):
        """Analyze MCP tool call logs for issues."""
        for log in mcp_logs:
            if not log.get("success", True):
                diag.tool_error_count += 1
                error_msg = log.get("error_message", "Unknown error")
                diag.issues.append(DiagnosticIssue(
                    severity="warning",
                    category="tool_failure",
                    message=f"Tool '{log.get('tool_name', 'unknown')}' failed: {error_msg[:100]}",
                    details={
                        "tool_name": log.get("tool_name"),
                        "error": error_msg,
                        "mcp_definition": log.get("mcp_definition"),
                    },
                ))

    def _analyze_diagnostic_logs(self, diag: ConversationDiagnostics, logs: List[Dict[str, Any]]):
        """Analyze diagnostic log entries for issues."""
        for log in logs:
            error_type = log.get("error_type", "")
            message = log.get("message", "")

            # Provider errors
            if error_type in ("rate_limited", "auth", "timeout"):
                diag.issues.append(DiagnosticIssue(
                    severity="critical" if error_type == "auth" else "warning",
                    category=f"provider_{error_type}",
                    message=f"Provider error: {error_type}",
                    details={
                        "error_type": error_type,
                        "provider": log.get("provider"),
                        "model": log.get("model"),
                    },
                ))

            # Tool surface mismatch
            if error_type == "tool_surface_mismatch":
                diag.issues.append(DiagnosticIssue(
                    severity="warning",
                    category="tool_surface_mismatch",
                    message="Tool called was not in agent's available tools",
                    details={"log_message": message[:200]},
                ))

    def _extract_tool_name(self, tool_call) -> Optional[str]:
        """Extract tool name from various tool_call formats."""
        if isinstance(tool_call, dict):
            name = tool_call.get("name") or tool_call.get("function", {}).get("name")
        else:
            name = getattr(tool_call, "name", None)

        # Strip MCP prefix for cleaner analysis
        if name and "__" in name:
            return name.split("__")[-1]
        return name

    def _is_synthesized_or_empty(self, content: str, metadata: dict) -> bool:
        """Check if content is synthesized/placeholder rather than real output."""
        if not content or not content.strip():
            return True

        # Check metadata for synthesis marker
        if metadata.get("content_synthesized"):
            return True

        # Check for synthesis patterns
        synthesis_patterns = [
            "didn't provide a summary",
            "ask for clarification",
            "[Tools used:",
            "[Tool execution completed]",
            "[Executed tool calls",
        ]
        return any(p in content for p in synthesis_patterns)

    def generate_summary(self, diagnostics: List[ConversationDiagnostics]) -> DiagnosticSummary:
        """Generate aggregate summary from multiple conversation diagnostics."""
        summary = DiagnosticSummary(total_conversations=len(diagnostics))

        all_tool_sequences: List[str] = []

        for diag in diagnostics:
            # Track time range
            if diag.created_at:
                if summary.earliest_conversation is None or diag.created_at < summary.earliest_conversation:
                    summary.earliest_conversation = diag.created_at
                if summary.latest_conversation is None or diag.created_at > summary.latest_conversation:
                    summary.latest_conversation = diag.created_at

            if diag.has_issues:
                summary.conversations_with_issues += 1

            for issue in diag.issues:
                # Count by severity
                if issue.severity == "critical":
                    summary.critical_count += 1
                elif issue.severity == "warning":
                    summary.warning_count += 1
                elif issue.severity == "info":
                    summary.info_count += 1

                # Count by category
                summary.issues_by_category[issue.category] += issue.count

                # Count by agent
                agent_key = diag.agent_name or f"Agent {diag.agent_id}"
                summary.issues_by_agent[agent_key][issue.category] += issue.count

                # Track tool loops for aggregate analysis
                if issue.category == "tool_loop":
                    tool_name = issue.details.get("tool_name", "unknown")
                    count = issue.details.get("call_count", 1)
                    all_tool_sequences.extend([tool_name] * count)

        # Compute top repeated tools
        if all_tool_sequences:
            summary.top_repeated_tools = Counter(all_tool_sequences).most_common(10)

        return summary


def format_diagnostic_report(
    summary: DiagnosticSummary,
    diagnostics: List[ConversationDiagnostics],
    include_healthy: bool = False,
) -> str:
    """
    Format diagnostic results as a readable markdown report.

    Args:
        summary: Aggregate summary
        diagnostics: Individual conversation diagnostics
        include_healthy: Whether to include conversations with no issues

    Returns:
        Markdown-formatted report
    """
    lines = []

    # Header
    lines.append("# Conversation Diagnostic Report")
    lines.append("")
    lines.append(f"**Generated:** {datetime.now(timezone.utc).isoformat()}Z")
    lines.append(f"**Conversations Analyzed:** {summary.total_conversations}")
    if summary.earliest_conversation and summary.latest_conversation:
        lines.append(f"**Date Range:** {summary.earliest_conversation.strftime('%Y-%m-%d %H:%M')} to {summary.latest_conversation.strftime('%Y-%m-%d %H:%M')} UTC")
    lines.append("")

    # Summary section
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- **Conversations with Issues:** {summary.conversations_with_issues} / {summary.total_conversations}")
    lines.append(f"- 🔴 **Critical:** {summary.critical_count}")
    lines.append(f"- 🟠 **Warning:** {summary.warning_count}")
    lines.append(f"- 🟡 **Info:** {summary.info_count}")
    lines.append("")

    # Issues by category
    if summary.issues_by_category:
        lines.append("## Issues by Category")
        lines.append("")
        sorted_categories = sorted(summary.issues_by_category.items(), key=lambda x: -x[1])
        for category, count in sorted_categories:
            lines.append(f"- **{category}:** {count}")
        lines.append("")

    # Top repeated tools
    if summary.top_repeated_tools:
        lines.append("## Top Repeated Tools (Loop Indicators)")
        lines.append("")
        for tool_name, count in summary.top_repeated_tools[:5]:
            lines.append(f"- `{tool_name}`: {count} calls")
        lines.append("")

    # Issues by agent
    if summary.issues_by_agent:
        lines.append("## Issues by Agent")
        lines.append("")
        # Sort by total issues
        agent_totals = [(agent, sum(cats.values())) for agent, cats in summary.issues_by_agent.items()]
        for agent, total in sorted(agent_totals, key=lambda x: -x[1])[:10]:
            cats = summary.issues_by_agent[agent]
            cat_str = ", ".join(f"{c}: {n}" for c, n in sorted(cats.items(), key=lambda x: -x[1]))
            lines.append(f"- **{agent}** ({total} issues): {cat_str}")
        lines.append("")

    # Conversation details (issues only by default)
    lines.append("## Conversation Details")
    lines.append("")

    # Filter to only conversations with issues
    issue_convs = [d for d in diagnostics if d.has_issues] if not include_healthy else diagnostics

    if not issue_convs:
        lines.append("*No issues detected in analyzed conversations.*")
    else:
        # Sort by severity then by issue count
        severity_order = {"critical": 0, "warning": 1, "info": 2, "none": 3}
        issue_convs.sort(key=lambda d: (severity_order.get(d.max_severity, 3), -len(d.issues)))

        for diag in issue_convs:
            severity_icon = {"critical": "🔴", "warning": "🟠", "info": "🟡", "none": "✅"}.get(diag.max_severity, "")
            lines.append(f"### {severity_icon} Conversation {diag.conversation_id}: {diag.title[:60]}")
            lines.append("")
            lines.append(f"- **Agent:** {diag.agent_name or 'Unknown'}")
            lines.append(f"- **Type:** {diag.conversation_type}")
            lines.append(f"- **Messages:** {diag.message_count}")
            lines.append(f"- **Tool Calls:** {diag.tool_call_count} ({len(diag.unique_tools_used)} unique)")
            if diag.tool_error_count:
                lines.append(f"- **Tool Errors:** {diag.tool_error_count}")
            lines.append("")

            if diag.issues:
                lines.append("**Issues:**")
                for issue in diag.issues:
                    icon = {"critical": "🔴", "warning": "🟠", "info": "🟡"}.get(issue.severity, "")
                    lines.append(f"- {icon} [{issue.category}] {issue.message}")
                lines.append("")

            lines.append("---")
            lines.append("")

    return "\n".join(lines)
