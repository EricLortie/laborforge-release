# LaborForge Application Functionality Documentation

**Last Updated**: January 2025  
**Version**: 1.0.0  
**Status**: Comprehensive Documentation Suite

---

## Overview

This directory contains comprehensive documentation of all LaborForge application functionality, organized by feature area. Each feature is documented at a high level with subfolders containing detailed implementation guides, API references, and usage examples.

**Purpose**: Provide a complete, navigable reference for:
- Understanding what the application does
- How features are implemented
- How to use each feature
- How features integrate with the seeding system
- How features are seeded to the admin agent

---

## Documentation Structure

### High-Level Overview
- **[Application Overview](./OVERVIEW.md)** - Complete high-level functionality listing
- **[Feature Index](./FEATURE_INDEX.md)** - Quick reference of all features with status

### Feature Documentation

Each feature has its own subdirectory with consistent structure:

```
features/
├── feature-name/
│   ├── README.md              # Feature overview and quick start
│   ├── ARCHITECTURE.md        # Technical architecture and design
│   ├── API_REFERENCE.md       # API endpoints and usage
│   ├── CONFIGURATION.md       # Configuration options and settings
│   ├── SEEDING.md            # How this feature is seeded
│   └── EXAMPLES.md            # Usage examples and code samples
```

---

## Feature Categories

### 🏗️ Core Infrastructure
- **[Multi-Tenancy System](./features/multi-tenancy/)** - Ecosystem-based isolation and configuration
- **[Database Architecture](./features/database-architecture/)** - Multi-database support and data residency
- **[Provider System](./features/provider-system/)** - Unified provider abstraction (LLM, storage, vector, etc.)

### 🤖 Agent System
- **[Agent Management](./features/agent-management/)** - Agent CRUD, configuration, execution
- **[Agent Execution](./features/agent-execution/)** - LangGraph workflows, tool calling, streaming
- **[System Agents](./features/system-agents/)** - Admin Agent, Summarizer, Robopsychologist, etc.

### 💬 Conversation & Memory
- **[Conversations](./features/conversations/)** - Chat sessions, message handling, state management
- **[Memory System](./features/memory/)** - Agent memory, conversation memory, consolidation
- **[Multi-Agent](./features/multi-agent/)** - Group conversations, agent coordination

### 🛠️ Tools & Capabilities
- **[Tool System](./features/tools/)** - Tool registry, tool calling, tool embedding
- **[RAG Pipeline](./features/rag-pipeline/)** - Document processing, chunking, vectorization
- **[Search Capabilities](./features/search/)** - Vector search, web search, document retrieval

### 📧 Communication
- **[Email System](./features/email/)** - Inbound/outbound email, agent routing, IMAP polling
- **[Voice Integration](./features/voice/)** - TTS/STT via ElevenLabs
- **[Video Integration](./features/video/)** - Video generation via Runway

### ⚙️ Automation & Scheduling
- **[Task Scheduler](./features/scheduler/)** - APScheduler-based task scheduling
- **[Workflows](./features/workflows/)** - MCP workflows, workflow execution
- **[Automated Tasks](./features/automated-tasks/)** - Scheduled RAG, memory extraction, email polling

### 🔧 Configuration & Management
- **[Settings Management](./features/settings/)** - Cascading configuration system
- **[Provider Configuration](./features/provider-configuration/)** - LLM, storage, vector provider setup
- **[Database Configuration](./features/database-configuration/)** - Per-ecosystem database setup

### 📊 Analytics & Monitoring
- **[Analytics System](./features/analytics/)** - Usage metrics, performance tracking
- **[System Health](./features/system-health/)** - Health checks, diagnostics, monitoring
- **[Logging](./features/logging/)** - Structured logging, log rotation

### 🔐 Security & Access
- **[Authentication](./features/authentication/)** - JWT-based auth, FastAPI Users
- **[Authorization](./features/authorization/)** - Role-based access, ecosystem permissions
- **[Privacy System](./features/privacy/)** - Visibility settings, public discovery

### 📥 Data Management
- **[Content Management](./features/content/)** - File uploads, document management
- **[Import System](./features/import-system/)** - YAML/CSV import, batch processing
- **[Seeding System](./features/seeding/)** - Database seeding, launcher integration

### 🌐 Integrations
- **[MCP Integration](./features/mcp/)** - Model Context Protocol servers
- **[OAuth2](./features/oauth2/)** - OAuth2 client management
- **[Webhooks](./features/webhooks/)** - External webhook handlers

---

## Seeding System Integration

All features are integrated into the seeding system through:

1. **YAML Configuration** (`imports/`)
   - Ecosystem definitions
   - Agent configurations
   - Provider settings
   - Tool registrations

2. **Seeder Functions** (`modules/yaml_seeder.py`, `modules/seed_complete_database.py`)
   - Granular seeding functions for each feature
   - Document seeding from imports
   - Tool registry seeding
   - Scheduled task seeding

3. **Launcher Integration** (`installer/launcher.py`)
   - Interactive menu for seeding operations
   - Reset and seed workflows
   - Verification and status checks

4. **Admin Agent Seeding** ✅ **Already Working**
   - **Existing Infrastructure**: `YAMLSeeder._seed_documents_from_imports()`
   - **Current Location**: `imports/ecosystems/admin/documents/`
   - **Already Seeded**: `admin_guide.md`, `admin-agent/admin_agent_guide.md`, `system_docs.txt`
   - **Process**: Documents automatically processed through RAG pipeline during seeding
   - **Access**: Admin Agent can search via `vector_search_documents_tool`
   - **To Add New Docs**: Simply copy markdown files to `imports/ecosystems/admin/documents/` - no code changes needed!
   
   See [ADMIN_AGENT_SEEDING.md](./ADMIN_AGENT_SEEDING.md) for complete details.

---

## How to Use This Documentation

### For Developers
1. Start with [Application Overview](./OVERVIEW.md) for high-level understanding
2. Navigate to specific feature subdirectories for implementation details
3. Check [SEEDING.md](./features/seeding/SEEDING.md) for seeding integration
4. Review [ARCHITECTURE.md](./features/{feature}/ARCHITECTURE.md) for technical details

### For AI Agents
1. Feature documentation is seeded to admin agent via RAG
2. Admin agent can search documentation using vector search tools
3. All documentation follows consistent structure for easy parsing
4. Each feature's seeding process is documented in its SEEDING.md

### For Administrators
1. Use [Feature Index](./FEATURE_INDEX.md) to find feature status
2. Check [CONFIGURATION.md](./features/{feature}/CONFIGURATION.md) for setup
3. Review seeding documentation for initialization workflows
4. Use launcher.py menu for interactive setup

---

## Documentation Maintenance

### Adding New Features
1. Create feature subdirectory in `docs/app-functionality/features/`
2. Add required files (README.md, ARCHITECTURE.md, etc.)
3. Update [FEATURE_INDEX.md](./FEATURE_INDEX.md)
4. Update [OVERVIEW.md](./OVERVIEW.md) if significant feature
5. Document seeding integration in feature's SEEDING.md

### Updating Existing Features
1. Update relevant documentation files
2. Maintain consistency with existing structure
3. Update feature status in FEATURE_INDEX.md
4. Ensure seeding documentation reflects changes

### Documentation Standards
- Follow [Documentation Style Guide](../DOCUMENTATION_STYLE_GUIDE.md)
- Use consistent markdown formatting
- Include code examples where applicable
- Link to related features and documentation
- Document seeding integration for all features

---

## Related Documentation

- **[Architecture Documentation](../architecture/)** - System architecture and design
- **[Development Guides](../development/)** - Development workflows and practices
- **[Feature Implementation](../features/)** - Implementation details and roadmaps
- **[API Documentation](../architecture/modules/api/)** - API endpoint references

---

**Next Steps**: See [OVERVIEW.md](./OVERVIEW.md) for complete application functionality listing.
