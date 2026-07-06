"""Facet builders. Importing this package registers all built-in facets."""

from modules.federation.posture import registry
from modules.federation.posture.facets.governance_agents import (
    GovernanceAgentsFacetBuilder,
)

registry.register(GovernanceAgentsFacetBuilder())

__all__ = ["GovernanceAgentsFacetBuilder"]
