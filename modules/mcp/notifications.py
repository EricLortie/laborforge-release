"""
MCP Notification Emission — internal pub/sub for capability-change events.

MCP 2025-11-25 declares ``notifications/tools/list_changed`` and
``notifications/resources/list_changed`` as capabilities. Pushing these down
a live Streamable-HTTP session to external clients requires FastMCP's
session manager integration (tracked for a later cycle — see Phase 7).

This module implements the *internal* side: when a platform event
invalidates tool/resource visibility (agent permission toggled, external
skill synced, ecosystem reconfigured), we:

1. Invalidate relevant tool caches so the next tool-list read is fresh.
2. Publish a lightweight Redis pub/sub message on well-known channels so
   subscribers (client_manager, background workers) can react immediately
   without waiting for the next polling cycle.

Keep emission cheap and non-blocking — callers are on request paths and
must not be slowed down by notification delivery.

Channels:
    mcp:notifications:tools:list_changed
    mcp:notifications:resources:list_changed
    mcp:notifications:prompts:list_changed   (reserved for later)
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


# Channel names. Kept as module-level constants so tests and subscribers
# can import them directly instead of re-typing the strings.
CHANNEL_TOOLS_LIST_CHANGED = "mcp:notifications:tools:list_changed"
CHANNEL_RESOURCES_LIST_CHANGED = "mcp:notifications:resources:list_changed"
CHANNEL_PROMPTS_LIST_CHANGED = "mcp:notifications:prompts:list_changed"


def _get_redis():
    """Return a Redis client or None. Never raises."""
    try:
        from modules.tools.tool_cache import get_redis_client
        return get_redis_client()
    except Exception as e:
        logger.debug("Notifications: redis unavailable (%s)", e)
        return None


def _publish(channel: str, payload: Dict[str, Any]) -> bool:
    """
    Fire-and-forget publish. Returns True on success, False otherwise.
    Never raises — notifications are a best-effort signal.
    """
    redis_client = _get_redis()
    if redis_client is None:
        return False
    try:
        redis_client.publish(channel, json.dumps(payload, default=str))
        return True
    except Exception as e:
        logger.warning("Failed to publish to %s: %s", channel, e)
        return False


def notify_tools_list_changed(
    *,
    server_instance_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    reason: str = "unknown",
) -> bool:
    """
    Emit ``tools/list_changed`` for the given scope.

    At least one of server_instance_id / ecosystem_id / agent_id should be
    set so subscribers can narrow their invalidation. All three may be set
    when the change affects a specific (agent, server) pair in an ecosystem.

    Args:
        server_instance_id: MCP server instance whose tool list changed.
        ecosystem_id: Ecosystem scope of the change.
        agent_id: Agent whose view changed (for AgentMCPPermission edits).
        reason: Short free-form label for observability. E.g.
            ``agent_mcp_permission_upsert``, ``mcp_discovery_refresh``.

    Returns:
        True if the message was published successfully.
    """
    payload = {
        "event": "tools/list_changed",
        "server_instance_id": server_instance_id,
        "ecosystem_id": ecosystem_id,
        "agent_id": agent_id,
        "reason": reason,
    }

    # Invalidate in-process caches before publishing — subscribers elsewhere
    # will do the same, but local readers on this process should see fresh
    # data immediately.
    try:
        from modules.tools.tool_cache import ToolCache
        if server_instance_id is not None:
            ToolCache.invalidate_mcp_tools(server_instance_id)
        # Agent-scoped caches: best-effort wildcard.
        if agent_id is not None:
            redis_client = _get_redis()
            if redis_client is not None:
                pattern = f"*:agent_mcp_tools:{agent_id}*"
                for key in redis_client.scan_iter(match=pattern):
                    redis_client.delete(key)
        # Ecosystem-scoped capability index.
        if ecosystem_id is not None:
            ToolCache.invalidate_capability_index(ecosystem_id=ecosystem_id)
    except Exception as e:
        logger.debug("Cache invalidation during tools list_changed failed: %s", e)

    published = _publish(CHANNEL_TOOLS_LIST_CHANGED, payload)
    if published:
        logger.info(
            "Emitted tools/list_changed (server=%s agent=%s eco=%s reason=%s)",
            server_instance_id, agent_id, ecosystem_id, reason,
        )
    return published


def notify_resources_list_changed(
    *,
    server_instance_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    reason: str = "unknown",
) -> bool:
    """
    Emit ``resources/list_changed``. Called when the server-side resource
    catalog changes (external skill sync, ontology update, etc.).
    """
    payload = {
        "event": "resources/list_changed",
        "server_instance_id": server_instance_id,
        "ecosystem_id": ecosystem_id,
        "reason": reason,
    }
    published = _publish(CHANNEL_RESOURCES_LIST_CHANGED, payload)
    if published:
        logger.info(
            "Emitted resources/list_changed (server=%s eco=%s reason=%s)",
            server_instance_id, ecosystem_id, reason,
        )
    return published


def start_invalidation_subscriber() -> None:
    """
    Launch a background subscriber that invalidates process-local tool
    caches when notifications arrive. Idempotent — safe to call multiple
    times; subsequent calls are no-ops.

    Intended to be started once per process at boot (API container,
    worker container, MCP container). Uses a daemon thread so it doesn't
    block shutdown.
    """
    import threading

    global _SUBSCRIBER_THREAD
    if _SUBSCRIBER_THREAD is not None and _SUBSCRIBER_THREAD.is_alive():
        return

    def _run() -> None:
        redis_client = _get_redis()
        if redis_client is None:
            logger.info("Notification subscriber: redis unavailable, skipping")
            return
        try:
            pubsub = redis_client.pubsub()
            pubsub.subscribe(
                CHANNEL_TOOLS_LIST_CHANGED,
                CHANNEL_RESOURCES_LIST_CHANGED,
                CHANNEL_PROMPTS_LIST_CHANGED,
            )
            logger.info("Notification subscriber: listening on mcp:notifications:*")
            for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                try:
                    data = json.loads(message["data"])
                except Exception:
                    continue

                event = data.get("event", "")
                try:
                    from modules.tools.tool_cache import ToolCache
                    if event == "tools/list_changed":
                        sid = data.get("server_instance_id")
                        if sid is not None:
                            ToolCache.invalidate_mcp_tools(int(sid))
                        eco = data.get("ecosystem_id")
                        if eco is not None:
                            ToolCache.invalidate_capability_index(ecosystem_id=int(eco))
                except Exception as e:
                    logger.debug("Subscriber handler error: %s", e)
        except Exception as e:
            logger.warning("Notification subscriber died: %s", e)

    thread = threading.Thread(target=_run, name="mcp-notifications-subscriber", daemon=True)
    thread.start()
    _SUBSCRIBER_THREAD = thread


# Module-level handle for idempotency.
_SUBSCRIBER_THREAD = None
