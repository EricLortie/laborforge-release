"""
Ecosystem Activation Orchestrator
==================================

Single entrypoint that runs every per-purpose ecosystem-bootstrap seeder
against every active ecosystem. The seeders themselves are idempotent
(deterministic task_ids + DedupeStrategy.TASK_ID), so calling this on a
mixed state — some ecosystems already bootstrapped, some not — converges
cleanly to "every active ecosystem has every purpose-task scheduled exactly
once."

Design intent: the platform should treat ecosystem activation as a
LIFECYCLE EVENT, not a seed-time hook. An ecosystem becomes active because:

  - `lf reset` ran the YAML seeder (the original path).
  - A new tenant was created via API (a future ecosystem-create endpoint).
  - An ecosystem was forked from a parent.
  - An ecosystem moved is_active=False -> True after a degradation recovery.

In all four cases the right next action is the same: run every per-purpose
bootstrap that hasn't run yet for that ecosystem. This function is that
"right next action," and it doesn't care which trigger called it.

Usage:
    from modules.conversations.bootstrap_orchestrator import bootstrap_active_ecosystems

    # From the seed flow (existing — see scripts/seed/run_seed.py)
    bootstrap_active_ecosystems(db)

    # From a future ecosystem-create API endpoint:
    @router.post("/ecosystems")
    def create_ecosystem(...):
        eco = service.create(...)
        bootstrap_active_ecosystems(db)  # <-- only the new eco gets work
        return eco

    # From a periodic Celery beat task (safety net):
    @celery_app.task
    def hourly_bootstrap_self_heal():
        with SessionLocal() as db:
            bootstrap_active_ecosystems(db)

Why this isn't just a single bundled task: each per-purpose seeder is
capability-checked and fail-isolated. A tool-availability problem in the
public-surfaces bootstrap can't block memory bootstrap, and vice versa.
Adding a new purpose (intro post, shareable conversation, knowledge-graph
priming, etc.) is a new file in modules/conversations/ + a new line in
the registry below — no changes to the seed flow or callers.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Per-purpose seeder registry. Each entry is (display_name, callable).
# Callable signature: (db: Session) -> Dict[str, Any] of summary results.
# Order matters: earlier seeders are expected to produce DB state that
# later seeders may depend on (e.g., agent rows, ecosystem rows). The
# current order matches the historical seed-flow order.
def _registered_purpose_seeders() -> List[tuple]:
    """Late-bind seeder imports so the orchestrator module is cheap to
    import (no DB / Celery dependencies pulled in at import time).

    Each seeder is independent and capability-checked: if the ecosystem
    doesn't have an agent with the relevant capability, that purpose is
    skipped (with a logged reason). Order matters insofar as later seeders
    may want to reference earlier ones' artifacts in agent reasoning, but
    each is self-contained — none CHAIN on each other's success.
    """
    from modules.conversations.ecosystem_assistant_orientation_task_seeder import (
        seed_ecosystem_assistant_orientation_tasks,
    )
    from modules.conversations.ecosystem_intro_post_task_seeder import (
        seed_ecosystem_intro_post_tasks,
    )
    from modules.conversations.ecosystem_memory_bootstrap_task_seeder import (
        seed_ecosystem_memory_bootstrap_tasks,
    )
    from modules.conversations.ecosystem_shareable_conversation_task_seeder import (
        seed_ecosystem_shareable_conversation_tasks,
    )
    from modules.conversations.ecosystem_social_rooms_bootstrap_task_seeder import (
        seed_ecosystem_social_rooms_bootstrap_tasks,
    )

    return [
        # Memory first — even with no public surfaces, an ecosystem still
        # benefits from its agents grounding their durable context.
        ("ecosystem_memory_bootstrap_tasks", seed_ecosystem_memory_bootstrap_tasks),
        # Orientation — opt-in (settings.assistant_orientation). The public
        # assistant actively pieces together an understanding of its principal
        # (RAG across partner ecosystems + synthesis with its backstage twin)
        # and persists a shared principal dossier. No-op unless opted in.
        ("ecosystem_assistant_orientation_tasks", seed_ecosystem_assistant_orientation_tasks),
        # Public surfaces — each is independent and capability-checked.
        ("ecosystem_social_rooms_bootstrap_tasks", seed_ecosystem_social_rooms_bootstrap_tasks),
        ("ecosystem_intro_post_tasks", seed_ecosystem_intro_post_tasks),
        ("ecosystem_shareable_conversation_tasks", seed_ecosystem_shareable_conversation_tasks),
        # To add a new bootstrap purpose: write a new seeder following the
        # pattern in ecosystem_intro_post_task_seeder.py (capability-check
        # via _bootstrap_helpers, deterministic task_id + DedupeStrategy.
        # TASK_ID, focused single-purpose task description), then add a
        # line here. Callers (seed flow, ecosystem-create endpoint, beat
        # task) get the new purpose for free.
    ]


def bootstrap_active_ecosystems(db: Session) -> Dict[str, Any]:
    """Run every registered per-purpose bootstrap seeder.

    Each seeder is responsible for:
      - Iterating active ecosystems internally.
      - Skipping ecosystems whose primary agent lacks the relevant
        capability.
      - Skipping ecosystems that already have the per-purpose task
        scheduled (idempotency via deterministic task_id).

    A failure in one seeder does NOT abort the others — each seeder runs
    inside its own try/except and the orchestrator records the error.

    Returns a dict shaped like:

        {
          "ecosystem_startup_tasks": {<seeder summary>},
          "ecosystem_memory_bootstrap_tasks": {<seeder summary>},
          ...
          "_orchestrator": {
            "ran": ["ecosystem_startup_tasks", ...],
            "errored": [{"name": ..., "error": ...}, ...],
            "purposes_total": int,
            "purposes_succeeded": int,
            "purposes_errored": int,
          }
        }
    """
    results: Dict[str, Any] = {}
    ran: List[str] = []
    errored: List[Dict[str, Any]] = []

    for name, fn in _registered_purpose_seeders():
        logger.info("[bootstrap] running per-purpose seeder: %s", name)
        try:
            seeder_result = fn(db)
            results[name] = seeder_result
            ran.append(name)
            logger.info(
                "[bootstrap] %s ok: created=%s skipped=%s errors=%s",
                name,
                seeder_result.get("created", 0)
                if isinstance(seeder_result, dict)
                else "?",
                # Different seeders use different "skipped_*" keys; just
                # report total non-error count for readability.
                _count_skipped(seeder_result),
                len(seeder_result.get("errors", []))
                if isinstance(seeder_result, dict)
                else "?",
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "[bootstrap] %s failed: %s", name, exc, exc_info=True
            )
            errored.append({"name": name, "error": str(exc)})
            results[name] = {"error": str(exc)}
            # IMPORTANT: rollback to avoid poisoning subsequent seeders.
            try:
                db.rollback()
            except Exception:
                pass

    results["_orchestrator"] = {
        "ran": ran,
        "errored": errored,
        "purposes_total": len(ran) + len(errored),
        "purposes_succeeded": len(ran),
        "purposes_errored": len(errored),
    }
    return results


def _count_skipped(result: Any) -> int:
    """Sum any `skipped*` keys in a seeder's result dict."""
    if not isinstance(result, dict):
        return 0
    total = 0
    for k, v in result.items():
        if k.startswith("skipped") and isinstance(v, int):
            total += v
    return total
