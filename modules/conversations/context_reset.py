"""
Context Reset Summarization

Purpose
- Prevent conversations from overrunning model context windows by periodically creating a
  running summary and sending only: pinned items + running summary + last N turns.
- Persist ALL raw messages in the database (no deletion).
- Provide UI-visible progress via SSE events and a stored summary Message.

Notes
- We intentionally do NOT reuse Summary(subject_type="conversation") because that is already
  used by the Summarizer agent's conversation analysis workflow and is unique by constraint.
  Instead we store context-reset summaries under subject_type="conversation_context".
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage, AIMessage
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.conversations.prompt_budget import PromptBudgetManager, TokenCounter
from modules.models import Agent, Conversation, Message, Summary

logger = logging.getLogger(__name__)


CONTEXT_RESET_SUMMARY_SUBJECT_TYPE = "conversation_context"


@dataclass
class ContextResetConfig:
    enabled: bool = True
    threshold_pct: float = 0.85
    tail_turns: int = 6
    # Maximum characters of transcript we feed into summarization in one shot
    max_transcript_chars: int = 50000


def _get_cfg_dict(db: Session, ecosystem_id: Optional[int]) -> Dict[str, Any]:
    try:
        from modules.cascading_config import CascadingConfigManager

        if ecosystem_id is None:
            return {}
        return CascadingConfigManager(db).get_all_settings_for_ecosystem(ecosystem_id) or {}
    except Exception:
        return {}


def load_context_reset_config(db: Session, ecosystem_id: Optional[int]) -> ContextResetConfig:
    cfg = _get_cfg_dict(db, ecosystem_id)
    agents_cfg = cfg.get("agents", {}) if isinstance(cfg, dict) else {}
    cr = agents_cfg.get("context_reset", {}) if isinstance(agents_cfg, dict) else {}

    enabled = bool(cr.get("enabled", True))
    if not enabled:
        # An ecosystem disabling context-reset is a recipe for unbounded
        # context loads. We still respect the override (escape hatch) but
        # surface it loudly so the choice is visible in logs and so an
        # accidental flip in a YAML doesn't silently disable a load-bearing
        # safety. The pre-flight LLM-call guards in
        # modules/providers/llm_guardrails.py remain in effect regardless.
        try:
            import logging as _ctx_logging
            _ctx_logging.getLogger(__name__).warning(
                "[CONTEXT_RESET] DISABLED for ecosystem %s — long conversations "
                "will load unbounded history into prompts. Pre-flight LLM "
                "guardrails are still in effect, but legitimate long-running "
                "agents may start hitting OversizedPromptError. Re-enable "
                "in cascading config under agents.context_reset.enabled.",
                ecosystem_id,
            )
        except Exception:
            pass
    try:
        threshold_pct = float(cr.get("threshold_pct", 0.85))
    except Exception:
        threshold_pct = 0.85
    if threshold_pct <= 0 or threshold_pct >= 0.99:
        threshold_pct = 0.85

    try:
        tail_turns = int(cr.get("tail_turns", 6))
    except Exception:
        tail_turns = 6
    if tail_turns <= 0:
        tail_turns = 6

    try:
        max_transcript_chars = int(cr.get("max_transcript_chars", 50000))
    except Exception:
        max_transcript_chars = 50000
    if max_transcript_chars <= 2000:
        max_transcript_chars = 50000

    return ContextResetConfig(
        enabled=enabled,
        threshold_pct=threshold_pct,
        tail_turns=tail_turns,
        max_transcript_chars=max_transcript_chars,
    )


def _ensure_context_reset_block(conversation: Conversation) -> Dict[str, Any]:
    if conversation.conversation_metadata is None or not isinstance(conversation.conversation_metadata, dict):
        conversation.conversation_metadata = {}
    meta = conversation.conversation_metadata
    block = meta.get("context_reset")
    if not isinstance(block, dict):
        block = {}
        meta["context_reset"] = block
    return block


def is_context_reset_in_progress(conversation: Conversation) -> bool:
    block = getattr(conversation, "conversation_metadata", None)
    if not isinstance(block, dict):
        return False
    cr = block.get("context_reset")
    if not isinstance(cr, dict):
        return False
    return bool(cr.get("in_progress", False))


def _estimate_history_tokens(
    messages: List[BaseMessage],
    token_counter: TokenCounter,
) -> int:
    # Conservative approximation: tokens for content + small overhead per message.
    total = 0
    for m in messages:
        try:
            content = getattr(m, "content", "") or ""
            total += int(token_counter.count_tokens(str(content)))
            total += 4
        except Exception:
            continue
    return int(total)


def _select_tail_by_turns(history: List[BaseMessage], tail_turns: int) -> List[BaseMessage]:
    """
    Select the last N user turns (HumanMessage count), keeping all messages from that boundary onward.

    This keeps tool messages associated with the tail if they are within the boundary.
    """
    if tail_turns <= 0 or not history:
        return history[-20:] if history else []

    human_seen = 0
    start_idx = 0
    for idx in range(len(history) - 1, -1, -1):
        if isinstance(history[idx], HumanMessage):
            human_seen += 1
            if human_seen >= tail_turns:
                start_idx = idx
                break
    return history[start_idx:]


def _load_running_summary(db: Session, conversation: Conversation) -> Optional[Summary]:
    try:
        return (
            db.query(Summary)
            .filter(
                Summary.subject_type == CONTEXT_RESET_SUMMARY_SUBJECT_TYPE,
                Summary.subject_id == int(conversation.id),
                Summary.ecosystem_id == int(conversation.ecosystem_id),
            )
            .first()
        )
    except Exception:
        return None


def build_running_summary_system_message(summary: Summary) -> SystemMessage:
    # Keep this compact; the Summary content itself should be the durable store.
    content = (
        "Conversation summary (for context management):\n\n"
        f"{(summary.summary or '').strip()}\n"
    ).strip()
    return SystemMessage(
        content=content,
        additional_kwargs={
            "context_reset_summary": True,
            "summary_id": summary.id,
            "summary_version": summary.version,
        },
    )


def apply_existing_context_reset(
    db: Session,
    conversation: Conversation,
    history: List[BaseMessage],
    cfg: ContextResetConfig,
) -> Tuple[List[BaseMessage], Optional[Summary]]:
    """
    If a running context-reset summary exists, reduce history to tail and prepend the summary SystemMessage.
    """
    summary = _load_running_summary(db, conversation)
    if summary is None:
        return history, None

    tail = _select_tail_by_turns(history, cfg.tail_turns)
    return [build_running_summary_system_message(summary)] + tail, summary


def _transcript_from_history(history: List[BaseMessage], max_chars: int) -> str:
    """
    Build a plain transcript for summarization, excluding tool messages and system messages.
    """
    parts: List[str] = []
    for m in history:
        if isinstance(m, HumanMessage):
            parts.append(f"User: {m.content}")
        elif isinstance(m, AIMessage):
            parts.append(f"Assistant: {m.content}")
        else:
            # Skip SystemMessage and ToolMessage
            continue
    transcript = "\n\n".join(parts).strip()
    if max_chars and len(transcript) > max_chars:
        transcript = transcript[-max_chars:]
    return transcript


def _parse_summary_payload(raw: str) -> Tuple[str, str, List[str]]:
    """
    Attempt to parse a JSON object with {title, summary, key_points}.
    Falls back to best-effort extraction if the model returns plain text.
    """
    if not raw:
        return ("Conversation summary", "", [])

    # Try JSON first (extract first JSON object block).
    try:
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            data = json.loads(m.group(0))
            title = str(data.get("title") or "Conversation summary").strip()[:255]
            summary = str(data.get("summary") or "").strip()
            key_points = data.get("key_points") or []
            if isinstance(key_points, list):
                key_points = [str(x).strip() for x in key_points if str(x).strip()]
            else:
                key_points = []
            return (title or "Conversation summary", summary, key_points[:10])
    except Exception:
        pass

    # Plain text fallback
    cleaned = raw.strip()
    title = "Conversation summary"
    summary = cleaned
    return (title, summary, [])


def _upsert_context_reset_summary(
    db: Session,
    conversation: Conversation,
    agent: Agent,
    title: str,
    summary_text: str,
    key_points: List[str],
) -> Summary:
    existing = _load_running_summary(db, conversation)
    if existing is None:
        s = Summary(
            ecosystem_id=int(conversation.ecosystem_id),
            subject_type=CONTEXT_RESET_SUMMARY_SUBJECT_TYPE,
            subject_id=int(conversation.id),
            title=title or "Conversation summary",
            summary=summary_text or "",
            key_points=key_points or [],
            sentiment="neutral",
            status="ongoing",
            category="context_reset",
            tags=["context_reset"],
            generated_by_agent_id=int(agent.id),
            generation_method="automatic",
            confidence=0.7,
            version=1,
            extended_data={
                "purpose": "context_window_management",
            },
        )
        db.add(s)
        db.flush()
        return s

    existing.title = title or existing.title or "Conversation summary"
    existing.summary = summary_text or existing.summary or ""
    existing.key_points = key_points or existing.key_points or []
    existing.generation_method = "automatic"
    existing.generated_by_agent_id = int(agent.id)
    existing.category = "context_reset"
    existing.tags = list({*(existing.tags or []), "context_reset"})
    existing.status = existing.status or "ongoing"
    existing.version = int(existing.version or 1) + 1
    existing.updated_at = datetime.now(timezone.utc)
    return existing


def _insert_visible_summary_message(
    db: Session,
    conversation: Conversation,
    summary: Summary,
) -> Message:
    content = (summary.summary or "").strip()
    msg = Message(
        conversation_id=int(conversation.id),
        sender="system",
        role="system",
        sender_type="system",
        content=content if content else "Conversation summary updated.",
        content_type="text",
        message_metadata={
            "context_reset_summary": True,
            "summary_subject_type": CONTEXT_RESET_SUMMARY_SUBJECT_TYPE,
            "summary_id": summary.id,
            "summary_version": summary.version,
        },
    )
    db.add(msg)
    db.flush()
    return msg


def should_trigger_context_reset(
    db: Session,
    conversation: Conversation,
    agent: Agent,
    history: List[BaseMessage],
    incoming_user_message: str,
    cfg: ContextResetConfig,
) -> Dict[str, Any]:
    """
    Return a decision payload with threshold math for observability.

    Important: ``PromptBudgetManager.total_budget`` is already an upper bound on composed
    prompt size for the model (roughly context_window minus completion reserve and tool
    schema overhead). Adding it *again* to ``history_tokens`` double-counted and made
    ``estimated_total`` exceed ``threshold_pct * context_window`` even for brand-new
    threads on large-context models, forcing summarization every turn and extra DB/LLM load.

    We therefore compare only **dialogue** (history + this user message) to the remaining
    headroom under the global soft cap after reserving static prefix sections and completion
    tokens. ``estimated_total_tokens`` in the payload is an approximate full-prompt size
    (dialogue + static prefix) for dashboards, not the old double-counted sum.
    """
    pbm = PromptBudgetManager(
        provider=str(agent.provider or ""),
        model=str(agent.model or ""),
        ecosystem_id=int(conversation.ecosystem_id) if conversation.ecosystem_id is not None else None,
    )
    context_window = int(pbm.context_window)
    threshold_pct = float(cfg.threshold_pct)
    threshold_tokens = int(context_window * threshold_pct)

    total_budget = int(getattr(pbm, "total_budget", context_window // 2))

    # Scaled section caps (system, tools, memories, etc.) — never more than the enforced prompt ceiling.
    try:
        static_prefix_estimate = int(min(int(pbm.config.total), total_budget))
    except Exception:
        static_prefix_estimate = int(min(16000, max(1024, context_window // 4)))

    tc = TokenCounter(str(agent.provider or ""), str(agent.model or ""))
    history_tokens = _estimate_history_tokens(history, tc)
    incoming_tokens = int(tc.count_tokens(incoming_user_message or "")) + 4
    dialogue_tokens = int(history_tokens) + int(incoming_tokens)

    # Match PromptBudgetManager: reserve completion tokens out of the window when reasoning
    # about how much space is left for rolling transcript.
    completion_reserve = 4096
    raw_dialogue_budget = int(threshold_tokens) - int(static_prefix_estimate) - int(completion_reserve)

    if raw_dialogue_budget >= 256:
        dialogue_budget_threshold = int(raw_dialogue_budget)
    else:
        # Tiny context windows: soft cap minus static can underflow — use a fraction of the window.
        dialogue_budget_threshold = max(128, int(context_window * min(0.45, threshold_pct)))

    should_reset = bool(cfg.enabled and dialogue_tokens >= dialogue_budget_threshold)

    approx_prompt_tokens = dialogue_tokens + static_prefix_estimate

    return {
        "should_reset": should_reset,
        "estimated_total_tokens": approx_prompt_tokens,
        "threshold_tokens": threshold_tokens,
        "context_window": context_window,
        "base_prompt_budget_tokens": total_budget,
        "static_prefix_estimate_tokens": static_prefix_estimate,
        "dialogue_tokens": dialogue_tokens,
        "dialogue_budget_threshold": dialogue_budget_threshold,
        "history_tokens": history_tokens,
        "incoming_tokens": incoming_tokens,
        "threshold_pct": cfg.threshold_pct,
    }


async def perform_context_reset_if_needed(
    db: Session,
    conversation: Conversation,
    agent: Agent,
    history: List[BaseMessage],
    incoming_user_message: str,
    cfg: ContextResetConfig,
) -> Tuple[List[BaseMessage], List[Dict[str, Any]]]:
    """
    If needed, generate a new summary and return updated history (summary + tail).

    Returns:
      (new_history, emitted_events)
    """
    events: List[Dict[str, Any]] = []

    decision = should_trigger_context_reset(db, conversation, agent, history, incoming_user_message, cfg)
    if not decision.get("should_reset"):
        # If a summary exists, apply it anyway so we consistently keep prompts small.
        applied, _ = apply_existing_context_reset(db, conversation, history, cfg)
        return applied, events

    # Mark in-progress (blocks concurrent sends)
    cr = _ensure_context_reset_block(conversation)
    cr["in_progress"] = True
    cr["started_at"] = datetime.now(timezone.utc).isoformat()
    cr["reason"] = "context_window_threshold"
    cr["threshold_pct"] = float(cfg.threshold_pct)
    cr["tail_turns"] = int(cfg.tail_turns)
    cr["decision"] = decision
    flag_modified(conversation, "conversation_metadata")
    db.add(conversation)
    db.commit()

    events.append(
        {
            "type": "summarization_started",
            "conversation_id": int(conversation.id),
            "reason": "context_window_threshold",
            "threshold_pct": float(cfg.threshold_pct),
            "estimated_total_tokens": decision.get("estimated_total_tokens"),
            "threshold_tokens": decision.get("threshold_tokens"),
            "context_window": decision.get("context_window"),
            "tail_turns": int(cfg.tail_turns),
        }
    )

    try:
        # Summarize everything except the tail, so we keep the most recent raw turns verbatim.
        tail = _select_tail_by_turns(history, cfg.tail_turns)
        head_len = max(0, len(history) - len(tail))
        head = history[:head_len]

        transcript = _transcript_from_history(head, cfg.max_transcript_chars)

        # Build LLM client dynamically from cascading config (no hardcoded provider logic).
        settings_cfg = _get_cfg_dict(db, conversation.ecosystem_id)
        from modules.providers.factory import get_llm_client

        client = get_llm_client(
            str(agent.provider or ""),
            settings_cfg,
            ecosystem_id=int(conversation.ecosystem_id) if conversation.ecosystem_id is not None else 1,
            agent_id=int(agent.id),
            use_litellm=True,
        )

        system_prompt = (
            "You are summarizing a conversation for context window management.\n"
            "Return a JSON object with keys:\n"
            "- title: string (max 120 chars)\n"
            "- summary: string (concise running summary)\n"
            "- key_points: array of 3-7 short bullet strings\n"
            "Do not include any other keys. Do not wrap in markdown."
        )

        raw = client.chat(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": transcript or "(No prior content to summarize.)"},
            ]
        )

        title, summary_text, key_points = _parse_summary_payload(raw or "")
        summary_row = _upsert_context_reset_summary(
            db=db,
            conversation=conversation,
            agent=agent,
            title=title,
            summary_text=summary_text,
            key_points=key_points,
        )
        visible_msg = _insert_visible_summary_message(db, conversation, summary_row)

        # Update metadata and clear in-progress
        cr = _ensure_context_reset_block(conversation)
        cr["in_progress"] = False
        cr["last_summary_id"] = int(summary_row.id)
        cr["last_summary_version"] = int(summary_row.version or 1)
        cr["last_reset_at"] = datetime.now(timezone.utc).isoformat()
        cr["tail_turns"] = int(cfg.tail_turns)
        cr["visible_message_id"] = int(visible_msg.id)
        flag_modified(conversation, "conversation_metadata")
        db.add(conversation)
        db.commit()

        # Return updated history: running summary + tail
        updated_history = [build_running_summary_system_message(summary_row)] + tail
        events.append(
            {
                "type": "summarization_completed",
                "conversation_id": int(conversation.id),
                "summary_id": int(summary_row.id),
                "summary_version": int(summary_row.version or 1),
                "message_id": int(visible_msg.id),
            }
        )
        return updated_history, events

    except Exception as e:
        logger.warning("Context reset summarization failed: %s", str(e), exc_info=True)
        try:
            cr = _ensure_context_reset_block(conversation)
            cr["in_progress"] = False
            cr["failed_at"] = datetime.now(timezone.utc).isoformat()
            cr["error"] = str(e)
            flag_modified(conversation, "conversation_metadata")
            db.add(conversation)
            db.commit()
        except Exception:
            pass

        events.append(
            {
                "type": "summarization_failed",
                "conversation_id": int(conversation.id),
                "error": str(e),
            }
        )
        return history, events


