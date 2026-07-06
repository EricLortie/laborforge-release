"""
Ecosystem Startup Task Seeder — DEPRECATED SHIM
================================================

This module previously created a bundled `ecosystem_startup_bootstrap` task
that asked one agent (the primary) to do four unrelated jobs in sequence:
private member room, public room, public post, public shareable conversation.

That bundled approach had three problems:
  1. The primary agent often didn't have the create_social_room /
     create_post / create_shareable_conversation tools in their surface,
     so the task stopped at the first missing tool — confirmed in live DB
     conversations 100/101/102 from the May 3 reset (3/3 failed silently).
  2. Bundling meant a single missing tool blocked unrelated work — memory
     bootstrap was section 5 and never ran for any ecosystem.
  3. The "platform asks one agent to do everything" pattern doesn't scale
     to runtime-created ecosystems where the primary may have completely
     different capabilities.

Each section now lives in its own per-purpose seeder, each capability-
checked and independent:
  - ecosystem_memory_bootstrap_task_seeder        (memory)
  - ecosystem_social_rooms_bootstrap_task_seeder  (rooms 1+2 of the bundle)
  - ecosystem_intro_post_task_seeder              (section 3 of the bundle)
  - ecosystem_shareable_conversation_task_seeder  (section 4 of the bundle)

All four are registered in `bootstrap_orchestrator._registered_purpose_seeders()`
and run via `bootstrap_active_ecosystems(db)` — the canonical entrypoint.

Backwards-compat: the helpers `_load_memory_bootstrap_prompts` and
`_pick_primary_agent` are still importable from this module for any
external code that referenced them; they delegate to the canonical
locations now (`_bootstrap_helpers` and `ecosystem_memory_bootstrap_task_seeder`).
The old `seed_ecosystem_startup_tasks(db)` function returns a no-op result
and emits a deprecation log line.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Backward-compat re-exports. New code should import directly from the
# canonical locations in `_bootstrap_helpers`.
from modules.conversations._bootstrap_helpers import (  # noqa: E402, F401
    load_memory_bootstrap_prompts as _load_memory_bootstrap_prompts,
    pick_capable_agent_in_ecosystem as _pick_capable_agent_in_ecosystem,
    pick_primary_agent as _pick_primary_agent,
)


def seed_ecosystem_startup_tasks(db: Session) -> Dict[str, Any]:
    """DEPRECATED. The bundled `ecosystem_startup_bootstrap` task has been
    split into per-purpose seeders. Call
    `modules.conversations.bootstrap_orchestrator.bootstrap_active_ecosystems(db)`
    instead — it runs every per-purpose seeder in the correct order.

    This function is preserved as a no-op shim so any caller that still
    imports `seed_ecosystem_startup_tasks` doesn't crash. It emits a
    deprecation warning the first time it's invoked.
    """
    if not getattr(seed_ecosystem_startup_tasks, "_warned", False):
        logger.warning(
            "seed_ecosystem_startup_tasks is deprecated; call "
            "bootstrap_orchestrator.bootstrap_active_ecosystems(db) instead. "
            "This shim returns no-op results."
        )
        seed_ecosystem_startup_tasks._warned = True  # type: ignore[attr-defined]
    return {
        "deprecated": True,
        "message": (
            "Replaced by per-purpose seeders run via "
            "bootstrap_orchestrator.bootstrap_active_ecosystems(db). "
            "See modules/conversations/ecosystem_*_task_seeder.py."
        ),
        "created": 0,
        "skipped": 0,
        "errors": [],
        "tasks": [],
    }
