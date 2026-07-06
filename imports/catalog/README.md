# LaborForge Installation Catalog

This directory contains the modular installation catalog for LaborForge. Components can be installed individually or as pre-configured bundles.

## Directory Structure

```
catalog/
├── index.yaml              # Master catalog index
├── README.md               # This file
│
├── ecosystems/             # Ecosystem packages
│   ├── admin/              # Core admin ecosystem (required)
│   │   └── manifest.yaml
│   ├── laborforge/         # Business-focused ecosystem
│   │   └── manifest.yaml
│   └── the-lofts/          # Social ecosystem
│       └── manifest.yaml
│
├── agents/                 # Standalone agent packages (future)
│   ├── system/             # System agents
│   ├── business/           # Business agents
│   ├── social/             # Social agents
│   └── creative/           # Creative agents
│
├── integrations/           # External service integrations
│   ├── openclaw.yaml       # Autonomous agent runtime
│   ├── elevenlabs.yaml     # Voice synthesis
│   └── federation.yaml     # Multi-instance federation
│
├── system/                 # System configurations (future)
│   ├── providers/          # Provider configs
│   ├── workflows/          # Workflow definitions
│   └── tools/              # Tool definitions
│
└── bundles/                # Pre-configured installation bundles
    ├── minimal/            # Admin only
    │   └── manifest.yaml
    ├── standard/           # Default (admin + laborforge + the-lofts)
    │   └── manifest.yaml
    ├── full/               # Everything including integrations
    │   └── manifest.yaml
    └── consolidated/       # All ecosystems merged into admin
        └── manifest.yaml
```

## Installation Bundles

| Bundle | Ecosystems | Agents | Use Case |
|--------|-----------|--------|----------|
| **minimal** | admin | 16 | Development, testing, resource-constrained |
| **standard** | admin, laborforge, the-lofts | 31 | Production, demos (default) |
| **full** | all + integrations | 34+ | Enterprise, full-featured |
| **consolidated** | admin (merged) | 31 | Simplified single-tenant |

## How It Works

### Current (Manual)

The existing seeder in `modules/seed_complete_database.py` uses `imports/packages/platform/` directly. This catalog is documentation and preparation for the future installer.

### Future (Chat-Based)

An MCP tool will allow chat-based installation:

```
User: Install just the minimal platform
Agent: I'll install the minimal bundle which includes only the admin ecosystem...

User: Add the ElevenLabs voice integration
Agent: Adding ElevenLabs integration. Do you have an API key configured?
```

## Component Types

### Ecosystems

Complete ecosystems with agents, jobs, documents, and social rooms. The admin ecosystem is always required.

### Agents (Future)

Standalone agents that can be added to any ecosystem. Useful for customizing an installation with specific capabilities.

### Integrations

External service integrations that add capabilities:
- **OpenClaw**: Autonomous agents with browser/code execution
- **ElevenLabs**: Voice synthesis
- **Federation**: Multi-instance communication

### System

System-wide configurations for providers, workflows, and tools.

## Manifest Format

Each component has a manifest.yaml with:

```yaml
component_id: ecosystem-admin
component_type: ecosystem
display_name: "Admin Ecosystem"
description: |
  Description of the component...

version: "1.0.0"
category: platform
required: true/false

source: "packages/platform/ecosystems/admin"

provides:
  ecosystem: { ... }
  agents: [ ... ]
  jobs: [ ... ]

requires:
  - other-component-id

install:
  order: 1
  steps: [ ... ]
```

## Relationship to packages/

The `catalog/` directory is metadata and configuration. Actual data lives in:
- `packages/platform/` - Core platform data
- `packages/integrations/` - Integration data

The catalog references these via the `source` field in manifests.
