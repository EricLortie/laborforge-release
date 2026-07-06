"""
Simulation MCP Server - Core Implementation

Exposes simulation capabilities to AI agents via MCP tools.
Enables agents to run resilience tests, view status, and track history.
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import (
    BaseMCPServer,
    mcp_tool,
    ToolAnnotations,
    DurationEstimate,
    ANNOTATIONS_READ_ONLY,
)

logger = logging.getLogger(__name__)


class SimulationServer(BaseMCPServer):
    """
    Simulation MCP Server implementation.

    Provides tools for running platform simulations, viewing status,
    listing available categories/scenarios, and tracking simulation history.
    """

    SERVER_NAME = "simulation-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Platform simulation and resilience testing tools"

    # =========================================================================
    # SIMULATION TOOLS
    # =========================================================================

    @mcp_tool(
        name="simulation_run",
        title="Run Simulation",
        description="""Run platform simulations across categories.

Categories available:
- federation: Federated instance discovery, A2A, trust enforcement
- providers: LLM failover, rate limiting, circuit breakers
- degradation: Failure cascades and recovery
- isolation: Multi-tenant data isolation
- mcp: MCP server lifecycle and reliability
- infrastructure: Redis, database, Celery failures
- workflow: Workflow execution, checkpointing, routing
- memory: Embedding, namespace isolation, consolidation
- conversation: Tool loops, streaming, checkpoints
- security: Cascading config, ecosystem isolation, permissions
- rag: Vector search, cross-ecosystem, relevance
- social: Room visibility, posts, reactions, agent participation

Use category parameter for a specific category, or run_all=True for everything.""",
        estimated_duration=DurationEstimate.LONG,
        progress=True,
    )
    async def _simulation_run(
        self,
        category: Optional[str] = None,
        scenario: Optional[str] = None,
        run_all: bool = False,
        save: bool = True,
    ) -> Dict[str, Any]:
        """Run simulations."""
        try:
            from modules.simulation.base import SimulationCategory, SimulationRegistry
            from modules.simulation.runner import SimulationRunner

            # Import all engines to trigger registration
            import modules.simulation.federation
            import modules.simulation.providers
            import modules.simulation.degradation
            import modules.simulation.isolation
            import modules.simulation.mcp
            import modules.simulation.infrastructure

            # Try to import new engines (may not exist yet)
            try:
                import modules.simulation.workflow
            except ImportError:
                pass
            try:
                import modules.simulation.memory
            except ImportError:
                pass
            try:
                import modules.simulation.conversation
            except ImportError:
                pass
            try:
                import modules.simulation.security
            except ImportError:
                pass
            try:
                import modules.simulation.rag
            except ImportError:
                pass
            try:
                import modules.simulation.social
            except ImportError:
                pass

            runner = SimulationRunner()

            # Determine categories to run
            if run_all:
                categories = list(SimulationCategory)
            elif category:
                try:
                    categories = [SimulationCategory(category)]
                except ValueError:
                    return {
                        "status": "error",
                        "error": f"Unknown category: {category}",
                        "available_categories": [c.value for c in SimulationCategory],
                    }
            else:
                # Default: run all registered categories
                categories = SimulationRegistry.get_categories()

            # Parse scenarios if specified
            scenarios = None
            if scenario:
                scenarios = [s.strip() for s in scenario.split(",")]

            # Run simulations
            all_results = {}
            for cat in categories:
                summaries = runner.run_category(cat, scenarios=scenarios)
                all_results[cat] = summaries

            # Save results if requested
            run_dir = None
            if save:
                run_dir = runner.save_results(all_results)

            # Get overall health
            health = runner.get_simulation_health()

            # Build response
            results_summary = {}
            total_passed = 0
            total_failed = 0
            total_tests = 0

            for cat, summaries in all_results.items():
                cat_results = []
                for summary in summaries:
                    cat_results.append({
                        "scenario": summary.scenario,
                        "status": summary.status.value,
                        "passed": summary.passed_count,
                        "failed": summary.failed_count,
                        "total": summary.total,
                        "pass_rate": summary.pass_rate,
                        "duration_ms": round(summary.duration_ms, 2),
                    })
                    total_passed += summary.passed_count
                    total_failed += summary.failed_count
                    total_tests += summary.total
                results_summary[cat.value] = cat_results

            overall_pass_rate = round(total_passed / total_tests * 100, 1) if total_tests > 0 else 0.0

            return {
                "status": "success" if health["status"] in ("healthy", "unknown") else "degraded",
                "results": results_summary,
                "summary": {
                    "categories_run": len(all_results),
                    "total_tests": total_tests,
                    "passed": total_passed,
                    "failed": total_failed,
                    "pass_rate": overall_pass_rate,
                },
                "health": health,
                "saved_to": run_dir,
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error running simulations: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="simulation_list",
        title="List Simulations",
        description="List all available simulation categories and their scenarios.",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _simulation_list(self) -> Dict[str, Any]:
        """List available simulations."""
        try:
            from modules.simulation.base import SimulationRegistry

            # Import all engines to trigger registration
            import modules.simulation.federation
            import modules.simulation.providers
            import modules.simulation.degradation
            import modules.simulation.isolation
            import modules.simulation.mcp
            import modules.simulation.infrastructure

            # Try to import new engines (may not exist yet)
            try:
                import modules.simulation.workflow
            except ImportError:
                pass
            try:
                import modules.simulation.memory
            except ImportError:
                pass
            try:
                import modules.simulation.conversation
            except ImportError:
                pass
            try:
                import modules.simulation.security
            except ImportError:
                pass
            try:
                import modules.simulation.rag
            except ImportError:
                pass
            try:
                import modules.simulation.social
            except ImportError:
                pass

            engines = SimulationRegistry.list_engines()

            return {
                "status": "success",
                "categories": engines,
                "total_categories": len(engines),
                "total_scenarios": sum(len(e["scenarios"]) for e in engines),
            }

        except Exception as e:
            logger.exception(f"Error listing simulations: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="simulation_status",
        title="Simulation Status",
        description="""Get simulation health status.

Shows the current state of simulations including:
- Last run timestamp
- Overall pass rate
- Per-category status (passing/failing)
- Recommendations for improvement""",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _simulation_status(self) -> Dict[str, Any]:
        """Get simulation health status."""
        try:
            from modules.simulation.runner import SimulationRunner

            runner = SimulationRunner()
            health = runner.get_simulation_health()

            return {
                "status": "success",
                "health": health,
            }

        except Exception as e:
            logger.exception(f"Error getting simulation status: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="simulation_history",
        title="Simulation History",
        description="View simulation run history with pass rates and timestamps.",
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _simulation_history(
        self,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """Get simulation run history."""
        try:
            from modules.simulation.runner import SimulationRunner

            runner = SimulationRunner()
            history = runner.get_results_history(limit=limit)

            return {
                "status": "success",
                "history": history,
                "count": len(history),
            }

        except Exception as e:
            logger.exception(f"Error getting simulation history: {e}")
            return {"status": "error", "error": str(e)}
