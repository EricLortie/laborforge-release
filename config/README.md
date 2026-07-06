# Configuration: `config/`

This folder contains local configuration used by the app and development tooling.

## Key files

- `api_keys.yaml`
  - Local provider keys and endpoints (gitignored)
  - Template lives at `api_keys_template.yaml`
- `settings.yaml`
  - Baseline settings and defaults
- `conversation_patterns/`
  - Conversation pattern presets (e.g., group / supervised group)
- `tools/`
  - Example tool registry configurations and related config

## Notes

- Do not commit real secrets. `config/api_keys.yaml` is expected to stay untracked.
- Avoid hardcoding provider/model names in code; resolve dynamically via the app’s configuration system.

