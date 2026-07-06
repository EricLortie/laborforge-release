#!/usr/bin/env python3
"""
Rename agent packages to remove ecosystem prefix.

Changes:
- admin-researcher -> researcher (uses existing)
- admin-summarizer -> summarizer (uses existing)
- admin-admin -> admin
- laborforge-the-analyst -> the-analyst
- etc.

Usage:
    python scripts/rename_agent_packages.py --dry-run
    python scripts/rename_agent_packages.py
"""

import argparse
import json
import logging
import shutil
from pathlib import Path

import yaml

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

PACKAGES_DIR = Path("imports/packages/agents")
ECOSYSTEMS_DIR = Path("imports/packages/platform/ecosystems")


def get_new_package_id(old_id: str, manifest: dict) -> str:
    """Get the new package ID (agent slug) from the old prefixed ID."""
    # Use the agent_slug from manifest as the new package ID
    return manifest.get("agent_slug", old_id)


def rename_packages(dry_run: bool = False) -> dict:
    """Rename all packages to remove ecosystem prefix."""
    results = {
        "renamed": [],
        "skipped": [],
        "removed_duplicates": [],
        "errors": [],
    }

    if not PACKAGES_DIR.exists():
        logger.error(f"Packages directory not found: {PACKAGES_DIR}")
        return results

    # First pass: collect all packages and their target names
    renames = {}  # old_path -> new_name
    existing = set()  # packages that already exist with the target name

    for pkg_dir in sorted(PACKAGES_DIR.iterdir()):
        if not pkg_dir.is_dir():
            continue

        manifest_path = pkg_dir / "manifest.json"
        if not manifest_path.exists():
            continue

        with open(manifest_path) as f:
            manifest = json.load(f)

        old_id = pkg_dir.name
        new_id = get_new_package_id(old_id, manifest)

        # Check if this is already the correct name
        if old_id == new_id:
            existing.add(new_id)
            logger.info(f"Already correct: {old_id}")
            results["skipped"].append(old_id)
            continue

        # Check if target already exists (collision)
        target_path = PACKAGES_DIR / new_id
        if target_path.exists():
            # Target exists - this is a duplicate, should be removed
            logger.info(f"Duplicate found: {old_id} -> {new_id} (target exists)")
            renames[pkg_dir] = ("remove", new_id)
        else:
            renames[pkg_dir] = ("rename", new_id)

    # Second pass: execute renames and removals
    for pkg_dir, (action, new_id) in renames.items():
        old_id = pkg_dir.name

        if action == "remove":
            # Remove duplicate (target already exists)
            if dry_run:
                logger.info(f"[DRY RUN] Would remove duplicate: {old_id}")
            else:
                shutil.rmtree(pkg_dir)
                logger.info(f"Removed duplicate: {old_id}")
            results["removed_duplicates"].append(old_id)

        elif action == "rename":
            target_path = PACKAGES_DIR / new_id

            if dry_run:
                logger.info(f"[DRY RUN] Would rename: {old_id} -> {new_id}")
            else:
                # Update manifest.json with new package_id
                manifest_path = pkg_dir / "manifest.json"
                with open(manifest_path) as f:
                    manifest = json.load(f)

                manifest["package_id"] = new_id

                with open(manifest_path, "w") as f:
                    json.dump(manifest, f, indent=2)

                # Rename the directory
                pkg_dir.rename(target_path)
                logger.info(f"Renamed: {old_id} -> {new_id}")

            results["renamed"].append((old_id, new_id))

    return results


def update_ecosystem_references(renames: list, dry_run: bool = False) -> dict:
    """Update ecosystem.yaml files to use new package names."""
    results = {
        "ecosystems_updated": 0,
        "references_updated": 0,
    }

    # Build rename map
    rename_map = {old: new for old, new in renames}

    for eco_dir in sorted(ECOSYSTEMS_DIR.iterdir()):
        if not eco_dir.is_dir():
            continue

        yaml_path = eco_dir / "ecosystem.yaml"
        if not yaml_path.exists():
            continue

        with open(yaml_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Parse YAML
        data = yaml.safe_load(content)
        agent_packages = data.get("agent_packages", [])

        if not agent_packages:
            continue

        # Update references
        updated = False
        new_packages = []
        for pkg in agent_packages:
            if pkg in rename_map:
                new_packages.append(rename_map[pkg])
                results["references_updated"] += 1
                updated = True
            else:
                # Check if it's a removed duplicate - use the base name
                for old, new in renames:
                    if pkg == old:
                        new_packages.append(new)
                        results["references_updated"] += 1
                        updated = True
                        break
                else:
                    new_packages.append(pkg)

        if updated:
            # Rebuild the YAML content with updated agent_packages
            lines = content.split("\n")
            new_lines = []
            in_agent_packages = False
            skip_until_next_key = False

            for line in lines:
                if line.startswith("agent_packages:"):
                    in_agent_packages = True
                    new_lines.append("agent_packages:")
                    for pkg in new_packages:
                        new_lines.append(f"  - {pkg}")
                    skip_until_next_key = True
                elif skip_until_next_key:
                    # Skip old agent_packages entries
                    if line.startswith("  - ") or line.strip() == "":
                        continue
                    else:
                        skip_until_next_key = False
                        new_lines.append(line)
                else:
                    new_lines.append(line)

            new_content = "\n".join(new_lines)

            if dry_run:
                logger.info(f"[DRY RUN] Would update {yaml_path}")
            else:
                with open(yaml_path, "w", encoding="utf-8") as f:
                    f.write(new_content)
                logger.info(f"Updated {yaml_path}")

            results["ecosystems_updated"] += 1

    return results


def main():
    parser = argparse.ArgumentParser(description="Rename agent packages to remove ecosystem prefix")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without executing")
    args = parser.parse_args()

    print("=" * 60)
    print("PHASE 1: Rename packages")
    print("=" * 60)

    rename_results = rename_packages(args.dry_run)

    print()
    print("=" * 60)
    print("PHASE 2: Update ecosystem references")
    print("=" * 60)

    # Include removed duplicates in the rename map for reference updates
    all_renames = rename_results["renamed"] + [
        (dup, dup.split("-", 1)[1] if "-" in dup else dup)
        for dup in rename_results["removed_duplicates"]
    ]

    ref_results = update_ecosystem_references(all_renames, args.dry_run)

    print()
    print("=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"Packages renamed: {len(rename_results['renamed'])}")
    print(f"Packages skipped (already correct): {len(rename_results['skipped'])}")
    print(f"Duplicates removed: {len(rename_results['removed_duplicates'])}")
    print(f"Ecosystems updated: {ref_results['ecosystems_updated']}")
    print(f"References updated: {ref_results['references_updated']}")

    if rename_results["errors"]:
        print(f"Errors: {len(rename_results['errors'])}")
        for error in rename_results["errors"]:
            print(f"  - {error}")

    if args.dry_run:
        print("\n[DRY RUN] No changes were made.")


if __name__ == "__main__":
    main()
