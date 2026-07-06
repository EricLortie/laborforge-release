"""
MCP Resource Subscriptions

Manages resource subscriptions for MCP 2025-11-25 specification.
Enables clients to receive notifications when resources change.

Features:
- Subscribe/unsubscribe to resource URIs
- Redis pub/sub for real-time notifications
- Session-scoped subscriptions
- Pattern-based subscriptions (e.g., ui://server/*)

References:
- https://modelcontextprotocol.io/specification/2025-11-25/server/resources
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, Set, Callable, Awaitable

logger = logging.getLogger(__name__)

# Redis channel prefix for resource notifications
RESOURCE_CHANNEL_PREFIX = "mcp:resource:"


@dataclass
class ResourceSubscription:
    """
    Represents a resource subscription.

    Attributes:
        session_id: Session that owns this subscription
        uri: Resource URI subscribed to
        pattern: Whether this is a pattern subscription (e.g., ui://server/*)
        created_at: When subscription was created
        metadata: Additional subscription metadata
    """
    session_id: str
    uri: str
    pattern: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: Dict[str, Any] = field(default_factory=dict)

    def matches(self, resource_uri: str) -> bool:
        """Check if a resource URI matches this subscription."""
        if not self.pattern:
            return self.uri == resource_uri

        # Pattern matching with wildcard support
        if self.uri.endswith("*"):
            prefix = self.uri[:-1]
            return resource_uri.startswith(prefix)

        return self.uri == resource_uri


@dataclass
class ResourceNotification:
    """
    Notification about a resource change.

    Attributes:
        uri: Resource URI that changed
        change_type: Type of change (updated, deleted, created)
        timestamp: When the change occurred
        data: Optional change data
    """
    uri: str
    change_type: str  # "updated", "deleted", "created"
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    data: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "uri": self.uri,
            "changeType": self.change_type,
            "timestamp": self.timestamp.isoformat(),
            "data": self.data,
        }


class ResourceSubscriptionManager:
    """
    Manages MCP resource subscriptions with Redis pub/sub.

    Provides:
    - Subscribe/unsubscribe to resource URIs
    - Pattern-based subscriptions (wildcards)
    - Real-time notifications via Redis
    - Session cleanup on disconnect

    Usage:
        manager = ResourceSubscriptionManager(redis_client)

        # Subscribe to a resource
        await manager.subscribe("session-123", "ui://analytics/dashboard")

        # Subscribe to a pattern
        await manager.subscribe("session-123", "ui://analytics/*", pattern=True)

        # Notify subscribers of change
        await manager.notify("ui://analytics/dashboard", "updated", {"version": 2})

        # Unsubscribe
        await manager.unsubscribe("session-123", "ui://analytics/dashboard")
    """

    def __init__(self, redis_client=None):
        """
        Initialize subscription manager.

        Args:
            redis_client: Redis client (optional, falls back to in-memory)
        """
        self._redis = redis_client

        # In-memory subscriptions: session_id -> set of ResourceSubscription
        self._subscriptions: Dict[str, Set[ResourceSubscription]] = {}

        # URI to sessions mapping for efficient lookup
        self._uri_to_sessions: Dict[str, Set[str]] = {}

        # Callbacks for notifications
        self._callbacks: Dict[str, List[Callable[[ResourceNotification], Awaitable[None]]]] = {}

        # Redis pubsub listener
        self._pubsub = None
        self._listener_task = None

    @classmethod
    async def get_default(cls) -> "ResourceSubscriptionManager":
        """Get default subscription manager with Redis connection."""
        try:
            from modules.cache_manager import get_redis_client
            redis_client = get_redis_client()
            manager = cls(redis_client=redis_client)
            await manager._start_listener()
            return manager
        except Exception as e:
            logger.warning(f"Failed to get Redis client for subscriptions: {e}")
            return cls(redis_client=None)

    async def _start_listener(self) -> None:
        """Start Redis pubsub listener for resource notifications."""
        if not self._redis:
            return

        try:
            self._pubsub = self._redis.pubsub()
            await self._pubsub.psubscribe(f"{RESOURCE_CHANNEL_PREFIX}*")
            self._listener_task = asyncio.create_task(self._listen_for_notifications())
        except Exception as e:
            logger.error(f"Failed to start Redis pubsub listener: {e}")

    async def _listen_for_notifications(self) -> None:
        """Listen for notifications from Redis pubsub."""
        if not self._pubsub:
            return

        try:
            async for message in self._pubsub.listen():
                if message["type"] == "pmessage":
                    try:
                        channel = message["channel"].decode()
                        data = json.loads(message["data"])
                        uri = channel.replace(RESOURCE_CHANNEL_PREFIX, "")
                        notification = ResourceNotification(
                            uri=uri,
                            change_type=data.get("changeType", "updated"),
                            data=data.get("data"),
                        )
                        await self._dispatch_notification(notification)
                    except Exception as e:
                        logger.error(f"Error processing notification: {e}")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"Error in notification listener: {e}")

    async def _dispatch_notification(self, notification: ResourceNotification) -> None:
        """Dispatch notification to matching subscribers."""
        matching_sessions = set()

        # Find all sessions with matching subscriptions
        for session_id, subscriptions in self._subscriptions.items():
            for sub in subscriptions:
                if sub.matches(notification.uri):
                    matching_sessions.add(session_id)
                    break

        # Call registered callbacks
        for session_id in matching_sessions:
            callbacks = self._callbacks.get(session_id, [])
            for callback in callbacks:
                try:
                    await callback(notification)
                except Exception as e:
                    logger.error(f"Error in notification callback: {e}")

    async def subscribe(
        self,
        session_id: str,
        uri: str,
        pattern: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ResourceSubscription:
        """
        Subscribe a session to a resource URI.

        Args:
            session_id: Session ID
            uri: Resource URI or pattern (e.g., "ui://server/component" or "ui://server/*")
            pattern: Whether this is a pattern subscription
            metadata: Optional subscription metadata

        Returns:
            ResourceSubscription object
        """
        subscription = ResourceSubscription(
            session_id=session_id,
            uri=uri,
            pattern=pattern,
            metadata=metadata or {},
        )

        # Add to session's subscriptions
        if session_id not in self._subscriptions:
            self._subscriptions[session_id] = set()
        self._subscriptions[session_id].add(subscription)

        # Update URI to sessions mapping
        if uri not in self._uri_to_sessions:
            self._uri_to_sessions[uri] = set()
        self._uri_to_sessions[uri].add(session_id)

        logger.info(f"Session {session_id[:8]}... subscribed to {uri}")

        return subscription

    async def unsubscribe(
        self,
        session_id: str,
        uri: str,
    ) -> bool:
        """
        Unsubscribe a session from a resource URI.

        Args:
            session_id: Session ID
            uri: Resource URI to unsubscribe from

        Returns:
            True if subscription was found and removed
        """
        if session_id not in self._subscriptions:
            return False

        # Find and remove matching subscription
        removed = False
        to_remove = []
        for sub in self._subscriptions[session_id]:
            if sub.uri == uri:
                to_remove.append(sub)
                removed = True

        for sub in to_remove:
            self._subscriptions[session_id].remove(sub)

        # Update URI to sessions mapping
        if uri in self._uri_to_sessions:
            self._uri_to_sessions[uri].discard(session_id)
            if not self._uri_to_sessions[uri]:
                del self._uri_to_sessions[uri]

        if removed:
            logger.info(f"Session {session_id[:8]}... unsubscribed from {uri}")

        return removed

    async def unsubscribe_all(self, session_id: str) -> int:
        """
        Unsubscribe a session from all resources.

        Args:
            session_id: Session ID

        Returns:
            Number of subscriptions removed
        """
        if session_id not in self._subscriptions:
            return 0

        count = len(self._subscriptions[session_id])

        # Remove from URI mappings
        for sub in self._subscriptions[session_id]:
            if sub.uri in self._uri_to_sessions:
                self._uri_to_sessions[sub.uri].discard(session_id)
                if not self._uri_to_sessions[sub.uri]:
                    del self._uri_to_sessions[sub.uri]

        # Remove session's subscriptions
        del self._subscriptions[session_id]

        # Remove callbacks
        if session_id in self._callbacks:
            del self._callbacks[session_id]

        logger.info(f"Removed all {count} subscriptions for session {session_id[:8]}...")

        return count

    async def notify(
        self,
        uri: str,
        change_type: str = "updated",
        data: Optional[Dict[str, Any]] = None,
    ) -> int:
        """
        Notify subscribers of a resource change.

        Args:
            uri: Resource URI that changed
            change_type: Type of change (updated, deleted, created)
            data: Optional change data

        Returns:
            Number of subscribers notified
        """
        notification = ResourceNotification(
            uri=uri,
            change_type=change_type,
            data=data,
        )

        # Publish to Redis for distributed notifications
        if self._redis:
            try:
                channel = f"{RESOURCE_CHANNEL_PREFIX}{uri}"
                self._redis.publish(channel, json.dumps(notification.to_dict()))
            except Exception as e:
                logger.error(f"Failed to publish notification to Redis: {e}")

        # Also dispatch locally
        await self._dispatch_notification(notification)

        # Count matching subscribers
        count = 0
        for session_id, subscriptions in self._subscriptions.items():
            for sub in subscriptions:
                if sub.matches(uri):
                    count += 1
                    break

        return count

    def register_callback(
        self,
        session_id: str,
        callback: Callable[[ResourceNotification], Awaitable[None]],
    ) -> Callable[[], None]:
        """
        Register a callback for notifications to a session.

        Args:
            session_id: Session ID
            callback: Async function to call with notifications

        Returns:
            Unregister function
        """
        if session_id not in self._callbacks:
            self._callbacks[session_id] = []
        self._callbacks[session_id].append(callback)

        def unregister():
            if session_id in self._callbacks:
                if callback in self._callbacks[session_id]:
                    self._callbacks[session_id].remove(callback)

        return unregister

    def get_subscriptions(self, session_id: str) -> List[ResourceSubscription]:
        """Get all subscriptions for a session."""
        return list(self._subscriptions.get(session_id, []))

    def get_subscribers(self, uri: str) -> List[str]:
        """Get all session IDs subscribed to a URI (exact or pattern match)."""
        subscribers = set()

        for session_id, subscriptions in self._subscriptions.items():
            for sub in subscriptions:
                if sub.matches(uri):
                    subscribers.add(session_id)
                    break

        return list(subscribers)

    def stats(self) -> Dict[str, Any]:
        """Get subscription manager statistics."""
        total_subscriptions = sum(len(subs) for subs in self._subscriptions.values())

        return {
            "total_sessions": len(self._subscriptions),
            "total_subscriptions": total_subscriptions,
            "unique_uris": len(self._uri_to_sessions),
            "redis_connected": self._redis is not None,
            "listener_running": self._listener_task is not None and not self._listener_task.done(),
        }

    async def cleanup(self) -> None:
        """Clean up resources."""
        if self._listener_task:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass

        if self._pubsub:
            await self._pubsub.close()


# Singleton instance
_subscription_manager: Optional[ResourceSubscriptionManager] = None


async def get_subscription_manager() -> ResourceSubscriptionManager:
    """Get the singleton subscription manager instance."""
    global _subscription_manager
    if _subscription_manager is None:
        _subscription_manager = await ResourceSubscriptionManager.get_default()
    return _subscription_manager
