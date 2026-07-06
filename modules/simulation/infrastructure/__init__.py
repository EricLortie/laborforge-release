"""
Infrastructure Failure Simulation Engine

Tests behavior under infrastructure failures:
- Redis unavailability
- Database connection issues
- Celery worker death
- Network partitions
"""

from modules.simulation.infrastructure.engine import InfrastructureSimulationEngine

__all__ = ["InfrastructureSimulationEngine"]
