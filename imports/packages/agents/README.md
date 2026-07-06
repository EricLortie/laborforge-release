# Agent Packages

Standalone agent packages that can be installed into any ecosystem.

## Overview

Agent packages enable granular agent management:
- **Install individual agents** without full ecosystem bundles
- **Reuse agents** across multiple ecosystems
- **Version agents independently** from ecosystems
- **Share and distribute** agents as standalone packages

## Directory Structure

```
agents/
├── researcher/              # Research analyst agent
│   ├── manifest.json        # Package manifest
│   ├── agent.yaml           # Agent configuration
│   ├── files/               # Optional package-local assets (avatars, etc.)
│   └── README.md            # Package documentation
├── summarizer/              # Conversation analysis agent
│   ├── manifest.json
│   ├── agent.yaml
│   ├── files/
│   └── README.md
└── README.md                # This file
```

## Available Agents

| Package ID | Agent | Description |
|------------|-------|-------------|
| `researcher` | Researcher | Multi-source research analyst with web search and knowledge synthesis |
| `summarizer` | Summarizer | Conversation analyst and triage engine for quality monitoring |

## Creating New Agent Packages

1. Copy the template:
   ```bash
   cp -r imports/packages/_templates/agent imports/packages/agents/my-agent
   ```

2. Update the manifest and agent config files

3. Test the package:
   ```bash
   # Python validation
   python -c "
   from modules.import_package.reader import AgentPackageReader
   reader = AgentPackageReader('imports/packages/agents/my-agent')
   errors = reader.validate()
   print('Valid!' if not errors else errors)
   "
   ```

## Installation

### Via Seeding

Agent packages in this directory are automatically discovered during seeding.
To include an agent in seeding:

1. Ensure the package is in `imports/packages/agents/`
2. Run seeding: `docker exec laborforge-dev-api-1 python -m modules.seed_complete_database`

### Via CLI (Coming Soon)

```bash
laborforge agent install researcher --ecosystem laborforge
```

### Via API (Coming Soon)

```bash
curl -X POST http://localhost:8000/api/packages/install \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"package_id": "researcher", "target_ecosystem": "laborforge"}'
```

## Package Manifest Schema

```json
{
  "format_version": "1.0",
  "package_id": "my-agent",
  "package_type": "agent",
  "display_name": "My Agent",
  "description": "What this agent does",
  "version": "1.0.0",

  "agent_slug": "my-agent",
  "agent_name": "My Agent",

  "target_ecosystem": "admin",
  "is_platform_agent": false,

  "requires": ["platform"],
  "required_mcp_servers": ["content", "memory"],

  "capabilities": ["research", "analysis"],

  "includes_files": false,

  "tags": ["agent", "my-agent"]
}
```

## Agent Configuration Schema

See `imports/CLAUDE.md` for full agent YAML schema documentation.

Key fields:
- `name`, `slug`, `email` - Identity
- `persona` - Brief personality (1-3 sentences)
- `instructions` - System prompt (500-2000 chars)
- `capabilities` - Semantic tags
- `tools` - Explicit tool access
- `access_policy` - Visibility and chat settings
- `avatar_file` - Optional package-local avatar path (recommended: `files/avatar.png`)
- `avatar_url` - External URL, or relative file path for backward compatibility

### Package-Local Files Convention

To ship files with an agent package:

1. Put files under `files/` in the package directory.
2. Set `avatar_file` in `agent.yaml` (preferred), for example:

```yaml
avatar_enabled: true
avatar_file: files/avatar.png
```

During seed import, package-local image files are uploaded into ecosystem storage and
the agent's `avatar_url` is set to the hosted `/api/images/...` URL.

## Migration from Ecosystem Bundles

To extract an agent from an ecosystem bundle to a standalone package:

1. Copy the agent YAML from `ecosystems/{eco}/agents/{agent}.yaml`
2. Create manifest.json with agent metadata
3. Set `provider` and `model` to `null` for ecosystem inheritance
4. Update `ecosystem_name` to the target ecosystem

The agent can then be installed into any ecosystem while maintaining
a single source of truth for its configuration.

## License

MIT License - See LICENSE file in repository root.
