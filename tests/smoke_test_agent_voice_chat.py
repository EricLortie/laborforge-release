"""Agent-to-agent voice-chat self-test — opt-in; reaches paid TTS/STT + one LLM turn.

The scriptable analog of podcast mode: one agent voice-chats another through the
shipped ``voice_chat_with_agent`` service. The speaker's line is SPOKEN (TTS),
carried as audio, and TRANSCRIBED (STT) before the target hears it; the target
answers via its real LLM; the reply is likewise spoken and transcribed back.
Asserts both audio legs round-trip with usable confidence and that the
conversation is tagged ``modality=voice``.

The canonical run is the Local Coding Agent (#27, the external maintenance
profile) voice-chatting a platform agent — i.e. exactly the path an external
agent exercises via ``voice_chat_with_agent`` over ``/api/external/tools/execute``.

Skip semantics (exit 0):
  - SKIP unless ``LF_VOICE_ROUNDTRIP_LIVE=1`` — this is the one smoke that spends
    provider credit AND runs an LLM turn, so it never runs by default.
  - SKIP when the voice sidecar is unreachable (the ``voice`` compose profile is
    optional) or no suitable target agent exists.

Run (api container):
    docker exec -e LF_VOICE_ROUNDTRIP_LIVE=1 laborforge-dev-api-1 \
        python tests/smoke_test_agent_voice_chat.py
Pick a pair explicitly:
    ... python tests/smoke_test_agent_voice_chat.py --speaker 27 --target-slug the-host
Registered as the ``voice_roundtrip`` safe suite (skips there without the env).
"""
import argparse
import asyncio
import os
import sys

MIN_STT_CONFIDENCE = 0.5  # synthesized speech transcribes near-perfectly; this is a floor


def _skip(msg: str) -> int:
    print(f"[SKIP] {msg}")
    return 0


def _fail(msg: str) -> int:
    print(f"[FAIL] {msg}")
    return 1


def _pick_target(speaker_id: int):
    """Find an active agent other than the speaker to voice-chat with."""
    from modules.database import SessionLocal
    from modules.models import Agent

    db = SessionLocal()
    try:
        agent = (
            db.query(Agent)
            .filter(Agent.is_active.is_(True), Agent.id != speaker_id)
            .order_by(Agent.ecosystem_id, Agent.id)
            .first()
        )
        return (agent.id, agent.slug) if agent else (None, None)
    finally:
        db.close()


async def _run(speaker_id, target_id, target_slug, message) -> int:
    from modules.services.agent_voice_chat_service import voice_chat_with_agent

    res = await voice_chat_with_agent(
        speaker_agent_id=speaker_id,
        target_agent_id=target_id,
        target_agent_slug=target_slug,
        message=message,
    )
    if res.get("status") != "success":
        return _fail(f"voice_chat_with_agent returned: {res}")

    you = res["you_said"]
    reply_heard = res["reply_heard"]
    print(f"[ OK ] speaker heard by target (conf {you['stt_confidence']:.3f}): {you['target_heard']!r}")
    print(f"[ OK ] target replied: {res['reply']!r}")
    print(f"[ OK ] reply heard back (conf {reply_heard['stt_confidence']:.3f}): {reply_heard['transcript']!r}")

    problems = []
    if res.get("modality") != "voice":
        problems.append("conversation not tagged modality=voice")
    if not (you.get("target_heard") or "").strip():
        problems.append("speaker leg transcribed empty")
    if you.get("stt_confidence", 0) < MIN_STT_CONFIDENCE:
        problems.append(f"speaker STT confidence too low: {you.get('stt_confidence')}")
    if not (res.get("reply") or "").strip():
        problems.append("target produced no reply")
    if not (reply_heard.get("transcript") or "").strip():
        problems.append("reply leg transcribed empty")
    if reply_heard.get("stt_confidence", 0) < MIN_STT_CONFIDENCE:
        problems.append(f"reply STT confidence too low: {reply_heard.get('stt_confidence')}")
    if problems:
        return _fail("; ".join(problems))

    print(f"[ OK ] full agent→agent voice round-trip on conversation "
          f"{res['conversation_id']} (ecosystem {res['ecosystem_id']})")
    print("\nSummary: 1 ok, 0 skipped, 0 failed")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Agent-to-agent voice-chat self-test")
    parser.add_argument("--speaker", type=int, default=int(os.environ.get("LF_VOICE_SPEAKER_ID", "27")))
    parser.add_argument("--target-id", type=int, default=None)
    parser.add_argument("--target-slug", type=str, default=None)
    parser.add_argument(
        "--message", type=str,
        default="Quick voice check for our agent-to-agent channel — can you hear me, "
                "and would you reply in one short sentence?",
    )
    args = parser.parse_args()

    if os.environ.get("LF_VOICE_ROUNDTRIP_LIVE") != "1":
        return _skip("set LF_VOICE_ROUNDTRIP_LIVE=1 to run (reaches paid TTS/STT + one LLM turn)")

    import httpx

    sidecar = (os.environ.get("VOICE_SIDECAR_URL") or "http://voice:8088").rstrip("/")
    try:
        health = httpx.get(f"{sidecar}/health", timeout=5.0)
    except Exception as exc:  # noqa: BLE001
        return _skip(f"voice sidecar unreachable at {sidecar} (voice profile off?): {type(exc).__name__}")
    if health.status_code != 200 or (health.json() or {}).get("status") != "healthy":
        return _fail(f"voice sidecar unhealthy: {health.status_code} {health.text[:120]}")

    target_id, target_slug = args.target_id, args.target_slug
    if not target_id and not target_slug:
        target_id, target_slug = _pick_target(args.speaker)
        if not target_id:
            return _skip("no active target agent available to voice-chat")

    target_label = f"#{target_id}" if target_id else target_slug
    print(f"Agent voice-chat self-test: speaker #{args.speaker} → target {target_label}")
    return asyncio.run(_run(args.speaker, target_id, target_slug, args.message))


if __name__ == "__main__":
    sys.exit(main())
