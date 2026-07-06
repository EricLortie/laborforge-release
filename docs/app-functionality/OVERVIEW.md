# LaborForge Application Overview

**Last Updated**: January 2025  
**Version**: 1.0.0  
**Status**: Complete

---

## Executive Summary

**LaborForge** is a comprehensive, multi-tenant AI agent platform for developing and deploying Autonomous AI Ecosystems. The platform enables:

- **Multi-agent orchestration** with LangGraph-powered stateful workflows
- **Complete multi-tenancy** with per-ecosystem database isolation
- **Provider-agnostic architecture** supporting 10+ LLM providers, 5+ storage providers, 4+ vector databases
- **Automated document processing** with RAG pipeline and 6 chunking strategies
- **Email integration** with inbound/outbound processing and agent routing
- **Scheduled automation** for RAG processing, memory extraction, email polling
- **System agents** for escalation handling, quality monitoring, agent coaching
- **Memory system** with agent memory, conversation memory, and consolidation
- **MCP integration** for Model Context Protocol server connectivity

---

## Core Capabilities

### 1. Multi-Tenant Ecosystem Management

**Purpose**: Complete isolation and configuration per ecosystem

**Key Features**:
- Ecosystem-scoped resources (agents, conversations, content, tasks)
- Cascading configuration (System → Ecosystem → Agent)
- Per-ecosystem database support (PostgreSQL, MySQL, MongoDB, SQLite)
- Data residency policies (initiator storage, target storage, shared storage)
- Ecosystem branding and visibility settings
- Public discovery and ecosystem profiles

**Use Cases**:
- Separate clients/projects with complete data isolation
- Different configurations per ecosystem (models, tools, settings)
- Compliance with data residency requirements
- Public-facing ecosystem profiles

**Documentation**: [Multi-Tenancy System](./features/multi-tenancy/)

---

### 2. AI Agent System

**Purpose**: Create, configure, and execute AI agents with tool calling

**Key Features**:
- Agent CRUD operations with ecosystem scoping
- LangGraph-based stateful conversation workflows
- Async PostgreSQL checkpointer for conversation state
- Dynamic model resolution (capability-based selection)
- 40+ tools including web search, email, file operations, vector search
- Streaming responses with tool execution visibility
- Agent memory integration
- Modality support (text, voice, video)

**Agent Types**:
- **User Agents**: Created by users within ecosystems
- **Ecosystem Agents**: Ecosystem-specific specialized agents
- **System Agents**: Platform functionality (Admin, Summarizer, Robopsychologist, etc.)

**System Agents**:
- **Admin Agent**: System oversight, escalation handling, platform health
- **Summarizer**: Conversation analysis, quality monitoring, escalation triggers
- **Robopsychologist**: Agent behavioral analysis and performance coaching
- **Orchestrator**: Task orchestration and workflow management
- **Group Conversation Orchestrator**: Multi-agent coordination
- **Judge**: Quality assessment and decision-making
- **Ethicist**: Ethical coherence and safety
- **Data Retriever**: Vector store retrieval specialist
- **Verifier**: Fact-checking and validation
- Plus 6 additional specialized system agents

**Documentation**: [Agent Management](./features/agent-management/), [Agent Execution](./features/agent-execution/), [System Agents](./features/system-agents/)

---

### 3. Conversation & Memory System

**Purpose**: Stateful conversations with persistent memory

**Key Features**:
- LangGraph conversation graphs with checkpoints
- Message threading and context management
- Multi-agent group conversations
- Agent memory (personal memory per agent)
- Conversation memory (per-conversation memory)
- Memory consolidation (aggregate memories by category)
- Memory extraction from conversations
- Vector-backed memory storage

**Memory Types**:
- **Agent Memory**: Persistent memory per agent across conversations
- **Conversation Memory**: Contextual memory for specific conversations
- **Team Memory**: Shared memory across agents in ecosystem
- **Consolidated Memory**: Aggregated memories by category and importance

**Documentation**: [Conversations](./features/conversations/), [Memory System](./features/memory/), [Multi-Agent](./features/multi-agent/)

---

### 4. Tool System

**Purpose**: Extensible tool calling for agent capabilities

**Key Features**:
- Tool registry with YAML-based definitions
- Ecosystem-scoped tool configuration
- Agent-specific tool preferences
- 40+ built-in tools:
  - Web search (Tavily, browser, Wikipedia)
  - Vector search and document operations
  - File management (upload, download, delete)
  - Email operations (send, read, manage)
  - Memory operations (save, recall, list)
  - Code execution and analysis
  - Image generation
  - Video generation
  - Agent task creation and management
  - System operations (stats, notifications)
- Tool embedding for semantic tool discovery
- MCP tool integration (dynamic tool registration)

**Documentation**: [Tool System](./features/tools/)

---

### 5. RAG Pipeline

**Purpose**: Document processing and semantic search

**Key Features**:
- Automatic document upload and processing
- 6 chunking strategies:
  - **Smart**: Auto-detects document structure
  - **Semantic**: Groups by semantic similarity
  - **Fixed Size**: Fixed token count with overlap
  - **Paragraph**: Paragraph boundaries
  - **Code Aware**: Preserves code structure
  - **Table Aware**: Preserves table structure
- Multi-vector database support (ChromaDB, Qdrant, Milvus, Pinecone)
- Scheduled document processing
- Vector embedding generation
- Semantic document search
- Document collection management

**Chunking Configuration**:
- Adaptive thresholds for semantic chunking
- Configurable chunk size, overlap, min/max limits
- Force breaks at major headings
- Respect section breaks

**Documentation**: [RAG Pipeline](./features/rag-pipeline/)

---

### 6. Provider System

**Purpose**: Unified abstraction for external services

**Provider Types**:
- **LLM Providers**: 10+ providers (OpenAI, Anthropic, Google, OpenRouter, Ollama, HuggingFace, Groq, Mistral, Cohere, Perplexity)
- **Storage Providers**: Local filesystem, S3, Azure Blob, Google Cloud Storage, MinIO
- **Vector Providers**: ChromaDB, Qdrant, Milvus, Pinecone
- **Email Providers**: SMTP, SendGrid, AWS SES, Mailgun, Postmark
- **Voice Providers**: ElevenLabs
- **Video Providers**: Runway
- **Database Providers**: PostgreSQL, MySQL, MongoDB, SQLite

**Key Features**:
- Factory pattern for provider instantiation
- Provider-agnostic interfaces
- Dynamic configuration from UI
- Per-ecosystem provider configuration
- Provider health monitoring
- Cost tracking per provider

**Documentation**: [Provider System](./features/provider-system/)

---

### 7. Email System

**Purpose**: Inbound and outbound email with agent routing

**Key Features**:
- **Outbound**: Multi-provider email sending
- **Inbound**: 
  - Webhook support (SendGrid, Mailgun, Postmark)
  - IMAP polling (SMTP, Gmail, Office365) every 60s
- Agent email identity (unique email per agent)
- Email routing to agents by `to_email` field
- Proper email threading with reply headers
- Email attachment handling
- Scheduled email polling task

**Use Cases**:
- Agents receive email inquiries automatically
- Agents send email responses with threading
- Email-based workflows and notifications

**Documentation**: [Email System](./features/email/)

---

### 8. Scheduling & Automation

**Purpose**: Automated task execution via APScheduler

**Scheduled Tasks**:
- **RAG Processing**: Process documents for vectorization (hourly)
- **Memory Extraction**: Extract memories from conversations (daily)
- **Memory Consolidation**: Consolidate memories by category (daily)
- **Email Polling**: Poll IMAP for new emails (every 60s)
- **Model Sync**: Sync model capabilities from providers (weekly)
- **Agent Chat**: Scheduled agent conversations (configurable)

**Key Features**:
- APScheduler-based task scheduling
- Async job execution
- Cron expression support
- Task status tracking
- Distributed task execution (optional)
- Task retry and error handling

**Documentation**: [Task Scheduler](./features/scheduler/), [Automated Tasks](./features/automated-tasks/)

---

### 9. Workflow System

**Purpose**: MCP-based workflow execution

**Key Features**:
- MCP server integration (HeyGen, Firecrawl, etc.)
- Workflow definition and execution
- Node-based workflow structure
- Background workflow sync
- Workflow state management
- Tool discovery from MCP servers

**Workflow Types**:
- Document authoring workflows
- Memory consolidation workflows
- Agent orchestration workflows
- Custom MCP workflows

**Documentation**: [Workflows](./features/workflows/)

---

### 10. Settings & Configuration

**Purpose**: Cascading configuration system

**Configuration Levels**:
1. **System**: Platform-wide defaults
2. **Ecosystem**: Per-ecosystem settings
3. **Agent**: Agent-specific overrides

**Configurable Items**:
- Model selections (text_generation, reasoning, code_generation, embedding, image_generation)
- Default tools per ecosystem
- System agent tools
- Chunking settings
- Database configuration
- Provider configurations
- Branding and visibility

**Documentation**: [Settings Management](./features/settings/)

---

### 11. Analytics & Monitoring

**Purpose**: Usage tracking and system health

**Key Features**:
- Conversation analytics
- Agent performance metrics
- System health monitoring
- Database health checks
- Provider status tracking
- Error rate monitoring
- Performance metrics

**Documentation**: [Analytics System](./features/analytics/), [System Health](./features/system-health/)

---

### 12. Content Management

**Purpose**: Document and content management

**Key Features**:
- File uploads with validation
- Document storage via storage providers
- Document metadata management
- Vector document operations
- Document search and retrieval
- Image upload and management
- Batch document import

**Documentation**: [Content Management](./features/content/)

---

### 13. Import & Seeding System

**Purpose**: Database initialization and data import

**Key Features**:
- YAML-based configuration import
- Ecosystem, agent, user seeding
- Provider configuration seeding
- Tool registry seeding
- Document seeding from imports/
- Scheduled task seeding
- Interactive launcher interface

**Import Sources**:
- `imports/ecosystems/{ecosystem}/` - Ecosystem configurations
- `imports/system/` - System-wide provider configs
- `imports/mcp_servers/` - MCP server definitions

**Documentation**: [Import System](./features/import-system/), [Seeding System](./features/seeding/)

---

### 14. Authentication & Authorization

**Purpose**: Secure access control

**Key Features**:
- JWT-based authentication
- FastAPI Users integration
- Role-based authorization (User, Admin, Superuser)
- Ecosystem membership management
- User invitation system
- Session management

**Documentation**: [Authentication](./features/authentication/), [Authorization](./features/authorization/)

---

### 15. Privacy & Visibility

**Purpose**: Control resource visibility and discovery

**Key Features**:
- Visibility levels (private, read-only, public)
- Public ecosystem discovery
- Featured ecosystem highlighting
- Privacy settings per resource
- Public API endpoints

**Documentation**: [Privacy System](./features/privacy/)

---

### 16. Custom Fields & Content Types

**Purpose**: Extend entities with tenant-configurable typed metadata, and turn a generic entity into a *typed* one

**Key Features**:
- Typed custom fields on entities (conversation, agent, social_post, content, task, …) with JSON-Schema validation
- **Content types (field sets)**: a discriminator (e.g. `social_post.kind=release`) activates a named group of fields — a post *becomes* a release / changelog / incident / event; content becomes a doc
- Cascading inheritance (admin → tenant, override by field_name / set_key), and per-field `visibility` / `value_visibility` / `writable_by` controls
- LLM auto-extraction hints, audit logging, and plugin-computed fields
- REST (`/api/custom-fields/*`) and MCP surface (`list_content_types`, `get_entity_field_schema`, `set/get_entity_custom_field`, self-fields)

**Documentation**: [Custom Fields Architecture](../architecture/DYNAMIC_CUSTOM_FIELDS.md)

---

## Technical Architecture

### Backend Stack
- **Framework**: FastAPI (Python 3.11+)
- **Database**: PostgreSQL (system DB), multi-DB support (PostgreSQL, MySQL, MongoDB, SQLite)
- **ORM**: SQLAlchemy
- **Migrations**: Alembic
- **AI/ML**: LangGraph, LiteLLM
- **Scheduling**: APScheduler
- **Vector Store**: ChromaDB (default), Qdrant, Milvus, Pinecone
- **Caching**: Redis

### Frontend Stack
- **Framework**: React + TypeScript
- **Build Tool**: Vite
- **UI Library**: Material-UI (MUI v5)
- **State Management**: React Context
- **API Client**: Axios

### Infrastructure
- **Containerization**: Docker + Docker Compose
- **Reverse Proxy**: Nginx with SSL/TLS
- **Storage**: MinIO (S3-compatible) or cloud storage

---

## Data Flow

### Agent Execution Flow
1. User sends message → `/api/chat/agent/{agent_id}/chat`
2. `GraphConversationExecutor.execute_turn()` → LangGraph workflow
3. Agent → System prompt + tools + memory → LLM provider
4. Response → Save to DB → Stream to frontend

### Document Processing Flow
1. Upload → `/api/content/upload` → Save to storage provider
2. Scheduled task → `process_documents_for_rag()`
3. Extract text → Chunk (smart/semantic/fixed) → Generate embeddings
4. Store in vector DB (ChromaDB by default)
5. Query via `/api/content/search`

### Email Processing Flow
1. Inbound email → Webhook or IMAP polling
2. Route to agent by `to_email` field
3. Create conversation → Trigger agent response
4. Agent sends reply via outbound provider

---

## Ecosystem Structure

**Admin Ecosystem**:
- System agents and administration
- Platform governance
- Technical operations

**LaborForge Ecosystem**:
- Main creative collaboration
- Project development
- Core capability demonstration

**Sonder Uncertainly Ecosystem**:
- Uncertain Eric agent
- Semi-sentient AI-integrated art project
- Uncertainly, complexity, emergent phenomena

**Hipster Energy Club Ecosystem**:
- Creative collaboration
- Energy work
- Specialized AI collaboration patterns

---

## Status & Roadmap

### ✅ Completed
- Multi-tenant architecture with database isolation
- LangGraph-based agent execution
- RAG pipeline with 6 chunking strategies
- Email system (inbound/outbound)
- MCP integration
- Provider system (7 provider types)
- Memory system (agent, conversation, consolidation)
- Scheduling system
- Privacy system (Phase 1)

### 🔄 In Progress
- Privacy system (Phase 2-4)
- Video integration enhancements
- Advanced analytics
- Performance optimization

### 📋 Planned
- Plugin system via MCP
- Mobile app (React Native)
- Advanced multi-agent patterns
- Real-time collaboration (WebSocket)
- Kubernetes deployment
- GraphQL API layer

---

## Getting Started

1. **Start environment**: `docker compose -f docker/docker-compose.dev.yml up -d`
2. **Reset and seed**: `python scripts/reset/reset_database.py --reset-optimized`
3. **Access application**: https://laborforge.local:8081
4. **Seed admin agent**: Documentation auto-seeded via RAG pipeline

---

## Feature Documentation Index

See [FEATURE_INDEX.md](./FEATURE_INDEX.md) for complete feature list with status and documentation links.

---

**Related Documentation**:
- [Architecture Documentation](../architecture/)
- [Development Guides](../development/)
- [API Reference](../architecture/modules/api/)
