"""
Platform Chat — admin-ecosystem-wide rooms for platform agent collaboration.

Two seeded rooms live in the admin ecosystem:

  - ``platform-public``  — public read, write restricted to system + platform
                           agents. Surfaces high-signal lifecycle events
                           (workflow completions, ecosystem onboarding,
                           skill/model updates, social activity).
  - ``platform-private`` — operator-only read/write. Surfaces sensitive
                           events: degradations, errors, comms failures,
                           quota breaches, security findings.

Public API:
    seed_platform_chat_rooms(db)
        Idempotent seeder. Creates/repairs the two rooms and joins all
        enabled admin-ecosystem agents as participants.

    post_platform_chat_message(...)
        Insert a Message into a room. Sync wrapper used by Celery tasks +
        MCP tools; the async version (``apost_platform_chat_message``)
        also fans the message out to WebSocket subscribers.

    start_platform_chat_bridge()
        Subscribe to MonitoringEventBus. Tiered routing publishes select
        events as ``sender_type=system`` messages with structured metadata.
        Idempotent — safe to call repeatedly.

    bootstrap_platform_chat(db)
        One-shot startup hook: ensures rooms exist, then starts the bridge.
        Wired into FastAPI startup and Celery worker init.

See: docs/architecture/PLATFORM_CHAT.md
"""

from modules.services.platform_chat.rooms import (
    PLATFORM_PUBLIC_SLUG,
    PLATFORM_PRIVATE_SLUG,
    PLATFORM_ROOM_SLUGS,
    PlatformRoomKind,
    get_platform_room,
    list_platform_rooms,
    is_platform_room,
    platform_room_kind_for,
)
from modules.services.platform_chat.publisher import (
    post_platform_chat_message,
    apost_platform_chat_message,
    fetch_platform_chat_messages,
)
from modules.services.platform_chat.bridge import (
    start_platform_chat_bridge,
    stop_platform_chat_bridge,
    is_bridge_running,
)
from modules.services.platform_chat.bootstrap import bootstrap_platform_chat

__all__ = [
    "PLATFORM_PUBLIC_SLUG",
    "PLATFORM_PRIVATE_SLUG",
    "PLATFORM_ROOM_SLUGS",
    "PlatformRoomKind",
    "get_platform_room",
    "list_platform_rooms",
    "is_platform_room",
    "platform_room_kind_for",
    "post_platform_chat_message",
    "apost_platform_chat_message",
    "fetch_platform_chat_messages",
    "start_platform_chat_bridge",
    "stop_platform_chat_bridge",
    "is_bridge_running",
    "bootstrap_platform_chat",
]
