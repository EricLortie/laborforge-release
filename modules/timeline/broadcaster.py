"""
Timeline Event Broadcaster

Provides WebSocket broadcasting for real-time timeline updates.
Uses Redis pub/sub for cross-instance communication.
"""

import asyncio
import json
import logging
from typing import Dict, Set, Optional, Any, Callable
from datetime import datetime

from modules.models import AgentEvent

logger = logging.getLogger(__name__)

# In-memory store of active WebSocket connections
# In production, this should use Redis pub/sub for multi-instance support
_connections: Dict[str, Set[Callable]] = {}  # channel_key -> set of callback functions


def get_channel_key(ecosystem_id: int, agent_id: Optional[int] = None) -> str:
    """Generate channel key for subscriptions."""
    if agent_id:
        return f"timeline:eco:{ecosystem_id}:agent:{agent_id}"
    return f"timeline:eco:{ecosystem_id}"


def subscribe(
    ecosystem_id: int,
    agent_id: Optional[int],
    callback: Callable[[Dict[str, Any]], None]
) -> str:
    """
    Subscribe to timeline events.
    
    Args:
        ecosystem_id: Ecosystem ID to subscribe to
        agent_id: Agent ID to filter events (optional)
        callback: Function to call with event data
        
    Returns:
        Subscription key for unsubscribing
    """
    channel_key = get_channel_key(ecosystem_id, agent_id)
    
    if channel_key not in _connections:
        _connections[channel_key] = set()
    
    _connections[channel_key].add(callback)
    logger.debug(f"Subscribed to {channel_key}, total subscribers: {len(_connections[channel_key])}")
    
    return channel_key


def unsubscribe(channel_key: str, callback: Callable) -> None:
    """
    Unsubscribe from timeline events.
    
    Args:
        channel_key: Subscription key from subscribe()
        callback: The callback function to remove
    """
    if channel_key in _connections:
        _connections[channel_key].discard(callback)
        if not _connections[channel_key]:
            del _connections[channel_key]
        logger.debug(f"Unsubscribed from {channel_key}")


async def broadcast_event(event: Any) -> None:
    """
    Broadcast a timeline event to all subscribers.
    
    Args:
        event: AgentEvent to broadcast
    """
    # IMPORTANT:
    # Never rely on SQLAlchemy ORM instances crossing async boundaries. They may be detached
    # by the time this coroutine runs (common in Celery/async fire-and-forget usage).
    #
    # Prefer broadcasting plain dict event payloads. If an ORM instance is provided, convert it
    # defensively.
    if isinstance(event, dict):
        event_data = event
    else:
        event_data = event.to_dict()
    
    # Broadcast to ecosystem-level subscribers
    ecosystem_id = event_data.get("ecosystem_id")
    agent_id = event_data.get("agent_id")

    if ecosystem_id is None:
        return

    eco_key = get_channel_key(int(ecosystem_id))
    await _broadcast_to_channel(eco_key, event_data)
    
    # Broadcast to agent-specific subscribers
    if agent_id:
        agent_key = get_channel_key(int(ecosystem_id), int(agent_id))
        await _broadcast_to_channel(agent_key, event_data)


async def _broadcast_to_channel(channel_key: str, event_data: Dict[str, Any]) -> None:
    """Broadcast event to all subscribers on a channel."""
    if channel_key not in _connections:
        return
    
    callbacks = list(_connections[channel_key])
    for callback in callbacks:
        try:
            if asyncio.iscoroutinefunction(callback):
                await callback(event_data)
            else:
                callback(event_data)
        except Exception as e:
            logger.error(f"Error broadcasting to subscriber: {e}")


def broadcast_event_sync(event: Any) -> None:
    """
    Synchronous wrapper for broadcasting events.
    
    Creates a new event loop if needed for use from sync contexts.
    
    Args:
        event: AgentEvent to broadcast
    """
    try:
        loop = asyncio.get_running_loop()
        # We have a running loop - schedule the coroutine
        asyncio.ensure_future(broadcast_event(event))
    except RuntimeError:
        # No running event loop - safe to use asyncio.run()
        asyncio.run(broadcast_event(event))


class TimelineWebSocketManager:
    """
    WebSocket connection manager for timeline streaming.
    
    Handles WebSocket lifecycle and message routing.
    """
    
    def __init__(self):
        self.active_connections: Dict[str, Set] = {}  # connection_id -> websocket
        self.subscriptions: Dict[str, str] = {}  # connection_id -> channel_key
    
    async def connect(
        self,
        websocket,
        connection_id: str,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
        agent_ids: Optional[Set[int]] = None,
        categories: Optional[Set[str]] = None,
    ) -> None:
        """
        Accept a WebSocket connection and subscribe to events.

        Args:
            websocket: WebSocket connection
            connection_id: Unique connection identifier
            ecosystem_id: Ecosystem to subscribe to
            agent_id: Agent to filter events (optional)
            categories: If set, only emit events whose category is in this set
        """
        await websocket.accept()

        # Define callback that sends to this websocket
        # If agent_ids is provided, filter events server-side before sending.
        async def send_callback(event_data: Dict[str, Any]):
            try:
                if categories:
                    cat = event_data.get("category")
                    if cat is None or str(cat) not in categories:
                        return
                if agent_ids:
                    event_agent_id = event_data.get("agent_id")
                    if event_agent_id is None or int(event_agent_id) not in agent_ids:
                        return
                await websocket.send_json({
                    "type": "timeline_event",
                    "data": event_data
                })
            except Exception as e:
                logger.debug(f"Error sending to websocket {connection_id}: {e}")
        
        # Subscribe to channel
        # If agent_ids filter is present, we subscribe at ecosystem level and filter in callback.
        subscribe_agent_id = None if agent_ids else agent_id
        channel_key = subscribe(ecosystem_id, subscribe_agent_id, send_callback)
        self.subscriptions[connection_id] = channel_key
        
        # Store websocket and callback
        self.active_connections[connection_id] = {
            "websocket": websocket,
            "callback": send_callback,
            "channel_key": channel_key,
        }
        
        logger.info(f"WebSocket connected: {connection_id} to {channel_key}")
        
        # Send connection confirmation
        await websocket.send_json({
            "type": "connected",
            "channel": channel_key,
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
        })
    
    async def disconnect(self, connection_id: str) -> None:
        """
        Disconnect a WebSocket and unsubscribe from events.
        
        Args:
            connection_id: Connection identifier
        """
        if connection_id in self.active_connections:
            conn = self.active_connections[connection_id]
            unsubscribe(conn["channel_key"], conn["callback"])
            del self.active_connections[connection_id]
        
        if connection_id in self.subscriptions:
            del self.subscriptions[connection_id]
        
        logger.info(f"WebSocket disconnected: {connection_id}")
    
    async def handle_message(self, connection_id: str, message: Dict[str, Any]) -> None:
        """
        Handle incoming WebSocket message.
        
        Supports:
        - ping: responds with pong
        - filter: update event filters
        
        Args:
            connection_id: Connection identifier
            message: Parsed message data
        """
        if connection_id not in self.active_connections:
            return
        
        websocket = self.active_connections[connection_id]["websocket"]
        msg_type = message.get("type", "")
        
        if msg_type == "ping":
            await websocket.send_json({"type": "pong"})
        elif msg_type == "filter":
            # Client wants to update filters (categories, etc.)
            # This could be extended to re-subscribe with new filters
            await websocket.send_json({
                "type": "filter_updated",
                "filters": message.get("filters", {})
            })


# Global WebSocket manager instance
websocket_manager = TimelineWebSocketManager()

