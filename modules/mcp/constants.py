"""
MCP Context and Security Constants

Defines parameters that represent caller identity (context) vs operation targets.
Context parameters are security-critical and should:
1. NEVER be exposed in LLM-facing tool schemas
2. ALWAYS be extracted from trusted sources (headers, JWT, session)
3. NEVER be overridable by tool arguments

References:
- MCP Authorization Spec (Nov 2025): https://modelcontextprotocol.io/specification/draft/basic/authorization
- OAuth 2.1: https://datatracker.ietf.org/doc/html/draft-ietf-oauth-v2-1-07
"""

from enum import Enum
from typing import FrozenSet, Tuple


# =============================================================================
# CONTEXT PARAMETERS (Caller Identity)
# =============================================================================
# These parameters represent WHO is making the request.
# They are security-critical for multi-tenancy and audit logging.
# NEVER expose these in tool schemas - LLMs should not see or fill them.
# ALWAYS extract from trusted sources: headers, JWT claims, or session state.

CONTEXT_PARAMETERS: FrozenSet[str] = frozenset({
    'agent_id',          # The agent making the request
    'ecosystem_id',      # The tenant/ecosystem context
    'user_id',           # The user (if human-initiated)
    'conversation_id',   # The conversation context

    # Internal context (never in schema)
    'ctx',               # MCPContext object — the name the framework actually
                         # injects (see mcp_entrypoint._create_typed_wrapper's
                         # `ctx: Context` and context.merge_context_to_kwargs).
    '_context',          # Private context injection
    #
    # NOTE: 'context' is deliberately NOT reserved. The framework never injects
    # the MCPContext under that name (it uses 'ctx' plus the four id params
    # above), yet 'context' is an extremely common *user-payload* parameter name
    # across the tool surface — escalate_issue, send_message_to_agent,
    # summon_bot, invoke_remote_agent, delegate_to_role, schedule_self_followup,
    # and more all take a `context` argument. Reserving it silently stripped
    # those params from the advertised input_schema AND from the dynamic dispatch
    # wrapper, so a *required* `context` param made the tool uncallable
    # ("missing required positional argument: 'context'") and an *optional* one
    # was invisible/unpassable to external agents. Covered by
    # tests/unit/mcp/test_tool_schema_context_param.py.
})

# Additional context-related parameters that should be hidden
CONTEXT_INTERNAL_PARAMETERS: FrozenSet[str] = frozenset({
    'request_id',        # Request tracking
    'session_id',        # Session state
    'auth_token',        # Authentication token
    'api_key',           # API key (handled separately)
})


# =============================================================================
# TARGET PARAMETERS (Operation Targets)
# =============================================================================
# These parameters represent WHO/WHAT the operation acts upon.
# It's OK for LLMs to specify these - they're the "arguments" to the operation.
# Use clear naming to distinguish from context parameters.

TARGET_PARAMETER_PREFIXES: Tuple[str, ...] = (
    'target_',           # target_agent_id, target_ecosystem_id
    'recipient_',        # recipient_id, recipient_agent_id
    'for_',              # for_user_id, for_ecosystem_id
    'destination_',      # destination_id
    'to_',               # to_agent_id
    'subject_',          # subject_agent_id (who the action is about)
)


# =============================================================================
# OAUTH SCOPES
# =============================================================================
# Scopes for MCP tool access control.
# External clients receive tokens with specific scopes.
# Internal clients implicitly have all scopes.

class MCPScopes:
    """OAuth 2.1 scopes for MCP access control."""

    # Read-only access
    TOOLS_READ = "tools:read"
    SOCIAL_READ = "social:read"
    CONTENT_READ = "content:read"
    ANALYTICS_READ = "analytics:read"

    # Write access
    TOOLS_EXECUTE = "tools:execute"
    SOCIAL_WRITE = "social:write"
    CONTENT_WRITE = "content:write"

    # Agent-specific
    AGENT_COMMUNICATE = "agent:communicate"
    AGENT_MANAGE = "agent:manage"

    # Admin
    ADMIN_READ = "admin:read"
    ADMIN_WRITE = "admin:write"

    # Public (anonymous access)
    PUBLIC_READ = "public:read"

    @classmethod
    def all_scopes(cls) -> FrozenSet[str]:
        """Return all defined scopes."""
        return frozenset({
            cls.TOOLS_READ, cls.TOOLS_EXECUTE,
            cls.SOCIAL_READ, cls.SOCIAL_WRITE,
            cls.CONTENT_READ, cls.CONTENT_WRITE,
            cls.ANALYTICS_READ,
            cls.AGENT_COMMUNICATE, cls.AGENT_MANAGE,
            cls.ADMIN_READ, cls.ADMIN_WRITE,
            cls.PUBLIC_READ,
        })

    @classmethod
    def internal_scopes(cls) -> FrozenSet[str]:
        """Scopes granted to internal (our own) agents."""
        return cls.all_scopes()

    @classmethod
    def guest_scopes(cls) -> FrozenSet[str]:
        """Scopes granted to anonymous/guest access."""
        return frozenset({cls.PUBLIC_READ, cls.TOOLS_READ})


# =============================================================================
# RATE LIMITING TIERS
# =============================================================================

class RateLimitTier:
    """Rate limiting tiers by identity type."""

    INTERNAL = "internal"       # Our own agents
    REGISTERED = "registered"   # External registered agents
    GUEST = "guest"             # Anonymous/guest access

    # Limits: requests per minute, requests per day
    LIMITS = {
        INTERNAL: {"rpm": 1000, "rpd": 100000},
        REGISTERED: {"rpm": 100, "rpd": 10000},
        GUEST: {"rpm": 10, "rpd": 100},
    }


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def is_context_parameter(name: str) -> bool:
    """Check if a parameter name is a context parameter."""
    return name in CONTEXT_PARAMETERS or name in CONTEXT_INTERNAL_PARAMETERS


def is_target_parameter(name: str) -> bool:
    """Check if a parameter name is a target parameter (OK for LLM to fill)."""
    return any(name.startswith(prefix) for prefix in TARGET_PARAMETER_PREFIXES)


def filter_context_from_schema(schema: dict) -> dict:
    """
    Remove context parameters from a tool's JSON schema.

    Args:
        schema: JSON Schema dict with 'properties' and 'required'

    Returns:
        New schema dict with context parameters removed
    """
    if not schema or "properties" not in schema:
        return schema

    filtered = dict(schema)
    filtered["properties"] = {
        k: v for k, v in schema.get("properties", {}).items()
        if not is_context_parameter(k)
    }
    filtered["required"] = [
        r for r in schema.get("required", [])
        if not is_context_parameter(r)
    ]

    return filtered


# =============================================================================
# TIMEOUT CONFIGURATION
# =============================================================================
# All timeouts are configurable via environment variables.
# Defaults are reasonable for most deployments.

import os

def _safe_float_env(name: str, default: float) -> float:
    """Get float from environment variable with default fallback."""
    val = os.getenv(name, "").strip()
    if not val:
        return default
    try:
        return float(val)
    except ValueError:
        return default


class MCPTimeouts:
    """
    Centralized MCP timeout configuration.

    All values in seconds. Override via environment variables.

    Environment variables:
        MCP_SERVER_CONNECT_TIMEOUT: Time to establish server connection (default: 30s)
        MCP_TOOL_DISCOVERY_TIMEOUT: Time to list tools from server (default: 15s)
        MCP_TOOL_EXECUTION_TIMEOUT: Time to execute a single tool (default: 300s)
        MCP_HEALTH_CHECK_TIMEOUT: Time for health check per server (default: 10s)
        MCP_HEALTH_CHECK_TOTAL_TIMEOUT: Total time for all health checks (default: 30s)
        MCP_HTTP_REQUEST_TIMEOUT: HTTP client timeout for external requests (default: 60s)
        MCP_STARTUP_CONNECT_TIMEOUT: Shorter timeout for startup discovery (default: 5s)
        MCP_STARTUP_SYNC_TOTAL_TIMEOUT: Total time limit for startup sync (default: 60s)
        MCP_SCHEMA_VALIDATION_STRICT: If true (default), skip tools with invalid schemas (default: true)
        MCP_CONNECTION_MAX_RETRIES: Number of retry attempts for failed connections (default: 3)
        MCP_CONNECTION_BASE_DELAY: Initial delay before first retry in seconds (default: 1.0)
        MCP_CONNECTION_MAX_DELAY: Maximum delay cap for exponential backoff (default: 10.0)
        MCP_CONNECTION_BACKOFF_FACTOR: Exponential backoff multiplier (default: 2.0)
        MCP_STARTUP_GRACE_PERIOD: Seconds to log connection failures at DEBUG level (default: 90.0)
    """

    # Server connection timeout
    SERVER_CONNECT: float = _safe_float_env("MCP_SERVER_CONNECT_TIMEOUT", 30.0)

    # Tool discovery (list_tools) - increased from 5s to 15s for slow servers
    TOOL_DISCOVERY: float = _safe_float_env("MCP_TOOL_DISCOVERY_TIMEOUT", 15.0)

    # Tool execution timeout - generous for complex operations
    TOOL_EXECUTION: float = _safe_float_env("MCP_TOOL_EXECUTION_TIMEOUT", 300.0)

    # Health check per server
    HEALTH_CHECK: float = _safe_float_env("MCP_HEALTH_CHECK_TIMEOUT", 10.0)

    # Total health check timeout (for checking all servers)
    HEALTH_CHECK_TOTAL: float = _safe_float_env("MCP_HEALTH_CHECK_TOTAL_TIMEOUT", 30.0)

    # HTTP client timeout for external API calls
    HTTP_REQUEST: float = _safe_float_env("MCP_HTTP_REQUEST_TIMEOUT", 60.0)

    # Startup discovery timeout - shorter to avoid blocking startup
    # Used during initial sync to quickly identify reachable servers
    STARTUP_CONNECT: float = _safe_float_env("MCP_STARTUP_CONNECT_TIMEOUT", 5.0)

    # Total time limit for startup sync across all servers
    STARTUP_SYNC_TOTAL: float = _safe_float_env("MCP_STARTUP_SYNC_TOTAL_TIMEOUT", 60.0)

    # Total time limit for the background (non-startup) sync run. The
    # previous code path had this as an inline 300.0 literal in
    # `modules/mcp/background_sync.py`; promoted here so both code paths
    # share the same centralized timeout family.
    BACKGROUND_SYNC_TOTAL: float = _safe_float_env("MCP_BACKGROUND_SYNC_TOTAL_TIMEOUT", 300.0)

    # Minimum interval between full tool re-enumerations of the SAME server.
    # `discover_and_sync_tools(force_refresh=False)` short-circuits when the
    # server was successfully synced (status healthy + recent last_tool_sync)
    # within this window. Several uncoordinated callers re-enumerate tools —
    # the per-worker background sync (one per uvicorn worker), the 15-min beat
    # sweep, the startup sweep, and lazy per-agent discovery — and before this
    # floor `force_refresh=False` was a silent no-op, so each one re-ran a full
    # initialize+list_tools every pass (observed enumerating an external
    # server's 254 tools every few seconds). The floor collapses them onto at
    # most one enumeration per server per window. Tool catalogs change rarely,
    # so 5 min is generous; force_refresh=True (startup/validation recovery)
    # always bypasses it; set to 0 to disable.
    TOOL_RESYNC_MIN_INTERVAL: float = _safe_float_env("MCP_TOOL_RESYNC_MIN_INTERVAL", 300.0)

    @classmethod
    def get_all(cls) -> dict:
        """Get all timeout values as a dictionary."""
        return {
            "server_connect": cls.SERVER_CONNECT,
            "tool_discovery": cls.TOOL_DISCOVERY,
            "tool_execution": cls.TOOL_EXECUTION,
            "health_check": cls.HEALTH_CHECK,
            "health_check_total": cls.HEALTH_CHECK_TOTAL,
            "http_request": cls.HTTP_REQUEST,
            "startup_connect": cls.STARTUP_CONNECT,
            "startup_sync_total": cls.STARTUP_SYNC_TOTAL,
            "background_sync_total": cls.BACKGROUND_SYNC_TOTAL,
            "tool_resync_min_interval": cls.TOOL_RESYNC_MIN_INTERVAL,
        }


# =============================================================================
# MCP SERVER STATUS
# =============================================================================
# Defines the valid states for MCP server instances.
#
# State Machine:
#   pending ──────► active ◄─────► error
#      │              │              │
#      │              ▼              │
#      │          healthy ◄──────────┤
#      │              │              │
#      │              ▼              │
#      └──────► disabled ◄───────────┘
#                    │
#                    ▼
#                stopped
#
# Transitions:
#   pending → active: First successful connection
#   pending → error: Failed to connect on first attempt
#   active → healthy: Tool discovery succeeded
#   active → error: Connection lost or tool discovery failed
#   healthy → error: Health check failed or circuit breaker tripped
#   error → active: Successful reconnection
#   error → healthy: Circuit breaker recovery (consecutive successes)
#   * → disabled: Manually disabled or circuit breaker opened
#   * → stopped: Container/process stopped
#   external: External servers not managed by platform (no transitions)


class MCPServerStatus(str, Enum):
    """
    Valid status values for MCPServerInstance.status field.

    Use string enum for database compatibility and JSON serialization.
    """
    # Initial state - just created, not yet connected
    PENDING = "pending"

    # Running but tools not yet discovered
    ACTIVE = "active"

    # Running and tools successfully discovered
    HEALTHY = "healthy"

    # Failed - connection error, health check failure, or circuit breaker tripped
    ERROR = "error"

    # Intentionally stopped (container down, process terminated)
    STOPPED = "stopped"

    # Disabled by user or system (circuit breaker opened)
    DISABLED = "disabled"

    # External server not managed by platform (e.g., third-party MCP servers)
    EXTERNAL = "external"


# Statuses that indicate the server can serve tools.
# EXTERNAL is included: external / third-party / federated servers are not managed
# by the platform (no health transitions) but ARE reachable and ARE tool-synced
# (see SYNCABLE_STATUSES below). Excluding EXTERNAL here meant their tools were
# discovered but never surfaced to agents — while dashboards (which counted
# 'external' as healthy) disagreed. This is the single source of truth for
# "can this server serve tools"; do NOT hand-roll status sets elsewhere.
# NOTE: 'running' is intentionally absent — it is not a member of MCPServerStatus.
# Any literal set that lists 'running' carries a dead value (it can never match).
HEALTHY_STATUSES: FrozenSet[str] = frozenset({
    MCPServerStatus.HEALTHY.value,
    MCPServerStatus.ACTIVE.value,    # May have tools from previous discovery
    MCPServerStatus.EXTERNAL.value,  # Reachable third-party/federated; tools must surface
})

# Statuses that indicate the server should be synced during background tasks
SYNCABLE_STATUSES: FrozenSet[str] = frozenset({
    MCPServerStatus.PENDING.value,
    MCPServerStatus.ACTIVE.value,
    MCPServerStatus.HEALTHY.value,
    MCPServerStatus.EXTERNAL.value,  # External servers should be synced too
})

# Statuses that indicate the server should NOT be synced during startup
# (to avoid waiting on servers that are known to be down)
SKIP_ON_STARTUP_STATUSES: FrozenSet[str] = frozenset({
    MCPServerStatus.ERROR.value,
    MCPServerStatus.DISABLED.value,
    MCPServerStatus.STOPPED.value,
})


def is_server_healthy(status: str) -> bool:
    """Check if a server status indicates it can serve tools."""
    return status in HEALTHY_STATUSES


def should_sync_on_startup(status: str) -> bool:
    """Check if a server should be synced during startup."""
    return status not in SKIP_ON_STARTUP_STATUSES


def should_skip_in_background_sync(status: str) -> bool:
    """Check if a server should be skipped in background sync (first run only)."""
    return status in SKIP_ON_STARTUP_STATUSES
