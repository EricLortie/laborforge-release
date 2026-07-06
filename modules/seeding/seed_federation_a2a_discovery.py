"""Post-seed A2A public discovery exposure for federation.

Curated ecosystems publish selected agents via /a2a/v1/skills so federated
peers can discover and (when trusted) invoke them.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)

# Public-facing tenants + representative agents for federation demos.
DEFAULT_A2A_EXPOSURE: Dict[str, List[str]] = {
    "social": ["the-host", "the-concierge", "the-connector"],
    "brand": ["the-manager", "the-communicator"],
    "athenaeum": ["latchmere-finch", "wormwood-fyffe", "quilter-marchbanks"],
}


def _resolve_agent_ids(db, ecosystem_id: int, slugs: List[str]) -> Tuple[List[int], List[str]]:
    ids: List[int] = []
    missing: List[str] = []
    from modules.models import Agent

    for slug in slugs:
        agent = (
            db.query(Agent)
            .filter(Agent.ecosystem_id == ecosystem_id, Agent.slug == slug, Agent.enabled == True)
            .first()
        )
        if agent:
            ids.append(agent.id)
        else:
            missing.append(slug)
    return ids, missing


def seed_federation_a2a_discovery(
    db,
    *,
    targets: Dict[str, List[str]] | None = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Enable a2a_public_discovery for curated ecosystems. Fail-open, idempotent."""
    from modules.models import Agent, Ecosystem

    targets = targets or DEFAULT_A2A_EXPOSURE
    summary: Dict[str, Any] = {"updated": [], "skipped": [], "errors": []}

    for eco_slug, agent_slugs in targets.items():
        eco = (
            db.query(Ecosystem)
            .filter(Ecosystem.slug == eco_slug, Ecosystem.is_active == True)
            .first()
        )
        if not eco:
            summary["skipped"].append({"slug": eco_slug, "reason": "ecosystem not found"})
            continue

        agent_ids, missing = _resolve_agent_ids(db, eco.id, agent_slugs)
        if not agent_ids:
            summary["errors"].append(
                {"slug": eco_slug, "reason": "no matching agents", "missing_slugs": missing}
            )
            continue

        if eco.a2a_public_discovery and set(eco.a2a_public_agent_ids or []) == set(agent_ids):
            summary["skipped"].append({"slug": eco_slug, "reason": "already configured"})
            continue

        eco.a2a_public_discovery = True
        eco.a2a_public_agent_ids = agent_ids
        agents = db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
        summary["updated"].append(
            {
                "ecosystem": eco_slug,
                "ecosystem_id": eco.id,
                "agents": [{"id": a.id, "slug": a.slug, "name": a.name} for a in agents],
                "missing_slugs": missing,
            }
        )
        if not dry_run:
            db.commit()
        else:
            db.rollback()

    if not dry_run and summary["updated"]:
        try:
            from modules.protocols.a2a.generator import A2ACardGenerator

            gen = A2ACardGenerator(db, "")
            published = gen._collect_public_agents()
            summary["a2a_publishable_count"] = len(published)
            logger.info("[FED_A2A] %s agents publishable via A2A", len(published))
        except Exception as exc:
            logger.warning("[FED_A2A] publishable count check failed: %s", exc)

    return summary
