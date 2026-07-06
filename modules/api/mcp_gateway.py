"""
Canonical frontend-facing MCP gateway routes.

These endpoints provide a stable `/api/mcp/{server_name}/...` contract for MCP-UI
hooks and abstract instance-id lookups away from the frontend.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Dict, Optional, Set, Tuple

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db_session
from modules.mcp.client_manager import get_mcp_client_manager
from modules.mcp.server_resolution import resolve_mcp_server_instance
from modules.models import MCPDiscoveredTool, MCPServerInstance, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mcp", tags=["mcp"])


class MCPInitializeRequest(BaseModel):
    protocolVersion: str = "2025-11-25"
    clientInfo: Dict[str, Any] = Field(default_factory=dict)


class MCPToolCallRequest(BaseModel):
    arguments: Dict[str, Any] = Field(default_factory=dict)
    async_mode: bool = False


class MCPResourceSubscriptionRequest(BaseModel):
    uri: str


_sessions: Dict[str, Dict[str, Any]] = {}
_tasks: Dict[str, Dict[str, Any]] = {}
_session_subscriptions: Dict[str, Set[Tuple[str, str]]] = {}
_registry_lock = Lock()


def _is_explicit_failure(result: Any) -> bool:
    """Only treat explicit success=false as an MCP task failure."""
    return isinstance(result, dict) and result.get("success") is False


def _session_id_or_401(session_id: Optional[str]) -> str:
    if not session_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing MCP session")
    with _registry_lock:
        if session_id not in _sessions:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid MCP session")
    return session_id


def _resolve_server_instance(
    db: Session,
    ecosystem_id: int,
    user: User,
    server_name: str,
) -> MCPServerInstance:
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    try:
        return resolve_mcp_server_instance(
            db,
            server_name=server_name,
            ecosystem_id=ecosystem_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="MCP server not found") from exc


@router.post("/{server_name}/initialize")
async def initialize_mcp_session(
    server_name: str,
    payload: MCPInitializeRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    _ = payload
    instance = _resolve_server_instance(db, ecosystem_id, user, server_name)
    session_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    with _registry_lock:
        _sessions[session_id] = {
            "server_name": server_name,
            "instance_id": int(instance.id),
            "ecosystem_id": int(ecosystem_id),
            "user_id": int(user.id),
            "created_at": now,
        }
        _session_subscriptions[session_id] = set()
    return {
        "sessionId": session_id,
        "protocolVersion": "2025-11-25",
        "serverInfo": {
            "name": server_name,
            "instanceId": int(instance.id),
        },
        "capabilities": {
            "tools": {"listChanged": True},
            "resources": {"subscribe": True},
            "tasks": {"supported": True},
        },
    }


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
async def terminate_mcp_session(
    mcp_session_id: Optional[str] = Header(None, alias="MCP-Session-Id"),
):
    session_id = _session_id_or_401(mcp_session_id)
    with _registry_lock:
        _sessions.pop(session_id, None)
        _session_subscriptions.pop(session_id, None)
    return None


@router.get("/{server_name}/tools/list")
async def list_mcp_tools(
    server_name: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    instance = _resolve_server_instance(db, ecosystem_id, user, server_name)
    tools = (
        db.query(MCPDiscoveredTool)
        .filter(MCPDiscoveredTool.server_instance_id == instance.id)
        .filter(MCPDiscoveredTool.enabled == True)  # noqa: E712
        .order_by(MCPDiscoveredTool.tool_name.asc())
        .all()
    )
    return {
        "tools": [
            {
                "name": tool.tool_name,
                "description": tool.description,
                "inputSchema": tool.input_schema or {"type": "object", "properties": {}},
                "outputSchema": tool.output_schema,
            }
            for tool in tools
        ]
    }


@router.post("/{server_name}/tools/call/{tool_name}")
async def call_mcp_tool(
    server_name: str,
    tool_name: str,
    payload: MCPToolCallRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    instance = _resolve_server_instance(db, ecosystem_id, user, server_name)
    task_id = str(uuid.uuid4())
    manager = get_mcp_client_manager()
    result = await manager.call_tool(
        int(instance.id),
        tool_name,
        payload.arguments or {},
        ecosystem_id=ecosystem_id,
        user_id=user.id,
        user_initiated=True,
    )
    failed = _is_explicit_failure(result)
    task_record = {
        "taskId": task_id,
        "status": "failed" if failed else "completed",
        "progress": 1.0,
        "message": "Tool execution failed" if failed else "Tool execution completed",
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "result": None if failed else result,
        "error": {"message": result.get("error", "Tool execution failed")} if failed else None,
    }
    with _registry_lock:
        _tasks[task_id] = task_record
    return task_record


@router.get("/{server_name}/tasks/get/{task_id}")
async def get_mcp_task(
    server_name: str,
    task_id: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    _resolve_server_instance(db, ecosystem_id, user, server_name)
    with _registry_lock:
        task = _tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


@router.get("/{server_name}/tasks/result/{task_id}")
async def get_mcp_task_result(
    server_name: str,
    task_id: str,
    block: bool = Query(False),
    timeout: int = Query(30, ge=1, le=300),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    _ = block
    _ = timeout
    _resolve_server_instance(db, ecosystem_id, user, server_name)
    with _registry_lock:
        task = _tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if task.get("status") not in {"completed", "failed", "cancelled"}:
        raise HTTPException(status_code=status.HTTP_408_REQUEST_TIMEOUT, detail="Task still running")
    return task.get("result") or {"error": task.get("error")}


@router.post("/{server_name}/tasks/cancel/{task_id}")
async def cancel_mcp_task(
    server_name: str,
    task_id: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    _resolve_server_instance(db, ecosystem_id, user, server_name)
    with _registry_lock:
        task = _tasks.get(task_id)
        if not task:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
        if task.get("status") not in {"completed", "failed", "cancelled"}:
            task["status"] = "cancelled"
            task["updatedAt"] = datetime.now(timezone.utc).isoformat()
    return {"cancelled": True}


@router.get("/{server_name}/resources/list")
async def list_resources(
    server_name: str,
    mcp_session_id: Optional[str] = Header(None, alias="MCP-Session-Id"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """
    List UI resources exposed by an MCP server.

    Per MCP 2025-11-25, resources/list returns the set of resource URIs
    the server publishes. UI resources use the ui:// scheme per SEP-1865.

    The MCP-Session-Id header is accepted but not currently required —
    the gateway has its own session map and re-uses ecosystem membership
    as the auth gate. When sessions become primary (Phase 3), this will
    tighten to session-only auth.
    """
    instance = _resolve_server_instance(db, ecosystem_id, user, server_name)
    manager = get_mcp_client_manager()
    try:
        resources = await manager.discover_resources(int(instance.id))
    except Exception as exc:
        logger.warning(
            "Failed to list resources for server=%s instance=%s: %s",
            server_name, instance.id, exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to list resources: {exc}",
        ) from exc
    return {"resources": resources or []}


@router.get("/{server_name}/resources/read")
async def read_resource(
    server_name: str,
    uri: str,
    mcp_session_id: Optional[str] = Header(None, alias="MCP-Session-Id"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """
    Read a UI resource by URI.

    URI format: ``ui://<server>/<path>`` per SEP-1865. Replaces the legacy
    ``/mcp/{server}/ui/{component}`` proxy.

    The response carries the MCP 2025-11-25 resource shape — typically
    ``{contents: [{uri, mimeType, text|blob}]}`` for UI resources.
    """
    if not uri or not isinstance(uri, str):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing or invalid 'uri' parameter",
        )
    if not uri.startswith("ui://"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only ui:// resources can be read via this endpoint",
        )

    instance = _resolve_server_instance(db, ecosystem_id, user, server_name)
    manager = get_mcp_client_manager()
    try:
        result = await manager.read_resource(int(instance.id), uri)
    except Exception as exc:
        logger.warning(
            "Failed to read resource server=%s instance=%s uri=%s: %s",
            server_name, instance.id, uri, exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to read resource: {exc}",
        ) from exc
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"UI resource not found: {uri}",
        )
    # The client manager wraps upstream errors as ``{"success": false, "error": ...}``
    # rather than raising. For ``read_resource`` specifically, that envelope means
    # the resource couldn't be served — most commonly because the URI doesn't exist
    # on the target server. Translate to a real 404 so the frontend
    # mcpResourceClient can fall back to its legacy path cleanly instead of
    # parsing the success-shaped body for an error.
    if isinstance(result, dict) and result.get("success") is False:
        error_text = str(result.get("error") or "Unknown resource")
        not_found = (
            "unknown resource" in error_text.lower()
            or "not found" in error_text.lower()
            or "no such" in error_text.lower()
        )
        if not_found:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"UI resource not found: {uri}",
            )
        # Other failures stay as 502 — the gateway reached the server but the
        # server reported a problem we don't recognize as a missing resource.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to read resource: {error_text}",
        )
    return result


@router.post("/{server_name}/resources/subscribe")
async def subscribe_resource(
    server_name: str,
    payload: MCPResourceSubscriptionRequest,
    mcp_session_id: Optional[str] = Header(None, alias="MCP-Session-Id"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    _resolve_server_instance(db, ecosystem_id, user, server_name)
    session_id = _session_id_or_401(mcp_session_id)
    with _registry_lock:
        _session_subscriptions.setdefault(session_id, set()).add((server_name, payload.uri))
    return {"subscribed": True, "uri": payload.uri}


@router.post("/{server_name}/resources/unsubscribe")
async def unsubscribe_resource(
    server_name: str,
    payload: MCPResourceSubscriptionRequest,
    mcp_session_id: Optional[str] = Header(None, alias="MCP-Session-Id"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    _resolve_server_instance(db, ecosystem_id, user, server_name)
    session_id = _session_id_or_401(mcp_session_id)
    with _registry_lock:
        _session_subscriptions.setdefault(session_id, set()).discard((server_name, payload.uri))
    return {"subscribed": False, "uri": payload.uri}


@router.get("/{server_name}/resources/stream")
async def stream_resource(
    server_name: str,
    uri: str,
    session_id: str = Query(..., alias="sessionId"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    _resolve_server_instance(db, ecosystem_id, user, server_name)
    _session_id_or_401(session_id)

    async def event_gen():
        while True:
            with _registry_lock:
                subscribed = (server_name, uri) in _session_subscriptions.get(session_id, set())
            if not subscribed:
                payload = {"type": "subscription_closed", "uri": uri}
                yield f"data: {json.dumps(payload)}\n\n"
                return
            heartbeat = {
                "type": "resource_heartbeat",
                "uri": uri,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            yield f"data: {json.dumps(heartbeat)}\n\n"
            await asyncio.sleep(10)

    return StreamingResponse(event_gen(), media_type="text/event-stream")
