"""LiveKit Agent Worker for LaborForge.

This module runs as a separate process/container and handles:
- Connecting to LiveKit server as an agent
- Voice Activity Detection (VAD) with Silero
- Speech-to-Text (STT) via pluggable providers (Deepgram, OpenAI)
- LLM reasoning using ConversationGraphExecutor (same as text chat)
- Text-to-Speech (TTS) via pluggable providers (ElevenLabs, OpenAI)
- Full MCP tool integration (same capabilities as text chat)

Built against ``livekit-agents`` 1.5.x. The 1.5 surface replaced the
monolithic ``VoicePipelineAgent`` with a split ``Agent`` (defines
identity/instructions) + ``AgentSession`` (owns the VAD/STT/LLM/TTS
pipeline and lifecycle). Custom LLMs subclass
``livekit.agents.llm.LLM`` and return ``livekit.agents.llm.LLMStream``
instances from ``chat()``.

Two dispatch modes:

1. **Auto-dispatch by room name** (default, used for 1:1 user-agent voice).
   Room name format: ``{ecosystem_slug}:{agent_slug}:{session_id}``.
   When a participant joins, the framework auto-dispatches this entrypoint.
   The entrypoint parses the room name to determine which agent to load.

2. **Explicit dispatch with job metadata** (used for agent-to-agent
   conversations and any future scenario where the room hosts multiple
   agents). The session-creation server dispatches the worker explicitly
   via the LiveKit Agent Dispatch API, attaching JSON metadata on the
   job that names the agent + ecosystem + session + initiator flag.
   The entrypoint reads ``ctx.job.metadata`` first, falling back to
   room-name parsing when absent.

   Metadata shape (JSON-encoded string set on the dispatch):
       {
         "ecosystem_slug": "<eco>",
         "agent_slug": "<agent>",
         "session_id": "<session_id>",
         "is_initiator": true|false,           # speak first?
         "opening_prompt": "<text>" | null,    # spoken at start if initiator
       }

   For agent-to-agent: the same room hosts N participants — one per agent.
   Each agent is dispatched separately with its own metadata, so each
   gets its own ``ctx.room`` connection as a distinct framework-managed
   participant. They subscribe to each other's audio via the framework's
   default participant subscription.

Usage:
    python -m modules.livekit.agent_worker start

Documentation:
    - Voice AI quickstart: https://docs.livekit.io/agents/start/voice-ai/
    - Audio control / say(): https://docs.livekit.io/agents/build/audio/
    - Explicit dispatch: https://docs.livekit.io/agents/build/dispatch/
    - Plugin System: https://docs.livekit.io/agents/plugins/
"""

import asyncio
import logging
import os
import sys
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


def setup_logging():
    """Configure logging for the agent worker."""
    log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


def parse_room_name(room_name: str) -> Dict[str, str]:
    """Parse room name to extract ecosystem and agent context.

    Used as the fallback when the entrypoint isn't given explicit job
    metadata. For 1:1 rooms the room name is the source of truth; for
    multi-agent rooms (``{eco}:agent-conversation:{session}``), the
    room name doesn't encode any single agent identity and the
    entrypoint must rely on ``ctx.job.metadata`` instead.

    Args:
        room_name: Room name in format {ecosystem_slug}:{agent_slug}:{session_id}

    Returns:
        Dict with ecosystem_slug, agent_slug, session_id
    """
    parts = room_name.split(":")
    if len(parts) >= 3:
        return {
            "ecosystem_slug": parts[0],
            "agent_slug": parts[1],
            "session_id": ":".join(parts[2:]),
        }
    elif len(parts) == 2:
        return {
            "ecosystem_slug": parts[0],
            "agent_slug": parts[1],
            "session_id": "default",
        }
    else:
        logger.warning(f"Could not parse room name: {room_name}")
        return {
            "ecosystem_slug": "admin",
            "agent_slug": "concierge",
            "session_id": room_name,
        }


# Marker substring in the room name that indicates a multi-agent
# conversation. The session-creation API constructs rooms named
# ``{eco}:agent-conversation:{session_id}``; agents joining such a
# room are expected to be dispatched explicitly with job metadata.
MULTI_AGENT_ROOM_MARKER = "agent-conversation"


def is_multi_agent_room(room_name: str) -> bool:
    """Detect whether a room is hosting multiple agents.

    The naming convention is ``{ecosystem_slug}:agent-conversation:{session_id}``
    so we look at the second segment.
    """
    parts = room_name.split(":", 2)
    return len(parts) >= 2 and parts[1] == MULTI_AGENT_ROOM_MARKER


def resolve_dispatch_context(ctx) -> Dict[str, Any]:
    """Resolve agent identity + session for an entrypoint invocation.

    Resolution order:
    1. If ``ctx.job.metadata`` is a JSON string with ``agent_slug`` set,
       use that (explicit dispatch path — multi-agent rooms).
    2. Otherwise parse the room name (auto-dispatch — 1:1 rooms).

    Returns a dict with at minimum:
      - ecosystem_slug
      - agent_slug
      - session_id
      - is_initiator (bool, default False)
      - opening_prompt (str or None)

    Falling back cleanly here means we don't break any existing 1:1
    voice flow even when the framework starts handing us multi-agent
    dispatches.
    """
    import json as _json

    room_name = getattr(getattr(ctx, "room", None), "name", "") or ""
    metadata_raw = ""
    job = getattr(ctx, "job", None)
    if job is not None:
        metadata_raw = getattr(job, "metadata", "") or ""

    if metadata_raw:
        try:
            parsed = _json.loads(metadata_raw)
            if isinstance(parsed, dict) and parsed.get("agent_slug"):
                # Fill in defaults so the entrypoint doesn't need to
                # special-case explicit-vs-auto dispatch.
                return {
                    "ecosystem_slug": parsed.get("ecosystem_slug")
                    or parse_room_name(room_name)["ecosystem_slug"],
                    "agent_slug": parsed["agent_slug"],
                    "session_id": parsed.get("session_id")
                    or parse_room_name(room_name)["session_id"],
                    "is_initiator": bool(parsed.get("is_initiator", False)),
                    "opening_prompt": parsed.get("opening_prompt") or None,
                    "dispatch_mode": "explicit",
                }
        except (ValueError, TypeError):
            logger.warning(
                "[LIVEKIT] Job metadata was set but not parseable as JSON — "
                "falling back to room-name parsing. metadata=%r",
                metadata_raw,
            )

    parsed_room = parse_room_name(room_name)
    return {
        "ecosystem_slug": parsed_room["ecosystem_slug"],
        "agent_slug": parsed_room["agent_slug"],
        "session_id": parsed_room["session_id"],
        "is_initiator": False,
        "opening_prompt": None,
        "dispatch_mode": "auto",
    }


class LiveKitAgentContext:
    """
    Manages agent context with cascading configuration.

    Loads from database with proper ecosystem-level fallbacks using
    CascadingConfigManager, matching the pattern used in voice_service.py.
    """

    def __init__(self, ecosystem_slug: str, agent_slug: str):
        self.ecosystem_slug = ecosystem_slug
        self.agent_slug = agent_slug
        self._db = None
        self._ecosystem = None
        self._agent = None
        self._config_manager = None
        self._ecosystem_settings = None

    def _get_db(self):
        """Get or create database session."""
        if self._db is None:
            from modules.database import SessionLocal
            self._db = SessionLocal()
        return self._db

    def close(self):
        """Close database session.

        Voice sessions are long-lived (minutes), and Postgres can drop the
        connection from its side during idle stretches between turns. By the
        time the entrypoint's ``finally`` block runs, ``self._db.close()``
        may try to issue a rollback on an already-dead socket. That's
        harmless — we're tearing down anyway — but the resulting
        ``OperationalError`` masks any *real* error that happened earlier
        in the entrypoint. Swallow the close error explicitly.
        """
        if self._db:
            try:
                self._db.close()
            except Exception as exc:  # noqa: BLE001 — cleanup, never re-raise
                logger.warning(
                    "[LIVEKIT] DB session close raised (ignored, likely "
                    "Postgres dropped the idle connection): %s", exc,
                )
            self._db = None

    def load(self) -> bool:
        """
        Load agent and ecosystem context from database.

        Returns:
            True if context was loaded successfully
        """
        from modules.models import Agent, Ecosystem
        from modules.cascading_config import CascadingConfigManager

        db = self._get_db()

        # Load ecosystem
        self._ecosystem = db.query(Ecosystem).filter(
            Ecosystem.slug == self.ecosystem_slug,
            Ecosystem.is_active == True
        ).first()

        if not self._ecosystem:
            logger.error(f"Ecosystem not found or inactive: {self.ecosystem_slug}")
            return False

        # Load agent
        self._agent = db.query(Agent).filter(
            Agent.slug == self.agent_slug,
            Agent.ecosystem_id == self._ecosystem.id,
            Agent.enabled == True
        ).first()

        if not self._agent:
            logger.error(f"Agent not found or disabled: {self.agent_slug} in {self.ecosystem_slug}")
            return False

        # Load cascading config for ecosystem
        self._config_manager = CascadingConfigManager(db)
        self._ecosystem_settings = self._config_manager.get_all_settings_for_ecosystem(
            self._ecosystem.id
        )

        logger.info(
            f"Loaded context for agent {self._agent.name} "
            f"in ecosystem {self._ecosystem.name}"
        )
        return True

    @property
    def ecosystem_id(self) -> int:
        return self._ecosystem.id if self._ecosystem else 0

    @property
    def agent_id(self) -> int:
        return self._agent.id if self._agent else 0

    @property
    def agent_name(self) -> str:
        return self._agent.name if self._agent else "Assistant"

    @property
    def system_prompt(self) -> str:
        """Return a single string suitable for ``Agent(instructions=...)``.

        The Agent SQLAlchemy model has no ``system_prompt`` column —
        the canonical prompt source is composed by
        ``modules.conversations.unified_prompt_builder`` from
        ``persona`` + ``instructions`` + capabilities + tools per turn.
        ``LaborForgeLLM.chat`` delegates to the graph executor which
        runs that composition internally, so the value passed here is
        mostly cosmetic — it just has to be a non-empty string the
        livekit-agents framework can inject as a system message header.

        Prefer ``instructions`` (richer, intent-specific) over
        ``persona`` (style/voice description). Fall back to a generic
        default only if both are empty.
        """
        if self._agent:
            instructions = getattr(self._agent, "instructions", None)
            if instructions:
                return instructions
            persona = getattr(self._agent, "persona", None)
            if persona:
                return persona
        return "You are a helpful voice assistant."

    @property
    def provider(self) -> str:
        """Get LLM provider with cascading fallback."""
        if self._agent and self._agent.provider:
            return self._agent.provider
        # Fallback to ecosystem default
        provider_config = self._ecosystem_settings.get("provider_configs", {})
        return provider_config.get("default_provider", "openai")

    @property
    def model(self) -> str:
        """Get LLM model with cascading fallback."""
        if self._agent and self._agent.model:
            return self._agent.model
        # Fallback to ecosystem default
        provider_config = self._ecosystem_settings.get("provider_configs", {})
        return provider_config.get("default_model")  # No hardcoded fallback - let it fail

    @property
    def voice_id(self) -> Optional[str]:
        """Get voice ID with agent-level override.

        ``Agent`` does not have a top-level ``voice_id`` column — voice
        config is nested inside ``agent.settings["voice"]``. ``getattr``
        with a default tolerates older schemas that did expose the
        column without breaking on the current one.
        """
        agent_voice_id = getattr(self._agent, "voice_id", None)
        if agent_voice_id:
            return agent_voice_id
        # Check agent settings
        if self._agent and self._agent.settings:
            voice_settings = self._agent.settings.get("voice", {})
            if voice_settings.get("voice_id"):
                return voice_settings["voice_id"]
        # Ecosystem default
        voice_config = self._ecosystem_settings.get("voice_config", {})
        return voice_config.get("default_voice_id")

    def get_voice_config(self) -> Dict[str, Any]:
        """
        Get merged voice configuration (ecosystem + agent).

        Uses cascading pattern: ecosystem defaults + agent overrides.
        Agent overrides live in ``agent.settings["voice"]`` — the
        legacy ``agent.voice_settings`` column reference is kept as a
        ``getattr`` fallback in case some older deployment still has it,
        but the current schema has no such column.
        """
        # Start with ecosystem-level voice config
        ecosystem_voice = self._ecosystem_settings.get("voice_config", {})

        # Merge with agent-level overrides
        agent_voice: Dict[str, Any] = {}
        if self._agent:
            legacy = getattr(self._agent, "voice_settings", None)
            if legacy:
                agent_voice = legacy
            elif self._agent.settings:
                agent_voice = self._agent.settings.get("voice", {})

        return {
            **ecosystem_voice,
            **agent_voice,
        }

    def get_stt_config(self) -> Dict[str, Any]:
        """Get STT plugin configuration."""
        voice_config = self.get_voice_config()
        return {
            "plugin": voice_config.get("stt_plugin", voice_config.get("stt_provider")),
            "model": voice_config.get("stt_model"),
            "language": voice_config.get("language", "en"),
            # Local OpenAI-compatible endpoint (LocalAI) in local mode; None otherwise.
            "base_url": voice_config.get("base_url"),
        }

    def get_tts_config(self) -> Dict[str, Any]:
        """Get TTS plugin configuration.

        ``model`` / ``voice_id`` / ``voice`` are resolved for the **active**
        provider via ``resolve_tts_identity``, so each agent speaks in its own
        provider-specific voice — an ElevenLabs ``voice_id`` on the cloud path,
        its own Piper model on the local ``openai_compatible`` path — including
        when multiple agents share one room. Provider-keyed agents carry a voice
        per provider under ``settings.voice.providers``; legacy flat agents (a
        bare ``voice_id``) still resolve unchanged.
        """
        from modules.agents.voice_resolution import resolve_tts_identity

        voice_config = self.get_voice_config()
        identity = resolve_tts_identity(voice_config)
        return {
            "plugin": voice_config.get("tts_plugin", voice_config.get("tts_provider")),
            "model": identity["model"],
            "voice_id": identity["voice_id"],
            # Named voice for openai-compatible TTS (e.g. a Piper voice), and the
            # local base_url (LocalAI) — both None on the cloud path.
            "voice": identity["voice"],
            "base_url": voice_config.get("base_url"),
        }

    def get_voice_session_metadata(self, session_id: str) -> Dict[str, Any]:
        """Get persisted voice session metadata for the current room."""
        from modules.models import VoiceSession

        db = self._get_db()
        voice_session = db.query(VoiceSession).filter(
            VoiceSession.session_id == session_id
        ).first()
        if not voice_session or not isinstance(voice_session.session_metadata, dict):
            return {}
        return voice_session.session_metadata

    def get_conversation(self, session_id: str):
        """Get or create conversation for this session."""
        from modules.models import Conversation, VoiceSession, Ecosystem

        db = self._get_db()

        # Check if there's a voice session with a conversation
        voice_session = db.query(VoiceSession).filter(
            VoiceSession.session_id == session_id
        ).first()

        if voice_session and voice_session.conversation_id:
            conversation = db.query(Conversation).filter(
                Conversation.id == voice_session.conversation_id
            ).first()
            if conversation:
                return conversation

        # Get ecosystem access_level for conversation visibility
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
        ecosystem_access_level = ecosystem.access_level if ecosystem else 'private'

        # Create new conversation
        conversation = Conversation(
            ecosystem_id=self.ecosystem_id,
            agent_id=self.agent_id,
            title=f"Voice chat with {self.agent_name}",
            metadata={"voice_session": True, "livekit": True, "session_id": session_id},
            access_level=ecosystem_access_level,  # Inherit from ecosystem
        )
        db.add(conversation)
        db.commit()

        # Update voice session if exists
        if voice_session:
            voice_session.conversation_id = conversation.id
            db.commit()

        return conversation


SUPPORTED_STT_PLUGINS = {"deepgram", "openai", "whisper", "openai_compatible"}
SUPPORTED_TTS_PLUGINS = {"elevenlabs", "openai", "openai_compatible"}


def _resolve_provider_api_key(
    provider: str,
    ecosystem_id: int,
    *,
    timeout: float = 5.0,
) -> Optional[str]:
    """Fetch a decrypted provider API key from the platform's internal voice
    endpoint, the same way ``modules/voice_sidecar/app.py`` does.

    The livekit-agents container does NOT have ``APP_SECRET`` (the encryption
    master) and shouldn't — that secret has too broad a blast radius. Instead
    the worker mints a short-lived JWT signed with the internal service
    secret (``INTERNAL_SERVICE_JWT_SECRET``, legacy alias
    ``VOICE_SIDECAR_JWT_SECRET``) and asks the api container for the key. The api decrypts it via
    ``UnifiedCredentialService`` (which has ``APP_SECRET``) and returns it.

    Falls back to a process-env var of the canonical name (e.g.
    ``DEEPGRAM_API_KEY``) so dev environments that pre-populated the host env
    keep working. Returns ``None`` if neither path produces a key — the
    caller decides whether to warn or hard-fail.

    Whitelist on the api side currently allows ``elevenlabs`` and
    ``deepgram`` only (see ``modules/api/internal_voice.py``). For any other
    provider this helper falls straight through to the env var.

    Args:
        provider: Provider name as registered with UnifiedCredentialService
            (e.g. ``"deepgram"``, ``"elevenlabs"``).
        ecosystem_id: Ecosystem to scope the credential lookup to (cascades
            to admin per the platform's standard fallback policy).
        timeout: HTTP timeout in seconds for the internal call.
    """
    # Env var fallback name — what the legacy compose passthrough used.
    env_name = f"{provider.upper()}_API_KEY"

    # The internal endpoint only whitelists deepgram + elevenlabs today.
    # Skip the round-trip for anything else and use the env var directly.
    api_endpoint_providers = {"deepgram", "elevenlabs"}
    if provider in api_endpoint_providers:
        # Canonical-first (INTERNAL_SERVICE_JWT_SECRET, then legacy
        # VOICE_SIDECAR_JWT_SECRET) via the shared resolver. Signers use
        # [0]; the api-side verifiers accept either during the
        # deprecation window. No dev fallback: an unconfigured secret
        # falls through to the env-var key path below, as before.
        from modules.security.secret_config import resolve_internal_service_secrets
        from modules.utils.api_base_url import get_api_base_url

        try:
            secret: Optional[str] = resolve_internal_service_secrets(
                dev_fallback=None
            )[0]
        except RuntimeError:
            secret = None

        api_base = get_api_base_url()
        if secret:
            try:
                import time as _time
                import jwt as _jwt
                import httpx as _httpx

                token = _jwt.encode(
                    {
                        "ecosystem_id": ecosystem_id,
                        "scopes": ["tts", "stt"],
                        "exp": int(_time.time()) + 60,
                        "iat": int(_time.time()),
                    },
                    secret,
                    algorithm="HS256",
                )
                if isinstance(token, bytes):
                    token = token.decode("utf-8")

                with _httpx.Client(timeout=timeout) as client:
                    resp = client.get(
                        f"{api_base}/api/internal/voice/provider-key",
                        params={
                            "provider": provider,
                            "ecosystem_id": str(ecosystem_id),
                        },
                        headers={"Authorization": f"Bearer {token}"},
                    )
                if resp.status_code == 200:
                    body = resp.json() or {}
                    api_key = body.get("api_key")
                    if api_key:
                        logger.info(
                            "[LIVEKIT] Resolved %s API key for ecosystem %s "
                            "via /api/internal/voice/provider-key",
                            provider, ecosystem_id,
                        )
                        return api_key
                    logger.warning(
                        "[LIVEKIT] /api/internal/voice/provider-key returned "
                        "200 with no api_key for provider=%s ecosystem=%s",
                        provider, ecosystem_id,
                    )
                else:
                    logger.warning(
                        "[LIVEKIT] /api/internal/voice/provider-key "
                        "status=%s for provider=%s ecosystem=%s — falling "
                        "back to %s env var",
                        resp.status_code, provider, ecosystem_id, env_name,
                    )
            except Exception as exc:  # noqa: BLE001 — credential lookup never blocks boot
                logger.warning(
                    "[LIVEKIT] Internal-voice credential lookup failed for "
                    "provider=%s: %s — falling back to %s env var",
                    provider, exc, env_name,
                )
        else:
            logger.warning(
                "[LIVEKIT] Neither VOICE_SIDECAR_JWT_SECRET nor "
                "INTERNAL_SERVICE_JWT_SECRET is set; cannot call internal "
                "voice endpoint. Falling back to %s env var.", env_name,
            )

    return os.environ.get(env_name)


def get_stt_plugin(config: Dict[str, Any], ecosystem_id: int):
    """
    Get the STT (Speech-to-Text) plugin based on configuration.

    Args:
        config: Dict with 'plugin', 'model', 'language' keys
        ecosystem_id: Ecosystem to scope credential lookup to

    Returns:
        Configured STT plugin instance

    Raises:
        ValueError: If plugin is unknown/unsupported
    """
    stt_plugin = config.get("plugin")

    # Log the plugin selection for debugging
    logger.info(f"[LIVEKIT] Initializing STT plugin: {stt_plugin or 'deepgram (default)'}")

    if stt_plugin is None or stt_plugin == "deepgram":
        from livekit.plugins import deepgram
        api_key = _resolve_provider_api_key("deepgram", ecosystem_id)

        if not api_key:
            logger.warning(
                "[LIVEKIT] No Deepgram API key resolved (internal endpoint "
                "+ DEEPGRAM_API_KEY env both empty); STT will fail."
            )

        kwargs = {}
        if api_key:
            kwargs["api_key"] = api_key
        if config.get("model"):
            kwargs["model"] = config["model"]
            logger.info(f"[LIVEKIT] Using Deepgram model: {config['model']}")
        if config.get("language"):
            kwargs["language"] = config["language"]
        return deepgram.STT(**kwargs) if kwargs else deepgram.STT()

    elif stt_plugin == "openai" or stt_plugin == "whisper":
        from livekit.plugins import openai
        # OpenAI is not whitelisted in /api/internal/voice/provider-key today,
        # so this falls straight through to the env var. Expand the whitelist
        # in modules/api/internal_voice.py if you need OpenAI STT in prod.
        api_key = _resolve_provider_api_key("openai", ecosystem_id)

        if not api_key:
            logger.warning(
                "[LIVEKIT] No OpenAI API key resolved; STT will fail. "
                "Note: OpenAI is not yet whitelisted on the internal-voice "
                "endpoint — only env-var fallback is available."
            )

        kwargs = {}
        if api_key:
            kwargs["api_key"] = api_key
        if config.get("model"):
            kwargs["model"] = config["model"]
            logger.info(f"[LIVEKIT] Using OpenAI STT model: {config['model']}")
        return openai.STT(**kwargs) if kwargs else openai.STT()

    elif stt_plugin == "openai_compatible":
        # Local / self-hosted OpenAI-compatible STT (LocalAI Whisper). base_url
        # comes from voice_config; LocalAI ignores the api key but the client
        # requires some string. No cloud credential involved.
        from livekit.plugins import openai
        kwargs = {"api_key": config.get("api_key") or "not-required"}
        if config.get("base_url"):
            kwargs["base_url"] = config["base_url"]
        if config.get("model"):
            kwargs["model"] = config["model"]
        if config.get("language"):
            kwargs["language"] = config["language"]
        logger.info(
            f"[LIVEKIT] Local OpenAI-compatible STT at {config.get('base_url')} "
            f"model={config.get('model')}"
        )
        return openai.STT(**kwargs)

    else:
        # Unknown plugin - FAIL LOUDLY instead of silent fallback
        raise ValueError(
            f"Unknown STT plugin: '{stt_plugin}'. "
            f"Supported plugins: {', '.join(sorted(SUPPORTED_STT_PLUGINS))}. "
            f"Check the stt_plugin setting in ecosystem voice_config."
        )


def get_tts_plugin(config: Dict[str, Any], ecosystem_id: int):
    """
    Get the TTS (Text-to-Speech) plugin based on configuration.

    Args:
        config: Dict with 'plugin', 'model', 'voice_id' keys
        ecosystem_id: Ecosystem to scope credential lookup to

    Returns:
        Configured TTS plugin instance

    Raises:
        ValueError: If plugin is unknown/unsupported
    """
    tts_plugin = config.get("plugin")
    voice_id = config.get("voice_id")
    model = config.get("model")

    # Log the plugin selection for debugging
    logger.info(f"[LIVEKIT] Initializing TTS plugin: {tts_plugin or 'elevenlabs (default)'}")

    if tts_plugin is None or tts_plugin == "elevenlabs":
        from livekit.plugins import elevenlabs
        api_key = _resolve_provider_api_key("elevenlabs", ecosystem_id)

        if not api_key:
            logger.warning(
                "[LIVEKIT] No ElevenLabs API key resolved (internal endpoint "
                "+ ELEVENLABS_API_KEY env both empty); TTS will fail."
            )

        kwargs = {}
        if api_key:
            kwargs["api_key"] = api_key
        if voice_id:
            kwargs["voice_id"] = voice_id
            logger.info(f"[LIVEKIT] Using ElevenLabs voice_id: {voice_id}")
        else:
            logger.warning("[LIVEKIT] No voice_id configured, using ElevenLabs default")
        if model:
            kwargs["model"] = model
            logger.info(f"[LIVEKIT] Using ElevenLabs model: {model}")
        return elevenlabs.TTS(**kwargs) if kwargs else elevenlabs.TTS()

    elif tts_plugin == "openai":
        from livekit.plugins import openai
        # OpenAI not whitelisted on /api/internal/voice/provider-key yet —
        # falls through to env var.
        api_key = _resolve_provider_api_key("openai", ecosystem_id)

        if not api_key:
            logger.warning("[LIVEKIT] OPENAI_API_KEY not set, TTS may fail")

        voice = config.get("voice", "alloy")
        kwargs = {"voice": voice}
        logger.info(f"[LIVEKIT] Using OpenAI TTS voice: {voice}")
        if model:
            kwargs["model"] = model
            logger.info(f"[LIVEKIT] Using OpenAI TTS model: {model}")
        return openai.TTS(**kwargs)

    elif tts_plugin == "openai_compatible":
        # Local / self-hosted OpenAI-compatible TTS (LocalAI Piper). base_url +
        # named voice come from voice_config; LocalAI ignores the api key.
        from livekit.plugins import openai
        kwargs = {"api_key": config.get("api_key") or "not-required"}
        if config.get("base_url"):
            kwargs["base_url"] = config["base_url"]
        if config.get("voice"):
            kwargs["voice"] = config["voice"]
        if model:
            kwargs["model"] = model
        logger.info(
            f"[LIVEKIT] Local OpenAI-compatible TTS at {config.get('base_url')} "
            f"model={model} voice={config.get('voice')}"
        )
        return openai.TTS(**kwargs)

    else:
        # Unknown plugin - FAIL LOUDLY instead of silent fallback
        raise ValueError(
            f"Unknown TTS plugin: '{tts_plugin}'. "
            f"Supported plugins: {', '.join(sorted(SUPPORTED_TTS_PLUGINS))}. "
            f"Check the tts_plugin setting in ecosystem voice_config."
        )


def get_vad_plugin():
    """Get the VAD (Voice Activity Detection) plugin."""
    from livekit.plugins import silero
    return silero.VAD.load()


# LLM / LLMStream base classes from livekit-agents 1.5. The SDK is only
# installed inside the dedicated livekit-agents container — the API and
# worker containers import this module for fixtures and unit tests but
# can't pull in the SDK. Fall back to ``object`` so the class
# *definitions* still succeed; any code path that actually instantiates
# LaborForgeLLM (worker entrypoint) would fail loudly because
# ``object.__init__`` rejects the keyword arguments we pass.
try:
    from livekit.agents.llm import LLM as _LLM_BASE  # type: ignore
    from livekit.agents.llm import LLMStream as _LLM_STREAM_BASE  # type: ignore
except ImportError:  # pragma: no cover - exercised only outside the worker
    _LLM_BASE = object  # type: ignore[assignment,misc]
    _LLM_STREAM_BASE = object  # type: ignore[assignment,misc]
    logger.debug(
        "livekit-agents not installed; LaborForgeLLM/Stream stubbed to object. "
        "This is expected outside the livekit-agents container."
    )


class LaborForgeLLM(_LLM_BASE):  # type: ignore[misc,valid-type]
    """
    Custom LLM implementation for LiveKit AgentSession (livekit-agents 1.5).

    Bridges LiveKit's LLM interface with LaborForge's ConversationGraphExecutor,
    providing full access to:
    - MCP tools (same as text chat)
    - Agent capabilities and permissions
    - Tool usage tracking
    - Conversation context and memory

    Subclasses ``livekit.agents.llm.LLM``. The single override point is
    ``chat()``, which returns an ``LLMStream`` (our ``LaborForgeLLMStream``)
    that yields ``ChatChunk``-shaped objects to the session's TTS layer.
    """

    def __init__(self, context: LiveKitAgentContext, session_id: str):
        super().__init__()
        self.context = context
        self.session_id = session_id
        self._conversation = None
        self._executor = None

    def _get_executor(self):
        """Get or create conversation graph executor."""
        if self._executor is None:
            from modules.conversations.graph_executor import ConversationGraphExecutor
            self._executor = ConversationGraphExecutor(self.context._get_db())
        return self._executor

    def _get_conversation(self):
        """Get or create conversation."""
        if self._conversation is None:
            self._conversation = self.context.get_conversation(self.session_id)
        return self._conversation

    def chat(
        self,
        *,
        chat_ctx,
        tools=None,
        conn_options=None,
        parallel_tool_calls=None,
        tool_choice=None,
        extra_kwargs=None,
        # TODO(1.5-verify): the upstream signature also accepts
        # ``response_format`` and possibly other pass-through kwargs in
        # newer 1.5.x patches. Confirm by inspecting
        # ``livekit.agents.llm.LLM.chat`` inside the livekit-agents
        # container before merging. ``**_unknown`` swallows anything we
        # miss so we don't crash on a forward-compat call site, and the
        # warning below makes the drift visible in logs.
        **_unknown,
    ):
        """
        Process chat request using ConversationGraphExecutor.

        Note: ``chat()`` is synchronous in the 1.5 LLM ABC — it returns an
        ``LLMStream`` immediately, and the stream's async iteration drives
        execution. The ``executor.execute_turn`` call inside the stream is
        what actually runs the agent.

        Args:
            chat_ctx: ChatContext with conversation history
            tools: Tool definitions (renamed from ``fnc_ctx`` in 1.5);
                we ignore this — tool routing happens inside the executor
                via MCP/agent capability discovery, not at the LLM layer.
            conn_options: APIConnectOptions instance (timeout, retries);
                ignored — the executor manages its own LLM client lifecycle.
            parallel_tool_calls: Pass-through; ignored.
            tool_choice: Pass-through; ignored.
            extra_kwargs: Pass-through; ignored.

        Returns:
            ``LaborForgeLLMStream`` (a subclass of
            ``livekit.agents.llm.LLMStream``).
        """
        # Defensive logging: surface the drift between what the
        # framework calls us with and what we coded against. The
        # `_unknown` dict catches kwargs we didn't enumerate; if it's
        # non-empty the SDK has added params we should consider passing
        # through. This makes Phase B failures self-explanatory instead
        # of mysterious silent-drop behavior.
        if _unknown:
            logger.warning(
                "[LIVEKIT] LaborForgeLLM.chat received unrecognized kwargs: %s. "
                "livekit-agents may have extended the LLM.chat signature; "
                "review TODO(1.5-verify) markers in agent_worker.py.",
                sorted(_unknown.keys()),
            )
        logger.debug(
            "[LIVEKIT] chat() invoked: tools=%s tool_choice=%s "
            "parallel_tool_calls=%s conn_options=%s",
            bool(tools), tool_choice, parallel_tool_calls,
            type(conn_options).__name__ if conn_options is not None else None,
        )

        # Extract messages from chat context. 1.5's ChatContext exposes
        # ``items`` (the canonical attribute) but older builds used
        # ``messages`` — accept either.
        # TODO(1.5-verify): inspect ChatContext in-container to confirm
        # whether ``items`` or ``messages`` is the public attribute name.
        if hasattr(chat_ctx, 'items'):
            messages = chat_ctx.items
        elif hasattr(chat_ctx, 'messages'):
            messages = chat_ctx.messages
        else:
            messages = []

        # Find the last user message
        user_message = ""
        for msg in reversed(messages):
            if isinstance(msg, dict):
                role = msg.get('role')
                if role == "user":
                    user_message = msg.get('content', '')
                    break
            else:
                role = getattr(msg, 'role', None)
                if role == "user":
                    content = getattr(msg, 'content', None)
                    # 1.5 ChatMessage.content can be a list of parts
                    # (text, images). Flatten to a string for our executor.
                    if isinstance(content, list):
                        user_message = " ".join(
                            part if isinstance(part, str)
                            else getattr(part, 'text', '') or ''
                            for part in content
                        ).strip()
                    else:
                        user_message = str(content or "")
                    break

        if not user_message:
            return LaborForgeLLMStream.from_text(
                self,
                chat_ctx,
                tools,
                conn_options,
                "I didn't catch that. Could you repeat?",
            )

        executor = self._get_executor()
        conversation = self._get_conversation()

        logger.info(f"[LIVEKIT] Processing: {user_message[:50]}...")

        # Return a stream that wraps our executor
        return LaborForgeLLMStream(
            llm=self,
            chat_ctx=chat_ctx,
            tools=tools,
            conn_options=conn_options,
            executor=executor,
            conversation=conversation,
            user_message=user_message,
            session_id=self.session_id,
        )


class LaborForgeLLMStream(_LLM_STREAM_BASE):  # type: ignore[misc,valid-type]
    """
    LLM Stream implementation for livekit-agents 1.5 ``AgentSession``.

    Subclasses ``livekit.agents.llm.LLMStream``. The base class drives
    iteration via an internal task that calls ``_run()``; we implement
    ``_run()`` to push ``ChatChunk`` items into ``self._event_ch``
    (the queue the framework reads from).

    Wraps ConversationGraphExecutor output so the executor's streaming
    deltas become ChatChunks that the session's TTS layer can synthesize
    on the fly.
    """

    def __init__(
        self,
        *,
        llm,
        chat_ctx,
        tools=None,
        conn_options=None,
        executor=None,
        conversation=None,
        user_message: str = "",
        session_id: str = "",
    ):
        # TODO(1.5-verify): the LLMStream ABC's __init__ signature is
        # ``(llm, *, chat_ctx, tools, conn_options)`` in 1.5. Confirm in
        # container — if it differs (e.g. tools required, or
        # conn_options must be APIConnectOptions(), not None), adjust
        # the call accordingly. We pass tools=tools or [] to be safe.
        super().__init__(
            llm,
            chat_ctx=chat_ctx,
            tools=tools or [],
            conn_options=conn_options,
        )
        self.executor = executor
        self.conversation = conversation
        self.user_message = user_message
        self.session_id = session_id
        self._collected_text = ""
        self._tool_calls = []
        self._static_text: Optional[str] = None

    @classmethod
    def from_text(
        cls,
        llm,
        chat_ctx,
        tools,
        conn_options,
        text: str,
    ) -> "LaborForgeLLMStream":
        """Create a stream that emits a single static utterance.

        Used when we have nothing meaningful to say back (e.g. the user
        message was empty after STT). Still subclasses LLMStream so the
        session's TTS path treats it identically to a real response.
        """
        stream = cls(
            llm=llm,
            chat_ctx=chat_ctx,
            tools=tools,
            conn_options=conn_options,
        )
        stream._static_text = text
        stream._collected_text = text
        return stream

    async def _run(self) -> None:
        """Drive the stream — called by the LLMStream base class.

        Pushes ChatChunk objects onto the framework's internal event
        channel; the AgentSession reads them and feeds the text into TTS.
        """
        from livekit.agents.llm import ChatChunk, ChoiceDelta  # type: ignore

        def _emit(content: str) -> None:
            # TODO(1.5-verify): ChatChunk in 1.5 takes ``id`` and ``delta``
            # (a ChoiceDelta with role/content). Confirm field names in
            # container — older 1.5.x builds used ``request_id`` instead
            # of ``id``. Both spellings appear in changelogs.
            try:
                chunk = ChatChunk(
                    id=self.session_id or "lf-stream",
                    delta=ChoiceDelta(role="assistant", content=content),
                )
            except TypeError as exc:
                # Defensive logging: the ChatChunk/ChoiceDelta constructor
                # signature drifted from what we wrote against. Dump the
                # actual fields so the next person can fix the spelling
                # without re-introspecting the SDK by hand.
                cc_fields = (
                    list(getattr(ChatChunk, "model_fields", {}).keys())
                    or [a for a in dir(ChatChunk) if not a.startswith("_")]
                )
                cd_fields = (
                    list(getattr(ChoiceDelta, "model_fields", {}).keys())
                    or [a for a in dir(ChoiceDelta) if not a.startswith("_")]
                )
                logger.error(
                    "[LIVEKIT] ChatChunk construction failed (%s). "
                    "livekit-agents 1.5 surface drifted. "
                    "ChatChunk fields=%s ChoiceDelta fields=%s. "
                    "Update _emit() in agent_worker.py and clear the "
                    "matching TODO(1.5-verify).",
                    exc, cc_fields, cd_fields,
                )
                raise
            self._event_ch.send_nowait(chunk)

        # Static-text case: emit once and return.
        if self._static_text is not None:
            _emit(self._static_text)
            return

        try:
            async for chunk in self.executor.execute_turn(
                conversation=self.conversation,
                user_message=self.user_message,
                user=None,  # Voice sessions may be anonymous
                metadata={
                    "content_type": "voice",
                    "modality": "voice",
                    "livekit_session": self.session_id,
                }
            ):
                chunk_type = chunk.get("type")

                if chunk_type in ("content", "message"):
                    content = chunk.get("content", "")
                    if content:
                        self._collected_text += content
                        _emit(content)

                elif chunk_type == "tool_call":
                    tool_name = chunk.get("tool_name")
                    self._tool_calls.append({"tool_name": tool_name, "status": "called"})
                    logger.info(f"[LIVEKIT] Tool call: {tool_name}")

                elif chunk_type == "streaming_complete":
                    logger.info(
                        f"[LIVEKIT] Response complete: "
                        f"{len(self._collected_text)} chars"
                    )

        except Exception as e:
            logger.error(f"[LIVEKIT] Error in graph execution: {e}", exc_info=True)
            _emit("I encountered an error processing your request.")


async def entrypoint(ctx):
    """
    Main entrypoint for the LiveKit agent.

    This is called when a participant joins a room. It:
    1. Parses the room name to get ecosystem/agent context
    2. Loads agent configuration with cascading config
    3. Sets up the voice pipeline (VAD → STT → LLM → TTS)
    4. Uses ConversationGraphExecutor for LLM (full MCP/tool support)
    5. Starts the voice agent with proper lifecycle management

    Args:
        ctx: JobContext from livekit-agents
    """
    from livekit.agents import Agent, AgentSession
    from modules.voice.resilience import VoiceSessionLogger

    logger.info(f"Agent worker starting for room: {ctx.room.name}")

    # Resolve dispatch context: explicit job metadata wins, with
    # room-name parsing as the fallback for the existing 1:1 flow.
    room_info = resolve_dispatch_context(ctx)
    session_id = room_info["session_id"]
    logger.info(
        "Dispatch context: mode=%s ecosystem=%s agent=%s session=%s "
        "initiator=%s",
        room_info.get("dispatch_mode", "auto"),
        room_info["ecosystem_slug"],
        room_info["agent_slug"],
        session_id,
        room_info.get("is_initiator", False),
    )

    # Load agent context with cascading configuration
    agent_context = LiveKitAgentContext(
        ecosystem_slug=room_info["ecosystem_slug"],
        agent_slug=room_info["agent_slug"],
    )

    if not agent_context.load():
        logger.error("Failed to load agent context, cannot start voice agent")
        return

    # Initialize session logger for structured tracking
    session_logger = VoiceSessionLogger(
        session_id=session_id,
        ecosystem_id=agent_context.ecosystem_id,
        agent_id=agent_context.agent_id,
    )

    try:
        # Get voice configuration from cascading config
        stt_config = agent_context.get_stt_config()
        tts_config = agent_context.get_tts_config()
        voice_config = agent_context.get_voice_config()

        logger.info(f"STT config: {stt_config}")
        logger.info(f"TTS config: {tts_config}")

        # Log session start with provider configuration
        session_logger.session_started({
            "stt_plugin": stt_config.get("plugin", "deepgram"),
            "tts_plugin": tts_config.get("plugin", "elevenlabs"),
            "voice_id": tts_config.get("voice_id"),
            "agent_name": agent_context.agent_name,
            "room_name": ctx.room.name,
        })

        # Initialize plugins with dynamic configuration. Each builder
        # resolves provider API keys from the platform's internal-voice
        # endpoint (decrypted via UnifiedCredentialService in the api
        # container) for this ecosystem — see _resolve_provider_api_key.
        vad = get_vad_plugin()
        stt = get_stt_plugin(stt_config, agent_context.ecosystem_id)
        tts = get_tts_plugin(tts_config, agent_context.ecosystem_id)

        # Create LLM that uses ConversationGraphExecutor (full MCP/tool support)
        llm = LaborForgeLLM(agent_context, room_info["session_id"])

        # Get interruption and turn detection settings from config
        allow_interruptions = voice_config.get("allow_interruptions", True)
        min_endpointing_delay = voice_config.get("min_endpointing_delay", 0.5)
        max_endpointing_delay = voice_config.get("max_endpointing_delay", 6.0)

        # 1.5 split: AgentSession owns the pipeline (VAD/STT/LLM/TTS +
        # endpointing); Agent owns identity (instructions / chat_ctx /
        # tools). The system prompt moves from a manually-built
        # ChatContext into ``Agent(instructions=...)`` — the framework
        # injects it as the system message at the head of every turn.
        # TODO(1.5-verify): in some 1.5.x builds the endpointing kwargs
        # moved onto ``TurnHandlingOptions(turn_detection=...)``. Confirm
        # whether ``min_endpointing_delay`` / ``max_endpointing_delay``
        # are still accepted directly on AgentSession or if they need
        # to be wrapped. Same for ``allow_interruptions``.
        session = AgentSession(
            vad=vad,
            stt=stt,
            llm=llm,
            tts=tts,
            allow_interruptions=allow_interruptions,
            min_endpointing_delay=min_endpointing_delay,
            max_endpointing_delay=max_endpointing_delay,
        )

        agent = Agent(instructions=agent_context.system_prompt)

        # AgentSession.start() is async in 1.5 (was sync in 1.0). The
        # canonical option type is ``RoomOptions`` — the older
        # RoomInputOptions/RoomOutputOptions split that this code used
        # initially is deprecated in 1.5.6 and emits a warning.
        #
        # ``audio_input=True`` and ``audio_output=True`` are REQUIRED.
        # In 1.5 both default to NOT_GIVEN (effectively off), which
        # means the session pipeline (Silero VAD -> Deepgram -> LLM ->
        # ElevenLabs) is wired but never sees a single byte of audio
        # from participants and never publishes any of its own —
        # stt_calls/llm_calls/tts_calls stay at 0 indefinitely.
        from livekit.agents.voice import room_io as _room_io
        await session.start(
            agent=agent,
            room=ctx.room,
            room_options=_room_io.RoomOptions(
                audio_input=True,
                audio_output=True,
            ),
        )

        voice_session_metadata = agent_context.get_voice_session_metadata(session_id)
        opening = (
            voice_session_metadata.get("voice_opening")
            if isinstance(voice_session_metadata.get("voice_opening"), dict)
            else {}
        )
        opening_text = str(opening.get("text") or "").strip()
        if opening.get("executed") and opening_text:
            logger.info(
                "[LIVEKIT] Speaking configured opening for session %s on surface %s",
                session_id,
                opening.get("surface"),
            )
            # ``add_to_chat_ctx=False`` is preserved from the 1.0 path —
            # the configured opening is a system-side announcement, not
            # part of the model's running context.
            await session.say(
                opening_text,
                allow_interruptions=bool(opening.get("allow_barge_in", True)),
                add_to_chat_ctx=False,
            )

        # Multi-agent rooms: only the dispatched-as-initiator agent
        # breaks the silence. The other agent waits for incoming audio,
        # runs STT, and responds via the LangGraph executor — same path
        # it would take in a 1:1 conversation. ``add_to_chat_ctx`` defaults
        # to True in 1.5 so the opening shows up in the LLM's running
        # context as well as on the wire.
        multi_agent_opening = room_info.get("opening_prompt")
        if room_info.get("is_initiator") and multi_agent_opening:
            logger.info(
                "[LIVEKIT] Multi-agent initiator %s speaking opening prompt "
                "in session %s",
                agent_context.agent_name,
                session_id,
            )
            await session.say(
                multi_agent_opening,
                allow_interruptions=True,
                add_to_chat_ctx=True,
            )

        logger.info(
            f"AgentSession started for {agent_context.agent_name} "
            f"in ecosystem {agent_context.ecosystem_slug} "
            f"(MCP tools enabled via ConversationGraphExecutor)"
        )

        # Keep the entrypoint alive until the room disconnects. In 1.5
        # ``session.start()`` returns once the pipeline is wired up —
        # the session continues running on background tasks. If the
        # entrypoint returns, the framework treats the job as done and
        # tears the session down, so we have to block here.
        #
        # TODO(1.5-verify): the idiomatic 1.5 wait is probably
        # ``await ctx.room.disconnected_future`` or
        # ``ctx.add_shutdown_callback(...)`` + ``await session.aclose()``.
        # The asyncio.Event pattern below is the conservative fallback —
        # works on every 1.5.x because it just listens for the room
        # event the framework always emits.
        disconnect_event = asyncio.Event()

        def _on_room_disconnected(*_args, **_kwargs):
            disconnect_event.set()

        ctx.room.on("disconnected", _on_room_disconnected)
        try:
            await disconnect_event.wait()
        finally:
            # TODO(1.5-verify): confirm AgentSession exposes ``aclose()``.
            # Some 1.5 builds use ``close()`` (sync) instead. If aclose
            # is missing this raises AttributeError — not catastrophic
            # since the room is already gone, but worth tightening up.
            try:
                await session.aclose()
            except AttributeError:
                close = getattr(session, "close", None)
                if callable(close):
                    close()

        # Log successful session end
        session_logger.session_ended(reason="normal")

    except ValueError as e:
        # Configuration errors (invalid plugins, missing settings)
        logger.error(f"Voice agent configuration error: {e}", exc_info=True)
        session_logger.error("configuration", e, retryable=False)
        session_logger.session_ended(reason="configuration_error")
        raise
    except Exception as e:
        logger.error(f"Voice agent error: {e}", exc_info=True)
        session_logger.error("agent_runtime", e, retryable=False)
        session_logger.session_ended(reason="error")
        raise
    finally:
        agent_context.close()


def main():
    """
    Main entry point for the agent worker.

    Sets up logging, initializes the LiveKit agents framework,
    and starts the worker loop.
    """
    setup_logging()
    logger.info("Starting LiveKit agent worker for LaborForge")

    # Publish the installed SDK surface to Redis so the platform
    # integrity check (running in the API container, where the SDK
    # isn't installed) can verify our agent_worker code matches the
    # actual surface present here. Best-effort — never blocks startup.
    try:
        from modules.livekit.sdk_introspection import publish_sdk_introspection
        publish_sdk_introspection()
    except Exception as exc:  # noqa: BLE001 — must never block worker boot
        logger.warning(
            "[LIVEKIT] SDK introspection publish raised; continuing: %s", exc,
        )

    try:
        from livekit.agents import WorkerOptions, cli

        # The named ``agent_name`` lets the LiveKit Agent Dispatch API
        # explicitly target this worker for multi-agent rooms (the
        # agent-to-agent voice flow). Auto-dispatch (room-name-driven,
        # used by the existing 1:1 path) continues to work for rooms
        # the worker joins as a generic participant — the framework
        # routes both kinds of jobs to the same entrypoint, which uses
        # ``resolve_dispatch_context`` to figure out which agent it
        # should run as.
        worker_options = WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name="laborforge-voice",
            # Disable per-worker CPU-based load gating. The framework's
            # default ``load_fnc`` snapshots ``psutil.cpu_percent``, and in
            # a containerized Python process with our import surface
            # (langchain + mcp + langgraph + sqlalchemy + livekit-agents
            # 1.5 + 5 audio plugins) idle CPU regularly bounces over the
            # default 0.7 prod threshold from GC sweeps, asyncio
            # bookkeeping, and healthcheck probes — with ZERO active
            # sessions. Result: the worker silently rejects every
            # dispatch with "no servers available", indistinguishable
            # from a real outage in the LiveKit logs.
            #
            # CPU% is the wrong signal for voice backpressure anyway —
            # voice load is dominated by concurrent session count, not
            # compute, so a real cap should be ``len(active_sessions) /
            # max_concurrent`` via a custom load_fnc. Until we hit the
            # scale where that matters (100s of concurrent sessions per
            # worker), disable load-based rejection entirely. Fleet
            # capacity is a horizontal-scaling problem (HPA + LiveKit
            # cluster routing), not a per-process self-throttle.
            load_threshold=float("inf"),
        )

        # Run the worker
        cli.run_app(worker_options)

    except ImportError as e:
        logger.error(f"Failed to import livekit-agents: {e}")
        logger.error("Make sure livekit-agents is installed: pip install livekit-agents")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Agent worker failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
