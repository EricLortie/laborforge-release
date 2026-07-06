"""
MCP System Validation

Validates that MCP servers are healthy and tools are properly discovered.
This module is used during seeding to ensure the system is functional before
marking the reset as complete.

Features:
- Server health checks via HTTP
- Tool discovery verification
- Minimum tool count validation
- Critical vs optional server classification
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse, urlunparse
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from modules.models import MCPServerInstance, MCPDiscoveredTool, Ecosystem
from modules.database import SessionLocal
from modules.mcp.state import (
    MCPCatalogState,
    MCPOperationalState,
    MCPRuntimeHealth,
    MCPTenantReadiness,
    ServerCriticality,
    evaluate_mcp_state,
    get_server_criticality,
)
from modules.mcp.tenancy import get_runtime_probe_url, select_effective_runtime_instances

logger = logging.getLogger(__name__)


@dataclass
class MCPServerHealth:
    """Health status of an MCP server."""
    server_id: int
    server_name: str
    instance_name: str
    ecosystem_id: Optional[int]
    url: str
    reachable: bool
    tools_discovered: int
    criticality: ServerCriticality
    runtime_health: str = MCPRuntimeHealth.UNKNOWN.value
    tenant_readiness: str = MCPTenantReadiness.UNKNOWN.value
    catalog_state: str = MCPCatalogState.MISSING.value
    overall_state: str = MCPOperationalState.DEGRADED.value
    ready: bool = False
    error: Optional[str] = None
    response_time_ms: Optional[int] = None


# Define which servers are critical for system operation
# Critical servers will fail the reset if not functional
CRITICAL_SERVERS = {
    "admin",        # System management tools
    "memory",       # Agent memory (core to agent function)
    "workflow",     # Task creation (agents need this)
    "content",      # Document/file operations
}

IMPORTANT_SERVERS = {
    "search",       # Web search capability
    "collaboration",  # Agent discovery (A2A)
    "vector",       # RAG operations
    "social",       # Social features
}

OPTIONAL_SERVERS = {
    "analytics",    # Cost tracking (nice to have)
    "communication",  # Email (can work without)
    "human_interaction",  # Human contact (optional)
    "media",        # Image/video generation
    "discovery",    # Cross-ecosystem travel
}

# Minimum tools expected from each server type
MINIMUM_TOOL_COUNTS = {
    "admin": 5,          # get_system_stats, sync_models, list_jobs, trigger_job, health_check
    "memory": 4,         # save, recall, list, delete memories
    "workflow": 7,       # create_task, start_conversation, get_status, list_tasks, continue_conversation, find_my_conversations, get_or_create_journal
    "content": 6,        # create_doc, get_file, list_files, save_report, author_document, etc.
    "search": 3,         # tavily, wikipedia, web_search
    "collaboration": 4,  # discover by capability, role, list agents, get details
    "vector": 7,         # search, list_collections, similar_docs, stats, etc.
    "social": 10,        # relationships, presence, posts, reactions, activities
    "analytics": 4,      # platform, ecosystem, agent analytics
    "communication": 3,  # send_notification, bulk, notify_admin
    "human_interaction": 4,  # contact_human, find_user, list_members, get_profile
    "media": 5,          # generate_image, avatar tools, generate_video
    "discovery": 6,      # discover_ecosystems, visit tools, travel logs
}

async def check_server_health(url: str, timeout: float = 5.0) -> Tuple[bool, Optional[int], Optional[str]]:
    """
    Check if an MCP server is reachable via its /health endpoint.

    MCP servers expose /health endpoints via @mcp.custom_route("/health", methods=["GET"]).
    The root URL expects SSE/specific protocols and returns 406, so we must hit /health.

    Note: MCP server URLs are stored with /mcp suffix (e.g., http://mcp-memory:8080/mcp)
    but /health is at the root (e.g., http://mcp-memory:8080/health), so we must
    strip any path before adding /health.

    Returns:
        Tuple of (reachable, response_time_ms, error_message)
    """
    try:
        start = datetime.now(timezone.utc)
        async with httpx.AsyncClient(timeout=timeout) as client:
            # Parse URL to get base (host:port) without path
            # URLs are like http://mcp-memory:8080/mcp but /health is at root
            parsed = urlparse(url)
            base_url = urlunparse((parsed.scheme, parsed.netloc, '', '', '', ''))
            health_url = f"{base_url}/health"

            response = await client.get(health_url)
            elapsed_ms = int((datetime.now(timezone.utc) - start).total_seconds() * 1000)

            # Health endpoint should return 200, but in practice we sometimes see:
            # - 404 when /health isn't registered yet (server is still alive)
            # - 405/406 when a server is up but expects MCP protocol / method / accept headers
            # In reset/seed flows we want "is the container responding" more than strict semantics.
            if response.status_code == 200:
                return True, elapsed_ms, None
            elif response.status_code == 404:
                # No /health endpoint, but server is running - check base URL
                try:
                    base_response = await client.get(base_url)
                    # If we get any response (even 406 for SSE), server is up
                    return True, elapsed_ms, None
                except:
                    return True, elapsed_ms, None  # Got 404, server is responding
            elif response.status_code in (405, 406):
                # Server is responding; treat as reachable for validation purposes.
                return True, elapsed_ms, None
            else:
                return False, elapsed_ms, f"HTTP {response.status_code}"

    except httpx.ConnectError as e:
        return False, None, f"Connection refused: {str(e)}"
    except httpx.TimeoutException:
        return False, None, "Connection timeout"
    except Exception as e:
        return False, None, str(e)


# Markers an upstream MCP server returns when it accepts the transport
# connection but rejects the request's identity. Reachability (the /health
# probe above) cannot see these — only an authenticated tools/call can.
_AUTH_FAILURE_MARKERS = (
    "authentication is required",
    "missing required claim",
    "unauthorized",
    "invalid token",
    "forbidden",
)


async def probe_authenticated_mcp_tool(
    server,
    definition,
    db,
    tool_name: str,
    base_url: str,
    timeout: float = 10.0,
) -> Tuple[Optional[bool], Optional[str]]:
    """Verify an AUTHENTICATED ``tools/call`` actually succeeds for an auth-gated server.

    Transport reachability does not prove the minted credential is accepted: an
    MCP server can serve ``initialize``/``list_tools`` unauthenticated yet reject
    every ``tools/call`` (Liminal's PlatformAccessService does exactly this — it
    returns "Authentication is required." in the tool payload). This probe mints
    the real auth headers, calls one lightweight read tool, and inspects the
    response for auth-rejection markers.

    Tri-state ``(auth_ok, detail)``:
      - ``(True, None)``    authenticated call succeeded
      - ``(False, detail)`` rejected for auth reasons (definitive)
      - ``(None, detail)``  inconclusive (no header minted / transport error) —
        the caller must NOT downgrade status on ``None``; the reachability check
        already covers genuinely-down servers.
    """
    from datetime import timedelta

    from modules.mcp.auth_minters import mint_auth_headers

    try:
        headers = mint_auth_headers(server, db, definition=definition)
    except Exception as exc:  # minting must never break the health loop
        return None, f"auth header minting failed: {str(exc)[:150]}"

    if "Authorization" not in headers:
        return False, "auth minter produced no Authorization header (missing signing secret or jwt config)"

    try:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(
            base_url, headers=headers, timeout=timedelta(seconds=timeout)
        ) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, {})
                text = "".join(
                    getattr(part, "text", "") for part in (result.content or [])
                ).lower()
                marker = next((m for m in _AUTH_FAILURE_MARKERS if m in text), None)
                if marker:
                    return False, f"'{tool_name}' rejected ({marker}): {text[:180]}"
                if getattr(result, "isError", False):
                    return False, f"'{tool_name}' returned isError: {text[:180] or 'no detail'}"
                return True, None
    except Exception as exc:
        # Transport/protocol error: inconclusive about auth specifically.
        return None, f"auth probe inconclusive ({tool_name}): {str(exc)[:150]}"


async def check_mcp_endpoint(url: str, timeout: float = 5.0) -> Tuple[bool, Optional[str]]:
    """
    Check if the MCP protocol endpoint is responding.

    This is a deeper check than check_server_health - it verifies the /mcp endpoint
    can be connected to (even if we can't do full protocol negotiation without
    establishing a proper MCP session).

    Args:
        url: The MCP server URL (e.g., http://mcp-memory:8080/mcp)
        timeout: Connection timeout in seconds

    Returns:
        Tuple of (available, error_message)
    """
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            # MCP endpoints typically expect POST with specific headers
            # A simple GET or POST will usually return 406 or 415, but any response
            # (vs connection refused/timeout) means the endpoint exists.
            response = await client.post(
                url,
                headers={"Content-Type": "application/json"},
                json={}  # Empty body - will fail protocol but tests connectivity
            )

            # Any response means the endpoint is there
            # Common responses:
            # - 406: Not Acceptable (wrong Accept header for SSE)
            # - 415: Unsupported Media Type
            # - 400: Bad Request (protocol error - but endpoint exists)
            # - 200: Unlikely without proper protocol
            return True, None

    except httpx.ConnectError as e:
        return False, f"MCP endpoint connection refused: {str(e)}"
    except httpx.TimeoutException:
        return False, "MCP endpoint connection timeout"
    except Exception as e:
        return False, f"MCP endpoint check failed: {str(e)}"


async def validate_mcp_server(
    server: MCPServerInstance,
    db: Session,
    attempt_recovery: bool = True,
    check_mcp_protocol: bool = True
) -> MCPServerHealth:
    """
    Validate a single MCP server instance.

    Checks:
    1. Server is reachable via HTTP (/health endpoint)
    2. MCP protocol endpoint is responding (optional, default True)
    3. Tools have been discovered
    4. Minimum tool count is met

    If server is reachable but has 0 tools, attempts tool discovery as recovery.

    Args:
        server: The MCP server instance to validate
        db: Database session
        attempt_recovery: If True, attempt tool discovery when tools are missing
        check_mcp_protocol: If True, also verify the /mcp endpoint responds
    """
    # Get server definition name
    from modules.models import MCPServerDefinition
    definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.id == server.definition_id
    ).first()

    server_name = definition.name if definition else "unknown"
    url = get_runtime_probe_url(definition=definition, runtime_instance=server) or ""

    # Check HTTP health first
    reachable, response_time, error = await check_server_health(url)

    # If HTTP is reachable, also check MCP protocol endpoint
    if reachable and check_mcp_protocol and url:
        mcp_available, mcp_error = await check_mcp_endpoint(url)
        if not mcp_available:
            # Server responds to HTTP but MCP endpoint is not available
            # This is a "partial" health - HTTP ok but MCP not ready
            logger.warning(
                "Server %s HTTP ok but MCP endpoint not responding: %s",
                server_name, mcp_error
            )
            # We still consider it reachable (HTTP works) but note the MCP error
            if error:
                error = f"{error}; {mcp_error}"
            else:
                error = mcp_error
    
    # Count discovered tools
    tool_count = db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.server_instance_id == server.id
    ).count()
    
    # Recovery: If server is reachable but has too few tools, attempt tool discovery
    #
    # Reset/seed is timing-sensitive: MCP containers may be "reachable" before the /mcp protocol
    # endpoint is ready to respond to list_tools. We retry briefly to avoid false negatives.
    min_tools = MINIMUM_TOOL_COUNTS.get(server_name, 1)
    last_discovery_error: Optional[str] = None
    if reachable and tool_count < min_tools and attempt_recovery:
        criticality = get_server_criticality(server_name)
        # Critical servers get a few more attempts since they block tool use platform-wide.
        max_attempts = 6 if criticality == ServerCriticality.CRITICAL else 3
        backoff_seconds = 2.0

        logger.info(
            "Server %s (ID %s) is reachable but has %s tools (expected >= %s). Attempting recovery (attempts=%s)...",
            server_name,
            server.id,
            tool_count,
            min_tools,
            max_attempts,
        )
        try:
            from modules.mcp.tool_discovery import get_tool_discovery_service
            discovery_service = get_tool_discovery_service()

            for attempt in range(1, max_attempts + 1):
                try:
                    result = await discovery_service.discover_and_sync_tools(server.id, force_refresh=True)
                except Exception as e:
                    result = {"success": False, "error": str(e)}
                last_discovery_error = str(result.get("error") or "").strip() or last_discovery_error

                # Re-count tools after each attempt (even on failure; sometimes the DB gets partial writes).
                try:
                    db.expire_all()
                except Exception:
                    pass
                try:
                    tool_count = db.query(MCPDiscoveredTool).filter(
                        MCPDiscoveredTool.server_instance_id == server.id
                    ).count()
                except Exception:
                    tool_count = 0

                if tool_count >= min_tools:
                    logger.info(
                        "Recovery successful for %s: %s tools discovered (attempt %s/%s)",
                        server_name,
                        tool_count,
                        attempt,
                        max_attempts,
                    )
                    break

                # If discovery explicitly reported an error, log it (but keep retrying briefly).
                if isinstance(result, dict) and result.get("success") is False:
                    logger.warning(
                        "Recovery attempt %s/%s for %s did not meet minimum tools (have %s, need %s): %s",
                        attempt,
                        max_attempts,
                        server_name,
                        tool_count,
                        min_tools,
                        result.get("error"),
                    )

                if attempt < max_attempts:
                    await asyncio.sleep(backoff_seconds)
                    backoff_seconds = min(10.0, backoff_seconds * 1.5)

        except Exception as e:
            logger.warning("Recovery attempts failed for %s: %s", server_name, e)
    
    # Check if tool count meets minimum (after potential recovery)
    if reachable and tool_count < min_tools:
        # Include best-effort discovery error details (helps diagnose host header, redirects, DNS, etc.)
        instance_last_error = None
        try:
            instance_last_error = (getattr(server, "last_error", None) or "").strip() or None
        except Exception:
            instance_last_error = None

        extra = last_discovery_error or instance_last_error
        if extra:
            error = f"Only {tool_count} tools discovered (expected >= {min_tools}); discovery_error={extra}"
        else:
            error = f"Only {tool_count} tools discovered (expected >= {min_tools})"
    
    state = evaluate_mcp_state(
        db,
        server,
        definition=definition,
        ecosystem_id=server.ecosystem_id,
        probe_success=reachable,
        probe_error=error,
        tool_count=tool_count,
    )

    return MCPServerHealth(
        server_id=server.id,
        server_name=server_name,
        instance_name=server.instance_name,
        ecosystem_id=server.ecosystem_id,
        url=url,
        reachable=reachable,
        tools_discovered=tool_count,
        criticality=get_server_criticality(server_name),
        runtime_health=state.runtime_health.value,
        tenant_readiness=state.tenant_readiness.value,
        catalog_state=state.catalog_state.value,
        overall_state=state.overall_state.value,
        ready=state.ready,
        error=error,
        response_time_ms=response_time
    )


async def validate_all_mcp_servers(
    db: Session = None,
    ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Validate all MCP servers (or those for a specific ecosystem).
    
    Returns:
        Dict with validation results:
        {
            'success': bool,
            'critical_failures': list[MCPServerHealth],
            'important_failures': list[MCPServerHealth],
            'optional_failures': list[MCPServerHealth],
            'healthy_servers': list[MCPServerHealth],
            'total_servers': int,
            'total_tools': int,
            'summary': str
        }
    """
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True
    
    try:
        # Get all enabled servers
        query = db.query(MCPServerInstance).filter(
            MCPServerInstance.enabled == True
        )
        
        if ecosystem_id is not None:
            # Get servers for this ecosystem OR platform-wide servers
            query = query.filter(
                (MCPServerInstance.ecosystem_id == ecosystem_id) |
                (MCPServerInstance.ecosystem_id == None)
            )
        
        servers = select_effective_runtime_instances(
            query.all(),
            ecosystem_id=ecosystem_id,
        )
        
        if not servers:
            return {
                'success': False,
                'critical_failures': [],
                'important_failures': [],
                'optional_failures': [],
                'healthy_servers': [],
                'total_servers': 0,
                'total_tools': 0,
                'summary': "No MCP servers found in database"
            }
        
        # Validate each server
        tasks = [validate_mcp_server(server, db) for server in servers]
        results = await asyncio.gather(*tasks)
        
        # Categorize results
        critical_failures = []
        important_failures = []
        optional_failures = []
        healthy_servers = []
        total_tools = 0
        
        for health in results:
            total_tools += health.tools_discovered
            
            # Treat a server as "failed" if it is unreachable OR doesn't meet its minimum expected tool count.
            # This keeps the "critical gate" meaningful (e.g., admin with 1 tool isn't actually healthy).
            if not health.ready:
                if health.criticality == ServerCriticality.CRITICAL:
                    critical_failures.append(health)
                elif health.criticality == ServerCriticality.IMPORTANT:
                    important_failures.append(health)
                else:
                    optional_failures.append(health)
            else:
                healthy_servers.append(health)
        
        # Determine overall success
        # Fail if ANY critical server is down
        success = len(critical_failures) == 0
        
        # Build summary
        summary_parts = []
        if critical_failures:
            summary_parts.append(f"CRITICAL: {len(critical_failures)} critical servers failed")
        if important_failures:
            summary_parts.append(f"DEGRADED: {len(important_failures)} important servers failed")
        if optional_failures:
            summary_parts.append(f"WARNING: {len(optional_failures)} optional servers failed")
        
        summary_parts.append(f"OK: {len(healthy_servers)}/{len(servers)} servers healthy")
        summary_parts.append(f"Tools: {total_tools} total discovered")
        
        return {
            'success': success,
            'critical_failures': critical_failures,
            'important_failures': important_failures,
            'optional_failures': optional_failures,
            'healthy_servers': healthy_servers,
            'total_servers': len(servers),
            'total_tools': total_tools,
            'summary': " | ".join(summary_parts)
        }
    
    finally:
        if close_db:
            db.close()


def validate_mcp_servers_sync(
    db: Session = None,
    ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Synchronous wrapper for MCP validation.

    Use this from the reset process where we can't use async.
    Handles the case where we might be called from an async context.
    """
    import concurrent.futures

    def _run_in_new_loop():
        """Run validation in a fresh event loop."""
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(validate_all_mcp_servers(db, ecosystem_id))
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            finally:
                asyncio.set_event_loop(None)
                loop.close()

    # Check if we're in an async context
    try:
        asyncio.get_running_loop()
        has_running_loop = True
    except RuntimeError:
        has_running_loop = False

    if not has_running_loop:
        # No running loop - safe to run directly
        return _run_in_new_loop()
    else:
        # Running loop exists - use thread to avoid nested loop issues
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_run_in_new_loop)
            return future.result(timeout=120)  # 2 minute timeout for validation


def log_validation_results(results: Dict[str, Any], logger_instance=None) -> None:
    """
    Log validation results in a structured format.
    """
    log = logger_instance or logger
    
    log.info("=" * 60)
    log.info("MCP SERVER VALIDATION RESULTS")
    log.info("=" * 60)
    
    # Overall status
    if results['success']:
        log.info("OVERALL STATUS: SUCCESS")
    else:
        log.error("OVERALL STATUS: FAILED")
    
    log.info(f"Summary: {results['summary']}")
    log.info(f"Total Servers: {results['total_servers']}")
    log.info(f"Total Tools Discovered: {results['total_tools']}")
    
    # Critical failures (these block the reset)
    if results['critical_failures']:
        log.error("-" * 40)
        log.error("CRITICAL FAILURES (will block reset):")
        for health in results['critical_failures']:
            log.error(f"  [{health.server_name}] {health.instance_name}")
            log.error(f"    URL: {health.url}")
            log.error(f"    Reachable: {health.reachable}")
            log.error(f"    Tools: {health.tools_discovered}")
            if health.error:
                log.error(f"    Error: {health.error}")
    
    # Important failures (degraded functionality)
    if results['important_failures']:
        log.warning("-" * 40)
        log.warning("IMPORTANT FAILURES (degraded functionality):")
        for health in results['important_failures']:
            log.warning(f"  [{health.server_name}] {health.instance_name}")
            log.warning(f"    URL: {health.url}")
            log.warning(f"    Reachable: {health.reachable}")
            log.warning(f"    Tools: {health.tools_discovered}")
            if health.error:
                log.warning(f"    Error: {health.error}")
    
    # Optional failures
    if results['optional_failures']:
        log.info("-" * 40)
        log.info("OPTIONAL FAILURES (non-critical):")
        for health in results['optional_failures']:
            log.info(f"  [{health.server_name}] {health.instance_name}")
            log.info(f"    Reachable: {health.reachable}, Tools: {health.tools_discovered}")
    
    # Healthy servers
    log.info("-" * 40)
    log.info("HEALTHY SERVERS:")
    for health in results['healthy_servers']:
        log.info(f"  [{health.server_name}] {health.instance_name} - {health.tools_discovered} tools ({health.response_time_ms}ms)")
    
    log.info("=" * 60)


def generate_validation_report(results: Dict[str, Any]) -> str:
    """
    Generate a human-readable validation report.
    """
    lines = [
        "=" * 60,
        "MCP SERVER VALIDATION REPORT",
        "=" * 60,
        "",
        f"Status: {'PASS' if results['success'] else 'FAIL'}",
        f"Summary: {results['summary']}",
        "",
        f"Servers: {results['total_servers']} total",
        f"  - Healthy: {len(results['healthy_servers'])}",
        f"  - Critical failures: {len(results['critical_failures'])}",
        f"  - Important failures: {len(results['important_failures'])}",
        f"  - Optional failures: {len(results['optional_failures'])}",
        "",
        f"Tools: {results['total_tools']} discovered across all servers",
        "",
    ]
    
    if results['critical_failures']:
        lines.extend([
            "CRITICAL FAILURES:",
            "-" * 40,
        ])
        for h in results['critical_failures']:
            lines.append(f"  {h.server_name}: {h.error or 'unreachable'}")
        lines.append("")
    
    if results['important_failures']:
        lines.extend([
            "IMPORTANT FAILURES:",
            "-" * 40,
        ])
        for h in results['important_failures']:
            lines.append(f"  {h.server_name}: {h.error or 'unreachable'}")
        lines.append("")
    
    lines.extend([
        "HEALTHY SERVERS:",
        "-" * 40,
    ])
    for h in results['healthy_servers']:
        lines.append(f"  {h.server_name}: {h.tools_discovered} tools")
    
    lines.extend(["", "=" * 60])
    
    return "\n".join(lines)
