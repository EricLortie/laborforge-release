"""LiveKit voice end-to-end smoke test.

Programmatically:

1. Mints a LiveKit participant token (via ``LiveKitTokenService``) for a
   user-style participant joining the standard 1:1 room name pattern
   ``{ecosystem_slug}:{agent_slug}:{session_id}``. The framework
   auto-dispatches a worker into that room.

2. Generates a short utterance by calling the voice sidecar's ``/tts``
   endpoint (which uses the platform's real ElevenLabs key, decrypted
   via ``UnifiedCredentialService``). Decodes MP3 -> PCM s16le @ 48kHz
   mono via ffmpeg.

3. Connects to the LiveKit room as the participant, publishes the PCM
   audio as a microphone-style track, and listens for any incoming
   audio track from the agent worker.

4. Captures received agent audio to ``/tmp/agent_response.wav`` so the
   user can listen / pipe to STT to confirm the round trip.

Designed to run inside the livekit-agents container which has the
``livekit`` (RTC) SDK + ffmpeg + Deepgram/ElevenLabs creds reachable.

Usage:
    docker exec -it laborforge-dev-livekit-agents-1 \
        python -m scripts.voice.livekit_audio_smoke \
        --ecosystem admin --agent auditor \
        --prompt "Hello, can you tell me what time it is?"
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import secrets
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import Optional

logger = logging.getLogger("livekit_audio_smoke")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


# Audio format for LiveKit publishing.
SAMPLE_RATE = 48_000  # LiveKit standard
NUM_CHANNELS = 1
SAMPLES_PER_FRAME = 480  # 10ms frames @ 48kHz


def _get_voice_jwt(ecosystem_id: int) -> str:
    """Mint a short-lived JWT for the voice sidecar / internal-voice endpoint.

    Same pattern as ``modules/services/voice_service.py::_create_sidecar_jwt``
    and the worker's ``_resolve_provider_api_key``.
    """
    import jwt as _jwt
    secret = os.environ.get("VOICE_SIDECAR_JWT_SECRET") or os.environ.get(
        "INTERNAL_SERVICE_JWT_SECRET"
    )
    if not secret:
        raise RuntimeError(
            "Neither VOICE_SIDECAR_JWT_SECRET nor INTERNAL_SERVICE_JWT_SECRET "
            "is set. Run inside the livekit-agents container."
        )
    payload = {
        "ecosystem_id": ecosystem_id,
        "scopes": ["tts", "stt"],
        "exp": int(time.time()) + 60,
        "iat": int(time.time()),
    }
    token = _jwt.encode(payload, secret, algorithm="HS256")
    if isinstance(token, bytes):
        token = token.decode("utf-8")
    return token


def _resolve_voice_id(ecosystem_id: int) -> str:
    """Look up the configured ElevenLabs voice_id for this ecosystem.

    Falls back to a known-good ElevenLabs preset voice if nothing is
    configured. Lookup goes through cascading_config the same way the
    voice worker does.
    """
    try:
        from modules.database import SessionLocal
        from modules.cascading_config import CascadingConfigManager
        db = SessionLocal()
        try:
            mgr = CascadingConfigManager(db)
            settings = mgr.get_all_settings_for_ecosystem(ecosystem_id)
            voice_config = settings.get("voice_config", {}) or {}
            voice_id = voice_config.get("default_voice_id")
            if voice_id:
                return voice_id
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Voice ID lookup failed (%s); using ElevenLabs default", exc)
    return "21m00Tcm4TlvDq8ikWAM"  # "Rachel" — ElevenLabs preset


def _synthesize_via_sidecar(
    text: str, ecosystem_id: int, voice_id: str,
) -> bytes:
    """POST to the voice sidecar's /tts endpoint, return raw MP3 bytes."""
    import httpx
    sidecar_url = os.environ.get("VOICE_SIDECAR_URL", "http://voice:8088")
    token = _get_voice_jwt(ecosystem_id)
    logger.info("[TTS] Calling %s/tts (voice_id=%s, %d chars)",
                sidecar_url, voice_id, len(text))
    resp = httpx.post(
        f"{sidecar_url}/tts",
        json={"text": text, "voice_id": voice_id, "language": "en"},
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    )
    resp.raise_for_status()
    audio_bytes = resp.content
    logger.info("[TTS] Received %d bytes of MP3", len(audio_bytes))
    return audio_bytes


def _decode_mp3_to_pcm(mp3_bytes: bytes) -> bytes:
    """ffmpeg: MP3 -> PCM s16le mono @ 48kHz. Returns raw PCM bytes."""
    proc = subprocess.run(
        [
            "ffmpeg", "-loglevel", "error",
            "-i", "pipe:0",
            "-f", "s16le",
            "-ar", str(SAMPLE_RATE),
            "-ac", str(NUM_CHANNELS),
            "pipe:1",
        ],
        input=mp3_bytes,
        capture_output=True,
        check=True,
    )
    pcm = proc.stdout
    duration_s = len(pcm) / (SAMPLE_RATE * NUM_CHANNELS * 2)
    logger.info("[TTS] Decoded to %d bytes PCM (%.2fs of audio)",
                len(pcm), duration_s)
    return pcm


async def _publish_pcm(room, pcm_bytes: bytes) -> None:
    """Publish PCM audio as a microphone track to the room."""
    from livekit import rtc

    source = rtc.AudioSource(SAMPLE_RATE, NUM_CHANNELS)
    track = rtc.LocalAudioTrack.create_audio_track("smoke-mic", source)
    options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
    publication = await room.local_participant.publish_track(track, options)
    logger.info("[PUBLISH] Local audio track published: sid=%s", publication.sid)

    # Push PCM frames at real-time pace (10ms frames @ 48kHz = 480 samples each)
    bytes_per_frame = SAMPLES_PER_FRAME * NUM_CHANNELS * 2  # s16le
    total_frames = len(pcm_bytes) // bytes_per_frame
    logger.info("[PUBLISH] Streaming %d frames (%.2fs) ...",
                total_frames, total_frames * SAMPLES_PER_FRAME / SAMPLE_RATE)

    for i in range(total_frames):
        chunk = pcm_bytes[i * bytes_per_frame : (i + 1) * bytes_per_frame]
        frame = rtc.AudioFrame(
            data=chunk,
            sample_rate=SAMPLE_RATE,
            num_channels=NUM_CHANNELS,
            samples_per_channel=SAMPLES_PER_FRAME,
        )
        await source.capture_frame(frame)
        # Pacing: don't flood — match real-time playback rate.
        await asyncio.sleep(SAMPLES_PER_FRAME / SAMPLE_RATE)

    logger.info("[PUBLISH] Finished streaming local audio")


async def _capture_remote_audio(
    room, output_wav: Path, capture_seconds: float,
) -> int:
    """Subscribe to all remote audio tracks; write PCM to ``output_wav``.

    Returns the number of frames captured.
    """
    from livekit import rtc

    captured_frames = 0
    received_pcm = bytearray()
    capture_done = asyncio.Event()

    async def _consume_track(audio_stream: rtc.AudioStream) -> None:
        nonlocal captured_frames
        async for event in audio_stream:
            frame = event.frame
            received_pcm.extend(bytes(frame.data))
            captured_frames += 1
            if captured_frames % 100 == 0:
                logger.info("[RECV] %d frames received (%.2fs)",
                            captured_frames,
                            captured_frames * SAMPLES_PER_FRAME / SAMPLE_RATE)

    @room.on("track_subscribed")
    def _on_subscribed(track, publication, participant):
        if track.kind != rtc.TrackKind.KIND_AUDIO:
            return
        logger.info("[RECV] Subscribed to remote audio track from %s (sid=%s)",
                    participant.identity, publication.sid)
        # Resample to our SAMPLE_RATE/NUM_CHANNELS so the WAV writes cleanly.
        audio_stream = rtc.AudioStream(
            track,
            sample_rate=SAMPLE_RATE,
            num_channels=NUM_CHANNELS,
        )
        asyncio.create_task(_consume_track(audio_stream))

    logger.info("[RECV] Listening for %s for remote audio ...", capture_seconds)
    try:
        await asyncio.wait_for(capture_done.wait(), timeout=capture_seconds)
    except asyncio.TimeoutError:
        logger.info("[RECV] Capture window elapsed")

    if received_pcm:
        with wave.open(str(output_wav), "wb") as wf:
            wf.setnchannels(NUM_CHANNELS)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(bytes(received_pcm))
        logger.info("[RECV] Wrote %d bytes (%.2fs) to %s",
                    len(received_pcm),
                    len(received_pcm) / (SAMPLE_RATE * NUM_CHANNELS * 2),
                    output_wav)
    else:
        logger.warning("[RECV] No remote audio received")

    return captured_frames


async def _dispatch_agent_into_room(
    room_name: str,
    ecosystem_slug: str,
    agent_slug: str,
    session_id: str,
) -> None:
    """Use the LiveKit Agent Dispatch API to send our worker into the
    smoke client's room. The worker is registered with
    ``agent_name="laborforge-voice"`` (see modules/livekit/agent_worker.py
    main()), which means auto-dispatch DOESN'T fire when a participant
    joins. We have to explicitly request dispatch.

    Same metadata shape the multi-agent path uses
    (modules/livekit/room_manager._dispatch_agent_workers); ``is_initiator``
    is False so the worker waits for our audio rather than speaking first.
    """
    import json as _json
    from livekit import api as _lk_api

    livekit_url = os.environ.get("LIVEKIT_URL", "ws://livekit:7880")
    api_key = os.environ.get("LIVEKIT_API_KEY")
    api_secret = os.environ.get("LIVEKIT_API_SECRET")
    if not api_key or not api_secret:
        raise RuntimeError("LIVEKIT_API_KEY / LIVEKIT_API_SECRET must be set")

    metadata = _json.dumps({
        "ecosystem_slug": ecosystem_slug,
        "agent_slug": agent_slug,
        "session_id": session_id,
        "is_initiator": False,
        "opening_prompt": None,
    })

    async with _lk_api.LiveKitAPI(livekit_url, api_key, api_secret) as lk:
        request = _lk_api.CreateAgentDispatchRequest(
            agent_name="laborforge-voice",
            room=room_name,
            metadata=metadata,
        )
        result = await lk.agent_dispatch.create_dispatch(request)
        logger.info("[DISPATCH] Agent dispatched: id=%s room=%s",
                    getattr(result, "id", "?"), room_name)


async def run(args) -> int:
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent
    from modules.livekit.token_service import LiveKitTokenService

    db = SessionLocal()
    try:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == args.ecosystem).first()
        if not eco:
            logger.error("Ecosystem not found: %s", args.ecosystem)
            return 2
        agent = db.query(Agent).filter(
            Agent.ecosystem_id == eco.id, Agent.slug == args.agent
        ).first()
        if not agent:
            logger.error("Agent %s not found in ecosystem %s", args.agent, args.ecosystem)
            return 2

        ecosystem_id = eco.id
        ecosystem_slug = eco.slug
        agent_slug = agent.slug
        logger.info("[CTX] ecosystem=%s (id=%s) agent=%s (id=%s, enabled=%s)",
                    ecosystem_slug, ecosystem_id, agent_slug, agent.id, agent.enabled)
    finally:
        db.close()

    # Room name following the 1:1 auto-dispatch convention.
    session_id = f"smoke_{secrets.token_urlsafe(8)}"
    room_name = f"{ecosystem_slug}:{agent_slug}:{session_id}"
    logger.info("[ROOM] %s", room_name)

    # Mint a participant token.
    token_service = LiveKitTokenService()
    token = token_service.create_participant_token(
        room_name=room_name,
        participant_identity="smoke-test-user",
        participant_name="Smoke Test User",
        can_publish=True,
        can_subscribe=True,
    )
    livekit_url = token_service.get_internal_url()
    logger.info("[TOKEN] minted, livekit_url=%s", livekit_url)

    # Synthesize the prompt audio.
    voice_id = args.voice_id or _resolve_voice_id(ecosystem_id)
    mp3_bytes = _synthesize_via_sidecar(args.prompt, ecosystem_id, voice_id)
    pcm_bytes = _decode_mp3_to_pcm(mp3_bytes)

    # Connect + publish + capture.
    from livekit import rtc

    room = rtc.Room()

    # Track agent join so we don't publish into an empty room.
    agent_joined = asyncio.Event()

    @room.on("participant_connected")
    def _on_join(participant):
        logger.info("[ROOM] participant_connected: %s", participant.identity)
        # The framework names agent participants `agent-<job_id>`.
        if participant.identity.startswith("agent-"):
            agent_joined.set()

    @room.on("participant_disconnected")
    def _on_leave(participant):
        logger.info("[ROOM] participant_disconnected: %s", participant.identity)

    logger.info("[ROOM] connecting ...")
    await room.connect(livekit_url, token)
    logger.info("[ROOM] connected, identity=%s sid=%s",
                room.local_participant.identity, room.local_participant.sid)

    output_wav = Path(args.output_wav)

    # Explicitly dispatch the agent worker into this room. The worker is
    # registered with agent_name=laborforge-voice so auto-dispatch
    # doesn't fire — the framework only invokes it on explicit
    # CreateAgentDispatchRequest.
    await _dispatch_agent_into_room(
        room_name=room_name,
        ecosystem_slug=ecosystem_slug,
        agent_slug=agent_slug,
        session_id=session_id,
    )

    # Start capture task NOW so we don't miss the agent's first response.
    capture_task = asyncio.create_task(
        _capture_remote_audio(room, output_wav, args.capture_seconds)
    )

    # Wait for the agent to actually join + its session to come up.
    # Worker startup (process init + plugin init + session.start) takes
    # ~25s in cold containers — publishing audio before the agent's
    # AgentSession is listening means the audio just gets dropped.
    logger.info("[WAIT] Waiting up to %ss for agent participant ...",
                args.agent_join_timeout)
    try:
        await asyncio.wait_for(
            agent_joined.wait(), timeout=args.agent_join_timeout)
        logger.info("[WAIT] Agent joined.")
    except asyncio.TimeoutError:
        logger.warning(
            "[WAIT] Timed out waiting for agent. Publishing anyway.")

    # Give the agent's pipeline a moment to fully start subscribing
    # *after* it joins (track subscription happens shortly after
    # participant_connected fires).
    await asyncio.sleep(args.post_join_delay)

    await _publish_pcm(room, pcm_bytes)

    # After publishing, keep the room alive for the rest of the capture window.
    await capture_task

    logger.info("[ROOM] disconnecting ...")
    await room.disconnect()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ecosystem", default="admin",
                        help="Ecosystem slug (default: admin)")
    parser.add_argument("--agent", default="auditor",
                        help="Agent slug (default: auditor)")
    parser.add_argument("--prompt", default="Hello, can you tell me what time it is?",
                        help="Text the smoke client will speak.")
    parser.add_argument("--voice-id", default=None,
                        help="ElevenLabs voice_id (default: ecosystem voice config)")
    parser.add_argument("--capture-seconds", type=float, default=45.0,
                        help="How long to wait for the agent's audio response")
    parser.add_argument("--agent-join-timeout", type=float, default=40.0,
                        help="Seconds to wait for the dispatched agent to join")
    parser.add_argument("--post-join-delay", type=float, default=2.0,
                        help="Seconds to wait after agent joins before publishing")
    parser.add_argument("--output-wav", default="/tmp/agent_response.wav",
                        help="Where to write captured agent audio")
    args = parser.parse_args()

    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        logger.warning("Interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())
