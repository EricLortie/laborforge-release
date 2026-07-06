"""
MCP Instance Manager

Handles automatic creation and management of MCP server instances for ecosystems.
This enables dynamic provisioning of MCP servers when ecosystems add API keys via UI.
"""

import logging
import asyncio
import threading
from typing import Optional
from sqlalchemy.orm import Session

from modules.models import MCPServerDefinition, MCPServerInstance, Ecosystem
from modules.mcp.constants import MCPServerStatus
from modules.mcp.tenancy import (
    get_connection_config_from_definition,
    resolve_runtime_instance_for_definition,
    uses_shared_runtime,
)

logger = logging.getLogger(__name__)


# Mapping of API key provider names to MCP definition names
MCP_PROVIDER_MAPPING = {
    # "heygen": "heygen",  # Removed - HeyGen is now a traditional provider
    "firecrawl": "firecrawl",
    # Add more MCP providers here as they're added
}


def is_mcp_provider(provider: str) -> bool:
    """
    Check if a provider is backed by an MCP server.
    
    Args:
        provider: Provider name (e.g., "heygen", "openai")
        
    Returns:
        True if provider is MCP-backed, False otherwise
    """
    return provider.lower() in MCP_PROVIDER_MAPPING


def get_mcp_providers() -> list:
    """
    Get list of all MCP-backed provider names.
    
    Returns:
        List of provider names (e.g., ["heygen", "firecrawl"])
    """
    return list(MCP_PROVIDER_MAPPING.keys())


def _trigger_tool_discovery_async(instance_id: int):
    """
    Trigger tool discovery for an MCP instance in a background thread.
    
    This is a fire-and-forget operation that doesn't block the API response.
    Tools will be discovered and cached in the database for the UI to display.
    
    Following MCP best practices:
    - Tools are discovered dynamically from the MCP server (source of truth)
    - Discovery results are cached in DB for performance
    - Background sync keeps cache fresh
    
    Args:
        instance_id: ID of the MCP server instance
    """
    def run_discovery():
        try:
            # Import here to avoid circular imports
            from modules.mcp.tool_discovery import MCPToolDiscoveryService
            
            # Run in a new event loop in this thread
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            try:
                service = MCPToolDiscoveryService()
                result = loop.run_until_complete(
                    service.discover_and_sync_tools(instance_id, force_refresh=True)
                )
                
                if result.get("success"):
                    logger.info(
                        f"Auto-discovered {result.get('tools_discovered', 0)} tools for MCP instance {instance_id}"
                    )
                else:
                    logger.warning(
                        f"Tool discovery failed for MCP instance {instance_id}: {result.get('error', 'Unknown error')}"
                    )
            finally:
                loop.close()
                
        except Exception as e:
            logger.error(
                f"Error in background tool discovery for instance {instance_id}: {e}",
                exc_info=True
            )
    
    # Start discovery in background thread (fire-and-forget)
    thread = threading.Thread(target=run_discovery, daemon=True)
    thread.start()
    logger.info(f"Started background tool discovery for MCP instance {instance_id}")


def create_or_update_mcp_instance(
    db: Session,
    ecosystem_id: int,
    provider: str,
    api_key: str,
    region: str = "us"
) -> Optional[MCPServerInstance]:
    """
    Automatically create or update an MCP server instance when an ecosystem adds an API key.
    
    This enables the same UX as traditional providers:
    - Admin adds API key in settings
    - Provider becomes available immediately
    - No manual MCP instance creation needed
    
    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem
        provider: Provider name (e.g., "heygen")
        api_key: API key for the provider
        region: Geographic region (default: "us")
        
    Returns:
        MCPServerInstance if created/updated, None if provider is not MCP-backed
    """
    # Check if this is an MCP provider
    mcp_definition_name = MCP_PROVIDER_MAPPING.get(provider.lower())
    if not mcp_definition_name:
        logger.debug(f"Provider '{provider}' is not MCP-backed, skipping instance creation")
        return None
    
    # Get the MCP definition
    definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == mcp_definition_name
    ).first()
    
    if not definition:
        logger.warning(f"MCP definition not found for provider '{provider}' (looking for '{mcp_definition_name}')")
        return None

    if uses_shared_runtime(definition):
        shared_instance = resolve_runtime_instance_for_definition(
            db,
            definition,
            ecosystem_id=ecosystem_id,
            require_enabled=False,
        )
        if shared_instance:
            shared_instance.enabled = True
            if shared_instance.status not in (
                MCPServerStatus.ACTIVE.value,
                MCPServerStatus.HEALTHY.value,
                MCPServerStatus.EXTERNAL.value,
            ):
                shared_instance.status = MCPServerStatus.PENDING.value
            if not shared_instance.connection_config:
                shared_instance.connection_config = get_connection_config_from_definition(definition)
            db.commit()
            db.refresh(shared_instance)
            _trigger_tool_discovery_async(shared_instance.id)
            logger.info(
                "Using shared MCP runtime for provider %s via instance %s",
                provider,
                shared_instance.id,
            )
            return shared_instance

        # Convergence: shared/platform-wide instance via the service.
        # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import MCPInstanceService

        shared_result = MCPInstanceService(db=db).upsert_by_instance_name(
            instance_name=f"{definition.name}-mcp-server",
            definition_id=definition.id,
            ecosystem_id=None,
            fields={
                "container_name": None,
                "status": MCPServerStatus.PENDING.value,
                "connection_config": get_connection_config_from_definition(definition),
                "secrets": {},
                "is_active": True,
            },
        )
        if not shared_result.success or shared_result.entity is None:
            raise RuntimeError(
                f"MCPInstanceService.upsert_by_instance_name failed: "
                f"{shared_result.error}"
            )
        shared_instance = shared_result.entity
        _trigger_tool_discovery_async(shared_instance.id)
        logger.info(
            "Created shared MCP runtime instance %s for provider %s",
            shared_instance.id,
            provider,
        )
        return shared_instance
    
    # Get ecosystem
    ecosystem = db.query(Ecosystem).get(ecosystem_id)
    if not ecosystem:
        logger.error(f"Ecosystem {ecosystem_id} not found")
        return None
    
    # Check if instance already exists
    existing = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.ecosystem_id == ecosystem_id
    ).first()
    
    if existing:
        # Update existing instance's API key and re-enable
        logger.info(f"Updating existing MCP instance for {provider} in ecosystem {ecosystem.name} (ID: {existing.id})")
        existing.secrets = existing.secrets or {}
        existing.secrets["api_key"] = api_key
        existing.secrets["region"] = region
        existing.enabled = True
        existing.status = MCPServerStatus.PENDING.value  # Will be activated on first use
        
        # Update connection_config to use gateway if stdio
        if definition.transport_type == "stdio" and existing.connection_config.get("transport") != "gateway":
            previous_timeout = existing.connection_config.get("timeout", 300)
            existing.connection_config = get_connection_config_from_definition(definition)
            existing.connection_config["transport"] = "gateway"
            existing.connection_config["timeout"] = existing.connection_config.get("timeout", previous_timeout)
            logger.info(f"  ✓ Updated transport to gateway for stdio-based server")
        
        db.commit()
        db.refresh(existing)
        
        logger.info(f"  ✓ Updated MCP instance (ID: {existing.id})")
        logger.info(f"    - Provider: {provider}")
        logger.info(f"    - Ecosystem: {ecosystem.name} (ID: {ecosystem_id})")
        logger.info(f"    - Status: {existing.status}")
        
        # Auto-trigger tool discovery in background
        _trigger_tool_discovery_async(existing.id)
        
        return existing
    
    # Create new instance
    logger.info(f"Creating new MCP instance for {provider} in ecosystem {ecosystem.name}")
    
    # Build connection config from capability_metadata
    capability_metadata = definition.capability_metadata or {}
    mcp_connection = capability_metadata.get("mcp_connection", {})
    
    # For stdio-based MCP servers (Node.js), use the gateway transport
    # Gateway will spawn the stdio process and expose via HTTP
    transport_type = definition.transport_type or "stdio"
    if transport_type == "stdio":
        connection_config = get_connection_config_from_definition(definition)
        connection_config["transport"] = "gateway"
    else:
        # Direct HTTP/SSE connections
        connection_config = {
            "transport": transport_type,
            "command": mcp_connection.get("command", "npx"),
            "args": mcp_connection.get("args", []),
            "timeout": mcp_connection.get("timeout", 300)
        }
    
    # Store API key in secrets
    secrets = {
        "api_key": api_key,
        "region": region
    }
    
    # Convergence: per-ecosystem instance via the service.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import MCPInstanceService

    create_result = MCPInstanceService(db=db).upsert_by_instance_name(
        instance_name=f"{definition.display_name} ({ecosystem.name})",
        definition_id=definition.id,
        ecosystem_id=ecosystem_id,
        fields={
            "container_name": None,  # Most MCP servers use npx, not containers
            "status": "pending",  # Will be set to "active" after first successful connection
            "connection_config": connection_config,
            "secrets": secrets,
            "region": region,
            "cpu_limit": None,
            "memory_limit_mb": None,
            "is_active": True,
        },
    )
    if not create_result.success or create_result.entity is None:
        raise RuntimeError(
            f"MCPInstanceService.upsert_by_instance_name failed: "
            f"{create_result.error}"
        )
    instance = create_result.entity
    
    logger.info(f"  ✓ Created MCP instance (ID: {instance.id})")
    logger.info(f"    - Provider: {provider}")
    logger.info(f"    - Ecosystem: {ecosystem.name} (ID: {ecosystem_id})")
    logger.info(f"    - Region: {region}")
    logger.info(f"    - Transport: {connection_config['transport']}")
    logger.info(f"    - Status: {instance.status}")
    logger.info("")
    logger.info("NOTE: Instance will activate on first use")
    logger.info("      Tools will be discovered automatically")
    
    # Auto-trigger tool discovery in background
    _trigger_tool_discovery_async(instance.id)
    
    return instance


def disable_mcp_instance(
    db: Session,
    ecosystem_id: int,
    provider: str
) -> bool:
    """
    Disable an MCP server instance when an ecosystem removes an API key.
    
    Note: We disable rather than delete to preserve tool call history and logs.
    
    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem
        provider: Provider name (e.g., "heygen")
        
    Returns:
        True if instance was disabled, False if not found or not MCP-backed
    """
    # Check if this is an MCP provider
    mcp_definition_name = MCP_PROVIDER_MAPPING.get(provider.lower())
    if not mcp_definition_name:
        logger.debug(f"Provider '{provider}' is not MCP-backed, skipping instance deletion")
        return False
    
    # Get the MCP definition
    definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == mcp_definition_name
    ).first()
    
    if not definition:
        logger.warning(f"MCP definition not found for provider '{provider}'")
        return False

    if uses_shared_runtime(definition):
        logger.info(
            "Provider '%s' uses a shared MCP runtime; tenant credential removal does not disable the runtime instance",
            provider,
        )
        return True
    
    # Find the instance
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.ecosystem_id == ecosystem_id
    ).first()
    
    if not instance:
        logger.info(f"No MCP instance found for {provider} in ecosystem {ecosystem_id}")
        return False
    
    # Disable the instance (preserve history)
    logger.info(f"Disabling MCP instance for {provider} in ecosystem {ecosystem_id} (ID: {instance.id})")
    instance.enabled = False
    instance.status = MCPServerStatus.DISABLED.value
    # Clear the API key from secrets
    if instance.secrets:
        instance.secrets.pop("api_key", None)
    
    db.commit()
    
    logger.info(f"  ✓ Disabled MCP instance (ID: {instance.id})")
    
    return True


def get_mcp_instance_for_ecosystem(
    db: Session,
    ecosystem_id: int,
    provider: str
) -> Optional[MCPServerInstance]:
    """
    Get the MCP server instance for a specific ecosystem and provider.
    
    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem
        provider: Provider name (e.g., "heygen")
        
    Returns:
        MCPServerInstance if found, None otherwise
    """
    # Check if this is an MCP provider
    mcp_definition_name = MCP_PROVIDER_MAPPING.get(provider.lower())
    if not mcp_definition_name:
        return None
    
    # Get the MCP definition
    definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == mcp_definition_name
    ).first()
    
    if not definition:
        return None

    if uses_shared_runtime(definition):
        return resolve_runtime_instance_for_definition(
            db,
            definition,
            ecosystem_id=ecosystem_id,
            require_enabled=True,
        )
    
    # Find the instance
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.definition_id == definition.id,
        MCPServerInstance.ecosystem_id == ecosystem_id,
        MCPServerInstance.enabled == True
    ).first()
    
    return instance


