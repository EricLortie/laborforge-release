#!/usr/bin/env python3
"""
Refactor ecosystem agents to use package references.

This script:
1. Updates ecosystem.yaml files to reference agent packages instead of containing agent data
2. Removes the agents/ directories from ecosystems (data now lives in packages/agents/)
3. Removes the in-place manifest.json files (data now in packages/agents/)

Usage:
    python scripts/refactor_ecosystem_agents.py --dry-run  # Preview changes
    python scripts/refactor_ecosystem_agents.py            # Execute changes
"""

import argparse
import json
import logging
import shutil
from pathlib import Path

import yaml

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

ECOSYSTEMS_DIR = Path("imports/packages/platform/ecosystems")
PACKAGES_DIR = Path("imports/packages/agents")


def get_agent_packages_for_ecosystem(ecosystem_slug: str) -> list[str]:
    """Get list of package IDs for an ecosystem from the packages directory."""
    packages = []

    if not PACKAGES_DIR.exists():
        return packages

    prefix = f"{ecosystem_slug}-"
    for package_dir in sorted(PACKAGES_DIR.iterdir()):
        if package_dir.is_dir() and package_dir.name.startswith(prefix):
            manifest_path = package_dir / "manifest.json"
            if manifest_path.exists():
                packages.append(package_dir.name)

    return packages


def update_ecosystem_yaml(ecosystem_path: Path, packages: list[str], dry_run: bool = False) -> bool:
    """Update ecosystem.yaml to include agent_packages field."""
    yaml_path = ecosystem_path / "ecosystem.yaml"

    if not yaml_path.exists():
        logger.warning(f"ecosystem.yaml not found at {yaml_path}")
        return False

    # Read existing content
    with open(yaml_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Parse YAML to check if agent_packages already exists
    data = yaml.safe_load(content)
    if data.get("agent_packages"):
        logger.info(f"  agent_packages already exists in {ecosystem_path.name}")
        return False

    # Add agent_packages field after primary_agent_name (or at a logical location)
    # We'll insert it after the primary_agent_name line
    lines = content.split("\n")
    new_lines = []
    inserted = False

    for i, line in enumerate(lines):
        new_lines.append(line)

        # Insert after primary_agent_name
        if line.startswith("primary_agent_name:") and not inserted:
            new_lines.append("")
            new_lines.append("# Agent packages to install in this ecosystem")
            new_lines.append("# References packages from imports/packages/agents/")
            new_lines.append("agent_packages:")
            for pkg in packages:
                new_lines.append(f"  - {pkg}")
            inserted = True

    # If primary_agent_name wasn't found, add at the end of basic config section
    if not inserted:
        # Find a good insertion point (after is_active)
        new_lines = []
        for line in lines:
            new_lines.append(line)
            if line.startswith("is_active:"):
                new_lines.append("")
                new_lines.append("# Agent packages to install in this ecosystem")
                new_lines.append("# References packages from imports/packages/agents/")
                new_lines.append("agent_packages:")
                for pkg in packages:
                    new_lines.append(f"  - {pkg}")
                inserted = True

    new_content = "\n".join(new_lines)

    if dry_run:
        logger.info(f"  [DRY RUN] Would update {yaml_path}")
        logger.info(f"    Adding agent_packages: {packages}")
    else:
        with open(yaml_path, "w", encoding="utf-8") as f:
            f.write(new_content)
        logger.info(f"  Updated {yaml_path}")

    return True


def remove_agents_directory(ecosystem_path: Path, dry_run: bool = False) -> bool:
    """Remove the agents/ directory from an ecosystem."""
    agents_dir = ecosystem_path / "agents"

    if not agents_dir.exists():
        logger.info(f"  No agents/ directory to remove in {ecosystem_path.name}")
        return False

    if dry_run:
        # Count files
        yaml_files = list(agents_dir.glob("*.yaml"))
        json_files = list(agents_dir.glob("*.json"))
        logger.info(f"  [DRY RUN] Would remove {agents_dir}")
        logger.info(f"    Contains: {len(yaml_files)} YAML files, {len(json_files)} JSON files")
    else:
        shutil.rmtree(agents_dir)
        logger.info(f"  Removed {agents_dir}")

    return True


def refactor_ecosystem(ecosystem_path: Path, dry_run: bool = False) -> dict:
    """Refactor a single ecosystem."""
    ecosystem_slug = ecosystem_path.name
    result = {
        "ecosystem": ecosystem_slug,
        "packages_found": 0,
        "yaml_updated": False,
        "agents_removed": False,
    }

    logger.info(f"\nProcessing ecosystem: {ecosystem_slug}")

    # Get packages for this ecosystem
    packages = get_agent_packages_for_ecosystem(ecosystem_slug)
    result["packages_found"] = len(packages)

    if not packages:
        logger.warning(f"  No packages found for ecosystem {ecosystem_slug}")
        return result

    logger.info(f"  Found {len(packages)} agent packages")

    # Update ecosystem.yaml
    result["yaml_updated"] = update_ecosystem_yaml(ecosystem_path, packages, dry_run)

    # Remove agents/ directory
    result["agents_removed"] = remove_agents_directory(ecosystem_path, dry_run)

    return result


def main():
    parser = argparse.ArgumentParser(description="Refactor ecosystem agents to use package references")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without executing")
    args = parser.parse_args()

    if not ECOSYSTEMS_DIR.exists():
        logger.error(f"Ecosystems directory not found: {ECOSYSTEMS_DIR}")
        return

    if not PACKAGES_DIR.exists():
        logger.error(f"Packages directory not found: {PACKAGES_DIR}")
        logger.error("Run 'python scripts/migrate_agent_packages.py --mode packages' first")
        return

    results = []

    # Process each ecosystem
    for ecosystem_dir in sorted(ECOSYSTEMS_DIR.iterdir()):
        if not ecosystem_dir.is_dir():
            continue
        if ecosystem_dir.name.startswith("_") or ecosystem_dir.name.startswith("."):
            continue

        result = refactor_ecosystem(ecosystem_dir, args.dry_run)
        results.append(result)

    # Summary
    print("\n" + "=" * 60)
    print("REFACTOR SUMMARY")
    print("=" * 60)

    total_packages = sum(r["packages_found"] for r in results)
    yaml_updates = sum(1 for r in results if r["yaml_updated"])
    dirs_removed = sum(1 for r in results if r["agents_removed"])

    print(f"Ecosystems processed: {len(results)}")
    print(f"Total packages referenced: {total_packages}")
    print(f"ecosystem.yaml files updated: {yaml_updates}")
    print(f"agents/ directories removed: {dirs_removed}")

    if args.dry_run:
        print("\n[DRY RUN] No changes were made.")
        print("Run without --dry-run to execute changes.")


if __name__ == "__main__":
    main()
