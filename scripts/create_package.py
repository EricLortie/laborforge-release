#!/usr/bin/env python3
"""
Create a new import package from the template.

Usage:
    python scripts/create_package.py \
        --id my-newsletter \
        --name "My Newsletter" \
        --ecosystems newsletter-eco

Options:
    --id            Package ID (required)
    --name          Package display name (required)
    --description   Package description
    --author        Package author
    --ecosystems    Comma-separated list of ecosystem slugs
    --output        Output directory (default: imports/packages/)
"""

import argparse
import json
import os
import re
import shutil
from datetime import date
from pathlib import Path
from typing import List


def slugify(text: str) -> str:
    """Convert text to a URL-safe slug."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[-\s]+", "-", text)
    return text


def create_package(
    package_id: str,
    display_name: str,
    description: str = "",
    author: str = "",
    ecosystem_slugs: List[str] = None,
    output_dir: Path = None,
    force: bool = False,
) -> dict:
    """
    Create a new package from the template.

    Returns:
        Dict with creation results
    """
    if output_dir is None:
        output_dir = Path("imports/packages")

    template_dir = output_dir / "_template"
    package_dir = output_dir / package_id

    # Validate
    if not template_dir.exists():
        return {"status": "error", "message": f"Template not found at {template_dir}"}

    if package_dir.exists() and not force:
        return {"status": "error", "message": f"Package already exists at {package_dir}. Use --force to overwrite."}

    # Default ecosystem if none provided
    if not ecosystem_slugs:
        ecosystem_slugs = [package_id]

    # Prepare replacements
    primary_eco = ecosystem_slugs[0]
    primary_eco_name = display_name + " Ecosystem"
    primary_agent_name = display_name.split()[0] if display_name else primary_eco.title()
    primary_agent_slug = slugify(primary_agent_name)

    replacements = {
        "{{PACKAGE_ID}}": package_id,
        "{{PACKAGE_NAME}}": display_name,
        "{{PACKAGE_DESCRIPTION}}": description or f"Package for {display_name}",
        "{{AUTHOR}}": author or "Unknown",
        "{{LICENSE}}": "Proprietary",
        "{{CREATED_AT}}": date.today().isoformat(),
        "{{ECOSYSTEM_SLUG}}": primary_eco,
        "{{ECOSYSTEM_NAME}}": primary_eco_name,
        "{{ECOSYSTEM_DESCRIPTION}}": description or f"Ecosystem for {display_name}",
        "{{PRIMARY_AGENT_NAME}}": primary_agent_name,
        "{{PRIMARY_AGENT_SLUG}}": primary_agent_slug,
        "{{AGENT_NAME}}": primary_agent_name,
        "{{AGENT_SLUG}}": primary_agent_slug,
        "{{AGENT_EMAIL}}": f"{primary_agent_slug}@{package_id}.local",
        "{{AGENT_PERSONA}}": f"Primary agent for {display_name}.",
        "{{AGENT_ROLE}}": f"Assist users with tasks related to {display_name}.",
    }

    # Create package directory
    if package_dir.exists():
        shutil.rmtree(package_dir)
    package_dir.mkdir(parents=True)

    actions = []

    # Process template files
    for template_file in template_dir.rglob("*"):
        if template_file.is_dir():
            continue
        if template_file.name == "README.md":
            continue  # Don't copy the template README

        # Calculate relative path
        rel_path = template_file.relative_to(template_dir)

        # Replace "example" with primary ecosystem slug in path
        rel_path_str = str(rel_path).replace("example", primary_eco)

        # Remove .template extension
        if rel_path_str.endswith(".template"):
            rel_path_str = rel_path_str[:-9]

        target_path = package_dir / rel_path_str

        # Create parent directories
        target_path.parent.mkdir(parents=True, exist_ok=True)

        # Read and process template
        with open(template_file, "r", encoding="utf-8") as f:
            content = f.read()

        # Apply replacements
        for placeholder, value in replacements.items():
            content = content.replace(placeholder, value)

        # Write processed file
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)

        actions.append(f"Created {target_path.relative_to(output_dir)}")

    # Create manifest.json with actual ecosystems list
    manifest_path = package_dir / "manifest.json"
    if manifest_path.exists():
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        manifest["ecosystems"] = ecosystem_slugs
        manifest["components"]["ecosystems"] = len(ecosystem_slugs)

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)

    # Create additional ecosystem directories if multiple ecosystems
    for eco_slug in ecosystem_slugs[1:]:
        eco_dir = package_dir / "ecosystems" / eco_slug
        eco_dir.mkdir(parents=True, exist_ok=True)

        # Create minimal ecosystem.yaml
        eco_config = f"""name: "{eco_slug.replace('-', ' ').title()} Ecosystem"
slug: "{eco_slug}"
description: |
  Ecosystem in the {display_name} package.
is_active: true
"""
        (eco_dir / "ecosystem.yaml").write_text(eco_config)
        actions.append(f"Created ecosystems/{eco_slug}/ecosystem.yaml")

    return {
        "status": "success",
        "package_dir": str(package_dir),
        "actions": actions,
        "ecosystems": ecosystem_slugs,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Create a new import package from the template"
    )
    parser.add_argument(
        "--id",
        required=True,
        help="Package ID (unique identifier)",
    )
    parser.add_argument(
        "--name",
        required=True,
        help="Package display name",
    )
    parser.add_argument(
        "--description",
        default="",
        help="Package description",
    )
    parser.add_argument(
        "--author",
        default="",
        help="Package author",
    )
    parser.add_argument(
        "--ecosystems",
        default="",
        help="Comma-separated list of ecosystem slugs",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("imports/packages"),
        help="Output directory (default: imports/packages/)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing package",
    )

    args = parser.parse_args()

    # Parse ecosystems
    ecosystem_slugs = [s.strip() for s in args.ecosystems.split(",") if s.strip()]

    print(f"Creating package: {args.id}")
    print(f"  Name: {args.name}")
    print(f"  Ecosystems: {ecosystem_slugs or ['(default)']}")

    result = create_package(
        package_id=args.id,
        display_name=args.name,
        description=args.description,
        author=args.author,
        ecosystem_slugs=ecosystem_slugs or None,
        output_dir=args.output,
        force=args.force,
    )

    if result["status"] == "error":
        print(f"\nError: {result['message']}")
        return 1

    print(f"\nPackage created at: {result['package_dir']}")
    print(f"  Ecosystems: {', '.join(result['ecosystems'])}")
    print(f"  Actions: {len(result['actions'])}")

    print("\nNext steps:")
    print(f"  1. Edit {result['package_dir']}/manifest.json")
    print(f"  2. Customize ecosystem configs in {result['package_dir']}/ecosystems/")
    print(f"  3. Add documents to {result['package_dir']}/ecosystems/*/documents/")
    print(f"  4. Update documents/index.json with document metadata")

    return 0


if __name__ == "__main__":
    exit(main())
