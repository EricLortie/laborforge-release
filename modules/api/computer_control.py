"""
Computer Control API endpoints.

Provides REST and WebSocket endpoints for computer control sessions.
CLI clients connect via WebSocket to receive action requests and send results.

Endpoints:
  - POST /sessions/register - Register a new control session
  - GET /sessions - List active sessions
  - GET /sessions/{session_id} - Get session details
  - DELETE /sessions/{session_id} - End a session
  - WS /ws/control/{session_id} - WebSocket for bidirectional control
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Dict, Set, List, Optional, Any
import json
import uuid
import asyncio
import logging
from datetime import datetime, timezone

from modules.database import SessionLocal, get_db
from modules.models import ComputerControlSession, ComputerControlAction, User
from modules.api.dependencies import get_current_user_optional, get_current_ecosystem_id
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/computer-control", tags=["computer-control"])


# =============================================================================
# Pydantic Models
# =============================================================================

class SessionRegistration(BaseModel):
    """Request to register a new control session."""
    client_name: Optional[str] = Field(None, description="Friendly name for this client")
    hostname: Optional[str] = Field(None, description="Client hostname")
    os_type: Optional[str] = Field(None, description="Operating system (windows, darwin, linux)")
    display_width: Optional[int] = Field(None, description="Display width in pixels")
    display_height: Optional[int] = Field(None, description="Display height in pixels")
    scale_factor: float = Field(1.0, description="Display scale factor")
    cli_instance_id: Optional[str] = Field(None, description="CLI instance ID from org enrollment")
    permission_config: Dict[str, Any] = Field(
        default_factory=lambda: {
            "mode": "per_action",
            "allowed_agents": [],
            "allowed_actions": ["screenshot", "click", "type", "key", "scroll", "move"],
            "blocked_regions": [],
            "session_timeout_minutes": 60,
        },
        description="Permission configuration for this session"
    )


class SessionResponse(BaseModel):
    """Response after registering a session."""
    session_id: str
    websocket_url: str


class ControlActionRequest(BaseModel):
    """Request to execute an action on a connected client."""
    action: str = Field(..., description="Action type: screenshot, left_click, type, key, scroll, move")
    x: Optional[int] = Field(None, description="X coordinate")
    y: Optional[int] = Field(None, description="Y coordinate")
    text: Optional[str] = Field(None, description="Text for type/key actions")
    modifiers: Optional[List[str]] = Field(None, description="Modifier keys (ctrl, alt, shift)")
    scroll_direction: Optional[str] = Field(None, description="Scroll direction (up, down, left, right)")
    scroll_amount: Optional[int] = Field(None, description="Scroll amount")
    region: Optional[Dict[str, int]] = Field(None, description="Screenshot region {x, y, width, height}")


# =============================================================================
# WebSocket Connection Manager
# =============================================================================

class ComputerControlConnectionManager:
    """
    Manages WebSocket connections for computer control sessions.

    Each session has:
    - A WebSocket connection to the CLI client
    - An action queue for pending actions
    - Result futures for waiting on action completion
    """

    def __init__(self):
        # session_id → WebSocket
        self.active_connections: Dict[str, WebSocket] = {}
        # session_id → asyncio.Queue for pending actions
        self.action_queues: Dict[str, asyncio.Queue] = {}
        # action_id → asyncio.Future for waiting on results
        self.result_futures: Dict[str, asyncio.Future] = {}
        # Lock for thread safety
        self._lock = asyncio.Lock()

    async def connect(self, session_id: str, websocket: WebSocket):
        """Accept and register a WebSocket connection."""
        await websocket.accept()
        async with self._lock:
            self.active_connections[session_id] = websocket
            self.action_queues[session_id] = asyncio.Queue()
        logger.info(f"Computer control session connected: {session_id}")

    async def disconnect(self, session_id: str):
        """Remove a WebSocket connection."""
        async with self._lock:
            self.active_connections.pop(session_id, None)
            self.action_queues.pop(session_id, None)
            # Cancel any pending result futures
            to_remove = [aid for aid in self.result_futures if aid.startswith(session_id)]
            for aid in to_remove:
                future = self.result_futures.pop(aid, None)
                if future and not future.done():
                    future.cancel()
        logger.info(f"Computer control session disconnected: {session_id}")

    def is_connected(self, session_id: str) -> bool:
        """Check if a session is connected."""
        return session_id in self.active_connections

    async def send_action(
        self,
        session_id: str,
        action: Dict[str, Any],
        timeout: float = 60.0,
    ) -> Optional[Dict[str, Any]]:
        """
        Send an action to a connected CLI and wait for the result.

        Args:
            session_id: Target session
            action: Action payload to send
            timeout: How long to wait for result (seconds)

        Returns:
            Result dict from CLI, or None if failed
        """
        if session_id not in self.active_connections:
            return {"error": "Session not connected"}

        websocket = self.active_connections[session_id]
        action_id = action.get("action_id", str(uuid.uuid4()))
        action["action_id"] = action_id

        # Create a future to wait for the result
        loop = asyncio.get_event_loop()
        future = loop.create_future()
        self.result_futures[action_id] = future

        try:
            # Send the action
            await websocket.send_json(action)

            # Wait for result with timeout
            result = await asyncio.wait_for(future, timeout=timeout)
            return result
        except asyncio.TimeoutError:
            logger.warning(f"Action timed out: {action_id}")
            return {"error": f"Action timed out after {timeout}s"}
        except Exception as e:
            logger.error(f"Error sending action: {e}")
            return {"error": "Action dispatch failed"}
        finally:
            self.result_futures.pop(action_id, None)

    async def handle_result(self, action_id: str, result: Dict[str, Any]):
        """Handle a result received from CLI."""
        future = self.result_futures.get(action_id)
        if future and not future.done():
            future.set_result(result)

    def get_connected_sessions(self) -> List[str]:
        """Get list of connected session IDs."""
        return list(self.active_connections.keys())


# Global connection manager instance
manager = ComputerControlConnectionManager()


# =============================================================================
# REST Endpoints
# =============================================================================

@router.post("/sessions/register", response_model=SessionResponse)
async def register_session(
    registration: SessionRegistration,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """
    Register a new computer control session.

    The CLI client calls this to register itself as available for control.
    Returns a session ID and WebSocket URL for establishing the control connection.
    """
    session_id = str(uuid.uuid4())

    session = ComputerControlSession(
        session_id=session_id,
        cli_instance_id=registration.cli_instance_id,
        client_name=registration.client_name or f"Client-{session_id[:8]}",
        hostname=registration.hostname,
        os_type=registration.os_type,
        display_width=registration.display_width,
        display_height=registration.display_height,
        scale_factor=registration.scale_factor,
        ecosystem_id=ecosystem_id,
        user_id=user.id if user else None,
        permission_config=registration.permission_config,
        connected=False,
    )

    db.add(session)
    db.commit()
    db.refresh(session)

    logger.info(f"Computer control session registered: {session_id} for ecosystem {ecosystem_id}")

    return SessionResponse(
        session_id=session_id,
        websocket_url=f"/api/computer-control/ws/control/{session_id}",
    )


@router.get("/sessions")
async def list_sessions(
    connected_only: bool = Query(True, description="Only show connected sessions"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    """List computer control sessions for this ecosystem."""
    query = db.query(ComputerControlSession).filter(
        ComputerControlSession.ecosystem_id == ecosystem_id
    )

    if connected_only:
        query = query.filter(ComputerControlSession.connected == True)

    sessions = query.order_by(ComputerControlSession.created_at.desc()).all()

    return {
        "sessions": [s.to_dict() for s in sessions],
        "total": len(sessions),
    }


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    """Get details of a specific session."""
    session = db.query(ComputerControlSession).filter(
        ComputerControlSession.session_id == session_id,
        ComputerControlSession.ecosystem_id == ecosystem_id,
    ).first()

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    return session.to_dict()


@router.delete("/sessions/{session_id}")
async def end_session(
    session_id: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    """End a computer control session."""
    session = db.query(ComputerControlSession).filter(
        ComputerControlSession.session_id == session_id,
        ComputerControlSession.ecosystem_id == ecosystem_id,
    ).first()

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Disconnect if connected
    if manager.is_connected(session_id):
        websocket = manager.active_connections.get(session_id)
        if websocket:
            await websocket.close(code=1000, reason="Session ended")
        await manager.disconnect(session_id)

    # Update session state
    session.connected = False
    db.commit()

    return {"status": "success", "message": "Session ended"}


@router.post("/sessions/{session_id}/action")
async def execute_action(
    session_id: str,
    action_request: ControlActionRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    """
    Execute an action on a connected CLI client.

    This is primarily for testing - agents should use the MCP server tools instead.
    """
    session = db.query(ComputerControlSession).filter(
        ComputerControlSession.session_id == session_id,
        ComputerControlSession.ecosystem_id == ecosystem_id,
    ).first()

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if not manager.is_connected(session_id):
        raise HTTPException(status_code=400, detail="Session not connected")

    # Build action payload
    action_payload = {
        "type": "action",
        "action": action_request.action,
        "action_id": str(uuid.uuid4()),
    }

    if action_request.x is not None and action_request.y is not None:
        action_payload["coordinate"] = [action_request.x, action_request.y]
    if action_request.text:
        action_payload["text"] = action_request.text
    if action_request.modifiers:
        action_payload["modifiers"] = action_request.modifiers
    if action_request.scroll_direction:
        action_payload["scroll_direction"] = action_request.scroll_direction
    if action_request.scroll_amount:
        action_payload["scroll_amount"] = action_request.scroll_amount
    if action_request.region:
        action_payload["region"] = action_request.region

    # Log the action
    action_record = ComputerControlAction(
        action_id=action_payload["action_id"],
        session_id=session_id,
        action_type=action_request.action,
        action_params=action_payload,
        status="pending",
    )
    db.add(action_record)
    db.commit()

    # Send action and wait for result
    result = await manager.send_action(session_id, action_payload)

    # Update action record
    if result and "error" not in result:
        action_record.status = "executed"
        action_record.result = result
        action_record.executed_at = datetime.now(timezone.utc)
    else:
        action_record.status = "failed"
        action_record.error_message = result.get("error") if result else "No response"

    db.commit()

    return {
        "action_id": action_payload["action_id"],
        "status": action_record.status,
        "result": result,
    }


# =============================================================================
# WebSocket Endpoint
# =============================================================================

@router.websocket("/ws/control/{session_id}")
async def control_websocket(
    websocket: WebSocket,
    session_id: str,
):
    """
    WebSocket endpoint for computer control.

    The CLI client connects here after registering a session.

    Protocol:
    - Server sends: {"type": "action", "action": "screenshot", "action_id": "..."}
    - Client sends: {"type": "action_result", "action_id": "...", "success": true, ...}
    - Client sends: {"type": "heartbeat"} periodically
    """
    db = SessionLocal()
    try:
        # Verify session exists
        session = db.query(ComputerControlSession).filter(
            ComputerControlSession.session_id == session_id
        ).first()

        if not session:
            await websocket.close(code=4001, reason="Invalid session ID")
            return
    finally:
        db.close()

    # Accept connection
    await manager.connect(session_id, websocket)

    # Update session state
    db = SessionLocal()
    try:
        session = db.query(ComputerControlSession).filter(
            ComputerControlSession.session_id == session_id
        ).first()
        if session:
            session.connected = True
            session.connected_at = datetime.now(timezone.utc)
            session.last_heartbeat = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()

    try:
        while True:
            # Receive messages from CLI
            try:
                data = await websocket.receive_json()
            except json.JSONDecodeError:
                logger.warning(f"Invalid JSON from session {session_id}")
                continue

            msg_type = data.get("type")

            if msg_type == "heartbeat":
                # Update heartbeat timestamp
                db = SessionLocal()
                try:
                    session = db.query(ComputerControlSession).filter(
                        ComputerControlSession.session_id == session_id
                    ).first()
                    if session:
                        session.last_heartbeat = datetime.now(timezone.utc)
                        db.commit()
                finally:
                    db.close()

                # Send heartbeat acknowledgment
                await websocket.send_json({"type": "heartbeat_ack"})

            elif msg_type == "action_result":
                # Handle action result
                action_id = data.get("action_id")
                if action_id:
                    await manager.handle_result(action_id, data)

                    # Update action record in database
                    db = SessionLocal()
                    try:
                        action = db.query(ComputerControlAction).filter(
                            ComputerControlAction.action_id == action_id
                        ).first()
                        if action:
                            explicit_failure = data.get("success") is False or bool(data.get("error"))
                            if not explicit_failure:
                                action.status = "executed"
                                action.result = data
                                action.executed_at = datetime.now(timezone.utc)
                            else:
                                action.status = "failed"
                                action.error_message = data.get("error", "Unknown error")
                            db.commit()
                    finally:
                        db.close()

            elif msg_type == "permission_response":
                # Handle permission approval/denial from user
                action_id = data.get("action_id")
                approved = data.get("approved", False)

                if action_id:
                    # Update action record
                    db = SessionLocal()
                    try:
                        action = db.query(ComputerControlAction).filter(
                            ComputerControlAction.action_id == action_id
                        ).first()
                        if action:
                            if approved:
                                action.status = "approved"
                                action.approved_at = datetime.now(timezone.utc)
                            else:
                                action.status = "denied"
                            db.commit()
                    finally:
                        db.close()

                    # Notify waiting future
                    if not approved:
                        await manager.handle_result(action_id, {
                            "action_id": action_id,
                            "success": False,
                            "error": "Action denied by user",
                        })

            else:
                logger.debug(f"Unknown message type from session {session_id}: {msg_type}")

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected: {session_id}")
    except Exception as e:
        logger.error(f"WebSocket error for session {session_id}: {e}")
    finally:
        await manager.disconnect(session_id)

        # Update session state
        db = SessionLocal()
        try:
            session = db.query(ComputerControlSession).filter(
                ComputerControlSession.session_id == session_id
            ).first()
            if session:
                session.connected = False
                db.commit()
        finally:
            db.close()


# =============================================================================
# Internal API for MCP Server
# =============================================================================

async def send_control_action(
    session_id: str,
    action: str,
    params: Dict[str, Any],
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    """
    Send a control action to a connected CLI.

    This is used by the MCP server to execute actions.

    Args:
        session_id: Target session ID
        action: Action type (screenshot, click, etc.)
        params: Action parameters
        agent_id: Requesting agent ID (for audit)
        conversation_id: Conversation ID (for audit)
        timeout: Timeout in seconds

    Returns:
        Result dict from CLI
    """
    if not manager.is_connected(session_id):
        return {"status": "error", "error": "Session not connected"}

    action_id = str(uuid.uuid4())

    # Build action payload
    action_payload = {
        "type": "action",
        "action": action,
        "action_id": action_id,
        **params,
    }

    # Log action to database
    db = SessionLocal()
    try:
        action_record = ComputerControlAction(
            action_id=action_id,
            session_id=session_id,
            action_type=action,
            action_params=action_payload,
            agent_id=agent_id,
            conversation_id=conversation_id,
            status="pending",
        )
        db.add(action_record)
        db.commit()
    finally:
        db.close()

    # Send action and wait for result
    result = await manager.send_action(session_id, action_payload, timeout=timeout)

    # Update action record
    db = SessionLocal()
    try:
        action_record = db.query(ComputerControlAction).filter(
            ComputerControlAction.action_id == action_id
        ).first()
        if action_record:
            explicit_failure = (result is None) or result.get("success") is False or bool(result.get("error"))
            if not explicit_failure:
                action_record.status = "executed"
                action_record.result = result
                action_record.executed_at = datetime.now(timezone.utc)
            else:
                action_record.status = "failed"
                action_record.error_message = result.get("error") if result else "No response"
            db.commit()
    finally:
        db.close()

    return result


def get_connected_session_for_ecosystem(ecosystem_id: int) -> Optional[str]:
    """
    Get the first connected session ID for an ecosystem.

    Used by MCP server when no specific session is requested.
    """
    db = SessionLocal()
    try:
        session = db.query(ComputerControlSession).filter(
            ComputerControlSession.ecosystem_id == ecosystem_id,
            ComputerControlSession.connected == True,
        ).first()

        if session and manager.is_connected(session.session_id):
            return session.session_id
        return None
    finally:
        db.close()
