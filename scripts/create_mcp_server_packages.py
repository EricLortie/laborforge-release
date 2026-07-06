#!/usr/bin/env python3
"""
Create MCP server packages from the monolithic mcp_server_definitions.yaml file.

This script extracts each MCP server definition and creates a standalone package
with manifest.json and server.yaml files.
"""

import json
import yaml
import re
from pathlib import Path
from typing import Dict, Any, List


def slugify(text: str) -> str:
    """Convert text to slug format."""
    return text.lower().replace("_", "-").replace(" ", "-")


def extract_capabilities(server: Dict[str, Any]) -> List[str]:
    """Extract capabilities from server definition."""
    capabilities = []

    # From default_capability_tags
    if "default_capability_tags" in server:
        capabilities.extend(server["default_capability_tags"])

    # From capability_metadata.capabilities
    cap_meta = server.get("capability_metadata", {})
    if "capabilities" in cap_meta:
        for cap_name, enabled in cap_meta["capabilities"].items():
            if enabled:
                # Convert capability name to taxonomy format
                cap_slug = f"{slugify(cap_name)}"
                # Don't add duplicates
                if not any(cap_slug in c for c in capabilities):
                    capabilities.append(cap_slug)

    return list(set(capabilities))


def create_manifest(server_name: str, server: Dict[str, Any]) -> Dict[str, Any]:
    """Create manifest.json content for a server."""
    slug = slugify(server_name)
    display_name = server.get("display_name", f"{server_name.title()} MCP Server")

    manifest = {
        "format_version": "1.0",
        "package_id": slug,
        "package_type": "mcp_server",
        "display_name": display_name,
        "description": server.get("description", ""),
        "version": "1.0.0",
        "server_name": server_name,
        "server_display_name": display_name.replace(" MCP Server", "").strip(),
        "transport_type": server.get("transport_type", "sse"),
        "scope": server.get("scope", "ecosystem"),
        "is_internal": server.get("is_internal", True),
        "is_official": server.get("is_official", False),
        "provides_capabilities": extract_capabilities(server),
        "required_secrets": server.get("required_secrets", []),
        "action_cost": server.get("action_cost", 1),
        "author": "LaborForge",
        "author_url": "https://laborforge.io",
        "license": "MIT",
        "created_at": "2026-02-18",
        "repository": "https://github.com/laborforge/laborforge",
        "tags": ["mcp-server", server.get("scope", "ecosystem")],
    }

    # Add tool count if available
    mcp_tools = server.get("capability_metadata", {}).get("mcp_tools", [])
    if mcp_tools:
        manifest["components"] = {"tools": len(mcp_tools)}

    return manifest


def create_server_yaml(server_name: str, server: Dict[str, Any]) -> Dict[str, Any]:
    """Create server.yaml content for a server."""
    server_yaml = {
        "name": server_name,
        "display_name": server.get("display_name", f"{server_name.title()} MCP Server"),
        "description": server.get("description", ""),
        "transport_type": server.get("transport_type", "sse"),
        "scope": server.get("scope", "ecosystem"),
        "is_internal": server.get("is_internal", True),
        "is_official": server.get("is_official", False),
        "action_cost": server.get("action_cost", 1),
    }

    # Add required_secrets
    if server.get("required_secrets"):
        server_yaml["required_secrets"] = server["required_secrets"]

    # Add config_schema
    if server.get("config_schema"):
        server_yaml["config_schema"] = server["config_schema"]

    # Add default_permissions
    if server.get("default_permissions"):
        server_yaml["default_permissions"] = server["default_permissions"]

    # Add capability_metadata (including mcp_tools)
    if server.get("capability_metadata"):
        server_yaml["capability_metadata"] = server["capability_metadata"]

    # Add default_capability_tags
    if server.get("default_capability_tags"):
        server_yaml["default_capability_tags"] = server["default_capability_tags"]

    return server_yaml


def create_package(server_name: str, server: Dict[str, Any], output_dir: Path) -> bool:
    """Create a complete package for an MCP server."""
    slug = slugify(server_name)
    package_dir = output_dir / slug

    # Create directory
    package_dir.mkdir(parents=True, exist_ok=True)

    # Create manifest.json
    manifest = create_manifest(server_name, server)
    manifest_path = package_dir / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")

    # Create server.yaml
    server_yaml = create_server_yaml(server_name, server)
    server_yaml_path = package_dir / "server.yaml"
    with open(server_yaml_path, "w", encoding="utf-8") as f:
        yaml.dump(
            server_yaml,
            f,
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
            width=100,
        )

    print(f"  Created package: {slug}")
    return True


def main():
    """Main entry point."""
    source_file = Path("imports/packages/platform/system/mcp_server_definitions.yaml")
    output_dir = Path("imports/packages/mcp_servers")

    if not source_file.exists():
        print(f"Error: Source file not found: {source_file}")
        return

    # Load source file
    with open(source_file, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    servers = data.get("mcp_servers", {})
    print(f"Found {len(servers)} MCP server definitions")
    print(f"Creating packages in {output_dir}...\n")

    # Create output directory
    output_dir.mkdir(parents=True, exist_ok=True)

    created = 0
    for server_name, server_config in servers.items():
        try:
            if create_package(server_name, server_config, output_dir):
                created += 1
        except Exception as e:
            print(f"  Error creating {server_name}: {e}")

    print(f"\nCreated {created}/{len(servers)} packages")


if __name__ == "__main__":
    main()
