"""
WebSocket endpoint for real-time monitoring.

Endpoint: /ws/monitoring
Query params:
  - scope: "platform" | "ecosystem" | "agent"
  - ecosystem_id: int (required if scope=ecosystem or agent)
  - agent_id: int (required if scope=agent)
  - event_types: comma-separated list (optional)
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from typing import Optional, List
import json
import time
import uuid
import logging
import jwt

from modules.monitoring.event_bus import event_bus, MonitoringEventType
from modules.database import SessionLocal
from modules.models import Agent, User, UserEcosystemMembership
from modules.api.auth import SECRET
from modules.api.websocket_auth import (
    _host_is_local_websocket,
    authenticate_websocket_user,
    websocket_revalidate,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# Note: dev-only local-auth helpers used to live here as byte-identical copies
# of the ones in `modules.api.websocket_auth`. They are now imported above to
# keep a single source of truth for the dev bypass gating.


@router.websocket("/ws/monitoring")
async def monitoring_websocket(
    websocket: WebSocket,
    scope: str = Query(..., pattern="^(platform|ecosystem|agent)$"),
    ecosystem_id: Optional[int] = Query(None),
    agent_id: Optional[int] = Query(None),
    event_types: Optional[str] = Query(None)
):
    """
    WebSocket endpoint for real-time monitoring.
    
    Scopes:
    - platform: See all events across all ecosystems (superadmin only)
    - ecosystem: See all events in one ecosystem (ecosystem admin)
    - agent: See events for one specific agent
    
    Event types (optional filter):
    - task_created, task_started, task_completed, task_failed
    - agent_invoked, agent_thinking, agent_tool_call, agent_response, agent_error
    - tool_started, tool_completed, tool_failed
    - workflow_started, workflow_node_started, workflow_node_completed, workflow_node_failed, workflow_completed, workflow_failed
    - cost_accrued, quota_warning, quota_exceeded
    - conversation_turn, memory_saved, document_processed
    - log_error, log_critical, log_warning (from logging system)
    """
    await websocket.accept()
    
    connection_id = str(uuid.uuid4())
    
    try:
        # Validate scope and permissions
        db = SessionLocal()
        try:
            # Resolve user via the shared websocket auth helper
            # (cookie/query token + dev-only local bypass).
            user = authenticate_websocket_user(db, websocket)
            if user:
                logger.info(
                    "WebSocket authenticated as user: %s (is_superuser=%s)",
                    user.email, user.is_superuser,
                )
            
            # Check platform scope permission (superuser only)
            if scope == "platform":
                if not user or not user.is_superuser:
                    await websocket.send_json({
                        "error": "Platform scope requires superuser privileges",
                        "code": "PERMISSION_DENIED"
                    })
                    await websocket.close()
                    return
                logger.info(f"Platform scope monitoring authorized for superuser {user.email}")

            # Ecosystem and agent scopes require authentication.
            if scope in ("ecosystem", "agent") and not user:
                await websocket.send_json({
                    "error": "Authentication required for monitoring scope",
                    "code": "AUTH_REQUIRED",
                })
                await websocket.close()
                return
            
            if scope == "ecosystem" and not ecosystem_id:
                await websocket.send_json({"error": "ecosystem_id required for ecosystem scope"})
                await websocket.close()
                return
            
            if scope == "agent":
                if not agent_id:
                    await websocket.send_json({"error": "agent_id required for agent scope"})
                    await websocket.close()
                    return
                
                # Get agent's ecosystem
                agent = db.query(Agent).get(agent_id)
                if not agent:
                    await websocket.send_json({"error": "Agent not found"})
                    await websocket.close()
                    return
                
                ecosystem_id = agent.ecosystem_id
            
            # Enforce ecosystem membership for ecosystem/agent scopes (superusers bypass).
            if scope in ("ecosystem", "agent") and user and not user.is_superuser:
                if not ecosystem_id:
                    await websocket.send_json({
                        "error": "ecosystem_id required for monitoring scope",
                        "code": "INVALID_REQUEST",
                    })
                    await websocket.close()
                    return
                membership = (
                    db.query(UserEcosystemMembership)
                    .filter(
                        UserEcosystemMembership.user_id == user.id,
                        UserEcosystemMembership.ecosystem_id == ecosystem_id,
                    )
                    .first()
                )
                if not membership:
                    await websocket.send_json({
                        "error": "Access denied: Not a member of requested ecosystem",
                        "code": "PERMISSION_DENIED",
                    })
                    await websocket.close()
                    return
            
        finally:
            db.close()
        
        # Parse event type filters
        event_type_filter = None
        if event_types:
            try:
                event_type_filter = [
                    MonitoringEventType(et.strip())
                    for et in event_types.split(",")
                ]
            except ValueError as e:
                await websocket.send_json({"error": f"Invalid event type: {e}"})
                await websocket.close()
                return
        
        # Build subscription filters
        filters = {}
        if scope == "ecosystem":
            filters["ecosystem_id"] = ecosystem_id
        elif scope == "agent":
            filters["agent_id"] = agent_id
        
        if event_type_filter:
            filters["event_types"] = event_type_filter
        
        # Create callback that sends to WebSocket
        async def send_to_websocket(event):
            try:
                await websocket.send_json(event.to_dict())
            except:
                # Connection closed, will be cleaned up in finally block
                pass
        
        # Subscribe to event bus
        logger.info(f"Subscribing to event bus with filters: {filters}")
        await event_bus.subscribe(
            subscriber_id=connection_id,
            callback=send_to_websocket,
            filters=filters
        )
        logger.info(f"Successfully subscribed to event bus: {connection_id}")
        
        # Send connection success
        await websocket.send_json({
            "event_type": "connected",
            "connection_id": connection_id,
            "scope": scope,
            "filters": {
                **filters,
                "event_types": [et.value for et in event_type_filter] if event_type_filter else None
            }
        })
        
        logger.info(
            f"Monitoring WebSocket connected: {connection_id} "
            f"(scope={scope}, ecosystem_id={ecosystem_id}, agent_id={agent_id})"
        )
        
        # Keep connection alive and handle client messages
        _last_revalidated = time.monotonic()
        while True:
            # Receive messages (client can send filter updates, etc.)
            message = await websocket.receive_text()
            data = json.loads(message)

            # Periodic revalidation: token expiry, user active, membership
            if user:
                still_valid, _last_revalidated = websocket_revalidate(
                    db, websocket, user, ecosystem_id, _last_revalidated,
                )
                if not still_valid:
                    await websocket.send_json({"type": "error", "message": "Session expired"})
                    await websocket.close(code=4001)
                    break

            # Handle client messages
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
            elif data.get("type") == "update_filters":
                # Update subscription filters (advanced feature)
                pass
    
    except WebSocketDisconnect:
        logger.info(f"Monitoring WebSocket disconnected: {connection_id}")
    except Exception as e:
        logger.error(f"WebSocket error: {e}", exc_info=True)
    finally:
        # Cleanup
        await event_bus.unsubscribe(connection_id)
        try:
            await websocket.close()
        except:
            pass

