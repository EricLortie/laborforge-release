"""Donated key pool — periodic health/recovery beat (Phase 4).

Re-probes DOWN donated keys (exhausted / auth_failed) across every ecosystem's
pool and reactivates the ones that now pass — so a key knocked out by a
transient probe blip (see ``ProviderKeyPoolService.active_validated_key``)
recovers without an operator, and a refunded / topped-up key comes back
automatically.

Deterministic + LLM-free: each check is one OpenRouter ``/credits`` GET. Cheap
by design — it only probes keys that are currently DOWN, so a fully-healthy pool
fires ZERO probes. Recovery-only: it never demotes an active key (the live
failover path already drops dead keys on use). See
docs/architecture/DONATED_KEY_POOL.md.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)


def health_check_donated_key_pools_sync(db) -> Dict[str, Any]:
    """Iterate every ecosystem that has pool keys and run the recovery probe.
    Returns a structured summary for the worker log. One ecosystem's failure
    never aborts the sweep."""
    from modules.models import ProviderKeyPool
    from modules.services.provider_key_pool_service import ProviderKeyPoolService

    eco_ids = [row[0] for row in db.query(ProviderKeyPool.ecosystem_id).distinct().all()]
    total = checked = reactivated = 0
    per_eco: Dict[int, Dict[str, int]] = {}
    for eco_id in eco_ids:
        try:
            summary = ProviderKeyPoolService(db, eco_id).health_check()
        except Exception as e:
            logger.warning(
                "donated_key_pool health_check failed for ecosystem %s: %s", eco_id, e
            )
            continue
        per_eco[eco_id] = summary
        total += summary["total"]
        checked += summary["checked"]
        reactivated += summary["reactivated"]
    return {
        "ecosystems": len(eco_ids),
        "keys_total": total,
        "probed": checked,
        "reactivated": reactivated,
        "per_ecosystem": per_eco,
    }


# ---------------------------------------------------------------------------
# Celery task wrapper
# ---------------------------------------------------------------------------

try:
    from modules.celery_app import celery_app
except Exception:
    celery_app = None  # type: ignore[assignment]


if celery_app is not None:

    @celery_app.task(
        name="modules.tasks.donated_key_pool_tasks.health_check_donated_key_pools",
        bind=True,
        max_retries=0,  # idempotent recovery probe; no need to retry
    )
    def health_check_donated_key_pools(self) -> Dict[str, Any]:  # noqa: D401
        """Periodic donated-key-pool recovery probe. Never raises — a probe
        failure is signal (the key stays down), not a bug."""
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            summary = health_check_donated_key_pools_sync(db)
            if summary.get("probed") or summary.get("reactivated"):
                logger.info(
                    "donated_key_pool health: ecosystems=%s keys=%s probed=%s reactivated=%s",
                    summary["ecosystems"], summary["keys_total"],
                    summary["probed"], summary["reactivated"],
                )
            return summary
        except Exception as e:
            logger.exception("donated_key_pool health_check outer error: %s", e)
            return {"error": str(e), "probed": 0}
        finally:
            db.close()
