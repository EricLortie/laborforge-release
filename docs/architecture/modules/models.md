# Database Models Module

## Overview

The `modules/models.py` module defines the complete database schema for the LaborForge platform using SQLAlchemy ORM. It includes models for multi-tenant ecosystems, user management, AI agents, file storage, providers, and various supporting entities.

## Purpose

This module handles:
- Database schema definition and relationships
- Multi-tenant ecosystem data modeling
- User and authentication data structures
- AI agent configuration and management
- File storage and processing data models
- Provider configuration and API key management
- System settings and configuration data

## Key Model Categories

### 1. Core System Models

#### `Ecosystem`
**Purpose**: Represents multi-tenant ecosystems in the platform.

**Key Fields**:
- `id`: Unique ecosystem identifier
- `name`: Ecosystem display name
- `slug`: URL-friendly ecosystem identifier
- `description`: Ecosystem description
- `system_prompt`: Global system prompt for all agents
- `ecosystem_prompt`: Default prompt for ecosystem agents
- `logo_url`: Ecosystem logo URL
- `website_url`: Ecosystem website URL
- `contact_email`: Contact email for ecosystem
- `settings`: Ecosystem-specific settings (JSON)
- `is_active`: Whether ecosystem is active
- `primary_agent_id`: Primary agent for ecosystem

**Relationships**:
- `agents`: One-to-many with Agent
- `users`: Many-to-many with User through UserEcosystemMembership
- `file_storage_providers`: One-to-many with FileStorageProvider
- `vector_providers`: One-to-many with VectorProvider

**Example**:
```python
ecosystem = Ecosystem(
    name="LaborForge",
    slug="laborforge",
    description="Creative collaboration platform",
    system_prompt="You are a helpful AI assistant...",
    is_active=True
)
```

#### `User`
**Purpose**: Represents user accounts in the system.

**Key Fields**:
- `id`: Unique user identifier
- `email`: User email address
- `hashed_password`: Hashed password
- `full_name`: User's full name
- `is_active`: Whether user account is active
- `is_superuser`: Whether user is a superuser
- `is_verified`: Whether email is verified
- `created_at`: Account creation timestamp
- `updated_at`: Last update timestamp

**Relationships**:
- `memberships`: One-to-many with UserEcosystemMembership
- `agents`: One-to-many with Agent
- `file_records`: One-to-many with FileRecord

#### `UserEcosystemMembership`
**Purpose**: Manages user membership in ecosystems.

**Key Fields**:
- `user_id`: Foreign key to User
- `ecosystem_id`: Foreign key to Ecosystem
- `role`: User role in ecosystem (admin, user, viewer)
- `joined_at`: Membership creation timestamp
- `is_active`: Whether membership is active

**Relationships**:
- `user`: Many-to-one with User
- `ecosystem`: Many-to-one with Ecosystem

### 2. AI Agent Models

#### `Agent`
**Purpose**: Represents AI agents in the system.

**Key Fields**:
- `id`: Unique agent identifier
- `name`: Agent display name
- `slug`: URL-friendly agent identifier
- `persona`: Agent personality description
- `instructions`: System instructions for agent behavior
- `model`: LLM model identifier
- `provider`: LLM provider name
- `tools`: Available tools (JSON)
- `confidence`: Confidence threshold (0.0-1.0)
- `memory_scope`: Memory access scope
- `enabled`: Whether agent is active
- `is_platform_agent`: Whether agent is a system agent
- `ecosystem_id`: Associated ecosystem
- `created_by`: Creator user ID

**Relationships**:
- `ecosystem`: Many-to-one with Ecosystem
- `created_by_user`: Many-to-one with User
- `conversations`: One-to-many with Conversation

**Example**:
```python
agent = Agent(
    name="Customer Support Agent",
    slug="customer-support-agent",
    persona="Helpful and professional customer service representative",
    instructions="Provide excellent customer support...",
    model="gpt-4",
    provider="openai",
    tools=["web_search", "knowledge_base"],
    confidence=0.85,
    memory_scope="conversation",
    enabled=True,
    ecosystem_id=1
)
```

### 3. File Storage Models

#### `FileStorageProvider`
**Purpose**: Represents file storage providers.

**Key Fields**:
- `id`: Unique provider identifier
- `name`: Provider display name
- `provider_type`: Provider type (aws_s3, azure_blob, etc.)
- `configuration`: Provider configuration (JSON)
- `is_active`: Whether provider is active
- `is_public`: Whether provider is available to other ecosystems
- `ecosystem_id`: Associated ecosystem
- `created_at`: Creation timestamp
- `updated_at`: Last update timestamp

**Relationships**:
- `ecosystem`: Many-to-one with Ecosystem
- `file_records`: One-to-many with FileRecord

#### `FileRecord`
**Purpose**: Represents uploaded files.

**Key Fields**:
- `id`: Unique file identifier
- `filename`: Original filename
- `file_path`: Storage path
- `file_size`: File size in bytes
- `file_type`: MIME type
- `extracted_content`: Extracted file content
- `processed_at`: Processing timestamp
- `provider_id`: Storage provider
- `ecosystem_id`: Associated ecosystem
- `uploaded_by`: Uploader user ID

**Relationships**:
- `provider`: Many-to-one with FileStorageProvider
- `ecosystem`: Many-to-one with Ecosystem
- `uploaded_by_user`: Many-to-one with User

### 4. Provider Models

#### `EcosystemAPIKey`
**Purpose**: Manages API keys for different providers per ecosystem.

**Key Fields**:
- `id`: Unique key identifier
- `ecosystem_id`: Associated ecosystem
- `provider`: Provider name
- `api_key`: Encrypted API key
- `custom_endpoint`: Custom provider endpoint
- `custom_config`: Custom provider configuration (JSON)
- `is_active`: Whether key is active
- `created_at`: Creation timestamp
- `updated_at`: Last update timestamp

**Relationships**:
- `ecosystem`: Many-to-one with Ecosystem

#### `VectorProvider`
**Purpose**: Represents vector database providers.

**Key Fields**:
- `id`: Unique provider identifier
- `name`: Provider display name
- `provider_type`: Provider type (chroma, pgvector, qdrant)
- `configuration`: Provider configuration (JSON)
- `is_active`: Whether provider is active
- `is_public`: Whether provider is available to other ecosystems
- `ecosystem_id`: Associated ecosystem

**Relationships**:
- `ecosystem`: Many-to-one with Ecosystem

### 5. Conversation Models

#### `Conversation`
**Purpose**: Represents chat conversations.

**Key Fields**:
- `id`: Unique conversation identifier
- `title`: Conversation title
- `agent_id`: Associated agent
- `user_id`: Conversation owner
- `ecosystem_id`: Associated ecosystem
- `created_at`: Creation timestamp
- `updated_at`: Last update timestamp

**Relationships**:
- `agent`: Many-to-one with Agent
- `user`: Many-to-one with User
- `ecosystem`: Many-to-one with Ecosystem
- `messages`: One-to-many with Message

#### `Message`
**Purpose**: Represents individual messages in conversations.

**Key Fields**:
- `id`: Unique message identifier
- `conversation_id`: Associated conversation
- `role`: Message role (user, assistant, system)
- `content`: Message content
- `metadata`: Additional message metadata (JSON)
- `created_at`: Creation timestamp

**Relationships**:
- `conversation`: Many-to-one with Conversation

### 6. System Configuration Models

#### `SystemSetting`
**Purpose**: Represents system-wide settings.

**Key Fields**:
- `id`: Unique setting identifier
- `key`: Setting key
- `value`: Setting value (JSON)
- `description`: Setting description
- `is_public`: Whether setting is public
- `created_at`: Creation timestamp
- `updated_at`: Last update timestamp

#### `EcosystemSetting`
**Purpose**: Represents ecosystem-specific settings.

**Key Fields**:
- `id`: Unique setting identifier
- `ecosystem_id`: Associated ecosystem
- `key`: Setting key
- `value`: Setting value (JSON)
- `description`: Setting description
- `created_at`: Creation timestamp
- `updated_at`: Last update timestamp

**Relationships**:
- `ecosystem`: Many-to-one with Ecosystem

## Database Relationships

### 1. Multi-Tenant Architecture
```
Ecosystem (1) ←→ (M) UserEcosystemMembership (M) ←→ (1) User
Ecosystem (1) ←→ (M) Agent
Ecosystem (1) ←→ (M) FileStorageProvider
Ecosystem (1) ←→ (M) VectorProvider
Ecosystem (1) ←→ (M) EcosystemAPIKey
Ecosystem (1) ←→ (M) EcosystemSetting
```

### 2. User and Agent Relationships
```
User (1) ←→ (M) Agent
User (1) ←→ (M) Conversation
User (1) ←→ (M) FileRecord
Agent (1) ←→ (M) Conversation
```

### 3. File Storage Relationships
```
FileStorageProvider (1) ←→ (M) FileRecord
Ecosystem (1) ←→ (M) FileRecord
User (1) ←→ (M) FileRecord
```

### 4. Conversation Relationships
```
Conversation (1) ←→ (M) Message
Agent (1) ←→ (M) Conversation
User (1) ←→ (M) Conversation
Ecosystem (1) ←→ (M) Conversation
```

## Data Validation and Constraints

### 1. Unique Constraints
- `Ecosystem.name`: Unique ecosystem names
- `Ecosystem.slug`: Unique ecosystem slugs
- `User.email`: Unique user emails
- `Agent.slug`: Unique agent slugs per ecosystem
- `SystemSetting.key`: Unique system setting keys
- `EcosystemSetting.key`: Unique ecosystem setting keys per ecosystem

### 2. Foreign Key Constraints
- All foreign key relationships are properly defined
- Cascade delete rules are implemented where appropriate
- Referential integrity is maintained

### 3. Data Validation
- Required fields are marked as `nullable=False`
- Data types are properly defined
- JSON fields are validated for structure
- String lengths are limited where appropriate

## Indexing Strategy

### 1. Primary Indexes
- All primary keys are automatically indexed
- Foreign keys are indexed for performance

### 2. Unique Indexes
- Unique constraints create unique indexes
- Composite unique indexes for multi-field uniqueness

### 3. Performance Indexes
- `Ecosystem.slug`: Indexed for URL routing
- `User.email`: Indexed for authentication
- `Agent.slug`: Indexed for agent lookup
- `FileRecord.ecosystem_id`: Indexed for ecosystem filtering
- `Message.conversation_id`: Indexed for conversation queries

## Database Migrations

### 1. Alembic Integration
- All model changes are tracked in Alembic migrations
- Migration files are located in `alembic/versions/`
- Database schema versioning is maintained

### 2. Migration Best Practices
- Backward compatibility is maintained
- Data migration scripts are included where needed
- Rollback procedures are documented
- Testing is performed on migration scripts

## Usage Examples

### 1. Creating an Ecosystem
```python
from modules.models import Ecosystem
from modules.database import SessionLocal

db = SessionLocal()
try:
    ecosystem = Ecosystem(
        name="My Ecosystem",
        slug="my-ecosystem",
        description="A custom ecosystem",
        system_prompt="You are a helpful assistant",
        is_active=True
    )
    db.add(ecosystem)
    db.commit()
    print(f"Created ecosystem: {ecosystem.id}")
finally:
    db.close()
```

### 2. Creating a User
```python
from modules.models import User
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

user = User(
    email="user@example.com",
    hashed_password=pwd_context.hash("password"),
    full_name="John Doe",
    is_active=True,
    is_verified=True
)
db.add(user)
db.commit()
```

### 3. Creating an Agent
```python
from modules.models import Agent

agent = Agent(
    name="Research Assistant",
    slug="research-assistant",
    persona="Analytical research specialist",
    instructions="Help with research tasks",
    model="gpt-4",
    provider="openai",
    tools=["web_search", "data_analysis"],
    confidence=0.9,
    memory_scope="all",
    enabled=True,
    ecosystem_id=1,
    created_by=1
)
db.add(agent)
db.commit()
```

### 4. Querying with Relationships
```python
# Get ecosystem with all agents
ecosystem = db.query(Ecosystem).filter(
    Ecosystem.id == 1
).first()

print(f"Ecosystem: {ecosystem.name}")
for agent in ecosystem.agents:
    print(f"- Agent: {agent.name}")

# Get user with ecosystem memberships
user = db.query(User).filter(
    User.id == 1
).first()

print(f"User: {user.full_name}")
for membership in user.memberships:
    print(f"- Member of: {membership.ecosystem.name} ({membership.role})")
```

### 5. Complex Queries
```python
# Get all active agents in ecosystem
active_agents = db.query(Agent).filter(
    Agent.ecosystem_id == 1,
    Agent.enabled == True
).all()

# Get user's conversations with specific agent
conversations = db.query(Conversation).filter(
    Conversation.user_id == 1,
    Conversation.agent_id == 1
).all()

# Get files uploaded by user in ecosystem
files = db.query(FileRecord).filter(
    FileRecord.uploaded_by == 1,
    FileRecord.ecosystem_id == 1
).all()
```

## Performance Considerations

### 1. Query Optimization
- Use proper indexing for frequently queried fields
- Implement query optimization for complex relationships
- Use eager loading for related data when needed
- Implement pagination for large result sets

### 2. Data Access Patterns
- Minimize N+1 query problems
- Use bulk operations for large data sets
- Implement caching for frequently accessed data
- Use database views for complex queries

### 3. Storage Optimization
- Use appropriate data types for fields
- Implement data compression where appropriate
- Use JSON fields efficiently
- Implement data archiving for old records

## Security Considerations

### 1. Data Protection
- Encrypt sensitive data (API keys, passwords)
- Implement access control at the model level
- Use parameterized queries to prevent SQL injection
- Implement data validation and sanitization

### 2. Multi-Tenant Security
- Enforce ecosystem isolation in queries
- Implement proper access control for cross-ecosystem data
- Use row-level security where appropriate
- Audit data access and modifications

### 3. API Key Security
- Encrypt API keys in database
- Implement key rotation policies
- Use secure key storage and retrieval
- Monitor key usage and access

## Testing

### Unit Tests
- Test model creation and validation
- Test relationship integrity
- Test constraint enforcement
- Test data type validation

### Integration Tests
- Test database operations
- Test relationship queries
- Test migration scripts
- Test performance with large datasets

### Security Tests
- Test data access control
- Test SQL injection prevention
- Test encryption and decryption
- Test multi-tenant isolation

## Maintenance

### Regular Tasks
- Monitor database performance
- Review and optimize queries
- Update indexes as needed
- Clean up old or unused data

### Monitoring
- Track database size and growth
- Monitor query performance
- Alert on constraint violations
- Monitor data integrity

## Future Enhancements

### Planned Features
- Advanced indexing strategies
- Database partitioning for large tables
- Real-time data synchronization
- Advanced caching mechanisms

### Performance Improvements
- Query optimization
- Database connection pooling
- Read replicas for scaling
- Advanced monitoring and alerting
