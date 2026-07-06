"""
Per-purpose seeder: bootstrap private + public social rooms.

Replaces sections 1–2 of the previously-bundled `ecosystem_startup_bootstrap`
task. Capability-checked: only assigned to ecosystems where (a) social is
enabled in settings AND (b) some agent in the ecosystem actually has
`social.create_room` (or a wildcard parent) in its declared capabilities.

If the primary agent doesn't declare the capability, a different agent in
the same ecosystem who does is picked instead — fixing the prior failure
mode where admin was being asked to create rooms but didn't have the tool.

Idempotent via `ecosystem_social_rooms_bootstrap_{eco.id}` task_id +
DedupeStrategy.TASK_ID. Safe to call multiple times (and from runtime
ecosystem-create or a periodic self-heal beat task).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy.orm import Session

from modules.conversations._bootstrap_helpers import (
    agent_has_capability,
    get_admin_system_agent,
    pick_capable_agent_in_ecosystem,
)
from modules.models import Ecosystem
from modules.services.task_service import DedupeStrategy, TaskService

logger = logging.getLogger(__name__)


def _social_enabled(eco: Ecosystem) -> bool:
    """True if the ecosystem opted into social features."""
    if not isinstance(getattr(eco, "settings", None), dict):
        return False
    social_cfg = eco.settings.get("social") or {}
    if not isinstance(social_cfg, dict):
        return False
    return bool(social_cfg.get("enabled"))


def _build_task_description(eco: Ecosystem, agent_name: str) -> str:
    return (
        f"Bootstrap social rooms for {eco.name} (agent: {agent_name})\n\n"
        "Context\n"
        "- This ecosystem just became active and needs its public surfaces.\n"
        "- This task creates the room scaffolding ONLY. Other bootstrap tasks\n"
        "  (intro post, shareable conversation, memory bootstrap) run separately.\n\n"
        "Tool discipline (graceful degradation)\n"
        "- Only use tools visible in your Available Tools list. Don't guess names.\n"
        "- If `create_social_room` is missing: save both intended payloads as\n"
        "  documents (e.g. via create_document_file) titled descriptively, log\n"
        "  the gap to admin diagnostics, and report DEGRADED in your final\n"
        "  response. Do not stop.\n\n"
        "Tasks\n"
        "1) PRIVATE member room (ecosystem members + agents)\n"
        "   - Tool: create_social_room\n"
        "   - Suggested parameters:\n"
        "     - slug: \"members\"\n"
        "     - display_name: \"Members Lounge\"\n"
        "     - visibility_policy: {discover: \"ecosystem_members\", join: \"ecosystem_members\", post: \"ecosystem_members\", reply: \"ecosystem_members\"}\n"
        "   - You may rename or rescope to fit this ecosystem's voice.\n\n"
        "2) PUBLIC room (discoverable; auth required to join/post)\n"
        "   - Tool: create_social_room\n"
        "   - Suggested parameters:\n"
        "     - slug: \"lobby\"\n"
        "     - display_name: \"Public Lobby\"\n"
        "     - visibility_policy: {discover: \"public\", join: \"authenticated_any\", post: \"authenticated_any\", reply: \"authenticated_any\"}\n\n"
        "Output\n"
        "- For each room, report SUCCESS (with returned room id/link) or\n"
        "  DEGRADED (with the document id you saved as fallback). Operator\n"
        "  audits this.\n"
        "- Keep it public-safe — no secrets/credentials in payloads.\n"
    )


def seed_ecosystem_social_rooms_bootstrap_tasks(db: Session) -> Dict[str, Any]:
    """Create one social-rooms bootstrap task per eligible active ecosystem.

    Eligibility:
      - is_active = True
      - settings.social.enabled = True
      - At least one enabled agent in the ecosystem declares
        `social.create_room` (or `social.*` / `*` wildcard).

    Idempotent — re-runs are no-ops for ecosystems that already have the
    task scheduled (deterministic task_id + DedupeStrategy.TASK_ID).
    """
    results: Dict[str, Any] = {
        "created": 0,
        "skipped_no_social": 0,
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
            if not _social_enabled(eco):
                results["skipped_no_social"] += 1
                continue

            target_agent = pick_capable_agent_in_ecosystem(
                db, eco, "social.create_room", "social.*"
            )
            if target_agent is None:
                results["skipped_no_capability"] += 1
                logger.info(
                    "social-rooms bootstrap: skip %s (no agent declares social.create_room)",
                    eco.slug,
                )
                continue

            task_id = f"ecosystem_social_rooms_bootstrap_{eco.id}"
            scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=2)
            description = _build_task_description(eco, target_agent.name)

            create_result = service.create_task(
                task_id=task_id,
                task_type="ecosystem_social_rooms_bootstrap",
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
                    "task_type": "ecosystem_social_rooms_bootstrap",
                },
                input_data={
                    "agent_id": target_agent.id,
                    "target_agent_id": target_agent.id,
                    "target_agent_name": target_agent.name,
                    "conversation_type": "agent-task",
                    "seeded_bootstrap": True,
                    "bootstrap_kind": "ecosystem_social_rooms_bootstrap",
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
                    f"Failed to create social-rooms task: {create_result.skip_reason}"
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
                "social-rooms bootstrap: failed for %s: %s",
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
