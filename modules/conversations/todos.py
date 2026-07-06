"""
Agent Todos (Persistent Task List) for LangGraph State

Implements a late-2025 "plan → todo → execute" paradigm:
- Agents can create/manage a persistent todo list across turns
- Todo state is stored in LangGraph checkpoints (like scratchpad)
- A graph node updates todos after tool calls (tools emit todo ops)

This is intentionally lightweight and provider-agnostic:
- Tools are native LangChain tools (not MCP) and rely on InjectedState
- The update node applies changes based on the last ToolMessage
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, TypedDict, Literal, Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from modules.conversations.extended_state import (
    LaborForgeAgentState,
    get_working_memory,
    create_namespaced_state_update,
)

logger = logging.getLogger(__name__)

TodoStatus = Literal["pending", "in_progress", "completed", "cancelled"]


class TodoItem(TypedDict, total=False):
    id: str
    content: str
    status: TodoStatus
    created_at: str
    updated_at: str
    notes: str
    order: int


_DEFAULT_MAX_TODOS = int(os.getenv("MAX_TODOS", "60"))
_DEFAULT_MAX_TODO_CHARS = int(os.getenv("MAX_TODO_CHARS", "12000"))

_TODO_TOOL_NAMES = {"todos_add", "todos_update", "todos_clear"}
_MAX_APPLIED_OPS = int(os.getenv("MAX_TODO_APPLIED_OPS", "200"))
_MAX_TODO_ITEM_CHARS = int(os.getenv("MAX_TODO_ITEM_CHARS", "240"))
_MAX_TODO_NOTES_CHARS = int(os.getenv("MAX_TODO_NOTES_CHARS", "800"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_status(value: Optional[str]) -> TodoStatus:
    v = (value or "").strip().lower()
    if v in ("pending", "todo", "open", "backlog"):
        return "pending"
    if v in ("in_progress", "in-progress", "doing", "active", "working"):
        return "in_progress"
    if v in ("completed", "done", "finished", "closed", "complete"):
        return "completed"
    if v in ("cancelled", "canceled", "dropped", "blocked"):
        return "cancelled"
    return "pending"


def _sanitize_todo_content(value: Any) -> str:
    """
    Sanitize a todo content string for safe prompt injection.
    Keep this strict and compact to avoid prompt bloat and weird formatting.
    """
    s = str(value or "").strip()
    if not s:
        return ""
    # Collapse whitespace and strip obvious internal signatures
    s = " ".join(s.split())
    s = re.sub(r"<\|.*?\|>", "", s).strip()
    if len(s) > _MAX_TODO_ITEM_CHARS:
        s = s[:_MAX_TODO_ITEM_CHARS].rstrip() + "..."
    return s


def _sanitize_todo_notes(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    s = " ".join(s.split())
    if len(s) > _MAX_TODO_NOTES_CHARS:
        s = s[:_MAX_TODO_NOTES_CHARS].rstrip() + "..."
    return s


def _sanitize_todos_add_items(items: Any) -> tuple[List[Any], Dict[str, Any]]:
    """
    Validate and sanitize `todos_add(items=...)` input.

    Accepts:
    - list[str]
    - list[dict] where dict may contain: content, status, notes, id

    Returns:
    - sanitized list containing only str and dict items compatible with update_todos
    - metadata about dropped/trimmed entries (for observability)
    """
    meta: Dict[str, Any] = {
        "original_items": 0,
        "accepted_items": 0,
        "dropped_items": 0,
        "trimmed_items": 0,
        "trimmed_notes": 0,
        "invalid_items": 0,
    }

    if not isinstance(items, list):
        meta["invalid_items"] = 1
        return [], meta

    meta["original_items"] = len(items)
    sanitized: List[Any] = []

    for raw in items:
        # String item
        if isinstance(raw, str):
            content = _sanitize_todo_content(raw)
            if not content:
                meta["dropped_items"] += 1
                continue
            if content != raw.strip():
                meta["trimmed_items"] += 1
            sanitized.append(content)
            meta["accepted_items"] += 1
            continue

        # Dict item
        if isinstance(raw, dict):
            content_raw = raw.get("content")
            content = _sanitize_todo_content(content_raw)
            if not content:
                meta["dropped_items"] += 1
                continue

            status = _normalize_status(raw.get("status"))
            notes_raw = raw.get("notes")
            notes = _sanitize_todo_notes(notes_raw)
            if notes and str(notes_raw or "").strip() != notes:
                meta["trimmed_notes"] += 1

            todo_id = str(raw.get("id") or "").strip()
            todo_id = todo_id if todo_id else ""

            sanitized.append(
                {
                    "id": todo_id or None,
                    "content": content,
                    "status": status,
                    "notes": notes,
                }
            )
            meta["accepted_items"] += 1
            continue

        meta["invalid_items"] += 1

    # Drop empty/None IDs (keep payload compact)
    compacted: List[Any] = []
    for item in sanitized:
        if isinstance(item, dict):
            d = {k: v for k, v in item.items() if v not in (None, "")}
            compacted.append(d)
        else:
            compacted.append(item)

    return compacted, meta


def sanitize_todos(
    todos: List[Dict[str, Any]],
    max_entries: Optional[int] = None,
    max_total_chars: Optional[int] = None,
    track_caps: bool = True,
) -> tuple[List[TodoItem], Dict[str, Any]]:
    """
    Enforce caps + invariants for todo state.

    Rules:
    - Deduplicate by normalized content
    - Max entries and max total chars
    - Ensure IDs exist
    - Ensure at most ONE in_progress item (extras become pending)
    """
    if not todos:
        return [], {}

    entry_cap = int(max_entries) if max_entries is not None else _DEFAULT_MAX_TODOS
    size_cap = int(max_total_chars) if max_total_chars is not None else _DEFAULT_MAX_TODO_CHARS

    cap_metadata: Dict[str, Any] = {
        "original_entries": len(todos),
        "original_size": 0,
        "deduplicated_entries": 0,
        "entries_capped": False,
        "size_capped": False,
        "invalid_dropped": 0,
        "in_progress_normalized": 0,
        "final_entries": 0,
        "final_size": 0,
    } if track_caps else {}

    cleaned: List[TodoItem] = []
    invalid_dropped = 0

    for idx, raw in enumerate(todos):
        if not isinstance(raw, dict):
            invalid_dropped += 1
            continue

        content = str(raw.get("content") or "").strip()
        if not content:
            invalid_dropped += 1
            continue

        # Collapse whitespace + strip obvious internal signatures
        content = " ".join(content.split())
        content = re.sub(r"<\|.*?\|>", "", content).strip()

        todo_id = str(raw.get("id") or "").strip() or str(uuid.uuid4())
        status = _normalize_status(raw.get("status"))

        created_at = str(raw.get("created_at") or "").strip() or _now_iso()
        updated_at = str(raw.get("updated_at") or "").strip() or created_at

        notes = raw.get("notes")
        notes_str = str(notes).strip() if isinstance(notes, (str, int, float)) else ""

        cleaned.append(
            {
                "id": todo_id,
                "content": content,
                "status": status,
                "created_at": created_at,
                "updated_at": updated_at,
                "notes": notes_str,
                "order": int(raw.get("order") or (idx + 1)),
            }
        )

    if track_caps:
        cap_metadata["invalid_dropped"] = invalid_dropped

    # Deduplicate by normalized content
    seen_hashes = set()
    deduped: List[TodoItem] = []
    deduped_count = 0

    for item in cleaned:
        normalized = " ".join((item.get("content") or "").split()).lower()
        h = hashlib.sha256(normalized.encode()).hexdigest()
        if h in seen_hashes:
            deduped_count += 1
            continue
        seen_hashes.add(h)
        deduped.append(item)

    if track_caps:
        cap_metadata["deduplicated_entries"] = deduped_count

    # Enforce only one in_progress
    in_progress_seen = False
    normalized_count = 0
    for item in deduped:
        if item.get("status") == "in_progress":
            if not in_progress_seen:
                in_progress_seen = True
            else:
                item["status"] = "pending"
                normalized_count += 1

    if track_caps:
        cap_metadata["in_progress_normalized"] = normalized_count

    # Entry cap: keep most recent by updated_at (best-effort), stable fallback to order
    if len(deduped) > entry_cap:
        try:
            deduped.sort(key=lambda x: (x.get("updated_at") or "", x.get("order") or 0))
        except Exception:
            pass
        deduped = deduped[-entry_cap:]
        if track_caps:
            cap_metadata["entries_capped"] = True

    # Size cap: trim oldest until within limit
    total_chars = sum(len(str(i.get("content") or "")) + len(str(i.get("notes") or "")) for i in deduped)
    if track_caps:
        cap_metadata["original_size"] = total_chars

    if total_chars > size_cap:
        # Prefer trimming oldest (by updated_at/order)
        try:
            deduped.sort(key=lambda x: (x.get("updated_at") or "", x.get("order") or 0))
        except Exception:
            pass
        while total_chars > size_cap and deduped:
            removed = deduped.pop(0)
            total_chars -= len(str(removed.get("content") or "")) + len(str(removed.get("notes") or ""))
        if track_caps:
            cap_metadata["size_capped"] = True

    # Re-number order deterministically
    for i, item in enumerate(deduped, start=1):
        item["order"] = i

    if track_caps:
        cap_metadata["final_entries"] = len(deduped)
        cap_metadata["final_size"] = sum(len(str(i.get("content") or "")) + len(str(i.get("notes") or "")) for i in deduped)
        cap_metadata["last_cap"] = _now_iso()

    return deduped, cap_metadata


def update_todos(state: LaborForgeAgentState) -> Dict[str, Any]:
    """
    Graph node: apply todo operations emitted by todos_* tools.

    Reads from namespaced state when available, writes to both namespaced and
    legacy fields for backward compatibility during migration.
    """
    # Get todos from state (prefers namespaced, falls back to legacy)
    working_memory = get_working_memory(state)
    todos_raw = working_memory.get("todos", []) or state.get("todos", []) or []
    applied_ops = working_memory.get("todo_applied_ops", []) or state.get("todo_applied_ops", []) or []
    messages = state.get("messages") or []
    if not messages:
        # Return both namespaced and legacy fields
        return create_namespaced_state_update(
            working_memory={"todos": todos_raw, "todo_applied_ops": applied_ops}
        )

    # ToolNode may append multiple ToolMessages in one step.
    # Apply ALL todos_* operations from the most recent tool batch.
    tool_batch: List[ToolMessage] = []
    for msg in reversed(messages):
        if isinstance(msg, ToolMessage):
            tool_batch.append(msg)
            continue
        break

    if not tool_batch:
        # Return both namespaced and legacy fields
        return create_namespaced_state_update(
            working_memory={"todos": todos_raw, "todo_applied_ops": applied_ops}
        )

    tool_batch.reverse()  # chronological within the batch

    updated = list(todos_raw) if isinstance(todos_raw, list) else []
    applied = [str(x) for x in applied_ops if isinstance(x, (str, int, float))]

    for tool_msg in tool_batch:
        tool_name = (tool_msg.name or "").strip()
        if tool_name not in _TODO_TOOL_NAMES:
            continue

        try:
            payload = json.loads(tool_msg.content) if isinstance(tool_msg.content, str) else {}
        except Exception:
            logger.debug("Todos: tool payload was not valid JSON")
            continue

        op = (payload.get("op") or "").strip().lower()
        op_id = str(payload.get("op_id") or "").strip()
        if op_id:
            # Idempotency: if the same tool op is replayed (retries, duplicated ToolMessages),
            # do not re-apply it.
            if op_id in applied:
                continue
            applied.append(op_id)
            # Bound growth (keep most recent N)
            if len(applied) > _MAX_APPLIED_OPS:
                applied = applied[-_MAX_APPLIED_OPS:]
        now = _now_iso()

        if op == "add":
            items = payload.get("items") or []
            if isinstance(items, list):
                for item in items:
                    content = ""
                    status: TodoStatus = "pending"
                    notes = ""
                    item_id = ""
                    if isinstance(item, str):
                        content = item
                    elif isinstance(item, dict):
                        content = str(item.get("content") or "")
                        status = _normalize_status(item.get("status"))
                        notes = str(item.get("notes") or "")
                        item_id = str(item.get("id") or "").strip()

                    content = str(content).strip()
                    if not content:
                        continue
                    updated.append(
                        {
                            "id": item_id or str(uuid.uuid4()),
                            "content": content,
                            "status": status,
                            "created_at": now,
                            "updated_at": now,
                            "notes": notes.strip(),
                        }
                    )

        elif op == "update":
            todo_id = str(payload.get("todo_id") or payload.get("id") or "").strip()
            if todo_id:
                for item in updated:
                    if isinstance(item, dict) and str(item.get("id") or "").strip() == todo_id:
                        if payload.get("content") is not None:
                            item["content"] = str(payload.get("content") or "").strip()
                        if payload.get("status") is not None:
                            item["status"] = _normalize_status(payload.get("status"))
                        if payload.get("notes") is not None:
                            item["notes"] = str(payload.get("notes") or "").strip()
                        item["updated_at"] = now
                        break

        elif op == "clear":
            status_filter = payload.get("status")
            if status_filter:
                target = _normalize_status(str(status_filter))
                updated = [t for t in updated if not (isinstance(t, dict) and _normalize_status(t.get("status")) == target)]
            else:
                updated = []

    sanitized, cap_metadata = sanitize_todos(updated, track_caps=True)

    if cap_metadata and (
        cap_metadata.get("entries_capped")
        or cap_metadata.get("size_capped")
        or cap_metadata.get("deduplicated_entries", 0) > 0
        or cap_metadata.get("invalid_dropped", 0) > 0
        or cap_metadata.get("in_progress_normalized", 0) > 0
    ):
        logger.info(
            "Todos sanitized: %s → %s entries, %s → %s chars, deduped=%s, invalid_dropped=%s, in_progress_normalized=%s",
            cap_metadata.get("original_entries", 0),
            cap_metadata.get("final_entries", 0),
            cap_metadata.get("original_size", 0),
            cap_metadata.get("final_size", 0),
            cap_metadata.get("deduplicated_entries", 0),
            cap_metadata.get("invalid_dropped", 0),
            cap_metadata.get("in_progress_normalized", 0),
        )

    # Return applied ops so they persist in checkpoint state (conversation-scoped)
    # and prevent double-application on retries. Keep growth bounded.
    # Write to both namespaced and legacy fields for backward compatibility.
    bounded_applied = applied[-_MAX_APPLIED_OPS:] if applied else []
    return create_namespaced_state_update(
        working_memory={"todos": sanitized, "todo_applied_ops": bounded_applied}
    )


@tool
def todos_add(
    items: List[Any],
    state: Annotated[dict, InjectedState] = None,
) -> str:
    """
    Add multiple todo items to your persistent task list.

    Use this at the start of complex work to break the request into explicit steps.
    """
    _ = state
    sanitized_items, meta = _sanitize_todos_add_items(items)
    # Keep tool output small & machine-readable (state mutation happens in update_todos)
    # Include light metadata for debugging, but do not include large error strings.
    payload: Dict[str, Any] = {"op": "add", "op_id": str(uuid.uuid4()), "items": sanitized_items}
    if meta.get("invalid_items") or meta.get("dropped_items") or meta.get("trimmed_items") or meta.get("trimmed_notes"):
        payload["validation"] = {
            "original_items": meta.get("original_items", 0),
            "accepted_items": meta.get("accepted_items", 0),
            "dropped_items": meta.get("dropped_items", 0),
            "invalid_items": meta.get("invalid_items", 0),
            "trimmed_items": meta.get("trimmed_items", 0),
            "trimmed_notes": meta.get("trimmed_notes", 0),
        }
    return json.dumps(payload)


@tool
def todos_update(
    todo_id: str,
    status: Optional[str] = None,
    content: Optional[str] = None,
    notes: Optional[str] = None,
    state: Annotated[dict, InjectedState] = None,
) -> str:
    """
    Update a todo item (status/content/notes).

    Typical usage:
    - Mark one item in_progress
    - Mark items completed as you finish
    """
    _ = state
    todo_id_clean = str(todo_id or "").strip()
    if not todo_id_clean:
        # Return a no-op update; avoid raising to keep conversations resilient.
        return json.dumps({"op": "update", "op_id": str(uuid.uuid4()), "todo_id": "", "validation": {"error": "missing_todo_id"}})

    content_clean = _sanitize_todo_content(content) if content is not None else None
    notes_clean = _sanitize_todo_notes(notes) if notes is not None else None
    return json.dumps(
        {
            "op": "update",
            "op_id": str(uuid.uuid4()),
            "todo_id": todo_id_clean,
            "status": status,
            "content": content_clean if content is not None else None,
            "notes": notes_clean if notes is not None else None,
        }
    )


@tool
def todos_clear(
    status: Optional[str] = None,
    state: Annotated[dict, InjectedState] = None,
) -> str:
    """
    Clear todos. If status is provided, clears only that status.
    """
    _ = state
    status_clean = str(status).strip() if status is not None else None
    return json.dumps({"op": "clear", "op_id": str(uuid.uuid4()), "status": status_clean})


@tool
def todos_list(
    state: Annotated[dict, InjectedState] = None,
) -> str:
    """
    Return the current todo list as JSON.
    """
    todos = []
    try:
        if state and isinstance(state, dict):
            todos = state.get("todos", []) or []
    except Exception:
        todos = []
    return json.dumps({"todos": todos})


TODO_TOOLS = [todos_add, todos_update, todos_clear, todos_list]

