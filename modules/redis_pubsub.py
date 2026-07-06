"""
Redis Pub/Sub Manager for cross-worker real-time communication.

Provides a unified interface for Redis pub/sub operations across the platform.
Used by WebSocket managers to broadcast messages across multiple API workers.

Architecture:
- Each API worker maintains its own Redis subscription listener
- Messages published to Redis are received by all subscribed workers
- Workers then broadcast to their local WebSocket connections

Channel Patterns:
- notifications:user:{user_id}:eco:{ecosystem_id} - User-specific notifications
- notifications:eco:{ecosystem_id} - Ecosystem-wide broadcasts
- timeline:eco:{ecosystem_id} - Timeline events (future)
- timeline:eco:{ecosystem_id}:agent:{agent_id} - Agent-specific timeline events (future)
"""

import asyncio
import json
import logging
import threading
import os
from modules.redis_url import resolve_redis_url
from typing import Any, Callable, Dict, Optional, Set
from contextlib import asynccontextmanager
from urllib.parse import urlparse, urlunparse

import redis.asyncio as aioredis

logger = logging.getLogger(__name__)

# Redis connection settings from environment
REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_DB = int(os.getenv("REDIS_PUBSUB_DB", "3"))  # Use DB 3 for pub/sub (1=celery broker, 2=celery results)


def _resolve_pubsub_url() -> str:
    """Resolve the Redis URL for pub/sub.

    Prefers ``REDIS_URL`` so that authentication (and any TLS/query params)
    travel with it, then forces the pub/sub DB. Production sets ``REDIS_URL``
    *with* a password (e.g. ``redis://:pw@redis:6379/0``) but does not export
    ``REDIS_HOST``/``REDIS_PASSWORD`` separately — so the previous
    host/port-only ``aioredis.Redis(...)`` connected unauthenticated and died
    with "Authentication required". That was invisible in dev (no Redis
    password) and broke cross-worker pub/sub only on prod.
    """
    base = resolve_redis_url(default=None)
    if base:
        # Keep scheme/auth/host from REDIS_URL, override only the DB path.
        return urlunparse(urlparse(base)._replace(path=f"/{REDIS_DB}"))

    password = os.getenv("REDIS_PASSWORD")
    auth = f":{password}@" if password else ""
    return f"redis://{auth}{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"


class RedisPubSubManager:
    """
    Manages Redis pub/sub connections for cross-worker messaging.

    Features:
    - Async pub/sub using redis.asyncio
    - Automatic reconnection on connection loss
    - Pattern-based subscriptions
    - JSON message serialization
    - Graceful shutdown handling
    """

    _instance: Optional["RedisPubSubManager"] = None
    # Threading lock: safe across Celery tasks that each use a new event loop.
    _lock = threading.Lock()

    def __init__(self):
        self._redis: Optional[aioredis.Redis] = None
        self._pubsub: Optional[aioredis.client.PubSub] = None
        self._subscriptions: Dict[str, Set[Callable]] = {}  # channel -> callbacks
        self._listener_task: Optional[asyncio.Task] = None
        self._running = False
        self._connected = False

    @classmethod
    async def get_instance(cls) -> "RedisPubSubManager":
        """Get or create the singleton instance."""
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    async def connect(self) -> bool:
        """
        Establish connection to Redis.

        Returns True if connection successful, False otherwise.
        """
        if self._connected:
            return True

        try:
            # Build from REDIS_URL when present so the password (and any TLS
            # params) are included — connecting host/port-only dropped the
            # password and failed with "Authentication required" on prod.
            self._redis = aioredis.Redis.from_url(
                _resolve_pubsub_url(),
                decode_responses=True,
                socket_connect_timeout=5,
                socket_keepalive=True,
            )

            # Test connection
            await self._redis.ping()

            self._pubsub = self._redis.pubsub()
            self._connected = True

            # Do not log the resolved URL — it may contain the password.
            logger.info(f"Redis pub/sub connected (db={REDIS_DB})")
            return True

        except Exception as e:
            logger.error(f"Failed to connect to Redis pub/sub: {e}")
            self._connected = False
            return False

    async def disconnect(self):
        """Gracefully disconnect from Redis."""
        self._running = False

        if self._listener_task:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None

        if self._pubsub:
            await self._pubsub.close()
            self._pubsub = None

        if self._redis:
            await self._redis.close()
            self._redis = None

        self._connected = False
        self._subscriptions.clear()

        logger.info("Redis pub/sub disconnected")

    async def publish(self, channel: str, message: Dict[str, Any]) -> bool:
        """
        Publish a message to a Redis channel.

        Args:
            channel: The channel name (e.g., "notifications:user:1:eco:1")
            message: Dict to be JSON-serialized and sent

        Returns:
            True if published successfully, False otherwise
        """
        if not self._connected:
            if not await self.connect():
                return False

        try:
            payload = json.dumps(message)
            await self._redis.publish(channel, payload)
            logger.debug(f"Published to {channel}: {len(payload)} bytes")
            return True
        except Exception as e:
            error_text = str(e)
            if "Event loop is closed" in error_text or "no running event loop" in error_text.lower():
                logger.info("Skipped Redis publish to %s because the event loop is unavailable: %s", channel, error_text)
            else:
                logger.error(f"Failed to publish to {channel}: {e}")
            return False

    async def subscribe(self, channel: str, callback: Callable[[Dict[str, Any]], Any]):
        """
        Subscribe to a Redis channel with a callback.

        Args:
            channel: Channel name to subscribe to
            callback: Async function called with parsed message dict
        """
        if not self._connected:
            if not await self.connect():
                raise RuntimeError("Cannot subscribe: Redis not connected")

        # Track callback
        if channel not in self._subscriptions:
            self._subscriptions[channel] = set()
            await self._pubsub.subscribe(channel)
            logger.info(f"Subscribed to Redis channel: {channel}")

        self._subscriptions[channel].add(callback)

        # Start listener if not running
        if not self._running:
            self._start_listener()

    async def unsubscribe(self, channel: str, callback: Callable):
        """Remove a callback from a channel subscription."""
        if channel in self._subscriptions:
            self._subscriptions[channel].discard(callback)

            # Unsubscribe from Redis if no more callbacks
            if not self._subscriptions[channel]:
                del self._subscriptions[channel]
                if self._pubsub:
                    await self._pubsub.unsubscribe(channel)
                    logger.info(f"Unsubscribed from Redis channel: {channel}")

    def _start_listener(self):
        """Start the background listener task."""
        if self._listener_task is None or self._listener_task.done():
            self._running = True
            self._listener_task = asyncio.create_task(self._listen())
            logger.info("Redis pub/sub listener started")

    async def _listen(self):
        """
        Background task that listens for Redis pub/sub messages.

        Automatically reconnects on connection loss.
        """
        reconnect_delay = 1
        max_reconnect_delay = 30

        while self._running:
            try:
                async for message in self._pubsub.listen():
                    if not self._running:
                        break

                    if message["type"] == "message":
                        channel = message["channel"]
                        try:
                            data = json.loads(message["data"])
                        except json.JSONDecodeError:
                            logger.warning(f"Invalid JSON on channel {channel}")
                            continue

                        # Dispatch to callbacks
                        callbacks = self._subscriptions.get(channel, set())
                        for callback in callbacks:
                            try:
                                if asyncio.iscoroutinefunction(callback):
                                    await callback(data)
                                else:
                                    callback(data)
                            except Exception as e:
                                logger.error(f"Error in pub/sub callback for {channel}: {e}")

                        # Reset reconnect delay on successful message
                        reconnect_delay = 1

            except asyncio.CancelledError:
                break
            except Exception as e:
                if self._running:
                    logger.error(f"Redis pub/sub listener error: {e}")
                    await asyncio.sleep(reconnect_delay)
                    reconnect_delay = min(reconnect_delay * 2, max_reconnect_delay)

                    # Try to reconnect
                    self._connected = False
                    if await self.connect():
                        # Resubscribe to all channels
                        for channel in list(self._subscriptions.keys()):
                            await self._pubsub.subscribe(channel)
                            logger.info(f"Resubscribed to {channel} after reconnect")

        logger.info("Redis pub/sub listener stopped")


# =============================================================================
# Channel Key Helpers
# =============================================================================

def get_notification_channel(user_id: int, ecosystem_id: int) -> str:
    """Get the Redis channel for user-specific notifications."""
    return f"notifications:user:{user_id}:eco:{ecosystem_id}"


def get_user_notification_channel(user_id: int) -> str:
    """
    Get the Redis channel for a user's ecosystem-agnostic notification stream.

    Used by cross-cutting UI (e.g. the sidebar severity-tier auto-open) where
    the client needs notifications for the user regardless of which ecosystem
    tab is currently in view. Publishers fan out to both this and the
    per-ecosystem channel; subscribers choose which signal they need.
    """
    return f"notifications:user:{user_id}"


def get_ecosystem_notification_channel(ecosystem_id: int) -> str:
    """Get the Redis channel for ecosystem-wide notifications."""
    return f"notifications:eco:{ecosystem_id}"


def get_conversation_channel(conversation_id: int) -> str:
    """
    Get the Redis channel for live per-conversation message delivery.

    All participants (authenticated or, for public social rooms, anonymous)
    subscribe to this channel via the conversation WebSocket and receive new
    message events as they're persisted, regardless of which worker handled
    the originating request.
    """
    return f"conversation:{conversation_id}:events"


def get_activity_channel(session_id: str) -> str:
    """Redis channel for a live-view session's raw activity stream.

    Carries the fan-out copy of a watchable agent turn (viewport frames,
    actions, reasoning, tool lifecycle) so additional watchers, the producer
    agent, and downstream presentation channels can subscribe without touching
    the operator's direct SSE path. Distinct from ``conversation:{id}:events``
    (committed messages) — this is the raw, higher-volume activity bus
    described in docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md.
    """
    return f"session:{session_id}:activity"


def get_timeline_channel(ecosystem_id: int, agent_id: Optional[int] = None) -> str:
    """Get the Redis channel for timeline events."""
    if agent_id:
        return f"timeline:eco:{ecosystem_id}:agent:{agent_id}"
    return f"timeline:eco:{ecosystem_id}"


# =============================================================================
# Convenience Functions
# =============================================================================

async def publish_notification(
    user_id: int,
    ecosystem_id: int,
    event_type: str,
    notification: Dict[str, Any]
) -> bool:
    """
    Publish a notification to Redis for cross-worker delivery.

    Args:
        user_id: Target user ID
        ecosystem_id: Ecosystem context
        event_type: Event type (e.g., "notification", "notification_updated")
        notification: Notification data dict

    Returns:
        True if published, False otherwise
    """
    manager = await RedisPubSubManager.get_instance()
    channel = get_notification_channel(user_id, ecosystem_id)

    message = {
        "type": event_type,
        "notification": notification,
        "user_id": user_id,
        "ecosystem_id": ecosystem_id,
    }

    return await manager.publish(channel, message)


async def subscribe_to_user_notifications(
    user_id: int,
    ecosystem_id: int,
    callback: Callable[[Dict[str, Any]], Any]
):
    """
    Subscribe to notifications for a specific user in an ecosystem.

    Args:
        user_id: User to subscribe for
        ecosystem_id: Ecosystem context
        callback: Async function to call with notification data
    """
    manager = await RedisPubSubManager.get_instance()
    channel = get_notification_channel(user_id, ecosystem_id)
    await manager.subscribe(channel, callback)


async def unsubscribe_from_user_notifications(
    user_id: int,
    ecosystem_id: int,
    callback: Callable
):
    """Unsubscribe from user notifications."""
    manager = await RedisPubSubManager.get_instance()
    channel = get_notification_channel(user_id, ecosystem_id)
    await manager.unsubscribe(channel, callback)
