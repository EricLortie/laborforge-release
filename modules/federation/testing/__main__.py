"""
Federation Testing CLI

Command-line interface for running federation simulations and tests.

Usage:
    python -m modules.federation.testing run [--scenarios SCENARIOS] [--seed SEED]
    python -m modules.federation.testing generate [--instances N] [--seed SEED]
    python -m modules.federation.testing scenarios
    python -m modules.federation.testing --help

Examples:
    # Run all scenarios
    python -m modules.federation.testing run

    # Run specific scenarios
    python -m modules.federation.testing run --scenarios basic,multi_env

    # Run with reproducible random seed
    python -m modules.federation.testing run --seed 42

    # Generate a custom network and run tests
    python -m modules.federation.testing run --instances 10

    # Just generate and display network (no tests)
    python -m modules.federation.testing generate --instances 5

    # List available scenarios
    python -m modules.federation.testing scenarios
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import List, Optional

from modules.federation.testing.generator import GeneratorConfig, SyntheticGenerator
from modules.federation.testing.harness import FederationTestHarness, TestStatus


AVAILABLE_SCENARIOS = [
    ("basic", "3 healthy, fully-federated instances"),
    ("multi_env", "One org with linked dev/staging/prod environments"),
    ("degraded", "Network with unhealthy and offline nodes"),
    ("large", "Large network with 15-25 instances"),
    ("isolated", "Instances with limited or no federation"),
    ("mixed_protocols", "Varied protocol support (A2A, ActivityPub, neither)"),
]


def cmd_run(args) -> int:
    """Run federation simulation tests."""

    # Parse scenarios
    if args.scenarios:
        scenarios = [s.strip() for s in args.scenarios.split(",")]
    elif args.instances:
        scenarios = ["custom"]
    else:
        scenarios = [s[0] for s in AVAILABLE_SCENARIOS if s[0] != "large"]

    # Configure generator
    config = GeneratorConfig(seed=args.seed)
    harness = FederationTestHarness(generator_config=config, verbose=args.verbose)

    print(f"Federation Simulation Test Run")
    print(f"{'=' * 50}")
    print(f"Started: {datetime.now(timezone.utc).isoformat()}")
    print(f"Scenarios: {', '.join(scenarios)}")
    if args.seed:
        print(f"Random Seed: {args.seed}")
    print()

    # Run scenarios
    all_results = []

    for scenario in scenarios:
        if scenario == "custom" and args.instances:
            print(f"Running custom network ({args.instances} instances)...")
            result = harness.run_custom_network(
                num_instances=args.instances,
                seed=args.seed,
            )
        else:
            print(f"Running scenario: {scenario}...")
            try:
                result = harness.run_scenario(scenario)
            except ValueError as e:
                print(f"  Error: {e}")
                continue

        all_results.append(result)

        # Print scenario summary
        status_icon = "✓" if result.status == TestStatus.PASSED else "✗"
        print(f"  {status_icon} {result.scenario_name}: {result.passed_count}/{len(result.tests)} passed "
              f"({result.duration_ms:.0f}ms)")

        if args.verbose and result.failed_count > 0:
            for test in result.tests:
                if test.status == TestStatus.FAILED:
                    print(f"    FAILED: {test.name}")
                    print(f"            {test.message}")

    print()

    # Print overall summary
    summary = harness.get_summary()
    print(f"{'=' * 50}")
    print(f"Summary")
    print(f"{'=' * 50}")
    print(f"Scenarios: {summary['scenarios_run']}")
    print(f"Tests: {summary['total_tests']}")
    print(f"Passed: {summary['total_passed']}")
    print(f"Failed: {summary['total_failed']}")
    print(f"Errors: {summary['total_errors']}")
    print(f"Pass Rate: {summary['pass_rate']}%")
    print()

    # Output JSON if requested
    if args.json or args.output:
        output = harness.export_results(include_network_details=not args.compact)

        if args.output:
            with open(args.output, "w") as f:
                json.dump(output, f, indent=2)
            print(f"Results written to: {args.output}")
        else:
            print(json.dumps(output, indent=2))

    # Return exit code based on results
    if summary['total_failed'] > 0 or summary['total_errors'] > 0:
        return 1
    return 0


def cmd_generate(args) -> int:
    """Generate and display a simulated network."""

    config = GeneratorConfig(seed=args.seed)
    generator = SyntheticGenerator(config)

    if args.scenario:
        print(f"Generating scenario network: {args.scenario}")
        network = generator.generate_scenario_network(args.scenario)
    else:
        print(f"Generating random network with {args.instances} instances...")
        network = generator.generate_network(
            num_instances=args.instances,
            name="generated_network",
        )

    summary = network.get_network_summary()

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print()
        print(f"Network: {summary['name']}")
        print(f"Instances: {summary['instance_count']}")
        print(f"Total Ecosystems: {summary['total_ecosystems']}")
        print(f"Total Agents: {summary['total_agents']}")
        print()

        print("Instances:")
        for inst in summary['instances']:
            health = inst['health']
            health_icon = {
                'healthy': '●',
                'degraded': '◐',
                'unhealthy': '○',
                'offline': '✗',
            }.get(health, '?')

            print(f"  {health_icon} {inst['name']}")
            print(f"      URL: {inst['base_url']}")
            print(f"      Environment: {inst['environment']}")
            print(f"      Agents: {inst['agents']} ({inst['public_agents']} public)")
            print(f"      A2A: {'✓' if inst['a2a_enabled'] else '✗'}  "
                  f"Federation: {'✓' if inst['federation_enabled'] else '✗'}")
            print()

        if summary['peer_relationships']:
            print("Peer Relationships:")
            for from_id, rels in summary['peer_relationships'].items():
                from_name = next(
                    (i['name'] for i in summary['instances'] if i['instance_id'] == from_id),
                    from_id[:8]
                )
                for to_id, trust in rels.items():
                    to_name = next(
                        (i['name'] for i in summary['instances'] if i['instance_id'] == to_id),
                        to_id[:8]
                    )
                    print(f"  {from_name} --[{trust}]--> {to_name}")

    return 0


def cmd_scenarios(args) -> int:
    """List available test scenarios."""

    print("Available Scenarios")
    print("=" * 50)

    for name, description in AVAILABLE_SCENARIOS:
        print(f"  {name:<20} {description}")

    print()
    print("Usage: python -m modules.federation.testing run --scenarios basic,multi_env")

    return 0


def main(argv: Optional[List[str]] = None) -> int:
    """Main entry point."""

    parser = argparse.ArgumentParser(
        description="Federation Testing Framework",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    # Run command
    run_parser = subparsers.add_parser("run", help="Run federation tests")
    run_parser.add_argument(
        "--scenarios", "-s",
        help="Comma-separated list of scenarios to run",
    )
    run_parser.add_argument(
        "--instances", "-n",
        type=int,
        help="Generate custom network with N instances",
    )
    run_parser.add_argument(
        "--seed",
        type=int,
        help="Random seed for reproducibility",
    )
    run_parser.add_argument(
        "--json", "-j",
        action="store_true",
        help="Output results as JSON",
    )
    run_parser.add_argument(
        "--output", "-o",
        help="Write JSON results to file",
    )
    run_parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Show detailed test output",
    )
    run_parser.add_argument(
        "--compact",
        action="store_true",
        help="Compact JSON output (no network details)",
    )

    # Generate command
    gen_parser = subparsers.add_parser("generate", help="Generate a test network")
    gen_parser.add_argument(
        "--instances", "-n",
        type=int,
        default=5,
        help="Number of instances to generate",
    )
    gen_parser.add_argument(
        "--scenario",
        help="Generate a specific scenario network",
    )
    gen_parser.add_argument(
        "--seed",
        type=int,
        help="Random seed for reproducibility",
    )
    gen_parser.add_argument(
        "--json", "-j",
        action="store_true",
        help="Output as JSON",
    )

    # Scenarios command
    subparsers.add_parser("scenarios", help="List available scenarios")

    args = parser.parse_args(argv)

    if args.command == "run":
        return cmd_run(args)
    elif args.command == "generate":
        return cmd_generate(args)
    elif args.command == "scenarios":
        return cmd_scenarios(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
