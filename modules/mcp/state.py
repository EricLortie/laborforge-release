"""
Canonical MCP state evaluation.

This module is the single source of truth for answering three independent
questions about an MCP server:
- is the runtime reachable?
- is the tenant configured?
- is the persisted catalog fresh enough?
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, List, Optional

from sqlalchemy.orm import Session

from modules.config.startup_config import StartupConfig
from modules.mcp.constants import MCPServerStatus
from modules.mcp.tenancy import (
    get_runtime_probe_url,
    get_tenancy_profile,
    is_tenant_ready_for_definition,
)
from modules.models import MCPDiscoveredTool, MCPServerDefinition, MCPServerInstance


class ServerCriticality(str, Enum):
    """How critical a server is to platform operation."""

    CRITICAL = "critical"
    IMPORTANT = "important"
    OPTIONAL = "optional"


class MCPRuntimeHealth(str, Enum):
    """Runtime-level reachability."""

    HEALTHY = "healthy"
    WARMING = "warming"
    UNREACHABLE = "unreachable"
    DISABLED = "disabled"
    EXTERNAL = "external"
    UNKNOWN = "unknown"


class MCPTenantReadiness(str, Enum):
    """Tenant activation state."""

    READY = "ready"
    NOT_REQUIRED = "not_required"
    NOT_READY = "not_ready"
    UNKNOWN = "unknown"


class MCPCatalogState(str, Enum):
    """Persisted tool-catalog state."""

    READY = "ready"
    STALE = "stale"
    MISSING = "missing"
    WARMING = "warming"


class MCPOperationalState(str, Enum):
    """Combined operator-facing state."""

    READY = "ready"
    WARMING = "warming"
    DEGRADED = "degraded"
    DISABLED = "disabled"
    EXTERNAL = "external"
    CATALOG_STALE = "catalog_stale"


def _env_seconds(name: str, default: int) -> int:
    raw = (os.getenv(name, str(default)) or "").strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return default


CATALOG_STALE_AFTER_SECONDS = _env_seconds("MCP_CATALOG_STALE_AFTER_SECONDS", 900)
CATALOG_WARMING_GRACE_SECONDS = _env_seconds("MCP_CATALOG_WARMING_GRACE_SECONDS", 300)


@dataclass(frozen=True)
class MCPStateSnapshot:
    """Canonical view of one MCP runtime plus tenant/catalog readiness."""

    server_name: str
    display_name: str
    instance_id: Optional[int]
    ecosystem_id: Optional[int]
    enabled: bool
    criticality: ServerCriticality
    runtime_health: MCPRuntimeHealth
    tenant_readiness: MCPTenantReadiness
    catalog_state: MCPCatalogState
    overall_state: MCPOperationalState
    tool_count: int = 0
    probe_url: Optional[str] = None
    last_health_check: Optional[datetime] = None
    last_tool_sync: Optional[datetime] = None
    error: Optional[str] = None
    reasons: List[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.overall_state in {
            MCPOperationalState.READY,
            MCPOperationalState.EXTERNAL,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "server_name": self.server_name,
            "display_name": self.display_name,
            "instance_id": self.instance_id,
            "ecosystem_id": self.ecosystem_id,
            "enabled": self.enabled,
            "criticality": self.criticality.value,
            "runtime_health": self.runtime_health.value,
            "tenant_readiness": self.tenant_readiness.value,
            "catalog_state": self.catalog_state.value,
            "overall_state": self.overall_state.value,
            "ready": self.ready,
            "tool_count": self.tool_count,
            "probe_url": self.probe_url,
            "last_health_check": self.last_health_check.isoformat() if self.last_health_check else None,
            "last_tool_sync": self.last_tool_sync.isoformat() if self.last_tool_sync else None,
            "error": self.error,
            "reasons": list(self.reasons),
        }


def get_server_criticality(server_name: str) -> ServerCriticality:
    """Return criticality using the startup config classification."""

    if StartupConfig.is_mcp_server_critical(server_name):
        return ServerCriticality.CRITICAL
    if StartupConfig.is_mcp_server_optional(server_name):
        return ServerCriticality.OPTIONAL
    return ServerCriticality.IMPORTANT


def _normalize_dt(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _count_tools(db: Session, instance_id: Optional[int]) -> int:
    if not instance_id:
        return 0
    return (
        db.query(MCPDiscoveredTool)
        .filter(
            MCPDiscoveredTool.server_instance_id == instance_id,
            MCPDiscoveredTool.enabled == True,  # noqa: E712
        )
        .count()
    )


def _derive_runtime_health(
    instance: Optional[MCPServerInstance],
    probe_success: Optional[bool],
    probe_url: Optional[str],
) -> MCPRuntimeHealth:
    if instance is None:
        return MCPRuntimeHealth.UNKNOWN

    if not instance.enabled or instance.status == MCPServerStatus.DISABLED.value:
        return MCPRuntimeHealth.DISABLED

    if instance.status == MCPServerStatus.EXTERNAL.value or not probe_url:
        return MCPRuntimeHealth.EXTERNAL

    if probe_success is True:
        return MCPRuntimeHealth.HEALTHY
    if probe_success is False:
        return MCPRuntimeHealth.UNREACHABLE

    status = (instance.status or "").strip().lower()
    if status == MCPServerStatus.HEALTHY.value:
        return MCPRuntimeHealth.HEALTHY
    if status in {MCPServerStatus.PENDING.value, MCPServerStatus.ACTIVE.value}:
        return MCPRuntimeHealth.WARMING
    if status in {MCPServerStatus.ERROR.value, MCPServerStatus.STOPPED.value}:
        return MCPRuntimeHealth.UNREACHABLE
    return MCPRuntimeHealth.UNKNOWN


def _derive_tenant_readiness(
    db: Session,
    definition: MCPServerDefinition,
    instance: Optional[MCPServerInstance],
    ecosystem_id: Optional[int],
) -> MCPTenantReadiness:
    profile = get_tenancy_profile(definition)
    if not profile.uses_tenant_credentials:
        return MCPTenantReadiness.NOT_REQUIRED
    if ecosystem_id is None:
        return MCPTenantReadiness.UNKNOWN
    if is_tenant_ready_for_definition(
        db,
        definition,
        ecosystem_id,
        runtime_instance=instance,
    ):
        return MCPTenantReadiness.READY
    return MCPTenantReadiness.NOT_READY


def _derive_catalog_state(
    instance: Optional[MCPServerInstance],
    runtime_health: MCPRuntimeHealth,
    tool_count: int,
    now: datetime,
) -> MCPCatalogState:
    reference_time = None
    if instance is not None:
        reference_time = (
            _normalize_dt(getattr(instance, "last_health_check", None))
            or _normalize_dt(getattr(instance, "updated_at", None))
            or _normalize_dt(getattr(instance, "created_at", None))
        )

    if tool_count > 0:
        last_sync = _normalize_dt(getattr(instance, "last_tool_sync", None)) if instance else None
        if last_sync and (now - last_sync) <= timedelta(seconds=CATALOG_STALE_AFTER_SECONDS):
            return MCPCatalogState.READY
        if (
            runtime_health in {MCPRuntimeHealth.WARMING, MCPRuntimeHealth.HEALTHY}
            and reference_time
            and (now - reference_time) <= timedelta(seconds=CATALOG_WARMING_GRACE_SECONDS)
        ):
            return MCPCatalogState.WARMING
        return MCPCatalogState.STALE

    if runtime_health in {MCPRuntimeHealth.WARMING, MCPRuntimeHealth.HEALTHY}:
        if reference_time and (now - reference_time) <= timedelta(seconds=CATALOG_WARMING_GRACE_SECONDS):
            return MCPCatalogState.WARMING
        if runtime_health == MCPRuntimeHealth.WARMING:
            return MCPCatalogState.WARMING

    return MCPCatalogState.MISSING


def _derive_overall_state(
    runtime_health: MCPRuntimeHealth,
    tenant_readiness: MCPTenantReadiness,
    catalog_state: MCPCatalogState,
) -> MCPOperationalState:
    if runtime_health == MCPRuntimeHealth.DISABLED:
        return MCPOperationalState.DISABLED
    if runtime_health == MCPRuntimeHealth.EXTERNAL:
        return MCPOperationalState.EXTERNAL
    if runtime_health == MCPRuntimeHealth.WARMING or catalog_state == MCPCatalogState.WARMING:
        return MCPOperationalState.WARMING
    if runtime_health not in {MCPRuntimeHealth.HEALTHY, MCPRuntimeHealth.EXTERNAL}:
        return MCPOperationalState.DEGRADED
    if tenant_readiness == MCPTenantReadiness.NOT_READY:
        return MCPOperationalState.DEGRADED
    if catalog_state == MCPCatalogState.STALE:
        return MCPOperationalState.CATALOG_STALE
    if catalog_state == MCPCatalogState.MISSING:
        return MCPOperationalState.DEGRADED
    return MCPOperationalState.READY


def evaluate_mcp_state(
    db: Session,
    instance: Optional[MCPServerInstance],
    definition: Optional[MCPServerDefinition] = None,
    ecosystem_id: Optional[int] = None,
    probe_success: Optional[bool] = None,
    probe_error: Optional[str] = None,
    tool_count: Optional[int] = None,
) -> MCPStateSnapshot:
    """Build one canonical MCP state snapshot."""

    resolved_definition = definition or getattr(instance, "definition", None)
    if resolved_definition is None:
        raise ValueError("evaluate_mcp_state requires a definition or instance.definition")

    now = datetime.now(timezone.utc)
    tool_count = tool_count if tool_count is not None else _count_tools(db, getattr(instance, "id", None))
    probe_url = get_runtime_probe_url(
        definition=resolved_definition,
        runtime_instance=instance,
    )
    runtime_health = _derive_runtime_health(instance, probe_success, probe_url)
    tenant_readiness = _derive_tenant_readiness(db, resolved_definition, instance, ecosystem_id)
    catalog_state = _derive_catalog_state(instance, runtime_health, tool_count, now)
    overall_state = _derive_overall_state(runtime_health, tenant_readiness, catalog_state)

    reasons: List[str] = []
    if runtime_health == MCPRuntimeHealth.UNREACHABLE:
        reasons.append("runtime_unreachable")
    elif runtime_health == MCPRuntimeHealth.WARMING:
        reasons.append("runtime_warming")
    elif runtime_health == MCPRuntimeHealth.DISABLED:
        reasons.append("runtime_disabled")
    elif runtime_health == MCPRuntimeHealth.EXTERNAL:
        reasons.append("runtime_external")

    if tenant_readiness == MCPTenantReadiness.NOT_READY:
        reasons.append("tenant_not_ready")
    elif tenant_readiness == MCPTenantReadiness.UNKNOWN:
        reasons.append("tenant_scope_unknown")

    if catalog_state == MCPCatalogState.STALE:
        reasons.append("catalog_stale")
    elif catalog_state == MCPCatalogState.MISSING:
        reasons.append("catalog_missing")
    elif catalog_state == MCPCatalogState.WARMING:
        reasons.append("catalog_warming")

    error = (probe_error or getattr(instance, "last_error", None) or None) if instance is not None else probe_error

    return MCPStateSnapshot(
        server_name=resolved_definition.name,
        display_name=resolved_definition.display_name or resolved_definition.name,
        instance_id=getattr(instance, "id", None),
        ecosystem_id=getattr(instance, "ecosystem_id", None),
        enabled=bool(getattr(instance, "enabled", True)) if instance is not None else True,
        criticality=get_server_criticality(resolved_definition.name),
        runtime_health=runtime_health,
        tenant_readiness=tenant_readiness,
        catalog_state=catalog_state,
        overall_state=overall_state,
        tool_count=tool_count,
        probe_url=probe_url,
        last_health_check=_normalize_dt(getattr(instance, "last_health_check", None)) if instance is not None else None,
        last_tool_sync=_normalize_dt(getattr(instance, "last_tool_sync", None)) if instance is not None else None,
        error=error,
        reasons=reasons,
    )
