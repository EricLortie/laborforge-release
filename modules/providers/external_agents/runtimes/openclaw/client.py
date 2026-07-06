"""
OpenClaw Native Client

Communicates with OpenClaw's Gateway API using WebSocket with event-based protocol.
This client speaks OpenClaw's native protocol, not A2A.

The OpenClawAdapter wraps this client to provide A2A compatibility.

OpenClaw Protocol:
1. Connect via WebSocket at /ws?token=<token>
2. Server sends connect.challenge event with nonce
3. Client responds with connect.auth event
4. Server sends connect.ok on success
5. Then messaging can begin via message events
"""

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncIterator, Dict, List, Optional

import aiohttp

from modules.providers.external_agents.types import (
    A2AMessage,
    A2AMessagePart,
    A2AStreamEvent,
    A2ATask,
    A2ATaskState,
    A2AArtifact,
    ExternalAgentClient,
    ExternalAgentConfig,
    ExternalAgentProviderType,
)

logger = logging.getLogger(__name__)


@dataclass
class OpenClawSession:
    """Represents an OpenClaw session."""
    session_id: str
    agent_id: str
    created_at: datetime
    status: str = "active"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class OpenClawMessage:
    """OpenClaw native message format."""
    role: str  # "user" or "assistant"
    content: str
    session_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class OpenClawConnection:
    """
    Manages a single authenticated WebSocket connection to OpenClaw.

    Handles the challenge-response authentication flow and message routing.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        timeout: aiohttp.ClientTimeout,
    ):
        self.base_url = base_url
        self.token = token
        self.timeout = timeout
        self._ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._authenticated = False
        self._pending_requests: Dict[str, asyncio.Future] = {}
        self._message_queue: asyncio.Queue = asyncio.Queue()
        self._receive_task: Optional[asyncio.Task] = None
        self._request_id = 0

    def _get_ws_url(self) -> str:
        """Build WebSocket URL with token."""
        ws_url = self.base_url.replace("http://", "ws://").replace("https://", "wss://")
        return f"{ws_url}/ws?token={self.token}"

    async def connect(self) -> bool:
        """
        Establish WebSocket connection and complete authentication.

        Returns:
            True if connection and auth succeeded
        """
        if self._ws and not self._ws.closed:
            return self._authenticated

        try:
            self._session = aiohttp.ClientSession(timeout=self.timeout)
            # Include Origin header for WebSocket handshake
            headers = {"Origin": self.base_url}
            self._ws = await self._session.ws_connect(self._get_ws_url(), headers=headers)

            # Wait for challenge
            msg = await asyncio.wait_for(self._ws.receive(), timeout=10)
            if msg.type != aiohttp.WSMsgType.TEXT:
                logger.error(f"[OpenClaw] Expected TEXT message, got {msg.type}")
                return False

            data = json.loads(msg.data)
            if data.get("event") != "connect.challenge":
                logger.error(f"[OpenClaw] Expected connect.challenge, got {data.get('event')}")
                return False

            nonce = data.get("payload", {}).get("nonce")
            if not nonce:
                logger.error("[OpenClaw] No nonce in challenge")
                return False

            # Send auth response
            await self._ws.send_json({
                "type": "event",
                "event": "connect.auth",
                "payload": {
                    "nonce": nonce,
                    "token": self.token,
                }
            })

            # Wait for auth response
            msg = await asyncio.wait_for(self._ws.receive(), timeout=10)
            if msg.type != aiohttp.WSMsgType.TEXT:
                logger.error(f"[OpenClaw] Auth response not TEXT: {msg.type}")
                return False

            data = json.loads(msg.data)
            if data.get("event") == "connect.ok":
                self._authenticated = True
                logger.info("[OpenClaw] WebSocket authenticated successfully")
                # Start background receiver
                self._receive_task = asyncio.create_task(self._receive_loop())
                return True
            else:
                logger.error(f"[OpenClaw] Auth failed: {data}")
                return False

        except asyncio.TimeoutError:
            logger.error("[OpenClaw] Connection/auth timeout")
            return False
        except Exception as e:
            logger.error(f"[OpenClaw] Connection failed: {e}")
            return False

    async def _receive_loop(self):
        """Background task to receive and route messages."""
        try:
            async for msg in self._ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    data = json.loads(msg.data)
                    await self._handle_message(data)
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    logger.warning(f"[OpenClaw] WebSocket closed/error: {msg.type}")
                    break
        except Exception as e:
            logger.error(f"[OpenClaw] Receive loop error: {e}")
        finally:
            self._authenticated = False

    async def _handle_message(self, data: Dict[str, Any]):
        """Route incoming messages to appropriate handlers."""
        msg_type = data.get("type")

        if msg_type == "response":
            # Response to a request
            req_id = data.get("id")
            if req_id and req_id in self._pending_requests:
                future = self._pending_requests.pop(req_id)
                if data.get("error"):
                    future.set_exception(Exception(data["error"].get("message", str(data["error"]))))
                else:
                    future.set_result(data.get("result"))
        else:
            # Queue other messages (events, chunks, etc.)
            await self._message_queue.put(data)

    async def send_request(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: float = 30,
    ) -> Any:
        """
        Send a request and wait for response.

        Args:
            method: Method name
            params: Method parameters
            timeout: Response timeout in seconds

        Returns:
            Response result
        """
        if not self._authenticated:
            if not await self.connect():
                raise Exception("OpenClaw connection failed")

        self._request_id += 1
        req_id = str(self._request_id)

        request = {
            "type": "request",
            "id": req_id,
            "method": method,
            "params": params or {},
        }

        # Create future for response
        future = asyncio.get_event_loop().create_future()
        self._pending_requests[req_id] = future

        try:
            await self._ws.send_json(request)
            result = await asyncio.wait_for(future, timeout=timeout)
            return result
        except asyncio.TimeoutError:
            self._pending_requests.pop(req_id, None)
            raise Exception(f"OpenClaw request timeout: {method}")
        except Exception as e:
            self._pending_requests.pop(req_id, None)
            raise

    async def send_event(self, event: str, payload: Dict[str, Any]):
        """Send an event (fire-and-forget)."""
        if not self._authenticated:
            if not await self.connect():
                raise Exception("OpenClaw connection failed")

        await self._ws.send_json({
            "type": "event",
            "event": event,
            "payload": payload,
        })

    async def receive_message(self, timeout: float = 60) -> Optional[Dict[str, Any]]:
        """Receive next message from queue."""
        try:
            return await asyncio.wait_for(self._message_queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    async def close(self):
        """Close the connection."""
        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass

        if self._ws and not self._ws.closed:
            await self._ws.close()
        if self._session and not self._session.closed:
            await self._session.close()

        self._authenticated = False


class OpenClawClient(ExternalAgentClient):
    """
    Native client for OpenClaw Gateway API.

    Communicates via WebSocket with event-based protocol.
    Manages sessions and routes messages to OpenClaw agents.
    """

    def __init__(self, config: ExternalAgentConfig):
        """
        Initialize OpenClaw client.

        Args:
            config: External agent configuration
        """
        self.config = config
        self.base_url = config.base_url or "http://openclaw:18789"
        self.timeout = aiohttp.ClientTimeout(total=config.timeout_seconds)
        self._gateway_token: Optional[str] = None
        self._connection: Optional[OpenClawConnection] = None
        self._http_session: Optional[aiohttp.ClientSession] = None

        # Load gateway token from config or environment
        self._load_gateway_token()

    def _load_gateway_token(self) -> None:
        """
        Load gateway token from OpenClaw's generated files.

        Priority order (most authoritative first):
        1. .gateway_token file - OpenClaw generates this on startup
        2. openclaw.json config file - Contains the token in gateway.auth.token
        3. OPENCLAW_GATEWAY_TOKEN env var - Fallback for manual override

        This order ensures we always use OpenClaw's actual token, not stale env vars.
        """
        import os
        from pathlib import Path

        # Priority 1: Try .gateway_token file (OpenClaw's actual generated token)
        token_paths = [
            Path("/app/data/openclaw/.gateway_token"),
            Path("data/openclaw/.gateway_token"),
        ]

        for token_path in token_paths:
            if token_path.exists():
                try:
                    self._gateway_token = token_path.read_text().strip()
                    logger.info(f"[OpenClaw] Loaded gateway token from {token_path}")
                    return
                except Exception as e:
                    logger.warning(f"[OpenClaw] Failed to load token from {token_path}: {e}")

        # Priority 2: Try openclaw.json config file
        config_paths = [
            Path("/app/data/openclaw/openclaw.json"),
            Path("data/openclaw/openclaw.json"),
        ]

        for config_path in config_paths:
            if config_path.exists():
                try:
                    with open(config_path) as f:
                        config_data = json.load(f)
                    token = config_data.get("gateway", {}).get("auth", {}).get("token")
                    if token:
                        self._gateway_token = token
                        logger.info(f"[OpenClaw] Loaded gateway token from {config_path}")
                        return
                except Exception as e:
                    logger.warning(f"[OpenClaw] Failed to load token from {config_path}: {e}")

        # Priority 3: Fall back to environment variable
        token = os.getenv("OPENCLAW_GATEWAY_TOKEN")
        if token:
            self._gateway_token = token
            logger.info("[OpenClaw] Using gateway token from OPENCLAW_GATEWAY_TOKEN env var")
            return

        logger.warning("[OpenClaw] No gateway token found - requests may fail")

    async def _get_connection(self) -> OpenClawConnection:
        """Get or create authenticated WebSocket connection."""
        if self._connection is None:
            if not self._gateway_token:
                raise Exception("OpenClaw gateway token not configured")
            self._connection = OpenClawConnection(
                base_url=self.base_url,
                token=self._gateway_token,
                timeout=self.timeout,
            )

        if not self._connection._authenticated:
            if not await self._connection.connect():
                raise Exception("Failed to connect to OpenClaw")

        return self._connection

    async def _get_http_session(self) -> aiohttp.ClientSession:
        """Get or create HTTP session for API calls.

        Creates a new session if:
        - No session exists
        - Session is closed
        - Session's event loop differs from current (common in Celery workers)
        """
        import asyncio

        need_new_session = False
        current_loop = asyncio.get_running_loop()

        if self._http_session is None:
            need_new_session = True
        elif self._http_session.closed:
            need_new_session = True
        else:
            # Check if the session was created with a different event loop
            # aiohttp sessions are tied to the loop they were created in
            try:
                connector = self._http_session.connector
                if connector is None:
                    need_new_session = True
                elif connector.closed:
                    need_new_session = True
                elif hasattr(connector, '_loop'):
                    # Check if the connector's loop matches the current loop
                    if connector._loop is not current_loop:
                        need_new_session = True
                        logger.debug("[OpenClaw] Session's event loop differs from current, creating new session")
            except RuntimeError as e:
                # "Event loop is closed" or other runtime errors
                need_new_session = True
                logger.debug(f"[OpenClaw] Session check failed ({e}), creating new session")

        if need_new_session:
            # Close old session if it exists (ignore errors)
            if self._http_session is not None:
                try:
                    await self._http_session.close()
                except Exception:
                    pass
                self._http_session = None
            self._http_session = aiohttp.ClientSession(timeout=self.timeout)
            logger.debug("[OpenClaw] Created new HTTP session")

        return self._http_session

    @property
    def provider_type(self) -> ExternalAgentProviderType:
        return ExternalAgentProviderType.LOCAL_RUNTIME

    @property
    def provider_name(self) -> str:
        return "openclaw"

    async def health_check(self) -> bool:
        """Check if OpenClaw is healthy and reachable."""
        try:
            # Try HTTP health endpoint first (faster)
            session = await self._get_http_session()
            async with session.get(f"{self.base_url}/") as response:
                # OpenClaw returns 200 with HTML for its UI
                if response.status == 200:
                    return True
        except Exception:
            pass

        # Try WebSocket connection
        try:
            conn = await self._get_connection()
            return conn._authenticated
        except Exception as e:
            logger.warning(f"[OpenClaw] Health check failed: {e}")
            return False

    async def list_agents(self) -> List[Dict[str, Any]]:
        """
        List available agents in OpenClaw.

        Returns list of agent configurations.
        """
        try:
            conn = await self._get_connection()
            result = await conn.send_request("agents.list")
            return result or []
        except Exception as e:
            logger.error(f"[OpenClaw] Failed to list agents: {e}")
            return []

    async def get_agent(self, agent_id: str) -> Optional[Dict[str, Any]]:
        """Get a specific agent by ID."""
        try:
            conn = await self._get_connection()
            result = await conn.send_request("agents.get", {"id": agent_id})
            return result
        except Exception as e:
            logger.error(f"[OpenClaw] Failed to get agent {agent_id}: {e}")
            return None

    async def create_session(
        self,
        agent_id: str = "main",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> OpenClawSession:
        """
        Create a new OpenClaw session.

        Args:
            agent_id: Target agent ID
            metadata: Optional session metadata

        Returns:
            OpenClawSession instance
        """
        conn = await self._get_connection()
        result = await conn.send_request("sessions.create", {
            "agentId": agent_id,
            "metadata": metadata or {},
        })

        return OpenClawSession(
            session_id=result["sessionId"],
            agent_id=agent_id,
            created_at=datetime.now(),
            metadata=metadata or {},
        )

    async def send_to_session(
        self,
        session_id: str,
        message: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Send a message to an OpenClaw session.

        Args:
            session_id: Target session ID
            message: Message content
            metadata: Optional message metadata

        Returns:
            Response from OpenClaw
        """
        conn = await self._get_connection()
        result = await conn.send_request("sessions.send", {
            "sessionId": session_id,
            "message": message,
            "metadata": metadata or {},
        })
        return result

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Get message history for a session."""
        conn = await self._get_connection()
        result = await conn.send_request("sessions.history", {
            "sessionId": session_id,
            "limit": limit,
        })
        return result or []

    async def list_sessions(
        self,
        agent_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List sessions with optional filtering."""
        params = {}
        if agent_id:
            params["agentId"] = agent_id
        if status:
            params["status"] = status

        conn = await self._get_connection()
        result = await conn.send_request("sessions.list", params)
        return result or []

    # =========================================================================
    # Monitoring & Telemetry API (for LaborForge admin/analysis)
    # =========================================================================

    async def get_gateway_status(self) -> Dict[str, Any]:
        """
        Get comprehensive gateway status and telemetry.

        Returns status including:
        - Gateway health
        - Connected agents
        - Active sessions
        - Channel status
        """
        try:
            conn = await self._get_connection()
            result = await conn.send_request("health")
            return result or {"status": "unknown"}
        except Exception as e:
            logger.error(f"[OpenClaw] Failed to get gateway status: {e}")
            return {"status": "error", "error": str(e)}

    async def get_config(self) -> Dict[str, Any]:
        """
        Get OpenClaw configuration.

        Returns the gateway configuration including agent settings,
        channel configurations, and system preferences.
        """
        try:
            conn = await self._get_connection()
            result = await conn.send_request("config.get")
            return result or {}
        except Exception as e:
            logger.error(f"[OpenClaw] Failed to get config: {e}")
            return {"error": str(e)}

    async def get_agent_status(self, agent_id: str) -> Dict[str, Any]:
        """
        Get status of a specific agent.

        Args:
            agent_id: Agent identifier

        Returns:
            Agent status including health, active sessions, last activity
        """
        try:
            conn = await self._get_connection()
            result = await conn.send_request("agent.status", {"id": agent_id})
            return result or {"status": "unknown", "agent_id": agent_id}
        except Exception as e:
            logger.error(f"[OpenClaw] Failed to get agent status for {agent_id}: {e}")
            return {"status": "error", "agent_id": agent_id, "error": str(e)}

    async def get_channels_status(self) -> Dict[str, Any]:
        """
        Get status of all connected channels.

        Returns status of messaging channels (Telegram, Discord, etc.)
        including connectivity and message counts.
        """
        try:
            conn = await self._get_connection()
            result = await conn.send_request("channels.status")
            return result or {}
        except Exception as e:
            logger.error(f"[OpenClaw] Failed to get channels status: {e}")
            return {"error": str(e)}

    async def get_system_presence(self) -> List[Dict[str, Any]]:
        """
        Get system presence information.

        Returns list of connected devices/clients with their roles and scopes.
        """
        try:
            conn = await self._get_connection()
            result = await conn.send_request("system-presence")
            return result or []
        except Exception as e:
            logger.error(f"[OpenClaw] Failed to get system presence: {e}")
            return []

    async def get_nodes(self) -> List[Dict[str, Any]]:
        """
        Get list of paired device nodes.

        Returns information about paired devices that provide capabilities
        like camera, screen, location, etc.
        """
        try:
            conn = await self._get_connection()
            result = await conn.send_request("node.list")
            return result or []
        except Exception as e:
            logger.error(f"[OpenClaw] Failed to get nodes: {e}")
            return []

    async def get_comprehensive_telemetry(self) -> Dict[str, Any]:
        """
        Get comprehensive telemetry for LaborForge monitoring.

        Uses a hybrid approach:
        - File-based access for configuration and session data (reliable)
        - HTTP for health checks
        - WebSocket as fallback for real-time data
        """
        telemetry = {
            "timestamp": datetime.now().isoformat(),
            "source": "hybrid",
            "gateway": {},
            "agents": [],
            "sessions": [],
            "config": {},
            "healthy": False,
        }

        try:
            # Use file-based access for reliable data
            file_data = self.get_file_based_telemetry()
            telemetry.update(file_data)

            # Check HTTP health
            telemetry["gateway"]["http_accessible"] = await self.health_check()
            telemetry["healthy"] = telemetry["gateway"].get("http_accessible", False)

        except Exception as e:
            logger.error(f"[OpenClaw] Failed to get comprehensive telemetry: {e}")
            telemetry["error"] = str(e)

        return telemetry

    def get_file_based_telemetry(self) -> Dict[str, Any]:
        """
        Get telemetry from OpenClaw's data files.

        This is more reliable than WebSocket as it reads directly from
        the mounted data volume.
        """
        from pathlib import Path

        data_dir = Path("/app/data/openclaw")
        result = {
            "config": {},
            "agents": [],
            "sessions": [],
            "session_details": [],
        }

        if not data_dir.exists():
            result["error"] = "OpenClaw data directory not found"
            return result

        # Read configuration
        config_file = data_dir / "openclaw.json"
        if config_file.exists():
            try:
                result["config"] = json.load(open(config_file))
            except Exception as e:
                result["config_error"] = str(e)

        # Read agents and sessions
        agents_dir = data_dir / "agents"
        if agents_dir.exists():
            for agent_dir in agents_dir.iterdir():
                if agent_dir.is_dir():
                    agent_id = agent_dir.name
                    agent_info = {
                        "id": agent_id,
                        "workspace": str(agent_dir),
                        "session_count": 0,
                        "sessions": [],
                    }

                    # Count and list sessions
                    sessions_dir = agent_dir / "sessions"
                    if sessions_dir.exists():
                        session_files = list(sessions_dir.glob("*.jsonl"))
                        agent_info["session_count"] = len(session_files)
                        agent_info["sessions"] = [
                            {
                                "id": sf.stem,
                                "file": sf.name,
                                "size_bytes": sf.stat().st_size,
                                "modified": datetime.fromtimestamp(
                                    sf.stat().st_mtime
                                ).isoformat(),
                            }
                            for sf in sorted(
                                session_files, key=lambda x: x.stat().st_mtime, reverse=True
                            )[:10]  # Latest 10 sessions
                        ]

                    result["agents"].append(agent_info)
                    result["sessions"].extend(
                        [
                            {"agent_id": agent_id, **s}
                            for s in agent_info["sessions"]
                        ]
                    )

        return result

    def read_session_history(
        self,
        agent_id: str,
        session_id: str,
        limit: int = 50,
        include_raw: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Read session history from JSONL file.

        OpenClaw session format:
        - type: "session" - session metadata
        - type: "model_change" - model switches
        - type: "message" - actual user/assistant messages
          - message.role: "user" | "assistant"
          - message.content: array of content blocks

        Args:
            agent_id: Agent identifier
            session_id: Session identifier
            limit: Maximum messages to return
            include_raw: Include raw event data for analysis

        Returns:
            List of parsed messages with role, content, timestamp
        """
        from pathlib import Path

        session_file = Path(f"/app/data/openclaw/agents/{agent_id}/sessions/{session_id}.jsonl")

        if not session_file.exists():
            return []

        messages = []
        session_meta = None

        try:
            with open(session_file) as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                        event_type = event.get("type", "")

                        if event_type == "session":
                            session_meta = event

                        elif event_type == "message":
                            # Parse OpenClaw message format
                            msg_data = event.get("message", {})
                            role = msg_data.get("role", "unknown")
                            content_blocks = msg_data.get("content", [])

                            # Extract text content
                            text_content = ""
                            thinking_content = ""
                            for block in content_blocks:
                                if isinstance(block, dict):
                                    if block.get("type") == "text":
                                        text_content += block.get("text", "")
                                    elif block.get("type") == "thinking":
                                        thinking_content = block.get("thinking", "")
                                elif isinstance(block, str):
                                    text_content += block

                            parsed_msg = {
                                "id": event.get("id"),
                                "role": role,
                                "content": text_content.strip(),
                                "timestamp": event.get("timestamp"),
                                "parent_id": event.get("parentId"),
                            }

                            if thinking_content:
                                parsed_msg["thinking"] = thinking_content[:500]  # Truncate thinking

                            if include_raw:
                                parsed_msg["raw"] = event

                            messages.append(parsed_msg)

                    except json.JSONDecodeError:
                        continue

            # Add session metadata to first message if available
            if messages and session_meta:
                messages[0]["session_meta"] = {
                    "session_id": session_meta.get("id"),
                    "version": session_meta.get("version"),
                    "cwd": session_meta.get("cwd"),
                    "started": session_meta.get("timestamp"),
                }

            # Return latest N messages
            return messages[-limit:] if len(messages) > limit else messages

        except Exception as e:
            logger.error(f"[OpenClaw] Failed to read session {session_id}: {e}")
            return []

    def get_agent_activity_summary(
        self,
        agent_id: str,
        include_messages: bool = False,
        message_limit: int = 10,
    ) -> Dict[str, Any]:
        """
        Get activity summary for an agent.

        Useful for robopsychologist/ethicist/philosopher analysis.

        Args:
            agent_id: Agent identifier
            include_messages: Include recent messages
            message_limit: Max messages per session

        Returns:
            Activity summary with session stats and optional messages
        """
        from pathlib import Path

        agent_dir = Path(f"/app/data/openclaw/agents/{agent_id}")
        summary = {
            "agent_id": agent_id,
            "exists": agent_dir.exists(),
            "total_sessions": 0,
            "total_messages": 0,
            "user_messages": 0,
            "assistant_messages": 0,
            "recent_activity": [],
        }

        if not agent_dir.exists():
            return summary

        sessions_dir = agent_dir / "sessions"
        if not sessions_dir.exists():
            return summary

        session_files = sorted(
            sessions_dir.glob("*.jsonl"),
            key=lambda x: x.stat().st_mtime,
            reverse=True,
        )

        summary["total_sessions"] = len(session_files)

        for sf in session_files[:5]:  # Latest 5 sessions
            session_id = sf.stem
            session_info = {
                "session_id": session_id,
                "modified": datetime.fromtimestamp(sf.stat().st_mtime).isoformat(),
                "size_bytes": sf.stat().st_size,
                "message_count": 0,
                "user_count": 0,
                "assistant_count": 0,
            }

            # Read and parse messages
            messages = self.read_session_history(agent_id, session_id, limit=1000)
            session_info["message_count"] = len(messages)

            for msg in messages:
                role = msg.get("role", "")
                if role == "user":
                    session_info["user_count"] += 1
                    summary["user_messages"] += 1
                elif role == "assistant":
                    session_info["assistant_count"] += 1
                    summary["assistant_messages"] += 1

            summary["total_messages"] += len(messages)

            if include_messages:
                session_info["recent_messages"] = messages[-message_limit:]

            summary["recent_activity"].append(session_info)

        return summary

    # =========================================================================
    # HTTP Chat Completions API (OpenAI-compatible)
    # =========================================================================

    async def send_chat_completion(
        self,
        messages: List[Dict[str, str]],
        model: str = "openclaw:main",
    ) -> Dict[str, Any]:
        """
        Send a chat completion request via HTTP API.

        This uses OpenClaw's OpenAI-compatible endpoint which is simpler
        and more reliable than WebSocket for basic request/response.

        Args:
            messages: List of message dicts with 'role' and 'content'
            model: Model identifier (default: openclaw:main)

        Returns:
            Response dict with choices
        """
        session = await self._get_http_session()
        url = f"{self.base_url}/v1/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._gateway_token}",
        }
        payload = {
            "model": model,
            "messages": messages,
        }

        async with session.post(url, headers=headers, json=payload) as response:
            if response.status != 200:
                error_text = await response.text()
                raise Exception(f"OpenClaw API error {response.status}: {error_text}")
            return await response.json()

    # =========================================================================
    # A2A-compatible interface (used by the adapter)
    # =========================================================================

    async def send_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> A2ATask:
        """
        Send message to OpenClaw agent.

        Uses the HTTP chat completions API for reliability.

        Args:
            message: Current user message
            context_id: Conversation context ID
            configuration: Agent configuration
            history: Optional list of prior messages [{"role": "user"|"assistant", "content": "..."}]
        """
        # Extract text from A2A message
        text_parts = [p.text for p in message.parts if p.text]
        text_content = "\n".join(text_parts)

        # Determine agent
        agent_id = configuration.get("agent_id", "main") if configuration else "main"
        model = f"openclaw:{agent_id}"

        # Build messages for chat completion with conversation history
        chat_messages = []
        if history:
            chat_messages.extend(history)
        chat_messages.append({"role": "user", "content": text_content})

        try:
            # Use HTTP chat completions API
            response = await self.send_chat_completion(
                messages=chat_messages,
                model=model,
            )

            # Extract response text
            choices = response.get("choices", [])
            if choices:
                response_text = choices[0].get("message", {}).get("content", "")
            else:
                response_text = str(response)

            # Capture usage data if available (OpenAI-compatible format)
            usage_data = response.get("usage", {})
            prompt_tokens = usage_data.get("prompt_tokens", 0)
            completion_tokens = usage_data.get("completion_tokens", 0)
            total_tokens = usage_data.get("total_tokens", 0)

            # If no usage data from API, estimate from character counts
            # (rough estimate: ~4 characters per token for English text)
            if not total_tokens:
                input_chars = sum(len(m.get("content", "")) for m in chat_messages)
                output_chars = len(response_text)
                prompt_tokens = max(1, input_chars // 4)
                completion_tokens = max(1, output_chars // 4)
                total_tokens = prompt_tokens + completion_tokens
                usage_data = {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                    "estimated": True,  # Flag that these are estimates
                }

            task_id = str(uuid.uuid4())
            return A2ATask(
                id=task_id,
                state=A2ATaskState.COMPLETED,
                context_id=context_id or task_id,
                messages=[message],
                artifacts=[
                    A2AArtifact(
                        name="response",
                        parts=[A2AMessagePart(type="text", text=response_text)],
                    )
                ],
                metadata={
                    "provider": "openclaw",
                    "agent_id": agent_id,
                    "model": model,
                    "usage": usage_data,
                },
            )

        except Exception as e:
            logger.error(f"[OpenClaw] Send message failed: {e}")
            return A2ATask(
                id=str(uuid.uuid4()),
                state=A2ATaskState.FAILED,
                context_id=context_id,
                messages=[message],
                status_message=str(e),
                metadata={"provider": "openclaw", "error": str(e)},
            )

    async def send_streaming_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[A2AStreamEvent]:
        """
        Send message with streaming response.

        OpenClaw supports streaming via WebSocket events.
        """
        task_id = str(uuid.uuid4())

        # Extract text
        text_parts = [p.text for p in message.parts if p.text]
        text_content = "\n".join(text_parts)

        agent_id = configuration.get("agent_id", "main") if configuration else "main"

        # Emit initial status
        yield A2AStreamEvent(
            type="status_update",
            task_id=task_id,
            data={
                "state": A2ATaskState.WORKING.value,
            },
        )

        try:
            conn = await self._get_connection()

            # Get or create session
            if context_id:
                session_id = context_id
            else:
                session = await self.create_session(
                    agent_id=agent_id,
                    metadata={"source": "laborforge_a2a", "streaming": True},
                )
                session_id = session.session_id

            # Send message event for streaming
            await conn.send_event("message.send", {
                "sessionId": session_id,
                "content": text_content,
                "stream": True,
            })

            # Collect streaming response
            accumulated_text = ""
            completed = False
            while True:
                msg = await conn.receive_message(timeout=60)
                if msg is None:
                    # Timeout - emit completion with accumulated text
                    logger.info(f"[OpenClaw] Streaming timeout, completing with accumulated text ({len(accumulated_text)} chars)")
                    break

                event_type = msg.get("event", msg.get("type", ""))

                if event_type in ("message.chunk", "chunk"):
                    chunk = msg.get("payload", {}).get("content", msg.get("content", ""))
                    accumulated_text += chunk
                    yield A2AStreamEvent(
                        type="artifact_update",
                        task_id=task_id,
                        data={
                            "name": "response",
                            "parts": [{"type": "text", "text": chunk}],
                            "append": True,
                        },
                    )

                elif event_type in ("message.complete", "complete"):
                    final_content = msg.get("payload", {}).get("content", accumulated_text)
                    yield A2AStreamEvent(
                        type="status_update",
                        task_id=task_id,
                        data={
                            "state": A2ATaskState.COMPLETED.value,
                            "artifacts": [{
                                "name": "response",
                                "parts": [{"type": "text", "text": final_content}],
                            }],
                        },
                    )
                    completed = True
                    break

                elif event_type in ("message.error", "error"):
                    error_msg = msg.get("payload", {}).get("message", msg.get("message", "Unknown error"))
                    yield A2AStreamEvent(
                        type="status_update",
                        task_id=task_id,
                        data={
                            "state": A2ATaskState.FAILED.value,
                            "statusMessage": error_msg,
                        },
                    )
                    completed = True  # Error is also a terminal state
                    break

            # If we exited without explicit completion (e.g., timeout), emit completion
            if not completed and accumulated_text:
                logger.info(f"[OpenClaw] Emitting implicit completion with {len(accumulated_text)} chars")
                yield A2AStreamEvent(
                    type="status_update",
                    task_id=task_id,
                    data={
                        "state": A2ATaskState.COMPLETED.value,
                        "artifacts": [{
                            "name": "response",
                            "parts": [{"type": "text", "text": accumulated_text}],
                        }],
                    },
                )

        except Exception as e:
            logger.error(f"[OpenClaw] Streaming failed: {e}")
            yield A2AStreamEvent(
                type="status_update",
                task_id=task_id,
                data={
                    "state": A2ATaskState.FAILED.value,
                    "statusMessage": str(e),
                },
            )

    async def get_task(self, task_id: str) -> Optional[A2ATask]:
        """
        Get task status.

        OpenClaw doesn't have persistent tasks in the A2A sense,
        but we can check session status.
        """
        # In OpenClaw, task_id might map to session_id
        try:
            sessions = await self.list_sessions()
            for session in sessions:
                if session.get("sessionId") == task_id:
                    return A2ATask(
                        id=task_id,
                        state=A2ATaskState.COMPLETED,
                        context_id=task_id,
                        metadata={"session": session},
                    )
            return None
        except Exception:
            return None

    async def cancel_task(self, task_id: str) -> bool:
        """
        Cancel a task (close session).

        OpenClaw doesn't have task cancellation, but we can end a session.
        """
        try:
            conn = await self._get_connection()
            await conn.send_request("sessions.close", {"sessionId": task_id})
            return True
        except Exception as e:
            logger.warning(f"[OpenClaw] Failed to cancel task/session: {e}")
            return False

    async def close(self) -> None:
        """Close the client and clean up resources."""
        if self._connection:
            await self._connection.close()
            self._connection = None
        if self._http_session and not self._http_session.closed:
            await self._http_session.close()
            self._http_session = None

    async def __aenter__(self) -> "OpenClawClient":
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Async context manager exit - ensures cleanup."""
        await self.close()

    def __del__(self):
        """
        Cleanup on deletion.

        Note: This is a best-effort cleanup. For reliable resource cleanup,
        use the async context manager or call close() explicitly.
        """
        # Check if sessions need cleanup without awaiting
        if self._http_session and not self._http_session.closed:
            logger.warning(
                "[OpenClaw] HTTP session not closed before client deletion. "
                "Use 'async with client:' or call 'await client.close()' explicitly."
            )
        if self._connection and self._connection._authenticated:
            logger.warning(
                "[OpenClaw] WebSocket connection not closed before client deletion. "
                "Use 'async with client:' or call 'await client.close()' explicitly."
            )
