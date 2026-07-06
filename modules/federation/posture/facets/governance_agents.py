"""
``governance_agents`` facet builder.

Enumerates the node's governance/oversight agents (per the config-driven role
registry), with each agent's live state (active, default branch) and its
verifiable package provenance (the embedded platform-signed manifest).

Identification is entirely config-driven — no agent names are hardcoded here.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

from modules.federation.posture.base import FacetBuilder, FacetBuildContext
from modules.federation.posture.manifests import ManifestIndex
from modules.federation.posture.roles import load_governance_roles
from modules.federation.posture.schema import (
    FACET_GOVERNANCE_AGENTS,
    GOVERNANCE_AGENTS_SCHEMA_VERSION,
    GovernanceAgentEntry,
    GovernanceAgentsFacetData,
    PostureFacet,
)

logger = logging.getLogger(__name__)

# Degradation statuses that mean the agent is NOT serving. "degraded" is
# reported but still counts as active (reduced, not off).
_INACTIVE_STATUSES = {"disabled", "maintenance"}


class GovernanceAgentsFacetBuilder(FacetBuilder):
    facet_type = FACET_GOVERNANCE_AGENTS
    schema_version = GOVERNANCE_AGENTS_SCHEMA_VERSION

    def build(self, ctx: FacetBuildContext) -> Optional[PostureFacet]:
        from modules.models import Agent, DegradationState, Ecosystem

        roles = load_governance_roles()
        if not roles:
            # No governance vocabulary configured → emit an empty, honest facet
            # rather than nothing, so a peer can distinguish "none" from "facet
            # absent".
            data = GovernanceAgentsFacetData()
            return PostureFacet(self.facet_type, self.schema_version, data.to_dict())

        db = ctx.db

        # Agent-scope degradation: {agent_id: status}
        degradation: Dict[int, str] = {}
        try:
            for entity_id, status in (
                db.query(DegradationState.entity_id, DegradationState.status)
                .filter(DegradationState.scope == "agent")
                # Only ACTIVE degradations belong in the signed posture. A row
                # whose recovered_at is set has recovered — publishing it as
                # degraded (on stale status) would mis-report an agent's health
                # on a public attestation surface. `recovered_at IS NULL` is the
                # source-of-truth predicate (the degradation status invariant).
                .filter(DegradationState.recovered_at.is_(None))
                .all()
            ):
                if entity_id is not None:
                    degradation[int(entity_id)] = status
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("posture: could not read agent degradation: %s", e)

        # Ecosystem id -> slug
        eco_slug: Dict[int, str] = {}
        try:
            for eco_id, slug in db.query(Ecosystem.id, Ecosystem.slug).all():
                eco_slug[int(eco_id)] = slug
        except Exception:  # pragma: no cover - defensive
            pass

        # Candidate scan. Governance roles are narrow; matching needs the live
        # capabilities/tags/slug, so we scan agents and filter in Python. At
        # current scale this is fine; if the agent population grows large this
        # is the place to add a capability/tag index.
        index = ManifestIndex()
        entries: List[GovernanceAgentEntry] = []
        roles_present: set = set()

        for agent in db.query(Agent).all():
            caps = list(agent.capabilities or [])
            tags = list(agent.tags or [])
            matched = [
                r.role
                for r in roles
                if r.matches(slug=agent.slug, capabilities=caps, tags=tags)
            ]
            if not matched:
                continue

            status = degradation.get(int(agent.id), "healthy")
            active = bool(agent.is_active) and status not in _INACTIVE_STATUSES

            entries.append(
                GovernanceAgentEntry(
                    slug=agent.slug,
                    canonical_id=agent.canonical_id,
                    display_name=agent.name,
                    ecosystem=eco_slug.get(agent.ecosystem_id)
                    if agent.ecosystem_id
                    else None,
                    roles=sorted(matched),
                    capabilities=caps,
                    is_platform_agent=bool(agent.is_platform_agent),
                    active=active,
                    degradation_status=status,
                    default_branch=agent.forked_from_id is None,
                    provenance=index.provenance(agent.slug),
                )
            )
            roles_present.update(matched)

        # Deterministic ordering so the signed document is stable.
        entries.sort(key=lambda e: e.slug)

        data = GovernanceAgentsFacetData(
            roles_present=sorted(roles_present),
            agents=entries,
        )
        return PostureFacet(self.facet_type, self.schema_version, data.to_dict())
