"""
Simulation Framework CLI

Command-line interface for running simulations across all categories.

Usage:
    python -m modules.simulation run [--category CATEGORY] [--scenario SCENARIO]
    python -m modules.simulation list
    python -m modules.simulation status
    python -m modules.simulation --help
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import List, Optional

# Import all engines to trigger registration
from modules.simulation.base import SimulationCategory, SimulationRegistry
from modules.simulation.runner import SimulationRunner

# Import engines (triggers registration via @register_engine decorator)
import modules.simulation.federation
import modules.simulation.providers
import modules.simulation.degradation
import modules.simulation.isolation
import modules.simulation.mcp
import modules.simulation.infrastructure
import modules.simulation.workflow
import modules.simulation.memory
import modules.simulation.conversation
import modules.simulation.security
import modules.simulation.rag
import modules.simulation.social


def cmd_run(args) -> int:
    """Run simulations."""
    runner = SimulationRunner()

    # Determine categories to run
    if args.all:
        categories = list(SimulationCategory)
    elif args.category:
        try:
            categories = [SimulationCategory(args.category)]
        except ValueError:
            print(f"Unknown category: {args.category}")
            print(f"Available: {[c.value for c in SimulationCategory]}")
            return 1
    else:
        # Default: run all except large/slow scenarios
        categories = list(SimulationCategory)

    # Parse scenarios if specified
    scenarios = None
    if args.scenario:
        scenarios = [s.strip() for s in args.scenario.split(",")]

    print(f"Simulation Run")
    print(f"{'=' * 60}")
    print(f"Started: {datetime.now(timezone.utc).isoformat()}")
    print(f"Categories: {', '.join(c.value for c in categories)}")
    if scenarios:
        print(f"Scenarios: {', '.join(scenarios)}")
    print()

    # Run simulations
    all_results = {}
    for category in categories:
        print(f"Running {category.value}...")
        summaries = runner.run_category(category, scenarios=scenarios)
        all_results[category] = summaries

        for summary in summaries:
            status_icon = "✓" if summary.status.value == "passed" else "✗"
            print(f"  {status_icon} {summary.scenario}: {summary.passed_count}/{summary.total} "
                  f"({summary.pass_rate}%) [{summary.duration_ms:.0f}ms]")

    print()

    # Save results
    if args.save:
        run_dir = runner.save_results(all_results)
        print(f"Results saved to: {run_dir}")

    # Get summary
    health = runner.get_simulation_health()

    print(f"{'=' * 60}")
    print(f"Summary")
    print(f"{'=' * 60}")
    print(f"Status: {health['status']}")
    print(f"Message: {health['message']}")
    if health.get("recommendation"):
        print(f"Recommendation: {health['recommendation']}")
    print()

    # JSON output
    if args.json:
        output = {
            "results": {
                cat.value: [s.to_dict() for s in summaries]
                for cat, summaries in all_results.items()
            },
            "health": health,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
        print(json.dumps(output, indent=2, default=str))

    return 0 if health["status"] in ("healthy", "unknown") else 1


def cmd_list(args) -> int:
    """List available simulations."""
    engines = SimulationRegistry.list_engines()

    print("Available Simulations")
    print("=" * 60)
    print()

    for engine in engines:
        print(f"[{engine['category']}] {engine['name']}")
        print(f"  {engine['description']}")
        print(f"  Scenarios: {', '.join(engine['scenarios'])}")
        print()

    return 0


def cmd_status(args) -> int:
    """Get simulation health status."""
    runner = SimulationRunner()
    health = runner.get_simulation_health()

    if args.json:
        print(json.dumps(health, indent=2, default=str))
    else:
        print("Simulation Health Status")
        print("=" * 60)
        print(f"Status: {health['status']}")
        print(f"Message: {health['message']}")
        print(f"Last Run: {health.get('last_run', 'Never')}")
        if health.get("age_hours"):
            print(f"Age: {health['age_hours']} hours")
        if health.get("overall_pass_rate"):
            print(f"Pass Rate: {health['overall_pass_rate']}%")

        if health.get("categories"):
            print()
            print("Categories:")
            for cat, info in health["categories"].items():
                print(f"  {cat}: {info['status']} ({info['pass_rate']}%)")

        if health.get("recommendation"):
            print()
            print(f"Recommendation: {health['recommendation']}")

    return 0 if health["status"] == "healthy" else 1


def cmd_history(args) -> int:
    """View simulation history."""
    runner = SimulationRunner()
    history = runner.get_results_history(limit=args.limit)

    if not history:
        print("No simulation history found.")
        return 0

    if args.json:
        print(json.dumps(history, indent=2, default=str))
    else:
        print("Simulation History")
        print("=" * 60)
        for run in history:
            overall = run.get("overall", {})
            print(f"{run['run_id']}: {overall.get('status', 'unknown')} "
                  f"({overall.get('pass_rate', 0)}% pass rate)")

    return 0


def main(argv: Optional[List[str]] = None) -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="LaborForge Simulation Framework",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    # Run command
    run_parser = subparsers.add_parser("run", help="Run simulations")
    run_parser.add_argument("--category", "-c", help="Category to run (e.g., federation, providers)")
    run_parser.add_argument("--scenario", "-s", help="Specific scenario(s), comma-separated")
    run_parser.add_argument("--all", "-a", action="store_true", help="Run all categories")
    run_parser.add_argument("--save", action="store_true", help="Save results to disk")
    run_parser.add_argument("--json", "-j", action="store_true", help="Output JSON")
    run_parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output")

    # List command
    subparsers.add_parser("list", help="List available simulations")

    # Status command
    status_parser = subparsers.add_parser("status", help="Get simulation health status")
    status_parser.add_argument("--json", "-j", action="store_true", help="Output JSON")

    # History command
    history_parser = subparsers.add_parser("history", help="View simulation history")
    history_parser.add_argument("--limit", "-n", type=int, default=10, help="Number of runs to show")
    history_parser.add_argument("--json", "-j", action="store_true", help="Output JSON")

    args = parser.parse_args(argv)

    if args.command == "run":
        return cmd_run(args)
    elif args.command == "list":
        return cmd_list(args)
    elif args.command == "status":
        return cmd_status(args)
    elif args.command == "history":
        return cmd_history(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
