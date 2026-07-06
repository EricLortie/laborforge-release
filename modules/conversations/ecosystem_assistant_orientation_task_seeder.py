"""
Ecosystem Assistant-Orientation Task Seeder
===========================================

Creates a one-time "coming online" task for an ecosystem's public assistant:
actively *orient* itself to the principal it represents and the place it works,
rather than relying on static seed memories alone. The assistant explores its
principal's body of work (RAG across its own ecosystem AND partner ecosystems
via `content_partner_ecosystems`), collaborates with its backstage counterpart
(`invoke_agent`) to synthesise, and persists a shared **principal dossier** as
ecosystem-institutional memory that every agent here can recall.

Why a one-shot bootstrap Task (not a recurring job / campaign):
  - It must run exactly ONCE on coming online, then never again — a recurring
    `cron + memory-gate` job is a permanent no-op cron. The deterministic
    task_id + DedupeStrategy.TASK_ID makes this idempotent: re-running on an
    already-oriented agent is a no-op.
  - It must NOT fight the activity-readiness deadlock invariant. Bootstrap
    tasks aren't gated by the provisioning gate, and `_execute_agent_task`
    skips (and defers) until the agent is actually available (enabled,
    post-consent) — so there's no chicken-and-egg with onboarding.
  - Activation lifecycle, not seed lifecycle: like the other per-purpose
    seeders it converges from `bootstrap_active_ecosystems(db)` (seed, fork,
    ecosystem-create, periodic self-heal).

Opt-in: only ecosystems that explicitly set `settings.assistant_orientation:
true` get this task. Dogfooded in `eric` first, spread to other tenants by
flipping the flag — the task body is principal-agnostic (the principal's
specifics come from RAG, not hardcoding).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.conversations._bootstrap_helpers import (
    pick_primary_agent as _pick_primary_agent,
)
from modules.models import Agent, Ecosystem
from modules.services.task_service import DedupeStrategy, TaskService

logger = logging.getLogger(__name__)

# Orientation needs the assistant to (a) explore content (RAG) and (b) persist
# a shared dossier. We gate on both — tasking an agent to orient when it can't
# read content or write memory is pointless. Wildcards (`content.*`, `memory.*`,
# `*`) satisfy the relevant half.
_CONTENT_SEARCH_CAPABILITIES = {"content.search", "content.read", "content.discover"}
_MEMORY_WRITE_CAPABILITIES = {"memory.persist", "memory.save", "memory.write"}


def _caps(agent: Agent) -> List[str]:
    raw = getattr(agent, "capabilities", None)
    if not raw:
        return []
    if isinstance(raw, str):
        import json as _json

        try:
            raw = _json.loads(raw)
        except Exception:
            return []
    if not isinstance(raw, (list, tuple)):
        return []
    return [c.strip() for c in raw if isinstance(c, str) and c.strip()]


def _has_capability(caps: List[str], specifics: set, category_prefix: str) -> bool:
    """True if `caps` satisfies one of `specifics`, the `<cat>.*` wildcard, or `*`."""
    for cap in caps:
        if cap in specifics:
            return True
        if cap == "*" or cap == f"{category_prefix}.*":
            return True
        if cap.startswith(f"{category_prefix}.") and cap.endswith(".*"):
            return True
    return False


def _agent_can_orient(agent: Agent) -> bool:
    """Conservative: the assistant must be able to read content AND write memory."""
    caps = _caps(agent)
    if not caps:
        return False
    return _has_capability(caps, _CONTENT_SEARCH_CAPABILITIES, "content") and _has_capability(
        caps, _MEMORY_WRITE_CAPABILITIES, "memory"
    )


def _ecosystem_opts_in(ecosystem: Ecosystem) -> bool:
    """Explicit opt-in via `settings.assistant_orientation: true` (non-cascading
    — we want only ecosystems that deliberately enabled this, not inheritance)."""
    settings = getattr(ecosystem, "settings", None) or {}
    if not isinstance(settings, dict):
        return False
    return bool(settings.get("assistant_orientation"))


def _format_orientation_task_description(ecosystem: Ecosystem, assistant: Agent) -> str:
    """Render the principal-agnostic 'coming online' orientation ritual."""
    lines: List[str] = []
    lines.append(f"Coming online — orientation for {assistant.name} in {ecosystem.name}.")
    lines.append("")
    lines.append(
        "You represent a principal (the person/entity this ecosystem exists for). The"
    )
    lines.append(
        "seed has given you a thin sketch. Before you do public-facing work, actually"
    )
    lines.append(
        "*understand* them — their body of work, their throughlines, their voice — and"
    )
    lines.append(
        "record a shared understanding your whole team can rely on. Do this ONCE."
    )
    lines.append("")
    lines.append("## STEP 1 — Skip if already done")
    lines.append(
        '- recall_agent_memory(category="orientation"). If you find a marker'
    )
    lines.append(
        '  "orientation_complete", reply "Already oriented." and STOP. Do nothing else.'
    )
    lines.append("")
    lines.append("## STEP 2 — Explore the principal's whole body of work")
    lines.append(
        "- Use rag_search_content to read widely. Your RAG automatically spans this"
    )
    lines.append(
        "  ecosystem AND its content-partner ecosystems, so search for the principal"
    )
    lines.append(
        "  across all of it: professional history and accomplishments, the platforms/"
    )
    lines.append(
        "  products they built, their published and creative writing, recurring themes."
    )
    lines.append(
        "- Also recall_agent_memory() for anything already captured. Note what's solid"
    )
    lines.append("  vs. thin, and where the through-lines are.")
    lines.append("")
    lines.append("## STEP 3 — Piece it together with your backstage counterpart")
    lines.append(
        "- Find your backstage/admin counterpart (list_ecosystem_agents — the agent"
    )
    lines.append(
        "  with diagnostics/admin tools and a similar remit to yours). If one exists,"
    )
    lines.append(
        "  invoke_agent them: share what you gathered and ask for a deep synthesis —"
    )
    lines.append(
        "  who the principal really is, the throughlines across their publications,"
    )
    lines.append(
        "  what matters to them, and what's uncertain or needs the principal to"
    )
    lines.append(
        "  confirm. Two of you piecing it together beats one. Incorporate their take."
    )
    lines.append(
        "- If there is no such counterpart, do the synthesis yourself and say so."
    )
    lines.append("")
    lines.append("## STEP 4 — Persist a shared understanding (institutional memory)")
    lines.append("- save_agent_memory(is_institutional=True ...) for BOTH of these so")
    lines.append("  every agent in this ecosystem can recall them:")
    lines.append(
        '    1. category="principal_dossier" — who the principal is, their body of'
    )
    lines.append(
        "       work and accomplishments, their themes and voice, how to represent"
    )
    lines.append(
        "       them well, and what NOT to assume. Concrete, citable, in your voice."
    )
    lines.append(
        '    2. category="ecosystem_orientation" — this place, the partner'
    )
    lines.append(
        "       publications you can draw on, and how you and your counterpart divide"
    )
    lines.append("       the work.")
    lines.append(
        '- Then save the marker: save_agent_memory(category="orientation",'
    )
    lines.append('  content="orientation_complete: <date> — <one-line summary>").')
    lines.append("")
    lines.append("## STEP 5 — Hand a summary to the principal")
    lines.append(
        '- save_report(title="Assistant orientation — {principal}", report_type='
    )
    lines.append(
        '  "orientation", content=<what you now understand, your confidence, and the'
    )
    lines.append(
        "  open questions you'd want the principal to confirm>). Keep it honest about")
    lines.append("  gaps — this is a review surface, not a victory lap.")
    lines.append("")
    lines.append("## STEP 6 — Reach out to the principal (patiently)")
    lines.append(
        "- If open_engagement is available to you, ALSO surface your understanding"
    )
    lines.append(
        "  to the principal as a patient engagement, so they can confirm or correct"
    )
    lines.append(
        "  it when they have a moment. Unlike a blocking approval it waits days and"
    )
    lines.append("  nudges gently on a business-day cadence; it never pesters or expires:")
    lines.append(
        "    1. Resolve the principal's user id: find_user (or list_ecosystem_members)."
    )
    lines.append(
        "    2. open_engagement(target_user_id=<principal>, conversation_id=<this"
    )
    lines.append(
        '       conversation\'s id>, ask_title="Confirm my read on you",'
    )
    lines.append(
        "       ask_summary=<your 2-3 most important open questions + your confidence>,"
    )
    lines.append(
        '       deadline_business_days=5, dedupe_key="orientation_confirm").'
    )
    lines.append(
        "  When they answer you'll be resumed to fold their corrections into memory."
    )
    lines.append(
        "  If open_engagement isn't available, the STEP 5 report is your reach-out."
    )
    lines.append("")
    lines.append("## OUTPUT")
    lines.append(
        "A short report: what you learned, whether your counterpart helped, the"
    )
    lines.append("memories you persisted, and the open questions for the principal.")
    return "\n".join(lines)


def seed_ecosystem_assistant_orientation_tasks(db: Session) -> Dict[str, Any]:
    """Seed the one-time assistant-orientation task for every opted-in ecosystem.

    Idempotent — deterministic `assistant_orientation_{agent.id}` task_id +
    DedupeStrategy.TASK_ID, so re-running is a no-op. Each ecosystem is checked
    independently and skipped (with a logged reason) when it hasn't opted in,
    has no primary assistant, or that assistant can't read content + write
    memory.
    """
    results: Dict[str, Any] = {
        "created": 0,
        "skipped_not_opted_in": 0,
        "skipped_no_primary": 0,
        "skipped_no_capability": 0,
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
            if not _ecosystem_opts_in(eco):
                results["skipped_not_opted_in"] += 1
                continue

            assistant = _pick_primary_agent(db, eco)
            if not assistant:
                results["skipped_no_primary"] += 1
                logger.info("assistant orientation: skip %s (no primary agent)", eco.slug)
                continue

            if not _agent_can_orient(assistant):
                results["skipped_no_capability"] += 1
                logger.info(
                    "assistant orientation: skip %s (primary %s lacks content.search + memory.persist)",
                    eco.slug,
                    assistant.slug,
                )
                continue

            task_id = f"assistant_orientation_{assistant.id}"
            scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=2)
            description = _format_orientation_task_description(eco, assistant)

            create_result = service.create_task(
                task_id=task_id,
                task_type="assistant_orientation_bootstrap",
                dedupe_strategy=DedupeStrategy.TASK_ID,
                ecosystem_id=eco.id,
                created_by="system",
                created_by_agent_id=admin_agent.id if admin_agent else None,
                provider="system",
                action_type="agent_conversation",
                description=description,
                target_agent_id=assistant.id,
                scheduled_for=scheduled_for,
                status="scheduled",
                priority="normal",
                task_category="ecosystem_operations",
                function_name="execute_agent_task",
                function_params={
                    "target_agent_id": assistant.id,
                    "target_agent_name": assistant.name,
                    "task_type": "assistant_orientation_bootstrap",
                },
                input_data={
                    "agent_id": assistant.id,
                    "target_agent_id": assistant.id,
                    "target_agent_name": assistant.name,
                    "conversation_type": "agent-task",
                    "seeded_bootstrap": True,
                    "bootstrap_kind": "assistant_orientation",
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                },
                max_retries=2,
                retry_delay=180,
                execution_timeout=900,
            )

            if create_result.skipped:
                results["skipped_already_exists"] += 1
                results["tasks"].append(
                    {
                        "ecosystem_id": eco.id,
                        "ecosystem_slug": eco.slug,
                        "target_agent_id": assistant.id,
                        "task_id": (
                            create_result.task.task_id if create_result.task else task_id
                        ),
                        "status": "skipped_existing",
                    }
                )
                continue

            if not create_result.created or not create_result.task:
                raise ValueError(
                    f"Failed to create assistant orientation task: {create_result.skip_reason}"
                )

            results["created"] += 1
            results["tasks"].append(
                {
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                    "target_agent_id": assistant.id,
                    "task_id": create_result.task.task_id,
                    "status": "created",
                    "scheduled_for": scheduled_for.isoformat(),
                }
            )
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error(
                "assistant orientation: failed for %s: %s",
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
