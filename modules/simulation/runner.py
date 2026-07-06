"""
Simulation Runner

Orchestrates simulation execution, result collection, and persistence.
"""

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from modules.simulation.base import (
    SimulationCategory,
    SimulationEngine,
    SimulationRegistry,
    SimulationStatus,
    SimulationSummary,
)

logger = logging.getLogger(__name__)

# Results storage path
SIMULATION_RESULTS_DIR = Path("/app/logs/simulation_results")


class SimulationRunner:
    """
    Runs simulations and manages results.

    Provides:
    - Execution of single categories or all simulations
    - Result persistence to filesystem
    - Historical result tracking
    - Health status computation
    """

    def __init__(
        self,
        db_session=None,
        results_dir: Optional[Path] = None,
    ):
        self.db = db_session
        self.results_dir = results_dir or SIMULATION_RESULTS_DIR
        self.results_dir.mkdir(parents=True, exist_ok=True)

    def run_category(
        self,
        category: SimulationCategory,
        scenarios: Optional[List[str]] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> List[SimulationSummary]:
        """Run all scenarios for a category, or specific scenarios."""
        engine = SimulationRegistry.get_engine(category)
        if not engine:
            logger.warning(f"No engine registered for category: {category}")
            return []

        if config:
            engine.config = config

        if scenarios:
            summaries = []
            for scenario in scenarios:
                if scenario in engine.get_scenarios():
                    summaries.append(engine.run_scenario(scenario))
                else:
                    logger.warning(f"Unknown scenario '{scenario}' for {category}")
            return summaries
        else:
            return engine.run_all()

    def run_all(
        self,
        categories: Optional[List[SimulationCategory]] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> Dict[SimulationCategory, List[SimulationSummary]]:
        """Run all simulations across categories."""
        results = {}

        target_categories = categories or SimulationRegistry.get_categories()

        for category in target_categories:
            logger.info(f"Running {category.value} simulations...")
            summaries = self.run_category(category, config=config)
            results[category] = summaries

        return results

    def save_results(
        self,
        results: Dict[SimulationCategory, List[SimulationSummary]],
        run_id: Optional[str] = None,
    ) -> str:
        """Save simulation results to filesystem."""
        if run_id is None:
            run_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        run_dir = self.results_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        # Save per-category results
        for category, summaries in results.items():
            category_file = run_dir / f"{category.value}.json"
            with open(category_file, "w") as f:
                json.dump(
                    [s.to_dict() for s in summaries],
                    f,
                    indent=2,
                    default=str,
                )

        # Save combined summary
        combined = self._create_combined_summary(results, run_id)
        summary_file = run_dir / "summary.json"
        with open(summary_file, "w") as f:
            json.dump(combined, f, indent=2, default=str)

        # Update latest symlink
        latest_link = self.results_dir / "latest"
        if latest_link.exists():
            latest_link.unlink()
        latest_link.symlink_to(run_id)

        logger.info(f"Saved simulation results to: {run_dir}")
        return str(run_dir)

    def _create_combined_summary(
        self,
        results: Dict[SimulationCategory, List[SimulationSummary]],
        run_id: str,
    ) -> Dict[str, Any]:
        """Create a combined summary across all categories."""
        total_tests = 0
        total_passed = 0
        total_failed = 0
        category_summaries = []

        for category, summaries in results.items():
            cat_tests = sum(s.total for s in summaries)
            cat_passed = sum(s.passed_count for s in summaries)
            cat_failed = sum(s.failed_count for s in summaries)

            total_tests += cat_tests
            total_passed += cat_passed
            total_failed += cat_failed

            # Determine category status
            has_failures = any(s.status != SimulationStatus.PASSED for s in summaries)

            category_summaries.append({
                "category": category.value,
                "status": "failed" if has_failures else "passed",
                "scenarios": len(summaries),
                "tests": cat_tests,
                "passed": cat_passed,
                "failed": cat_failed,
                "pass_rate": round(cat_passed / cat_tests * 100, 1) if cat_tests else 0,
            })

        return {
            "run_id": run_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "overall": {
                "status": "failed" if total_failed > 0 else "passed",
                "categories": len(results),
                "total_tests": total_tests,
                "passed": total_passed,
                "failed": total_failed,
                "pass_rate": round(total_passed / total_tests * 100, 1) if total_tests else 0,
            },
            "categories": category_summaries,
        }

    def get_latest_results(self) -> Optional[Dict[str, Any]]:
        """Get the most recent simulation results."""
        latest_link = self.results_dir / "latest"
        if not latest_link.exists():
            return None

        summary_file = latest_link / "summary.json"
        if not summary_file.exists():
            return None

        with open(summary_file) as f:
            return json.load(f)

    def get_results_history(
        self,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        """Get historical simulation results."""
        if not self.results_dir.exists():
            return []

        # Get all run directories
        runs = []
        for entry in self.results_dir.iterdir():
            if entry.is_dir() and entry.name != "latest":
                summary_file = entry / "summary.json"
                if summary_file.exists():
                    with open(summary_file) as f:
                        runs.append(json.load(f))

        # Sort by timestamp (newest first)
        runs.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return runs[:limit]

    def get_simulation_health(self) -> Dict[str, Any]:
        """
        Compute simulation health status for integrity checks.

        Returns health status based on:
        - Whether simulations have run recently
        - Pass rates across categories
        - Critical failures
        """
        latest = self.get_latest_results()

        if latest is None:
            return {
                "status": "unknown",
                "message": "No simulation results found",
                "last_run": None,
                "recommendation": "Run simulations with: python -m modules.simulation run --all",
            }

        # Parse last run time
        last_run = datetime.fromisoformat(latest["timestamp"].replace("Z", "+00:00"))
        # Ensure last_run is timezone-aware for comparison
        if last_run.tzinfo is None:
            last_run = last_run.replace(tzinfo=timezone.utc)
        age = datetime.now(timezone.utc) - last_run

        # Check if results are stale (> 24 hours)
        is_stale = age > timedelta(hours=24)

        # Get overall status
        overall = latest.get("overall", {})
        pass_rate = overall.get("pass_rate", 0)
        status = overall.get("status", "unknown")

        # Determine health
        if is_stale:
            health_status = "warning"
            message = f"Simulation results are {age.days}d {age.seconds // 3600}h old"
        elif status == "failed":
            if pass_rate < 50:
                health_status = "critical"
                message = f"Simulation pass rate critically low: {pass_rate}%"
            else:
                health_status = "warning"
                message = f"Some simulations failing: {pass_rate}% pass rate"
        else:
            health_status = "healthy"
            message = f"All simulations passing ({pass_rate}%)"

        # Build category details
        category_health = {}
        for cat in latest.get("categories", []):
            cat_status = "passing" if cat["status"] == "passed" else "failing"
            category_health[cat["category"]] = {
                "status": cat_status,
                "pass_rate": cat["pass_rate"],
                "tests": cat["tests"],
            }

        return {
            "status": health_status,
            "message": message,
            "last_run": latest["timestamp"],
            "age_hours": round(age.total_seconds() / 3600, 1),
            "is_stale": is_stale,
            "overall_pass_rate": pass_rate,
            "categories": category_health,
            "recommendation": self._get_recommendation(health_status, category_health),
        }

    def _get_recommendation(
        self,
        health_status: str,
        category_health: Dict[str, Any],
    ) -> Optional[str]:
        """Get actionable recommendation based on health status."""
        if health_status == "healthy":
            return None

        if health_status == "warning":
            failing = [k for k, v in category_health.items() if v["status"] == "failing"]
            if failing:
                return f"Investigate failing categories: {', '.join(failing)}"
            return "Run fresh simulations: python -m modules.simulation run --all"

        if health_status == "critical":
            return "CRITICAL: Multiple simulation categories failing. Review logs and fix underlying issues."

        return "Run simulations to establish baseline"

    def list_available(self) -> List[Dict[str, Any]]:
        """List all available simulation engines and scenarios."""
        return SimulationRegistry.list_engines()
