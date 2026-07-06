# LaborForge Imports Directory

This directory contains all the data files used to seed the LaborForge database.

## ⚠️ IMPORTANT: CSV Files Are Deprecated

**All CSV files are deprecated and should not be used.** Files prefixed with `DELETE_` are old CSV files that should be removed.

## Current Import Strategy

The system now uses **YAML-based seeding** exclusively:

### Ecosystem Data Structure
```
imports/
├── system/                    # System-level configurations
│   ├── provider_configs.yaml  # LLM provider configurations
│   ├── tools.yaml            # Tool registry
│   ├── file_storage_providers.yaml
│   ├── vector_providers.yaml
│   ├── voice_providers.yaml
│   └── oauth2_defaults.yaml
├── ecosystems/               # Ecosystem-specific data
│   ├── admin/               # Admin ecosystem
│   │   ├── ecosystem.yaml   # Ecosystem configuration
│   │   ├── users.yaml       # Users and memberships
│   │   ├── agents.yaml      # Agents configuration
│   │   └── ecosystem_tools.yaml
│   ├── laborforge/          # LaborForge ecosystem
│   │   ├── ecosystem.yaml
│   │   ├── users.yaml
│   │   ├── agents.yaml
│   │   └── ecosystem_tools.yaml
│   └── [other-ecosystems]/
└── test_data/               # Test data (deprecated)
```

## What Gets Imported

### 1. System Configurations
- **Provider Configs**: LLM providers (OpenAI, Anthropic, Google, etc.)
- **Tools**: Available tools and their configurations
- **Storage Providers**: File storage configurations
- **Vector Providers**: Vector database configurations
- **Voice Providers**: Voice/TTS configurations
- **OAuth2 Defaults**: Authentication configurations

### 2. Ecosystem Data
- **Ecosystem Settings**: Basic ecosystem configuration
- **Users**: User accounts and ecosystem memberships
- **Agents**: Agent configurations and capabilities
- **Ecosystem Tools**: Tool assignments per ecosystem

### 3. Documents
- **System Docs**: Documentation files for system agents
- **Ecosystem Docs**: Documentation files for specific ecosystems

## Migration from CSV

If you have existing CSV files:

1. **Don't use them** - they are deprecated
2. **Convert to YAML** - use the YAML format instead
3. **Remove DELETE_ files** - clean up old CSV files
4. **Update seeding scripts** - ensure they use YAML imports

## YAML Format Examples

### Ecosystem Configuration
```yaml
name: "Admin Ecosystem"
slug: "admin"
description: "System administration ecosystem"
settings:
  theme: "dark"
  features:
    - "admin_panel"
    - "user_management"
```

### User Configuration
```yaml
users:
  - email: "admin@laborforge.com"
    name: "System Administrator"
    role: "admin"
    is_active: true
    is_superuser: true
```

### Agent Configuration
```yaml
agents:
  - name: "Admin Agent"
    slug: "admin-agent"
    persona: "System administrator agent"
    instructions: "You are responsible for system administration..."
    provider: "openai"
    model: "gpt-4"
    tools:
      - "system_info"
      - "user_management"
```

## Running the Seeder

The seeder automatically uses YAML files:

```python
from modules.seed_complete_database import seed_complete_database
seed_complete_database()
```

This will:
1. Import all YAML configurations
2. Create ecosystems, users, and agents
3. Configure tools and providers
4. Set up cascading configurations
5. Seed the tool registry

## Troubleshooting

### CSV Import Errors
If you see CSV-related errors:
- Ensure you're using the latest version of the seeder
- Check that CSV files are not being referenced
- Verify YAML files are properly formatted

### Missing Data
If data is missing after seeding:
- Check YAML file syntax
- Verify file paths in the imports directory
- Check logs for specific import errors

### Provider Configuration Issues
If providers aren't working:
- Verify `system/provider_configs.yaml` is properly formatted
- Check that API keys are configured in `config/api_keys.yaml`
- Ensure provider settings match expected format

## LLM Priority System Configuration

The platform uses a priority-based LLM concurrency system to ensure interactive user chat always gets resources first, even when background tasks are running. This is critical for local Ollama deployments.

### Priority Levels

| Level | Name | Slot % | Use Cases |
|-------|------|--------|-----------|
| 1 | CRITICAL | 60% | Interactive chat, voice |
| 2 | HIGH | 20% | Email responses, urgent notifications |
| 3 | NORMAL | 15% | Scheduled tasks, agent check-ins |
| 4 | LOW | 5% | RAG vectorization, memory extraction |
| 5 | DEFERRED | 0% | Analytics (opportunistic only) |

### Environment Variables

Set these in `docker/.env` or `docker-compose.dev.yml`:

```bash
# Enable local Ollama mode with conservative concurrency
LOCAL_OLLAMA_MODE=true
LOCAL_CONCURRENCY_PROFILE=conservative  # or: balanced, aggressive, cloud

# Optional: Override priority slot percentages
LLM_PRIORITY_CRITICAL_PERCENT=60
LLM_PRIORITY_HIGH_PERCENT=20
LLM_PRIORITY_NORMAL_PERCENT=15
LLM_PRIORITY_LOW_PERCENT=5
```

### Ecosystem Configuration

Add priority settings to `ecosystem.yaml`:

```yaml
resource_management:
  llm_priority:
    enabled: true
    critical_slots_percent: 60
    high_slots_percent: 20
    normal_slots_percent: 15
    low_slots_percent: 5
    max_wait_seconds:
      critical: 5      # Max wait for interactive chat
      high: 30
      normal: 120
      low: 600         # 10 minutes
      deferred: null   # Wait indefinitely
```

### Celery Queue to Priority Mapping

Tasks are automatically assigned LLM priority based on their Celery queue:

| Celery Queue | LLM Priority | Examples |
|--------------|--------------|----------|
| `high_priority` | HIGH | Email sending, document summarization |
| `default` | NORMAL | Memory extraction, email polling |
| `low_priority` | LOW | Memory consolidation, analytics |

### Monitoring

Check priority queue status via API:
- `GET /api/metrics/llm-priority-stats` - Real-time queue statistics
- `GET /api/metrics/concurrency-config` - Current configuration

### Documentation

See `docs/features/LLM_PRIORITY_SYSTEM.md` for complete documentation.
