"""
WebSocket endpoint for real-time notification delivery.

Endpoint: /ws/notifications
Query params:
  - ecosystem_id: int (required)
  - token: JWT token (optional, fallback if cookies not available)

Authentication: JWT token from cookies or query params (same as monitoring_websocket.py)

Architecture:
  - Each API worker maintains local WebSocket connections
  - Redis pub/sub enables cross-worker notification delivery
  - When a notification is published, all workers receive it and forward to their local connections
"""

import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from typing import Dict, Set, List, Optional, Any
import json
import uuid
import logging
import jwt

from modules.database import SessionLocal
from modules.models import User, UserEcosystemMembership
from modules.api.auth import SECRET
from modules.api.websocket_auth import (
    _host_is_local_websocket,
    authenticate_websocket_user,
)

# Note: dev-only local-auth helpers used to live here as byte-identical copies
# of the ones in `modules.api.websocket_auth`. They are now imported above to
# keep a single source of truth for the dev bypass gating.


logger = logging.getLogger(__name__)
router = APIRouter()


class NotificationWebSocketManager:
    """
    Manages notification WebSocket connections with Redis pub/sub support.

    Architecture:
    - Local connections: Tracked in-memory per worker process
    - Cross-worker delivery: Redis pub/sub channels per user/ecosystem
    - When WebSocket connects: Subscribe to Redis channel
    - When notification published: All workers receive and forward to local connections

    Maps user_id → set of WebSocket connections.
    Supports multiple tabs/devices per user.
    """

    def __init__(self):
        # Map: (user_id, ecosystem_id) → set of (connection_id, websocket) tuples
        self.active_connections: Dict[tuple[int, int], Set[tuple]] = {}
        # Map: user_id → set of (connection_id, websocket) for ecosystem-agnostic
        # "user firehose" connections (used by cross-ecosystem sidebar signals).
        self.active_user_connections: Dict[int, Set[tuple]] = {}
        # Track Redis subscriptions: (user_id, ecosystem_id) → bool
        self._redis_subscriptions: Dict[tuple[int, int], bool] = {}
        # Track Redis subscriptions for the user-only channel
        self._user_redis_subscriptions: Dict[int, bool] = {}
        # Redis manager instance (lazy initialized)
        self._redis_manager = None
        self._redis_init_lock = asyncio.Lock()

    async def _get_redis_manager(self):
        """Get or initialize Redis pub/sub manager."""
        if self._redis_manager is not None:
            return self._redis_manager

        async with self._redis_init_lock:
            if self._redis_manager is not None:
                return self._redis_manager

            try:
                from modules.redis_pubsub import RedisPubSubManager
                self._redis_manager = await RedisPubSubManager.get_instance()
                await self._redis_manager.connect()
                logger.info("NotificationWebSocketManager: Redis pub/sub initialized")
            except Exception as e:
                logger.warning(f"Failed to initialize Redis pub/sub: {e}. Falling back to local-only mode.")
                self._redis_manager = None

            return self._redis_manager

    async def _subscribe_to_redis(self, user_id: int, ecosystem_id: int):
        """Subscribe to Redis channel for a user/ecosystem pair."""
        key = (user_id, ecosystem_id)
        if key in self._redis_subscriptions:
            return  # Already subscribed

        redis_manager = await self._get_redis_manager()
        if redis_manager is None:
            return  # Redis not available

        try:
            from modules.redis_pubsub import get_notification_channel

            channel = get_notification_channel(user_id, ecosystem_id)

            async def on_redis_message(message: Dict[str, Any]):
                """Handle incoming Redis pub/sub message."""
                msg_type = message.get("type")
                notification = message.get("notification")

                if msg_type and notification:
                    # Forward to local WebSocket connections
                    await self._send_to_local_connections(user_id, ecosystem_id, msg_type, notification)

            await redis_manager.subscribe(channel, on_redis_message)
            self._redis_subscriptions[key] = True
            logger.debug(f"Subscribed to Redis channel: {channel}")

        except Exception as e:
            logger.error(f"Failed to subscribe to Redis channel: {e}")

    async def _unsubscribe_from_redis(self, user_id: int, ecosystem_id: int):
        """Unsubscribe from Redis channel when no more local connections."""
        key = (user_id, ecosystem_id)
        if key not in self._redis_subscriptions:
            return

        # Only unsubscribe if no more local connections for this user/ecosystem
        if key in self.active_connections and self.active_connections[key]:
            return

        redis_manager = await self._get_redis_manager()
        if redis_manager is None:
            return

        try:
            from modules.redis_pubsub import get_notification_channel

            channel = get_notification_channel(user_id, ecosystem_id)
            # Note: We don't track the specific callback, so we can't unsubscribe cleanly
            # The subscription will remain but that's okay - it just means this worker
            # continues to listen even without local connections
            del self._redis_subscriptions[key]
            logger.debug(f"Marked Redis subscription inactive: {channel}")

        except Exception as e:
            logger.error(f"Failed to unsubscribe from Redis channel: {e}")

    async def _subscribe_to_user_redis(self, user_id: int):
        """Subscribe to the ecosystem-agnostic user firehose channel."""
        if self._user_redis_subscriptions.get(user_id):
            return

        redis_manager = await self._get_redis_manager()
        if redis_manager is None:
            return

        try:
            from modules.redis_pubsub import get_user_notification_channel

            channel = get_user_notification_channel(user_id)

            async def on_redis_message(message: Dict[str, Any]):
                msg_type = message.get("type")
                notification = message.get("notification")
                if msg_type and notification:
                    await self._send_to_local_user_connections(user_id, msg_type, notification)

            await redis_manager.subscribe(channel, on_redis_message)
            self._user_redis_subscriptions[user_id] = True
            logger.debug(f"Subscribed to user-firehose Redis channel: {channel}")
        except Exception as e:
            logger.error(f"Failed to subscribe to user-firehose Redis channel: {e}")

    async def _unsubscribe_from_user_redis(self, user_id: int):
        """Best-effort cleanup of the user firehose subscription."""
        if user_id not in self._user_redis_subscriptions:
            return
        if self.active_user_connections.get(user_id):
            return
        self._user_redis_subscriptions.pop(user_id, None)

    async def _send_to_local_user_connections(self, user_id: int, event_type: str, notification: dict):
        """Deliver a user-firehose message to every local WS for this user."""
        conns = self.active_user_connections.get(user_id)
        if not conns:
            return

        dead: List[str] = []
        for connection_id, websocket in list(conns):
            try:
                await websocket.send_json({
                    "type": event_type,
                    "notification": notification,
                })
            except Exception as e:
                logger.warning(f"Failed to send user-firehose msg to {connection_id}: {e}")
                dead.append(connection_id)

        for connection_id in dead:
            await self.disconnect_user(user_id, connection_id)

    async def connect_user(self, user_id: int, connection_id: str, websocket: WebSocket):
        """Accept an ecosystem-agnostic user firehose WebSocket connection."""
        await websocket.accept()

        if user_id not in self.active_user_connections:
            self.active_user_connections[user_id] = set()
        self.active_user_connections[user_id].add((connection_id, websocket))

        await self._subscribe_to_user_redis(user_id)

        logger.info(
            "UserFirehoseWebSocket connected: user_id=%s connection_id=%s total=%s",
            user_id, connection_id, len(self.active_user_connections[user_id]),
        )

    async def disconnect_user(self, user_id: int, connection_id: str):
        """Remove a user firehose WebSocket connection."""
        conns = self.active_user_connections.get(user_id)
        if not conns:
            return
        self.active_user_connections[user_id] = {
            (cid, ws) for cid, ws in conns if cid != connection_id
        }
        if not self.active_user_connections[user_id]:
            del self.active_user_connections[user_id]
            await self._unsubscribe_from_user_redis(user_id)

        logger.info(
            "UserFirehoseWebSocket disconnected: user_id=%s connection_id=%s",
            user_id, connection_id,
        )

    async def connect(self, user_id: int, ecosystem_id: int, connection_id: str, websocket: WebSocket):
        """Accept WebSocket connection for a user."""
        await websocket.accept()

        key = (user_id, ecosystem_id)
        if key not in self.active_connections:
            self.active_connections[key] = set()

        self.active_connections[key].add((connection_id, websocket))

        # Subscribe to Redis channel for cross-worker notifications
        await self._subscribe_to_redis(user_id, ecosystem_id)

        logger.info(
            "NotificationWebSocket connected: user_id=%s ecosystem_id=%s connection_id=%s total_connections=%s",
            user_id,
            ecosystem_id,
            connection_id,
            len(self.active_connections[key]),
        )

    async def disconnect(self, user_id: int, ecosystem_id: int, connection_id: str):
        """Remove WebSocket connection for a user."""
        key = (user_id, ecosystem_id)
        if key in self.active_connections:
            # Remove connection with matching connection_id
            self.active_connections[key] = {
                (cid, ws) for cid, ws in self.active_connections[key]
                if cid != connection_id
            }

            # Clean up empty sets
            if not self.active_connections[key]:
                del self.active_connections[key]
                # Unsubscribe from Redis if no more local connections
                await self._unsubscribe_from_redis(user_id, ecosystem_id)

        logger.info(
            "NotificationWebSocket disconnected: user_id=%s ecosystem_id=%s connection_id=%s",
            user_id,
            ecosystem_id,
            connection_id,
        )

    async def _send_to_local_connections(self, user_id: int, ecosystem_id: int, event_type: str, notification: dict):
        """
        Send notification to local WebSocket connections only.

        This is called by Redis subscription handler to forward messages
        to connections managed by this worker.
        """
        key = (user_id, ecosystem_id)
        if key not in self.active_connections:
            return

        # Send to all local connections for this user
        dead_connections = []
        for connection_id, websocket in self.active_connections[key]:
            try:
                await websocket.send_json({
                    "type": event_type,
                    "notification": notification
                })
                logger.debug("Sent notification to local connection %s", connection_id)
            except Exception as e:
                logger.warning(f"Failed to send notification to connection {connection_id}: {e}")
                dead_connections.append(connection_id)

        # Clean up dead connections
        for connection_id in dead_connections:
            await self.disconnect(user_id, ecosystem_id, connection_id)

    async def publish_to_user(self, user_id: int, ecosystem_id: int, event_type: str, notification: dict):
        """
        Publish notification to a user via Redis pub/sub.

        This enables cross-worker delivery - all workers subscribed to the channel
        will receive the message and forward to their local WebSocket connections.

        Falls back to local-only delivery if Redis is unavailable.
        """
        redis_manager = await self._get_redis_manager()

        if redis_manager is not None:
            try:
                from modules.redis_pubsub import (
                    get_notification_channel,
                    get_user_notification_channel,
                )

                eco_channel = get_notification_channel(user_id, ecosystem_id)
                user_channel = get_user_notification_channel(user_id)
                message = {
                    "type": event_type,
                    "notification": notification,
                    "user_id": user_id,
                    "ecosystem_id": ecosystem_id,
                }

                # Fan out to both the per-ecosystem channel (ecosystem-scoped
                # consumers: unread counts, per-tab event ticks) and the
                # user firehose (cross-ecosystem consumers: sidebar severity
                # auto-open / bell pulse). A publish to only one would starve
                # the other kind of consumer.
                await redis_manager.publish(eco_channel, message)
                await redis_manager.publish(user_channel, message)
                logger.info(
                    "Published notification via Redis: user_id=%s ecosystem_id=%s channels=%s,%s",
                    user_id, ecosystem_id, eco_channel, user_channel,
                )
                return

            except Exception as e:
                logger.error(f"Failed to publish via Redis, falling back to local: {e}")

        # Fallback: Send to local connections only (both channels).
        await self.send_to_user(user_id, ecosystem_id, event_type, notification)
        await self._send_to_local_user_connections(user_id, event_type, notification)

    async def send_to_user(self, user_id: int, ecosystem_id: int, event_type: str, notification: dict):
        """
        Send notification to all LOCAL connections for a user.

        NOTE: This only sends to connections in the current worker process.
        For cross-worker delivery, use publish_to_user() instead.

        Kept for backwards compatibility and as fallback when Redis unavailable.
        """
        key = (user_id, ecosystem_id)
        if key not in self.active_connections:
            logger.info("No active local connections for user %s ecosystem %s", user_id, ecosystem_id)
            return

        logger.info(
            "Sending notification to local connections: user_id=%s ecosystem_id=%s connections=%d",
            user_id, ecosystem_id, len(self.active_connections[key])
        )

        await self._send_to_local_connections(user_id, ecosystem_id, event_type, notification)

    async def send_update_to_user(self, user_id: int, ecosystem_id: Optional[int], event_type: str, data: dict):
        """
        Send generic update to user (e.g., "notification_read", "all_read").

        TODO: Add Redis pub/sub support for cross-worker delivery.
        """
        # If ecosystem_id is not provided, broadcast to all ecosystems for this user.
        keys: List[tuple[int, int]] = []
        if ecosystem_id is None:
            keys = [k for k in self.active_connections.keys() if k[0] == user_id]
        else:
            keys = [(user_id, ecosystem_id)]

        if not keys:
            return

        for key in keys:
            dead_connections = []
            for connection_id, websocket in self.active_connections.get(key, set()):
                try:
                    await websocket.send_json({
                        "type": event_type,
                        "data": data
                    })
                except Exception as e:
                    logger.warning(f"Failed to send update to connection {connection_id}: {e}")
                    dead_connections.append(connection_id)

            for connection_id in dead_connections:
                await self.disconnect(key[0], key[1], connection_id)


# Global WebSocket manager instance
websocket_manager = NotificationWebSocketManager()


@router.websocket("/ws/notifications")
async def notification_websocket(
    websocket: WebSocket,
    ecosystem_id: int = Query(...)
):
    """
    WebSocket endpoint for real-time notifications.

    Authentication: JWT token from cookies or query params (same as monitoring_websocket.py)

    Message Types Received:
    - {"type": "ping"} → Responds with {"type": "pong"}

    Message Types Sent:
    - {"type": "connected", "connection_id": "...", "user_id": 123, "ecosystem_id": 1}
    - {"type": "notification", "notification": {...}}
    - {"type": "notification_read", "data": {"id": 123}}
    - {"type": "all_read", "data": {}}
    - {"type": "error", "message": "..."}
    """
    connection_id = str(uuid.uuid4())
    user = None
    user_id = None

    try:
        # Authenticate user via the shared websocket auth helper
        # (cookie/query token + dev-only local bypass).
        db = SessionLocal()
        try:
            user = authenticate_websocket_user(db, websocket)
            if user:
                user_id = user.id
                logger.info(
                    "NotificationWebSocket authenticated: user_id=%s, email=%s",
                    user_id, user.email,
                )
        finally:
            db.close()

        # Require authentication
        if not user or not user_id:
            await websocket.close(code=1008, reason="Authentication required")
            return

        # Connect
        await websocket_manager.connect(user_id, ecosystem_id, connection_id, websocket)

        # Send initial connection confirmation
        await websocket.send_json({
            "type": "connected",
            "connection_id": connection_id,
            "user_id": user_id,
            "ecosystem_id": ecosystem_id
        })

        # Listen for messages (ping/pong for connection health)
        while True:
            try:
                message = await websocket.receive_text()
                data = json.loads(message)

                if data.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})

            except WebSocketDisconnect:
                logger.info(f"NotificationWebSocket disconnected: user_id={user_id}, connection_id={connection_id}")
                break
            except json.JSONDecodeError:
                logger.warning(f"Invalid JSON received from user {user_id}")
                await websocket.send_json({
                    "type": "error",
                    "message": "Invalid JSON format"
                })
            except Exception as e:
                logger.error(
                    f"Error in NotificationWebSocket message loop: {type(e).__name__}: {str(e)}",
                    exc_info=True,
                    extra={
                        "user_id": user_id,
                        "connection_id": connection_id,
                        "ecosystem_id": ecosystem_id,
                        "error_type": type(e).__name__,
                        "error_message": str(e)
                    }
                )
                break

    except WebSocketDisconnect:
        # Expected when clients navigate away / close tab / network drops
        logger.info(f"NotificationWebSocket disconnected: user_id={user_id}, connection_id={connection_id}")
    except Exception as e:
        logger.error(
            f"Error in NotificationWebSocket: {type(e).__name__}: {str(e)}",
            exc_info=True,
            extra={
                "user_id": user_id,
                "connection_id": connection_id,
                "ecosystem_id": ecosystem_id,
                "error_type": type(e).__name__,
                "error_message": str(e)
            }
        )

    finally:
        # Disconnect
        if user_id:
            await websocket_manager.disconnect(user_id, ecosystem_id, connection_id)


@router.websocket("/ws/notifications/user")
async def user_firehose_websocket(websocket: WebSocket):
    """
    Ecosystem-agnostic notification firehose for the authenticated user.

    Payload shape matches /ws/notifications (``{type, notification}``), but
    delivery is keyed on user only. Consumers use this for cross-cutting UI
    signals like severity-tier sidebar auto-open or bell-pulse animations,
    which must fire regardless of which ecosystem tab the user is viewing.

    Per-ecosystem concerns (unread counts, per-tab event ticks) should stay
    on /ws/notifications so they remain ecosystem-scoped.
    """
    connection_id = str(uuid.uuid4())
    user = None
    user_id = None

    try:
        db = SessionLocal()
        try:
            user = authenticate_websocket_user(db, websocket)
            if user:
                user_id = user.id
        finally:
            db.close()

        if not user or not user_id:
            await websocket.close(code=1008, reason="Authentication required")
            return

        await websocket_manager.connect_user(user_id, connection_id, websocket)

        await websocket.send_json({
            "type": "connected",
            "connection_id": connection_id,
            "user_id": user_id,
            "scope": "user",
        })

        while True:
            try:
                message = await websocket.receive_text()
                data = json.loads(message)
                if data.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})
            except WebSocketDisconnect:
                break
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "message": "Invalid JSON format"})
            except Exception as e:
                logger.error(
                    f"Error in UserFirehoseWebSocket loop: {type(e).__name__}: {e}",
                    exc_info=True,
                )
                break

    except WebSocketDisconnect:
        logger.info(f"UserFirehoseWebSocket disconnected: user_id={user_id}")
    except Exception as e:
        logger.error(f"Error in UserFirehoseWebSocket: {type(e).__name__}: {e}", exc_info=True)

    finally:
        if user_id:
            await websocket_manager.disconnect_user(user_id, connection_id)


# Helper function to access manager from NotificationService
def get_notification_websocket_manager() -> NotificationWebSocketManager:
    """Get the global WebSocket manager instance."""
    return websocket_manager
