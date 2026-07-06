"""
Degradation Cascade Simulation Engine

Tests platform degradation behavior:
- How failures propagate (agent → ecosystem → platform)
- Auto-recovery timing and behavior
- Circuit breaker patterns at different levels
- Graceful degradation modes
"""

from modules.simulation.degradation.engine import DegradationSimulationEngine

__all__ = ["DegradationSimulationEngine"]
