"""
Music API - Session-based endpoints for shared music streams.

Provides REST endpoints for creating, joining, and managing music sessions,
plus a WebSocket endpoint for receiving audio streams.
"""

import asyncio
import json
import logging
from modules.redis_url import resolve_redis_url
from typing import Optional, Dict, Any, Set

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException, Depends
from pydantic import BaseModel

from modules.api.dependencies import get_request_ecosystem_id
from modules.providers.music.session_manager import MusicSessionManager, SessionScope
from modules.error_handler import create_safe_500_error

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/music", tags=["music"])

# Active WebSocket connections per session
_connections: Dict[str, Set[WebSocket]] = {}


# Request/Response Models
class JoinSessionRequest(BaseModel):
    scope: str  # platform, ecosystem, agent
    scope_id: Optional[int] = None
    provider: str = "lyria"
    initial_params: Optional[Dict[str, Any]] = None


class UpdateSessionRequest(BaseModel):
    session_id: str
    params: Dict[str, Any]
    transition_ms: int = 2000


class SessionResponse(BaseModel):
    status: str
    session: Optional[Dict[str, Any]] = None
    message: Optional[str] = None
    error: Optional[str] = None


# REST Endpoints

@router.post("/session", response_model=SessionResponse)
async def get_or_create_session(
    request: JoinSessionRequest,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """
    Get existing session or create new one.

    If a session already exists for this scope, returns it.
    Otherwise, starts a new provider stream and creates the session.
    """
    session_manager = MusicSessionManager()

    try:
        scope = SessionScope(request.scope)

        # Determine scope_id
        if request.scope_id:
            scope_id = request.scope_id
        elif scope == SessionScope.ECOSYSTEM and ecosystem_id:
            scope_id = ecosystem_id
        elif scope == SessionScope.PLATFORM:
            scope_id = None
        else:
            scope_id = request.scope_id

        session = await session_manager.get_or_create_session(
            scope=scope,
            scope_id=scope_id,
            provider=request.provider,
            initial_params=request.initial_params,
        )

        return SessionResponse(
            status="success",
            session={
                "session_id": session.session_id,
                "scope": session.scope.value,
                "scope_id": session.scope_id,
                "params": session.params,
                "listener_count": session.listener_count,
                "audio_relay_url": session.audio_relay_url,
            },
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise create_safe_500_error(e, "creating music session", logger)
    finally:
        await session_manager.close()


@router.post("/session/update", response_model=SessionResponse)
async def update_session_params(
    request: UpdateSessionRequest,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """Update music parameters for a session."""
    session_manager = MusicSessionManager()

    try:
        session = await session_manager.update_session_params(
            session_id=request.session_id,
            new_params=request.params,
            transition_ms=request.transition_ms,
        )

        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        return SessionResponse(
            status="success",
            session={
                "session_id": session.session_id,
                "params": session.params,
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "updating music session", logger)
    finally:
        await session_manager.close()


@router.get("/session/{scope}", response_model=SessionResponse)
async def get_session_info(
    scope: str,
    scope_id: Optional[int] = None,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """Get info about a session without joining it."""
    session_manager = MusicSessionManager()

    try:
        session_scope = SessionScope(scope)

        # Use ecosystem_id from header if not provided
        if session_scope == SessionScope.ECOSYSTEM and not scope_id and ecosystem_id:
            scope_id = ecosystem_id

        info = await session_manager.get_session_info(session_scope, scope_id)

        if not info:
            return SessionResponse(
                status="not_found",
                message="No active session for this scope",
            )

        return SessionResponse(status="success", session=info)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await session_manager.close()


@router.delete("/session/{session_id}")
async def stop_session(
    session_id: str,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """Stop a music session."""
    session_manager = MusicSessionManager()

    try:
        await session_manager.stop_session(session_id)
        return {"status": "success"}
    except Exception as e:
        raise create_safe_500_error(e, "stopping music session", logger)
    finally:
        await session_manager.close()


@router.get("/providers")
async def list_providers():
    """List available music providers."""
    from modules.providers.music.factory import MusicProviderFactory

    providers = MusicProviderFactory.get_available_providers()
    return {"status": "success", "providers": providers}


@router.get("/provider/status")
async def get_provider_status(
    provider: str = "lyria",
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """
    Check if the music provider is properly configured.

    Returns whether the provider has valid API credentials and is ready to stream.
    Used by frontend to determine whether to show the music player.
    """
    from modules.providers.music.factory import MusicProviderFactory

    try:
        # Get provider instance
        eco_id = ecosystem_id or 1
        provider_instance = MusicProviderFactory.get_provider(provider, eco_id)

        # Check health
        health = await provider_instance.health_check()

        is_configured = health.get("status") == "healthy"
        is_mock_mode = health.get("status") == "degraded" or not provider_instance.api_key

        return {
            "status": "success",
            "provider": provider,
            "configured": is_configured,
            "mock_mode": is_mock_mode,
            "message": health.get("error") if not is_configured else None,
        }

    except Exception as e:
        logger.warning(f"Error checking provider status: {e}")
        return {
            "status": "success",
            "provider": provider,
            "configured": False,
            "mock_mode": True,
            "message": str(e),
        }


# WebSocket Endpoint for Audio Relay

@router.websocket("/stream/{session_id}")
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

    try:
        # Join session
        session = await session_manager.join_session(session_id, listener_id)
        if not session:
            await websocket.close(code=4004, reason="Session not found")
            return

        # Track connection
        if session_id not in _connections:
            _connections[session_id] = set()
        _connections[session_id].add(websocket)

        # Send initial session info
        await websocket.send_json({
            "type": "session_info",
            "session_id": session.session_id,
            "params": session.params,
            "listener_count": session.listener_count,
        })

        # Start relay tasks
        audio_task = asyncio.create_task(
            _relay_audio(websocket, session_id, session_manager)
        )
        params_task = asyncio.create_task(
            _relay_param_updates(websocket, session_id)
        )
        ping_task = asyncio.create_task(
            _handle_pings(websocket)
        )

        # Wait for any task to complete (usually disconnect)
        done, pending = await asyncio.wait(
            [audio_task, params_task, ping_task],
            return_when=asyncio.FIRST_COMPLETED,
        )

        for task in pending:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    except WebSocketDisconnect:
        logger.info(f"Listener {listener_id} disconnected from {session_id}")
    except Exception as e:
        logger.exception(f"WebSocket error for session {session_id}")
    finally:
        # Leave session
        await session_manager.leave_session(session_id, listener_id)
        _connections.get(session_id, set()).discard(websocket)

        if session_id in _connections and not _connections[session_id]:
            del _connections[session_id]

        await session_manager.close()


async def _relay_audio(
    websocket: WebSocket,
    session_id: str,
    session_manager: MusicSessionManager,
):
    """Relay audio chunks from provider to listener."""
    from modules.providers.music.factory import MusicProviderFactory
    from modules.providers.music.base import MusicParams

    session = await session_manager._find_session(session_id)
    if not session:
        return

    ecosystem_id = session.scope_id if session.scope == SessionScope.ECOSYSTEM else 1
    provider = MusicProviderFactory.get_provider(session.provider, ecosystem_id)

    # Check if stream is actually running - if not, restart it
    # (This handles the case where session exists in Redis but stream isn't active in memory)
    if session.provider_stream_id not in provider._active_streams:
        logger.info(f"Restarting stream for session {session_id}")
        try:
            params = MusicParams.from_dict(session.params)
            await provider.start_stream(params, session.provider_stream_id)
        except Exception as e:
            logger.error(f"Failed to restart stream: {e}")
            return

    try:
        async for chunk in provider.get_audio_chunks(session.provider_stream_id):
            try:
                await websocket.send_bytes(chunk)
            except Exception:
                break
    except asyncio.CancelledError:
        pass


async def _relay_param_updates(websocket: WebSocket, session_id: str):
    """Relay parameter updates to listener via Redis pub/sub."""
    try:
        import redis.asyncio as redis_async
        import os

        redis_url = resolve_redis_url()
        r = await redis_async.from_url(redis_url)
        pubsub = r.pubsub()
        await pubsub.subscribe(f"music:params:{session_id}")

        async for message in pubsub.listen():
            if message["type"] == "message":
                try:
                    data = json.loads(message["data"])
                    await websocket.send_json({
                        "type": "params_update",
                        **data,
                    })
                except Exception:
                    pass

    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.warning(f"Param relay error: {e}")


async def _handle_pings(websocket: WebSocket):
    """Handle ping/pong for connection keepalive."""
    try:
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
    except asyncio.CancelledError:
        pass
    except Exception:
        pass
