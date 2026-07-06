from __future__ import annotations

import logging
import threading
from datetime import timedelta
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from modules.activity_control.gates import check_activity_allowed
from modules.models import Agent, Conversation, Ecosystem, Task
from modules.tasks.scheduled_tasks import execute_scheduled_task
from modules.utils import utcnow

logger = logging.getLogger(__name__)


# In-memory debounce cache: conversation_id -> (expiry_epoch, existing_task_id).
# The DB-level debounce inside enqueue_curator_artifacts runs ~6 queries per
# attempt. In a social room where 5 agents post in ~10 seconds, only 1 task
# actually gets created — the other 4 attempts run all those queries just to
# find out they're a no-op. This cache short-circuits on the same worker
# without touching the DB.
#
# Cache is intentionally per-process (no Redis) — it's a hot-path optimization,
# not a correctness guarantee. The DB-level debounce (checking Task rows) is
# still the source of truth across workers. Worst case on cache miss: we do
# one redundant DB check; no double-enqueue because the DB check catches it.
_ENQUEUE_CACHE: Dict[int, Tuple[float, Optional[str]]] = {}
_ENQUEUE_CACHE_LOCK = threading.Lock()

# Last-resort fallbacks. Authoritative values live in cascading_config under
# `curator_runtime.{enqueue_cache_ttl_seconds, enqueue_cache_max_entries,
# debounce_seconds}`. These module-level constants are read once at first
# cache touch and held for the process lifetime; admins should restart workers
# after changing them.
_DEFAULT_ENQUEUE_CACHE_TTL_SECONDS = 10.0
_DEFAULT_ENQUEUE_CACHE_MAX_ENTRIES = 1024
_DEFAULT_DEBOUNCE_SECONDS = 10


def _runtime() -> Dict[str, Any]:
    """Process-cached resolver for the curator_runtime config group.

    Delegates to ``modules.runtime_tuning.cached_admin_runtime_config`` so
    the caching + DB-session lifecycle is shared with task_recovery,
    seeding_gate, and any future admin-scoped runtime tunable.
    """
    from modules.runtime_tuning import cached_admin_runtime_config

    return cached_admin_runtime_config(
        "curator_runtime",
        default={
            "enqueue_cache_ttl_seconds": _DEFAULT_ENQUEUE_CACHE_TTL_SECONDS,
            "enqueue_cache_max_entries": _DEFAULT_ENQUEUE_CACHE_MAX_ENTRIES,
            "debounce_seconds": _DEFAULT_DEBOUNCE_SECONDS,
        },
    )


def _cache_get(conversation_id: int) -> Optional[str]:
    import time
    now = time.monotonic()
    with _ENQUEUE_CACHE_LOCK:
        entry = _ENQUEUE_CACHE.get(conversation_id)
        if entry and entry[0] > now:
            return entry[1]
        if entry:
            _ENQUEUE_CACHE.pop(conversation_id, None)
    return None


def _cache_put(conversation_id: int, task_id: Optional[str]) -> None:
    import time
    now = time.monotonic()
    rt = _runtime()
    max_entries = int(rt.get("enqueue_cache_max_entries", _DEFAULT_ENQUEUE_CACHE_MAX_ENTRIES))
    ttl_seconds = float(rt.get("enqueue_cache_ttl_seconds", _DEFAULT_ENQUEUE_CACHE_TTL_SECONDS))
    with _ENQUEUE_CACHE_LOCK:
        # Cheap eviction: if we've grown past the limit, drop expired entries.
        if len(_ENQUEUE_CACHE) >= max_entries:
            expired = [k for k, v in _ENQUEUE_CACHE.items() if v[0] <= now]
            for k in expired:
                _ENQUEUE_CACHE.pop(k, None)
        _ENQUEUE_CACHE[conversation_id] = (now + ttl_seconds, task_id)


def _create_mcp_task_for_curator(
    conversation_id: int,
    source_message_id: int,
    task_id: str,
) -> Optional[str]:
    """
    Create an MCPTask to track Curator execution for the frontend.

    Uses the ecosystem_roles module for consistent MCPTask bridge logic.

    Returns:
        MCP task ID if created, None otherwise
    """
    try:
        from modules.mcp.ecosystem_roles import create_role_agent_task

        mcp_task_id = create_role_agent_task(
            role="curator",
            arguments={
                "conversation_id": conversation_id,
                "source_message_id": source_message_id,
            },
        )

        if mcp_task_id:
            logger.debug(
                f"Created MCPTask {mcp_task_id[:12]}... for Curator task {task_id[:12]}..."
            )

        return mcp_task_id

    except Exception as e:
        logger.warning(f"Failed to create MCPTask for Curator: {e}")
        return None


def _find_curator_agent(db: Session, *, ecosystem_id: int) -> Optional[Agent]:
    # ecosystem-local -> admin system cascade -> primary-agent fallback (solo
    # installs where no curator is seeded generate contextual artifacts on the
    # one agent that exists rather than skipping them).
    from modules.services.entity_management.agent_service import AgentService

    return AgentService(db, ecosystem_id=int(ecosystem_id)).resolve_role_agent(
        "curator", require_enabled=True
    )


def enqueue_curator_artifacts(
    db: Session,
    *,
    ecosystem_id: int,
    conversation_id: int,
    source_message_id: int,
    debounce_seconds: Optional[int] = None,
) -> Optional[str]:
    """
    Enqueue a background task to generate Curator contextual artifacts and persist them into the conversation.

    Designed to be safe to call from request handlers:
    - DB insert + Celery dispatch only
    - no LLM calls in-band

    Gating (required by product intent):
    - Ecosystem must be active
    - Conversation's agent must be enabled (but only checked if ecosystem is active)
    - Activity control must allow the curator_artifacts category

    Debounce behavior:
    - Default: 10 seconds between Curator analyses for the same conversation
    - If user sends multiple messages rapidly, only the first triggers analysis
    - This prevents LLM cost explosion and provides grouped context
    - Adjust debounce_seconds for different UX tradeoffs:
      * Lower (5-10s): More responsive, higher cost, better for active exploration
      * Higher (20-30s): Less responsive, lower cost, better for long-form discussions
    """
    # Resolve debounce window from cascading_config when caller didn't
    # specify one. Authoritative: `curator_runtime.debounce_seconds`.
    if debounce_seconds is None:
        debounce_seconds = int(
            _runtime().get("debounce_seconds", _DEFAULT_DEBOUNCE_SECONDS)
        )

    # Fast-path: in-process cache short-circuits repeat enqueues within the
    # debounce window without hitting the DB at all. Covers the
    # multi-agent-post-in-rapid-succession pattern where 5 agents each call
    # this within the configured window and only 1 should win.
    cached = _cache_get(int(conversation_id))
    if cached is not None:
        return cached

    try:
        eco = db.query(Ecosystem).filter(Ecosystem.id == int(ecosystem_id)).first()
        if not eco:
            return None

        # Ecosystem enable gate (first)
        if getattr(eco, "is_active", True) is False:
            return None

        conv = db.query(Conversation).filter(Conversation.id == int(conversation_id)).first()
        if not conv:
            return None
        if int(conv.ecosystem_id) != int(ecosystem_id):
            return None

        # Agent enable gate (only after ecosystem gate)
        if conv.agent_id is not None:
            agent = db.query(Agent).filter(Agent.id == int(conv.agent_id)).first()
            if agent and getattr(agent, "enabled", True) is False:
                return None

        # Activity control gate (cost control)
        decision = check_activity_allowed(
            db,
            ecosystem_id=int(ecosystem_id),
            category="curator_artifacts",
            agent_id=int(conv.agent_id) if conv.agent_id is not None else None,
            conversation_id=int(conversation_id),
        )
        if not decision.allowed:
            return None

        curator = _find_curator_agent(db, ecosystem_id=int(ecosystem_id))
        if not curator:
            return None

        # Idempotency: avoid duplicate tasks for same message
        existing_for_message = (
            db.query(Task)
            .filter(
                Task.task_type == "curator_artifacts",
                Task.source_conversation_id == int(conversation_id),
                Task.status.in_(["pending", "queued", "scheduled", "running"]),
                Task.input_data["source_message_id"].as_integer() == int(source_message_id),
            )
            .order_by(Task.created_at.desc())
            .first()
        )
        if existing_for_message is not None:
            return None

        # Debounce: avoid piling up tasks during rapid streaming/message bursts
        cutoff = utcnow() - timedelta(seconds=int(debounce_seconds))
        recent_pending = (
            db.query(Task)
            .filter(
                Task.task_type == "curator_artifacts",
                Task.source_conversation_id == int(conversation_id),
                Task.status.in_(["pending", "queued", "scheduled", "running"]),
                Task.created_at >= cutoff,
            )
            .order_by(Task.created_at.desc())
            .first()
        )
        if recent_pending is not None:
            # Cache the "recently debounced" state so subsequent same-conversation
            # callers in this process short-circuit without re-running the 6-query
            # gate chain above.
            _cache_put(int(conversation_id), None)
            return None

        task_id = f"curator_artifacts_{int(conversation_id)}_{int(source_message_id)}"
        existing_task = db.query(Task).filter(Task.task_id == task_id).first()
        if existing_task is not None:
            _cache_put(int(conversation_id), existing_task.task_id)
            return existing_task.task_id
        now = utcnow()

        # Create MCPTask for frontend tracking (MCP-first protocol layer)
        mcp_task_id = _create_mcp_task_for_curator(
            conversation_id=int(conversation_id),
            source_message_id=int(source_message_id),
            task_id=task_id,
        )

        task = Task(
            task_id=task_id,
            description=f"Curator artifacts for conversation {conversation_id}",
            ecosystem_id=int(ecosystem_id),
            created_by="system",
            provider="internal",
            action_type="curator_artifacts",
            task_type="curator_artifacts",
            task_category="workflow",
            function_name="curator_generate_artifacts",
            target_agent_id=int(curator.id),
            status="scheduled",
            scheduled_for=now,
            next_run=now,
            source_conversation_id=int(conversation_id),
            input_data={
                "ecosystem_id": int(ecosystem_id),
                "conversation_id": int(conversation_id),
                "source_message_id": int(source_message_id),
                "conversation_agent_id": int(conv.agent_id) if conv.agent_id is not None else None,
            },
            # Link to MCPTask for frontend progress tracking
            task_metadata={
                "mcp_task_id": mcp_task_id,
            } if mcp_task_id else {},
        )

        db.add(task)
        db.commit()
        db.refresh(task)

        execute_scheduled_task.apply_async(args=[task.task_id, int(ecosystem_id)], queue="default")
        _cache_put(int(conversation_id), task.task_id)
        return task.task_id
    except Exception as e:
        logger.warning(
            "Failed to enqueue Curator artifacts (ecosystem_id=%s conversation_id=%s message_id=%s): %s",
            ecosystem_id,
            conversation_id,
            source_message_id,
            e,
        )
        try:
            db.rollback()
        except Exception:
            pass
        return None


