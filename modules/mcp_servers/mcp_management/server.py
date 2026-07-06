"""
MCP Management Server - External MCP Server Lifecycle Management

Provides comprehensive tools for discovering, installing, configuring,
and monitoring external MCP servers with multi-tenant credential isolation.

Key Capabilities:
- Discovery: Search MCP server registry, get server details
- Request: Request server installation (creates approval workflow)
- Install: Install/approve servers (elevated permissions)
- Configure: Set credentials with tenant isolation (credentials DO NOT cascade)
- Monitor: Health checks, telemetry, tool usage statistics
- Manage: Enable/disable, uninstall, refresh tool discovery
"""

import asyncio
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool, mcp_resource
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.mcp.state import evaluate_mcp_state
from modules.timeline.emitters import emit_scoped_timeline_event
from modules.mcp.tenancy import (
    get_runtime_probe_url,
    resolve_runtime_instance_for_definition,
    select_effective_runtime_instances,
)

logger = logging.getLogger(__name__)


class MCPManagementServer(BaseMCPServer):
    """
    MCP Management Server implementation.

    Provides external MCP server lifecycle management with proper
    multi-tenant isolation for credentials.
    """

    SERVER_NAME = "mcp-management-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "External MCP server discovery, installation, and management"

    def _get_accessible_instance(
        self,
        db,
        *,
        instance_id: int,
        ecosystem_id: int,
    ):
        from modules.models import MCPServerInstance

        instance = (
            db.query(MCPServerInstance)
            .filter(MCPServerInstance.id == instance_id)
            .first()
        )
        if not instance:
            return None

        if instance.ecosystem_id in {ecosystem_id, None, ADMIN_ECOSYSTEM_ID}:
            return instance
        return None

    def _get_visible_instances(self, db, ecosystem_id: int, include_disabled: bool = False):
        from modules.models import MCPServerInstance

        query = db.query(MCPServerInstance).filter(
            (MCPServerInstance.ecosystem_id == ecosystem_id)
            | (MCPServerInstance.ecosystem_id == None)
            | (MCPServerInstance.ecosystem_id == ADMIN_ECOSYSTEM_ID)
        )
        if not include_disabled:
            query = query.filter(MCPServerInstance.enabled == True)
        instances = query.all()
        return select_effective_runtime_instances(instances, ecosystem_id=ecosystem_id)

    # =========================================================================
    # DISCOVERY TOOLS (mcp.discover capability)
    # =========================================================================

    @mcp_tool(
        name="mcp_search_registry",
        title="Search MCP Registry",
        description="Search the MCP server registry for servers with specific capabilities",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_search_registry(
        self,
        query: str,
        category: Optional[str] = None,
        official_only: bool = False,
        verified_only: bool = False,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search the MCP server registry for servers matching a query.

        Args:
            query: Search query (e.g., "github", "database", "email")
            category: Optional category filter
            official_only: Only show official servers
            verified_only: Only show verified servers
            limit: Maximum results to return

        Returns:
            List of matching MCP servers with installation status
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not query:
            return {"status": "error", "error": "query is required"}

        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService

            service = MCPRegistryService(db)

            # Build search params
            servers = service.search(
                query=query,
                categories=[category] if category else None,
                limit=limit,
            )

            results = []
            for server in servers:
                # Filter by official/verified if requested
                if official_only and not server.is_official:
                    continue
                if verified_only and not server.is_verified:
                    continue

                # Check installation status
                is_installed = service.is_installed_for_ecosystem(
                    server.registry_id, ecosystem_id
                )

                results.append({
                    "registry_id": server.registry_id,
                    "name": server.name,
                    "display_name": server.display_name,
                    "description": server.description[:200] if server.description else None,
                    "categories": server.categories,
                    "tags": server.tags[:5] if server.tags else [],
                    "install_type": server.install_type,
                    "is_official": server.is_official,
                    "is_verified": server.is_verified,
                    "is_installed": is_installed,
                    "requires_credentials": bool(server.required_secrets),
                })

            return {
                "status": "success",
                "query": query,
                "category": category,
                "count": len(results),
                "servers": results[:limit],
            }

        except Exception as e:
            logger.exception(f"Error searching MCP registry: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_get_server_details",
        title="Get MCP Server Details",
        description="Get detailed information about a specific MCP server from the registry",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_get_server_details(
        self,
        registry_id: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get comprehensive details about an MCP server.

        Args:
            registry_id: The registry ID of the server (e.g., "official:github")

        Returns:
            Detailed server information including tools and requirements
        """
        if not registry_id:
            return {"status": "error", "error": "registry_id is required"}

        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService

            service = MCPRegistryService(db)
            server = service.get_by_registry_id(registry_id)

            if not server:
                return {
                    "status": "not_found",
                    "error": f"Server '{registry_id}' not found in registry",
                }

            # Check installation status
            is_installed = False
            instance_id = None
            if ecosystem_id:
                is_installed = service.is_installed_for_ecosystem(
                    registry_id, ecosystem_id
                )
                # Get instance ID if installed
                if is_installed:
                    from modules.models import MCPServerInstance, MCPServerDefinition
                    # Look up definition by name (registry servers use the registry name as definition name)
                    definition = (
                        db.query(MCPServerDefinition)
                        .filter(MCPServerDefinition.name == server.name)
                        .first()
                    )
                    if definition:
                        instance = resolve_runtime_instance_for_definition(
                            db,
                            definition,
                            ecosystem_id=ecosystem_id,
                            require_enabled=False,
                        )
                        if instance:
                            instance_id = instance.id

            return {
                "status": "success",
                "server": {
                    "registry_id": server.registry_id,
                    "name": server.name,
                    "display_name": server.display_name,
                    "description": server.description,
                    "categories": server.categories,
                    "tags": server.tags,
                    "install_type": server.install_type,
                    "is_official": server.is_official,
                    "is_verified": server.is_verified,
                    "source_url": server.source_url,
                    "install_command": server.install_command,
                    "docker_image": server.docker_image,
                    "required_secrets": server.required_secrets,
                    "categories": server.categories,
                    "tags": server.tags,
                    "transport_type": server.transport_type or "sse",
                },
                "installation": {
                    "is_installed": is_installed,
                    "instance_id": instance_id,
                    "ecosystem_id": ecosystem_id,
                },
            }

        except Exception as e:
            logger.exception(f"Error getting server details: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_get_registry_stats",
        title="Get Registry Statistics",
        description="Get statistics about the MCP server registry",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_get_registry_stats(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get statistics about the MCP server registry.

        Returns:
            Registry statistics including counts by category and type
        """
        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService
            from modules.models import MCPServerDefinition, MCPServerInstance

            service = MCPRegistryService(db)
            stats = service.get_stats()
            categories = service.get_categories()

            # Installed-server view (useful when registry table is sparse/empty)
            definition_total = db.query(MCPServerDefinition).count()
            definition_official = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.is_official == True)
                .count()
            )

            instance_query = db.query(MCPServerInstance)
            if ecosystem_id:
                instance_query = instance_query.filter(
                    (MCPServerInstance.ecosystem_id == ecosystem_id)
                    | (MCPServerInstance.ecosystem_id == None)
                    | (MCPServerInstance.ecosystem_id == ADMIN_ECOSYSTEM_ID)
                )
            instance_total = instance_query.count()
            instance_enabled = instance_query.filter(MCPServerInstance.enabled == True).count()
            instance_running = instance_query.filter(MCPServerInstance.status == "running").count()
            from modules.mcp.constants import HEALTHY_STATUSES
            instance_healthy = instance_query.filter(
                MCPServerInstance.status.in_(HEALTHY_STATUSES)
            ).count()

            return {
                "status": "success",
                "stats": {
                    "total_servers": stats.get("total", 0),
                    "official_servers": stats.get("official", 0),
                    "verified_servers": stats.get("verified", 0),
                    "categories": categories,
                    "category_count": len(categories),
                    "installed_definitions_total": definition_total,
                    "installed_definitions_official": definition_official,
                    "installed_instances_total": instance_total,
                    "installed_instances_enabled": instance_enabled,
                    "installed_instances_running": instance_running,
                    "installed_instances_healthy": instance_healthy,
                },
            }

        except Exception as e:
            logger.exception(f"Error getting registry stats: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # REGISTRATION TOOLS (mcp.register capability)
    # =========================================================================

    @mcp_tool(
        name="mcp_register_external_server",
        title="Register External MCP Server",
        description="Register a new external MCP server to the registry. "
                    "Use this to add MCP servers that aren't already in the registry.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _mcp_register_external_server(
        self,
        name: str,
        display_name: str,
        url: str,
        description: Optional[str] = None,
        transport_type: str = "sse",
        install_type: str = "manual",
        install_command: Optional[str] = None,
        categories: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        required_secrets: Optional[List[Dict[str, Any]]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Register a new external MCP server to the registry.

        This adds the server to the registry catalog, making it available
        for installation via mcp_install_server.

        Args:
            name: Short unique name (e.g., "davinci-resolve")
            display_name: Human-readable name (e.g., "DaVinci Resolve Studio")
            url: Connection URL for the MCP server (e.g., "http://host.docker.internal:8888/mcp/")
            description: Description of the server capabilities
            transport_type: Transport protocol - "sse", "stdio", or "http"
            install_type: How to install - "manual", "npm", "uvx", "docker", "pip"
            install_command: Optional install command (e.g., "pip install davinci-resolve-mcp")
            categories: List of categories (e.g., ["video", "editing"])
            tags: List of tags for discovery
            required_secrets: List of required secrets (e.g., [{"name": "API_KEY", "required": true}])

        Returns:
            Registration result with registry_id
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not name:
            return {"status": "error", "error": "name is required"}

        if not display_name:
            return {"status": "error", "error": "display_name is required"}

        if not url:
            return {"status": "error", "error": "url is required"}

        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService

            service = MCPRegistryService(db)

            # Generate registry_id
            registry_id = f"manual:{name}"

            # Check if already exists
            existing = service.get_by_registry_id(registry_id)
            if existing:
                return {
                    "status": "already_registered",
                    "registry_id": registry_id,
                    "message": f"Server '{name}' is already registered",
                }

            # Create the registry entry
            server = service.add_server(
                registry_id=registry_id,
                name=name,
                display_name=display_name,
                description=description or f"External MCP server: {display_name}",
                source_type="manual",
                source_url=url,
                source_registry="manual",
                install_type=install_type,
                install_command=install_command,
                docker_image=None,
                transport_type=transport_type,
                required_secrets=required_secrets or [],
                config_schema={
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "MCP server URL",
                            "default": url,
                        }
                    },
                },
                default_config={"url": url},
                categories=categories or ["external"],
                tags=tags or [name, "external"],
                is_official=False,
                discovered_by_agent_id=agent_id,
            )

            logger.info(
                f"External MCP server registered: {registry_id} by agent {agent_id}"
            )

            return {
                "status": "registered",
                "registry_id": registry_id,
                "server_id": server.id,
                "name": name,
                "display_name": display_name,
                "url": url,
                "transport_type": transport_type,
                "message": f"Server '{display_name}' registered successfully. "
                           f"Use mcp_install_server with registry_id='{registry_id}' to install it.",
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            db.rollback()
            logger.exception(f"Error registering external MCP server: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # REQUEST TOOLS (mcp.request capability)
    # =========================================================================

    @mcp_tool(
        name="mcp_request_installation",
        title="Request MCP Server Installation",
        description="Request installation of an MCP server (creates approval task for admin)",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_request_installation(
        self,
        registry_id: str,
        reason: str,
        priority: str = "medium",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Request installation of an MCP server for your ecosystem.

        Creates a task for administrators to review and approve.

        Args:
            registry_id: The registry ID of the server to request
            reason: Justification for why this server is needed
            priority: Request priority (low, medium, high)

        Returns:
            Request status and task ID for tracking
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not registry_id or not reason:
            return {"status": "error", "error": "registry_id and reason are required"}

        if priority not in ["low", "medium", "high"]:
            priority = "medium"

        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService
            from modules.models import Task

            service = MCPRegistryService(db)

            # Verify server exists
            server = service.get_by_registry_id(registry_id)
            if not server:
                return {
                    "status": "not_found",
                    "error": f"Server '{registry_id}' not found in registry",
                }

            # Check if already installed
            if service.is_installed_for_ecosystem(registry_id, ecosystem_id):
                return {
                    "status": "already_installed",
                    "message": f"{server.display_name} is already installed in this ecosystem",
                }

            # Check for existing pending request
            existing = (
                db.query(Task)
                .filter(
                    Task.ecosystem_id == ecosystem_id,
                    Task.task_type == "mcp_server_request",
                    Task.status == "pending",
                )
                .all()
            )

            for task in existing:
                if task.input_data and task.input_data.get("registry_id") == registry_id:
                    return {
                        "status": "already_requested",
                        "message": f"Request for {server.display_name} is already pending",
                        "task_id": task.id,
                    }

            # Create approval task
            import uuid
            task = Task(
                task_id=f"mcp_request_{uuid.uuid4().hex[:8]}",
                ecosystem_id=ecosystem_id,
                created_by="agent",
                provider="mcp_management",
                action_type="mcp_server_request",
                description=(
                    f"MCP Server Request: {server.display_name}\n\n"
                    f"Agent requested installation of MCP server.\n\n"
                    f"**Server:** {server.display_name}\n"
                    f"**Registry ID:** {registry_id}\n"
                    f"**Reason:** {reason}\n\n"
                    f"**Required Secrets:** {', '.join([s.get('name', 'unknown') for s in server.required_secrets]) if server.required_secrets else 'None'}"
                ),
                task_type="mcp_server_request",
                status="pending",
                priority=priority,
                created_by_agent_id=agent_id,
                input_data={
                    "registry_id": registry_id,
                    "server_name": server.name,
                    "server_display_name": server.display_name,
                    "required_secrets": server.required_secrets,
                    "reason": reason,
                },
            )
            db.add(task)
            db.commit()

            logger.info(
                f"MCP server request created: {registry_id} for ecosystem {ecosystem_id} "
                f"by agent {agent_id}"
            )

            return {
                "status": "requested",
                "message": f"Request submitted for {server.display_name}",
                "task_id": task.id,
                "server": {
                    "registry_id": registry_id,
                    "display_name": server.display_name,
                    "requires_credentials": bool(server.required_secrets),
                },
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error requesting MCP server: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_list_my_requests",
        title="List My Installation Requests",
        description="List your pending MCP server installation requests",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_list_my_requests(
        self,
        include_completed: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List MCP server installation requests for your ecosystem.

        Args:
            include_completed: Include completed/rejected requests

        Returns:
            List of installation requests with status
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import Task

            query = db.query(Task).filter(
                Task.ecosystem_id == ecosystem_id,
                Task.task_type == "mcp_server_request",
            )

            if not include_completed:
                query = query.filter(Task.status == "pending")

            tasks = query.order_by(Task.created_at.desc()).limit(50).all()

            requests = []
            for task in tasks:
                data = task.input_data or {}
                requests.append({
                    "task_id": task.id,
                    "registry_id": data.get("registry_id"),
                    "server_name": data.get("server_display_name"),
                    "reason": data.get("reason"),
                    "status": task.status,
                    "priority": task.priority,
                    "created_at": task.created_at.isoformat() if task.created_at else None,
                    "requesting_agent_id": task.created_by_agent_id,
                })

            return {
                "status": "success",
                "requests": requests,
                "count": len(requests),
            }

        except Exception as e:
            logger.exception(f"Error listing requests: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # INSTALL TOOLS (mcp.install capability - elevated)
    # =========================================================================

    @mcp_tool(
        name="mcp_install_server",
        title="Install MCP Server",
        description="Install an MCP server from the registry. Optionally specify "
                    "enable instructions in natural language.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _mcp_install_server(
        self,
        registry_id: str,
        enable_instructions: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Install an MCP server from the registry.

        This creates a server definition and instance for the ecosystem.
        Credentials must be configured separately using mcp_set_credentials.

        Args:
            registry_id: The registry ID of the server to install
            enable_instructions: Optional natural language about enabling.
                If omitted, server is enabled by default.
                Examples:
                - "Enable it immediately, we need it now"
                - "Keep disabled until credentials are configured"
                - "Don't enable yet, need to review settings first"

        Returns:
            Installation result with instance ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not registry_id:
            return {"status": "error", "error": "registry_id is required"}

        # Interpret enable decision from natural language (defaults to enabled)
        should_enable = self._interpret_enable_decision(enable_instructions)

        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService
            from modules.models import MCPServerDefinition, MCPServerInstance

            service = MCPRegistryService(db)

            # Get server from registry
            server = service.get_by_registry_id(registry_id)
            if not server:
                return {
                    "status": "not_found",
                    "error": f"Server '{registry_id}' not found in registry",
                }

            # Check if already installed
            if service.is_installed_for_ecosystem(registry_id, ecosystem_id):
                return {
                    "status": "already_installed",
                    "error": f"{server.display_name} is already installed",
                }

            # Check if definition exists, create if not
            # Look up by name since MCPServerDefinition doesn't have registry_id column
            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.name == server.name)
                .first()
            )

            if not definition:
                # Create definition from registry entry
                definition = MCPServerDefinition(
                    name=server.name,
                    display_name=server.display_name,
                    description=server.description,
                    transport_type=server.transport_type or "sse",
                    scope="ecosystem",
                    is_official=server.is_official,
                    is_internal=False,
                    required_secrets=server.required_secrets,
                    capability_metadata={
                        "source": "registry",
                        "registry_id": registry_id,  # Store registry_id in metadata
                        "install_type": server.install_type,
                        "install_command": server.install_command,
                        "docker_image": server.docker_image,
                        "source_url": server.source_url,
                    },
                )
                db.add(definition)
                db.flush()

            # Create instance for ecosystem
            import uuid
            instance_name = f"mcp-{server.name}-eco-{ecosystem_id}-{uuid.uuid4().hex[:6]}"

            # Build connection config with URL and transport
            connection_config = {
                "source": "registry",
                "registry_id": registry_id,
                "transport": server.transport_type or "sse",
                "requires_credentials": bool(server.required_secrets),
            }

            # Get URL from default_config or source_url
            url = None
            if server.default_config and isinstance(server.default_config, dict):
                url = server.default_config.get("url")
            if not url and server.source_url:
                url = server.source_url
            if url:
                connection_config["url"] = url

            # Convergence: route through MCPInstanceService.
            # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
            from modules.services.entity_management import MCPInstanceService

            mcp_service = MCPInstanceService(db=db)
            instance_result = mcp_service.upsert_by_instance_name(
                instance_name=instance_name,
                definition_id=definition.id,
                ecosystem_id=ecosystem_id,
                fields={
                    "is_active": should_enable,
                    # External servers are managed outside our container runtime
                    "status": "external",
                    "connection_config": connection_config,
                },
            )
            if not instance_result.success or instance_result.entity is None:
                raise RuntimeError(
                    f"MCPInstanceService.upsert_by_instance_name failed: "
                    f"{instance_result.error}"
                )
            instance = instance_result.entity

            logger.info(
                f"MCP server installed: {registry_id} for ecosystem {ecosystem_id}, "
                f"instance_id={instance.id}, enabled={should_enable}"
            )

            return {
                "status": "installed",
                "message": f"{server.display_name} installed successfully",
                "instance_id": instance.id,
                "definition_id": definition.id,
                "requires_credentials": bool(server.required_secrets),
                "credential_names": [s.get("name") for s in server.required_secrets] if server.required_secrets else [],
                "enabled": should_enable,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error installing MCP server: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_approve_request",
        title="Review Installation Request",
        description="Review and decide on a pending MCP server installation request. "
                    "Describe your reasoning and the system will interpret your decision.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _mcp_approve_request(
        self,
        task_id: int,
        decision_reasoning: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Review and decide on a pending MCP server installation request.

        Describe your reasoning for approving or rejecting the request in natural
        language. The system will interpret your decision.

        Args:
            task_id: The task ID of the request to review
            decision_reasoning: Your analysis and decision in natural language.
                Explain why you're approving or rejecting the request.

        Examples:
            "This server provides GitHub integration which the agent legitimately
            needs for their code review tasks. The server is verified and from
            the official registry. I approve this request."

            "The agent is requesting a terminal access server but their role
            doesn't require command-line capabilities. This seems outside their
            scope. Rejecting to maintain security boundaries."

            "The requested server is useful but requires API keys we don't have
            configured. Approving but noting credentials will need to be set up."

        Returns:
            Result of the decision
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not decision_reasoning or len(decision_reasoning.strip()) < 10:
            return {"status": "error", "error": "decision_reasoning must explain your decision"}

        db = self._get_db_session()
        try:
            from modules.models import Task

            task = db.query(Task).filter(Task.id == task_id).first()

            if not task:
                return {"status": "not_found", "error": f"Task {task_id} not found"}

            if task.task_type != "mcp_server_request":
                return {"status": "error", "error": "Task is not an MCP server request"}

            if task.status != "pending":
                return {"status": "error", "error": f"Task is already {task.status}"}

            # Interpret the decision using LLM
            decision = await self._interpret_approval_decision(
                decision_reasoning,
                task.title,
                task.description,
            )

            approved = decision.get("approved", False)
            interpreted_reason = decision.get("reason", decision_reasoning)

            if not approved:
                task.status = "rejected"
                task.input_data = task.input_data or {}
                task.input_data["rejection_reason"] = interpreted_reason
                task.input_data["original_reasoning"] = decision_reasoning
                task.input_data["rejected_by_agent_id"] = agent_id
                task.input_data["rejected_at"] = datetime.now(timezone.utc).isoformat()
                db.commit()

                return {
                    "status": "rejected",
                    "task_id": task_id,
                    "reason": interpreted_reason,
                    "decision_interpreted_as": "reject",
                }

            # Approve and install
            registry_id = task.input_data.get("registry_id") if task.input_data else None
            if not registry_id:
                return {"status": "error", "error": "Task is missing registry_id"}

            # Install the server
            install_result = await self._mcp_install_server(
                registry_id=registry_id,
                auto_enable=True,
                ecosystem_id=task.ecosystem_id,
                agent_id=agent_id,
            )

            if install_result.get("status") == "installed":
                task.status = "completed"
                task.input_data = task.input_data or {}
                task.input_data["approval_reasoning"] = decision_reasoning
                task.input_data["approved_by_agent_id"] = agent_id
                task.input_data["approved_at"] = datetime.now(timezone.utc).isoformat()
                task.input_data["instance_id"] = install_result.get("instance_id")
                db.commit()

                return {
                    "status": "approved_and_installed",
                    "task_id": task_id,
                    "instance_id": install_result.get("instance_id"),
                    "requires_credentials": install_result.get("requires_credentials"),
                    "decision_interpreted_as": "approve",
                }
            else:
                return {
                    "status": "approval_failed",
                    "task_id": task_id,
                    "error": install_result.get("error", "Installation failed"),
                }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error processing request decision: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _interpret_approval_decision(
        self,
        reasoning: str,
        task_title: str,
        task_description: str,
    ) -> Dict[str, Any]:
        """
        Use LLM to interpret whether the reasoning indicates approval or rejection.
        """
        import json
        import re

        try:
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            from modules.models import Ecosystem

            db = self._get_db_session()
            try:
                config_mgr = CascadingConfigManager(db)
                admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
                admin_eco_id = admin_eco.id if admin_eco else 1

                model_config = config_mgr.get_default_model_config(admin_eco_id, "text_generation")
                provider = model_config.get('provider', 'openrouter') if model_config else 'openrouter'

                cfg = config_mgr.get_provider_config(admin_eco_id, provider) or {}
                cfg.pop('provider', None)
                cfg.pop('model', None)

                llm_client = get_llm_client(
                    provider=provider,
                    cfg=cfg,
                    ecosystem_id=admin_eco_id,
                )
            finally:
                db.close()

            interpretation_prompt = f"""Interpret this decision about an MCP server installation request.

Request: {task_title}
Details: {task_description}

Reviewer's reasoning:
\"\"\"
{reasoning}
\"\"\"

Return JSON only:
{{
    "approved": <true if approving, false if rejecting>,
    "reason": "<brief summary of the key reason>",
    "confidence": "<high|medium|low>"
}}

Rules:
- Look for approval signals: "approve", "accept", "grant", "install", "allow", "yes"
- Look for rejection signals: "reject", "deny", "decline", "refuse", "no", "inappropriate"
- If unclear, default to rejection (safer)
- Extract the core reason into a brief summary"""

            messages = [
                {"role": "system", "content": "You interpret decisions from text. Respond with JSON only."},
                {"role": "user", "content": interpretation_prompt},
            ]

            response = llm_client.chat(messages)

            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                parsed = json.loads(json_match.group(0))
                return {
                    "approved": parsed.get("approved", False),
                    "reason": parsed.get("reason", reasoning[:200]),
                    "confidence": parsed.get("confidence", "medium"),
                }

        except Exception as e:
            logger.warning(f"LLM decision interpretation failed: {e}")

        # Fallback: keyword analysis
        text_lower = reasoning.lower()

        approval_signals = ["approve", "accept", "grant", "install", "allow", "yes", "proceed", "authorized"]
        rejection_signals = ["reject", "deny", "decline", "refuse", "no", "inappropriate", "unsafe", "risky"]

        approval_count = sum(1 for s in approval_signals if s in text_lower)
        rejection_count = sum(1 for s in rejection_signals if s in text_lower)

        # Default to rejection if unclear (safer)
        approved = approval_count > rejection_count

        return {
            "approved": approved,
            "reason": reasoning[:200],
            "confidence": "low",
        }

    def _interpret_confirmation(self, reasoning: str) -> bool:
        """
        Interpret if natural language reasoning confirms an action.

        Returns True if the reasoning indicates confirmation/agreement.
        """
        if not reasoning or not reasoning.strip():
            return False

        text = reasoning.lower().strip()

        # Clear confirmation signals
        confirm_signals = [
            'yes', 'confirm', 'proceed', 'go ahead', 'do it', 'remove',
            'uninstall', 'delete', 'clean up', 'ok', 'okay', 'sure',
            'agreed', 'approve', 'accept', 'correct', 'right', 'affirmative',
        ]

        # Hesitation/rejection signals
        hesitation_signals = [
            'no', 'don\'t', 'do not', 'wait', 'stop', 'cancel', 'abort',
            'hold', 'not sure', 'maybe', 'perhaps', 'reconsider', 'think',
            'should i', 'are you sure', 'uncertain', 'hmm', 'actually',
        ]

        confirm_count = sum(1 for s in confirm_signals if s in text)
        hesitation_count = sum(1 for s in hesitation_signals if s in text)

        # Require clear confirmation with no hesitation
        return confirm_count > 0 and hesitation_count == 0

    def _interpret_enable_decision(self, reasoning: Optional[str]) -> bool:
        """
        Interpret if reasoning indicates enabling a server.

        Returns True if should enable, False if should keep disabled.
        Defaults to True if no reasoning provided (common case).
        """
        if not reasoning or not reasoning.strip():
            return True  # Default: enable after installation

        text = reasoning.lower().strip()

        # Disable signals
        disable_signals = [
            'disable', 'disabled', 'don\'t enable', 'do not enable',
            'keep off', 'leave off', 'not yet', 'configure first',
            'credentials first', 'setup first', 'wait', 'manual',
        ]

        # Enable signals
        enable_signals = [
            'enable', 'enabled', 'start', 'activate', 'turn on',
            'ready', 'immediately', 'now', 'go ahead', 'yes',
        ]

        disable_count = sum(1 for s in disable_signals if s in text)
        enable_count = sum(1 for s in enable_signals if s in text)

        # Default to enable unless explicit disable signals
        return disable_count == 0 or enable_count > disable_count

    # =========================================================================
    # CONFIGURE TOOLS (mcp.configure capability)
    # =========================================================================

    @mcp_tool(
        name="mcp_set_credentials",
        title="Set MCP Server Credentials",
        description="Set credentials for an MCP server instance (multi-tenant isolated)",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_set_credentials(
        self,
        instance_id: int,
        credentials: Dict[str, str],
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Set credentials for an MCP server instance.

        IMPORTANT: MCP credentials are tenant-isolated and DO NOT cascade
        from the admin ecosystem. Each ecosystem must configure its own.

        Args:
            instance_id: The MCP server instance ID
            credentials: Dict of credential name -> value

        Returns:
            Configuration result
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not instance_id:
            return {"status": "error", "error": "instance_id is required"}

        if not credentials:
            return {"status": "error", "error": "credentials dict is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition
            from modules.providers.secrets.factory import SecretsProviderFactory

            # Get instance
            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {
                    "status": "not_found",
                    "error": f"Instance {instance_id} not found or not accessible in this ecosystem",
                }

            # Get definition for required secrets
            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            if not definition:
                return {"status": "error", "error": "Server definition not found"}

            # Get secrets provider for this ecosystem (tenant-isolated)
            secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, db)

            # Store each credential
            stored_keys = []
            for cred_name, cred_value in credentials.items():
                # Key format: mcp:{instance_id}:{secret_name}
                secret_key = f"mcp:{instance_id}:{cred_name}"
                secrets_provider.set_secret(secret_key, cred_value)
                stored_keys.append(cred_name)

            # Update instance status
            required_secrets = definition.required_secrets or []
            required_names = set()
            for s in required_secrets:
                if isinstance(s, dict):
                    required_names.add(s.get("name"))
                else:
                    required_names.add(str(s))
            configured_names = set(stored_keys)

            # Check if all required secrets are configured
            missing = required_names - configured_names
            # Status remains 'external' for registry-sourced servers (credentials don't change that)

            db.commit()

            logger.info(
                f"MCP credentials set for instance {instance_id}: {stored_keys}"
            )

            return {
                "status": "configured",
                "instance_id": instance_id,
                "configured_credentials": stored_keys,
                "missing_credentials": list(missing) if missing else [],
                "instance_status": instance.status,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error setting credentials: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_get_credential_status",
        title="Get Credential Status",
        description="Check credential configuration status for an MCP server (no values returned)",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_get_credential_status(
        self,
        instance_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Check which credentials are configured for an MCP server.

        Does NOT return credential values - only configuration status.

        Args:
            instance_id: The MCP server instance ID

        Returns:
            Credential configuration status
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not instance_id:
            return {"status": "error", "error": "instance_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition
            from modules.providers.secrets.factory import SecretsProviderFactory

            # Get instance
            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {
                    "status": "not_found",
                    "error": f"Instance {instance_id} not found or not accessible in this ecosystem",
                }

            # Get definition
            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            if not definition:
                return {"status": "error", "error": "Server definition not found"}

            # Get secrets provider
            secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, db)

            # Check each required secret
            required_secrets = definition.required_secrets or []
            credential_status = []

            for secret_spec in required_secrets:
                # Handle both dict format ({name, description, required}) and string format
                if isinstance(secret_spec, dict):
                    secret_name = secret_spec.get("name", "unknown")
                    description = secret_spec.get("description", "")
                    required = secret_spec.get("required", True)
                else:
                    # String format - just the secret name
                    secret_name = str(secret_spec)
                    description = ""
                    required = True

                secret_key = f"mcp:{instance_id}:{secret_name}"

                # Check if secret exists (don't get value)
                try:
                    value = secrets_provider.get_secret(secret_key)
                    is_configured = value is not None and value != ""
                except Exception:
                    is_configured = False

                credential_status.append({
                    "name": secret_name,
                    "description": description,
                    "required": required,
                    "is_configured": is_configured,
                })

            all_configured = all(
                c["is_configured"] for c in credential_status if c.get("required", True)
            )

            return {
                "status": "success",
                "instance_id": instance_id,
                "server_name": definition.display_name,
                "credentials": credential_status,
                "all_required_configured": all_configured,
                "instance_status": instance.status,
            }

        except Exception as e:
            logger.exception(f"Error checking credential status: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_request_credentials",
        title="Request Missing Credentials",
        description="Request missing credentials for an MCP server (escalates to humans or provides self-service instructions)",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_request_credentials(
        self,
        instance_id: int,
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Request missing credentials for an MCP server instance.

        Based on the acquisition_method for each credential, this tool will:
        - contact_admin: Create a Task for ecosystem admin to provide credentials
        - self_service: Return instructions for user to obtain credentials
        - oauth_flow: Return link to initiate OAuth flow
        - internal/environment: Create escalation to platform ops

        Args:
            instance_id: The MCP server instance ID
            reason: Why the credentials are needed (helps admin prioritize)

        Returns:
            Escalation status and next steps for each missing credential
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}
        if not instance_id:
            return {"status": "error", "error": "instance_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import (
                MCPServerInstance, MCPServerDefinition, MCPServerRegistry,
                Task, Agent, User, Ecosystem
            )
            from modules.providers.secrets.factory import SecretsProviderFactory
            from datetime import datetime, timezone

            # Get instance
            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {"status": "not_found", "error": f"Instance {instance_id} not found"}

            # Get definition
            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            if not definition:
                return {"status": "error", "error": "Server definition not found"}

            # Get registry entry for acquisition metadata
            registry_id = None
            if definition.capability_metadata:
                registry_id = definition.capability_metadata.get("registry_id")

            registry_entry = None
            if registry_id:
                registry_entry = (
                    db.query(MCPServerRegistry)
                    .filter(MCPServerRegistry.registry_id == registry_id)
                    .first()
                )

            # Get secrets provider to check what's missing
            secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, db)

            required_secrets = definition.required_secrets or []
            if registry_entry and registry_entry.required_secrets:
                # Prefer registry entry as it may have more metadata
                required_secrets = registry_entry.required_secrets

            missing_credentials = []
            for secret_spec in required_secrets:
                if isinstance(secret_spec, dict):
                    secret_name = secret_spec.get("name", "unknown")
                    description = secret_spec.get("description", "")
                    required = secret_spec.get("required", True)
                    acquisition_method = secret_spec.get("acquisition_method", "contact_admin")
                    acquisition_instructions = secret_spec.get("acquisition_instructions", "")
                else:
                    secret_name = str(secret_spec)
                    description = ""
                    required = True
                    acquisition_method = "contact_admin"
                    acquisition_instructions = ""

                secret_key = f"mcp:{instance_id}:{secret_name}"
                try:
                    value = secrets_provider.get_secret(secret_key)
                    is_configured = value is not None and value != ""
                except Exception:
                    is_configured = False

                if not is_configured and required:
                    missing_credentials.append({
                        "name": secret_name,
                        "description": description,
                        "acquisition_method": acquisition_method,
                        "acquisition_instructions": acquisition_instructions,
                    })

            if not missing_credentials:
                return {
                    "status": "success",
                    "message": "All required credentials are already configured",
                    "instance_id": instance_id,
                    "all_configured": True,
                }

            # Get requesting agent info
            requesting_agent = db.query(Agent).filter(Agent.id == agent_id).first()
            agent_name = requesting_agent.name if requesting_agent else f"Agent #{agent_id}"

            # Get ecosystem info
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            ecosystem_name = ecosystem.name if ecosystem else f"Ecosystem #{ecosystem_id}"

            # Process each missing credential based on acquisition method
            escalations = []
            self_service_items = []
            admin_requests = []

            for cred in missing_credentials:
                method = cred["acquisition_method"]

                if method == "self_service":
                    # User can obtain this themselves
                    self_service_items.append({
                        "credential": cred["name"],
                        "instructions": cred["acquisition_instructions"] or cred["description"],
                    })

                elif method == "oauth_flow":
                    # OAuth flow should be triggered via platform UI
                    escalations.append({
                        "credential": cred["name"],
                        "action": "oauth_flow",
                        "message": f"OAuth authentication required. User should initiate OAuth flow for {definition.display_name} in platform settings.",
                    })

                else:
                    # contact_admin, internal, environment - escalate to admin
                    admin_requests.append(cred)

            # Create a single Task for admin if there are admin-required credentials
            task_id = None
            if admin_requests:
                cred_names = [c["name"] for c in admin_requests]
                task_description = (
                    f"**Credential Request for {definition.display_name}**\n\n"
                    f"**Requested by:** {agent_name}\n"
                    f"**Ecosystem:** {ecosystem_name}\n"
                    f"**Instance ID:** {instance_id}\n"
                    f"**Reason:** {reason or 'MCP server requires credentials to function'}\n\n"
                    f"**Missing Credentials:**\n"
                )
                for cred in admin_requests:
                    task_description += f"- **{cred['name']}**: {cred['description']}\n"
                    if cred["acquisition_instructions"]:
                        task_description += f"  _Instructions:_ {cred['acquisition_instructions'].strip()}\n"

                task_description += (
                    f"\n**Action Required:**\n"
                    f"Use `mcp_set_credentials` tool with instance_id={instance_id} "
                    f"and provide values for: {', '.join(cred_names)}"
                )

                task = Task(
                    ecosystem_id=ecosystem_id,
                    description=task_description,
                    task_type="mcp_credential_request",
                    status="pending",
                    priority="normal",
                    created_by_agent_id=agent_id,
                    input_data={
                        "instance_id": instance_id,
                        "server_name": definition.name,
                        "server_display_name": definition.display_name,
                        "missing_credentials": cred_names,
                        "acquisition_methods": {c["name"]: c["acquisition_method"] for c in admin_requests},
                        "reason": reason,
                    },
                )
                db.add(task)
                db.flush()
                task_id = task.id

                escalations.append({
                    "credentials": cred_names,
                    "action": "admin_task_created",
                    "task_id": task_id,
                    "message": f"Task created for ecosystem admin to provide {len(cred_names)} credential(s)",
                })

            db.commit()

            return {
                "status": "success",
                "instance_id": instance_id,
                "server_name": definition.display_name,
                "missing_credentials": [c["name"] for c in missing_credentials],
                "escalations": escalations,
                "self_service": self_service_items if self_service_items else None,
                "task_id": task_id,
                "next_steps": (
                    "Admin has been notified via task. "
                    if task_id else ""
                ) + (
                    f"User can self-service: {', '.join(s['credential'] for s in self_service_items)}. "
                    if self_service_items else ""
                ) + (
                    "Check back with mcp_get_credential_status to see when credentials are configured."
                ),
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error requesting credentials: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # MONITOR TOOLS (mcp.monitor capability)
    # =========================================================================

    @mcp_tool(
        name="mcp_health_check",
        title="Check MCP Server Health",
        description="Check health status of installed MCP servers",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_health_check(
        self,
        instance_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Check health of MCP server instances.

        Args:
            instance_id: Optional specific instance to check (otherwise all)

        Returns:
            Health status for MCP server(s)
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition
            from modules.mcp.validation import check_server_health

            if instance_id:
                instance = self._get_accessible_instance(
                    db,
                    instance_id=instance_id,
                    ecosystem_id=ecosystem_id,
                )
                instances = [instance] if instance else []
            else:
                instances = self._get_visible_instances(db, ecosystem_id, include_disabled=True)

            if not instances:
                return {
                    "status": "success",
                    "message": "No MCP servers installed",
                    "servers": [],
                }

            definitions = {
                definition.id: definition
                for definition in db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id.in_([instance.definition_id for instance in instances])
                ).all()
            }

            async def _probe_instance(instance, definition):
                probe_url = get_runtime_probe_url(
                    definition=definition,
                    runtime_instance=instance,
                )
                if not probe_url:
                    return instance.id, None, None
                try:
                    success, _, error = await check_server_health(probe_url)
                    return instance.id, success, error
                except Exception as exc:  # pragma: no cover - defensive
                    return instance.id, None, str(exc)

            probe_results = await asyncio.gather(
                *[
                    _probe_instance(instance, definitions.get(instance.definition_id))
                    for instance in instances
                ]
            )
            probe_map = {
                instance_id: {"probe_success": probe_success, "probe_error": probe_error}
                for instance_id, probe_success, probe_error in probe_results
            }

            results = []
            for instance in instances:
                definition = definitions.get(instance.definition_id)
                probe = probe_map.get(instance.id, {})
                state = evaluate_mcp_state(
                    db,
                    instance,
                    definition=definition,
                    ecosystem_id=ecosystem_id,
                    probe_success=probe.get("probe_success"),
                    probe_error=probe.get("probe_error"),
                )

                results.append({
                    "instance_id": instance.id,
                    "server_name": definition.display_name if definition else "Unknown",
                    "enabled": instance.enabled,
                    "status": instance.status,
                    "health": state.overall_state.value,
                    "runtime_health": state.runtime_health.value,
                    "tenant_readiness": state.tenant_readiness.value,
                    "catalog_state": state.catalog_state.value,
                    "ready": state.ready,
                    "error": state.error,
                })

            healthy_count = sum(1 for r in results if r["ready"])

            return {
                "status": "success",
                "ecosystem_id": ecosystem_id,
                "servers": results,
                "summary": {
                    "total": len(results),
                    "healthy": healthy_count,
                    "unhealthy": len(results) - healthy_count,
                },
                "control_plane": self._safe_background_sync_snapshot(),
            }

        except Exception as e:
            logger.exception(f"Error checking MCP health: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    def _safe_background_sync_snapshot(self) -> Dict[str, Any]:
        try:
            from modules.mcp.background_sync import get_background_sync

            return get_background_sync().snapshot()
        except Exception:
            return {}

    @mcp_tool(
        name="mcp_get_telemetry",
        title="Get MCP Server Telemetry",
        description="Get telemetry and usage statistics for an MCP server",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_get_telemetry(
        self,
        instance_id: int,
        hours: int = 24,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get usage telemetry for an MCP server instance.

        Args:
            instance_id: The MCP server instance ID
            hours: Number of hours of telemetry to retrieve (default 24)

        Returns:
            Telemetry data including tool call counts and error rates
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not instance_id:
            return {"status": "error", "error": "instance_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition, MCPToolCallLog
            from sqlalchemy import case, func as sa_func

            # Verify instance belongs to ecosystem
            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {
                    "status": "not_found",
                    "error": f"Instance {instance_id} not found",
                }

            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Get tool call stats
            tool_stats = (
                db.query(
                    MCPToolCallLog.tool_name,
                    sa_func.count(MCPToolCallLog.id).label("call_count"),
                    sa_func.sum(
                        case((MCPToolCallLog.success == True, 1), else_=0)
                    ).label("success_count"),
                    sa_func.avg(MCPToolCallLog.duration_ms).label("avg_duration_ms"),
                )
                .filter(
                    MCPToolCallLog.mcp_instance_id == instance_id,
                    MCPToolCallLog.timestamp >= cutoff,
                )
                .group_by(MCPToolCallLog.tool_name)
                .all()
            )

            tools = []
            total_calls = 0
            total_errors = 0

            for stat in tool_stats:
                call_count = stat.call_count or 0
                success_count = stat.success_count or 0
                error_count = call_count - success_count

                total_calls += call_count
                total_errors += error_count

                tools.append({
                    "tool_name": stat.tool_name,
                    "call_count": call_count,
                    "success_count": success_count,
                    "error_count": error_count,
                    "error_rate": round(error_count / call_count * 100, 2) if call_count > 0 else 0,
                    "avg_duration_ms": round(stat.avg_duration_ms or 0, 2),
                })

            return {
                "status": "success",
                "instance_id": instance_id,
                "server_name": definition.display_name if definition else "Unknown",
                "period_hours": hours,
                "summary": {
                    "total_calls": total_calls,
                    "total_errors": total_errors,
                    "error_rate": round(total_errors / total_calls * 100, 2) if total_calls > 0 else 0,
                },
                "tools": sorted(tools, key=lambda x: x["call_count"], reverse=True),
            }

        except Exception as e:
            logger.exception(f"Error getting telemetry: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_list_ecosystem_servers",
        title="List Ecosystem MCP Servers",
        description="List all MCP servers installed in your ecosystem",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_list_ecosystem_servers(
        self,
        include_disabled: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List all MCP servers installed in the ecosystem.

        Args:
            include_disabled: Include disabled servers

        Returns:
            List of installed MCP servers with status
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition, MCPDiscoveredTool

            instances = self._get_visible_instances(db, ecosystem_id, include_disabled=include_disabled)

            servers = []
            for instance in instances:
                definition = (
                    db.query(MCPServerDefinition)
                    .filter(MCPServerDefinition.id == instance.definition_id)
                    .first()
                )

                # Get tool count
                tool_count = (
                    db.query(MCPDiscoveredTool)
                    .filter(MCPDiscoveredTool.server_instance_id == instance.id)
                    .count()
                )

                # Get registry_id from capability_metadata if available
                registry_id = None
                if definition and definition.capability_metadata:
                    registry_id = definition.capability_metadata.get("registry_id")

                servers.append({
                    "instance_id": instance.id,
                    "name": definition.name if definition else "unknown",
                    "display_name": definition.display_name if definition else "Unknown",
                    "description": definition.description[:100] if definition and definition.description else None,
                    "registry_id": registry_id,
                    "is_internal": definition.is_internal if definition else False,
                    "enabled": instance.enabled,
                    "status": instance.status,
                    "tool_count": tool_count,
                })

            return {
                "status": "success",
                "ecosystem_id": ecosystem_id,
                "servers": servers,
                "count": len(servers),
            }

        except Exception as e:
            logger.exception(f"Error listing ecosystem servers: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_get_tool_usage",
        title="Get Tool Usage Statistics",
        description="Get aggregated tool usage statistics across MCP servers",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_get_tool_usage(
        self,
        days: int = 7,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get aggregated tool usage statistics for the ecosystem.

        Args:
            days: Number of days to analyze (default 7)

        Returns:
            Tool usage statistics grouped by server
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition, MCPToolCallLog
            from sqlalchemy import func as sa_func

            cutoff = datetime.now(timezone.utc) - timedelta(days=days)

            # Get all instances for ecosystem
            instances = self._get_visible_instances(db, ecosystem_id, include_disabled=True)

            instance_ids = [i.id for i in instances]

            if not instance_ids:
                return {
                    "status": "success",
                    "message": "No MCP servers installed",
                    "usage": [],
                }

            # Get usage by server
            usage_stats = (
                db.query(
                    MCPToolCallLog.mcp_instance_id,
                    sa_func.count(MCPToolCallLog.id).label("total_calls"),
                )
                .filter(
                    MCPToolCallLog.mcp_instance_id.in_(instance_ids),
                    MCPToolCallLog.timestamp >= cutoff,
                )
                .group_by(MCPToolCallLog.mcp_instance_id)
                .all()
            )

            # Build results
            usage = []
            for stat in usage_stats:
                instance = db.query(MCPServerInstance).filter(
                    MCPServerInstance.id == stat.mcp_instance_id
                ).first()

                definition = None
                if instance:
                    definition = db.query(MCPServerDefinition).filter(
                        MCPServerDefinition.id == instance.definition_id
                    ).first()

                usage.append({
                    "instance_id": stat.mcp_instance_id,
                    "server_name": definition.display_name if definition else "Unknown",
                    "total_calls": stat.total_calls,
                })

            return {
                "status": "success",
                "ecosystem_id": ecosystem_id,
                "period_days": days,
                "usage": sorted(usage, key=lambda x: x["total_calls"], reverse=True),
                "total_servers_with_activity": len(usage),
            }

        except Exception as e:
            logger.exception(f"Error getting tool usage: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # MANAGE TOOLS (mcp.manage capability - admin)
    # =========================================================================

    @mcp_tool(
        name="mcp_enable_server",
        title="Enable MCP Server",
        description="Enable a disabled MCP server instance (requires mcp.manage capability)",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_enable_server(
        self,
        instance_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Enable a disabled MCP server instance.

        Args:
            instance_id: The MCP server instance ID

        Returns:
            Result of the enable operation
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition

            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {
                    "status": "not_found",
                    "error": f"Instance {instance_id} not found",
                }

            if instance.enabled:
                return {
                    "status": "already_enabled",
                    "message": "Server is already enabled",
                }

            instance.enabled = True
            db.commit()

            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            logger.info(f"MCP server enabled: instance {instance_id}")

            return {
                "status": "enabled",
                "instance_id": instance_id,
                "server_name": definition.display_name if definition else "Unknown",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error enabling server: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_disable_server",
        title="Disable MCP Server",
        description="Disable an MCP server instance (requires mcp.manage capability)",
        destructive=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_disable_server(
        self,
        instance_id: int,
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Disable an MCP server instance.

        Args:
            instance_id: The MCP server instance ID
            reason: Optional reason for disabling

        Returns:
            Result of the disable operation
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition

            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {
                    "status": "not_found",
                    "error": f"Instance {instance_id} not found",
                }

            if not instance.enabled:
                return {
                    "status": "already_disabled",
                    "message": "Server is already disabled",
                }

            instance.enabled = False
            instance.connection_config = instance.connection_config or {}
            instance.connection_config["disabled_reason"] = reason
            instance.connection_config["disabled_at"] = datetime.now(timezone.utc).isoformat()
            instance.connection_config["disabled_by_agent_id"] = agent_id
            db.commit()

            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            logger.info(f"MCP server disabled: instance {instance_id}, reason: {reason}")

            return {
                "status": "disabled",
                "instance_id": instance_id,
                "server_name": definition.display_name if definition else "Unknown",
                "reason": reason,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error disabling server: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_uninstall_server",
        title="Uninstall MCP Server",
        description="Uninstall an MCP server instance. Provide your reasoning for "
                    "the uninstallation - the system will interpret your intent.",
        destructive=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _mcp_uninstall_server(
        self,
        instance_id: int,
        confirmation_reasoning: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Uninstall an MCP server instance.

        This removes the instance and its credentials but preserves
        the server definition for potential reinstallation.

        Args:
            instance_id: The MCP server instance ID
            confirmation_reasoning: Explain why you're uninstalling this server.
                Examples:
                - "Yes, uninstall - we've migrated to a different solution"
                - "Remove this server, it's no longer needed"
                - "Clean up - this was installed for testing only"

        Returns:
            Result of the uninstall operation
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Interpret the confirmation from reasoning
        confirmed = self._interpret_confirmation(confirmation_reasoning)
        if not confirmed:
            return {
                "status": "confirmation_required",
                "message": "Your reasoning was unclear or indicated hesitation. "
                           "Please provide clear confirmation reasoning to proceed.",
                "your_reasoning": confirmation_reasoning,
            }

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition, MCPDiscoveredTool
            from modules.providers.secrets.factory import SecretsProviderFactory

            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {
                    "status": "not_found",
                    "error": f"Instance {instance_id} not found",
                }

            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            server_name = definition.display_name if definition else "Unknown"

            # Delete discovered tools
            db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == instance_id
            ).delete()

            # Delete credentials
            if definition and definition.required_secrets:
                try:
                    secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, db)
                    for secret_spec in definition.required_secrets:
                        secret_name = secret_spec.get("name")
                        if secret_name:
                            secret_key = f"mcp:{instance_id}:{secret_name}"
                            try:
                                secrets_provider.delete_secret(secret_key)
                            except Exception:
                                pass  # Best effort
                except Exception as e:
                    logger.warning(f"Error cleaning up credentials: {e}")

            # Delete instance
            db.delete(instance)
            db.commit()

            logger.info(f"MCP server uninstalled: instance {instance_id} ({server_name})")

            return {
                "status": "uninstalled",
                "instance_id": instance_id,
                "server_name": server_name,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error uninstalling server: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_refresh_tools",
        title="Refresh MCP Server Tools",
        description="Force tool rediscovery for an MCP server instance",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _mcp_refresh_tools(
        self,
        instance_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Force tool rediscovery for an MCP server.

        This clears cached tools and triggers fresh discovery.

        Args:
            instance_id: The MCP server instance ID

        Returns:
            Result of the refresh operation
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition
            from modules.mcp.tool_discovery import get_tool_discovery_service

            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {
                    "status": "not_found",
                    "error": f"Instance {instance_id} not found",
                }

            instance.connection_config = instance.connection_config or {}
            instance.connection_config["last_refresh_requested"] = datetime.now(timezone.utc).isoformat()
            instance.connection_config["refresh_requested_by_agent_id"] = agent_id

            db.commit()

            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            discovery_service = get_tool_discovery_service()
            refresh_result = await discovery_service.discover_and_sync_tools(
                instance.id,
                force_refresh=True,
            )

            logger.info(f"MCP tool refresh requested: instance {instance_id}")

            await emit_scoped_timeline_event(
                db,
                event_type="mcp_discovery_updated",
                ecosystem_id=int(ecosystem_id),
                agent_id=agent_id,
                title=f"MCP tools refreshed: {instance.instance_name or definition.display_name if definition else instance_id}",
                summary=(
                    refresh_result.get("error")
                    or f"Discovered {refresh_result.get('tools_discovered', 0)} tools"
                ),
                source_type="mcp_server_instance",
                source_id=int(instance.id),
                target_scope_type="mcp_server_instance",
                target_scope_id=int(instance.id),
                target_kinds=["mcp_instance_health"],
                metadata={
                    "instance_id": int(instance.id),
                    "definition_id": int(instance.definition_id) if instance.definition_id is not None else None,
                    "subscription_target_label": instance.instance_name or (definition.display_name if definition else f"MCP instance #{instance.id}"),
                    "action_url": "/mcp-registry",
                    "tools_discovered": refresh_result.get("tools_discovered", 0),
                    "tools_added": refresh_result.get("tools_added", 0),
                    "tools_updated": refresh_result.get("tools_updated", 0),
                    "tools_removed": refresh_result.get("tools_removed", 0),
                },
                status="completed" if refresh_result.get("success") else "failed",
            )

            return {
                "status": "refresh_complete" if refresh_result.get("success") else "refresh_failed",
                "instance_id": instance_id,
                "server_name": definition.display_name if definition else "Unknown",
                "tools_discovered": refresh_result.get("tools_discovered", 0),
                "tools_added": refresh_result.get("tools_added", 0),
                "tools_updated": refresh_result.get("tools_updated", 0),
                "tools_removed": refresh_result.get("tools_removed", 0),
                "error": refresh_result.get("error"),
                "message": "Tool catalog refresh completed against the persisted catalog",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error refreshing tools: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mcp_get_security_scan",
        title="Get Security Scan Results",
        description="Get security scan results for an MCP server (if available)",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mcp_get_security_scan(
        self,
        instance_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get security scan results for an MCP server.

        Returns results from Cisco AI Defense skill scanner if available.

        Args:
            instance_id: The MCP server instance ID

        Returns:
            Security scan results
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition

            instance = self._get_accessible_instance(
                db,
                instance_id=instance_id,
                ecosystem_id=ecosystem_id,
            )

            if not instance:
                return {
                    "status": "not_found",
                    "error": f"Instance {instance_id} not found",
                }

            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )

            # Try to get scan results from the security service
            try:
                from modules.models import SkillScanResult

                scan_results = (
                    db.query(SkillScanResult)
                    .filter(SkillScanResult.mcp_server_id == instance_id)
                    .order_by(SkillScanResult.created_at.desc())
                    .limit(5)
                    .all()
                )

                if scan_results:
                    latest = scan_results[0]
                    findings_by_severity = {}
                    for finding in (latest.findings or []):
                        severity = finding.get("severity", "unknown")
                        findings_by_severity[severity] = findings_by_severity.get(severity, 0) + 1

                    return {
                        "status": "success",
                        "instance_id": instance_id,
                        "server_name": definition.display_name if definition else "Unknown",
                        "latest_scan": {
                            "scan_id": latest.id,
                            "scanned_at": latest.created_at.isoformat() if latest.created_at else None,
                            "overall_risk": latest.overall_risk,
                            "findings_count": len(latest.findings or []),
                            "findings_by_severity": findings_by_severity,
                        },
                        "scan_history_count": len(scan_results),
                    }
                else:
                    return {
                        "status": "no_scans",
                        "instance_id": instance_id,
                        "server_name": definition.display_name if definition else "Unknown",
                        "message": "No security scans found for this server",
                    }

            except Exception as e:
                logger.debug(f"Security scan lookup failed: {e}")
                return {
                    "status": "unavailable",
                    "instance_id": instance_id,
                    "server_name": definition.display_name if definition else "Unknown",
                    "message": "Security scanning not available or not configured",
                }

        except Exception as e:
            logger.exception(f"Error getting security scan: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the MCP Management Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()

    # ---- MCP Resources (Phase 2) -----------------------------------------
    #
    # Resources expose URI-addressable state that clients fetch and inject
    # into model context on their own schedule — contrasted with tools which
    # the model chooses to invoke. See plan phase 2 for the full catalog.

    @mcp_resource(
        uri="lf://registry/servers",
        name="mcp-server-registry",
        title="MCP Server Registry",
        description=(
            "Catalog of MCP servers visible to the current ecosystem: platform "
            "servers plus any ecosystem-scoped instances. Mirrors /api/mcp-registry."
        ),
        mime_type="application/json",
    )
    async def _resource_server_registry(
        self,
        ecosystem_id: Optional[int] = None,
        **_kwargs,
    ) -> Dict[str, Any]:
        """Return a catalog of visible MCP servers."""
        from modules.models import MCPServerInstance, MCPServerDefinition
        from sqlalchemy.orm import joinedload

        db = self._get_db_session()
        try:
            query = db.query(MCPServerInstance).options(
                joinedload(MCPServerInstance.definition),
            )
            # Platform instances (ecosystem_id IS NULL) are visible to everyone;
            # tenant-scoped instances only to their ecosystem.
            if ecosystem_id is not None:
                from sqlalchemy import or_
                query = query.filter(
                    or_(
                        MCPServerInstance.ecosystem_id == ecosystem_id,
                        MCPServerInstance.ecosystem_id.is_(None),
                    )
                )
            else:
                query = query.filter(MCPServerInstance.ecosystem_id.is_(None))

            instances = query.all()

            servers = []
            for inst in instances:
                defn = inst.definition
                servers.append({
                    "id": inst.id,
                    "uri": f"lf://registry/servers/{inst.id}",
                    "name": defn.name if defn else f"server_{inst.id}",
                    "display_name": getattr(defn, "display_name", None),
                    "description": getattr(defn, "description", None),
                    "status": inst.status,
                    "enabled": inst.enabled,
                    "ecosystem_id": inst.ecosystem_id,
                    "transport": (
                        inst.connection_config.get("transport")
                        if isinstance(inst.connection_config, dict) else None
                    ),
                })

            return {
                "servers": servers,
                "count": len(servers),
                "ecosystem_scope": ecosystem_id or "platform",
            }
        finally:
            db.close()

    @mcp_resource(
        uri_template="lf://registry/servers/{server_id}",
        name="mcp-server-detail",
        title="MCP Server Detail",
        description=(
            "Full detail for a single MCP server instance: definition metadata, "
            "health, tool count, and recent discovery state."
        ),
        mime_type="application/json",
    )
    async def _resource_server_detail(
        self,
        server_id: str,
        ecosystem_id: Optional[int] = None,
        **_kwargs,
    ) -> Dict[str, Any]:
        """Read a single MCP server instance by ID."""
        from modules.models import (
            MCPServerInstance,
            MCPDiscoveredTool,
        )

        try:
            sid = int(server_id)
        except (TypeError, ValueError):
            return {"error": "invalid server_id", "server_id": server_id}

        db = self._get_db_session()
        try:
            inst = db.query(MCPServerInstance).filter(
                MCPServerInstance.id == sid
            ).first()
            if inst is None:
                return {"error": "not found", "server_id": sid}

            # Multi-tenant visibility: platform servers visible to all; scoped
            # instances only to their ecosystem (or when no ecosystem asks).
            if (
                ecosystem_id is not None
                and inst.ecosystem_id is not None
                and inst.ecosystem_id != ecosystem_id
            ):
                return {"error": "forbidden", "server_id": sid}

            defn = inst.definition
            tool_count = (
                db.query(MCPDiscoveredTool)
                .filter(
                    MCPDiscoveredTool.server_instance_id == sid,
                    MCPDiscoveredTool.enabled.is_(True),
                )
                .count()
            )

            return {
                "id": inst.id,
                "uri": f"lf://registry/servers/{inst.id}",
                "name": defn.name if defn else f"server_{inst.id}",
                "display_name": getattr(defn, "display_name", None),
                "description": getattr(defn, "description", None),
                "ecosystem_id": inst.ecosystem_id,
                "status": inst.status,
                "enabled": inst.enabled,
                "connection_config": (
                    # Strip credentials — resource is read-only and may be
                    # fetched by less-trusted clients than the tool surface.
                    {
                        k: v for k, v in inst.connection_config.items()
                        if k not in {"api_key", "token", "password", "secret"}
                    }
                    if isinstance(inst.connection_config, dict) else None
                ),
                "last_health_check": (
                    inst.last_health_check.isoformat()
                    if inst.last_health_check else None
                ),
                "last_error": inst.last_error,
                "tool_count": tool_count,
            }
        finally:
            db.close()
