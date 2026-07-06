# Integration Package Template

Integration packages connect LaborForge to external services, runtimes, and platforms.

## Integration Types

| Type | Description | Example |
|------|-------------|---------|
| `local_runtime` | Self-hosted container/service | OpenClaw autonomous agents |
| `managed_service` | Third-party API service | ElevenLabs voice API |
| `a2a_native` | Agent-to-agent protocol | Federation between instances |

## Quick Start

1. Copy this directory:
   ```bash
   cp -r imports/packages/_templates/integration imports/packages/integrations/my-integration
   ```

2. Rename template files:
   ```bash
   cd imports/packages/integrations/my-integration
   mv manifest.json.template manifest.json
   mv provider.yaml.template provider.yaml  # if applicable
   ```

3. Replace placeholders in all files.

## Placeholders

| Placeholder | Description | Examples |
|-------------|-------------|----------|
| `{{PACKAGE_ID}}` | Unique identifier | `slack`, `discord`, `twilio` |
| `{{PACKAGE_NAME}}` | Display name | `Slack Integration` |
| `{{PACKAGE_DESCRIPTION}}` | What this integration provides | |
| `{{AUTHOR}}` | Package author | `LaborForge` |
| `{{CREATED_AT}}` | Creation date | `2026-02-09` |
| `{{PROVIDER_TYPE}}` | Provider category | `local_runtime`, `managed_service`, `a2a_native` |
| `{{INTEGRATION_TYPE}}` | Integration architecture | `local_runtime`, `managed_service`, `a2a_native` |
| `{{GATEWAY_URL}}` | Service endpoint | `http://service:8080` |
| `{{DOCUMENTATION_URL}}` | External docs link | `https://docs.example.com` |

## Directory Structure

```
my-integration/
├── manifest.json           # Package manifest (required)
├── provider.yaml           # Provider configuration (if registering a provider)
├── agents/                 # External agent definitions (optional)
│   ├── index.json
│   └── agent-name.yaml
├── skills/                 # Skills provided by this integration (optional)
│   ├── index.json
│   └── skill-name.yaml
└── README.md               # Integration documentation
```

## Provider Types Explained

### local_runtime
For self-hosted services that run as containers alongside LaborForge:
- Requires container configuration in docker-compose
- Health checks via internal network
- Example: OpenClaw browser automation

### managed_service
For third-party SaaS APIs:
- Requires API key configuration
- External network access
- Example: ElevenLabs, Twilio, SendGrid

### a2a_native
For agent-to-agent communication protocols:
- Peer discovery and trust management
- Federated content sharing
- Example: LaborForge Federation

## Examples

See existing integrations for reference:
- `imports/packages/integrations/openclaw/` - local_runtime
- `imports/packages/integrations/elevenlabs/` - managed_service
- `imports/packages/integrations/federation/` - a2a_native
