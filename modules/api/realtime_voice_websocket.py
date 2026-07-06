"""
Unified WebSocket endpoint for Realtime Voice Chat.

Routes to the configured realtime voice provider (OpenAI Realtime, ElevenLabs ConvAI, etc.)
based on agent/ecosystem settings.

This is the single entry point for the realtime voice modality, replacing
vendor-specific endpoints.
"""

import json
import logging
import asyncio
import base64
import secrets
import time
from typing import Dict, Any, Optional
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.routing import APIRouter

from modules.models import Conversation, Agent, User
from modules.database import SessionLocal
from modules.services.credential_service import UnifiedCredentialService
from modules.providers.realtime.base import (
    RealtimeVoiceProvider,
    RealtimeSession,
    RealtimeSessionConfig,
    RealtimeEvent,
)
from modules.api.auth import SECRET, cookie_transport
from modules.api.websocket_auth import websocket_revalidate
from modules.mcp.tool_execution import get_mcp_tool_factory, MCPToolWrapper
from modules.models import MCPDiscoveredTool
from modules.voice.voice_limits import (
    VoiceLimitDenied,
    VoiceSessionGuard,
    resolve_voice_limits,
    ws_client_ip,
)
import jwt

# Audio safety limits
MAX_REALTIME_AUDIO_CHUNK_BYTES = 1024 * 1024  # 1 MB per chunk

logger = logging.getLogger(__name__)

router = APIRouter()


def get_realtime_provider(
    provider_name: str,
    credentials: Dict[str, Any],
    settings: Dict[str, Any],
) -> RealtimeVoiceProvider:
    """
    Get the appropriate realtime provider instance.

    Args:
        provider_name: Provider identifier (e.g., 'openai_realtime', 'elevenlabs_convai')
        credentials: API credentials from UnifiedCredentialService
        settings: Voice mode settings from agent/ecosystem config

    Returns:
        Configured RealtimeVoiceProvider instance
    """
    if provider_name == "openai_realtime":
        from modules.providers.realtime.openai import OpenAIRealtimeProvider
        return OpenAIRealtimeProvider(
            api_key=credentials.get("api_key", ""),
        )
    elif provider_name == "elevenlabs_convai":
        from modules.providers.realtime.elevenlabs import ElevenLabsConvAIProvider

        # Get LLM credentials for ElevenLabs ConvAI (it needs an external LLM)
        # No hardcoded model fallback — the seed YAML's
        # ``voice_mode.realtime.elevenlabs_convai.llm_model`` must be set,
        # otherwise the provider raises at __init__.
        llm_provider = settings.get("llm_provider")
        llm_model = settings.get("llm_model")
        llm_api_key = credentials.get("llm_api_key")

        return ElevenLabsConvAIProvider(
            api_key=credentials.get("api_key", ""),
            llm_api_key=llm_api_key,
            llm_provider=llm_provider,
            llm_model=llm_model,
        )
    else:
        raise ValueError(f"Unknown realtime provider: {provider_name}")


def get_mcp_tools_for_agent(agent: Agent, db) -> list:
    """Get MCP tool definitions for an agent."""
    if not agent.tools:
        return []

    from modules.models import MCPDiscoveredTool
    tools_query = db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.tool_name.in_(agent.tools),
        MCPDiscoveredTool.enabled == True
    ).all()

    return [
        {
            "type": "function",
            "name": t.tool_name,
            "description": t.description or "",
            "parameters": t.input_schema or {},
        }
        for t in tools_query
    ]


def resolve_realtime_settings(agent: Agent, ecosystem_settings: Dict[str, Any]) -> Dict[str, Any]:
    """
    Resolve realtime voice settings with cascading priority: Agent > Ecosystem.

    Returns provider name and configuration.
    """
    # Default settings — provider AND model are absent (seeded YAML
    # must supply them, no Python fallback). voice_id, temperature,
    # enable_tools have safe non-model defaults.
    settings: Dict[str, Any] = {
        "voice_id": "marin",
        "temperature": 0.8,
        "enable_tools": True,
    }

    # Apply ecosystem settings
    eco_voice_mode = ecosystem_settings.get("voice_mode", {})
    eco_realtime = eco_voice_mode.get("realtime", {})
    if eco_realtime:
        if eco_voice_mode.get("realtime_provider"):
            settings["provider"] = eco_voice_mode["realtime_provider"]
        if eco_realtime.get("voice"):
            settings["voice_id"] = eco_realtime["voice"]
        if eco_realtime.get("model"):
            settings["model"] = eco_realtime["model"]
        if "temperature" in eco_realtime:
            settings["temperature"] = eco_realtime["temperature"]
        if "enable_tools" in eco_realtime:
            settings["enable_tools"] = eco_realtime["enable_tools"]

    # Apply agent settings (highest priority)
    if agent.settings and isinstance(agent.settings, dict):
        agent_voice_mode = agent.settings.get("voice_mode", {})
        agent_realtime = agent_voice_mode.get("realtime", {})
        if agent_realtime:
            if agent_voice_mode.get("realtime_provider"):
                settings["provider"] = agent_voice_mode["realtime_provider"]
            if agent_realtime.get("voice"):
                settings["voice_id"] = agent_realtime["voice"]
            if agent_realtime.get("model"):
                settings["model"] = agent_realtime["model"]
            if "temperature" in agent_realtime:
                settings["temperature"] = agent_realtime["temperature"]
            if "enable_tools" in agent_realtime:
                settings["enable_tools"] = agent_realtime["enable_tools"]

        # Also check for ElevenLabs ConvAI specific settings. Model fields
        # have NO Python fallback — must come from seed YAML.
        agent_convai = agent_voice_mode.get("elevenlabs_convai", {})
        if agent_convai:
            if agent_convai.get("llm_provider"):
                settings["llm_provider"] = agent_convai["llm_provider"]
            if agent_convai.get("llm_model"):
                settings["llm_model"] = agent_convai["llm_model"]
            if agent_convai.get("voice_id"):
                settings["voice_id"] = agent_convai["voice_id"]
            if agent_convai.get("model_id"):
                settings["tts_model"] = agent_convai["model_id"]

    return settings


class RealtimeSessionManager:
    """Manages realtime voice sessions across providers."""

    def __init__(self):
        self.sessions: Dict[str, Dict[str, Any]] = {}

    async def create_session(
        self,
        session_id: str,
        websocket: WebSocket,
        provider: RealtimeVoiceProvider,
        agent: Agent,
        conversation: Conversation,
        settings: Dict[str, Any],
        db,
    ) -> RealtimeSession:
        """Create a new realtime voice session."""

        # Get MCP tools
        mcp_tools = get_mcp_tools_for_agent(agent, db)

        # Build session config
        config = RealtimeSessionConfig(
            voice_id=settings.get("voice_id", "default"),
            language=settings.get("language", "en"),
            instructions=agent.system_prompt or "",
            tools=mcp_tools if settings.get("enable_tools", True) else [],
            temperature=settings.get("temperature", 0.8),
            enable_tools=settings.get("enable_tools", True),
            extra={
                "model": settings.get("model"),
                "tts_model": settings.get("tts_model"),
                "transcription_model": settings.get("transcription_model", "whisper-1"),
            }
        )

        # Event handler that forwards to WebSocket and handles tool calls
        async def on_event(event: RealtimeEvent):
            await self._handle_event(
                session_id, event, websocket, agent, conversation, db
            )

        # Create session with provider
        session = await provider.create_session(config, on_event)

        # Store session info. Transcript-accumulator buckets are kept on
        # the session so we persist a single Message per user/assistant
        # turn (on speech_ended / response_done) instead of one per
        # delta chunk. Without these, realtime voice was the only
        # platform modality with no chat history at all (audit Tier 3).
        self.sessions[session_id] = {
            "session": session,
            "websocket": websocket,
            "provider": provider,
            "agent": agent,
            "conversation": conversation,
            "db": db,
            # Per-turn transcript buffers. Reset on each speech_started /
            # response start; flushed on speech_ended / response_done.
            "user_transcript_parts": [],
            "agent_transcript_parts": [],
        }

        return session

    async def _handle_event(
        self,
        session_id: str,
        event: RealtimeEvent,
        websocket: WebSocket,
        agent: Agent,
        conversation: Conversation,
        db,
    ):
        """Handle normalized events from the realtime provider."""
        try:
            if event.type == "response_audio":
                # Forward audio to client
                audio_data = event.data.get("audio")
                if audio_data:
                    if event.data.get("format") == "binary":
                        # Binary audio (ElevenLabs)
                        await websocket.send_bytes(audio_data)
                    else:
                        # Base64 audio (OpenAI)
                        audio_bytes = base64.b64decode(audio_data)
                        await websocket.send_bytes(audio_bytes)

            elif event.type == "tool_call":
                # Execute tool via MCP
                await self._execute_tool_call(
                    session_id, event, agent, conversation, db
                )

            elif event.type in ("transcript", "response_text", "session_created",
                               "speech_started", "speech_ended", "response_done",
                               "interrupted", "error"):
                # Persist transcript chunks into the conversation history.
                # Realtime voice was the only modality with no Message
                # rows at all — chat history disappeared the moment the
                # session closed.
                #
                # The accumulator buckets live on session_info; we
                # append on transcript chunks and flush a Message row
                # when the speaker's turn ends.
                session_info = self.sessions.get(session_id)
                if session_info is not None:
                    self._accumulate_transcript_event(
                        session_info=session_info,
                        event=event,
                        agent=agent,
                        conversation=conversation,
                        db=db,
                    )

                # Forward as JSON to client (live UI still gets every chunk)
                await websocket.send_text(json.dumps({
                    "type": event.type,
                    "data": event.data,
                }))

        except Exception as e:
            logger.error(f"[REALTIME] Event handling error: {e}")

    def _accumulate_transcript_event(
        self,
        *,
        session_info: dict,
        event: RealtimeEvent,
        agent: Agent,
        conversation: Conversation,
        db,
    ) -> None:
        """Buffer per-turn transcripts and flush a Message on turn end.

        Realtime voice events look like:
          - ``transcript``     — user-side STT chunk; data carries the
            partial text. We accumulate; we do NOT write a Message per
            chunk.
          - ``response_text``  — assistant-side text chunk (corresponds
            to spoken audio). Same accumulation pattern.
          - ``speech_ended``   — user finished speaking; flush the
            accumulated user transcript as a single Message row built
            via ``MessageBuilder.from_user`` (no User row is associated
            for guest voice; guests fall through to the External
            builder with kind="messaging").
          - ``response_done``  — assistant turn finished; flush the
            accumulated assistant transcript as a single Message row
            via ``MessageBuilder.from_agent``.
          - ``interrupted`` / ``error`` — flush whatever buffered text
            we have (don't lose what the user said before being cut off).
        """
        from modules.conversations.message_builder import MessageBuilder

        data = event.data if isinstance(event.data, dict) else {}
        text = data.get("text") or data.get("transcript") or ""
        text = str(text or "").strip()

        if event.type == "transcript" and text:
            session_info["user_transcript_parts"].append(text)
            return
        if event.type == "response_text" and text:
            session_info["agent_transcript_parts"].append(text)
            return

        # Flush triggers
        if event.type in ("speech_ended", "interrupted", "error"):
            parts = session_info.get("user_transcript_parts") or []
            if parts:
                joined = " ".join(parts).strip()
                session_info["user_transcript_parts"] = []
                if joined:
                    try:
                        # Realtime voice typically arrives without a
                        # User row (guest browser session). Persist
                        # through the External builder with channel
                        # "voice" so the row is correctly attributed
                        # as not coming from an authenticated user.
                        msg = MessageBuilder.from_external(
                            channel="voice",
                            content=joined,
                            conversation=conversation,
                            kind="messaging",
                            content_type="voice",
                            message_metadata={
                                "modality": "voice",
                                "voice_event": "speech_ended" if event.type == "speech_ended" else event.type,
                            },
                        )
                        db.add(msg)
                        db.commit()
                        logger.info(
                            "[REALTIME] Persisted user voice turn "
                            "(conv=%s, chars=%d)",
                            conversation.id,
                            len(joined),
                        )
                    except Exception as flush_err:
                        logger.warning(
                            "[REALTIME] Could not persist user voice transcript: %s",
                            flush_err,
                        )
                        db.rollback()

        if event.type in ("response_done", "interrupted", "error"):
            parts = session_info.get("agent_transcript_parts") or []
            if parts:
                joined = " ".join(parts).strip()
                session_info["agent_transcript_parts"] = []
                if joined:
                    try:
                        msg = MessageBuilder.from_agent(
                            agent,
                            joined,
                            conversation=conversation,
                            content_type="voice",
                            message_metadata={
                                "modality": "voice",
                                "voice_event": "response_done" if event.type == "response_done" else event.type,
                            },
                        )
                        db.add(msg)
                        db.commit()
                        logger.info(
                            "[REALTIME] Persisted agent voice turn "
                            "(conv=%s, chars=%d)",
                            conversation.id,
                            len(joined),
                        )
                    except Exception as flush_err:
                        logger.warning(
                            "[REALTIME] Could not persist agent voice transcript: %s",
                            flush_err,
                        )
                        db.rollback()

    async def _execute_tool_call(
        self,
        session_id: str,
        event: RealtimeEvent,
        agent: Agent,
        conversation: Conversation,
        db,
    ):
        """Execute a tool call and send result back to provider."""
        session_info = self.sessions.get(session_id)
        if not session_info:
            return

        session: RealtimeSession = session_info["session"]
        websocket: WebSocket = session_info["websocket"]

        tool_call_id = event.data.get("tool_call_id")
        name = event.data.get("name")
        arguments = event.data.get("arguments", "{}")

        logger.info(f"[REALTIME] Tool call: {name}")

        try:
            # Parse arguments
            args = json.loads(arguments) if isinstance(arguments, str) else arguments

            # Find the tool in the database
            # Tool name might be namespaced (e.g., "admin_5_get_system_stats") or base name
            tool_record = db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.tool_name == name,
                MCPDiscoveredTool.enabled == True
            ).first()

            if not tool_record:
                # Try to find by base name pattern (strip namespace prefix)
                base_name = name.split("_")[-1] if "_" in name else name
                tool_record = db.query(MCPDiscoveredTool).filter(
                    MCPDiscoveredTool.tool_name.like(f"%{base_name}"),
                    MCPDiscoveredTool.enabled == True
                ).first()

            if not tool_record:
                raise ValueError(f"Tool not found: {name}")

            # Create and execute the tool
            factory = get_mcp_tool_factory()
            tool = factory.create_tool_from_mcp(
                server_id=tool_record.server_id,
                tool_name=tool_record.tool_name,
                description=tool_record.description or "",
                input_schema=tool_record.input_schema or {},
                agent_id=agent.id,
                ecosystem_id=agent.ecosystem_id,
                conversation_id=conversation.id,
            )

            # Execute the tool
            result = await tool._arun(**args)

            # Send result back to provider
            await session.send_tool_result(tool_call_id, result)

            # Notify client
            await websocket.send_text(json.dumps({
                "type": "tool_executed",
                "data": {"name": name, "success": True},
            }))

        except Exception as e:
            logger.error(f"[REALTIME] Tool call error: {e}")
            await session.send_tool_result(tool_call_id, {"error": str(e)})

    async def close_session(self, session_id: str):
        """Close and cleanup a session."""
        if session_id in self.sessions:
            session_info = self.sessions[session_id]
            session: RealtimeSession = session_info["session"]
            await session.disconnect()
            del self.sessions[session_id]
            logger.info(f"[REALTIME] Session closed: {session_id}")

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        return self.sessions.get(session_id)


manager = RealtimeSessionManager()


@router.websocket("/voice/realtime/{conversation_id}")
async def realtime_voice_websocket(
    websocket: WebSocket,
    conversation_id: int,
):
    """
    Unified WebSocket endpoint for realtime voice chat.

    Routes to the configured realtime provider based on agent/ecosystem settings.
    Supports OpenAI Realtime, ElevenLabs ConvAI, and future providers.

    Query params:
    - ecosystem: Required ecosystem ID
    - token: Optional auth token (falls back to cookie)
    """
    query_params = dict(websocket.query_params)
    token = query_params.get("token")
    ecosystem_param = query_params.get("ecosystem")

    # Cookie fallback
    if not token:
        try:
            cookie_name = getattr(cookie_transport, "cookie_name", "auth")
            token = websocket.cookies.get(cookie_name) if websocket.cookies else None
        except Exception:
            token = None

    # Validate ecosystem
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

    # Authenticate
    user_id = None
    if token:
        try:
            payload = jwt.decode(token, SECRET, algorithms=["HS256"])
            user_id = int(payload.get("sub"))
        except Exception:
            await websocket.accept()
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": "Invalid token"
            }))
            await websocket.close(code=4401)
            return
    else:
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Authentication required for realtime voice"
        }))
        await websocket.close(code=4401)
        return

    session_id = f"realtime_{secrets.token_urlsafe(24)}"
    await websocket.accept()

    # Session guard state — torn down in the finally so a session can never
    # leak its concurrency slot or VoiceSession row.
    voice_guard: Optional[VoiceSessionGuard] = None
    metering_task: Optional[asyncio.Task] = None

    db = SessionLocal()
    try:
        # Get conversation and agent
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id,
            Conversation.ecosystem_id == ecosystem_id
        ).first()

        if not conversation:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": "Conversation not found"
            }))
            await websocket.close(code=4404)
            return

        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        if not agent:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": "Agent not found"
            }))
            await websocket.close(code=4404)
            return

        # Fetch user for periodic revalidation in message loop
        user = db.query(User).filter(User.id == user_id).first() if user_id else None

        # Voice session limits (cascading voice_config.limits). Realtime
        # providers bill by the minute too, so the same guard that protects
        # the sidecar pipeline gates admission and meters duration/minute
        # budgets here. Realtime is authenticated-only (no token → 4401
        # above), so unconfigured ecosystems keep legacy ungated behavior
        # instead of failing closed.
        voice_limits = resolve_voice_limits(db, ecosystem_id, anonymous=False)
        if voice_limits.configured:
            try:
                voice_guard = VoiceSessionGuard.admit(
                    db,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent.id,
                    conversation_id=conversation.id,
                    user_id=user_id,
                    client_ip=ws_client_ip(websocket),
                    limits=voice_limits,
                    session_key=session_id,
                    transport="realtime",
                )
            except VoiceLimitDenied as denied:
                logger.info(
                    "[REALTIME] Session admission denied (ecosystem=%s, code=%s): %s",
                    ecosystem_id, denied.code, denied.reason,
                )
                await websocket.send_text(json.dumps({
                    "type": "error",
                    "message": denied.reason,
                    "code": denied.code,
                }))
                await websocket.close(code=denied.code)
                return

        # Get ecosystem settings for cascading config
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager(db)
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)

        # Resolve realtime settings (provider, voice, model, etc.)
        realtime_settings = resolve_realtime_settings(agent, ecosystem_settings)
        provider_name = realtime_settings.get("provider")
        if not provider_name:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": (
                    "No realtime voice provider configured. Set "
                    "voice_mode.realtime.provider (or voice_mode.realtime_provider) "
                    "in the agent or ecosystem YAML."
                ),
            }))
            await websocket.close(code=4400)
            return

        # Get credentials
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        credentials = {}

        if provider_name == "openai_realtime":
            openai_creds = credential_service.get_provider_credentials("openai")
            if not openai_creds or not openai_creds.api_key:
                await websocket.send_text(json.dumps({
                    "type": "error",
                    "message": "OpenAI API key not configured"
                }))
                await websocket.close(code=4403)
                return
            credentials["api_key"] = openai_creds.api_key

        elif provider_name == "elevenlabs_convai":
            elevenlabs_creds = credential_service.get_provider_credentials("elevenlabs")
            if not elevenlabs_creds or not elevenlabs_creds.api_key:
                await websocket.send_text(json.dumps({
                    "type": "error",
                    "message": "ElevenLabs API key not configured"
                }))
                await websocket.close(code=4403)
                return
            credentials["api_key"] = elevenlabs_creds.api_key

            # Get LLM credentials for ConvAI. ``llm_provider`` must come
            # from the seeded YAML (voice_mode.realtime.elevenlabs_convai
            # .llm_provider); no Python default.
            llm_provider = realtime_settings.get("llm_provider")
            if not llm_provider:
                await websocket.send_text(json.dumps({
                    "type": "error",
                    "message": (
                        "ElevenLabs ConvAI requires llm_provider in voice_mode "
                        "settings. Set voice_mode.realtime.llm_provider in YAML."
                    ),
                }))
                await websocket.close(code=4400)
                return
            llm_creds = credential_service.get_provider_credentials(llm_provider)
            if llm_creds and llm_creds.api_key:
                credentials["llm_api_key"] = llm_creds.api_key

        # Get provider instance
        try:
            provider = get_realtime_provider(provider_name, credentials, realtime_settings)
        except ValueError as e:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": str(e)
            }))
            await websocket.close(code=4400)
            return

        # Create session
        session = await manager.create_session(
            session_id=session_id,
            websocket=websocket,
            provider=provider,
            agent=agent,
            conversation=conversation,
            settings=realtime_settings,
            db=db,
        )

        # Connect to provider
        await session.connect()

        await websocket.send_text(json.dumps({
            "type": "connected",
            "session_id": session_id,
            "agent_name": agent.name,
            "provider": provider_name,
        }))

        # In-session enforcement (duration cap + daily minute budgets).
        if voice_guard is not None:
            async def _close_for_limit(code: int, reason: str) -> None:
                try:
                    await websocket.send_text(json.dumps({
                        "type": "error",
                        "message": reason,
                        "code": code,
                    }))
                except Exception:
                    pass
                try:
                    await websocket.close(code=code)
                except Exception:
                    pass

            metering_task = asyncio.create_task(
                voice_guard.metering_loop(_close_for_limit)
            )

        # Message loop
        _last_revalidated = time.monotonic()
        while True:
            try:
                message = await websocket.receive()

                # Periodic revalidation: token expiry, user active, membership
                if user:
                    still_valid, _last_revalidated = websocket_revalidate(
                        db, websocket, user, ecosystem_id, _last_revalidated,
                    )
                    if not still_valid:
                        await websocket.send_text(json.dumps({
                            "type": "error",
                            "message": "Session expired",
                        }))
                        break

                if message["type"] == "websocket.receive":
                    if "bytes" in message and message.get("bytes"):
                        audio_bytes = message["bytes"]

                        # Audio size guard
                        if len(audio_bytes) > MAX_REALTIME_AUDIO_CHUNK_BYTES:
                            logger.warning(
                                f"[REALTIME] Rejecting oversized audio chunk: "
                                f"session={session_id}, size={len(audio_bytes)}"
                            )
                            continue

                        await session.send_audio(audio_bytes)

                    elif "text" in message and message.get("text"):
                        data = json.loads(message["text"])
                        cmd_type = data.get("type")

                        if cmd_type == "commit_audio":
                            await session.commit_audio()
                        elif cmd_type == "cancel":
                            await session.cancel_response()
                        elif cmd_type == "text_message":
                            await session.send_text(data.get("text", ""))
                        elif cmd_type == "ping":
                            await websocket.send_text(json.dumps({"type": "pong"}))

            except WebSocketDisconnect:
                logger.info(f"[REALTIME] Client disconnected: {session_id}")
                break
            except Exception as e:
                logger.error(f"[REALTIME] Error: {e}")
                break

    except Exception as e:
        logger.error(f"[REALTIME] Session error: {e}")
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": str(e)
        }))
    finally:
        if metering_task is not None:
            metering_task.cancel()
        if voice_guard is not None:
            voice_guard.release()
        await manager.close_session(session_id)
        db.close()
