"""
Simulation Health Service

Provides simulation health status for integration with the integrity system.
Tracks simulation run history and computes health based on:
- Recency of simulation runs
- Pass rates across categories
- Critical failures
"""

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# Default thresholds
STALE_HOURS = 24  # Simulations older than this are considered stale
WARNING_PASS_RATE = 80  # Below this triggers warning
CRITICAL_PASS_RATE = 50  # Below this triggers critical


class SimulationHealthService:
    """
    Service for checking simulation health status.

    Used by:
    - Platform integrity checks (simulation_health check)
    - Diagnostics MCP server
    - Health API endpoints
    """

    def __init__(self):
        self._runner = None

    @property
    def runner(self):
        """Lazy-load the simulation runner."""
        if self._runner is None:
            from modules.simulation.runner import SimulationRunner
            self._runner = SimulationRunner()
        return self._runner

    def get_health_status(self) -> Dict[str, Any]:
        """
        Get comprehensive simulation health status.

        Returns:
            Dict with status, message, details, and recommendations
        """
        return self.runner.get_simulation_health()

    def check_for_integrity(self) -> Dict[str, Any]:
        """
        Get simulation health in a format suitable for integrity checks.

        Returns dict with:
        - status: "pass" | "warn" | "fail"
        - check_key: "simulation_health"
        - message: Human-readable status
        - details: Full health details
        - recommendations: List of suggested actions
        """
        health = self.get_health_status()

        # Map health status to integrity status
        status_map = {
            "healthy": "pass",
            "warning": "warn",
            "critical": "fail",
            "unknown": "warn",
        }

        integrity_status = status_map.get(health["status"], "warn")

        recommendations = []
        if health.get("recommendation"):
            recommendations.append(health["recommendation"])

        if health["status"] == "unknown":
            recommendations.append(
                "Run simulations to establish baseline: "
                "python -m modules.simulation run --all --save"
            )

        return {
            "check_key": "simulation_health",
            "status": integrity_status,
            "message": health["message"],
            "details": {
                "simulation_status": health["status"],
                "last_run": health.get("last_run"),
                "age_hours": health.get("age_hours"),
                "is_stale": health.get("is_stale", True),
                "overall_pass_rate": health.get("overall_pass_rate"),
                "categories": health.get("categories", {}),
            },
            "recommendations": recommendations,
        }

    def get_category_status(self, category: str) -> Optional[Dict[str, Any]]:
        """Get status for a specific simulation category."""
        health = self.get_health_status()
        return health.get("categories", {}).get(category)

    def should_run_simulations(self) -> bool:
        """
        Check if simulations should be run.

        Returns True if:
        - No simulations have ever been run
        - Last run is older than STALE_HOURS
        - Last run had critical failures
        """
        health = self.get_health_status()

        if health["status"] == "unknown":
            return True

        if health.get("is_stale", True):
            return True

        if health["status"] == "critical":
            return True

        return False

    def get_failing_categories(self) -> List[str]:
        """Get list of categories that are failing."""
        health = self.get_health_status()
        failing = []

        for cat, info in health.get("categories", {}).items():
            if info.get("status") == "failing":
                failing.append(cat)

        return failing

    def get_summary(self) -> Dict[str, Any]:
        """Get a concise summary for dashboards/status displays."""
        health = self.get_health_status()

        return {
            "status": health["status"],
            "last_run": health.get("last_run"),
            "pass_rate": health.get("overall_pass_rate", 0),
            "categories_passing": sum(
                1 for c in health.get("categories", {}).values()
                if c.get("status") == "passing"
            ),
            "categories_failing": sum(
                1 for c in health.get("categories", {}).values()
                if c.get("status") == "failing"
            ),
            "needs_attention": health["status"] in ("warning", "critical", "unknown"),
        }


# Singleton instance for easy access
_service_instance: Optional[SimulationHealthService] = None


def get_simulation_health_service() -> SimulationHealthService:
    """Get the singleton simulation health service instance."""
    global _service_instance
    if _service_instance is None:
        _service_instance = SimulationHealthService()
    return _service_instance
