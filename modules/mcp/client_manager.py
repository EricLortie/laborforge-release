"""
MCP Client Manager - Connection pooling and session management for MCP servers.

This module provides a robust connection manager for Model Context Protocol servers,
handling connection pooling, health checks, automatic reconnection, and session lifecycle.

Architecture:
- Connection pooling per MCP server instance
- Health monitoring with automatic reconnection
- Thread-safe operations for concurrent access
- Graceful degradation on connection failures
- Support for stdio, SSE, and HTTP transports
"""

import asyncio
import logging
import httpx
import threading
from typing import Dict, Optional, List, Any, AsyncContextManager, Tuple
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
from enum import Enum
import traceback as _traceback
import time as _time

import json as _json
import os as _os

import anyio
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamablehttp_client
import mcp.types as mcp_types
from mcp.shared.message import SessionMessage
from pydantic import AnyUrl
from sqlalchemy.orm import Session

from modules.models import MCPServerInstance, MCPServerDefinition, MCPDiscoveredTool, LogEntry
from modules.database import SessionLocal
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.mcp.constants import MCPServerStatus

# Import quota management for action point enforcement
from modules.resource_management.action_costs import get_action_cost_service
from modules.resource_management.quota_manager import QuotaManager

logger = logging.getLogger(__name__)


def _is_method_not_found(exc: BaseException) -> bool:
    """Return True if an exception represents a JSON-RPC `Method not found`.

    MCP treats `resources` and `prompts` as optional server capabilities.
    Servers that don't implement them return code -32601 (Method not found),
    which surfaces here as an ``McpError`` whose string representation is
    exactly ``"Method not found"``. Those should be logged at debug, not
    error, to keep the stream quiet.
    """
    try:
        message = str(exc) if exc is not None else ""
    except Exception:
        message = ""
    if "Method not found" in message:
        return True
    # mcp.shared.exceptions.McpError carries a JSON-RPC error payload with a
    # `code` attribute; -32601 is the JSON-RPC spec code for method-not-found.
    code = getattr(exc, "code", None)
    if code == -32601:
        return True
    error = getattr(exc, "error", None)
    if error is not None and getattr(error, "code", None) == -32601:
        return True
    return False


def _is_stream_closed(exc: BaseException) -> bool:
    """Return True if an exception means the stdio MCP transport stream is dead.

    Stdio MCP servers communicate over stdin/stdout pipes managed by anyio
    memory streams. When the child process exits (crash, not-installed binary,
    OOM) or the parent closes its side prematurely, subsequent reads or writes
    raise ``anyio.ClosedResourceError`` or ``anyio.BrokenResourceError``.
    These aren't bugs in our discovery code — they're a transport-layer
    "the server isn't there anymore" signal. Downgrade to a warning so we
    don't pollute the error stream with one entry per discovery cycle for
    every MCP server that's failing to start (observed: 5 entries / 1 h for
    the playwright instance whose binary isn't present in the image).
    """
    fq_name = f"{type(exc).__module__}.{type(exc).__name__}"
    # Match by name so we don't hard-import anyio here.
    return fq_name in {
        "anyio.ClosedResourceError",
        "anyio.BrokenResourceError",
        "anyio.EndOfStream",
        "anyio.IncompleteRead",
    } or fq_name.endswith(".ClosedResourceError")


def _default_mcp_runtime_gateway_url() -> str:
    candidate = (_os.getenv("MCP_RUNTIME_GATEWAY_URL", "http://mcp-runtime:8090") or "").strip()
    return candidate or "http://mcp-runtime:8090"


def _is_explicit_gateway_failure(result: Any) -> bool:
    """Gateway responses without an explicit success flag should not auto-fail."""
    return isinstance(result, dict) and result.get("success") is False


def _merge_internal_mcp_context_into_arguments(
    arguments: Optional[Dict[str, Any]],
    *,
    definition: Optional[MCPServerDefinition],
    server: MCPServerInstance,
    ecosystem_id: Optional[int],
    agent_id: Optional[int],
    user_id: Optional[int],
    conversation_id: Optional[int],
    tool_name: str,
) -> Dict[str, Any]:
    """
    Merge platform tenant context into tool arguments for internal MCP servers.

    Must be used for both stdio and gateway transports. The gateway HTTP path
    previously forwarded raw LLM arguments to the runtime while only setting
    headers/env; many internal tools also require ecosystem_id in kwargs.
    """
    arguments_with_context: Dict[str, Any] = dict(arguments) if arguments else {}
    is_internal_server = definition.is_internal if definition else True
    if is_internal_server:
        if ecosystem_id is not None:
            llm_ecosystem_id = arguments_with_context.get("ecosystem_id")
            if llm_ecosystem_id is not None and llm_ecosystem_id != ecosystem_id:
                logger.warning(
                    "[MCP_CONTEXT_OVERRIDE] LLM passed ecosystem_id=%s but context has %s. "
                    "Using context value. tool=%s agent=%s",
                    llm_ecosystem_id, ecosystem_id, tool_name, agent_id,
                )
            arguments_with_context["ecosystem_id"] = ecosystem_id
        if agent_id is not None:
            llm_agent_id = arguments_with_context.get("agent_id")
            if llm_agent_id is not None and llm_agent_id != agent_id:
                logger.warning(
                    "[MCP_CONTEXT_OVERRIDE] LLM passed agent_id=%s but context has %s. "
                    "Using context value. tool=%s ecosystem=%s",
                    llm_agent_id, agent_id, tool_name, ecosystem_id,
                )
            arguments_with_context["agent_id"] = agent_id
        if user_id is not None and "user_id" not in arguments_with_context:
            arguments_with_context["user_id"] = user_id
        if conversation_id is not None and "conversation_id" not in arguments_with_context:
            arguments_with_context["conversation_id"] = conversation_id
    else:
        logger.debug(
            "[MCP_EXTERNAL] Skipping context injection into tool args for external server %s (tool=%s)",
            server.instance_name,
            tool_name,
        )
    return arguments_with_context


# =============================================================================
# MCP Server Command Security
# =============================================================================

# Whitelisted commands that MCP servers can use
# This prevents arbitrary command execution through server configs
ALLOWED_MCP_COMMANDS = frozenset([
    # Package runners (safe - they execute predefined packages)
    "uv",
    "uvx",
    "npx",
    "npm",
    "node",
    "python",
    "python3",
    # Docker (containerized execution)
    "docker",
    # Direct binaries (platform MCP servers)
    "mcp-server-filesystem",
    "mcp-server-fetch",
    "mcp-server-time",
    "mcp-server-memory",
    "mcp-server-postgres",
    "mcp-server-github",
    "mcp-server-gitlab",
    "mcp-server-slack",
    "mcp-server-google-drive",
    "mcp-server-google-maps",
    "mcp-server-puppeteer",
    "mcp-server-sqlite",
    "mcp-server-sequential-thinking",
    "mcp-server-everything",
    "mcp-server-brave-search",
    "mcp-server-sentry",
    # Globally installed npm MCP servers
    "playwright-mcp",
])

# Blocked argument patterns (prevent command injection via args)
BLOCKED_ARG_PATTERNS = [
    "$(", "`",    # Command substitution
    ";", "&&", "||",  # Command chaining
    "|",          # Piping
    ">", "<",     # Redirection
    "\n", "\r",   # Newlines
    "\\x00",      # Null bytes
]

# Blocked environment variable names (sensitive variables)
BLOCKED_ENV_VARS = frozenset([
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "DYLD_INSERT_LIBRARIES",
    "PATH",  # Don't allow PATH modification
    "HOME",  # Don't allow HOME modification
    "SHELL",
])


# =============================================================================
# Custom Stdio Handler (bypasses MCP library's anyio issues with npx)
# =============================================================================

# Default environment variables to inherit for stdio servers
STDIO_INHERITED_ENV_VARS = ["HOME", "LOGNAME", "PATH", "SHELL", "TERM", "USER", "LANG", "LC_ALL"]


class DirectStdioHandler:
    """
    Custom stdio handler using anyio for compatibility with MCP ClientSession.

    The MCP library's stdio_client has issues with certain subprocess launchers
    (like npx). This handler manages the subprocess lifecycle and provides
    memory streams compatible with ClientSession.

    Important: ClientSession must be used as a context manager (async with)
    to start its internal receive loop before calling initialize().
    """

    def __init__(self, command: str, args: list, env: dict):
        self.command = command
        self.args = args
        self.env = env
        self.process = None
        self._read_stream = None
        self._write_stream = None
        self._read_stream_writer = None
        self._write_stream_reader = None
        self._task_group = None
        self._cancel_scope = None
        self._closed = False
        self._session = None  # Store session reference for cleanup
        self._session_task_group = None  # Store session's task group
        self._stderr_is_pipe = False  # Track if we need to drain stderr

    async def start(self) -> tuple[MemoryObjectReceiveStream, MemoryObjectSendStream]:
        """Start the subprocess and return memory streams compatible with ClientSession."""
        # Create memory object streams for ClientSession
        self._read_stream_writer, self._read_stream = anyio.create_memory_object_stream(0)
        self._write_stream, self._write_stream_reader = anyio.create_memory_object_stream(0)

        # Build environment: inherit safe vars + add custom env
        process_env = {}
        for key in STDIO_INHERITED_ENV_VARS:
            value = _os.environ.get(key)
            if value:
                process_env[key] = value
        process_env.update(self.env)

        # Start subprocess using anyio for compatibility
        # Handle stderr carefully: sys.stderr may be a LoggingProxy without fileno()
        import sys
        import subprocess

        # Try to get a valid stderr for subprocess
        # Priority: sys.stderr (if has fileno) -> sys.__stderr__ -> PIPE
        stderr_target = subprocess.PIPE  # Safe default
        if hasattr(sys.stderr, 'fileno'):
            try:
                sys.stderr.fileno()  # Test if it works
                stderr_target = sys.stderr
            except (AttributeError, OSError, ValueError):
                pass
        if stderr_target is subprocess.PIPE and hasattr(sys, '__stderr__') and sys.__stderr__:
            try:
                sys.__stderr__.fileno()  # Test original stderr
                stderr_target = sys.__stderr__
            except (AttributeError, OSError, ValueError):
                pass

        self._stderr_is_pipe = stderr_target is subprocess.PIPE
        self.process = await anyio.open_process(
            [self.command] + self.args,
            env=process_env if process_env else None,
            stderr=stderr_target
        )

        # Start reader and writer tasks using anyio task group
        self._task_group = anyio.create_task_group()
        await self._task_group.__aenter__()
        self._task_group.start_soon(self._stdout_reader)
        self._task_group.start_soon(self._stdin_writer)
        # Drain stderr if using PIPE to prevent subprocess blocking
        if self._stderr_is_pipe:
            self._task_group.start_soon(self._stderr_drainer)

        return self._read_stream, self._write_stream

    async def create_session(self) -> ClientSession:
        """Create and enter a ClientSession context, returning the initialized session."""
        session = ClientSession(self._read_stream, self._write_stream)

        # Enter session context to start receive loop
        self._session_task_group = anyio.create_task_group()
        await self._session_task_group.__aenter__()
        self._session_task_group.start_soon(session._receive_loop)

        self._session = session
        return session

    async def _stdout_reader(self):
        """Read from subprocess stdout and send to memory stream."""
        from anyio.streams.text import TextReceiveStream
        try:
            buffer = ""
            async with self._read_stream_writer:
                async for chunk in TextReceiveStream(self.process.stdout, encoding='utf-8'):
                    if self._closed:
                        break

                    # Process line-delimited JSON
                    lines = (buffer + chunk).split("\n")
                    buffer = lines.pop()  # Keep incomplete line in buffer

                    for line in lines:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            message = mcp_types.JSONRPCMessage.model_validate_json(line)
                            session_message = SessionMessage(message)
                            await self._read_stream_writer.send(session_message)
                        except Exception as exc:
                            logger.debug(f"Failed to parse JSON-RPC message: {exc}")
                            await self._read_stream_writer.send(exc)
        except anyio.ClosedResourceError:
            pass
        except Exception as e:
            logger.debug(f"Stdout reader error: {e}")

    async def _stdin_writer(self):
        """Read from memory stream and write to subprocess stdin."""
        try:
            async with self._write_stream_reader:
                async for session_message in self._write_stream_reader:
                    if self._closed or not self.process.stdin:
                        break
                    json_str = session_message.message.model_dump_json(
                        by_alias=True, exclude_none=True
                    )
                    await self.process.stdin.send((json_str + "\n").encode('utf-8'))
        except anyio.ClosedResourceError:
            pass
        except Exception as e:
            logger.debug(f"Stdin writer error: {e}")

    async def _stderr_drainer(self):
        """Drain subprocess stderr to prevent blocking when using PIPE."""
        from anyio.streams.text import TextReceiveStream
        try:
            if not self.process.stderr:
                return
            async for chunk in TextReceiveStream(self.process.stderr, encoding='utf-8'):
                if self._closed:
                    break
                # Log stderr output at debug level
                for line in chunk.strip().split('\n'):
                    if line.strip():
                        logger.debug(f"[{self.command}] stderr: {line.strip()}")
        except anyio.ClosedResourceError:
            pass
        except Exception as e:
            logger.debug(f"Stderr drainer error: {e}")

    async def close(self):
        """Clean up subprocess, session, and streams."""
        self._closed = True

        # Exit session task group first (stops receive loop)
        if self._session_task_group:
            try:
                self._session_task_group.cancel_scope.cancel()
                await self._session_task_group.__aexit__(None, None, None)
            except Exception as e:
                logger.debug(f"Error closing session task group: {e}")
            self._session_task_group = None

        # Exit I/O task group (stops reader/writer)
        if self._task_group:
            try:
                self._task_group.cancel_scope.cancel()
                await self._task_group.__aexit__(None, None, None)
            except Exception as e:
                logger.debug(f"Error closing I/O task group: {e}")
            self._task_group = None

        # Terminate process
        if self.process:
            try:
                self.process.terminate()
                # Wait briefly for graceful shutdown
                await anyio.sleep(0.5)
            except Exception as e:
                logger.debug(f"Error terminating process: {e}")

        # Close streams
        try:
            await self._read_stream.aclose()
        except Exception:
            pass
        try:
            await self._write_stream.aclose()
        except Exception:
            pass


def validate_mcp_server_command(
    command: str,
    args: List[str],
    env: Dict[str, str],
    server_id: int,
) -> tuple[bool, Optional[str]]:
    """
    Validate MCP server execution parameters for security.

    This prevents command injection and unauthorized command execution
    by validating the command, arguments, and environment variables
    against security rules.

    Args:
        command: The command to execute
        args: Command arguments
        env: Environment variables
        server_id: Server ID for logging

    Returns:
        Tuple of (is_valid, error_message)
    """
    # Validate command is in whitelist
    command_base = command.split("/")[-1]  # Handle full paths
    if command_base not in ALLOWED_MCP_COMMANDS:
        logger.warning(
            f"MCP server {server_id}: Command '{command}' not in whitelist"
        )
        return False, f"Command '{command}' is not allowed"

    # Validate arguments don't contain injection patterns
    for i, arg in enumerate(args):
        if not isinstance(arg, str):
            return False, f"Argument {i} is not a string"

        for pattern in BLOCKED_ARG_PATTERNS:
            if pattern in arg:
                logger.warning(
                    f"MCP server {server_id}: Blocked pattern '{pattern}' in arg: {arg[:100]}"
                )
                return False, f"Argument contains blocked pattern: {pattern}"

    # Validate environment variables
    for key, value in env.items():
        if not isinstance(key, str) or not isinstance(value, str):
            return False, f"Environment variable {key} has invalid type"

        if key.upper() in BLOCKED_ENV_VARS:
            logger.warning(
                f"MCP server {server_id}: Blocked env var: {key}"
            )
            return False, f"Environment variable '{key}' is not allowed"

        # Check for injection in env values
        for pattern in BLOCKED_ARG_PATTERNS:
            if pattern in value:
                logger.warning(
                    f"MCP server {server_id}: Blocked pattern in env {key}"
                )
                return False, f"Environment variable '{key}' contains blocked pattern"

    return True, None

# -----------------------------------------------------------------------------
# Error summarization (make TaskGroup/ExceptionGroup actionable)
# -----------------------------------------------------------------------------

def _flatten_exceptions(exc: BaseException) -> List[BaseException]:
    """
    Flatten ExceptionGroup/BaseExceptionGroup into leaf exceptions.

    This matters because network failures in httpx/anyio often surface as:
    "unhandled errors in a TaskGroup (1 sub-exception)" which hides the real cause.
    """
    # Python 3.11+: ExceptionGroup derives from BaseExceptionGroup
    group_excs = getattr(exc, "exceptions", None)
    if group_excs and isinstance(group_excs, (list, tuple)):
        flat: List[BaseException] = []
        for inner in group_excs:
            if isinstance(inner, BaseException):
                flat.extend(_flatten_exceptions(inner))
        return flat
    return [exc]


def _summarize_exception_for_logs(exc: BaseException, *, max_causes: int = 3) -> Dict[str, Any]:
    """
    Produce a stable, compact, actionable summary for logs/details.
    """
    leaf = _flatten_exceptions(exc)

    causes: List[Dict[str, str]] = []
    seen = set()
    for e in leaf:
        t = type(e).__name__
        m = str(e).strip()
        key = (t, m)
        if key in seen:
            continue
        seen.add(key)
        if m:
            causes.append({"type": t, "message": m[:500]})
        else:
            causes.append({"type": t, "message": ""})
        if len(causes) >= max_causes:
            break

    raw_msg = str(exc).strip()
    top_type = type(exc).__name__

    # Heuristic classification (helps UI + operators)
    haystack = " ".join([raw_msg] + [c["message"] for c in causes]).lower()
    classification = "unknown"
    if any(s in haystack for s in ["name or service not known", "temporary failure in name resolution", "getaddrinfo", "nodename nor servname provided"]):
        classification = "dns_failure"
    elif any(s in haystack for s in ["connection refused", "errno 111", "winerror 10061"]):
        classification = "connection_refused"
    elif "timed out" in haystack or "timeout" in haystack:
        classification = "timeout"
    elif any(s in haystack for s in ["connection reset", "errno 104", "winerror 10054"]):
        classification = "connection_reset"
    elif any(s in haystack for s in ["ssl", "tls", "certificate", "cert"]):
        classification = "tls_error"
    elif "invalid host header" in haystack:
        classification = "host_header_blocked"

    return {
        "type": top_type,
        "message": raw_msg[:500] if raw_msg else "",
        "classification": classification,
        "causes": causes,
    }

# Throttle repeated connection warnings so the Logging UI stays usable.
# Keyed by (server_id, message_prefix). Stored in-process.
_MCP_WARNING_THROTTLE: Dict[tuple, float] = {}
_MCP_WARNING_THROTTLE_SECONDS = 30.0

# =============================================================================
# Retry Configuration for Transient Connection Failures
# =============================================================================
# These error classifications are transient and should be retried with backoff.
# DNS failures during startup, connection refused while services are starting,
# and timeouts during high load are all recoverable.
RETRYABLE_ERROR_CLASSIFICATIONS = frozenset([
    "dns_failure",        # Docker DNS not yet registered
    "connection_refused", # Service starting up
    "connection_reset",   # Transient network issue
    "timeout",            # Service overloaded or slow startup
])

# Retry configuration - all values configurable via environment variables
def _safe_int_env(name: str, default: int) -> int:
    """Get an integer from environment variable with fallback to default."""
    val = _os.getenv(name, "")
    if not val:
        return default
    try:
        return int(val)
    except ValueError:
        return default


def _safe_float_env(name: str, default: float) -> float:
    """Get a float from environment variable with fallback to default."""
    val = _os.getenv(name, "")
    if not val:
        return default
    try:
        return float(val)
    except ValueError:
        return default


# Total attempts = 1 + retries. Default: 3 retries = 4 total attempts
MCP_CONNECTION_MAX_RETRIES = _safe_int_env("MCP_CONNECTION_MAX_RETRIES", 3)
# Extra retries granted while the process is still in its startup grace
# window. Docker DNS registration for newly-started MCP containers can
# lag well past the 15-second budget that the steady-state retry curve
# (3 retries, base 1s, ×2 backoff, cap 10s) allows for. During the
# 4-day May 2026 run, 27 of 64 mcp_get_registry_stats calls failed with
# "DNS lookup failed for MCP server 19" while mcp-management was
# coming up; DNS resolved cleanly a few seconds later. With the
# startup-period bonus we get to 8 total retries (~70s budget) during
# the seed-time race, then fall back to 3 once the stack is stable.
MCP_CONNECTION_STARTUP_MAX_RETRIES = _safe_int_env(
    "MCP_CONNECTION_STARTUP_MAX_RETRIES", 8
)
# Initial delay in seconds before first retry
MCP_CONNECTION_BASE_DELAY = _safe_float_env("MCP_CONNECTION_BASE_DELAY", 1.0)
# Maximum delay cap for exponential backoff
MCP_CONNECTION_MAX_DELAY = _safe_float_env("MCP_CONNECTION_MAX_DELAY", 10.0)
# Exponential backoff multiplier
MCP_CONNECTION_BACKOFF_FACTOR = _safe_float_env("MCP_CONNECTION_BACKOFF_FACTOR", 2.0)
# Seconds to log connection failures at DEBUG level during startup
MCP_STARTUP_GRACE_PERIOD = _safe_float_env("MCP_STARTUP_GRACE_PERIOD", 90.0)


async def _retry_with_backoff(
    coro_factory,
    server_id: int,
    url: str,
    max_retries: int = MCP_CONNECTION_MAX_RETRIES,
    base_delay: float = MCP_CONNECTION_BASE_DELAY,
    max_delay: float = MCP_CONNECTION_MAX_DELAY,
    backoff_factor: float = MCP_CONNECTION_BACKOFF_FACTOR,
):
    """
    Retry a coroutine with exponential backoff for transient errors.

    Args:
        coro_factory: Callable that returns a new coroutine for each attempt
        server_id: Server ID for logging
        url: URL being connected to (for logging)
        max_retries: Maximum number of retry attempts
        base_delay: Initial delay between retries
        max_delay: Maximum delay between retries
        backoff_factor: Multiplier for exponential backoff

    Returns:
        Result of the successful coroutine

    Raises:
        The last exception if all retries are exhausted
    """
    last_exception = None
    delay = base_delay

    for attempt in range(max_retries + 1):
        try:
            return await coro_factory()
        except Exception as e:
            last_exception = e

            # Classify the error
            summary = _summarize_exception_for_logs(e)
            classification = summary.get("classification", "unknown")

            # Only retry transient errors
            if classification not in RETRYABLE_ERROR_CLASSIFICATIONS:
                logger.debug(
                    "MCP connection error is not retryable [server_id=%d, url=%s, classification=%s]",
                    server_id, url, classification
                )
                raise

            # Check if we have retries left
            if attempt >= max_retries:
                logger.warning(
                    "MCP connection failed after %d attempts [server_id=%d, url=%s, classification=%s]",
                    attempt + 1, server_id, url, classification
                )
                raise

            # Log retry attempt
            logger.info(
                "MCP connection failed (attempt %d/%d), retrying in %.1fs [server_id=%d, url=%s, classification=%s]",
                attempt + 1, max_retries + 1, delay, server_id, url, classification
            )

            # Wait before retry
            await asyncio.sleep(delay)

            # Exponential backoff with cap
            delay = min(delay * backoff_factor, max_delay)

    # Should not reach here, but just in case
    raise last_exception or ConnectionError(f"Failed to connect to MCP server {server_id}")


def _throttle_across_processes(key: str, ttl_seconds: int) -> bool:
    """
    Best-effort cross-process throttle using Redis (falls back to per-process throttle).

    Returns True if the caller should log now, False if it should skip.
    """
    try:
        from modules.tools.tool_cache import ToolCache

        redis_client = ToolCache.get_redis_client()
        if not redis_client:
            return True

        # SET key NX EX ttl : only one process wins per ttl window
        result = redis_client.set(key, "1", nx=True, ex=ttl_seconds)
        return bool(result)
    except Exception:
        return True


def get_mcp_oauth_token(server: MCPServerInstance, db: Session) -> Optional[str]:
    """
    Get OAuth access token for an MCP server instance if it uses OAuth authentication.

    This function checks if the server's definition requires OAuth and retrieves
    the access token, triggering a refresh if needed.

    Args:
        server: MCP server instance
        db: Database session

    Returns:
        OAuth access token string, or None if server doesn't use OAuth or token unavailable
    """
    try:
        # Check if server definition uses OAuth
        definition = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.id == server.definition_id
        ).first()

        if not definition or definition.auth_type != 'oauth':
            return None

        # Check OAuth status
        if server.oauth_status not in ['authenticated', 'expired']:
            logger.debug(
                f"MCP server {server.id} OAuth status is '{server.oauth_status}', "
                f"cannot retrieve token"
            )
            return None

        # Use MCPOAuthService to get the token
        from modules.mcp.oauth_service import MCPOAuthService

        service = MCPOAuthService(db)

        # Check if token is expiring soon (within 5 minutes)
        if service.is_token_expiring_soon(server, threshold_minutes=5):
            logger.info(f"OAuth token for MCP server {server.id} expiring soon, triggering refresh")
            # Trigger async refresh - run in event loop if available
            try:
                import asyncio
                try:
                    loop = asyncio.get_running_loop()
                    # We have a running loop - schedule refresh task for background execution
                    from modules.tasks.mcp_oauth_tasks import refresh_mcp_oauth_tokens
                    refresh_mcp_oauth_tokens.delay(server.id)
                except RuntimeError:
                    # No running event loop - safe to use asyncio.run()
                    asyncio.run(service.refresh_tokens(server))
            except Exception as refresh_error:
                logger.warning(
                    f"Failed to refresh OAuth token for MCP server {server.id}: {refresh_error}"
                )

        # Get the access token
        access_token = service.get_access_token(server)

        if access_token:
            logger.debug(f"Retrieved OAuth access token for MCP server {server.id}")

            # SEC-021: Audit OAuth token retrieval
            try:
                from modules.security.audit_service import SecurityAudit, SecurityEventType
                import hashlib

                # Create token hash for tracking (don't log actual token)
                token_hash = hashlib.sha256(access_token.encode()).hexdigest()[:16]

                SecurityAudit.log_sync(
                    event_type=SecurityEventType.OAUTH_TOKEN_RETRIEVED,
                    db=db,
                    ecosystem_id=server.ecosystem_id,
                    resource_type="mcp_server",
                    resource_id=server.id,
                    details={
                        "server_name": definition.name if definition else None,
                        "provider": definition.oauth_provider.name if definition and definition.oauth_provider else None,
                        "token_hash": token_hash,
                    }
                )
            except Exception as audit_error:
                logger.debug(f"Failed to log OAuth token retrieval audit: {audit_error}")

            return access_token
        else:
            logger.warning(f"No OAuth access token available for MCP server {server.id}")
            return None

    except Exception as e:
        logger.error(f"Error getting OAuth token for MCP server {server.id}: {e}")
        return None


def get_mcp_auth_headers(server: MCPServerInstance, db: Session) -> Dict[str, str]:
    """Get authentication headers for an MCP server based on its auth type.

    Dispatches to the registered `AuthMinter` for the definition's auth_type
    (see `modules/mcp/auth_minters.py`). Supports `oauth` (bearer token from
    cached OAuth store), `shared_secret_jwt` (HS-family JWT signed from the
    instance's secrets dict, claims driven by the manifest's
    `capability_metadata.auth_config.jwt` block), `api_key` (alias for the
    JWT path), and `none`/`static` (no headers). New auth types are added
    by registering a minter, not by editing this function.
    """
    # Local import to keep client_manager free of import-cycle risk; minters
    # need `get_mcp_oauth_token` from this module for the OAuth path.
    from modules.mcp.auth_minters import mint_auth_headers

    return mint_auth_headers(server, db)


def get_mcp_server_secrets(server: MCPServerInstance, db: Session) -> Dict[str, str]:
    """
    Get secrets for an MCP server instance using the secrets provider system.

    Priority:
    1. For OAuth servers: Return empty dict (OAuth handled via headers)
    2. Try to get secrets from the SecretsProviderFactory (new system)
    3. Fall back to server.secrets JSON column (legacy)

    Args:
        server: MCP server instance
        db: Database session

    Returns:
        Dictionary of secret key-value pairs
    """
    secrets = {}
    # Platform-wide servers have ecosystem_id=NULL; never use 0 (breaks FK + tenant lookup).
    ecosystem_id = server.ecosystem_id or 1

    # Check if this is an OAuth server - OAuth uses headers, not secrets dict
    try:
        definition = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.id == server.definition_id
        ).first()

        if definition and definition.auth_type == 'oauth':
            # For OAuth servers, we don't pass secrets in the traditional way
            # The OAuth token is passed via Authorization header instead
            logger.debug(
                f"MCP server {server.id} uses OAuth authentication - "
                f"secrets handled via Authorization header"
            )
            return {}
    except Exception as e:
        logger.debug(f"Could not check OAuth status: {e}")

    try:
        # Try the new secrets provider system
        from modules.providers.secrets import SecretsProviderFactory

        provider = SecretsProviderFactory.get_provider(ecosystem_id, db)
        provider_secrets = provider.get_mcp_credentials(server.id)

        if provider_secrets:
            logger.debug(
                f"Retrieved {len(provider_secrets)} secrets from provider "
                f"for MCP server {server.id}"
            )
            return provider_secrets

    except Exception as e:
        logger.debug(f"Secrets provider not available, using legacy: {e}")

    # Fall back to legacy secrets in server.secrets column
    if server.secrets:
        logger.debug(f"Using legacy secrets for MCP server {server.id}")
        return dict(server.secrets)

    return secrets


# =============================================================================
# MCP Error Rate Limiting
# =============================================================================
# Prevents spamming the same error repeatedly in logs and database.
# Key: (server_id, message_prefix) -> last_logged_time
_mcp_error_cache: Dict[tuple, float] = {}
_MCP_ERROR_RATE_LIMIT_SECONDS = 60  # Don't log same error more than once per minute


# =============================================================================
# Quota Exhaustion Circuit Breaker
# =============================================================================
# Caches agents with exhausted quotas to avoid repeated database lookups.
# Key: agent_id -> (exhausted_at, retry_after_seconds)
_quota_exhausted_cache: Dict[int, tuple[float, int]] = {}
_QUOTA_CIRCUIT_BREAKER_DEFAULT_SECONDS = 300  # 5 minutes default


def _check_quota_circuit_breaker(agent_id: int) -> Optional[Dict[str, Any]]:
    """
    Check if an agent's quota is known to be exhausted (circuit breaker).

    Returns early rejection if the agent is in the exhausted cache and
    the retry period hasn't elapsed. This prevents repeated database
    lookups for agents that are known to be exhausted.

    Args:
        agent_id: Agent ID to check

    Returns:
        None if not in cache or retry period elapsed (proceed with normal check)
        Dict with error info if agent is still in exhausted state
    """
    if agent_id not in _quota_exhausted_cache:
        return None

    exhausted_at, retry_after = _quota_exhausted_cache[agent_id]
    now = _time.time()
    elapsed = now - exhausted_at

    if elapsed >= retry_after:
        # Retry period elapsed, remove from cache and allow check
        del _quota_exhausted_cache[agent_id]
        return None

    # Still in exhausted state
    remaining = int(retry_after - elapsed)
    return {
        "allowed": False,
        "reason": f"Quota exhausted (circuit breaker). Retry in {remaining}s",
        "cost": 0,
        "exempt": False,
        "circuit_breaker": True,
        "retry_after_seconds": remaining
    }


def _record_quota_exhausted(agent_id: int, retry_after: int = None) -> None:
    """
    Record that an agent's quota is exhausted for circuit breaker.

    Args:
        agent_id: Agent ID that is exhausted
        retry_after: Seconds until quota might be available (from quota check)
    """
    retry = retry_after if retry_after else _QUOTA_CIRCUIT_BREAKER_DEFAULT_SECONDS
    _quota_exhausted_cache[agent_id] = (_time.time(), retry)

    # Cleanup old entries periodically
    if len(_quota_exhausted_cache) > 500:
        now = _time.time()
        _quota_exhausted_cache.clear()  # Simple cleanup - just clear all on overflow


# =============================================================================
# Optional-capability negative cache (resources/list, prompts/list)
# =============================================================================
# `resources` and `prompts` are OPTIONAL MCP capabilities. Servers that don't
# implement them answer list_resources()/list_prompts() with JSON-RPC
# "Method not found" (-32601) — e.g. the Liminal game server exposes 254 tools
# but no resources. The periodic discovery sweep called both on EVERY server on
# EVERY pass, so each pass paid a wasted MCP round-trip and the upstream server
# logged (and CPU-spent formatting) an McpException. Once we observe
# "Method not found" for a (server_id, method) we remember it for a TTL and
# skip the call entirely. Self-healing: the entry expires, so a server that
# later adds the capability is rediscovered. Per-process (like
# _quota_exhausted_cache); each worker learns once per TTL.
# Key: (server_id, method) -> expiry_epoch_seconds
_method_unsupported_cache: Dict[Tuple[int, str], float] = {}


def _optional_method_unsupported_ttl() -> int:
    """TTL (seconds) for the optional-capability negative cache. Tool/resource
    capability sets change rarely, so a long default is fine; override via
    MCP_OPTIONAL_METHOD_UNSUPPORTED_TTL."""
    try:
        return int((_os.getenv("MCP_OPTIONAL_METHOD_UNSUPPORTED_TTL") or "3600").strip() or "3600")
    except ValueError:
        return 3600


def _is_optional_method_unsupported(server_id: int, method: str) -> bool:
    """True if this server is known (within TTL) not to implement an optional
    MCP method, so the caller can skip the round-trip."""
    expiry = _method_unsupported_cache.get((server_id, method))
    if expiry is None:
        return False
    if _time.time() >= expiry:
        _method_unsupported_cache.pop((server_id, method), None)
        return False
    return True


def _record_optional_method_unsupported(server_id: int, method: str) -> None:
    """Remember that a server returned Method-not-found for an optional method."""
    _method_unsupported_cache[(server_id, method)] = _time.time() + _optional_method_unsupported_ttl()
    # Bounded cleanup — these keys are few (servers × 2 methods) but guard anyway.
    if len(_method_unsupported_cache) > 2000:
        _method_unsupported_cache.clear()


def _clear_quota_circuit_breaker(agent_id: int) -> None:
    """Clear circuit breaker for an agent (e.g., when quota is restored)."""
    _quota_exhausted_cache.pop(agent_id, None)


def _should_log_mcp_error(server_id: int, message: str) -> bool:
    """
    Check if this MCP error should be logged based on rate limiting.

    Returns True if we should log, False if this is a duplicate within the rate limit window.
    """
    global _mcp_error_cache

    # Create a cache key from server_id and first 100 chars of message
    # This groups similar errors together
    message_prefix = message[:100] if message else ""
    cache_key = (server_id, message_prefix)

    now = _time.time()
    last_logged = _mcp_error_cache.get(cache_key)

    if last_logged and (now - last_logged) < _MCP_ERROR_RATE_LIMIT_SECONDS:
        # Already logged this error recently, skip
        return False

    # Update cache and allow logging
    _mcp_error_cache[cache_key] = now

    # Cleanup old entries periodically (keep cache from growing unbounded)
    if len(_mcp_error_cache) > 1000:
        cutoff = now - _MCP_ERROR_RATE_LIMIT_SECONDS * 2
        _mcp_error_cache = {k: v for k, v in _mcp_error_cache.items() if v > cutoff}

    return True


def log_mcp_error(
    server_id: int,
    ecosystem_id: Optional[int],
    message: str,
    error: Optional[Exception] = None,
    level: str = "ERROR",
    details: Optional[Dict[str, Any]] = None,
    tb: Optional[str] = None,
):
    """
    Log MCP error to both Python logger and database for /logging visibility.

    Includes rate limiting to prevent spamming the same error repeatedly.
    Same server + message combination will only be logged once per 60 seconds.

    Args:
        server_id: MCP server instance ID
        ecosystem_id: Ecosystem ID (None for platform-wide servers)
        message: Error message
        error: Optional exception
        level: Log level (ERROR, WARNING, etc.)

    LOGICAL SECTIONS (205 lines):
    1. Ecosystem ID Normalization (lines ~326-332) - Sanitize FK value
    2. Context Enrichment (lines ~336-372) - Look up server/definition details
    3. Message Prefix Building (lines ~374-389) - Structured log prefix
    4. Python Logger Output (lines ~391-403) - Log to Python logger
    5. LogEntry Construction (lines ~405-475) - Build database log entry
    6. DetailedLogContext Persistence (lines ~477-502) - Store traceback
    7. Error Handling & Cleanup (lines ~504-510) - Handle DB errors
    """
    # =============================================================
    # SECTION 0: RATE LIMITING
    # Prevent spamming the same error repeatedly
    # =============================================================
    if not _should_log_mcp_error(server_id, message):
        # This error was logged recently, skip to avoid spam
        return

    # =============================================================
    # SECTION 1: ECOSYSTEM ID NORMALIZATION
    # Sanitize ecosystem_id to avoid FK violations
    # =============================================================
    # Normalize ecosystem_id: never write 0 / negatives (would violate FK to ecosystems).
    if ecosystem_id is not None:
        try:
            eco_int = int(ecosystem_id)
            ecosystem_id = eco_int if eco_int > 0 else None
        except Exception:
            ecosystem_id = None

    # =============================================================
    # SECTION 2: CONTEXT ENRICHMENT
    # Look up server/definition details for rich logging
    # =============================================================
    # Also log to database for /logging visibility
    try:
        db = SessionLocal()
        try:
            # Enrich the UI-visible message with server + tool identifiers so operators don't
            # need to click into "Details" to know what broke.
            tool_name: Optional[str] = None
            url: Optional[str] = None
            transport: Optional[str] = None
            instance_name: Optional[str] = None
            definition_name: Optional[str] = None
            definition_display_name: Optional[str] = None
            effective_ecosystem_id: Optional[int] = ecosystem_id

            if isinstance(details, dict):
                tool_name = details.get("tool_name") or None
                url = details.get("url") or None
                transport = details.get("transport") or None

            try:
                server = db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                if server:
                    instance_name = server.instance_name
                    effective_ecosystem_id = effective_ecosystem_id or server.ecosystem_id
                    cfg = server.connection_config if isinstance(server.connection_config, dict) else {}
                    url = url or cfg.get("url")
                    transport = transport or cfg.get("transport") or cfg.get("transport_type")

                    definition = (
                        db.query(MCPServerDefinition)
                        .filter(MCPServerDefinition.id == server.definition_id)
                        .first()
                    )
                    if definition:
                        definition_name = definition.name
                        definition_display_name = definition.display_name
            except Exception:
                # Best-effort enrichment only.
                pass

            # =============================================================
            # SECTION 3: MESSAGE PREFIX BUILDING
            # Build structured log prefix with identifiers
            # =============================================================
            server_label = definition_name or definition_display_name or instance_name or f"server-{server_id}"
            eco_label = str(effective_ecosystem_id) if effective_ecosystem_id else "platform"
            prefix_parts: List[str] = [f"server={server_label}", f"id={server_id}", f"eco={eco_label}"]
            if instance_name and instance_name != server_label:
                prefix_parts.append(f"instance={instance_name}")
            if url:
                prefix_parts.append(f"url={str(url)[:300]}")
            if transport:
                prefix_parts.append(f"transport={str(transport)[:50]}")
            if tool_name:
                prefix_parts.append(f"tool={str(tool_name)[:200]}")

            if message.strip().startswith("MCP("):
                message_to_store = message
            else:
                message_to_store = f"MCP({', '.join(prefix_parts)}) {message}"

            # =============================================================
            # SECTION 4: PYTHON LOGGER OUTPUT
            # Log to Python logger for container visibility
            # =============================================================
            # Log to Python logger too (use enriched message so container logs are actionable).
            log_message = message_to_store
            if error:
                log_message += f": {str(error)}"

            if level == "CRITICAL":
                logger.critical(log_message, exc_info=error is not None)
            elif level == "ERROR":
                logger.error(log_message, exc_info=error is not None)
            elif level == "WARNING":
                logger.warning(log_message, exc_info=error is not None)
            else:
                logger.info(log_message)

            # =============================================================
            # SECTION 5: LOGENTRY CONSTRUCTION
            # Build database log entry with full context
            # =============================================================
            import uuid
            import logging as _logging

            # LogEntry.level is numeric (10/20/30/40/50). Map string levels to ints.
            level_upper = (level or "ERROR").upper()
            level_map = {
                "DEBUG": _logging.DEBUG,
                "INFO": _logging.INFO,
                "WARNING": _logging.WARNING,
                "WARN": _logging.WARNING,
                "ERROR": _logging.ERROR,
                "CRITICAL": _logging.CRITICAL,
            }
            numeric_level = level_map.get(level_upper, _logging.ERROR)

            log_id = str(uuid.uuid4())
            level_upper = (level or "ERROR").upper()
            severity_map = {
                "DEBUG": "low",
                "INFO": "low",
                "WARNING": "medium",
                "WARN": "medium",
                "ERROR": "high",
                "CRITICAL": "critical",
            }
            severity = severity_map.get(level_upper, "high")

            # Minimal redaction for tool args / headers-like payloads
            def _redact(d: Any) -> Any:
                if not isinstance(d, dict):
                    return d
                redacted: Dict[str, Any] = {}
                for k, v in d.items():
                    key = str(k).lower()
                    if any(s in key for s in ["api_key", "apikey", "token", "password", "secret", "authorization"]):
                        redacted[k] = "[REDACTED]"
                    else:
                        redacted[k] = v
                return redacted

            detail_payload = _redact(details) if details else {}

            log_entry = LogEntry(
                log_id=log_id,
                timestamp=datetime.now(timezone.utc),
                level=numeric_level,
                message=message_to_store,
                logger="mcp.client_manager",
                category="mcp",
                severity=severity,
                error_type=type(error).__name__ if error else None,
                ecosystem_id=effective_ecosystem_id,
                log_scope="ecosystem" if effective_ecosystem_id else "multi_ecosystem",
                tenant_isolated=bool(effective_ecosystem_id),
                has_details=bool(error) or bool(detail_payload) or bool(tb),
                context={
                    "source": f"mcp.server.{server_id}",
                    "server_id": server_id,
                    "server_label": server_label,
                    "instance_name": instance_name,
                    "definition_name": definition_name,
                    "definition_display_name": definition_display_name,
                    "url": url,
                    "transport": transport,
                    "tool_name": tool_name,
                    "level": level_upper,
                    "error_details": str(error) if error else None,
                    **(detail_payload or {}),
                }
            )
            db.add(log_entry)

            # =============================================================
            # SECTION 6: DETAILEDLOGCONTEXT PERSISTENCE
            # Store traceback and full details for UI drawer
            # =============================================================
            # Persist full detail payload + traceback for the UI "Details" drawer.
            if log_entry.has_details:
                from modules.models import DetailedLogContext
                if tb is None and error is not None:
                    tb = _traceback.format_exc()
                db.add(
                    DetailedLogContext(
                        log_id=log_id,
                        detailed_context={
                            "message": message_to_store,
                            "server_id": server_id,
                            "ecosystem_id": effective_ecosystem_id,
                            "server_label": server_label,
                            "instance_name": instance_name,
                            "definition_name": definition_name,
                            "definition_display_name": definition_display_name,
                            "url": url,
                            "transport": transport,
                            "tool_name": tool_name,
                            "details": detail_payload or {},
                            "error_type": type(error).__name__ if error else None,
                            "error": str(error) if error else None,
                        },
                        traceback=tb,
                    )
                )

            # =============================================================
            # SECTION 7: ERROR HANDLING & CLEANUP
            # Handle database errors gracefully
            # =============================================================
            db.commit()
        except Exception as db_error:
            logger.warning(f"Failed to log MCP error to database: {db_error}")
        finally:
            db.close()
    except Exception:
        pass  # Don't fail if database logging fails


class TransportType(str, Enum):
    """Supported MCP transport types."""
    STDIO = "stdio"
    SSE = "sse"
    HTTP = "http"
    STREAMABLE_HTTP = "streamable-http"
    GATEWAY = "gateway"  # MCP Runtime Gateway (Node.js HTTP proxy for stdio servers)


def _resolve_sdk_transport_type(
    transport_type: "TransportType",
    definition: Optional["MCPServerDefinition"],
    url: Optional[str],
) -> "TransportType":
    """
    Normalize legacy transport metadata to the SDK transport we should use.

    LaborForge's internal MCP containers now serve streamable HTTP at `/mcp`,
    but many seeded definitions still say `sse`. Keep external/user-scoped SSE
    behavior intact while routing internal platform MCPs through the correct SDK.
    """
    raw_url = (url or "").strip().lower()
    if (
        transport_type == TransportType.SSE
        and definition is not None
        and getattr(definition, "is_internal", False)
        and "/mcp" in raw_url
    ):
        return TransportType.STREAMABLE_HTTP
    return transport_type


class ConnectionStatus(str, Enum):
    """Connection status for MCP clients."""
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    ERROR = "error"


@dataclass
class MCPConnection:
    """Represents an active MCP client connection."""
    server_id: int
    session: ClientSession
    status: ConnectionStatus
    last_health_check: datetime
    error_count: int = 0
    last_error: Optional[str] = None
    transport_type: TransportType = TransportType.HTTP
    # Store context manager for proper cleanup (especially for stdio transport)
    _context_manager: Optional[Any] = None

    async def close(self):
        """Properly close the connection and cleanup resources."""
        try:
            if self._context_manager is not None:
                # Support both async context managers (__aexit__) and
                # DirectStdioHandler (close method)
                if hasattr(self._context_manager, 'close'):
                    await self._context_manager.close()
                elif hasattr(self._context_manager, '__aexit__'):
                    await self._context_manager.__aexit__(None, None, None)
                self._context_manager = None
        except Exception as e:
            logger.warning(f"Error closing context manager for server {self.server_id}: {e}")
        # Mark session as closed (best effort)
        self.status = ConnectionStatus.ERROR


class MCPClientManager:
    """
    Manages MCP client connections with pooling, health checks, and automatic recovery.
    
    Features:
    - Connection pooling with configurable limits
    - Automatic health monitoring and reconnection
    - Thread-safe connection access
    - Graceful degradation on failures
    - Support for multiple transport types
    
    Usage:
        manager = MCPClientManager()
        await manager.initialize()
        
        async with manager.get_connection(server_id) as session:
            tools = await session.list_tools()
    """
    
    def __init__(
        self,
        max_connections_per_server: int = 3,
        health_check_interval: int = 60,
        reconnect_delay: int = 5,
        max_retries: int = 3
    ):
        """
        Initialize the MCP Client Manager.
        
        Args:
            max_connections_per_server: Maximum concurrent connections per server
            health_check_interval: Seconds between health checks
            reconnect_delay: Seconds to wait before reconnecting
            max_retries: Maximum reconnection attempts before giving up
        """
        self._connections: Dict[int, List[MCPConnection]] = {}
        # IMPORTANT: ``_connection_locks`` is keyed by server_id and the lock
        # values are bound to whichever event loop first created them. Celery
        # prefork workers run tasks via ``asyncio.run()`` (fresh event loop
        # per task), so a lock cached during a previous task's loop becomes
        # bound-to-different-event-loop on later tasks. We track the bound
        # loop alongside the lock and recreate when the loop changes.
        # Same pattern that PriorityLLMManager and event_bus use.
        self._connection_locks: Dict[int, asyncio.Lock] = {}
        self._connection_lock_loops: Dict[int, asyncio.AbstractEventLoop] = {}
        self._health_check_task: Optional[asyncio.Task] = None
        self._running = False
        self._startup_time = _time.time()  # Track startup for grace period logging

        self.max_connections_per_server = max_connections_per_server
        self.health_check_interval = health_check_interval
        self.reconnect_delay = reconnect_delay
        self.max_retries = max_retries
        
        logger.info("MCPClientManager initialized with max_connections=%d", max_connections_per_server)

    def _in_startup_grace_period(self) -> bool:
        """Check if we're still in the startup grace period for reduced log noise."""
        return (_time.time() - self._startup_time) < MCP_STARTUP_GRACE_PERIOD

    async def initialize(self):
        """Initialize the client manager and start background tasks."""
        if self._running:
            logger.warning("MCPClientManager already running")
            return
        
        self._running = True
        self._health_check_task = asyncio.create_task(self._health_check_loop())
        logger.info("MCPClientManager started with health check interval=%ds", self.health_check_interval)
    
    async def shutdown(self):
        """Gracefully shutdown all connections and background tasks."""
        logger.info("Shutting down MCPClientManager...")
        self._running = False
        
        # Cancel health check task
        if self._health_check_task:
            self._health_check_task.cancel()
            try:
                await self._health_check_task
            except asyncio.CancelledError:
                pass
        
        # Close all connections properly (including stdio subprocess cleanup)
        for server_id, connections in self._connections.items():
            for conn in connections:
                try:
                    await conn.close()
                    logger.debug(f"Closed connection for server {server_id}")
                except Exception as e:
                    logger.error("Error closing connection for server %d: %s", server_id, str(e))
        
        self._connections.clear()
        self._connection_locks.clear()
        self._connection_lock_loops.clear()
        logger.info("MCPClientManager shutdown complete")

    def _build_mcp_request_headers(
        self,
        server_id: int,
        ecosystem_id: int,
        is_platform_server: bool,
        subject: str,
        scopes: list,
    ) -> Dict[str, str]:
        """Build the Authorization + tenant headers for an MCP request.

        Two distinct auth shapes apply, depending on which side of the trust
        boundary the target server lives on:

        - **Internal/platform servers** (auth_type='none'): the platform
          middleware accepts laborforge-system JWTs signed with
          INTERNAL_SERVICE_JWT_SECRET. Use generate_internal_jwt.

        - **External servers** (auth_type in shared_secret_jwt / oauth /
          api_key): the server validates with its own secret (e.g.
          LIMINAL_AUTH_SECRET) and rejects internal-system JWTs with a
          signature error. Auth headers must come from the registered
          AuthMinter (see modules/mcp/auth_minters.py).

        Historical bug this closes: every discovery / probe function in
        this module short-circuited to the internal-system JWT path,
        which works against the ~46 platform-internal MCP servers but
        silently fails against any external integration with its own
        auth_type. Symptom seen on liminal-mcp: thousands of
        ``IDX10503 Signature validation failed`` warnings while
        discovery returned zero tools and the instance stayed in error.

        Args:
            server_id: MCPServerInstance.id
            ecosystem_id: ecosystem context for the request (admin id when
                the server is platform-wide)
            is_platform_server: whether this server has ecosystem_id=NULL
            subject: subject claim for the internal JWT (e.g.
                "tool-discovery") — ignored on the external path
            scopes: scope list for the internal JWT — ignored on the
                external path

        Returns:
            Dict of HTTP headers ready to pass to get_connection / httpx.
            Always includes X-Ecosystem-ID and X-Platform-Scope; the
            Authorization header is sourced from whichever auth path
            applies.
        """
        external_auth_types = {"shared_secret_jwt", "oauth", "api_key"}

        session_db = SessionLocal()
        try:
            server = session_db.query(MCPServerInstance).filter(
                MCPServerInstance.id == server_id
            ).first()
            definition = None
            if server:
                definition = session_db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()

            uses_external_auth = (
                definition is not None
                and (definition.auth_type or "none") in external_auth_types
            )

            if uses_external_auth and server is not None:
                auth_headers = get_mcp_auth_headers(server, session_db) or {}
                headers = {
                    "X-Ecosystem-ID": str(ecosystem_id),
                    "X-Platform-Scope": "true" if is_platform_server else "false",
                    **auth_headers,
                }
                if "Authorization" not in headers:
                    logger.warning(
                        "MCP request to external server '%s' (id=%d, "
                        "auth_type=%s, subject=%s) got no Authorization "
                        "header from the minter — call will likely fail. "
                        "Check instance.secrets and capability_metadata.auth_config.",
                        getattr(definition, "name", "?"),
                        server_id, definition.auth_type, subject,
                    )
                return headers
        finally:
            session_db.close()

        # Internal/platform path — system JWT signed with INTERNAL_SERVICE_JWT_SECRET
        from modules.api.internal_auth import generate_internal_jwt

        jwt_token = generate_internal_jwt(
            issuer="laborforge-system",
            subject=subject,
            ecosystem_id=ecosystem_id,
            server_id=server_id,
            scopes=scopes,
            expiry_minutes=5,
        )
        return {
            "Authorization": f"Bearer {jwt_token}",
            "X-Ecosystem-ID": str(ecosystem_id),
            "X-Platform-Scope": "true" if is_platform_server else "false",
        }

    @asynccontextmanager
    async def get_connection(
        self,
        server_id: int,
        headers: Optional[Dict[str, str]] = None
    ) -> AsyncContextManager[ClientSession]:
        """
        Get a connection to an MCP server, creating one if necessary.

        For HTTP/SSE connections, creates a fresh connection each time due to
        complex async context manager lifecycle requirements.

        Args:
            server_id: ID of the MCP server instance

        Yields:
            ClientSession: Active MCP client session

        Raises:
            ConnectionError: If connection cannot be established
            ValueError: If server not found or invalid configuration

        LOGICAL SECTIONS (190 lines):
        1. Server Lookup & Transport Detection (lines ~660-680) - Load server config
        2. HTTP/SSE/Streamable Connection Path (lines ~682-803) - Fresh connections
           - OAuth header merging
           - URL normalization (trailing slash handling)
           - Timeout configuration
           - Error classification (DNS, refused, timeout, TLS)
        3. STDIO Pooled Connection Path (lines ~804-828) - Reuse existing connections
        """
        # =============================================================
        # SECTION 1: SERVER LOOKUP & TRANSPORT DETECTION
        # Load server configuration and determine transport type
        # =============================================================
        # Load server to check transport type
        session = SessionLocal()
        try:
            server = session.query(MCPServerInstance).filter(
                MCPServerInstance.id == server_id,
                MCPServerInstance.enabled == True
            ).first()
            
            if not server:
                raise ValueError(f"MCP server {server_id} not found or disabled")
            
            definition = session.query(MCPServerDefinition).filter(
                MCPServerDefinition.id == server.definition_id
            ).first()
            
            if not definition:
                raise ValueError(f"MCP server definition not found for server {server_id}")
            
            transport_type = TransportType(server.connection_config.get("transport", definition.transport_type))
            sdk_transport_type = _resolve_sdk_transport_type(
                transport_type,
                definition,
                server.connection_config.get("url"),
            )
            sdk_transport_type = _resolve_sdk_transport_type(
                transport_type,
                definition,
                server.connection_config.get("url"),
            )
        finally:
            session.close()

        # =============================================================
        # SECTION 2: HTTP/SSE/STREAMABLE CONNECTION PATH
        # Fresh connections with OAuth, URL normalization, error classification
        # =============================================================
        # For HTTP/SSE, create fresh connection with proper async context management
        if transport_type in (TransportType.HTTP, TransportType.SSE, TransportType.STREAMABLE_HTTP):
            client_session = None
            try:
                session_db = SessionLocal()
                try:
                    server = session_db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                    definition = session_db.query(MCPServerDefinition).filter(MCPServerDefinition.id == server.definition_id).first()

                    # Get OAuth auth headers if server uses OAuth authentication
                    oauth_headers = get_mcp_auth_headers(server, session_db)
                finally:
                    session_db.close()

                # Merge OAuth headers with provided headers (OAuth takes precedence for Authorization)
                merged_headers = dict(headers) if headers else {}
                # OAuth auth headers are added, but explicit headers take precedence
                for key, value in oauth_headers.items():
                    if key not in merged_headers:
                        merged_headers[key] = value

                config = server.connection_config
                url = config.get("url")
                
                if not url:
                    raise ValueError("No URL provided for HTTP connection")

                # Tool discovery regressions are often caused by URL normalization issues:
                # - Some stacks redirect /mcp -> /mcp/ (or the inverse)
                # - Some proxies normalize trailing slashes differently
                # Try both variants before declaring the server "unreachable".
                raw_url = str(url).strip()
                candidates = []
                if raw_url:
                    candidates.append(raw_url)
                    if raw_url.endswith("/"):
                        candidates.append(raw_url.rstrip("/"))
                    else:
                        candidates.append(raw_url + "/")
                # De-dupe while preserving order
                seen = set()
                candidate_urls = []
                for u in candidates:
                    if u and u not in seen:
                        seen.add(u)
                        candidate_urls.append(u)

                # Extract timeout from definition capability_metadata or use default
                from modules.mcp.constants import MCPTimeouts
                timeout_seconds = MCPTimeouts.SERVER_CONNECT  # Configurable via MCP_SERVER_CONNECT_TIMEOUT
                if definition and definition.capability_metadata:
                    mcp_conn = definition.capability_metadata.get("mcp_connection", {})
                    timeout_seconds = float(mcp_conn.get("timeout", MCPTimeouts.SERVER_CONNECT))
                # Also check instance connection_config for timeout override
                if config.get("timeout"):
                    timeout_seconds = float(config.get("timeout"))

                # =============================================================
                # RETRY LOGIC FOR TRANSIENT FAILURES
                # DNS failures during startup, connection refused while services
                # are coming up, and timeouts are all retryable with backoff.
                # =============================================================
                last_exc: Optional[Exception] = None
                last_url: Optional[str] = None
                retry_delay = MCP_CONNECTION_BASE_DELAY

                # While the process is in its startup grace window we extend
                # the retry budget so a slow Docker DNS registration (or a
                # newly-started MCP container that's still binding its port)
                # doesn't fail the first wave of tool calls. After the grace
                # window expires the steady-state budget applies — if the
                # service has been down for longer than that, a smaller
                # retry budget is the right answer (fail fast and surface).
                effective_max_retries = (
                    MCP_CONNECTION_STARTUP_MAX_RETRIES
                    if self._in_startup_grace_period()
                    else MCP_CONNECTION_MAX_RETRIES
                )

                for retry_attempt in range(effective_max_retries + 1):
                    # Try each candidate URL
                    for candidate_url in candidate_urls or [raw_url]:
                        last_url = candidate_url
                        try:
                            # Use the SDK transport that matches the actual endpoint behavior.
                            # Internal LaborForge MCP containers still carry legacy `sse`
                            # metadata in some definitions, but they serve streamable HTTP
                            # at `/mcp`.
                            if sdk_transport_type == TransportType.SSE:
                                connection_cm = sse_client(
                                    candidate_url,
                                    headers=merged_headers if merged_headers else None,
                                    timeout=timeout_seconds,
                                )
                            else:
                                connection_cm = streamablehttp_client(
                                    candidate_url,
                                    headers=merged_headers if merged_headers else None,
                                    timeout=timedelta(seconds=timeout_seconds),
                                )

                            async with connection_cm as transport_streams:
                                if sdk_transport_type == TransportType.SSE:
                                    read, write = transport_streams
                                else:
                                    read, write, _ = transport_streams
                                async with ClientSession(read, write) as client_session:
                                    await client_session.initialize()
                                    # Log successful connection after retries
                                    if retry_attempt > 0:
                                        logger.info(
                                            "MCP connection succeeded after %d retries [server_id=%d, url=%s]",
                                            retry_attempt, server_id, candidate_url
                                        )
                                    yield client_session
                                    return
                        except Exception as e:
                            last_exc = e
                            continue

                    # All URLs failed for this attempt - check if we should retry
                    if last_exc and retry_attempt < effective_max_retries:
                        # Classify the error to determine if it's retryable
                        summary = _summarize_exception_for_logs(last_exc)
                        classification = summary.get("classification", "unknown")

                        if classification in RETRYABLE_ERROR_CLASSIFICATIONS:
                            # Log at DEBUG during startup grace period to reduce noise
                            log_fn = logger.debug if self._in_startup_grace_period() else logger.info
                            log_fn(
                                "MCP connection failed (attempt %d/%d), retrying in %.1fs "
                                "[server_id=%d, url=%s, classification=%s]",
                                retry_attempt + 1,
                                effective_max_retries + 1,
                                retry_delay,
                                server_id,
                                raw_url,
                                classification
                            )
                            await asyncio.sleep(retry_delay)
                            retry_delay = min(retry_delay * MCP_CONNECTION_BACKOFF_FACTOR, MCP_CONNECTION_MAX_DELAY)
                            continue  # Retry the URL loop
                        else:
                            # Non-retryable error, fail immediately
                            logger.debug(
                                "MCP connection error is not retryable [server_id=%d, classification=%s]",
                                server_id, classification
                            )
                            break

                # If we exhausted all retries, raise using the most recent exception
                raise last_exc or ConnectionError(f"Failed to connect to MCP server {server_id} at {raw_url}")
            except Exception as e:
                # Categorize error for better diagnostics (ExceptionGroup-safe)
                summary = _summarize_exception_for_logs(e)
                classification = summary.get("classification", "unknown")

                if classification == "dns_failure":
                    detailed_error = (
                        f"DNS lookup failed for MCP server {server_id} at {url}. "
                        f"Check Docker DNS/service name, or ensure this code is running inside the Docker network."
                    )
                elif classification == "connection_refused":
                    detailed_error = (
                        f"Connection refused for MCP server {server_id} at {url}. "
                        f"The MCP container/process may be down, crash-looping, or not listening on that port."
                    )
                elif classification == "timeout":
                    detailed_error = (
                        f"Connection timeout for MCP server {server_id} at {url}. "
                        f"The MCP server may be overloaded, stuck, or network-reachable but not responding."
                    )
                elif classification == "host_header_blocked":
                    detailed_error = (
                        f"MCP server rejected the Host header for server {server_id} at {url}. "
                        f"Check MCP server transport security allowlist (allowed_hosts)."
                    )
                else:
                    # Even when we can't classify, prefer leaf causes over generic TaskGroup wrappers.
                    causes = summary.get("causes") or []
                    leaf_hint = None
                    if isinstance(causes, list) and causes:
                        leaf_hint = causes[0].get("message") or None
                    err_text = leaf_hint or summary.get("message") or str(e)
                    detailed_error = f"Connection error for MCP server {server_id} at {url}: {err_text}"

                # Log at DEBUG during startup grace period to reduce noise
                log_fn = logger.debug if self._in_startup_grace_period() else logger.warning
                log_fn(
                    "MCP connection failed [server_id=%d, url=%s, transport=%s, class=%s, causes=%s]",
                    server_id,
                    url,
                    transport_type,
                    classification,
                    summary.get("causes"),
                )
                raise ConnectionError(detailed_error) from e

        # =============================================================
        # SECTION 3: STDIO POOLED CONNECTION PATH
        # Reuse existing connections for STDIO transport
        # =============================================================
        else:
            # For STDIO, use pooled connections.
            # Ensure lock exists for this server AND is bound to the current
            # event loop (Celery + asyncio.run() pattern; see __init__).
            try:
                _current_loop = asyncio.get_running_loop()
            except RuntimeError as _e:
                raise RuntimeError(
                    "MCPClientManager STDIO connection acquisition must run inside an event loop"
                ) from _e
            _existing = self._connection_locks.get(server_id)
            _bound = self._connection_lock_loops.get(server_id)
            if _existing is None or _bound is not _current_loop:
                self._connection_locks[server_id] = asyncio.Lock()
                self._connection_lock_loops[server_id] = _current_loop

            async with self._connection_locks[server_id]:
                # Try to get existing healthy connection
                conn = await self._get_healthy_connection(server_id)
                
                if conn is None:
                    # Create new connection
                    conn = await self._create_connection(server_id)
                
                if conn is None:
                    raise ConnectionError(f"Failed to establish connection to MCP server {server_id}")
                
                try:
                    yield conn.session
                except Exception as e:
                    conn.error_count += 1
                    conn.last_error = str(e)
                    conn.status = ConnectionStatus.ERROR
                    # JSON-RPC "Method not found" is expected for servers
                    # that don't implement an optional capability
                    # (resources/list, prompts/list). Drop those to debug
                    # so the error stream isn't flooded by every probe.
                    if _is_method_not_found(e):
                        logger.debug(
                            "MCP connection for server %d returned Method not found "
                            "(server lacks optional capability)", server_id,
                        )
                    elif _is_stream_closed(e):
                        # Stdio transport died (process exited / not
                        # installed / crashed). Mark the connection ERROR
                        # so it gets reaped, but don't pollute the error
                        # stream — this is a known unhealthy-server signal,
                        # not a programming bug. Caller still gets the raise.
                        logger.warning(
                            "MCP connection for server %d: stdio transport closed (%s)",
                            server_id, type(e).__name__,
                        )
                    else:
                        logger.error("Error using MCP connection for server %d: %s", server_id, str(e))
                    raise
    
    async def _get_healthy_connection(self, server_id: int) -> Optional[MCPConnection]:
        """Get an existing healthy connection for a server."""
        connections = self._connections.get(server_id, [])
        
        for conn in connections:
            if conn.status == ConnectionStatus.CONNECTED:
                # Check if health check is recent
                if datetime.now(timezone.utc) - conn.last_health_check < timedelta(seconds=self.health_check_interval / 2):
                    return conn
        
        return None
    
    async def _create_connection(self, server_id: int) -> Optional[MCPConnection]:
        """Create a new connection to an MCP server."""
        # Load server configuration from database
        session = SessionLocal()
        try:
            server = session.query(MCPServerInstance).filter(
                MCPServerInstance.id == server_id,
                MCPServerInstance.enabled == True
            ).first()
            
            if not server:
                logger.error("MCP server %d not found or disabled", server_id)
                return None
            
            # Load definition for transport info
            definition = session.query(MCPServerDefinition).filter(
                MCPServerDefinition.id == server.definition_id
            ).first()
            
            if not definition:
                logger.error("MCP server definition not found for server %d", server_id)
                return None
            
            transport_type = TransportType(server.connection_config.get("transport", definition.transport_type))
            sdk_transport_type = _resolve_sdk_transport_type(
                transport_type,
                definition,
                server.connection_config.get("url"),
            )
            
            logger.info(
                "Creating MCP connection: server_id=%d, transport=%s, sdk_transport=%s, url=%s",
                server_id,
                transport_type,
                sdk_transport_type,
                server.connection_config.get("url", "N/A")
            )
            
            # Create connection based on transport type
            # For stdio, we also get a context manager that must be stored for cleanup
            ctx_manager = None
            if transport_type == TransportType.STDIO:
                client_session, ctx_manager = await self._create_stdio_connection(server, definition)
            elif transport_type in (TransportType.HTTP, TransportType.STREAMABLE_HTTP, TransportType.SSE):
                client_session = await self._create_http_connection(server, definition)
            else:
                logger.error("Unsupported transport type: %s", transport_type)
                return None

            if client_session is None:
                return None

            # Create connection object with context manager for proper cleanup
            conn = MCPConnection(
                server_id=server_id,
                session=client_session,
                status=ConnectionStatus.CONNECTED,
                last_health_check=datetime.now(timezone.utc),
                transport_type=transport_type,
                _context_manager=ctx_manager  # Store for cleanup on close
            )
            
            # Add to pool
            if server_id not in self._connections:
                self._connections[server_id] = []
            
            self._connections[server_id].append(conn)
            
            # Limit pool size
            if len(self._connections[server_id]) > self.max_connections_per_server:
                # Remove and properly close oldest connection
                old_conn = self._connections[server_id].pop(0)
                try:
                    await old_conn.close()
                except Exception as e:
                    logger.warning(f"Error closing evicted connection for server {server_id}: {e}")
                logger.info("Connection pool full, removed oldest connection for server %d", server_id)
            
            logger.info("MCP connection established for server %d", server_id)
            return conn
                
        except Exception as e:
            logger.error("Error creating MCP connection for server %d: %s", server_id, str(e), exc_info=True)
            return None
        finally:
            session.close()
    
    async def _create_stdio_connection(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition
    ) -> tuple[Optional[ClientSession], Optional[Any]]:
        """
        Create a stdio-based MCP connection.

        Returns:
            Tuple of (ClientSession, context_manager) - context_manager must be stored
            to properly cleanup the subprocess when connection is closed.
        """
        try:
            config = server.connection_config
            command = config.get("command", "uv")
            args = config.get("args", ["run", "mcp-server"])
            env = dict(config.get("env", {}))  # Copy to avoid mutating original

            # Inject secrets from the credential system (same as SSE servers)
            # This ensures stdio servers use the same secure credential handling
            session_db = SessionLocal()
            try:
                raw_secrets = get_mcp_server_secrets(server, session_db)
                server_name = definition.name if definition else "unknown"

                # Map secrets to environment variable names expected by MCP servers
                for key, value in raw_secrets.items():
                    if key == "api_key":
                        # Convert to uppercase env var (e.g., GITHUB_TOKEN -> GITHUB_API_KEY)
                        env_key = f"{server_name.upper()}_API_KEY"
                        env[env_key] = value
                    else:
                        # Use the key as-is (e.g., GITHUB_TOKEN stays GITHUB_TOKEN)
                        env[key] = value

                if raw_secrets:
                    logger.debug(
                        f"Injected {len(raw_secrets)} secrets into stdio env for server {server.id}"
                    )
            finally:
                session_db.close()

            # Security validation: ensure command and args are safe
            is_valid, error = validate_mcp_server_command(
                command=command,
                args=args,
                env=env,
                server_id=server.id
            )
            if not is_valid:
                logger.error(
                    f"MCP server {server.id} command validation failed: {error}"
                )
                return None, None

            # Use custom DirectStdioHandler that works better with npx-launched servers
            # The MCP library's stdio_client has issues with anyio subprocess handling
            handler = DirectStdioHandler(
                command=command,
                args=args,
                env=env
            )

            # Start the subprocess and I/O handlers
            await handler.start()

            # Give npx/npm time to download and start the package if needed
            # This is necessary for first-run scenarios where the package isn't cached
            await anyio.sleep(2)

            # Create session with memory streams and start receive loop
            session = await handler.create_session()

            # Initialize with timeout to prevent hangs
            try:
                with anyio.fail_after(30):
                    await session.initialize()
            except TimeoutError:
                logger.error(f"MCP server {server.id} initialization timed out")
                await handler.close()
                return None, None

            logger.info(f"Stdio MCP connection established for server {server.id} ({command})")
            return session, handler

        except Exception as e:
            logger.error("Error creating stdio connection: %s", str(e), exc_info=True)
            return None, None
    
    async def _create_http_connection(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition
    ) -> Optional[ClientSession]:
        """Create an HTTP/SSE-based MCP connection with retry for transient failures."""
        config = server.connection_config
        url = config.get("url")

        if not url:
            logger.error("No URL provided for HTTP connection")
            return None

        sdk_transport_type = _resolve_sdk_transport_type(
            TransportType(config.get("transport", definition.transport_type)),
            definition,
            url,
        )
        retry_delay = MCP_CONNECTION_BASE_DELAY
        last_exc: Optional[Exception] = None

        for attempt in range(MCP_CONNECTION_MAX_RETRIES + 1):
            try:
                if sdk_transport_type == TransportType.SSE:
                    read, write = await sse_client(url).__aenter__()
                else:
                    read, write, _ = await streamablehttp_client(url).__aenter__()
                session = ClientSession(read, write)
                await session.initialize()

                if attempt > 0:
                    logger.info(
                        "MCP HTTP connection succeeded after %d retries [server_id=%d, url=%s]",
                        attempt, server.id, url
                    )
                return session

            except Exception as e:
                last_exc = e

                # Classify the error
                summary = _summarize_exception_for_logs(e)
                classification = summary.get("classification", "unknown")

                # Only retry transient errors
                if classification not in RETRYABLE_ERROR_CLASSIFICATIONS:
                    logger.error(
                        "Non-retryable error creating HTTP connection [server_id=%d, url=%s, classification=%s]: %s",
                        server.id, url, classification, str(e)
                    )
                    return None

                # Check if we have retries left
                if attempt >= MCP_CONNECTION_MAX_RETRIES:
                    logger.error(
                        "Error creating HTTP connection after %d attempts [server_id=%d, url=%s]: %s",
                        attempt + 1, server.id, url, str(e), exc_info=True
                    )
                    return None

                logger.info(
                    "HTTP connection failed (attempt %d/%d), retrying in %.1fs [server_id=%d, url=%s, classification=%s]",
                    attempt + 1, MCP_CONNECTION_MAX_RETRIES + 1, retry_delay, server.id, url, classification
                )

                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * MCP_CONNECTION_BACKOFF_FACTOR, MCP_CONNECTION_MAX_DELAY)

        return None
    
    async def _health_check_loop(self):
        """Background task to perform health checks on all connections."""
        while self._running:
            try:
                await asyncio.sleep(self.health_check_interval)
                await self._perform_health_checks()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in health check loop: %s", str(e), exc_info=True)
    
    async def _perform_health_checks(self):
        """Perform health checks on all active connections."""
        from modules.mcp.constants import MCPTimeouts
        for server_id, connections in list(self._connections.items()):
            for conn in connections[:]:  # Copy list to allow modification
                try:
                    # Simple health check: list tools
                    await asyncio.wait_for(conn.session.list_tools(), timeout=MCPTimeouts.HEALTH_CHECK)
                    conn.status = ConnectionStatus.CONNECTED
                    conn.last_health_check = datetime.now(timezone.utc)
                    conn.error_count = 0
                    conn.last_error = None
                except asyncio.TimeoutError:
                    logger.warning("Health check timeout for server %d", server_id)
                    conn.error_count += 1
                    conn.last_error = "Health check timeout"
                    conn.status = ConnectionStatus.ERROR
                except Exception as e:
                    logger.warning("Health check failed for server %d: %s", server_id, str(e))
                    conn.error_count += 1
                    conn.last_error = str(e)
                    conn.status = ConnectionStatus.ERROR
                
                # Remove connection if too many errors
                if conn.error_count >= self.max_retries:
                    logger.warning("Removing unhealthy connection for server %d after %d errors", server_id, conn.error_count)
                    connections.remove(conn)
    
    async def discover_tools(self, server_id: int) -> List[Dict[str, Any]]:
        """
        Discover all tools available from an MCP server.

        Args:
            server_id: ID of the MCP server instance

        Returns:
            List of tool definitions with name, description, schema

        LOGICAL SECTIONS (197 lines):
        1. Server Lookup & Gateway Check (lines ~1037-1070) - Load server, check transport
        2. JWT Generation & Headers (lines ~1072-1090) - Auth token for discovery
        3. MCP Connection with Retry (lines ~1092-1135) - Retry transient failures
        4. Tool Parsing (lines ~1137-1148) - Extract tool definitions from response
        5. Connection Error Handling (lines ~1150-1216) - Throttled warning logs
        6. Generic Error Handling (lines ~1217-1221) - Unexpected errors
        """
        # =============================================================
        # SECTION 1: SERVER LOOKUP & GATEWAY CHECK
        # Load server configuration and determine transport type
        # =============================================================
        server_url: Optional[str] = None
        definition_name: Optional[str] = None
        transport: Optional[str] = None
        try:
            # Check if this is a gateway-based server
            session_db = SessionLocal()
            ecosystem_id = None
            try:
                server = session_db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                if not server:
                    logger.error("Server %d not found", server_id)
                    return []
                
                # Get ecosystem_id for JWT context
                # Platform-wide servers (ecosystem_id=NULL) use admin ecosystem (id=1) for auth context
                # This is intentional: platform servers operate with admin-level access
                ecosystem_id = server.ecosystem_id
                is_platform_server = ecosystem_id is None
                if is_platform_server:
                    ecosystem_id = ADMIN_ECOSYSTEM_ID  # Admin ecosystem for platform-wide operations
                    logger.debug(f"Platform server {server_id} using admin ecosystem for JWT context")
                if isinstance(server.connection_config, dict):
                    server_url = server.connection_config.get("url")
                
                definition = session_db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()
                definition_name = getattr(definition, "name", None) if definition else None
                
                transport_type = TransportType(server.connection_config.get("transport", definition.transport_type if definition else "stdio"))
                transport = str(transport_type)
                
                # Use gateway HTTP API for gateway transport
                if transport_type == TransportType.GATEWAY:
                    return await self._discover_tools_via_gateway(server, definition, ecosystem_id)
            finally:
                session_db.close()

            # =============================================================
            # SECTION 2: JWT GENERATION & HEADERS
            # Generate authentication token for tool discovery
            # =============================================================
            # _build_mcp_request_headers routes by definition.auth_type so
            # external servers (liminal-game et al.) get a SharedSecretJwt /
            # OAuth header from the proper minter instead of the platform-
            # internal-only JWT. See helper docstring for the contract.
            headers = self._build_mcp_request_headers(
                server_id=server_id,
                ecosystem_id=ecosystem_id,
                is_platform_server=is_platform_server,
                subject="tool-discovery",
                scopes=["tools:discover"],
            )

            # =============================================================
            # SECTION 3: MCP CONNECTION WITH RETRY
            # Retry transient failures during container startup
            # =============================================================
            # Standard MCP client connection with authentication
            #
            # Retry transient failures:
            # - Container may be "running" before the MCP server binds its port
            # - DNS can be briefly flaky right after compose up
            # - anyio TaskGroup/ExceptionGroup can wrap the real connect error
            #
            # This is especially common immediately after a full reset when the seeder
            # performs tool discovery while MCP services are still coming online.
            import time
            max_total_wait_s = 20.0
            start_wait = time.time()
            attempt = 0
            last_exc: Optional[Exception] = None
            result = None
            backoff = 0.5
            while (time.time() - start_wait) < max_total_wait_s:
                attempt += 1
                try:
                    async with self.get_connection(server_id, headers=headers) as session:
                        result = await session.list_tools()
                    last_exc = None
                    break
                except Exception as e:
                    last_exc = e
                    msg = str(e)
                    is_transient = (
                        isinstance(e, (ConnectionError, httpx.RequestError))
                        or "ExceptionGroup" in msg
                        or "TaskGroup" in msg
                        or "connect" in msg.lower()
                        or "connection refused" in msg.lower()
                    )
                    if not is_transient:
                        raise
                    # Sleep with capped backoff; keep overall wait bounded.
                    await asyncio.sleep(min(backoff, 2.0))
                    backoff = min(backoff * 2.0, 2.0)

            if last_exc is not None:
                raise last_exc

            if result is None:
                return []

            # =============================================================
            # SECTION 4: TOOL PARSING
            # Extract tool definitions from MCP response (MCP 2025-11-25 fields)
            # =============================================================
            # Parse the tools from the MCP response. The MCP spec as of
            # 2025-11-25 adds title, annotations, icons, and _meta on each
            # tool — capture them so the discovered-tool catalog downstream
            # surfaces the hints to agents and UI.
            tools = []
            for tool in result.tools:
                tool_dict = {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.inputSchema,
                    "output_schema": getattr(tool, "outputSchema", None),
                }

                # Title (human-readable display label)
                tool_title = getattr(tool, "title", None)
                if tool_title:
                    tool_dict["title"] = tool_title

                # Annotations — convert pydantic to plain dict if present.
                raw_annotations = getattr(tool, "annotations", None)
                if raw_annotations is not None:
                    if hasattr(raw_annotations, "model_dump"):
                        annotations_dict = raw_annotations.model_dump(exclude_none=True)
                    elif isinstance(raw_annotations, dict):
                        annotations_dict = raw_annotations
                    else:
                        annotations_dict = None
                    if annotations_dict:
                        tool_dict["annotations"] = annotations_dict

                # Icons — list of URIs or Icon objects
                raw_icons = getattr(tool, "icons", None)
                if raw_icons:
                    try:
                        normalized_icons = []
                        for icon in raw_icons:
                            if isinstance(icon, str):
                                normalized_icons.append(icon)
                            elif hasattr(icon, "model_dump"):
                                normalized_icons.append(icon.model_dump(exclude_none=True))
                            elif isinstance(icon, dict):
                                normalized_icons.append(icon)
                        if normalized_icons:
                            tool_dict["icons"] = normalized_icons
                    except Exception as icon_err:
                        logger.debug("Could not normalize icons for tool %s: %s", tool.name, icon_err)

                # _meta field (MCP Apps UI resources + LaborForge extensions)
                # MCP spec uses the underscored `_meta` in JSON; the python
                # SDK may expose it as `meta`.
                raw_meta = getattr(tool, "meta", None) or getattr(tool, "_meta", None)
                if raw_meta:
                    if hasattr(raw_meta, "model_dump"):
                        meta_dict = raw_meta.model_dump(exclude_none=True)
                    elif isinstance(raw_meta, dict):
                        meta_dict = raw_meta
                    else:
                        meta_dict = None
                    if meta_dict:
                        tool_dict["meta"] = meta_dict

                tools.append(tool_dict)

            logger.info("Discovered %d tools from MCP server %d", len(tools), server_id)
            return tools

        # =============================================================
        # SECTION 5: CONNECTION ERROR HANDLING
        # Throttled warning logs for unreachable servers
        # =============================================================
        except ConnectionError as e:
            # Connection errors are expected for unreachable servers - log as warning
            # Get ecosystem_id for proper log attribution
            eco_id = ecosystem_id  # Use the one we already fetched above
            # This is not harmless: when tool discovery fails, the server's tool catalog
            # cannot be refreshed and agent tool availability degrades (stale/missing tools).
            # For logging details, try to preserve the original root causes (TaskGroup/ExceptionGroup-safe)
            root = e.__cause__ if getattr(e, "__cause__", None) else e
            summary = _summarize_exception_for_logs(root) if isinstance(root, BaseException) else {"classification": "unknown", "causes": [], "message": str(e)}

            short_err = str(e)
            if len(short_err) > 260:
                short_err = short_err[:260] + "..."
            msg = f"Tool discovery degraded - MCP server unreachable (server_id={server_id}): {short_err}"
            # Throttle per server (not per full message) so changing exception text
            # doesn't defeat the spam guard while the server remains down.
            # NOTE: internal MCP servers are often represented as per-ecosystem instances pointing
            # at the same container URL. Throttling by server_id can amplify one outage into dozens
            # of warnings. Prefer throttling by physical endpoint when possible.
            throttle_basis = (definition_name or "unknown", server_url or f"server:{server_id}")
            throttle_key = (throttle_basis, "discover_tools_connection_error")
            last_ts = _MCP_WARNING_THROTTLE.get(throttle_key)
            now_ts = _time.time()
            # Cross-process throttle (Redis) prevents N workers from spamming the same warning.
            # Local throttle prevents tight loops from spamming within a single process.
            redis_ok_to_log = _throttle_across_processes(
                f"mcp:log_throttle:discover_tools:{throttle_basis[0]}:{throttle_basis[1]}",
                60,
            )
            if redis_ok_to_log and (last_ts is None or (now_ts - last_ts) >= _MCP_WARNING_THROTTLE_SECONDS):
                _MCP_WARNING_THROTTLE[throttle_key] = now_ts
                log_mcp_error(
                    server_id,
                    eco_id,
                    msg,
                    error=e,
                    level="WARNING",
                    details={
                        "server_id": server_id,
                        "ecosystem_id": eco_id,
                        "definition_name": definition_name,
                        "server_url": server_url,
                        "transport": transport,
                        "operation": "discover_tools",
                        "impact": "agent_tool_catalog_stale_or_missing",
                        "severity_hint": "degraded",
                        "error_classification": summary.get("classification"),
                        "root_causes": summary.get("causes"),
                    },
                )

                # Record the failure on the instance (best-effort) so the UI
                # reflects degraded tool availability. Demotion is guarded:
                # a server with an existing discovered catalog goes to ACTIVE
                # (catalog stays visible through a transient connection blip,
                # last_error still recorded), not ERROR — an unconditional
                # ERROR here hid whole catalogs from agents during startup
                # convergence because catalog visibility filters on status.
                try:
                    from modules.mcp.instance_status import demote_unreachable_instance

                    s = SessionLocal()
                    try:
                        server = s.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                        if server:
                            demote_unreachable_instance(
                                s, server,
                                f"Tool discovery connection error: {short_err}",
                                reason="tool discovery connection error",
                            )
                            s.commit()
                    finally:
                        s.close()
                except Exception:
                    # Don't turn a logging path into a failure path.
                    pass
            return []

        # =============================================================
        # SECTION 6: GENERIC ERROR HANDLING
        # Unexpected errors (protocol errors, etc.)
        # =============================================================
        except Exception as e:
            # Other errors (e.g., protocol errors) are unexpected - log as error
            eco_id = ecosystem_id  # Use the one we already fetched above
            log_mcp_error(server_id, eco_id, "Unexpected error discovering tools", e, level="ERROR")
            return []

    async def discover_resources(self, server_id: int) -> List[Dict[str, Any]]:
        """
        Discover all resources available from an MCP server.

        Resources are data endpoints that servers expose for reading,
        following the MCP specification.

        Args:
            server_id: ID of the MCP server instance

        Returns:
            List of resource definitions with uri, name, description, mimeType
        """
        # Skip servers known not to implement resources/list (optional MCP
        # capability). Avoids a wasted round-trip + an upstream McpException on
        # every discovery pass for tool-only servers (e.g. the Liminal game).
        if _is_optional_method_unsupported(server_id, "resources/list"):
            logger.debug(
                "MCP server %d known not to implement resources/list — skipping probe",
                server_id,
            )
            return []

        server_url: Optional[str] = None
        definition_name: Optional[str] = None
        ecosystem_id = None

        try:
            session_db = SessionLocal()
            try:
                server = session_db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                if not server:
                    logger.error("Server %d not found", server_id)
                    return []

                ecosystem_id = server.ecosystem_id
                is_platform_server = ecosystem_id is None
                if is_platform_server:
                    ecosystem_id = ADMIN_ECOSYSTEM_ID  # Admin ecosystem for platform-wide operations

                if isinstance(server.connection_config, dict):
                    server_url = server.connection_config.get("url")

                definition = session_db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()
                definition_name = getattr(definition, "name", None) if definition else None

                transport_type = TransportType(server.connection_config.get("transport", definition.transport_type if definition else "stdio"))

                # Use gateway HTTP API for gateway transport
                if transport_type == TransportType.GATEWAY:
                    return await self._discover_resources_via_gateway(server, definition, ecosystem_id)
            finally:
                session_db.close()

            # Auth headers via _build_mcp_request_headers — routes by
            # definition.auth_type so external integrations get the right
            # minter (SharedSecretJwt / OAuth) instead of the
            # platform-internal-only system JWT.
            headers = self._build_mcp_request_headers(
                server_id=server_id,
                ecosystem_id=ecosystem_id,
                is_platform_server=is_platform_server,
                subject="resource-discovery",
                scopes=["resources:discover"],
            )

            # Retry transient failures
            import time
            max_total_wait_s = 20.0
            start_wait = time.time()
            attempt = 0
            last_exc: Optional[Exception] = None
            result = None
            backoff = 0.5

            while (time.time() - start_wait) < max_total_wait_s:
                attempt += 1
                try:
                    async with self.get_connection(server_id, headers=headers) as session:
                        result = await session.list_resources()
                    last_exc = None
                    break
                except Exception as e:
                    last_exc = e
                    msg = str(e)
                    is_transient = (
                        isinstance(e, (ConnectionError, httpx.RequestError))
                        or "ExceptionGroup" in msg
                        or "TaskGroup" in msg
                        or "connect" in msg.lower()
                        or "connection refused" in msg.lower()
                    )
                    if not is_transient:
                        raise
                    await asyncio.sleep(min(backoff, 2.0))
                    backoff = min(backoff * 2.0, 2.0)

            if last_exc is not None:
                raise last_exc

            if result is None:
                return []

            # Parse the resources from the MCP response
            resources = []
            for resource in result.resources:
                resources.append({
                    "uri": resource.uri,
                    "name": resource.name,
                    "description": getattr(resource, "description", None),
                    "mime_type": getattr(resource, "mimeType", None),
                })

            logger.info("Discovered %d resources from MCP server %d", len(resources), server_id)
            return resources

        except ConnectionError as e:
            eco_id = ecosystem_id
            short_err = str(e)[:260] + "..." if len(str(e)) > 260 else str(e)
            logger.warning(f"Resource discovery failed for server {server_id}: {short_err}")
            return []
        except Exception as e:
            eco_id = ecosystem_id
            # `resources` is an optional MCP capability. Servers that don't
            # implement it respond with JSON-RPC "Method not found" (-32601).
            # That's not a real error for us — downgrade to debug so it
            # doesn't pollute the error stream.
            if _is_method_not_found(e):
                _record_optional_method_unsupported(server_id, "resources/list")
                logger.debug(
                    "MCP server %s does not implement resources/list (Method not found) — skipping",
                    server_id,
                )
            elif _is_stream_closed(e):
                # Stdio transport died (process exited / not installed /
                # crashed). Log as a warning, not an error — the upstream
                # signal that the server is unhealthy is captured by the
                # tool-discovery health check separately.
                log_mcp_error(
                    server_id, eco_id,
                    "Resource discovery skipped — stdio transport closed (server unavailable)",
                    e, level="WARNING",
                )
            else:
                log_mcp_error(server_id, eco_id, "Unexpected error discovering resources", e, level="ERROR")
            return []

    async def discover_prompts(self, server_id: int) -> List[Dict[str, Any]]:
        """
        Discover all prompts available from an MCP server.

        Prompts are pre-defined message templates that can be used to
        generate structured requests to agents, following the MCP specification.

        Args:
            server_id: ID of the MCP server instance

        Returns:
            List of prompt definitions with name, description, arguments
        """
        # Skip servers known not to implement prompts/list (optional MCP
        # capability) — same negative-cache fast-path as resources/list.
        if _is_optional_method_unsupported(server_id, "prompts/list"):
            logger.debug(
                "MCP server %d known not to implement prompts/list — skipping probe",
                server_id,
            )
            return []

        server_url: Optional[str] = None
        definition_name: Optional[str] = None
        ecosystem_id = None

        try:
            session_db = SessionLocal()
            try:
                server = session_db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                if not server:
                    logger.error("Server %d not found", server_id)
                    return []

                ecosystem_id = server.ecosystem_id
                is_platform_server = ecosystem_id is None
                if is_platform_server:
                    ecosystem_id = ADMIN_ECOSYSTEM_ID  # Admin ecosystem for platform-wide operations

                if isinstance(server.connection_config, dict):
                    server_url = server.connection_config.get("url")

                definition = session_db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()
                definition_name = getattr(definition, "name", None) if definition else None

                transport_type = TransportType(server.connection_config.get("transport", definition.transport_type if definition else "stdio"))

                # Use gateway HTTP API for gateway transport
                if transport_type == TransportType.GATEWAY:
                    return await self._discover_prompts_via_gateway(server, definition, ecosystem_id)
            finally:
                session_db.close()

            # Auth headers via _build_mcp_request_headers (auth_type-aware).
            headers = self._build_mcp_request_headers(
                server_id=server_id,
                ecosystem_id=ecosystem_id,
                is_platform_server=is_platform_server,
                subject="prompt-discovery",
                scopes=["prompts:discover"],
            )

            # Retry transient failures
            import time
            max_total_wait_s = 20.0
            start_wait = time.time()
            attempt = 0
            last_exc: Optional[Exception] = None
            result = None
            backoff = 0.5

            while (time.time() - start_wait) < max_total_wait_s:
                attempt += 1
                try:
                    async with self.get_connection(server_id, headers=headers) as session:
                        result = await session.list_prompts()
                    last_exc = None
                    break
                except Exception as e:
                    last_exc = e
                    msg = str(e)
                    is_transient = (
                        isinstance(e, (ConnectionError, httpx.RequestError))
                        or "ExceptionGroup" in msg
                        or "TaskGroup" in msg
                        or "connect" in msg.lower()
                        or "connection refused" in msg.lower()
                    )
                    if not is_transient:
                        raise
                    await asyncio.sleep(min(backoff, 2.0))
                    backoff = min(backoff * 2.0, 2.0)

            if last_exc is not None:
                raise last_exc

            if result is None:
                return []

            # Parse the prompts from the MCP response
            prompts = []
            for prompt in result.prompts:
                arguments = []
                if hasattr(prompt, "arguments") and prompt.arguments:
                    for arg in prompt.arguments:
                        arguments.append({
                            "name": arg.name,
                            "description": getattr(arg, "description", None),
                            "required": getattr(arg, "required", False),
                        })

                prompts.append({
                    "name": prompt.name,
                    "description": getattr(prompt, "description", None),
                    "arguments": arguments,
                })

            logger.info("Discovered %d prompts from MCP server %d", len(prompts), server_id)
            return prompts

        except ConnectionError as e:
            eco_id = ecosystem_id
            short_err = str(e)[:260] + "..." if len(str(e)) > 260 else str(e)
            logger.warning(f"Prompt discovery failed for server {server_id}: {short_err}")
            return []
        except Exception as e:
            eco_id = ecosystem_id
            # `prompts` is optional per MCP spec. Method-not-found is expected
            # from servers that don't implement it (e.g. Playwright).
            if _is_method_not_found(e):
                _record_optional_method_unsupported(server_id, "prompts/list")
                logger.debug(
                    "MCP server %s does not implement prompts/list (Method not found) — skipping",
                    server_id,
                )
            elif _is_stream_closed(e):
                # See discover_resources — same classification.
                log_mcp_error(
                    server_id, eco_id,
                    "Prompt discovery skipped — stdio transport closed (server unavailable)",
                    e, level="WARNING",
                )
            else:
                log_mcp_error(server_id, eco_id, "Unexpected error discovering prompts", e, level="ERROR")
            return []

    async def read_resource(self, server_id: int, uri: str) -> Dict[str, Any]:
        """
        Read a resource from an MCP server by URI.

        Args:
            server_id: ID of the MCP server instance
            uri: Resource URI to read

        Returns:
            Dict with 'contents' (list of content items) and metadata
        """
        ecosystem_id = None

        try:
            session_db = SessionLocal()
            try:
                server = session_db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                if not server:
                    return {"success": False, "error": f"Server {server_id} not found"}

                ecosystem_id = server.ecosystem_id
                is_platform_server = ecosystem_id is None
                if is_platform_server:
                    ecosystem_id = ADMIN_ECOSYSTEM_ID

                definition = session_db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()

                transport_type = TransportType(server.connection_config.get("transport", definition.transport_type if definition else "stdio"))

                if transport_type == TransportType.GATEWAY:
                    return await self._read_resource_via_gateway(server, definition, uri, ecosystem_id)
            finally:
                session_db.close()

            # Auth headers via _build_mcp_request_headers (auth_type-aware).
            headers = self._build_mcp_request_headers(
                server_id=server_id,
                ecosystem_id=ecosystem_id,
                is_platform_server=is_platform_server,
                subject="resource-read",
                scopes=["resources:read"],
            )

            async with self.get_connection(server_id, headers=headers) as session:
                result = await session.read_resource(uri)

            contents = []
            for content in result.contents:
                content_item = {
                    "uri": content.uri,
                    "mime_type": getattr(content, "mimeType", None),
                }
                if hasattr(content, "text"):
                    content_item["text"] = content.text
                if hasattr(content, "blob"):
                    content_item["blob"] = content.blob
                contents.append(content_item)

            return {
                "success": True,
                "contents": contents,
            }

        except Exception as e:
            log_mcp_error(server_id, ecosystem_id, f"Error reading resource {uri}", e, level="ERROR")
            return {"success": False, "error": str(e)}

    async def get_prompt(self, server_id: int, prompt_name: str, arguments: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """
        Get a prompt from an MCP server with optional arguments.

        Args:
            server_id: ID of the MCP server instance
            prompt_name: Name of the prompt to get
            arguments: Optional arguments to pass to the prompt

        Returns:
            Dict with 'messages' (list of message objects) and metadata
        """
        ecosystem_id = None

        try:
            session_db = SessionLocal()
            try:
                server = session_db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                if not server:
                    return {"success": False, "error": f"Server {server_id} not found"}

                ecosystem_id = server.ecosystem_id
                is_platform_server = ecosystem_id is None
                if is_platform_server:
                    ecosystem_id = ADMIN_ECOSYSTEM_ID

                definition = session_db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()

                transport_type = TransportType(server.connection_config.get("transport", definition.transport_type if definition else "stdio"))

                if transport_type == TransportType.GATEWAY:
                    return await self._get_prompt_via_gateway(server, definition, prompt_name, arguments, ecosystem_id)
            finally:
                session_db.close()

            # Auth headers via _build_mcp_request_headers (auth_type-aware).
            headers = self._build_mcp_request_headers(
                server_id=server_id,
                ecosystem_id=ecosystem_id,
                is_platform_server=is_platform_server,
                subject="prompt-get",
                scopes=["prompts:get"],
            )

            async with self.get_connection(server_id, headers=headers) as session:
                result = await session.get_prompt(prompt_name, arguments or {})

            messages = []
            for msg in result.messages:
                message_item = {
                    "role": msg.role,
                }
                if hasattr(msg, "content"):
                    if isinstance(msg.content, str):
                        message_item["content"] = msg.content
                    elif hasattr(msg.content, "text"):
                        message_item["content"] = msg.content.text
                    else:
                        message_item["content"] = str(msg.content)
                messages.append(message_item)

            return {
                "success": True,
                "messages": messages,
                "description": getattr(result, "description", None),
            }

        except Exception as e:
            log_mcp_error(server_id, ecosystem_id, f"Error getting prompt {prompt_name}", e, level="ERROR")
            return {"success": False, "error": str(e)}

    async def call_tool(
        self,
        server_id: int,
        tool_name: str,
        arguments: Dict[str, Any],
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_initiated: bool = False
    ) -> Dict[str, Any]:
        """
        Call a tool on an MCP server with multi-tenant context.

        Args:
            server_id: ID of the MCP server instance
            tool_name: Name of the tool to call
            arguments: Tool arguments
            ecosystem_id: Optional ecosystem ID for multi-tenancy
            agent_id: Optional agent ID for tracking
            user_id: Optional user ID for access control
            conversation_id: Optional conversation ID for context
            user_initiated: Whether this call was initiated by user (exempt from quota)

        Returns:
            Tool execution result

        Raises:
            ConnectionError: If connection fails
            ValueError: If tool not found or invalid arguments

        LOGICAL SECTIONS (271 lines):
        1. Quota Pre-Check (lines ~1668-1686) - Verify action point quota
        2. JWT Generation & Context Headers (lines ~1688-1715) - Auth token setup
        3. Gateway Transport Path (lines ~1716-1741) - Handle gateway-based servers
        4. Standard MCP Connection with Retry (lines ~1743-1789) - Retry transient failures
        5. Response Processing (lines ~1790-1828) - Parse structured/text content
        6. Cost Recording & Return (lines ~1829-1833) - Deduct action points
        7. Error Handling & Logging (lines ~1835-1907) - Throttled error logging
        """
        # =============================================================
        # SECTION 1: QUOTA PRE-CHECK
        # Verify action point quota before MCP tool execution
        # =============================================================
        # Check quota before MCP tool execution (if agent context available)
        action_cost = 0
        is_exempt = False
        
        if agent_id and ecosystem_id:
            quota_result = await self._check_mcp_quota(
                agent_id, ecosystem_id, tool_name, user_initiated, server_id
            )
            if not quota_result["allowed"]:
                logger.warning(
                    f"MCP tool {tool_name} blocked for agent {agent_id}: {quota_result.get('reason')}"
                )
                return {
                    "success": False,
                    "error": f"Action blocked: {quota_result.get('reason')}. Please try again later.",
                    "quota_exceeded": True
                }
            action_cost = quota_result.get("cost", 0)
            is_exempt = quota_result.get("exempt", False)

        # =============================================================
        # SECTION 1A: PAYMENT GATE
        # Consult the pay-gate before the approval gate. Cheaper to
        # deny early if the user cancels payment; if denied here, the
        # call never touches auth / network / approval-policy lookup.
        #
        # Reads pay-gate metadata from the persisted MCPDiscoveredTool
        # row (synced from the @mcp_tool decorator at discovery time).
        # In v1's placeholder_only mode this writes an audit row and
        # returns allowed=True immediately so the tool can proceed —
        # the user just sees a "would have cost X" card. In Phase 2
        # the same gate will await a real Stripe webhook decision.
        #
        # Tools that need dynamic-cost gating (compute the cost from
        # tokens-just-used) call the opt-in inner-gate helper
        # ``gate_payment_for_tool`` from inside their own body — see
        # ``modules/services/payment_gate.py``. The dispatch-level
        # gate here is for tools that declare a static cost on the
        # decorator.
        #
        # Both gates flow through the same SSE event channel by way
        # of the ``_payment_gate_events`` field this method attaches
        # to the tool result; the graph executor unpacks that field
        # into ``payment_gate`` streaming events the frontend renders
        # as cards.
        _payment_gate_events: List[Dict[str, Any]] = []
        if ecosystem_id:
            try:
                from modules.database import SessionLocal as _PayGateSession
                from modules.services.payment_gate_service import (
                    gate_payment_call as _gate_payment_call,
                )

                _pay_db = _PayGateSession()
                try:
                    # Look up the discovered-tool row for static decorator
                    # metadata. Same lookup pattern as the approval gate.
                    _server_name_for_pay: Optional[str] = None
                    _payment_required = False
                    _payment_cents: Optional[int] = None
                    _payment_currency: Optional[str] = None
                    _payment_description: Optional[str] = None
                    _payment_basis: Optional[str] = None
                    _payment_tags: List[str] = []
                    _server_row_pay = (
                        _pay_db.query(MCPServerInstance)
                        .filter(MCPServerInstance.id == server_id)
                        .first()
                    )
                    if _server_row_pay:
                        _def_row_pay = (
                            _pay_db.query(MCPServerDefinition)
                            .filter(
                                MCPServerDefinition.id
                                == _server_row_pay.definition_id
                            )
                            .first()
                        )
                        if _def_row_pay:
                            _server_name_for_pay = _def_row_pay.name
                    _discovered_pay = (
                        _pay_db.query(MCPDiscoveredTool)
                        .filter(
                            MCPDiscoveredTool.server_instance_id == server_id,
                            MCPDiscoveredTool.tool_name == tool_name,
                        )
                        .first()
                    )
                    if _discovered_pay is not None:
                        _payment_required = bool(
                            getattr(_discovered_pay, "payment_required", False)
                        )
                        _payment_cents = getattr(
                            _discovered_pay, "payment_cents", None
                        )
                        _payment_currency = getattr(
                            _discovered_pay, "payment_currency", None
                        )
                        _payment_description = getattr(
                            _discovered_pay, "payment_description", None
                        )
                        _payment_basis = getattr(
                            _discovered_pay, "payment_basis", None
                        )
                        _payment_tags = list(
                            getattr(_discovered_pay, "payment_tags", None) or []
                        )

                    # Call the gate unconditionally — it will
                    # short-circuit with a ``passthrough`` outcome
                    # (no row, no event) when no decorator flag and
                    # no cascading-config override is in play. This
                    # gives operators a code-free escape hatch: drop
                    # ``ecosystems.settings.payments.tools.<name>.cents``
                    # into config and the gate fires on next call.
                    def _emit_pay_event(payload: Dict[str, Any]) -> None:
                        _payment_gate_events.append(payload)

                    # Stamp dispatch-path provenance in the row's
                    # ``payment_metadata`` so admin audit can tell
                    # MCP-dispatched gates apart from inner-helper
                    # gates without joining to other tables. External
                    # agents go through this same code path (their
                    # tool calls reach ``call_tool`` via the
                    # ExternalToolGateway), so the ``agent_id`` on
                    # the row plus a downstream join to ``agents``
                    # surfaces external vs internal traffic without
                    # a DB hit inside this hot path.
                    _pay_meta = {
                        "source": "mcp_dispatch",
                        "server_id": int(server_id) if server_id else None,
                    }

                    payment_outcome = await _gate_payment_call(
                        _pay_db,
                        ecosystem_id=ecosystem_id,
                        agent_id=agent_id,
                        tool_name=tool_name,
                        server_name=_server_name_for_pay,
                        conversation_id=conversation_id,
                        user_id=user_id,
                        decorator_required=_payment_required,
                        decorator_cents=_payment_cents,
                        decorator_currency=_payment_currency,
                        decorator_description=_payment_description,
                        decorator_basis=_payment_basis,
                        decorator_tags=_payment_tags,
                        payment_metadata=_pay_meta,
                        event_emitter=_emit_pay_event,
                    )
                finally:
                    _pay_db.close()
            except Exception as pay_exc:
                logger.exception(
                    "Payment gate raised for tool %s (server %d, "
                    "agent %s, ecosystem %d) — failing safe and "
                    "blocking the call: %s",
                    tool_name, server_id, agent_id, ecosystem_id, pay_exc,
                )
                return {
                    "success": False,
                    "error": (
                        f"Tool call '{tool_name}' blocked: payment gate "
                        "error (fail-safe). Operators: check the api logs."
                    ),
                    "payment_status": "errored",
                }

            if (
                payment_outcome is not None
                and payment_outcome.status != "passthrough"
                and not payment_outcome.allowed
            ):
                logger.info(
                    "MCP tool %s denied by payment gate for agent %s "
                    "(status=%s, request_id=%s, amount=%s %s)",
                    tool_name, agent_id,
                    payment_outcome.status,
                    payment_outcome.request_id,
                    payment_outcome.amount_cents,
                    payment_outcome.currency_code,
                )
                # Surface the gate event so the frontend can still
                # render the card even on denial.
                error_response = {
                    "success": False,
                    **payment_outcome.as_error_response(tool_name=tool_name),
                }
                if _payment_gate_events:
                    error_response["_payment_gate_events"] = list(
                        _payment_gate_events
                    )
                return error_response

        # =============================================================
        # SECTION 1B: APPROVAL GATE
        # Consult the tool-approval gate before any auth / network
        # work. Cascading-config layers (platform default →
        # ecosystem rule → agent capability → conversation override)
        # collapse to a single PolicyDecision that either:
        #
        #   - passes the call through (most common — most tools aren't
        #     flagged),
        #   - logs what would have happened (soft-launch ``log_only``
        #     enforcement mode),
        #   - auto-approves / auto-denies via an audited synthetic row,
        #   - or creates a pending row and awaits an operator decision
        #     (``require_human`` under ``enforced``).
        #
        # The gate is only consulted when we have both ecosystem AND
        # agent context. Pure system invocations (no agent) skip the
        # gate by design — they typically come from internal
        # housekeeping paths that already audit at a different layer.
        # ``user_initiated`` calls still go through the gate so the
        # operator's actions are auditable, even when the user is
        # effectively the approver via session-level rules.
        #
        # Any exception inside the gate fails safe: the call is blocked
        # with a structured error so a misbehaving gate can't silently
        # pass dangerous traffic.
        if agent_id and ecosystem_id:
            try:
                from modules.services.approval_gate_service import gate_tool_call

                # Look up server name once for pattern matching + logging.
                _server_name_for_gate: Optional[str] = None
                _gate_db = SessionLocal()
                try:
                    _server_row = (
                        _gate_db.query(MCPServerInstance)
                        .filter(MCPServerInstance.id == server_id)
                        .first()
                    )
                    if _server_row:
                        _definition_row = (
                            _gate_db.query(MCPServerDefinition)
                            .filter(MCPServerDefinition.id == _server_row.definition_id)
                            .first()
                        )
                        if _definition_row:
                            _server_name_for_gate = _definition_row.name

                    approval_outcome = await gate_tool_call(
                        _gate_db,
                        ecosystem_id=ecosystem_id,
                        agent_id=agent_id,
                        tool_name=tool_name,
                        tool_args=arguments,
                        server_name=_server_name_for_gate,
                        server_instance_id=server_id,
                        conversation_id=conversation_id,
                    )
                finally:
                    _gate_db.close()
            except Exception as gate_exc:
                logger.exception(
                    "Approval gate raised for tool %s (server %d, agent %d, ecosystem %d) — "
                    "failing safe and blocking the call: %s",
                    tool_name, server_id, agent_id, ecosystem_id, gate_exc,
                )
                return {
                    "success": False,
                    "error": (
                        f"Tool call '{tool_name}' blocked: approval gate "
                        "error (fail-safe). Operators: check the api logs."
                    ),
                    "approval_status": "errored",
                }

            if not approval_outcome.allowed:
                logger.info(
                    "MCP tool %s denied by approval gate for agent %d "
                    "(status=%s, request_id=%s, reason=%s)",
                    tool_name, agent_id,
                    approval_outcome.status,
                    approval_outcome.request_id,
                    approval_outcome.reason,
                )
                return {
                    "success": False,
                    **approval_outcome.as_error_response(tool_name=tool_name),
                }

            # =========================================================
            # SECTION 1C: AEP OVERSIGHT DECISION
            # The capability-keyed autonomy-gating spine
            # (docs/architecture/AGENTIAL_AUTONOMY_GATING_SPINE.md,
            # protocol contracts in AUTONOMOUS_ECOSYSTEM_PROTOCOL.md).
            # Resolves the oversight level for this call from the
            # tool's capability tags through the cascading policy
            # (platform document → tenant overlay → agent/environment/
            # jurisdiction floors).
            #
            # This single chokepoint covers internal AND external
            # agents — the ExternalToolGateway executes through this
            # same call_tool path — so the decision is made exactly
            # once per call.
            #
            #   - log_only (soak): decision resolved + audited, call
            #     proceeds. Every autonomous action exercises the gate
            #     that governs it — the AEP recursive self-test.
            #   - enforced: agent_review / human_approval /
            #     dual_control / forbidden block with an agent-legible
            #     payload pointing at the existing approval and
            #     escalation affordances; autonomous / observed /
            #     notify proceed.
            #
            # Same fail-safe posture as the gates above: an exception
            # here blocks the call rather than silently passing it.
            try:
                from modules.services.oversight_dispatch import (
                    apply_oversight,
                    resolve_tool_oversight,
                )

                # The session stays open through apply_oversight: the L2
                # agent_review executor writes its verdict onto a
                # ToolApprovalRequest row on this session. await_decision
                # (used by the human-escalation path) opens its own
                # short-lived sessions per poll, so nothing here holds a
                # transaction across sleeps.
                _ovs_db = SessionLocal()
                try:
                    _ovs_decision = resolve_tool_oversight(
                        _ovs_db,
                        ecosystem_id=ecosystem_id,
                        agent_id=agent_id,
                        tool_name=tool_name,
                        server_name=_server_name_for_gate,
                        server_instance_id=server_id,
                    )
                    _ovs_error = await apply_oversight(
                        _ovs_db,
                        _ovs_decision,
                        tool_name=tool_name,
                        server_name=_server_name_for_gate,
                        agent_id=agent_id,
                        ecosystem_id=ecosystem_id,
                        tool_args=arguments,
                        conversation_id=conversation_id,
                    )
                finally:
                    _ovs_db.close()

                if _ovs_error is not None:
                    return _ovs_error
            except Exception as ovs_exc:
                logger.exception(
                    "Oversight decision raised for tool %s (server %d, "
                    "agent %d, ecosystem %d) — failing safe and blocking "
                    "the call: %s",
                    tool_name, server_id, agent_id, ecosystem_id, ovs_exc,
                )
                return {
                    "success": False,
                    "error": (
                        f"Tool call '{tool_name}' blocked: oversight gate "
                        "error (fail-safe). Operators: check the api logs."
                    ),
                    "oversight_status": "errored",
                }

        # =============================================================
        # SECTION 2: JWT GENERATION & CONTEXT HEADERS
        # Generate authentication tokens for MCP server access
        # =============================================================
        # Two auth dialects again (see _build_mcp_request_headers for the
        # contract). For external servers (liminal-game et al.) the
        # Authorization header must come from the registered AuthMinter;
        # the internal laborforge-mcp JWT below would be rejected with a
        # signature error.
        #
        # We look up the definition's auth_type here. If external, route
        # through the minter helper. If internal, keep the historical
        # laborforge-mcp internal-service JWT path so platform middleware
        # (rate limits, audit log, internal API access) continues to work
        # exactly as it did.
        external_auth_types = {"shared_secret_jwt", "oauth", "api_key"}
        _auth_lookup_db = SessionLocal()
        try:
            _server_for_auth = _auth_lookup_db.query(MCPServerInstance).filter(
                MCPServerInstance.id == server_id
            ).first()
            _definition_for_auth = None
            if _server_for_auth:
                _definition_for_auth = _auth_lookup_db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == _server_for_auth.definition_id
                ).first()
            _uses_external_auth = (
                _definition_for_auth is not None
                and (_definition_for_auth.auth_type or "none") in external_auth_types
            )
            if _uses_external_auth:
                _external_auth_headers = get_mcp_auth_headers(_server_for_auth, _auth_lookup_db) or {}
            else:
                _external_auth_headers = None
        finally:
            _auth_lookup_db.close()

        if _external_auth_headers is not None:
            # External server — Authorization from the AuthMinter
            context_headers = dict(_external_auth_headers)
            if "Authorization" not in context_headers:
                logger.warning(
                    "call_tool on external server id=%d (tool=%s) — minter "
                    "returned no Authorization header; call will likely fail.",
                    server_id, tool_name,
                )
        else:
            # Internal/platform server — laborforge-mcp internal JWT path
            from modules.api.internal_auth import generate_internal_jwt

            jwt_token = generate_internal_jwt(
                issuer="laborforge-mcp",
                subject=f"mcp-client-manager",
                ecosystem_id=ecosystem_id,
                server_id=server_id,
                agent_id=agent_id,
                user_id=user_id,
                conversation_id=conversation_id,
                scopes=["admin:read", "scheduler:read", "scheduler:trigger"],
                expiry_minutes=5
            )
            context_headers = {
                "Authorization": f"Bearer {jwt_token}",
            }

        # Tenant context headers — safe to attach on both paths. External
        # servers can ignore them; internal middleware needs them.
        if ecosystem_id:
            context_headers["X-Ecosystem-ID"] = str(ecosystem_id)
        if agent_id:
            context_headers["X-Agent-ID"] = str(agent_id)
        if user_id:
            context_headers["X-User-ID"] = str(user_id)
        if conversation_id:
            context_headers["X-Conversation-ID"] = str(conversation_id)

        # =============================================================
        # SECTION 3: GATEWAY TRANSPORT PATH
        # Handle gateway-based MCP servers via HTTP API
        # =============================================================
        try:
            # Check if this is a gateway-based server
            session_db = SessionLocal()
            try:
                server = session_db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                if not server:
                    logger.error("Server %d not found", server_id)
                    return {"success": False, "error": f"Server {server_id} not found"}
                
                definition = session_db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()
                
                transport_type = TransportType(server.connection_config.get("transport", definition.transport_type if definition else "stdio"))

                # Same context merge for gateway and stdio: gateway previously forwarded raw
                # LLM args to MCP runtime; internal tools need ecosystem_id in the payload.
                arguments_for_call = _merge_internal_mcp_context_into_arguments(
                    arguments,
                    definition=definition,
                    server=server,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    tool_name=tool_name,
                )

                # Use gateway HTTP API for gateway transport
                if transport_type == TransportType.GATEWAY:
                    result = await self._call_tool_via_gateway(
                        server, definition, tool_name, arguments_for_call, context_headers
                    )
                    # Record cost on successful gateway call
                    if result.get("success") and agent_id and action_cost > 0 and not is_exempt:
                        await self._record_mcp_cost(agent_id, tool_name, action_cost, server_id)
                    # Include cost info in response for logging/analytics
                    result["action_point_cost"] = action_cost
                    result["cost_exempt"] = is_exempt
                    return result
            finally:
                session_db.close()

            # =============================================================
            # SECTION 4: STANDARD MCP CONNECTION WITH RETRY
            # Retry transient connection failures with exponential backoff
            # =============================================================
            # Context merge for stdio: same as gateway (see arguments_for_call above). MCP
            # SDK does not pass headers on each call; internal tools need tenant args.

            max_attempts = 4
            base_delay = 0.5  # Start with 500ms
            max_delay = 5.0   # Cap at 5 seconds
            last_exc: Optional[Exception] = None
            result = None
            for attempt in range(1, max_attempts + 1):
                try:
                    async with self.get_connection(server_id, headers=context_headers) as session:
                        result = await session.call_tool(tool_name, arguments_for_call)
                    last_exc = None
                    break
                except Exception as e:
                    last_exc = e
                    # Determine if this is a transient error worth retrying
                    msg = str(e).lower()
                    exc_type_name = type(e).__name__
                    is_transient = (
                        isinstance(e, (ConnectionError, httpx.RequestError, asyncio.TimeoutError))
                        or "TaskGroup" in str(e)
                        or "ExceptionGroup" in str(e)
                        or "connect" in msg
                        or "timeout" in msg
                        or "connection refused" in msg
                        or "connection reset" in msg
                        or "temporary failure" in msg
                        or "server unavailable" in msg
                        or exc_type_name in ("TimeoutError", "ReadTimeout", "ConnectTimeout")
                    )
                    if attempt >= max_attempts or not is_transient:
                        raise
                    # Exponential backoff with jitter
                    delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                    logger.warning(
                        f"MCP tool {tool_name} attempt {attempt}/{max_attempts} failed: {e}. "
                        f"Retrying in {delay:.1f}s..."
                    )
                    await asyncio.sleep(delay)

            if last_exc is not None:
                raise last_exc

            if result is None:
                return {"success": False, "error": "MCP tool call returned no result"}

            # =============================================================
            # SECTION 5: RESPONSE PROCESSING
            # Parse structured and text content from MCP response
            # =============================================================
            # Handle both structured and unstructured content
            response = {
                "success": True,
                "content": [],
                "structured_content": None
            }

            # Extract text content (backward compatible)
            for content in getattr(result, "content", []) or []:
                if hasattr(content, "text"):
                    response["content"].append({
                        "type": "text",
                        "text": content.text
                    })

            # Extract structured content (2025-06-18 spec)
            if hasattr(result, "structuredContent") and getattr(result, "structuredContent"):
                response["structured_content"] = result.structuredContent

            # If the tool reports application-level failure via structured content,
            # treat it as a failed tool call (even if the transport succeeded).
            #
            # Many internal MCP tools follow the convention:
            #   {"success": false, "error": "...", "message": "..."}
            # If we don't respect that here, the wrapper will log it as success and the
            # platform won't surface the failure (leading to "no summaries/memories" with no logs).
            structured = response.get("structured_content")
            if isinstance(structured, dict):
                reported_success = structured.get("success")
                reported_error = structured.get("error")
                has_reported_error = reported_error is not None and str(reported_error).strip() != ""
                # Some status-style tools return diagnostic error details in a field like
                # {"success": true, "error": "<subprocess failure>"} while the tool call
                # itself succeeded. Only downgrade transport success when the tool
                # explicitly reported success=false, or when success is omitted and an
                # error payload is the only signal we have.
                if reported_success is False or (reported_success is None and has_reported_error):
                    response["success"] = False
                    # Prefer explicit error, then message, else generic.
                    response["error"] = (
                        str(reported_error).strip()
                        if has_reported_error
                        else str(structured.get("message") or "Tool reported failure").strip()
                    )

            # =============================================================
            # SECTION 6: COST RECORDING & RETURN
            # Deduct action points and return successful response
            # =============================================================
            # Record action point cost after successful execution
            if agent_id and action_cost > 0 and not is_exempt:
                await self._record_mcp_cost(agent_id, tool_name, action_cost, server_id)

            # Include cost info in response for logging/analytics
            response["action_point_cost"] = action_cost
            response["cost_exempt"] = is_exempt

            # Surface pay-gate events so the graph executor can emit
            # ``payment_gate`` SSE chunks to the streaming UI. Empty
            # when the tool wasn't gated; harmless to attach when it
            # was — the executor's drain step looks for this key.
            if _payment_gate_events:
                response["_payment_gate_events"] = list(_payment_gate_events)

            return response

        # =============================================================
        # SECTION 7: ERROR HANDLING & LOGGING
        # Throttled error logging with rich diagnostic context
        # =============================================================
        except Exception as e:
            # Log to database for /logging visibility
            try:
                db_sess = SessionLocal()
                try:
                    server_record = db_sess.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                    eco_id = server_record.ecosystem_id if server_record else None
                finally:
                    db_sess.close()
            except Exception:
                eco_id = None
            # Best-effort server URL for debugging
            server_url = None
            definition_name = None
            try:
                s = SessionLocal()
                try:
                    server = s.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                    if server:
                        server_url = server.connection_config.get("url") if isinstance(server.connection_config, dict) else None
                        try:
                            definition = s.query(MCPServerDefinition).filter(MCPServerDefinition.id == server.definition_id).first()
                            definition_name = getattr(definition, "name", None) if definition else None
                        except Exception:
                            definition_name = None
                finally:
                    s.close()
            except Exception:
                server_url = None

            # Reduce log spam when a server is down while keeping tool-level failures actionable.
            summary = _summarize_exception_for_logs(e)
            short_err = str(e)
            if len(short_err) > 260:
                short_err = short_err[:260] + "..."

            is_connectionish = isinstance(e, ConnectionError) or "connection" in short_err.lower() or "connect" in short_err.lower()
            # Key throttle by physical endpoint (definition+url) so per-ecosystem instances
            # pointing to the same container don’t multiply log spam.
            throttle_basis = (definition_name or "unknown", server_url or f"server:{server_id}")
            throttle_key = (throttle_basis, tool_name, "tool_call_connection_error")
            last_ts = _MCP_WARNING_THROTTLE.get(throttle_key)
            now_ts = _time.time()

            if (not is_connectionish) or (last_ts is None) or ((now_ts - last_ts) >= _MCP_WARNING_THROTTLE_SECONDS):
                if is_connectionish:
                    _MCP_WARNING_THROTTLE[throttle_key] = now_ts

                display_url = server_url or "unknown"
                msg = f"MCP tool call failed (server_id={server_id}, tool={tool_name}, url={display_url}): {short_err}"

                # Use WARNING for connection errors (transient), ERROR for other failures
                log_level = "WARNING" if is_connectionish else "ERROR"
                log_mcp_error(
                    server_id,
                    eco_id,
                    msg,
                    e,
                    level=log_level,
                    details={
                        "tool_name": tool_name,
                        "server_url": server_url,
                        "definition_name": definition_name,
                        "arguments_keys": list(arguments.keys()) if isinstance(arguments, dict) else None,
                        "arguments_preview": str(arguments)[:2000] if arguments is not None else None,
                        "agent_id": agent_id,
                        "conversation_id": conversation_id,
                        "impact": "agent_tool_call_failed",
                        "error_classification": summary.get("classification"),
                        "root_causes": summary.get("causes"),
                    },
                    tb=_traceback.format_exc(),
                )
            return {
                "success": False,
                "error": str(e)
            }
    
    async def _check_mcp_quota(
        self,
        agent_id: int,
        ecosystem_id: int,
        tool_name: str,
        user_initiated: bool = False,
        server_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Check if agent has quota to execute an MCP tool.

        Checks both:
        1. Circuit breaker for known-exhausted agents (fast path)
        2. Rate limits (calls per minute via sliding window)
        3. Action point quota (overall resource budget)

        Returns:
            Dict with allowed, reason, cost, exempt fields
        """
        try:
            # Circuit breaker: fast-fail for known-exhausted agents
            # This prevents repeated database lookups for agents that are exhausted
            if agent_id:
                circuit_result = _check_quota_circuit_breaker(agent_id)
                if circuit_result:
                    return circuit_result

            # First check rate limits (sliding window)
            if server_id and agent_id:
                from modules.mcp.rate_limiter import get_mcp_rate_limiter

                rate_limiter = get_mcp_rate_limiter()
                rate_result = rate_limiter.check_rate_limit(
                    agent_id=agent_id,
                    server_id=server_id,
                    tool_name=tool_name
                )

                if not rate_result.allowed:
                    return {
                        "allowed": False,
                        "reason": rate_result.reason,
                        "cost": 0,
                        "exempt": False,
                        "rate_limited": True,
                        "retry_after_seconds": rate_result.retry_after_seconds,
                        "current_count": rate_result.current_count,
                        "limit": rate_result.limit
                    }

            cost_service = get_action_cost_service()

            # Build context for exemption check
            context = {
                "user_initiated": user_initiated,
                "explicit_user_request": user_initiated,
            }

            # Get MCP tool/server cost (tool-level overrides server-level)
            base_cost = 3  # Default MCP call cost
            if server_id:
                db = SessionLocal()
                try:
                    # First check for tool-level cost override
                    tool_record = db.query(MCPDiscoveredTool).filter(
                        MCPDiscoveredTool.server_instance_id == server_id,
                        MCPDiscoveredTool.tool_name == tool_name
                    ).first()

                    if tool_record and tool_record.action_point_cost is not None:
                        # Tool has a specific cost override
                        base_cost = tool_record.action_point_cost
                    else:
                        # Fall back to server's base cost
                        server = db.query(MCPServerInstance).filter(
                            MCPServerInstance.id == server_id
                        ).first()
                        if server and server.base_action_point_cost:
                            base_cost = server.base_action_point_cost
                finally:
                    db.close()

            # Get cost with exemption check
            cost_result = cost_service.get_cost_with_exemption_check(
                ecosystem_id=ecosystem_id,
                action_type="mcp_call",
                tool_name=tool_name,
                context=context
            )

            # Determine actual cost:
            # - If exempt, cost is 0
            # - If tool has explicit 0 cost in config (e.g., system housekeeping tools), respect that
            # - Otherwise, use max of config cost and server's base cost
            if cost_result.exempt:
                actual_cost = 0
            elif cost_result.cost == 0:
                # Tool has explicit 0 cost in config (system tools like create_summary)
                actual_cost = 0
            else:
                actual_cost = max(cost_result.cost, base_cost)

            # If exempt, allow without quota check — but still bump the
            # rate-limit counters so the activity shows up in dashboards.
            # Policy: "exempt" means "don't block", not "invisible".
            if cost_result.exempt:
                logger.debug(
                    f"MCP tool {tool_name} exempt from quota: {cost_result.exempt_reason}"
                )
                try:
                    db = SessionLocal()
                    try:
                        QuotaManager(db).record_exempt_action(
                            agent_id=agent_id,
                            action_type="mcp_call",
                            context={
                                "tool_name": tool_name,
                                "server_id": server_id,
                            },
                            exempt_reason=cost_result.exempt_reason,
                        )
                    finally:
                        db.close()
                except Exception as e:
                    logger.debug(
                        f"Failed to record exempt MCP call count for agent {agent_id}: {e}"
                    )
                return {
                    "allowed": True,
                    "reason": "exempt",
                    "cost": 0,
                    "exempt": True,
                    "exempt_reason": cost_result.exempt_reason
                }

            # Check quota using sync method (called from async context)
            db = SessionLocal()
            try:
                quota_manager = QuotaManager(db)
                quota_result = quota_manager.check_action_allowed_sync(
                    agent_id=agent_id,
                    action_type="mcp_call",
                    context={
                        "tool_name": tool_name,
                        "server_id": server_id,
                        "mcp_server": (context or {}).get("server_name") or (context or {}).get("mcp_server"),
                    },
                    estimated_cost=actual_cost
                )

                # Record circuit breaker if quota is exhausted
                if not quota_result.allowed and "Insufficient action points" in quota_result.reason:
                    retry_after = quota_result.retry_after if hasattr(quota_result, 'retry_after') else None
                    _record_quota_exhausted(agent_id, retry_after)

                return {
                    "allowed": quota_result.allowed,
                    "reason": quota_result.reason,
                    "cost": actual_cost,
                    "exempt": False,
                    "remaining_quota": quota_result.remaining_quota
                }
            finally:
                db.close()
            
        except Exception as e:
            logger.error(f"Failed to check MCP quota for agent {agent_id}: {e}")
            # Fail-safe: deny by default when quota service is unavailable
            # This prevents quota bypass if the quota system is down
            # To allow fail-open (legacy behavior), set QUOTA_FAIL_OPEN=true env var
            import os
            fail_open = os.getenv("QUOTA_FAIL_OPEN", "false").lower() == "true"
            if fail_open:
                logger.warning(f"Quota check failed for agent {agent_id}, allowing due to QUOTA_FAIL_OPEN=true")
                return {"allowed": True, "reason": "quota_check_failed_allow", "cost": 0, "exempt": False}
            else:
                logger.warning(f"Quota check failed for agent {agent_id}, denying for safety")
                return {"allowed": False, "reason": "quota_service_unavailable", "cost": 0, "exempt": False}
    
    async def _record_mcp_cost(
        self,
        agent_id: int,
        tool_name: str,
        cost: int,
        server_id: Optional[int] = None
    ) -> None:
        """
        Record action point cost for an MCP tool execution.

        Also records the call for daily quota tracking via the rate limiter.
        """
        try:
            db = SessionLocal()
            try:
                quota_manager = QuotaManager(db)

                result = quota_manager.deduct_action_points(
                    agent_id=agent_id,
                    action_type="mcp_call",
                    cost=cost,
                    action_details={
                        "tool_name": tool_name,
                        "server_id": server_id
                    },
                    reasoning=f"MCP tool execution: {tool_name}"
                )

                logger.debug(
                    f"Recorded {cost} action points for MCP tool {tool_name} "
                    f"(agent {agent_id}, remaining: {result.get('remaining_quota', 'unknown')})"
                )

                # Also record for daily quota tracking
                if server_id:
                    from modules.mcp.rate_limiter import get_mcp_rate_limiter
                    rate_limiter = get_mcp_rate_limiter()
                    rate_limiter.record_call(server_id, db)

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to record MCP cost for agent {agent_id}: {e}")
    
    def get_connection_status(self, server_id: int) -> Dict[str, Any]:
        """
        Get connection status for a server.
        
        Args:
            server_id: ID of the MCP server instance
            
        Returns:
            Connection status information
        """
        connections = self._connections.get(server_id, [])
        
        if not connections:
            return {
                "status": ConnectionStatus.DISCONNECTED,
                "connection_count": 0
            }
        
        healthy_count = sum(1 for c in connections if c.status == ConnectionStatus.CONNECTED)
        
        return {
            "status": ConnectionStatus.CONNECTED if healthy_count > 0 else ConnectionStatus.ERROR,
            "connection_count": len(connections),
            "healthy_count": healthy_count,
            "error_count": sum(c.error_count for c in connections),
            "last_health_check": max((c.last_health_check for c in connections), default=None),
            "last_error": next((c.last_error for c in connections if c.last_error), None)
        }
    
    async def _discover_tools_via_gateway(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition,
        ecosystem_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Discover tools from an MCP server via the MCP Runtime Gateway.
        
        This is used for stdio-based MCP servers (HeyGen, Firecrawl) that are
        proxied through the Node.js gateway service.
        
        Args:
            server: MCP server instance
            definition: MCP server definition
            ecosystem_id: Ecosystem ID for multi-tenant context logging
            
        Returns:
            List of discovered tools
        """
        try:
            gateway_url = server.connection_config.get("gateway_url", _default_mcp_runtime_gateway_url())
            server_name = definition.name

            # Get secrets and OAuth token using the appropriate provider
            import base64
            session_db = SessionLocal()
            try:
                raw_secrets = get_mcp_server_secrets(server, session_db)
                # Check if server uses OAuth - get token if so
                oauth_token = None
                if definition.auth_type == 'oauth':
                    oauth_token = get_mcp_oauth_token(server, session_db)
            finally:
                session_db.close()

            # Map secrets to environment variable names expected by MCP server
            secrets = {}
            for key, value in raw_secrets.items():
                if key == "api_key":
                    # Decode the API key if it's base64 encoded (from database storage)
                    try:
                        decoded_value = base64.b64decode(value).decode('utf-8')
                    except Exception:
                        # If decoding fails, use the value as-is
                        decoded_value = value

                    # Convert to uppercase env var name (e.g., HEYGEN_API_KEY)
                    env_key = f"{server_name.upper()}_API_KEY"
                    secrets[env_key] = decoded_value
                else:
                    secrets[key] = value

            # Check for install_command in capability_metadata (registry-sourced servers)
            install_command = None
            if definition.capability_metadata:
                install_command = definition.capability_metadata.get("install_command")

            logger.info(
                "Discovering tools via gateway: server=%s, instance=%d, ecosystem=%s, oauth=%s, dynamic=%s",
                server_name,
                server.id,
                ecosystem_id,
                "yes" if oauth_token else "no",
                "yes" if install_command else "no"
            )

            # Build request payload
            request_payload = {
                "instance_id": server.id,
                "secrets": secrets
            }
            # Include install_command for dynamic server configuration (registry-sourced servers)
            if install_command:
                request_payload["install_command"] = install_command
            # Include OAuth token for OAuth-authenticated servers
            if oauth_token:
                request_payload["oauth_token"] = oauth_token

            from modules.mcp.constants import MCPTimeouts
            async with httpx.AsyncClient(timeout=MCPTimeouts.HTTP_REQUEST) as client:
                response = await client.post(
                    f"{gateway_url}/mcp/{server_name}/tools",
                    json=request_payload
                )
                response.raise_for_status()
                result = response.json()

            if not isinstance(result, dict):
                logger.error("Gateway tool discovery returned invalid JSON type: %s", type(result).__name__)
                return []
            
            if _is_explicit_gateway_failure(result):
                logger.error("Gateway tool discovery failed: %s", result.get("error"))
                return []
            
            tools = result.get("tools", [])
            logger.info("Discovered %d tools via gateway for %s", len(tools), server_name)
            
            # Convert gateway format to standard format
            return [{
                "name": tool["name"],
                "description": tool.get("description", ""),
                "input_schema": tool.get("inputSchema", {}),
                "output_schema": tool.get("outputSchema")
            } for tool in tools]
            
        except Exception as e:
            logger.error("Error discovering tools via gateway: %s", str(e), exc_info=True)
            return []
    
    async def _call_tool_via_gateway(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition,
        tool_name: str,
        arguments: Dict[str, Any],
        context_headers: Optional[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        """
        Call a tool on an MCP server via the MCP Runtime Gateway.
        
        Args:
            server: MCP server instance
            definition: MCP server definition
            tool_name: Name of the tool to call
            arguments: Tool arguments
            context_headers: Optional multi-tenant context headers
            
        Returns:
            Tool execution result
        """
        try:
            gateway_url = server.connection_config.get("gateway_url", _default_mcp_runtime_gateway_url())
            server_name = definition.name

            # Get secrets and OAuth token using the appropriate provider
            session_db = SessionLocal()
            try:
                raw_secrets = get_mcp_server_secrets(server, session_db)
                # Check if server uses OAuth - get token if so
                oauth_token = None
                if definition.auth_type == 'oauth':
                    oauth_token = get_mcp_oauth_token(server, session_db)
            finally:
                session_db.close()

            # Map secrets to environment variable names expected by MCP server
            secrets = {}
            for key, value in raw_secrets.items():
                if key == "api_key":
                    env_key = f"{server_name.upper()}_API_KEY"
                    secrets[env_key] = value
                else:
                    secrets[key] = value

            # Check for install_command in capability_metadata (registry-sourced servers)
            install_command = None
            if definition.capability_metadata:
                install_command = definition.capability_metadata.get("install_command")

            logger.info(
                "Calling tool via gateway: server=%s, tool=%s, instance_id=%d, oauth=%s, dynamic=%s",
                server_name,
                tool_name,
                server.id,
                "yes" if oauth_token else "no",
                "yes" if install_command else "no"
            )

            # Build request payload
            request_payload = {
                "instance_id": server.id,
                "tool_name": tool_name,
                "arguments": arguments,
                "secrets": secrets
            }
            # Include install_command for dynamic server configuration (registry-sourced servers)
            if install_command:
                request_payload["install_command"] = install_command
            # Include OAuth token for OAuth-authenticated servers
            if oauth_token:
                request_payload["oauth_token"] = oauth_token

                # SEC-021: Audit OAuth token injection into gateway request
                try:
                    from modules.security.audit_service import SecurityAudit, SecurityEventType
                    import hashlib

                    # Create token hash for tracking (don't log actual token)
                    token_hash = hashlib.sha256(oauth_token.encode()).hexdigest()[:16]

                    audit_db = SessionLocal()
                    try:
                        SecurityAudit.log_sync(
                            event_type=SecurityEventType.OAUTH_TOKEN_INJECTED,
                            db=audit_db,
                            ecosystem_id=server.ecosystem_id,
                            resource_type="mcp_tool_call",
                            resource_id=server.id,
                            details={
                                "server_name": server_name,
                                "tool_name": tool_name,
                                "token_hash": token_hash,
                                "gateway_url": gateway_url,
                            }
                        )
                    finally:
                        audit_db.close()
                except Exception as audit_error:
                    logger.debug(f"Failed to log OAuth token injection audit: {audit_error}")

            from modules.mcp.constants import MCPTimeouts
            async with httpx.AsyncClient(timeout=MCPTimeouts.TOOL_EXECUTION) as client:
                response = await client.post(
                    f"{gateway_url}/mcp/{server_name}/call",
                    json=request_payload,
                    headers=context_headers or {}  # Add multi-tenant context headers
                )
                response.raise_for_status()
                result = response.json()

            if not isinstance(result, dict):
                logger.error("Gateway tool call returned invalid JSON type: %s", type(result).__name__)
                return {
                    "success": False,
                    "error": f"Gateway returned invalid JSON type: {type(result).__name__}",
                    "content": [],
                }
            
            if _is_explicit_gateway_failure(result):
                error = result.get("error", "Unknown error")
                logger.error("Gateway tool call failed: %s", error)
                return {
                    "success": False,
                    "error": error,
                    "content": []
                }
            
            return {
                "success": True,
                "content": result.get("result", [])
            }
            
        except Exception as e:
            logger.error("Error calling tool via gateway: %s", str(e), exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "content": []
            }

    async def _discover_resources_via_gateway(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition,
        ecosystem_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Discover resources from an MCP server via the MCP Runtime Gateway.

        Args:
            server: MCP server instance
            definition: MCP server definition
            ecosystem_id: Ecosystem ID for multi-tenant context logging

        Returns:
            List of discovered resources
        """
        try:
            gateway_url = server.connection_config.get("gateway_url", _default_mcp_runtime_gateway_url())
            server_name = definition.name

            # Get secrets and OAuth token
            session_db = SessionLocal()
            try:
                raw_secrets = get_mcp_server_secrets(server, session_db)
                oauth_token = None
                if definition.auth_type == 'oauth':
                    oauth_token = get_mcp_oauth_token(server, session_db)
            finally:
                session_db.close()

            # Map secrets to environment variable names
            secrets = {}
            for key, value in raw_secrets.items():
                if key == "api_key":
                    env_key = f"{server_name.upper()}_API_KEY"
                    secrets[env_key] = value
                else:
                    secrets[key] = value

            # Check for install_command in capability_metadata (registry-sourced servers)
            install_command = None
            if definition.capability_metadata:
                install_command = definition.capability_metadata.get("install_command")

            logger.info(
                "Discovering resources via gateway: server=%s, instance=%d, ecosystem=%s, dynamic=%s",
                server_name, server.id, ecosystem_id, "yes" if install_command else "no"
            )

            request_payload = {
                "instance_id": server.id,
                "secrets": secrets
            }
            if install_command:
                request_payload["install_command"] = install_command
            if oauth_token:
                request_payload["oauth_token"] = oauth_token

            from modules.mcp.constants import MCPTimeouts
            async with httpx.AsyncClient(timeout=MCPTimeouts.HTTP_REQUEST) as client:
                response = await client.post(
                    f"{gateway_url}/mcp/{server_name}/resources",
                    json=request_payload
                )
                response.raise_for_status()
                result = response.json()

            if not isinstance(result, dict) or _is_explicit_gateway_failure(result):
                logger.error("Gateway resource discovery failed: %s", result.get("error") if isinstance(result, dict) else "Invalid response")
                return []

            resources = result.get("resources", [])
            logger.info("Discovered %d resources via gateway for %s", len(resources), server_name)

            return [{
                "uri": r.get("uri", ""),
                "name": r.get("name", ""),
                "description": r.get("description"),
                "mime_type": r.get("mimeType"),
            } for r in resources]

        except Exception as e:
            logger.error("Error discovering resources via gateway: %s", str(e), exc_info=True)
            return []

    async def _discover_prompts_via_gateway(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition,
        ecosystem_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Discover prompts from an MCP server via the MCP Runtime Gateway.

        Args:
            server: MCP server instance
            definition: MCP server definition
            ecosystem_id: Ecosystem ID for multi-tenant context logging

        Returns:
            List of discovered prompts
        """
        try:
            gateway_url = server.connection_config.get("gateway_url", _default_mcp_runtime_gateway_url())
            server_name = definition.name

            session_db = SessionLocal()
            try:
                raw_secrets = get_mcp_server_secrets(server, session_db)
                oauth_token = None
                if definition.auth_type == 'oauth':
                    oauth_token = get_mcp_oauth_token(server, session_db)
            finally:
                session_db.close()

            secrets = {}
            for key, value in raw_secrets.items():
                if key == "api_key":
                    env_key = f"{server_name.upper()}_API_KEY"
                    secrets[env_key] = value
                else:
                    secrets[key] = value

            # Check for install_command in capability_metadata (registry-sourced servers)
            install_command = None
            if definition.capability_metadata:
                install_command = definition.capability_metadata.get("install_command")

            logger.info(
                "Discovering prompts via gateway: server=%s, instance=%d, ecosystem=%s, dynamic=%s",
                server_name, server.id, ecosystem_id, "yes" if install_command else "no"
            )

            request_payload = {
                "instance_id": server.id,
                "secrets": secrets
            }
            if install_command:
                request_payload["install_command"] = install_command
            if oauth_token:
                request_payload["oauth_token"] = oauth_token

            from modules.mcp.constants import MCPTimeouts
            async with httpx.AsyncClient(timeout=MCPTimeouts.HTTP_REQUEST) as client:
                response = await client.post(
                    f"{gateway_url}/mcp/{server_name}/prompts",
                    json=request_payload
                )
                response.raise_for_status()
                result = response.json()

            if not isinstance(result, dict) or _is_explicit_gateway_failure(result):
                logger.error("Gateway prompt discovery failed: %s", result.get("error") if isinstance(result, dict) else "Invalid response")
                return []

            prompts = result.get("prompts", [])
            logger.info("Discovered %d prompts via gateway for %s", len(prompts), server_name)

            return [{
                "name": p.get("name", ""),
                "description": p.get("description"),
                "arguments": p.get("arguments", []),
            } for p in prompts]

        except Exception as e:
            logger.error("Error discovering prompts via gateway: %s", str(e), exc_info=True)
            return []

    async def _read_resource_via_gateway(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition,
        uri: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Read a resource from an MCP server via the MCP Runtime Gateway.

        Args:
            server: MCP server instance
            definition: MCP server definition
            uri: Resource URI to read
            ecosystem_id: Ecosystem ID for multi-tenant context

        Returns:
            Dict with resource contents
        """
        try:
            gateway_url = server.connection_config.get("gateway_url", _default_mcp_runtime_gateway_url())
            server_name = definition.name

            session_db = SessionLocal()
            try:
                raw_secrets = get_mcp_server_secrets(server, session_db)
                oauth_token = None
                if definition.auth_type == 'oauth':
                    oauth_token = get_mcp_oauth_token(server, session_db)
            finally:
                session_db.close()

            secrets = {}
            for key, value in raw_secrets.items():
                if key == "api_key":
                    env_key = f"{server_name.upper()}_API_KEY"
                    secrets[env_key] = value
                else:
                    secrets[key] = value

            # Check for install_command in capability_metadata (registry-sourced servers)
            install_command = None
            if definition.capability_metadata:
                install_command = definition.capability_metadata.get("install_command")

            request_payload = {
                "instance_id": server.id,
                "uri": uri,
                "secrets": secrets
            }
            if install_command:
                request_payload["install_command"] = install_command
            if oauth_token:
                request_payload["oauth_token"] = oauth_token

            from modules.mcp.constants import MCPTimeouts
            async with httpx.AsyncClient(timeout=MCPTimeouts.HTTP_REQUEST) as client:
                response = await client.post(
                    f"{gateway_url}/mcp/{server_name}/resources/read",
                    json=request_payload
                )
                response.raise_for_status()
                result = response.json()

            if not isinstance(result, dict) or _is_explicit_gateway_failure(result):
                return {"success": False, "error": result.get("error") if isinstance(result, dict) else "Invalid response"}

            return {
                "success": True,
                "contents": result.get("contents", []),
            }

        except Exception as e:
            logger.error("Error reading resource via gateway: %s", str(e), exc_info=True)
            return {"success": False, "error": str(e)}

    async def _get_prompt_via_gateway(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition,
        prompt_name: str,
        arguments: Optional[Dict[str, str]],
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get a prompt from an MCP server via the MCP Runtime Gateway.

        Args:
            server: MCP server instance
            definition: MCP server definition
            prompt_name: Name of the prompt
            arguments: Optional prompt arguments
            ecosystem_id: Ecosystem ID for multi-tenant context

        Returns:
            Dict with prompt messages
        """
        try:
            gateway_url = server.connection_config.get("gateway_url", _default_mcp_runtime_gateway_url())
            server_name = definition.name

            session_db = SessionLocal()
            try:
                raw_secrets = get_mcp_server_secrets(server, session_db)
                oauth_token = None
                if definition.auth_type == 'oauth':
                    oauth_token = get_mcp_oauth_token(server, session_db)
            finally:
                session_db.close()

            secrets = {}
            for key, value in raw_secrets.items():
                if key == "api_key":
                    env_key = f"{server_name.upper()}_API_KEY"
                    secrets[env_key] = value
                else:
                    secrets[key] = value

            # Check for install_command in capability_metadata (registry-sourced servers)
            install_command = None
            if definition.capability_metadata:
                install_command = definition.capability_metadata.get("install_command")

            request_payload = {
                "instance_id": server.id,
                "prompt_name": prompt_name,
                "arguments": arguments or {},
                "secrets": secrets
            }
            if install_command:
                request_payload["install_command"] = install_command
            if oauth_token:
                request_payload["oauth_token"] = oauth_token

            from modules.mcp.constants import MCPTimeouts
            async with httpx.AsyncClient(timeout=MCPTimeouts.HTTP_REQUEST) as client:
                response = await client.post(
                    f"{gateway_url}/mcp/{server_name}/prompts/get",
                    json=request_payload
                )
                response.raise_for_status()
                result = response.json()

            if not isinstance(result, dict) or _is_explicit_gateway_failure(result):
                return {"success": False, "error": result.get("error") if isinstance(result, dict) else "Invalid response"}

            return {
                "success": True,
                "messages": result.get("messages", []),
                "description": result.get("description"),
            }

        except Exception as e:
            logger.error("Error getting prompt via gateway: %s", str(e), exc_info=True)
            return {"success": False, "error": str(e)}


# Global singleton instance with lifecycle management
_client_manager: Optional[MCPClientManager] = None
_manager_lock = threading.Lock()


class ManagerState(Enum):
    """MCP Client Manager lifecycle states.

    State transitions:
        UNINITIALIZED → INITIALIZING → READY ⇄ SHUTTING_DOWN → SHUTDOWN

    LIFECYCLE CONTRACT:
    - UNINITIALIZED: Manager not created yet
    - INITIALIZING: Manager being created (single-threaded)
    - READY: Manager available for use
    - SHUTTING_DOWN: Shutdown in progress, reject new requests
    - SHUTDOWN: Manager destroyed, must re-initialize
    """
    UNINITIALIZED = "uninitialized"
    INITIALIZING = "initializing"
    READY = "ready"
    SHUTTING_DOWN = "shutting_down"
    SHUTDOWN = "shutdown"


_manager_state: ManagerState = ManagerState.UNINITIALIZED


class ManagerNotReadyError(Exception):
    """Raised when trying to use manager before initialization or after shutdown."""
    def __init__(self, state: ManagerState, message: str = None):
        self.state = state
        msg = message or f"MCP Client Manager is {state.value}"
        super().__init__(msg)


def get_manager_state() -> ManagerState:
    """Get current manager state for diagnostics."""
    return _manager_state


def get_mcp_client_manager() -> MCPClientManager:
    """Get the global MCP client manager instance.

    LIFECYCLE CONTRACT:
    - Thread-safe singleton access
    - Raises ManagerNotReadyError if manager is shutting down or shutdown
    - Creates manager on first call (lazy initialization)

    Returns:
        MCPClientManager instance

    Raises:
        ManagerNotReadyError: If manager is not available
    """
    global _client_manager, _manager_state

    with _manager_lock:
        # Check if manager is in a usable state
        if _manager_state == ManagerState.SHUTTING_DOWN:
            raise ManagerNotReadyError(
                _manager_state,
                "MCP Client Manager is shutting down. Cannot accept new requests."
            )
        if _manager_state == ManagerState.SHUTDOWN:
            raise ManagerNotReadyError(
                _manager_state,
                "MCP Client Manager has been shutdown. Restart required."
            )

        # Lazy initialization
        if _client_manager is None:
            _manager_state = ManagerState.INITIALIZING
            try:
                _client_manager = MCPClientManager()
                _manager_state = ManagerState.READY
                logger.info("MCP Client Manager created (lazy initialization)")
            except Exception as e:
                _manager_state = ManagerState.SHUTDOWN
                logger.critical(f"Failed to create MCP Client Manager: {e}")
                raise ManagerNotReadyError(
                    ManagerState.SHUTDOWN,
                    f"MCP Client Manager creation failed: {e}"
                ) from e

        return _client_manager


async def initialize_mcp_client_manager():
    """Initialize the global MCP client manager.

    LIFECYCLE CONTRACT:
    - Thread-safe initialization
    - Idempotent - safe to call multiple times
    - Sets state to READY on success
    """
    global _manager_state

    with _manager_lock:
        if _manager_state == ManagerState.READY:
            logger.debug("MCP Client Manager already initialized")
            return
        if _manager_state == ManagerState.SHUTTING_DOWN:
            raise ManagerNotReadyError(
                _manager_state,
                "Cannot initialize - manager is shutting down"
            )

    manager = get_mcp_client_manager()
    await manager.initialize()

    with _manager_lock:
        _manager_state = ManagerState.READY

    logger.info("Global MCP client manager initialized")


async def shutdown_mcp_client_manager():
    """Shutdown the global MCP client manager.

    LIFECYCLE CONTRACT:
    - Thread-safe shutdown
    - Sets state to SHUTTING_DOWN before shutdown (blocks new requests)
    - Sets state to SHUTDOWN after completion
    - Idempotent - safe to call multiple times
    """
    global _client_manager, _manager_state

    with _manager_lock:
        if _manager_state in (ManagerState.SHUTDOWN, ManagerState.UNINITIALIZED):
            logger.debug("MCP Client Manager already shutdown or never initialized")
            return
        if _manager_state == ManagerState.SHUTTING_DOWN:
            logger.warning("MCP Client Manager shutdown already in progress")
            return

        # Mark as shutting down to reject new requests
        _manager_state = ManagerState.SHUTTING_DOWN
        manager_to_shutdown = _client_manager

    # Perform shutdown outside lock to avoid blocking
    if manager_to_shutdown:
        try:
            await manager_to_shutdown.shutdown()
            logger.info("MCP Client Manager shutdown complete")
        except Exception as e:
            logger.error(f"Error during MCP Client Manager shutdown: {e}")

    with _manager_lock:
        _client_manager = None
        _manager_state = ManagerState.SHUTDOWN

