# LaborForge Platform - Technical Architecture Documentation

**Version**: 0.9.x  
**Last Updated**: June 2026  
**Status**: Production-ready MVP (Active Development)  

> **Scheduling**: Background jobs use **Celery Beat** (not APScheduler). See [docs/architecture/celery/CELERY_MIGRATION_GUIDE.md](../architecture/celery/CELERY_MIGRATION_GUIDE.md).  
> **Protocols**: See [docs/architecture/PROTOCOL_STACK.md](../architecture/PROTOCOL_STACK.md) for MCP, A2A, ADP, federation, and external agent registration.

---

## Executive Summary

LaborForge is a comprehensive, multi-tenant AI agent platform built with a modern, microservices-inspired architecture. The system provides autonomous AI agents with advanced tool-calling capabilities, dynamic model management, vector-based RAG (Retrieval-Augmented Generation), sophisticated scheduling, and a unique multi-database architecture allowing per-ecosystem data isolation.

### Key Characteristics
- **Fully Dockerized**: All services run in containers with orchestrated deployment
- **Multi-Tenant**: Ecosystem-based isolation with dedicated databases per ecosystem
- **Multi-Database**: Support for PostgreSQL, MySQL, MongoDB, and SQLite with per-ecosystem selection
- **Provider-Agnostic**: 10+ LLM providers, 4 vector databases, 5 email providers, 5 storage providers
- **Tool-Enabled Agents**: LangGraph-based agents with 319+ MCP tools and streaming execution
- **Cascading Configuration**: System → Ecosystem → Agent configuration inheritance
- **Database-First**: PostgreSQL with SQLAlchemy ORM, Alembic migrations, and health monitoring
- **Agent-Maintained**: Self-managing systems where agents maintain their own infrastructure
- **MCP Integration**: Model Context Protocol support for external tool servers, including secure platform debugging tools
- **Protocol stack**: MCP (tools), A2A (external agents), ADP semantics (internal discovery), federation (instance trust), ActivityPub (social), External Tools API (IDE clients)

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Core Technologies](#2-core-technologies)
3. [Multi-Database Architecture](#3-multi-database-architecture) **NEW**
4. [Database Schema](#4-database-schema)
5. [Multi-Tenancy System](#5-multi-tenancy-system)
6. [Provider System](#6-provider-system) **NEW**
7. [Agent System](#7-agent-system)
8. [Model Management](#8-model-management)
9. [MCP Tool System](#9-mcp-tool-system)
10. [Scheduling System](#10-scheduling-system)
11. [Vector Database & RAG](#11-vector-database--rag)
12. [Email System](#12-email-system) **NEW**
13. [API Layer](#13-api-layer)
14. [Authentication & Security](#14-authentication--security)
15. [Configuration Management](#15-configuration-management)
16. [File Storage](#16-file-storage)
17. [Deployment Architecture](#17-deployment-architecture)
18. [Monitoring & Logging](#18-monitoring--logging)
19. [Performance Optimization](#19-performance-optimization)
20. [Maintenance Procedures](#20-maintenance-procedures)
21. [Recent Developments](#21-recent-developments) **NEW**

---

## 1. Architecture Overview

### 1.1 High-Level Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    LaborForge Platform                       │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐      │
│  │   Frontend   │  │   Backend    │  │   Services   │      │
│  │   (React)    │  │  (FastAPI)   │  │  (Docker)    │      │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘      │
│         │                  │                  │              │
│         └──────────┬───────┴──────────────────┘              │
│                    │                                          │
│         ┌──────────▼──────────┐                              │
│         │   PostgreSQL DB     │                              │
│         │   (Primary Store)   │                              │
│         └─────────────────────┘                              │
│                                                               │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐      │
│  │  Chroma DB   │  │ Celery Beat  │  │  MCP Servers │      │
│  │  (Vectors)   │  │ + Workers    │  │  (Grid)      │      │
│  └──────────────┘  └──────────────┘  └──────────────┘      │
│                                                               │
└─────────────────────────────────────────────────────────────┘
```

### 1.2 Service Components

#### **Frontend** (`frontend/`)
- **Technology**: React 18, TypeScript, Vite
- **State Management**: React Context API
- **Routing**: React Router v6
- **UI Framework**: Custom components with Tailwind CSS
- **API Communication**: Axios with retry logic
- **Features**:
  - Chat interface with streaming support
  - Agent management UI
  - Model configuration dashboard
  - Task management interface
  - User administration
  - Ecosystem settings

#### **Backend** (`modules/`)
- **Framework**: FastAPI (Python 3.11+)
- **ASGI Server**: Uvicorn
- **ORM**: SQLAlchemy 2.0
- **Migrations**: Alembic
- **Agent Framework**: LangGraph + LangChain
- **Async Support**: Full asyncio integration
- **API Documentation**: Auto-generated OpenAPI/Swagger

#### **Database** (PostgreSQL 15)
- **Primary Storage**: All application data
- **Connection Pooling**: SQLAlchemy engine with pool_pre_ping
- **Backup Strategy**: PostgreSQL native backups
- **Indexes**: Strategic indexing on foreign keys and query fields
- **Constraints**: Foreign keys, unique constraints, check constraints

#### **Vector Database** (ChromaDB)
- **Purpose**: Semantic search for RAG
- **Storage**: Persistent volume in Docker
- **Collections**: Per-ecosystem isolation
- **Embedding Models**: Configurable (BGE-M3, OpenAI, etc.)

#### **Task Scheduler** (Celery Beat + Workers)
- **Type**: Celery Beat schedule in `modules/celery_app.py` (~176 beat entries)
- **Workers**: Priority queues (`worker`, `worker-low`, etc.)
- **Persistence**: Task state in PostgreSQL + Redis broker
- **Cron Support**: Celery crontab expressions
- **Migration**: APScheduler removed — see [CELERY_MIGRATION_GUIDE.md](../architecture/celery/CELERY_MIGRATION_GUIDE.md)

---

## 2. Core Technologies

### 2.1 Backend Stack

#### **Python 3.11+**
- **Async/Await**: Native asyncio support throughout
- **Type Hints**: Full type annotation with Pydantic v2
- **Virtual Environment**: Managed via Docker

#### **FastAPI**
```python
# Core configuration
app = FastAPI(
    title="LaborForge API",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc"
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)
```

#### **SQLAlchemy 2.0**
```python
# Engine configuration
engine = create_engine(
    DATABASE_URL,
    pool_size=20,
    max_overflow=40,
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=False
)

# Session factory
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)
```

#### **Pydantic v2**
- All API models use Pydantic for validation
- Type coercion and validation
- JSON schema generation
- Configuration management

#### **LangGraph**
```python
# Agent workflow structure
workflow = StateGraph(AgentState)
workflow.add_node("agent", agent_node)
workflow.add_node("tools", tools_node)
workflow.add_edge(START, "agent")
workflow.add_conditional_edges(
    "agent",
    should_continue,
    {True: "tools", False: END}
)
```

### 2.2 Frontend Stack

#### **React 18**
- Concurrent rendering
- Automatic batching
- Transitions API for UX optimization

#### **TypeScript 5.0+**
- Strict mode enabled
- Full type coverage
- Interface-based API contracts

#### **Vite**
- Fast HMR (Hot Module Replacement)
- Optimized production builds
- Tree-shaking and code splitting

### 2.3 Infrastructure

#### **Docker Compose**
```yaml
# docker/docker-compose.dev.yml
services:
  postgres:
    image: postgres:15
    volumes:
      - postgres_data:/var/lib/postgresql/data
    environment:
      POSTGRES_DB: app_db
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres

  backend:
    build: ../
    volumes:
      - ../:/app
    depends_on:
      - postgres
    environment:
      DATABASE_URL: postgresql://postgres:postgres@postgres:5432/app_db

  frontend:
    build: ../frontend
    volumes:
      - ../frontend:/app
    depends_on:
      - backend
```

---

## 3. Multi-Database Architecture

### 3.1 Overview

LaborForge implements a sophisticated multi-database architecture that allows each ecosystem to have its own dedicated database, providing complete data isolation and supporting multiple database technologies.

### 3.2 Database Hierarchy

```
┌─────────────────────────────────────────────────────────────┐
│                     System Database                          │
│                    (PostgreSQL Required)                     │
├─────────────────────────────────────────────────────────────┤
│  - Users & Authentication                                    │
│  - Ecosystem Metadata                                        │
│  - Provider Configurations                                   │
│  - Database Provider Definitions                             │
│  - Data Residency Policies                                   │
└─────────────────────────────────────────────────────────────┘
                            │
                            ├─────────────────────────────────┐
                            │                                 │
┌───────────────────────────▼──┐   ┌────────────────────────▼──┐
│   Ecosystem 1 Database       │   │   Ecosystem N Database    │
│   (PostgreSQL/MySQL/etc.)    │   │   (PostgreSQL/MySQL/etc.) │
├──────────────────────────────┤   ├───────────────────────────┤
│  - Agents                    │   │  - Agents                 │
│  - Conversations             │   │  - Conversations          │
│  - Messages                  │   │  - Messages               │
│  - Tasks                     │   │  - Tasks                  │
│  - Content                   │   │  - Content                │
│  - Memories                  │   │  - Memories               │
│  - Analytics                 │   │  - Analytics              │
└──────────────────────────────┘   └───────────────────────────┘
```

### 3.3 Supported Database Technologies

#### **PostgreSQL** (Default, Recommended)
- **Versions**: 12, 13, 14, 15, 16
- **Extensions**: pgvector for vector operations
- **Features**: Full ACID compliance, JSON support, advanced indexing
- **Use Cases**: All ecosystems, production deployments

#### **MySQL**
- **Versions**: 5.7, 8.0+
- **Features**: InnoDB engine, JSON support, full-text search
- **Use Cases**: Legacy integration, specific ecosystem requirements

#### **MongoDB**
- **Versions**: 4.4, 5.0, 6.0+
- **Features**: Document-oriented, flexible schema, aggregation pipeline
- **Use Cases**: Unstructured data, rapid prototyping, specific ecosystem needs

#### **SQLite**
- **Versions**: 3.35+
- **Features**: Serverless, zero-configuration, file-based
- **Use Cases**: Development, testing, lightweight ecosystems

### 3.4 Database Provider System

#### **Provider Configuration**
```python
# Database Provider Model
class DatabaseProvider(Base):
    id: int
    provider_name: str  # postgresql, mysql, mongodb, sqlite
    display_name: str
    description: str
    supported_versions: List[str]
    default_port: int
    requires_host: bool
    supports_ssl: bool
    supports_connection_string: bool
    icon_url: str
    documentation_url: str
```

#### **Ecosystem Database Configuration**
```python
# Per-Ecosystem Database Config
class EcosystemDatabaseConfig(Base):
    id: int
    ecosystem_id: int
    database_provider_id: int
    connection_config: Dict  # Encrypted connection details
    is_active: bool
    
    # Connection Config Structure
    {
        "connection_method": "individual_fields" | "connection_string",
        
        # Individual Fields Method
        "host": "localhost",
        "port": 5432,
        "database": "ecosystem_db",
        "username": "user",
        "password": "encrypted_password",
        
        # Connection String Method
        "connection_string": "postgresql://user:pass@host:port/db",
        
        # SSL/TLS Configuration
        "ssl_mode": "disable" | "allow" | "prefer" | "require" | "verify-ca" | "verify-full",
        "ssl_cert": "/path/to/cert.pem",
        "ssl_key": "/path/to/key.pem",
        "ssl_root_cert": "/path/to/ca.pem",
        
        # Connection Pool Settings
        "pool_size": 10,
        "max_overflow": 20,
        "pool_timeout": 30,
        "pool_recycle": 3600
    }
```

#### **Cloud Provider Presets**
- **AWS RDS**: Pre-configured SSL/TLS settings, IAM authentication support
- **Google Cloud SQL**: Cloud SQL Proxy support, automatic SSL
- **Azure Database**: Managed identity support, SSL enforcement
- **MongoDB Atlas**: SRV connection strings, TLS 1.2+ enforcement

### 3.5 Connection Management

#### **Factory Pattern**
```python
# modules/providers/database/factory.py
class DatabaseProviderFactory:
    @staticmethod
    def get_provider(ecosystem_id: int) -> DatabaseProvider:
        # 1. Check ecosystem's own config
        config = get_ecosystem_database_config(ecosystem_id)
        
        # 2. Fall back to Ecosystem 1 (admin) config
        if not config:
            config = get_ecosystem_database_config(1)
        
        # 3. Fall back to system default
        if not config:
            config = get_system_default_config()
        
        # 4. Instantiate provider
        return create_provider(config)
```

#### **Health Monitoring**
```python
# Connection Health Check
{
    "status": "healthy" | "degraded" | "unhealthy",
    "latency_ms": 15.3,
    "connection_pool": {
        "size": 10,
        "checked_out": 3,
        "overflow": 0
    },
    "ssl_enabled": true,
    "database_version": "PostgreSQL 15.4",
    "last_check": "2025-11-01T16:00:00Z"
}
```

### 3.6 Data Residency Policies

#### **Policy Types**
1. **Initiator Storage**: Data stored in initiating ecosystem's database
2. **Target Storage**: Data stored in target ecosystem's database
3. **Shared Storage**: Data stored in system database
4. **Custom Strategy**: Per-ecosystem configurable rules

#### **Cross-Ecosystem Interactions**
```python
# Example: Ecosystem A agent chats with Ecosystem B agent
if policy == "initiator_storage":
    # Conversation stored in Ecosystem A's database
    db = get_database(ecosystem_a_id)
elif policy == "target_storage":
    # Conversation stored in Ecosystem B's database
    db = get_database(ecosystem_b_id)
elif policy == "shared_storage":
    # Conversation stored in system database
    db = get_system_database()
```

### 3.7 Migration & Seeding

#### **Database Initialization**
1. **System Database**: Created via Alembic migrations
2. **Ecosystem Databases**: Created on-demand when ecosystem configured
3. **Schema Sync**: Alembic tracks schema version per database
4. **Seeding**: YAML-based seeding system for initial data

#### **Migration Strategy**
```bash
# System database migrations
docker exec api-1 alembic upgrade head

# Ecosystem database migrations (future)
docker exec api-1 python -m modules.database_manager migrate --ecosystem-id 2
```

### 3.8 Backward Compatibility

**Ecosystem 1 (Admin) Default Configuration**:
- Automatically configured to use existing PostgreSQL container
- Connection details: `postgres:5432/app_db`
- Ensures existing functionality remains unchanged
- Other ecosystems inherit this config unless explicitly configured

---

## 4. Database Schema

### 3.1 Core Tables

#### **ecosystems**
Primary tenant isolation unit.

```sql
CREATE TABLE ecosystems (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    slug VARCHAR(100) UNIQUE NOT NULL,
    description TEXT,
    settings JSONB DEFAULT '{}',
    is_active BOOLEAN DEFAULT TRUE,
    primary_agent_id INTEGER,
    default_embedding_model VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

**Key JSONB Fields in `settings`**:
- `provider_configs`: Provider API configurations
- `default_models`: Model mappings for capabilities
- `tool_configs`: Per-tool settings
- `approval_rules`: Task approval requirements
- `vector_store_config`: RAG settings

#### **users**
User accounts with role-based access.

```sql
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(255) UNIQUE NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    hashed_password VARCHAR(255),
    role VARCHAR(50) DEFAULT 'user',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    last_login TIMESTAMP WITH TIME ZONE
);
```

**Roles**:
- `admin`: Full system access
- `user`: Standard user access
- `viewer`: Read-only access

#### **agents**
AI agents with tool and model configurations.

```sql
CREATE TABLE agents (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    name VARCHAR(255) NOT NULL,
    slug VARCHAR(100) NOT NULL,
    description TEXT,
    persona TEXT,
    instructions TEXT,
    provider VARCHAR(100),
    model VARCHAR(255),
    tools JSONB DEFAULT '[]',
    settings JSONB DEFAULT '{}',
    is_active BOOLEAN DEFAULT TRUE,
    is_platform_agent BOOLEAN DEFAULT FALSE,
    confidence FLOAT DEFAULT 0.5,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(ecosystem_id, slug)
);
```

**Key JSONB Fields**:
- `tools`: Array of tool IDs enabled for this agent
- `settings`: Agent-specific configuration (temperature, max_tokens, etc.)

#### **conversations**
Chat sessions between users and agents.

```sql
CREATE TABLE conversations (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    user_id INTEGER REFERENCES users(id),
    agent_id INTEGER REFERENCES agents(id),
    title VARCHAR(500),
    provider VARCHAR(100),
    model VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

#### **messages**
Individual messages in conversations.

```sql
CREATE TABLE messages (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE CASCADE,
    role VARCHAR(50) NOT NULL,  -- 'user', 'assistant', 'system', 'tool'
    content TEXT,
    tool_calls JSONB,
    tool_call_id VARCHAR(255),
    name VARCHAR(255),
    token_count INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

#### **tasks**
Scheduled and ad-hoc tasks.

```sql
CREATE TABLE tasks (
    id SERIAL PRIMARY KEY,
    task_id VARCHAR(255) UNIQUE NOT NULL,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    created_by VARCHAR(255) NOT NULL,
    provider VARCHAR(255),
    action_type VARCHAR(255),
    description TEXT,
    input_data JSONB DEFAULT '{}',
    scheduled_for TIMESTAMP WITH TIME ZONE,
    status VARCHAR(50) DEFAULT 'scheduled',
    schedule VARCHAR(255),  -- Cron expression
    cron_expression VARCHAR(255),
    priority VARCHAR(50) DEFAULT 'normal',
    task_type VARCHAR(50) DEFAULT 'business',
    task_category VARCHAR(50) DEFAULT 'workflow',
    function_name VARCHAR(255),
    function_params JSONB DEFAULT '{}',
    target_agent_id INTEGER REFERENCES agents(id),
    created_by_agent_id INTEGER REFERENCES agents(id),
    last_run TIMESTAMP WITH TIME ZONE,
    next_run TIMESTAMP WITH TIME ZONE,
    result TEXT,
    error TEXT,
    retry_count INTEGER DEFAULT 0,
    max_retries INTEGER DEFAULT 3,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

**Task Types**:
- `system`: Platform maintenance tasks
- `agent`: Agent-driven workflows
- `ecosystem`: Ecosystem-specific tasks
- `business`: User-created business logic

**Task Categories**:
- `maintenance`: System upkeep
- `analytics`: Data collection and reporting
- `communication`: Notifications and messaging
- `workflow`: Business process automation

### 3.2 Model Management Tables

#### **provider_models**
Comprehensive model metadata (64 fields).

```sql
CREATE TABLE provider_models (
    id SERIAL PRIMARY KEY,
    provider VARCHAR(100) NOT NULL,
    model_name VARCHAR(255) NOT NULL,
    model_id VARCHAR(255) NOT NULL,
    display_name VARCHAR(255),
    description TEXT,
    
    -- Capabilities (25+ boolean flags)
    supports_function_calling BOOLEAN DEFAULT FALSE,
    supports_vision BOOLEAN DEFAULT FALSE,
    supports_streaming BOOLEAN DEFAULT TRUE,
    supports_audio_input BOOLEAN DEFAULT FALSE,
    supports_audio_output BOOLEAN DEFAULT FALSE,
    supports_video_input BOOLEAN DEFAULT FALSE,
    supports_video_output BOOLEAN DEFAULT FALSE,
    supports_batch_api BOOLEAN DEFAULT FALSE,
    supports_json_mode BOOLEAN DEFAULT FALSE,
    supports_system_messages BOOLEAN DEFAULT TRUE,
    
    -- Technical specs
    context_window INTEGER,
    max_output_tokens INTEGER,
    training_data_cutoff DATE,
    knowledge_cutoff DATE,
    
    -- Pricing (per 1M tokens in USD)
    input_price_per_1m_tokens DECIMAL(10, 6),
    output_price_per_1m_tokens DECIMAL(10, 6),
    batch_input_price_per_1m_tokens DECIMAL(10, 6),
    batch_output_price_per_1m_tokens DECIMAL(10, 6),
    
    -- Performance
    speed_tier VARCHAR(50),
    quality_tier VARCHAR(50),
    latency_p50_ms INTEGER,
    latency_p95_ms INTEGER,
    latency_p99_ms INTEGER,
    throughput_tokens_per_second INTEGER,
    
    -- Status
    is_available BOOLEAN DEFAULT TRUE,
    is_deprecated BOOLEAN DEFAULT FALSE,
    deprecation_date TIMESTAMP WITH TIME ZONE,
    replacement_model VARCHAR(255),
    
    -- Data provenance
    data_source VARCHAR(50) NOT NULL,
    verification_url VARCHAR(500),
    last_verified TIMESTAMP WITH TIME ZONE,
    verified_by VARCHAR(255),
    verification_method VARCHAR(100),
    confidence_score DECIMAL(3, 2),
    
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    
    UNIQUE(provider, model_name)
);
```

**Data Sources**:
- `hardcoded_free_tier`: Curated free models
- `litellm_bulk_seed`: LiteLLM pricing data
- `agent_research`: Agent-verified capabilities
- `official_api`: Provider API metadata
- `manual_entry`: Human-verified data

#### **provider_model_capability_history**
Audit trail for model metadata changes.

```sql
CREATE TABLE provider_model_capability_history (
    id SERIAL PRIMARY KEY,
    model_id INTEGER REFERENCES provider_models(id) ON DELETE CASCADE,
    field_name VARCHAR(100) NOT NULL,
    old_value TEXT,
    new_value TEXT,
    change_reason TEXT,
    data_source VARCHAR(50),
    verification_url VARCHAR(500),
    changed_by VARCHAR(255),
    change_method VARCHAR(100),
    changed_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    change_metadata JSONB DEFAULT '{}'
);
```

### 3.3 Tool Registry Tables

#### **tools**
Master tool registry.

```sql
CREATE TABLE tools (
    id SERIAL PRIMARY KEY,
    tool_id VARCHAR(255) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    description TEXT,
    category VARCHAR(100),
    provider VARCHAR(100),
    permission_level VARCHAR(50) DEFAULT 'ecosystem',
    ecosystem_restricted BOOLEAN DEFAULT FALSE,
    implemented BOOLEAN DEFAULT TRUE,
    system_level_enabled BOOLEAN DEFAULT TRUE,
    ecosystem_level_enabled BOOLEAN DEFAULT TRUE,
    agent_level_enabled BOOLEAN DEFAULT TRUE,
    async_support BOOLEAN DEFAULT FALSE,
    streaming_support BOOLEAN DEFAULT FALSE,
    capabilities JSONB DEFAULT '[]',
    config_schema JSONB DEFAULT '{}',
    validation_schema JSONB DEFAULT '{}',
    prompt_template TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

**Categories**:
- `search`: Web search tools (Tavily, browser, Wikipedia)
- `vector_db`: RAG tools (upload, search, delete)
- `mcp_admin`: MCP admin server tools
- `system`: System utilities
- `communication`: Email, notifications
- `data`: Data processing and transformation

#### **ecosystem_tool_config**
Per-ecosystem tool configurations.

```sql
CREATE TABLE ecosystem_tool_config (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    tool_id VARCHAR(255) NOT NULL,
    is_enabled BOOLEAN DEFAULT TRUE,
    config JSONB DEFAULT '{}',
    custom_prompt TEXT,
    require_confirmation BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(ecosystem_id, tool_id)
);
```

### 3.4 Vector Database Tables

#### **ecosystem_documents**
Documents stored for RAG.

```sql
CREATE TABLE ecosystem_documents (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    filename VARCHAR(500) NOT NULL,
    file_path VARCHAR(1000),
    file_size INTEGER,
    mime_type VARCHAR(100),
    upload_date TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    status VARCHAR(50) DEFAULT 'pending',
    collection_name VARCHAR(255),
    chunk_count INTEGER DEFAULT 0,
    processing_metadata JSONB DEFAULT '{}',
    vector_id VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

#### **ecosystem_vector_collections**
Vector collections (ChromaDB references).

```sql
CREATE TABLE ecosystem_vector_collections (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    name VARCHAR(255) NOT NULL,
    description TEXT,
    embedding_model VARCHAR(255),
    chunk_size INTEGER DEFAULT 1000,
    chunk_overlap INTEGER DEFAULT 200,
    document_count INTEGER DEFAULT 0,
    total_chunks INTEGER DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(ecosystem_id, name)
);
```

### 3.5 Indexes

Critical indexes for performance:

```sql
-- Conversations
CREATE INDEX idx_conversations_ecosystem ON conversations(ecosystem_id);
CREATE INDEX idx_conversations_user ON conversations(user_id);
CREATE INDEX idx_conversations_agent ON conversations(agent_id);
CREATE INDEX idx_conversations_created ON conversations(created_at DESC);

-- Messages
CREATE INDEX idx_messages_conversation ON messages(conversation_id);
CREATE INDEX idx_messages_created ON messages(created_at DESC);

-- Tasks
CREATE INDEX idx_tasks_ecosystem ON tasks(ecosystem_id);
CREATE INDEX idx_tasks_status ON tasks(status);
CREATE INDEX idx_tasks_schedule ON tasks(schedule);
CREATE INDEX idx_tasks_next_run ON tasks(next_run);
CREATE INDEX idx_tasks_function ON tasks(function_name);

-- Provider Models
CREATE INDEX idx_provider_models_provider ON provider_models(provider);
CREATE INDEX idx_provider_models_available ON provider_models(is_available);
CREATE INDEX idx_provider_models_function_calling ON provider_models(supports_function_calling);
CREATE INDEX idx_provider_models_pricing ON provider_models(input_price_per_1m_tokens, output_price_per_1m_tokens);

-- Documents
CREATE INDEX idx_documents_ecosystem ON ecosystem_documents(ecosystem_id);
CREATE INDEX idx_documents_status ON ecosystem_documents(status);
CREATE INDEX idx_documents_collection ON ecosystem_documents(collection_name);
```

---

## 4. Multi-Tenancy System

### 4.1 Ecosystem Architecture

**Ecosystem** = Isolated tenant environment with:
- Dedicated agents
- Isolated conversations
- Separate tool configurations
- Independent model settings
- Isolated vector collections

**Hierarchy**:
```
System
└── Ecosystems (Tenants)
    ├── Users (via UserEcosystemMembership)
    ├── Agents
    ├── Conversations
    ├── Documents
    └── Tool Configs
```

### 4.2 Data Isolation

#### **Database Level**
- Foreign key constraints to `ecosystem_id`
- Query filters enforce ecosystem boundaries
- No cross-ecosystem data leakage

#### **API Level**
```python
# All ecosystem-scoped endpoints check membership
def get_current_ecosystem(
    ecosystem_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    if not membership:
        raise HTTPException(403, "Not a member of this ecosystem")
    
    return ecosystem
```

#### **Vector Database Level**
- Collection names include ecosystem ID: `ecosystem_{id}_{collection_name}`
- Queries filtered by collection
- No cross-ecosystem vector search

### 4.3 Configuration Cascade

**3-Level Hierarchy**:
1. **System Level**: Global defaults
2. **Ecosystem Level**: Tenant-specific overrides
3. **Agent Level**: Agent-specific overrides

```python
# CascadingConfigManager logic
def get_setting(self, ecosystem_id: int, agent_id: int, setting_key: str):
    # 1. Check agent settings
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if setting_key in agent.settings:
        return agent.settings[setting_key]
    
    # 2. Check ecosystem settings
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if setting_key in ecosystem.settings:
        return ecosystem.settings[setting_key]
    
    # 3. Fall back to system defaults
    return SYSTEM_DEFAULTS.get(setting_key)
```

### 4.4 User-Ecosystem Membership

```sql
CREATE TABLE user_ecosystem_membership (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    role VARCHAR(50) DEFAULT 'member',
    joined_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(user_id, ecosystem_id)
);
```

**Roles per Ecosystem**:
- `owner`: Full control
- `admin`: Management access
- `member`: Standard access
- `viewer`: Read-only

---

## 5. Agent System

### 5.1 LangGraph Architecture

**Core Components**:
```python
# Agent State
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    tool_results: list
    iteration: int
    max_iterations: int
```

**Workflow Graph**:
```
START
  ↓
agent (LLM call)
  ↓
should_continue? 
  ├─ Yes → tools (execute tools) → agent
  └─ No  → END
```

**Implementation**:
```python
class UnifiedAgent:
    def __init__(self, agent_id: int, ecosystem_id: int, db: Session):
        self.agent = db.query(Agent).filter(Agent.id == agent_id).first()
        self.ecosystem_id = ecosystem_id
        self.workflow = self._build_workflow()
    
    def _build_workflow(self) -> CompiledGraph:
        # Create state graph
        workflow = StateGraph(AgentState)
        
        # Add nodes
        workflow.add_node("agent", self._agent_node)
        workflow.add_node("tools", self._tools_node)
        
        # Add edges
        workflow.add_edge(START, "agent")
        workflow.add_conditional_edges(
            "agent",
            self._should_continue,
            {True: "tools", False: END}
        )
        workflow.add_edge("tools", "agent")
        
        # Compile with checkpointing
        return workflow.compile(
            checkpointer=MemorySaver()
        )
    
    async def run(self, message: str) -> AsyncGenerator:
        config = {"configurable": {"thread_id": str(uuid.uuid4())}}
        
        async for chunk in self.workflow.astream(
            {"messages": [HumanMessage(content=message)]},
            config=config,
            stream_mode="values"
        ):
            yield chunk
```

### 5.2 Tool Integration

**Tool Adapter**:
```python
class LaborForgeToolAdapter:
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.tool_manager = get_tool_registry_manager(db)
    
    def create_langchain_tools(self, tool_ids: List[str]) -> List[BaseTool]:
        tools = []
        for tool_id in tool_ids:
            # Check if MCP tool (direct Python function)
            mcp_tool = self._load_mcp_tool(tool_id)
            if mcp_tool:
                tools.append(mcp_tool)
                continue
            
            # Otherwise load from registry
            tool_def = self.tool_manager.get_tool_definition(tool_id)
            ecosystem_config = self.tool_manager.get_ecosystem_tool_config(
                self.ecosystem_id, tool_id
            )
            
            if tool_def and ecosystem_config.get('is_enabled'):
                langchain_tool = self._create_tool(tool_id, tool_def, ecosystem_config)
                tools.append(langchain_tool)
        
        return tools
```

### 5.3 Model Selection

**Database-First Capability Detection**:
```python
def should_use_native_streaming(
    enabled_tools: List[str],
    provider: str,
    model: str,
    db: Session
) -> bool:
    if not enabled_tools:
        return True  # No tools, use native
    
    # PRIMARY: Check provider_models database
    from modules.providers.model_metadata import supports_function_calling
    has_function_calling = supports_function_calling(db, provider, model)
    
    if has_function_calling is not None:
        if not has_function_calling:
            logger.warning(f"Model {provider}/{model} doesn't support function calling (source: database)")
            return True  # Native streaming without tools
        # Has function calling, continue to provider check
    
    # FALLBACK: Use CapabilityDataManager (YAML)
    capability_manager = CapabilityDataManager()
    supports_fc = capability_manager.supports_function_calling(provider, model)
    
    if not supports_fc:
        return True
    
    # Model supports function calling, use agent pipeline
    return False
```

### 5.4 Conversation Routing

**Two Paths**:

1. **Native Streaming** (Simple, fast)
   - Direct LLM API call
   - SSE (Server-Sent Events) streaming
   - No tool support
   - Used when no tools enabled or model doesn't support function calling

2. **Agent Pipeline** (Advanced, with tools)
   - LangGraph workflow
   - Tool calling support
   - Multi-turn conversations
   - Used when tools enabled and model supports function calling

```python
async def create_conversation_message(
    conversation_id: int,
    content: str,
    role: str,
    db: Session
):
    conversation = db.query(Conversation).filter(...).first()
    agent = db.query(Agent).filter(...).first()
    
    enabled_tools = agent.tools or []
    use_native = should_use_native_streaming(
        enabled_tools,
        conversation.provider,
        conversation.model,
        db
    )
    
    if use_native:
        # Native streaming path
        async for chunk in native_stream_response(...):
            yield chunk
    else:
        # Agent pipeline path
        unified_agent = UnifiedAgent(agent.id, conversation.ecosystem_id, db)
        async for chunk in unified_agent.run(content):
            yield chunk
```

---

## 6. Model Management

### 6.1 Provider Factory Pattern

**Dynamic Provider Loading**:
```python
def get_provider_client(
    provider: str,
    cfg: Dict[str, Any],
    ecosystem_id: int = None
):
    """Factory function to get provider-specific client."""
    
    # Get provider configuration
    config_manager = CascadingConfigManager()
    provider_config = config_manager.get_provider_config(ecosystem_id, provider)
    
    # Merge configurations
    merged_config = {**provider_config, **cfg}
    
    # Get client class
    client_class_name = merged_config.get("client_class")
    if not client_class_name:
        raise ValueError(f"No client_class for provider {provider}")
    
    # Dynamic import
    module_name, class_name = client_class_name.rsplit(".", 1)
    module = importlib.import_module(module_name)
    client_class = getattr(module, class_name)
    
    # Instantiate client
    return client_class(
        api_key=merged_config.get("api_key"),
        **merged_config.get("client_params", {})
    )
```

### 6.2 Model Metadata System

**Data Sources** (Hybrid Approach):

1. **Hardcoded Free-Tier Models** (10+ models)
   - Guaranteed zero-cost defaults
   - OpenRouter free tier (gpt-oss-120b, llama-3.1-405b, etc.)
   - Local Ollama models (bge-m3, stablelm2, llama3.2-vision)

2. **LiteLLM Bulk Seed** (200+ models)
   - Pricing data from LiteLLM's `model_cost_map`
   - OpenAI, Anthropic, Google, Cohere, etc.
   - Automatically seeded during reset

3. **Agent Research** (Dynamic)
   - Admin Agent researches new models
   - Web search for official documentation
   - Verified capability extraction
   - Stored with verification URLs

**Seeding Process**:
```python
def seed_provider_models(db: Session):
    # Phase 1: Hardcoded free-tier models
    free_tier_models = [
        {
            "provider": "openrouter",
            "model_name": "openai/gpt-oss-120b",
            "supports_function_calling": True,
            "input_price_per_1m_tokens": 0.0,
            "output_price_per_1m_tokens": 0.0,
            "data_source": "hardcoded_free_tier"
        },
        # ... more free models
    ]
    
    # Phase 2: LiteLLM bulk seed
    from litellm import model_cost
    for model_id, pricing in model_cost.items():
        upsert_model(db, {
            "model_name": model_id,
            "input_price_per_1m_tokens": pricing.get("input_cost_per_token", 0) * 1_000_000,
            "data_source": "litellm_bulk_seed"
        })
    
    # Phase 3: Curated YAML (optional)
    # Load from imports/models/curated_models.yaml
```

### 6.3 Weekly Model Sync

**Automated Discovery**:
```python
# Scheduled task (Monday 2 AM UTC)
{
    "function_name": "execute_agent_task",
    "schedule": "0 2 * * 1",
    "input_data": {
        "agent_id": admin_agent.id,
        "message": "Please sync models from all configured providers..."
    }
}
```

**Agent Workflow**:
1. Admin Agent receives sync message
2. Uses `sync_models_from_provider` tool for each provider
3. Tool queries provider API (e.g., OpenRouter's `/models`)
4. Compares API results with database
5. Adds new models with basic info + LiteLLM pricing
6. Marks deprecated models as unavailable
7. Returns summary report

**MCP Tool**:
```python
@tool
def sync_models_from_provider(provider: str, ecosystem_id: int = 1) -> str:
    """Discover new models from provider API and sync to database."""
    from modules.providers.model_metadata import sync_models_from_provider_api
    
    db = SessionLocal()
    try:
        result = sync_models_from_provider_api(db, provider, ecosystem_id)
        
        new_models = result.get("new_models", [])
        summary = f"Successfully synced models from {provider}. "
        summary += f"Found {len(new_models)} new models."
        
        if new_models:
            models_preview = ", ".join(new_models[:10])
            summary += f" New models: {models_preview}"
        
        return summary
    finally:
        db.close()
```

---

## 7. MCP Tool System

### 7.1 MCP Server Architecture

**MCP Servers** (12 servers providing 319+ tools):

1. **Admin MCP Server** (`mcp-admin:8080`)
   - System monitoring and administration
   - Model provider management
   - Platform health checks
   - User and agent management
   - **Tools**: 25+ (get_system_stats, sync_models_from_provider, etc.)

2. **Search MCP Server** (`search_server.py`)
   - Web search and information retrieval
   - Tavily AI-powered search
   - Wikipedia integration
   - **Tools**: 3 (tavily_search, wikipedia_search, web_search)

3. **Memory MCP Server** (`memory_server.py`)
   - Agent memory management
   - Persistent knowledge storage
   - Memory retrieval and association
   - **Tools**: 5 (save_agent_memory, recall_agent_memory, etc.)

4. **Workflow MCP Server** (`workflow_server.py`)
   - Agent task coordination
   - Conversation management
   - Multi-agent orchestration
   - **Tools**: 5 (create_agent_task, start_agent_conversation, etc.)

5. **Content MCP Server** (`content_server.py`)
   - Document and file management
   - Content authoring workflows
   - Report generation
   - **Tools**: 13 (save_report, create_document_file, etc.)

6. **Vector MCP Server** (`vector_server.py`)
   - Vector database operations
   - Document chunking and embedding
   - Semantic search capabilities
   - **Tools**: 9 (vector_search_documents, vector_upload_document, etc.)

7. **Human Interaction MCP Server** (`human_interaction_server.py`)
   - User communication channels
   - Human-agent interaction
   - Escalation handling
   - **Tools**: 5 (contact_human, find_user, etc.)

8. **Communication MCP Server** (`communication_server.py`)
   - Email and messaging
   - Notification systems
   - Communication workflows
   - **Tools**: 5 (send_email, receive_email, etc.)

9. **Analytics MCP Server** (`analytics_server.py`)
   - Data analysis and reporting
   - Performance metrics
   - Usage analytics
   - **Tools**: 6 (get_analytics_report, etc.)

10. **Media MCP Server** (`media_server.py`)
    - Image and video processing
    - Media generation and manipulation
    - File format conversions
    - **Tools**: 7 (generate_image, process_video, etc.)

11. **Collaboration MCP Server** (`collaboration_server.py`)
    - Agent discovery and coordination
    - Cross-agent communication
    - Collaborative workflows
    - **Tools**: 7 (discover_agents_by_capability, etc.)

12. **Platform Debug MCP Server** (`mcp-platform-debug:8080`)
    - Secure platform debugging facade
    - Bounded health, logs, traces, integrity, MCP audits, test status, and guarded recovery planning
    - Designed for platform agents and trusted local external coding agents

13. **Additional MCP Servers**
    - Discovery, Social, Voice, etc.

### 7.2 MCP Tool Discovery

**Automatic Discovery Process**:
```python
# MCP servers register themselves in MCPServerInstance table
server = MCPServerInstance(
    definition_id=admin_definition.id,
    ecosystem_id=None,  # Platform-wide
    instance_name="admin-mcp-server",
    connection_config={
        "url": "http://mcp-admin:8080/mcp",
        "transport": "sse",
        "timeout": 60
    }
)

# Tool discovery automatically finds available tools
from modules.mcp.tool_discovery import get_tool_discovery_service
discovery_service = get_tool_discovery_service()
await discovery_service.discover_and_sync_tools(server.id)
    
# Tools are stored in MCPDiscoveredTool table with schemas and metadata
# No manual registration needed - discovery is automatic
```

### 7.3 MCP Tool Execution

**MCP Execution Pipeline**:
```python
async def execute_mcp_tool(agent_id: int, tool_name: str, arguments: Dict):
    # 1. Get MCP tool factory
    from modules.mcp.tool_execution import get_mcp_tool_factory
    factory = get_mcp_tool_factory()

    # 2. Create tools for agent (with permissions and filtering)
    agent_tools = factory.create_tools_for_agent(
        agent_id=agent_id,
        ecosystem_id=agent.ecosystem_id
    )

    # 3. Find the specific tool
    tool = next((t for t in agent_tools if t.name == tool_name), None)
    if not tool:
        raise ToolNotFoundError(f"MCP tool {tool_name} not available")

    # 4. Execute tool via MCP protocol
    result = await tool._arun(**arguments)
    
    # 5. Log execution with analytics
    log_mcp_tool_call(agent_id, tool_name, arguments, result, success=True)
    
    return result
```

---

## 7.1 Protocol & Interoperability Stack

LaborForge layers standard and native protocols. Full reference: [PROTOCOL_STACK.md](../architecture/PROTOCOL_STACK.md).

| Layer | Wire | Endpoints |
|-------|------|-----------|
| MCP | Tool execution | `/.well-known/mcp.json`, MCP server URLs |
| A2A | External agents | `/.well-known/agent.json`, `/a2a/v1/` |
| ADP (semantics) | Internal discovery | `/api/discovery`, `AgentDiscoveryService` |
| Federation | Instance trust | `/api/federation/v1`, Instance Cards |
| External Tools | IDE integrations | `/api/external/tools/*` |
| ActivityPub | Social federation | `/.well-known/webfinger`, NodeInfo |

**Code**: `modules/protocols/a2a/`, `modules/api/federation.py`, `modules/api/agent_discovery.py`, `modules/api/external_tools.py`, `runtime/api.py` (well-known mounts).

---

## 8. Scheduling System

> **Updated 2026-06**: Runtime scheduling is **Celery Beat + Celery workers**, not APScheduler. The configuration samples below are **historical**; use `modules/celery_app.py` `beat_schedule` and [CELERY_MIGRATION_GUIDE.md](../architecture/celery/CELERY_MIGRATION_GUIDE.md) for current behavior.

### 8.1 Historical: APScheduler (removed)

**Configuration**:
```python
# Jobstore: PostgreSQL (same DB as app)
jobstores = {
    'default': SQLAlchemyJobStore(
        url=DATABASE_URL,
        engine_options={
            'pool_size': 5,
            'max_overflow': 10,
            'pool_pre_ping': True,
            'pool_recycle': 3600
        }
    )
}

# Executor: AsyncIO for non-blocking
executors = {
    'default': AsyncIOExecutor()
}

# Job defaults
job_defaults = {
    'coalesce': False,  # Run each missed job
    'max_instances': 3,  # Max concurrent instances
    'misfire_grace_time': 30  # 30-second grace period
}

scheduler = AsyncIOScheduler(
    jobstores=jobstores,
    executors=executors,
    job_defaults=job_defaults
)
```

### 8.2 Task Loading

**Startup Process**:
```python
async def _load_tasks_from_database(self):
    """Load existing tasks from database and schedule them."""
    db = SessionLocal()
    try:
        # Get all scheduled tasks
        tasks = db.query(Task).filter(
            Task.status.in_(["scheduled", "pending"]),
            Task.schedule.isnot(None)
        ).all()
        
        scheduler = self._get_scheduler()
        
        for task in tasks:
            try:
                # Schedule the task
                scheduler.add_job(
                    execute_task_job,
                    CronTrigger.from_crontab(task.schedule),
                    id=task.task_id,
                    name=task.description,
                    replace_existing=True,
                    args=[task.task_id]
                )
                logger.info(f"Scheduled task: {task.description}")
            except Exception as e:
                logger.error(f"Error scheduling task {task.task_id}: {e}")
        
        logger.info(f"Loaded {len(tasks)} tasks from database")
    finally:
        db.close()
```

### 8.3 Task Execution

**Task Router**:
```python
async def _execute_task_by_id(self, task_id: str):
    db = SessionLocal()
    try:
        task = db.query(Task).filter(Task.task_id == task_id).first()
        
        # Update status
        task.status = "running"
        task.last_run = datetime.now(timezone.utc)
        db.commit()
        
        # Route based on function_name
        if task.function_name == "execute_agent_task":
            result = await self._execute_agent_task(task, db)
        elif task.function_name == "rag_document_processing":
            result = await self._execute_rag_document_processing(task, db)
        elif task.function_name == "calculate_platform_metrics":
            result = await self._execute_system_metric_calculation(task)
        else:
            result = await self._execute_custom_task(task)
        
        # Update with result
        task.status = "completed"
        task.result = json.dumps(result)
        task.next_run = self._calculate_next_run(task)
        db.commit()
        
    except Exception as e:
        task.status = "failed"
        task.error = str(e)
        task.retry_count += 1
        db.commit()
    finally:
        db.close()
```

### 8.4 Agent Task Execution

**Creating Agent Conversations**:
```python
async def _execute_agent_task(self, task: Task, db: Session) -> Dict:
    """Execute agent task by creating a conversation."""
    try:
        # Get agent
        agent_id = task.input_data.get("agent_id") or task.target_agent_id
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        
        # Get/create system user
        system_user = db.query(User).filter(User.username == "system").first()
        if not system_user:
            system_user = User(
                username="system",
                email="system@laborforge.local",
                role="admin",
                hashed_password=""
            )
            db.add(system_user)
            db.commit()
        
        # Create conversation
        conversation = Conversation(
            ecosystem_id=task.ecosystem_id or agent.ecosystem_id,
            user_id=system_user.id,
            title=f"Scheduled Task: {task.description[:50]}",
            agent_id=agent.id,
            model=f"{agent.provider}:{agent.model}",
            provider=agent.provider
        )
        db.add(conversation)
        db.commit()
        
        # Send message to agent
        message_content = task.input_data.get("message", "Execute scheduled task")
        response = await create_conversation_message(
            conversation_id=conversation.id,
            content=message_content,
            role="user",
            db=db
        )
        
        return {
            "success": True,
            "conversation_id": conversation.id,
            "agent_name": agent.name,
            "message_sent": message_content
        }
    except Exception as e:
        logger.error(f"Failed to execute agent task: {e}")
        return {
            "success": False,
            "error": str(e)
        }
```

---

## 9. Vector Database & RAG

### 9.1 ChromaDB Integration

**Configuration**:
```python
# Persistent storage
chroma_client = chromadb.PersistentClient(
    path="./data/chroma_db"
)

# Collection naming
collection_name = f"ecosystem_{ecosystem_id}_{collection_name}"

# Embedding function
embedding_function = get_embedding_function(
    model=embedding_model,
    provider=provider
)

collection = chroma_client.get_or_create_collection(
    name=collection_name,
    embedding_function=embedding_function,
    metadata={
        "ecosystem_id": ecosystem_id,
        "created_at": datetime.now().isoformat()
    }
)
```

### 9.2 Document Processing Pipeline

**Upload Flow**:
```
1. File Upload → FastAPI endpoint
   ↓
2. Save to File Storage (local/S3)
   ↓
3. Create EcosystemDocument record
   ↓
4. Create RAG Processing Task
   ↓
5. Scheduler picks up task
   ↓
6. Document Processor:
   - Extracts text
   - Chunks content
   - Generates embeddings
   - Stores in ChromaDB
   ↓
7. Update document status: "completed"
```

**Chunking Strategy**:
```python
def smart_chunk_document(text: str, chunk_size: int = 1000, overlap: int = 200):
    """Smart chunking that respects semantic boundaries."""
    
    # 1. Split by paragraphs
    paragraphs = text.split("\n\n")
    
    # 2. Group into chunks
    chunks = []
    current_chunk = ""
    
    for para in paragraphs:
        if len(current_chunk) + len(para) < chunk_size:
            current_chunk += para + "\n\n"
        else:
            if current_chunk:
                chunks.append(current_chunk.strip())
            current_chunk = para + "\n\n"
    
    if current_chunk:
        chunks.append(current_chunk.strip())
    
    # 3. Add overlap
    overlapped_chunks = []
    for i, chunk in enumerate(chunks):
        if i > 0:
            # Add last N chars from previous chunk
            prev_overlap = chunks[i-1][-overlap:]
            chunk = prev_overlap + "\n\n" + chunk
        overlapped_chunks.append(chunk)
    
    return overlapped_chunks
```

### 9.3 Semantic Search

**Query Flow**:
```python
def search_documents(
    query: str,
    ecosystem_id: int,
    collection_name: str = "default",
    top_k: int = 5
) -> List[Dict]:
    """Semantic search across ecosystem documents."""
    
    # 1. Get collection
    full_collection_name = f"ecosystem_{ecosystem_id}_{collection_name}"
    collection = chroma_client.get_collection(full_collection_name)
    
    # 2. Generate query embedding
    query_embedding = embedding_function([query])[0]
    
    # 3. Search ChromaDB
    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        include=["documents", "metadatas", "distances"]
    )
    
    # 4. Format results
    search_results = []
    for i in range(len(results['ids'][0])):
        search_results.append({
            "chunk_id": results['ids'][0][i],
            "content": results['documents'][0][i],
            "metadata": results['metadatas'][0][i],
            "similarity": 1 - results['distances'][0][i]  # Convert distance to similarity
        })
    
    return search_results
```

### 9.4 RAG Integration with Agents

**Context Injection**:
```python
def build_rag_context(query: str, ecosystem_id: int) -> str:
    """Build RAG context from vector search."""
    
    # Search relevant documents
    results = search_documents(query, ecosystem_id, top_k=5)
    
    # Build context
    context_parts = ["Here is relevant context from the knowledge base:"]
    
    for i, result in enumerate(results, 1):
        context_parts.append(f"\n[Source {i}]")
        context_parts.append(result['content'])
        context_parts.append(f"(Relevance: {result['similarity']:.2%})")
    
    return "\n".join(context_parts)

# In agent conversation
if agent.uses_rag:
    rag_context = build_rag_context(user_message, ecosystem_id)
    system_prompt += f"\n\n{rag_context}"
```

---

## 10. API Layer

### 10.1 Endpoint Structure

**Base URL**: `http://localhost:8000/api`

**Core Endpoints**:

```
Authentication:
POST   /api/auth/login
POST   /api/auth/logout
GET    /api/auth/me

Ecosystems:
GET    /api/ecosystems
GET    /api/ecosystems/{id}
POST   /api/ecosystems
PUT    /api/ecosystems/{id}
DELETE /api/ecosystems/{id}

Agents:
GET    /api/ecosystems/{ecosystem_id}/agents
GET    /api/agents/{id}
POST   /api/agents
PUT    /api/agents/{id}
DELETE /api/agents/{id}

Conversations:
GET    /api/conversations
GET    /api/conversations/{id}
POST   /api/conversations
DELETE /api/conversations/{id}

Messages:
GET    /api/conversations/{conversation_id}/messages
POST   /api/conversations/{conversation_id}/messages
POST   /api/conversations/{conversation_id}/stream

Tasks:
GET    /api/tasks
GET    /api/tasks/{task_id}
POST   /api/tasks
PUT    /api/tasks/{task_id}
DELETE /api/tasks/{task_id}
POST   /api/tasks/{task_id}/trigger

Documents:
GET    /api/documents
POST   /api/documents/upload
DELETE /api/documents/{id}
GET    /api/documents/search

Settings:
GET    /api/settings/ecosystem/{ecosystem_id}
PUT    /api/settings/ecosystem/{ecosystem_id}
GET    /api/settings/tools
PUT    /api/settings/tools/{tool_id}
```

### 10.2 Request/Response Models

**Pydantic Schemas**:
```python
class ConversationCreate(BaseModel):
    ecosystem_id: int
    agent_id: int
    title: Optional[str] = None

class ConversationResponse(BaseModel):
    id: int
    ecosystem_id: int
    user_id: int
    agent_id: int
    title: str
    provider: str
    model: str
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True

class MessageCreate(BaseModel):
    content: str
    role: str = "user"

class MessageResponse(BaseModel):
    id: int
    conversation_id: int
    role: str
    content: str
    tool_calls: Optional[List[Dict]] = None
    created_at: datetime
    
    class Config:
        from_attributes = True
```

### 10.3 Streaming Responses

**SSE (Server-Sent Events)**:
```python
@router.post("/conversations/{conversation_id}/stream")
async def stream_conversation_message(
    conversation_id: int,
    message: MessageCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    async def event_generator():
        async for chunk in create_conversation_message(
            conversation_id,
            message.content,
            message.role,
            db
        ):
            yield f"data: {json.dumps(chunk)}\n\n"
    
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream"
    )
```

### 10.4 Error Handling

**Standardized Error Responses**:
```python
class APIError(BaseModel):
    error: str
    detail: str
    status_code: int

# Exception handler
@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.detail,
            "detail": str(exc),
            "status_code": exc.status_code
        }
    )
```

---

## 11. Authentication & Security

### 11.1 JWT Authentication

**Token Generation**:
```python
def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    
    return encoded_jwt
```

**Token Verification**:
```python
async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> User:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: int = payload.get("sub")
        
        if user_id is None:
            raise HTTPException(401, "Invalid authentication credentials")
    except JWTError:
        raise HTTPException(401, "Invalid authentication credentials")
    
    user = db.query(User).filter(User.id == user_id).first()
    
    if user is None:
        raise HTTPException(401, "User not found")
    
    return user
```

### 11.2 Password Hashing

```python
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)
```

### 11.3 CORS Configuration

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Frontend URL
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)
```

### 11.4 API Key Management

**Encrypted Storage**:
```python
# API keys stored in JSONB with encryption
from cryptography.fernet import Fernet

def encrypt_api_key(api_key: str) -> str:
    key = os.getenv("ENCRYPTION_KEY")
    f = Fernet(key)
    return f.encrypt(api_key.encode()).decode()

def decrypt_api_key(encrypted_key: str) -> str:
    key = os.getenv("ENCRYPTION_KEY")
    f = Fernet(key)
    return f.decrypt(encrypted_key.encode()).decode()
```

---

## 12. Configuration Management

### 12.1 Environment Variables

**`.env` File**:
```bash
# Database
DATABASE_URL=postgresql://postgres:postgres@postgres:5432/app_db

# Security
SECRET_KEY=your-secret-key-here
ENCRYPTION_KEY=your-encryption-key-here

# API Keys (optional, can be set in UI)
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...
TAVILY_API_KEY=tvly-...

# Vector DB
CHROMA_DB_PATH=./data/chroma_db

# Scheduler
SCHEDULER_ENABLED=true

# Logging
LOG_LEVEL=INFO
```

### 12.2 Cascading Configuration

**System → Ecosystem → Agent**:
```python
class CascadingConfigManager:
    def get_setting(self, ecosystem_id: int, agent_id: int, key: str):
        """Get setting with fallback hierarchy."""
        
        # 1. Agent level
        if agent_id:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and key in agent.settings:
                return agent.settings[key]
        
        # 2. Ecosystem level
        if ecosystem_id:
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and key in ecosystem.settings:
                return ecosystem.settings[key]
        
        # 3. System level
        return self.system_defaults.get(key)
    
    def get_provider_config(self, ecosystem_id: int, provider: str) -> Dict:
        """Get provider configuration with cascading."""
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        
        provider_configs = ecosystem.settings.get("provider_configs", {})
        provider_config = provider_configs.get(provider, {})
        
        # Merge with system defaults
        system_provider_config = self.system_defaults.get("providers", {}).get(provider, {})
        
        return {**system_provider_config, **provider_config}
```

---

## 13. File Storage

### 13.1 Storage Providers

**Supported Backends**:
```python
FILE_STORAGE_PROVIDERS = {
    "local": LocalFileStorage,
    "s3": S3FileStorage,
    "azure": AzureBlobStorage,
    "gcs": GoogleCloudStorage
}
```

**Configuration**:
```python
class FileStorageConfig(BaseModel):
    provider: str  # "local", "s3", "azure", "gcs"
    base_path: Optional[str] = None  # For local
    bucket_name: Optional[str] = None  # For cloud
    access_key: Optional[str] = None
    secret_key: Optional[str] = None
    region: Optional[str] = None
```

### 13.2 Document Upload

**Upload Flow**:
```python
@router.post("/documents/upload")
async def upload_document(
    file: UploadFile,
    ecosystem_id: int,
    collection_name: str = "default",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user)
):
    # 1. Save to storage
    storage_provider = get_storage_provider(ecosystem_id)
    file_path = await storage_provider.save(file, ecosystem_id)
    
    # 2. Create document record
    document = EcosystemDocument(
        ecosystem_id=ecosystem_id,
        filename=file.filename,
        file_path=file_path,
        file_size=file.size,
        mime_type=file.content_type,
        status="pending",
        collection_name=collection_name
    )
    db.add(document)
    db.commit()
    
    # 3. Create processing task
    task = Task(
        task_id=str(uuid.uuid4()),
        ecosystem_id=ecosystem_id,
        function_name="rag_document_processing",
        description=f"Vectorize '{file.filename}'",
        input_data={"document_id": document.id},
        status="scheduled"
    )
    db.add(task)
    db.commit()
    
    return {"document_id": document.id, "status": "processing"}
```

---

## 14. Deployment Architecture

### 14.1 Docker Services

**docker-compose.dev.yml**:
```yaml
version: '3.8'

services:
  postgres:
    image: postgres:15
    volumes:
      - postgres_data:/var/lib/postgresql/data
    environment:
      POSTGRES_DB: app_db
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 10s
      timeout: 5s
      retries: 5

  backend:
    build:
      context: ../
      dockerfile: Dockerfile
    volumes:
      - ../:/app
      - ./data:/app/data
    ports:
      - "8000:8000"
    depends_on:
      postgres:
        condition: service_healthy
    environment:
      DATABASE_URL: postgresql://postgres:postgres@postgres:5432/app_db
      CHROMA_DB_PATH: /app/data/chroma_db
    command: uvicorn modules.main:app --host 0.0.0.0 --port 8000 --reload

  frontend:
    build:
      context: ../frontend
      dockerfile: Dockerfile
    volumes:
      - ../frontend:/app
      - /app/node_modules
    ports:
      - "3000:3000"
    depends_on:
      - backend
    environment:
      VITE_API_URL: http://localhost:8000
    command: npm run dev

volumes:
  postgres_data:
```

### 14.2 Production Deployment

**Key Differences**:
- No volume mounts (baked into images)
- Secrets from environment or secrets manager
- HTTPS/SSL termination
- Load balancer
- Database connection pooling
- CDN for frontend assets

**Recommended Stack**:
- **Hosting**: AWS ECS, Google Cloud Run, or DigitalOcean App Platform
- **Database**: Managed PostgreSQL (RDS, Cloud SQL)
- **Vector DB**: Persistent volume with backups
- **Load Balancer**: Application load balancer with SSL
- **CDN**: CloudFlare or AWS CloudFront

---

## 15. Monitoring & Logging

### 15.1 Logging Configuration

```python
import logging
from logging.handlers import RotatingFileHandler

# Configure logger
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        RotatingFileHandler(
            'logs/app.log',
            maxBytes=10485760,  # 10MB
            backupCount=10
        ),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)
```

### 15.2 Key Metrics

**Database Queries**:
- Query execution time
- Connection pool stats
- Slow query log

**API Performance**:
- Request latency (p50, p95, p99)
- Error rate
- Throughput (requests/second)

**Agent Metrics**:
- Tool call success rate
- Average conversation length
- Token usage per conversation

**System Health**:
- CPU usage
- Memory usage
- Disk I/O
- Database connections

---

## 16. Performance Optimization

### 16.1 Database Optimization

**Connection Pooling**:
```python
engine = create_engine(
    DATABASE_URL,
    pool_size=20,
    max_overflow=40,
    pool_pre_ping=True,
    pool_recycle=3600
)
```

**Query Optimization**:
- Strategic indexes on foreign keys
- Eager loading for relationships
- Query result caching

### 16.2 Caching Strategy

**Redis (Optional)**:
```python
import redis

redis_client = redis.Redis(
    host='localhost',
    port=6379,
    db=0,
    decode_responses=True
)

# Cache model metadata
def get_model_metadata(provider: str, model: str):
    cache_key = f"model:{provider}:{model}"
    
    # Check cache
    cached = redis_client.get(cache_key)
    if cached:
        return json.loads(cached)
    
    # Query database
    model_data = db.query(ProviderModel).filter(...).first()
    
    # Cache for 1 hour
    redis_client.setex(
        cache_key,
        3600,
        json.dumps(model_data)
    )
    
    return model_data
```

---

## 17. Maintenance Procedures

### 17.1 Database Backup

```bash
# Backup
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    pg_dump -U postgres app_db > backup_$(date +%Y%m%d_%H%M%S).sql

# Restore
docker-compose -f docker/docker-compose.dev.yml exec -T postgres \
    psql -U postgres app_db < backup_20251001_140000.sql
```

### 17.2 Migration Management

```bash
# Create migration
alembic revision --autogenerate -m "Add new column"

# Apply migrations
alembic upgrade head

# Rollback
alembic downgrade -1
```

### 17.3 Scheduled Maintenance

**Weekly**:
- Database backups
- Log rotation
- Unused data cleanup

**Monthly**:
- Security updates
- Dependency updates
- Performance review

---

## Appendix A: Technology Versions

- Python: 3.11+
- FastAPI: 0.104+
- SQLAlchemy: 2.0+
- Alembic: 1.12+
- PostgreSQL: 15
- React: 18
- TypeScript: 5.0+
- LangGraph: 0.0.40+
- ChromaDB: 0.4+
- Celery: 5.x (Beat + workers)

---

## Appendix B: Key Files Reference

```
laborforge/
├── modules/
│   ├── main.py                    # FastAPI application
│   ├── models.py                  # SQLAlchemy models
│   ├── database.py                # Database connection
│   ├── cascading_config.py        # Configuration manager
│   ├── scheduler.py               # Task scheduler
│   ├── agents/
│   │   └── unified_agent.py       # LangGraph agent
│   ├── api/
│   │   ├── conversations.py       # Chat API
│   │   ├── agents.py              # Agent management
│   │   └── tasks.py               # Task management
│   ├── providers/
│   │   ├── factory.py             # Provider factory
│   │   └── model_metadata.py      # Model management
│   ├── tools/
│   │   ├── langchain_adapter.py   # Tool adapter
│   │   └── mcp_admin_tools.py     # MCP tools
│   └── mcp_servers/
│       └── admin/
│           └── server.py          # MCP admin server
├── frontend/
│   ├── src/
│   │   ├── pages/                 # Page components
│   │   ├── components/            # Reusable components
│   │   └── api/                   # API client
│   └── vite.config.ts             # Vite configuration
├── docker/
│   └── docker-compose.dev.yml     # Docker services
├── alembic/
│   └── versions/                  # Database migrations
└── docs/
    └── technical-overview/        # This documentation
```

---

---

## 21. Recent Developments

### 21.1 Multi-Database Architecture (November 2025)

**Status**: ✅ Complete

**Features**:
- Per-ecosystem database isolation
- Support for PostgreSQL, MySQL, MongoDB, SQLite
- Database provider system with factory pattern
- SSL/TLS configuration and cloud provider presets
- Connection health monitoring and diagnostics
- Data residency policies for cross-ecosystem interactions
- Cascading configuration from Ecosystem 1 (admin)
- Backward compatibility with existing single-database setup

**Impact**:
- Complete data isolation between ecosystems
- Flexible database technology choice per ecosystem
- Enhanced security and compliance capabilities
- Support for legacy database integration

### 21.2 Enhanced Provider System (October-November 2025)

**Status**: ✅ Complete

**Providers Implemented**:
1. **LLM Providers** (10+): OpenAI, Anthropic, Google, OpenRouter, Ollama, HuggingFace, Groq, Mistral, Cohere, Perplexity
2. **Storage Providers** (5): Local, S3, Azure Blob, Google Cloud Storage, MinIO
3. **Vector Providers** (4): ChromaDB, Qdrant, Milvus, Pinecone
4. **Email Providers** (5): SMTP, SendGrid, AWS SES, Mailgun, Postmark
5. **Voice Providers** (1): ElevenLabs
6. **Video Providers** (1): Runway (in progress)
7. **Database Providers** (4): PostgreSQL, MySQL, MongoDB, SQLite

**Architecture**:
- Unified factory pattern across all provider types
- Dynamic provider instantiation based on configuration
- Provider-agnostic interfaces
- Cascading configuration support

### 21.3 LangGraph Migration (September-October 2025)

**Status**: ✅ Complete

**Changes**:
- Migrated from LangChain to LangGraph for agent execution
- Implemented stateful, graph-based conversation workflows
- Added async PostgreSQL checkpointer for state persistence
- Enhanced streaming support with tool execution visibility
- Integrated 40+ tools with dynamic registration

**Benefits**:
- More flexible conversation flows
- Better state management
- Improved debugging and observability
- Enhanced tool calling capabilities

### 21.4 MCP Integration (October 2025)

**Status**: ✅ Complete

**Features**:
- Model Context Protocol server integration
- Admin server for MCP management
- Runtime gateway for stdio MCP servers (Node.js)
- Automatic tool discovery from MCP servers
- Background synchronization
- Support for HeyGen, Firecrawl, and custom MCP servers
- Secure `platform-debug` MCP server for bounded platform diagnostics, log/trace lookup, integrity checks, MCP audits, and guarded recovery planning

**Impact**:
- Extensible tool ecosystem
- Third-party integration capabilities
- Standardized tool interface

### 21.5 Email System (September-October 2025)

**Status**: ✅ Complete

**Features**:
- **Outbound**: Multi-provider email sending (SMTP, SendGrid, AWS SES, Mailgun, Postmark)
- **Inbound**: Webhook and IMAP polling support
- **Agent Routing**: Emails route to specific agents by email address
- **Threading**: Proper email threading and reply handling
- **Scheduled Polling**: Automated IMAP polling every 60 seconds

**Use Cases**:
- Agent email communication
- Automated email responses
- Email-triggered workflows

### 21.6 RAG Pipeline Enhancements (August-September 2025)

**Status**: ✅ Complete

**Features**:
- **Smart Chunking**: 6 strategies (smart, semantic, fixed, paragraph, code-aware, table-aware)
- **Scheduled Processing**: Automatic document vectorization
- **Multi-Vector Support**: ChromaDB, Qdrant, Milvus, Pinecone
- **Semantic Search**: Context-aware document retrieval
- **Metadata Extraction**: Automatic metadata from documents

**Performance**:
- Parallel chunk processing
- Efficient embedding generation
- Optimized vector storage

### 21.7 Infrastructure Improvements (November 2025)

**Redis Caching**:
- Lazy connection initialization
- Ecosystem-aware caching
- Graceful fallback when unavailable
- Capability and pricing caching

**Nginx Dynamic DNS**:
- Per-request DNS resolution
- Prevents stale IP caching after container restarts
- Improved reliability in Docker environments

**Database Health Monitoring**:
- Migration status checking
- Connection health diagnostics
- Startup health checks
- Prevents model-database drift

### 21.8 In Progress

**Privacy System** (Phase 1 Complete):
- Privacy-aware data handling
- Consent management
- Data retention policies
- Phases 2-4 planned

**Video Integration**:
- Runway provider implementation
- Video generation capabilities
- Multi-modal agent support

**Performance Optimization**:
- Query optimization
- Caching improvements
- Connection pooling enhancements

---

**Document Version**: 0.9.x  
**Last Updated**: November 1, 2025  
**Maintainer**: LaborForge Development Team

