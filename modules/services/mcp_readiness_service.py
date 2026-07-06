"""
MCP Readiness Validation Service

Validates that MCP server instances are ready for use.
Provides retry logic for tool discovery during startup.

This service is used by:
1. StartupOrchestrator during system startup
2. EcosystemReadinessValidator during ecosystem activation
3. Diagnostic endpoints for MCP health checks
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional, Set
from sqlalchemy.orm import Session

from modules.models import (
    MCPServerInstance,
    MCPServerDefinition,
    MCPDiscoveredTool,
)
from modules.config.startup_config import StartupConfig
from modules.mcp.state import evaluate_mcp_state
from modules.mcp.tenancy import (
    resolve_runtime_instance_for_definition,
)

logger = logging.getLogger(__name__)


@dataclass
class MCPServerStatus:
    """Status of a single MCP server."""
    name: str
    ready: bool
    reason: str
    tools_count: int = 0
    error: Optional[str] = None
    instance_id: Optional[int] = None
    last_discovery_at: Optional[datetime] = None
    runtime_health: str = "unknown"
    tenant_readiness: str = "unknown"
    catalog_state: str = "missing"
    overall_state: str = "degraded"


@dataclass
class MCPReadinessReport:
    """Complete MCP readiness report."""
    servers: Dict[str, MCPServerStatus] = field(default_factory=dict)
    all_ready: bool = False
    critical_ready: bool = False
    optional_failed: List[str] = field(default_factory=list)
    discovery_attempted: bool = False
    discovery_duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "all_ready": self.all_ready,
            "critical_ready": self.critical_ready,
            "optional_failed": self.optional_failed,
            "discovery_attempted": self.discovery_attempted,
            "discovery_duration_seconds": self.discovery_duration_seconds,
            "servers": {
                name: {
                    "ready": status.ready,
                    "reason": status.reason,
                    "tools_count": status.tools_count,
                    "error": status.error,
                    "instance_id": status.instance_id,
                    "runtime_health": status.runtime_health,
                    "tenant_readiness": status.tenant_readiness,
                    "catalog_state": status.catalog_state,
                    "overall_state": status.overall_state,
                }
                for name, status in self.servers.items()
            },
        }


class MCPReadinessValidator:
    """
    Validates MCP server instances are ready for use.

    Supports:
    - Checking specific servers by name
    - Retry logic with exponential backoff
    - Critical vs optional server classification
    - On-demand tool discovery attempts
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize validator.

        Args:
            db: Database session
            ecosystem_id: If provided, also check ecosystem-scoped instances
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    def validate_required_servers(
        self,
        required_servers: Set[str],
        attempt_discovery: bool = False,
    ) -> MCPReadinessReport:
        """
        Check that required MCP servers are ready.

        Args:
            required_servers: Set of server names to check
            attempt_discovery: If True, attempt tool discovery for servers with 0 tools

        Returns:
            MCPReadinessReport with status of each server
        """
        report = MCPReadinessReport()
        start_time = datetime.now(timezone.utc)

        for server_name in required_servers:
            status = self._check_server(server_name, attempt_discovery)
            report.servers[server_name] = status

        # Calculate overall readiness
        report.all_ready = all(s.ready for s in report.servers.values())

        # Check critical servers separately
        critical_servers = {
            name for name in required_servers
            if StartupConfig.is_mcp_server_critical(name)
        }
        critical_statuses = [
            report.servers[name] for name in critical_servers
            if name in report.servers
        ]
        report.critical_ready = all(s.ready for s in critical_statuses) if critical_statuses else True

        # Track optional servers that failed
        report.optional_failed = [
            name for name, status in report.servers.items()
            if not status.ready and StartupConfig.is_mcp_server_optional(name)
        ]

        report.discovery_attempted = attempt_discovery
        report.discovery_duration_seconds = (
            datetime.now(timezone.utc) - start_time
        ).total_seconds()

        return report

    def _check_server(self, server_name: str, attempt_discovery: bool) -> MCPServerStatus:
        """Check status of a single MCP server."""
        definition = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == server_name
        ).first()

        if not definition:
            return MCPServerStatus(
                name=server_name,
                ready=False,
                reason="not_found",
                error=f"No MCP definition found for server '{server_name}'"
            )

        instance = resolve_runtime_instance_for_definition(
            self.db,
            definition,
            ecosystem_id=self.ecosystem_id,
            require_enabled=False,
        )

        if not instance:
            return MCPServerStatus(
                name=server_name,
                ready=False,
                reason="not_found",
                error=f"No MCP instance found for server '{server_name}'"
            )

        tool_count = self.db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance_id == instance.id
        ).count()

        state = evaluate_mcp_state(
            self.db,
            instance,
            definition=definition,
            ecosystem_id=self.ecosystem_id,
            tool_count=tool_count,
        )

        if state.ready:
            return MCPServerStatus(
                name=server_name,
                ready=True,
                reason=state.overall_state.value,
                tools_count=tool_count,
                instance_id=instance.id,
                last_discovery_at=instance.last_tool_sync,
                runtime_health=state.runtime_health.value,
                tenant_readiness=state.tenant_readiness.value,
                catalog_state=state.catalog_state.value,
                overall_state=state.overall_state.value,
            )

        if attempt_discovery and state.catalog_state.value in {"missing", "stale"}:
            discovery_result = self._attempt_discovery(instance)
            if discovery_result.get("success") and discovery_result.get("tools_discovered", 0) > 0:
                refreshed_state = evaluate_mcp_state(
                    self.db,
                    instance,
                    definition=definition,
                    ecosystem_id=self.ecosystem_id,
                    tool_count=discovery_result.get("tools_discovered", 0),
                )
                return MCPServerStatus(
                    name=server_name,
                    ready=refreshed_state.ready,
                    reason=refreshed_state.overall_state.value,
                    tools_count=discovery_result.get("tools_discovered", 0),
                    instance_id=instance.id,
                    last_discovery_at=datetime.now(timezone.utc),
                    runtime_health=refreshed_state.runtime_health.value,
                    tenant_readiness=refreshed_state.tenant_readiness.value,
                    catalog_state=refreshed_state.catalog_state.value,
                    overall_state=refreshed_state.overall_state.value,
                )
            else:
                return MCPServerStatus(
                    name=server_name,
                    ready=False,
                    reason="catalog_refresh_failed",
                    instance_id=instance.id,
                    error=discovery_result.get("error", "Tool discovery returned 0 tools"),
                    runtime_health=state.runtime_health.value,
                    tenant_readiness=state.tenant_readiness.value,
                    catalog_state=state.catalog_state.value,
                    overall_state=state.overall_state.value,
                )

        return MCPServerStatus(
            name=server_name,
            ready=False,
            reason=state.overall_state.value,
            instance_id=instance.id,
            error=state.error or "MCP server is not ready",
            runtime_health=state.runtime_health.value,
            tenant_readiness=state.tenant_readiness.value,
            catalog_state=state.catalog_state.value,
            overall_state=state.overall_state.value,
        )

    def _attempt_discovery(self, instance: MCPServerInstance) -> Dict[str, Any]:
        """Attempt tool discovery for an instance."""
        try:
            from modules.mcp.tool_discovery import get_tool_discovery_service

            discovery_service = get_tool_discovery_service()

            # Run discovery synchronously (we're already in a sync context)
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    # We're in an async context, need to use run_coroutine_threadsafe
                    future = asyncio.run_coroutine_threadsafe(
                        discovery_service.discover_and_sync_tools(instance.id, force_refresh=True),
                        loop
                    )
                    result = future.result(timeout=30)
                else:
                    result = loop.run_until_complete(
                        discovery_service.discover_and_sync_tools(instance.id, force_refresh=True)
                    )
            except RuntimeError:
                # No event loop, create one
                result = asyncio.run(
                    discovery_service.discover_and_sync_tools(instance.id, force_refresh=True)
                )

            return result

        except Exception as e:
            logger.warning(f"[MCP_READINESS] Discovery failed for {instance.instance_name}: {e}")
            return {"success": False, "error": str(e)}

    async def ensure_mcp_ready_async(
        self,
        required_servers: Set[str],
        max_retries: int = None,
        initial_delay: float = None,
    ) -> MCPReadinessReport:
        """
        Ensure MCP servers are ready, with retries.

        Args:
            required_servers: Set of server names to check
            max_retries: Max retry attempts (default from config)
            initial_delay: Initial delay between retries in seconds (default from config)

        Returns:
            MCPReadinessReport after all retries
        """
        max_retries = max_retries or StartupConfig.MCP_DISCOVERY_MAX_RETRIES
        delay = initial_delay or StartupConfig.MCP_DISCOVERY_INITIAL_DELAY_SECONDS

        for attempt in range(max_retries):
            report = self.validate_required_servers(required_servers, attempt_discovery=False)

            if report.all_ready:
                logger.info(
                    f"[MCP_READINESS] All {len(required_servers)} MCP servers ready "
                    f"(attempt {attempt + 1}/{max_retries})"
                )
                return report

            if report.critical_ready and not report.optional_failed:
                logger.info(
                    f"[MCP_READINESS] Critical MCP servers ready, optional servers unavailable: "
                    f"{report.optional_failed} (attempt {attempt + 1}/{max_retries})"
                )
                return report

            if attempt < max_retries - 1:
                not_ready = [
                    f"{name} ({status.reason})"
                    for name, status in report.servers.items()
                    if not status.ready
                ]
                logger.info(
                    f"[MCP_READINESS] Attempt {attempt + 1}/{max_retries} - "
                    f"servers not ready: {not_ready}. Retrying in {delay:.1f}s..."
                )
                await asyncio.sleep(delay)
                delay *= 2  # Exponential backoff

        # Final attempt failed
        not_ready = [name for name, status in report.servers.items() if not status.ready]
        logger.warning(
            f"[MCP_READINESS] MCP readiness check failed after {max_retries} attempts. "
            f"Servers not ready: {not_ready}"
        )
        return report


def get_all_platform_mcp_servers(db: Session) -> Set[str]:
    """Get names of all enabled platform-scoped MCP servers."""
    instances = db.query(MCPServerInstance).join(
        MCPServerDefinition,
        MCPServerInstance.definition_id == MCPServerDefinition.id
    ).filter(
        MCPServerInstance.ecosystem_id == None,
        MCPServerInstance.enabled == True
    ).all()

    return {inst.definition.name for inst in instances}


async def ensure_platform_mcp_ready(
    db: Session,
    required_servers: Optional[Set[str]] = None,
) -> MCPReadinessReport:
    """
    Convenience function to ensure platform MCP servers are ready.

    Args:
        db: Database session
        required_servers: Specific servers to check (default: all enabled platform servers)

    Returns:
        MCPReadinessReport
    """
    if required_servers is None:
        required_servers = get_all_platform_mcp_servers(db)

    validator = MCPReadinessValidator(db)
    return await validator.ensure_mcp_ready_async(required_servers)
