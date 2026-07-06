#!/usr/bin/env python
"""
Run the OBS MCP server (agentic-obs) with HTTP/SSE transport.

This wraps the Go-based agentic-obs binary (stdio transport) and exposes it
as an HTTP/SSE endpoint at http://localhost:8889/mcp

Docker containers connect via http://host.docker.internal:8889/mcp

Implements MCP Streamable HTTP protocol (spec 2025-11-25):
- Session ID management via Mcp-Session-Id header
- Proper initialize -> initialized handshake
- Tool discovery after session initialization

Requirements:
- OBS Studio running with WebSocket enabled (Tools > WebSocket Server Settings)
- Built agentic-obs.exe in external/agentic-obs/
"""

import os
import sys
import json
import asyncio
import argparse
import logging
import subprocess
import threading
import queue
import uuid
import time
from typing import Optional, Dict, Any
from pathlib import Path

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("obs-mcp-http")

# Path to the agentic-obs binary
AGENTIC_OBS_PATH = Path(__file__).parent.parent / "external" / "agentic-obs"
if sys.platform == "win32":
    AGENTIC_OBS_BIN = AGENTIC_OBS_PATH / "agentic-obs.exe"
else:
    AGENTIC_OBS_BIN = AGENTIC_OBS_PATH / "agentic-obs"


class MCPStdioProcess:
    """Manages the agentic-obs subprocess with stdio communication."""

    def __init__(self, obs_host: str = "localhost", obs_port: str = "4455", obs_password: str = ""):
        self.obs_host = obs_host
        self.obs_port = obs_port
        self.obs_password = obs_password
        self.process: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._response_queue = queue.Queue()
        self._stderr_thread = None
        self._stdout_thread = None
        self._pending_requests = {}
        self._request_id_lock = threading.Lock()

    def start(self):
        """Start the agentic-obs subprocess."""
        if not AGENTIC_OBS_BIN.exists():
            raise FileNotFoundError(f"agentic-obs binary not found at {AGENTIC_OBS_BIN}")

        env = os.environ.copy()
        env["OBS_HOST"] = self.obs_host
        env["OBS_PORT"] = self.obs_port
        if self.obs_password:
            env["OBS_PASSWORD"] = self.obs_password

        logger.info(f"Starting agentic-obs: {AGENTIC_OBS_BIN}")
        logger.info(f"OBS connection: {self.obs_host}:{self.obs_port}")

        self.process = subprocess.Popen(
            [str(AGENTIC_OBS_BIN)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=str(AGENTIC_OBS_PATH),
            bufsize=0,  # Unbuffered
        )

        # Start stderr reader thread
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stderr_thread.start()

        # Start stdout reader thread
        self._stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self._stdout_thread.start()

        logger.info(f"agentic-obs started with PID {self.process.pid}")

        # Wait for server to be ready
        import time
        time.sleep(2)

    def _read_stderr(self):
        """Read and log stderr from the subprocess."""
        while self.process and self.process.poll() is None:
            try:
                line = self.process.stderr.readline()
                if line:
                    logger.info(f"[agentic-obs] {line.decode().rstrip()}")
                else:
                    break
            except Exception as e:
                if "closed file" not in str(e).lower():
                    logger.error(f"Error reading stderr: {e}")
                break

    def _read_stdout(self):
        """Read JSON-RPC responses from stdout."""
        while self.process and self.process.poll() is None:
            try:
                line = self.process.stdout.readline()
                if line:
                    try:
                        response = json.loads(line.decode())
                        self._response_queue.put(response)
                    except json.JSONDecodeError as e:
                        logger.warning(f"Invalid JSON from stdout: {line.decode()[:100]}")
                else:
                    break
            except Exception as e:
                if "closed file" not in str(e).lower():
                    logger.error(f"Error reading stdout: {e}")
                break

    def send_message(self, message: dict, timeout: float = 30.0) -> dict:
        """Send a JSON-RPC message and get the response."""
        if not self.process or self.process.poll() is not None:
            raise RuntimeError("Process not running")

        # Serialize message
        json_str = json.dumps(message)
        data = json_str.encode() + b"\n"

        with self._lock:
            # Write to stdin
            self.process.stdin.write(data)
            self.process.stdin.flush()

            # Wait for response
            try:
                response = self._response_queue.get(timeout=timeout)
                return response
            except queue.Empty:
                raise RuntimeError(f"Timeout waiting for response (timeout={timeout}s)")

    def stop(self):
        """Stop the subprocess."""
        if self.process:
            logger.info("Stopping agentic-obs...")
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
            self.process = None
            logger.info("agentic-obs stopped")


class MCPSessionManager:
    """
    Manages MCP session state for protocol compliance.

    Implements MCP Streamable HTTP transport session management:
    - Session ID tracking via Mcp-Session-Id header
    - Initialize/initialized handshake flow
    - Session lifecycle (create, reuse, cleanup)
    """

    def __init__(self):
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.server_info = {
            "name": "obs-mcp-proxy",
            "version": "1.0.0"
        }
        self.cached_capabilities: Optional[Dict] = None
        self.session_ttl = 3600  # 1 hour session timeout
        self._cleanup_interval = 300  # Cleanup every 5 minutes
        self._last_cleanup = time.time()

    def get_or_create_session(self, session_id: Optional[str] = None) -> str:
        """Get existing session or create a new one."""
        self._maybe_cleanup_sessions()

        if session_id and session_id in self.sessions:
            # Update last access time
            self.sessions[session_id]["last_access"] = time.time()
            return session_id

        # Create new session
        new_id = str(uuid.uuid4())
        self.sessions[new_id] = {
            "initialized": False,
            "created_at": time.time(),
            "last_access": time.time(),
        }
        logger.info(f"Created new MCP session: {new_id}")
        return new_id

    def is_initialized(self, session_id: str) -> bool:
        """Check if session has completed initialize handshake."""
        session = self.sessions.get(session_id)
        return session and session.get("initialized", False)

    def mark_initialized(self, session_id: str, capabilities: Dict = None):
        """Mark session as initialized after successful handshake."""
        if session_id in self.sessions:
            self.sessions[session_id]["initialized"] = True
            if capabilities:
                self.cached_capabilities = capabilities
            logger.info(f"Session {session_id[:8]}... initialized")

    def _maybe_cleanup_sessions(self):
        """Clean up expired sessions periodically."""
        now = time.time()
        if now - self._last_cleanup < self._cleanup_interval:
            return

        self._last_cleanup = now
        expired = [
            sid for sid, session in self.sessions.items()
            if now - session["last_access"] > self.session_ttl
        ]
        for sid in expired:
            del self.sessions[sid]
            logger.info(f"Cleaned up expired session: {sid[:8]}...")


class MCPHTTPServer:
    """HTTP server that proxies requests to the MCP stdio process."""

    def __init__(self, mcp_process: MCPStdioProcess, host: str = "0.0.0.0", port: int = 8889):
        self.mcp_process = mcp_process
        self.host = host
        self.port = port
        self._server = None
        self._runner = None
        self._request_id = 0
        self.session_manager = MCPSessionManager()

    async def handle_mcp_request(self, request):
        """Handle an MCP request via HTTP with session management."""
        from aiohttp import web

        try:
            # Get or create session from header
            incoming_session_id = request.headers.get("Mcp-Session-Id")
            session_id = self.session_manager.get_or_create_session(incoming_session_id)

            # Read request body
            body = await request.json()
            method = body.get("method", "")
            logger.debug(f"Received request [{session_id[:8]}...]: {method}")

            # Handle initialize specially - needs to complete handshake
            if method == "initialize":
                response = await self._handle_initialize(session_id, body)
            elif method == "initialized":
                # Client acknowledges initialization - just return empty success
                response = {"jsonrpc": "2.0", "result": {}, "id": body.get("id")}
            else:
                # Regular method - forward to MCP process
                loop = asyncio.get_event_loop()
                response = await loop.run_in_executor(
                    None,
                    lambda: self.mcp_process.send_message(body)
                )

            logger.debug(f"Response: {json.dumps(response)[:200]}...")

            # Return response with session ID header
            return web.json_response(
                response,
                headers={"Mcp-Session-Id": session_id}
            )

        except json.JSONDecodeError as e:
            return web.json_response({
                "jsonrpc": "2.0",
                "error": {"code": -32700, "message": f"Parse error: {e}"},
                "id": None
            }, status=400)
        except Exception as e:
            logger.exception("Error handling request")
            return web.json_response({
                "jsonrpc": "2.0",
                "error": {"code": -32603, "message": f"Internal error: {e}"},
                "id": None
            }, status=500)

    async def _handle_initialize(self, session_id: str, request: dict) -> dict:
        """Handle MCP initialize request with proper handshake."""
        # Forward to agentic-obs to get real capabilities
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None,
            lambda: self.mcp_process.send_message(request)
        )

        # Mark session as initialized with capabilities
        if "result" in response:
            capabilities = response["result"].get("capabilities", {})
            self.session_manager.mark_initialized(session_id, capabilities)

            # Log what we got
            tools_cap = capabilities.get("tools", {})
            logger.info(f"Initialize complete - capabilities: {list(capabilities.keys())}")

        return response

    async def handle_sse(self, request):
        """Handle SSE connection for server-sent events."""
        from aiohttp import web

        # Get or create session
        incoming_session_id = request.headers.get("Mcp-Session-Id")
        session_id = self.session_manager.get_or_create_session(incoming_session_id)

        response = web.StreamResponse()
        response.headers['Content-Type'] = 'text/event-stream'
        response.headers['Cache-Control'] = 'no-cache'
        response.headers['Connection'] = 'keep-alive'
        response.headers['Mcp-Session-Id'] = session_id
        await response.prepare(request)

        try:
            # Send initial session event
            await response.write(f"event: session\ndata: {json.dumps({'session_id': session_id})}\n\n".encode())

            while True:
                await asyncio.sleep(30)
                await response.write(b"event: ping\ndata: {}\n\n")
        except asyncio.CancelledError:
            pass

        return response

    async def handle_health(self, request):
        """Health check endpoint."""
        from aiohttp import web

        is_healthy = self.mcp_process.process and self.mcp_process.process.poll() is None
        active_sessions = len(self.session_manager.sessions)

        return web.json_response({
            "status": "healthy" if is_healthy else "unhealthy",
            "obs_host": self.mcp_process.obs_host,
            "obs_port": self.mcp_process.obs_port,
            "active_sessions": active_sessions,
            "protocol": "mcp-streamable-http",
            "version": "2024-11-05",
        })

    @staticmethod
    def _add_cors_headers(response):
        """Add CORS headers for Docker container access."""
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Mcp-Session-Id'
        response.headers['Access-Control-Expose-Headers'] = 'Mcp-Session-Id'
        return response

    async def handle_options(self, request):
        """Handle CORS preflight requests."""
        from aiohttp import web
        response = web.Response()
        return self._add_cors_headers(response)

    async def start(self):
        """Start the HTTP server."""
        from aiohttp import web
        from aiohttp.web import middleware

        @middleware
        async def cors_middleware(request, handler):
            """Add CORS headers to all responses."""
            if request.method == 'OPTIONS':
                response = web.Response()
            else:
                response = await handler(request)
            return self._add_cors_headers(response)

        app = web.Application(middlewares=[cors_middleware])
        app.router.add_post("/mcp", self.handle_mcp_request)
        app.router.add_get("/mcp/sse", self.handle_sse)
        app.router.add_get("/health", self.handle_health)
        app.router.add_options("/mcp", self.handle_options)

        self._runner = web.AppRunner(app)
        await self._runner.setup()

        self._server = web.TCPSite(self._runner, self.host, self.port)
        await self._server.start()

        logger.info(f"HTTP server started at http://{self.host}:{self.port}")
        logger.info(f"MCP endpoint: http://localhost:{self.port}/mcp")
        logger.info(f"Docker endpoint: http://host.docker.internal:{self.port}/mcp")
        logger.info(f"Protocol: MCP Streamable HTTP (2024-11-05)")

    async def stop(self):
        """Stop the HTTP server."""
        if self._runner:
            await self._runner.cleanup()
            self._runner = None
            self._server = None


async def main_async(args):
    """Async main function."""
    # Create MCP process
    mcp_process = MCPStdioProcess(
        obs_host=args.obs_host,
        obs_port=args.obs_port,
        obs_password=args.obs_password or "",
    )

    # Start MCP process (sync)
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, mcp_process.start)

    # Check if process is still running
    if mcp_process.process.poll() is not None:
        logger.error("agentic-obs process terminated unexpectedly")
        return 1

    # Create and start HTTP server
    http_server = MCPHTTPServer(mcp_process, host=args.host, port=args.port)
    await http_server.start()

    logger.info("=" * 50)
    logger.info("OBS MCP HTTP proxy is running")
    logger.info(f"OBS WebSocket: {args.obs_host}:{args.obs_port}")
    logger.info(f"MCP HTTP: http://localhost:{args.port}/mcp")
    logger.info("Press Ctrl+C to stop")
    logger.info("=" * 50)

    # Wait for shutdown signal
    try:
        while True:
            await asyncio.sleep(1)
            if mcp_process.process.poll() is not None:
                logger.error("agentic-obs process terminated")
                break
    except asyncio.CancelledError:
        pass
    finally:
        await http_server.stop()
        mcp_process.stop()

    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Run OBS MCP server (agentic-obs) with HTTP transport"
    )
    parser.add_argument("--port", type=int, default=8889, help="HTTP port (default: 8889)")
    parser.add_argument("--host", default="0.0.0.0", help="HTTP host (default: 0.0.0.0)")
    parser.add_argument("--obs-host", default="localhost", help="OBS WebSocket host (default: localhost)")
    parser.add_argument("--obs-port", default="4455", help="OBS WebSocket port (default: 4455)")
    parser.add_argument("--obs-password", default="", help="OBS WebSocket password")
    args = parser.parse_args()

    logger.info("Starting OBS MCP HTTP proxy...")

    # Check if binary exists
    if not AGENTIC_OBS_BIN.exists():
        logger.error(f"agentic-obs binary not found: {AGENTIC_OBS_BIN}")
        logger.error("Build it with: cd external/agentic-obs && go build -o agentic-obs.exe .")
        sys.exit(1)

    # Run async main
    try:
        exit_code = asyncio.run(main_async(args))
        sys.exit(exit_code)
    except KeyboardInterrupt:
        logger.info("Shutting down...")
        sys.exit(0)


if __name__ == "__main__":
    main()
