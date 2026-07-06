#!/usr/bin/env python3
"""Read-only deep dive for persisted speaker-label attribution mismatches."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.database import SessionLocal  # noqa: E402
from modules.models import Agent, Conversation, Message  # noqa: E402

LEADING_SPEAKER_RE = re.compile(r"^\s*\[(?P<label>[^\]\n]{1,140})\]\s*:")


def _normalize_label(value: str) -> str:
    value = value.lower()
    value = re.sub(r"\([^)]*\)", "", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def _message_agent(message: Message, conversation: Conversation, agents: dict[int, Agent]) -> Optional[Agent]:
    agent_id = message.source_agent_id
    if not agent_id and message.sender == "agent":
        agent_id = message.sender_id
    return agents.get(agent_id) if agent_id else None


def _extract_label(content: Optional[str]) -> Optional[str]:
    if not content:
        return None
    match = LEADING_SPEAKER_RE.match(str(content))
    return match.group("label").strip() if match else None


def _is_mismatch(label: str, agent: Agent) -> bool:
    observed = _normalize_label(label)
    expected_name = _normalize_label(agent.name or "")
    expected_slug = _normalize_label(agent.slug or "")
    if not observed:
        return False
    if expected_name and (observed in expected_name or expected_name in observed):
        return False
    if expected_slug and (observed in expected_slug or expected_slug in observed):
        return False
    return True


def build_payload(limit_samples: int = 50) -> dict[str, Any]:
    db = SessionLocal()
    try:
        agents = {agent.id: agent for agent in db.query(Agent).all()}
        rows = (
            db.query(Message, Conversation)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .filter(Message.role == "assistant")
            .order_by(Message.id)
            .all()
        )

        mismatches: list[dict[str, Any]] = []
        by_conversation: dict[int, Counter[str]] = defaultdict(Counter)
        by_agent: Counter[str] = Counter()
        by_observed: Counter[str] = Counter()
        by_pair: Counter[str] = Counter()
        by_type: Counter[str] = Counter()
        by_workflow: Counter[str] = Counter()

        for message, conversation in rows:
            label = _extract_label(message.content)
            if not label:
                continue

            agent = _message_agent(message, conversation, agents)
            if not agent or not _is_mismatch(label, agent):
                continue

            metadata = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
            workflow_id = getattr(conversation, "workflow_id", None)
            pair = f"{label} -> {agent.name}"
            conv_type = conversation.conversation_type or "unknown"

            by_conversation[conversation.id]["count"] += 1
            by_conversation[conversation.id][f"label:{label}"] += 1
            by_conversation[conversation.id][f"agent:{agent.name}"] += 1
            by_agent[agent.name] += 1
            by_observed[label] += 1
            by_pair[pair] += 1
            by_type[conv_type] += 1
            by_workflow[str(workflow_id or "none")] += 1

            mismatches.append({
                "message_id": message.id,
                "conversation_id": conversation.id,
                "conversation_type": conv_type,
                "conversation_title": conversation.title,
                "workflow_id": workflow_id,
                "conversation_agent_id": conversation.agent_id,
                "stored_agent_id": agent.id,
                "stored_agent_name": agent.name,
                "source_agent_id": message.source_agent_id,
                "sender_id": message.sender_id,
                "observed_label": label,
                "pair": pair,
                "created_at": message.created_at.isoformat() if message.created_at else None,
                "conversation_metadata_keys": sorted(metadata.keys()),
                "content_preview": " ".join((message.content or "").split())[:300],
            })

        top_conversations = []
        for conversation_id, counts in by_conversation.items():
            top_conversations.append({
                "conversation_id": conversation_id,
                "count": counts["count"],
                "top_labels": {
                    key.replace("label:", "", 1): value
                    for key, value in counts.items()
                    if key.startswith("label:")
                },
                "top_stored_agents": {
                    key.replace("agent:", "", 1): value
                    for key, value in counts.items()
                    if key.startswith("agent:")
                },
            })

        top_conversations.sort(key=lambda item: item["count"], reverse=True)

        return {
            "total_mismatches": len(mismatches),
            "by_type": dict(by_type.most_common()),
            "by_workflow": dict(by_workflow.most_common()),
            "by_stored_agent": dict(by_agent.most_common(20)),
            "by_observed_label": dict(by_observed.most_common(20)),
            "by_pair": dict(by_pair.most_common(30)),
            "top_conversations": top_conversations[:20],
            "samples": mismatches[:limit_samples],
        }
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--limit-samples", type=int, default=50)
    args = parser.parse_args()

    payload = build_payload(args.limit_samples)
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print("# Speaker Label Mismatch Deep Dive\n")
    print(f"Total mismatches: {payload['total_mismatches']}\n")
    for section in ("by_type", "by_workflow", "by_stored_agent", "by_observed_label", "by_pair"):
        print(f"## {section}")
        for key, count in payload[section].items():
            print(f"- {key}: {count}")
        print("")
    print("## Top Conversations")
    for item in payload["top_conversations"]:
        print(f"- conversation {item['conversation_id']}: {item['count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
