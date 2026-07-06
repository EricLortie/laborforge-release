"""
MCP Resource and Prompt Discovery Service

Discovers resources and prompts from MCP servers, stores them in the database,
and keeps them synchronized with the latest server state.

Features:
- Automatic resource/prompt discovery from MCP servers
- Database persistence with deduplication
- Metadata extraction (uri, name, description, mime_type for resources)
- Metadata extraction (name, description, arguments for prompts)
- Change tracking
"""

import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as pg_insert

from modules.models import (
    MCPServerInstance,
    MCPDiscoveredResource,
    MCPDiscoveredPrompt
)
from modules.database import SessionLocal
from modules.mcp.client_manager import get_mcp_client_manager

logger = logging.getLogger(__name__)


class MCPResourceDiscoveryService:
    """
    Service for discovering and synchronizing resources and prompts from MCP servers.

    This service handles the complete lifecycle of MCP resource/prompt discovery:
    1. Connect to MCP server
    2. List available resources/prompts
    3. Extract metadata
    4. Store/update in database
    5. Track changes

    Usage:
        service = MCPResourceDiscoveryService()
        await service.discover_and_sync_resources(server_id)
        await service.discover_and_sync_prompts(server_id)
    """

    def __init__(self):
        self.client_manager = get_mcp_client_manager()

    async def discover_and_sync_resources(
        self,
        server_id: int,
        force_refresh: bool = False
    ) -> Dict[str, Any]:
        """
        Discover resources from an MCP server and sync to database.

        Args:
            server_id: ID of the MCP server instance
            force_refresh: If True, re-discover even if recently synced

        Returns:
            Dictionary with sync results
        """
        try:
            logger.info("Starting resource discovery for MCP server %d", server_id)

            # Verify server exists and is enabled
            session = SessionLocal()
            try:
                server = session.query(MCPServerInstance).filter(
                    MCPServerInstance.id == server_id
                ).first()

                if not server:
                    return {
                        "success": False,
                        "error": f"MCP server {server_id} not found"
                    }

                if not server.enabled:
                    return {
                        "success": False,
                        "error": f"MCP server {server_id} is disabled"
                    }
            finally:
                session.close()

            # Discover resources from MCP server
            discovered_resources = await self.client_manager.discover_resources(server_id)

            if not discovered_resources:
                logger.info("No resources discovered from MCP server %d", server_id)
                return {
                    "success": True,
                    "resources_discovered": 0,
                    "resources_added": 0,
                    "resources_updated": 0,
                    "resources_removed": 0
                }

            # Sync to database
            result = self._sync_resources_to_db(server_id, discovered_resources)

            logger.info(
                "Resource discovery complete for server %d: %d discovered, %d added, %d updated, %d removed",
                server_id,
                result["resources_discovered"],
                result["resources_added"],
                result["resources_updated"],
                result["resources_removed"]
            )

            return result

        except Exception as e:
            logger.error("Resource discovery failed for server %d: %s", server_id, e, exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }

    async def discover_and_sync_prompts(
        self,
        server_id: int,
        force_refresh: bool = False
    ) -> Dict[str, Any]:
        """
        Discover prompts from an MCP server and sync to database.

        Args:
            server_id: ID of the MCP server instance
            force_refresh: If True, re-discover even if recently synced

        Returns:
            Dictionary with sync results
        """
        try:
            logger.info("Starting prompt discovery for MCP server %d", server_id)

            # Verify server exists and is enabled
            session = SessionLocal()
            try:
                server = session.query(MCPServerInstance).filter(
                    MCPServerInstance.id == server_id
                ).first()

                if not server:
                    return {
                        "success": False,
                        "error": f"MCP server {server_id} not found"
                    }

                if not server.enabled:
                    return {
                        "success": False,
                        "error": f"MCP server {server_id} is disabled"
                    }
            finally:
                session.close()

            # Discover prompts from MCP server
            discovered_prompts = await self.client_manager.discover_prompts(server_id)

            if not discovered_prompts:
                logger.info("No prompts discovered from MCP server %d", server_id)
                return {
                    "success": True,
                    "prompts_discovered": 0,
                    "prompts_added": 0,
                    "prompts_updated": 0,
                    "prompts_removed": 0
                }

            # Sync to database
            result = self._sync_prompts_to_db(server_id, discovered_prompts)

            logger.info(
                "Prompt discovery complete for server %d: %d discovered, %d added, %d updated, %d removed",
                server_id,
                result["prompts_discovered"],
                result["prompts_added"],
                result["prompts_updated"],
                result["prompts_removed"]
            )

            return result

        except Exception as e:
            logger.error("Prompt discovery failed for server %d: %s", server_id, e, exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }

    async def discover_all(
        self,
        server_id: int,
        force_refresh: bool = False
    ) -> Dict[str, Any]:
        """
        Discover all resources and prompts from an MCP server.

        Args:
            server_id: ID of the MCP server instance
            force_refresh: If True, re-discover even if recently synced

        Returns:
            Combined results for resources and prompts
        """
        resources_result = await self.discover_and_sync_resources(server_id, force_refresh)
        prompts_result = await self.discover_and_sync_prompts(server_id, force_refresh)

        return {
            "success": resources_result.get("success", False) or prompts_result.get("success", False),
            "resources": resources_result,
            "prompts": prompts_result
        }

    def _sync_resources_to_db(
        self,
        server_id: int,
        discovered_resources: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Sync discovered resources to the database.
        """
        session = SessionLocal()
        try:
            resources_added = 0
            resources_updated = 0

            # Get existing resources for this server
            existing_resources = session.query(MCPDiscoveredResource).filter(
                MCPDiscoveredResource.server_instance_id == server_id
            ).all()
            existing_uris = {r.uri: r for r in existing_resources}
            discovered_uris = set()

            for resource_data in discovered_resources:
                uri = resource_data.get("uri", "")
                if not uri:
                    continue

                # Convert Pydantic AnyUrl to string for database compatibility
                uri = str(uri)

                discovered_uris.add(uri)
                name = resource_data.get("name", uri.split("/")[-1])
                description = resource_data.get("description")
                mime_type = resource_data.get("mime_type")

                if uri in existing_uris:
                    # Update existing resource
                    existing = existing_uris[uri]
                    existing.name = name
                    existing.description = description
                    existing.mime_type = mime_type
                    existing.last_discovered = datetime.now(timezone.utc)
                    resources_updated += 1
                else:
                    # Add new resource
                    new_resource = MCPDiscoveredResource(
                        server_instance_id=server_id,
                        uri=uri,
                        name=name,
                        description=description,
                        mime_type=mime_type,
                        enabled=True
                    )
                    session.add(new_resource)
                    resources_added += 1

            # Mark resources that are no longer discovered as disabled
            resources_removed = 0
            for uri, existing in existing_uris.items():
                if uri not in discovered_uris:
                    existing.enabled = False
                    resources_removed += 1

            session.commit()

            return {
                "success": True,
                "resources_discovered": len(discovered_resources),
                "resources_added": resources_added,
                "resources_updated": resources_updated,
                "resources_removed": resources_removed
            }

        except Exception as e:
            session.rollback()
            logger.error("Failed to sync resources to database: %s", e, exc_info=True)
            raise
        finally:
            session.close()

    def _sync_prompts_to_db(
        self,
        server_id: int,
        discovered_prompts: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Sync discovered prompts to the database.
        """
        session = SessionLocal()
        try:
            prompts_added = 0
            prompts_updated = 0

            # Get existing prompts for this server
            existing_prompts = session.query(MCPDiscoveredPrompt).filter(
                MCPDiscoveredPrompt.server_instance_id == server_id
            ).all()
            existing_names = {p.prompt_name: p for p in existing_prompts}
            discovered_names = set()

            for prompt_data in discovered_prompts:
                name = prompt_data.get("name", "")
                if not name:
                    continue

                discovered_names.add(name)
                description = prompt_data.get("description")
                arguments = prompt_data.get("arguments", [])

                if name in existing_names:
                    # Update existing prompt
                    existing = existing_names[name]
                    existing.description = description
                    existing.arguments = arguments
                    existing.last_discovered = datetime.now(timezone.utc)
                    prompts_updated += 1
                else:
                    # Add new prompt
                    new_prompt = MCPDiscoveredPrompt(
                        server_instance_id=server_id,
                        prompt_name=name,
                        description=description,
                        arguments=arguments,
                        enabled=True
                    )
                    session.add(new_prompt)
                    prompts_added += 1

            # Mark prompts that are no longer discovered as disabled
            prompts_removed = 0
            for name, existing in existing_names.items():
                if name not in discovered_names:
                    existing.enabled = False
                    prompts_removed += 1

            session.commit()

            return {
                "success": True,
                "prompts_discovered": len(discovered_prompts),
                "prompts_added": prompts_added,
                "prompts_updated": prompts_updated,
                "prompts_removed": prompts_removed
            }

        except Exception as e:
            session.rollback()
            logger.error("Failed to sync prompts to database: %s", e, exc_info=True)
            raise
        finally:
            session.close()

    def get_resources_for_server(
        self,
        server_id: int,
        db: Optional[Session] = None,
        enabled_only: bool = True
    ) -> List[MCPDiscoveredResource]:
        """
        Get all discovered resources for an MCP server.

        Args:
            server_id: ID of the MCP server instance
            db: Optional database session
            enabled_only: If True, only return enabled resources

        Returns:
            List of MCPDiscoveredResource objects
        """
        close_session = False
        if db is None:
            db = SessionLocal()
            close_session = True

        try:
            query = db.query(MCPDiscoveredResource).filter(
                MCPDiscoveredResource.server_instance_id == server_id
            )

            if enabled_only:
                query = query.filter(MCPDiscoveredResource.enabled == True)

            return query.all()

        finally:
            if close_session:
                db.close()

    def get_prompts_for_server(
        self,
        server_id: int,
        db: Optional[Session] = None,
        enabled_only: bool = True
    ) -> List[MCPDiscoveredPrompt]:
        """
        Get all discovered prompts for an MCP server.

        Args:
            server_id: ID of the MCP server instance
            db: Optional database session
            enabled_only: If True, only return enabled prompts

        Returns:
            List of MCPDiscoveredPrompt objects
        """
        close_session = False
        if db is None:
            db = SessionLocal()
            close_session = True

        try:
            query = db.query(MCPDiscoveredPrompt).filter(
                MCPDiscoveredPrompt.server_instance_id == server_id
            )

            if enabled_only:
                query = query.filter(MCPDiscoveredPrompt.enabled == True)

            return query.all()

        finally:
            if close_session:
                db.close()


# Global singleton instance
_resource_discovery_service: Optional[MCPResourceDiscoveryService] = None


def get_resource_discovery_service() -> MCPResourceDiscoveryService:
    """Get the global MCP resource discovery service instance."""
    global _resource_discovery_service
    if _resource_discovery_service is None:
        _resource_discovery_service = MCPResourceDiscoveryService()
    return _resource_discovery_service
