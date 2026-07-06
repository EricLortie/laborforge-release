"""
Validate platform architecture consistency.

This script checks:
1. Agent capabilities against the canonical taxonomy
2. All jobs have required_capabilities defined
3. No deprecated tools are actively referenced in seeding
4. MCP server definitions are valid

Usage:
    docker exec laborforge-dev-api-1 python scripts/validate_architecture.py

    # With verbose output
    docker exec laborforge-dev-api-1 python scripts/validate_architecture.py --verbose

    # Check specific area
    docker exec laborforge-dev-api-1 python scripts/validate_architecture.py --check capabilities
    docker exec laborforge-dev-api-1 python scripts/validate_architecture.py --check jobs
    docker exec laborforge-dev-api-1 python scripts/validate_architecture.py --check tools
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Tuple, Any
import yaml

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from modules.mcp.capability_inference import (
    load_capability_taxonomy,
    is_valid_capability,
    validate_capabilities,
)


def load_yaml_file(path: Path) -> Dict[str, Any]:
    """Load a YAML file and return its contents."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception as e:
        print(f"  Error loading {path}: {e}")
        return {}


def validate_agent_capabilities(verbose: bool = False) -> Tuple[int, int, List[str]]:
    """
    Validate all agent capabilities against the canonical taxonomy.

    Returns: (total_agents, agents_with_warnings, list_of_warnings)
    """
    print("\n=== Validating Agent Capabilities ===")

    agents_dir = Path("imports/packages/agents")
    ecosystems_dir = Path("imports/packages/platform/ecosystems")

    total_agents = 0
    agents_with_warnings = 0
    all_warnings = []

    # Check standalone agent packages
    if agents_dir.exists():
        for agent_dir in agents_dir.iterdir():
            if not agent_dir.is_dir():
                continue
            agent_yaml = agent_dir / "agent.yaml"
            if agent_yaml.exists():
                total_agents += 1
                data = load_yaml_file(agent_yaml)
                caps = data.get("capabilities", [])
                if caps:
                    _, warnings = validate_capabilities(caps)
                    if warnings:
                        agents_with_warnings += 1
                        for w in warnings:
                            msg = f"Agent {agent_dir.name}: {w}"
                            all_warnings.append(msg)
                            if verbose:
                                print(f"  WARNING: {msg}")

    # Check ecosystem-embedded agents
    if ecosystems_dir.exists():
        for eco_dir in ecosystems_dir.iterdir():
            if not eco_dir.is_dir():
                continue
            agents_subdir = eco_dir / "agents"
            if agents_subdir.exists():
                for agent_yaml in agents_subdir.glob("*.yaml"):
                    total_agents += 1
                    data = load_yaml_file(agent_yaml)
                    caps = data.get("capabilities", [])
                    if caps:
                        _, warnings = validate_capabilities(caps)
                        if warnings:
                            agents_with_warnings += 1
                            for w in warnings:
                                msg = f"Agent {eco_dir.name}/{agent_yaml.stem}: {w}"
                                all_warnings.append(msg)
                                if verbose:
                                    print(f"  WARNING: {msg}")

    print(f"  Checked {total_agents} agents")
    print(f"  Agents with non-standard capabilities: {agents_with_warnings}")

    return total_agents, agents_with_warnings, all_warnings


def validate_job_capabilities(verbose: bool = False) -> Tuple[int, int, List[str]]:
    """
    Validate all jobs have required_capabilities defined.

    Returns: (total_jobs, jobs_missing_capabilities, list_of_missing)
    """
    print("\n=== Validating Job Capabilities ===")

    jobs_dir = Path("imports/packages/jobs")

    total_jobs = 0
    jobs_missing = 0
    missing_list = []

    if not jobs_dir.exists():
        print(f"  Jobs directory not found: {jobs_dir}")
        return 0, 0, []

    for job_dir in jobs_dir.iterdir():
        if not job_dir.is_dir():
            continue
        job_yaml = job_dir / "job.yaml"
        if job_yaml.exists():
            total_jobs += 1
            data = load_yaml_file(job_yaml)
            caps = data.get("required_capabilities", [])
            if not caps:
                jobs_missing += 1
                missing_list.append(job_dir.name)
                if verbose:
                    print(f"  MISSING: {job_dir.name} has no required_capabilities")
            elif verbose:
                # Validate the capabilities are in taxonomy
                _, warnings = validate_capabilities(caps)
                for w in warnings:
                    print(f"  WARNING: {job_dir.name}: {w}")

    print(f"  Checked {total_jobs} jobs")
    print(f"  Jobs missing required_capabilities: {jobs_missing}")

    if missing_list and not verbose:
        print(f"  Missing jobs: {', '.join(missing_list[:10])}" +
              (f"... and {len(missing_list) - 10} more" if len(missing_list) > 10 else ""))

    return total_jobs, jobs_missing, missing_list


def validate_deprecated_tools(verbose: bool = False) -> Tuple[int, int, List[str]]:
    """
    Check for deprecated tools still actively referenced.

    Returns: (total_tools, deprecated_count, list_of_deprecated_refs)
    """
    print("\n=== Validating Tool References ===")

    tools_yaml = Path("imports/packages/platform/system/tools.yaml")

    if not tools_yaml.exists():
        print(f"  Tools file not found: {tools_yaml}")
        return 0, 0, []

    data = load_yaml_file(tools_yaml)
    if not isinstance(data, list):
        data = []

    total_tools = len(data)
    deprecated_tools = []
    deprecated_refs = []

    for tool in data:
        if isinstance(tool, dict) and tool.get("is_deprecated"):
            tool_name = tool.get("tool_name", "unknown")
            deprecated_tools.append(tool_name)
            if verbose:
                print(f"  DEPRECATED: {tool_name}")
                msg = tool.get("deprecated_message", "No migration message")
                print(f"    Migration: {msg}")

    # Check for active references in seed files
    seed_file = Path("modules/seed_complete_database.py")
    if seed_file.exists():
        content = seed_file.read_text()
        for tool_name in deprecated_tools:
            # Skip if it's just in a comment
            lines = content.split("\n")
            for i, line in enumerate(lines):
                if tool_name in line and not line.strip().startswith("#"):
                    # Check if it's in an active code context
                    if "tools=[" in line or "'tools':" in line or '"tools":' in line:
                        msg = f"{tool_name} referenced at seed_complete_database.py:{i+1}"
                        deprecated_refs.append(msg)
                        if verbose:
                            print(f"  ACTIVE REF: {msg}")

    print(f"  Total tools defined: {total_tools}")
    print(f"  Deprecated tools: {len(deprecated_tools)}")
    print(f"  Active deprecated references: {len(deprecated_refs)}")

    return total_tools, len(deprecated_tools), deprecated_refs


def validate_capability_taxonomy(verbose: bool = False) -> Tuple[int, int, List[str]]:
    """
    Validate the capability taxonomy itself is well-formed.

    Returns: (total_capabilities, issues_count, list_of_issues)
    """
    print("\n=== Validating Capability Taxonomy ===")

    taxonomy_path = Path("imports/packages/platform/system/capability_taxonomy.yaml")

    if not taxonomy_path.exists():
        print(f"  Taxonomy file not found: {taxonomy_path}")
        return 0, 1, ["Taxonomy file not found"]

    data = load_yaml_file(taxonomy_path)

    # The YAML has categories directly at root level (content, memory, social, etc.)
    # Each category maps to actions: {action_name: {description, keywords}}
    categories = {k: v for k, v in data.items() if isinstance(v, dict)}

    total_caps = 0
    issues = []

    for cat_name, cat_data in categories.items():
        if not isinstance(cat_data, dict):
            issues.append(f"Category '{cat_name}' is not a dict")
            continue

        # In our structure, actions are directly under the category
        # Each action is: action_name -> {description: str, keywords: [str]}
        actions = cat_data
        if not actions:
            issues.append(f"Category '{cat_name}' has no actions")
        else:
            for action_name, action_data in actions.items():
                total_caps += 1
                if isinstance(action_data, dict):
                    desc = action_data.get("description", "")
                    if not desc:
                        issues.append(f"Capability '{cat_name}.{action_name}' has no description")
                    keywords = action_data.get("keywords", [])
                    if not keywords:
                        issues.append(f"Capability '{cat_name}.{action_name}' has no keywords")
                    if verbose:
                        print(f"  {cat_name}.{action_name}: {desc[:50]}... ({len(keywords)} keywords)")
                else:
                    issues.append(f"Capability '{cat_name}.{action_name}' has invalid format")

    print(f"  Total capabilities in taxonomy: {total_caps}")
    print(f"  Taxonomy issues: {len(issues)}")

    if issues and not verbose:
        for issue in issues[:5]:
            print(f"  ISSUE: {issue}")
        if len(issues) > 5:
            print(f"  ... and {len(issues) - 5} more issues")

    return total_caps, len(issues), issues


def main():
    parser = argparse.ArgumentParser(description="Validate platform architecture consistency")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show detailed output")
    parser.add_argument("--check", choices=["capabilities", "jobs", "tools", "taxonomy", "all"],
                       default="all", help="Which area to check")
    args = parser.parse_args()

    print("=" * 60)
    print("Platform Architecture Validation")
    print("=" * 60)

    results = {}
    all_passed = True

    if args.check in ("all", "taxonomy"):
        total, issues, _ = validate_capability_taxonomy(args.verbose)
        results["taxonomy"] = {"total": total, "issues": issues}
        if issues > 0:
            all_passed = False

    if args.check in ("all", "capabilities"):
        total, warnings, _ = validate_agent_capabilities(args.verbose)
        results["capabilities"] = {"total": total, "warnings": warnings}
        # Warnings don't fail - they're informational

    if args.check in ("all", "jobs"):
        total, missing, _ = validate_job_capabilities(args.verbose)
        results["jobs"] = {"total": total, "missing": missing}
        if missing > 0:
            all_passed = False

    if args.check in ("all", "tools"):
        total, deprecated, refs = validate_deprecated_tools(args.verbose)
        results["tools"] = {"total": total, "deprecated": deprecated, "active_refs": len(refs)}
        if len(refs) > 0:
            all_passed = False

    # Summary
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)

    if "taxonomy" in results:
        status = "PASS" if results["taxonomy"]["issues"] == 0 else "FAIL"
        print(f"  Capability Taxonomy: {status} ({results['taxonomy']['total']} capabilities, {results['taxonomy']['issues']} issues)")

    if "capabilities" in results:
        status = "INFO" if results["capabilities"]["warnings"] > 0 else "PASS"
        print(f"  Agent Capabilities: {status} ({results['capabilities']['total']} agents, {results['capabilities']['warnings']} warnings)")

    if "jobs" in results:
        status = "PASS" if results["jobs"]["missing"] == 0 else "FAIL"
        print(f"  Job Capabilities: {status} ({results['jobs']['total']} jobs, {results['jobs']['missing']} missing)")

    if "tools" in results:
        status = "PASS" if results["tools"]["active_refs"] == 0 else "FAIL"
        print(f"  Deprecated Tools: {status} ({results['tools']['deprecated']} deprecated, {results['tools']['active_refs']} active refs)")

    print("=" * 60)
    if all_passed:
        print("RESULT: ALL CHECKS PASSED")
        return 0
    else:
        print("RESULT: SOME CHECKS FAILED")
        return 1


if __name__ == "__main__":
    sys.exit(main())
