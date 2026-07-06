"""
Ecosystem Memory Bootstrap Task Seeder
======================================

Creates a one-time task per ecosystem that asks the primary agent to answer
the ecosystem's `memory_bootstrap_prompts` (declared in ecosystem.yaml) and
persist each answer as ecosystem-shared memory via `save_institutional_
knowledge`.

Why this is its own seeder (split out from `ecosystem_startup_task_seeder`):

  - Memory bootstrap is independent of room/post/shareable-conversation
    bootstrap. Bundling them in one task means a tool-availability failure
    in any earlier section can stop the agent before it reaches memory.
    (Confirmed in the live DB: 3/3 of the bundled bootstrap tasks failed at
    the room-creation step and never reached memory.)
  - Different bootstrap purposes need different agent capabilities. Memory
    needs `memory.persist` (or wildcard `memory.*`); social-room creation
    needs `social.create_room`; etc. Per-purpose seeders can capability-
    check before assigning, so we never tell an agent to use a tool they
    don't have.
  - Activation lifecycle, not seed lifecycle: ecosystems can be created at
    runtime (API, fork) too, not just at `lf reset`. Per-purpose seeders
    are reusable as `bootstrap_active_ecosystems(db)` building blocks. The
    deterministic task_id + DedupeStrategy.TASK_ID makes them idempotent —
    re-running on already-bootstrapped ecosystems is a no-op.

Schema this seeder consumes — top-level `memory_bootstrap_prompts:` in each
ecosystem.yaml. Cascade: ecosystems without their own block inherit admin's
default prompt set. See admin/ecosystem.yaml for the documented schema.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.conversations._bootstrap_helpers import (
    load_memory_bootstrap_prompts as _load_memory_bootstrap_prompts,
    pick_primary_agent as _pick_primary_agent,
)
from modules.models import Agent, Ecosystem
from modules.services.task_service import DedupeStrategy, TaskService

logger = logging.getLogger(__name__)

# Capability prefixes that imply the agent can persist memories. We check
# either the bare capability strings (`memory.persist`, `memory.save`) or
# wildcard forms (`memory.*`, `*`). Conservative: only treat as "has
# memory write" if at least one of these matches.
_MEMORY_WRITE_CAPABILITIES = {"memory.persist", "memory.save", "memory.write"}


def _agent_has_memory_write_capability(agent: Agent) -> bool:
    """Return True if the agent's declared capabilities include a memory
    write capability (specific or wildcard).

    Reads `Agent.capabilities` (JSON column, list of capability strings as
    seeded from agent.yaml). Conservative — if capabilities is missing,
    malformed, or empty, returns False.
    """
    raw = getattr(agent, "capabilities", None)
    if not raw:
        return False
    if isinstance(raw, str):
        # Defensive: some legacy rows may store as JSON string. Try parse.
        import json as _json

        try:
            raw = _json.loads(raw)
        except Exception:
            return False
    if not isinstance(raw, (list, tuple)):
        return False

    for cap in raw:
        if not isinstance(cap, str):
            continue
        cap = cap.strip()
        if not cap:
            continue
        if cap in _MEMORY_WRITE_CAPABILITIES:
            return True
        if cap == "*" or cap == "memory.*":
            return True
        # Some seeds may list `memory.persist.*` or similar nested wildcards.
        if cap.startswith("memory.") and cap.endswith(".*"):
            return True
    return False


def _format_memory_only_task_description(
    ecosystem: Ecosystem,
    primary_agent: Agent,
    prompts: List[Dict[str, Any]],
) -> str:
    """Render a focused, memory-only task description for the primary agent.

    Distinct from `_format_memory_bootstrap_section` (which renders the same
    content as a sub-section of a larger task) — this version is the WHOLE
    task description, with appropriate framing for a standalone task.
    """
    lines: List[str] = []
    lines.append(
        f"Memory bootstrap for {ecosystem.name} (agent: {primary_agent.name})"
    )
    lines.append("")
    lines.append("Context")
    lines.append("- This ecosystem has just been activated (post-seed, post-fork, or post-create).")
    lines.append("- The seed YAMLs carry the durable charter / voice / refusals as ecosystem-")
    lines.append("  shared memory already. This task is for the agent-authored counterpart:")
    lines.append("  the things that are better-shaped if YOU reason them through with the full")
    lines.append("  context of your persona, peers, and the ecosystem's archive.")
    lines.append("")
    lines.append("Tool discipline")
    lines.append("- Use `save_institutional_knowledge` to persist each answer (it lands as a")
    lines.append("  shared ecosystem-knowledge memory other agents in this ecosystem can recall).")
    lines.append("- If `save_institutional_knowledge` is unavailable but `save_agent_memory`")
    lines.append("  is, fall back to that — your answer becomes agent-personal context which is")
    lines.append("  still better than nothing. Note the fallback in your final response.")
    lines.append("- If neither is available: do NOT stop. Save your answers as a single document")
    lines.append("  via your content tools (e.g. create_document_file) titled")
    lines.append('  "Memory bootstrap — pending persistence" so the operator can promote it')
    lines.append("  manually. Log the gap to admin diagnostics.")
    lines.append("")
    lines.append(
        "Prompts (answer each in your own voice — concise, specific, in the ecosystem's"
    )
    lines.append("register; respect max_words; skip prompts whose answer is already")
    lines.append("retrievable from existing memory):")
    lines.append("")
    for idx, p in enumerate(prompts, start=1):
        prompt_text = (p.get("prompt") or "").strip()
        category = p.get("category", "bootstrap")
        importance = p.get("importance", 0.85)
        max_words = p.get("max_words", 200)
        prompt_block = "\n      ".join(prompt_text.splitlines())
        lines.append(
            f"  {idx}. category=\"{category}\", importance={importance}, max_words={max_words}:"
        )
        lines.append('     """')
        lines.append(f"      {prompt_block}")
        lines.append('     """')
        lines.append("")
    lines.append("Output (final response)")
    lines.append(
        "- For each prompt, list: index, category, importance, persistence path"
    )
    lines.append("  (institutional / agent / document-fallback), and the first 80 chars")
    lines.append("  of the persisted answer. The operator uses this to audit.")
    lines.append("- If you skipped a prompt because the answer already exists in memory,")
    lines.append("  cite the matching memory_id.")
    return "\n".join(lines)


def seed_ecosystem_memory_bootstrap_tasks(db: Session) -> Dict[str, Any]:
    """Seed memory-bootstrap tasks for every active ecosystem.

    Idempotent — uses `ecosystem_memory_bootstrap_{eco.id}` as the deterministic
    task_id and DedupeStrategy.TASK_ID, so re-running on an already-bootstrapped
    ecosystem is a no-op. Safe to call from `lf reset`, an ecosystem-create
    API endpoint, or a periodic Celery beat task — they all converge on the
    same idempotent state.

    Skip conditions (each ecosystem checked independently):
      - No primary agent → skipped, logged.
      - Primary agent lacks a memory write capability → skipped, logged
        (we don't task an agent with what it can't do).
      - No `memory_bootstrap_prompts` declared in ecosystem.yaml → skipped
        (this is normal for ecosystems that don't want emergent memory
        bootstrap).
    """
    results: Dict[str, Any] = {
        "created": 0,
        "skipped_no_primary": 0,
        "skipped_no_capability": 0,
        "skipped_no_prompts": 0,
        "skipped_already_exists": 0,
        "errors": [],
        "tasks": [],
    }

    ecosystems = (
        db.query(Ecosystem)
        .filter(Ecosystem.is_active.is_(True))
        .order_by(Ecosystem.id.asc())
        .all()
    )

    admin_agent = (
        db.query(Agent)
        .filter(Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID, Agent.slug == "admin")
        .first()
    )

    service = TaskService(db)

    for eco in ecosystems:
        try:
            primary = _pick_primary_agent(db, eco)
            if not primary:
                results["skipped_no_primary"] += 1
                logger.info(
                    "memory bootstrap: skip %s (no primary agent)", eco.slug
                )
                continue

            if not _agent_has_memory_write_capability(primary):
                results["skipped_no_capability"] += 1
                logger.info(
                    "memory bootstrap: skip %s (primary %s lacks memory write capability)",
                    eco.slug,
                    primary.slug,
                )
                continue

            prompts = _load_memory_bootstrap_prompts(eco.slug)
            if not prompts:
                results["skipped_no_prompts"] += 1
                logger.info(
                    "memory bootstrap: skip %s (no memory_bootstrap_prompts in ecosystem.yaml)",
                    eco.slug,
                )
                continue

            task_id = f"ecosystem_memory_bootstrap_{eco.id}"
            scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=2)

            description = _format_memory_only_task_description(eco, primary, prompts)

            create_result = service.create_task(
                task_id=task_id,
                task_type="ecosystem_memory_bootstrap",
                dedupe_strategy=DedupeStrategy.TASK_ID,
                ecosystem_id=eco.id,
                created_by="system",
                created_by_agent_id=admin_agent.id if admin_agent else None,
                provider="system",
                action_type="agent_conversation",
                description=description,
                target_agent_id=primary.id,
                scheduled_for=scheduled_for,
                status="scheduled",
                priority="normal",
                task_category="ecosystem_operations",
                function_name="execute_agent_task",
                function_params={
                    "target_agent_id": primary.id,
                    "target_agent_name": primary.name,
                    "task_type": "ecosystem_memory_bootstrap",
                },
                input_data={
                    "agent_id": primary.id,
                    "target_agent_id": primary.id,
                    "target_agent_name": primary.name,
                    "conversation_type": "agent-task",
                    "seeded_bootstrap": True,
                    "bootstrap_kind": "ecosystem_memory_bootstrap",
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                    "prompt_count": len(prompts),
                },
                max_retries=2,
                retry_delay=180,
                execution_timeout=600,
            )

            if create_result.skipped:
                results["skipped_already_exists"] += 1
                results["tasks"].append(
                    {
                        "ecosystem_id": eco.id,
                        "ecosystem_slug": eco.slug,
                        "target_agent_id": primary.id,
                        "task_id": (
                            create_result.task.task_id
                            if create_result.task
                            else task_id
                        ),
                        "status": "skipped_existing",
                    }
                )
                continue

            if not create_result.created or not create_result.task:
                raise ValueError(
                    f"Failed to create memory bootstrap task: {create_result.skip_reason}"
                )

            results["created"] += 1
            results["tasks"].append(
                {
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                    "target_agent_id": primary.id,
                    "task_id": create_result.task.task_id,
                    "status": "created",
                    "prompt_count": len(prompts),
                    "scheduled_for": scheduled_for.isoformat(),
                }
            )
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error(
                "memory bootstrap: failed for %s: %s",
                getattr(eco, "slug", "<unknown>"),
                e,
                exc_info=True,
            )
            results["errors"].append(
                {
                    "ecosystem_id": getattr(eco, "id", None),
                    "ecosystem_slug": getattr(eco, "slug", None),
                    "error": str(e),
                }
            )

    return results
