"""
Computer Control MCP Server

Provides tools for agents to control remote computers via connected CLI clients.
Enables screenshot capture, mouse/keyboard control, and visual verification workflows.

NOTE: This MCP server makes HTTP calls to the API container because the WebSocket
connection manager is in-memory and not shared across containers.

Tools:
- request_screenshot: Capture screen from connected CLI
- computer_action: Execute mouse/keyboard actions
- list_control_sessions: List available control sessions
"""

import logging
import os
from typing import Dict, Any, Optional, List

import httpx

from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.utils.api_base_url import get_api_base_url

logger = logging.getLogger(__name__)

# API base URL - in Docker, the API is accessible at 'api' hostname
API_BASE_URL = get_api_base_url()


class ComputerControlServer(BaseMCPServer):
    """
    Computer Control MCP Server.

    Enables agents to:
    - Capture screenshots from connected CLI clients
    - Execute mouse/keyboard actions on user machines
    - List available control sessions

    Security:
    - All actions are logged for audit
    - Permission config on sessions controls allowed actions
    - Users must explicitly start control sessions
    """

    SERVER_NAME = "computer-control"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Remote computer control via connected CLI clients"

    async def _get_connected_session(self, ecosystem_id: int) -> Optional[str]:
        """Get the first connected session for an ecosystem via API call."""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    f"{API_BASE_URL}/api/computer-control/sessions",
                    headers={"X-Ecosystem-ID": str(ecosystem_id)},
                    params={"connected_only": True},
                )
                if response.status_code == 200:
                    data = response.json()
                    sessions = data.get("sessions", [])
                    if sessions:
                        return sessions[0].get("session_id")
        except Exception as e:
            logger.error(f"Failed to get connected sessions: {e}")
        return None

    async def _execute_action(
        self,
        session_id: str,
        action: str,
        ecosystem_id: int,
        params: Optional[Dict[str, Any]] = None,
        timeout: float = 60.0,
    ) -> Dict[str, Any]:
        """Execute an action via API call."""
        try:
            payload = {
                "action": action,
                **(params or {}),
            }

            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    f"{API_BASE_URL}/api/computer-control/sessions/{session_id}/action",
                    headers={"X-Ecosystem-ID": str(ecosystem_id)},
                    json=payload,
                )

                if response.status_code == 200:
                    return response.json().get("result", {})
                else:
                    return {
                        "success": False,
                        "error": f"API returned status {response.status_code}: {response.text}",
                    }
        except httpx.TimeoutException:
            return {"success": False, "error": f"Action timed out after {timeout}s"}
        except Exception as e:
            logger.error(f"Failed to execute action: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool(
        name="request_screenshot",
        title="Request Screenshot",
        description="Capture a screenshot from a connected CLI client's display. Returns a base64-encoded PNG image.",
        read_only=True,
        estimated_duration=DurationEstimate.SLOW,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "image_base64": {"type": "string", "description": "Base64-encoded PNG screenshot"},
                "width": {"type": "integer", "description": "Image width in pixels"},
                "height": {"type": "integer", "description": "Image height in pixels"},
                "session_id": {"type": "string", "description": "Session that provided the screenshot"},
                "error": {"type": "string", "description": "Error message if status is error"},
            },
        },
    )
    async def request_screenshot(
        self,
        session_id: Optional[str] = None,
        region: Optional[Dict[str, int]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Request screenshot from a connected CLI client.

        Args:
            session_id: Target session ID (optional - uses first available if not specified)
            region: Screenshot region {x, y, width, height} (optional - full screen if not specified)
            ecosystem_id: Requesting ecosystem
            agent_id: Requesting agent
            conversation_id: Associated conversation

        Returns:
            Screenshot data with base64-encoded image
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Find session to use
        target_session = session_id
        if not target_session:
            target_session = await self._get_connected_session(ecosystem_id)

        if not target_session:
            return {
                "status": "error",
                "error": "No connected CLI client available. User must start a control session with 'lf control start'.",
            }

        # Build params
        params = {}
        if region:
            params["region"] = region

        # Send screenshot request
        result = await self._execute_action(
            session_id=target_session,
            action="screenshot",
            ecosystem_id=ecosystem_id,
            params=params,
            timeout=30.0,
        )

        if not result:
            return {
                "status": "error",
                "error": "No response from CLI client",
            }

        if result.get("success") or result.get("image"):
            return {
                "status": "success",
                "image_base64": result.get("image"),
                "width": result.get("width"),
                "height": result.get("height"),
                "session_id": target_session,
            }
        else:
            return {
                "status": "error",
                "error": result.get("error", "Screenshot capture failed"),
            }

    @mcp_tool(
        name="computer_action",
        title="Execute Computer Action",
        description="""Execute a mouse or keyboard action on a connected CLI client.

Available actions:
- screenshot: Capture the screen
- left_click: Left-click at coordinates
- right_click: Right-click at coordinates
- double_click: Double-click at coordinates
- type: Type a text string
- key: Press a key or key combination (e.g., "ctrl+s", "enter", "tab")
- mouse_move: Move cursor to coordinates
- scroll: Scroll at coordinates (up/down/left/right)

Coordinates are in pixels from top-left of screen.""",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "action": {"type": "string", "description": "Action that was executed"},
                "session_id": {"type": "string", "description": "Session that executed the action"},
                "error": {"type": "string", "description": "Error message if status is error"},
            },
        },
    )
    async def computer_action(
        self,
        action: str,
        session_id: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        text: Optional[str] = None,
        modifiers: Optional[List[str]] = None,
        scroll_direction: Optional[str] = None,
        scroll_amount: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Execute a computer action on a connected CLI client.

        Args:
            action: Action type (screenshot, left_click, right_click, double_click, type, key, mouse_move, scroll)
            session_id: Target session ID (optional)
            x: X coordinate for click/move actions
            y: Y coordinate for click/move actions
            text: Text for type/key actions
            modifiers: Modifier keys for click actions (ctrl, alt, shift)
            scroll_direction: Direction for scroll (up, down, left, right)
            scroll_amount: Amount to scroll
            ecosystem_id: Requesting ecosystem
            agent_id: Requesting agent
            conversation_id: Associated conversation

        Returns:
            Action result
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Validate action type
        valid_actions = [
            "screenshot", "left_click", "right_click", "double_click",
            "type", "key", "mouse_move", "scroll", "click", "move",
        ]
        if action not in valid_actions:
            return {
                "status": "error",
                "error": f"Invalid action '{action}'. Valid actions: {', '.join(valid_actions)}",
            }

        # Find session to use
        target_session = session_id
        if not target_session:
            target_session = await self._get_connected_session(ecosystem_id)

        if not target_session:
            return {
                "status": "error",
                "error": "No connected CLI client available. User must start a control session with 'lf control start'.",
            }

        # Build params
        params = {}
        if x is not None and y is not None:
            params["x"] = x
            params["y"] = y
        if text:
            params["text"] = text
        if modifiers:
            params["modifiers"] = modifiers
        if scroll_direction:
            params["scroll_direction"] = scroll_direction
        if scroll_amount:
            params["scroll_amount"] = scroll_amount

        # Send action
        result = await self._execute_action(
            session_id=target_session,
            action=action,
            ecosystem_id=ecosystem_id,
            params=params,
            timeout=60.0,
        )

        if not result:
            return {
                "status": "error",
                "error": "No response from CLI client",
            }

        if result.get("success"):
            response = {
                "status": "success",
                "action": action,
                "session_id": target_session,
            }
            # Include screenshot if action was screenshot
            if action == "screenshot" and result.get("image"):
                response["image_base64"] = result.get("image")
                response["width"] = result.get("width")
                response["height"] = result.get("height")
            return response
        else:
            return {
                "status": "error",
                "error": result.get("error", "Action execution failed"),
            }

    @mcp_tool(
        name="list_control_sessions",
        title="List Control Sessions",
        description="List connected CLI clients available for computer control. Shows session details including hostname, OS, and display resolution.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "sessions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "session_id": {"type": "string"},
                            "client_name": {"type": "string"},
                            "hostname": {"type": "string"},
                            "os_type": {"type": "string"},
                            "display": {"type": "string"},
                            "connected": {"type": "boolean"},
                            "last_heartbeat": {"type": "string"},
                        },
                    },
                },
                "total": {"type": "integer"},
                "error": {"type": "string"},
            },
        },
    )
    async def list_control_sessions(
        self,
        ecosystem_id: Optional[int] = None,
        include_disconnected: bool = False,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        List available computer control sessions.

        Args:
            ecosystem_id: Filter by ecosystem
            include_disconnected: Include disconnected sessions

        Returns:
            List of sessions with details
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    f"{API_BASE_URL}/api/computer-control/sessions",
                    headers={"X-Ecosystem-ID": str(ecosystem_id)},
                    params={"connected_only": not include_disconnected},
                )

                if response.status_code == 200:
                    data = response.json()
                    return {
                        "status": "success",
                        "sessions": data.get("sessions", []),
                        "total": data.get("total", 0),
                    }
                else:
                    return {
                        "status": "error",
                        "error": f"API returned status {response.status_code}",
                    }
        except Exception as e:
            logger.exception(f"Failed to list control sessions: {e}")
            return {
                "status": "error",
                "error": str(e),
            }

    @mcp_tool(
        name="end_control_session",
        title="End Control Session",
        description="End a computer control session, disconnecting the CLI client.",
        destructive=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "message": {"type": "string"},
                "error": {"type": "string"},
            },
        },
    )
    async def end_control_session(
        self,
        session_id: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        End a computer control session.

        Args:
            session_id: Session to end
            ecosystem_id: Requesting ecosystem (for permission check)

        Returns:
            Result of ending the session
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.delete(
                    f"{API_BASE_URL}/api/computer-control/sessions/{session_id}",
                    headers={"X-Ecosystem-ID": str(ecosystem_id)},
                )

                if response.status_code == 200:
                    return {
                        "status": "success",
                        "message": f"Session {session_id} ended successfully",
                    }
                elif response.status_code == 404:
                    return {
                        "status": "error",
                        "error": "Session not found",
                    }
                else:
                    return {
                        "status": "error",
                        "error": f"API returned status {response.status_code}",
                    }
        except Exception as e:
            logger.exception(f"Failed to end session: {e}")
            return {"status": "error", "error": str(e)}
