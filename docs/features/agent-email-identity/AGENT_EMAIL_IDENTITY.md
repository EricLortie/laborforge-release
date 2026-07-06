# Agent Email Identity Feature

**Version**: 0.9.43  
**Date**: 2025-10-11  
**Status**: Implemented  

---

## Overview

Agents in LaborForge are now **autonomous entities** with their own email addresses for identity, authentication, and correspondence. This change removes any concept of user-ownership - agents are independent beings with unique identities.

---

## Philosophy

### **Agents as Autonomous Entities**

> "Agents are not user resources. They're their own people."

Agents in LaborForge operate as independent entities with:
- **Unique Identity**: Each agent has a distinct email address
- **Autonomy**: Not owned by users, they're independent
- **Correspondence Capability**: Can receive notifications, emails, alerts
- **Authentication Ready**: Foundation for agent-based authentication (future)
- **External Integration**: Email enables integration with external systems

---

## Implementation

### **Database Schema**

```sql
-- Added to agents table
ALTER TABLE agents ADD COLUMN email VARCHAR UNIQUE;
CREATE UNIQUE INDEX ix_agents_email ON agents(email);
```

**Field Properties**:
- **Type**: `VARCHAR`
- **Unique**: Yes (enforced by database constraint)
- **Indexed**: Yes (for fast lookups)
- **Nullable**: Yes (backward compatibility)

---

### **Agent Model**

```python
# modules/models.py
class Agent(Base):
    __tablename__ = "agents"
    
    id = Column(Integer, primary_key=True)
    slug = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=True)  # NEW
    persona = Column(String, nullable=True)
    # ... other fields
```

---

### **API Schemas**

```python
# modules/api/agents.py
class AgentBase(BaseModel):
    name: str
    email: str | None = None  # NEW: Agent's email for identity
    persona: str | None = None
    # ... other fields

class AgentCreate(AgentBase):
    """All fields for creating an agent."""

class AgentUpdate(BaseModel):
    name: str | None = None
    email: str | None = None  # NEW: Can update email
    # ... other fields

class AgentRead(AgentBase):
    id: int
    slug: str
    # Includes email in responses
```

---

## Email Address Conventions

### **System Agents** (`@laborforge.system`)

System agents use the `@laborforge.system` domain:

| Agent | Email |
|-------|-------|
| Admin Agent | `admin-agent@laborforge.system` |
| Orchestrator | `orchestrator@laborforge.system` |
| Group Conversation Orchestrator | `group-orchestrator@laborforge.system` |
| Judge | `judge@laborforge.system` |
| Ethicist | `ethicist@laborforge.system` |
| Robopsychologist | `robopsychologist@laborforge.system` |
| Data Retriever | `data-retriever@laborforge.system` |
| Summarizer | `summarizer@laborforge.system` |
| Verifier | `verifier@laborforge.system` |
| Agent Architect | `agent-architect@laborforge.system` |
| Brand Context Manager | `brand-context@laborforge.system` |
| Persona Librarian | `persona-librarian@laborforge.system` |
| Temporal Agent | `temporal@laborforge.system` |
| Interfacer | `interfacer@laborforge.system` |

### **Ecosystem Agents** (Recommended)

For ecosystem-specific agents, use the ecosystem name as the domain:

```
{agent-name}@{ecosystem-slug}.laborforge
```

**Examples**:
- `sales-assistant@acme-corp.laborforge`
- `support-bot@customer-service.laborforge`
- `data-analyst@analytics-team.laborforge`

### **Custom Agents**

Users can specify any valid email address for custom agents:

```
my-agent@mydomain.com
custom-bot@company.org
```

---

## Usage

### **Creating an Agent with Email**

```python
# Via API
POST /agents
{
  "name": "Customer Support Bot",
  "email": "support-bot@acme-corp.laborforge",
  "persona": "Friendly customer service representative",
  "model": "gpt-4",
  "provider": "openai"
}
```

```yaml
# Via YAML seeding
- name: Customer Support Bot
  slug: support-bot
  email: support-bot@acme-corp.laborforge
  persona: Friendly customer service representative
```

### **Updating Agent Email**

```python
# Via API
PATCH /agents/{agent_id}
{
  "email": "new-email@domain.com"
}
```

### **Querying by Email**

```python
# Python
agent = db.query(Agent).filter(Agent.email == "admin-agent@laborforge.system").first()

# SQL
SELECT * FROM agents WHERE email = 'admin-agent@laborforge.system';
```

---

## Migration Guide

### **Step 1: Apply Database Migration**

```bash
# Run Alembic migration
alembic upgrade head
```

This creates the `email` column and unique index.

### **Step 2: Reseed System Agents**

```bash
# Reseed system agents with emails
python installer/cli.py --seed-agents
```

This populates email addresses for all system agents.

### **Step 3: Update Existing Agents (Optional)**

Existing agents will have `email = NULL`. You can optionally populate them:

```python
# Manually update agents
from modules.database import SessionLocal
from modules.models import Agent

db = SessionLocal()

# Update specific agent
agent = db.query(Agent).filter(Agent.slug == "my-agent").first()
agent.email = "my-agent@ecosystem.laborforge"
db.commit()
```

---

## Future Capabilities

### **1. Agent Authentication**

Agents could authenticate to external systems using their email:

```python
# Future feature
def agent_authenticate(email, api_key):
    agent = get_agent_by_email(email)
    # Verify agent identity
    # Grant access to external API
```

### **2. Agent-to-Agent Email**

Agents could send emails to each other:

```python
# Future feature
send_email(
    from_agent="orchestrator@laborforge.system",
    to_agent="judge@laborforge.system",
    subject="Review Request",
    body="Please evaluate this output..."
)
```

### **3. External System Integration**

External systems can identify agents by email:

```python
# External webhook
{
  "agent_email": "support-bot@acme-corp.laborforge",
  "event": "ticket_assigned",
  "ticket_id": "123"
}
```

### **4. Notification System**

Agents can receive system notifications:

```python
# Future feature
notify_agent(
    agent_email="admin-agent@laborforge.system",
    notification_type="system_alert",
    message="High error rate detected"
)
```

---

## API Reference

### **Agent CRUD Endpoints**

#### **GET /agents**
Returns list of agents with email addresses.

**Response**:
```json
[
  {
    "id": 1,
    "slug": "admin-agent",
    "name": "Admin Agent",
    "email": "admin-agent@laborforge.system",
    "persona": "Primary system administrator agent",
    "enabled": true
  }
]
```

#### **POST /agents**
Create a new agent with optional email.

**Request**:
```json
{
  "name": "My Agent",
  "email": "my-agent@ecosystem.laborforge",
  "persona": "Agent description"
}
```

#### **PATCH /agents/{agent_id}**
Update agent including email.

**Request**:
```json
{
  "email": "new-email@domain.com"
}
```

---

## Database Schema Reference

```sql
-- agents table structure
CREATE TABLE agents (
    id SERIAL PRIMARY KEY,
    slug VARCHAR UNIQUE NOT NULL,
    name VARCHAR NOT NULL,
    email VARCHAR UNIQUE,  -- NEW FIELD
    persona TEXT,
    instructions TEXT,
    model VARCHAR,
    provider VARCHAR,
    confidence FLOAT DEFAULT 0.85,
    memory_scope VARCHAR DEFAULT 'all',
    enabled BOOLEAN DEFAULT TRUE,
    is_platform_agent BOOLEAN DEFAULT FALSE,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Unique index on email
CREATE UNIQUE INDEX ix_agents_email ON agents(email);
```

---

## Validation & Constraints

### **Email Uniqueness**

Each agent must have a unique email address:

```python
# This will fail if email already exists
agent1 = Agent(name="Agent 1", email="test@example.com")
agent2 = Agent(name="Agent 2", email="test@example.com")  # ERROR: Duplicate
```

### **Email Format**

While not enforced at database level, emails should follow standard format:

```
{local-part}@{domain}
```

**Valid Examples**:
- `admin@laborforge.system`
- `agent-1@ecosystem.laborforge`
- `bot_123@company.com`

**Invalid Examples**:
- `not-an-email`
- `@domain.com`
- `local@`

---

## Benefits

### **1. Clear Identity**
Each agent has a unique, verifiable identifier beyond just ID/slug.

### **2. Agent Autonomy**
Reinforces the concept that agents are independent entities, not user resources.

### **3. Future-Proof**
Foundation for:
- Agent-based authentication
- Inter-agent communication
- External system integration
- Notification systems

### **4. Debugging**
Easy to identify agents in logs, emails, external systems:
```
[INFO] agent@laborforge.system: Processing request
```

### **5. External Integration**
Third-party systems can identify agents by email:
```javascript
// Webhook from external system
{
  "agent": "support-bot@acme.laborforge",
  "action": "ticket_assigned"
}
```

---

## Technical Notes

### **Backward Compatibility**

✅ **100% Backward Compatible**:
- Email field is **nullable**
- Existing agents continue to work without email
- API accepts requests with or without email
- No breaking changes to existing functionality

### **Performance**

- **Indexed**: Email lookups are fast (unique index)
- **No overhead**: NULL emails have no performance impact
- **Efficient queries**: Can query by email or ignore it entirely

### **Security**

- **No authentication yet**: Email is currently just an identifier
- **No validation**: Email format not enforced (future enhancement)
- **Public visibility**: Email visible in API responses (not sensitive)

---

## See Also

- [Agent API Documentation](../api/agents.md)
- [Database Schema](../../architecture/DATABASE_SCHEMA.md)
- [CHANGELOG v0.9.43](../../project-management/version-control/CHANGELOG.md#0943---2025-10-11)
- [Alembic Migration](../../../alembic/versions/j4k7m92p6q8s_add_agent_email_for_identity.py)

---

**Document Version**: 1.0  
**Last Updated**: 2025-10-11  
**Status**: ✅ Implemented  
**Related Version**: 0.9.43



