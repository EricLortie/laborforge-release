"""
MCP Servers API
Manage Model Context Protocol server instances and agent permissions.
"""

from fastapi import APIRouter, Depends, HTTPException, Header, Query, status
from sqlalchemy.orm import Session
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from datetime import datetime, timezone
import logging

from modules.database import get_db_session
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import build_rest_caller_context, get_current_ecosystem_id
from modules.models import (
    User,
    MCPServerDefinition,
    MCPServerInstance,
    AgentMCPPermission,
    Agent,
    Ecosystem,
    MCPToolCallLog,
    Message,
)
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.mcp.state import evaluate_mcp_state
from modules.mcp.tenancy import select_effective_runtime_instances
from modules.timeline.emitters import emit_scoped_timeline_event_sync

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/mcp-servers", tags=["mcp-servers"])


def _select_visible_instances(
    instances: List[MCPServerInstance],
    ecosystem_id: Optional[int],
) -> List[MCPServerInstance]:
    return select_effective_runtime_instances(instances, ecosystem_id=ecosystem_id)

def _can_access_instance(user: User, request_ecosystem_id: int, instance: MCPServerInstance) -> bool:
    """
    Decide whether the requesting user (in an ecosystem context) may access an MCP server instance.

    Design intent:
    - Platform-wide instances (ecosystem_id is NULL) are accessible everywhere.
    - "System/admin ecosystem" instances (ecosystem_id == 1) are treated as shared infrastructure.
    - Ecosystem-owned instances are accessible within the owning ecosystem.
    - Superusers may access everything.
    """
    if user.is_superuser:
        return True
    inst_eco = instance.ecosystem_id
    if inst_eco is None:
        return True
    if int(inst_eco) == ADMIN_ECOSYSTEM_ID:
        return True
    return int(inst_eco) == int(request_ecosystem_id)


# ============================================================================
# Pydantic Models
# ============================================================================

class MCPServerInstanceCreate(BaseModel):
    """Create a new MCP server instance."""
    definition_id: int = Field(..., description="MCP server definition/template ID")
    instance_name: str = Field(..., min_length=1, max_length=200, description="Unique name for this instance")
    connection_config: Dict[str, Any] = Field(default_factory=dict, description="Connection configuration (URL, transport, etc.)")
    secrets: Optional[Dict[str, str]] = Field(None, description="API keys and secrets (encrypted)")
    region: Optional[str] = Field(None, max_length=50, description="Geographic region or deployment location")
    cpu_limit: Optional[float] = Field(None, gt=0, description="CPU limit for containerized servers")
    memory_limit_mb: Optional[int] = Field(None, gt=0, description="Memory limit in MB for containerized servers")
    enabled: bool = Field(True, description="Whether this instance is enabled")


class MCPServerInstanceUpdate(BaseModel):
    """Update an existing MCP server instance."""
    instance_name: Optional[str] = Field(None, min_length=1, max_length=200)
    connection_config: Optional[Dict[str, Any]] = None
    secrets: Optional[Dict[str, str]] = None
    region: Optional[str] = Field(None, max_length=50)
    cpu_limit: Optional[float] = Field(None, gt=0)
    memory_limit_mb: Optional[int] = Field(None, gt=0)
    enabled: Optional[bool] = None
    status: Optional[str] = None


class MCPServerInstanceRead(BaseModel):
    """MCP server instance response."""
    id: int
    definition_id: int
    ecosystem_id: Optional[int]
    instance_name: str
    container_name: Optional[str]
    status: str
    connection_config: Dict[str, Any]
    region: Optional[str]
    cpu_limit: Optional[float]
    memory_limit_mb: Optional[int]
    enabled: bool
    last_health_check: Optional[datetime]
    last_error: Optional[str]
    last_tool_sync: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    # Relationship data
    definition_name: Optional[str] = None
    discovered_tool_count: int = 0

    class Config:
        from_attributes = True


class MCPToolCallLogRead(BaseModel):
    """Lightweight MCP tool call telemetry for monitoring views."""
    id: int
    timestamp: datetime
    mcp_instance_id: int
    instance_name: Optional[str] = None
    definition_name: Optional[str] = None
    tool_name: str
    success: bool
    duration_ms: Optional[int] = None
    error_message: Optional[str] = None
    agent_id: int
    agent_name: Optional[str] = None
    agent_slug: Optional[str] = None
    conversation_id: Optional[int] = None
    message_id: Optional[int] = None
    arguments_keys: List[str] = Field(default_factory=list)


class MCPToolCallLogListResponse(BaseModel):
    items: List[MCPToolCallLogRead]
    total: int


class AgentMCPServerAssociation(BaseModel):
    """Associate an agent with an MCP server."""
    mcp_instance_id: int = Field(..., description="MCP server instance ID")
    allowed_tools: Optional[List[str]] = Field(None, description="Specific tools agent can use (null = all)")
    denied_tools: Optional[List[str]] = Field(None, description="Specific tools agent cannot use")
    permission_level: str = Field("read", description="Permission level: read, write, admin")
    rate_limit_per_minute: int = Field(60, gt=0, description="Rate limit for tool calls per minute")
    enabled: bool = Field(True, description="Whether this association is enabled")


# ============================================================================
# MCP Server Definitions (Templates)
# ============================================================================

@router.get("/definitions", response_model=List[Dict[str, Any]])
def list_mcp_definitions(
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """List all available MCP server definitions/templates."""
    definitions = db.query(MCPServerDefinition).all()
    
    return [
        {
            "id": d.id,
            "name": d.name,
            "display_name": d.display_name,
            "description": d.description,
            "transport_type": d.transport_type,
            "scope": d.scope,
            "is_official": d.is_official,
            "is_internal": d.is_internal,
            "config_schema": d.config_schema,
        }
        for d in definitions
    ]


# ============================================================================
# Helper Functions
# ============================================================================

def get_discovered_tool_count(db: Session, instance_id: int) -> int:
    """Get the count of discovered tools for an MCP server instance."""
    from modules.models import MCPDiscoveredTool
    return db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.server_instance_id == instance_id
    ).count()


# ============================================================================
# MCP Server Instances
# ============================================================================

@router.get("/", response_model=List[MCPServerInstanceRead])
def list_mcp_servers(
    scope: str = Query("ecosystem", pattern="^(ecosystem|platform)$"),
    include_disabled: bool = Query(False),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    List MCP server instances relevant to this ecosystem.

    Includes:
    - Ecosystem-owned instances (ecosystem_id == current)
    - Platform-wide instances (ecosystem_id is NULL)
    - System/admin ecosystem instances (ecosystem_id == 1)
    - Any instance that has actually been called in this ecosystem's tool call log
      (ensures newly-connected servers show up even if ownership metadata is unusual)
    """
    from sqlalchemy import func, or_
    from modules.models import MCPDiscoveredTool

    if scope == "platform":
        if not user.is_superuser:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Platform MCP scope requires superuser")

        q = db.query(MCPServerInstance)
        if not include_disabled:
            q = q.filter(MCPServerInstance.enabled == True)  # noqa: E712
        instances = q.all()
    else:
        # Any server instances that have been observed in tool calls for this ecosystem
        called_instance_ids = [
            int(r[0])
            for r in db.query(MCPToolCallLog.mcp_instance_id)
            .filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
            .distinct()
            .all()
            if r and r[0] is not None
        ]

        conditions = [
            MCPServerInstance.ecosystem_id == ecosystem_id,
            MCPServerInstance.ecosystem_id.is_(None),  # platform-wide
            MCPServerInstance.ecosystem_id == ADMIN_ECOSYSTEM_ID,  # system/admin ecosystem (shared)
        ]
        if called_instance_ids:
            conditions.append(MCPServerInstance.id.in_(called_instance_ids))

        q = db.query(MCPServerInstance).filter(or_(*conditions))
        if not include_disabled:
            q = q.filter(MCPServerInstance.enabled == True)  # noqa: E712
        instances = q.all()

    instances = _select_visible_instances(instances, ecosystem_id)

    instance_ids = [i.id for i in instances]

    # Bulk tool counts (avoid N+1)
    tool_counts: Dict[int, int] = {}
    if instance_ids:
        tool_counts = {
            int(r[0]): int(r[1] or 0)
            for r in (
                db.query(MCPDiscoveredTool.server_instance_id, func.count(MCPDiscoveredTool.id))
                .filter(MCPDiscoveredTool.server_instance_id.in_(instance_ids))
                .group_by(MCPDiscoveredTool.server_instance_id)
                .all()
            )
        }

    # Bulk definition name lookup
    def_ids = sorted({i.definition_id for i in instances if i.definition_id is not None})
    defs = {}
    if def_ids:
        for d in db.query(MCPServerDefinition).filter(MCPServerDefinition.id.in_(def_ids)).all():
            defs[int(d.id)] = d.display_name

    return [
        MCPServerInstanceRead(
            id=instance.id,
            definition_id=instance.definition_id,
            ecosystem_id=instance.ecosystem_id,
            instance_name=instance.instance_name,
            container_name=instance.container_name,
            status=instance.status,
            connection_config=instance.connection_config or {},
            region=instance.region,
            cpu_limit=instance.cpu_limit,
            memory_limit_mb=instance.memory_limit_mb,
            enabled=instance.enabled,
            last_health_check=instance.last_health_check,
            last_error=instance.last_error,
            created_at=instance.created_at,
            updated_at=instance.updated_at,
            definition_name=defs.get(int(instance.definition_id)) if instance.definition_id is not None else None,
            discovered_tool_count=tool_counts.get(int(instance.id), 0),
            last_tool_sync=instance.last_tool_sync,
        )
        for instance in instances
    ]


# ============================================================================
# Contract Audit (Launch Hardening)
# ============================================================================

@router.get("/contract-audit", response_model=Dict[str, Any])
def mcp_tool_contract_audit(
    enforce_all_internal_servers: bool = Query(False),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """
    Validate that seeded MCP tool contracts match what is actually discoverable.

    - Loads expected tool lists from standalone MCP server packages
    - Loads tool references from standalone job packages
    - Compares against MCPDiscoveredTool rows for this ecosystem (plus platform instances)
    """
    _ = user
    try:
        from pathlib import Path
        from modules.mcp.contract_audit import audit_mcp_tool_contract

        return audit_mcp_tool_contract(
            db,
            imports_dir=Path("imports"),
            ecosystem_id=int(ecosystem_id),
            strict=False,
            enforce_all_internal_servers=bool(enforce_all_internal_servers),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Contract audit failed",
        )


@router.get("/{instance_id}/diagnostics", response_model=Dict[str, Any])
def get_mcp_server_diagnostics(
    instance_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """
    Return a diagnostics payload for an MCP instance suitable for the UI.

    This is intentionally DB-only (safe/fast) and focuses on debuggability:
    - Connection config + status + last_error/last sync/health
    - Discovered tool counts + a small sample of tool names
    - Recent MCP tool calls (success/failure) with error messages

    LOGICAL SECTIONS (145 lines):
    1. Instance Lookup & Authorization (lines ~363-372) - Find instance, verify access
    2. Discovered Tools Query (lines ~374-380) - Count and sample tools
    3. Recent Tool Calls Query (lines ~382-407) - Load recent call logs
    4. MCP Log Entries Query (lines ~409-449) - Filter logs for this instance
    5. Response Building (lines ~451-494) - Assemble diagnostics payload
    """
    # =============================================================
    # SECTION 1: INSTANCE LOOKUP & AUTHORIZATION
    # Find instance and verify user access permissions
    # =============================================================
    from modules.models import MCPDiscoveredTool, LogEntry

    instance = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not instance:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MCP server instance {instance_id} not found")

    if not _can_access_instance(user, ecosystem_id, instance):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this MCP server instance")

    definition = db.query(MCPServerDefinition).filter(MCPServerDefinition.id == instance.definition_id).first()

    # =============================================================
    # SECTION 2: DISCOVERED TOOLS QUERY
    # Count and sample discovered tools for this instance
    # =============================================================
    # Discovered tools (count + sample)
    tool_q = db.query(MCPDiscoveredTool).filter(MCPDiscoveredTool.server_instance_id == instance_id)
    tool_count = int(tool_q.count())
    tool_sample = [
        {"tool_name": t.tool_name, "enabled": bool(t.enabled)}
        for t in tool_q.order_by(MCPDiscoveredTool.tool_name.asc()).limit(25).all()
    ]

    # =============================================================
    # SECTION 3: RECENT TOOL CALLS QUERY
    # Load recent MCP tool call logs for this instance
    # =============================================================
    # Recent tool calls
    calls_q = db.query(MCPToolCallLog).filter(MCPToolCallLog.mcp_instance_id == instance_id)
    if not user.is_superuser:
        calls_q = calls_q.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
    recent_calls = (
        calls_q.order_by(MCPToolCallLog.timestamp.desc())
        .limit(200)
        .all()
    )

    calls = [
        {
            "id": int(c.id),
            "timestamp": c.timestamp.isoformat() if c.timestamp else None,
            "ecosystem_id": c.ecosystem_id,
            "agent_id": c.agent_id,
            "conversation_id": c.conversation_id,
            "tool_name": c.tool_name,
            "success": bool(c.success),
            "duration_ms": c.duration_ms,
            "error_message": c.error_message,
        }
        for c in recent_calls
    ]

    failed_calls = [c for c in calls if c.get("success") is False]

    # =============================================================
    # SECTION 4: MCP LOG ENTRIES QUERY
    # Filter MCP category logs for this specific instance
    # =============================================================
    # Recent MCP-related log entries (DB-backed) for this instance.
    # We filter in Python to avoid JSON-vs-JSONB operator pitfalls across environments.
    logs_q = db.query(LogEntry).filter(LogEntry.category == "mcp")
    if not user.is_superuser:
        logs_q = logs_q.filter(LogEntry.ecosystem_id == ecosystem_id)
    recent_logs_raw = logs_q.order_by(LogEntry.timestamp.desc()).limit(500).all()

    def _is_for_instance(le: LogEntry) -> bool:
        try:
            ctx = le.context if isinstance(le.context, dict) else {}
            if int(ctx.get("server_id") or 0) == int(instance_id):
                return True
            src = str(ctx.get("source") or "")
            if src == f"mcp.server.{instance_id}":
                return True
        except Exception:
            return False
        return False

    recent_logs = []
    for le in recent_logs_raw:
        if not _is_for_instance(le):
            continue
        recent_logs.append(
            {
                "log_id": le.log_id,
                "timestamp": le.timestamp.isoformat() if le.timestamp else None,
                "level": le.level,
                "message": le.message,
                "logger": le.logger,
                "severity": le.severity,
                "error_type": le.error_type,
                "ecosystem_id": le.ecosystem_id,
                "trace_id": le.trace_id,
                "span_id": le.span_id,
                "context": le.context,
                "has_details": bool(le.has_details),
            }
        )
        if len(recent_logs) >= 50:
            break

    # =============================================================
    # SECTION 5: RESPONSE BUILDING
    # Assemble comprehensive diagnostics payload
    # =============================================================
    return {
        "instance": MCPServerInstanceRead(
            id=instance.id,
            definition_id=instance.definition_id,
            ecosystem_id=instance.ecosystem_id,
            instance_name=instance.instance_name,
            container_name=instance.container_name,
            status=instance.status,
            connection_config=instance.connection_config or {},
            region=instance.region,
            cpu_limit=instance.cpu_limit,
            memory_limit_mb=instance.memory_limit_mb,
            enabled=instance.enabled,
            last_health_check=instance.last_health_check,
            last_error=instance.last_error,
            last_tool_sync=instance.last_tool_sync,
            created_at=instance.created_at,
            updated_at=instance.updated_at,
            definition_name=(definition.display_name if definition else None),
            discovered_tool_count=tool_count,
        ).model_dump(),
        "definition": {
            "id": int(definition.id),
            "name": definition.name,
            "display_name": definition.display_name,
            "transport_type": definition.transport_type,
            "scope": definition.scope,
            "is_internal": bool(definition.is_internal),
            "is_official": bool(definition.is_official),
        } if definition else None,
        "tools": {
            "count": tool_count,
            "sample": tool_sample,
        },
        "recent_tool_calls": {
            "count": len(calls),
            "failed_count": len(failed_calls),
            "items": calls,
        },
        "recent_logs": {
            "count": len(recent_logs),
            "items": recent_logs,
        },
    }


@router.get("/tool-calls", response_model=MCPToolCallLogListResponse)
def list_recent_mcp_tool_calls(
    limit: int = 200,
    offset: int = 0,
    success: Optional[bool] = None,
    mcp_instance_id: Optional[int] = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """
    List recent MCP tool calls for the current ecosystem (telemetry, not cost).

    This is intentionally lightweight for real-time monitoring UIs.

    LOGICAL SECTIONS (129 lines):
    1. Query Building (lines ~539-551) - Build and execute query with filters
    2. Instance/Definition Lookup (lines ~553-564) - Bulk lookup for display names
    3. Agent Lookup (lines ~566-571) - Bulk agent lookup for display
    4. Message ID Mapping (lines ~573-611) - Map tool calls to closest messages
    5. Response Building (lines ~613-654) - Build response items
    """
    # =============================================================
    # SECTION 1: QUERY BUILDING
    # Build and execute query with filters
    # =============================================================
    q = db.query(MCPToolCallLog).filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
    if success is not None:
        q = q.filter(MCPToolCallLog.success == bool(success))
    if mcp_instance_id is not None:
        q = q.filter(MCPToolCallLog.mcp_instance_id == mcp_instance_id)

    total = int(q.count())
    rows = (
        q.order_by(MCPToolCallLog.timestamp.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    # =============================================================
    # SECTION 2: INSTANCE/DEFINITION LOOKUP
    # Bulk lookup for display names
    # =============================================================
    # Bulk instance/definition lookup for display
    instance_ids = sorted({int(r.mcp_instance_id) for r in rows if r and r.mcp_instance_id is not None})
    instance_by_id: Dict[int, MCPServerInstance] = {}
    if instance_ids:
        for inst in db.query(MCPServerInstance).filter(MCPServerInstance.id.in_(instance_ids)).all():
            instance_by_id[int(inst.id)] = inst

    def_ids = sorted({int(inst.definition_id) for inst in instance_by_id.values() if inst and inst.definition_id is not None})
    def_name_by_id: Dict[int, str] = {}
    if def_ids:
        for d in db.query(MCPServerDefinition).filter(MCPServerDefinition.id.in_(def_ids)).all():
            def_name_by_id[int(d.id)] = d.display_name

    # =============================================================
    # SECTION 3: AGENT LOOKUP
    # Bulk agent lookup for display
    # =============================================================
    # Bulk agent lookup for display
    agent_ids = sorted({int(r.agent_id) for r in rows if r and r.agent_id is not None})
    agent_by_id: Dict[int, Agent] = {}
    if agent_ids:
        for a in db.query(Agent).filter(Agent.id.in_(agent_ids)).all():
            agent_by_id[int(a.id)] = a

    # =============================================================
    # SECTION 4: MESSAGE ID MAPPING
    # Map tool calls to closest messages per conversation
    # =============================================================
    # Map tool call -> closest message (by timestamp) per conversation
    message_id_by_tool_call_id: Dict[int, int] = {}
    conversation_ids = sorted({int(r.conversation_id) for r in rows if r and r.conversation_id is not None})
    if conversation_ids:
        calls_by_conversation: Dict[int, List[MCPToolCallLog]] = {}
        for r in rows:
            if r.conversation_id is None:
                continue
            calls_by_conversation.setdefault(int(r.conversation_id), []).append(r)

        for cid, calls in calls_by_conversation.items():
            # Find the latest tool-call time for bounding the message query
            latest_ts = max([c.timestamp for c in calls if c.timestamp is not None], default=None)
            if latest_ts is None:
                continue
            msgs = (
                db.query(Message.id, Message.created_at)
                .filter(
                    Message.conversation_id == cid,
                    Message.created_at.isnot(None),
                    Message.created_at <= latest_ts,
                )
                .order_by(Message.created_at.desc())
                .limit(400)
                .all()
            )
            if not msgs:
                continue
            # msgs is desc by time; for each tool call pick first message <= call timestamp
            for call in calls:
                if call.timestamp is None:
                    continue
                picked = None
                for mid, mtime in msgs:
                    if mtime is not None and mtime <= call.timestamp:
                        picked = int(mid)
                        break
                if picked is not None:
                    message_id_by_tool_call_id[int(call.id)] = picked

    # =============================================================
    # SECTION 5: RESPONSE BUILDING
    # Build response items with enriched data
    # =============================================================
    items: List[MCPToolCallLogRead] = []
    for r in rows:
        keys: List[str] = []
        try:
            if isinstance(r.arguments, dict):
                keys = sorted([str(k) for k in r.arguments.keys()])[:25]
        except Exception:
            keys = []

        inst = instance_by_id.get(int(r.mcp_instance_id)) if r.mcp_instance_id is not None else None
        definition_name = None
        if inst is not None and inst.definition_id is not None:
            definition_name = def_name_by_id.get(int(inst.definition_id))

        agent = agent_by_id.get(int(r.agent_id)) if r.agent_id is not None else None
        message_id = message_id_by_tool_call_id.get(int(r.id))

        items.append(
            MCPToolCallLogRead(
                id=int(r.id),
                timestamp=r.timestamp,
                mcp_instance_id=r.mcp_instance_id,
                instance_name=(inst.instance_name if inst is not None else None),
                definition_name=definition_name,
                tool_name=r.tool_name,
                success=bool(r.success),
                duration_ms=r.duration_ms,
                error_message=r.error_message,
                agent_id=r.agent_id,
                agent_name=(agent.name if agent is not None else None),
                agent_slug=(agent.slug if agent is not None else None),
                conversation_id=r.conversation_id,
                message_id=message_id,
                arguments_keys=keys,
            )
        )

    return MCPToolCallLogListResponse(items=items, total=total)


@router.post("/", response_model=MCPServerInstanceRead, status_code=status.HTTP_201_CREATED)
def create_mcp_server(
    server: MCPServerInstanceCreate,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """Create a new MCP server instance."""
    # Verify definition exists
    definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.id == server.definition_id
    ).first()
    
    if not definition:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server definition {server.definition_id} not found"
        )
    
    # Check if instance name is unique (REST 409 contract; service also
    # checks via upsert semantics but the explicit message helps the UI).
    existing = db.query(MCPServerInstance).filter(
        MCPServerInstance.instance_name == server.instance_name
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"MCP server instance with name '{server.instance_name}' already exists"
        )

    # Convergence: route the row write through MCPInstanceService so a
    # row created via this REST endpoint is bit-identical to one
    # written by the seeder / MCP admin tool / federation path.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import MCPInstanceService

    mcp_service = MCPInstanceService(
        db=db,
        user_id=user.id,
        caller=build_rest_caller_context(user, ecosystem_id),
    )
    result = mcp_service.upsert_by_instance_name(
        instance_name=server.instance_name,
        definition_id=server.definition_id,
        ecosystem_id=ecosystem_id,
        fields={
            "connection_config": server.connection_config,
            "secrets": server.secrets,  # Should be encrypted in production
            "region": server.region,
            "cpu_limit": server.cpu_limit,
            "memory_limit_mb": server.memory_limit_mb,
            "is_active": server.enabled,
            # health check loop overrides status; this is the initial value.
            "status": "pending",
        },
    )
    if not result.success or result.entity is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.error or "Failed to create MCP server instance",
        )
    instance = result.entity
    
    logger.info(f"Created MCP server instance: {instance.instance_name} (ID: {instance.id})")
    emit_scoped_timeline_event_sync(
        db,
        event_type="mcp_server_created",
        ecosystem_id=int(ecosystem_id or ADMIN_ECOSYSTEM_ID),
        agent_id=None,
        title=f"MCP server created: {instance.instance_name}",
        summary=f"Status: {instance.status}",
        source_type="mcp_server_instance",
        source_id=int(instance.id),
        target_scope_type="mcp_server_instance",
        target_scope_id=int(instance.id),
        metadata={
            "instance_id": int(instance.id),
            "definition_id": int(instance.definition_id),
            "definition_name": definition.display_name,
            "subscription_target_label": instance.instance_name,
            "action_url": "/mcp-registry",
            "actor_user_id": user.id,
        },
    )
    
    return MCPServerInstanceRead(
        id=instance.id,
        definition_id=instance.definition_id,
        ecosystem_id=instance.ecosystem_id,
        instance_name=instance.instance_name,
        container_name=instance.container_name,
        status=instance.status,
        connection_config=instance.connection_config or {},
        region=instance.region,
        cpu_limit=instance.cpu_limit,
        memory_limit_mb=instance.memory_limit_mb,
        enabled=instance.enabled,
        last_health_check=instance.last_health_check,
        last_error=instance.last_error,
        last_tool_sync=instance.last_tool_sync,
        created_at=instance.created_at,
        updated_at=instance.updated_at,
        definition_name=definition.display_name,
        discovered_tool_count=get_discovered_tool_count(db, instance.id)
    )


@router.get("/{instance_id}", response_model=MCPServerInstanceRead)
def get_mcp_server(
    instance_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """Get a specific MCP server instance."""
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()
    
    if not instance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server instance {instance_id} not found"
        )
    
    # Verify access (ecosystem-level, platform-wide, or shared system instances)
    if not _can_access_instance(user, ecosystem_id, instance):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this MCP server instance"
        )
    
    definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.id == instance.definition_id
    ).first()
    
    return MCPServerInstanceRead(
        id=instance.id,
        definition_id=instance.definition_id,
        ecosystem_id=instance.ecosystem_id,
        instance_name=instance.instance_name,
        container_name=instance.container_name,
        status=instance.status,
        connection_config=instance.connection_config or {},
        region=instance.region,
        cpu_limit=instance.cpu_limit,
        memory_limit_mb=instance.memory_limit_mb,
        enabled=instance.enabled,
        last_health_check=instance.last_health_check,
        last_error=instance.last_error,
        last_tool_sync=instance.last_tool_sync,
        created_at=instance.created_at,
        updated_at=instance.updated_at,
        definition_name=definition.display_name if definition else None,
        discovered_tool_count=get_discovered_tool_count(db, instance.id)
    )


@router.put("/{instance_id}", response_model=MCPServerInstanceRead)
def update_mcp_server(
    instance_id: int,
    updates: MCPServerInstanceUpdate,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """Update an MCP server instance."""
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()
    
    if not instance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server instance {instance_id} not found"
        )
    
    # Verify access
    if not _can_access_instance(user, ecosystem_id, instance):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this MCP server instance"
        )
    
    # Apply updates
    update_data = updates.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(instance, field, value)
    
    instance.updated_at = datetime.now(timezone.utc)
    
    db.commit()
    db.refresh(instance)
    
    logger.info(f"Updated MCP server instance: {instance.instance_name} (ID: {instance.id})")
    
    definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.id == instance.definition_id
    ).first()
    emit_scoped_timeline_event_sync(
        db,
        event_type="mcp_server_updated",
        ecosystem_id=int(instance.ecosystem_id or ecosystem_id or ADMIN_ECOSYSTEM_ID),
        agent_id=None,
        title=f"MCP server updated: {instance.instance_name}",
        summary=f"Status: {instance.status}",
        source_type="mcp_server_instance",
        source_id=int(instance.id),
        target_scope_type="mcp_server_instance",
        target_scope_id=int(instance.id),
        metadata={
            "instance_id": int(instance.id),
            "definition_id": int(instance.definition_id),
            "definition_name": definition.display_name if definition else None,
            "subscription_target_label": instance.instance_name,
            "action_url": "/mcp-registry",
            "actor_user_id": user.id,
            "status": instance.status,
        },
    )
    
    return MCPServerInstanceRead(
        id=instance.id,
        definition_id=instance.definition_id,
        ecosystem_id=instance.ecosystem_id,
        instance_name=instance.instance_name,
        container_name=instance.container_name,
        status=instance.status,
        connection_config=instance.connection_config or {},
        region=instance.region,
        cpu_limit=instance.cpu_limit,
        memory_limit_mb=instance.memory_limit_mb,
        enabled=instance.enabled,
        last_health_check=instance.last_health_check,
        last_error=instance.last_error,
        last_tool_sync=instance.last_tool_sync,
        created_at=instance.created_at,
        updated_at=instance.updated_at,
        definition_name=definition.display_name if definition else None,
        discovered_tool_count=get_discovered_tool_count(db, instance.id)
    )


@router.delete("/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mcp_server(
    instance_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """Delete an MCP server instance."""
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()
    
    if not instance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server instance {instance_id} not found"
        )
    
    # Verify access
    if instance.ecosystem_id and instance.ecosystem_id != ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this MCP server instance"
        )
    
    instance_name = instance.instance_name
    definition_id = instance.definition_id
    # Delete associated permissions first
    db.query(AgentMCPPermission).filter(
        AgentMCPPermission.mcp_instance_id == instance_id
    ).delete()

    db.delete(instance)
    db.commit()

    # Invalidate in-process permission cache for every agent that had a row
    # against this server (cheapest to drop all entries for the server).
    try:
        from modules.mcp.tool_execution import _evict_permission_cache
        _evict_permission_cache(server_id=instance_id)
    except Exception as e:  # pragma: no cover — defensive
        logger.debug("Permission cache eviction failed: %s", e)
    
    logger.info(f"Deleted MCP server instance: {instance.instance_name} (ID: {instance.id})")
    emit_scoped_timeline_event_sync(
        db,
        event_type="mcp_server_deleted",
        ecosystem_id=int(ecosystem_id or ADMIN_ECOSYSTEM_ID),
        agent_id=None,
        title=f"MCP server deleted: {instance_name}",
        summary="The MCP server instance was removed.",
        source_type="mcp_server_instance",
        source_id=int(instance_id),
        target_scope_type="mcp_server_instance",
        target_scope_id=int(instance_id),
        metadata={
            "instance_id": int(instance_id),
            "definition_id": int(definition_id) if definition_id is not None else None,
            "subscription_target_label": instance_name,
            "action_url": "/mcp-registry",
            "actor_user_id": user.id,
        },
    )


# ============================================================================
# Agent-MCP Server Associations
# ============================================================================

@router.get("/agent/{agent_id}/servers", response_model=List[Dict[str, Any]])
def list_agent_mcp_servers(
    agent_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """List all MCP servers associated with an agent."""
    # Verify agent exists and belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    # Get permissions
    permissions = db.query(AgentMCPPermission).filter(
        AgentMCPPermission.agent_id == agent_id
    ).all()
    
    result = []
    for perm in permissions:
        instance = db.query(MCPServerInstance).filter(
            MCPServerInstance.id == perm.mcp_instance_id
        ).first()
        
        if instance:
            result.append({
                "permission_id": perm.id,
                "mcp_instance_id": perm.mcp_instance_id,
                "instance_name": instance.instance_name,
                "status": instance.status,
                "allowed_tools": perm.allowed_tools,
                "denied_tools": perm.denied_tools,
                "permission_level": perm.permission_level,
                "rate_limit_per_minute": perm.rate_limit_per_minute,
                "enabled": perm.enabled
            })
    
    return result


@router.post("/agent/{agent_id}/servers", status_code=status.HTTP_201_CREATED)
def associate_agent_with_mcp_server(
    agent_id: int,
    association: AgentMCPServerAssociation,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """Associate an agent with an MCP server."""
    # Verify agent exists
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    # Verify MCP server exists
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == association.mcp_instance_id
    ).first()
    
    if not instance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server instance {association.mcp_instance_id} not found"
        )
    
    # Check if association already exists
    existing = db.query(AgentMCPPermission).filter(
        AgentMCPPermission.agent_id == agent_id,
        AgentMCPPermission.mcp_instance_id == association.mcp_instance_id
    ).first()
    
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Agent {agent_id} is already associated with MCP server {association.mcp_instance_id}"
        )
    
    # Create permission
    permission = AgentMCPPermission(
        agent_id=agent_id,
        mcp_instance_id=association.mcp_instance_id,
        allowed_tools=association.allowed_tools,
        denied_tools=association.denied_tools or [],
        permission_level=association.permission_level,
        rate_limit_per_minute=association.rate_limit_per_minute,
        enabled=association.enabled,
        created_by_user_id=user.id
    )

    db.add(permission)
    db.commit()

    logger.info(f"Associated agent {agent_id} with MCP server {association.mcp_instance_id}")

    # Invalidate in-process permission cache for this (agent, server) pair
    # so the new association is visible immediately on this worker.
    try:
        from modules.mcp.tool_execution import _evict_permission_cache
        _evict_permission_cache(
            agent_id=agent_id, server_id=association.mcp_instance_id
        )
    except Exception as e:  # pragma: no cover — defensive
        logger.debug("Permission cache eviction failed: %s", e)

    # Emit tools/list_changed so any live clients invalidate their cached
    # view of this agent's tool catalog. Best-effort; never blocks the
    # response if redis is down.
    try:
        from modules.mcp.notifications import notify_tools_list_changed
        notify_tools_list_changed(
            server_instance_id=association.mcp_instance_id,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            reason="agent_mcp_permission_created",
        )
    except Exception as e:
        logger.debug("Failed to emit tools/list_changed: %s", e)

    return {"message": "Agent associated with MCP server successfully", "permission_id": permission.id}


@router.delete("/agent/{agent_id}/servers/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
def disassociate_agent_from_mcp_server(
    agent_id: int,
    instance_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """Remove association between agent and MCP server."""
    # Verify agent belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    # Delete permission
    deleted = db.query(AgentMCPPermission).filter(
        AgentMCPPermission.agent_id == agent_id,
        AgentMCPPermission.mcp_instance_id == instance_id
    ).delete()

    if deleted == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No association found between agent {agent_id} and MCP server {instance_id}"
        )

    db.commit()

    # Invalidate in-process permission cache for this (agent, server) pair.
    try:
        from modules.mcp.tool_execution import _evict_permission_cache
        _evict_permission_cache(agent_id=agent_id, server_id=instance_id)
    except Exception as e:  # pragma: no cover — defensive
        logger.debug("Permission cache eviction failed: %s", e)

    # Emit tools/list_changed — the agent can no longer see this server's
    # tools so caches need invalidating.
    try:
        from modules.mcp.notifications import notify_tools_list_changed
        notify_tools_list_changed(
            server_instance_id=instance_id,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            reason="agent_mcp_permission_deleted",
        )
    except Exception as e:
        logger.debug("Failed to emit tools/list_changed: %s", e)
    
    logger.info(f"Disassociated agent {agent_id} from MCP server {instance_id}")


# ============================================================================
# MCP Server Health & Discovery
# ============================================================================

@router.post("/{instance_id}/sync", response_model=Dict[str, Any])
async def sync_mcp_server_tools(
    instance_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Trigger tool discovery for an MCP server.
    This will connect to the MCP server and discover available tools.
    """
    from modules.mcp.tool_discovery import get_tool_discovery_service
    
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()
    
    if not instance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server instance {instance_id} not found"
        )
    
    # Verify access
    if not _can_access_instance(user, ecosystem_id, instance):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this MCP server instance"
        )
    
    # Trigger tool discovery
    logger.info(f"Triggering tool discovery for MCP server {instance_id}")
    
    discovery_service = get_tool_discovery_service()
    result = await discovery_service.discover_and_sync_tools(instance_id, force_refresh=True)
    
    if not result["success"]:
        logger.error(f"Tool discovery failed for server {instance_id}: {result.get('error')}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Tool discovery failed: {result.get('error', 'Unknown error')}"
        )
    
    return {
        "success": True,
        "message": "Tool discovery completed",
        "instance_id": instance_id,
        "instance_name": instance.instance_name,
        "tools_discovered": result.get("tools_discovered", 0),
        "tools_added": result.get("tools_added", 0),
        "tools_updated": result.get("tools_updated", 0),
        "tools_removed": result.get("tools_removed", 0)
    }


@router.post("/force-discovery", response_model=Dict[str, Any])
async def force_discovery_all_servers(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Force tool discovery for all enabled MCP servers in the ecosystem.
    This triggers discovery via Celery task (non-blocking).
    """
    from modules.tasks.mcp_discovery_tasks import discover_tools_periodically
    
    # Trigger discovery asynchronously via Celery
    task = discover_tools_periodically.delay()
    
    logger.info(f"Triggered force discovery for all enabled MCP servers (task_id={task.id})")
    
    return {
        "success": True,
        "message": "Tool discovery triggered for all enabled servers",
        "task_id": task.id,
        "status": "running"
    }


@router.get("/{instance_id}/tools", response_model=List[Dict[str, Any]])
def get_mcp_server_tools(
    instance_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get all discovered tools for an MCP server.
    """
    from modules.mcp.tool_discovery import get_tool_discovery_service
    
    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()
    
    if not instance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server instance {instance_id} not found"
        )
    
    # Verify access
    if not _can_access_instance(user, ecosystem_id, instance):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this MCP server instance"
        )
    
    discovery_service = get_tool_discovery_service()
    tools = discovery_service.get_tools_for_server(instance_id)
    
    return tools


@router.get("/agent/{agent_id}/available-tools", response_model=List[Dict[str, Any]])
def get_agent_mcp_tools(
    agent_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get all MCP tools available to an agent based on associated MCP servers.
    """
    from modules.mcp.tool_discovery import get_tool_discovery_service
    from modules.models import Agent
    
    # Verify agent exists and belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    discovery_service = get_tool_discovery_service()
    tools = discovery_service.get_tools_for_agent(agent_id)
    
    return tools


# ============================================================================
# MCP Health Monitoring
# ============================================================================

class MCPHealthStatus(BaseModel):
    """Health status for an MCP server instance."""
    instance_id: int
    definition_name: str
    display_name: str
    ecosystem_id: Optional[int]
    ecosystem_name: Optional[str]
    status: str
    enabled: bool
    runtime_health: str
    tenant_readiness: str
    catalog_state: str
    last_health_check: Optional[datetime]
    last_error: Optional[str]
    last_tool_sync: Optional[datetime]
    discovered_tool_count: int
    is_platform_wide: bool  # True if ecosystem_id is None


class MCPHealthSummary(BaseModel):
    """Summary of MCP health across ecosystem or platform."""
    total_instances: int
    healthy: int
    unhealthy: int
    error: int
    disabled: int
    control_plane: Dict[str, Any] = Field(default_factory=dict)
    instances: List[MCPHealthStatus]


@router.get("/health", response_model=MCPHealthSummary)
async def get_mcp_health(
    ecosystem_id: Optional[int] = None,
    include_platform: bool = True,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get health status of MCP server instances.

    - If ecosystem_id is provided, returns health for that ecosystem's servers
    - If include_platform=True, also includes platform-wide servers (requires superuser)
    - Superusers can see all ecosystems
    - Regular users can only see their ecosystems

    LOGICAL SECTIONS (140 lines):
    1. Query Building & Permission Filtering (lines ~1197-1242) - Build query with auth
    2. Health Status Computation (lines ~1244-1298) - Determine health per instance
    3. Response Building (lines ~1300-1322) - Assemble health summary
    """
    # =============================================================
    # SECTION 1: QUERY BUILDING & PERMISSION FILTERING
    # Build query with user permission filters
    # =============================================================
    query = db.query(MCPServerInstance).join(
        MCPServerDefinition,
        MCPServerInstance.definition_id == MCPServerDefinition.id
    )
    
    # Build ecosystem filter based on user permissions
    if user.is_superuser:
        # Superusers can filter by ecosystem or see all
        if ecosystem_id is not None:
            if include_platform:
                query = query.filter(
                    (MCPServerInstance.ecosystem_id == ecosystem_id) |
                    (MCPServerInstance.ecosystem_id.is_(None))
                )
            else:
                query = query.filter(MCPServerInstance.ecosystem_id == ecosystem_id)
        # If no ecosystem_id, superuser sees all
    else:
        # Regular users see their ecosystems only
        from modules.models import UserEcosystemMembership
        user_ecosystems = db.query(UserEcosystemMembership.ecosystem_id).filter(
            UserEcosystemMembership.user_id == user.id
        ).all()
        user_ecosystem_ids = [e[0] for e in user_ecosystems]
        
        if not user_ecosystem_ids:
            return MCPHealthSummary(
                total_instances=0,
                healthy=0,
                unhealthy=0,
                error=0,
                disabled=0,
                instances=[]
            )
        
        if ecosystem_id is not None:
            if ecosystem_id not in user_ecosystem_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied to this ecosystem"
                )
            query = query.filter(MCPServerInstance.ecosystem_id == ecosystem_id)
        else:
            query = query.filter(MCPServerInstance.ecosystem_id.in_(user_ecosystem_ids))

    instances = _select_visible_instances(query.all(), ecosystem_id)

    # =============================================================
    # SECTION 2: HEALTH STATUS COMPUTATION
    # Determine health status for each instance
    # =============================================================
    # Build health summary
    health_instances = []
    healthy = 0
    unhealthy = 0
    error = 0
    disabled = 0
    
    for instance in instances:
        definition = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.id == instance.definition_id
        ).first()
        
        # Get ecosystem name if applicable
        ecosystem_name = None
        if instance.ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(
                Ecosystem.id == instance.ecosystem_id
            ).first()
            if ecosystem:
                ecosystem_name = ecosystem.name
        
        # Get discovered tool count
        from modules.models import MCPDiscoveredTool
        tool_count = db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance_id == instance.id,
            MCPDiscoveredTool.enabled == True
        ).count()
        
        state = evaluate_mcp_state(
            db,
            instance,
            definition=definition,
            ecosystem_id=ecosystem_id,
            tool_count=tool_count,
        )
        health_status = state.overall_state.value
        if state.ready:
            healthy += 1
        elif health_status == "disabled":
            disabled += 1
        elif health_status == "degraded":
            error += 1
        else:
            unhealthy += 1
        
        health_instances.append(MCPHealthStatus(
            instance_id=instance.id,
            definition_name=definition.name if definition else "unknown",
            display_name=definition.display_name if definition else "Unknown",
            ecosystem_id=instance.ecosystem_id,
            ecosystem_name=ecosystem_name,
            status=health_status,
            enabled=instance.enabled,
            runtime_health=state.runtime_health.value,
            tenant_readiness=state.tenant_readiness.value,
            catalog_state=state.catalog_state.value,
            last_health_check=instance.last_health_check,
            last_error=instance.last_error,
            last_tool_sync=instance.last_tool_sync,
            discovered_tool_count=tool_count,
            is_platform_wide=instance.ecosystem_id is None
        ))

    # =============================================================
    # SECTION 3: RESPONSE BUILDING
    # Assemble health summary with counts and instances
    # =============================================================
    control_plane: Dict[str, Any] = {}
    try:
        from modules.mcp.background_sync import get_background_sync

        control_plane = get_background_sync().snapshot()
    except Exception:
        control_plane = {}

    return MCPHealthSummary(
        total_instances=len(instances),
        healthy=healthy,
        unhealthy=unhealthy,
        error=error,
        disabled=disabled,
        control_plane=control_plane,
        instances=health_instances
    )


@router.get("/health/errors", response_model=List[Dict[str, Any]])
async def get_mcp_errors(
    ecosystem_id: Optional[int] = None,
    limit: int = 50,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get recent MCP-related errors from logs.
    
    - Filters by ecosystem_id if provided
    - Superusers can see all errors
    - Regular users see only their ecosystem's errors
    """
    from modules.models import LogEntry
    
    query = db.query(LogEntry).filter(
        LogEntry.level.in_([40, 50]),  # ERROR=40, CRITICAL=50 (LogEntry.level is integer)
        LogEntry.source.like("%mcp%")
    )
    
    # Apply ecosystem filtering
    if user.is_superuser:
        if ecosystem_id is not None:
            query = query.filter(
                (LogEntry.ecosystem_id == ecosystem_id) |
                (LogEntry.ecosystem_id.is_(None))
            )
    else:
        from modules.models import UserEcosystemMembership
        user_ecosystems = db.query(UserEcosystemMembership.ecosystem_id).filter(
            UserEcosystemMembership.user_id == user.id
        ).all()
        user_ecosystem_ids = [e[0] for e in user_ecosystems]
        
        if ecosystem_id is not None:
            if ecosystem_id not in user_ecosystem_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied to this ecosystem"
                )
            query = query.filter(LogEntry.ecosystem_id == ecosystem_id)
        else:
            query = query.filter(
                LogEntry.ecosystem_id.in_(user_ecosystem_ids)
            )
    
    logs = query.order_by(LogEntry.timestamp.desc()).limit(limit).all()
    
    return [
        {
            "id": log.log_id,
            "timestamp": log.timestamp.isoformat() if log.timestamp else None,
            "level": log.level,
            "source": log.source,
            "message": log.message,
            "ecosystem_id": log.ecosystem_id,
        }
        for log in logs
    ]


# ============================================================================
# System Validation Endpoints
# ============================================================================

class MCPValidationResult(BaseModel):
    """MCP system validation result."""
    success: bool
    total_servers: int
    total_tools: int
    healthy_count: int
    critical_failure_count: int
    important_failure_count: int
    optional_failure_count: int
    summary: str
    critical_failures: List[Dict[str, Any]] = []
    important_failures: List[Dict[str, Any]] = []
    healthy_servers: List[Dict[str, Any]] = []


@router.get("/validate", response_model=MCPValidationResult)
async def validate_mcp_system(
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Validate MCP system health and tool discovery.
    
    This endpoint checks:
    - All MCP servers are reachable
    - Tools have been properly discovered
    - Critical servers are functional
    
    Returns a detailed validation report.
    """
    try:
        from modules.mcp.validation import validate_mcp_servers_sync
        
        results = validate_mcp_servers_sync(db, ecosystem_id)
        
        return MCPValidationResult(
            success=results['success'],
            total_servers=results['total_servers'],
            total_tools=results['total_tools'],
            healthy_count=len(results['healthy_servers']),
            critical_failure_count=len(results['critical_failures']),
            important_failure_count=len(results['important_failures']),
            optional_failure_count=len(results['optional_failures']),
            summary=results['summary'],
            critical_failures=[
                {
                    'server_id': h.server_id,
                    'server_name': h.server_name,
                    'instance_name': h.instance_name,
                    'url': h.url,
                    'reachable': h.reachable,
                    'tools_discovered': h.tools_discovered,
                    'error': h.error
                }
                for h in results['critical_failures']
            ],
            important_failures=[
                {
                    'server_id': h.server_id,
                    'server_name': h.server_name,
                    'instance_name': h.instance_name,
                    'url': h.url,
                    'reachable': h.reachable,
                    'tools_discovered': h.tools_discovered,
                    'error': h.error
                }
                for h in results['important_failures']
            ],
            healthy_servers=[
                {
                    'server_id': h.server_id,
                    'server_name': h.server_name,
                    'instance_name': h.instance_name,
                    'tools_discovered': h.tools_discovered,
                    'response_time_ms': h.response_time_ms
                }
                for h in results['healthy_servers']
            ]
        )
    except Exception as e:
        logger.error(f"MCP validation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="MCP validation failed"
        )


@router.post("/retry-discovery/{server_id}")
async def retry_tool_discovery(
    server_id: int,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Retry tool discovery for a specific MCP server.
    
    Use this when a server was temporarily unavailable during seeding
    and now needs its tools discovered.
    """
    # Check server exists
    server = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == server_id
    ).first()
    
    if not server:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server {server_id} not found"
        )
    
    # Check access (must be superuser or have access to ecosystem)
    if not user.is_superuser and server.ecosystem_id is not None:
        from modules.models import UserEcosystemMembership
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == server.ecosystem_id
        ).first()
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied to this MCP server"
            )
    
    try:
        from modules.mcp.tool_discovery import get_tool_discovery_service
        import asyncio
        
        discovery_service = get_tool_discovery_service()
        result = await discovery_service.discover_and_sync_tools(server_id, force_refresh=True)
        
        return {
            "success": result.get("success", False),
            "server_id": server_id,
            "tools_discovered": result.get("tools_discovered", 0),
            "tools_added": result.get("tools_added", 0),
            "tools_updated": result.get("tools_updated", 0),
            "tools_removed": result.get("tools_removed", 0),
            "error": result.get("error")
        }
    except Exception as e:
        logger.error(f"Tool discovery retry failed for server {server_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Tool discovery failed"
        )


@router.post("/retry-discovery-all")
async def retry_all_tool_discovery(
    ecosystem_id: Optional[int] = None,
    only_empty: bool = True,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Retry tool discovery for all MCP servers.
    
    Args:
        ecosystem_id: Only retry servers for this ecosystem (None = all)
        only_empty: Only retry servers with 0 tools discovered (default True)
    """
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can retry all tool discovery"
        )
    
    try:
        from modules.mcp.tool_discovery import get_tool_discovery_service
        from modules.models import MCPDiscoveredTool, MCPServerDefinition
        
        discovery_service = get_tool_discovery_service()
        
        # Get servers
        query = db.query(MCPServerInstance).filter(MCPServerInstance.enabled == True)
        if ecosystem_id is not None:
            query = query.filter(
                (MCPServerInstance.ecosystem_id == ecosystem_id) |
                (MCPServerInstance.ecosystem_id == None)
            )
        
        servers = _select_visible_instances(query.all(), ecosystem_id)
        
        results = {
            "servers_processed": 0,
            "servers_succeeded": 0,
            "servers_failed": 0,
            "total_tools_discovered": 0,
            "details": []
        }
        
        for server in servers:
            # Get definition name
            definition = db.query(MCPServerDefinition).filter(
                MCPServerDefinition.id == server.definition_id
            ).first()
            server_name = definition.name if definition else "unknown"
            
            # Check current tool count
            current_tools = db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == server.id
            ).count()
            
            # Skip if has tools and only_empty
            if current_tools > 0 and only_empty:
                continue
            
            results["servers_processed"] += 1
            
            try:
                result = await discovery_service.discover_and_sync_tools(server.id, force_refresh=True)
                
                if result.get("success"):
                    tools = result.get("tools_discovered", 0)
                    results["servers_succeeded"] += 1
                    results["total_tools_discovered"] += tools
                    results["details"].append({
                        "server_id": server.id,
                        "server_name": server_name,
                        "success": True,
                        "tools_discovered": tools
                    })
                else:
                    results["servers_failed"] += 1
                    results["details"].append({
                        "server_id": server.id,
                        "server_name": server_name,
                        "success": False,
                        "error": result.get("error")
                    })
            except Exception as e:
                results["servers_failed"] += 1
                results["details"].append({
                    "server_id": server.id,
                    "server_name": server_name,
                    "success": False,
                    "error": str(e)
                })
        
        return results
        
    except Exception as e:
        logger.error(f"Bulk tool discovery retry failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Bulk tool discovery failed"
        )


# =============================================================================
# MCP Resources Endpoints
# =============================================================================

@router.get("/{instance_id}/resources", response_model=List[Dict[str, Any]])
async def list_server_resources(
    instance_id: int,
    enabled_only: bool = True,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    List all discovered resources for an MCP server instance.

    Args:
        instance_id: ID of the MCP server instance
        enabled_only: Only return enabled resources (default True)
    """
    # Verify server exists and user has access
    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    # Check access
    if server.ecosystem_id is not None and server.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied to this server")

    from modules.mcp.resource_discovery import get_resource_discovery_service
    from modules.models import MCPDiscoveredResource

    service = get_resource_discovery_service()
    resources = service.get_resources_for_server(instance_id, db, enabled_only)

    return [
        {
            "id": r.id,
            "uri": r.uri,
            "name": r.name,
            "description": r.description,
            "mime_type": r.mime_type,
            "size_bytes": r.size_bytes,
            "is_template": r.is_template,
            "enabled": r.enabled,
            "first_discovered": r.first_discovered.isoformat() if r.first_discovered else None,
            "last_discovered": r.last_discovered.isoformat() if r.last_discovered else None,
            "last_fetched": r.last_fetched.isoformat() if r.last_fetched else None
        }
        for r in resources
    ]


@router.post("/{instance_id}/resources/sync", response_model=Dict[str, Any])
async def sync_server_resources(
    instance_id: int,
    force_refresh: bool = False,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Trigger resource discovery and sync for an MCP server.

    Args:
        instance_id: ID of the MCP server instance
        force_refresh: Force re-discovery even if recently synced
    """
    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if server.ecosystem_id is not None and server.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied to this server")

    from modules.mcp.resource_discovery import get_resource_discovery_service

    service = get_resource_discovery_service()
    result = await service.discover_and_sync_resources(instance_id, force_refresh)

    return result


@router.get("/{instance_id}/resources/{resource_id}/read", response_model=Dict[str, Any])
async def read_resource(
    instance_id: int,
    resource_id: int,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Read the contents of a specific resource.

    Args:
        instance_id: ID of the MCP server instance
        resource_id: ID of the discovered resource
    """
    from modules.models import MCPDiscoveredResource

    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if server.ecosystem_id is not None and server.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied to this server")

    resource = db.query(MCPDiscoveredResource).filter(
        MCPDiscoveredResource.id == resource_id,
        MCPDiscoveredResource.server_instance_id == instance_id
    ).first()
    if not resource:
        raise HTTPException(status_code=404, detail="Resource not found")

    from modules.mcp.client_manager import get_mcp_client_manager

    client_manager = get_mcp_client_manager()
    result = await client_manager.read_resource(instance_id, resource.uri)

    # Update last_fetched timestamp
    if result.get("success") is not False:
        resource.last_fetched = datetime.now(timezone.utc)
        db.commit()

    return result


# =============================================================================
# MCP Prompts Endpoints
# =============================================================================

@router.get("/{instance_id}/prompts", response_model=List[Dict[str, Any]])
async def list_server_prompts(
    instance_id: int,
    enabled_only: bool = True,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    List all discovered prompts for an MCP server instance.

    Args:
        instance_id: ID of the MCP server instance
        enabled_only: Only return enabled prompts (default True)
    """
    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if server.ecosystem_id is not None and server.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied to this server")

    from modules.mcp.resource_discovery import get_resource_discovery_service

    service = get_resource_discovery_service()
    prompts = service.get_prompts_for_server(instance_id, db, enabled_only)

    return [
        {
            "id": p.id,
            "name": p.prompt_name,
            "description": p.description,
            "arguments": p.arguments,
            "enabled": p.enabled,
            "first_discovered": p.first_discovered.isoformat() if p.first_discovered else None,
            "last_discovered": p.last_discovered.isoformat() if p.last_discovered else None
        }
        for p in prompts
    ]


@router.post("/{instance_id}/prompts/sync", response_model=Dict[str, Any])
async def sync_server_prompts(
    instance_id: int,
    force_refresh: bool = False,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Trigger prompt discovery and sync for an MCP server.

    Args:
        instance_id: ID of the MCP server instance
        force_refresh: Force re-discovery even if recently synced
    """
    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if server.ecosystem_id is not None and server.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied to this server")

    from modules.mcp.resource_discovery import get_resource_discovery_service

    service = get_resource_discovery_service()
    result = await service.discover_and_sync_prompts(instance_id, force_refresh)

    return result


@router.post("/{instance_id}/prompts/{prompt_id}/get", response_model=Dict[str, Any])
async def get_prompt(
    instance_id: int,
    prompt_id: int,
    arguments: Optional[Dict[str, str]] = None,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Get the messages from a specific prompt with optional arguments.

    Args:
        instance_id: ID of the MCP server instance
        prompt_id: ID of the discovered prompt
        arguments: Optional arguments to pass to the prompt
    """
    from modules.models import MCPDiscoveredPrompt

    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if server.ecosystem_id is not None and server.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied to this server")

    prompt = db.query(MCPDiscoveredPrompt).filter(
        MCPDiscoveredPrompt.id == prompt_id,
        MCPDiscoveredPrompt.server_instance_id == instance_id
    ).first()
    if not prompt:
        raise HTTPException(status_code=404, detail="Prompt not found")

    from modules.mcp.client_manager import get_mcp_client_manager

    client_manager = get_mcp_client_manager()
    result = await client_manager.get_prompt(instance_id, prompt.prompt_name, arguments)

    return result


@router.post("/{instance_id}/full-sync", response_model=Dict[str, Any])
async def full_sync_server(
    instance_id: int,
    force_refresh: bool = False,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Perform full discovery sync for an MCP server (tools, resources, and prompts).

    Args:
        instance_id: ID of the MCP server instance
        force_refresh: Force re-discovery even if recently synced
    """
    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if server.ecosystem_id is not None and server.ecosystem_id != ecosystem_id:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Access denied to this server")

    from modules.mcp.tool_discovery import get_tool_discovery_service
    from modules.mcp.resource_discovery import get_resource_discovery_service

    tool_service = get_tool_discovery_service()
    resource_service = get_resource_discovery_service()

    # Discover all in parallel
    import asyncio
    tools_result, resources_result, prompts_result = await asyncio.gather(
        tool_service.discover_and_sync_tools(instance_id, force_refresh),
        resource_service.discover_and_sync_resources(instance_id, force_refresh),
        resource_service.discover_and_sync_prompts(instance_id, force_refresh),
        return_exceptions=True
    )

    return {
        "success": True,
        "tools": tools_result if not isinstance(tools_result, Exception) else {"success": False, "error": str(tools_result)},
        "resources": resources_result if not isinstance(resources_result, Exception) else {"success": False, "error": str(resources_result)},
        "prompts": prompts_result if not isinstance(prompts_result, Exception) else {"success": False, "error": str(prompts_result)}
    }


# =============================================================================
# MCP Monitoring & Alerting
# =============================================================================

class MCPMonitoringDashboard(BaseModel):
    """Dashboard metrics for MCP monitoring."""
    summary: Dict[str, Any]
    alerts: Dict[str, Any]
    servers: List[Dict[str, Any]]


class MCPAlertRead(BaseModel):
    """MCP alert response model."""
    alert_type: str
    severity: str
    server_id: int
    server_name: str
    message: str
    details: Dict[str, Any]
    created_at: datetime
    resolved_at: Optional[datetime]


@router.get("/monitoring/dashboard", response_model=MCPMonitoringDashboard)
async def get_monitoring_dashboard(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get comprehensive MCP monitoring dashboard metrics.

    Returns:
        - Summary of total/healthy/unhealthy servers
        - Active and recent alerts
        - Per-server metrics (latency, success rate, tool count)
    """
    from modules.mcp.monitoring import get_mcp_monitoring_service

    monitoring = get_mcp_monitoring_service()
    dashboard_data = monitoring.get_dashboard_metrics()

    # Filter servers based on ecosystem access
    if not user.is_superuser:
        # For non-superusers, only show servers in their ecosystem or platform-wide
        filtered_servers = []
        for server in dashboard_data.get("servers", []):
            server_instance = db.query(MCPServerInstance).filter(
                MCPServerInstance.id == server.get("server_id")
            ).first()
            if server_instance and _can_access_instance(user, ecosystem_id, server_instance):
                filtered_servers.append(server)
        dashboard_data["servers"] = filtered_servers

        # Update summary counts
        total = len(filtered_servers)
        healthy = sum(1 for s in filtered_servers if s.get("is_healthy"))
        dashboard_data["summary"]["total_servers"] = total
        dashboard_data["summary"]["healthy_servers"] = healthy
        dashboard_data["summary"]["unhealthy_servers"] = total - healthy
        dashboard_data["summary"]["health_percentage"] = round((healthy / total * 100) if total > 0 else 100, 1)

    return MCPMonitoringDashboard(
        summary=dashboard_data.get("summary", {}),
        alerts=dashboard_data.get("alerts", {}),
        servers=dashboard_data.get("servers", [])
    )


@router.get("/monitoring/alerts", response_model=List[MCPAlertRead])
async def get_monitoring_alerts(
    include_resolved: bool = False,
    severity: Optional[str] = None,
    limit: int = 100,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get MCP alerts with optional filtering.

    Args:
        include_resolved: Include resolved alerts (default False)
        severity: Filter by severity (info, warning, error, critical)
        limit: Maximum number of alerts to return
    """
    from modules.mcp.monitoring import get_mcp_monitoring_service, AlertSeverity

    monitoring = get_mcp_monitoring_service()

    # Parse severity if provided
    severity_filter = None
    if severity:
        try:
            severity_filter = AlertSeverity(severity.lower())
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid severity. Valid values: info, warning, error, critical"
            )

    alerts = monitoring.get_alerts(
        include_resolved=include_resolved,
        severity=severity_filter,
        limit=limit
    )

    # Filter alerts based on ecosystem access
    result = []
    for alert in alerts:
        server = db.query(MCPServerInstance).filter(
            MCPServerInstance.id == alert.server_id
        ).first()
        if server and _can_access_instance(user, ecosystem_id, server):
            result.append(MCPAlertRead(
                alert_type=alert.alert_type.value,
                severity=alert.severity.value,
                server_id=alert.server_id,
                server_name=alert.server_name,
                message=alert.message,
                details=alert.details,
                created_at=alert.created_at,
                resolved_at=alert.resolved_at
            ))

    return result


@router.post("/monitoring/health-check", response_model=Dict[str, Any])
async def trigger_health_check_all(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Trigger health checks for all enabled MCP servers.

    For non-superusers, only checks servers in their ecosystem.
    Returns summary of health check results.
    """
    from modules.mcp.monitoring import get_mcp_monitoring_service

    monitoring = get_mcp_monitoring_service()

    # Superusers can check all, others check their ecosystem
    eco_filter = None if user.is_superuser else ecosystem_id

    results = await monitoring.check_all_servers(ecosystem_id=eco_filter)

    return results


@router.post("/monitoring/{instance_id}/health-check", response_model=Dict[str, Any])
async def trigger_health_check_server(
    instance_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Trigger a health check for a specific MCP server.

    Returns detailed metrics for the server.
    """
    from modules.mcp.monitoring import get_mcp_monitoring_service

    # Verify server exists and user has access
    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if not _can_access_instance(user, ecosystem_id, server):
        raise HTTPException(status_code=403, detail="Access denied to this server")

    monitoring = get_mcp_monitoring_service()
    metrics = await monitoring.check_server(instance_id)

    return {
        "server_id": metrics.server_id,
        "server_name": metrics.server_name,
        "instance_name": metrics.instance_name,
        "is_healthy": metrics.is_healthy,
        "last_check_time": metrics.last_check_time.isoformat() if metrics.last_check_time else None,
        "last_check_latency_ms": metrics.last_check_latency_ms,
        "last_error": metrics.last_error,
        "success_rate": round(metrics.success_rate, 1),
        "avg_latency_ms": round(metrics.avg_latency_ms, 1),
        "max_latency_ms": metrics.max_latency_ms,
        "min_latency_ms": metrics.min_latency_ms,
        "checks_total": metrics.checks_total,
        "checks_successful": metrics.checks_successful,
        "checks_failed": metrics.checks_failed,
        "tools_discovered": metrics.tools_discovered,
        "active_alerts": len([a for a in metrics.active_alerts if a.resolved_at is None])
    }


# =============================================================================
# MCP Secrets Rotation
# =============================================================================

class RotationConfigUpdate(BaseModel):
    """Request model for updating rotation configuration."""
    policy: str = Field(..., pattern="^(manual|monthly|quarterly|annual|custom)$")
    custom_days: Optional[int] = Field(None, gt=0, le=365)
    grace_period_days: int = Field(7, ge=0, le=30)
    alert_days_before: int = Field(7, ge=1, le=30)
    auto_rotate: bool = False
    require_approval: bool = True


class RotateSecretRequest(BaseModel):
    """Request model for rotating a secret."""
    secret_name: str = Field(..., min_length=1, max_length=100)
    new_secret: Optional[str] = Field(None, min_length=1, max_length=500)
    skip_validation: bool = False


class RotationRecordRead(BaseModel):
    """Response model for rotation records."""
    server_id: int
    server_name: str
    secret_name: str
    status: str
    rotated_at: datetime
    rotated_by: Optional[str]
    grace_period_ends: Optional[datetime]
    error: Optional[str]


@router.get("/{instance_id}/secrets/rotation-config", response_model=Dict[str, Any])
async def get_rotation_config(
    instance_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get the secret rotation configuration for an MCP server.

    Includes:
    - Rotation policy (manual, monthly, quarterly, annual, custom)
    - Grace period settings
    - Alert settings
    - Next scheduled rotation date
    """
    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if not _can_access_instance(user, ecosystem_id, server):
        raise HTTPException(status_code=403, detail="Access denied to this server")

    from modules.mcp.secrets_rotation import get_secrets_rotation_service

    service = get_secrets_rotation_service()
    config = service.get_rotation_config(instance_id)
    rotation_status = service.check_rotation_needed(instance_id)
    next_rotation = service.get_next_rotation_date(instance_id)

    return {
        "server_id": instance_id,
        "policy": config.policy.value,
        "custom_days": config.custom_days,
        "rotation_interval_days": config.rotation_interval_days,
        "grace_period_days": config.grace_period_days,
        "alert_days_before": config.alert_days_before,
        "auto_rotate": config.auto_rotate,
        "require_approval": config.require_approval,
        "next_rotation_date": next_rotation.isoformat() if next_rotation else None,
        "rotation_status": rotation_status
    }


@router.put("/{instance_id}/secrets/rotation-config", response_model=Dict[str, Any])
async def update_rotation_config(
    instance_id: int,
    config_update: RotationConfigUpdate,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Update the secret rotation configuration for an MCP server.

    Requires superuser or admin permission.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can modify rotation config")

    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    from modules.mcp.secrets_rotation import (
        get_secrets_rotation_service,
        RotationConfig,
        RotationPolicy
    )

    service = get_secrets_rotation_service()

    try:
        policy = RotationPolicy(config_update.policy)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid policy: {config_update.policy}")

    if policy == RotationPolicy.CUSTOM and not config_update.custom_days:
        raise HTTPException(status_code=400, detail="custom_days required for custom policy")

    new_config = RotationConfig(
        policy=policy,
        custom_days=config_update.custom_days,
        grace_period_days=config_update.grace_period_days,
        alert_days_before=config_update.alert_days_before,
        auto_rotate=config_update.auto_rotate,
        require_approval=config_update.require_approval
    )

    service.set_rotation_config(instance_id, new_config)

    logger.info(f"Updated rotation config for server {instance_id} by user {user.id}")

    return {
        "success": True,
        "server_id": instance_id,
        "policy": new_config.policy.value,
        "rotation_interval_days": new_config.rotation_interval_days
    }


@router.post("/{instance_id}/secrets/rotate", response_model=RotationRecordRead)
async def rotate_secret(
    instance_id: int,
    request: RotateSecretRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Rotate a specific secret for an MCP server.

    This will:
    1. Generate a new secret (or use the provided one)
    2. Update the server's secrets
    3. Validate the new secret works
    4. Keep the old secret during the grace period

    Requires superuser permission.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can rotate secrets")

    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    from modules.mcp.secrets_rotation import get_secrets_rotation_service

    service = get_secrets_rotation_service()

    record = await service.rotate_secret(
        server_id=instance_id,
        secret_name=request.secret_name,
        new_secret=request.new_secret,
        rotated_by=str(user.id),
        skip_validation=request.skip_validation
    )

    if record.status.value in ("failed", "rolled_back"):
        raise HTTPException(
            status_code=500,
            detail=f"Rotation failed: {record.error}"
        )

    return RotationRecordRead(
        server_id=record.server_id,
        server_name=record.server_name,
        secret_name=record.secret_name,
        status=record.status.value,
        rotated_at=record.rotated_at,
        rotated_by=record.rotated_by,
        grace_period_ends=record.grace_period_ends,
        error=record.error
    )


@router.get("/{instance_id}/secrets/rotation-history", response_model=List[RotationRecordRead])
async def get_rotation_history(
    instance_id: int,
    limit: int = Query(50, ge=1, le=200),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get the rotation history for an MCP server.

    Returns a list of all rotation records for this server.
    """
    server = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="MCP server instance not found")

    if not _can_access_instance(user, ecosystem_id, server):
        raise HTTPException(status_code=403, detail="Access denied to this server")

    from modules.mcp.secrets_rotation import get_secrets_rotation_service

    service = get_secrets_rotation_service()
    records = service.get_rotation_history(server_id=instance_id, limit=limit)

    return [
        RotationRecordRead(
            server_id=r.server_id,
            server_name=r.server_name,
            secret_name=r.secret_name,
            status=r.status.value,
            rotated_at=r.rotated_at,
            rotated_by=r.rotated_by,
            grace_period_ends=r.grace_period_ends,
            error=r.error
        )
        for r in records
    ]


@router.get("/secrets/rotation-needed", response_model=List[Dict[str, Any]])
async def get_servers_needing_rotation(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get all servers that need rotation or have upcoming rotation warnings.

    Returns servers with alert_level of 'warning' or 'urgent'.
    """
    from modules.mcp.secrets_rotation import get_secrets_rotation_service

    service = get_secrets_rotation_service()
    servers = service.get_servers_needing_rotation()

    # Filter based on user access
    result = []
    for server_info in servers:
        server = db.query(MCPServerInstance).filter(
            MCPServerInstance.id == server_info["server_id"]
        ).first()
        if server and _can_access_instance(user, ecosystem_id, server):
            result.append(server_info)

    return result


@router.post("/secrets/cleanup-expired", response_model=Dict[str, Any])
async def cleanup_expired_secrets(
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Clean up expired old secrets that have passed their grace period.

    This removes the backup copies of rotated secrets once the grace period ends.
    Requires superuser permission.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can cleanup secrets")

    from modules.mcp.secrets_rotation import get_secrets_rotation_service

    service = get_secrets_rotation_service()
    result = service.cleanup_expired_old_secrets()

    return result
