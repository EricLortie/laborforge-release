"""
MCP Background Sync Task

Periodically discovers tools from all enabled MCP servers
to keep the tool registry up-to-date.

Features:
- Scheduled tool discovery for all enabled servers
- Configurable sync interval
- Error handling and retry logic
- Graceful startup and shutdown
- Concurrent discovery with timeout limits
- Skips unreachable servers during startup to avoid blocking
"""

import asyncio
import json
import logging
import os
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, List, Tuple
from uuid import uuid4
from sqlalchemy.orm import Session

from modules.models import MCPServerInstance
from modules.database import SessionLocal
from modules.mcp.tool_discovery import get_tool_discovery_service
from modules.mcp.constants import MCPTimeouts, SKIP_ON_STARTUP_STATUSES

logger = logging.getLogger(__name__)
_SNAPSHOT_PATH = Path("data/runtime/mcp_background_sync.json")

# Single-leader election across uvicorn workers.
# ``start_background_sync()`` runs in EVERY uvicorn worker (runtime/api.py
# :_init_mcp). Without a gate, all N workers (prod runs 6) each ran an
# independent full-fleet discovery loop against the same MCP servers, N-fold
# multiplying the periodic enumeration of every server's tool catalog. Only the
# worker that holds this Redis lease runs the discovery passes; the rest idle as
# followers and take over within ~lease-TTL if the leader dies. Fail-open: with
# no Redis (dev) or on a Redis error, a worker acts as leader — the per-server
# resync floor (MCPTimeouts.TOOL_RESYNC_MIN_INTERVAL) keeps any resulting
# duplicate work cheap, so correctness never depends on Redis being up.
_LEADER_LOCK_KEY = "mcp:background_sync:leader"
_LEADER_LEASE_TTL_SECONDS = 180
_LEADER_RENEW_CHUNK_SECONDS = 60
_LEADER_FOLLOWER_POLL_SECONDS = 90

# In dev compose the API regularly becomes healthy before MCP containers
# finish starting (observed 2026-06-11: the startup pass probed mcp-memory
# 39s before the container was up, marked it status=error, and the next
# full pass was an hour away). When a pass leaves servers failed or
# skipped, re-run shortly instead of sleeping the full interval — a small
# per-process budget so a permanently-down server can't turn the hourly
# loop into a 2-minute hammer.
QUICK_RETRY_ATTEMPTS = 3
QUICK_RETRY_DELAY_SECONDS = 120


class MCPBackgroundSync:
    """
    Background task for periodic MCP tool discovery.
    
    This task runs continuously, discovering tools from all enabled
    MCP servers at configurable intervals.
    
    Usage:
        sync = MCPBackgroundSync(sync_interval_minutes=60)
        await sync.start()
        # ... application runs ...
        await sync.stop()
    """
    
    def __init__(self, sync_interval_minutes: int = 60):
        """
        Initialize the background sync task.
        
        Args:
            sync_interval_minutes: Minutes between sync runs (default: 60)
        """
        self.sync_interval = timedelta(minutes=sync_interval_minutes)
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self.discovery_service = get_tool_discovery_service()
        # Unique per-process identity for the cross-worker leader lease.
        self._leader_token = f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
        self._is_leader = False
        self._phase = "idle"
        self._last_run_started_at: Optional[datetime] = None
        self._last_run_completed_at: Optional[datetime] = None
        self._last_summary: Dict[str, Any] = {
            "status": "idle",
            "is_startup": False,
            "success_count": 0,
            "fail_count": 0,
            "skipped_count": 0,
        }
        
        logger.info(
            "MCPBackgroundSync initialized with interval=%d minutes",
            sync_interval_minutes
        )
        self._hydrate_from_disk()

    def _snapshot_payload(self) -> Dict[str, Any]:
        return {
            "phase": self._phase,
            "running": self._running,
            "last_run_started_at": self._last_run_started_at.isoformat() if self._last_run_started_at else None,
            "last_run_completed_at": self._last_run_completed_at.isoformat() if self._last_run_completed_at else None,
            **self._last_summary,
        }

    @staticmethod
    def _parse_dt(value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None

    def _hydrate_from_disk(self) -> None:
        try:
            if not _SNAPSHOT_PATH.exists():
                return
            payload = json.loads(_SNAPSHOT_PATH.read_text(encoding="utf-8"))
            self._phase = payload.get("phase", self._phase)
            # NOTE: `_running` is intentionally NOT hydrated from disk. It
            # tracks whether *this* process has started its sync loop —
            # process-local state. Restoring it from a snapshot that the
            # previous process left behind (because it was killed before
            # `stop()` could write `running=false`) causes a spurious
            # "MCPBackgroundSync already running" warning on every fresh
            # startup. Always begin with `_running=False`; `start()` flips it.
            self._last_run_started_at = self._parse_dt(payload.get("last_run_started_at"))
            self._last_run_completed_at = self._parse_dt(payload.get("last_run_completed_at"))
            self._last_summary = {
                **self._last_summary,
                **{k: v for k, v in payload.items() if k not in {
                    "phase",
                    "running",
                    "last_run_started_at",
                    "last_run_completed_at",
                }},
            }
        except Exception as exc:
            logger.debug("Failed to hydrate MCP background sync snapshot: %s", exc)

    def _persist_snapshot(self) -> None:
        try:
            _SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
            _SNAPSHOT_PATH.write_text(
                json.dumps(self._snapshot_payload(), indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.debug("Failed to persist MCP background sync snapshot: %s", exc)

    def snapshot(self) -> Dict[str, Any]:
        """Return current control-plane warmup state."""
        if self._phase == "idle" and self._last_run_started_at is None and _SNAPSHOT_PATH.exists():
            self._hydrate_from_disk()
        return self._snapshot_payload()
    
    async def start(self):
        """Start the background sync task."""
        if self._running:
            logger.warning("MCPBackgroundSync already running")
            return
        
        self._running = True
        self._phase = "starting"
        self._last_summary = {
            **self._last_summary,
            "status": "starting",
            "is_startup": True,
        }
        self._persist_snapshot()
        self._task = asyncio.create_task(self._sync_loop())
        logger.info("MCPBackgroundSync started")
    
    async def stop(self):
        """Stop the background sync task gracefully."""
        logger.info("Stopping MCPBackgroundSync...")
        self._running = False
        self._phase = "stopping"
        self._last_summary = {
            **self._last_summary,
            "status": "stopping",
        }
        self._persist_snapshot()
        
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

        # Free the leader lease on graceful shutdown so a surviving worker
        # picks up the loop without waiting for the lease to expire.
        if self._is_leader:
            self._release_leadership()
            self._is_leader = False

        logger.info("MCPBackgroundSync stopped")
        self._phase = "stopped"
        self._last_summary = {
            **self._last_summary,
            "status": "stopped",
        }
        self._persist_snapshot()

    # ------------------------------------------------------------------
    # Single-leader election (cross-worker)
    # ------------------------------------------------------------------
    def _acquire_or_renew_leadership(self) -> bool:
        """Return True if THIS process should run the discovery loop.

        Acquires the Redis lease if free, or renews it if we already hold it.
        Returns False when another worker holds it. Fail-open: if Redis is
        unavailable or errors, returns True so a Redis-less/dev stack still
        syncs — the per-server resync floor keeps duplicate work cheap.
        """
        try:
            from modules.cache_manager import cache_manager

            client = getattr(cache_manager, "redis_client", None)
            if client is None:
                return True

            token = self._leader_token
            if client.set(_LEADER_LOCK_KEY, token, nx=True, ex=_LEADER_LEASE_TTL_SECONDS):
                return True

            current = client.get(_LEADER_LOCK_KEY)
            if isinstance(current, bytes):
                current = current.decode("utf-8", errors="replace")
            if current == token:
                # We still hold it — extend the lease.
                client.set(_LEADER_LOCK_KEY, token, ex=_LEADER_LEASE_TTL_SECONDS)
                return True
            return False
        except Exception:
            # Redis hiccup: don't let it stop discovery entirely.
            return True

    def _release_leadership(self) -> None:
        """Delete the lease, but only if we still own it (token-checked so a
        slow former-leader can't stomp a lease a new leader just took)."""
        try:
            from modules.cache_manager import cache_manager

            client = getattr(cache_manager, "redis_client", None)
            if client is None:
                return
            current = client.get(_LEADER_LOCK_KEY)
            if isinstance(current, bytes):
                current = current.decode("utf-8", errors="replace")
            if current == self._leader_token:
                client.delete(_LEADER_LOCK_KEY)
        except Exception:
            pass

    async def _sleep_holding_leadership(self, seconds: float) -> None:
        """Sleep in short chunks, renewing the leader lease each chunk so a long
        (e.g. 60-minute) inter-sync sleep never lets the lease lapse. Returns
        early if leadership is lost or the loop is stopping, so the caller
        re-evaluates promptly."""
        remaining = max(0.0, float(seconds))
        while remaining > 0 and self._running:
            chunk = min(_LEADER_RENEW_CHUNK_SECONDS, remaining)
            await asyncio.sleep(chunk)
            remaining -= chunk
            if not self._running:
                return
            if not self._acquire_or_renew_leadership():
                self._is_leader = False
                return

    async def _sync_loop(self):
        """Main sync loop - runs continuously until stopped."""
        # Startup delay: avoid false "server unreachable" warnings during docker-compose restarts.
        #
        # In dev, the API container commonly becomes healthy before MCP containers are attached
        # to the network (e.g., mcp-admin depends_on api health). A short delay prevents
        # noisy, misleading "DNS lookup failed" / "connection refused" logs.
        delay_s = int(os.getenv("MCP_BACKGROUND_SYNC_STARTUP_DELAY_SECONDS", "15").strip() or "15")
        delay_s = max(0, min(delay_s, 300))
        if delay_s:
            self._phase = "startup_delay"
            self._last_summary = {
                **self._last_summary,
                "status": "startup_delay",
                "is_startup": True,
            }
            self._persist_snapshot()
            logger.info("MCPBackgroundSync startup delay: %ss", delay_s)
            await asyncio.sleep(delay_s)

        first_run = True
        quick_retry_remaining = QUICK_RETRY_ATTEMPTS
        was_leader = False
        while self._running:
            # Single-leader gate: only the worker holding the lease runs
            # discovery passes. Followers idle-poll and take over if the
            # leader dies (lease expiry).
            if not self._acquire_or_renew_leadership():
                if was_leader:
                    logger.info("MCPBackgroundSync: lost leadership; standing by as follower")
                    was_leader = False
                self._is_leader = False
                # Reflect the leader's progress (it writes the shared snapshot
                # file) so the control-plane view is consistent on any worker.
                self._hydrate_from_disk()
                if self._phase != "standby":
                    self._phase = "standby"
                await asyncio.sleep(_LEADER_FOLLOWER_POLL_SECONDS)
                continue

            if not was_leader:
                logger.info("MCPBackgroundSync: elected leader (token=%s)", self._leader_token)
                was_leader = True
            self._is_leader = True

            try:
                # First run uses startup mode: shorter timeouts, skip error servers
                self._phase = "warming" if first_run else "syncing"
                self._last_summary = {
                    **self._last_summary,
                    "status": self._phase,
                    "is_startup": first_run,
                }
                self._persist_snapshot()
                await self._sync_all_servers(is_startup=first_run)
                first_run = False
            except asyncio.CancelledError:
                break
            except Exception as e:
                self._phase = "degraded"
                self._last_summary = {
                    **self._last_summary,
                    "status": "degraded",
                    "is_startup": first_run,
                    "error": str(e),
                }
                self._persist_snapshot()
                logger.error(
                    "Error in MCP background sync loop: %s",
                    str(e),
                    exc_info=True
                )

            # Wait for next sync interval. If the pass left servers failed
            # (unreachable mid-start) or skipped (startup mode excludes
            # error-status servers), re-run soon — full sync_interval waits
            # are how a tool list went stale for an hour after a container
            # rebuild. Retried passes run with is_startup=False, so
            # error-status servers are included. The sleep renews the leader
            # lease in chunks so a long inter-sync wait doesn't drop it.
            if self._running:
                unconverged = int(self._last_summary.get("fail_count") or 0) + int(
                    self._last_summary.get("skipped_count") or 0
                )
                if unconverged > 0 and quick_retry_remaining > 0:
                    quick_retry_remaining -= 1
                    logger.info(
                        "MCPBackgroundSync: %d server(s) not converged; quick retry in %ss "
                        "(%d retry attempt(s) left)",
                        unconverged,
                        QUICK_RETRY_DELAY_SECONDS,
                        quick_retry_remaining,
                    )
                    await self._sleep_holding_leadership(QUICK_RETRY_DELAY_SECONDS)
                else:
                    await self._sleep_holding_leadership(self.sync_interval.total_seconds())

    async def _sync_single_server(
        self, server_id: int, force_refresh: bool = False
    ) -> Tuple[int, bool, Optional[str]]:
        """
        Sync a single server. Returns (server_id, success, error_message).
        """
        try:
            result = await self.discovery_service.discover_and_sync_tools(
                server_id=server_id,
                force_refresh=force_refresh
            )
            if result.get("success"):
                if result.get("skipped"):
                    # Fresh (resync floor) or a concurrent sync holds the lock.
                    # Counts as converged, but it wasn't actually re-enumerated.
                    logger.debug(
                        "Skipped server %d: %s",
                        server_id,
                        result.get("reason", "already in progress"),
                    )
                    return (server_id, True, None)
                logger.info(
                    "Synced server %d: discovered=%d, added=%d, updated=%d, removed=%d",
                    server_id,
                    result.get("tools_discovered", 0),
                    result.get("tools_added", 0),
                    result.get("tools_updated", 0),
                    result.get("tools_removed", 0)
                )
                return (server_id, True, None)
            else:
                error = result.get("error", "Unknown error")
                logger.warning("Failed to sync server %d: %s", server_id, error)
                return (server_id, False, error)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Error syncing server %d: %s", server_id, str(e))
            return (server_id, False, str(e))

    async def _sync_all_servers(self, is_startup: bool = False):
        """
        Discover tools from all enabled MCP servers.

        Args:
            is_startup: If True, uses shorter timeouts and skips servers
                       already in error state to avoid blocking startup.
        """
        try:
            self._last_run_started_at = datetime.now(timezone.utc)
            self._persist_snapshot()
            # Get all enabled MCP servers, optionally filtering out error servers at startup
            session = SessionLocal()
            try:
                query = session.query(MCPServerInstance).filter(
                    MCPServerInstance.enabled == True
                )

                # At startup, skip servers in error/disabled/stopped states to avoid
                # wasting time on servers that won't respond (different environments, etc.)
                if is_startup:
                    query = query.filter(~MCPServerInstance.status.in_(SKIP_ON_STARTUP_STATUSES))

                servers = query.all()
                server_ids = [server.id for server in servers]

                # Also get count of skipped servers for logging
                if is_startup:
                    error_count = session.query(MCPServerInstance).filter(
                        MCPServerInstance.enabled == True,
                        MCPServerInstance.status.in_(SKIP_ON_STARTUP_STATUSES)
                    ).count()
                else:
                    error_count = 0
            finally:
                session.close()

            if not server_ids:
                logger.debug("No enabled MCP servers to sync")
                self._last_run_completed_at = datetime.now(timezone.utc)
                self._phase = "ready"
                self._last_summary = {
                    "status": "ready",
                    "is_startup": is_startup,
                    "success_count": 0,
                    "fail_count": 0,
                    "skipped_count": error_count,
                }
                self._persist_snapshot()
                return

            skip_msg = f" (skipping {error_count} in error state)" if error_count else ""
            logger.info(
                "Starting MCP tool discovery for %d enabled servers%s",
                len(server_ids),
                skip_msg
            )

            # Use concurrent discovery with overall time limit.
            # At startup: a shorter total timeout to avoid blocking boot.
            # Background sync: the long-form timeout. Both come from
            # `MCPTimeouts` so they can be tuned via env var
            # (MCP_BACKGROUND_SYNC_TOTAL_TIMEOUT / MCP_STARTUP_SYNC_TOTAL_TIMEOUT)
            # without code changes. The previous inline 300.0 here drifted
            # from the centralized constant set.
            total_timeout = (
                MCPTimeouts.STARTUP_SYNC_TOTAL
                if is_startup
                else MCPTimeouts.BACKGROUND_SYNC_TOTAL
            )

            # Create tasks for all servers
            tasks = [
                asyncio.create_task(self._sync_single_server(sid, force_refresh=False))
                for sid in server_ids
            ]

            # Wait for all with timeout
            try:
                results = await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True),
                    timeout=total_timeout
                )
            except asyncio.TimeoutError:
                # Cancel remaining tasks
                for task in tasks:
                    if not task.done():
                        task.cancel()
                logger.warning(
                    "MCP sync timed out after %.1fs - some servers not synced",
                    total_timeout
                )
                # Collect results from completed tasks
                results = []
                for task in tasks:
                    if task.done() and not task.cancelled():
                        try:
                            results.append(task.result())
                        except Exception:
                            pass

            # Count results
            success_count = 0
            fail_count = 0
            for r in results:
                if isinstance(r, tuple) and len(r) == 3:
                    if r[1]:  # success
                        success_count += 1
                    else:
                        fail_count += 1
                elif isinstance(r, Exception):
                    fail_count += 1

            logger.info(
                "MCP tool discovery complete: %d succeeded, %d failed, %d skipped",
                success_count,
                fail_count,
                error_count
            )
            self._last_run_completed_at = datetime.now(timezone.utc)
            self._phase = "degraded" if fail_count else "ready"
            self._last_summary = {
                "status": self._phase,
                "is_startup": is_startup,
                "success_count": success_count,
                "fail_count": fail_count,
                "skipped_count": error_count,
            }
            self._persist_snapshot()

        except Exception as e:
            self._last_run_completed_at = datetime.now(timezone.utc)
            self._phase = "degraded"
            self._last_summary = {
                "status": "degraded",
                "is_startup": is_startup,
                "success_count": 0,
                "fail_count": 0,
                "skipped_count": 0,
                "error": str(e),
            }
            self._persist_snapshot()
            logger.error(
                "Error syncing all MCP servers: %s",
                str(e),
                exc_info=True
            )


# Global singleton instance
_background_sync: Optional[MCPBackgroundSync] = None


def get_background_sync() -> MCPBackgroundSync:
    """Get the global background sync instance."""
    global _background_sync
    if _background_sync is None:
        _background_sync = MCPBackgroundSync(sync_interval_minutes=60)
    return _background_sync


async def start_background_sync():
    """Start the global background sync task."""
    sync = get_background_sync()
    await sync.start()
    logger.info("MCP background sync started")


async def stop_background_sync():
    """Stop the global background sync task."""
    global _background_sync
    if _background_sync:
        await _background_sync.stop()
        _background_sync = None
        logger.info("MCP background sync stopped")

