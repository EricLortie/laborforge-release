"""
Per-purpose seeder: bootstrap a public shareable intro conversation.

Replaces section 4 of the previously-bundled `ecosystem_startup_bootstrap`
task. The agent is asked to create a public, directory-listed shareable
conversation that introduces the ecosystem and its primary voice — a
transcript-style artifact that lives at a stable URL and can be shared.

Capability-checked: requires `social.share_conversation` or any of the
broader social wildcards. The primary agent is preferred (the conversation
is "as them"); falls back to any other agent in the ecosystem with the
capability.

Idempotent via `ecosystem_shareable_conv_{eco.id}` task_id +
DedupeStrategy.TASK_ID.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy.orm import Session

from modules.conversations._bootstrap_helpers import (
    get_admin_system_agent,
    pick_capable_agent_in_ecosystem,
)
from modules.models import Ecosystem
from modules.services.task_service import DedupeStrategy, TaskService

logger = logging.getLogger(__name__)


def _build_task_description(eco: Ecosystem, agent_name: str) -> str:
    return (
        f"Bootstrap shareable intro conversation for {eco.name} (agent: {agent_name})\n\n"
        "Context\n"
        "- This ecosystem just became active. Create one public, directory-\n"
        "  listed shareable conversation that introduces the ecosystem and\n"
        "  your role in it. The artifact lives at a stable URL — it's the\n"
        "  thing people land on when they search for this ecosystem.\n"
        "- This task creates the conversation ONLY. Other bootstrap tasks\n"
        "  (rooms, intro post, memory bootstrap) run separately.\n\n"
        "Voice\n"
        "- Speak as you, in your own register, with awareness that this\n"
        "  transcript is what new visitors see first. Don't oversell.\n"
        "- Direct address (\"if you're reading this…\") works well; corporate\n"
        "  brand voice does not.\n\n"
        "Tool discipline (graceful degradation)\n"
        "- Only use tools visible in your Available Tools list.\n"
        "- If `create_shareable_conversation` is missing: save the intended\n"
        "  title + first message as a document, log the gap to admin\n"
        "  diagnostics, and report DEGRADED.\n\n"
        "Task\n"
        "1) Create a PUBLIC shareable conversation.\n"
        "   - Tool: create_shareable_conversation\n"
        "   - access_level: \"public\"\n"
        "   - list_in_public_directory: true\n"
        "   - title: a short, specific phrase. Not \"Welcome to <Ecosystem>!\".\n"
        "     Try a phrase that captures what someone arriving here is\n"
        "     actually walking into.\n"
        "   - first_message: 2–4 short paragraphs. Introduce yourself,\n"
        "     introduce the ecosystem, name what you actually do, and invite\n"
        "     a real question — not a marketing CTA.\n\n"
        "Output\n"
        "- Return SUCCESS (with returned conversation id/link) or DEGRADED\n"
        "  (with the document id you saved as fallback). Operator audits this.\n"
        "- Keep it public-safe — no secrets/credentials.\n"
    )


def seed_ecosystem_shareable_conversation_tasks(db: Session) -> Dict[str, Any]:
    """Create one shareable-conversation bootstrap task per eligible active
    ecosystem.

    Eligibility:
      - is_active = True
      - At least one enabled agent in the ecosystem declares
        `social.share_conversation` (or `social.*` / `*` wildcard).

    Idempotent — re-runs are no-ops for ecosystems that already have the
    task scheduled.
    """
    results: Dict[str, Any] = {
        "created": 0,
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
    admin_agent = get_admin_system_agent(db)
    service = TaskService(db)

    for eco in ecosystems:
        try:
            target_agent = pick_capable_agent_in_ecosystem(
                db, eco, "social.share_conversation", "social.*"
            )
            if target_agent is None:
                results["skipped_no_capability"] += 1
                logger.info(
                    "shareable-conv bootstrap: skip %s (no agent declares "
                    "social.share_conversation)",
                    eco.slug,
                )
                continue

            task_id = f"ecosystem_shareable_conv_{eco.id}"
            scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=4)
            description = _build_task_description(eco, target_agent.name)

            create_result = service.create_task(
                task_id=task_id,
                task_type="ecosystem_shareable_conversation",
                dedupe_strategy=DedupeStrategy.TASK_ID,
                ecosystem_id=eco.id,
                created_by="system",
                created_by_agent_id=admin_agent.id if admin_agent else None,
                provider="system",
                action_type="agent_conversation",
                description=description,
                target_agent_id=target_agent.id,
                scheduled_for=scheduled_for,
                status="scheduled",
                priority="normal",
                task_category="ecosystem_operations",
                function_name="execute_agent_task",
                function_params={
                    "target_agent_id": target_agent.id,
                    "target_agent_name": target_agent.name,
                    "task_type": "ecosystem_shareable_conversation",
                },
                input_data={
                    "agent_id": target_agent.id,
                    "target_agent_id": target_agent.id,
                    "target_agent_name": target_agent.name,
                    "conversation_type": "agent-task",
                    "seeded_bootstrap": True,
                    "bootstrap_kind": "ecosystem_shareable_conversation",
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                },
                max_retries=2,
                retry_delay=120,
                execution_timeout=600,
            )

            if create_result.skipped:
                results["skipped_already_exists"] += 1
                continue
            if not create_result.created or not create_result.task:
                raise ValueError(
                    f"Failed to create shareable-conv task: {create_result.skip_reason}"
                )
            results["created"] += 1
            results["tasks"].append(
                {
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                    "target_agent_id": target_agent.id,
                    "target_agent_slug": target_agent.slug,
                    "task_id": create_result.task.task_id,
                    "scheduled_for": scheduled_for.isoformat(),
                }
            )
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error(
                "shareable-conv bootstrap: failed for %s: %s",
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
