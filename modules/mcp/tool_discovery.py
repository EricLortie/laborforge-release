"""
MCP Tool Discovery Service

Discovers tools from MCP servers, stores them in the database,
and keeps them synchronized with the latest server state.

Features:
- Automatic tool discovery from MCP servers
- Database persistence with deduplication
- Metadata extraction (name, description, schemas)
- Tool versioning and change tracking
- Batch synchronization for efficiency
"""

import logging
import os
import threading
from typing import List, Dict, Any, Optional, Set
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from sqlalchemy.orm import Session, joinedload as sqlalchemy_orm_joinedload
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert

from modules.models import (
    MCPServerInstance,
    MCPDiscoveredTool,
    MCPServerDefinition,
)
from modules.database import SessionLocal
from modules.mcp.client_manager import get_mcp_client_manager
from modules.mcp.client_manager import log_mcp_error
from modules.mcp.capability_inference import CapabilityInferrer
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.mcp.constants import HEALTHY_STATUSES, MCPServerStatus, MCPTimeouts
from modules.mcp.instance_status import demote_unreachable_instance
from modules.mcp.tenancy import select_effective_runtime_instances

logger = logging.getLogger(__name__)


# =============================================================================
# Status Transition Logging
# =============================================================================
# Consistent logging for MCP server status changes to aid debugging.

def _log_status_transition(
    server_id: int,
    server_name: str,
    old_status: str,
    new_status: str,
    reason: str,
) -> None:
    """
    Log an MCP server status transition.

    Logs at INFO level for normal transitions, WARNING for transitions to error.
    """
    if old_status == new_status:
        return  # No transition

    if new_status == MCPServerStatus.ERROR.value:
        logger.warning(
            "[MCP_STATUS] Server %d (%s): %s -> %s (reason: %s)",
            server_id, server_name, old_status, new_status, reason
        )
    else:
        logger.info(
            "[MCP_STATUS] Server %d (%s): %s -> %s (reason: %s)",
            server_id, server_name, old_status, new_status, reason
        )


# =============================================================================
# In-Process Discovery Deduplication
# =============================================================================
# Fallback for when Redis is unavailable. Prevents concurrent discovery
# tasks for the same server within a single process.
_discovery_in_progress_lock = threading.Lock()
_discovery_in_progress: Set[int] = set()  # Set of server_ids currently being discovered


# =============================================================================
# Discovery-failure DegradationState upsert
# =============================================================================
# When discovery hard-fails (server unreachable, all retries exhausted, or
# server returns 0 tools and had no prior catalog), we write a
# DegradationState row scoped to the instance so:
#
#   * The autonomous recovery system (Admin Agent, ThresholdMonitorService)
#     sees a queryable signal independent of MCPServerInstance.status,
#     which is overloaded across discovery / circuit-breaker / manual
#     disable cases.
#   * The /status integrity badge surfaces "discovery failed" as a hard
#     fail (`mcp.discovery.failed`) instead of getting buried in a WARN
#     under `mcp.instances.status`.
#   * When the next discovery succeeds, we close the loop by marking the
#     state recovered — without this, a transient first-boot failure
#     would leave the row degraded forever.
#
# We deliberately only touch states whose `triggered_by` is
# `tool_discovery`. The circuit breaker writes its own
# `triggered_by='circuit_breaker'` rows for tool-call failures; we must
# not stomp those, or a tool-call circuit-open would silently recover
# the next time discovery happens to succeed.


def _upsert_tool_discovery_degradation(
    session,
    instance_id: int,
    error_msg: str,
) -> None:
    """Mark this MCP instance as DEGRADED due to tool-discovery failure.

    Idempotent: re-firing on an already-degraded instance refreshes the
    reason and updated_at but does not duplicate audit events. Caller
    owns the commit.
    """
    try:
        from modules.services.degradation_thresholds import (
            DegradationScope, DegradationStatus, RecoveryMode,
        )
        from modules.models import DegradationState, DegradationEvent
    except Exception:  # pragma: no cover — import-time safety net
        logger.debug("[TOOL_DISCOVERY] degradation modules unavailable; skipping state write")
        return

    try:
        now = datetime.now(timezone.utc)
        state = session.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
            DegradationState.entity_id == instance_id,
        ).first()

        truncated_reason = (error_msg or "tool discovery failed")[:500]
        previous_status = state.status if state else None

        if state is None:
            state = DegradationState(
                scope=DegradationScope.MCP_INSTANCE.value,
                entity_id=instance_id,
                status=DegradationStatus.DEGRADED.value,
                reason=truncated_reason,
                triggered_by="tool_discovery",
                threshold_key="mcp_instance.tool_discovery_failures",
                recovery_mode=RecoveryMode.AUTO.value,
                degraded_at=now,
                created_at=now,
            )
            session.add(state)
        else:
            # Only escalate if we own the row (triggered_by=tool_discovery).
            # Refusing to overwrite circuit-breaker rows preserves their
            # disabled-state semantics.
            owner = (state.triggered_by or "").strip().lower()
            if owner and owner != "tool_discovery":
                return
            state.reason = truncated_reason
            state.triggered_by = "tool_discovery"
            state.updated_at = now
            if state.status == DegradationStatus.HEALTHY.value:
                state.status = DegradationStatus.DEGRADED.value
                state.degraded_at = now

        # Audit event on transitions only.
        if previous_status != state.status:
            session.add(
                DegradationEvent(
                    scope=DegradationScope.MCP_INSTANCE.value,
                    entity_id=instance_id,
                    previous_status=previous_status,
                    new_status=state.status,
                    event_type="degradation",
                    reason=truncated_reason,
                    triggered_by="tool_discovery",
                    created_at=now,
                )
            )
    except Exception as exc:  # pragma: no cover — never break discovery
        logger.warning(
            "[TOOL_DISCOVERY] Failed to upsert DegradationState for instance %d: %s",
            instance_id, exc,
        )


def _recover_tool_discovery_degradation(session, instance_id: int) -> None:
    """Recover an instance's tool-discovery DegradationState on success.

    Only touches rows we own (triggered_by=tool_discovery). Caller owns commit.
    """
    try:
        from modules.services.degradation_thresholds import (
            DegradationScope, DegradationStatus,
        )
        from modules.models import DegradationState, DegradationEvent
    except Exception:  # pragma: no cover
        return

    try:
        state = session.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
            DegradationState.entity_id == instance_id,
        ).first()
        if not state:
            return
        if state.status == DegradationStatus.HEALTHY.value:
            return
        if (state.triggered_by or "").strip().lower() != "tool_discovery":
            # Don't recover circuit-breaker degradations from a discovery
            # success — those have separate clearance logic.
            return

        now = datetime.now(timezone.utc)
        previous_status = state.status
        state.status = DegradationStatus.HEALTHY.value
        state.reason = "tool discovery succeeded"
        state.recovered_at = now
        state.updated_at = now

        session.add(
            DegradationEvent(
                scope=DegradationScope.MCP_INSTANCE.value,
                entity_id=instance_id,
                previous_status=previous_status,
                new_status=DegradationStatus.HEALTHY.value,
                event_type="recovery",
                reason="tool discovery succeeded",
                triggered_by="tool_discovery",
                created_at=now,
            )
        )
    except Exception as exc:  # pragma: no cover
        logger.warning(
            "[TOOL_DISCOVERY] Failed to recover DegradationState for instance %d: %s",
            instance_id, exc,
        )


def _acquire_discovery_lock(server_id: int) -> bool:
    """
    Attempt to acquire an in-process lock for tool discovery.

    Returns True if lock acquired, False if discovery is already in progress.
    """
    with _discovery_in_progress_lock:
        if server_id in _discovery_in_progress:
            return False
        _discovery_in_progress.add(server_id)
        return True


def _release_discovery_lock(server_id: int) -> None:
    """Release the in-process discovery lock for a server."""
    with _discovery_in_progress_lock:
        _discovery_in_progress.discard(server_id)


# Cross-process layer for the same dedup. discover_and_sync_tools is called
# from several containers at once during startup convergence — the beat
# sweep in the worker, the API startup hook, the readiness service, manual
# sync endpoints, and the mcp_management server. Overlapping syncs of the
# SAME server interleave their status writes out of order (e.g. a stale
# zero-tools failure committing status=error AFTER a concurrent success
# committed healthy), hiding the server's catalog until the next sweep.
#
# TTL is a crash backstop, generous relative to a worst-case single-server
# sync (connect 30s + tools/list 15s + retries + DB write).
_SERVER_DISCOVERY_LOCK_TTL_SECONDS = 180


def _server_discovery_lock_key(server_id: int) -> str:
    return f"mcp:tool_discovery:server_lock:{server_id}"


def _acquire_cross_process_discovery_lock(server_id: int) -> tuple[bool, Optional[str]]:
    """Best-effort Redis SET NX EX guard around one server's discovery sync.

    Returns ``(acquired, token)``. Fail-open: returns ``(True, None)`` when
    Redis is unavailable or errors, so discovery keeps working on
    Redis-less stacks — the in-process lock still dedups within a process.
    """
    try:
        from modules.tools.tool_cache import ToolCache

        client = ToolCache.get_redis_client()
        if client is None:
            return True, None
        token = uuid4().hex
        acquired = client.set(
            _server_discovery_lock_key(server_id),
            token,
            nx=True,
            ex=_SERVER_DISCOVERY_LOCK_TTL_SECONDS,
        )
        if acquired:
            return True, token
        return False, None
    except Exception:
        return True, None


def _release_cross_process_discovery_lock(server_id: int, token: Optional[str]) -> None:
    """Release the Redis discovery lock, but only if we still hold it.

    Token-checked so a holder whose TTL expired can't stomp the lock a
    later holder acquired (worst case there is just a re-allowed overlap,
    i.e. the pre-lock status quo).
    """
    if not token:
        return
    try:
        from modules.tools.tool_cache import ToolCache

        client = ToolCache.get_redis_client()
        if client is None:
            return
        key = _server_discovery_lock_key(server_id)
        current = client.get(key)
        if current is None:
            return
        if isinstance(current, bytes):
            current = current.decode("utf-8", errors="replace")
        if current == token:
            client.delete(key)
    except Exception:
        pass


def _skipped_sync_result(reason: str) -> Dict[str, Any]:
    """Benign result for a sync that was skipped because another sync of the
    same server is already in flight. ``success=True`` so callers don't log
    it as a failure or mark the server degraded; ``skipped=True`` lets them
    count it separately. last_tool_sync is NOT updated, so stalest-first
    sweep ordering naturally retries the server next pass."""
    return {
        "success": True,
        "skipped": True,
        "reason": reason,
        "tools_discovered": 0,
        "tools_added": 0,
        "tools_updated": 0,
        "tools_removed": 0,
    }


def _recent_successful_sync_skip_reason(server_id: int) -> Optional[str]:
    """Return a skip-reason string when this server was successfully synced
    within the resync floor (``MCPTimeouts.TOOL_RESYNC_MIN_INTERVAL``), else
    ``None``.

    This is the throttle that makes ``force_refresh=False`` mean what its
    docstring always claimed ("only refresh if stale"). It collapses the many
    uncoordinated discovery callers (per-worker background sync, the 15-min
    beat sweep, the startup sweep, lazy per-agent discovery) onto at most one
    full ``initialize``+``list_tools`` per server per window instead of a full
    254-tool enumeration on every pass.

    Guards:
      * floor <= 0 disables it entirely.
      * ``last_tool_sync`` is only written on a SUCCESSFUL sync, so a NULL
        value (never synced) always proceeds.
      * Non-healthy servers (error/disabled/etc.) always proceed — they may be
        recovering and must not be starved of a retry. (A non-healthy server
        normally has a stale/NULL last_tool_sync anyway; this is belt-and-suspenders.)
      * Fail-open: any error returns ``None`` (proceed with the sync).
    """
    floor = MCPTimeouts.TOOL_RESYNC_MIN_INTERVAL
    if floor <= 0:
        return None
    try:
        session = SessionLocal()
        try:
            row = (
                session.query(
                    MCPServerInstance.last_tool_sync,
                    MCPServerInstance.status,
                )
                .filter(MCPServerInstance.id == server_id)
                .first()
            )
        finally:
            session.close()

        if not row:
            return None
        last_sync, status = row[0], row[1]
        if last_sync is None:
            return None
        if (status or "").strip().lower() not in HEALTHY_STATUSES:
            return None
        if last_sync.tzinfo is None:
            last_sync = last_sync.replace(tzinfo=timezone.utc)
        age_s = (datetime.now(timezone.utc) - last_sync).total_seconds()
        if 0 <= age_s < floor:
            return f"synced {int(age_s)}s ago (resync floor {int(floor)}s)"
        return None
    except Exception:
        return None


def _is_production_environment() -> bool:
    return (os.getenv("ENVIRONMENT", "development") or "").strip().lower() == "production"


def _allow_discovery_fail_open() -> bool:
    return (os.getenv("MCP_DISCOVERY_FAIL_OPEN", "false") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _is_strict_schema_validation() -> bool:
    """
    Check if strict schema validation is enabled.

    When enabled (default), tools with invalid schemas are NOT surfaced to agents.
    This prevents agents from calling tools that will fail at execution time.

    Set MCP_SCHEMA_VALIDATION_STRICT=false to allow tools with invalid schemas
    (some older MCP servers have quirky schemas that technically fail validation
    but still work).

    Returns:
        True if strict validation is enabled (default), False otherwise.
    """
    val = (os.getenv("MCP_SCHEMA_VALIDATION_STRICT", "true") or "").strip().lower()
    # Default is strict (true), only disable on explicit false
    return val not in {"0", "false", "no", "off"}


# =============================================================================
# MCP Server Configuration Check
# =============================================================================

def is_server_configured(
    server_definition: "MCPServerDefinition",
    ecosystem_id: Optional[int],
    db: "Session",
    instance: Optional["MCPServerInstance"] = None,
) -> bool:
    """
    Check if an MCP server has all required secrets configured for an ecosystem.

    This prevents tools from being surfaced to agents when the underlying
    MCP server cannot function due to missing credentials.

    Looks for each required secret across five locations, in order:
      1. Provider credentials (for *_API_KEY / *_KEY secrets)
      2. Tool-specific credential lookup
      3. Provider custom_config (for *_PROJECT_ID, *_DOMAIN, etc.)
      4. System secrets under namespace "mcp"
      5. System secrets under the server's package namespace (e.g.
         "system:liminal_game:liminal_auth_secret")
      6. **NEW**: The instance's per-row ``MCPServerInstance.secrets`` JSONB
         column, where externally-seeded shared-secret values land
         (e.g. ``_seed_external_docker_mcp_instances`` writes here).

    Pattern 6 closes the historical filter-vs-store gap: the external
    Docker MCP seeder writes secret values into ``instance.secrets``
    (which the JWT minter reads from), but the filter only checked the
    ``ecosystem_secrets`` table — so even with a populated instance the
    filter would reject the server and tools never surfaced. Callers
    that pass ``instance`` get the fallback; callers without an instance
    behave as before.

    Args:
        server_definition: The MCPServerDefinition for this server
        ecosystem_id: The ecosystem to check credentials for (None for platform-wide)
        db: Database session
        instance: Optional MCPServerInstance — when provided, its
            ``secrets`` JSONB is consulted as Pattern 6 fallback.

    Returns:
        True if all required secrets are configured, False otherwise
    """
    if not server_definition:
        return True  # Defensive: allow if no definition

    required_secrets = server_definition.required_secrets or []
    if not required_secrets:
        return True  # No secrets required = always configured

    # Snapshot of instance.secrets for Pattern 6. Defensive: handle missing
    # attribute, None, and non-dict (e.g. legacy rows with stringified JSON).
    instance_secrets: Dict[str, Any] = {}
    if instance is not None:
        raw = getattr(instance, "secrets", None)
        if isinstance(raw, dict):
            instance_secrets = raw

    try:
        from modules.services.credential_service import UnifiedCredentialService

        # Determine effective ecosystem for credential lookup (admin ecosystem if not specified)
        effective_ecosystem_id = ecosystem_id if ecosystem_id else ADMIN_ECOSYSTEM_ID

        cred_service = UnifiedCredentialService(
            db, ecosystem_id=effective_ecosystem_id, allow_admin_fallback=True
        )

        # Check each required secret
        for secret_spec in required_secrets:
            # Handle both string format ("TAVILY_API_KEY") and dict format.
            # The dict can come from two sources:
            #   - Definition.required_secrets (already normalized to strings)
            #   - capability_metadata.secret_details (raw manifest dicts with
            #     `key`, `env_var`, `acquisition_method`, `description`).
            # Tolerate both.
            secret_env_var: Optional[str] = None
            if isinstance(secret_spec, str):
                secret_name = secret_spec
                secret_env_var = secret_spec
            elif isinstance(secret_spec, dict):
                secret_name = (
                    secret_spec.get("key")
                    or secret_spec.get("name")
                    or secret_spec.get("env_var", "")
                )
                secret_env_var = secret_spec.get("env_var") or secret_name
            else:
                continue

            if not secret_name:
                continue

            # Normalize: MCP secrets are typically stored in various patterns:
            # - api:{provider}:api_key (provider credentials)
            # - tool:{tool_name}:api_key (tool credentials)
            # - system:mcp:{secret_name} (system secrets)
            #
            # Secret names can be:
            # - TAVILY_API_KEY -> provider "tavily", api_key type
            # - BROWSERBASE_API_KEY -> provider "browserbase", api_key type
            # - BROWSERBASE_PROJECT_ID -> provider "browserbase", non-key config

            secret_lower = secret_name.lower()
            found = False

            # Pattern 1: API key secrets (ends with _api_key or _key)
            if "_api_key" in secret_lower or secret_lower.endswith("_key"):
                provider_name = secret_lower.replace("_api_key", "").replace("_key", "")
                creds = cred_service.get_provider_credentials(provider_name)
                if creds.is_configured and creds.api_key:
                    found = True

                if not found:
                    # Also try tool-specific credential lookup
                    tool_key = cred_service.get_tool_api_key(provider_name)
                    if tool_key:
                        found = True

            # Pattern 2: Non-key config secrets (like PROJECT_ID, DOMAIN, etc.)
            if not found:
                # Extract provider prefix (first part before underscore)
                # BROWSERBASE_PROJECT_ID -> browserbase
                parts = secret_lower.split("_")
                if len(parts) >= 2:
                    provider_prefix = parts[0]
                    # Try provider's custom config
                    creds = cred_service.get_provider_credentials(provider_prefix)
                    if creds.is_configured:
                        # Provider is configured, check if custom_config has this value
                        config = creds.custom_config or {}
                        # Look for the secret in various formats
                        config_key = "_".join(parts[1:])  # project_id
                        if config.get(config_key) or config.get(secret_lower) or config.get(secret_name):
                            found = True

            # Pattern 3: System secret lookup (fallback for any format)
            if not found:
                system_secret = cred_service.get_system_secret("mcp", secret_lower)
                if system_secret:
                    found = True

            # Pattern 4: Direct system secret with full name
            if not found:
                # Try looking up the exact secret name under the server's namespace
                server_name = server_definition.name.lower().replace("-", "_")
                system_secret = cred_service.get_system_secret(server_name, secret_lower)
                if system_secret:
                    found = True

            # Pattern 6 (instance-scoped fallback): externally-seeded shared
            # secrets (e.g. liminal-game's LIMINAL_AUTH_SECRET) land in the
            # MCPServerInstance.secrets JSONB column. The JWT minter
            # (auth_minters.SharedSecretJwtMinter._resolve_signing_secret)
            # reads from that same store; the filter must consult it too,
            # otherwise the seeded instance is invisible despite being fully
            # configured. Tries multiple lookup keys to match how the seeder
            # writes them: name (e.g. "LIMINAL_AUTH_SECRET"), env_var (same
            # typical case), lowercase, and the snake_case form.
            if not found and instance_secrets:
                lookup_keys = []
                if secret_name:
                    lookup_keys.append(secret_name)
                    lookup_keys.append(secret_name.lower())
                if secret_env_var and secret_env_var not in lookup_keys:
                    lookup_keys.append(secret_env_var)
                    lookup_keys.append(secret_env_var.lower())
                # Also try the bare-snake form (LIMINAL_AUTH_SECRET → liminal_auth_secret)
                if secret_lower and secret_lower not in lookup_keys:
                    lookup_keys.append(secret_lower)
                for key in lookup_keys:
                    if instance_secrets.get(key):
                        found = True
                        break

            if not found:
                # If we get here, this required secret is missing
                logger.debug(
                    "[MCP_CONFIG_CHECK] Server '%s' missing required secret '%s' for ecosystem %d",
                    server_definition.name, secret_name, effective_ecosystem_id
                )
                return False

        return True

    except Exception as e:
        logger.warning(
            "[MCP_CONFIG_CHECK] Error checking server configuration for '%s': %s",
            server_definition.name if server_definition else "unknown", str(e)
        )
        if _is_production_environment() and not _allow_discovery_fail_open():
            logger.error(
                "[MCP_CONFIG_CHECK] Failing closed in production for '%s' due to config-check error",
                server_definition.name if server_definition else "unknown",
            )
            return False
        return True


def get_configured_server_ids(
    server_instances: List["MCPServerInstance"],
    ecosystem_id: Optional[int],
    db: "Session",
) -> set:
    """
    Get IDs of servers that have all required credentials configured.

    Args:
        server_instances: List of MCPServerInstance objects
        ecosystem_id: The ecosystem to check credentials for
        db: Database session

    Returns:
        Set of server instance IDs that are properly configured
    """
    configured_ids = set()

    for instance in server_instances:
        if not instance.definition:
            # No definition = assume configured (internal servers)
            configured_ids.add(instance.id)
            continue

        # Pass the instance so is_server_configured() can fall back to
        # instance.secrets for externally-seeded shared secrets (e.g.
        # liminal-game's LIMINAL_AUTH_SECRET lives there, not in the
        # ecosystem_secrets table).
        if is_server_configured(instance.definition, ecosystem_id, db, instance=instance):
            configured_ids.add(instance.id)
        else:
            logger.info(
                "[MCP_CONFIG_FILTER] Server '%s' (id=%d) filtered out - missing required credentials",
                instance.definition.name, instance.id
            )

    return configured_ids


# Security scanner integration for tool schema validation
_scanner_available: Optional[bool] = None


def _get_scanner_service(db):
    """Get the skill scanner service if available."""
    global _scanner_available

    # Cache availability check to avoid repeated import attempts
    if _scanner_available is False:
        return None

    try:
        from modules.security.skill_scanner import get_scanner_service
        scanner = get_scanner_service(db)
        _scanner_available = scanner.is_available
        return scanner if _scanner_available else None
    except ImportError:
        _scanner_available = False
        return None
    except Exception as e:
        logger.debug(f"Skill scanner not available: {e}")
        _scanner_available = False
        return None


def _scan_tool_schema(
    scanner,
    tool_name: str,
    input_schema: Dict[str, Any],
    description: Optional[str],
    server_id: int,
    ecosystem_id: Optional[int],
) -> bool:
    """
    Scan a tool's schema for vulnerabilities.

    Returns True if the tool is safe, False if it has high/critical findings.
    """
    if not scanner:
        if _is_production_environment() and not _allow_discovery_fail_open():
            logger.warning(
                "SECURITY: Scanner unavailable for tool '%s' (server %s); failing closed in production",
                tool_name,
                server_id,
            )
            return False
        return True

    try:
        result = scanner.scan_tool_schema(
            tool_name=tool_name,
            input_schema=input_schema,
            tool_description=description,
            mcp_server_id=server_id,
            ecosystem_id=ecosystem_id,
        )

        if not result.is_safe:
            logger.warning(
                f"SECURITY: Tool '{tool_name}' (server {server_id}) has vulnerabilities: "
                f"{result.critical_count} critical, {result.high_count} high"
            )
        return result.is_safe

    except Exception as e:
        logger.debug(f"Error scanning tool '{tool_name}': {e}")
        if _is_production_environment() and not _allow_discovery_fail_open():
            logger.warning(
                "SECURITY: Scan error for tool '%s' (server %s); failing closed in production: %s",
                tool_name,
                server_id,
                e,
            )
            return False
        return True


# =============================================================================
# Tool Schema Validation Contract
# =============================================================================

class ToolSchemaValidationError(Exception):
    """Raised when a tool schema fails validation."""
    def __init__(self, tool_name: str, errors: List[str]):
        self.tool_name = tool_name
        self.errors = errors
        super().__init__(f"Tool '{tool_name}' has invalid schema: {errors}")


class ToolSchemaValidator:
    """Validates MCP tool input schemas for correctness and compatibility.

    SCHEMA CONTRACT:
    - Schemas must be JSON Schema compliant (draft-07 or compatible)
    - Required fields: "type" (must be "object"), "properties"
    - Property types must be valid JSON Schema types
    - Nested objects and arrays must have valid item schemas

    This validator ensures that:
    1. Discovered schemas can be stored without data loss
    2. Schemas can be converted to Pydantic models for tool execution
    3. Invalid schemas are logged and optionally rejected
    """

    # Valid JSON Schema types
    VALID_TYPES = {"string", "integer", "number", "boolean", "array", "object", "null"}

    # Minimum required schema structure
    REQUIRED_ROOT_KEYS = {"type", "properties"}

    @classmethod
    def validate(
        cls,
        schema: Dict[str, Any],
        tool_name: str,
        strict: bool = False
    ) -> tuple[bool, List[str]]:
        """Validate a tool input schema.

        Args:
            schema: The input_schema dict from MCP tool discovery
            tool_name: Name of the tool (for error messages)
            strict: If True, raise ToolSchemaValidationError on failure

        Returns:
            Tuple of (is_valid, list_of_errors)

        Raises:
            ToolSchemaValidationError: If strict=True and validation fails
        """
        errors = []

        # Handle empty/null schemas (valid - tool accepts no arguments)
        if not schema:
            return True, []

        if not isinstance(schema, dict):
            errors.append(f"Schema must be a dict, got {type(schema).__name__}")
            if strict:
                raise ToolSchemaValidationError(tool_name, errors)
            return False, errors

        # Check root type
        root_type = schema.get("type")
        if root_type != "object":
            errors.append(f"Root type must be 'object', got '{root_type}'")

        # Check properties exist (even if empty)
        if "properties" not in schema and root_type == "object":
            # This is actually OK - object with no properties means no args
            pass

        # Validate each property
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            errors.append(f"'properties' must be a dict, got {type(properties).__name__}")
        else:
            for prop_name, prop_schema in properties.items():
                prop_errors = cls._validate_property(prop_name, prop_schema)
                errors.extend(prop_errors)

        # Validate 'required' field if present
        required = schema.get("required")
        if required is not None:
            if not isinstance(required, list):
                errors.append(f"'required' must be a list, got {type(required).__name__}")
            else:
                for req in required:
                    if not isinstance(req, str):
                        errors.append(f"Required field name must be string, got {type(req).__name__}")
                    elif req not in properties:
                        errors.append(f"Required field '{req}' not in properties")

        is_valid = len(errors) == 0

        if not is_valid:
            logger.warning(
                f"Tool schema validation {'FAILED' if strict else 'warnings'} for '{tool_name}': {errors}"
            )
            if strict:
                raise ToolSchemaValidationError(tool_name, errors)

        return is_valid, errors

    @classmethod
    def _validate_property(cls, prop_name: str, prop_schema: Any) -> List[str]:
        """Validate a single property schema."""
        errors = []

        if not isinstance(prop_schema, dict):
            errors.append(f"Property '{prop_name}' schema must be dict, got {type(prop_schema).__name__}")
            return errors

        # Check type
        prop_type = prop_schema.get("type")
        if prop_type:
            # Handle union types (type: ["string", "null"])
            if isinstance(prop_type, list):
                for t in prop_type:
                    if t not in cls.VALID_TYPES:
                        errors.append(f"Property '{prop_name}' has invalid type '{t}'")
            elif prop_type not in cls.VALID_TYPES:
                errors.append(f"Property '{prop_name}' has invalid type '{prop_type}'")

        # Handle anyOf/oneOf (union types)
        for union_key in ("anyOf", "oneOf"):
            union_schemas = prop_schema.get(union_key)
            if union_schemas:
                if not isinstance(union_schemas, list):
                    errors.append(f"Property '{prop_name}' {union_key} must be list")
                else:
                    for i, sub_schema in enumerate(union_schemas):
                        if not isinstance(sub_schema, dict):
                            errors.append(f"Property '{prop_name}' {union_key}[{i}] must be dict")

        # Validate array items schema
        if prop_type == "array":
            items = prop_schema.get("items")
            if items and not isinstance(items, dict):
                errors.append(f"Property '{prop_name}' array 'items' must be dict")

        # Validate nested object properties
        if prop_type == "object":
            nested_props = prop_schema.get("properties")
            if nested_props and not isinstance(nested_props, dict):
                errors.append(f"Property '{prop_name}' nested 'properties' must be dict")

        return errors

    @classmethod
    def sanitize_schema(cls, schema: Dict[str, Any]) -> Dict[str, Any]:
        """Sanitize a schema to ensure it's JSON-serializable.

        Removes non-serializable values and ensures the schema can be
        stored in a JSONB column without errors.

        Args:
            schema: Raw schema from MCP server

        Returns:
            Sanitized schema dict
        """
        if not schema:
            return {}

        if not isinstance(schema, dict):
            return {}

        def _sanitize(obj):
            if obj is None or isinstance(obj, (str, int, float, bool)):
                return obj
            if isinstance(obj, dict):
                return {k: _sanitize(v) for k, v in obj.items() if isinstance(k, str)}
            if isinstance(obj, (list, tuple)):
                return [_sanitize(item) for item in obj]
            # Convert unknown types to string
            return str(obj)

        return _sanitize(schema)


# Tool-capability tag → the model capability whose engine must be available for
# the tool to be offered. A tool requiring one of these is only surfaced when the
# engine is actually configured — "make it work or don't offer it". Add a row as
# other model-backed generative tools (audio/video) arrive; the availability
# check itself is generic (capability_engine_available).
_AVAILABILITY_GATED_CAPABILITIES = {
    "media.generate_image": "image_generation",
}


def _capability_engine_available(tool_capability: str, ecosystem_id: int) -> bool:
    """Is the engine backing `tool_capability`'s model capability resolvable here?

    Config-based (model resolves and isn't the disabled sentinel), so it's stable
    enough to cache with the tool surface. Live engine health is handled at call
    time by the generation path, not here.
    """
    model_capability = _AVAILABILITY_GATED_CAPABILITIES.get(tool_capability)
    if not model_capability:
        return True  # not a gated capability → always considered available
    from modules.tasks.generation_gate import capability_engine_available

    return capability_engine_available(model_capability, ecosystem_id)


def _filter_by_capability_availability(tool_list: List[Dict[str, Any]], ecosystem_id: int) -> List[Dict[str, Any]]:
    """Drop tools whose required model-backed capability has no reachable engine.

    No-op unless a gated capability is actually present (avoids the resolver
    check on every discovery call), and each gated capability is evaluated at
    most once per call.
    """
    if not tool_list:
        return tool_list

    present = {
        cap
        for t in tool_list
        for cap in (t.get("capabilities") or [])
        if cap in _AVAILABILITY_GATED_CAPABILITIES
    }
    if not present:
        return tool_list

    unavailable = {cap for cap in present if not _capability_engine_available(cap, ecosystem_id)}
    if not unavailable:
        return tool_list

    kept = [t for t in tool_list if not (unavailable & set(t.get("capabilities") or []))]
    dropped = len(tool_list) - len(kept)
    if dropped:
        logger.info(
            "[TOOL_AVAILABILITY] Dropped %d tool(s) for unavailable capabilities %s (ecosystem %s)",
            dropped, sorted(unavailable), ecosystem_id,
        )
    return kept


class MCPToolDiscoveryService:
    """
    Service for discovering and synchronizing tools from MCP servers.
    
    This service handles the complete lifecycle of MCP tool discovery:
    1. Connect to MCP server
    2. List available tools
    3. Extract tool metadata
    4. Store/update in database
    5. Track changes and versions
    
    Usage:
        service = MCPToolDiscoveryService()
        await service.discover_and_sync_tools(server_id)
        
        # Get all tools for a server
        tools = service.get_tools_for_server(server_id)
    """
    
    def __init__(self):
        self.client_manager = get_mcp_client_manager()
    
    async def discover_and_sync_tools(
        self,
        server_id: int,
        force_refresh: bool = False
    ) -> Dict[str, Any]:
        """
        Discover tools from an MCP server and sync to database.

        Args:
            server_id: ID of the MCP server instance (must be an integer)
            force_refresh: If True, re-discover even if recently synced

        Returns:
            Dictionary with sync results:
                {
                    'success': bool,
                    'tools_discovered': int,
                    'tools_added': int,
                    'tools_updated': int,
                    'tools_removed': int,
                    'error': str (if failed)
                }
        """
        # Input validation - catch common mistakes early with clear error messages
        if not isinstance(server_id, int):
            error_msg = (
                f"discover_and_sync_tools() requires server_id to be an int, "
                f"got {type(server_id).__name__}. "
                f"Did you accidentally pass a db session as the first argument?"
            )
            logger.error(error_msg)
            return {"success": False, "error": error_msg}

        # ---- Resync freshness floor -------------------------------------
        # Honor force_refresh: skip a full re-enumeration when this server was
        # successfully synced very recently. This is checked BEFORE the locks
        # so a fresh skip is cheap (one indexed PK read, no lock churn, no MCP
        # round-trip). force_refresh=True (startup/validation recovery) bypasses
        # it. See _recent_successful_sync_skip_reason for the guards.
        if not force_refresh:
            fresh_skip_reason = _recent_successful_sync_skip_reason(server_id)
            if fresh_skip_reason:
                logger.debug(
                    "[TOOL_DISCOVERY] Skipping server %d: %s", server_id, fresh_skip_reason
                )
                return _skipped_sync_result(fresh_skip_reason)

        # ---- Concurrency guard ------------------------------------------
        # One sync per server at a time, across processes. Concurrent
        # callers (beat sweep vs startup hook vs manual endpoint) skip with
        # a benign result instead of interleaving catalog/status writes.
        if not _acquire_discovery_lock(server_id):
            logger.info(
                "[TOOL_DISCOVERY] Skipping server %d: discovery already in progress in this process",
                server_id,
            )
            return _skipped_sync_result("discovery already in progress in this process")

        cross_acquired, cross_lock_token = _acquire_cross_process_discovery_lock(server_id)
        if not cross_acquired:
            _release_discovery_lock(server_id)
            logger.info(
                "[TOOL_DISCOVERY] Skipping server %d: discovery already in progress in another process",
                server_id,
            )
            return _skipped_sync_result("discovery already in progress in another process")

        try:
            logger.info("Starting tool discovery for MCP server %d (force_refresh=%s)", server_id, force_refresh)
            
            # Verify server exists and is enabled
            session = SessionLocal()
            try:
                server = session.query(MCPServerInstance).filter(
                    MCPServerInstance.id == server_id
                ).first()
                
                if not server:
                    return {
                        "success": False,
                        "error": f"MCP server {server_id} not found"
                    }
                
                if not server.enabled:
                    return {
                        "success": False,
                        "error": f"MCP server {server_id} is disabled"
                    }
            finally:
                session.close()
            
            # Discover tools from MCP server
            discovered_tools = await self.client_manager.discover_tools(server_id)
            
            if not discovered_tools:
                # Check if this was due to a connection error (already logged in client_manager)
                error_msg = "Tool discovery returned 0 tools (server unreachable or not serving /mcp)"
                logger.warning(
                    "No tools discovered from MCP server %d (likely unreachable). Marking server as error.",
                    server_id
                )
                # Persist an explicit diagnostic log entry so this is always visible in /logging and usable by integrity.
                # This complements (but does not rely on) any logging emitted inside discover_tools().
                try:
                    session = SessionLocal()
                    try:
                        server = session.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                        if server:
                            # Avoid spamming identical LogEntry rows during transient outages.
                            should_emit_log = True
                            try:
                                from modules.models import LogEntry

                                cutoff = datetime.now(timezone.utc) - timedelta(seconds=60)
                                recent = (
                                    session.query(LogEntry)
                                    .filter(LogEntry.category == "mcp")
                                    .filter(LogEntry.timestamp >= cutoff)
                                    .order_by(LogEntry.timestamp.desc())
                                    .limit(50)
                                    .all()
                                )
                                already_logged = False
                                for le in recent:
                                    ctx = le.context if isinstance(le.context, dict) else {}
                                    same_server = int(ctx.get("server_id") or 0) == int(server_id)
                                    same_code = (ctx.get("mcp_error_code") == "tool_discovery_zero_tools")
                                    legacy_same_msg = (le.message or "").startswith("Tool discovery returned 0 tools")
                                    if same_server and (same_code or legacy_same_msg):
                                        already_logged = True
                                        break
                                if already_logged:
                                    should_emit_log = False
                            except Exception:
                                # Best-effort; on any unexpected error, fall back to emitting the log.
                                should_emit_log = True

                            cfg = server.connection_config if isinstance(server.connection_config, dict) else {}
                            if should_emit_log:
                                # Use WARNING level - this is often a transient startup issue.
                                # Server status is still set to "error" for tracking/integrity.
                                log_mcp_error(
                                    server_id=server_id,
                                    ecosystem_id=server.ecosystem_id,
                                    message=error_msg,
                                    level="WARNING",
                                    details={
                                        "server_id": server_id,
                                        "ecosystem_id": server.ecosystem_id,
                                        "operation": "discover_and_sync_tools",
                                        "mcp_error_code": "tool_discovery_zero_tools",
                                        "url": cfg.get("url"),
                                        "transport": cfg.get("transport"),
                                        "force_refresh": force_refresh,
                                    },
                                )
                    finally:
                        session.close()
                except Exception:
                    pass
                # Mark server as degraded/error so this is not treated as a harmless success.
                try:
                    session = SessionLocal()
                    try:
                        server = session.query(MCPServerInstance).filter(MCPServerInstance.id == server_id).first()
                        if server:
                            # If this server previously had tools, treat 0-tools as a transient connectivity issue
                            # (common during container startup / DNS warmup / brief restarts) and avoid "sticky error"
                            # status that triggers integrity WARNs indefinitely. The shared helper applies
                            # the same has-catalog guard used by the health monitor and client manager.
                            previous_status = server.status
                            demote_unreachable_instance(
                                session, server, error_msg,
                                reason="tool discovery returned 0 tools",
                            )
                            # Write DegradationState so autonomous recovery
                            # picks this up + the new mcp.discovery.failed
                            # integrity check has an authoritative source.
                            _upsert_tool_discovery_degradation(
                                session, server_id, error_msg
                            )
                            session.commit()

                            # Invalidate tool cache when server becomes unhealthy
                            if server.status == MCPServerStatus.ERROR.value and previous_status != MCPServerStatus.ERROR.value:
                                try:
                                    from modules.tools.tool_cache import ToolCache
                                    ToolCache.invalidate_mcp_tools(server_id)
                                    logger.info(
                                        "[TOOL_DISCOVERY] Server %d became error, invalidated tool cache",
                                        server_id
                                    )
                                except Exception:
                                    pass
                    finally:
                        session.close()
                except Exception:
                    pass
                return {
                    "success": False,
                    "error": error_msg,
                    "tools_discovered": 0,
                    "tools_added": 0,
                    "tools_updated": 0,
                    "tools_removed": 0
                }
            
            # Sync to database. This also flips the server's status /
            # last_tool_sync inside the same transaction as the catalog swap
            # so registry visibility changes atomically per server.
            sync_result = self._sync_tools_to_database(server_id, discovered_tools)

            logger.info(
                "Tool discovery complete for server %d: discovered=%d, added=%d, updated=%d, removed=%d",
                server_id,
                sync_result["tools_discovered"],
                sync_result["tools_added"],
                sync_result["tools_updated"],
                sync_result["tools_removed"]
            )
            
            return {
                "success": True,
                **sync_result
            }
            
        except Exception as e:
            logger.error("Error discovering tools for server %d: %s", server_id, str(e), exc_info=True)
            try:
                # Ensure the failure is visible in /logging even if the process logger isn't persisted.
                log_mcp_error(
                    server_id=server_id,
                    ecosystem_id=None,
                    message=f"Tool discovery failed for server {server_id}",
                    error=e,
                    level="ERROR",
                    details={"server_id": server_id, "operation": "discover_and_sync_tools"},
                )
            except Exception:
                pass
            
            # Update server error state
            try:
                session = SessionLocal()
                try:
                    server = session.query(MCPServerInstance).filter(
                        MCPServerInstance.id == server_id
                    ).first()
                    
                    if server:
                        msg = f"Tool discovery failed: {str(e)}"
                        # Same transient logic as the 0-tools case: don't poison status if the server
                        # previously had discovered tools (shared has-catalog guard).
                        new_status = demote_unreachable_instance(
                            session, server, msg,
                            reason="tool discovery failed",
                        )
                        if new_status == MCPServerStatus.ERROR.value:
                            # Hard fail with no existing tools: mark DEGRADED
                            # so the integrity check and autonomous recovery
                            # see this instance. When tools survive from a
                            # prior sync we deliberately don't write a
                            # degradation row — tool-call traffic still works.
                            _upsert_tool_discovery_degradation(
                                session, server_id, msg
                            )
                        session.commit()
                finally:
                    session.close()
            except Exception as db_error:
                logger.error("Error updating server error state: %s", str(db_error))
            
            return {
                "success": False,
                "error": str(e)
            }
        finally:
            _release_cross_process_discovery_lock(server_id, cross_lock_token)
            _release_discovery_lock(server_id)

    def _sync_tools_to_database(
        self,
        server_id: int,
        discovered_tools: List[Dict[str, Any]]
    ) -> Dict[str, int]:
        """
        Sync discovered tools to the database.

        The catalog swap (upsert + delete-stale) AND the server's
        status/last_tool_sync flip happen in ONE transaction, so readers
        observe the old catalog or the new catalog+status — never a fresh
        catalog hidden behind a stale unhealthy status, and never a
        half-swapped tool set.

        Args:
            server_id: ID of the MCP server
            discovered_tools: List of tool definitions from MCP server

        Returns:
            Dictionary with counts: tools_discovered, tools_added, tools_updated, tools_removed
        """
        session = SessionLocal()
        try:
            # Get existing tools for this server
            existing_tools = session.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == server_id
            ).all()

            existing_tool_map = {tool.tool_name: tool for tool in existing_tools}
            # Deduplicate discovered tools by name to avoid double-inserts and noisy unique violations.
            # If an MCP server returns duplicates, last one wins (schemas/descriptions should match anyway).
            deduped: Dict[str, Dict[str, Any]] = {}
            for tool_def in discovered_tools:
                name = (tool_def.get("name") or "").strip()
                if not name:
                    continue
                deduped[name] = tool_def

            deduped_tools = list(deduped.values())
            discovered_tool_names = set(deduped.keys())

            tools_added = 0
            tools_updated = 0
            tools_removed = 0

            now = datetime.now(timezone.utc)

            # Get server definition for capability inference (default_capability_tags)
            server_instance = session.query(MCPServerInstance).filter(
                MCPServerInstance.id == server_id
            ).first()
            server_definition = None
            if server_instance and server_instance.definition_id:
                server_definition = session.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server_instance.definition_id
                ).first()

            # Initialize capability inferrer for automatic capability tagging
            capability_inferrer = CapabilityInferrer(db=session)

            # Initialize security scanner for tool schema scanning
            scanner = _get_scanner_service(session)
            tools_with_security_issues = 0

            # Add/update via UPSERT to avoid unique-violation spam during concurrent discovery.
            tools_with_invalid_schema = 0
            tools_skipped_invalid_schema = 0
            for tool_name, tool_def in deduped.items():
                desc = tool_def.get("description", "") or ""
                in_schema = tool_def.get("input_schema", {}) or {}
                out_schema = tool_def.get("output_schema")

                # MCP 2025-11-25 metadata fields (populated by client_manager
                # when the server advertises them). All optional — tolerate
                # older servers that don't emit these.
                tool_title = tool_def.get("title")
                tool_annotations = tool_def.get("annotations")
                tool_icons = tool_def.get("icons")
                tool_meta = tool_def.get("meta")

                # LaborForge approval-gate metadata lives under
                # ``_meta.laborforge.approval`` on the wire (see
                # ``ToolDefinition.to_mcp_format`` in
                # modules/mcp_servers/_framework/models.py). Tolerate
                # servers that don't emit it: missing block → not gated.
                approval_required_val = False
                approval_tags_val: Optional[List[str]] = None
                approval_context_val: Optional[str] = None
                if isinstance(tool_meta, dict):
                    approval_block = (
                        tool_meta.get("laborforge", {}) or {}
                    ).get("approval")
                    if isinstance(approval_block, dict):
                        approval_required_val = bool(
                            approval_block.get("required", False)
                        )
                        raw_tags = approval_block.get("tags") or []
                        if isinstance(raw_tags, list):
                            approval_tags_val = [
                                str(t) for t in raw_tags if isinstance(t, str)
                            ]
                        raw_ctx = approval_block.get("context")
                        if isinstance(raw_ctx, str):
                            approval_context_val = raw_ctx

                # Pay-gate metadata — same wire-format pattern under
                # ``_meta.laborforge.payment``. The MCP framework emits
                # this block in ``ToolDefinition.to_mcp_format`` when
                # the decorator declares any payment_* fields. Missing
                # block → not gated.
                payment_required_val = False
                payment_cents_val: Optional[int] = None
                payment_currency_val: Optional[str] = None
                payment_description_val: Optional[str] = None
                payment_basis_val: Optional[str] = None
                payment_tags_val: Optional[List[str]] = None
                if isinstance(tool_meta, dict):
                    payment_block = (
                        tool_meta.get("laborforge", {}) or {}
                    ).get("payment")
                    if isinstance(payment_block, dict):
                        payment_required_val = bool(
                            payment_block.get("required", False)
                        )
                        raw_cents = payment_block.get("cents")
                        if isinstance(raw_cents, (int, float)):
                            payment_cents_val = int(raw_cents)
                        raw_currency = payment_block.get("currency")
                        if isinstance(raw_currency, str) and raw_currency.strip():
                            payment_currency_val = raw_currency.strip().lower()
                        raw_desc = payment_block.get("description")
                        if isinstance(raw_desc, str):
                            payment_description_val = raw_desc
                        raw_basis = payment_block.get("basis")
                        if isinstance(raw_basis, str) and raw_basis.strip():
                            payment_basis_val = raw_basis.strip().lower()
                        raw_ptags = payment_block.get("tags") or []
                        if isinstance(raw_ptags, list):
                            payment_tags_val = [
                                str(t) for t in raw_ptags if isinstance(t, str)
                            ]

                # Validate and sanitize input schema
                # SCHEMA CONTRACT:
                # - Strict mode (default): Skip tools with invalid schemas to prevent
                #   agents from calling tools that will fail at execution time.
                # - Permissive mode: Log warning but store tool (for legacy compatibility).
                strict_validation = _is_strict_schema_validation()
                is_valid, schema_errors = ToolSchemaValidator.validate(
                    in_schema, tool_name, strict=False  # Don't raise, we handle below
                )
                if not is_valid:
                    tools_with_invalid_schema += 1
                    if strict_validation:
                        tools_skipped_invalid_schema += 1
                        logger.warning(
                            f"Tool '{tool_name}' (server {server_id}) has schema issues: {schema_errors}. "
                            "SKIPPED - tool not surfaced to agents (strict validation enabled)."
                        )
                        continue  # Skip this tool entirely
                    else:
                        logger.warning(
                            f"Tool '{tool_name}' (server {server_id}) has schema issues: {schema_errors}. "
                            "Tool stored but may have execution issues (strict validation disabled)."
                        )

                # Sanitize schema to ensure JSON serializability
                in_schema = ToolSchemaValidator.sanitize_schema(in_schema)
                if out_schema:
                    out_schema = ToolSchemaValidator.sanitize_schema(out_schema)

                # Security scan the tool schema
                if scanner:
                    is_safe = _scan_tool_schema(
                        scanner=scanner,
                        tool_name=tool_name,
                        input_schema=in_schema,
                        description=desc,
                        server_id=server_id,
                        ecosystem_id=server_instance.ecosystem_id if server_instance else None,
                    )
                    if not is_safe:
                        tools_with_security_issues += 1

                # Infer capabilities for this tool
                # Priority: ToolProfile explicit > pattern matching > server defaults
                inferred_capabilities = capability_inferrer.infer(
                    tool_name=tool_name,
                    description=desc,
                    server_definition=server_definition,
                )

                # Count intent (best-effort, stable for single-process; concurrent inserts may skew counts slightly).
                if tool_name in existing_tool_map:
                    tools_updated += 1
                else:
                    tools_added += 1

                stmt = (
                    pg_insert(MCPDiscoveredTool)
                    .values(
                        server_instance_id=server_id,
                        tool_name=tool_name,
                        description=desc,
                        input_schema=in_schema,
                        output_schema=out_schema,
                        title=tool_title,
                        annotations=tool_annotations,
                        icons=tool_icons,
                        meta=tool_meta,
                        capabilities=inferred_capabilities,
                        approval_required=approval_required_val,
                        approval_tags=approval_tags_val,
                        approval_context=approval_context_val,
                        payment_required=payment_required_val,
                        payment_cents=payment_cents_val,
                        payment_currency=payment_currency_val,
                        payment_description=payment_description_val,
                        payment_basis=payment_basis_val,
                        payment_tags=payment_tags_val,
                        first_discovered=now,
                        last_discovered=now,
                        # Column was renamed enabled → is_active in chunk 5.
                        # ``.values(enabled=True)`` would resolve via the synonym,
                        # but ``set_={"enabled": True}`` in on_conflict_do_update
                        # treats keys as raw column names and bypasses synonyms,
                        # so we must use the canonical name in BOTH places.
                        is_active=True,
                    )
                    .on_conflict_do_update(
                        constraint="uq_server_tool",
                        set_={
                            "description": desc,
                            "input_schema": in_schema,
                            "output_schema": out_schema,
                            "title": tool_title,
                            "annotations": tool_annotations,
                            "icons": tool_icons,
                            "meta": tool_meta,
                            "capabilities": inferred_capabilities,
                            "approval_required": approval_required_val,
                            "approval_tags": approval_tags_val,
                            "approval_context": approval_context_val,
                            "payment_required": payment_required_val,
                            "payment_cents": payment_cents_val,
                            "payment_currency": payment_currency_val,
                            "payment_description": payment_description_val,
                            "payment_basis": payment_basis_val,
                            "payment_tags": payment_tags_val,
                            "last_discovered": now,
                            "is_active": True,
                        },
                    )
                )
                session.execute(stmt)
            
            # Remove tools that are no longer present
            for tool_name, existing_tool in existing_tool_map.items():
                if tool_name not in discovered_tool_names:
                    session.delete(existing_tool)
                    tools_removed += 1
                    logger.debug("Removed tool: %s (server %d)", tool_name, server_id)

            # Flip the server to healthy in the SAME transaction as the
            # catalog swap. Status drives catalog visibility (HEALTHY_STATUSES
            # in get_tools_for_agent); committing rows first and status in a
            # second transaction left a window where a previously-error server
            # had a fresh catalog that availability resolution still hid —
            # racing readers saw its tools as missing from the registry.
            if server_instance:
                previous_status = server_instance.status
                server_name = (
                    server_instance.definition.name
                    if server_instance.definition
                    else f"id:{server_instance.id}"
                )
                new_status = MCPServerStatus.HEALTHY.value
                server_instance.last_tool_sync = now
                server_instance.status = new_status
                server_instance.last_error = None
                _log_status_transition(
                    server_instance.id, server_name, previous_status, new_status,
                    f"tool discovery succeeded ({len(deduped_tools)} tools)"
                )
                # Close the loop: clear any tool-discovery DegradationState we
                # previously wrote so the row doesn't stay degraded after
                # recovery. Only touches rows owned by tool_discovery
                # (circuit-breaker rows are left alone).
                _recover_tool_discovery_degradation(session, server_id)

            session.commit()
            
            # Invalidate cache for this server (tools changed)
            from modules.tools.tool_cache import ToolCache
            ToolCache.invalidate_mcp_tools(server_id)
            # Also invalidate aggregated per-agent MCP tool caches.
            #
            # BUGFIX:
            # The previous implementation deleted keys matching "tool_cache:mcp_tools:*" which is the
            # *per-server* tool discovery cache, not the *per-agent aggregated* cache. That caused
            # agents to continue seeing stale/empty tool lists even after server tools were discovered
            # (especially when jobs use fallback_to_all=false).
            try:
                redis_client = ToolCache.get_redis_client()
                if redis_client:
                    deleted = 0
                    # Legacy prefix
                    for key in redis_client.scan_iter(match="tool_cache:agent_mcp_tools:*"):
                        redis_client.delete(key)
                        deleted += 1
                    # New prefix (cache_manager-based). We don't rely on the exact prefix; match on the suffix.
                    for key in redis_client.scan_iter(match="*:agent_mcp_tools:*"):
                        # Avoid double-deleting legacy keys (already handled above)
                        if isinstance(key, str) and key.startswith("tool_cache:agent_mcp_tools:"):
                            continue
                        redis_client.delete(key)
                        deleted += 1
                    if deleted > 0:
                        logger.info(
                            "Invalidated %d agent MCP tool cache key(s) after server %d tool discovery",
                            deleted,
                            server_id,
                        )
            except Exception as invalidation_error:
                logger.warning("Failed to invalidate agent MCP tool caches: %s", invalidation_error)

            # Also invalidate capability index since tool capabilities may have changed
            try:
                # Get ecosystem_id from server for scoped invalidation
                server_eco_id = None
                if server_instance:
                    server_eco_id = server_instance.ecosystem_id
                ToolCache.invalidate_capability_index(ecosystem_id=server_eco_id)
                # Also invalidate platform-wide index if this was an ecosystem server
                if server_eco_id is not None:
                    ToolCache.invalidate_capability_index(ecosystem_id=None)
            except Exception as cap_inv_error:
                logger.warning("Failed to invalidate capability index: %s", cap_inv_error)

            return {
                "tools_discovered": len(deduped_tools),
                "tools_added": tools_added,
                "tools_updated": tools_updated,
                "tools_removed": tools_removed,
                "tools_with_invalid_schema": tools_with_invalid_schema,
                "tools_skipped_invalid_schema": tools_skipped_invalid_schema,
                "tools_with_security_issues": tools_with_security_issues,
            }
        finally:
            session.close()
    
    def get_tools_for_server(
        self,
        server_id: int,
        enabled_only: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Get all tools for a specific MCP server.
        
        Args:
            server_id: ID of the MCP server instance
            enabled_only: If True, only return tools from enabled servers
            
        Returns:
            List of tool definitions
        """
        session = SessionLocal()
        try:
            query = session.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == server_id
            )
            
            if enabled_only:
                query = query.join(MCPServerInstance).filter(
                    MCPServerInstance.enabled == True
                )
            
            tools = query.all()
            
            return [
                {
                    "id": tool.id,
                    "server_id": tool.server_instance_id,
                    "name": tool.tool_name,
                    "tool_name": tool.tool_name,  # Alias for frontend compatibility
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                    "output_schema": tool.output_schema,
                    "enabled": tool.enabled,  # Include enabled status
                    "first_discovered": tool.first_discovered.isoformat() if tool.first_discovered else None,
                    "last_discovered": tool.last_discovered.isoformat() if tool.last_discovered else None
                }
                for tool in tools
            ]
        finally:
            session.close()
    
    def get_tools_for_agent(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get all MCP tools available to an agent using DEFAULT-ALLOW model.
        
        DEFAULT-ALLOW RULES:
        1. Agents can access servers in their ecosystem (server.ecosystem_id == agent.ecosystem_id)
        2. Agents can access platform-wide servers (server.ecosystem_id == None)
        3. AgentMCPPermission records are EXCEPTIONS ONLY:
           - enabled=False: Explicit denial of entire server
           - Cross-ecosystem grants (agent.ecosystem != server.ecosystem)
           - Custom tool restrictions (allowed_tools/denied_tools)
        
        This scales to millions of agents without permission table explosion.
        
        Args:
            agent_id: ID of the agent
            
        Returns:
            List of tool definitions from accessible MCP servers
        """
        # Note: Caching is handled at the MCPToolFactory level for better performance
        # This method queries the database, which is fast enough that caching here isn't critical
        
        # Optional cache (agent_id-scoped aggregate). This is safe because it does NOT share keys
        # with per-server discovery caches.
        from modules.tools.tool_cache import ToolCache
        cached_tools = ToolCache.get_agent_mcp_tools(agent_id, ecosystem_id=ecosystem_id)
        if cached_tools is not None:
            logger.info(
                "[TOOL_DISCOVERY_CACHE_HIT] agent_id=%d ecosystem_id=%s tool_count=%d",
                agent_id, ecosystem_id, len(cached_tools)
            )
            return cached_tools

        logger.info(
            "[TOOL_DISCOVERY_CACHE_MISS] agent_id=%d ecosystem_id=%s - querying database",
            agent_id, ecosystem_id
        )
        
        session = SessionLocal()
        try:
            from modules.models import AgentMCPPermission, Agent
            
            # Get agent and their ecosystem
            agent = session.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                logger.warning("Agent %d not found", agent_id)
                return []

            # Multi-tenant ecosystem scoping:
            # - If ecosystem_id is provided, use that as the target (e.g., conversation ecosystem)
            # - If not provided, fall back to the agent's home ecosystem
            target_ecosystem_id = int(ecosystem_id) if ecosystem_id is not None else int(agent.ecosystem_id)
            agent_home_ecosystem_id = int(agent.ecosystem_id)

            # For system agents operating in other ecosystems, we need to include BOTH:
            # 1. The target ecosystem (conversation/workflow context)
            # 2. The agent's home ecosystem (where their MCP servers are configured)
            #
            # Example: Summarizer (admin ecosystem) processing a document in LaborForge ecosystem
            # needs access to Content MCP server which is configured in admin ecosystem.
            is_cross_ecosystem = agent.is_platform_agent and target_ecosystem_id != agent_home_ecosystem_id

            logger.info(
                "[TOOL_DISCOVERY_CONTEXT] agent_id=%d agent_name='%s' is_system=%s "
                "agent_home_ecosystem=%d target_ecosystem=%d is_cross_ecosystem=%s",
                agent_id, agent.name, agent.is_platform_agent,
                agent_home_ecosystem_id, target_ecosystem_id, is_cross_ecosystem
            )

            # DEFAULT-ALLOW: Get tools from accessible ecosystems + platform-wide servers
            if is_cross_ecosystem:
                # System agent operating cross-ecosystem: include both ecosystems
                ecosystem_filter = or_(
                    MCPServerInstance.ecosystem_id == target_ecosystem_id,      # Target ecosystem
                    MCPServerInstance.ecosystem_id == agent_home_ecosystem_id,  # Agent's home ecosystem
                    MCPServerInstance.ecosystem_id == None                      # Platform-wide servers
                )
                logger.info(
                    "[TOOL_DISCOVERY_FILTER] Cross-ecosystem: including ecosystems %d, %d, and platform-wide (NULL)",
                    target_ecosystem_id, agent_home_ecosystem_id
                )
            else:
                # Normal case: just target ecosystem + platform-wide
                ecosystem_filter = or_(
                    MCPServerInstance.ecosystem_id == target_ecosystem_id,  # Ecosystem servers
                    MCPServerInstance.ecosystem_id == None                  # Platform-wide servers
                )
                logger.debug(
                    "[TOOL_DISCOVERY_FILTER] Standard: including ecosystem %d and platform-wide (NULL)",
                    target_ecosystem_id
                )

            accessible_instances = session.query(MCPServerInstance).filter(
                and_(
                    MCPServerInstance.enabled == True,
                    ecosystem_filter,
                )
            ).options(
                sqlalchemy_orm_joinedload(MCPServerInstance.definition)
            ).all()
            effective_instances = select_effective_runtime_instances(
                accessible_instances,
                ecosystem_id=target_ecosystem_id,
            )

            healthy_effective_instances = [
                instance
                for instance in effective_instances
                if instance.status in HEALTHY_STATUSES
            ]
            effective_instance_ids = [instance.id for instance in healthy_effective_instances]

            # Only surface ENABLED tools. MCPDiscoveredTool.enabled is flipped
            # to False by the discovery sync when a server stops advertising a
            # tool (e.g. after a rollback / feature flag). Without this filter
            # those rows leak through and downstream consumers — some of which
            # do not re-check the flag — can end up offering agents tools the
            # MCP server no longer implements.
            default_query = session.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id.in_(effective_instance_ids),
                MCPDiscoveredTool.enabled.is_(True),
            )

            # Get explicit permissions (exceptions only)
            permissions = session.query(AgentMCPPermission).filter(
                    AgentMCPPermission.agent_id == agent_id
            ).all()

            permission_map = {p.mcp_instance_id: p for p in permissions}

            # Log servers excluded due to health status (helps debug "Tool Availability Hallucination")
            unhealthy_servers = [
                instance for instance in effective_instances if instance.status not in HEALTHY_STATUSES
            ]
            if unhealthy_servers:
                unhealthy_names = [
                    (s.definition.name if s.definition else f"id:{s.id}")
                    for s in unhealthy_servers
                ]
                logger.info(
                    "[TOOL_DISCOVERY_HEALTH_FILTER] Excluding %d unhealthy servers for agent %d: %s",
                    len(unhealthy_servers), agent_id, unhealthy_names
                )

            # Get tools and apply exception rules
            tools = default_query.all()
            tool_list = []

            # =============================================================
            # CONFIGURATION FILTER: Only surface tools from configured servers
            # =============================================================
            # Filter out tools from servers that don't have required credentials.
            # This prevents agents from seeing tools that can't actually work.
            if tools:
                # Get unique servers from the tool set
                server_ids_in_tools = {t.server_instance_id for t in tools}
                server_instances = [
                    instance
                    for instance in healthy_effective_instances
                    if instance.id in server_ids_in_tools
                ]

                # Check which servers are properly configured
                configured_server_ids = get_configured_server_ids(
                    server_instances, target_ecosystem_id, session
                )

                # Filter tools to only those from configured servers
                original_count = len(tools)
                tools = [t for t in tools if t.server_instance_id in configured_server_ids]
                filtered_count = original_count - len(tools)

                if filtered_count > 0:
                    logger.info(
                        "[TOOL_DISCOVERY_CONFIG_FILTER] Filtered %d tools from %d unconfigured servers "
                        "(agent=%d, ecosystem=%d)",
                        filtered_count,
                        len(server_ids_in_tools) - len(configured_server_ids),
                        agent_id,
                        target_ecosystem_id
                    )

            # Log the raw query results for debugging
            if tools:
                server_tool_counts: Dict[int, int] = {}
                for t in tools:
                    server_tool_counts[t.server_instance_id] = server_tool_counts.get(t.server_instance_id, 0) + 1
                logger.info(
                    "[TOOL_DISCOVERY_QUERY] Found %d tools from %d servers: %s",
                    len(tools), len(server_tool_counts),
                    {sid: cnt for sid, cnt in sorted(server_tool_counts.items())}
                )
            else:
                logger.warning(
                    "[TOOL_DISCOVERY_QUERY] Found 0 tools for agent %d (target_eco=%d, home_eco=%d, cross=%s)",
                    agent_id, target_ecosystem_id, agent_home_ecosystem_id, is_cross_ecosystem
                )

            if not tools:
                missing_catalog_servers = []
                for server in effective_instances:
                    tool_count = session.query(MCPDiscoveredTool).filter(
                        MCPDiscoveredTool.server_instance_id == server.id
                    ).count()
                    if tool_count == 0:
                        missing_catalog_servers.append(server.instance_name)

                if missing_catalog_servers:
                    logger.warning(
                        "[TOOL_DISCOVERY_CATALOG_MISS] agent_id=%d target_ecosystem=%d "
                        "persisted catalog missing for servers=%s",
                        agent_id,
                        target_ecosystem_id,
                        missing_catalog_servers,
                    )

            for tool in tools:
                server_id = tool.server_instance_id
                permission = permission_map.get(server_id)
                
                # EXCEPTION 1: Explicit denial (enabled=False)
                if permission and not permission.enabled:
                    logger.debug(
                        "Agent %d denied access to server %d by explicit permission",
                        agent_id, server_id
                    )
                    continue
                
                # EXCEPTION 2: Tool-level restrictions
                if permission:
                    # If allowed_tools is set, tool must be in the list
                    if permission.allowed_tools and tool.tool_name not in permission.allowed_tools:
                        continue
                    # If denied_tools is set, tool must NOT be in the list
                    if permission.denied_tools and tool.tool_name in permission.denied_tools:
                        continue
                
                # Tool is accessible
                # CRITICAL: Use base tool_name (not prefixed) for consistent matching with agent tool lists
                # The base name allows agents to reference tools using their standard names (e.g., "get_system_stats")
                # The display_name with prefix is only used for internal logging/tracking
                tool_data = {
                    "id": tool.id,
                    "server_id": server_id,
                    "name": tool.tool_name.strip(),  # Normalize: strip whitespace, use base name
                    "display_name": f"mcp_{server_id}_{tool.tool_name}",
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                    "output_schema": tool.output_schema,
                    "capabilities": tool.capabilities or [],  # Capability tags for capability-based resolution
                    # MCP ToolAnnotations dict (readOnlyHint / destructiveHint /
                    # idempotentHint / title). Consumers like the external-agent
                    # tool gateway prefer the declared read_only/destructive
                    # annotation over name-prefix guessing when categorizing a
                    # tool for permission checks — see
                    # tool_gateway._infer_tool_category.
                    "annotations": tool.annotations,
                    "enabled": tool.enabled,
                    "source": "mcp",
                    "mcp_tool": True
                }
                tool_list.append(tool_data)
            
            # EXCEPTION 3: Cross-ecosystem grants (future feature)
            # For agents to access servers outside their ecosystem, add AgentMCPPermission
            # with enabled=True and the cross-ecosystem server_id

            # Capability-availability gate: drop model-backed tools whose engine
            # isn't configured for this ecosystem (e.g. generate_image when no
            # image engine), so an agent is never offered a tool that can't run.
            # Applied before caching so the cached surface is already gated.
            tool_list = _filter_by_capability_availability(tool_list, target_ecosystem_id)

            # Collect tool names for diagnostics
            tool_names = sorted(set(t["name"] for t in tool_list))
            logger.info(
                "[TOOL_DISCOVERY_RESULT] agent_id=%d agent_name='%s' tool_count=%d "
                "agent_ecosystem=%d target_ecosystem=%d is_cross=%s tools=%s",
                agent_id, agent.name, len(tool_list), agent.ecosystem_id, target_ecosystem_id,
                is_cross_ecosystem, tool_names[:20] if len(tool_names) > 20 else tool_names
            )

            # CRITICAL: Warn loudly if no tools were found for a system agent
            if not tool_list and agent.is_platform_agent:
                logger.error(
                    "[TOOL_DISCOVERY_EMPTY_SYSTEM_AGENT] System agent '%s' (id=%d) has 0 tools! "
                    "This will cause workflow failures. Check MCP server health and tool sync.",
                    agent.name, agent_id
                )

            # Cache the results (agent_id-scoped aggregate)
            # IMPORTANT: Do NOT cache empty tool surfaces. During reset/startup there can be a brief window
            # where tools are not yet synced; caching [] makes strict allowlists fail for the cache TTL.
            if tool_list:
                try:
                    ToolCache.set_agent_mcp_tools(agent_id, tool_list, ecosystem_id=target_ecosystem_id)
                    logger.debug(
                        "[TOOL_DISCOVERY_CACHE_SET] Cached %d tools for agent %d ecosystem %d",
                        len(tool_list), agent_id, target_ecosystem_id
                    )
                except Exception as cache_error:
                    logger.warning(f"[TOOL_DISCOVERY_CACHE_ERROR] Failed to cache MCP tools: {cache_error}")
            else:
                logger.warning(
                    "[TOOL_DISCOVERY_CACHE_SKIP] Not caching empty tool list for agent %d",
                    agent_id
                )

            return tool_list
        finally:
            session.close()
    
    def get_all_mcp_tools(
        self,
        ecosystem_id: Optional[int] = None,
        session: Optional[Session] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get all MCP tools across all servers, optionally filtered by ecosystem.
        
        Args:
            ecosystem_id: If provided, only return tools from servers in this ecosystem
            
        Returns:
            List of all tool definitions

        When ``session`` is provided the caller owns its lifecycle (we never
        close it); pass it on hot paths (public discovery) so one request does
        not check out a SECOND pooled connection while its first is still held
        open in a transaction. Otherwise a private session is opened and closed
        here (original standalone behavior).
        """
        own_session = session is None
        session = session or SessionLocal()
        try:
            instance_query = session.query(MCPServerInstance).filter(
                MCPServerInstance.enabled == True
            ).options(
                sqlalchemy_orm_joinedload(MCPServerInstance.definition)
            )
            if ecosystem_id:
                instance_query = instance_query.filter(
                    or_(
                        MCPServerInstance.ecosystem_id == ecosystem_id,
                        MCPServerInstance.ecosystem_id == None,
                    )
                )
            instances = select_effective_runtime_instances(
                instance_query.all(),
                ecosystem_id=ecosystem_id,
            )
            instance_ids = [instance.id for instance in instances]
            if not instance_ids:
                return []

            tools = session.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id.in_(instance_ids)
            ).all()
            
            return [
                {
                    "id": tool.id,
                    "server_id": tool.server_instance_id,
                    "name": tool.tool_name,
                    "display_name": f"mcp_{tool.server_instance_id}_{tool.tool_name}",
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                    "output_schema": tool.output_schema,
                    "enabled": tool.enabled,  # Include enabled status
                    "source": "mcp"
                }
                for tool in tools
            ]
        finally:
            if own_session:
                session.close()


# Global singleton instance
_discovery_service: Optional[MCPToolDiscoveryService] = None


def get_tool_discovery_service() -> MCPToolDiscoveryService:
    """Get the global tool discovery service instance."""
    global _discovery_service
    if _discovery_service is None:
        _discovery_service = MCPToolDiscoveryService()
    return _discovery_service

