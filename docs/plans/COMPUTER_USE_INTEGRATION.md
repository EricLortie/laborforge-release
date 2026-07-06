# Computer Use Integration Plan

## Overview

Enable LaborForge agents to control user computers via the installed Go CLI tool. This creates a secure bridge between cloud-hosted AI agents and local user machines, enabling desktop automation, visual verification, and cross-application workflows.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                     CLOUD (LaborForge Platform)                              │
│  ┌────────────────────────────────────────────────────────────────────────┐ │
│  │  Agent with Computer Use capability                                     │ │
│  │  ┌──────────────────┐    ┌──────────────────┐    ┌─────────────────┐   │ │
│  │  │  LangGraph Node  │───►│ Computer Control │───►│  Session Store  │   │ │
│  │  │  (Reasoning)     │    │  MCP Server      │    │  (Redis/DB)     │   │ │
│  │  └──────────────────┘    └──────────────────┘    └────────┬────────┘   │ │
│  │         │                                                  │            │ │
│  │         │ Vision Analysis                                  │            │ │
│  │         ▼                                                  │            │ │
│  │  ┌──────────────────┐                                      │            │ │
│  │  │  Vision MCP      │ (existing)                           │            │ │
│  │  │  Server          │                                      │            │ │
│  │  └──────────────────┘                                      │            │ │
│  │                                                            │            │ │
│  │  ┌──────────────────────────────────────────────────────────────────┐  │ │
│  │  │  Computer Control API  (/api/computer-control/*)                 │  │ │
│  │  │  - WS   /ws/control/{session_id}    (bidirectional stream)       │  │ │
│  │  │  - GET  /sessions                   (list active sessions)       │  │ │
│  │  │  - POST /sessions/register          (CLI registers itself)       │  │ │
│  │  │  - POST /sessions/{id}/screenshot   (upload screenshot)          │  │ │
│  │  │  - POST /sessions/{id}/result       (action result callback)     │  │ │
│  │  └───────────────────────────────────────┬──────────────────────────┘  │ │
│  └──────────────────────────────────────────┼──────────────────────────────┘ │
└─────────────────────────────────────────────┼────────────────────────────────┘
                                              │ HTTPS/WSS
                                              │ (Authenticated via API key)
┌─────────────────────────────────────────────┼────────────────────────────────┐
│                     USER'S MACHINE (Go CLI)                                  │
│  ┌──────────────────────────────────────────┼──────────────────────────────┐ │
│  │  Computer Control Daemon                                                │ │
│  │  ┌──────────────────┐    ┌───────────────┴─────────────┐                │ │
│  │  │ Session Manager  │◄───│ WebSocket Client            │                │ │
│  │  │                  │    │ (reuses remoteops patterns) │                │ │
│  │  └────────┬─────────┘    └─────────────────────────────┘                │ │
│  │           │                                                              │ │
│  │  ┌────────▼─────────┐    ┌─────────────────────────────┐                │ │
│  │  │ Permission Guard │◄───│ User Approval TUI           │                │ │
│  │  │                  │    │ (BubbleTea dialog)          │                │ │
│  │  └────────┬─────────┘    └─────────────────────────────┘                │ │
│  │           │                                                              │ │
│  │  ┌────────▼─────────┐    ┌─────────────────────────────┐                │ │
│  │  │ Action Executor  │───►│ OS Integration (robotgo)    │                │ │
│  │  │                  │    │ - Screenshot capture        │                │ │
│  │  │                  │    │ - Mouse/keyboard control    │                │ │
│  │  └──────────────────┘    └─────────────────────────────┘                │ │
│  └──────────────────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────┘
```

## Anthropic Computer Use API Alignment

### Tool Schema (Anthropic Format)

The Computer Use tool uses a special Anthropic-defined schema (no custom input_schema needed):

```json
{
  "type": "computer_20251124",
  "name": "computer",
  "display_width_px": 1920,
  "display_height_px": 1080,
  "display_number": 1
}
```

### Action Types

| Action | Parameters | Description |
|--------|------------|-------------|
| `screenshot` | none | Capture current display |
| `left_click` | `coordinate: [x, y]` | Click at position |
| `right_click` | `coordinate: [x, y]` | Right-click |
| `double_click` | `coordinate: [x, y]` | Double-click |
| `type` | `text: string` | Type text |
| `key` | `text: string` | Press key combo (e.g., "ctrl+s") |
| `mouse_move` | `coordinate: [x, y]` | Move cursor |
| `scroll` | `coordinate, scroll_direction, scroll_amount` | Scroll |
| `left_click_drag` | `start_coordinate, coordinate` | Drag |

### Beta Header Requirement

```python
response = client.beta.messages.create(
    model="claude-opus-4-6",
    betas=["computer-use-2025-11-24"],
    tools=[computer_tool],
    messages=messages,
)
```

### Vision → Action Loop

```
1. Agent requests screenshot via MCP tool
2. MCP server sends request to connected CLI via WebSocket
3. CLI captures screen, uploads to server
4. MCP server sends image to Vision MCP for analysis
5. Claude processes image, outputs next action
6. MCP server sends action to CLI
7. CLI executes action (with permission check)
8. CLI captures new screenshot
9. Loop continues until task complete
```

---

## Implementation Phases

### Phase 1: Foundation (Server-Side Infrastructure)

**Goal**: Create the server-side infrastructure for managing CLI connections and routing actions.

#### 1.1 Database Models

**File**: `modules/models.py` (add to existing)

```python
class ComputerControlSession(Base):
    """Active computer control session between agent and CLI."""
    __tablename__ = "computer_control_sessions"

    id = Column(Integer, primary_key=True)
    session_id = Column(String(64), unique=True, nullable=False, index=True)

    # CLI identification
    cli_instance_id = Column(String(64), nullable=False)  # From org enrollment
    client_name = Column(String(255))  # User-provided name
    hostname = Column(String(255))
    os_type = Column(String(50))  # windows, darwin, linux

    # Display info
    display_width = Column(Integer)
    display_height = Column(Integer)
    scale_factor = Column(Float, default=1.0)

    # Connection state
    connected = Column(Boolean, default=False)
    connected_at = Column(DateTime(timezone=True))
    last_heartbeat = Column(DateTime(timezone=True))

    # Multi-tenancy
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"))  # Owner

    # Permission config (JSON)
    permission_config = Column(JSONB, default=dict)
    # {
    #   "mode": "per_action" | "auto_approve" | "supervised",
    #   "allowed_agents": ["admin", "researcher"],
    #   "allowed_actions": ["screenshot", "click", "type"],
    #   "blocked_regions": [{"x": 0, "y": 0, "w": 100, "h": 50}],
    #   "session_timeout_minutes": 60
    # }

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="computer_control_sessions")
    user = relationship("User")


class ComputerControlAction(Base):
    """Audit log of all computer control actions."""
    __tablename__ = "computer_control_actions"

    id = Column(Integer, primary_key=True)
    action_id = Column(String(64), unique=True, nullable=False)
    session_id = Column(String(64), ForeignKey("computer_control_sessions.session_id"))

    # Action details
    action_type = Column(String(50))  # screenshot, click, type, etc.
    action_params = Column(JSONB)  # {x, y, text, etc.}

    # Execution context
    agent_id = Column(Integer, ForeignKey("agents.id"))
    conversation_id = Column(Integer, ForeignKey("conversations.id"))

    # Result
    status = Column(String(20))  # pending, approved, denied, executed, failed
    result = Column(JSONB)
    error_message = Column(Text)

    # Timing
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    approved_at = Column(DateTime(timezone=True))
    executed_at = Column(DateTime(timezone=True))
    duration_ms = Column(Integer)

    # Screenshot references (if captured)
    screenshot_before_id = Column(Integer, ForeignKey("artifacts.id"))
    screenshot_after_id = Column(Integer, ForeignKey("artifacts.id"))
```

#### 1.2 API Endpoints

**File**: `modules/api/computer_control.py` (new)

```python
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from typing import Dict, Optional
import asyncio
import json
import logging

router = APIRouter(prefix="/api/computer-control", tags=["computer-control"])

# Connection manager (similar to notification_websocket.py pattern)
class ComputerControlConnectionManager:
    def __init__(self):
        # session_id → WebSocket
        self.active_connections: Dict[str, WebSocket] = {}
        # session_id → asyncio.Queue for pending actions
        self.action_queues: Dict[str, asyncio.Queue] = {}

    async def connect(self, session_id: str, websocket: WebSocket):
        await websocket.accept()
        self.active_connections[session_id] = websocket
        self.action_queues[session_id] = asyncio.Queue()

    def disconnect(self, session_id: str):
        self.active_connections.pop(session_id, None)
        self.action_queues.pop(session_id, None)

    async def send_action(self, session_id: str, action: dict) -> Optional[dict]:
        """Send action to CLI and wait for result."""
        if session_id not in self.active_connections:
            return None

        websocket = self.active_connections[session_id]
        queue = self.action_queues[session_id]

        # Send action
        await websocket.send_json(action)

        # Wait for result (with timeout)
        try:
            result = await asyncio.wait_for(queue.get(), timeout=60)
            return result
        except asyncio.TimeoutError:
            return {"error": "Action timed out"}

manager = ComputerControlConnectionManager()


@router.websocket("/ws/control/{session_id}")
async def control_websocket(
    websocket: WebSocket,
    session_id: str,
):
    """
    Bidirectional WebSocket for computer control.

    CLI connects here and:
    - Receives action requests (screenshot, click, type, etc.)
    - Sends action results and screenshots
    """
    # Authenticate (check session exists and belongs to ecosystem)
    db = SessionLocal()
    try:
        session = db.query(ComputerControlSession).filter(
            ComputerControlSession.session_id == session_id
        ).first()

        if not session:
            await websocket.close(code=4001, reason="Invalid session")
            return
    finally:
        db.close()

    await manager.connect(session_id, websocket)

    # Update session state
    db = SessionLocal()
    try:
        session = db.query(ComputerControlSession).filter(
            ComputerControlSession.session_id == session_id
        ).first()
        session.connected = True
        session.connected_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()

    try:
        while True:
            # Receive messages from CLI
            data = await websocket.receive_json()

            if data.get("type") == "heartbeat":
                # Update last_heartbeat
                db = SessionLocal()
                try:
                    session = db.query(ComputerControlSession).filter(
                        ComputerControlSession.session_id == session_id
                    ).first()
                    session.last_heartbeat = datetime.utcnow()
                    db.commit()
                finally:
                    db.close()

            elif data.get("type") == "action_result":
                # Put result in queue for waiting MCP tool
                queue = manager.action_queues.get(session_id)
                if queue:
                    await queue.put(data)

            elif data.get("type") == "screenshot":
                # Handle uploaded screenshot
                # Store in artifacts, notify waiting requests
                pass

    except WebSocketDisconnect:
        manager.disconnect(session_id)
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


@router.post("/sessions/register")
async def register_session(
    registration: SessionRegistration,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """CLI registers itself as available for control."""
    session = ComputerControlSession(
        session_id=str(uuid.uuid4()),
        cli_instance_id=registration.instance_id,
        client_name=registration.client_name,
        hostname=registration.hostname,
        os_type=registration.os_type,
        display_width=registration.display_width,
        display_height=registration.display_height,
        ecosystem_id=ecosystem_id,
        user_id=user.id,
        permission_config=registration.permission_config,
    )
    db.add(session)
    db.commit()

    return {
        "session_id": session.session_id,
        "websocket_url": f"/ws/control/{session.session_id}",
    }


@router.get("/sessions")
async def list_sessions(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    """List active computer control sessions."""
    sessions = db.query(ComputerControlSession).filter(
        ComputerControlSession.ecosystem_id == ecosystem_id,
        ComputerControlSession.connected == True,
    ).all()

    return {
        "sessions": [
            {
                "session_id": s.session_id,
                "client_name": s.client_name,
                "hostname": s.hostname,
                "os_type": s.os_type,
                "display_width": s.display_width,
                "display_height": s.display_height,
                "connected_at": s.connected_at.isoformat() if s.connected_at else None,
                "last_heartbeat": s.last_heartbeat.isoformat() if s.last_heartbeat else None,
            }
            for s in sessions
        ]
    }
```

#### 1.3 MCP Server

**File**: `modules/mcp_servers/computer_control/server.py` (new)

```python
"""
Computer Control MCP Server

Provides tools for agents to control remote computers via connected CLI clients.
"""

from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from typing import Dict, Any, Optional, List
import asyncio
import logging
import base64

logger = logging.getLogger(__name__)


class ComputerControlServer(BaseMCPServer):
    """
    Computer Control MCP Server.

    Enables agents to:
    - Capture screenshots from connected CLI clients
    - Execute mouse/keyboard actions
    - List available control sessions
    """

    SERVER_NAME = "computer-control"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Remote computer control via CLI clients"

    @mcp_tool(
        name="request_screenshot",
        title="Request Screenshot",
        description="Capture a screenshot from a connected CLI client's display",
        read_only=True,
        estimated_duration=DurationEstimate.SLOW,
    )
    async def request_screenshot(
        self,
        session_id: Optional[str] = None,
        region: Optional[Dict[str, int]] = None,  # {x, y, width, height}
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Request screenshot from connected CLI.

        If session_id not provided, uses first available session.
        """
        from modules.api.computer_control import manager
        from modules.database import SessionLocal
        from modules.models import ComputerControlSession

        db = SessionLocal()
        try:
            # Find session
            if session_id:
                session = db.query(ComputerControlSession).filter(
                    ComputerControlSession.session_id == session_id,
                    ComputerControlSession.connected == True,
                ).first()
            else:
                session = db.query(ComputerControlSession).filter(
                    ComputerControlSession.ecosystem_id == ecosystem_id,
                    ComputerControlSession.connected == True,
                ).first()

            if not session:
                return {
                    "status": "error",
                    "error": "No connected CLI client available",
                }

            # Send screenshot request via WebSocket
            result = await manager.send_action(
                session.session_id,
                {
                    "type": "action",
                    "action": "screenshot",
                    "region": region,
                }
            )

            if not result or "error" in result:
                return {
                    "status": "error",
                    "error": result.get("error", "Failed to capture screenshot"),
                }

            # Return screenshot as base64 image
            return {
                "status": "success",
                "image_base64": result.get("image"),
                "width": result.get("width"),
                "height": result.get("height"),
                "session_id": session.session_id,
            }
        finally:
            db.close()

    @mcp_tool(
        name="computer_action",
        title="Execute Computer Action",
        description="Execute a mouse or keyboard action on a connected CLI client",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def computer_action(
        self,
        action: str,  # click, type, key, scroll, move
        session_id: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        text: Optional[str] = None,
        modifiers: Optional[List[str]] = None,
        scroll_direction: Optional[str] = None,
        scroll_amount: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Execute computer action on connected CLI.

        Actions:
        - screenshot: Capture screen
        - left_click: Click at (x, y)
        - right_click: Right-click at (x, y)
        - double_click: Double-click at (x, y)
        - type: Type text string
        - key: Press key combination (e.g., "ctrl+s")
        - mouse_move: Move cursor to (x, y)
        - scroll: Scroll at (x, y)
        """
        from modules.api.computer_control import manager
        from modules.database import SessionLocal
        from modules.models import ComputerControlSession, ComputerControlAction

        db = SessionLocal()
        try:
            # Find session
            if session_id:
                session = db.query(ComputerControlSession).filter(
                    ComputerControlSession.session_id == session_id,
                    ComputerControlSession.connected == True,
                ).first()
            else:
                session = db.query(ComputerControlSession).filter(
                    ComputerControlSession.ecosystem_id == ecosystem_id,
                    ComputerControlSession.connected == True,
                ).first()

            if not session:
                return {
                    "status": "error",
                    "error": "No connected CLI client available",
                }

            # Check permission config
            config = session.permission_config or {}
            allowed_actions = config.get("allowed_actions", ["screenshot", "click", "type", "key", "scroll", "move"])

            # Map action names
            action_name = action.replace("left_", "").replace("right_", "").replace("double_", "")
            if action_name not in allowed_actions and action not in allowed_actions:
                return {
                    "status": "error",
                    "error": f"Action '{action}' not allowed by session permission config",
                }

            # Build action payload
            action_payload = {
                "type": "action",
                "action": action,
            }
            if x is not None and y is not None:
                action_payload["coordinate"] = [x, y]
            if text:
                action_payload["text"] = text
            if modifiers:
                action_payload["modifiers"] = modifiers
            if scroll_direction:
                action_payload["scroll_direction"] = scroll_direction
            if scroll_amount:
                action_payload["scroll_amount"] = scroll_amount

            # Log action
            action_record = ComputerControlAction(
                action_id=str(uuid.uuid4()),
                session_id=session.session_id,
                action_type=action,
                action_params=action_payload,
                agent_id=agent_id,
                status="pending",
            )
            db.add(action_record)
            db.commit()

            # Send action via WebSocket
            result = await manager.send_action(session.session_id, action_payload)

            if not result or "error" in result:
                action_record.status = "failed"
                action_record.error_message = result.get("error") if result else "No response"
                db.commit()
                return {
                    "status": "error",
                    "error": result.get("error") if result else "No response from CLI",
                }

            # Update action record
            action_record.status = "executed"
            action_record.result = result
            action_record.executed_at = datetime.utcnow()
            db.commit()

            return {
                "status": "success",
                "action": action,
                "result": result,
                "session_id": session.session_id,
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_control_sessions",
        title="List Control Sessions",
        description="List connected CLI clients available for computer control",
        read_only=True,
        cacheable=True,
    )
    async def list_control_sessions(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """List available computer control sessions."""
        from modules.database import SessionLocal
        from modules.models import ComputerControlSession

        db = SessionLocal()
        try:
            sessions = db.query(ComputerControlSession).filter(
                ComputerControlSession.ecosystem_id == ecosystem_id,
                ComputerControlSession.connected == True,
            ).all()

            return {
                "status": "success",
                "sessions": [
                    {
                        "session_id": s.session_id,
                        "client_name": s.client_name,
                        "hostname": s.hostname,
                        "os_type": s.os_type,
                        "display": f"{s.display_width}x{s.display_height}",
                        "last_heartbeat": s.last_heartbeat.isoformat() if s.last_heartbeat else None,
                    }
                    for s in sessions
                ],
                "total": len(sessions),
            }
        finally:
            db.close()
```

---

### Phase 2: Go CLI Computer Control Daemon

**Goal**: Implement the CLI-side daemon that captures screens and executes actions.

#### 2.1 New Package Structure

```
cli/internal/tools/computercontrol/
├── init.go              # Tool registration
├── types.go             # Type definitions
├── daemon.go            # Background daemon service
├── session.go           # Session management
├── executor.go          # OS action execution (robotgo)
├── permission.go        # Permission guard
├── screenshot.go        # Screen capture utilities
└── tools.go             # CLI tools (start, stop, status)
```

#### 2.2 Dependencies to Add

**File**: `cli/go.mod` (additions)

```go
require (
    github.com/go-vgo/robotgo v0.110.0  // Cross-platform screen/input control
    github.com/gorilla/websocket v1.5.0  // WebSocket client
    github.com/kbinani/screenshot v0.0.0 // Screen capture (robotgo has this too)
)
```

#### 2.3 Core Types

**File**: `cli/internal/tools/computercontrol/types.go`

```go
package computercontrol

import (
    "time"
)

// ControlSession represents an active control session
type ControlSession struct {
    SessionID     string
    ServerURL     string
    Connected     bool
    ConnectedAt   time.Time
    DisplayWidth  int
    DisplayHeight int
}

// PermissionConfig defines what actions are allowed
type PermissionConfig struct {
    Mode           string   `json:"mode"`            // per_action, auto_approve, supervised
    AllowedAgents  []string `json:"allowed_agents"`  // Agent slugs
    AllowedActions []string `json:"allowed_actions"` // screenshot, click, type, etc.
    BlockedRegions []Region `json:"blocked_regions"` // Screen regions to never capture
    SessionTimeout int      `json:"session_timeout_minutes"`
}

// Region defines a screen region
type Region struct {
    X      int `json:"x"`
    Y      int `json:"y"`
    Width  int `json:"width"`
    Height int `json:"height"`
}

// ControlAction represents an action request from server
type ControlAction struct {
    Type           string   `json:"type"`            // "action"
    Action         string   `json:"action"`          // screenshot, click, type, etc.
    Coordinate     []int    `json:"coordinate"`      // [x, y]
    Text           string   `json:"text"`            // For type/key actions
    Modifiers      []string `json:"modifiers"`       // ctrl, alt, shift
    ScrollDirection string  `json:"scroll_direction"`
    ScrollAmount   int      `json:"scroll_amount"`
    Region         *Region  `json:"region"`          // For screenshot
}

// ActionResult is sent back to server after action execution
type ActionResult struct {
    Type     string `json:"type"`     // "action_result"
    ActionID string `json:"action_id"`
    Success  bool   `json:"success"`
    Error    string `json:"error,omitempty"`
    Image    string `json:"image,omitempty"`    // Base64 screenshot
    Width    int    `json:"width,omitempty"`
    Height   int    `json:"height,omitempty"`
}
```

#### 2.4 Daemon Implementation

**File**: `cli/internal/tools/computercontrol/daemon.go`

```go
package computercontrol

import (
    "context"
    "encoding/base64"
    "encoding/json"
    "fmt"
    "image/png"
    "bytes"
    "net/url"
    "sync"
    "time"

    "github.com/go-vgo/robotgo"
    "github.com/gorilla/websocket"
    "github.com/laborforge/cli/internal/logging"
)

// Daemon manages the computer control connection
type Daemon struct {
    serverURL      string
    sessionID      string
    conn           *websocket.Conn
    permConfig     PermissionConfig
    executor       *ActionExecutor
    permGuard      *PermissionGuard

    mu             sync.RWMutex
    running        bool
    lastHeartbeat  time.Time

    log            logging.Logger

    // Channels
    stopCh         chan struct{}
    actionCh       chan ControlAction
    resultCh       chan ActionResult
}

// NewDaemon creates a new control daemon
func NewDaemon(serverURL, sessionID string, config PermissionConfig) *Daemon {
    return &Daemon{
        serverURL:  serverURL,
        sessionID:  sessionID,
        permConfig: config,
        executor:   NewActionExecutor(),
        permGuard:  NewPermissionGuard(config),
        stopCh:     make(chan struct{}),
        actionCh:   make(chan ControlAction, 10),
        resultCh:   make(chan ActionResult, 10),
        log:        logging.Default().WithField("component", "control-daemon"),
    }
}

// Start connects to server and begins processing actions
func (d *Daemon) Start(ctx context.Context) error {
    d.mu.Lock()
    if d.running {
        d.mu.Unlock()
        return fmt.Errorf("daemon already running")
    }
    d.running = true
    d.mu.Unlock()

    // Build WebSocket URL
    wsURL, err := url.Parse(d.serverURL)
    if err != nil {
        return fmt.Errorf("invalid server URL: %w", err)
    }
    wsURL.Scheme = "wss"
    if wsURL.Scheme == "http" {
        wsURL.Scheme = "ws"
    }
    wsURL.Path = fmt.Sprintf("/ws/control/%s", d.sessionID)

    // Connect
    d.log.Info("Connecting to server", logging.Fields{"url": wsURL.String()})
    conn, _, err := websocket.DefaultDialer.DialContext(ctx, wsURL.String(), nil)
    if err != nil {
        return fmt.Errorf("failed to connect: %w", err)
    }
    d.conn = conn

    // Start goroutines
    go d.readLoop(ctx)
    go d.writeLoop(ctx)
    go d.heartbeatLoop(ctx)
    go d.actionLoop(ctx)

    d.log.Info("Control daemon started")
    return nil
}

// readLoop reads messages from WebSocket
func (d *Daemon) readLoop(ctx context.Context) {
    defer d.Stop()

    for {
        select {
        case <-ctx.Done():
            return
        case <-d.stopCh:
            return
        default:
            _, message, err := d.conn.ReadMessage()
            if err != nil {
                d.log.Error("WebSocket read error", logging.Fields{"error": err})
                return
            }

            var action ControlAction
            if err := json.Unmarshal(message, &action); err != nil {
                d.log.Error("Failed to parse action", logging.Fields{"error": err})
                continue
            }

            if action.Type == "action" {
                d.actionCh <- action
            }
        }
    }
}

// writeLoop sends messages to WebSocket
func (d *Daemon) writeLoop(ctx context.Context) {
    for {
        select {
        case <-ctx.Done():
            return
        case <-d.stopCh:
            return
        case result := <-d.resultCh:
            data, _ := json.Marshal(result)
            if err := d.conn.WriteMessage(websocket.TextMessage, data); err != nil {
                d.log.Error("Failed to send result", logging.Fields{"error": err})
            }
        }
    }
}

// heartbeatLoop sends periodic heartbeats
func (d *Daemon) heartbeatLoop(ctx context.Context) {
    ticker := time.NewTicker(30 * time.Second)
    defer ticker.Stop()

    for {
        select {
        case <-ctx.Done():
            return
        case <-d.stopCh:
            return
        case <-ticker.C:
            heartbeat := map[string]string{"type": "heartbeat"}
            data, _ := json.Marshal(heartbeat)
            if err := d.conn.WriteMessage(websocket.TextMessage, data); err != nil {
                d.log.Error("Failed to send heartbeat", logging.Fields{"error": err})
                return
            }
            d.mu.Lock()
            d.lastHeartbeat = time.Now()
            d.mu.Unlock()
        }
    }
}

// actionLoop processes incoming actions
func (d *Daemon) actionLoop(ctx context.Context) {
    for {
        select {
        case <-ctx.Done():
            return
        case <-d.stopCh:
            return
        case action := <-d.actionCh:
            result := d.processAction(action)
            d.resultCh <- result
        }
    }
}

// processAction handles a single action
func (d *Daemon) processAction(action ControlAction) ActionResult {
    // Check permission
    if !d.permGuard.IsAllowed(action) {
        return ActionResult{
            Type:    "action_result",
            Success: false,
            Error:   "Action not permitted by local policy",
        }
    }

    // If per_action mode, prompt user (in real impl, would show TUI dialog)
    if d.permConfig.Mode == "per_action" {
        // TODO: Show BubbleTea approval dialog
        d.log.Info("Action requires approval", logging.Fields{"action": action.Action})
    }

    // Execute action
    return d.executor.Execute(action)
}

// Stop shuts down the daemon
func (d *Daemon) Stop() {
    d.mu.Lock()
    defer d.mu.Unlock()

    if !d.running {
        return
    }

    close(d.stopCh)
    if d.conn != nil {
        d.conn.Close()
    }
    d.running = false
    d.log.Info("Control daemon stopped")
}
```

#### 2.5 Action Executor

**File**: `cli/internal/tools/computercontrol/executor.go`

```go
package computercontrol

import (
    "encoding/base64"
    "fmt"
    "image/png"
    "bytes"

    "github.com/go-vgo/robotgo"
)

// ActionExecutor executes computer actions
type ActionExecutor struct{}

func NewActionExecutor() *ActionExecutor {
    return &ActionExecutor{}
}

// Execute performs the action and returns result
func (e *ActionExecutor) Execute(action ControlAction) ActionResult {
    switch action.Action {
    case "screenshot":
        return e.screenshot(action.Region)
    case "left_click", "click":
        return e.click(action.Coordinate, "left")
    case "right_click":
        return e.click(action.Coordinate, "right")
    case "double_click":
        return e.doubleClick(action.Coordinate)
    case "type":
        return e.typeText(action.Text)
    case "key":
        return e.pressKey(action.Text, action.Modifiers)
    case "mouse_move", "move":
        return e.moveMouse(action.Coordinate)
    case "scroll":
        return e.scroll(action.Coordinate, action.ScrollDirection, action.ScrollAmount)
    default:
        return ActionResult{
            Type:    "action_result",
            Success: false,
            Error:   fmt.Sprintf("Unknown action: %s", action.Action),
        }
    }
}

func (e *ActionExecutor) screenshot(region *Region) ActionResult {
    var img image.Image
    var err error

    if region != nil {
        // Capture specific region
        img, err = robotgo.CaptureImg(region.X, region.Y, region.Width, region.Height)
    } else {
        // Capture full screen
        img, err = robotgo.CaptureImg()
    }

    if err != nil {
        return ActionResult{
            Type:    "action_result",
            Success: false,
            Error:   fmt.Sprintf("Screenshot failed: %v", err),
        }
    }

    // Encode to PNG base64
    var buf bytes.Buffer
    if err := png.Encode(&buf, img); err != nil {
        return ActionResult{
            Type:    "action_result",
            Success: false,
            Error:   fmt.Sprintf("PNG encode failed: %v", err),
        }
    }

    return ActionResult{
        Type:    "action_result",
        Success: true,
        Image:   base64.StdEncoding.EncodeToString(buf.Bytes()),
        Width:   img.Bounds().Dx(),
        Height:  img.Bounds().Dy(),
    }
}

func (e *ActionExecutor) click(coord []int, button string) ActionResult {
    if len(coord) != 2 {
        return ActionResult{Type: "action_result", Success: false, Error: "Invalid coordinates"}
    }

    robotgo.Move(coord[0], coord[1])
    robotgo.Click(button)

    return ActionResult{Type: "action_result", Success: true}
}

func (e *ActionExecutor) doubleClick(coord []int) ActionResult {
    if len(coord) != 2 {
        return ActionResult{Type: "action_result", Success: false, Error: "Invalid coordinates"}
    }

    robotgo.Move(coord[0], coord[1])
    robotgo.Click("left", true) // double=true

    return ActionResult{Type: "action_result", Success: true}
}

func (e *ActionExecutor) typeText(text string) ActionResult {
    robotgo.TypeStr(text)
    return ActionResult{Type: "action_result", Success: true}
}

func (e *ActionExecutor) pressKey(key string, modifiers []string) ActionResult {
    // Parse key combo like "ctrl+s"
    if len(modifiers) > 0 {
        robotgo.KeyTap(key, modifiers...)
    } else {
        robotgo.KeyTap(key)
    }
    return ActionResult{Type: "action_result", Success: true}
}

func (e *ActionExecutor) moveMouse(coord []int) ActionResult {
    if len(coord) != 2 {
        return ActionResult{Type: "action_result", Success: false, Error: "Invalid coordinates"}
    }

    robotgo.Move(coord[0], coord[1])
    return ActionResult{Type: "action_result", Success: true}
}

func (e *ActionExecutor) scroll(coord []int, direction string, amount int) ActionResult {
    if len(coord) == 2 {
        robotgo.Move(coord[0], coord[1])
    }

    switch direction {
    case "up":
        robotgo.Scroll(0, amount)
    case "down":
        robotgo.Scroll(0, -amount)
    case "left":
        robotgo.Scroll(-amount, 0)
    case "right":
        robotgo.Scroll(amount, 0)
    }

    return ActionResult{Type: "action_result", Success: true}
}
```

#### 2.6 CLI Tools

**File**: `cli/internal/tools/computercontrol/tools.go`

```go
package computercontrol

import (
    "context"
    "fmt"

    "github.com/laborforge/cli/internal/tools"
    "github.com/laborforge/cli/internal/tools/remoteops"
)

// StartControlTool starts the computer control daemon
type StartControlTool struct{}

func (t *StartControlTool) Name() string { return "control_start" }

func (t *StartControlTool) Description() string {
    return "Start computer control daemon to allow remote agents to control this computer"
}

func (t *StartControlTool) Parameters() map[string]any {
    return map[string]any{
        "type": "object",
        "properties": map[string]any{
            "permission_mode": map[string]any{
                "type":        "string",
                "description": "Permission mode: per_action (approve each), auto_approve (trust all), supervised (preview with delay)",
                "enum":        []string{"per_action", "auto_approve", "supervised"},
                "default":     "per_action",
            },
            "allowed_agents": map[string]any{
                "type":        "array",
                "description": "Agent slugs allowed to control (empty = all)",
                "items":       map[string]any{"type": "string"},
            },
            "session_name": map[string]any{
                "type":        "string",
                "description": "Name for this control session",
            },
        },
    }
}

func (t *StartControlTool) Metadata() tools.ToolMetadata {
    return tools.ToolMetadata{
        Category:       tools.CategorySystem,
        RequiresDocker: false,
        RequiresAPI:    true,
    }
}

func (t *StartControlTool) Execute(args map[string]any) (*tools.Result, error) {
    // Load remote config
    cfg, err := remoteops.LoadConfig(".")
    if err != nil {
        return &tools.Result{
            Success: false,
            Error:   "No remote connection configured. Run 'lf org enroll' first.",
        }, nil
    }

    // Build permission config
    permMode, _ := args["permission_mode"].(string)
    if permMode == "" {
        permMode = "per_action"
    }

    allowedAgents, _ := args["allowed_agents"].([]string)
    sessionName, _ := args["session_name"].(string)
    if sessionName == "" {
        hostname, _ := os.Hostname()
        sessionName = hostname
    }

    permConfig := PermissionConfig{
        Mode:           permMode,
        AllowedAgents:  allowedAgents,
        AllowedActions: []string{"screenshot", "click", "type", "key", "scroll", "move"},
        SessionTimeout: 60,
    }

    // Register session with server
    client := remoteops.NewClient(cfg)
    resp := client.RequestAction("register_control_session", map[string]interface{}{
        "client_name":       sessionName,
        "hostname":          sessionName,
        "os_type":           runtime.GOOS,
        "display_width":     getDisplayWidth(),
        "display_height":    getDisplayHeight(),
        "permission_config": permConfig,
    }, 30)

    if !resp.OK {
        return &tools.Result{
            Success: false,
            Error:   fmt.Sprintf("Failed to register session: %s", resp.Error),
        }, nil
    }

    sessionID := resp.Data["session_id"].(string)

    // Start daemon
    daemon := NewDaemon(cfg.BaseURL, sessionID, permConfig)
    if err := daemon.Start(context.Background()); err != nil {
        return &tools.Result{
            Success: false,
            Error:   fmt.Sprintf("Failed to start daemon: %v", err),
        }, nil
    }

    // Store daemon reference for later stop
    globalDaemon = daemon

    return &tools.Result{
        Success: true,
        Message: fmt.Sprintf("Computer control started.\nSession ID: %s\nMode: %s\nWaiting for agent control requests...", sessionID, permMode),
        Data: map[string]any{
            "session_id": sessionID,
            "mode":       permMode,
        },
    }, nil
}

var globalDaemon *Daemon

// StopControlTool stops the computer control daemon
type StopControlTool struct{}

func (t *StopControlTool) Name() string { return "control_stop" }

func (t *StopControlTool) Description() string {
    return "Stop computer control daemon"
}

func (t *StopControlTool) Parameters() map[string]any {
    return map[string]any{
        "type":       "object",
        "properties": map[string]any{},
    }
}

func (t *StopControlTool) Execute(args map[string]any) (*tools.Result, error) {
    if globalDaemon == nil {
        return &tools.Result{
            Success: false,
            Error:   "No control daemon running",
        }, nil
    }

    globalDaemon.Stop()
    globalDaemon = nil

    return &tools.Result{
        Success: true,
        Message: "Computer control stopped",
    }, nil
}
```

#### 2.7 Registration

**File**: `cli/internal/tools/computercontrol/init.go`

```go
package computercontrol

import "github.com/laborforge/cli/internal/tools"

func init() {
    tools.Register(&StartControlTool{})
    tools.Register(&StopControlTool{})
    tools.Register(&ControlStatusTool{})
}
```

**File**: `cli/internal/app/app.go` (add import)

```go
import (
    // ... existing imports
    _ "github.com/laborforge/cli/internal/tools/computercontrol"
)
```

---

### Phase 3: Integration & Agent Loop

**Goal**: Enable agents to use Computer Use with vision analysis loop.

#### 3.1 Agent Integration

Agents need the `computer_use` capability and access to the MCP server:

**File**: `imports/packages/agents/admin/agent.yaml` (example)

```yaml
capabilities:
  - computer_use  # Add this capability

mcp_servers:
  - computer-control  # Add access to the MCP server
```

#### 3.2 Vision Integration

The MCP server should integrate with Vision MCP for screenshot analysis:

```python
# In computer_control/server.py - add vision analysis helper

async def _analyze_screenshot(
    self,
    image_base64: str,
    prompt: str,
    ecosystem_id: int,
) -> Dict[str, Any]:
    """Send screenshot to Vision MCP for analysis."""
    from modules.mcp.client_manager import get_mcp_client_manager

    manager = get_mcp_client_manager()
    result = await manager.call_tool(
        server_name="vision",
        tool_name="analyze_image",
        arguments={
            "image_base64": image_base64,
            "prompt": prompt,
        },
        ecosystem_id=ecosystem_id,
    )
    return result
```

#### 3.3 Conversation Integration

For full Computer Use flow, agents need:
1. Request screenshot
2. Analyze with vision
3. Decide action
4. Execute action
5. Verify result

This happens naturally through the agent's LangGraph execution - no special code needed if tools are properly exposed.

---

### Phase 4: Security & Permissions

**Goal**: Implement robust permission controls.

#### 4.1 Permission Guard

**File**: `cli/internal/tools/computercontrol/permission.go`

```go
package computercontrol

import (
    "image"
)

// PermissionGuard enforces local permission policies
type PermissionGuard struct {
    config PermissionConfig
}

func NewPermissionGuard(config PermissionConfig) *PermissionGuard {
    return &PermissionGuard{config: config}
}

// IsAllowed checks if an action is permitted
func (p *PermissionGuard) IsAllowed(action ControlAction) bool {
    // Check action type
    actionName := action.Action
    allowed := false
    for _, a := range p.config.AllowedActions {
        if a == actionName || a == "all" {
            allowed = true
            break
        }
    }
    if !allowed {
        return false
    }

    // Check blocked regions for click/screenshot
    if action.Action == "screenshot" ||
       action.Action == "left_click" ||
       action.Action == "click" {
        if len(action.Coordinate) == 2 {
            for _, region := range p.config.BlockedRegions {
                if p.pointInRegion(action.Coordinate[0], action.Coordinate[1], region) {
                    return false
                }
            }
        }
    }

    return true
}

func (p *PermissionGuard) pointInRegion(x, y int, r Region) bool {
    return x >= r.X && x <= r.X+r.Width && y >= r.Y && y <= r.Y+r.Height
}

// FilterScreenshot blacks out blocked regions
func (p *PermissionGuard) FilterScreenshot(img image.Image) image.Image {
    if len(p.config.BlockedRegions) == 0 {
        return img
    }

    // Create copy and black out blocked regions
    bounds := img.Bounds()
    filtered := image.NewRGBA(bounds)
    // Copy original
    draw.Draw(filtered, bounds, img, image.Point{}, draw.Src)

    // Black out regions
    black := image.NewUniform(color.Black)
    for _, region := range p.config.BlockedRegions {
        rect := image.Rect(region.X, region.Y, region.X+region.Width, region.Y+region.Height)
        draw.Draw(filtered, rect, black, image.Point{}, draw.Src)
    }

    return filtered
}
```

#### 4.2 Audit Logging

All actions are logged in `ComputerControlAction` table with:
- Full action details
- Agent/conversation context
- Before/after screenshots
- Execution timing
- Success/failure status

---

## File Structure Summary

### New Python Files

```
modules/
├── api/
│   └── computer_control.py        # API endpoints + WebSocket
├── mcp_servers/
│   └── computer_control/
│       ├── __init__.py
│       └── server.py              # MCP server
└── models.py                      # Add ComputerControlSession, ComputerControlAction
```

### New Go Files

```
cli/internal/tools/computercontrol/
├── init.go
├── types.go
├── daemon.go
├── session.go
├── executor.go
├── permission.go
├── screenshot.go
└── tools.go
```

### Modified Files

| File | Change |
|------|--------|
| `modules/models.py` | Add `ComputerControlSession`, `ComputerControlAction` models |
| `modules/api/__init__.py` | Register `computer_control` router |
| `modules/mcp_servers/_framework/mcp_entrypoint.py` | Register computer-control server |
| `cli/go.mod` | Add robotgo, gorilla/websocket dependencies |
| `cli/internal/app/app.go` | Import computercontrol package |

---

## Testing Plan

### Unit Tests

```bash
# Python
docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_computer_control.py -v

# Go
cd cli && go test ./internal/tools/computercontrol/... -v
```

### Integration Tests

```bash
# Test WebSocket connection
docker exec laborforge-dev-api-1 pytest tests/integration/api/test_computer_control_websocket.py -v

# Test full flow (requires running CLI)
docker exec laborforge-dev-api-1 pytest tests/integration/mcp/test_computer_control_flow.py -v
```

### Manual Testing

1. Build CLI with computercontrol:
   ```bash
   cd cli && go build -o laborforge.exe ./cmd/laborforge
   ```

2. Start control daemon:
   ```bash
   ./laborforge control start --permission-mode=per_action
   ```

3. Use Admin agent to request screenshot:
   ```
   Admin Agent: Take a screenshot of the connected computer
   ```

4. Verify action appears in CLI, approve, see result in chat

---

## Risks & Mitigations

| Risk | Mitigation |
|------|------------|
| Security vulnerabilities | Per-action approval by default, audit logging, blocked regions |
| Network latency | WebSocket for real-time, action timeout handling |
| Cross-platform issues | robotgo handles Windows/Mac/Linux, test on all platforms |
| CLI crashes during control | Graceful disconnection, session cleanup, auto-reconnect |
| Large screenshots | Compress/resize before transmission, region capture option |
| Privacy concerns | Blocked regions, user-controlled session start/stop |

---

## Implementation Order

1. **Phase 1.1**: Database models + Alembic migration
2. **Phase 1.2**: API endpoints (WebSocket + REST)
3. **Phase 1.3**: MCP server (basic tools)
4. **Phase 2.1-2.5**: Go CLI daemon (core functionality)
5. **Phase 2.6-2.7**: CLI tools (start/stop commands)
6. **Phase 3**: Integration testing
7. **Phase 4**: Security hardening

---

## Future Enhancements (Post-Launch)

- **Scenario 1**: Cloud-provisioned VMs per task (Kasm integration)
- **Scenario 4**: Enterprise RPA replacement (customer-hosted VMs)
- **WebMCP browser extension**: Control browser tabs without full desktop access
- **Multi-monitor support**: Select specific displays
- **Recording**: Record sessions for playback/debugging
- **Collaborative control**: Multiple agents coordinating on one machine
