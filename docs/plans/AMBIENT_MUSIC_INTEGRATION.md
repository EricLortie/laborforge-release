# Ambient Music Integration - Development Plan

## Overview

Real-time generative music that responds to system telemetry and context. The platform connects to music generation services (Google Lyria, Mubert) and provides shared streams that multiple listeners can connect to simultaneously.

**Key Architecture Principles:**
1. **Shared Sessions** - One stream per scope (platform/ecosystem/agent), all listeners hear the same music
2. **Reuse Existing Visualizers** - Leverage the existing `AudioVisualizer` component system
3. **Cost Efficient** - Single provider connection per stream, broadcast to many via WebSocket
4. **Multi-level Access** - Platform-wide, ecosystem-specific, or agent-specific streams

**Providers:**
- **Google Lyria RealTime** (Gemini API) - WebSocket streaming, real-time parameter updates
- **Mubert API 3.0** - Infinite streaming, 150+ moods, production-ready

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         Music Session Manager                            │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │  Session Registry (Redis)                                         │   │
│  │  - platform::ambient → session_id, provider_url, params           │   │
│  │  - ecosystem:5::ambient → session_id, provider_url, params        │   │
│  │  - agent:42::ambient → session_id, provider_url, params           │   │
│  └──────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
            ┌───────────────────────┼───────────────────────┐
            ▼                       ▼                       ▼
    ┌───────────────┐       ┌───────────────┐       ┌───────────────┐
    │ Google Lyria  │       │ Google Lyria  │       │    Mubert     │
    │ (Platform)    │       │ (Eco:5)       │       │  (Agent:42)   │
    └───────┬───────┘       └───────┬───────┘       └───────┬───────┘
            │                       │                       │
            └───────────────────────┼───────────────────────┘
                                    ▼
                        ┌───────────────────────┐
                        │  Audio Relay Server   │
                        │  (WebSocket Hub)      │
                        └───────────┬───────────┘
                                    │
            ┌───────────────────────┼───────────────────────┐
            ▼                       ▼                       ▼
    ┌───────────────┐       ┌───────────────┐       ┌───────────────┐
    │   Listener 1  │       │   Listener 2  │       │   Listener 3  │
    │ (Status Page) │       │ (Dashboard)   │       │ (Agent Chat)  │
    └───────────────┘       └───────────────┘       └───────────────┘
```

---

## Phase 1: Provider Foundation

### 1.1 Directory Structure

```
modules/providers/music/
├── __init__.py
├── base.py                    # BaseMusicProvider ABC
├── factory.py                 # MusicProviderFactory
├── session_manager.py         # Shared session management
├── types.py                   # Dataclasses for music params
├── providers/
│   ├── __init__.py
│   ├── lyria.py               # GoogleLyriaProvider (Gemini)
│   └── mubert.py              # MubertProvider
└── translators/
    ├── __init__.py
    ├── base.py                # BaseContextTranslator ABC
    ├── telemetry.py           # TelemetryToMusicTranslator
    └── conversation.py        # ConversationMoodTranslator
```

### 1.2 Session Manager (session_manager.py)

```python
"""
Music Session Manager - Shared streaming sessions.

Ensures one provider connection per scope, multiple listeners share the same stream.
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, Any, Optional, List, Set
import redis.asyncio as redis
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

    def __init__(self, redis_url: str = "redis://redis:6379"):
        self.redis_url = redis_url
        self._redis: Optional[redis.Redis] = None
        self._local_sessions: Dict[str, MusicSession] = {}
        self._listeners: Dict[str, Set[str]] = {}  # session_id -> set of listener_ids

    async def _get_redis(self) -> redis.Redis:
        if self._redis is None:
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

        params = initial_params or {
            "mood": "ambient_calm",
            "energy": 0.3,
            "tempo_bpm": 85,
        }

        music_params = MusicParams(
            mood=MusicMood(params.get("mood", "ambient_calm")),
            energy=params.get("energy", 0.3),
            tempo_bpm=params.get("tempo_bpm", 85),
        )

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
        session_data = json.loads(await r.get(key) or "{}")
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
        session_data = json.loads(await r.get(key) or "{}")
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
        from modules.providers.music.base import MusicParams, MusicMood

        ecosystem_id = session.scope_id if session.scope == SessionScope.ECOSYSTEM else 1
        provider_instance = MusicProviderFactory.get_provider(session.provider, ecosystem_id)

        music_params = MusicParams(
            mood=MusicMood(new_params.get("mood", session.params.get("mood", "ambient_calm"))),
            energy=new_params.get("energy", session.params.get("energy", 0.3)),
            tempo_bpm=new_params.get("tempo_bpm", session.params.get("tempo_bpm", 85)),
        )

        await provider_instance.update_stream(
            session.provider_stream_id,
            music_params,
            transition_ms,
        )

        # Update session in Redis
        r = await self._get_redis()
        key = session.cache_key
        session_data = json.loads(await r.get(key) or "{}")
        session_data["params"] = {**session_data.get("params", {}), **new_params}
        session_data["last_activity"] = datetime.now(timezone.utc).isoformat()

        await r.setex(key, self.SESSION_TTL_SECONDS, json.dumps(session_data))

        # Publish update to listeners
        await r.publish(
            f"music:params:{session_id}",
            json.dumps({"params": new_params, "transition_ms": transition_ms}),
        )

        session.params = session_data["params"]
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

        ecosystem_id = session.scope_id if session.scope == SessionScope.ECOSYSTEM else 1
        provider_instance = MusicProviderFactory.get_provider(session.provider, ecosystem_id)
        await provider_instance.stop_stream(session.provider_stream_id)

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
                    return MusicSession(
                        session_id=session_data["session_id"],
                        scope=SessionScope(session_data["scope"]),
                        scope_id=session_data.get("scope_id"),
                        provider=session_data["provider"],
                        provider_stream_id=session_data["provider_stream_id"],
                        audio_relay_url=session_data["audio_relay_url"],
                        params=session_data["params"],
                        listener_count=session_data.get("listener_count", 0),
                    )

        return None

    def _build_relay_url(self, session_id: str) -> str:
        """Build WebSocket URL for audio relay."""
        import os
        base_url = os.getenv("MUSIC_RELAY_WS_URL", "wss://api.example.com")
        return f"{base_url}/ws/music/{session_id}"
```

### 1.3 Base Provider (base.py)

```python
"""
Base Music Provider - Abstract interface for real-time music generation.

Providers connect to external services (Lyria, Mubert) and provide
audio streams that can be relayed to multiple listeners.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Dict, Any, Optional, AsyncIterator
import asyncio


class MusicMood(Enum):
    """Standardized mood categories mapped to provider-specific values."""
    AMBIENT_CALM = "ambient_calm"
    AMBIENT_DARK = "ambient_dark"
    AMBIENT_HOPEFUL = "ambient_hopeful"
    ENERGETIC = "energetic"
    TENSE = "tense"
    TRIUMPHANT = "triumphant"
    MINIMAL = "minimal"
    GLITCH = "glitch"


@dataclass
class MusicParams:
    """Parameters for real-time music generation."""
    mood: MusicMood = MusicMood.AMBIENT_CALM
    energy: float = 0.5          # 0.0-1.0: Low to high energy
    valence: float = 0.5         # 0.0-1.0: Negative to positive
    tempo_bpm: int = 90          # 60-140 typical range
    intensity: float = 0.5       # 0.0-1.0: Subtle to intense
    genre: str = "ambient"       # Provider-specific genre

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mood": self.mood.value,
            "energy": self.energy,
            "valence": self.valence,
            "tempo_bpm": self.tempo_bpm,
            "intensity": self.intensity,
            "genre": self.genre,
        }


@dataclass
class MusicStream:
    """Represents an active music stream from a provider."""
    stream_id: str
    provider: str
    params: MusicParams
    websocket_url: Optional[str] = None
    audio_url: Optional[str] = None
    status: str = "initializing"  # initializing, playing, paused, stopped, error


class BaseMusicProvider(ABC):
    """
    Abstract base class for music generation providers.

    Each provider maintains a single connection to the external service,
    which is then relayed to multiple listeners via the session manager.
    """

    PROVIDER_ID: str = "base"
    DISPLAY_NAME: str = "Base Music Provider"
    SUPPORTS_STREAMING: bool = False
    SUPPORTS_TRACKS: bool = False

    def __init__(self, ecosystem_id: int, config: Dict[str, Any]):
        self.ecosystem_id = ecosystem_id
        self.config = config
        self._active_streams: Dict[str, MusicStream] = {}
        self._initialize()

    @abstractmethod
    def _initialize(self) -> None:
        """Initialize provider connection."""
        pass

    @abstractmethod
    async def health_check(self) -> Dict[str, Any]:
        """Check provider availability."""
        pass

    @abstractmethod
    async def start_stream(
        self,
        params: MusicParams,
        stream_id: Optional[str] = None,
    ) -> MusicStream:
        """Start a continuous music stream."""
        pass

    @abstractmethod
    async def update_stream(
        self,
        stream_id: str,
        params: MusicParams,
        transition_ms: int = 2000,
    ) -> MusicStream:
        """Update parameters of an active stream with crossfade."""
        pass

    @abstractmethod
    async def stop_stream(self, stream_id: str) -> None:
        """Stop an active stream."""
        pass

    @abstractmethod
    async def get_audio_chunks(
        self,
        stream_id: str,
    ) -> AsyncIterator[bytes]:
        """
        Yield audio chunks from the provider stream.

        Used by the audio relay server to broadcast to listeners.
        """
        pass

    def get_active_streams(self) -> Dict[str, MusicStream]:
        return self._active_streams.copy()

    def _get_api_key(self) -> str:
        """Get API key via credential service with cascading."""
        from modules.services.credential_service import UnifiedCredentialService
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            cred_service = UnifiedCredentialService(db, self.ecosystem_id)
            api_key = cred_service.get_provider_api_key(self.PROVIDER_ID)
            if api_key:
                return api_key

            import os
            env_var = self.config.get("api_key_env", f"{self.PROVIDER_ID.upper()}_API_KEY")
            return os.getenv(env_var, "")
        finally:
            db.close()
```

### 1.4 Google Lyria Provider (providers/lyria.py)

```python
"""
Google Lyria RealTime Provider - WebSocket-based streaming music generation.

Uses Gemini API with Lyria RealTime model for bidirectional, low-latency
music generation with real-time parameter updates.
"""

import asyncio
import json
import uuid
from typing import Dict, Any, Optional, AsyncIterator
import websockets

from ..base import BaseMusicProvider, MusicParams, MusicStream, MusicMood


class GoogleLyriaProvider(BaseMusicProvider):
    """
    Google Lyria RealTime music generation provider.

    Key difference from original plan: implements get_audio_chunks()
    to relay audio from Lyria WebSocket to multiple listeners.
    """

    PROVIDER_ID = "lyria"
    DISPLAY_NAME = "Google Lyria (Gemini)"
    SUPPORTS_STREAMING = True
    SUPPORTS_TRACKS = True

    MOOD_MAP = {
        MusicMood.AMBIENT_CALM: "calm",
        MusicMood.AMBIENT_DARK: "dark",
        MusicMood.AMBIENT_HOPEFUL: "hopeful",
        MusicMood.ENERGETIC: "energetic",
        MusicMood.TENSE: "tense",
        MusicMood.TRIUMPHANT: "triumphant",
        MusicMood.MINIMAL: "minimal",
        MusicMood.GLITCH: "electronic",
    }

    def _initialize(self) -> None:
        self.api_key = self._get_api_key()
        self.base_url = self.config.get(
            "base_url",
            "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
        )
        self._websockets: Dict[str, websockets.WebSocketClientProtocol] = {}
        self._audio_queues: Dict[str, asyncio.Queue] = {}

    async def health_check(self) -> Dict[str, Any]:
        if not self.api_key:
            return {
                "status": "unhealthy",
                "error": "API key not configured",
                "provider": self.PROVIDER_ID,
            }
        return {
            "status": "healthy",
            "provider": self.PROVIDER_ID,
            "active_streams": len(self._active_streams),
        }

    async def start_stream(
        self,
        params: MusicParams,
        stream_id: Optional[str] = None,
    ) -> MusicStream:
        """Start a Lyria music stream and begin receiving audio."""
        stream_id = stream_id or str(uuid.uuid4())
        ws_url = f"{self.base_url}?key={self.api_key}"

        stream = MusicStream(
            stream_id=stream_id,
            provider=self.PROVIDER_ID,
            params=params,
            websocket_url=ws_url,
            status="connecting",
        )
        self._active_streams[stream_id] = stream
        self._audio_queues[stream_id] = asyncio.Queue(maxsize=100)

        try:
            ws = await websockets.connect(ws_url)
            self._websockets[stream_id] = ws

            # Send initial configuration
            setup_msg = {
                "setup": {
                    "model": "models/lyria-realtime-exp",
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "musicGenerationConfig": {
                            "mood": self.MOOD_MAP.get(params.mood, "calm"),
                            "tempo": params.tempo_bpm,
                            "energy": params.energy,
                        }
                    }
                }
            }
            await ws.send(json.dumps(setup_msg))

            response = await ws.recv()
            setup_response = json.loads(response)

            if "setupComplete" in setup_response:
                stream.status = "playing"

                # Start audio generation
                start_msg = {
                    "realtimeInput": {
                        "musicInput": {"startGeneration": True}
                    }
                }
                await ws.send(json.dumps(start_msg))

                # Start background task to receive audio
                asyncio.create_task(self._receive_audio(stream_id, ws))
            else:
                stream.status = "error"

            return stream

        except Exception as e:
            stream.status = "error"
            raise RuntimeError(f"Failed to start Lyria stream: {e}")

    async def _receive_audio(
        self,
        stream_id: str,
        ws: websockets.WebSocketClientProtocol
    ) -> None:
        """Background task that receives audio from Lyria and queues it."""
        queue = self._audio_queues.get(stream_id)
        if not queue:
            return

        try:
            async for message in ws:
                if isinstance(message, bytes):
                    # Audio chunk
                    try:
                        queue.put_nowait(message)
                    except asyncio.QueueFull:
                        # Drop oldest chunk if queue full
                        queue.get_nowait()
                        queue.put_nowait(message)
                else:
                    # JSON message (status updates, etc.)
                    pass
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            # Signal end of stream
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                pass

    async def get_audio_chunks(
        self,
        stream_id: str,
    ) -> AsyncIterator[bytes]:
        """Yield audio chunks for relay to listeners."""
        queue = self._audio_queues.get(stream_id)
        if not queue:
            return

        while True:
            chunk = await queue.get()
            if chunk is None:
                break
            yield chunk

    async def update_stream(
        self,
        stream_id: str,
        params: MusicParams,
        transition_ms: int = 2000,
    ) -> MusicStream:
        """Update parameters with smooth transition."""
        if stream_id not in self._active_streams:
            raise ValueError(f"Stream {stream_id} not found")

        ws = self._websockets.get(stream_id)
        if not ws:
            raise RuntimeError(f"WebSocket not found for stream {stream_id}")

        update_msg = {
            "realtimeInput": {
                "musicInput": {
                    "updateConfig": {
                        "mood": self.MOOD_MAP.get(params.mood, "calm"),
                        "tempo": params.tempo_bpm,
                        "energy": params.energy,
                        "transitionDurationMs": transition_ms,
                    }
                }
            }
        }
        await ws.send(json.dumps(update_msg))

        stream = self._active_streams[stream_id]
        stream.params = params
        return stream

    async def stop_stream(self, stream_id: str) -> None:
        """Stop stream and cleanup."""
        ws = self._websockets.pop(stream_id, None)
        if ws:
            await ws.close()

        self._audio_queues.pop(stream_id, None)
        self._active_streams.pop(stream_id, None)
```

---

## Phase 2: Audio Relay Server

### 2.1 WebSocket Audio Relay (api/music_relay.py)

```python
"""
Music Audio Relay - WebSocket server that broadcasts audio to listeners.

One provider stream → many listener connections.
Uses Redis pub/sub for cross-process communication.
"""

import asyncio
import json
import logging
from typing import Dict, Set
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends
import redis.asyncio as redis

from modules.providers.music.session_manager import MusicSessionManager, SessionScope

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ws/music", tags=["music-relay"])

# Active WebSocket connections per session
connections: Dict[str, Set[WebSocket]] = {}


@router.websocket("/{session_id}")
async def music_stream_endpoint(
    websocket: WebSocket,
    session_id: str,
):
    """
    WebSocket endpoint for music streaming.

    Listeners connect here to receive audio from a shared session.
    Multiple connections to the same session_id hear the same audio.
    """
    await websocket.accept()

    session_manager = MusicSessionManager()
    listener_id = str(id(websocket))

    # Join session
    session = await session_manager.join_session(session_id, listener_id)
    if not session:
        await websocket.close(code=4004, reason="Session not found")
        return

    # Track connection
    if session_id not in connections:
        connections[session_id] = set()
    connections[session_id].add(websocket)

    # Send initial session info
    await websocket.send_json({
        "type": "session_info",
        "session_id": session.session_id,
        "params": session.params,
        "listener_count": session.listener_count,
    })

    try:
        # Subscribe to param updates
        r = await redis.from_url("redis://redis:6379")
        pubsub = r.pubsub()
        await pubsub.subscribe(f"music:params:{session_id}")

        # Start tasks
        audio_task = asyncio.create_task(
            relay_audio(websocket, session_id, session_manager)
        )
        params_task = asyncio.create_task(
            relay_param_updates(websocket, pubsub)
        )
        ping_task = asyncio.create_task(
            handle_pings(websocket)
        )

        # Wait for any task to complete (usually disconnect)
        done, pending = await asyncio.wait(
            [audio_task, params_task, ping_task],
            return_when=asyncio.FIRST_COMPLETED,
        )

        for task in pending:
            task.cancel()

    except WebSocketDisconnect:
        logger.info(f"Listener {listener_id} disconnected from {session_id}")
    finally:
        # Leave session
        await session_manager.leave_session(session_id, listener_id)
        connections[session_id].discard(websocket)

        if not connections[session_id]:
            del connections[session_id]


async def relay_audio(
    websocket: WebSocket,
    session_id: str,
    session_manager: MusicSessionManager,
):
    """Relay audio chunks from provider to listener."""
    from modules.providers.music.factory import MusicProviderFactory

    session = await session_manager._find_session(session_id)
    if not session:
        return

    ecosystem_id = session.scope_id if session.scope == SessionScope.ECOSYSTEM else 1
    provider = MusicProviderFactory.get_provider(session.provider, ecosystem_id)

    async for chunk in provider.get_audio_chunks(session.provider_stream_id):
        try:
            await websocket.send_bytes(chunk)
        except:
            break


async def relay_param_updates(websocket: WebSocket, pubsub):
    """Relay parameter updates to listener."""
    async for message in pubsub.listen():
        if message["type"] == "message":
            data = json.loads(message["data"])
            await websocket.send_json({
                "type": "params_update",
                **data,
            })


async def handle_pings(websocket: WebSocket):
    """Handle ping/pong for connection keepalive."""
    while True:
        try:
            data = await asyncio.wait_for(
                websocket.receive_json(),
                timeout=30.0
            )
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
        except asyncio.TimeoutError:
            # Send ping
            await websocket.send_json({"type": "ping"})
        except:
            break
```

---

## Phase 3: Frontend Components

### 3.1 Shared Audio Context (contexts/AmbientMusicContext.tsx)

```typescript
/**
 * AmbientMusicContext - Shared audio state across components.
 *
 * Manages a single audio connection per scope, shared by multiple visualizers/controls.
 */

import React, { createContext, useContext, useCallback, useRef, useState, useEffect } from 'react';

interface MusicParams {
  mood: string;
  energy: number;
  valence: number;
  tempo_bpm: number;
  intensity: number;
}

interface MusicSession {
  session_id: string;
  scope: 'platform' | 'ecosystem' | 'agent';
  scope_id?: number;
  params: MusicParams;
  listener_count: number;
  audio_relay_url: string;
}

interface AmbientMusicContextValue {
  // Session state
  session: MusicSession | null;
  isPlaying: boolean;
  isConnected: boolean;

  // Audio analysis for visualizers
  analyserNode: AnalyserNode | null;
  audioData: Float32Array | null;

  // Controls
  volume: number;
  setVolume: (v: number) => void;

  // Actions
  joinSession: (scope: 'platform' | 'ecosystem' | 'agent', scopeId?: number) => Promise<void>;
  leaveSession: () => void;
  updateParams: (params: Partial<MusicParams>) => Promise<void>;
}

const AmbientMusicContext = createContext<AmbientMusicContextValue | null>(null);

export const useAmbientMusic = () => {
  const ctx = useContext(AmbientMusicContext);
  if (!ctx) throw new Error('useAmbientMusic must be used within AmbientMusicProvider');
  return ctx;
};

export const AmbientMusicProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [session, setSession] = useState<MusicSession | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isConnected, setIsConnected] = useState(false);
  const [volume, setVolumeState] = useState(0.5);
  const [audioData, setAudioData] = useState<Float32Array | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const gainRef = useRef<GainNode | null>(null);
  const sourceRef = useRef<AudioBufferSourceNode | null>(null);

  // Initialize Web Audio API
  const initAudio = useCallback(() => {
    if (!audioContextRef.current) {
      audioContextRef.current = new AudioContext();
      analyserRef.current = audioContextRef.current.createAnalyser();
      analyserRef.current.fftSize = 256;
      gainRef.current = audioContextRef.current.createGain();
      gainRef.current.gain.value = volume;

      analyserRef.current.connect(gainRef.current);
      gainRef.current.connect(audioContextRef.current.destination);
    }
    return audioContextRef.current;
  }, [volume]);

  // Join a music session
  const joinSession = useCallback(async (
    scope: 'platform' | 'ecosystem' | 'agent',
    scopeId?: number
  ) => {
    // Get or create session via API
    const response = await fetch('/api/music/session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope, scope_id: scopeId }),
    });

    const sessionData = await response.json();
    if (sessionData.status !== 'success') {
      throw new Error(sessionData.error || 'Failed to join session');
    }

    setSession(sessionData.session);

    // Connect to WebSocket relay
    const wsUrl = sessionData.session.audio_relay_url.replace('https:', 'wss:').replace('http:', 'ws:');
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    const audioCtx = initAudio();

    ws.onopen = () => {
      setIsConnected(true);
      setIsPlaying(true);
    };

    ws.onmessage = async (event) => {
      if (event.data instanceof Blob) {
        // Audio chunk
        const arrayBuffer = await event.data.arrayBuffer();
        const audioBuffer = await audioCtx.decodeAudioData(arrayBuffer);

        const source = audioCtx.createBufferSource();
        source.buffer = audioBuffer;
        source.connect(analyserRef.current!);
        source.start();

        // Update audio data for visualizers
        const data = new Float32Array(analyserRef.current!.frequencyBinCount);
        analyserRef.current!.getFloatFrequencyData(data);
        setAudioData(data);
      } else {
        // JSON message
        const msg = JSON.parse(event.data);
        if (msg.type === 'params_update') {
          setSession(prev => prev ? { ...prev, params: { ...prev.params, ...msg.params } } : null);
        } else if (msg.type === 'session_info') {
          setSession(prev => prev ? { ...prev, listener_count: msg.listener_count } : null);
        }
      }
    };

    ws.onclose = () => {
      setIsConnected(false);
      setIsPlaying(false);
    };

    ws.onerror = (error) => {
      console.error('Music WebSocket error:', error);
      setIsConnected(false);
    };
  }, [initAudio]);

  // Leave session
  const leaveSession = useCallback(() => {
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    setSession(null);
    setIsPlaying(false);
    setIsConnected(false);
  }, []);

  // Update music parameters
  const updateParams = useCallback(async (params: Partial<MusicParams>) => {
    if (!session) return;

    await fetch('/api/music/session/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: session.session_id,
        params,
        transition_ms: 2000,
      }),
    });
  }, [session]);

  // Volume control
  const setVolume = useCallback((v: number) => {
    setVolumeState(v);
    if (gainRef.current) {
      gainRef.current.gain.value = v;
    }
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      leaveSession();
      if (audioContextRef.current) {
        audioContextRef.current.close();
      }
    };
  }, [leaveSession]);

  return (
    <AmbientMusicContext.Provider
      value={{
        session,
        isPlaying,
        isConnected,
        analyserNode: analyserRef.current,
        audioData,
        volume,
        setVolume,
        joinSession,
        leaveSession,
        updateParams,
      }}
    >
      {children}
    </AmbientMusicContext.Provider>
  );
};
```

### 3.2 Ambient Music Widget (components/music/AmbientMusicWidget.tsx)

```typescript
/**
 * AmbientMusicWidget - Compact music control with visualizer.
 *
 * Uses existing AudioVisualizer component and shared music context.
 */

import React, { useEffect, useState } from 'react';
import { Box, IconButton, Slider, Tooltip, Typography, Collapse } from '@mui/material';
import {
  MusicNote as MusicIcon,
  MusicOff as MusicOffIcon,
  VolumeUp as VolumeIcon,
  VolumeMute as MuteIcon,
  People as ListenersIcon,
  Settings as SettingsIcon,
} from '@mui/icons-material';
import { motion, AnimatePresence } from 'framer-motion';

import { useAmbientMusic } from '../../contexts/AmbientMusicContext';
import { AudioVisualizer } from '../visualizer/AudioVisualizer';
import { GameCard } from '../game/GameCard';
import type { VisualizerConfig } from '../../types/audioVisualizer';

interface AmbientMusicWidgetProps {
  scope: 'platform' | 'ecosystem' | 'agent';
  scopeId?: number;
  position?: 'fixed' | 'inline';
  visualizerType?: 'bars' | 'waveform' | 'radial' | 'orb' | 'spectrum';
  colorScheme?: string;
  autoStart?: boolean;
  showListenerCount?: boolean;
}

export const AmbientMusicWidget: React.FC<AmbientMusicWidgetProps> = ({
  scope,
  scopeId,
  position = 'fixed',
  visualizerType = 'bars',
  colorScheme = 'neon_green',
  autoStart = false,
  showListenerCount = true,
}) => {
  const {
    session,
    isPlaying,
    isConnected,
    analyserNode,
    volume,
    setVolume,
    joinSession,
    leaveSession,
  } = useAmbientMusic();

  const [showSettings, setShowSettings] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [prevVolume, setPrevVolume] = useState(0.5);

  // Auto-start if requested
  useEffect(() => {
    if (autoStart && !isPlaying) {
      joinSession(scope, scopeId);
    }
  }, [autoStart, isPlaying, joinSession, scope, scopeId]);

  const togglePlay = () => {
    if (isPlaying) {
      leaveSession();
    } else {
      joinSession(scope, scopeId);
    }
  };

  const toggleMute = () => {
    if (isMuted) {
      setVolume(prevVolume);
      setIsMuted(false);
    } else {
      setPrevVolume(volume);
      setVolume(0);
      setIsMuted(true);
    }
  };

  const visualizerConfig: VisualizerConfig = {
    type: visualizerType,
    enabled: true,
    colorScheme: colorScheme as any,
    width: 80,
    height: 32,
    sensitivity: 0.8,
    smoothing: 0.7,
    barCount: 16,
  };

  const containerStyle = position === 'fixed' ? {
    position: 'fixed' as const,
    bottom: 16,
    right: 16,
    zIndex: 1000,
  } : {};

  return (
    <GameCard sx={{ ...containerStyle, width: showSettings ? 280 : 'auto' }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, p: 1 }}>
        {/* Play/Stop button */}
        <Tooltip title={isPlaying ? 'Stop ambient music' : 'Start ambient music'}>
          <IconButton
            onClick={togglePlay}
            size="small"
            sx={{
              color: isPlaying ? 'var(--game-primary)' : 'var(--game-text-secondary)',
              animation: isConnected ? 'pulse 2s infinite' : 'none',
            }}
          >
            {isPlaying ? <MusicIcon /> : <MusicOffIcon />}
          </IconButton>
        </Tooltip>

        {/* Visualizer - uses existing component */}
        <AnimatePresence>
          {isPlaying && analyserNode && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 80, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
            >
              <AudioVisualizer
                config={visualizerConfig}
                audioElement={null}
                audioData={null}
                width={80}
                height={32}
              />
            </motion.div>
          )}
        </AnimatePresence>

        {/* Volume */}
        <AnimatePresence>
          {isPlaying && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 'auto', opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              style={{ display: 'flex', alignItems: 'center', gap: 4 }}
            >
              <IconButton onClick={toggleMute} size="small">
                {isMuted || volume === 0 ? <MuteIcon fontSize="small" /> : <VolumeIcon fontSize="small" />}
              </IconButton>
              <Slider
                value={isMuted ? 0 : volume}
                onChange={(_, v) => {
                  setVolume(v as number);
                  if (v > 0) setIsMuted(false);
                }}
                min={0}
                max={1}
                step={0.05}
                size="small"
                sx={{ width: 60 }}
              />
            </motion.div>
          )}
        </AnimatePresence>

        {/* Listener count */}
        {showListenerCount && session && session.listener_count > 1 && (
          <Tooltip title={`${session.listener_count} listeners`}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, color: 'var(--game-text-muted)' }}>
              <ListenersIcon fontSize="small" />
              <Typography variant="caption">{session.listener_count}</Typography>
            </Box>
          </Tooltip>
        )}

        {/* Settings toggle */}
        <IconButton onClick={() => setShowSettings(!showSettings)} size="small">
          <SettingsIcon fontSize="small" />
        </IconButton>
      </Box>

      {/* Settings panel */}
      <Collapse in={showSettings}>
        <Box sx={{ p: 2, borderTop: '1px solid var(--game-border-subtle)' }}>
          <Typography variant="caption" color="var(--game-text-muted)">
            {session ? `${session.scope} session` : 'Not connected'}
          </Typography>
          {session && (
            <Box sx={{ mt: 1, fontSize: 12 }}>
              <div>Mood: {session.params.mood}</div>
              <div>Energy: {Math.round(session.params.energy * 100)}%</div>
              <div>Tempo: {session.params.tempo_bpm} BPM</div>
            </Box>
          )}
        </Box>
      </Collapse>
    </GameCard>
  );
};

export default AmbientMusicWidget;
```

### 3.3 Ecosystem/Agent Music Tab Integration

Add to ecosystem and agent detail pages:

```typescript
// In EcosystemDetailPage.tsx or AgentDetailPage.tsx

import { AmbientMusicWidget } from '../components/music/AmbientMusicWidget';
import { AmbientMusicProvider } from '../contexts/AmbientMusicContext';

// Add a "Music" tab
const tabs = [
  // ... existing tabs
  { value: 'music', label: 'Ambient Music', icon: <MusicNote /> },
];

// Tab content
{activeTab === 'music' && (
  <AmbientMusicProvider>
    <Box sx={{ p: 3 }}>
      <Typography variant="h6" gutterBottom>
        Ecosystem Ambient Music
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        Shared music stream for this ecosystem. All members hear the same audio.
      </Typography>

      <AmbientMusicWidget
        scope="ecosystem"
        scopeId={ecosystem.id}
        position="inline"
        visualizerType="spectrum"
        showListenerCount={true}
      />

      {/* Full-width visualizer */}
      <Box sx={{ mt: 4, height: 200 }}>
        <AudioVisualizer
          config={{
            type: 'radial',
            enabled: true,
            width: '100%',
            height: 200,
            colorScheme: 'neon_green',
          }}
          audioElement={null}
        />
      </Box>
    </Box>
  </AmbientMusicProvider>
)}
```

---

## Phase 4: API Endpoints

### 4.1 Music Session API (api/music.py)

```python
"""
Music API - Session-based endpoints for shared music streams.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, Dict, Any

from modules.api.dependencies import get_current_ecosystem_id
from modules.providers.music.session_manager import MusicSessionManager, SessionScope

router = APIRouter(prefix="/music", tags=["music"])


class JoinSessionRequest(BaseModel):
    scope: str  # platform, ecosystem, agent
    scope_id: Optional[int] = None
    provider: str = "lyria"
    initial_params: Optional[Dict[str, Any]] = None


class UpdateSessionRequest(BaseModel):
    session_id: str
    params: Dict[str, Any]
    transition_ms: int = 2000


@router.post("/session")
async def get_or_create_session(
    request: JoinSessionRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get existing session or create new one.

    If a session already exists for this scope, returns it.
    Otherwise, starts a new provider stream and creates the session.
    """
    session_manager = MusicSessionManager()

    try:
        scope = SessionScope(request.scope)
        scope_id = request.scope_id or (ecosystem_id if scope == SessionScope.ECOSYSTEM else None)

        session = await session_manager.get_or_create_session(
            scope=scope,
            scope_id=scope_id,
            provider=request.provider,
            initial_params=request.initial_params,
        )

        return {
            "status": "success",
            "session": {
                "session_id": session.session_id,
                "scope": session.scope.value,
                "scope_id": session.scope_id,
                "params": session.params,
                "listener_count": session.listener_count,
                "audio_relay_url": session.audio_relay_url,
            },
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/session/update")
async def update_session_params(
    request: UpdateSessionRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update music parameters for a session."""
    session_manager = MusicSessionManager()

    session = await session_manager.update_session_params(
        session_id=request.session_id,
        new_params=request.params,
        transition_ms=request.transition_ms,
    )

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    return {
        "status": "success",
        "session_id": session.session_id,
        "params": session.params,
    }


@router.get("/session/{scope}")
async def get_session_info(
    scope: str,
    scope_id: Optional[int] = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get info about a session without joining it."""
    session_manager = MusicSessionManager()

    session_scope = SessionScope(scope)
    if session_scope == SessionScope.ECOSYSTEM and not scope_id:
        scope_id = ecosystem_id

    info = await session_manager.get_session_info(session_scope, scope_id)

    if not info:
        return {"status": "not_found", "message": "No active session for this scope"}

    return {"status": "success", "session": info}


@router.delete("/session/{session_id}")
async def stop_session(
    session_id: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Stop a music session."""
    session_manager = MusicSessionManager()
    await session_manager.stop_session(session_id)
    return {"status": "success"}
```

---

## Phase 5: YAML Seeding & MCP Server

### 5.1 Music Provider Definitions

```yaml
# imports/packages/platform/system/music_providers.yaml
providers:
  lyria:
    display_name: "Google Lyria (Gemini)"
    description: "Real-time streaming music via Gemini API"
    provider_type: cloud
    client_class: "modules.providers.music.providers.lyria:GoogleLyriaProvider"
    api_key_env: "GOOGLE_API_KEY"
    is_active: true
    is_default: true
    priority: 1
    capabilities:
      streaming: true
      real_time_updates: true
      shared_sessions: true

  mubert:
    display_name: "Mubert"
    description: "Infinite streaming with 150+ moods"
    provider_type: cloud
    client_class: "modules.providers.music.providers.mubert:MubertProvider"
    api_key_env: "MUBERT_API_KEY"
    is_active: true
    is_default: false
    priority: 2
```

### 5.2 MCP Server Definition

Add to `imports/packages/platform/system/mcp_server_definitions.yaml`:

```yaml
  - name: music
    slug: music
    display_name: "Music Server"
    description: "Shared ambient music sessions"
    module_path: modules.mcp_servers.music.mcp_server
    is_active: true
    priority: 50
```

---

## Phase 6: Background Jobs

### 6.1 Session Cleanup (tasks/music_tasks.py)

```python
"""Music background tasks."""

from celery import shared_task
import logging

logger = logging.getLogger(__name__)


@shared_task(bind=True, name="tasks.music.cleanup_idle_sessions")
def cleanup_idle_sessions(self):
    """
    Clean up sessions with no listeners.

    Sessions idle for 30+ minutes are stopped to free provider resources.
    """
    import asyncio
    from modules.providers.music.session_manager import MusicSessionManager

    async def cleanup():
        manager = MusicSessionManager()
        # Redis TTL handles most cleanup, but this catches edge cases
        # Implementation detail: scan for sessions with listener_count=0
        pass

    asyncio.run(cleanup())
    return {"status": "success"}
```

---

## Implementation Order

### Sprint 1: Foundation
1. [ ] Create `modules/providers/music/` directory structure
2. [ ] Implement `MusicSessionManager` with Redis
3. [ ] Implement `BaseMusicProvider` and `GoogleLyriaProvider`
4. [ ] Add `MusicProviderFactory`
5. [ ] Run seeder, verify provider loads

### Sprint 2: WebSocket Relay
1. [ ] Create audio relay WebSocket endpoint
2. [ ] Implement Redis pub/sub for param updates
3. [ ] Test single provider → multiple listeners
4. [ ] Add session lifecycle management

### Sprint 3: Frontend
1. [ ] Create `AmbientMusicContext` provider
2. [ ] Create `AmbientMusicWidget` using existing `AudioVisualizer`
3. [ ] Add to PublicStatusPage
4. [ ] Add ecosystem/agent music tabs

### Sprint 4: Polish & Mubert
1. [ ] Implement `MubertProvider`
2. [ ] Add telemetry-to-music translator
3. [ ] Background cleanup jobs
4. [ ] Tests

---

## Key Architecture Decisions

### Cost Efficiency
- **One stream per scope** - Platform has one stream, each ecosystem has one, each agent can have one
- **Shared sessions** - Multiple listeners don't create multiple provider connections
- **Redis TTL** - Sessions auto-expire when unused

### Existing Component Reuse
- **AudioVisualizer** - Full visualizer system already exists with 8 types
- **GameCard** - Game-themed container
- **WebSocket patterns** - Existing voice/chat WebSocket patterns

### Multi-Level Access
- **Platform scope** - Status page, system-wide
- **Ecosystem scope** - Ecosystem members share music
- **Agent scope** - Agent-specific ambient music

---

## Testing Strategy

### Unit Tests
- Session manager create/join/leave
- Provider stream lifecycle
- Parameter updates

### Integration Tests
- End-to-end WebSocket relay
- Multiple listeners same session
- Session expiration

### E2E Tests
- Status page ambient music
- Ecosystem tab music
- Cross-browser audio
