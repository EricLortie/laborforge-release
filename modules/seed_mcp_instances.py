"""
MCP Server Instances Seeder

Creates MCP server instances based on scope defined in YAML definitions.
Uses a generic component-based approach instead of per-server functions.

Scope types:
- platform: Single instance, ecosystem_id=None, shared by all ecosystems
- ecosystem: One instance per ecosystem (for servers needing per-ecosystem secrets/config)
- user: Per-user instances (handled separately for local software like OBS/DaVinci)

Environment Profiles:
- local: Full capabilities including vision, browser, coding agent, local software
- dev: Core + infrastructure servers (no local software integrations)
- prod: Production-safe servers only

Set LABORFORGE_ENV to control which servers are seeded.
"""

import yaml
import logging
import asyncio
from pathlib import Path
from typing import Optional
from sqlalchemy import or_
from sqlalchemy.orm import Session
from modules.models import (
    MCPServerDefinition,
    MCPServerInstance,
    Ecosystem,
    MCPDiscoveredTool,
    MCPDiscoveredResource,
    AgentMCPPermission,
    DegradationEvent,
    DegradationState,
    RecoveryEvaluation,
)
from modules.mcp_environment_profiles import (
    get_platform_servers_for_environment,
    get_current_environment,
    get_skipped_servers,
    get_servers_for_environment,
)
from modules.mcp.constants import MCPServerStatus, SYNCABLE_STATUSES
from modules.mcp.tenancy import (
    get_connection_config_from_definition,
    get_tenancy_profile,
    requires_tenant_runtime,
)

logger = logging.getLogger(__name__)


def _get_action_point_cost(definition: MCPServerDefinition) -> int:
    """Get the action point cost from a definition."""
    if definition and hasattr(definition, 'default_action_point_cost') and definition.default_action_point_cost is not None:
        return definition.default_action_point_cost
    return 5  # Default for external/unknown servers


def _get_connection_config(definition: MCPServerDefinition) -> dict:
    """Extract connection config from definition's capability_metadata."""
    return get_connection_config_from_definition(definition)


def _definition_seed_enabled(definition: MCPServerDefinition) -> bool:
    """Return whether package metadata allows runtime instances to be seeded."""
    metadata = definition.capability_metadata if isinstance(definition.capability_metadata, dict) else {}
    return bool(metadata.get("seed_enabled", True))


def _disable_existing_instances_for_definition(db: Session, definition: MCPServerDefinition) -> int:
    """Disable existing instances for definitions that are intentionally off in YAML."""
    disabled_count = 0
    instances = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.enabled == True,
    ).all()
    for instance in instances:
        instance.enabled = False
        instance.status = MCPServerStatus.DISABLED.value
        instance.last_error = "Disabled by MCP package seed configuration"
        disabled_count += 1
    if disabled_count:
        db.commit()
        logger.info("Disabled %d instance(s) for MCP definition %s", disabled_count, definition.name)
    return disabled_count


def _run_tool_discovery(instance: MCPServerInstance) -> dict:
    """Run tool discovery for an instance. Returns result dict."""
    try:
        from modules.mcp.tool_discovery import get_tool_discovery_service

        discovery_service = get_tool_discovery_service()

        async def discover():
            return await discovery_service.discover_and_sync_tools(instance.id)

        return asyncio.run(discover())
    except Exception as e:
        logger.warning(f"Tool discovery failed for {instance.instance_name}: {e}")
        return {"success": False, "error": str(e)}


def _create_or_update_instance(
    db: Session,
    definition: MCPServerDefinition,
    ecosystem_id: Optional[int],
    instance_name: str,
    connection_config: dict,
    secrets: dict = None,
    discover_tools: bool = True
) -> MCPServerInstance:
    """
    Create or update an MCP server instance.

    Args:
        db: Database session
        definition: MCP server definition
        ecosystem_id: Ecosystem ID or None for platform-wide
        instance_name: Unique instance name
        connection_config: Connection configuration dict
        secrets: Optional secrets dict
        discover_tools: Whether to run tool discovery

    Returns:
        The created or updated MCPServerInstance
    """
    existing = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.ecosystem_id == ecosystem_id
    ).first()

    if existing:
        existing.connection_config = connection_config
        existing.secrets = secrets or {}
        existing.enabled = True
        existing.base_action_point_cost = _get_action_point_cost(definition)
        # Don't change status if already active/healthy/external
        if existing.status not in (MCPServerStatus.ACTIVE.value, MCPServerStatus.HEALTHY.value, MCPServerStatus.EXTERNAL.value):
            existing.status = MCPServerStatus.PENDING.value
        logger.debug(f"  Updated {instance_name}")
        return existing

    # Convergence: route through MCPInstanceService.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import MCPInstanceService

    create_result = MCPInstanceService(db=db).upsert_by_instance_name(
        instance_name=instance_name,
        definition_id=definition.id,
        ecosystem_id=ecosystem_id,
        fields={
            "connection_config": connection_config,
            "secrets": secrets or {},
            "is_active": True,
            "status": MCPServerStatus.PENDING.value,
            "base_action_point_cost": _get_action_point_cost(definition),
        },
    )
    if not create_result.success or create_result.entity is None:
        raise RuntimeError(
            f"MCPInstanceService.upsert_by_instance_name failed for "
            f"{instance_name}: {create_result.error}"
        )
    instance = create_result.entity
    # Commit so the tool discovery query below sees this instance.
    db.commit()

    logger.info(f"  Created {instance_name}")

    if discover_tools:
        result = _run_tool_discovery(instance)
        if result.get("success"):
            instance.status = MCPServerStatus.HEALTHY.value  # Tools discovered successfully
            logger.debug(f"    Discovered {result.get('tools_discovered', 0)} tools")
        else:
            instance.status = MCPServerStatus.ERROR.value
            logger.warning(f"    Tool discovery failed: {result.get('error')}")

    return instance


def _seed_mcp_by_definition(
    db: Session,
    server_name: str,
    ecosystems: list = None,
    api_keys_data: dict = None,
    discover_tools: bool = True
) -> int:
    """
    Seed MCP server instances based on the definition's scope.

    This is the generic seeding function that respects the scope defined in YAML.

    Args:
        db: Database session
        server_name: Name of the MCP server (matches MCPServerDefinition.name)
        ecosystems: List of Ecosystem objects (required for ecosystem-scoped servers)
        api_keys_data: Optional API keys data for servers requiring secrets
        discover_tools: Whether to run tool discovery

    Returns:
        Number of instances created/updated
    """
    definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == server_name
    ).first()

    if not definition:
        logger.warning(f"{server_name} MCP Server definition not found - skipping")
        return 0

    if not _definition_seed_enabled(definition):
        _disable_existing_instances_for_definition(db, definition)
        logger.info(f"{server_name} MCP Server definition disabled by package metadata - skipping instance seeding")
        return 0

    # External-Docker servers that declare `allowed_ecosystems` are handled
    # exclusively by `_seed_external_docker_mcp_instances` below. Without
    # this guard, this function ALSO iterates every ecosystem and creates
    # an instance row regardless of the allow-list — producing duplicate
    # rows for the allowed ecosystems and spurious error-status rows for
    # the disallowed ones (verified live: liminal-game had 9 rows where
    # it should have had 2, with 7 of them stuck in `status=error` and
    # empty `secrets` because the external-docker path never updated them).
    capability_metadata = definition.capability_metadata or {}
    if (
        not bool(getattr(definition, "is_internal", True))
        and definition.docker_image
        and definition.scope == "ecosystem"
        and capability_metadata.get("allowed_ecosystems")
    ):
        logger.debug(
            "%s is an external Docker server with allowed_ecosystems — "
            "deferring instance seeding to _seed_external_docker_mcp_instances",
            server_name,
        )
        return 0

    connection_config = _get_connection_config(definition)
    tenancy_profile = get_tenancy_profile(definition)
    instances_count = 0

    if tenancy_profile.shared_runtime:
        # Single platform-wide instance
        instance_name = f"{server_name}-mcp-server"
        _create_or_update_instance(
            db=db,
            definition=definition,
            ecosystem_id=None,
            instance_name=instance_name,
            connection_config=connection_config,
            discover_tools=discover_tools
        )
        instances_count = 1

    elif requires_tenant_runtime(definition):
        if not ecosystems:
            logger.warning(f"{server_name} is ecosystem-scoped but no ecosystems provided")
            return 0

        # Get any per-ecosystem secrets
        ecosystem_keys = (api_keys_data or {}).get("ecosystem_keys", {})

        for ecosystem in ecosystems:
            eco_keys = ecosystem_keys.get(ecosystem.slug, {})

            # Map server names to their secret keys in api_keys.yaml
            secret_mapping = {
                'search': 'tavily_api_key',
                'browserbase': 'browserbase_api_key',
                'firecrawl': 'firecrawl_api_key',
            }

            secrets = {}
            if server_name in secret_mapping:
                secret_key = secret_mapping[server_name]
                secret_value = eco_keys.get(secret_key)
                if secret_value and secret_value != "placeholder":
                    secrets = {"api_key": secret_value}

            instance_name = f"{server_name}-{ecosystem.slug}"
            _create_or_update_instance(
                db=db,
                definition=definition,
                ecosystem_id=ecosystem.id,
                instance_name=instance_name,
                connection_config=connection_config,
                secrets=secrets,
                discover_tools=discover_tools
            )
            instances_count += 1

    elif tenancy_profile.classification == "local_or_user_scoped":
        # User-scoped servers are handled separately (OBS, DaVinci, etc.)
        logger.debug(f"{server_name} is user-scoped - handled separately")
        return 0

    return instances_count


def cleanup_non_profile_instances(db: Session, environment: str = None) -> int:
    """
    Remove MCP server instances that don't belong in the current environment profile.

    This is useful when switching environments or cleaning up after profile changes.

    Args:
        db: Database session
        environment: Environment profile (auto-detected if None)

    Returns:
        Number of instances removed
    """
    env = environment or get_current_environment()
    profile_servers = get_servers_for_environment(env)

    # Get all instances
    instances = db.query(MCPServerInstance).all()
    removed_count = 0

    for instance in instances:
        definition = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.id == instance.definition_id
        ).first()

        if definition and (
            definition.name not in profile_servers
            or not _definition_seed_enabled(definition)
        ):
            # Also delete discovered tools for this instance
            db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == instance.id
            ).delete()
            db.query(MCPDiscoveredResource).filter(
                MCPDiscoveredResource.server_instance_id == instance.id
            ).delete()
            db.query(AgentMCPPermission).filter(
                AgentMCPPermission.mcp_instance_id == instance.id
            ).delete()
            db.query(RecoveryEvaluation).filter(
                RecoveryEvaluation.scope == "mcp_instance",
                RecoveryEvaluation.entity_id == instance.id,
            ).delete()
            db.query(DegradationEvent).filter(
                DegradationEvent.scope == "mcp_instance",
                DegradationEvent.entity_id == instance.id,
            ).delete()
            db.query(DegradationState).filter(
                DegradationState.scope == "mcp_instance",
                DegradationState.entity_id == instance.id,
            ).delete()

            db.delete(instance)
            removed_count += 1
            logger.info(f"  Removed inactive instance: {definition.name}")

    if removed_count > 0:
        db.commit()
        logger.info(f"Cleaned up {removed_count} non-profile instances")

    return removed_count


def seed_mcp_instances(db: Session, *, discover_tools: bool = True, environment: str = None, cleanup: bool = False) -> None:
    """
    Create MCP server instances based on definitions and environment profile.

    Uses a generic component-based approach:
    - Platform-scoped servers get 1 instance (ecosystem_id=None)
    - Ecosystem-scoped servers get 1 instance per ecosystem
    - User-scoped servers are handled separately (local software)

    Environment profiles control which servers are seeded:
    - local: Full capabilities (browser, vision, coding agent, local software)
    - dev: Core + infrastructure (no local software integrations)
    - prod: Production-safe servers only

    Args:
        db: Database session
        discover_tools: Whether to run tool discovery for new instances
        environment: Override environment ('local', 'dev', 'prod', 'minimal')
                    If None, auto-detects from LABORFORGE_ENV
        cleanup: If True, remove instances for servers not in the current profile
    """
    # Optionally cleanup instances not in current profile
    if cleanup:
        logger.info("Cleaning up instances not in current environment profile...")
        cleanup_non_profile_instances(db, environment)

    api_keys_file = Path("config/api_keys.yaml")
    api_keys_data = {}

    if api_keys_file.exists():
        logger.info("Loading API keys for MCP instances...")
        with open(api_keys_file, 'r', encoding='utf-8') as f:
            api_keys_data = yaml.safe_load(f) or {}
    else:
        logger.warning("API keys file not found - proceeding with internal servers only")

    # Get all ecosystems
    ecosystems = db.query(Ecosystem).all()
    if not ecosystems:
        logger.warning("No ecosystems found in database")
        return

    # Determine environment and get server list
    env = environment or get_current_environment()
    platform_servers = get_platform_servers_for_environment(env)
    skipped = get_skipped_servers(env)

    logger.info(f"Environment: {env}")
    logger.info(f"Seeding MCP instances for {len(ecosystems)} ecosystem(s)...")
    logger.info(f"  Active servers: {len(platform_servers)}")
    if skipped:
        logger.info(f"  Skipped servers: {', '.join(sorted(skipped))}")

    try:
        # ============================================
        # PLATFORM-SCOPED SERVERS (1 instance each)
        # ============================================
        logger.info(f"Seeding {len(platform_servers)} platform-scoped servers...")
        for server_name in platform_servers:
            _seed_mcp_by_definition(
                db=db,
                server_name=server_name,
                ecosystems=ecosystems,
                api_keys_data=api_keys_data,
                discover_tools=discover_tools
            )

        # ============================================
        # USER-SCOPED SERVERS (local software)
        # ============================================
        # These require special handling for local software connections
        _seed_local_software_mcp_instances(db, api_keys_data, ecosystems)

        # ============================================
        # EXTERNAL DOCKER MCP SERVERS
        # ============================================
        # External MCP servers running in Docker (e.g., Liminal game platform)
        # These are seeded for their allowed_ecosystems only
        _seed_external_docker_mcp_instances(
            db,
            ecosystems,
            discover_tools,
            environment=env,
        )

        # ============================================
        # CLEANUP: Backfill tool discovery for instances missing tools
        # ============================================
        if discover_tools:
            _discover_tools_for_instances_missing_tools(db)

        db.commit()
        logger.info("MCP instances seeding complete")

    except Exception as e:
        logger.error(f"Error seeding MCP instances: {e}", exc_info=True)
        db.rollback()
        raise


def _discover_tools_for_instances_missing_tools(db: Session) -> None:
    """
    Best-effort backfill: for any enabled MCPServerInstance whose discovery
    hasn't populated tools yet, run discovery to sync tools.

    A note on the status filter:
      Previously this query filtered ``status in ('active','pending','error')``,
      which silently excluded ``healthy``. That left a real failure mode invisible:
      an instance can transition to HEALTHY via the health checker even when
      ``last_tool_sync IS NULL`` and zero rows exist in ``mcp_discovered_tools``.
      The symptom was post-seed audits reporting "hundreds of missing job tools"
      while the underlying servers were perfectly fine — discovery just never ran
      for them. We now use ``SYNCABLE_STATUSES`` (pending/active/healthy/external),
      and additionally include any enabled instance whose ``last_tool_sync IS NULL``
      regardless of status (defence in depth: if a future status is added we still
      catch the never-synced case).
    """
    logger.info("Checking for instances missing discovered tools...")

    instances_to_check = db.query(MCPServerInstance).filter(
        MCPServerInstance.enabled == True,
        or_(
            MCPServerInstance.status.in_(SYNCABLE_STATUSES),
            MCPServerInstance.last_tool_sync.is_(None),
        ),
    ).all()

    backfilled = 0
    promoted = 0
    for instance in instances_to_check:
        tool_count = db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance_id == instance.id
        ).count()

        if tool_count > 0:
            if instance.status in (MCPServerStatus.PENDING.value, MCPServerStatus.ERROR.value):
                instance.status = MCPServerStatus.HEALTHY.value
                instance.last_error = None
                promoted += 1
                logger.info(
                    "  Marked %s healthy (%d discovered tools already present)",
                    instance.instance_name,
                    tool_count,
                )
        else:
            logger.info(f"  Running discovery for {instance.instance_name} (0 tools, status={instance.status}, last_tool_sync={instance.last_tool_sync})")
            result = _run_tool_discovery(instance)
            if result.get("success"):
                instance.status = MCPServerStatus.HEALTHY.value
                backfilled += 1
                logger.info(f"    Discovered {result.get('tools_discovered', 0)} tools")
            else:
                logger.warning(f"    Discovery failed: {result.get('error')}")

    logger.info(
        "Tool-discovery backfill complete: %d instance(s) backfilled, %d promoted to healthy",
        backfilled,
        promoted,
    )


def _resolve_external_secrets(
    db: Session,
    definition_name: str,
    package_id: str,
    ecosystem_id: int,
    required_secrets: list,
) -> dict:
    """
    Resolve required_secrets for an external Docker MCP server instance.

    Returns a dict suitable for ``MCPServerInstance.secrets`` (the JSONB
    column the JWT minter reads from). Side-effect: persists each resolved
    value to ``ecosystem_secrets`` under
    ``system:<package_namespace>:<key_lower>`` so the discovery filter
    (is_server_configured Pattern 5) finds it.

    Acquisition methods (manifest field ``required_secrets[].acquisition_method``):
      - ``environment`` (default): read ``os.environ[env_var]``
      - ``generate``: read ecosystem_secrets first; if absent, mint
        ``secrets.token_urlsafe(32)`` and persist
      - ``manual``: read ecosystem_secrets only; never auto-generate

    Unresolved secrets do not block — the discovery filter will surface
    "missing required credentials" downstream, and operators can populate
    the value via /api/admin/secrets or by re-running with the env var
    set. The seeder is purposefully non-fatal so a missing one-off secret
    doesn't cascade to fail the whole reset.

    Args:
        db: Database session
        definition_name: MCPServerDefinition.name (used as fallback namespace)
        package_id: Source package_id from manifest (preferred namespace)
        ecosystem_id: Ecosystem to scope ecosystem_secrets to
        required_secrets: List of dicts (or strings) from the manifest's
            required_secrets field

    Returns:
        dict of {secret_name: secret_value} for ready secrets
    """
    import os
    import secrets as _secrets_module

    from modules.services.credential_service import UnifiedCredentialService

    cred_service = UnifiedCredentialService(
        db, ecosystem_id=ecosystem_id, allow_admin_fallback=True,
    )

    # Namespace used for ecosystem_secrets writes. Prefer package_id from the
    # manifest (matches is_server_configured Pattern 5 lookup); fall back to
    # the definition name with hyphens→underscores for legacy entries.
    namespace = (package_id or definition_name or "").lower().replace("-", "_")

    resolved: dict = {}

    for secret_def in required_secrets:
        # Tolerate string form ("LIMINAL_AUTH_SECRET") and dict form. The
        # manifest's canonical field is `key`; older callers may have used
        # `name`. env_var typically equals key, but can be overridden.
        if isinstance(secret_def, str):
            secret_name = secret_def
            env_var = secret_def
            acquisition = "environment"
            description = None
        elif isinstance(secret_def, dict):
            secret_name = (
                secret_def.get("key")
                or secret_def.get("name")
                or secret_def.get("env_var")
            )
            env_var = secret_def.get("env_var") or secret_name
            acquisition = (secret_def.get("acquisition_method") or "environment").lower()
            description = secret_def.get("description")
        else:
            continue

        if not secret_name:
            continue

        key_lower = secret_name.lower()
        store_key = secret_name  # The key under which we write to instance.secrets

        # Always check ecosystem_secrets first — that's the durable store.
        existing = cred_service.get_system_secret(namespace, key_lower)

        value: Optional[str] = None
        if existing:
            value = existing
            logger.debug(
                "    [secret %s/%s] reusing existing ecosystem_secrets value",
                namespace, key_lower,
            )
        elif acquisition == "generate":
            value = _secrets_module.token_urlsafe(32)
            ok = cred_service.set_system_secret(
                namespace, key_lower, value,
                created_by_user_id=None,
            )
            if ok:
                logger.info(
                    "    [secret %s/%s] generated and persisted to ecosystem_secrets",
                    namespace, key_lower,
                )
            else:
                logger.warning(
                    "    [secret %s/%s] generated but persistence to ecosystem_secrets failed; "
                    "instance.secrets will hold the value but a future reset will regenerate",
                    namespace, key_lower,
                )
        elif acquisition in ("environment", ""):
            value = os.environ.get(env_var) if env_var else None
            if value:
                # Mirror into ecosystem_secrets so the filter Pattern 5 sees it
                # AND the value survives the next reset cycle when the env var
                # may no longer be set.
                cred_service.set_system_secret(
                    namespace, key_lower, value, created_by_user_id=None,
                )
                logger.debug(
                    "    [secret %s/%s] resolved from env(%s) and mirrored to ecosystem_secrets",
                    namespace, key_lower, env_var,
                )
        elif acquisition == "manual":
            # ecosystem_secrets is the only source; we already checked.
            logger.info(
                "    [secret %s/%s] acquisition_method=manual; awaiting operator-supplied value",
                namespace, key_lower,
            )
        else:
            logger.warning(
                "    [secret %s/%s] unknown acquisition_method=%r — falling back to environment",
                namespace, key_lower, acquisition,
            )
            value = os.environ.get(env_var) if env_var else None

        if value:
            resolved[store_key] = value

    return resolved


def _seed_external_docker_mcp_instances(
    db: Session,
    ecosystems: list,
    discover_tools: bool = True,
    environment: str = None,
) -> None:
    """
    Seed external Docker-based MCP server instances.

    External MCP servers run in Docker containers outside the main LaborForge stack
    but are accessible via the Docker network. Examples include:
    - The Liminal (AI game platform)
    - Third-party MCP servers

    These servers have:
    - is_internal = False (not built into LaborForge platform)
    - capability_metadata.allowed_ecosystems (list of ecosystem slugs)
    - docker_image (Docker image to run)

    Instances are seeded only for ecosystems in `allowed_ecosystems`.

    Args:
        db: Database session
        ecosystems: List of Ecosystem objects
        discover_tools: Whether to run tool discovery
    """
    logger.info("Seeding external Docker MCP server instances...")
    active_servers = get_servers_for_environment(environment)

    # Find external MCP server definitions that have ecosystem restrictions
    # External servers: is_internal=False, have docker_image, and are ecosystem-scoped
    all_definitions = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.is_internal == False,
        MCPServerDefinition.docker_image.isnot(None),
        MCPServerDefinition.scope == 'ecosystem'
    ).all()

    # Filter to only those with allowed_ecosystems in capability_metadata
    external_definitions = []
    for defn in all_definitions:
        cap_meta = defn.capability_metadata or {}
        if cap_meta.get('allowed_ecosystems'):
            external_definitions.append(defn)

    if not external_definitions:
        logger.debug("  No external Docker MCP server definitions found")
        return

    # Build ecosystem lookup by slug
    ecosystem_by_slug = {eco.slug: eco for eco in ecosystems}

    for definition in external_definitions:
        if getattr(definition, "enabled", True) is False:
            logger.info(f"  {definition.name}: Definition disabled - skipping")
            continue
        if definition.name not in active_servers:
            logger.info(f"  {definition.name}: Not active for current environment - skipping")
            continue

        # Get allowed ecosystems from capability_metadata
        capability_metadata = definition.capability_metadata or {}
        allowed_slugs = capability_metadata.get('allowed_ecosystems', [])

        if not allowed_slugs:
            logger.debug(f"  {definition.name}: No allowed_ecosystems defined - skipping")
            continue

        # Get connection URL from capability_metadata.mcp_connection.url
        mcp_connection = capability_metadata.get('mcp_connection', {})
        connection_url = mcp_connection.get('url')

        if not connection_url:
            logger.warning(f"  {definition.name}: No connection URL found - skipping")
            continue

        logger.info(f"  Processing external server: {definition.name}")

        # Create instances for each allowed ecosystem
        for slug in allowed_slugs:
            ecosystem = ecosystem_by_slug.get(slug)
            if not ecosystem:
                logger.debug(f"    Ecosystem '{slug}' not found - skipping")
                continue

            instance_name = f"{definition.name}-{ecosystem.slug}"

            connection_config = {
                "url": connection_url,
                "transport": mcp_connection.get('transport', 'http'),
                "timeout": mcp_connection.get('timeout', 30),
            }

            # Resolve secrets for this instance. Three acquisition methods are
            # supported, in priority order per spec:
            #
            #   environment (default) — read os.environ[<env_var>] at seed time.
            #     The CLI is expected to have populated the env var before the
            #     api container started (compose interpolation +
            #     docker/.secrets.env). Empty env → secret unresolved.
            #
            #   generate — produce a fresh URL-safe token at seed time, persist
            #     it to ecosystem_secrets (so subsequent resets re-use it AND
            #     the discovery filter sees it via Pattern 5), and mirror into
            #     the instance row's secrets JSONB.
            #
            #   manual — read existing ecosystem_secrets value, never auto-
            #     generate. Operator must populate via /api/admin/secrets or
            #     equivalent before reset.
            #
            # The resolved secret value lands in the instance.secrets JSONB
            # under the manifest's `name` (or env_var if name omitted) — the
            # JWT minter (SharedSecretJwtMinter._resolve_signing_secret) reads
            # it from there.
            #
            # We also write to ecosystem_secrets so:
            #   - Pattern 5 of is_server_configured passes immediately
            #   - the secret survives reset cycles that wipe instance rows
            #     but not ecosystem_secrets rows
            #   - operator-facing inspection tools find one canonical row
            # `secret_details` carries the structured required_secrets metadata
            # (acquisition_method, env_var, description) — populated by
            # seed_mcp_definitions._merge_manifest_into_config. The definition's
            # `required_secrets` column carries only the key names.
            secrets = _resolve_external_secrets(
                db=db,
                definition_name=definition.name,
                package_id=capability_metadata.get('package_id') or definition.name,
                ecosystem_id=ecosystem.id,
                required_secrets=capability_metadata.get('secret_details', []),
            )

            _create_or_update_external_instance(
                db=db,
                definition=definition,
                ecosystem_id=ecosystem.id,
                instance_name=instance_name,
                connection_config=connection_config,
                secrets=secrets,
                discover_tools=discover_tools
            )

    db.commit()
    logger.info("  External Docker MCP instances seeding complete")


def _create_or_update_external_instance(
    db: Session,
    definition: MCPServerDefinition,
    ecosystem_id: int,
    instance_name: str,
    connection_config: dict,
    secrets: dict = None,
    discover_tools: bool = True
) -> MCPServerInstance:
    """
    Create or update an external MCP server instance.

    External instances have status='external' to indicate they're not managed
    by the platform's standard lifecycle (health checks, auto-restart, etc.).
    """
    existing = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.ecosystem_id == ecosystem_id
    ).first()

    if existing:
        existing.connection_config = connection_config
        existing.secrets = secrets or {}
        existing.enabled = True
        existing.base_action_point_cost = _get_action_point_cost(definition)
        # Keep external status
        if existing.status != MCPServerStatus.EXTERNAL.value:
            existing.status = MCPServerStatus.EXTERNAL.value
        logger.info(f"    OK: Updated {instance_name}")
        return existing

    # Convergence: route through MCPInstanceService. External servers
    # ship with status="external" because they're managed outside our
    # container runtime; the service preserves whatever status the
    # caller passes.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import MCPInstanceService

    external_result = MCPInstanceService(
        db=db, auto_commit=False,
    ).upsert_by_instance_name(
        instance_name=instance_name,
        definition_id=definition.id,
        ecosystem_id=ecosystem_id,
        fields={
            "connection_config": connection_config,
            "secrets": secrets or {},
            "is_active": True,
            "status": MCPServerStatus.EXTERNAL.value,
            "base_action_point_cost": _get_action_point_cost(definition),
        },
    )
    if not external_result.success or external_result.entity is None:
        raise RuntimeError(
            f"MCPInstanceService.upsert_by_instance_name failed for "
            f"{instance_name}: {external_result.error}"
        )
    instance = external_result.entity
    db.flush()

    logger.info(f"    OK: Created {instance_name}")

    # Optionally run tool discovery (external servers may not be reachable during seeding)
    if discover_tools:
        try:
            result = _run_tool_discovery(instance)
            if result.get("success"):
                logger.debug(f"      Discovered {result.get('tools_discovered', 0)} tools")
            else:
                # Don't mark as error - external servers may not be running yet
                logger.debug(f"      Tool discovery deferred: {result.get('error')}")
        except Exception as e:
            logger.debug(f"      Tool discovery deferred: {e}")

    return instance


def _seed_local_software_mcp_instances(
    db: Session,
    api_keys_data: dict,
    ecosystems: list
) -> None:
    """
    Seed local software MCP server instances.

    This includes:
    - Video production: OBS Studio, DaVinci Resolve
    - Game development: Unity Editor (MCP for Unity)

    These are EXTERNAL local servers that run on the user's machine, not in Docker.
    They require local software installations and are only seeded for ecosystems
    that have credentials configured in api_keys.yaml or are in allowed_ecosystems.
    """
    logger.info("Seeding local software MCP server instances...")

    # Seed video production instances
    _seed_video_production_instances(db, api_keys_data, ecosystems)

    # Seed game development instances (Unity-MCP)
    _seed_game_development_instances(db, ecosystems)


def _seed_game_development_instances(
    db: Session,
    ecosystems: list
) -> None:
    """
    Seed game development MCP server instances (Unity-MCP).

    Unity-MCP is seeded for ecosystems that are in its allowed_ecosystems list
    (currently: polygone, admin). No secrets required for local Unity connection.
    """
    unity_definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == "unity-mcp"
    ).first()

    if not unity_definition:
        logger.debug("  Unity-MCP definition not found - skipping")
        return

    # Get allowed ecosystems from capability_metadata or default to POLYGONE/admin
    cap_meta = unity_definition.capability_metadata or {}
    allowed_slugs = cap_meta.get('allowed_ecosystems', ['polygone', 'admin'])

    ecosystem_by_slug = {eco.slug: eco for eco in ecosystems}

    for slug in allowed_slugs:
        ecosystem = ecosystem_by_slug.get(slug)
        if not ecosystem:
            logger.debug(f"  Ecosystem '{slug}' not found - skipping Unity-MCP")
            continue

        _seed_unity_mcp_instance(db, unity_definition, ecosystem)


def _seed_unity_mcp_instance(
    db: Session,
    definition: MCPServerDefinition,
    ecosystem
) -> None:
    """Seed Unity-MCP server instance for an ecosystem."""
    # Use Docker internal network when running in container
    connection_url = "http://host.docker.internal:21000/mcp"

    existing = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.ecosystem_id == ecosystem.id
    ).first()

    connection_config = {
        "url": connection_url,
        "transport": "http",
        "timeout": 60,  # Longer timeout for script compilation, test runs
        "headers": {
            "Accept": "text/event-stream"
        }
    }

    reachable = False
    reachability_error = None
    try:
        from modules.mcp.validation import check_server_health

        reachable, _elapsed_ms, reachability_error = asyncio.run(
            check_server_health(connection_url, timeout=3.0)
        )
    except Exception as exc:  # pragma: no cover - best effort only
        reachability_error = str(exc)

    is_enabled = bool(reachable)
    instance_status = MCPServerStatus.EXTERNAL.value if reachable else MCPServerStatus.DISABLED.value
    instance_error = None if reachable else (
        "Optional local software not running: Unity MCP bridge unavailable. "
        "Start it when needed."
        + (f" ({reachability_error})" if reachability_error else "")
    )

    if existing:
        existing.connection_config = connection_config
        existing.enabled = is_enabled
        existing.status = instance_status
        existing.last_error = instance_error
        existing.base_action_point_cost = _get_action_point_cost(definition)
        logger.info(
            "    OK: Updated Unity-MCP instance for %s (%s)",
            ecosystem.slug,
            "available" if reachable else "optional-disabled",
        )
    else:
        # Convergence: route through MCPInstanceService.
        # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import MCPInstanceService

        unity_result = MCPInstanceService(
            db=db, auto_commit=False,
        ).upsert_by_instance_name(
            instance_name=f"unity-mcp-{ecosystem.slug}",
            definition_id=definition.id,
            ecosystem_id=ecosystem.id,
            fields={
                "connection_config": connection_config,
                "is_active": is_enabled,
                "status": instance_status,
                "base_action_point_cost": _get_action_point_cost(definition),
                # last_error is in IGNORE_FIELDS; set via the focused
                # set_status helper instead. The seeder's "optional-disabled"
                # case carries an error string the runtime cares about.
            },
        )
        if not unity_result.success or unity_result.entity is None:
            raise RuntimeError(
                f"MCPInstanceService.upsert_by_instance_name failed for "
                f"unity-mcp-{ecosystem.slug}: {unity_result.error}"
            )
        instance = unity_result.entity
        if instance_error is not None:
            instance.last_error = instance_error
        logger.info(
            "    OK: Created Unity-MCP instance for %s (%s)",
            ecosystem.slug,
            "available" if reachable else "optional-disabled",
        )


def _seed_video_production_instances(
    db: Session,
    api_keys_data: dict,
    ecosystems: list
) -> None:
    """
    Seed local video production MCP server instances (OBS Studio, DaVinci Resolve).

    These require credentials configured in api_keys.yaml.
    """
    logger.info("  Seeding video production instances...")

    obs_definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == "obs-studio"
    ).first()

    davinci_definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == "davinci-resolve"
    ).first()

    if not obs_definition and not davinci_definition:
        logger.info("  No video production server definitions found - skipping")
        return

    ecosystems_data = api_keys_data.get("ecosystems", {})

    for ecosystem in ecosystems:
        eco_data = ecosystems_data.get(ecosystem.slug, {})
        local_mcp = eco_data.get("local_mcp_servers", {})

        if not local_mcp:
            continue

        logger.info(f"  Processing ecosystem: {ecosystem.slug}")

        if obs_definition and local_mcp.get("obs_studio"):
            _seed_obs_studio_instance(db, obs_definition, ecosystem, local_mcp["obs_studio"])

        if davinci_definition and local_mcp.get("davinci_resolve"):
            _seed_davinci_resolve_instance(db, davinci_definition, ecosystem, local_mcp["davinci_resolve"])


def _seed_obs_studio_instance(
    db: Session,
    definition: MCPServerDefinition,
    ecosystem,
    config: dict
) -> None:
    """Seed OBS Studio MCP server instance for an ecosystem."""
    host = config.get("host", "localhost")
    port = config.get("port", "4455")
    password = config.get("password", "")

    # Use Docker internal network when running in container
    # obs-proxy is the Docker service name on laborforge_network
    connection_url = "http://obs-proxy:8889/mcp"

    existing = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.ecosystem_id == ecosystem.id
    ).first()

    connection_config = {
        "url": connection_url,
        "transport": "http",
        "timeout": 30,
        "obs_host": host,
        "obs_port": port,
        "obs_password": password,
    }

    reachable = False
    reachability_error = None
    try:
        from modules.mcp.validation import check_server_health

        reachable, _elapsed_ms, reachability_error = asyncio.run(
            check_server_health(connection_url, timeout=3.0)
        )
    except Exception as exc:  # pragma: no cover - best effort only
        reachability_error = str(exc)

    is_enabled = bool(reachable)
    instance_status = MCPServerStatus.EXTERNAL.value if reachable else MCPServerStatus.DISABLED.value
    instance_error = None if reachable else (
        "Optional local software not running: OBS Studio / obs-proxy unavailable. "
        "Start it when needed."
        + (f" ({reachability_error})" if reachability_error else "")
    )

    if existing:
        existing.connection_config = connection_config
        existing.enabled = is_enabled
        existing.status = instance_status
        existing.last_error = instance_error
        existing.base_action_point_cost = _get_action_point_cost(definition)
        logger.info(
            "    OK: Updated OBS Studio instance for %s (%s)",
            ecosystem.slug,
            "available" if reachable else "optional-disabled",
        )
    else:
        # Convergence: route through MCPInstanceService.
        # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import MCPInstanceService

        obs_result = MCPInstanceService(
            db=db, auto_commit=False,
        ).upsert_by_instance_name(
            instance_name=f"obs-studio-{ecosystem.slug}",
            definition_id=definition.id,
            ecosystem_id=ecosystem.id,
            fields={
                "connection_config": connection_config,
                "is_active": is_enabled,
                "status": instance_status,
                "base_action_point_cost": _get_action_point_cost(definition),
            },
        )
        if not obs_result.success or obs_result.entity is None:
            raise RuntimeError(
                f"MCPInstanceService.upsert_by_instance_name failed for "
                f"obs-studio-{ecosystem.slug}: {obs_result.error}"
            )
        instance = obs_result.entity
        if instance_error is not None:
            instance.last_error = instance_error
        logger.info(
            "    OK: Created OBS Studio instance for %s (%s)",
            ecosystem.slug,
            "available" if reachable else "optional-disabled",
        )


def _seed_davinci_resolve_instance(
    db: Session,
    definition: MCPServerDefinition,
    ecosystem,
    config: dict
) -> None:
    """Seed DaVinci Resolve MCP server instance for an ecosystem."""
    port = config.get("port", "8888")

    connection_url = f"http://host.docker.internal:{port}/mcp"

    existing = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.ecosystem_id == ecosystem.id
    ).first()

    connection_config = {
        "url": connection_url,
        "transport": "http",
        "timeout": 30,
    }

    reachable = False
    reachability_error = None
    try:
        from modules.mcp.validation import check_server_health

        reachable, _elapsed_ms, reachability_error = asyncio.run(
            check_server_health(connection_url, timeout=3.0)
        )
    except Exception as exc:  # pragma: no cover - best effort only
        reachability_error = str(exc)

    is_enabled = bool(reachable)
    instance_status = MCPServerStatus.EXTERNAL.value if reachable else MCPServerStatus.DISABLED.value
    instance_error = None if reachable else (
        "Optional local software not running: DaVinci Resolve bridge unavailable. "
        "Start it when needed."
        + (f" ({reachability_error})" if reachability_error else "")
    )

    if existing:
        existing.connection_config = connection_config
        existing.enabled = is_enabled
        existing.status = instance_status
        existing.last_error = instance_error
        existing.base_action_point_cost = _get_action_point_cost(definition)
        logger.info(
            "    OK: Updated DaVinci Resolve instance for %s (%s)",
            ecosystem.slug,
            "available" if reachable else "optional-disabled",
        )
    else:
        # Convergence: route through MCPInstanceService.
        # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import MCPInstanceService

        dav_result = MCPInstanceService(
            db=db, auto_commit=False,
        ).upsert_by_instance_name(
            instance_name=f"davinci-resolve-{ecosystem.slug}",
            definition_id=definition.id,
            ecosystem_id=ecosystem.id,
            fields={
                "connection_config": connection_config,
                "is_active": is_enabled,
                "status": instance_status,
                "base_action_point_cost": _get_action_point_cost(definition),
            },
        )
        if not dav_result.success or dav_result.entity is None:
            raise RuntimeError(
                f"MCPInstanceService.upsert_by_instance_name failed for "
                f"davinci-resolve-{ecosystem.slug}: {dav_result.error}"
            )
        instance = dav_result.entity
        if instance_error is not None:
            instance.last_error = instance_error
        logger.info(
            "    OK: Created DaVinci Resolve instance for %s (%s)",
            ecosystem.slug,
            "available" if reachable else "optional-disabled",
        )


# Standalone execution for manual seeding
if __name__ == "__main__":
    from modules.database import SessionLocal

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    logger.info("Starting MCP instances seeding...")

    db = SessionLocal()
    try:
        seed_mcp_instances(db)
        logger.info("Seeding completed successfully")
    except Exception as e:
        logger.error(f"Seeding failed: {e}")
        raise
    finally:
        db.close()
