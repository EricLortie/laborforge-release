"""
Music Session Manager - Shared streaming sessions.

Ensures one provider connection per scope, multiple listeners share the same stream.
"""

import asyncio
import json
import logging
import os
from modules.redis_url import resolve_redis_url
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, Any, Optional, Set
import uuid

logger = logging.getLogger(__name__)


class SessionScope(Enum):
    """Scope levels for music sessions."""
    PLATFORM = "platform"      # Platform-wide (status page)
    ECOSYSTEM = "ecosystem"    # Ecosystem-specific
    AGENT = "agent"            # Agent-specific


@dataclass
class MusicSession:
    """Active music session."""
    session_id: str
    scope: SessionScope
    scope_id: Optional[int]  # ecosystem_id or agent_id
    provider: str
    provider_stream_id: str
    audio_relay_url: str  # WebSocket URL for listeners
    params: Dict[str, Any]
    listener_count: int = 0
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_activity: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def cache_key(self) -> str:
        """Redis key for this session."""
        if self.scope == SessionScope.PLATFORM:
            return "music:session:platform::ambient"
        elif self.scope == SessionScope.ECOSYSTEM:
            return f"music:session:ecosystem:{self.scope_id}::ambient"
        else:
            return f"music:session:agent:{self.scope_id}::ambient"


class MusicSessionManager:
    """
    Manages shared music sessions.

    Key behaviors:
    1. `get_or_create_session()` - Returns existing session or creates new one
    2. `join_session()` - Increments listener count
    3. `leave_session()` - Decrements listener count, stops if no listeners
    4. `update_session_params()` - Updates music params, broadcasts to all listeners
    """

    REDIS_PREFIX = "music:session:"
    SESSION_TTL_SECONDS = 3600  # 1 hour idle timeout

    def __init__(self, redis_url: Optional[str] = None):
        self.redis_url = redis_url or resolve_redis_url()
        self._redis = None
        self._local_sessions: Dict[str, MusicSession] = {}
        self._listeners: Dict[str, Set[str]] = {}  # session_id -> set of listener_ids

    async def _get_redis(self):
        """Get async Redis connection."""
        if self._redis is None:
            import redis.asyncio as redis
            self._redis = await redis.from_url(self.redis_url)
        return self._redis

    def _scope_key(
        self,
        scope: SessionScope,
        scope_id: Optional[int] = None
    ) -> str:
        """Build Redis key for a scope."""
        if scope == SessionScope.PLATFORM:
            return f"{self.REDIS_PREFIX}platform::ambient"
        elif scope == SessionScope.ECOSYSTEM:
            return f"{self.REDIS_PREFIX}ecosystem:{scope_id}::ambient"
        else:
            return f"{self.REDIS_PREFIX}agent:{scope_id}::ambient"

    async def get_or_create_session(
        self,
        scope: SessionScope,
        scope_id: Optional[int] = None,
        provider: str = "lyria",
        initial_params: Optional[Dict[str, Any]] = None,
    ) -> MusicSession:
        """
        Get existing session for scope or create a new one.

        This is the main entry point. If a session already exists for this scope,
        return it. Otherwise, start a new provider stream and create the session.
        """
        r = await self._get_redis()
        key = self._scope_key(scope, scope_id)

        # Check for existing session
        existing = await r.get(key)
        if existing:
            session_data = json.loads(existing)
            session = MusicSession(
                session_id=session_data["session_id"],
                scope=SessionScope(session_data["scope"]),
                scope_id=session_data.get("scope_id"),
                provider=session_data["provider"],
                provider_stream_id=session_data["provider_stream_id"],
                audio_relay_url=session_data["audio_relay_url"],
                params=session_data["params"],
                listener_count=session_data.get("listener_count", 0),
            )
            logger.info(f"Returning existing session: {session.session_id}")
            return session

        # Create new session
        session_id = str(uuid.uuid4())

        # Start provider stream
        from modules.providers.music.factory import MusicProviderFactory
        from modules.providers.music.base import MusicParams, MusicMood

        ecosystem_id = scope_id if scope == SessionScope.ECOSYSTEM else 1
        provider_instance = MusicProviderFactory.get_provider(provider, ecosystem_id)

        # Use complete default params matching MusicParams dataclass
        params = initial_params or {
            "mood": "ambient_calm",
            "energy": 0.3,
            "valence": 0.5,
            "tempo_bpm": 85,
            "intensity": 0.5,
            "genre": "ambient",
        }

        music_params = MusicParams.from_dict(params)

        stream = await provider_instance.start_stream(music_params, session_id)

        # Create session record
        session = MusicSession(
            session_id=session_id,
            scope=scope,
            scope_id=scope_id,
            provider=provider,
            provider_stream_id=stream.stream_id,
            audio_relay_url=self._build_relay_url(session_id),
            params=params,
            listener_count=0,
        )

        # Store in Redis
        session_data = {
            "session_id": session.session_id,
            "scope": session.scope.value,
            "scope_id": session.scope_id,
            "provider": session.provider,
            "provider_stream_id": session.provider_stream_id,
            "audio_relay_url": session.audio_relay_url,
            "params": session.params,
            "listener_count": 0,
            "created_at": session.created_at.isoformat(),
        }
        await r.setex(key, self.SESSION_TTL_SECONDS, json.dumps(session_data))

        self._local_sessions[session_id] = session
        logger.info(f"Created new session: {session_id} for {scope.value}")

        return session

    async def join_session(
        self,
        session_id: str,
        listener_id: str
    ) -> Optional[MusicSession]:
        """
        Join a session as a listener.

        Increments listener count and refreshes TTL.
        """
        r = await self._get_redis()

        # Find session
        session = await self._find_session(session_id)
        if not session:
            return None

        # Update listener count
        key = session.cache_key
        raw_data = await r.get(key)
        if not raw_data:
            return None

        session_data = json.loads(raw_data)
        session_data["listener_count"] = session_data.get("listener_count", 0) + 1
        session_data["last_activity"] = datetime.now(timezone.utc).isoformat()

        await r.setex(key, self.SESSION_TTL_SECONDS, json.dumps(session_data))

        # Track listener
        if session_id not in self._listeners:
            self._listeners[session_id] = set()
        self._listeners[session_id].add(listener_id)

        session.listener_count = session_data["listener_count"]
        logger.info(f"Listener {listener_id} joined session {session_id}")

        return session

    async def leave_session(
        self,
        session_id: str,
        listener_id: str
    ) -> None:
        """
        Leave a session.

        Decrements listener count. If no listeners remain, session will
        expire via TTL (not immediately stopped for reconnection grace period).
        """
        r = await self._get_redis()

        session = await self._find_session(session_id)
        if not session:
            return

        # Update listener count
        key = session.cache_key
        raw_data = await r.get(key)
        if not raw_data:
            return

        session_data = json.loads(raw_data)
        session_data["listener_count"] = max(0, session_data.get("listener_count", 1) - 1)
        session_data["last_activity"] = datetime.now(timezone.utc).isoformat()

        await r.setex(key, self.SESSION_TTL_SECONDS, json.dumps(session_data))

        # Remove listener tracking
        if session_id in self._listeners:
            self._listeners[session_id].discard(listener_id)

        logger.info(f"Listener {listener_id} left session {session_id}")

    async def update_session_params(
        self,
        session_id: str,
        new_params: Dict[str, Any],
        transition_ms: int = 2000,
    ) -> Optional[MusicSession]:
        """
        Update music parameters for a session.

        Updates the provider stream and notifies all listeners via pub/sub.
        """
        session = await self._find_session(session_id)
        if not session:
            return None

        # Update provider stream
        from modules.providers.music.factory import MusicProviderFactory
        from modules.providers.music.base import MusicParams

        ecosystem_id = session.scope_id if session.scope == SessionScope.ECOSYSTEM else 1
        provider_instance = MusicProviderFactory.get_provider(session.provider, ecosystem_id)

        # Merge new params with existing
        merged_params = {**session.params, **new_params}
        music_params = MusicParams.from_dict(merged_params)

        await provider_instance.update_stream(
            session.provider_stream_id,
            music_params,
            transition_ms,
        )

        # Update session in Redis
        r = await self._get_redis()
        key = session.cache_key
        raw_data = await r.get(key)
        if not raw_data:
            return None

        session_data = json.loads(raw_data)
        session_data["params"] = merged_params
        session_data["last_activity"] = datetime.now(timezone.utc).isoformat()

        await r.setex(key, self.SESSION_TTL_SECONDS, json.dumps(session_data))

        # Publish update to listeners
        await r.publish(
            f"music:params:{session_id}",
            json.dumps({"params": new_params, "transition_ms": transition_ms}),
        )

        session.params = merged_params
        return session

    async def stop_session(self, session_id: str) -> None:
        """
        Stop a session and release provider resources.
        """
        session = await self._find_session(session_id)
        if not session:
            return

        # Stop provider stream
        from modules.providers.music.factory import MusicProviderFactory

        try:
            ecosystem_id = session.scope_id if session.scope == SessionScope.ECOSYSTEM else 1
            provider_instance = MusicProviderFactory.get_provider(session.provider, ecosystem_id)
            await provider_instance.stop_stream(session.provider_stream_id)
        except Exception as e:
            logger.warning(f"Error stopping provider stream: {e}")

        # Remove from Redis
        r = await self._get_redis()
        await r.delete(session.cache_key)

        # Notify listeners
        await r.publish(f"music:session:{session_id}", json.dumps({"event": "stopped"}))

        self._local_sessions.pop(session_id, None)
        self._listeners.pop(session_id, None)

        logger.info(f"Stopped session: {session_id}")

    async def get_session_info(
        self,
        scope: SessionScope,
        scope_id: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Get info about a session without joining it."""
        r = await self._get_redis()
        key = self._scope_key(scope, scope_id)

        data = await r.get(key)
        if data:
            return json.loads(data)
        return None

    async def _find_session(self, session_id: str) -> Optional[MusicSession]:
        """Find a session by ID."""
        if session_id in self._local_sessions:
            return self._local_sessions[session_id]

        r = await self._get_redis()

        # Search across all session keys
        async for key in r.scan_iter(f"{self.REDIS_PREFIX}*"):
            data = await r.get(key)
            if data:
                session_data = json.loads(data)
                if session_data.get("session_id") == session_id:
                    session = MusicSession(
                        session_id=session_data["session_id"],
                        scope=SessionScope(session_data["scope"]),
                        scope_id=session_data.get("scope_id"),
                        provider=session_data["provider"],
                        provider_stream_id=session_data["provider_stream_id"],
                        audio_relay_url=session_data["audio_relay_url"],
                        params=session_data["params"],
                        listener_count=session_data.get("listener_count", 0),
                    )
                    self._local_sessions[session_id] = session
                    return session

        return None

    def _build_relay_url(self, session_id: str) -> str:
        """Build WebSocket URL for audio relay."""
        from modules.utils.api_base_url import get_api_base_url
        base_url = get_api_base_url(default="https://api.laborforge.ai")
        # Convert https to wss for WebSocket
        ws_base = base_url.replace("https://", "wss://").replace("http://", "ws://")
        # The WebSocket endpoint is at /api/music/stream/{session_id}
        return f"{ws_base}/api/music/stream/{session_id}"

    async def close(self) -> None:
        """Close Redis connection."""
        if self._redis:
            await self._redis.close()
            self._redis = None
