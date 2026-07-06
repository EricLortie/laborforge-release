"""
Federation Simulation Engine

Tests cross-instance federation capabilities:
- A2A Agent Card discovery
- Cross-instance communication
- Multi-environment linking (dev/staging/prod)
- Trust enforcement between peers
- Health and error resilience
"""

from modules.simulation.federation.engine import FederationSimulationEngine

__all__ = ["FederationSimulationEngine"]
