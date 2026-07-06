"""
MCP Tool Execution Wrappers

Wraps MCP tools as LangChain tools so they can be used by agents.
Handles connection management, error handling, and logging.

Features:
- Convert MCP tools to LangChain Tool format
- Handle connection pooling via MCPClientManager
- Comprehensive error handling and retries
- Tool call logging for auditing
- Rate limiting per agent/server
"""

import logging
import json
import re
import hashlib
import os
import threading
import time as _time
import traceback as _traceback
from typing import Dict, Any, Optional, List, Callable, Union
from datetime import datetime, timezone
from langchain.tools import BaseTool
from pydantic import BaseModel, Field, PrivateAttr
from sqlalchemy.orm import Session

from modules.models import MCPToolCallLog, AgentMCPPermission
from modules.database import SessionLocal
from modules.mcp.client_manager import get_mcp_client_manager, log_mcp_error, ManagerNotReadyError
from modules.telemetry.spans import mcp_tool_call_span
from modules.log_handlers.database_handler import LoggingContext

logger = logging.getLogger(__name__)


NON_CIRCUIT_FAILURE_MARKERS = (
    "action blocked:",
    "activity_blocked:",
    "already exists",
    "concurrency limit reached",
    "conversation ",
    "forbidden",
    "invalid ",
    "not authorized",
    "not found",
    "permission denied",
    "quota_exceeded",
    "rate limit exceeded",
    "unauthorized",
    "validation",
)


def classify_tool_circuit_failure(error_message: Optional[str]) -> tuple[bool, str]:
    """
    Decide whether a tool failure should affect the tool-level circuit breaker.

    Tool circuits are for broken infrastructure, not normal tool outcomes or
    model/user argument mistakes. If a healthy tool says "entity not found",
    "rate limit exceeded", or "concurrency limit reached", hiding that tool
    from future agents makes the platform look less capable than it is.
    """
    err_lower = (error_message or "").strip().lower()
    if not err_lower:
        return True, "unknown"

    if any(marker in err_lower for marker in NON_CIRCUIT_FAILURE_MARKERS):
        if "permission" in err_lower or "denied" in err_lower or "unauthorized" in err_lower or "forbidden" in err_lower:
            return False, "permission"
        if "validation" in err_lower or "invalid" in err_lower:
            return False, "validation"
        if "rate limit" in err_lower or "quota" in err_lower or "concurrency limit" in err_lower:
            return False, "throttle"
        if "not found" in err_lower:
            return False, "not_found"
        return False, "business"

    if "timeout" in err_lower or "timed out" in err_lower:
        return True, "timeout"
    if "connection" in err_lower or "connect" in err_lower:
        return True, "connection"

    return True, "unknown"


def _allow_missing_permission_context() -> bool:
    """Compatibility escape hatch for legacy internal/test callers."""
    return (os.getenv("MCP_PERMISSION_ALLOW_MISSING_CONTEXT", "false") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


class PermissionCheckError(Exception):
    """Raised when permission validation fails due to system error.

    SECURITY CONTRACT: Permission checks MUST either:
    1. Return (True, None) - explicitly allowed
    2. Return (False, reason) - explicitly denied
    3. Raise PermissionCheckError - system failure, fail-closed

    Never silently fail open on exceptions.
    """
    def __init__(self, message: str, retriable: bool = False):
        super().__init__(message)
        self.retriable = retriable


class ContextInvariantError(Exception):
    """Raised when execution context invariants are violated.

    SECURITY CONTRACT: Context invariants MUST be validated before execution:
    - ecosystem_id must match agent.ecosystem_id (unless agent is system agent)
    - user_id must be member of ecosystem (if provided)
    - conversation_id must belong to ecosystem (if provided)

    Violations indicate either a bug or an attempted privilege escalation.
    """
    pass


def validate_context_invariants(
    agent_id: int,
    ecosystem_id: int,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    db: Optional[Session] = None
) -> tuple[bool, Optional[str]]:
    """
    Validate that execution context is internally consistent.

    MULTI-TENANCY CONTRACT:
    - Prevents ecosystem_id mismatches that could leak data across tenants
    - Validates that provided context IDs belong to the same ecosystem
    - Raises ContextInvariantError on system failures (fail-closed)

    Args:
        agent_id: ID of the executing agent
        ecosystem_id: Claimed ecosystem ID for the execution
        user_id: Optional user ID (validated for ecosystem membership)
        conversation_id: Optional conversation ID (validated for ecosystem ownership)
        db: Optional database session (created if not provided)

    Returns:
        Tuple of (is_valid, error_reason)

    Raises:
        ContextInvariantError: If validation cannot complete due to system error
    """
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    try:
        from modules.models import Agent, Conversation, User, UserEcosystemMembership

        # Validate agent exists and ecosystem matches
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return False, f"Agent {agent_id} not found"

        # System agents can operate in any ecosystem (by design)
        if not agent.is_platform_agent:
            if agent.ecosystem_id != ecosystem_id:
                logger.warning(
                    f"Context invariant violation: agent {agent_id} belongs to "
                    f"ecosystem {agent.ecosystem_id} but execution claims ecosystem {ecosystem_id}"
                )
                return False, (
                    f"Ecosystem mismatch: agent {agent_id} belongs to ecosystem "
                    f"{agent.ecosystem_id}, not {ecosystem_id}"
                )

        # Validate user membership if provided (non-superusers only)
        if user_id:
            user_row = db.query(User).filter(User.id == user_id).first()
            if user_row and getattr(user_row, "is_superuser", False):
                # Superusers are not required to have UserEcosystemMembership in every
                # ecosystem; discover / cross-ecosystem chat still sets user_id for audit.
                pass
            else:
                membership = db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.user_id == user_id,
                    UserEcosystemMembership.ecosystem_id == ecosystem_id
                ).first()
                if not membership:
                    logger.warning(
                        f"Context invariant violation: user {user_id} not member of "
                        f"ecosystem {ecosystem_id}"
                    )
                    return False, f"User {user_id} is not a member of ecosystem {ecosystem_id}"

        # Validate conversation ownership if provided
        if conversation_id:
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()
            if not conversation:
                return False, f"Conversation {conversation_id} not found"
            if conversation.ecosystem_id != ecosystem_id:
                logger.warning(
                    f"Context invariant violation: conversation {conversation_id} "
                    f"belongs to ecosystem {conversation.ecosystem_id}, not {ecosystem_id}"
                )
                return False, (
                    f"Conversation {conversation_id} belongs to ecosystem "
                    f"{conversation.ecosystem_id}, not {ecosystem_id}"
                )

        return True, None

    except Exception as e:
        logger.critical(
            f"Context invariant validation system error: agent={agent_id}, "
            f"ecosystem={ecosystem_id}, error={e}",
            exc_info=True
        )
        raise ContextInvariantError(
            f"Context validation failed due to system error: {e}"
        ) from e
    finally:
        if close_db:
            db.close()


# =============================================================================
# Permission Cache (in-process)
# =============================================================================
# Hot-path optimization for validate_mcp_tool_permission: RBAC is exception-
# based so most agents have NO AgentMCPPermission row and the DB query is a
# ~99.9% miss. Cache the per-pair lookup; run the per-tool decision against
# the cached snapshot. Mirrors the quota cache pattern in client_manager.py
# (~L909-971). In-process only — writes call _evict_permission_cache directly
# from each admin endpoint in modules/api/mcp_servers.py so the local process
# sees changes immediately; other workers tolerate up to one TTL of staleness.
_permission_cache: Dict[tuple[int, int], tuple[float, Dict[str, Any]]] = {}
_permission_cache_lock = threading.Lock()
_PERMISSION_CACHE_TTL_SECONDS = 300  # 5 minutes — matches quota cache window
_PERMISSION_CACHE_MAX_ENTRIES = 5000  # Soft cap, clears on overflow


def _evict_permission_cache(
    agent_id: Optional[int] = None,
    server_id: Optional[int] = None,
) -> int:
    """
    Evict cached permission entries. Called from each AgentMCPPermission
    write site so the local process sees changes immediately.

    - both set: drop the (agent, server) pair
    - only one set: drop every entry matching that axis
    - both None: clear everything (use sparingly)

    Returns the number of entries evicted.
    """
    with _permission_cache_lock:
        if agent_id is None and server_id is None:
            count = len(_permission_cache)
            _permission_cache.clear()
            return count
        if agent_id is not None and server_id is not None:
            return 1 if _permission_cache.pop((agent_id, server_id), None) else 0
        keys = [
            k for k in _permission_cache
            if (agent_id is None or k[0] == agent_id)
            and (server_id is None or k[1] == server_id)
        ]
        for k in keys:
            _permission_cache.pop(k, None)
        return len(keys)


def _get_cached_permission_snapshot(
    agent_id: int, server_id: int
) -> Optional[Dict[str, Any]]:
    """Read a fresh snapshot from cache, or None on miss/expiry."""
    with _permission_cache_lock:
        hit = _permission_cache.get((agent_id, server_id))
        if not hit:
            return None
        cached_at, entry = hit
        if _time.time() - cached_at >= _PERMISSION_CACHE_TTL_SECONDS:
            _permission_cache.pop((agent_id, server_id), None)
            return None
        return entry


def _store_permission_snapshot(
    agent_id: int, server_id: int, entry: Dict[str, Any]
) -> None:
    """Store a snapshot, with a soft size cap (full clear on overflow)."""
    with _permission_cache_lock:
        if len(_permission_cache) >= _PERMISSION_CACHE_MAX_ENTRIES:
            _permission_cache.clear()
        _permission_cache[(agent_id, server_id)] = (_time.time(), entry)


def _apply_per_tool_rules(
    snapshot: Dict[str, Any], tool_name: str
) -> tuple[bool, Optional[str]]:
    """Apply the per-tool decision against a cached (agent, server) snapshot."""
    base_deny = snapshot.get("base_deny_reason")
    if base_deny:
        return False, base_deny
    allowed_tools = snapshot.get("allowed_tools")
    denied_tools = snapshot.get("denied_tools")
    if allowed_tools and tool_name not in allowed_tools:
        return False, f"Tool '{tool_name}' not in agent's allowed tools list"
    if denied_tools and tool_name in denied_tools:
        return False, f"Tool '{tool_name}' is explicitly denied for agent"
    return True, None


def validate_mcp_tool_permission(
    agent_id: int,
    server_id: int,
    tool_name: str,
    ecosystem_id: Optional[int] = None
) -> tuple[bool, Optional[str]]:
    """
    Validate that an agent has permission to execute a specific MCP tool.

    This provides runtime permission validation to ensure agents can only
    execute tools they're authorized to use. Permissions are checked against
    the AgentMCPPermission model.

    SECURITY CONTRACT:
    - Returns (True, None) only when permission is explicitly verified
    - Returns (False, reason) when permission is explicitly denied
    - Raises PermissionCheckError on system failures (fail-closed)
    - Never silently fails open on exceptions

    Args:
        agent_id: ID of the agent attempting to use the tool
        server_id: ID of the MCP server instance
        tool_name: Name of the tool being executed
        ecosystem_id: Optional ecosystem context override

    Returns:
        Tuple of (is_allowed, denial_reason)

    Raises:
        PermissionCheckError: If permission check cannot be completed due to system error
    """
    if not agent_id or not server_id:
        if _allow_missing_permission_context():
            logger.warning(
                "Permission check bypassed by MCP_PERMISSION_ALLOW_MISSING_CONTEXT: agent_id=%s server_id=%s",
                agent_id,
                server_id,
            )
            return True, None
        return False, "Missing agent/server permission context"

    # Cache fast-path: most agents have NO AgentMCPPermission row, so the
    # repeated DB query in this hot path is a ~99.9% miss. The cached
    # snapshot captures the per-pair facts; the per-tool decision is then
    # evaluated cheaply against it. Eviction on permission writes lives in
    # _evict_permission_cache, called from each AgentMCPPermission write
    # site in modules/api/mcp_servers.py.
    cached_snapshot = _get_cached_permission_snapshot(agent_id, server_id)
    if cached_snapshot is not None:
        return _apply_per_tool_rules(cached_snapshot, tool_name)

    db = SessionLocal()
    try:
        from modules.models import MCPServerInstance, Agent

        # Get agent
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            # SECURITY: missing agent is a system-level failure (the caller
            # passed an unknown ID). Do not cache it — a delete-then-recreate
            # cycle would otherwise keep returning stale "not found".
            return False, "Agent not found"

        # Get server instance
        server = db.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
        if not server:
            return False, "MCP server instance not found"

        # Check if server is enabled
        if not server.enabled:
            # Don't cache: enabled is a mutable runtime flag flipped by health
            # checks; we want the next call to see the recovery.
            return False, "MCP server is disabled"

        # Determine effective ecosystem
        target_ecosystem_id = ecosystem_id if ecosystem_id else agent.ecosystem_id

        snapshot: Dict[str, Any] = {
            "base_deny_reason": None,
            "allowed_tools": None,
            "denied_tools": None,
        }

        # Check ecosystem access (DEFAULT-ALLOW model)
        # Agents can access: 1) their ecosystem's servers, 2) platform-wide servers (ecosystem_id=None)
        if server.ecosystem_id is not None and server.ecosystem_id != target_ecosystem_id:
            # Server is ecosystem-scoped and doesn't match agent's ecosystem
            # Check for explicit cross-ecosystem grant
            permission = db.query(AgentMCPPermission).filter(
                AgentMCPPermission.agent_id == agent_id,
                AgentMCPPermission.mcp_instance_id == server_id,
                AgentMCPPermission.enabled == True
            ).first()
            if not permission:
                snapshot["base_deny_reason"] = (
                    f"Agent lacks cross-ecosystem access to server {server_id}"
                )
                _store_permission_snapshot(agent_id, server_id, snapshot)
                return False, snapshot["base_deny_reason"]

        # Check for explicit permission record (exceptions)
        permission = db.query(AgentMCPPermission).filter(
            AgentMCPPermission.agent_id == agent_id,
            AgentMCPPermission.mcp_instance_id == server_id
        ).first()

        if permission:
            # Explicit denial
            if not permission.enabled:
                snapshot["base_deny_reason"] = (
                    f"Agent explicitly denied access to server {server_id}"
                )
                _store_permission_snapshot(agent_id, server_id, snapshot)
                return False, snapshot["base_deny_reason"]

            # Tool-level restrictions captured in snapshot for per-call replay.
            # Convert JSON-list columns to tuples so the snapshot is hashable-ish
            # and immutable; lists in JSONB come back as Python lists.
            snapshot["allowed_tools"] = (
                tuple(permission.allowed_tools) if permission.allowed_tools else None
            )
            snapshot["denied_tools"] = (
                tuple(permission.denied_tools) if permission.denied_tools else None
            )

        _store_permission_snapshot(agent_id, server_id, snapshot)
        return _apply_per_tool_rules(snapshot, tool_name)

    except Exception as e:
        # SECURITY: Fail-closed on any system error
        # This prevents silent security degradation when database is unreachable,
        # queries timeout, or unexpected errors occur.
        logger.critical(
            f"Permission validation system error (FAIL-CLOSED): agent={agent_id}, "
            f"server={server_id}, tool={tool_name}, error={e}",
            exc_info=True
        )
        raise PermissionCheckError(
            f"Permission check failed due to system error: {e}. "
            "Tool execution blocked for security.",
            retriable=True
        ) from e
    finally:
        db.close()


def _deep_sanitize_for_json(obj: Any) -> Any:
    """
    Recursively sanitize objects for JSON serialization.

    Converts non-serializable objects (like Usage from LiteLLM/OpenAI,
    datetime, Pydantic models, etc.) to JSON-serializable formats.

    This prevents "Object of type X is not JSON serializable" errors
    when storing data in JSONB columns.
    """
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj

    if isinstance(obj, datetime):
        return obj.isoformat()

    if isinstance(obj, dict):
        return {k: _deep_sanitize_for_json(v) for k, v in obj.items()}

    if isinstance(obj, (list, tuple)):
        return [_deep_sanitize_for_json(item) for item in obj]

    # Handle Pydantic models (v1 and v2)
    if hasattr(obj, 'model_dump'):
        try:
            return _deep_sanitize_for_json(obj.model_dump())
        except Exception:
            pass
    if hasattr(obj, 'dict'):
        try:
            return _deep_sanitize_for_json(obj.dict())
        except Exception:
            pass

    # Handle objects with __dict__ (like Usage objects from LiteLLM/LangChain)
    if hasattr(obj, '__dict__'):
        try:
            return _deep_sanitize_for_json(obj.__dict__)
        except Exception:
            return str(obj)

    # Fallback: try JSON serialization, convert to string if it fails
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return str(obj)


def log_audited_mcp_tool_call(
    *,
    agent_id: int,
    ecosystem_id: int,
    server_id: int,
    tool_name: str,
    arguments: Optional[Dict[str, Any]] = None,
    result: Optional[Any] = None,
    success: bool,
    error_message: Optional[str] = None,
    duration_ms: Optional[int] = None,
    conversation_id: Optional[int] = None,
    audit_context: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    """Write a normalized MCP tool audit row for non-wrapper callers."""

    session = SessionLocal()
    try:
        sanitized_args = _deep_sanitize_for_json(arguments or {})
        if audit_context:
            sanitized_args["_reset_tool_audit"] = _deep_sanitize_for_json(audit_context)
        sanitized_result = _deep_sanitize_for_json(result) if result is not None else None
        if audit_context:
            if not isinstance(sanitized_result, dict):
                sanitized_result = {"value": sanitized_result}
            sanitized_result["_reset_tool_audit"] = {
                "run_id": audit_context.get("run_id"),
                "scenario_id": audit_context.get("scenario_id"),
                "source": audit_context.get("source"),
            }
        row = MCPToolCallLog(
            agent_id=int(agent_id),
            ecosystem_id=int(ecosystem_id),
            mcp_instance_id=int(server_id),
            conversation_id=int(conversation_id) if conversation_id else None,
            tool_name=tool_name,
            arguments=sanitized_args,
            result=sanitized_result,
            success=bool(success),
            error_message=error_message,
            duration_ms=duration_ms,
        )
        session.add(row)
        session.commit()
        return int(row.id)
    except Exception as exc:
        session.rollback()
        logger.debug("Failed to write audited MCP tool call row: %s", exc)
        return None
    finally:
        session.close()


_MCP_SERVER_DEF_NAME_CACHE: Dict[int, str] = {}

# Cache for dynamically generated Pydantic schemas from MCP tool definitions.
# Key: (tool_name, schema_hash) where schema_hash is a hash of the JSON schema.
# This avoids regenerating identical schemas on every tool instantiation.
_MCP_SCHEMA_CACHE: Dict[str, type[BaseModel]] = {}
_MCP_SCHEMA_CACHE_HITS: int = 0
_MCP_SCHEMA_CACHE_MISSES: int = 0

_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+\b")
_IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
# Best-effort phone-ish pattern; keep intentionally broad, we only use it in anonymous contexts.
_PHONE_RE = re.compile(r"(\+?\d[\d\-\s\(\)]{7,}\d)")


def _redact_pii_for_anonymous_idea(text: str) -> str:
    """
    Best-effort redaction for anonymous idea capture.

    Goals:
    - Remove obvious direct identifiers (email/phone/ip).
    - Keep the *idea* intact.
    - Avoid overfitting or claiming perfect anonymization.
    """
    t = (text or "").strip()
    if not t:
        return ""
    t = _EMAIL_RE.sub("[REDACTED_EMAIL]", t)
    t = _IP_RE.sub("[REDACTED_IP]", t)
    t = _PHONE_RE.sub("[REDACTED_PHONE]", t)
    # Common self-identification phrasing
    t = re.sub(r"\bmy name is\s+([A-Za-z][A-Za-z\-\s]{1,40})\b", "my name is [REDACTED_NAME]", t, flags=re.IGNORECASE)
    return t

def _sanitize_tool_identifier(value: str) -> str:
    """
    Sanitize tool identifiers to be safe for strict tool/function calling providers.

    Many providers require tool names to match something close to: [a-zA-Z0-9_-]+
    """
    value = (value or "").strip()
    value = re.sub(r"[^a-zA-Z0-9_-]+", "_", value)
    value = re.sub(r"_+", "_", value).strip("_")
    return value


def _looks_like_tool_error_text(text: str) -> bool:
    """
    Best-effort detection for tool payloads that contain an error *message* even when
    transport-level success is true.

    We keep this intentionally conservative: it is meant to catch standard wrappers like:
    - "Error executing tool ..."
    - "Error: ..."
    - "Traceback (most recent call last):"
    """
    t = (text or "").strip()
    if not t:
        return False
    lower = t.lower()
    if lower.startswith("error executing tool"):
        return True
    if lower.startswith("error:"):
        return True
    if lower.startswith("traceback (most recent call last)"):
        return True
    # Common structured validation error prefix we emit from MCP wrappers
    if "validation error" in lower and "pydantic" in lower:
        return True
    return False


def _get_mcp_definition_name_for_server(server_id: int) -> str:
    """
    Resolve MCP server instance -> MCP server definition name (cached).
    """
    if server_id in _MCP_SERVER_DEF_NAME_CACHE:
        return _MCP_SERVER_DEF_NAME_CACHE[server_id]

    db = SessionLocal()
    try:
        from modules.models import MCPServerInstance, MCPServerDefinition

        row = (
            db.query(MCPServerDefinition.name)
            .select_from(MCPServerInstance)
            .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
            .filter(MCPServerInstance.id == server_id)
            .first()
        )
        definition_name = row[0] if row and row[0] else "unknown"
        definition_name = _sanitize_tool_identifier(definition_name.lower())
        _MCP_SERVER_DEF_NAME_CACHE[server_id] = definition_name
        return definition_name
    finally:
        db.close()


def build_namespaced_mcp_tool_name(server_id: int, base_tool_name: str) -> str:
    """
    Build a stable, unique tool name for MCP tools.

    Format: mcp__<definition>__<tool>
    Example: mcp__admin__get_system_stats
    """
    definition = _get_mcp_definition_name_for_server(server_id)
    base = _sanitize_tool_identifier((base_tool_name or "").strip())
    return f"mcp__{definition}__{base}"


class MCPToolWrapper(BaseTool):
    """
    Wraps an MCP tool as a LangChain tool.

    This allows MCP tools to be used seamlessly by LangGraph agents
    alongside native tools.

    Attributes:
        server_id: MCP server instance ID
        tool_name: Name of the MCP tool
        description: Tool description from MCP server
        mcp_input_schema: JSON schema for tool inputs (renamed to avoid shadowing BaseTool.input_schema)
        agent_id: Optional agent ID for logging

    CONCURRENCY CONTRACT:
        - _execution_lock serializes sync executions per tool instance
        - Each thread gets its own event loop (no nested loop issues)
        - Context is copied before thread spawn to preserve isolation
    """

    name: str
    description: str
    server_id: int
    tool_name: str
    mcp_input_schema: Dict[str, Any] = Field(default_factory=dict)
    capabilities: List[str] = Field(default_factory=list)  # Capability tags for capability-based resolution
    agent_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    user_id: Optional[int] = None
    conversation_id: Optional[int] = None
    audit_context: Dict[str, Any] = Field(default_factory=dict)
    client_manager: Any = Field(default=None, exclude=True)  # Exclude from serialization
    args_schema: Optional[type[BaseModel]] = Field(default=None, exclude=True)  # Computed schema
    _execution_lock: Any = PrivateAttr(default=None)  # Thread lock for sync execution

    def __init__(self, **data):
        """Initialize the MCP tool wrapper."""
        import threading

        # Extract mcp_input_schema before calling super().__init__
        mcp_schema = data.get('mcp_input_schema', {})

        # Build args_schema from mcp_input_schema BEFORE Pydantic initialization
        # This avoids infinite recursion when LangChain inspects the tool
        computed_schema = self._build_args_schema_from_mcp(
            data.get('name', 'Tool'),
            data.get('description', ''),
            mcp_schema
        )
        data['args_schema'] = computed_schema

        super().__init__(**data)

        # Initialize client manager after Pydantic initialization
        if self.client_manager is None:
            object.__setattr__(self, 'client_manager', get_mcp_client_manager())

        # Initialize execution lock for thread safety
        # This serializes sync executions to prevent race conditions
        object.__setattr__(self, '_execution_lock', threading.Lock())
    
    @staticmethod
    def _build_args_schema_from_mcp(
        tool_name: str,
        description: str,
        mcp_schema: Dict[str, Any]
    ) -> type[BaseModel]:
        """
        Build a Pydantic model from MCP input schema with caching.

        This is CRITICAL for Claude models - without a proper args_schema, Claude
        doesn't know what parameters to pass to the tool and won't call it.

        Uses a module-level cache to avoid regenerating identical schemas on every
        tool instantiation. Cache key is based on tool name and schema hash.

        SECURITY: Context parameters (agent_id, ecosystem_id, etc.) are FILTERED
        from the schema. LLMs should never see these as fillable fields.
        Context is injected from trusted sources (headers, JWT, session).

        Args:
            tool_name: Name of the tool
            description: Tool description
            mcp_schema: MCP input schema (JSON Schema format)

        Returns:
            Dynamically created Pydantic model class (cached if previously generated)
        """
        global _MCP_SCHEMA_CACHE_HITS, _MCP_SCHEMA_CACHE_MISSES
        from modules.mcp.constants import filter_context_from_schema

        # SECURITY: Filter context parameters from schema before caching/processing
        # This ensures LLMs never see agent_id, ecosystem_id, etc. as fillable fields
        filtered_schema = filter_context_from_schema(mcp_schema) if mcp_schema else mcp_schema

        # Generate cache key from tool name and FILTERED schema hash
        schema_str = json.dumps(filtered_schema, sort_keys=True, default=str) if filtered_schema else ""
        schema_hash = hashlib.sha256(schema_str.encode()).hexdigest()[:12]
        cache_key = f"{tool_name}_{schema_hash}"

        # Check cache first
        if cache_key in _MCP_SCHEMA_CACHE:
            _MCP_SCHEMA_CACHE_HITS += 1
            if _MCP_SCHEMA_CACHE_HITS % 100 == 0:
                logger.debug(
                    f"MCP schema cache stats: {_MCP_SCHEMA_CACHE_HITS} hits, "
                    f"{_MCP_SCHEMA_CACHE_MISSES} misses, {len(_MCP_SCHEMA_CACHE)} cached schemas"
                )
            return _MCP_SCHEMA_CACHE[cache_key]

        _MCP_SCHEMA_CACHE_MISSES += 1

        if not filtered_schema or not filtered_schema.get("properties"):
            # No schema - return a simple model that accepts anything
            schema_class = type(
                f"{tool_name}Schema",
                (BaseModel,),
                {
                    "__annotations__": {},
                    "__doc__": description
                }
            )
            # Cache and return
            _MCP_SCHEMA_CACHE[cache_key] = schema_class
            return schema_class

        # Extract properties and required fields from FILTERED schema
        properties = filtered_schema.get("properties", {})
        required_fields = set(filtered_schema.get("required", []))
        
        # Build Pydantic field definitions
        field_definitions = {}
        annotations = {}
        
        def _infer_union_type(schema: Dict[str, Any]) -> Optional[set[str]]:
            """
            Best-effort support for JSON schema unions emitted by FastMCP/Pydantic
            (e.g., anyOf/oneOf or type: ["string","array"]).

            Returns a set of primitive types like {"string","array"} when detected.
            """
            try:
                t = schema.get("type")
                if isinstance(t, list):
                    return set([str(x) for x in t if isinstance(x, str)])
                if isinstance(t, str):
                    return {t}
                for key in ("anyOf", "oneOf"):
                    alts = schema.get(key)
                    if isinstance(alts, list) and alts:
                        out: set[str] = set()
                        for alt in alts:
                            if not isinstance(alt, dict):
                                continue
                            alt_t = alt.get("type")
                            if isinstance(alt_t, list):
                                out.update([str(x) for x in alt_t if isinstance(x, str)])
                            elif isinstance(alt_t, str):
                                out.add(alt_t)
                        if out:
                            return out
            except Exception:
                return None
            return None

        for prop_name, prop_schema in properties.items():
            # Default to string when schema omits explicit type.
            prop_type = prop_schema.get("type", "string")
            prop_description = prop_schema.get("description", "")
            
            # Map JSON schema types to Python types
            python_type = str  # Default
            union_types = _infer_union_type(prop_schema) or None

            def _infer_array_item_type(schema: Dict[str, Any]) -> Any:
                """
                Best-effort inference for array item types, so tool schemas are stricter/clearer.
                """
                try:
                    items = schema.get("items")
                    if not isinstance(items, dict):
                        return Any
                    item_t = items.get("type")
                    if item_t == "string":
                        return str
                    if item_t == "integer":
                        return int
                    if item_t == "number":
                        return float
                    if item_t == "boolean":
                        return bool
                    if item_t == "object":
                        return Dict[str, Any]
                    return Any
                except Exception:
                    return Any

            if union_types:
                # Handle union types by using the primary (non-string) type.
                # Previously we used Union[T, str] to be permissive, but this creates
                # anyOf/oneOf in the JSON Schema which strict providers (Groq, etc.) reject.
                # Instead, use the primary type directly - the LLM will format correctly.
                if "array" in union_types:
                    python_type = List[_infer_array_item_type(prop_schema)]
                elif "boolean" in union_types:
                    python_type = bool
                elif "object" in union_types:
                    python_type = Dict[str, Any]
                elif "integer" in union_types:
                    python_type = int
                elif "number" in union_types:
                    python_type = float
                elif "string" in union_types:
                    python_type = str
                else:
                    # Fallback to string for unknown types
                    python_type = str
            elif prop_type == "integer":
                python_type = int
            elif prop_type == "number":
                python_type = float
            elif prop_type == "boolean":
                python_type = bool
            elif prop_type == "array":
                python_type = List[_infer_array_item_type(prop_schema)]
            elif prop_type == "object":
                python_type = Dict[str, Any]
            
            # Make optional if not required
            if prop_name not in required_fields:
                python_type = Optional[python_type]
                field_definitions[prop_name] = Field(default=None, description=prop_description)
            else:
                field_definitions[prop_name] = Field(description=prop_description)
            
            annotations[prop_name] = python_type
        
        # Create dynamic Pydantic model
        schema_class = type(
            f"{tool_name}Schema",
            (BaseModel,),
            {
                "__annotations__": annotations,
                **field_definitions,
                "__doc__": description
            }
        )

        # Cache and return
        _MCP_SCHEMA_CACHE[cache_key] = schema_class
        return schema_class

    def _run(self, **kwargs: Any) -> str:
        """
        Execute the MCP tool synchronously.

        This method bridges sync LangChain calls to our async MCP implementation.
        It handles three scenarios:

        1. No running event loop (e.g., Celery worker, sync scripts):
           Create a new event loop, run the coroutine, close the loop.

        2. Running event loop exists (e.g., LangGraph in FastAPI):
           Run the async code in a separate thread with its own event loop.
           This avoids nested event loop issues entirely.

        CONCURRENCY CONTRACT:
        - Uses _execution_lock to serialize sync executions per tool instance
        - Prevents race conditions from concurrent tool calls
        - Each thread gets isolated event loop and context

        The thread-based approach is the gold standard for sync-to-async bridging
        because it completely avoids nest_asyncio fragility and asyncio.run()
        limitations within running loops.
        """
        import asyncio
        import concurrent.futures

        # Copy context before potential thread spawn to preserve isolation
        context_snapshot = {
            'agent_id': self.agent_id,
            'ecosystem_id': self.ecosystem_id,
            'user_id': self.user_id,
            'conversation_id': self.conversation_id,
            'server_id': self.server_id,
            'tool_name': self.tool_name,
        }

        def _run_in_new_loop(coro):
            """Run a coroutine in a fresh event loop (thread-safe)."""
            loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(loop)
                return loop.run_until_complete(coro)
            finally:
                try:
                    # Clean up pending tasks
                    pending = asyncio.all_tasks(loop)
                    for task in pending:
                        task.cancel()
                    if pending:
                        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    loop.run_until_complete(loop.shutdown_asyncgens())
                finally:
                    asyncio.set_event_loop(None)
                    loop.close()

        # Serialize sync executions per tool instance to prevent race conditions
        # This ensures only one sync call runs at a time for this tool
        with self._execution_lock:
            try:
                # Check if we're already in an async context
                try:
                    running_loop = asyncio.get_running_loop()
                    has_running_loop = True
                except RuntimeError:
                    running_loop = None
                    has_running_loop = False

                if not has_running_loop:
                    # No running loop - we can safely create one in this thread
                    return _run_in_new_loop(self._arun(**kwargs))
                else:
                    # Running loop exists - execute in a separate thread to avoid
                    # nested event loop issues. This is the safest approach.
                    #
                    # Using ThreadPoolExecutor ensures proper thread lifecycle management
                    # and avoids the "asyncio.run() cannot be called from running loop" error.
                    from modules.mcp.constants import MCPTimeouts
                    tool_timeout = MCPTimeouts.TOOL_EXECUTION
                    with concurrent.futures.ThreadPoolExecutor(
                        max_workers=1,
                        thread_name_prefix=f"mcp_{context_snapshot['tool_name']}_"
                    ) as executor:
                        future = executor.submit(_run_in_new_loop, self._arun(**kwargs))
                        try:
                            # Wait for completion with a generous timeout
                            # MCP tools can take a while (LLM calls, document processing, etc.)
                            result = future.result(timeout=tool_timeout)
                            return result
                        except concurrent.futures.TimeoutError:
                            logger.error(
                                f"MCP tool {context_snapshot['tool_name']} timed out after {tool_timeout}s "
                                f"(agent={context_snapshot['agent_id']}, ecosystem={context_snapshot['ecosystem_id']})"
                            )
                            return f"Error: Tool execution timed out after {int(tool_timeout)} seconds"
                        except Exception as e:
                            # Re-raise to be caught by outer handler
                            raise

            except Exception as e:
                error_msg = str(e)
                # Log with context but avoid double-logging if _arun already logged
                logger.error(
                    f"Sync execution of MCP tool {context_snapshot['tool_name']} failed: {error_msg}",
                    exc_info=True
            )
            return f"Error: {error_msg}"
    
    def _sanitize_arguments(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        """
        Sanitize tool arguments to ensure they're JSON-serializable.
        
        Converts LangChain message objects and other non-serializable types
        to strings or dictionaries.
        
        Args:
            kwargs: Raw tool arguments that may contain non-serializable objects
            
        Returns:
            Sanitized dictionary with only JSON-serializable values
        """
        def _schema_allows_array(s: Any) -> bool:
            if not isinstance(s, dict):
                return False
            t = s.get("type")
            if t == "array":
                return True
            if isinstance(t, list) and "array" in t:
                return True
            for k in ("anyOf", "oneOf"):
                alts = s.get(k)
                if isinstance(alts, list) and any(isinstance(a, dict) and a.get("type") == "array" for a in alts):
                    return True
            return False

        def _schema_array_items_type(s: Any) -> Optional[str]:
            if not isinstance(s, dict):
                return None
            items = s.get("items")
            if isinstance(items, dict):
                it = items.get("type")
                if isinstance(it, str):
                    return it
            # Try union style anyOf for items
            items_any = s.get("items", {})
            if isinstance(items_any, dict):
                for k in ("anyOf", "oneOf"):
                    alts = items_any.get(k)
                    if isinstance(alts, list):
                        for a in alts:
                            if isinstance(a, dict) and isinstance(a.get("type"), str):
                                return a["type"]
            return None

        def _coerce_array_value(value: Any, *, item_type: Optional[str]) -> Any:
            if value is None:
                return None
            # If model gave a string, accept JSON array or comma-separated list.
            if isinstance(value, str):
                s = value.strip()
                if not s:
                    return []
                if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
                    try:
                        parsed = json.loads(s)
                        if isinstance(parsed, list):
                            value = parsed
                        else:
                            value = [parsed]
                    except Exception:
                        # fall back to comma split
                        value = [p.strip() for p in s.split(",") if p.strip()]
                else:
                    value = [p.strip() for p in s.split(",") if p.strip()]

            if isinstance(value, tuple):
                value = list(value)

            if not isinstance(value, list):
                value = [value]

            # Item casting for common primitives
            out_list: list[Any] = []
            for v in value:
                if v is None:
                    continue
                try:
                    if item_type == "string":
                        out_list.append(str(v))
                    elif item_type == "integer":
                        out_list.append(int(v))
                    elif item_type == "number":
                        out_list.append(float(v))
                    elif item_type == "boolean":
                        if isinstance(v, bool):
                            out_list.append(v)
                        elif isinstance(v, str):
                            out_list.append(v.strip().lower() in ("true", "1", "yes", "y", "on"))
                        else:
                            out_list.append(bool(v))
                    else:
                        out_list.append(v)
                except Exception:
                    out_list.append(v)
            return out_list

        sanitized: Dict[str, Any] = {}
        for key, value in kwargs.items():
            # Skip non-serializable objects that shouldn't be passed to tools
            if key in ['state', 'messages', 'context']:
                # These are internal LangGraph state, not tool arguments
                continue

            # Skip None values - MCP tools expect optional params to be omitted, not null
            if value is None:
                continue
            
            # Handle LangChain message objects
            if hasattr(value, '__class__') and 'Message' in value.__class__.__name__:
                # Convert message objects to string representation
                sanitized[key] = str(value)
                logger.debug(f"Converted {value.__class__.__name__} to string for argument '{key}'")
            # Handle other non-serializable types
            elif not self._is_json_serializable(value):
                # Try to convert to string
                try:
                    sanitized[key] = str(value)
                    logger.debug(f"Converted non-serializable {type(value).__name__} to string for argument '{key}'")
                except Exception:
                    # If conversion fails, skip this argument
                    logger.warning(f"Skipping non-serializable argument '{key}' of type {type(value).__name__}")
                    continue
            else:
                sanitized[key] = value

        # Best-effort coercion for array-typed fields (provider-agnostic hardening).
        try:
            props = self.mcp_input_schema.get("properties") if isinstance(self.mcp_input_schema, dict) else None
            props = props if isinstance(props, dict) else {}
            for k, schema in props.items():
                if k not in sanitized:
                    continue
                if not _schema_allows_array(schema):
                    continue
                item_t = _schema_array_items_type(schema)
                sanitized[k] = _coerce_array_value(sanitized.get(k), item_type=item_t)
        except Exception:
            pass
        
        return sanitized
    
    def _is_json_serializable(self, obj: Any) -> bool:
        """Check if an object is JSON serializable."""
        try:
            json.dumps(obj)
            return True
        except (TypeError, ValueError):
            return False
    
    async def _arun(self, **kwargs: Any) -> str:
        """
        Execute the MCP tool asynchronously.

        Args:
            **kwargs: Tool arguments matching the input schema

        Returns:
            Tool execution result as a string
        """
        start_time = datetime.now(timezone.utc)
        success = False
        error_message = None
        result_content = None
        # Track action point cost for logging/analytics
        _action_point_cost: Optional[int] = None
        _cost_exempt: bool = False

        # ------------------------------------------------------------------
        # Permission validation: ensure agent is authorized for this tool
        # SECURITY CONTRACT: Fail-closed on system errors
        # ------------------------------------------------------------------
        try:
            is_allowed, denial_reason = validate_mcp_tool_permission(
                agent_id=self.agent_id,
                server_id=self.server_id,
                tool_name=self.tool_name,
                ecosystem_id=self.ecosystem_id
            )
            if not is_allowed:
                logger.warning(
                    "MCP tool permission denied: agent=%s, server=%s, tool=%s, reason=%s",
                    self.agent_id, self.server_id, self.tool_name, denial_reason
                )
                return f"Permission denied: {denial_reason}"
        except PermissionCheckError as e:
            # System error during permission check - fail closed
            logger.critical(
                "MCP tool execution blocked due to permission system error: %s",
                str(e)
            )
            return f"Error: Tool execution blocked - permission system unavailable. {str(e)}"

        # ------------------------------------------------------------------
        # Context invariant validation: ensure ecosystem context is consistent
        # MULTI-TENANCY CONTRACT: Prevents cross-tenant data leakage
        # ------------------------------------------------------------------
        if self.agent_id and self.ecosystem_id:
            try:
                is_valid, context_error = validate_context_invariants(
                    agent_id=self.agent_id,
                    ecosystem_id=self.ecosystem_id,
                    user_id=self.user_id,
                    conversation_id=self.conversation_id
                )
                if not is_valid:
                    logger.error(
                        "Context invariant violation blocked tool execution: agent=%s, "
                        "ecosystem=%s, error=%s",
                        self.agent_id, self.ecosystem_id, context_error
                    )
                    return f"Error: Context validation failed - {context_error}"
            except ContextInvariantError as e:
                logger.critical(
                    "Context validation system error (FAIL-CLOSED): %s", str(e)
                )
                return f"Error: Tool execution blocked - context validation unavailable. {str(e)}"

        # Sanitize arguments before passing to MCP server
        # This removes LangChain message objects and other non-serializable types
        sanitized_kwargs = self._sanitize_arguments(kwargs)

        # Store sanitized_kwargs for use in finally block
        _sanitized_kwargs_for_logging = sanitized_kwargs

        # ------------------------------------------------------------------
        # Runtime argument security scanning (Cisco Skill Scanner)
        # Detects prompt injection, path traversal, etc. in tool arguments
        # ------------------------------------------------------------------
        try:
            from modules.security.skill_scanner import get_scanner_service

            db_scan = SessionLocal()
            try:
                scanner = get_scanner_service(db_scan)
                if scanner.is_available:
                    scan_result = scanner.scan_runtime_arguments(
                        tool_name=self.tool_name,
                        arguments=sanitized_kwargs,
                        input_schema=self.mcp_input_schema,
                        conversation_id=self.conversation_id,
                        ecosystem_id=self.ecosystem_id,
                    )
                    if not scan_result.is_safe:
                        # Log the security finding but don't block execution
                        # (blocking is configurable per-ecosystem in the future)
                        logger.warning(
                            "SECURITY: Runtime arguments for tool '%s' flagged: "
                            "%d critical, %d high severity findings (agent=%s, conv=%s)",
                            self.tool_name,
                            scan_result.critical_count,
                            scan_result.high_count,
                            self.agent_id,
                            self.conversation_id,
                        )
            finally:
                db_scan.close()
        except ImportError:
            # Scanner not installed - skip silently
            pass
        except Exception as scan_error:
            # Don't block tool execution on scanner errors
            logger.debug(f"Runtime argument scan failed for {self.tool_name}: {scan_error}")

        # ------------------------------------------------------------------
        # Activity control (kill switch): block MCP tool calls before network IO
        # ------------------------------------------------------------------
        try:
            if self.ecosystem_id and self.agent_id:
                from modules.activity_control.gates import check_activity_allowed
                from modules.models import Conversation

                db_gate = SessionLocal()
                try:
                    # Guest /discover SSE chat uses activity_control.interactive_chat; MCP category
                    # often tracks background automation separately and can pause while chat remains up.
                    activity_category = "mcp_tool_calls"
                    if self.conversation_id:
                        conv = (
                            db_gate.query(Conversation)
                            .filter(Conversation.id == int(self.conversation_id))
                            .first()
                        )
                        if conv and (getattr(conv, "access_level", None) or "").strip() == "public":
                            activity_category = "interactive_chat"

                    decision = check_activity_allowed(
                        db_gate,
                        ecosystem_id=int(self.ecosystem_id),
                        category=activity_category,
                        agent_id=int(self.agent_id),
                        conversation_id=int(self.conversation_id) if self.conversation_id else None,
                    )
                finally:
                    db_gate.close()
                if not decision.allowed:
                    success = False
                    error_message = f"activity_blocked:{decision.scope}:{decision.reason}"
                    result_content = None
                    return f"Activity is paused ({decision.scope}). Reason: {decision.reason}"
        except Exception as e:
            # Fail open: do not break tool execution due to gate evaluation errors.
            logger.debug("Activity control gate check failed for MCP tool: %s", e)

        # Anonymous public chat: if saving memory, force ethical "idea capture" defaults.
        # - De-identify content (best-effort)
        # - Route into an "ideas" category by default
        # - Add stable provenance markers without PII
        try:
            if (self.tool_name or "").strip() == "save_agent_memory" and self.conversation_id:
                db = SessionLocal()
                try:
                    from modules.models import Conversation, Ecosystem

                    conv = db.query(Conversation).filter(Conversation.id == self.conversation_id).first()
                    if conv:
                        is_public = (getattr(conv, "access_level", None) or "").strip() == "public"
                        is_anonymous = getattr(conv, "created_by_user_id", None) is None
                        if is_public and is_anonymous:
                            # Read per-ecosystem policy; default allow + redact for ideas.
                            allow_idea_capture = True
                            default_category = "ideas"
                            redact_pii = True
                            try:
                                eco = db.query(Ecosystem).filter(Ecosystem.id == conv.ecosystem_id).first()
                                settings = eco.settings if eco and isinstance(eco.settings, dict) else {}
                                public_chat = settings.get("public_chat", {}) if isinstance(settings, dict) else {}
                                anon = public_chat.get("anonymous", {}) if isinstance(public_chat, dict) else {}
                                mem_policy = anon.get("memory_policy", {}) if isinstance(anon, dict) else {}
                                if isinstance(mem_policy, dict):
                                    allow_idea_capture = bool(mem_policy.get("allow_idea_capture", True))
                                    default_category = (mem_policy.get("default_category") or "ideas").strip() or "ideas"
                                    redact_pii = bool(mem_policy.get("redact_pii", True))
                            except Exception:
                                # Best-effort; keep defaults.
                                pass

                            if not allow_idea_capture:
                                return "Memory capture is disabled for anonymous public chats."

                            content = sanitized_kwargs.get("content")
                            if isinstance(content, str) and content.strip():
                                cleaned = _redact_pii_for_anonymous_idea(content) if redact_pii else content.strip()
                                # Add minimal provenance + dedupe-friendly prefix
                                cleaned = f"[ANON_IDEA] {cleaned}".strip()
                                sanitized_kwargs["content"] = cleaned

                            # Default category/importance if missing
                            if not sanitized_kwargs.get("category"):
                                sanitized_kwargs["category"] = default_category
                            if sanitized_kwargs.get("importance") is None:
                                sanitized_kwargs["importance"] = 0.6
                finally:
                    db.close()
        except Exception:
            # Never break tool execution due to enforcement.
            pass
        
        # Set up logging context for all MCP tool execution logs
        # This ensures ecosystem_id, agent_id, conversation_id are in LogEntry
        logging_ctx = LoggingContext(
            ecosystem_id=self.ecosystem_id,
            agent_id=self.agent_id,
            conversation_id=self.conversation_id,
            user_id=self.user_id,
        )
        logging_ctx.__enter__()

        try:
            logger.info(
                f"MCP tool execution started: {self.tool_name}",
                extra={
                    "tool_name": self.tool_name,
                    "server_id": self.server_id,
                    "category": "tool",
                }
            )
            
            # Execute MCP tool with telemetry tracing
            async with mcp_tool_call_span(
                tool_name=self.tool_name,
                server_id=self.server_id,
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                user_id=self.user_id,
                conversation_id=self.conversation_id,
                arguments=sanitized_kwargs
            ):
                # Call the MCP tool via client manager with multi-tenant context
                # Use sanitized arguments to ensure JSON serializability
                result = await self.client_manager.call_tool(
                    server_id=self.server_id,
                    tool_name=self.tool_name,
                    arguments=sanitized_kwargs,
                    ecosystem_id=self.ecosystem_id,
                    agent_id=self.agent_id,
                    user_id=self.user_id,
                    conversation_id=self.conversation_id
                )
            
            # Extract action point cost info for logging
            _action_point_cost = result.get("action_point_cost")
            _cost_exempt = result.get("cost_exempt", False)

            if not result.get("success", False):
                error_message = result.get("error", "Unknown error")
                # Demote "tool said no" outcomes to INFO — permission denials,
                # validation rejections, throttling, and not-found responses
                # are normal product flow handed back to the agent's next
                # turn, not platform faults. Real infra failures stay at ERROR.
                should_record_failure, _error_class = classify_tool_circuit_failure(error_message)
                log_fn = logger.error if should_record_failure else logger.info
                log_fn(
                    "MCP tool execution failed: server_id=%d, tool=%s, error=%s",
                    self.server_id,
                    self.tool_name,
                    error_message
                )
                return f"Error executing tool: {error_message}"

            success = True
            
            # Format result - prefer structured content
            if result.get("structured_content"):
                # Prefer stable JSON for agent consumption (avoid Python dict repr with single quotes)
                structured = result["structured_content"]
                if isinstance(structured, (dict, list)):
                    try:
                        result_content = json.dumps(structured, indent=2, default=str)
                    except Exception:
                        # Fall back to string if something isn't serializable
                        result_content = str(structured)
                else:
                    result_content = str(structured)
            elif result.get("content"):
                # Combine text content
                texts = [c.get("text", "") for c in result["content"] if c.get("type") == "text"]
                result_content = "\n".join(texts)
            else:
                result_content = "Tool executed successfully (no output)"

            # -------------------------------------------------------------
            # Semantic success detection (for logging/analytics correctness)
            #
            # Some MCP tools return transport-level success but encode failure
            # in the tool payload (e.g., {"success": false} or {"status":"quota_exceeded"}).
            # We treat those as failures for MCPToolCallLog + ToolAnalytics.
            # -------------------------------------------------------------
            try:
                payload_obj = None
                structured = result.get("structured_content")
                if isinstance(structured, dict):
                    payload_obj = structured
                elif isinstance(result_content, str):
                    rc = result_content.strip()
                    if rc and (rc.startswith("{") or rc.startswith("[")):
                        payload_obj = json.loads(rc)

                if isinstance(payload_obj, dict):
                    payload_success = payload_obj.get("success", None)
                    payload_status = payload_obj.get("status", None)
                    payload_error = payload_obj.get("error") or payload_obj.get("errors") or payload_obj.get("detail")

                    status_is_failure = (
                        isinstance(payload_status, str)
                        and payload_status.lower()
                        in {
                            "error",
                            "failed",
                            "failure",
                            "quota_exceeded",
                            "validation_error",
                            "forbidden",
                            "unauthorized",
                            "not_authorized",
                        }
                    )
                    success_is_false = (payload_success is False)
                    has_error_field = payload_error is not None

                    if success and (success_is_false or status_is_failure or has_error_field):
                        success = False
                        if isinstance(payload_error, str) and payload_error.strip():
                            error_message = payload_error.strip()
                        elif isinstance(payload_status, str) and payload_status.strip():
                            error_message = payload_status.strip()
                        else:
                            error_message = "MCP tool returned failure payload"
                else:
                    # Non-JSON output: detect common error wrappers returned as plain text.
                    if success and isinstance(result_content, str) and _looks_like_tool_error_text(result_content):
                        success = False
                        error_message = result_content.strip().splitlines()[0][:500]
            except json.JSONDecodeError:
                # Non-JSON output: don't guess failure.
                pass
            except Exception:
                # Best-effort only; never break tool execution due to logging heuristics.
                pass
            
            # Calculate execution time for logging
            exec_time_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

            logger.info(
                f"MCP tool execution completed: {self.tool_name}",
                extra={
                    "tool_name": self.tool_name,
                    "server_id": self.server_id,
                    "tool_success": True,
                    "duration_ms": exec_time_ms,
                    "category": "tool",
                }
            )

            return result_content

        except Exception as e:
            error_message = str(e)
            # Capture traceback now while we have an active exception
            _captured_tb = _traceback.format_exc()
            exec_time_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            logger.error(
                f"MCP tool execution failed: {self.tool_name}",
                extra={
                    "tool_name": self.tool_name,
                    "server_id": self.server_id,
                    "tool_success": False,
                    "duration_ms": exec_time_ms,
                    "category": "tool",
                }
            )
            return f"Error: {error_message}"

        finally:
            # Clean up logging context
            try:
                logging_ctx.__exit__(None, None, None)
            except Exception:
                pass
            # Track tool usage analytics
            if self.agent_id and self.ecosystem_id:
                try:
                    import time
                    from modules.database import SessionLocal
                    from modules.analytics.tool_analytics import ToolAnalyticsService
                    
                    end_time = datetime.now(timezone.utc)
                    response_time_ms = int((end_time - start_time).total_seconds() * 1000)
                    
                    db = SessionLocal()
                    try:
                        analytics_service = ToolAnalyticsService(db)
                        # Use tool_name as tool_id for MCP tools
                        tool_id = f"mcp_{self.server_id}_{self.tool_name}"
                        # Deep sanitize inputs/outputs for analytics storage
                        sanitized_input = _deep_sanitize_for_json(_sanitized_kwargs_for_logging) if '_sanitized_kwargs_for_logging' in locals() else None
                        sanitized_output = _deep_sanitize_for_json({"result": result_content}) if success and result_content else None
                        analytics_service.track_tool_call(
                            tool_id=tool_id,
                            agent_id=self.agent_id,
                            ecosystem_id=self.ecosystem_id,
                            success=success,
                            response_time_ms=response_time_ms,
                            error_message=error_message,
                            tool_input=sanitized_input,
                            tool_output=sanitized_output
                        )
                    finally:
                        db.close()
                except Exception as analytics_error:
                    logger.warning(f"Failed to track tool analytics: {analytics_error}")
            
            # Log tool call
            # Use sanitized arguments for logging to avoid JSON serialization errors
            if self.agent_id:
                self._log_tool_call(
                    agent_id=self.agent_id,
                    success=success,
                    execution_time=(datetime.now(timezone.utc) - start_time).total_seconds(),
                    error_message=error_message,
                    result_content=result_content,
                    input_args=_sanitized_kwargs_for_logging if '_sanitized_kwargs_for_logging' in locals() else None,
                    tb=_captured_tb if '_captured_tb' in locals() else None,
                    action_point_cost=_action_point_cost,
                    cost_exempt=_cost_exempt
                )
    
    def _log_tool_call(
        self,
        agent_id: int,
        success: bool,
        execution_time: float,
        error_message: Optional[str] = None,
        result_content: Optional[str] = None,
        input_args: Optional[Dict[str, Any]] = None,
        tb: Optional[str] = None,
        action_point_cost: Optional[int] = None,
        cost_exempt: bool = False
    ):
        """Log the tool call to the database for auditing."""
        try:
            session = SessionLocal()
            try:
                # Deep sanitize arguments and result to prevent JSON serialization errors
                # (handles nested objects like LiteLLM Usage, Pydantic models, etc.)
                sanitized_args = _deep_sanitize_for_json(input_args) if input_args else {}
                if self.audit_context:
                    sanitized_args["_reset_tool_audit"] = _deep_sanitize_for_json(self.audit_context)
                sanitized_result = _deep_sanitize_for_json({"content": result_content}) if result_content else None
                if sanitized_result is None and self.audit_context:
                    sanitized_result = {}
                if isinstance(sanitized_result, dict) and self.audit_context:
                    sanitized_result["_reset_tool_audit"] = {
                        "run_id": self.audit_context.get("run_id"),
                        "scenario_id": self.audit_context.get("scenario_id"),
                        "source": self.audit_context.get("source"),
                    }

                # Observability correlation spine: stamp the current trace_id so
                # this tool call joins to its turn's Message + cost rows by id.
                try:
                    from modules.log_handlers.tracing import get_current_trace_id
                    _trace_id = get_current_trace_id()
                except Exception:
                    _trace_id = None

                log_entry = MCPToolCallLog(
                    agent_id=agent_id,
                    ecosystem_id=self.ecosystem_id,
                    mcp_instance_id=self.server_id,
                    conversation_id=self.conversation_id,
                    tool_name=self.tool_name,
                    arguments=sanitized_args,
                    result=sanitized_result,
                    success=success,
                    error_message=error_message,
                    duration_ms=int(execution_time * 1000) if execution_time else None,
                    action_point_cost=action_point_cost,
                    cost_exempt=cost_exempt,
                    trace_id=_trace_id,
                )
                session.add(log_entry)
                session.commit()
            finally:
                session.close()

            # Update tool-level circuit breaker state
            # This tracks per-tool failures and can disable individual tools
            # without disabling the entire agent
            try:
                from modules.mcp.tool_circuit_breaker import get_tool_circuit_breaker_service
                circuit_service = get_tool_circuit_breaker_service()
                if success:
                    circuit_service.record_success(
                        mcp_instance_id=self.server_id,
                        tool_name=self.tool_name,
                        ecosystem_id=self.ecosystem_id
                    )
                else:
                    should_record_failure, error_type = classify_tool_circuit_failure(error_message)
                    if should_record_failure:
                        circuit_service.record_failure(
                            mcp_instance_id=self.server_id,
                            tool_name=self.tool_name,
                            error_type=error_type,
                            error_message=error_message,
                            ecosystem_id=self.ecosystem_id
                        )
                    else:
                        logger.info(
                            "[TOOL_CIRCUIT] Not counting %s failure for tool '%s' toward circuit breaker: %s",
                            error_type,
                            self.tool_name,
                            error_message,
                        )
            except Exception as circuit_error:
                logger.debug("Failed to update tool circuit breaker: %s", circuit_error)

            # Important: failures must be visible in /logging (durable incident ledger),
            # not only in MCPToolCallLog (audit table).
            if not success:
                try:
                    # Reuse the circuit-breaker classifier so the log level
                    # matches the operational reality:
                    #   - infra failures (connection/timeout/unknown) → ERROR
                    #     (or WARNING for connection-class, which is transient)
                    #   - "tool said no" outcomes (permission, validation,
                    #     throttle, not_found, business) → INFO. These are
                    #     normal product flow — an agent passed bad arguments
                    #     or hit a guard rail — not platform faults, and they
                    #     should not fan out as ERROR rows on the dashboard.
                    should_record_failure, error_class = classify_tool_circuit_failure(error_message)
                    if not should_record_failure:
                        log_level = "INFO"
                    elif error_class == "connection":
                        log_level = "WARNING"
                    else:
                        log_level = "ERROR"
                    log_mcp_error(
                        server_id=self.server_id,
                        ecosystem_id=self.ecosystem_id,
                        message=f"MCP tool failed: {self.tool_name}",
                        error=Exception(error_message or "MCP tool execution failed"),
                        level=log_level,
                        details={
                            "tool_name": self.tool_name,
                            "agent_id": self.agent_id,
                            "conversation_id": self.conversation_id,
                            "duration_ms": int(execution_time * 1000) if execution_time else None,
                            "arguments": input_args or {},
                        },
                        tb=tb,  # Pass captured traceback from exception site
                    )
                except Exception as e:
                    logger.debug("Failed to persist MCP tool failure to LogEntry: %s", e)
        except Exception as e:
            logger.error(f"Failed to log MCP tool call: {str(e)}")


class MCPToolFactory:
    """
    Factory for creating LangChain tools from MCP server tools.
    
    This factory handles the conversion of MCP tool definitions
    into LangChain-compatible tool instances that can be used by agents.
    
    Usage:
        factory = MCPToolFactory()
        tools = factory.create_tools_for_agent(agent_id)
    """
    
    def __init__(self):
        self.client_manager = get_mcp_client_manager()
    
    def create_tool_from_mcp(
        self,
        server_id: int,
        tool_name: str,
        description: str,
        input_schema: Dict[str, Any],
        capabilities: Optional[List[str]] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        audit_context: Optional[Dict[str, Any]] = None,
    ) -> MCPToolWrapper:
        """
        Create a LangChain tool from MCP tool definition with multi-tenant context.

        SECURITY: Context parameters (agent_id, ecosystem_id, etc.) are filtered
        from the input schema. LLMs should never see these as fillable fields.

        Args:
            server_id: MCP server instance ID
            tool_name: Name of the MCP tool (base name, e.g., "get_system_stats")
            description: Tool description
            input_schema: JSON schema for tool inputs
            capabilities: Optional list of capability tags (e.g., ["content.summarize"])
            agent_id: Optional agent ID for logging
            ecosystem_id: Optional ecosystem ID for multi-tenancy
            user_id: Optional user ID for access control
            conversation_id: Optional conversation ID for context

        Returns:
            MCPToolWrapper instance
        """
        from modules.mcp.constants import filter_context_from_schema

        # SECURITY: Filter context parameters from schema before processing
        # This ensures LLMs never see agent_id, ecosystem_id, etc. as fillable fields
        if input_schema:
            input_schema = filter_context_from_schema(input_schema)

        # Convert MCP schema to unified format and validate
        if input_schema:
            from modules.tools.schema_converter import get_schema_converter
            from modules.tools.schema_validator import get_schema_validator
            
            converter = get_schema_converter()
            unified_schema = converter.convert_mcp_schema(input_schema)
            
            validator = get_schema_validator()
            validation_result = validator.validate_schema(unified_schema)
            
            if not validation_result.is_valid:
                logger.warning(
                    f"MCP tool {tool_name} (server {server_id}) has invalid schema: {validation_result.errors}. "
                    "Tool may not work correctly."
                )
            
            # Check Gemini compatibility and log warnings
            if not validation_result.gemini_compatible:
                logger.debug(
                    f"MCP tool {tool_name} (server {server_id}) schema is not Gemini-compatible: "
                    f"{validation_result.gemini_warnings}"
                )
            
            # Use unified schema for tool creation
            input_schema = unified_schema
        
        # Tool names MUST be unique across the entire tool surface for strict providers (e.g., Gemini).
        # Use a namespaced, provider-safe name, while keeping `tool_name` as the base name for routing.
        normalized_tool_name = tool_name.strip() if tool_name else ""
        namespaced_tool_name = build_namespaced_mcp_tool_name(server_id=server_id, base_tool_name=normalized_tool_name)
        
        return MCPToolWrapper(
            name=namespaced_tool_name,
            description=description or f"MCP tool: {normalized_tool_name}",
            server_id=server_id,
            tool_name=normalized_tool_name,  # Normalized base tool name for MCP server routing
            mcp_input_schema=input_schema,  # Renamed to avoid shadowing BaseTool.input_schema
            capabilities=capabilities or [],  # Capability tags for capability-based resolution
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            conversation_id=conversation_id,
            audit_context=audit_context or {},
        )
    
    def create_tools_for_agent(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        audit_context: Optional[Dict[str, Any]] = None,
    ) -> List[MCPToolWrapper]:
        """
        Create all MCP tools available to an agent with multi-tenant context.

        This fetches all MCP tools from servers associated with the agent
        and wraps them as LangChain tools with proper context injection.

        Args:
            agent_id: ID of the agent
            ecosystem_id: Optional ecosystem ID for multi-tenancy
            user_id: Optional user ID for access control
            conversation_id: Optional conversation ID for context

        Returns:
            List of MCPToolWrapper instances
        """
        from modules.mcp.tool_discovery import get_tool_discovery_service

        logger.info(
            "[TOOL_FACTORY_START] Creating tools for agent_id=%d ecosystem_id=%s "
            "user_id=%s conversation_id=%s",
            agent_id, ecosystem_id, user_id, conversation_id
        )

        discovery_service = get_tool_discovery_service()
        mcp_tools = discovery_service.get_tools_for_agent(agent_id, ecosystem_id=ecosystem_id)

        logger.info(
            "[TOOL_FACTORY_DISCOVERY] Discovery returned %d tool definitions for agent %d",
            len(mcp_tools), agent_id
        )

        # CRITICAL: Log warning if no tools returned - this is the root cause of workflow failures
        if not mcp_tools:
            logger.error(
                "[TOOL_FACTORY_EMPTY] No MCP tools returned from discovery for agent %d "
                "(ecosystem=%s). Agent will have NO tools available! "
                "Check tool_discovery logs for details.",
                agent_id, ecosystem_id
            )

        # Filter out tools with open circuit breakers
        # This prevents agents from repeatedly calling broken tools
        try:
            from modules.mcp.tool_circuit_breaker import get_tool_circuit_breaker_service
            circuit_service = get_tool_circuit_breaker_service()
            mcp_tools, filtered_tools = circuit_service.filter_available_tools(
                mcp_tools, ecosystem_id=ecosystem_id
            )
            if filtered_tools:
                logger.warning(
                    "[TOOL_FACTORY_CIRCUIT] Filtered %d tools with open circuits for agent %d: %s",
                    len(filtered_tools),
                    agent_id,
                    [t.get("name") for t in filtered_tools[:5]]
                )
        except Exception as circuit_error:
            logger.debug("Failed to filter tools by circuit state: %s", circuit_error)

        # Note: Tool definitions are cached at the discovery service level
        # Tool wrapper objects are created fresh each time to ensure proper context injection

        langchain_tools: List[MCPToolWrapper] = []
        failed_tools: List[str] = []
        for tool_def in mcp_tools:
            try:
                tool = self.create_tool_from_mcp(
                    server_id=tool_def["server_id"],
                    tool_name=tool_def["name"],
                    description=tool_def["description"],
                    input_schema=tool_def.get("input_schema", {}),
                    capabilities=tool_def.get("capabilities", []),
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    audit_context=audit_context,
                )
                langchain_tools.append(tool)
            except Exception as e:
                failed_tools.append(tool_def.get("name", "unknown"))
                logger.error(
                    "[TOOL_FACTORY_WRAPPER_ERROR] Failed to create MCP tool wrapper: "
                    "tool=%s server_id=%s error=%s",
                    tool_def.get("name"),
                    tool_def.get("server_id"),
                    str(e),
                    exc_info=True
                )

        # Log summary with tool names for debugging
        tool_names = sorted(t.tool_name for t in langchain_tools if hasattr(t, 'tool_name'))
        logger.info(
            "[TOOL_FACTORY_RESULT] Created %d/%d MCP tool wrappers for agent %d "
            "(ecosystem=%s, failed=%d): %s",
            len(langchain_tools),
            len(mcp_tools),
            agent_id,
            ecosystem_id,
            len(failed_tools),
            tool_names[:15] if len(tool_names) > 15 else tool_names
        )

        if failed_tools:
            logger.warning(
                "[TOOL_FACTORY_FAILURES] Failed to wrap tools: %s",
                failed_tools
            )

        return langchain_tools
    
    def create_tools_for_server(
        self,
        server_id: int,
        agent_id: Optional[int] = None
    ) -> List[MCPToolWrapper]:
        """
        Create all tools from a specific MCP server.
        
        Args:
            server_id: MCP server instance ID
            agent_id: Optional agent ID for logging
            
        Returns:
            List of MCPToolWrapper instances
        """
        from modules.mcp.tool_discovery import get_tool_discovery_service
        
        discovery_service = get_tool_discovery_service()
        mcp_tools = discovery_service.get_tools_for_server(server_id)
        
        langchain_tools = []
        for tool_def in mcp_tools:
            try:
                tool = self.create_tool_from_mcp(
                    server_id=server_id,
                    tool_name=tool_def["name"],
                    description=tool_def["description"],
                    input_schema=tool_def.get("input_schema", {}),
                    agent_id=agent_id
                )
                langchain_tools.append(tool)
            except Exception as e:
                logger.error(
                    "Failed to create MCP tool wrapper: tool=%s, error=%s",
                    tool_def.get("name"),
                    str(e)
                )
        
        logger.info(
            "Created %d MCP tool wrappers for server %d",
            len(langchain_tools),
            server_id
        )
        
        return langchain_tools


# Global singleton instance
_tool_factory: Optional[MCPToolFactory] = None


def get_mcp_tool_factory() -> MCPToolFactory:
    """Get the global MCP tool factory instance."""
    global _tool_factory
    if _tool_factory is None:
        _tool_factory = MCPToolFactory()
    return _tool_factory

