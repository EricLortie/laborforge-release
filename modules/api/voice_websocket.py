"""
WebSocket handler for real-time voice chat using RealTimeTTS.
Integrates with existing agent system and conversation management.

Features:
- Real-time bidirectional audio streaming
- Voice Activity Detection (VAD) for automatic end-of-utterance
- Agent tool integration via ConversationGraphExecutor
- Rate limiting per agent/user
"""
import json
import logging
import asyncio
import secrets
import time
from typing import Dict, Any, Optional
from fastapi import WebSocket, WebSocketDisconnect, HTTPException
from fastapi.routing import APIRouter

from modules.models import User, Conversation, Agent, Message
from modules.database import SessionLocal
from modules.api.access import can_user_continue_conversation, require_ecosystem_membership_or_superuser
from modules.api.websocket_auth import websocket_revalidate
from modules.services.voice_opening_service import VoiceOpeningService
from modules.services.voice_service import VoiceService
from modules.voice.vad import StreamingVAD, VADConfig, VADMode
from modules.api.auth import SECRET, cookie_transport
from modules.middleware import check_rate_limit, increment_rate_limit, get_or_create_rate_limit_window
from modules.permissions.access_policy import AccessPolicyChecker
from modules.voice.voice_limits import (
    VoiceLimitDenied,
    VoiceSessionGuard,
    resolve_voice_limits,
    ws_client_ip,
)
import jwt

# Audio safety limits
MAX_AUDIO_CHUNK_BYTES = 1024 * 1024       # 1 MB per chunk
MAX_AUDIO_BUFFER_BYTES = 10 * 1024 * 1024  # 10 MB total buffer

logger = logging.getLogger(__name__)

router = APIRouter()


class VoiceWebSocketManager:
    """Manages voice WebSocket connections and sessions."""
    
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
        self.voice_sessions: Dict[str, Dict[str, Any]] = {}
    
    async def connect(self, websocket: WebSocket, session_id: str):
        """Accept WebSocket connection and initialize session."""
        await websocket.accept()
        self.active_connections[session_id] = websocket
        
        # Initialize voice session data with VAD for automatic end-of-utterance detection.
        # Frontend sends 16kHz PCM S16LE (see AudioCaptureService + vadService). Previously
        # this was 48000, which made VAD frame math 3x too large — "600ms silence" became
        # ~1800ms real time before end_utterance triggered. Keep this in lockstep with the
        # frontend capture rate and the transcribe_audio() sample_rate arg below.
        vad = StreamingVAD(VADConfig(
            mode=VADMode.ENERGY,
            sample_rate=16000,
            speech_pad_ms=100,
            silence_pad_ms=600,  # 600ms silence triggers end of utterance
        ))

        self.voice_sessions[session_id] = {
            "websocket": websocket,
            "voice_service": None,
            "agent": None,
            "conversation": None,
            "is_processing": False,
            "audio_buffer": b"",
            "vad": vad,
            "vad_enabled": True,  # Can be disabled per-session
        }
        
        logger.info(f"Voice WebSocket connected: {session_id}")
    
    def disconnect(self, session_id: str):
        """Clean up WebSocket connection and session."""
        if session_id in self.active_connections:
            del self.active_connections[session_id]

        if session_id in self.voice_sessions:
            session_data = self.voice_sessions[session_id]

            # Clean up voice service
            if session_data.get("voice_service"):
                asyncio.create_task(session_data["voice_service"].close())

            # Close DB session to prevent connection pool exhaustion
            db = session_data.get("db")
            if db:
                try:
                    db.close()
                except Exception:
                    pass

            del self.voice_sessions[session_id]

        logger.info(f"Voice WebSocket disconnected: {session_id}")
    
    async def send_message(self, session_id: str, message: Dict[str, Any]):
        """Send message to WebSocket client."""
        if session_id in self.active_connections:
            websocket = self.active_connections[session_id]
            try:
                await websocket.send_text(json.dumps(message))
            except Exception as e:
                logger.error(f"Error sending WebSocket message: {e}")
                try:
                    await websocket.close()
                except Exception:
                    pass
                self.disconnect(session_id)
    
    async def send_audio(self, session_id: str, audio_data: bytes):
        """Send audio data to WebSocket client."""
        if session_id in self.active_connections:
            websocket = self.active_connections[session_id]
            try:
                await websocket.send_bytes(audio_data)
            except Exception as e:
                logger.error(f"Error sending WebSocket audio: {e}")
    
    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get session data by ID."""
        return self.voice_sessions.get(session_id)


manager = VoiceWebSocketManager()


async def _play_voice_opening(
    session_id: str,
    *,
    db,
    conversation: Conversation,
    agent: Agent,
    voice_service: VoiceService,
):
    user = None
    if conversation.created_by_user_id:
        user = db.query(User).filter(User.id == conversation.created_by_user_id).first()

    opening_service = VoiceOpeningService(db)
    opening_result = await opening_service.maybe_open_conversation(
        conversation=conversation,
        agent=agent,
        user=user,
    )
    if not opening_result.get("executed") or not opening_result.get("text"):
        return opening_result

    opening_text = str(opening_result["text"]).strip()
    if not opening_text:
        return opening_result

    await manager.send_message(session_id, {
        "type": "status",
        "status": "agent_generating",
        "message": "Preparing greeting...",
        "voice_opening": True,
    })
    await manager.send_message(session_id, {
        "type": "agent_response",
        "text": opening_text,
        "voice_opening": True,
        "message_id": opening_result.get("message_id"),
    })
    await manager.send_message(session_id, {
        "type": "tts_start",
        "text": opening_text,
        "voice_opening": True,
    })
    async for audio_chunk in voice_service.generate_tts_stream(opening_text, agent_id=agent.id):
        if audio_chunk:
            await manager.send_audio(session_id, audio_chunk)
    await manager.send_message(session_id, {
        "type": "tts_end",
        "voice_opening": True,
    })

    # Discard anything the mic captured while the opening TTS was playing —
    # otherwise VAD could trip on echo and trigger an STT pass on the agent's
    # own voice before the user has said anything. Same rationale as in
    # handle_audio_data after the main TTS end.
    session_data = manager.get_session(session_id)
    if session_data:
        session_data["audio_buffer"] = b""
        vad = session_data.get("vad")
        if vad:
            vad.reset()

    return opening_result


@router.websocket("/voice/ws/{conversation_id}")
async def voice_websocket_endpoint(
    websocket: WebSocket,
    conversation_id: int,
):
    """
    Real-time voice chat WebSocket endpoint.
    
    Integrates with existing:
    - Agent system (UnifiedAgent)
    - Conversation management
    - Ecosystem configuration
    - User authentication (optional for public conversations)
    """
    # Extract auth token and ecosystem from query params (WS cannot send custom headers reliably)
    query_params = dict(websocket.query_params)
    token = query_params.get("token")
    ecosystem_param = query_params.get("ecosystem")
    public_mode = query_params.get("public") == "true"

    # Client IP for rate limiting and the anonymous access policy. Behind the
    # web nginx the socket peer is always the proxy, so prefer the proxy-set
    # X-Forwarded-For (first hop) — mirrors modules.api.public.utils.get_client_ip.
    client_ip = ws_client_ip(websocket)

    # Cookie-session support (browser-first auth):
    # When the frontend uses cookie auth, there is no access_token in localStorage to send as a query param.
    # WebSocket handshakes DO include cookies, so fall back to the HttpOnly auth cookie.
    if not token:
        try:
            cookie_name = getattr(cookie_transport, "cookie_name", "auth")
            token = websocket.cookies.get(cookie_name) if websocket.cookies else None
        except Exception:
            token = None
    
    if not ecosystem_param:
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Missing ecosystem in query parameters"
        }))
        await websocket.close(code=4400)
        return

    try:
        ecosystem_id = int(ecosystem_param)
    except ValueError:
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Invalid ecosystem ID"
        }))
        await websocket.close(code=4400)
        return

    # Authenticate user (optional for public conversations)
    user_id = None
    if token:
        try:
            payload = jwt.decode(token, SECRET, algorithms=["HS256"])
            user_id = int(payload.get("sub"))
        except Exception:
            # Token invalid but may still be allowed for public conversations
            if not public_mode:
                await websocket.accept()
                await websocket.send_text(json.dumps({
                    "type": "error",
                    "message": "Invalid token"
                }))
                await websocket.close(code=4401)
                return
    elif not public_mode:
        # No token and not public mode
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Missing authentication token"
        }))
        await websocket.close(code=4401)
        return

    # Generate session ID with cryptographic randomness to prevent collisions
    # and avoid leaking ecosystem/conversation/user info in the ID itself
    session_id = f"voice_{secrets.token_urlsafe(24)}"

    # Session guard state — assigned during init, torn down in the outer
    # finally so a session can never leak its concurrency slot or row.
    voice_guard: Optional[VoiceSessionGuard] = None
    metering_task: Optional[asyncio.Task] = None

    await manager.connect(websocket, session_id)
    
    try:
        # Initialize session components using existing systems
        session_data = manager.get_session(session_id)
        if not session_data:
            raise HTTPException(status_code=500, detail="Failed to initialize voice session")
        
        # Get conversation and agent using existing database system
        db = SessionLocal()
        try:
            # Validate user if authenticated
            user = None
            if user_id:
                user = db.query(User).filter(User.id == user_id, User.is_active == True).first()
                if not user:
                    raise HTTPException(status_code=401, detail="User not found or inactive")
                require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
            
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id,
                Conversation.ecosystem_id == ecosystem_id
            ).first()
            
            if not conversation:
                raise HTTPException(status_code=404, detail="Conversation not found")

            # For public mode (anonymous user), verify the agent allows public voice chat
            if public_mode and not user_id:
                agent_check = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
                if not agent_check:
                    raise HTTPException(status_code=404, detail="Agent not found")

                checker = AccessPolicyChecker(db)
                interaction_result = checker.can_interact(agent_check, None, 'chat', client_ip)
                if not interaction_result.allowed:
                    raise HTTPException(
                        status_code=403,
                        detail=interaction_result.reason or "Voice chat is not available for this agent."
                    )
            elif user and not user.is_superuser:
                if not can_user_continue_conversation(user, conversation):
                    raise HTTPException(
                        status_code=403,
                        detail="You cannot continue this conversation."
                    )

            agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
            if not agent:
                raise HTTPException(status_code=404, detail="Agent not found")

            # --- Rate Limiting for Voice Sessions ---
            # Voice sessions consume paid STT/TTS, so admission is gated before
            # any provider work. Two regimes:
            #
            # 1. voice_config.limits configured (cascading config) — the
            #    VoiceSessionGuard enforces the hourly window, per-IP
            #    concurrency, per-session duration cap, and ecosystem/platform
            #    daily minute budgets. Anonymous sessions REQUIRE this regime:
            #    the guard refuses them unless every cost cap is explicitly
            #    configured (fail-closed; no in-code default caps).
            #
            # 2. Unconfigured + authenticated — legacy behavior: per-agent
            #    chat_rate_limits hourly window (10/hour default preserved).
            anonymous_session = bool(public_mode and not user_id)
            voice_limits = resolve_voice_limits(db, ecosystem_id, anonymous=anonymous_session)

            if voice_limits.configured or anonymous_session:
                voice_guard = VoiceSessionGuard.admit(
                    db,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent.id,
                    conversation_id=conversation.id,
                    user_id=user_id,
                    client_ip=client_ip,
                    limits=voice_limits,
                    session_key=session_id,
                )
            else:
                # Legacy hourly window. This block previously called
                # check_rate_limit()/increment_rate_limit() with keyword
                # arguments neither function accepts (limit=/window= instead of
                # limit_config=/window_type=, no identifier_type): every call
                # raised TypeError, the blanket handler swallowed it, and the
                # limit silently never applied. The anonymous identifier was
                # also id(websocket) — unique per connection, so it could never
                # accumulate.
                try:
                    rate_limit_identifier, identifier_type = f"user_{user_id}", "user"

                    chat_rate_limits = agent.chat_rate_limits or {}
                    # Preserves the pre-existing default of 10 voice sessions/hour.
                    limit_config = {"per_hour": chat_rate_limits.get("per_hour", 10)}

                    within_limit, retry_after = check_rate_limit(
                        db,
                        rate_limit_identifier,
                        identifier_type,
                        "voice_session",
                        agent.id,
                        limit_config,
                        "hour",
                    )

                    if not within_limit:
                        logger.warning(
                            f"Voice session rate limit exceeded for {rate_limit_identifier} "
                            f"on agent {agent.id}"
                        )
                        raise HTTPException(
                            status_code=429,
                            detail="You've reached the voice chat limit. Please try again in about an hour."
                        )

                    increment_rate_limit(
                        db,
                        rate_limit_identifier,
                        identifier_type,
                        "voice_session",
                        agent.id,
                    )

                except HTTPException:
                    raise  # Re-raise rate limit exceeded
                except Exception as e:
                    # Authenticated sessions keep the historical fail-open behavior.
                    logger.warning(f"Rate limit check failed for voice session: {e}")
            
            # Initialize voice service using existing configuration
            voice_service = VoiceService(ecosystem_id)
            
            # Store in session (using Agent model directly, not UnifiedAgent)
            session_data.update({
                "voice_service": voice_service,
                "agent": agent,  # Use Agent model directly
                "conversation": conversation,
                "db": db
            })
            
            # Send initialization confirmation
            await manager.send_message(session_id, {
                "type": "initialized",
                "conversation_id": conversation_id,
                "agent_name": agent.name,
                "status": "ready"
            })

            # In-session enforcement: duration cap + daily minute budgets are
            # metered by the guard; on breach it tells the client why, then
            # closes the socket (which unwinds into the finally below).
            if voice_guard is not None:
                async def _close_for_limit(code: int, reason: str) -> None:
                    await manager.send_message(session_id, {
                        "type": "error",
                        "message": reason,
                        "code": code,
                    })
                    try:
                        await websocket.close(code=code)
                    except Exception:
                        pass

                metering_task = asyncio.create_task(
                    voice_guard.metering_loop(_close_for_limit)
                )

            try:
                opening_result = await _play_voice_opening(
                    session_id,
                    db=db,
                    conversation=conversation,
                    agent=agent,
                    voice_service=voice_service,
                )
                session_data["voice_opening"] = opening_result
            except Exception as e:
                logger.warning(
                    "Voice opening failed for websocket conversation %s: %s",
                    conversation_id,
                    e,
                )
            
        except VoiceLimitDenied as denied:
            # Admission refused (cap/budget/fail-closed policy). Close with the
            # guard's WS code so the client can distinguish "limit" from "error".
            logger.info(
                "[VOICE] Session admission denied (ecosystem=%s, code=%s): %s",
                ecosystem_id, denied.code, denied.reason,
            )
            await manager.send_message(session_id, {
                "type": "error",
                "message": denied.reason,
                "code": denied.code,
            })
            try:
                await websocket.close(code=denied.code)
            except Exception:
                pass
            return
        except Exception as e:
            logger.error(f"Failed to initialize voice session: {e}")
            await manager.send_message(session_id, {
                "type": "error",
                "message": f"Initialization failed: {str(e)}"
            })
            return
        
        # Main message processing loop
        _last_revalidated = time.monotonic()
        while True:
            try:
                # Receive message from client
                message = await websocket.receive()

                # Periodic revalidation: token expiry, user active, membership
                if user:
                    still_valid, _last_revalidated = websocket_revalidate(
                        db, websocket, user, ecosystem_id, _last_revalidated,
                    )
                    if not still_valid:
                        await manager.send_message(session_id, {
                            "type": "error",
                            "message": "Session expired",
                        })
                        break

                if message["type"] == "websocket.receive":
                    if "bytes" in message and message.get("bytes") is not None:
                        audio_bytes = message["bytes"]

                        # Audio size guard: reject oversized chunks
                        if len(audio_bytes) > MAX_AUDIO_CHUNK_BYTES:
                            logger.warning(
                                f"[VOICE] Rejecting oversized audio chunk: "
                                f"session={session_id}, size={len(audio_bytes)}"
                            )
                            continue

                        # Buffer streaming audio chunk
                        logger.debug(f"[VOICE] Received audio chunk: session={session_id}, size={len(audio_bytes)}")
                        await buffer_audio_chunk(session_id, audio_bytes)
                    elif "text" in message and message.get("text") is not None:
                        # Handle text commands
                        data = json.loads(message["text"])
                        logger.info(f"[VOICE] Received text command: session={session_id}, type={data.get('type')}")
                        # End of user utterance triggers processing of buffered audio
                        if data.get("type") == "end_utterance":
                            await handle_audio_data(session_id)
                        else:
                            await handle_text_command(session_id, data)

            except WebSocketDisconnect:
                logger.info(f"WebSocket disconnected for session {session_id}")
                break
            except Exception as e:
                # Avoid sending after disconnect; break instead
                if "disconnect" in str(e).lower() and "receive" in str(e).lower():
                    logger.info(f"Stopping WS loop after disconnect for session {session_id}")
                    break
                logger.error(f"Voice WebSocket error: {e}")
                try:
                    await manager.send_message(session_id, {
                        "type": "error",
                        "message": str(e)
                    })
                except Exception:
                    manager.disconnect(session_id)
                    break
    
    except Exception as e:
        logger.error(f"Voice WebSocket connection error: {e}")
    finally:
        if metering_task is not None:
            metering_task.cancel()
        if voice_guard is not None:
            voice_guard.release()
        manager.disconnect(session_id)


async def handle_audio_data(session_id: str):
    """Handle buffered audio data from client (end of utterance).

    The ``is_processing`` flag may already be ``True`` when called from the
    VAD path (which sets it atomically before spawning the task to prevent
    races).  In that case we proceed; we only bail when another call is
    genuinely in flight (no session or session disappeared).
    """
    try:
        session_data = manager.get_session(session_id)
        if not session_data:
            return

        # Ensure is_processing is set (idempotent — VAD path pre-sets it)
        session_data["is_processing"] = True
        
        # Get voice service
        voice_service = session_data.get("voice_service")
        if not voice_service:
            await manager.send_message(session_id, {
                "type": "error",
                "message": "Voice service not initialized"
            })
            return
        
        # Pop and clear the buffer
        audio_buffer: bytes = session_data.get("audio_buffer", b"")
        session_data["audio_buffer"] = b""
        if not audio_buffer:
            session_data["is_processing"] = False
            return

        try:
            logger.info("[VOICE] end_utterance: buffered_bytes=%d", len(audio_buffer))

            # Emit STT start event
            await manager.send_message(session_id, {
                "type": "status",
                "status": "stt_start",
                "message": "Transcribing speech..."
            })

            # Transcribe buffered audio; frontend AudioCaptureService uses 16 kHz
            transcription_result = await voice_service.transcribe_audio(audio_buffer, sample_rate=16000)

            if not transcription_result.get("success"):
                await manager.send_message(session_id, {
                    "type": "error",
                    "message": transcription_result.get("error_message", "Transcription failed")
                })
                return

            transcript = transcription_result.get("transcript", "")
            logger.info("[VOICE] transcript.len=%d confidence=%.3f", len(transcript or ""), transcription_result.get("confidence", 0.0))

            # Emit STT complete event
            await manager.send_message(session_id, {
                "type": "status",
                "status": "stt_complete",
                "message": "Speech transcribed"
            })

            if not transcript.strip():
                # Empty transcript, just send acknowledgment
                await manager.send_message(session_id, {
                    "type": "transcript",
                    "text": "",
                    "confidence": transcription_result.get("confidence", 0.0)
                })
                return

            # Send transcript to client
            await manager.send_message(session_id, {
                "type": "transcript",
                "text": transcript,
                "confidence": transcription_result.get("confidence", 0.0),
                "language": transcription_result.get("language", "en")
            })
            
            # Process with agent using existing agent system
            agent = session_data.get("agent")
            conversation = session_data.get("conversation")

            if agent and conversation:
                # Emit agent thinking status
                await manager.send_message(session_id, {
                    "type": "status",
                    "status": "agent_thinking",
                    "message": "Agent is thinking..."
                })

                # Use sentence-streaming response generation for faster time-to-first-audio
                # This starts TTS as soon as a complete sentence is available,
                # rather than waiting for the entire response
                agent_response_msg = await generate_agent_response_streaming(
                    agent=agent,
                    conversation=conversation,
                    user_input=transcript,
                    db=session_data.get("db"),
                    voice_service=voice_service,
                    session_id=session_id,
                    status_callback=lambda status, msg, **kwargs: manager.send_message(
                        session_id, {"type": "status", "status": status, "message": msg, **kwargs}
                    )
                )

                if agent_response_msg:
                    # Extract text content for the agent_response message
                    agent_response_text = agent_response_msg.content

                    # Build response payload
                    response_payload = {
                        "type": "agent_response",
                        "text": agent_response_text
                    }

                    # Include tool usage details if present (for frontend icon display)
                    if hasattr(agent_response_msg, 'tool_usage_details') and agent_response_msg.tool_usage_details:
                        response_payload["tool_usage_details"] = agent_response_msg.tool_usage_details
                        response_payload["has_tool_usage"] = True
                        logger.info(f"[VOICE] Sending tool usage metadata: {len(agent_response_msg.tool_usage_details)} tools")

                    # Include other metadata
                    if hasattr(agent_response_msg, 'reasoning') and agent_response_msg.reasoning:
                        response_payload["hasReasoning"] = True

                    # Send the complete agent response (TTS already streamed in generate_agent_response_streaming)
                    await manager.send_message(session_id, response_payload)

                    # Signal TTS end
                    await manager.send_message(session_id, {
                        "type": "tts_end"
                    })

                    # Drop any audio the mic captured while TTS was streaming back. Without
                    # this, the agent's own voice bleeds into the mic → lands in audio_buffer
                    # → VAD fires on it → STT transcribes the echo → agent "responds" to itself.
                    # Browser echo cancellation mostly handles this at OS level, but it's not
                    # guaranteed (Bluetooth, poor mics, headphone speakers) — so we fail closed.
                    session_data["audio_buffer"] = b""
                    vad = session_data.get("vad")
                    if vad:
                        vad.reset()
            
        except Exception as e:
            logger.error(f"Error processing audio: {e}")
            await manager.send_message(session_id, {
                "type": "error",
                "message": f"Audio processing failed: {str(e)}"
            })
        
        finally:
            session_data["is_processing"] = False
            
    except Exception as e:
        logger.error(f"Error handling audio data: {e}")


async def buffer_audio_chunk(session_id: str, audio_chunk: bytes):
    """
    Append incoming audio chunk to the session buffer.

    Also processes audio through VAD for automatic end-of-utterance detection.
    When VAD detects sustained silence, automatically triggers processing.
    """
    try:
        session_data = manager.get_session(session_id)
        if not session_data:
            logger.warning(f"[VOICE] buffer_audio_chunk: no session_data for {session_id}")
            return

        current: bytes = session_data.get("audio_buffer", b"")
        # Append chunk
        new_total = current + (audio_chunk or b"")

        # Audio buffer overflow guard: prevent memory exhaustion
        if len(new_total) > MAX_AUDIO_BUFFER_BYTES:
            logger.warning(
                f"[VOICE] Audio buffer overflow: session={session_id}, "
                f"size={len(new_total)}, dropping oldest data"
            )
            # Keep only the most recent half of the buffer
            new_total = new_total[len(new_total) // 2:]

        session_data["audio_buffer"] = new_total

        # Process through VAD if enabled
        vad = session_data.get("vad")
        if vad and session_data.get("vad_enabled", True) and not session_data.get("is_processing", False):
            # Process chunk through VAD
            vad.process_chunk(audio_chunk)
            vad_state = vad.get_state()

            # Auto-trigger end of utterance on sustained silence.
            # Only if we have meaningful audio buffered and speech was detected.
            # 8000 bytes = 4000 S16 samples at 16kHz = 0.25s (minimum utterance length)
            if (vad_state.silence_duration_ms > 600 and
                len(new_total) > 8000 and
                not vad_state.is_speaking):

                # Atomically check-and-set is_processing to prevent VAD race
                if session_data.get("is_processing"):
                    return
                session_data["is_processing"] = True

                logger.info(f"[VOICE] VAD detected end of utterance: silence={vad_state.silence_duration_ms}ms, buffer={len(new_total)} bytes")
                # Reset VAD for next utterance
                vad.reset()
                # Trigger processing (is_processing already set)
                asyncio.create_task(handle_audio_data(session_id))
                return

        # Log every 10th chunk to avoid spam
        if len(new_total) % (4096 * 10) < 4096:
            logger.info(f"[VOICE] Buffered audio: session={session_id}, total_bytes={len(new_total)}, chunk_size={len(audio_chunk or b'')}")
    except Exception as e:
        logger.error(f"Error buffering audio chunk: {e}")


async def handle_text_command(session_id: str, data: Dict[str, Any]):
    """Handle text commands from client."""
    try:
        command_type = data.get("type")
        
        if command_type == "ping":
            await manager.send_message(session_id, {
                "type": "pong",
                "timestamp": data.get("timestamp")
            })
        
        elif command_type == "get_settings":
            session_data = manager.get_session(session_id)
            if session_data and session_data.get("voice_service"):
                voice_service = session_data["voice_service"]
                settings = await voice_service.get_voice_settings()
                await manager.send_message(session_id, {
                    "type": "settings",
                    "settings": settings
                })
        
        elif command_type == "update_voice":
            voice_id = data.get("voice_id")
            if voice_id:
                # Update voice settings (could be implemented)
                await manager.send_message(session_id, {
                    "type": "voice_updated",
                    "voice_id": voice_id
                })
    
    except Exception as e:
        logger.error(f"Error handling text command: {e}")
        await manager.send_message(session_id, {
            "type": "error",
            "message": f"Command failed: {str(e)}"
        })


import re

# Sentence boundary pattern for streaming TTS
SENTENCE_END_PATTERN = re.compile(r'[.!?]\s*$|[.!?]["\')\]]*\s*$')


async def generate_agent_response_streaming(
    agent: Agent,
    conversation: Conversation,
    user_input: str,
    db,
    voice_service,
    session_id: str,
    status_callback=None
) -> Optional[Message]:
    """
    Generate agent response with sentence-based TTS streaming.

    This optimized version starts TTS as soon as a complete sentence is available,
    rather than waiting for the entire response. This significantly reduces
    time-to-first-audio for long responses.

    Flow:
    1. Stream LLM response chunks
    2. Buffer until complete sentence detected
    3. Start TTS for that sentence immediately
    4. Continue streaming more sentences in parallel

    Args:
        voice_service: VoiceService instance for TTS
        session_id: WebSocket session ID for sending audio
        status_callback: Optional async callback for status updates
    """
    try:
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.models import Message, User

        logger.info("[VOICE] Starting sentence-streaming response generation")

        executor = ConversationGraphExecutor(db)

        user = None
        if conversation.created_by_user_id:
            user = db.query(User).filter(User.id == conversation.created_by_user_id).first()

        response_content = ""
        tool_usage_details = []
        has_reasoning = False
        started_generating = False
        tts_started = False
        sentence_buffer = ""
        sentences_spoken = 0
        agent_id = agent.id if agent else None

        # Queue for ordered TTS playback - ensures sentences play in correct order
        # even when TTS generation completes out of order
        tts_queue: asyncio.Queue[tuple[int, list[bytes]]] = asyncio.Queue()
        tts_tasks: list[asyncio.Task] = []
        next_sentence_to_play = 1

        async def generate_tts_for_sentence(text: str, sentence_num: int):
            """Generate TTS audio for a sentence and queue it for playback."""
            if not text.strip():
                return

            try:
                audio_chunks = []
                async for audio_chunk in voice_service.generate_tts_stream(text, agent_id=agent_id):
                    if audio_chunk:
                        audio_chunks.append(audio_chunk)

                # Queue the completed audio with its sentence number for ordered playback
                await tts_queue.put((sentence_num, audio_chunks))
                logger.debug(f"[VOICE] Sentence {sentence_num} TTS complete: {len(audio_chunks)} chunks")
            except Exception as e:
                logger.error(f"[VOICE] TTS error for sentence {sentence_num}: {e}")
                # Put empty result so playback doesn't get stuck waiting
                await tts_queue.put((sentence_num, []))

        async def play_audio_in_order():
            """Play queued audio chunks in sentence order."""
            nonlocal tts_started, next_sentence_to_play

            pending: dict[int, list[bytes]] = {}

            while True:
                try:
                    # Wait for next TTS result with timeout
                    sentence_num, audio_chunks = await asyncio.wait_for(
                        tts_queue.get(), timeout=60.0
                    )

                    if sentence_num == -1:  # Sentinel to stop
                        break

                    pending[sentence_num] = audio_chunks

                    # Play all consecutive sentences that are ready
                    while next_sentence_to_play in pending:
                        chunks = pending.pop(next_sentence_to_play)

                        for chunk in chunks:
                            if not tts_started:
                                await manager.send_message(session_id, {
                                    "type": "tts_start",
                                    "text": ""
                                })
                                tts_started = True
                                logger.info(f"[VOICE] TTS playback started at sentence {next_sentence_to_play}")

                            await manager.send_audio(session_id, chunk)

                        next_sentence_to_play += 1

                except asyncio.TimeoutError:
                    logger.warning("[VOICE] TTS playback timeout waiting for next sentence")
                    break
                except Exception as e:
                    logger.error(f"[VOICE] TTS playback error: {e}")
                    break

        # Start the playback task
        playback_task = asyncio.create_task(play_audio_in_order())

        async for chunk in executor.execute_turn(
            conversation=conversation,
            user_message=user_input,
            user=user,
            metadata={"content_type": "voice", "modality": "voice"}
        ):
            chunk_type = chunk.get("type")

            if chunk_type in ("content", "message"):
                content = chunk.get("content", "")
                if content:
                    if not started_generating:
                        started_generating = True
                        if status_callback:
                            try:
                                await status_callback("agent_generating", "Agent is responding...")
                            except Exception:
                                pass

                    response_content += content
                    sentence_buffer += content

                    # Check for complete sentences
                    # Split on sentence boundaries while preserving the delimiter
                    while True:
                        match = SENTENCE_END_PATTERN.search(sentence_buffer)
                        if match:
                            # Found a complete sentence
                            end_pos = match.end()
                            complete_sentence = sentence_buffer[:end_pos].strip()
                            sentence_buffer = sentence_buffer[end_pos:].lstrip()

                            if complete_sentence:
                                sentences_spoken += 1
                                # Fire-and-forget TTS generation - doesn't block LLM streaming
                                # Audio will be queued and played in order by playback_task
                                task = asyncio.create_task(
                                    generate_tts_for_sentence(complete_sentence, sentences_spoken)
                                )
                                tts_tasks.append(task)
                                logger.debug(f"[VOICE] Started TTS task for sentence {sentences_spoken}")
                        else:
                            break

            elif chunk_type == "tool_call":
                tool_info = {
                    "tool_name": chunk.get("tool_name"),
                    "tool_args": chunk.get("tool_args", {}),
                    "status": "called"
                }
                tool_usage_details.append(tool_info)
                if status_callback:
                    try:
                        await status_callback(
                            "tool_call",
                            f"Using tool: {chunk.get('tool_name')}",
                            tool_name=chunk.get("tool_name"),
                            tool_args=chunk.get("tool_args", {})
                        )
                    except Exception:
                        pass

            elif chunk_type == "tool_result":
                for tool in tool_usage_details:
                    if tool.get("tool_name") == chunk.get("tool_name"):
                        tool["status"] = "completed"
                        tool["result"] = chunk.get("result")
                if status_callback:
                    try:
                        await status_callback(
                            "tool_result",
                            f"Tool completed: {chunk.get('tool_name')}",
                            tool_name=chunk.get("tool_name")
                        )
                    except Exception:
                        pass

            elif chunk_type == "reasoning":
                has_reasoning = True

            elif chunk_type == "streaming_complete":
                logger.info("[VOICE] LLM streaming complete")

        # Queue any remaining text in the buffer
        if sentence_buffer.strip():
            sentences_spoken += 1
            task = asyncio.create_task(
                generate_tts_for_sentence(sentence_buffer.strip(), sentences_spoken)
            )
            tts_tasks.append(task)

        # Wait for all TTS generation tasks to complete
        if tts_tasks:
            await asyncio.gather(*tts_tasks, return_exceptions=True)

        # Send sentinel to stop playback task
        await tts_queue.put((-1, []))

        # Wait for playback to finish
        try:
            await asyncio.wait_for(playback_task, timeout=120.0)
        except asyncio.TimeoutError:
            logger.warning("[VOICE] Playback task timed out")
            playback_task.cancel()

        # If no TTS was started at all (empty response), send a minimal notification
        if not tts_started and response_content:
            await manager.send_message(session_id, {
                "type": "tts_start",
                "text": response_content
            })
            # Try to speak the entire content
            try:
                async for audio_chunk in voice_service.generate_tts_stream(response_content, agent_id=agent_id):
                    if audio_chunk:
                        await manager.send_audio(session_id, audio_chunk)
            except Exception as e:
                logger.error(f"[VOICE] Final TTS fallback error: {e}")

        logger.info(f"[VOICE] Sentence streaming complete: {sentences_spoken} sentences, {len(response_content)} chars total")

        # Get the saved message
        agent_message = db.query(Message).filter(
            Message.conversation_id == conversation.id,
            Message.role == "assistant"
        ).order_by(Message.created_at.desc()).first()

        if agent_message:
            agent_message.tool_usage_details = tool_usage_details if tool_usage_details else None
            agent_message.reasoning = has_reasoning
        else:
            logger.warning("[VOICE] Could not fetch saved message, creating temporary response")
            agent_message = Message(
                conversation_id=conversation.id,
                sender="agent",
                sender_type="agent",
                sender_id=agent.id,
                content=response_content,
                content_type="text",
                role="assistant"
            )
            agent_message.tool_usage_details = tool_usage_details if tool_usage_details else None
            agent_message.reasoning = has_reasoning

        return agent_message

    except Exception as e:
        logger.error(f"Error in streaming agent response: {e}", exc_info=True)
        return None


async def generate_agent_response(agent: Agent, conversation: Conversation,
                                user_input: str, db, status_callback=None) -> Optional[Message]:
    """
    Generate agent response using the same LangGraph executor as text chat.

    NOTE: This is the non-streaming version that waits for complete response
    before TTS. For better latency, use generate_agent_response_streaming() instead.

    CRITICAL: Uses ConversationGraphExecutor to ensure voice chat has the SAME
    tools (including MCP tools) as text chat. This replaces the legacy
    _generate_agent_response() path which used UnifiedAgentFactory.

    Args:
        status_callback: Optional async callback for streaming status updates
                        signature: (status: str, message: str, **kwargs) -> None

    Returns:
        Message object with content and metadata (tool_usage_details, etc.)
    """
    try:
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.models import Message, User

        logger.info(f"[VOICE] Generating agent response via ConversationGraphExecutor (same path as text chat)")

        # Create graph executor (same as text chat endpoint)
        executor = ConversationGraphExecutor(db)

        # Get user from conversation if available
        user = None
        if conversation.created_by_user_id:
            user = db.query(User).filter(User.id == conversation.created_by_user_id).first()

        # Execute turn using the unified graph executor
        # This ensures MCP tools are loaded via GraphFactory._get_agent_tools()
        response_content = ""
        tool_usage_details = []
        has_reasoning = False
        started_generating = False

        async for chunk in executor.execute_turn(
            conversation=conversation,
            user_message=user_input,
            user=user,
            metadata={"content_type": "voice", "modality": "voice"}  # Voice modality for prompt augmentation
        ):
            chunk_type = chunk.get("type")

            if chunk_type in ("content", "message"):
                # Accumulate response content (executor emits "message" type)
                content = chunk.get("content", "")
                if content and not started_generating:
                    # First content chunk - emit generating status
                    started_generating = True
                    if status_callback:
                        try:
                            await status_callback("agent_generating", "Agent is responding...")
                        except Exception:
                            pass
                response_content += content
            elif chunk_type == "tool_call":
                # Track tool calls for UI display
                tool_info = {
                    "tool_name": chunk.get("tool_name"),
                    "tool_args": chunk.get("tool_args", {}),
                    "status": "called"
                }
                tool_usage_details.append(tool_info)
                # Emit tool call status
                if status_callback:
                    try:
                        await status_callback(
                            "tool_call",
                            f"Using tool: {chunk.get('tool_name')}",
                            tool_name=chunk.get("tool_name"),
                            tool_args=chunk.get("tool_args", {})
                        )
                    except Exception:
                        pass
            elif chunk_type == "tool_result":
                # Update tool status
                for tool in tool_usage_details:
                    if tool.get("tool_name") == chunk.get("tool_name"):
                        tool["status"] = "completed"
                        tool["result"] = chunk.get("result")
                # Emit tool result status
                if status_callback:
                    try:
                        await status_callback(
                            "tool_result",
                            f"Tool completed: {chunk.get('tool_name')}",
                            tool_name=chunk.get("tool_name")
                        )
                    except Exception:
                        pass
            elif chunk_type == "reasoning":
                has_reasoning = True
            elif chunk_type == "streaming_complete":
                # Final message saved to DB
                logger.info(f"[VOICE] Streaming complete, message saved")

        # Get the saved agent message from the database
        # The executor saves messages, so we fetch the most recent one
        agent_message = db.query(Message).filter(
            Message.conversation_id == conversation.id,
            Message.role == "assistant"
        ).order_by(Message.created_at.desc()).first()

        if agent_message:
            # Attach tool usage metadata for voice chat UI
            agent_message.tool_usage_details = tool_usage_details if tool_usage_details else None
            agent_message.reasoning = has_reasoning
            logger.info(f"[VOICE] Response generated: {len(response_content)} chars, {len(tool_usage_details)} tool calls")
        else:
            # Fallback: create a temporary message object if DB query failed
            logger.warning("[VOICE] Could not fetch saved message, creating temporary response")
            agent_message = Message(
                conversation_id=conversation.id,
                sender="agent",
                sender_type="agent",
                sender_id=agent.id,
                content=response_content,
                content_type="text",
                role="assistant"
            )
            agent_message.tool_usage_details = tool_usage_details if tool_usage_details else None
            agent_message.reasoning = has_reasoning

        return agent_message

    except Exception as e:
        logger.error(f"Error generating agent response: {e}", exc_info=True)
        return None
