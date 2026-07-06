# Migration Edit – Wake‑Word Defaults

Edit the single default Alembic migration to seed ecosystem‑level wake‑word defaults and allow agent overrides. Keep it idempotent.

## Ecosystem settings JSON
- Merge the following under `settings.voice.wakeword`:
```json
{
  "enabled": false,
  "backend": "oww",
  "language": "en",
  "sensitivity": 0.6,
  "activation_delay": 0.0,
  "timeout": 5.0,
  "buffer_duration": 0.1,
  "webrtc_sensitivity": 3,
  "min_gap_between_recordings": 1.0,
  "min_length_of_recording": 1.0,
  "model_paths": ""
}
```

## Agent settings JSON
- Ensure `agents.settings` exists. Leave `voice.wakeword` empty by default so overrides can be added later via API/UI.

## Notes
- Do not overwrite existing values
- No destructive changes
- If supporting pvporcupine, store its access key using `EcosystemAPIKeyManager` (provider: `pvporcupine`) rather than in JSON










