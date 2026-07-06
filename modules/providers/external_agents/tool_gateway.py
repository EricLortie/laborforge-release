"""
External Agent Tool Gateway

Provides tool execution capabilities for external agents calling back into LaborForge.
External agents authenticate with a token and can execute the same MCP tools that
internal agents use.

This gateway:
1. Authenticates external agent requests via token
2. Discovers available tools using the same MCP infrastructure as internal agents
3. Checks permissions based on tool categories (derived from MCP capabilities)
4. Executes tools via MCPClientManager (same path as internal agents)
5. Logs all requests for auditing
6. Enforces rate limits

Tool Categories (derived from MCP server types and tool capabilities):
- read: Tools from discovery/content/vector servers, recall/search operations
- write: Tools that create/update data (memory stores, content creation)
- agent: Communication/collaboration tools
- workflow: Workflow management tools
- admin: Administrative and diagnostic tools
"""

import hashlib
import hmac
import inspect
import json
import logging
import secrets
import time
import uuid
from datetime import datetime, timezone, date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import Agent, ExternalAgentAccess, ExternalAgentAuditLog, MCPToolCallLog
from modules.providers.external_agents.types import (
    InteractionMode,
    AgentCapability,
    can_use_capability,
)

logger = logging.getLogger(__name__)

EXTERNAL_IDEMPOTENCY_TTL_SECONDS = 600
DIRECT_COLLABORATION_TOOL_NAMES = {"send_message_to_agent", "invoke_agent", "voice_chat_with_agent"}


def _collaboration_inner_succeeded(tool_result: Any) -> bool:
    """Normalize collaboration MCP tool outcomes for logging (supports legacy test/mocks)."""
    if not isinstance(tool_result, dict):
        return False
    st = tool_result.get("status")
    if st == "success":
        return True
    if st == "error":
        return False
    if tool_result.get("ok") is True:
        return True
    if tool_result.get("error"):
        return False
    return True




# ─── Token Security Helpers ───────────────────────────────────────────────────

ACCESS_TOKEN_PREFIX = "lf_ext_"
TOKEN_BYTES = 32  # 256 bits of entropy


def hash_access_token(token: str) -> str:
    """
    Hash an access token for secure storage.

    Uses SHA-256. The hash is prefixed with the token prefix for identification.
    """
    if not token:
        raise ValueError("Token cannot be empty")

    token_hash = hashlib.sha256(token.encode('utf-8')).hexdigest()

    # Preserve prefix for identification
    if token.startswith(ACCESS_TOKEN_PREFIX):
        return f"{ACCESS_TOKEN_PREFIX}${token_hash}"
    return f"${token_hash}"


def verify_token_hash(raw_token: str, stored_hash: str) -> bool:
    """
    Verify a raw token against a stored hash using timing-safe comparison.
    """
    if not raw_token or not stored_hash:
        return False

    try:
        computed_hash = hash_access_token(raw_token)
        return hmac.compare_digest(computed_hash, stored_hash)
    except Exception:
        return False


def is_hashed_token(stored_value: str) -> bool:
    """Check if a stored token value is hashed (has $ separator)."""
    return stored_value and "$" in stored_value


# ─── Brute Force Protection ───────────────────────────────────────────────────

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_DURATION_SECONDS = 900  # 15 minutes

# Lockout state lives in Redis so it is SHARED across all uvicorn workers
# (prod runs several; a per-process counter would let an attacker get
# MAX_FAILED_ATTEMPTS tries *per worker*). The in-memory dicts below are the
# fallback used only when Redis is unavailable — single-process and weaker,
# but better than failing open.
_BF_FAILS_KEY = "ext_agent:bf:fails:{id}"
_BF_LOCK_KEY = "ext_agent:bf:lock:{id}"

_failed_attempts: dict[str, list[float]] = {}
_lockouts: dict[str, float] = {}


def _bf_redis():
    """Return the shared Redis client, or None if unavailable."""
    try:
        from modules.cache_manager import get_redis_client

        return get_redis_client()
    except Exception:
        return None


def _check_rate_limit(identifier: str) -> Tuple[bool, Optional[str]]:
    """
    Check if an identifier is locked out due to too many failed attempts.

    Prefers Redis (shared across API workers); falls back to a per-process
    in-memory tracker when Redis is down.

    Args:
        identifier: Token prefix or IP address

    Returns:
        Tuple of (allowed, error_message)
    """
    client = _bf_redis()
    if client is not None:
        try:
            # redis-py ttl: -2 = no key, -1 = key without expiry, >0 = seconds left
            ttl = client.ttl(_BF_LOCK_KEY.format(id=identifier))
            if ttl and ttl > 0:
                return False, f"Too many failed attempts. Try again in {int(ttl)} seconds."
            return True, None
        except Exception as e:
            logger.debug(f"[ToolGateway] Redis lockout check failed, using in-memory: {e}")

    # In-memory fallback
    now = time.time()
    if identifier in _lockouts:
        if now < _lockouts[identifier]:
            remaining = int(_lockouts[identifier] - now)
            return False, f"Too many failed attempts. Try again in {remaining} seconds."
        del _lockouts[identifier]
        _failed_attempts.pop(identifier, None)
    return True, None


def _record_failed_attempt(identifier: str) -> None:
    """Record a failed authentication attempt (Redis-shared, in-memory fallback)."""
    client = _bf_redis()
    if client is not None:
        try:
            from modules.cache_manager import rate_limit_incr

            # INCR + EXPIRE atomically; sliding LOCKOUT_DURATION window.
            count = rate_limit_incr(_BF_FAILS_KEY.format(id=identifier), LOCKOUT_DURATION_SECONDS)
            if count is not None:
                if count >= MAX_FAILED_ATTEMPTS:
                    client.setex(_BF_LOCK_KEY.format(id=identifier), LOCKOUT_DURATION_SECONDS, "1")
                    logger.warning(
                        f"[ToolGateway] Locked out identifier due to failed attempts: {identifier[:16]}..."
                    )
                return
        except Exception as e:
            logger.debug(f"[ToolGateway] Redis failed-attempt record failed, using in-memory: {e}")

    # In-memory fallback
    now = time.time()
    if identifier not in _failed_attempts:
        _failed_attempts[identifier] = []
    cutoff = now - LOCKOUT_DURATION_SECONDS
    _failed_attempts[identifier] = [t for t in _failed_attempts[identifier] if t > cutoff]
    _failed_attempts[identifier].append(now)
    if len(_failed_attempts[identifier]) >= MAX_FAILED_ATTEMPTS:
        _lockouts[identifier] = now + LOCKOUT_DURATION_SECONDS
        logger.warning(f"[ToolGateway] Locked out identifier due to failed attempts: {identifier[:16]}...")


def _clear_failed_attempts(identifier: str) -> None:
    """Clear failed attempts after successful authentication (Redis + in-memory)."""
    client = _bf_redis()
    if client is not None:
        try:
            client.delete(_BF_FAILS_KEY.format(id=identifier))
            client.delete(_BF_LOCK_KEY.format(id=identifier))
        except Exception as e:
            logger.debug(f"[ToolGateway] Redis clear-attempts failed: {e}")
    # Always clear in-memory too (in case the fallback path recorded anything)
    _failed_attempts.pop(identifier, None)
    _lockouts.pop(identifier, None)


# Category inference based on tool/server naming patterns
# This maps MCP tool names to categories for permission checking
def _infer_tool_category(
    tool_name: str,
    server_name: str = "",
    capabilities: List[str] = None,
    annotations: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Infer a tool's category based on its declared annotations, name, server,
    and capabilities.

    Priority order:
    1. Admin security allowlist (platform mutating/debug-control tools)
    2. Workflow routing (tool name contains "workflow")
    3. Declared MCP annotations (authoritative — readOnlyHint / destructiveHint)
    4. Tool name prefix patterns (write, then read)
    5. Server type context
    6. Capabilities
    7. Default to read

    Why annotations rank above name patterns (step 3 before step 4): the
    ``@mcp_tool`` decorator's ``read_only`` / ``destructive`` flags are an
    *explicit* contract from the tool author, whereas name-prefix matching is
    a guess. Preferring the declared annotation fixes two failure modes of
    pure name inference:
      - a read tool whose name starts with an action verb (e.g.
        ``resolve_template``, ``request_screenshot``) is correctly kept
        ``read`` because it declares ``read_only=True``; and
      - the annotation can't be fooled by a novel action verb the name
        allowlist doesn't know about.
    Only ``readOnlyHint`` / ``destructiveHint`` carry a usable signal here:
    the MCP wire format omits these keys when they are False (see
    ``_build_mcp_tool_annotations`` in mcp_entrypoint.py), so an *absent* hint
    means "unknown", not "writable" — those tools fall through to name-prefix
    inference rather than being assumed writable.

    Admin and workflow routing deliberately stay ahead of annotations
    (steps 1-2 before step 3): annotations are hints from a possibly-untrusted
    MCP server and must not be able to downgrade a known platform-control tool
    like ``platform_recovery_execute`` to ``read``.

    Categories:
    - read: Search, retrieval, listing operations
    - write: Create, update, delete, and other state-mutating actions
    - agent: Agent communication and collaboration
    - workflow: Workflow management
    - admin: System administration and diagnostics
    """
    tool_lower = tool_name.lower()
    server_lower = server_name.lower()
    caps = capabilities or []

    # 1. ADMIN SECURITY ALLOWLIST (highest priority - not annotation-overridable)
    # Platform debugging tools expose both read-only diagnostics and guarded
    # operational actions. Classify side-effecting/debug-control operations as
    # admin before anything else can treat unknown "platform_*" tools as
    # read access — and before a server-supplied annotation could downgrade
    # them.
    admin_patterns = [
        "platform_integrity_run",
        "platform_test_run",
        "platform_recovery_execute",
    ]
    if tool_lower in admin_patterns or tool_lower.startswith("platform_recovery_"):
        return "admin"

    # 1b. DIRECT AGENT-COLLABORATION primitives are agent communication, not
    # generic writes. Without this, ``send_message_to_agent`` matches the
    # "send_" write prefix (step 4a) and would require the broad ``write``
    # category just to message another agent. These are the same names the
    # gateway special-cases for in-process execution
    # (DIRECT_COLLABORATION_TOOL_NAMES), so an agent granted the ``agent``
    # category can connect with platform agents without also being granted
    # ``write``.
    if tool_lower in DIRECT_COLLABORATION_TOOL_NAMES:
        return "agent"

    # 2. WORKFLOW ROUTING - check before annotations/name-prefixes since
    # workflow tools can live in any server and have their own access bucket.
    if "workflow" in tool_lower:
        return "workflow"

    # 3. DECLARED ANNOTATIONS (authoritative — prefer over name-prefix guessing)
    ann = annotations if isinstance(annotations, dict) else {}
    if ann.get("readOnlyHint") is True:
        return "read"
    if ann.get("destructiveHint") is True:
        # A declared destructive action is unambiguously a write. The
        # "agent" routing for collaboration/social/communication servers is
        # preserved by the server-type fallback (step 5) for tools that don't
        # carry this explicit signal.
        return "write"

    # 4a. WRITE name-prefix patterns - always write regardless of server
    write_patterns = [
        "create_", "add_", "update_", "delete_", "remove_",
        "save_", "store_", "put_", "set_", "modify_",
        "transition_", "assign_", "close_", "reopen_",
        "send_", "post_",  # Communication write operations
        # Action / collaboration verbs that mutate state or create artifacts
        # (escalations, approvals, notifications, schedules, delegations).
        # Without these, action tools whose verb isn't a classic CRUD word
        # fell through to the read / server-type fallback and were under-gated
        # — e.g. a read-only agent could escalate_issue or request_approval.
        # Read tools that happen to start with one of these verbs (e.g.
        # resolve_template, request_screenshot) are caught earlier by their
        # read_only annotation in step 3, so they stay "read".
        "escalate_", "request_", "report_", "reply_", "delegate_",
        "schedule_", "trigger_", "cancel_", "accept_", "complete_",
        "resolve_", "notify_",
    ]
    if any(tool_lower.startswith(p) for p in write_patterns):
        return "write"

    # 4b. READ name-prefix patterns - always read regardless of server
    read_patterns = [
        "get_", "list_", "search_", "find_", "query_",
        "recall_", "retrieve_", "fetch_", "read_", "view_",
        "check_", "health_"
    ]
    if any(tool_lower.startswith(p) for p in read_patterns):
        return "read"

    # 5. SERVER TYPE CONTEXT (for tools not matching clear patterns)

    # Workflow server
    if "workflow" in server_lower:
        return "workflow"

    # Admin server - tools not matching read/write patterns are admin
    if "admin" in server_lower:
        return "admin"

    # Agent/collaboration tools
    if any(x in server_lower for x in ["collaboration", "social", "communication"]):
        return "agent"

    # 6. CAPABILITY-BASED INFERENCE (fallback)
    if "read" in caps or "search" in caps:
        return "read"
    if "write" in caps or "create" in caps:
        return "write"

    # 7. DEFAULT to read for safety
    return "read"


def _normalize_server_alias(value: Optional[str]) -> str:
    """Normalize server identifiers for robust allowlist matching."""
    if not value:
        return ""
    normalized = value.strip().lower().replace("_", "-")
    for prefix in ("mcp-",):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
    for suffix in ("-mcp-server", "-mcp", "-server"):
        if normalized.endswith(suffix):
            normalized = normalized[: -len(suffix)]
    return normalized


def _server_aliases(instance_name: Optional[str], definition_name: Optional[str]) -> set[str]:
    aliases = set()
    for value in (instance_name, definition_name):
        if value:
            aliases.add(value.strip().lower())
            aliases.add(_normalize_server_alias(value))
    aliases.discard("")
    return aliases


def _is_server_allowed(
    allowed_servers: List[str],
    instance_name: Optional[str],
    definition_name: Optional[str],
) -> bool:
    if not allowed_servers:
        return False
    if "*" in allowed_servers:
        return True

    normalized_allowed = set()
    for item in allowed_servers:
        if not item:
            continue
        normalized_allowed.add(item.strip().lower())
        normalized_allowed.add(_normalize_server_alias(item))

    return len(_server_aliases(instance_name, definition_name) & normalized_allowed) > 0


def _tool_allowed_by_policy(
    tool_name: str,
    tool_policy: Optional[Dict[str, Any]],
) -> Tuple[bool, Optional[str]]:
    """Evaluate an explicit tool allow/deny policy layered on top of category access."""
    if not isinstance(tool_policy, dict):
        return True, None

    mode = str(tool_policy.get("mode") or "inherit").strip().lower()
    allowed_tools = {
        str(item).strip()
        for item in (tool_policy.get("allowed_tools") or [])
        if str(item).strip()
    }
    denied_tools = {
        str(item).strip()
        for item in (tool_policy.get("denied_tools") or [])
        if str(item).strip()
    }

    if tool_name in denied_tools:
        return False, f"Tool '{tool_name}' is explicitly denied by tool policy"

    if mode == "allowlist" and allowed_tools and tool_name not in allowed_tools:
        return False, f"Tool '{tool_name}' is not included in the explicit tool allowlist"

    return True, None


# Legacy static mapping for backwards compatibility
# New tools are dynamically categorized
TOOL_CATEGORIES: Dict[str, str] = {
    # These are kept for reference but actual categorization is done dynamically
}


class PaymentGateDenied(Exception):
    """Raised inside :meth:`ExternalToolGateway._execute_via_mcp` when
    the platform's pay-gate denied a call before tool execution.

    Carries the payment metadata the dispatcher recorded so the
    outer handler can shape a structured ``PAYMENT_REQUIRED`` error
    on the external response, including the ``payment_request_id``
    that lets the external agent route the user (or poll) the
    acknowledge endpoint to clear the gate.
    """

    def __init__(
        self,
        message: str,
        *,
        payment_status: Optional[str] = None,
        payment_request_id: Optional[str] = None,
        payment_amount_cents: Optional[int] = None,
        payment_currency: Optional[str] = None,
        payment_gates: Optional[List[Dict[str, Any]]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.payment_status = payment_status
        self.payment_request_id = payment_request_id
        self.payment_amount_cents = payment_amount_cents
        self.payment_currency = payment_currency
        self.payment_gates = list(payment_gates or [])


class ExternalToolGateway:
    """
    Gateway for external agents to execute LaborForge tools.

    Handles authentication, authorization, rate limiting, and audit logging.
    """

    def __init__(self, db: Session):
        self.db = db

    def authenticate(self, token: str) -> Tuple[bool, Optional[ExternalAgentAccess], Optional[str]]:
        """
        Authenticate an external agent by token.

        Supports both hashed tokens (secure) and legacy plaintext tokens.
        Legacy tokens are automatically upgraded to hashed on successful auth.
        Includes brute-force protection with rate limiting.

        Returns:
            Tuple of (success, access_record, error_message)
        """
        if not token:
            return False, None, "No authentication token provided"

        # Use token prefix as identifier for rate limiting
        # This prevents enumeration while still limiting attempts per token family
        rate_limit_id = token[:16] if len(token) > 16 else token

        # Check brute-force lockout
        allowed, lockout_error = _check_rate_limit(rate_limit_id)
        if not allowed:
            return False, None, lockout_error

        access = None

        # Try 1: Hash the token and look up by hash (secure path)
        token_hash = hash_access_token(token)
        access = self.db.query(ExternalAgentAccess).filter(
            ExternalAgentAccess.access_token == token_hash
        ).first()

        # Try 2: Legacy plaintext lookup (for migration)
        if not access:
            access = self.db.query(ExternalAgentAccess).filter(
                ExternalAgentAccess.access_token == token
            ).first()

            if access and not is_hashed_token(access.access_token):
                # Upgrade to hashed storage
                logger.info(f"[ToolGateway] Upgrading token to hashed storage for agent {access.agent_id}")
                access.access_token = token_hash
                self.db.commit()

        if not access:
            _record_failed_attempt(rate_limit_id)
            self._log_auth_event(
                action="auth:failed",
                success=False,
                error_message="Invalid authentication token",
                details={"token_prefix": rate_limit_id},
            )
            return False, None, "Invalid authentication token"

        if not access.enabled:
            self._log_auth_event(
                action="auth:failed",
                success=False,
                agent_id=access.agent_id,
                ecosystem_id=access.agent.ecosystem_id if access.agent else None,
                error_message="Agent access is disabled",
            )
            return False, None, "Agent access is disabled"

        # Check expiration
        if access.token_expires_at and access.token_expires_at < datetime.now(timezone.utc):
            self._log_auth_event(
                action="auth:failed",
                success=False,
                agent_id=access.agent_id,
                ecosystem_id=access.agent.ecosystem_id if access.agent else None,
                error_message="Token expired",
            )
            return False, None, "Authentication token has expired"

        # Clear failed attempts on successful auth
        _clear_failed_attempts(rate_limit_id)

        # Log successful authentication
        self._log_auth_event(
            action="auth:success",
            success=True,
            agent_id=access.agent_id,
            ecosystem_id=access.agent.ecosystem_id if access.agent else None,
        )

        return True, access, None

    def check_ip_allowlist(
        self, access: ExternalAgentAccess, client_ip: Optional[str]
    ) -> Tuple[bool, Optional[str]]:
        """Enforce the per-row source-IP allowlist (defense-in-depth).

        Rows with an empty ``allowed_ip_ranges`` are unrestricted, so this is
        a no-op for the dev local-coding-agent profile and all legacy rows. A
        request whose source IP is not covered by the allowlist is denied and
        written to the audit log.

        Returns:
            Tuple of (allowed, error_message)
        """
        if access.is_ip_allowed(client_ip):
            return True, None

        self._log_auth_event(
            action="auth:ip_denied",
            success=False,
            agent_id=access.agent_id,
            ecosystem_id=access.agent.ecosystem_id if access.agent else None,
            error_message="Source IP not in allowlist",
            details={"client_ip": client_ip or "unknown"},
        )
        return False, "Source IP not permitted for this credential"

    def check_rate_limit(self, access: ExternalAgentAccess) -> Tuple[bool, Optional[str]]:
        """
        Check if the agent is within rate limits.

        Uses Redis-based rate limiting to properly enforce the invitation's
        offered_rate_limits (requests_per_minute and requests_per_hour).

        Returns:
            Tuple of (allowed, error_message)
        """
        import time as time_module
        now = datetime.now(timezone.utc)
        today = date.today()

        # Reset daily counter if it's a new day
        if access.last_request_date != today:
            access.requests_today = 0
            access.last_request_date = today

        # Get limits from access record (populated from invitation's offered_rate_limits)
        rpm_limit = access.requests_per_minute or 60
        rph_limit = access.requests_per_hour or 1000

        # Build identifier for this external agent
        agent_id = access.agent_id or access.id
        identifier = f"ext_agent:{agent_id}"

        # Try Redis-based rate limiting first
        try:
            from modules.cache_manager import rate_limit_incr

            # Check per-minute limit
            minute_window = int(time_module.time()) // 60
            minute_key = f"ratelimit:ext_agent:rpm:{identifier}:{minute_window}"
            minute_count = rate_limit_incr(minute_key, 120)  # 2 min TTL

            if minute_count is not None and minute_count > rpm_limit:
                # Record metrics
                try:
                    from modules.observability.metrics import record_rate_limit_check
                    ecosystem_id = access.agent.ecosystem_id if access.agent else 0
                    record_rate_limit_check(
                        ecosystem_id=ecosystem_id,
                        limiter_type="external_agent",
                        tier="registered",
                        allowed=False,
                        current_count=minute_count,
                        limit=rpm_limit,
                        blocked_limit_type="minute",
                    )
                except Exception:
                    pass
                return False, f"Rate limit exceeded ({minute_count} requests/minute, limit: {rpm_limit})"

            # Check per-hour limit
            hour_window = int(time_module.time()) // 3600
            hour_key = f"ratelimit:ext_agent:rph:{identifier}:{hour_window}"
            hour_count = rate_limit_incr(hour_key, 7200)  # 2 hour TTL

            if hour_count is not None and hour_count > rph_limit:
                # Record metrics
                try:
                    from modules.observability.metrics import record_rate_limit_check
                    ecosystem_id = access.agent.ecosystem_id if access.agent else 0
                    record_rate_limit_check(
                        ecosystem_id=ecosystem_id,
                        limiter_type="external_agent",
                        tier="registered",
                        allowed=False,
                        current_count=hour_count,
                        limit=rph_limit,
                        blocked_limit_type="hour",
                    )
                except Exception:
                    pass
                return False, f"Hourly rate limit exceeded ({hour_count} requests/hour, limit: {rph_limit})"

        except Exception as e:
            # Fall back to database-based limiting if Redis unavailable
            logger.debug(f"Redis rate limit check failed, using fallback: {e}")

            # Per-hour limit (approximated by daily / 24)
            if access.requests_today > rph_limit * 24:  # Daily limit
                return False, f"Daily rate limit exceeded ({access.requests_today} requests)"

        # Record successful check metrics
        try:
            from modules.observability.metrics import record_rate_limit_check
            ecosystem_id = access.agent.ecosystem_id if access.agent else 0
            record_rate_limit_check(
                ecosystem_id=ecosystem_id,
                limiter_type="external_agent",
                tier="registered",
                allowed=True,
                current_count=minute_count or 0,
                limit=rpm_limit,
            )
        except Exception:
            pass

        return True, None

    def record_request(self, access: ExternalAgentAccess) -> None:
        """Record a request for rate limiting and usage tracking."""
        now = datetime.now(timezone.utc)
        today = date.today()

        access.total_requests = (access.total_requests or 0) + 1
        access.last_request_at = now

        if access.last_request_date != today:
            access.requests_today = 1
            access.last_request_date = today
        else:
            access.requests_today = (access.requests_today or 0) + 1

        self.db.add(access)
        self.db.commit()

    def check_tool_permission(
        self,
        access: ExternalAgentAccess,
        tool_name: str,
        server_name: str = "",
        server_definition_name: str = "",
        capabilities: List[str] = None,
        annotations: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if the agent has permission to use a tool.

        Permission checks (in order):
        1. Interaction mode supports MCP tool calls (mcp_direct or hybrid)
        2. Agent has MCP_TOOLS capability declared
        3. Agent can access the MCP server (allowed_mcp_servers)
        4. Agent has category access (legacy/fallback)

        Returns:
            Tuple of (allowed, error_message)
        """
        interaction_mode = access.interaction_mode or InteractionMode.HTTP_SERVICE.value

        # Check 1: Interaction mode supports direct tool calls
        if interaction_mode not in [InteractionMode.MCP_DIRECT.value, InteractionMode.HYBRID.value]:
            # HTTP_SERVICE and TASK_QUEUE modes use callbacks, not direct tool access
            return False, (
                f"Agent interaction mode '{interaction_mode}' does not support direct tool execution. "
                f"Use callback_tools capability for HTTP callbacks instead."
            )

        # Check 2: Agent has MCP_TOOLS capability
        if not access.has_capability(AgentCapability.MCP_TOOLS.value):
            return False, (
                f"Agent does not have '{AgentCapability.MCP_TOOLS.value}' capability required for tool execution"
            )

        # Always-on bypass: discovery primitives are visible (and
        # callable) for every authenticated agent regardless of scope,
        # mirroring :attr:`ALWAYS_ON_TOOL_NAMES` and the listing-side
        # exemption in get_available_tools_and_exclusions. Listing
        # without execution would be half a fix — an agent that can
        # SEE search_available_tools but can't CALL it gets a confusing
        # 403. Checks 1 and 2 still apply (interaction_mode and
        # MCP_TOOLS capability are per-agent contracts that the
        # always-on injection cannot override).
        if tool_name in self.ALWAYS_ON_TOOL_NAMES:
            return True, None

        # Check 3: MCP server access (for mcp_direct/hybrid modes)
        allowed_servers = access.allowed_mcp_servers or []
        if not allowed_servers:
            return False, "No MCP servers are allowed for this external agent"
        if not _is_server_allowed(allowed_servers, server_name, server_definition_name):
            return False, (
                f"Agent cannot access MCP server '{server_name or server_definition_name}'. "
                f"Allowed servers: {allowed_servers}"
            )

        # Check 4: Legacy category-based access (for backwards compatibility)
        category = _infer_tool_category(
            tool_name,
            server_definition_name or server_name,
            capabilities,
            annotations,
        )
        if not access.has_category_access(category):
            return False, f"Agent does not have '{category}' access required for tool '{tool_name}'"

        tool_allowed, tool_error = _tool_allowed_by_policy(tool_name, access.tool_policy)
        if not tool_allowed:
            return False, tool_error

        return True, None

    def check_capability(
        self,
        access: ExternalAgentAccess,
        capability: str,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if the agent has a specific capability.

        Validates against:
        1. The capability is supported by the interaction mode
        2. The capability is declared (or elevated) for this agent
        3. The capability is not denied

        Returns:
            Tuple of (allowed, error_message)
        """
        interaction_mode = access.interaction_mode or InteractionMode.HTTP_SERVICE.value

        # Check if capability is supported by the interaction mode
        if not can_use_capability(interaction_mode, capability):
            return False, (
                f"Capability '{capability}' is not supported by interaction mode '{interaction_mode}'"
            )

        # Check if capability is available to this agent
        if not access.has_capability(capability):
            return False, f"Agent does not have capability '{capability}'"

        return True, None

    def check_mcp_server_access(
        self,
        access: ExternalAgentAccess,
        server_name: str,
        server_definition_name: str = "",
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if the agent can access a specific MCP server.

        Returns:
            Tuple of (allowed, error_message)
        """
        interaction_mode = access.interaction_mode or InteractionMode.HTTP_SERVICE.value

        # Only mcp_direct and hybrid modes have MCP server access
        if interaction_mode not in [InteractionMode.MCP_DIRECT.value, InteractionMode.HYBRID.value]:
            return False, (
                f"Interaction mode '{interaction_mode}' does not support MCP server access"
            )

        allowed = access.allowed_mcp_servers or []
        if not _is_server_allowed(allowed, server_name, server_definition_name):
            allowed = access.allowed_mcp_servers or []
            return False, (
                f"Agent cannot access MCP server '{server_name or server_definition_name}'. Allowed: {allowed}"
            )

        return True, None

    def _get_tool_info(
        self,
        agent: Agent,
        tool_name: str,
        access: Optional[ExternalAgentAccess] = None,
        preferred_server: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Get tool info including server_id from MCP tool discovery.

        Returns tool dict with server_id, or None if not found.
        """
        from modules.mcp.tool_discovery import get_tool_discovery_service
        from modules.mcp.constants import HEALTHY_STATUSES
        from modules.models import AgentMCPPermission, MCPDiscoveredTool, MCPServerInstance

        def _attach_server_metadata(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            if not candidates:
                return candidates
            from modules.mcp.state import evaluate_mcp_state

            server_ids = {int(c["server_id"]) for c in candidates if c.get("server_id")}
            server_rows = (
                self.db.query(MCPServerInstance)
                .filter(MCPServerInstance.id.in_(server_ids))
                .all()
            )
            server_map = {row.id: row for row in server_rows}

            permission_map: Dict[int, AgentMCPPermission] = {}
            if server_ids:
                permission_rows = (
                    self.db.query(AgentMCPPermission)
                    .filter(
                        AgentMCPPermission.agent_id == agent.id,
                        AgentMCPPermission.mcp_instance_id.in_(server_ids),
                    )
                    .all()
                )
                permission_map = {p.mcp_instance_id: p for p in permission_rows}

            enriched: List[Dict[str, Any]] = []
            for candidate in candidates:
                server_id = candidate.get("server_id")
                server_row = server_map.get(server_id)
                instance_name = server_row.instance_name if server_row else candidate.get("server_name", "")
                definition_name = (
                    server_row.definition.name
                    if server_row and server_row.definition
                    else candidate.get("server_definition_name", "")
                )

                # Respect AgentMCPPermission exceptions even in fallback paths.
                permission = permission_map.get(server_id)
                if permission:
                    if not permission.enabled:
                        continue
                    if permission.allowed_tools and tool_name not in permission.allowed_tools:
                        continue
                    if permission.denied_tools and tool_name in permission.denied_tools:
                        continue

                if access:
                    allowed_servers = access.allowed_mcp_servers or []
                    if not _is_server_allowed(allowed_servers, instance_name, definition_name):
                        continue

                if server_row and server_row.definition:
                    state = evaluate_mcp_state(
                        self.db,
                        server_row,
                        definition=server_row.definition,
                        ecosystem_id=agent.ecosystem_id,
                    )
                    if state.tenant_readiness.value == "not_ready":
                        continue
                    if state.runtime_health.value in {"disabled", "unreachable"}:
                        continue

                candidate["server_name"] = instance_name
                candidate["server_definition_name"] = definition_name
                candidate["server_ecosystem_id"] = server_row.ecosystem_id if server_row else None
                enriched.append(candidate)

            return enriched

        def _select_candidate(candidates: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
            if not candidates:
                return None

            if preferred_server:
                preferred_norm = _normalize_server_alias(preferred_server)
                for candidate in candidates:
                    aliases = _server_aliases(
                        candidate.get("server_name"),
                        candidate.get("server_definition_name"),
                    )
                    if preferred_norm in aliases:
                        return candidate

            allowed_servers = (access.allowed_mcp_servers or []) if access else []

            def _allowed_rank(candidate: Dict[str, Any]) -> int:
                if not allowed_servers:
                    return 9999
                candidate_aliases = _server_aliases(
                    candidate.get("server_name"),
                    candidate.get("server_definition_name"),
                )
                for idx, allowed_name in enumerate(allowed_servers):
                    if _normalize_server_alias(allowed_name) in candidate_aliases:
                        return idx
                return 9999

            def _sort_key(candidate: Dict[str, Any]) -> Tuple[int, int, str, str, int]:
                # Prefer explicit allowlist order, then home-ecosystem servers,
                # then deterministic lexical ordering.
                ecosystem_rank = 0 if candidate.get("server_ecosystem_id") == agent.ecosystem_id else 1
                return (
                    _allowed_rank(candidate),
                    ecosystem_rank,
                    (candidate.get("server_definition_name") or ""),
                    (candidate.get("server_name") or ""),
                    int(candidate.get("server_id") or 0),
                )

            candidates.sort(key=_sort_key)
            if len(candidates) > 1:
                logger.info(
                    "[ToolGateway] Resolved ambiguous tool '%s' to server '%s' (definition='%s', candidates=%d)",
                    tool_name,
                    candidates[0].get("server_name"),
                    candidates[0].get("server_definition_name"),
                    len(candidates),
                )
            return candidates[0]

        # Fast path: resolve from the persisted discovered-tool catalog first.
        # This avoids paying full agent-wide discovery costs on every external
        # tool execution when the tool has already been synchronized.
        direct_matches = (
            self.db.query(MCPDiscoveredTool, MCPServerInstance)
            .join(MCPServerInstance, MCPServerInstance.id == MCPDiscoveredTool.server_instance_id)
            .filter(
                MCPDiscoveredTool.tool_name == tool_name,
                MCPServerInstance.enabled == True,  # noqa: E712
                MCPServerInstance.status.in_(HEALTHY_STATUSES),
                MCPDiscoveredTool.enabled == True,  # noqa: E712
            )
            .filter(
                (MCPServerInstance.ecosystem_id == agent.ecosystem_id)
                | (MCPServerInstance.ecosystem_id.is_(None))
            )
            .all()
        )

        direct_catalog_candidates: List[Dict[str, Any]] = []
        for tool_row, server_row in direct_matches:
            direct_catalog_candidates.append(
                {
                    "id": tool_row.id,
                    "server_id": tool_row.server_instance_id,
                    "name": tool_row.tool_name.strip(),
                    "description": tool_row.description,
                    "input_schema": tool_row.input_schema,
                    "output_schema": tool_row.output_schema,
                    "capabilities": tool_row.capabilities or [],
                    # MCP ToolAnnotations (readOnlyHint / destructiveHint / …)
                    # so _infer_tool_category can prefer the declared
                    # annotation over name-prefix guessing.
                    "annotations": tool_row.annotations,
                    "enabled": tool_row.enabled,
                    "source": "mcp",
                    "mcp_tool": True,
                    "server_name": server_row.instance_name if server_row else "",
                    "server_definition_name": (
                        server_row.definition.name
                        if server_row and server_row.definition
                        else ""
                    ),
                    "server_ecosystem_id": server_row.ecosystem_id if server_row else None,
                }
            )
        selected = _select_candidate(_attach_server_metadata(direct_catalog_candidates))
        if selected:
            return selected

        discovery = get_tool_discovery_service()
        tools = discovery.get_tools_for_agent(agent.id, ecosystem_id=agent.ecosystem_id)

        direct_candidates = []
        for tool in tools:
            if tool.get("name") == tool_name:
                direct_candidates.append(dict(tool))
        selected = _select_candidate(_attach_server_metadata(direct_candidates))
        if selected:
            return selected

        return None

    def _validate_write_access(self, agent: Agent, target_ecosystem_id: int) -> None:
        """
        Validate that an agent has write access to the target ecosystem.

        External agents can only write to:
        1. Their own ecosystem
        2. Ecosystems they're explicitly granted access to (future)

        Args:
            agent: The agent attempting the write
            target_ecosystem_id: The ecosystem to write to

        Raises:
            PermissionError: If agent lacks write access to the ecosystem
        """
        # System agents can write to any ecosystem
        if agent.is_platform_agent:
            return

        # Agents can always write to their own ecosystem
        if target_ecosystem_id == agent.ecosystem_id:
            return

        # Future: Check for explicit cross-ecosystem grants
        # For now, deny all cross-ecosystem writes
        raise PermissionError(
            f"Agent '{agent.slug}' cannot write to ecosystem {target_ecosystem_id}. "
            f"Agents can only write to their own ecosystem ({agent.ecosystem_id})."
        )

    async def execute_tool(
        self,
        access: ExternalAgentAccess,
        tool_name: str,
        params: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Execute a tool on behalf of an external agent.

        Uses the same MCP infrastructure as internal agents - tools are discovered
        via ToolDiscoveryService and executed via MCPClientManager.

        Args:
            access: The authenticated access record
            tool_name: Name of the tool to execute
            params: Tool parameters
            context: Optional context (conversation_id, reason, etc.)

        Returns:
            Tool execution result
        """
        start_time = time.time()
        agent = access.agent
        context = context or {}
        execution_context = dict(context)
        effective_tool_name = tool_name
        effective_params = dict(params or {})
        server_id: Optional[int] = None
        preferred_server = (
            effective_params.pop("mcp_server", None)
            or effective_params.pop("server_name", None)
            or effective_params.pop("mcp_server_name", None)
        )

        # Compatibility bridge: external clients may use the legacy
        # "send_agent_message(target_agent_id, message)" shape, while the
        # direct agent-to-agent MCP tool is "send_message_to_agent".
        if (
            tool_name == "send_agent_message"
            and ("target_agent_id" in effective_params or "target_agent_slug" in effective_params)
            and "room_id" not in effective_params
            and "message" in effective_params
        ):
            effective_tool_name = "send_message_to_agent"

        try:
            # Find the tool in MCP discovered tools
            tool_info = self._get_tool_info(
                agent,
                effective_tool_name,
                access=access,
                preferred_server=preferred_server,
            )

            if not tool_info:
                raise ValueError(
                    f"Tool '{effective_tool_name}' not found. Use /api/external/tools/available "
                    f"to see available tools for this agent."
                )

            server_id = tool_info.get("server_id")
            if not server_id:
                raise ValueError(f"Tool '{effective_tool_name}' has no associated server")

            # Check permission based on inferred category
            server_name = tool_info.get("server_name", "")
            server_definition_name = tool_info.get("server_definition_name", "")
            capabilities = tool_info.get("capabilities", [])
            annotations = tool_info.get("annotations")
            allowed, error = self.check_tool_permission(
                access,
                effective_tool_name,
                server_name,
                server_definition_name,
                capabilities,
                annotations,
            )
            if not allowed:
                raise PermissionError(error)

            # Osprey risk classification + policy gate on external tool path.
            # This closes the bypass where external tools could execute without policy checks.
            from modules.integrations.osprey.inline_gate import InlineGate, GateDecision
            from modules.integrations.osprey.tool_risk_registry import (
                classify_tool_for_osprey,
                to_action_classification,
            )
            risk = classify_tool_for_osprey(self.db, agent.ecosystem_id, effective_tool_name)
            action_type = to_action_classification(risk)
            correlation_id = execution_context.get("correlation_id") or execution_context.get("request_id") or uuid.uuid4().hex
            execution_context["correlation_id"] = correlation_id

            gate = InlineGate(self.db)
            gate_result = await gate.check(
                ecosystem_id=agent.ecosystem_id,
                action_type=action_type,
                tool_name=effective_tool_name,
                agent_id=agent.id,
                conversation_id=execution_context.get("conversation_id"),
                tool_input={"correlation_id": correlation_id, "tool_call_id": correlation_id, "params": effective_params},
            )
            if gate_result.decision in (GateDecision.REJECT, GateDecision.CHALLENGE):
                raise PermissionError(f"Osprey {gate_result.decision.value}: {gate_result.reason}")

            # Emit requested event to outbox for policy audit visibility.
            self._emit_osprey_tool_event(
                agent=agent,
                tool_name=effective_tool_name,
                event_type="external.tool.call.requested",
                params=effective_params,
                correlation_id=correlation_id,
                risk_level=risk.risk_level,
                is_side_effecting=risk.is_side_effecting,
                action_type=action_type,
                stage="requested",
            )

            # Idempotency for side-effecting external tools (prevents replay amplification).
            if risk.is_side_effecting:
                idempotency_key = execution_context.get("idempotency_key") or self._build_idempotency_key(
                    agent_id=agent.id,
                    tool_name=effective_tool_name,
                    params=effective_params,
                )
                execution_context["idempotency_key"] = idempotency_key
                cached_result = self._get_idempotent_result(idempotency_key)
                if cached_result is not None:
                    return {
                        "success": True,
                        "tool": tool_name,
                        "result": cached_result,
                        "execution_time_ms": int((time.time() - start_time) * 1000),
                    }

            # Execute via MCP infrastructure (same path as internal agents),
            # with an in-process fallback for the collaboration tools that power
            # external agent-to-agent testing. This avoids depending on the
            # API->MCP transport hop when the external entrypoint itself is the
            # thing being verified.
            #
            # RLS binding: external-agent requests don't carry an X-Ecosystem-ID
            # header (the ecosystem is derived from the authenticated agent row
            # after auth), so the RLSMiddleware has already run with no tenant.
            # Re-bind the ContextVar here to the agent's ecosystem so every
            # ORM session opened downstream — including the in-process
            # collaboration fallback that runs the LangGraph executor and its
            # retrieval-metric INSERTs — sees the right `app.ecosystem_id`
            # session var and satisfies the RLS WITH CHECK policy.
            from modules.database_rls import rls_ecosystem_context

            agent_ecosystem_id = agent.ecosystem_id if agent else None

            async def _dispatch() -> Dict[str, Any]:
                if effective_tool_name in DIRECT_COLLABORATION_TOOL_NAMES:
                    return await self._execute_direct_collaboration_tool(
                        agent=agent,
                        server_id=server_id,
                        tool_name=effective_tool_name,
                        params=effective_params,
                        context=execution_context,
                    )
                return await self._execute_via_mcp(
                    agent=agent,
                    server_id=server_id,
                    tool_name=effective_tool_name,
                    params=effective_params,
                    context=execution_context,
                )

            if agent_ecosystem_id is not None:
                with rls_ecosystem_context(agent_ecosystem_id):
                    execution_result = await _dispatch()
            else:
                # No agent/ecosystem — tool has no tenant scope. Let the
                # policy's fail-closed default (empty string → NULL) hide
                # protected tables.
                execution_result = await _dispatch()
            result, execution_meta = self._split_execution_result(
                execution_result,
                server_id=server_id,
            )

            collaboration_failed = False
            collaboration_error: Optional[str] = None
            if effective_tool_name in DIRECT_COLLABORATION_TOOL_NAMES and isinstance(result, dict):
                collaboration_failed = not bool(result.get("success", True))
                collaboration_error = result.get("error") if collaboration_failed else None

            exec_success = not collaboration_failed
            exec_err = collaboration_error

            if risk.is_side_effecting and execution_context.get("idempotency_key") and exec_success:
                self._store_idempotent_result(execution_context["idempotency_key"], result)

            self._emit_osprey_tool_event(
                agent=agent,
                tool_name=effective_tool_name,
                event_type="external.tool.call.completed",
                params=effective_params,
                correlation_id=correlation_id,
                risk_level=risk.risk_level,
                is_side_effecting=risk.is_side_effecting,
                action_type=action_type,
                stage="completed",
            )

            # Log success / collaboration-level failure
            self._log_tool_execution(
                access=access,
                tool_name=effective_tool_name,
                params=effective_params,
                context=execution_context,
                success=exec_success,
                duration_ms=int((time.time() - start_time) * 1000),
                error_message=exec_err if collaboration_failed else None,
                server_id=execution_meta.get("server_id"),
                result_payload=result,
                action_point_cost=execution_meta.get("action_point_cost"),
                cost_exempt=bool(execution_meta.get("cost_exempt", False)),
            )

            response: Dict[str, Any] = {
                "success": exec_success,
                "tool": effective_tool_name,
                "result": result,
                "execution_time_ms": int((time.time() - start_time) * 1000),
            }
            # Surface any pay-gate events the dispatcher captured —
            # external agents don't get the SSE channel, so this is
            # their only window into the gate moment. Empty list →
            # None so Pydantic's optional field stays clean.
            _payment_gates = execution_meta.get("payment_gates")
            if _payment_gates:
                response["payment_gates"] = list(_payment_gates)
            if collaboration_failed:
                response["error"] = {
                    "code": "TOOL_NON_SUCCESS",
                    "message": exec_err or "tool returned non-success status",
                }
            return response

        except PaymentGateDenied as e:
            logger.info(
                "[ToolGateway] Payment-gate denied %s (status=%s, request_id=%s, "
                "amount=%s %s)",
                effective_tool_name,
                e.payment_status,
                e.payment_request_id,
                e.payment_amount_cents,
                e.payment_currency,
            )
            self._log_tool_execution(
                access=access,
                tool_name=effective_tool_name,
                params=effective_params,
                context=execution_context,
                success=False,
                duration_ms=int((time.time() - start_time) * 1000),
                error_message=str(e),
                server_id=server_id,
            )
            return {
                "success": False,
                "tool": effective_tool_name,
                "error": {
                    "code": "PAYMENT_REQUIRED",
                    "message": e.message,
                    "payment_status": e.payment_status or "",
                    "payment_request_id": e.payment_request_id or "",
                    "payment_amount_cents": (
                        str(e.payment_amount_cents)
                        if e.payment_amount_cents is not None
                        else ""
                    ),
                    "payment_currency": e.payment_currency or "",
                },
                "execution_time_ms": int((time.time() - start_time) * 1000),
                "payment_gates": list(e.payment_gates or []) or None,
            }

        except PermissionError as e:
            logger.warning(f"[ToolGateway] Permission denied for {effective_tool_name}: {e}")

            self._log_tool_execution(
                access=access,
                tool_name=effective_tool_name,
                params=effective_params,
                context=execution_context,
                success=False,
                duration_ms=int((time.time() - start_time) * 1000),
                error_message=str(e),
                server_id=server_id,
            )

            return {
                "success": False,
                "tool": effective_tool_name,
                "error": {
                    "code": "PERMISSION_DENIED",
                    "message": str(e),
                },
                "execution_time_ms": int((time.time() - start_time) * 1000),
            }

        except Exception as e:
            logger.exception(f"[ToolGateway] Tool execution failed: {effective_tool_name}")

            # Log failure
            self._log_tool_execution(
                access=access,
                tool_name=effective_tool_name,
                params=effective_params,
                context=execution_context,
                success=False,
                duration_ms=int((time.time() - start_time) * 1000),
                error_message=str(e),
                server_id=server_id,
            )

            return {
                "success": False,
                "tool": effective_tool_name,
                "error": {
                    "code": "EXECUTION_FAILED",
                    "message": str(e),
                },
                "execution_time_ms": int((time.time() - start_time) * 1000),
            }

    async def _execute_via_mcp(
        self,
        agent: Agent,
        server_id: int,
        tool_name: str,
        params: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """
        Execute a tool via the MCP infrastructure.

        This uses MCPClientManager.call_tool() - the same path that internal
        agents use - ensuring external agents get identical behavior.

        Args:
            agent: The agent making the request
            server_id: MCP server instance ID
            tool_name: Name of the tool
            params: Tool parameters
            context: Optional execution context

        Returns:
            Tool execution result
        """
        from modules.mcp.client_manager import get_mcp_client_manager

        client_manager = get_mcp_client_manager()

        # Extract context for MCP call
        conversation_id = context.get("conversation_id") if context else None
        arguments = dict(params or {})
        ecosystem_id = arguments.pop("ecosystem_id", None) or agent.ecosystem_id

        logger.info(
            f"[ToolGateway] Executing MCP tool: server_id={server_id}, "
            f"tool={tool_name}, agent={agent.slug}, ecosystem={ecosystem_id}"
        )

        # Call through MCP infrastructure (same as internal agents)
        result = await client_manager.call_tool(
            server_id=server_id,
            tool_name=tool_name,
            arguments=arguments,
            ecosystem_id=ecosystem_id,
            agent_id=agent.id,
            conversation_id=conversation_id,
            user_initiated=False,  # External agent calls are not user-initiated
        )

        # Handle MCP result format
        if isinstance(result, dict):
            # Pay-gate events the dispatcher attached at SECTION 1A
            # (modules/mcp/client_manager.py). Surface them on the
            # gateway return so external agents see what was charged
            # / what's pending in their JSON response — the SSE
            # streaming channel doesn't reach them.
            _payment_gate_events = result.get("_payment_gate_events") or []
            if result.get("success") is False:
                error_msg = result.get("error", "Unknown MCP error")
                # Pay-gate denial: re-raise with structured detail so
                # the route handler can surface payment context on
                # the response error dict.
                if result.get("payment_status") and not result.get("approval_status"):
                    raise PaymentGateDenied(
                        message=error_msg,
                        payment_status=result.get("payment_status"),
                        payment_request_id=result.get("payment_request_id"),
                        payment_amount_cents=result.get("payment_amount_cents"),
                        payment_currency=result.get("payment_currency"),
                        payment_gates=_payment_gate_events,
                    )
                raise RuntimeError(f"MCP tool execution failed: {error_msg}")
            return {
                "payload": result.get("result", result),
                "__lf_meta__": {
                    "server_id": server_id,
                    "action_point_cost": result.get("action_point_cost"),
                    "cost_exempt": bool(result.get("cost_exempt", False)),
                    "payment_gates": _payment_gate_events or None,
                },
            }

        return result

    async def _execute_direct_collaboration_tool(
        self,
        agent: Agent,
        server_id: int,
        tool_name: str,
        params: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Execute collaboration tools directly inside the API process."""
        from modules.mcp_servers.collaboration.server import CollaborationServer

        collaboration_server = CollaborationServer()
        tool_method_map = {
            "send_message_to_agent": collaboration_server._send_message_to_agent,
            "invoke_agent": collaboration_server._invoke_agent,
            "voice_chat_with_agent": collaboration_server._voice_chat_with_agent,
        }
        tool_method = tool_method_map.get(tool_name)
        if tool_method is None:
            raise ValueError(f"Direct collaboration fallback not available for tool '{tool_name}'")

        arguments = dict(params or {})

        # Backwards-compat aliases from legacy external payloads.
        if tool_name in {"send_message_to_agent", "invoke_agent"}:
            if "target_agent_id" not in arguments and "agent_id" in arguments:
                arguments["target_agent_id"] = arguments.pop("agent_id")
            if "target_agent_slug" not in arguments and "agent_slug" in arguments:
                arguments["target_agent_slug"] = arguments.pop("agent_slug")

        # Reserved execution context fields are injected explicitly below.
        arguments.pop("ecosystem_id", None)
        arguments.pop("agent_id", None)

        # Drop unsupported arguments instead of surfacing TypeError to callers.
        allowed_keys = set(inspect.signature(tool_method).parameters.keys())
        filtered_arguments = {key: value for key, value in arguments.items() if key in allowed_keys}

        tool_result = await tool_method(
            **filtered_arguments,
            ecosystem_id=agent.ecosystem_id,
            agent_id=agent.id,
        )

        inner_ok = _collaboration_inner_succeeded(tool_result)
        err_text: Optional[str] = None
        if isinstance(tool_result, dict) and not inner_ok:
            err_text = str(tool_result.get("error") or tool_result.get("message") or "tool returned non-success status")

        return {
            "payload": {
                "success": inner_ok,
                "error": err_text,
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(tool_result, indent=2),
                    }
                ],
                "structured_content": None,
            },
            "__lf_meta__": {
                "server_id": server_id,
                "action_point_cost": None,
                "cost_exempt": False,
            },
        }

    def _split_execution_result(
        self,
        execution_result: Any,
        *,
        server_id: Optional[int],
    ) -> Tuple[Any, Dict[str, Any]]:
        """Normalize execution payload and side-channel metadata for logging."""
        if isinstance(execution_result, dict) and "__lf_meta__" in execution_result:
            meta = execution_result.get("__lf_meta__") or {}
            return execution_result.get("payload"), {
                "server_id": meta.get("server_id") or server_id,
                "action_point_cost": meta.get("action_point_cost"),
                "cost_exempt": bool(meta.get("cost_exempt", False)),
                "payment_gates": meta.get("payment_gates"),
            }

        return execution_result, {
            "server_id": server_id,
            "action_point_cost": None,
            "cost_exempt": False,
            "payment_gates": None,
        }

    def _log_tool_execution(
        self,
        access: ExternalAgentAccess,
        tool_name: str,
        params: Dict[str, Any],
        context: Optional[Dict[str, Any]],
        success: bool,
        duration_ms: int,
        error_message: Optional[str] = None,
        server_id: Optional[int] = None,
        result_payload: Optional[Any] = None,
        action_point_cost: Optional[int] = None,
        cost_exempt: bool = False,
    ) -> None:
        """Log tool execution for auditing."""
        try:
            # Sanitize params (remove sensitive data)
            safe_params = {k: v for k, v in params.items() if k not in ["api_key", "token", "password"]}

            log_entry = ExternalAgentAuditLog(
                provider_type="tool_gateway",
                provider_name="laborforge",
                agent_id=str(access.agent_id),
                ecosystem_id=access.agent.ecosystem_id if access.agent else None,
                action=f"tool:{tool_name}",
                conversation_id=context.get("conversation_id") if context else None,
                duration_ms=duration_ms,
                success=success,
                error_message=error_message,
                details={
                    "tool": tool_name,
                    "params": safe_params,
                    "context": context,
                },
            )
            self.db.add(log_entry)

            if server_id:
                sanitized_result: Optional[Any]
                if result_payload is None:
                    sanitized_result = None
                elif isinstance(result_payload, (dict, list, str, int, float, bool)):
                    sanitized_result = result_payload
                else:
                    sanitized_result = {"value": str(result_payload)}

                # Correlation spine: stamp the request's trace_id so external
                # tool calls join to the rest of the turn by id, same as the
                # internal LangGraph path (_log_tool_call). The trace_id is set
                # on the contextvar by middleware for this API request.
                try:
                    from modules.log_handlers.tracing import get_current_trace_id
                    _trace_id = get_current_trace_id()
                except Exception:
                    _trace_id = None
                self.db.add(
                    MCPToolCallLog(
                        agent_id=access.agent_id,
                        ecosystem_id=access.agent.ecosystem_id if access.agent else None,
                        mcp_instance_id=server_id,
                        conversation_id=context.get("conversation_id") if context else None,
                        tool_name=tool_name,
                        arguments=safe_params,
                        result=sanitized_result,
                        success=success,
                        error_message=error_message,
                        duration_ms=duration_ms,
                        action_point_cost=action_point_cost,
                        cost_exempt=cost_exempt,
                        trace_id=_trace_id,
                    )
                )
            self.db.commit()
        except Exception as e:
            logger.warning(f"[ToolGateway] Failed to log tool execution: {e}")

    def _log_auth_event(
        self,
        action: str,
        success: bool,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        error_message: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Log authentication events for security auditing.

        Actions include:
        - auth:success - Successful authentication
        - auth:failed - Failed authentication attempt
        - auth:lockout - Account locked due to failed attempts
        - token:regenerate - Token was regenerated
        - token:revoke - Token was revoked
        """
        try:
            log_entry = ExternalAgentAuditLog(
                provider_type="tool_gateway",
                provider_name="laborforge",
                # Use "unknown" for failed attempts where we don't know the agent
                agent_id=str(agent_id) if agent_id else "unknown",
                ecosystem_id=ecosystem_id,
                action=action,
                success=success,
                error_message=error_message,
                details=details or {},
            )
            self.db.add(log_entry)
            self.db.commit()
        except Exception as e:
            logger.warning(f"[ToolGateway] Failed to log auth event: {e}")

    # Tools that are "always on" — visible to every authenticated agent
    # regardless of allowed_mcp_servers / allowed_tool_categories /
    # tool_policy. The internal LangGraph path always injects these
    # (see graph_factory.py:DISCOVERY_TOOLS at the
    # ``search_discovery_enabled`` block); the external-agent gateway
    # mirrors that behaviour so external agents can also use the same
    # tool-discovery primitives — searching for a tool you don't have
    # is not the kind of operation that should require already having
    # admin scope. If an always-on tool isn't in the registry the
    # injection is a no-op (we don't fabricate rows).
    ALWAYS_ON_TOOL_NAMES = frozenset(
        {
            "list_available_tools",
            "search_available_tools",
            "consult_toolbox",
            "list_available_workflows",
        }
    )

    def get_available_tools(self, access: ExternalAgentAccess) -> List[Dict[str, Any]]:
        """Get list of MCP tools available to this external agent.

        Backwards-compatible wrapper around
        :meth:`get_available_tools_and_exclusions`. Returns just the
        visible-tool list. New consumers should prefer the exclusion-aware
        variant so they can distinguish "tool doesn't exist" from "tool
        exists but isn't in this agent's scope".
        """
        tools, _ = self.get_available_tools_and_exclusions(access)
        return tools

    def get_available_tools_and_exclusions(
        self, access: ExternalAgentAccess
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Get visible MCP tools AND categorized exclusions for this agent.

        The exclusions list explains every tool that exists in the registry
        but was filtered out, with a structured `reason` field so consumers
        (smoke tests, admin UIs, agent-side clients) can distinguish:

          - "interaction_mode_unsupported" — agent's interaction_mode doesn't
            allow direct tool calls
          - "missing_capability"           — agent lacks MCP_TOOLS capability
          - "no_allowed_servers"           — agent has empty allowed_mcp_servers
          - "server_not_allowed"           — tool's server isn't in
                                              allowed_mcp_servers
          - "category_not_allowed"         — tool's inferred category isn't
                                              in allowed_tool_categories
          - "policy_denied"                — tool_policy explicitly denies it

        This means a consumer that asks "why don't I see tool X?" gets a
        structured answer instead of guessing. Smoke tests can soft-skip on
        scope_drift exclusions while hard-failing on registry-missing tools.

        Filtering rules unchanged from get_available_tools() — this is a
        pure refactor that ALSO returns the exclusion list.

        Returns:
            (visible_tools, exclusions) — both are lists of dicts.
            Each exclusion dict has keys:
                tool_name, server_name, reason, detail
        """

        from modules.mcp.tool_discovery import get_tool_discovery_service
        from modules.models import MCPServerInstance

        agent = access.agent
        if not agent:
            return [], []

        # Coarse-grained exclusions that apply to the agent as a whole
        # rather than per-tool. When any of these fire, every tool is
        # excluded with the same reason; we collect them once below.
        exclusions: List[Dict[str, Any]] = []

        interaction_mode = access.interaction_mode or InteractionMode.HTTP_SERVICE.value

        if interaction_mode not in [InteractionMode.MCP_DIRECT.value, InteractionMode.HYBRID.value]:
            logger.debug(
                f"[ToolGateway] Agent {agent.slug} mode {interaction_mode} "
                f"doesn't support direct MCP tools"
            )
            # Whole-agent exclusion: every tool is filtered for the same
            # reason. Surface it as a single sentinel entry rather than
            # enumerating thousands of tools.
            exclusions.append({
                "tool_name": "*",
                "server_name": "*",
                "reason": "interaction_mode_unsupported",
                "detail": (
                    f"Agent interaction_mode={interaction_mode!r} doesn't allow "
                    "direct MCP tool calls (must be 'mcp_direct' or 'hybrid')."
                ),
            })
            return [], exclusions

        if not access.has_capability(AgentCapability.MCP_TOOLS.value):
            logger.debug(
                f"[ToolGateway] Agent {agent.slug} doesn't have MCP_TOOLS capability"
            )
            exclusions.append({
                "tool_name": "*",
                "server_name": "*",
                "reason": "missing_capability",
                "detail": (
                    f"Agent's declared_capabilities does not include "
                    f"{AgentCapability.MCP_TOOLS.value!r}; no MCP tools are exposed."
                ),
            })
            return [], exclusions

        discovery = get_tool_discovery_service()
        all_tools = discovery.get_tools_for_agent(agent.id, ecosystem_id=agent.ecosystem_id)

        categories = access.allowed_tool_categories or []
        allowed_servers = access.allowed_mcp_servers or []
        if not allowed_servers:
            logger.info("[ToolGateway] Agent %s has no allowed MCP servers", agent.slug)
            exclusions.append({
                "tool_name": "*",
                "server_name": "*",
                "reason": "no_allowed_servers",
                "detail": (
                    "Agent's allowed_mcp_servers is empty; without explicit "
                    "server access no tools can be exposed."
                ),
            })
            return [], exclusions
        filtered_tools = []

        # Build server metadata cache for category inference and access checking
        server_meta: Dict[int, Dict[str, str]] = {}
        for tool in all_tools:
            server_id = tool.get("server_id")
            if server_id and server_id not in server_meta:
                server = self.db.query(MCPServerInstance).filter(
                    MCPServerInstance.id == server_id
                ).first()
                server_meta[server_id] = {
                    "instance_name": server.instance_name if server else "",
                    "definition_name": (
                        server.definition.name
                        if server and server.definition
                        else ""
                    ),
                    "ecosystem_id": server.ecosystem_id if server else None,
                }

        for tool in all_tools:
            tool_name = tool.get("name", "")
            server_id = tool.get("server_id")
            server_name = server_meta.get(server_id, {}).get("instance_name", "")
            server_definition_name = server_meta.get(server_id, {}).get("definition_name", "")
            capabilities = tool.get("capabilities", [])

            # Always-on injection: the discovery primitives
            # (search_available_tools / consult_toolbox / list_available_tools /
            # list_available_workflows) bypass server / category / policy
            # filters so any agent can find tools regardless of scope. This
            # mirrors the internal LangGraph behaviour at
            # graph_factory.py:DISCOVERY_TOOLS — searching for a tool you
            # don't have shouldn't itself require admin scope.
            is_always_on = tool_name in self.ALWAYS_ON_TOOL_NAMES

            # Per-tool exclusion checks. Each check writes a structured
            # exclusion entry instead of silently `continue`-ing — so a
            # consumer asking "why don't I see this tool?" gets a clear
            # answer.
            if not is_always_on and not _is_server_allowed(
                allowed_servers, server_name, server_definition_name
            ):
                exclusions.append({
                    "tool_name": tool_name,
                    "server_name": server_definition_name or server_name,
                    "reason": "server_not_allowed",
                    "detail": (
                        f"Tool's MCP server {server_definition_name or server_name!r} is "
                        f"not in the agent's allowed_mcp_servers list."
                    ),
                })
                continue

            category = _infer_tool_category(
                tool_name,
                server_definition_name or server_name,
                capabilities,
                tool.get("annotations"),
            )

            if not is_always_on and category not in categories:
                exclusions.append({
                    "tool_name": tool_name,
                    "server_name": server_definition_name or server_name,
                    "reason": "category_not_allowed",
                    "detail": (
                        f"Tool's inferred category {category!r} is not in the "
                        f"agent's allowed_tool_categories: {sorted(categories)!r}."
                    ),
                })
                continue

            tool_allowed, policy_reason = _tool_allowed_by_policy(tool_name, access.tool_policy)
            if not is_always_on and not tool_allowed:
                exclusions.append({
                    "tool_name": tool_name,
                    "server_name": server_definition_name or server_name,
                    "reason": "policy_denied",
                    "detail": (
                        f"Tool excluded by tool_policy: {policy_reason or 'denylist match'}."
                    ),
                })
                continue

            filtered_tools.append({
                "name": tool_name,
                "category": category,
                "description": tool.get("description", ""),
                "input_schema": tool.get("input_schema", {}),
                "server_id": server_id,
                "server_name": server_name,
                "server_definition_name": server_definition_name,
                "server_ecosystem_id": (
                    server_meta.get(server_id, {}).get("ecosystem_id")
                    if server_id in server_meta
                    else None
                ),
                "capabilities": capabilities,
            })

        # Deduplicate by tool name for stable payload size and deterministic UX.
        if filtered_tools:
            def _allowed_rank(item: Dict[str, Any]) -> int:
                if "*" in allowed_servers:
                    return 0
                aliases = _server_aliases(
                    item.get("server_name"),
                    item.get("server_definition_name"),
                )
                for idx, allowed_name in enumerate(allowed_servers):
                    if _normalize_server_alias(allowed_name) in aliases:
                        return idx
                return 9999

            def _tool_rank(item: Dict[str, Any]) -> Tuple[int, int, str, str, int]:
                ecosystem_rank = 0 if item.get("server_ecosystem_id") == agent.ecosystem_id else 1
                return (
                    _allowed_rank(item),
                    ecosystem_rank,
                    item.get("server_definition_name") or "",
                    item.get("server_name") or "",
                    int(item.get("server_id") or 0),
                )

            deduped: Dict[str, Dict[str, Any]] = {}
            for item in filtered_tools:
                name = item.get("name", "")
                existing = deduped.get(name)
                if not existing or _tool_rank(item) < _tool_rank(existing):
                    deduped[name] = item
            filtered_tools = list(deduped.values())

        logger.info(
            f"[ToolGateway] Agent {agent.slug} has access to {len(filtered_tools)} tools "
            f"(mode={interaction_mode}, categories={categories}, servers={allowed_servers})"
        )

        for item in filtered_tools:
            item.pop("server_ecosystem_id", None)

        return filtered_tools, exclusions

    def _build_idempotency_key(self, *, agent_id: int, tool_name: str, params: Dict[str, Any]) -> str:
        payload = f"{agent_id}:{tool_name}:{repr(sorted((params or {}).items()))}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _get_idempotent_result(self, idempotency_key: str) -> Optional[Any]:
        try:
            from modules.cache_manager import cache_manager
            cache_key = f"external_tool_idem:{idempotency_key}"
            return cache_manager.get_json(cache_key)
        except Exception as e:  # pylint: disable=broad-except
            logger.debug("[ToolGateway] Failed to read idempotency cache: %s", e)
            return None

    def _store_idempotent_result(self, idempotency_key: str, result: Any) -> None:
        try:
            from modules.cache_manager import cache_manager
            cache_key = f"external_tool_idem:{idempotency_key}"
            cache_manager.set_json(cache_key, result, ttl=EXTERNAL_IDEMPOTENCY_TTL_SECONDS)
        except Exception as e:  # pylint: disable=broad-except
            logger.debug("[ToolGateway] Failed to write idempotency cache: %s", e)

    def _emit_osprey_tool_event(
        self,
        *,
        agent: Agent,
        tool_name: str,
        event_type: str,
        params: Dict[str, Any],
        correlation_id: str,
        risk_level: str,
        is_side_effecting: bool,
        action_type: str,
        stage: str,
    ) -> None:
        try:
            from modules.integrations.osprey.event_mapper import map_tool_event
            from modules.integrations.osprey.outbox_service import OutboxService

            payload = {
                "tool_name": tool_name,
                "stage": stage,
                "action_type": action_type,
                "risk_level": risk_level,
                "is_side_effecting": is_side_effecting,
                "params": {k: v for k, v in (params or {}).items() if k not in {"api_key", "token", "password"}},
            }
            event = map_tool_event(
                event_type=event_type,
                ecosystem_id=agent.ecosystem_id,
                agent_id=agent.id,
                tool_name=tool_name,
                risk_level=risk_level,
                is_side_effecting=is_side_effecting,
                payload=payload,
                correlation_id=correlation_id,
            )
            outbox = OutboxService(self.db)
            outbox.enqueue(event)
            self.db.commit()
        except Exception as e:  # pylint: disable=broad-except
            logger.debug("[ToolGateway] Failed to emit Osprey event: %s", e)


def generate_access_token() -> Tuple[str, str]:
    """
    Generate a secure access token for an external agent.

    Returns:
        Tuple of (raw_token, token_hash)
        - raw_token: Send to the agent once, never stored
        - token_hash: Store in database
    """
    raw_token = f"{ACCESS_TOKEN_PREFIX}{secrets.token_urlsafe(TOKEN_BYTES)}"
    token_hash = hash_access_token(raw_token)
    return raw_token, token_hash


def create_external_access(
    db: Session,
    agent_id: int,
    categories: List[str],
    callback_base_url: Optional[str] = None,
    requests_per_minute: int = 60,
    requests_per_hour: int = 1000,
    # New fields for interaction mode and capabilities
    interaction_mode: str = "http_service",
    declared_capabilities: Optional[List[str]] = None,
    elevated_capabilities: Optional[List[str]] = None,
    allowed_mcp_servers: Optional[List[str]] = None,
    tool_calls_per_minute: int = 120,
    tool_policy: Optional[Dict[str, Any]] = None,
) -> Tuple[ExternalAgentAccess, str]:
    """
    Create an ExternalAgentAccess record for an agent.

    Args:
        db: Database session
        agent_id: ID of the agent to create access for
        categories: List of tool categories to allow (read, write, agent, workflow, admin)
        callback_base_url: Base URL for LaborForge API callbacks
        requests_per_minute: Rate limit per minute
        requests_per_hour: Rate limit per hour
        interaction_mode: How agent interacts (mcp_direct, http_service, task_queue, hybrid)
        declared_capabilities: Capabilities the agent declares
        elevated_capabilities: Capabilities requiring elevated approval
        allowed_mcp_servers: MCP servers the agent can access
        tool_calls_per_minute: Rate limit for MCP tool calls
        tool_policy: Optional explicit tool allow/deny policy

    Returns:
        Tuple of (ExternalAgentAccess record, raw_token)
        The raw_token should be sent to the agent ONCE and never stored.
    """
    # Check if access already exists
    existing = db.query(ExternalAgentAccess).filter(
        ExternalAgentAccess.agent_id == agent_id
    ).first()

    if existing:
        # Update existing (don't regenerate token)
        existing.allowed_tool_categories = categories
        if callback_base_url:
            existing.callback_base_url = callback_base_url
        existing.requests_per_minute = requests_per_minute
        existing.requests_per_hour = requests_per_hour
        # Update new fields
        existing.interaction_mode = interaction_mode
        existing.declared_capabilities = declared_capabilities or []
        existing.elevated_capabilities = elevated_capabilities or []
        existing.allowed_mcp_servers = allowed_mcp_servers or []
        existing.tool_calls_per_minute = tool_calls_per_minute
        existing.tool_policy = tool_policy or {}
        db.commit()
        # Return empty token since we didn't regenerate
        return existing, ""

    # Create new with hashed token
    raw_token, token_hash = generate_access_token()
    access = ExternalAgentAccess(
        agent_id=agent_id,
        access_token=token_hash,  # Store hash, not plaintext
        callback_base_url=callback_base_url,
        allowed_tool_categories=categories,
        requests_per_minute=requests_per_minute,
        requests_per_hour=requests_per_hour,
        # New fields
        interaction_mode=interaction_mode,
        declared_capabilities=declared_capabilities or [],
        elevated_capabilities=elevated_capabilities or [],
        allowed_mcp_servers=allowed_mcp_servers or [],
        tool_policy=tool_policy or {},
        tool_calls_per_minute=tool_calls_per_minute,
        enabled=True,
    )
    db.add(access)
    db.commit()
    db.refresh(access)

    return access, raw_token
