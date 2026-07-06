# Implementation Plan – Wake‑Word Support

## 1) Migration (single default migration edit)
- Merge idempotent defaults under ecosystems.settings.voice.wakeword
  - enabled=false, backend='oww', sensitivity=0.6, timeout=5.0, buffer_duration=0.1, etc.
- Ensure agents.settings exists (JSON) allowing overrides; leave empty by default
- If pvporcupine is supported, allow storing its access key via EcosystemAPIKeyManager under provider 'pvporcupine'

## 2) Backend (API)
- Add resolver that returns resolved voice settings for a given ecosystem/agent
- Internal endpoint (JWT) `/api/internal/voice/resolved-settings?ecosystem_id&agent_id`
- Reuse `/api/internal/voice/provider-key` to fetch pvporcupine key when needed

## 3) Sidecar
- On first request, fetch resolved settings
- If wake‑word enabled, construct RealtimeSTT AudioToTextRecorder with resolved parameters
- If backend=='pvporcupine', fetch key via internal endpoint before initializing
- Emit status events; return finalized transcription when recorder ends a segment

## 4) Frontend
- Chat voice footer: add “Listen (wake word)” toggle; show listening/detected/recording/transcribing chips
- Settings panel: display resolved wake‑word configuration (read‑only for MVP)

## 5) Testing
- Ecosystem default only, agent override, and disabled paths
- Missing models/key → clear 4xx/5xx with actionable detail
- Reduced‑motion and resource usage sanity (no CPU runaway)

## 6) Rollout
- Document feature flags/defaults
- No sidecar secrets required; keys pulled from API at runtime
- Keep image size lean (optional pvporcupine and OWW models via volume)










