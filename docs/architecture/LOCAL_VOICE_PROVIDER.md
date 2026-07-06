# Local Voice Provider — free/offline TTS + STT via LocalAI

**Status:** Implemented (Whisper STT + Piper TTS round-trip verified, $0, no keys)
**Related:** [LOCAL_IMAGE_GENERATION.md](LOCAL_IMAGE_GENERATION.md) (the sibling pattern),
`modules/local_models_overlay.py`, `modules/livekit/agent_worker.py`,
`modules/voice_sidecar/app.py`, `scripts/setup_local_voice.py`

## Purpose

Give the platform a **free, offline voice option** the way text runs on Ollama
and images on LocalAI. **Additive** — production/launch keep ElevenLabs (TTS) +
Deepgram (STT); local voice is the local-mode/opt-in path, selected through the
existing cascade.

## Voice is three layers, not one

| Layer | Role | Cloud default | Local |
|---|---|---|---|
| **Transport** | real-time audio (WebRTC, VAD) | **LiveKit** (already local in Docker) | LiveKit |
| **STT** (ears) | speech → text | Deepgram | **Whisper** (LocalAI) |
| **TTS** (voice) | text → speech | ElevenLabs | **Piper** (LocalAI) |

LiveKit *moves* audio; ElevenLabs *makes* it — not alternatives. A seeded
ElevenLabs `voice_id` is a TTS identity for the cloud path; local mode ignores it.

## Design — "OpenAI-compatible at a local base_url"

The same move that powers local images: point an OpenAI-compatible client at a
**local** `base_url` (LocalAI) instead of the cloud. LocalAI serves
`/v1/audio/speech` (Piper) and `/v1/audio/transcriptions` (Whisper).

Two voice paths, both wired:
- **LiveKit realtime** (`agent_worker.py`): an `openai_compatible` STT/TTS branch
  that builds `openai.STT/TTS(base_url=..., api_key="not-required", model=...)`.
- **Sidecar / traditional** (`voice_sidecar/app.py` + `voice_service.py`) — the
  path the agent↔agent `voice_chat_with_agent` tool actually uses: `/tts`+`/stt`
  `openai_compatible` branches call LocalAI directly. Returns **WAV** (Piper's
  output format).

The bridge is plain config: `modules/local_models_overlay.py` `apply_to_voice_config()`
rewrites `voice_config` in local mode (`tts_plugin`/`stt_plugin = openai_compatible`,
the model ids, and `base_url`). The voice containers read `voice_config` from the
DB, so no credential-endpoint surgery is needed (LocalAI ignores the api key).
The capability layers (`audio_generation`/`audio_transcription` →
`openai_compatible`) are routed by the merged audio overlay (#1418); this work
adds the path-wiring half on top.

Defaults (env-overridable via `LF_LOCAL_MODELS_AUDIO_TTS_MODEL` / `_STT_MODEL`):
**`vits-piper-en_US-amy-sherpa`** (Piper, CPU-light) + **`whisper-small`**.

## Installing the LocalAI voice models — use the helper

```
python scripts/setup_local_voice.py --smoke
```

Do **not** install Piper by hand via the gallery — three non-obvious things break:

1. **The `localai/localai` image has no `bzip2`.** It downloads the sherpa Piper
   voice `.tar.bz2` but can never extract it, so the model dir is never created
   and TTS 500s. The helper extracts on the **host** (Python's `bz2`) into the
   bind-mounted `/models`.
2. **The gallery auto-config references lexicon/voices/dict files a Piper voice
   doesn't ship**, crashing the sherpa-onnx engine. The helper writes a clean
   minimal config (onnx + `tokens.txt` + `espeak-ng-data`).
3. **LocalAI auto-targets the GPU** (`n_gpu_layers=99999999`); on a CPU box the
   `sherpa-onnx` backend crashes. The helper pins `backend: cpu-sherpa-onnx`.

Whisper STT installs fine via the gallery (no archive). The gallery apply API is
`POST :18080/models/apply {"id": "<model>"}`; the `local-ai` CLI is not on PATH.

## Verification

- **Engine roundtrip** (`scripts/setup_local_voice.py --smoke`): Piper TTS →
  Whisper STT → exact transcript, $0, no keys. **PASS.**
- **Overlay unit tests**: `tests/unit/voice/test_local_voice_overlay.py` (real ids,
  voice_config bridge, cloud path untouched).
- **Full platform e2e** (after rebuilding the `voice` + `livekit-agents`
  containers): an agent↔agent voice exchange in a local-mode ecosystem →
  Piper → Whisper → Ollama → reply, cost $0.

## Caveats

- Local Whisper STT is genuinely good; **Piper TTS is serviceable, not
  ElevenLabs-premium.**
- The LiveKit `openai.TTS` plugin's response-format expectations vs LocalAI's WAV
  output is worth confirming once the livekit-agents container is rebuilt; the
  sidecar path handles WAV explicitly.
- Heavier/nicer local TTS (XTTS, GPU) and a per-agent local-voice mapping are
  future work; voice cloning has no local equivalent.
