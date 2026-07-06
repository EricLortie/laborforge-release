#!/usr/bin/env python3
"""
Read-only audit of local agential persona/message pipeline health.

Run inside the API container so imports and DB configuration match runtime:

  docker exec laborforge-dev-api-1 python scripts/audit/agential_persona_pipeline_audit.py
  docker exec laborforge-dev-api-1 python scripts/audit/agential_persona_pipeline_audit.py --json

The report is intentionally mechanical. It does not score creative quality; it
flags defects that indicate persona setup and persisted output are misaligned.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.conversations.persona_audit import (  # noqa: E402
    MessageContentClass,
    classify_message_content,
    detect_speaker_label_mismatch,
    strict_persona_violation,
)
from modules.database import SessionLocal  # noqa: E402
from modules.models import Agent, Conversation, Ecosystem, Message  # noqa: E402


@dataclass
class Issue:
    category: str
    severity: str
    agent_id: Optional[int]
    agent_name: Optional[str]
    conversation_id: Optional[int]
    message_id: Optional[int]
    detail: str
    preview: str = ""


@dataclass
class AgentAudit:
    agent_id: int
    name: str
    slug: str
    ecosystem: Optional[str]
    enabled: bool
    is_platform_agent: bool
    missing_persona: bool
    missing_instructions: bool
    assistant_messages: int = 0
    classes: dict[str, int] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)


def _preview(value: Optional[str], limit: int = 220) -> str:
    if not value:
        return ""
    text = " ".join(str(value).split())
    return text[:limit] + ("..." if len(text) > limit else "")


def _message_agent(message: Message, conversation: Conversation, agent_by_id: dict[int, Agent]) -> Optional[Agent]:
    agent_id = message.source_agent_id
    if not agent_id and message.sender == "agent":
        agent_id = message.sender_id
    return agent_by_id.get(agent_id) if agent_id else None


def _append_issue(
    issues: list[Issue],
    agent_audit: Optional[AgentAudit],
    *,
    category: str,
    severity: str,
    detail: str,
    agent: Optional[Agent],
    conversation: Optional[Conversation],
    message: Optional[Message],
) -> None:
    issue = Issue(
        category=category,
        severity=severity,
        agent_id=agent.id if agent else None,
        agent_name=agent.name if agent else None,
        conversation_id=conversation.id if conversation else None,
        message_id=message.id if message else None,
        detail=detail,
        preview=_preview(message.content) if message else "",
    )
    issues.append(issue)
    if agent_audit:
        agent_audit.issues.append(issue)


def build_payload(limit_samples: int = 25) -> dict[str, Any]:
    db = SessionLocal()
    try:
        agents = db.query(Agent, Ecosystem).outerjoin(Ecosystem, Ecosystem.id == Agent.ecosystem_id).all()
        agent_by_id = {agent.id: agent for agent, _ in agents}
        agent_audits: dict[int, AgentAudit] = {
            agent.id: AgentAudit(
                agent_id=agent.id,
                name=agent.name,
                slug=agent.slug,
                ecosystem=ecosystem.name if ecosystem else None,
                enabled=bool(agent.enabled),
                is_platform_agent=bool(agent.is_platform_agent),
                missing_persona=not bool(agent.persona),
                missing_instructions=not bool(agent.instructions),
            )
            for agent, ecosystem in agents
        }

        issues: list[Issue] = []
        class_counts: Counter[str] = Counter()
        conversation_type_counts: Counter[str] = Counter()
        assistant_by_type: Counter[str] = Counter()

        messages = (
            db.query(Message, Conversation)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .order_by(Message.id)
            .all()
        )

        for message, conversation in messages:
            conversation_type = conversation.conversation_type or "unknown"
            conversation_type_counts[conversation_type] += 1

            if message.role != "assistant":
                continue

            assistant_by_type[conversation_type] += 1
            agent = _message_agent(message, conversation, agent_by_id)
            agent_audit = agent_audits.get(agent.id) if agent else None
            content_class = classify_message_content(message.content)
            class_counts[content_class] += 1

            if agent_audit:
                agent_audit.assistant_messages += 1
                agent_audit.classes[content_class] = agent_audit.classes.get(content_class, 0) + 1

            if content_class == MessageContentClass.THINKING_LEAK:
                _append_issue(
                    issues,
                    agent_audit,
                    category="thinking_leak",
                    severity="critical",
                    detail="Raw model thinking blocks persisted as assistant content",
                    agent=agent,
                    conversation=conversation,
                    message=message,
                )
            elif content_class == MessageContentClass.PROVIDER_FAILURE:
                _append_issue(
                    issues,
                    agent_audit,
                    category="provider_failure_blob",
                    severity="warning",
                    detail="Provider failure blob persisted as assistant content",
                    agent=agent,
                    conversation=conversation,
                    message=message,
                )
            elif content_class == MessageContentClass.RUNTIME_ERROR_BLOB:
                _append_issue(
                    issues,
                    agent_audit,
                    category="runtime_error_blob",
                    severity="warning",
                    detail="Runtime error blob persisted as assistant content",
                    agent=agent,
                    conversation=conversation,
                    message=message,
                )
            elif content_class == MessageContentClass.TOOL_SUMMARY_ONLY:
                _append_issue(
                    issues,
                    agent_audit,
                    category="tool_summary_only",
                    severity="info",
                    detail="Only synthesized tool-use summary was persisted",
                    agent=agent,
                    conversation=conversation,
                    message=message,
                )
            elif content_class == MessageContentClass.NO_RESPONSE_PLACEHOLDER:
                _append_issue(
                    issues,
                    agent_audit,
                    category="no_response_placeholder",
                    severity="warning",
                    detail="No-response placeholder persisted",
                    agent=agent,
                    conversation=conversation,
                    message=message,
                )

            if message.sender == "agent" and not message.source_agent_id:
                _append_issue(
                    issues,
                    agent_audit,
                    category="missing_agent_attribution",
                    severity="warning",
                    detail="Agent message missing source_agent_id",
                    agent=agent,
                    conversation=conversation,
                    message=message,
                )

            persona_violation = strict_persona_violation(agent, message.content)
            if persona_violation:
                _append_issue(
                    issues,
                    agent_audit,
                    category="strict_persona_violation",
                    severity="critical",
                    detail=persona_violation,
                    agent=agent,
                    conversation=conversation,
                    message=message,
                )

            label_mismatch = detect_speaker_label_mismatch(agent, message.content)
            if label_mismatch:
                _append_issue(
                    issues,
                    agent_audit,
                    category="speaker_label_mismatch",
                    severity="warning",
                    detail=f"Leading label '{label_mismatch.observed}' disagrees with attribution '{label_mismatch.expected}'",
                    agent=agent,
                    conversation=conversation,
                    message=message,
                )

        for agent_id, audit in agent_audits.items():
            if audit.enabled and audit.missing_persona:
                issues.append(Issue(
                    category="missing_agent_persona",
                    severity="warning",
                    agent_id=agent_id,
                    agent_name=audit.name,
                    conversation_id=None,
                    message_id=None,
                    detail="Enabled agent has no persona",
                ))
            if audit.enabled and audit.missing_instructions:
                issues.append(Issue(
                    category="missing_agent_instructions",
                    severity="warning",
                    agent_id=agent_id,
                    agent_name=audit.name,
                    conversation_id=None,
                    message_id=None,
                    detail="Enabled agent has no instructions",
                ))
            if not audit.enabled and audit.assistant_messages:
                issues.append(Issue(
                    category="disabled_agent_activity",
                    severity="info",
                    agent_id=agent_id,
                    agent_name=audit.name,
                    conversation_id=None,
                    message_id=None,
                    detail=f"Disabled agent has {audit.assistant_messages} assistant messages in local history",
                ))

        issue_counts = Counter(issue.category for issue in issues)
        severity_counts = Counter(issue.severity for issue in issues)
        top_agents = sorted(
            agent_audits.values(),
            key=lambda audit: (len(audit.issues), audit.assistant_messages),
            reverse=True,
        )

        return {
            "totals": {
                "agents": len(agent_audits),
                "conversations": db.query(Conversation).count(),
                "messages": len(messages),
                "assistant_messages": sum(class_counts.values()),
                "issues": len(issues),
            },
            "conversation_type_counts": dict(conversation_type_counts),
            "assistant_by_conversation_type": dict(assistant_by_type),
            "message_class_counts": dict(class_counts),
            "issue_counts": dict(issue_counts),
            "severity_counts": dict(severity_counts),
            "agents_with_setup_gaps": [
                asdict(audit)
                for audit in agent_audits.values()
                if audit.missing_persona or audit.missing_instructions
            ],
            "top_agents_by_issues": [
                {
                    "agent_id": audit.agent_id,
                    "name": audit.name,
                    "slug": audit.slug,
                    "ecosystem": audit.ecosystem,
                    "enabled": audit.enabled,
                    "assistant_messages": audit.assistant_messages,
                    "classes": audit.classes,
                    "issue_count": len(audit.issues),
                    "issue_categories": dict(Counter(issue.category for issue in audit.issues)),
                }
                for audit in top_agents[:limit_samples]
                if audit.issues
            ],
            "issues": [asdict(issue) for issue in issues[:limit_samples]],
        }
    finally:
        db.close()


def print_markdown(payload: dict[str, Any]) -> None:
    print("# Agential Persona Pipeline Audit")
    print("")
    print("## Totals")
    for key, value in payload["totals"].items():
        print(f"- **{key}:** {value}")

    print("")
    print("## Message Classes")
    for key, value in sorted(payload["message_class_counts"].items(), key=lambda item: (-item[1], item[0])):
        print(f"- **{key}:** {value}")

    print("")
    print("## Issues")
    for key, value in sorted(payload["issue_counts"].items(), key=lambda item: (-item[1], item[0])):
        print(f"- **{key}:** {value}")

    print("")
    print("## Top Agents by Issues")
    for agent in payload["top_agents_by_issues"]:
        categories = ", ".join(f"{k}: {v}" for k, v in sorted(agent["issue_categories"].items()))
        print(
            f"- **{agent['name']}** (`{agent['slug']}`): "
            f"{agent['issue_count']} issue(s), {agent['assistant_messages']} assistant message(s). {categories}"
        )

    print("")
    print("## Sample Issues")
    for issue in payload["issues"]:
        location = []
        if issue.get("conversation_id"):
            location.append(f"conversation {issue['conversation_id']}")
        if issue.get("message_id"):
            location.append(f"message {issue['message_id']}")
        loc = ", ".join(location) or "agent setup"
        print(f"- **{issue['severity']} / {issue['category']}** ({loc}, {issue.get('agent_name') or 'unknown'}): {issue['detail']}")
        if issue.get("preview"):
            print(f"  - Preview: {issue['preview']}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    parser.add_argument("--limit-samples", type=int, default=25, help="Maximum issue/agent samples to include")
    args = parser.parse_args()

    payload = build_payload(limit_samples=args.limit_samples)
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print_markdown(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
