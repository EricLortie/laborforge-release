"""
Per-purpose seeder: bootstrap a public introductory post for the ecosystem.

Replaces section 3 of the previously-bundled `ecosystem_startup_bootstrap`
task. Capability-checked: assigned to whichever agent in the ecosystem
declares `social.post` (or a wildcard parent). Falls back to the primary
agent if they have it; otherwise picks any other enabled agent in the
ecosystem who does.

Idempotent via `ecosystem_intro_post_{eco.id}` task_id +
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
        f"Bootstrap intro post for {eco.name} (agent: {agent_name})\n\n"
        "Context\n"
        "- This ecosystem just became active. Write the first public post that\n"
        "  introduces it to anyone who arrives via /discover or social search.\n"
        "- This task creates the post ONLY. Other bootstrap tasks\n"
        "  (social rooms, shareable conversation, memory bootstrap) run separately.\n\n"
        "Voice\n"
        "- Match the ecosystem's register and your own persona. Don't write\n"
        "  in the platform's voice unless you ARE the platform's primary voice.\n"
        "- Concrete > generic. Specific over aspirational. Avoid SaaS-blog tone.\n\n"
        "Tool discipline (graceful degradation)\n"
        "- Only use tools visible in your Available Tools list.\n"
        "- If `create_post` is missing: save the intended post as a document\n"
        "  via your content tools, log the gap to admin diagnostics, report\n"
        "  DEGRADED in your final response, and stop.\n\n"
        "Task\n"
        "1) Create one PUBLIC introductory post.\n"
        "   - Tool: create_post\n"
        "   - visibility: \"public\"\n"
        "   - Include a short list of tags (2–5): ecosystem, purpose-or-theme,\n"
        "     register/voice marker, etc. Use what's accurate, not maximal.\n"
        "   - Length: a few short paragraphs is plenty. Don't write a manifesto.\n"
        "   - Address: a real reader landing on /discover. What do they need to\n"
        "     know about this place in 200 words?\n\n"
        "Output\n"
        "- Return SUCCESS (with the created post id/link) or DEGRADED (with the\n"
        "  document id you saved as fallback). Operator audits this.\n"
        "- Keep it public-safe — no secrets/credentials.\n"
    )


def seed_ecosystem_intro_post_tasks(db: Session) -> Dict[str, Any]:
    """Create one intro-post bootstrap task per eligible active ecosystem.

    Eligibility:
      - is_active = True
      - At least one enabled agent in the ecosystem declares
        `social.post` (or `social.*` / `*` wildcard).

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
                db, eco, "social.post", "social.*"
            )
            if target_agent is None:
                results["skipped_no_capability"] += 1
                logger.info(
                    "intro-post bootstrap: skip %s (no agent declares social.post)",
                    eco.slug,
                )
                continue

            task_id = f"ecosystem_intro_post_{eco.id}"
            scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=3)
            description = _build_task_description(eco, target_agent.name)

            create_result = service.create_task(
                task_id=task_id,
                task_type="ecosystem_intro_post",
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
                    "task_type": "ecosystem_intro_post",
                },
                input_data={
                    "agent_id": target_agent.id,
                    "target_agent_id": target_agent.id,
                    "target_agent_name": target_agent.name,
                    "conversation_type": "agent-task",
                    "seeded_bootstrap": True,
                    "bootstrap_kind": "ecosystem_intro_post",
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
                    f"Failed to create intro-post task: {create_result.skip_reason}"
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
                "intro-post bootstrap: failed for %s: %s",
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
