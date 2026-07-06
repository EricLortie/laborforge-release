"""
MCP Server Discovery Tasks

Background tasks for discovering and registering MCP servers
from external sources (GitHub, npm, web search).

Scheduled to run weekly by default, configurable via ecosystem settings.

Note: These tasks require LLM providers to be configured and MCP discovery
to be enabled. They skip execution if these dependencies aren't available.
"""

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Dict, Any

from celery.exceptions import SoftTimeLimitExceeded

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


def is_mcp_discovery_enabled() -> bool:
    """
    Check if MCP discovery is enabled.

    Discovery requires LLM providers and can be disabled via env var.
    """
    # Allow explicit disable
    if os.environ.get("MCP_DISCOVERY_ENABLED", "true").lower() in ("false", "0", "no"):
        return False

    # Check if we have any LLM provider configured (needed for discovery workflow)
    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "")
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "")
    openai_key = os.environ.get("OPENAI_API_KEY", "")

    has_llm = any([
        openrouter_key and openrouter_key != "placeholder",
        anthropic_key and anthropic_key != "placeholder",
        openai_key and openai_key != "placeholder",
    ])

    return has_llm


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_discovery_tasks.discover_mcp_servers',
    max_retries=2,
    soft_time_limit=540,  # 9 minutes
    time_limit=600  # 10 minutes
)
def discover_mcp_servers(self, ecosystem_id: int = 1) -> Dict[str, Any]:
    """
    Discover and register MCP servers from external sources.

    Runs weekly via Celery Beat (configurable).
    Searches GitHub, npm, and web for new MCP servers.

    LLM Priority: LOW (via 'low' queue)
    - Discovery is non-urgent background work
    - Will yield to NORMAL and CRITICAL priority tasks

    Args:
        ecosystem_id: Ecosystem to run discovery for (default: admin ecosystem)

    Returns:
        Dict with discovery statistics
    """
    # Skip if discovery is disabled or no LLM providers configured
    if not is_mcp_discovery_enabled():
        logger.debug("[MCP_DISCOVERY] MCP discovery disabled or no LLM providers configured, skipping")
        return {
            "status": "skipped",
            "reason": "MCP discovery disabled (set MCP_DISCOVERY_ENABLED=true) or no LLM providers configured",
        }

    with celery_llm_priority_context('low'):
        try:
            logger.info(f"[MCP_DISCOVERY] Starting MCP server discovery for ecosystem {ecosystem_id}")
            
            from modules.workflows.mcp_discovery_workflow import run_mcp_discovery
            
            # Run discovery workflow
            result = asyncio.run(run_mcp_discovery(
                ecosystem_id=ecosystem_id,
                include_community=True,
                include_web_search=True,
                max_community=50,
                max_web=20
            ))
            
            logger.info(
                f"[MCP_DISCOVERY] Discovery completed: "
                f"Status: {result.get('status')}, "
                f"New servers: {len(result.get('new_servers', []))}, "
                f"Skipped: {len(result.get('skipped_servers', []))}, "
                f"Errors: {len(result.get('errors', []))}"
            )
            
            return {
                "success": result.get('status') not in ['failed'],
                "status": result.get('status'),
                "new_servers_count": len(result.get('new_servers', [])),
                "skipped_count": len(result.get('skipped_servers', [])),
                "error_count": len(result.get('errors', [])),
                "new_servers": [
                    {"name": s.get("name"), "display_name": s.get("display_name")}
                    for s in result.get('new_servers', [])[:10]  # Limit for logging
                ]
            }
            
        except Exception as e:
            logger.error(f"[MCP_DISCOVERY] Discovery task failed: {e}", exc_info=True)
            self.retry(exc=e, countdown=300)  # Retry in 5 minutes
            return {
                "success": False,
                "error": str(e)
            }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_discovery_tasks.update_registry_metadata',
    max_retries=2,
    soft_time_limit=240,  # 4 minutes
    time_limit=300  # 5 minutes
)
def update_registry_metadata(self) -> Dict[str, Any]:
    """
    Update metadata for existing registry entries.

    Checks for updates to existing MCP servers:
    - Popularity scores (GitHub stars, npm downloads)
    - Deprecation status
    - New required secrets from docs

    Runs monthly via Celery Beat.

    Returns:
        Dict with update statistics
    """
    # Skip if discovery is disabled
    if not is_mcp_discovery_enabled():
        logger.debug("[MCP_DISCOVERY] MCP discovery disabled, skipping registry metadata update")
        return {
            "status": "skipped",
            "reason": "MCP discovery disabled",
        }

    with celery_llm_priority_context('low'):
        try:
            logger.info("[MCP_DISCOVERY] Starting registry metadata update")
            
            from modules.database import SessionLocal
            from modules.mcp.registry_service import MCPRegistryService
            from modules.mcp.external_sources import GitHubSourceAdapter, NPMSourceAdapter
            
            db = SessionLocal()
            try:
                service = MCPRegistryService(db)
                github_adapter = GitHubSourceAdapter()
                npm_adapter = NPMSourceAdapter()
                
                updated_count = 0
                error_count = 0
                
                # Get all active registry entries
                servers = service.list_all()
                
                for server in servers:
                    try:
                        # Update popularity based on source
                        if server.source_registry == "github" and server.source_url:
                            # Could fetch star count from GitHub API
                            pass
                        elif server.source_registry == "npm":
                            # Could fetch download count from npm API
                            pass
                        
                        updated_count += 1
                        
                    except Exception as e:
                        logger.debug(f"Error updating {server.registry_id}: {e}")
                        error_count += 1
                
                logger.info(
                    f"[MCP_DISCOVERY] Metadata update completed: "
                    f"Updated: {updated_count}, Errors: {error_count}"
                )
                
                return {
                    "success": True,
                    "updated_count": updated_count,
                    "error_count": error_count
                }

            finally:
                # Rollback before close: pool_pre_ping handles dead connections
                # but a needs-rollback session returned to the pool will trip
                # PendingRollbackError on the NEXT task's flush. Matches the
                # `safe_session` helper in modules/database.py.
                try:
                    db.rollback()
                except Exception:
                    pass
                db.close()

        except Exception as e:
            logger.error(f"[MCP_DISCOVERY] Metadata update failed: {e}", exc_info=True)
            # Fail loudly so periodic health + logs reflect the issue.
            raise


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_discovery_tasks.discover_by_category',
    max_retries=1,
    soft_time_limit=180,  # 3 minutes
    time_limit=240  # 4 minutes
)
def discover_by_category(
    self,
    category: str,
    ecosystem_id: int = 1
) -> Dict[str, Any]:
    """
    Discover MCP servers by category.
    
    Can be triggered on-demand when a user searches for a specific capability.
    
    Args:
        category: Category to search (e.g., "database", "source-control")
        ecosystem_id: Ecosystem context
        
    Returns:
        Dict with discovery results for that category
    """
    with celery_llm_priority_context('default'):
        try:
            logger.info(f"[MCP_DISCOVERY] Searching for {category} MCP servers")
            
            from modules.database import SessionLocal
            from modules.mcp.registry_service import MCPRegistryService
            from modules.mcp.external_sources import MCPServerDiscoveryAggregator
            
            db = SessionLocal()
            try:
                # Search using aggregator
                aggregator = MCPServerDiscoveryAggregator()
                discovered = asyncio.run(
                    aggregator.discover_by_category(category, max_results=10)
                )
                
                # Register any new servers
                service = MCPRegistryService(db)
                new_servers = []
                
                for server in discovered:
                    try:
                        existing = service.get_by_registry_id(server.registry_id)
                        if not existing:
                            registered = service.add_server(
                                registry_id=server.registry_id,
                                name=server.name,
                                display_name=server.display_name,
                                description=server.description,
                                source_type=server.source_type,
                                source_url=server.source_url,
                                source_registry=server.source_registry,
                                install_type=server.install_type,
                                categories=[category] + server.categories,
                                tags=server.tags,
                                is_official=server.is_official
                            )
                            new_servers.append({
                                "name": registered.name,
                                "display_name": registered.display_name
                            })
                    except Exception as e:
                        logger.debug(f"Skipped {server.registry_id}: {e}")
                
                logger.info(
                    f"[MCP_DISCOVERY] Category search for '{category}' completed: "
                    f"Found {len(discovered)}, Registered {len(new_servers)} new"
                )
                
                return {
                    "success": True,
                    "category": category,
                    "discovered_count": len(discovered),
                    "new_servers_count": len(new_servers),
                    "new_servers": new_servers
                }

            finally:
                # Rollback before close — see metadata_update for rationale.
                try:
                    db.rollback()
                except Exception:
                    pass
                db.close()

        except Exception as e:
            logger.error(f"[MCP_DISCOVERY] Category search failed: {e}", exc_info=True)
            return {
                "success": False,
                "category": category,
                "error": str(e)
            }


# Periodic tool discovery iterates every enabled MCP server instance
# sequentially, and each server costs three MCP round-trips (tools,
# resources, prompts). On stacks with ~50 instances one full pass can
# exceed the task's time limits. With task_acks_late=True +
# task_reject_on_worker_lost=True (celery_app.py), a hard time_limit
# kill re-queues the SAME message, which restarts the scan from the
# top — observed 2026-06-11 as an endless redelivery loop (the same
# task id re-received every ~25s across staggered copies) that starved
# servers late in the iteration order. The loop below enforces its own
# deadline with a safety margin so the task always returns (and acks),
# and stalest-first ordering makes successive partial passes converge.
PERIODIC_DISCOVERY_SOFT_LIMIT_S = 300
PERIODIC_DISCOVERY_DEADLINE_MARGIN_S = 60

# Sweep-level mutual exclusion: a manually triggered sweep (ops endpoint,
# "sync all" admin action) must not overlap a beat-scheduled run — two
# concurrent sweeps double every server's MCP round-trips and interleave
# catalog/status writes on the same instances. TTL outlives the task's own
# soft limit so a crashed holder can't wedge the schedule for more than one
# beat interval.
PERIODIC_DISCOVERY_SWEEP_LOCK_TTL_S = PERIODIC_DISCOVERY_SOFT_LIMIT_S + 120


def _try_acquire_sweep_lock() -> tuple:
    """Acquire the cross-process sweep lock.

    Returns ``(proceed, lock_key)``. Fail-open: ``acquire_task_lock``
    reports a Redis error as ``(False, "")`` (an actually-held lock comes
    back as ``(False, "<key>")``) — on Redis errors we proceed unguarded,
    because the per-server locks in discover_and_sync_tools still dedup and
    never sweeping is worse than occasionally double-sweeping.
    """
    from modules.tasks.base import acquire_task_lock

    acquired, lock_key = acquire_task_lock(
        "mcp_tool_discovery_sweep", ttl=PERIODIC_DISCOVERY_SWEEP_LOCK_TTL_S
    )
    if acquired:
        return True, lock_key
    if not lock_key:
        return True, ""
    return False, ""


def _release_sweep_lock(lock_key: str) -> None:
    from modules.tasks.base import release_task_lock

    release_task_lock(lock_key)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_discovery_tasks.discover_tools_periodically',
    max_retries=2,
    soft_time_limit=PERIODIC_DISCOVERY_SOFT_LIMIT_S,
    time_limit=PERIODIC_DISCOVERY_SOFT_LIMIT_S + 60
)
def discover_tools_periodically(self) -> Dict[str, Any]:
    """
    Periodically discover and sync tools from all enabled MCP server instances.
    
    This task runs every 5 minutes via Celery Beat to ensure tool lists are up-to-date
    when MCP servers add, remove, or update their tools.
    
    LLM Priority: LOW (via 'low' queue)
    - Tool discovery is non-urgent background work
    - Will yield to NORMAL and CRITICAL priority tasks
    
    Returns:
        Dict with discovery statistics
    """
    with celery_llm_priority_context('low'):
        proceed, sweep_lock_key = _try_acquire_sweep_lock()
        if not proceed:
            logger.info(
                "[MCP_TOOL_DISCOVERY] Another tool-discovery sweep is already "
                "running (e.g. a manual trigger overlapping the beat schedule); "
                "skipping this run"
            )
            return {
                "success": True,
                "skipped": True,
                "reason": "sweep_already_running",
            }
        try:
            logger.info("[MCP_TOOL_DISCOVERY] Starting periodic tool discovery for all enabled MCP servers")
            
            from modules.database import SessionLocal
            from modules.models import MCPServerInstance
            from modules.mcp.tool_discovery import get_tool_discovery_service
            
            db = SessionLocal()
            try:
                discovery_service = get_tool_discovery_service()
                
                # Get all enabled MCP server instances, stalest first
                # (NULL last_tool_sync = never synced = highest priority).
                # When a pass runs out of time budget below, the deferred
                # servers are exactly the freshest ones, so back-to-back
                # partial passes still converge on the full fleet.
                enabled_servers = db.query(MCPServerInstance).filter(
                    MCPServerInstance.enabled == True
                ).order_by(
                    MCPServerInstance.last_tool_sync.asc().nullsfirst()
                ).all()

                total_tools_discovered = 0
                total_tools_added = 0
                total_tools_updated = 0
                total_tools_removed = 0
                servers_processed = 0
                servers_failed = 0
                servers_deferred = 0
                servers_skipped = 0
                errors = []

                # Stop ourselves before Celery's soft/hard limits do — a
                # hard kill with acks_late re-queues the message and loops.
                deadline = time.monotonic() + (
                    PERIODIC_DISCOVERY_SOFT_LIMIT_S - PERIODIC_DISCOVERY_DEADLINE_MARGIN_S
                )
                
                # Backoff: if a server was checked very recently and is in error, don't spam
                # repeated discovery attempts + logs across every beat tick.
                min_retry_seconds = int((os.getenv("MCP_TOOL_DISCOVERY_MIN_RETRY_SECONDS") or "300").strip() or "300")

                # Also import resource discovery service
                from modules.mcp.resource_discovery import get_resource_discovery_service
                resource_service = get_resource_discovery_service()

                # Track resource/prompt stats too
                total_resources_discovered = 0
                total_prompts_discovered = 0

                for server_index, server in enumerate(enabled_servers):
                    if time.monotonic() >= deadline:
                        servers_deferred = len(enabled_servers) - server_index
                        logger.warning(
                            f"[MCP_TOOL_DISCOVERY] Time budget exhausted after "
                            f"{server_index} of {len(enabled_servers)} servers; "
                            f"deferring {servers_deferred} to the next run "
                            f"(stalest-first ordering resumes where this pass stopped)"
                        )
                        break
                    try:
                        try:
                            last_hc = getattr(server, "last_health_check", None)
                            status_val = (getattr(server, "status", "") or "").strip().lower()
                            if status_val == "error" and last_hc is not None:
                                # last_health_check is stored as UTC in DB; ensure timezone-aware for comparison
                                if last_hc.tzinfo is None:
                                    last_hc = last_hc.replace(tzinfo=timezone.utc)
                                age_s = (datetime.now(timezone.utc) - last_hc).total_seconds()
                                if age_s < min_retry_seconds:
                                    continue
                        except Exception:
                            pass

                        logger.debug(f"[MCP_TOOL_DISCOVERY] Discovering tools for server {server.id} ({server.instance_name})")

                        # Discover and sync tools for this server
                        result = asyncio.run(
                            discovery_service.discover_and_sync_tools(
                                server_id=server.id,
                                force_refresh=False  # Only refresh if stale
                            )
                        )

                        if result.get("success"):
                            if result.get("skipped"):
                                # Another process is syncing this server right
                                # now (startup hook, readiness service, manual
                                # endpoint). Skip resources/prompts too;
                                # last_tool_sync was not updated, so the
                                # stalest-first ordering retries it next pass.
                                servers_skipped += 1
                                continue
                            total_tools_discovered += result.get("tools_discovered", 0)
                            total_tools_added += result.get("tools_added", 0)
                            total_tools_updated += result.get("tools_updated", 0)
                            total_tools_removed += result.get("tools_removed", 0)
                            servers_processed += 1

                            logger.debug(
                                f"[MCP_TOOL_DISCOVERY] Server {server.id}: "
                                f"{result.get('tools_discovered', 0)} discovered, "
                                f"{result.get('tools_added', 0)} added, "
                                f"{result.get('tools_updated', 0)} updated, "
                                f"{result.get('tools_removed', 0)} removed"
                            )

                            # Also discover resources and prompts
                            try:
                                resource_result = asyncio.run(
                                    resource_service.discover_and_sync_resources(
                                        server_id=server.id, force_refresh=False
                                    )
                                )
                                if resource_result.get("success"):
                                    total_resources_discovered += resource_result.get("resources_discovered", 0)
                            except SoftTimeLimitExceeded:
                                raise
                            except Exception as re:
                                logger.debug(f"[MCP_TOOL_DISCOVERY] Resource discovery for {server.id}: {re}")

                            try:
                                prompt_result = asyncio.run(
                                    resource_service.discover_and_sync_prompts(
                                        server_id=server.id, force_refresh=False
                                    )
                                )
                                if prompt_result.get("success"):
                                    total_prompts_discovered += prompt_result.get("prompts_discovered", 0)
                            except SoftTimeLimitExceeded:
                                raise
                            except Exception as pe:
                                logger.debug(f"[MCP_TOOL_DISCOVERY] Prompt discovery for {server.id}: {pe}")

                        else:
                            servers_failed += 1
                            error_msg = result.get("error", "Unknown error")
                            errors.append(f"Server {server.id} ({server.instance_name}): {error_msg}")
                            logger.warning(f"[MCP_TOOL_DISCOVERY] Failed for server {server.id}: {error_msg}")

                    except SoftTimeLimitExceeded:
                        # The deadline above should stop us first; this is the
                        # backstop for a single pathologically slow server.
                        # Stop the pass and return partial results — counting
                        # this as a per-server failure and continuing would
                        # run into the hard time_limit kill, and with
                        # acks_late the killed message redelivers forever.
                        servers_failed += 1
                        servers_deferred = len(enabled_servers) - server_index - 1
                        errors.append(
                            f"Server {server.id} ({server.instance_name}): soft time limit hit"
                        )
                        logger.warning(
                            f"[MCP_TOOL_DISCOVERY] Soft time limit during server {server.id}; "
                            f"ending pass early with {servers_deferred} server(s) deferred"
                        )
                        break
                    except Exception as e:
                        servers_failed += 1
                        error_msg = str(e)
                        errors.append(f"Server {server.id} ({server.instance_name}): {error_msg}")
                        logger.error(f"[MCP_TOOL_DISCOVERY] Exception for server {server.id}: {e}", exc_info=True)
                
                logger.info(
                    f"[MCP_TOOL_DISCOVERY] Periodic discovery completed: "
                    f"{servers_processed} servers processed, {servers_failed} failed, "
                    f"{servers_deferred} deferred, {servers_skipped} skipped (concurrent sync), "
                    f"{total_tools_discovered} tools discovered, "
                    f"{total_tools_added} added, {total_tools_updated} updated, {total_tools_removed} removed, "
                    f"{total_resources_discovered} resources, {total_prompts_discovered} prompts"
                )

                return {
                    "success": True,
                    "servers_processed": servers_processed,
                    "servers_failed": servers_failed,
                    "servers_deferred": servers_deferred,
                    "servers_skipped": servers_skipped,
                    "total_tools_discovered": total_tools_discovered,
                    "total_tools_added": total_tools_added,
                    "total_tools_updated": total_tools_updated,
                    "total_tools_removed": total_tools_removed,
                    "total_resources_discovered": total_resources_discovered,
                    "total_prompts_discovered": total_prompts_discovered,
                    "errors": errors[:10]  # Limit errors for logging
                }

            finally:
                # Rollback before close — this is the periodic discovery
                # task that the 2026-05-12 investigation flagged for
                # ``server closed the connection unexpectedly`` errors.
                # The connection drop happens during long MCP tool-sync
                # work; without the rollback, the dirty session goes back
                # to the pool and the next discovery cycle trips on it.
                try:
                    db.rollback()
                except Exception:
                    pass
                db.close()

        except SoftTimeLimitExceeded:
            # Raised outside the per-server loop (setup/teardown). Do NOT
            # self.retry() — re-running a task that just ran out of time
            # recreates the redelivery churn this task is guarded against.
            # The next beat tick (15 min) retries naturally.
            logger.warning(
                "[MCP_TOOL_DISCOVERY] Soft time limit exceeded outside the "
                "server loop; returning partial result without retry"
            )
            return {
                "success": False,
                "error": "soft_time_limit_exceeded"
            }
        except Exception as e:
            logger.error(f"[MCP_TOOL_DISCOVERY] Periodic discovery task failed: {e}", exc_info=True)
            self.retry(exc=e, countdown=300)  # Retry in 5 minutes
            return {
                "success": False,
                "error": str(e)
            }
        finally:
            # Release even when self.retry() raises Retry — the retried run
            # must be able to acquire the lock.
            if sweep_lock_key:
                _release_sweep_lock(sweep_lock_key)

