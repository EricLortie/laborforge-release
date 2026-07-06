"""Agent-to-agent VOICE exchange — the per-turn primitive behind podcast mode.

This is the scriptable, "internal systems" analog of the LiveKit
``create_agent_conversation_session`` primitive (which needs a media server and
dispatched workers). One exchange:

    speaker text --TTS--> MP3 --transcode--> PCM S16LE 16k --STT--> heard
        --> listener agent replies via its real LLM (graph executor)
    reply --TTS--> MP3 --transcode--> PCM --STT--> heard-back

Both directions go over the real audio pipes (the synth -> "air" -> transcribe
hop is exactly what a browser mic or an inbound phone call would do), and the
conversation is tagged EXPLICITLY as voice chat (``conversation_type=agent-agent``
+ ``conversation_metadata.modality=voice`` + per-message ``content_type=voice``)
so most agents disregard it today but public-chat monitoring / autonomous podcast
mode can key off it later.

Runs in-process in the **api container** — PyAV (MP3->PCM), ``VoiceService`` and
the graph executor all live there. The MCP *discovery* containers must never
import this module, so callers lazy-import it; PyAV itself is imported lazily
inside :func:`_mp3_to_pcm_s16le_16k` for belt-and-suspenders safety.
"""
from __future__ import annotations

import io
import uuid
from typing import Any, Dict, Optional

import logging

logger = logging.getLogger(__name__)

# Cap the text handed to a single TTS call. Long replies still work (the voice
# sidecar splits Deepgram input and ElevenLabs accepts up to 10k), but a podcast
# turn should be a beat, not a monologue — and it keeps the probe cheap/snappy.
MAX_TTS_CHARS = 1500

# Audio is mono PCM S16LE at 16 kHz — the format the STT sidecar expects and the
# rate the browser captures at. Kept in lockstep with VoiceService / the sidecar.
_STT_SAMPLE_RATE = 16000


def _mp3_to_pcm_s16le_16k(mp3: bytes) -> bytes:
    """Decode MP3 -> mono PCM S16LE @ 16 kHz using PyAV (bundles ffmpeg).

    This is the "speaker -> air -> microphone" hop: TTS emits MP3, STT wants
    raw PCM. Imported lazily so MCP discovery containers (no PyAV) can import
    the calling module without pulling in the codec.
    """
    import av  # lazy: only the in-process api path needs the codec

    container = av.open(io.BytesIO(mp3))
    resampler = av.AudioResampler(format="s16", layout="mono", rate=_STT_SAMPLE_RATE)
    out = bytearray()
    for frame in container.decode(audio=0):
        for rframe in resampler.resample(frame):
            out += rframe.to_ndarray().tobytes()
    for rframe in resampler.resample(None):  # flush
        out += rframe.to_ndarray().tobytes()
    return bytes(out)


async def _over_the_air(vs, text: str, speaker_agent_id: Optional[int]) -> Dict[str, Any]:
    """One full audio hop: text -> TTS(speaker voice) -> MP3 -> PCM -> STT.

    Returns ``{spoken, heard, confidence, seconds}``. Raises on pipe failure so
    the caller can attribute which leg broke.
    """
    tts = await vs.generate_tts(text=text[:MAX_TTS_CHARS], agent_id=speaker_agent_id)
    if not tts.get("success"):
        raise RuntimeError(f"TTS failed: {tts.get('error_message') or tts}")
    mp3 = tts.get("audio_data") or b""
    if not mp3:
        raise RuntimeError("TTS returned success but zero audio bytes")

    pcm = _mp3_to_pcm_s16le_16k(mp3)
    stt = await vs.transcribe_audio(pcm, sample_rate=_STT_SAMPLE_RATE)
    if not stt.get("success"):
        raise RuntimeError(f"STT failed: {stt.get('error_message') or stt}")
    return {
        "spoken": text[:MAX_TTS_CHARS],
        "heard": stt.get("transcript", ""),
        "confidence": stt.get("confidence", 0.0),
        "seconds": round(len(pcm) / 2 / _STT_SAMPLE_RATE, 2),
    }


def _record_voice_turn(db, conv_id, src_agent_id, tgt_agent_id, hop: Dict[str, Any]) -> None:
    """Persist a spoken turn with real agent-to-agent attribution + voice tag."""
    from modules.models import Message

    db.add(Message(
        conversation_id=conv_id,
        role="assistant",
        sender_type="agent",
        source_agent_id=src_agent_id,
        target_agent_id=tgt_agent_id,
        content=hop["heard"],
        content_type="voice",
        agent_metadata={
            "spoken": hop["spoken"],
            "heard": hop["heard"],
            "stt_confidence": hop["confidence"],
            "audio_seconds": hop["seconds"],
        },
    ))
    db.commit()


async def voice_chat_with_agent(
    *,
    speaker_agent_id: int,
    message: str,
    target_agent_id: Optional[int] = None,
    target_agent_slug: Optional[str] = None,
    conversation_id: Optional[int] = None,
    activity_category: str = "interactive_chat",
) -> Dict[str, Any]:
    """Speak ``message`` to another agent over the voice channel and hear its reply.

    The exchange happens in the **target agent's** ecosystem (the speaker may be
    a system agent like the Local Coding Agent that cascades in). Both turns go
    through the audio pipes; the target replies via its real LLM.

    Args:
        speaker_agent_id: The calling agent (the voice you speak in).
        message: What the speaker says (will be synthesized).
        target_agent_id / target_agent_slug: Who to voice-chat with.
        conversation_id: Continue an existing voice chat (else a new one is created).
        activity_category: ``interactive_chat`` for a live/driven exchange (default);
            autonomous podcast mode should pass ``agent_to_agent`` so it honours the
            autonomy/quiet gate.

    Returns a dict with ``status`` plus, on success, ``conversation_id``,
    ``ecosystem_id``, ``you_said`` (what the target heard), ``target`` info,
    ``reply`` (the target's text) and ``reply_heard`` (what you heard back).
    """
    from modules.database import SessionLocal
    from modules.database_rls import rls_ecosystem_context
    from modules.models import Agent, Conversation
    from modules.services.agent_resolution_service import resolve_agent_for_action
    from modules.services.voice_service import VoiceService
    from modules.conversations.graph_executor import ConversationGraphExecutor
    from modules.utils.slug_generator import generate_conversation_slug

    if not message or not message.strip():
        return {"status": "error", "error": "message is required"}
    if not target_agent_id and not target_agent_slug and not conversation_id:
        return {"status": "error", "error": "target_agent_id, target_agent_slug, or conversation_id is required"}

    db = SessionLocal()
    try:
        # Resume an existing voice chat, or resolve the target + open one.
        conversation: Optional[Conversation] = None
        if conversation_id:
            conversation = db.query(Conversation).filter(Conversation.id == int(conversation_id)).first()
            if not conversation:
                return {"status": "error", "error": f"conversation {conversation_id} not found"}
            target_agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
            if not target_agent:
                return {"status": "error", "error": "conversation has no target agent"}
        else:
            resolution = resolve_agent_for_action(db, agent_id=target_agent_id, agent_slug=target_agent_slug)
            if not resolution.is_available:
                return resolution.error_response
            target_agent = resolution.agent

        if target_agent.id == speaker_agent_id:
            return {"status": "error", "error": "cannot voice-chat with yourself"}

        eco_id = int(target_agent.ecosystem_id)
        speaker = db.query(Agent).filter(Agent.id == speaker_agent_id).first()
        speaker_name = speaker.name if speaker else f"Agent {speaker_agent_id}"
        vs = VoiceService(ecosystem_id=eco_id, db=db)

        with rls_ecosystem_context(eco_id):
            if conversation is None:
                conversation = Conversation(
                    agent_id=target_agent.id,  # target owns the conversation
                    slug=generate_conversation_slug(),
                    title=f"Voice chat: {speaker_name} ↔ {target_agent.name}",
                    status="active",
                    ecosystem_id=eco_id,
                    conversation_type="agent-agent",
                    langgraph_thread_id=str(uuid.uuid4()),
                    participants=[
                        {"id": speaker_agent_id, "type": "agent", "role": "initiator"},
                        {"id": target_agent.id, "type": "agent", "role": "responder"},
                    ],
                    conversation_metadata={
                        "modality": "voice",
                        "voice_chat": True,
                        "intent": "agent_voice_chat",
                        "participants": [speaker_agent_id, target_agent.id],
                    },
                    access_level="private",
                )
                db.add(conversation)
                db.commit()
                db.refresh(conversation)

            # Leg 1 — the speaker's line, over the air, into the target's ears.
            said = await _over_the_air(vs, message, speaker_agent_id)
            _record_voice_turn(db, conversation.id, speaker_agent_id, target_agent.id, said)

            # The target hears the transcript and replies via its real LLM.
            executor = ConversationGraphExecutor(db)
            reply = ""
            async for chunk in executor.execute_turn(
                conversation=conversation,
                user_message=said["heard"],
                user=None,
                metadata={
                    "content_type": "voice",
                    "modality": "voice",
                    "activity_category": activity_category,
                    "source_agent_id": speaker_agent_id,
                    "target_agent_id": target_agent.id,
                    "voice_chat": True,
                },
            ):
                ctype = chunk.get("type")
                if ctype in ("content", "message"):
                    reply += chunk.get("content", "")
                elif ctype == "error":
                    return {"status": "error", "error": f"target agent error: {chunk.get('content') or chunk}",
                            "conversation_id": conversation.id}
            reply = reply.strip()
            if not reply:
                return {"status": "error",
                        "error": "target produced no reply (activity-gated or provider error?)",
                        "conversation_id": conversation.id}

            # Leg 2 — the target's reply, over the air, back to the speaker.
            heard_back = await _over_the_air(vs, reply, target_agent.id)
            _record_voice_turn(db, conversation.id, target_agent.id, speaker_agent_id, heard_back)

        return {
            "status": "success",
            "conversation_id": conversation.id,
            "ecosystem_id": eco_id,
            "modality": "voice",
            "you_said": {"spoken": said["spoken"], "target_heard": said["heard"],
                         "stt_confidence": said["confidence"], "audio_seconds": said["seconds"]},
            "target": {"id": target_agent.id, "slug": target_agent.slug, "name": target_agent.name},
            "reply": reply,
            "reply_heard": {"transcript": heard_back["heard"], "stt_confidence": heard_back["confidence"],
                            "audio_seconds": heard_back["seconds"]},
        }
    except Exception as e:  # noqa: BLE001 — surface a structured error to the tool caller
        logger.error("[VOICE_CHAT] agent voice exchange failed: %s", e, exc_info=True)
        return {"status": "error", "error": str(e)}
    finally:
        db.close()
