# LaborForge Database Schema Documentation

## Overview

LaborForge uses PostgreSQL as its primary database with SQLAlchemy ORM for data access. The schema is designed to support multi-ecosystem architecture with proper data isolation and comprehensive analytics tracking.

## Database Configuration

### Connection Details
- **Database**: PostgreSQL 15
- **Host**: `postgres` (Docker) or `localhost` (local)
- **Port**: 5432
- **Database Name**: `laborforge`
- **Default User**: `user`
- **Default Password**: `password`

### Connection String
```
postgresql://user:password@postgres:5432/laborforge
```

## Core Tables

### 1. Users Table
**Table Name**: `users`

**Purpose**: Store user accounts and authentication information.

**Schema**:
```sql
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    email VARCHAR(255) UNIQUE NOT NULL,
    username VARCHAR(100) UNIQUE NOT NULL,
    first_name VARCHAR(100),
    last_name VARCHAR(100),
    hashed_password VARCHAR(255) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    is_superuser BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_users_email ON users(email);
CREATE INDEX idx_users_username ON users(username);
CREATE INDEX idx_users_is_active ON users(is_active);
CREATE INDEX idx_users_is_superuser ON users(is_superuser);
```

**Sample Data**:
```sql
INSERT INTO users (email, username, first_name, last_name, hashed_password, is_superuser) VALUES
('webstravanza@gmail.com', 'admin', 'Eric', 'Admin', '$2b$12$...', true),
('user2@example.com', 'user2', 'Eric', 'User', '$2b$12$...', false);
```

### 2. Ecosystems Table
**Table Name**: `ecosystems`

**Purpose**: Multi-tenant ecosystem isolation.

**Schema**:
```sql
CREATE TABLE ecosystems (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    slug VARCHAR(255) UNIQUE NOT NULL,
    description TEXT,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_ecosystems_slug ON ecosystems(slug);
CREATE INDEX idx_ecosystems_is_active ON ecosystems(is_active);
```

**Sample Data**:
```sql
INSERT INTO ecosystems (name, slug, description) VALUES
('Admin', 'admin', 'System administration ecosystem'),
('Hipster Energy Club', 'hipster-energy-club', 'Creative energy ecosystem'),
('LaborForge', 'laborforge', 'AI development ecosystem'),
('Sonder Uncertainly', 'sonder-uncertainly', 'Uncertainty research ecosystem');
```

### 3. User Ecosystem Membership Table
**Table Name**: `user_ecosystem_memberships`

**Purpose**: Many-to-many relationship between users and ecosystems.

**Schema**:
```sql
CREATE TABLE user_ecosystem_memberships (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    role VARCHAR(50) DEFAULT 'member',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, ecosystem_id)
);
```

**Indexes**:
```sql
CREATE INDEX idx_user_ecosystem_memberships_user_id ON user_ecosystem_memberships(user_id);
CREATE INDEX idx_user_ecosystem_memberships_ecosystem_id ON user_ecosystem_memberships(ecosystem_id);
CREATE INDEX idx_user_ecosystem_memberships_role ON user_ecosystem_memberships(role);
```

**Sample Data**:
```sql
INSERT INTO user_ecosystem_memberships (user_id, ecosystem_id, role) VALUES
(1, 1, 'admin'),
(2, 2, 'member'),
(2, 3, 'member');
```

### 4. Agents Table
**Table Name**: `agents`

**Purpose**: Store AI agent configurations and definitions with adaptive response format support.

**Schema**:
```sql
CREATE TABLE agents (
    id SERIAL PRIMARY KEY,
    slug VARCHAR(255) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    persona VARCHAR(255),
    instructions TEXT,
    model VARCHAR(100),
    capabilities JSONB DEFAULT '[]',
    provider VARCHAR(50),
    tools JSONB DEFAULT '[]',
    confidence FLOAT DEFAULT 0.85,
    memory_scope VARCHAR(50) DEFAULT 'all',
    enabled BOOLEAN DEFAULT TRUE,
    is_platform_agent BOOLEAN DEFAULT FALSE,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    response_format VARCHAR(50),  -- 'react', 'natural', 'function_calling', 'auto'
    tool_prompt_template TEXT,
    tool_usage_analytics JSONB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_agents_ecosystem_id ON agents(ecosystem_id);
CREATE INDEX idx_agents_slug ON agents(slug);
CREATE INDEX idx_agents_is_platform_agent ON agents(is_platform_agent);
CREATE INDEX idx_agents_enabled ON agents(enabled);
CREATE INDEX idx_agents_provider ON agents(provider);
CREATE INDEX idx_agents_model ON agents(model);
CREATE INDEX idx_agents_response_format ON agents(response_format);
```

**Sample Data**:
```sql
INSERT INTO agents (slug, name, persona, instructions, model, provider, tools, confidence, response_format, ecosystem_id) VALUES
('admin-agent', 'Admin Agent', 'System administrator', 'You are the Admin Agent, responsible for overseeing all system operations.', 'gpt-4o', 'openai', '["web_search", "calculator"]', 0.95, 'react', 1),
('judge-agent', 'Judge', 'Fair judge', 'You are a fair judge for debates and discussions.', 'claude-3-opus', 'anthropic', '["web_search"]', 0.9, 'react', 1),
('data-retriever', 'Data Retriever', 'Information specialist', 'You help find and retrieve information.', 'gemini-1.5-pro', 'gemini', '["web_search"]', 0.85, 'react', 1);
```

### 5. Conversations Table
**Table Name**: `conversations`

**Purpose**: Store chat conversations between users and agents.

**Schema**:
```sql
CREATE TABLE conversations (
    id SERIAL PRIMARY KEY,
    title VARCHAR(255),
    agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    status VARCHAR(50) DEFAULT 'active',
    created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    can_continue_user_ids INTEGER[] DEFAULT '{}',
    original_conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    cloned_from_conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    conversation_lineage TEXT[] DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_conversations_ecosystem_id ON conversations(ecosystem_id);
CREATE INDEX idx_conversations_agent_id ON conversations(agent_id);
CREATE INDEX idx_conversations_status ON conversations(status);
CREATE INDEX idx_conversations_created_by_user_id ON conversations(created_by_user_id);
CREATE INDEX idx_conversations_original_conversation_id ON conversations(original_conversation_id);
CREATE INDEX idx_conversations_cloned_from_conversation_id ON conversations(cloned_from_conversation_id);
```

**Sample Data**:
```sql
INSERT INTO conversations (title, agent_id, ecosystem_id, created_by_user_id, status) VALUES
('Sample Conversation', 1, 1, 1, 'active'),
('Debate Discussion', 2, 1, 1, 'active'),
('Data Analysis', 3, 1, 2, 'active');
```

### 6. Messages Table
**Table Name**: `messages`

**Purpose**: Store individual messages within conversations.

**Schema**:
```sql
CREATE TABLE messages (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE CASCADE,
    sender VARCHAR(50) NOT NULL,
    content TEXT NOT NULL,
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_messages_conversation_id ON messages(conversation_id);
CREATE INDEX idx_messages_sender ON messages(sender);
CREATE INDEX idx_messages_created_at ON messages(created_at);
CREATE INDEX idx_messages_metadata ON messages USING GIN(metadata);
```

**Sample Data**:
```sql
INSERT INTO messages (conversation_id, sender, content, metadata) VALUES
(1, 'user', 'Hello, how can you help me?', '{"tokens_used": 10, "cost": 0.002}'),
(1, 'agent', 'I''m here to help! What can I assist you with?', '{"tokens_used": 15, "cost": 0.003}');
```

## Analytics Tables

### 7. Platform Analytics Table
**Table Name**: `platform_analytics`

**Purpose**: Store platform-wide analytics data.

**Schema**:
```sql
CREATE TABLE platform_analytics (
    id SERIAL PRIMARY KEY,
    total_ecosystems INTEGER NOT NULL,
    active_ecosystems INTEGER NOT NULL,
    total_users INTEGER NOT NULL,
    total_agents INTEGER NOT NULL,
    total_conversations INTEGER NOT NULL,
    total_messages INTEGER NOT NULL,
    total_cost DECIMAL(10,6) DEFAULT 0,
    system_uptime DECIMAL(10,2) DEFAULT 0,
    average_response_time DECIMAL(10,2) DEFAULT 0,
    database_usage DECIMAL(5,2) DEFAULT 0,
    storage_usage DECIMAL(5,2) DEFAULT 0,
    api_call_volume INTEGER DEFAULT 0,
    cost_by_ecosystem JSONB DEFAULT '{}',
    cost_by_provider JSONB DEFAULT '{}',
    calculated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_platform_analytics_calculated_at ON platform_analytics(calculated_at);
CREATE INDEX idx_platform_analytics_cost_by_ecosystem ON platform_analytics USING GIN(cost_by_ecosystem);
CREATE INDEX idx_platform_analytics_cost_by_provider ON platform_analytics USING GIN(cost_by_provider);
```

**Sample Data**:
```sql
INSERT INTO platform_analytics (
    total_ecosystems, active_ecosystems, total_users, total_agents,
    total_conversations, total_messages, total_cost, cost_by_ecosystem
) VALUES (
    4, 4, 2, 27, 7, 29, 0.419,
    '{"admin": 0.156, "hipster-energy-club": 0.115, "laborforge": 0.148}'
);
```

### 8. Ecosystem Analytics Table
**Table Name**: `ecosystem_analytics`

**Purpose**: Store ecosystem-specific analytics data.

**Schema**:
```sql
CREATE TABLE ecosystem_analytics (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    user_count INTEGER NOT NULL,
    agent_count INTEGER NOT NULL,
    conversation_count INTEGER NOT NULL,
    message_count INTEGER NOT NULL,
    total_cost DECIMAL(10,6) DEFAULT 0,
    average_response_time DECIMAL(10,2) DEFAULT 0,
    error_rate DECIMAL(5,4) DEFAULT 0,
    cost_by_agent JSONB DEFAULT '{}',
    cost_by_provider JSONB DEFAULT '{}',
    calculated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_ecosystem_analytics_ecosystem_id ON ecosystem_analytics(ecosystem_id);
CREATE INDEX idx_ecosystem_analytics_calculated_at ON ecosystem_analytics(calculated_at);
CREATE INDEX idx_ecosystem_analytics_cost_by_agent ON ecosystem_analytics USING GIN(cost_by_agent);
CREATE INDEX idx_ecosystem_analytics_cost_by_provider ON ecosystem_analytics USING GIN(cost_by_provider);
```

### 9. Conversation Analytics Table
**Table Name**: `conversation_analytics`

**Purpose**: Store conversation-specific analytics data.

**Schema**:
```sql
CREATE TABLE conversation_analytics (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE CASCADE,
    message_count INTEGER NOT NULL,
    total_cost DECIMAL(10,6) DEFAULT 0,
    average_response_time DECIMAL(10,2) DEFAULT 0,
    tokens_used INTEGER DEFAULT 0,
    cost_by_provider JSONB DEFAULT '{}',
    calculated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_conversation_analytics_conversation_id ON conversation_analytics(conversation_id);
CREATE INDEX idx_conversation_analytics_calculated_at ON conversation_analytics(calculated_at);
CREATE INDEX idx_conversation_analytics_total_cost ON conversation_analytics(total_cost);
```

### 10. Agent Analytics Table
**Table Name**: `agent_analytics`

**Purpose**: Store agent-specific analytics data.

**Schema**:
```sql
CREATE TABLE agent_analytics (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER REFERENCES agents(id) ON DELETE CASCADE,
    conversation_count INTEGER NOT NULL,
    message_count INTEGER NOT NULL,
    total_cost DECIMAL(10,6) DEFAULT 0,
    average_response_time DECIMAL(10,2) DEFAULT 0,
    usage_count INTEGER DEFAULT 0,
    calculated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_agent_analytics_agent_id ON agent_analytics(agent_id);
CREATE INDEX idx_agent_analytics_calculated_at ON agent_analytics(calculated_at);
CREATE INDEX idx_agent_analytics_total_cost ON agent_analytics(total_cost);
```

## Task Management Tables

### 11. Tasks Table
**Table Name**: `tasks`

**Purpose**: Store scheduled and manual tasks.

**Schema**:
```sql
CREATE TABLE tasks (
    id SERIAL PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    description TEXT,
    task_type VARCHAR(50) NOT NULL,
    status VARCHAR(50) DEFAULT 'pending',
    priority VARCHAR(20) DEFAULT 'medium',
    assigned_to_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_tasks_ecosystem_id ON tasks(ecosystem_id);
CREATE INDEX idx_tasks_status ON tasks(status);
CREATE INDEX idx_tasks_assigned_to_user_id ON tasks(assigned_to_user_id);
CREATE INDEX idx_tasks_task_type ON tasks(task_type);
CREATE INDEX idx_tasks_priority ON tasks(priority);
```

## Memory System Tables

### 12. Memory Table
**Table Name**: `memory`

**Purpose**: Store persistent memory entries for agents and users.

**Schema**:
```sql
CREATE TABLE memory (
    id SERIAL PRIMARY KEY,
    key VARCHAR(255) NOT NULL,
    value TEXT NOT NULL,
    memory_type VARCHAR(50) DEFAULT 'general',
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_memory_ecosystem_id ON memory(ecosystem_id);
CREATE INDEX idx_memory_key ON memory(key);
CREATE INDEX idx_memory_memory_type ON memory(memory_type);
CREATE INDEX idx_memory_user_id ON memory(user_id);
CREATE INDEX idx_memory_agent_id ON memory(agent_id);
```

## Settings Tables

### 13. Settings Table
**Table Name**: `settings`

**Purpose**: Store application configuration settings.

**Schema**:
```sql
CREATE TABLE settings (
    id SERIAL PRIMARY KEY,
    key VARCHAR(255) UNIQUE NOT NULL,
    value TEXT,
    setting_type VARCHAR(50) DEFAULT 'string',
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    is_global BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_settings_ecosystem_id ON settings(ecosystem_id);
CREATE INDEX idx_settings_key ON settings(key);
CREATE INDEX idx_settings_is_global ON settings(is_global);
```

## API Keys Table

### 14. Ecosystem API Keys Table
**Table Name**: `ecosystem_api_keys`

**Purpose**: Store encrypted API keys for external services.

**Schema**:
```sql
CREATE TABLE ecosystem_api_keys (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    provider VARCHAR(50) NOT NULL,
    encrypted_key TEXT NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(ecosystem_id, provider)
);
```

**Indexes**:
```sql
CREATE INDEX idx_ecosystem_api_keys_ecosystem_id ON ecosystem_api_keys(ecosystem_id);
CREATE INDEX idx_ecosystem_api_keys_provider ON ecosystem_api_keys(provider);
CREATE INDEX idx_ecosystem_api_keys_is_active ON ecosystem_api_keys(is_active);
```

## Database Relationships

### Entity Relationship Diagram

```
users (1) -----> (N) user_ecosystem_memberships (N) <----- (1) ecosystems
                                                                    |
                                                                    |
ecosystems (1) -----> (N) agents (N) <----- (1) conversations (N) <----- (1) messages
                                                                    |
                                                                    |
ecosystems (1) -----> (N) platform_analytics
ecosystems (1) -----> (N) ecosystem_analytics
conversations (1) -----> (N) conversation_analytics
agents (1) -----> (N) agent_analytics
ecosystems (1) -----> (N) tasks
ecosystems (1) -----> (N) memory
ecosystems (1) -----> (N) settings
ecosystems (1) -----> (N) ecosystem_api_keys
```

### Foreign Key Constraints

```sql
-- User ecosystem memberships
ALTER TABLE user_ecosystem_memberships 
ADD CONSTRAINT fk_user_ecosystem_memberships_user_id 
FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE user_ecosystem_memberships 
ADD CONSTRAINT fk_user_ecosystem_memberships_ecosystem_id 
FOREIGN KEY (ecosystem_id) REFERENCES ecosystems(id) ON DELETE CASCADE;

-- Agents
ALTER TABLE agents 
ADD CONSTRAINT fk_agents_ecosystem_id 
FOREIGN KEY (ecosystem_id) REFERENCES ecosystems(id) ON DELETE CASCADE;

-- Conversations
ALTER TABLE conversations 
ADD CONSTRAINT fk_conversations_agent_id 
FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE SET NULL;

ALTER TABLE conversations 
ADD CONSTRAINT fk_conversations_ecosystem_id 
FOREIGN KEY (ecosystem_id) REFERENCES ecosystems(id) ON DELETE CASCADE;

ALTER TABLE conversations 
ADD CONSTRAINT fk_conversations_created_by_user_id 
FOREIGN KEY (created_by_user_id) REFERENCES users(id) ON DELETE SET NULL;

-- Messages
ALTER TABLE messages 
ADD CONSTRAINT fk_messages_conversation_id 
FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE;

-- Analytics
ALTER TABLE ecosystem_analytics 
ADD CONSTRAINT fk_ecosystem_analytics_ecosystem_id 
FOREIGN KEY (ecosystem_id) REFERENCES ecosystems(id) ON DELETE CASCADE;

ALTER TABLE conversation_analytics 
ADD CONSTRAINT fk_conversation_analytics_conversation_id 
FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE;

ALTER TABLE agent_analytics 
ADD CONSTRAINT fk_agent_analytics_agent_id 
FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE CASCADE;

-- Tasks
ALTER TABLE tasks 
ADD CONSTRAINT fk_tasks_ecosystem_id 
FOREIGN KEY (ecosystem_id) REFERENCES ecosystems(id) ON DELETE CASCADE;

ALTER TABLE tasks 
ADD CONSTRAINT fk_tasks_assigned_to_user_id 
FOREIGN KEY (assigned_to_user_id) REFERENCES users(id) ON DELETE SET NULL;

-- Memory
ALTER TABLE memory 
ADD CONSTRAINT fk_memory_ecosystem_id 
FOREIGN KEY (ecosystem_id) REFERENCES ecosystems(id) ON DELETE CASCADE;

ALTER TABLE memory 
ADD CONSTRAINT fk_memory_user_id 
FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL;

ALTER TABLE memory 
ADD CONSTRAINT fk_memory_agent_id 
FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE SET NULL;

-- Settings
ALTER TABLE settings 
ADD CONSTRAINT fk_settings_ecosystem_id 
FOREIGN KEY (ecosystem_id) REFERENCES ecosystems(id) ON DELETE CASCADE;

-- API Keys
ALTER TABLE ecosystem_api_keys 
ADD CONSTRAINT fk_ecosystem_api_keys_ecosystem_id 
FOREIGN KEY (ecosystem_id) REFERENCES ecosystems(id) ON DELETE CASCADE;
```

## Data Types and Constraints

### JSONB Usage
The database uses PostgreSQL's JSONB type for flexible data storage:

- **Messages metadata**: Store token usage, cost, and other message-specific data
- **Analytics cost_by_* fields**: Store cost breakdowns by ecosystem, provider, agent
- **Tasks metadata**: Store task-specific configuration and results
- **Settings value**: Store complex configuration objects

### Array Types
- **conversations.can_continue_user_ids**: Array of user IDs who can continue the conversation
- **conversations.conversation_lineage**: Array of conversation IDs showing cloning history

### Timestamps
All tables use `TIMESTAMP DEFAULT CURRENT_TIMESTAMP` for created_at fields and `TIMESTAMP DEFAULT CURRENT_TIMESTAMP` for updated_at fields.

## Performance Optimizations

### Indexes
- **Primary keys**: All tables have SERIAL primary keys
- **Foreign keys**: Indexed for join performance
- **Frequently queried fields**: Indexed for search performance
- **JSONB fields**: GIN indexes for efficient JSON querying
- **Date fields**: Indexed for time-based queries

### Partitioning Strategy
For high-volume tables, consider partitioning by:
- **Date**: Partition analytics tables by month/year
- **Ecosystem**: Partition by ecosystem_id for multi-tenant isolation

### Query Optimization
```sql
-- Example optimized query for conversation analytics
SELECT 
    c.id,
    c.title,
    c.status,
    COUNT(m.id) as message_count,
    COALESCE(ca.total_cost, 0) as total_cost
FROM conversations c
LEFT JOIN messages m ON c.id = m.conversation_id
LEFT JOIN conversation_analytics ca ON c.id = ca.conversation_id
WHERE c.ecosystem_id = $1
GROUP BY c.id, ca.total_cost
ORDER BY c.updated_at DESC;
```

## Backup and Recovery

### Backup Strategy
```bash
# Full database backup
pg_dump -h localhost -U user -d laborforge > backup.sql

# Compressed backup
pg_dump -h localhost -U user -d laborforge | gzip > backup.sql.gz

# Backup specific tables
pg_dump -h localhost -U user -d laborforge -t conversations -t messages > chat_backup.sql
```

### Recovery Strategy
```bash
# Restore from backup
psql -h localhost -U user -d laborforge < backup.sql

# Restore compressed backup
gunzip -c backup.sql.gz | psql -h localhost -U user -d laborforge
```

## Migration Management

### Alembic Migrations
All schema changes are managed through Alembic migrations:

```bash
# Create new migration
alembic revision --autogenerate -m "Add new table"

# Apply migrations
alembic upgrade head

# Rollback migration
alembic downgrade -1
```

### Migration Files Location
- **Location**: `alembic/versions/`
- **Format**: `{revision_id}_{description}.py`

## Data Seeding

### Initial Data
The database is seeded with:
- **Users**: Admin and test users
- **Ecosystems**: Admin, Hipster Energy Club, LaborForge, Sonder Uncertainly
- **Agents**: Various AI agents per ecosystem
- **Conversations**: Sample conversations with messages
- **Analytics**: Historical analytics data

### Seeding Scripts
- **Location**: `modules/seed_*.py`
- **Main script**: `modules/seed_complete_database.py`
- **Test data**: `modules/import_test_data.py`

## Monitoring and Maintenance

### Database Monitoring
```sql
-- Check table sizes
SELECT 
    schemaname,
    tablename,
    attname,
    n_distinct,
    correlation
FROM pg_stats
WHERE schemaname = 'public';

-- Check index usage
SELECT 
    schemaname,
    tablename,
    indexname,
    idx_scan,
    idx_tup_read,
    idx_tup_fetch
FROM pg_stat_user_indexes;
```

### Maintenance Tasks
```sql
-- Vacuum tables
VACUUM ANALYZE;

-- Update statistics
ANALYZE;

-- Reindex tables
REINDEX TABLE conversations;
REINDEX TABLE messages;
```

## Security Considerations

### Data Encryption
- **Passwords**: Hashed using bcrypt
- **API Keys**: Encrypted using Fernet
- **Sensitive Data**: Encrypted at rest

### Access Control
- **Row-level security**: Implemented for multi-tenant isolation
- **Column-level encryption**: For sensitive fields
- **Audit logging**: Track data access and changes

### Backup Security
- **Encrypted backups**: Use GPG for backup encryption
- **Secure storage**: Store backups in secure location
- **Access control**: Limit backup access to authorized personnel

## Vector Database Tables

### 1. Ecosystem Vector Providers Table
**Table Name**: `ecosystem_vector_providers`

**Purpose**: Store vector database provider configurations per ecosystem.

**Schema**:
```sql
CREATE TABLE ecosystem_vector_providers (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    provider_name VARCHAR(50) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    is_default BOOLEAN DEFAULT FALSE,
    connection_config JSONB NOT NULL,
    embedding_model VARCHAR(100),
    chunk_size INTEGER DEFAULT 1000,
    chunk_overlap INTEGER DEFAULT 200,
    max_tokens_per_chunk INTEGER DEFAULT 4000,
    batch_size INTEGER DEFAULT 100,
    max_concurrent_requests INTEGER DEFAULT 10,
    encryption_enabled BOOLEAN DEFAULT TRUE,
    access_control_enabled BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_ecosystem_vector_providers_ecosystem_id ON ecosystem_vector_providers(ecosystem_id);
CREATE INDEX idx_ecosystem_vector_providers_provider_name ON ecosystem_vector_providers(provider_name);
CREATE INDEX idx_ecosystem_vector_providers_is_default ON ecosystem_vector_providers(is_default);
```

### 2. Ecosystem Vector Collections Table
**Table Name**: `ecosystem_vector_collections`

**Purpose**: Store vector collections per ecosystem.

**Schema**:
```sql
CREATE TABLE ecosystem_vector_collections (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    provider_id INTEGER REFERENCES ecosystem_vector_providers(id) ON DELETE CASCADE,
    collection_name VARCHAR(100) NOT NULL,
    description TEXT,
    embedding_dimension INTEGER NOT NULL,
    distance_metric VARCHAR(20) DEFAULT 'cosine',
    index_type VARCHAR(30) DEFAULT 'hnsw',
    metadata_schema JSONB DEFAULT '{}',
    document_count INTEGER DEFAULT 0,
    total_tokens INTEGER DEFAULT 0,
    storage_size_bytes BIGINT DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_ecosystem_vector_collections_ecosystem_id ON ecosystem_vector_collections(ecosystem_id);
CREATE INDEX idx_ecosystem_vector_collections_provider_id ON ecosystem_vector_collections(provider_id);
CREATE INDEX idx_ecosystem_vector_collections_collection_name ON ecosystem_vector_collections(collection_name);
```

### 3. Ecosystem Documents Table
**Table Name**: `ecosystem_documents`

**Purpose**: Store document metadata and processing information.

**Schema**:
```sql
CREATE TABLE ecosystem_documents (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    collection_id INTEGER REFERENCES ecosystem_vector_collections(id) ON DELETE CASCADE,
    filename VARCHAR(255) NOT NULL,
    file_path VARCHAR(500) NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    mime_type VARCHAR(100),
    processing_status VARCHAR(20) DEFAULT 'pending',
    chunk_count INTEGER DEFAULT 0,
    total_tokens INTEGER DEFAULT 0,
    embedding_model_used VARCHAR(100),
    title VARCHAR(255),
    author VARCHAR(255),
    source_url VARCHAR(500),
    tags JSONB DEFAULT '[]',
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMP,
    last_accessed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_ecosystem_documents_ecosystem_id ON ecosystem_documents(ecosystem_id);
CREATE INDEX idx_ecosystem_documents_collection_id ON ecosystem_documents(collection_id);
CREATE INDEX idx_ecosystem_documents_processing_status ON ecosystem_documents(processing_status);
CREATE INDEX idx_ecosystem_documents_filename ON ecosystem_documents(filename);
```

### 4. Ecosystem Document Chunks Table
**Table Name**: `ecosystem_document_chunks`

**Purpose**: Store individual document chunks for vector storage.

**Schema**:
```sql
CREATE TABLE ecosystem_document_chunks (
    id SERIAL PRIMARY KEY,
    document_id INTEGER REFERENCES ecosystem_documents(id) ON DELETE CASCADE,
    collection_id INTEGER REFERENCES ecosystem_vector_collections(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    vector_id VARCHAR(255),
    embedding_dimension INTEGER NOT NULL,
    start_token INTEGER,
    end_token INTEGER,
    chunk_type VARCHAR(20) DEFAULT 'text',
    tokens_used INTEGER DEFAULT 0,
    embedding_cost DECIMAL(10,6) DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_ecosystem_document_chunks_document_id ON ecosystem_document_chunks(document_id);
CREATE INDEX idx_ecosystem_document_chunks_collection_id ON ecosystem_document_chunks(collection_id);
CREATE INDEX idx_ecosystem_document_chunks_chunk_index ON ecosystem_document_chunks(chunk_index);
CREATE INDEX idx_ecosystem_document_chunks_content_hash ON ecosystem_document_chunks(content_hash);
```

### 5. Vector DB Analytics Table
**Table Name**: `vector_db_analytics`

**Purpose**: Track vector database usage and performance metrics.

**Schema**:
```sql
CREATE TABLE vector_db_analytics (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    collection_id INTEGER REFERENCES ecosystem_vector_collections(id),
    agent_id INTEGER REFERENCES agents(id),
    query_count INTEGER DEFAULT 0,
    successful_queries INTEGER DEFAULT 0,
    failed_queries INTEGER DEFAULT 0,
    avg_response_time_ms INTEGER,
    total_tokens_processed INTEGER DEFAULT 0,
    embedding_cost DECIMAL(10,6) DEFAULT 0,
    query_cost DECIMAL(10,6) DEFAULT 0,
    cache_hit_rate DECIMAL(5,2),
    avg_similarity_score DECIMAL(5,4),
    date DATE NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**Indexes**:
```sql
CREATE INDEX idx_vector_db_analytics_ecosystem_id ON vector_db_analytics(ecosystem_id);
CREATE INDEX idx_vector_db_analytics_collection_id ON vector_db_analytics(collection_id);
CREATE INDEX idx_vector_db_analytics_agent_id ON vector_db_analytics(agent_id);
CREATE INDEX idx_vector_db_analytics_date ON vector_db_analytics(date);
```

### Vector Database Features
- **Multi-Provider Support**: ChromaDB, Qdrant, Milvus, PGVector
- **Ecosystem Isolation**: Each ecosystem has its own vector collections
- **Document Processing**: Automatic chunking and embedding
- **Cost Tracking**: Monitor embedding and query costs
- **Performance Analytics**: Track response times and success rates
- **Metadata Management**: Rich document metadata and tagging
- **Access Control**: Ecosystem-level access restrictions

## Future Architecture Considerations

### Multi-Database Architecture (Incomplete)

**Status**: Under consideration - requires architectural review

The current single-database approach may be evolved to a multi-database architecture where system tables and ecosystem tables are separated:

**Proposed Structure**:
- **System Database**: Platform-wide tables (users, ecosystems metadata, platform_analytics, provider configs)
- **Ecosystem Databases**: Per-ecosystem data (conversations, memories, documents, social content)

**Benefits**:
- Complete data isolation between ecosystems
- Ecosystems can choose their own database providers (PostgreSQL, MySQL, managed services)
- Independent scaling, backup, and migration per ecosystem
- Simplified ecosystem exports (single database dump)
- Better compliance for enterprise customers with data residency requirements

**Challenges**:
- Cross-ecosystem queries require app-level federation
- Connection pool management complexity (lazy connections per ecosystem)
- Two migration tracks (system + ecosystem template)
- Foreign keys become soft references (app-level integrity)
- No cross-database transactions (eventually consistent ecosystem creation)

**Impact on Existing Features**:
- Schema Visualizer would need a database selector dropdown
- Admin dashboards would require federated queries
- Analytics aggregations would need app-level collection

**Next Steps**:
1. Design connection management layer
2. Identify system vs ecosystem table boundaries
3. Plan migration strategy from single-DB to multi-DB
4. Update Schema Visualizer to support multiple databases

See also: `docs/architecture/MULTI_TENANCY_AND_DYNAMIC_CONFIG.md` for current multi-tenant patterns.