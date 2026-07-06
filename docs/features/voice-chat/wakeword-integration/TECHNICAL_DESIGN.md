# Technical Design – Wake‑Word Support (Ecosystem Default + Agent Override)

## Upstream libraries
- STT engine & wake‑word/VAD: RealtimeSTT – https://github.com/KoljaB/RealtimeSTT
- TTS engine: RealtimeTTS – https://github.com/KoljaB/RealtimeTTS

## Configuration model (cascading)
Ecosystem defaults with agent overrides; resolved server‑side:
- voice.wakeword.enabled: bool (default: false)
- voice.wakeword.backend: 'oww' | 'pvporcupine' (default: 'oww')
- voice.wakeword.language: str (default: 'en')
- voice.wakeword.sensitivity: float (0.0‑1.0; default: 0.6)
- voice.wakeword.activation_delay: float (s; default: 0.0)
- voice.wakeword.timeout: float (s; default: 5.0)
- voice.wakeword.buffer_duration: float (s; default: 0.1)
- voice.wakeword.model_paths: str (comma‑separated paths for OWW models)
- voice.wakeword.webrtc_sensitivity: int (0‑3)
- voice.wakeword.min_gap_between_recordings: float (s; default: 1.0)
- voice.wakeword.min_length_of_recording: float (s; default: 1.0)
- Optional provider key if pvporcupine requires it: stored via EcosystemAPIKeyManager under provider pvporcupine (not in sidecar env)

## Resolution
Order: Agent.settings → Ecosystem.settings → hard defaults. Expose a resolved block to the sidecar.

## API additions (internal)
- GET /api/internal/voice/resolved-settings?ecosystem_id&agent_id
  - Auth: Bearer JWT signed with VOICE_SIDECAR_JWT_SECRET
  - Returns: { voice: { wakeword: { ...resolved fields... } } }
- Reuse existing GET /api/internal/voice/provider-key?provider=... for pvporcupine key if needed

## Sidecar behavior
- On init/first use: fetch resolved settings using the JWT presented with the request
- If enabled:
  - Construct AudioToTextRecorder with the resolved parameters:
    - wakeword_backend, openwakeword_model_paths, wake_words (if used), sensitivity, buffer, timeouts, webrtc_sensitivity, language, etc.
    - If backend=='pvporcupine', fetch the provider key from main API (no secrets in sidecar)
- Events to emit (over WS/API as needed): listening, wakeword_detected, recording_started, transcription_partial, transcription_final

## Frontend
- Inline voice panel:
  - “Listen (wake word)” toggle
  - Status chips for listening/detected/recording/transcribing
  - Settings panel: read‑only view of resolved wake‑word config (optional UI to edit later)

## Security & keys
- No keys in sidecar. All secrets are fetched through /api/internal/voice/provider-key using the JWT signed by the shared secret.
- Sidecar never exposes keys; only uses them in‑process.

## Observability
- Sidecar logs wake‑word lifecycle with ecosystem_id/agent_id. Redact keys.
- Health endpoint can report whether models/backend loaded successfully.










