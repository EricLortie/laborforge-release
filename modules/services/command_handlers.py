"""
Slash-command handlers — Phase 4.

Turns the ``validated_commands`` list (produced by CommandIntentService in
Phase 3) into a small, clearly-delimited block of text that's prepended to
the user's message before the agent turn runs.

Design notes (read these before extending):

- We do NOT execute skills, workflows, MCP tools, or memory ops here. Those
  belong to the agent — it has tools for them. Slash commands are strong
  *intent* signals; the agent decides how to act. This keeps the agent
  agentic and avoids duplicating execution paths.

- The one exception is ``/config``: it applies an in-memory, per-conversation
  override (model, temperature). This is a chat-control concern, not an
  agent-tool concern, so the handler owns it.

- The prefix uses an explicit ``[SLASH COMMANDS]`` envelope so the model can
  trivially tell it apart from the user's literal text. Per the plan, this
  is *user-facing intent text* — not structured data the LLM has to parse.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session


# ---------------------------------------------------------------------------
# In-memory per-conversation /config override registry
# ---------------------------------------------------------------------------

# Map of conversation_id -> {"model": str, "temperature": float, ...}.
# Lives for the lifetime of the API process. A /config command writes here;
# the prompt builder / executor may read it to apply per-session overrides.
# Intentionally NOT persisted: per CLAUDE.md, model changes must be explicit
# user actions on the agent row, not a side effect of in-chat commands.
_SESSION_OVERRIDES: Dict[int, Dict[str, Any]] = {}


def get_session_overrides(conversation_id: int) -> Dict[str, Any]:
    return dict(_SESSION_OVERRIDES.get(conversation_id, {}))


def clear_session_overrides(conversation_id: int) -> None:
    _SESSION_OVERRIDES.pop(conversation_id, None)


# ---------------------------------------------------------------------------
# Synthesizer
# ---------------------------------------------------------------------------

def synthesize_command_intent_prefix(
    validated_commands: Optional[List[Dict[str, Any]]],
    db: Session,
    ecosystem_id: int,
    conversation_id: Optional[int],
    agent_id: Optional[int],
) -> Optional[str]:
    """
    Build the text prefix that augments the user message for this turn.

    Returns None if there are no commands. Otherwise returns a multi-line
    string wrapped in a ``[SLASH COMMANDS]`` envelope.
    """
    if not validated_commands:
        return None

    lines: List[str] = ["[SLASH COMMANDS]"]
    for cmd in validated_commands:
        rendered = _render_one(cmd, db, ecosystem_id, conversation_id, agent_id)
        if rendered:
            lines.append(rendered)
    lines.append("[/SLASH COMMANDS]")

    # If only the envelope made it through (every command rendered empty),
    # don't bother emitting noise.
    if len(lines) <= 2:
        return None
    return "\n".join(lines)


def _render_one(
    cmd: Dict[str, Any],
    db: Session,
    ecosystem_id: int,
    conversation_id: Optional[int],
    agent_id: Optional[int],
) -> Optional[str]:
    kind = cmd.get("kind")
    ref = cmd.get("ref")
    params = cmd.get("params") or {}
    label = cmd.get("label") or ref

    if kind == "control":
        return _render_control(ref, params, db, ecosystem_id, conversation_id, agent_id)
    if kind == "memory":
        return _render_memory(ref, params, label)
    if kind == "skill":
        return _hint(f"- /skill {ref}: the user wants you to apply the '{label}' skill.")
    if kind == "workflow":
        return _hint(f"- /workflow {ref}: the user wants you to run the '{label}' workflow.")
    if kind == "tool":
        return _hint(f"- /tool {ref}: prefer the MCP tool '{ref}' for this turn.")
    return None


def _render_control(
    ref: Optional[str],
    params: Dict[str, Any],
    db: Session,
    ecosystem_id: int,
    conversation_id: Optional[int],
    agent_id: Optional[int],
) -> Optional[str]:
    if ref == "help":
        return _render_help(db, ecosystem_id, agent_id)
    if ref == "clear":
        return _hint(
            "- /clear: the user has cleared their working context for this turn. "
            "Treat earlier messages as background only; focus on the current message."
        )
    if ref == "agent":
        slug = params.get("slug")
        if not slug:
            return _hint("- /agent: routing requested but no slug supplied; ignore.")
        return _hint(f"- /agent {slug}: the user is addressing this turn to '{slug}'.")
    if ref == "config":
        return _apply_config(params, conversation_id)
    return None


def _render_memory(ref: Optional[str], params: Dict[str, Any], label: str) -> Optional[str]:
    if ref == "recall":
        query = params.get("query") or ""
        return _hint(
            f"- /recall: search agent memory for: {query!r}. "
            "Use your memory-search tool now and incorporate the top results in your reply."
        )
    if ref == "save":
        content = params.get("content")
        scope = params.get("scope") or "ecosystem"
        body = f" content={content!r}" if content else ""
        return _hint(
            f"- /save: persist the user's message to memory (scope={scope}).{body} "
            "Use your memory-write tool."
        )
    if ref == "forget":
        target = params.get("id") or params.get("query")
        return _hint(
            f"- /forget: the user wants memory entry {target!r} marked inactive. "
            "Use your memory-forget tool — do not hard-delete."
        )
    return None


def _apply_config(params: Dict[str, Any], conversation_id: Optional[int]) -> str:
    """Per-session model/temperature override. Ephemeral, not persisted."""
    if conversation_id is None:
        return _hint("- /config: no conversation context, override skipped.")
    bucket = _SESSION_OVERRIDES.setdefault(conversation_id, {})
    changed: List[str] = []
    for key in ("model", "temperature"):
        if key in params:
            bucket[key] = params[key]
            changed.append(f"{key}={params[key]}")
    if not changed:
        return _hint("- /config: no recognized fields supplied; override skipped.")
    return _hint(
        "- /config: per-session override applied for this conversation — "
        + ", ".join(changed)
        + ". This affects only this conversation; the agent's saved model is unchanged."
    )


def _render_help(
    db: Session,
    ecosystem_id: int,
    agent_id: Optional[int],
) -> str:
    """List the catalog inline so the agent can respond with concrete help."""
    from modules.services.command_catalog import CommandCatalogService

    items = CommandCatalogService(db, ecosystem_id).build(
        agent_id=agent_id, query=None, limit=40
    )
    if not items:
        return _hint("- /help: no commands available in this context.")

    grouped: Dict[str, List[str]] = {}
    for item in items:
        bucket = grouped.setdefault(item.kind, [])
        desc = f" — {item.description}" if item.description else ""
        bucket.append(f"  /{item.ref}{desc}")

    parts = ["- /help: the user asked for the command list. Available now:"]
    for kind in ("control", "memory", "skill", "workflow", "tool"):
        rows = grouped.get(kind)
        if not rows:
            continue
        parts.append(f"  [{kind}]")
        parts.extend(rows[:10])
        if len(rows) > 10:
            parts.append(f"  …and {len(rows) - 10} more {kind} commands")
    return "\n".join(parts)


def _hint(line: str) -> str:
    return line
