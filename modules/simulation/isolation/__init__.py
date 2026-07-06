"""
Multi-Tenant Isolation Simulation Engine

Tests ecosystem isolation and permission boundaries:
- Data isolation between ecosystems
- Cross-ecosystem access prevention
- Permission boundary enforcement
- Cascading permissions validation
"""

from modules.simulation.isolation.engine import IsolationSimulationEngine

__all__ = ["IsolationSimulationEngine"]
