"""
MCP Server Definitions Seeder.

Loads MCP server definitions from standalone package contracts in
`imports/packages/mcp_servers/`.
"""

import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple, Set
from sqlalchemy.orm import Session
from pydantic import ValidationError
from modules.models import (
    MCPServerDefinition,
    MCPServerInstance,
    MCPDiscoveredTool,
    MCPDiscoveredResource,
    AgentMCPPermission,
    DegradationEvent,
    DegradationState,
    RecoveryEvaluation,
)
from modules.mcp.tenancy import build_tenancy_metadata_from_config
from modules.import_package.models import MCPServerPackageManifest
from modules.import_package.reader import find_mcp_server_packages

logger = logging.getLogger(__name__)


def _load_manifest(manifest_path: Path) -> Optional[Dict[str, Any]]:
    """
    Load manifest.json if it exists.

    Args:
        manifest_path: Path to manifest.json

    Returns:
        Parsed manifest dict or None
    """
    if not manifest_path.exists():
        return None

    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning(f"Error loading manifest {manifest_path}: {e}")
        return None


def _validate_manifest(manifest: Dict[str, Any], package_dir: Path) -> Tuple[bool, List[str]]:
    """
    Validate manifest.json against MCPServerPackageManifest schema.

    Args:
        manifest: Parsed manifest dict
        package_dir: Package directory path for error context

    Returns:
        Tuple of (is_valid, list of error messages)
    """
    errors = []

    try:
        # Validate against Pydantic model
        MCPServerPackageManifest(**manifest)
    except ValidationError as e:
        for error in e.errors():
            field = ".".join(str(loc) for loc in error["loc"])
            errors.append(f"{field}: {error['msg']}")

    # Additional validation: check server.yaml exists
    server_yaml = package_dir / "server.yaml"
    if not server_yaml.exists():
        errors.append("Missing required server.yaml file")

    # Validate install_type consistency
    install_type = manifest.get("install_type", "docker")
    if install_type == "docker" and not manifest.get("docker_image"):
        # Docker install type should have an image (unless internal)
        if not manifest.get("is_internal", True):
            errors.append("docker install_type requires docker_image for external servers")

    if install_type == "local" and not manifest.get("prerequisites"):
        logger.debug(f"Package {package_dir.name}: local install_type without prerequisites")

    # Validate auth_type vs secrets
    auth_type = manifest.get("auth_type", "none")
    required_secrets = manifest.get("required_secrets", [])
    if auth_type == "api_key" and not required_secrets:
        errors.append("api_key auth_type requires at least one required_secret")

    return len(errors) == 0, errors


def _merge_manifest_into_config(config: Dict[str, Any], manifest: Dict[str, Any]) -> Dict[str, Any]:
    """
    Merge manifest.json data into server.yaml config.

    Manifest fields take precedence for metadata, while server.yaml
    is authoritative for runtime configuration.

    Args:
        config: Config from server.yaml
        manifest: Config from manifest.json

    Returns:
        Merged config dict
    """
    # Fields from manifest that should be merged (manifest takes precedence for metadata)
    manifest_fields = [
        "install_type",
        "docker_image",
        "prerequisites",
        "health_check",
        "auth_type",
        "action_cost",
        "target_ecosystems",
        "notes",
        "required_secrets",
        "optional_secrets",
        "provides_capabilities",
        "tool_count",
        "tool_groups",
        "author",
        "author_url",
        "license",
        "homepage",
        "repository",
        "version",
    ]

    for field in manifest_fields:
        if field in manifest and manifest[field] is not None:
            # For required_secrets, normalize to list of strings for DB storage
            if field == "required_secrets":
                secrets = manifest[field]
                if isinstance(secrets, list):
                    # Extract key names from structured secrets
                    config["required_secrets"] = [
                        s["key"] if isinstance(s, dict) else s
                        for s in secrets
                    ]
                    # Store full secret details in capability_metadata
                    if "capability_metadata" not in config:
                        config["capability_metadata"] = {}
                    config["capability_metadata"]["secret_details"] = secrets
            elif field == "action_cost":
                # Map to the DB field name
                config["default_action_point_cost"] = manifest[field]
            elif field == "provides_capabilities":
                # Store in capability_metadata
                if "capability_metadata" not in config:
                    config["capability_metadata"] = {}
                config["capability_metadata"]["provides"] = manifest[field]
            elif field == "tool_groups":
                # Store in capability_metadata
                if "capability_metadata" not in config:
                    config["capability_metadata"] = {}
                config["capability_metadata"]["tool_groups"] = manifest[field]
            elif field == "prerequisites":
                # Store in capability_metadata for install validation
                if "capability_metadata" not in config:
                    config["capability_metadata"] = {}
                config["capability_metadata"]["prerequisites"] = manifest[field]
            elif field == "health_check":
                # Store in capability_metadata
                if "capability_metadata" not in config:
                    config["capability_metadata"] = {}
                config["capability_metadata"]["health_check"] = manifest[field]
            elif field == "notes":
                # Store in capability_metadata
                if "capability_metadata" not in config:
                    config["capability_metadata"] = {}
                config["capability_metadata"]["notes"] = manifest[field]
            elif field in ("author", "author_url", "license", "homepage", "repository", "version"):
                # Store package metadata in capability_metadata
                if "capability_metadata" not in config:
                    config["capability_metadata"] = {}
                if "package_info" not in config["capability_metadata"]:
                    config["capability_metadata"]["package_info"] = {}
                config["capability_metadata"]["package_info"][field] = manifest[field]
            else:
                config[field] = manifest[field]

    # Mirror the manifest's package_id into capability_metadata so downstream
    # seeders (notably _seed_external_docker_mcp_instances → secret persistence
    # namespace) know which package this definition came from. The definition's
    # `name` is often the runtime server_name (e.g. "liminal-game"), while the
    # package_id is the directory slug (e.g. "liminal-game") — for most servers
    # they match, but the field is here to make the contract explicit and
    # survive future renames.
    if manifest.get("package_id"):
        if "capability_metadata" not in config:
            config["capability_metadata"] = {}
        config["capability_metadata"]["package_id"] = manifest["package_id"]

    return config


def _load_mcp_packages(packages_dir: Path) -> Dict[str, Dict[str, Any]]:
    """
    Load MCP server definitions from standalone packages.

    Loads server.yaml for runtime config and optionally merges
    manifest.json for enhanced metadata (prerequisites, health checks, etc.).

    Args:
        packages_dir: Path to imports/packages/mcp_servers/

    Returns:
        Dict mapping server_name -> config dict
    """
    servers = {}

    if not packages_dir.exists():
        logger.debug(f"MCP packages directory not found: {packages_dir}")
        return servers

    for reader in find_mcp_server_packages(packages_dir):
        try:
            errors = reader.validate()
            if errors:
                logger.warning(
                    "Skipping MCP package %s due to validation errors: %s",
                    reader.package_path,
                    errors,
                )
                continue

            config = reader.get_install_config()
            server_name = config.get("server_name") or config.get("name") or reader.package_id
            servers[server_name] = config
            logger.debug("Loaded MCP package: %s", server_name)
        except Exception as e:
            logger.warning(f"Error loading MCP package {reader.package_path}: {e}")
            continue

    return servers


def seed_mcp_definitions(db: Session, *, prune_obsolete: bool = False) -> None:
    """
    Load MCP server definitions and seed database.

    Args:
        db: Database session
        prune_obsolete: If True, remove MCPServerDefinitions whose packages
            no longer exist on disk (along with their instances and
            dependent rows). Off by default so normal idempotent seeds
            don't surprise-delete; the reset path should pass True to
            keep the registry in sync with the package tree.
    """
    from modules.import_path_resolver import get_packages_dir

    all_servers: Dict[str, Dict[str, Any]] = {}

    packages_dir = get_packages_dir() / "mcp_servers"
    if packages_dir.exists():
        package_servers = _load_mcp_packages(packages_dir)
        if package_servers:
            logger.info(f"Found {len(package_servers)} MCP server package(s)")
            all_servers.update(package_servers)

    if not all_servers:
        logger.warning("No MCP server definition packages found")
        return

    logger.info(f"Seeding {len(all_servers)} MCP server definition(s)...")

    try:
        for server_key, config in all_servers.items():
            try:
                _seed_server_definition(db, server_key, config, source="package")
            except Exception as e:
                logger.error(
                    f"Error seeding MCP server definition '{server_key}': {e}",
                    exc_info=True
                )
                # Continue with other servers even if one fails
                continue

        if prune_obsolete:
            cleanup_obsolete_definitions(db, current_names=set(all_servers.keys()))

        db.commit()
        logger.info("MCP definitions seeding complete")

    except Exception as e:
        logger.error(f"Error seeding MCP definitions: {e}", exc_info=True)
        db.rollback()
        raise


def cleanup_obsolete_definitions(
    db: Session,
    *,
    current_names: Optional[Set[str]] = None,
    packages_dir: Optional[Path] = None,
) -> int:
    """
    Remove ``MCPServerDefinition`` rows whose packages no longer exist
    in the ``imports/packages/mcp_servers/`` tree.

    Use this when a server package has been moved, renamed, or removed
    (e.g., the legacy ``polygone-ui`` package replaced by the generic
    platform ``ecosystem-ui`` server) so the next reset+seed cycle ends
    in a state that matches the source of truth on disk. Without this
    step, stale definitions accumulate forever and confuse downstream
    tooling (catalogs, integrity checks, package analyzer).

    Cascading deletes mirror ``seed_mcp_instances.cleanup_non_profile_instances``:
    instances + discovered tools + discovered resources + agent
    permissions + recovery evaluations + degradation events + degradation
    state, then the definition itself.

    Args:
        db: Database session.
        current_names: Optional pre-computed set of package names. When
            omitted the function scans ``imports/packages/mcp_servers/``
            itself.
        packages_dir: Optional override for the package directory (used
            by tests). Defaults to the import-path-resolver value.

    Returns:
        Number of definitions removed.
    """
    if current_names is None:
        from modules.import_path_resolver import get_packages_dir as _pkg_dir

        scan_root = packages_dir or (_pkg_dir() / "mcp_servers")
        if not scan_root.exists():
            logger.warning(
                "cleanup_obsolete_definitions: package dir not found at "
                f"{scan_root}; refusing to prune"
            )
            return 0
        current_names = _scan_package_names(scan_root)

    all_defs = db.query(MCPServerDefinition).all()
    removed = 0
    for definition in all_defs:
        if definition.name in current_names:
            continue

        logger.info(
            f"cleanup_obsolete_definitions: pruning {definition.name!r} "
            f"(id={definition.id}) — no matching package on disk"
        )

        instance_ids = [
            i.id
            for i in db.query(MCPServerInstance)
            .filter(MCPServerInstance.definition_id == definition.id)
            .all()
        ]

        if instance_ids:
            db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id.in_(instance_ids)
            ).delete(synchronize_session=False)
            db.query(MCPDiscoveredResource).filter(
                MCPDiscoveredResource.server_instance_id.in_(instance_ids)
            ).delete(synchronize_session=False)
            db.query(AgentMCPPermission).filter(
                AgentMCPPermission.mcp_instance_id.in_(instance_ids)
            ).delete(synchronize_session=False)
            db.query(RecoveryEvaluation).filter(
                RecoveryEvaluation.scope == "mcp_instance",
                RecoveryEvaluation.entity_id.in_(instance_ids),
            ).delete(synchronize_session=False)
            db.query(DegradationEvent).filter(
                DegradationEvent.scope == "mcp_instance",
                DegradationEvent.entity_id.in_(instance_ids),
            ).delete(synchronize_session=False)
            db.query(DegradationState).filter(
                DegradationState.scope == "mcp_instance",
                DegradationState.entity_id.in_(instance_ids),
            ).delete(synchronize_session=False)
            db.query(MCPServerInstance).filter(
                MCPServerInstance.id.in_(instance_ids)
            ).delete(synchronize_session=False)

        db.delete(definition)
        removed += 1

    if removed > 0:
        db.flush()
        logger.info(
            f"cleanup_obsolete_definitions: removed {removed} obsolete "
            f"definition(s) and their dependent rows"
        )
    return removed


def _scan_package_names(packages_dir: Path) -> Set[str]:
    """Return the set of server names present as packages on disk.
    A package is a directory under ``packages_dir`` whose ``manifest.json``
    declares a ``server_name``. Directories without manifests are
    skipped (they're not packages).
    """
    names: Set[str] = set()
    for child in packages_dir.iterdir():
        if not child.is_dir():
            continue
        manifest_path = child / "manifest.json"
        if not manifest_path.exists():
            continue
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
        except Exception as exc:
            logger.warning(
                f"_scan_package_names: failed to read {manifest_path}: {exc}"
            )
            continue
        name = manifest.get("server_name") or manifest.get("package_id")
        if isinstance(name, str) and name:
            names.add(name)
    return names


def _seed_server_definition(
    db: Session, server_key: str, config: dict, source: str = "monolithic"
) -> None:
    """
    Seed or update a single MCP server definition.

    Args:
        db: Database session
        server_key: Server identifier (e.g., 'heygen', 'github')
        config: Server configuration from YAML
        source: Where the config came from ('package' or 'monolithic')
    """
    # Check if definition already exists
    existing = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == server_key
    ).first()
    capability_metadata = build_tenancy_metadata_from_config(config)
    
    if existing:
        # Update existing definition
        logger.info(f"Updating existing MCP definition: {config.get('display_name', server_key)}")

        existing.display_name = config["display_name"]
        existing.description = config.get("description")
        existing.docker_image = config.get("docker_image")
        existing.transport_type = config.get("transport_type", "sse")
        existing.scope = config.get("scope", "ecosystem")
        existing.is_official = config.get("is_official", False)
        existing.is_internal = config.get("is_internal", False)
        existing.required_secrets = config.get("required_secrets", [])
        existing.config_schema = config.get("config_schema", {})
        existing.default_permissions = config.get("default_permissions", {})
        existing.capability_metadata = capability_metadata
        existing.default_action_point_cost = config.get("default_action_point_cost", config.get("action_cost", 5))
        # Capability-based tool resolution: default tags for tools from this server
        existing.default_capability_tags = config.get("default_capability_tags", [])
        # Auth type from manifest. Previously omitted, so every definition
        # silently defaulted to the column default ('static') regardless of
        # what the package declared. That's how liminal-game's
        # shared_secret_jwt auth wasn't being persisted even after PR #220
        # added the enum value — the auth_minter dispatched on auth_type,
        # but auth_type read 'static' from the DB and the JWT minter
        # never fired. Same issue for any package declaring 'oauth':
        # auth_minters.get_minter falls back to NoAuthMinter on unknown
        # values, but here the *known* manifest value just wasn't being
        # written.
        existing.auth_type = config.get("auth_type", "none")

        logger.info(f"  OK: Updated MCP definition: {config['display_name']} (action_cost={existing.default_action_point_cost})")

    else:
        # Create new definition
        logger.info(f"Creating new MCP definition: {config.get('display_name', server_key)}")

        definition = MCPServerDefinition(
            name=server_key,
            display_name=config["display_name"],
            description=config.get("description"),
            docker_image=config.get("docker_image"),
            transport_type=config.get("transport_type", "sse"),
            scope=config.get("scope", "ecosystem"),
            is_official=config.get("is_official", False),
            is_internal=config.get("is_internal", False),
            required_secrets=config.get("required_secrets", []),
            config_schema=config.get("config_schema", {}),
            default_permissions=config.get("default_permissions", {}),
            capability_metadata=capability_metadata,
            default_action_point_cost=config.get("default_action_point_cost", config.get("action_cost", 5)),
            # Capability-based tool resolution: default tags for tools from this server
            default_capability_tags=config.get("default_capability_tags", []),
            # Auth type from manifest (same fix as the update branch above).
            auth_type=config.get("auth_type", "none"),
        )

        db.add(definition)
        logger.info(f"  OK: Added MCP definition: {config['display_name']} (action_cost={definition.default_action_point_cost})")
        
        # Log capability metadata if present
        if definition.capability_metadata:
            cap_type = definition.capability_metadata.get('type')
            logger.info(f"    - Capability type: {cap_type}")

        # Log default capability tags if present
        if definition.default_capability_tags:
            logger.info(f"    - Default capability tags: {definition.default_capability_tags}")


# Standalone execution for manual seeding
if __name__ == "__main__":
    from modules.database import SessionLocal
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    logger.info("Starting MCP definitions seeding...")
    
    db = SessionLocal()
    try:
        seed_mcp_definitions(db)
        logger.info("Seeding completed successfully")
    except Exception as e:
        logger.error(f"Seeding failed: {e}")
        raise
    finally:
        db.close()


