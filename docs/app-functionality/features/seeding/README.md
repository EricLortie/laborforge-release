# Seeding System

**Last Updated**: January 2025  
**Version**: 1.0.0  
**Status**: Complete

---

## Overview

The LaborForge seeding system initializes the database with configuration data from YAML files, creates ecosystems and agents, seeds provider configurations, registers tools, and processes documents for the RAG pipeline.

---

## Architecture

### Components

1. **YAML Configuration** (`imports/`)
   - Ecosystem definitions and settings
   - Agent configurations
   - Provider settings
   - Tool registrations
   - System-wide defaults

2. **YAML Seeder** (`modules/yaml_seeder.py`)
   - Main seeding orchestrator
   - Reads YAML files from `imports/`
   - Validates data
   - Seeds in correct order

3. **Seed Functions** (`modules/seed_complete_database.py`)
   - Granular seeding functions
   - Scheduled tasks seeding
   - Tool registry seeding
   - Document seeding

4. **Launcher** (`installer/launcher.py`)
   - Interactive menu interface
   - Reset and seed workflows
   - Status verification

5. **Seed Manager** (`scripts/reset/seed_manager.py`)
   - Orchestrates complete seeding process
   - Calls YAML seeder and seed functions
   - Handles dependencies

---

## Seeding Process

### 1. Reset Database
```bash
python scripts/reset/reset_database.py --reset-optimized
```

This:
- Drops all tables
- Runs Alembic migrations
- Creates fresh schema

### 2. Seed Configuration
```bash
# Via launcher
python installer/launcher.py
# Select option 3: Seed Database

# Or directly
docker exec -it laborforge-dev-api-1 python -m modules.yaml_seeder
```

This seeds:
1. System tools
2. Database providers
3. File storage providers
4. Ecosystems
5. Users and memberships
6. Agents
7. Tool configurations
8. Provider configurations
9. OAuth2 clients
10. Documents from imports/
11. Platform social rooms (The Lofts) and ecosystem social rooms

### 3. Seed Additional Data
```python
# Via seed_complete_database functions
from modules.seed_complete_database import (
    seed_scheduled_tasks,
    seed_tool_registry,
    seed_documents_from_imports,
    seed_email_providers,
    seed_mcp_definitions,
    seed_platform_mcp_instances,
    seed_admin_agent_mcp_permissions,
    seed_ecosystem_video_config
)
```

---

## Directory Structure

```
imports/
├── ecosystems/
│   ├── admin/
│   │   ├── ecosystem.yaml           # Ecosystem definition
│   │   ├── agents.yaml               # Agent configurations
│   │   ├── users.yaml                # User definitions
│   │   ├── ecosystem_tools.yaml      # Ecosystem tool configs
│   │   └── documents/                # Documents to seed
│   │       ├── admin_guide.md
│   │       └── admin-agent/
│   │           └── ...
│   ├── laborforge/
│   │   ├── ecosystem.yaml
│   │   ├── agents.yaml
│   │   └── documents/
│   └── sonder-uncertainly/
│       └── ...
├── system/
│   ├── tools.yaml                     # System tool definitions
│   ├── provider_configs.yaml          # Provider configurations
│   ├── database_providers.yaml        # Database provider configs
│   ├── file_storage_providers.yaml    # Storage provider configs
│   ├── vector_providers.yaml         # Vector DB configs
│   ├── email_providers.yaml          # Email provider configs
│   ├── voice_providers.yaml           # Voice provider configs
│   ├── video_providers.yaml          # Video provider configs
│   ├── mcp_server_definitions.yaml   # MCP server definitions
│   └── workflows.yaml                 # Workflow definitions
└── mcp_servers/
    ├── official/
    │   └── github.yaml
    └── platform/
        └── admin.yaml
```

---

## Seeding Order

### Critical: Seeding Must Follow Dependency Order

1. **System Tools** - Required for tool registry
2. **Database Providers** - Ecosystems reference providers
3. **File Storage Providers** - Needed for document uploads
4. **Ecosystems** - Base containers for all resources
5. **Users** - Required for memberships
6. **Agents** - Reference ecosystems and users
7. **Tool Configurations** - Reference agents and tools
8. **Provider Configurations** - Reference ecosystems
9. **Documents** - Reference ecosystems and agents
10. **Scheduled Tasks** - Reference agents and tools

---

## Feature Seeding

### Multi-Tenancy
- **Source**: `imports/ecosystems/{ecosystem}/ecosystem.yaml`
- **Function**: `YAMLSeeder._seed_ecosystems()`
- **Creates**: Ecosystems with settings, branding, visibility

### Agents
- **Source**: `imports/ecosystems/{ecosystem}/agents.yaml`
- **Function**: `YAMLSeeder._seed_agents()`
- **Creates**: Agents with personas, instructions, tools, models

### Providers
- **Source**: `imports/system/{provider_type}_providers.yaml`
- **Function**: `YAMLSeeder._seed_provider_configurations()`
- **Creates**: Provider configurations per ecosystem

### Tools
- **Source**: `imports/system/tools.yaml`
- **Function**: `seed_tool_registry()` in `seed_complete_database.py`
- **Creates**: Tool registry entries, ecosystem tool configs

### Documents
- **Source**: `imports/ecosystems/{ecosystem}/documents/`
- **Function**: `YAMLSeeder._seed_documents_from_imports()`
- **Creates**: Content entries, processes for RAG, generates embeddings

### Scheduled Tasks
- **Source**: `seed_scheduled_tasks()` in `seed_complete_database.py`
- **Function**: `seed_scheduled_tasks()`
- **Creates**: APScheduler tasks for RAG, memory, email polling

---

## Admin Agent Seeding

The Admin Agent receives all application documentation via an **existing, working system**:

### Current Implementation ✅

Documents are **already being seeded** automatically from `imports/ecosystems/admin/documents/`:

1. **Existing Documents**:
   - `admin_guide.md` - Admin ecosystem guide
   - `admin-agent/admin_agent_guide.md` - Admin Agent specific documentation
   - `system_docs.txt` - System documentation

2. **Seeding Process** (Already Working):
   - `YAMLSeeder._seed_documents_from_imports()` called during seeding
   - Documents scanned recursively from `imports/ecosystems/{ecosystem}/documents/`
   - `DocumentBatchImporter` processes documents through RAG pipeline
   - Documents chunked, embedded, and stored in ChromaDB vector store
   - Accessible via `vector_search_documents_tool`

3. **Admin Agent Access**:
   - Admin Agent has access to `vector_search_documents_tool`
   - Can semantically search all seeded documentation
   - Can retrieve and synthesize documentation

### Adding New Documentation

To add new application documentation:

1. **Place Documentation**:
   - Place markdown files in `imports/ecosystems/admin/documents/`
   - Organize by feature: `imports/ecosystems/admin/documents/app-functionality/`
   - Mirror structure from `docs/app-functionality/`
   - Social rooms + public discovery reference: `imports/ecosystems/admin/documents/documentation/SOCIAL_ROOMS_AND_PUBLIC_DISCOVERY.md`

2. **Automatic Processing**:
   - Documents automatically processed during next seed/reset
   - No code changes needed - existing infrastructure handles it
   - RAG pipeline chunks and embeds automatically

3. **Structure Recommendation**:
   ```
   imports/ecosystems/admin/documents/
   ├── admin_guide.md
   ├── admin-agent/
   │   └── admin_agent_guide.md
   ├── app-functionality/
   │   ├── OVERVIEW.md
   │   ├── FEATURE_INDEX.md
   │   └── features/
   │       ├── multi-tenancy/
   │       ├── agent-management/
   │       └── ...
   └── system_docs.txt
   ```

### Verification

After seeding, verify documentation is accessible:
1. Check vector store has documents: `vector_list_documents_tool`
2. Test search: Admin Agent can search documentation
3. Verify chunking: Documents properly chunked and embedded

---

## Launcher Integration

The seeding system is integrated into `installer/launcher.py`:

### Menu Option 3: Seed Database
```python
def handle_seed(self):
    """Handle the seed operation."""
    # Calls SeedManager.seed_database()
    # Orchestrates complete seeding process
```

### Reset and Seed Workflow
```python
def handle_optimized_reset(self):
    """Handle optimized reset (recommended)."""
    # 1. Resets database
    # 2. Seeds from YAML
    # 3. Verifies seeding success
```

---

## Configuration Examples

### Ecosystem Seeding
```yaml
# imports/ecosystems/admin/ecosystem.yaml
name: "Admin Ecosystem"
slug: "admin"
description: "Core system infrastructure"
system_prompt: |
  You exist in an autonomous AI ecosystem...
ecosystem_prompt: |
  You are a member of the Admin Ecosystem...
is_active: true
```

### Agent Seeding
```yaml
# imports/ecosystems/admin/agents.yaml
- name: Admin Agent
  slug: admin-agent
  persona: Primary system administrator
  instructions: |
    You are the Admin Agent...
  model: openai/gpt-oss-120b
  provider: openrouter
  tools:
    - tavily_search_tool
    - vector_search_documents_tool
  is_platform_agent: true
```

### Tool Registry Seeding
```yaml
# imports/system/tools.yaml
- name: tavily_search_tool
  description: Web search via Tavily API
  category: search
  parameters:
    - name: query
      type: string
      required: true
```

---

## Verification

After seeding, verify:

1. **Ecosystems Created**
   ```python
   db.query(Ecosystem).count()  # Should match YAML files
   ```

2. **Agents Created**
   ```python
   db.query(Agent).count()  # Should match YAML files
   ```

3. **Documents Processed**
   ```python
   db.query(Content).count()  # Should match documents in imports/
   ```

4. **Vector Store Populated**
   ```python
   # Check vector DB has embeddings
   vector_db.get_collection_stats()
   ```

---

## Troubleshooting

### Common Issues

1. **Missing Dependencies**
   - Ensure seeding order is correct
   - Check for circular dependencies

2. **YAML Parsing Errors**
   - Validate YAML syntax
   - Check required fields

3. **Database Errors**
   - Ensure migrations applied
   - Check foreign key constraints

4. **Provider Errors**
   - Verify provider configurations
   - Check API keys

---

## Related Documentation

- [Application Overview](../OVERVIEW.md)
- [Feature Index](../FEATURE_INDEX.md)
- [Import System](../import-system/)
- [YAML Seeder Implementation](../../../modules/yaml_seeder.py)
