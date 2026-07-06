"""Public MCP server showcase endpoints."""

from __future__ import annotations

# SQLAlchemy's dynamic `func.*` callables are valid at runtime but can confuse pylint.
# pylint: disable=not-callable

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, desc, func, or_
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.database import get_db
from modules.models import MCPDiscoveredTool, MCPServerDefinition, MCPServerInstance, MCPToolCallLog

router = APIRouter(prefix="/mcp-servers", tags=["public-mcp-servers"])


def _public_mcp_visibility_filter():
    """Show platform/server-package capabilities, not tenant-private connectors."""
    return or_(
        MCPServerInstance.ecosystem_id.is_(None),
        MCPServerInstance.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        MCPServerDefinition.is_internal == True,  # noqa: E712
        MCPServerDefinition.is_official == True,  # noqa: E712
    )


def _safe_tool_annotations(annotations: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(annotations, dict):
        return {}
    allowed = {
        "readOnlyHint",
        "destructiveHint",
        "idempotentHint",
        "openWorldHint",
        "title",
    }
    return {key: annotations.get(key) for key in allowed if key in annotations}


def _schema_properties(schema: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(schema, dict):
        return []
    properties = schema.get("properties")
    required = set(schema.get("required") or [])
    if not isinstance(properties, dict):
        return []

    result: List[Dict[str, Any]] = []
    for name, spec in list(properties.items())[:12]:
        spec_dict = spec if isinstance(spec, dict) else {}
        result.append(
            {
                "name": str(name),
                "type": spec_dict.get("type") or "value",
                "description": spec_dict.get("description"),
                "required": str(name) in required,
            }
        )
    return result


def _server_summary(
    instance: MCPServerInstance,
    definition: MCPServerDefinition,
    tool_count: int,
    analytics: Dict[str, Any],
) -> Dict[str, Any]:
    capabilities = []
    if isinstance(definition.default_capability_tags, list):
        capabilities.extend(str(item) for item in definition.default_capability_tags[:12])
    capability_metadata = definition.capability_metadata if isinstance(definition.capability_metadata, dict) else {}
    if isinstance(capability_metadata.get("capabilities"), list):
        capabilities.extend(str(item) for item in capability_metadata["capabilities"][:12])

    seen = set()
    deduped_capabilities = []
    for capability in capabilities:
        if capability in seen:
            continue
        seen.add(capability)
        deduped_capabilities.append(capability)

    return {
        "id": int(instance.id),
        "name": instance.instance_name,
        "display_name": definition.display_name or instance.instance_name,
        "description": definition.description,
        "status": instance.status,
        "enabled": bool(instance.enabled),
        "transport_type": definition.transport_type,
        "scope": definition.scope,
        "is_internal": bool(definition.is_internal),
        "is_official": bool(definition.is_official),
        "tool_count": int(tool_count or 0),
        "capabilities": deduped_capabilities[:12],
        "last_tool_sync": instance.last_tool_sync.isoformat() if instance.last_tool_sync else None,
        "analytics": analytics,
    }


def _analytics_for_instances(
    db: Session,
    instance_ids: List[int],
    since: datetime,
) -> Dict[int, Dict[str, Any]]:
    if not instance_ids:
        return {}

    rows = (
        db.query(
            MCPToolCallLog.mcp_instance_id.label("instance_id"),
            func.count(MCPToolCallLog.id).label("call_count"),
            func.sum(case((MCPToolCallLog.success == True, 1), else_=0)).label("success_count"),  # noqa: E712
            func.avg(MCPToolCallLog.duration_ms).label("avg_latency_ms"),
            func.max(MCPToolCallLog.timestamp).label("last_used_at"),
        )
        .filter(
            MCPToolCallLog.mcp_instance_id.in_(instance_ids),
            MCPToolCallLog.timestamp >= since,
        )
        .group_by(MCPToolCallLog.mcp_instance_id)
        .all()
    )

    result: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        call_count = int(row.call_count or 0)
        success_count = int(row.success_count or 0)
        result[int(row.instance_id)] = {
            "window_days": 7,
            "call_count": call_count,
            "success_count": success_count,
            "failure_count": max(call_count - success_count, 0),
            "success_rate": (success_count / call_count) if call_count else None,
            "avg_latency_ms": float(row.avg_latency_ms) if row.avg_latency_ms is not None else None,
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
        }
    return result


def _empty_analytics() -> Dict[str, Any]:
    return {
        "window_days": 7,
        "call_count": 0,
        "success_count": 0,
        "failure_count": 0,
        "success_rate": None,
        "avg_latency_ms": None,
        "last_used_at": None,
    }


@router.get("")
def list_public_mcp_servers(
    search: Optional[str] = Query(None),
    scope: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """List public MCP server capabilities with sanitized aggregate analytics."""
    since = datetime.now(timezone.utc) - timedelta(days=7)
    query = (
        db.query(MCPServerInstance, MCPServerDefinition)
        .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
        .filter(MCPServerInstance.enabled == True)  # noqa: E712
        .filter(_public_mcp_visibility_filter())
    )

    if scope:
        query = query.filter(MCPServerDefinition.scope == scope)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                MCPServerInstance.instance_name.ilike(term),
                MCPServerDefinition.display_name.ilike(term),
                MCPServerDefinition.description.ilike(term),
                MCPServerDefinition.name.ilike(term),
            )
        )

    rows = query.order_by(desc(MCPServerDefinition.is_internal), MCPServerDefinition.display_name.asc()).all()
    instance_ids = [int(instance.id) for instance, _definition in rows]

    tool_counts = {
        int(row[0]): int(row[1] or 0)
        for row in (
            db.query(MCPDiscoveredTool.server_instance_id, func.count(MCPDiscoveredTool.id))
            .filter(
                MCPDiscoveredTool.server_instance_id.in_(instance_ids or [-1]),
                MCPDiscoveredTool.enabled == True,  # noqa: E712
            )
            .group_by(MCPDiscoveredTool.server_instance_id)
            .all()
        )
    }
    analytics = _analytics_for_instances(db, instance_ids, since)

    servers = [
        _server_summary(
            instance,
            definition,
            tool_counts.get(int(instance.id), 0),
            analytics.get(int(instance.id), _empty_analytics()),
        )
        for instance, definition in rows
    ]

    total_calls = sum(int(server["analytics"]["call_count"] or 0) for server in servers)
    total_successes = sum(int(server["analytics"]["success_count"] or 0) for server in servers)
    return {
        "servers": servers,
        "total": len(servers),
        "summary": {
            "server_count": len(servers),
            "tool_count": sum(int(server["tool_count"] or 0) for server in servers),
            "recent_call_count": total_calls,
            "success_rate": (total_successes / total_calls) if total_calls else None,
            "window_days": 7,
        },
    }


@router.get("/{instance_id}")
def get_public_mcp_server(
    instance_id: int,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Return public server detail with tools and aggregate per-tool usage."""
    since = datetime.now(timezone.utc) - timedelta(days=7)
    row = (
        db.query(MCPServerInstance, MCPServerDefinition)
        .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
        .filter(
            MCPServerInstance.id == instance_id,
            MCPServerInstance.enabled == True,  # noqa: E712
        )
        .filter(_public_mcp_visibility_filter())
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="MCP server not found")

    instance, definition = row
    tools = (
        db.query(MCPDiscoveredTool)
        .filter(
            MCPDiscoveredTool.server_instance_id == instance_id,
            MCPDiscoveredTool.enabled == True,  # noqa: E712
        )
        .order_by(MCPDiscoveredTool.tool_name.asc())
        .all()
    )

    usage_rows = (
        db.query(
            MCPToolCallLog.tool_name.label("tool_name"),
            func.count(MCPToolCallLog.id).label("call_count"),
            func.sum(case((MCPToolCallLog.success == True, 1), else_=0)).label("success_count"),  # noqa: E712
            func.avg(MCPToolCallLog.duration_ms).label("avg_latency_ms"),
            func.max(MCPToolCallLog.timestamp).label("last_used_at"),
        )
        .filter(
            MCPToolCallLog.mcp_instance_id == instance_id,
            MCPToolCallLog.timestamp >= since,
        )
        .group_by(MCPToolCallLog.tool_name)
        .all()
    )
    usage_by_tool = {
        str(row.tool_name): {
            "window_days": 7,
            "call_count": int(row.call_count or 0),
            "success_count": int(row.success_count or 0),
            "failure_count": max(int(row.call_count or 0) - int(row.success_count or 0), 0),
            "success_rate": (int(row.success_count or 0) / int(row.call_count or 1)) if row.call_count else None,
            "avg_latency_ms": float(row.avg_latency_ms) if row.avg_latency_ms is not None else None,
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
        }
        for row in usage_rows
    }

    server_analytics = _analytics_for_instances(db, [instance_id], since).get(instance_id, _empty_analytics())
    public_tools = []
    for tool in tools:
        annotations = _safe_tool_annotations(tool.annotations)
        public_tools.append(
            {
                "name": tool.tool_name,
                "title": tool.title or annotations.get("title") or tool.tool_name,
                "description": tool.description,
                "capabilities": tool.capabilities if isinstance(tool.capabilities, list) else [],
                "annotations": annotations,
                "input_properties": _schema_properties(tool.input_schema),
                "usage": usage_by_tool.get(tool.tool_name, _empty_analytics()),
            }
        )

    return {
        "server": _server_summary(instance, definition, len(public_tools), server_analytics),
        "tools": public_tools,
        "summary": {
            "tool_count": len(public_tools),
            "recent_call_count": int(server_analytics["call_count"] or 0),
            "success_rate": server_analytics["success_rate"],
            "window_days": 7,
        },
    }
