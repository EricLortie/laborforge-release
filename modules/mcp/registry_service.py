"""
MCP Server Registry Service

CRUD operations for the MCP Server Registry - the internal catalog of
MCP servers that can be discovered, installed, and managed.

Usage:
    from modules.mcp.registry_service import MCPRegistryService
    
    service = MCPRegistryService(db)
    
    # Add a discovered server
    server = service.add_server(
        registry_id="github:server-github",
        name="github",
        display_name="GitHub MCP Server",
        description="Interact with GitHub repositories",
        ...
    )
    
    # Search the registry
    results = service.search(query="github", categories=["source-control"])
"""

import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_, func

from modules.models import MCPServerRegistry, MCPServerDefinition, MCPServerInstance
from modules.mcp.tenancy import resolve_runtime_instance_for_definition

logger = logging.getLogger(__name__)


def _scan_install_command_async(
    command: str,
    server_name: str,
    ecosystem_id: Optional[int] = None,
    mcp_server_id: Optional[int] = None,
) -> None:
    """
    Scan an install command for security vulnerabilities (async background).

    This is called during server registration to detect malicious install commands.
    """
    try:
        from modules.security.skill_scanner import get_scanner_service
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            scanner = get_scanner_service(db)
            if not scanner.is_available:
                logger.debug("Skill scanner not available, skipping install command scan")
                return

            result = scanner.scan_install_command(
                command=command,
                server_name=server_name,
                mcp_server_id=mcp_server_id,
                ecosystem_id=ecosystem_id,
            )

            if not result.is_safe:
                logger.warning(
                    f"SECURITY: Install command for '{server_name}' has vulnerabilities: "
                    f"{result.critical_count} critical, {result.high_count} high severity findings"
                )
            else:
                logger.debug(f"Install command for '{server_name}' passed security scan")
        finally:
            db.close()

    except Exception as e:
        # Don't block registration on scanner failures
        logger.warning(f"Failed to scan install command for '{server_name}': {e}")


class MCPRegistryService:
    """
    Service for managing the MCP Server Registry.
    
    Provides CRUD operations and search functionality for the catalog
    of discoverable MCP servers.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    # =========================================================================
    # Create Operations
    # =========================================================================
    
    def add_server(
        self,
        registry_id: str,
        name: str,
        display_name: str,
        description: Optional[str] = None,
        source_type: str = "discovered",
        source_url: Optional[str] = None,
        source_registry: Optional[str] = None,
        install_type: str = "npm",
        install_command: Optional[str] = None,
        docker_image: Optional[str] = None,
        transport_type: str = "stdio",
        required_secrets: Optional[List[Dict]] = None,
        config_schema: Optional[Dict] = None,
        default_config: Optional[Dict] = None,
        categories: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        is_official: bool = False,
        discovered_by_agent_id: Optional[int] = None
    ) -> MCPServerRegistry:
        """
        Add a new MCP server to the registry.
        
        Args:
            registry_id: Unique identifier (e.g., "github:server-github")
            name: Short name (e.g., "github")
            display_name: Human-readable name
            description: Description of the server
            source_type: One of "official", "community", "discovered", "manual"
            source_url: URL where it was found
            source_registry: Source registry (github, npm, etc.)
            install_type: Installation type (npm, uvx, docker, http)
            install_command: Command to install/run
            docker_image: Docker image if applicable
            transport_type: MCP transport (stdio, sse, http)
            required_secrets: List of required secret configurations
            config_schema: JSON Schema for configuration
            default_config: Default configuration values
            categories: List of categories
            tags: List of tags
            is_official: Whether from official MCP repo
            discovered_by_agent_id: Agent that discovered this server
            
        Returns:
            Created MCPServerRegistry instance
            
        Raises:
            ValueError: If registry_id already exists
        """
        # Check for existing
        existing = self.get_by_registry_id(registry_id)
        if existing:
            raise ValueError(f"Server with registry_id '{registry_id}' already exists")
        
        server = MCPServerRegistry(
            registry_id=registry_id,
            name=name,
            display_name=display_name,
            description=description,
            source_type=source_type,
            source_url=source_url,
            source_registry=source_registry,
            install_type=install_type,
            install_command=install_command,
            docker_image=docker_image,
            transport_type=transport_type,
            required_secrets=required_secrets or [],
            config_schema=config_schema or {},
            default_config=default_config or {},
            categories=categories or [],
            tags=tags or [],
            is_official=is_official,
            discovered_by_agent_id=discovered_by_agent_id
        )
        
        self.db.add(server)
        self.db.commit()
        self.db.refresh(server)

        # Scan install command for security vulnerabilities
        if install_command:
            _scan_install_command_async(
                command=install_command,
                server_name=name,
                mcp_server_id=None,  # Registry server, not yet installed
            )

        logger.info(f"Added MCP server to registry: {registry_id}")
        return server
    
    def add_or_update_server(
        self,
        registry_id: str,
        **kwargs
    ) -> tuple:
        """
        Add a new server or update if exists.
        
        Returns:
            Tuple of (server, created: bool)
        """
        existing = self.get_by_registry_id(registry_id)
        
        if existing:
            # Update existing
            for key, value in kwargs.items():
                if hasattr(existing, key) and value is not None:
                    setattr(existing, key, value)
            existing.updated_at = datetime.now(timezone.utc)
            self.db.commit()
            self.db.refresh(existing)
            logger.info(f"Updated MCP server in registry: {registry_id}")
            return existing, False
        else:
            # Create new
            server = self.add_server(registry_id=registry_id, **kwargs)
            return server, True
    
    # =========================================================================
    # Read Operations
    # =========================================================================
    
    def get_by_id(self, server_id: int) -> Optional[MCPServerRegistry]:
        """Get a server by database ID."""
        return self.db.query(MCPServerRegistry).filter(
            MCPServerRegistry.id == server_id
        ).first()
    
    def get_by_registry_id(self, registry_id: str) -> Optional[MCPServerRegistry]:
        """Get a server by registry ID."""
        return self.db.query(MCPServerRegistry).filter(
            MCPServerRegistry.registry_id == registry_id
        ).first()
    
    def get_by_name(self, name: str) -> Optional[MCPServerRegistry]:
        """Get a server by name."""
        return self.db.query(MCPServerRegistry).filter(
            MCPServerRegistry.name == name,
            MCPServerRegistry.is_active == True
        ).first()
    
    def list_all(
        self,
        include_inactive: bool = False,
        include_deprecated: bool = False
    ) -> List[MCPServerRegistry]:
        """List all servers in the registry."""
        query = self.db.query(MCPServerRegistry)
        
        if not include_inactive:
            query = query.filter(MCPServerRegistry.is_active == True)
        
        if not include_deprecated:
            query = query.filter(MCPServerRegistry.is_deprecated == False)
        
        return query.order_by(MCPServerRegistry.popularity_score.desc()).all()
    
    def search(
        self,
        query: Optional[str] = None,
        categories: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        source_type: Optional[str] = None,
        source_registry: Optional[str] = None,
        is_official: Optional[bool] = None,
        is_verified: Optional[bool] = None,
        install_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[MCPServerRegistry]:
        """
        Search the registry with filters.
        
        Args:
            query: Text search in name, display_name, description
            categories: Filter by categories (any match)
            tags: Filter by tags (any match)
            source_type: Filter by source type
            source_registry: Filter by source registry
            is_official: Filter official servers
            is_verified: Filter verified servers
            install_type: Filter by install type
            limit: Maximum results
            offset: Offset for pagination
            
        Returns:
            List of matching servers
        """
        db_query = self.db.query(MCPServerRegistry).filter(
            MCPServerRegistry.is_active == True,
            MCPServerRegistry.is_deprecated == False
        )
        
        # Text search
        if query:
            search_term = f"%{query.lower()}%"
            db_query = db_query.filter(
                or_(
                    func.lower(MCPServerRegistry.name).like(search_term),
                    func.lower(MCPServerRegistry.display_name).like(search_term),
                    func.lower(MCPServerRegistry.description).like(search_term)
                )
            )
        
        # Category filter (JSON array contains)
        if categories:
            category_conditions = []
            for cat in categories:
                category_conditions.append(
                    MCPServerRegistry.categories.contains([cat])
                )
            db_query = db_query.filter(or_(*category_conditions))
        
        # Tag filter (JSON array contains)
        if tags:
            tag_conditions = []
            for tag in tags:
                tag_conditions.append(
                    MCPServerRegistry.tags.contains([tag])
                )
            db_query = db_query.filter(or_(*tag_conditions))
        
        # Simple filters
        if source_type:
            db_query = db_query.filter(MCPServerRegistry.source_type == source_type)
        
        if source_registry:
            db_query = db_query.filter(MCPServerRegistry.source_registry == source_registry)
        
        if is_official is not None:
            db_query = db_query.filter(MCPServerRegistry.is_official == is_official)
        
        if is_verified is not None:
            db_query = db_query.filter(MCPServerRegistry.is_verified == is_verified)
        
        if install_type:
            db_query = db_query.filter(MCPServerRegistry.install_type == install_type)
        
        # Order and paginate
        db_query = db_query.order_by(
            MCPServerRegistry.is_official.desc(),
            MCPServerRegistry.is_verified.desc(),
            MCPServerRegistry.popularity_score.desc()
        )

        return db_query.offset(offset).limit(limit).all()

    def count(
        self,
        query: Optional[str] = None,
        categories: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        source_type: Optional[str] = None,
        source_registry: Optional[str] = None,
        is_official: Optional[bool] = None,
        is_verified: Optional[bool] = None,
        install_type: Optional[str] = None,
    ) -> int:
        """
        Count servers matching filters (same filters as search).

        Returns:
            Total count of matching servers
        """
        db_query = self.db.query(func.count(MCPServerRegistry.id)).filter(
            MCPServerRegistry.is_active == True,
            MCPServerRegistry.is_deprecated == False
        )

        if query:
            search_term = f"%{query.lower()}%"
            db_query = db_query.filter(
                or_(
                    func.lower(MCPServerRegistry.name).like(search_term),
                    func.lower(MCPServerRegistry.display_name).like(search_term),
                    func.lower(MCPServerRegistry.description).like(search_term)
                )
            )

        if categories:
            category_conditions = [
                MCPServerRegistry.categories.contains([cat]) for cat in categories
            ]
            db_query = db_query.filter(or_(*category_conditions))

        if tags:
            tag_conditions = [
                MCPServerRegistry.tags.contains([tag]) for tag in tags
            ]
            db_query = db_query.filter(or_(*tag_conditions))

        if source_type:
            db_query = db_query.filter(MCPServerRegistry.source_type == source_type)

        if source_registry:
            db_query = db_query.filter(MCPServerRegistry.source_registry == source_registry)

        if is_official is not None:
            db_query = db_query.filter(MCPServerRegistry.is_official == is_official)

        if is_verified is not None:
            db_query = db_query.filter(MCPServerRegistry.is_verified == is_verified)

        if install_type:
            db_query = db_query.filter(MCPServerRegistry.install_type == install_type)

        return db_query.scalar() or 0

    def get_categories(self) -> List[str]:
        """Get all unique categories in the registry."""
        servers = self.list_all()
        categories = set()
        for server in servers:
            if server.categories:
                categories.update(server.categories)
        return sorted(list(categories))
    
    def get_tags(self) -> List[str]:
        """Get all unique tags in the registry."""
        servers = self.list_all()
        tags = set()
        for server in servers:
            if server.tags:
                tags.update(server.tags)
        return sorted(list(tags))
    
    def get_stats(self) -> Dict[str, Any]:
        """Get registry statistics."""
        total = self.db.query(MCPServerRegistry).count()
        active = self.db.query(MCPServerRegistry).filter(
            MCPServerRegistry.is_active == True
        ).count()
        official = self.db.query(MCPServerRegistry).filter(
            MCPServerRegistry.is_official == True
        ).count()
        verified = self.db.query(MCPServerRegistry).filter(
            MCPServerRegistry.is_verified == True
        ).count()
        
        by_source = self.db.query(
            MCPServerRegistry.source_type,
            func.count(MCPServerRegistry.id)
        ).group_by(MCPServerRegistry.source_type).all()
        
        by_install_type = self.db.query(
            MCPServerRegistry.install_type,
            func.count(MCPServerRegistry.id)
        ).group_by(MCPServerRegistry.install_type).all()
        
        return {
            "total": total,
            "active": active,
            "official": official,
            "verified": verified,
            "by_source_type": dict(by_source),
            "by_install_type": dict(by_install_type),
            "categories": self.get_categories(),
            "tags_count": len(self.get_tags())
        }
    
    # =========================================================================
    # Update Operations
    # =========================================================================
    
    def update_server(
        self,
        server_id: int,
        **kwargs
    ) -> Optional[MCPServerRegistry]:
        """Update a server's fields."""
        server = self.get_by_id(server_id)
        if not server:
            return None
        
        for key, value in kwargs.items():
            if hasattr(server, key) and value is not None:
                setattr(server, key, value)
        
        server.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(server)
        
        logger.info(f"Updated MCP server {server.registry_id}")
        return server
    
    def verify_server(self, server_id: int) -> bool:
        """Mark a server as verified."""
        server = self.get_by_id(server_id)
        if not server:
            return False
        
        server.is_verified = True
        server.last_verified_at = datetime.now(timezone.utc)
        self.db.commit()
        
        logger.info(f"Verified MCP server {server.registry_id}")
        return True
    
    def increment_popularity(self, server_id: int, amount: int = 1) -> bool:
        """Increment the popularity score."""
        server = self.get_by_id(server_id)
        if not server:
            return False
        
        server.popularity_score += amount
        self.db.commit()
        return True
    
    def deprecate_server(
        self,
        server_id: int,
        message: Optional[str] = None
    ) -> bool:
        """Mark a server as deprecated."""
        server = self.get_by_id(server_id)
        if not server:
            return False
        
        server.is_deprecated = True
        server.deprecation_message = message
        self.db.commit()
        
        logger.info(f"Deprecated MCP server {server.registry_id}")
        return True
    
    # =========================================================================
    # Delete Operations
    # =========================================================================
    
    def deactivate_server(self, server_id: int) -> bool:
        """Soft-delete a server (mark as inactive)."""
        server = self.get_by_id(server_id)
        if not server:
            return False
        
        server.is_active = False
        self.db.commit()
        
        logger.info(f"Deactivated MCP server {server.registry_id}")
        return True
    
    def delete_server(self, server_id: int) -> bool:
        """Hard-delete a server from the registry."""
        server = self.get_by_id(server_id)
        if not server:
            return False
        
        registry_id = server.registry_id
        self.db.delete(server)
        self.db.commit()
        
        logger.warning(f"Deleted MCP server {registry_id} from registry")
        return True
    
    # =========================================================================
    # Installation Helpers
    # =========================================================================
    
    def is_installed_for_ecosystem(
        self,
        registry_id: str,
        ecosystem_id: int
    ) -> bool:
        """Check if a registry server is installed for an ecosystem."""
        # Find the corresponding definition
        registry_server = self.get_by_registry_id(registry_id)
        if not registry_server:
            return False
        
        definition = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == registry_server.name
        ).first()
        if not definition:
            return False

        instance = resolve_runtime_instance_for_definition(
            self.db,
            definition,
            ecosystem_id=ecosystem_id,
            require_enabled=False,
        )

        return instance is not None
    
    def get_installation_status(
        self,
        ecosystem_id: int
    ) -> List[Dict[str, Any]]:
        """Get installation status for all registry servers for an ecosystem."""
        servers = self.list_all()
        results = []
        
        for server in servers:
            installed = self.is_installed_for_ecosystem(server.registry_id, ecosystem_id)
            results.append({
                "registry_id": server.registry_id,
                "name": server.name,
                "display_name": server.display_name,
                "installed": installed,
                "categories": server.categories,
                "is_official": server.is_official,
                "is_verified": server.is_verified
            })
        
        return results
    
    def create_definition_from_registry(
        self,
        registry_id: str
    ) -> Optional[MCPServerDefinition]:
        """
        Create an MCPServerDefinition from a registry entry.
        
        This is called when installing a server from the registry.
        """
        registry_server = self.get_by_registry_id(registry_id)
        if not registry_server:
            return None
        
        # Check if definition already exists
        existing_def = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == registry_server.name
        ).first()
        
        if existing_def:
            logger.debug(f"Definition already exists for {registry_server.name}")
            return existing_def
        
        # Create new definition
        definition = MCPServerDefinition(
            name=registry_server.name,
            display_name=registry_server.display_name,
            description=registry_server.description,
            transport_type=registry_server.transport_type or "stdio",
            scope="ecosystem",
            is_official=registry_server.is_official,
            is_internal=False,
            required_secrets=registry_server.required_secrets,
            config_schema=registry_server.config_schema,
            default_permissions={}
        )
        
        self.db.add(definition)
        self.db.commit()
        self.db.refresh(definition)
        
        logger.info(f"Created MCPServerDefinition from registry: {registry_server.name}")
        return definition

