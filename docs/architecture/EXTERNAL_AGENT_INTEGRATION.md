# External Agent Integration Architecture

## Overview

This document defines the architecture for integrating external AI agents with LaborForge. External agents are AI systems running outside LaborForge's core infrastructure (OpenClaw, federated instances, third-party agents) that can both be called by LaborForge and call back into LaborForge for tool access.

**Design Principles:**
- Location-agnostic: Works whether agent is local, remote, or federated
- No duplication: Uses existing MCP, permissions, and execution infrastructure
- Incrementally adoptable: Start with basic tools, expand over time
- Standards-based: Builds on A2A protocol, extends where needed
- Secure by default: Per-agent authentication, permission-scoped access

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              LABORFORGE PLATFORM                             │
│                                                                              │
│  ┌──────────────────────────────────────────────────────────────────────┐  │
│  │                     EXTERNAL AGENT GATEWAY                            │  │
│  │                                                                       │  │
│  │  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────────┐  │  │
│  │  │ Outbound (A2A)  │  │ Inbound (Tools) │  │ Bidirectional       │  │  │
│  │  │                 │  │                 │  │ (Agent-to-Agent)    │  │  │
│  │  │ LF calls agent  │  │ Agent calls LF  │  │ Agents call agents  │  │  │
│  │  │ via A2A adapter │  │ via Tool API    │  │ via messaging       │  │  │
│  │  └────────┬────────┘  └────────┬────────┘  └──────────┬──────────┘  │  │
│  │           │                    │                      │              │  │
│  │           └────────────────────┼──────────────────────┘              │  │
│  │                                │                                      │  │
│  │                    ┌───────────▼───────────┐                         │  │
│  │                    │  Permission Manager   │                         │  │
│  │                    │  (ExternalAgentAccess)│                         │  │
│  │                    └───────────┬───────────┘                         │  │
│  │                                │                                      │  │
│  └────────────────────────────────┼──────────────────────────────────────┘  │
│                                   │                                          │
│  ┌────────────────────────────────▼──────────────────────────────────────┐  │
│  │                        EXISTING INFRASTRUCTURE                         │  │
│  │                                                                        │  │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  │  │
│  │  │MCP Execution│  │Memory Store │  │ RAG Service │  │Agent Comms  │  │  │
│  │  │tool_execute │  │memory_store │  │rag_service  │  │graph_exec   │  │  │
│  │  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘  │  │
│  │                                                                        │  │
│  └────────────────────────────────────────────────────────────────────────┘  │
│                                                                              │
└──────────────────────────────────────────────────────────────────────────────┘
                                      ▲
                                      │ HTTPS + Auth
                                      │
         ┌────────────────────────────┼────────────────────────────┐
         │                            │                            │
         ▼                            ▼                            ▼
   ┌───────────┐              ┌───────────────┐            ┌─────────────┐
   │  OpenClaw │              │ Remote Agent  │            │ Federated   │
   │  (local)  │              │ (cloud/edge)  │            │ LaborForge  │
   │           │              │               │            │             │
   │  Molty    │              │  Future       │            │  A2A Native │
   └───────────┘              └───────────────┘            └─────────────┘
```

---

## Data Model

### ExternalAgentAccess

Tracks credentials and permissions for external agents calling into LaborForge.

```python
class ExternalAgentAccess(Base):
    """Credentials and permissions for external agents to access LaborForge."""
    __tablename__ = "external_agent_access"

    id = Column(Integer, primary_key=True)

    # Link to agent record (external agents have Agent records with external_agent_provider set)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, unique=True)
    agent = relationship("Agent", back_populates="external_access")

    # Authentication
    access_token = Column(String(255), nullable=False, unique=True, index=True)
    token_hash = Column(String(255), nullable=False)  # bcrypt hash for verification
    token_expires_at = Column(DateTime(timezone=True), nullable=True)  # null = never expires

    # Callback configuration (sent when LaborForge calls the agent)
    callback_base_url = Column(String(500), nullable=True)  # e.g., https://laborforge.io/api

    # Permission tiers (which tool categories are allowed)
    # Granular permissions still controlled by AgentMCPPermission
    allowed_tool_categories = Column(JSONB, default=list)  # ["read", "write", "agent", "admin"]

    # Rate limiting
    requests_per_minute = Column(Integer, default=60)
    requests_per_hour = Column(Integer, default=1000)

    # Usage tracking
    total_requests = Column(Integer, default=0)
    last_request_at = Column(DateTime(timezone=True), nullable=True)

    # Status
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
```

### Tool Categories

Tools are categorized for permission management:

| Category | Tools | Description |
|----------|-------|-------------|
| `read` | `rag_search_content`, `memory_search`, `list_agents`, `get_platform_capabilities` | Read-only access |
| `write` | `memory_create`, `memory_update`, `save_content` | Create/modify data |
| `agent` | `send_message_to_agent`, `get_agent_status`, `request_agent_help` | Agent-to-agent |
| `workflow` | `trigger_workflow`, `get_workflow_status` | Workflow operations |
| `admin` | `get_system_stats`, `get_log_analysis`, `run_diagnostics` | Administrative |

---

## API Specification

### POST /api/external/tools/execute

Execute a tool on behalf of an external agent.

**Request:**
```http
POST /api/external/tools/execute
Authorization: Bearer {agent_access_token}
Content-Type: application/json
X-Request-ID: {unique-request-id}

{
  "tool": "rag_search_content",
  "params": {
    "query": "authentication best practices",
    "ecosystem_id": 1,
    "limit": 10
  },
  "context": {
    "conversation_id": "uuid",  // Optional: for audit trail
    "reason": "Researching for user query"  // Optional: for logging
  }
}
```

**Response (Success):**
```json
{
  "success": true,
  "tool": "rag_search_content",
  "result": {
    "documents": [...],
    "total_found": 42
  },
  "execution_time_ms": 234,
  "request_id": "uuid"
}
```

**Response (Error):**
```json
{
  "success": false,
  "error": {
    "code": "PERMISSION_DENIED",
    "message": "Agent does not have access to tool 'admin_get_logs'",
    "tool": "admin_get_logs"
  },
  "request_id": "uuid"
}
```

### GET /api/external/tools/available

List tools available to this agent.

**Response:**
```json
{
  "agent_id": 31,
  "agent_slug": "openclaw-molty",
  "tools": [
    {
      "name": "rag_search_content",
      "category": "read",
      "description": "Search documents and content",
      "parameters": {
        "query": {"type": "string", "required": true},
        "ecosystem_id": {"type": "integer", "required": false},
        "limit": {"type": "integer", "default": 10}
      }
    },
    ...
  ],
  "rate_limits": {
    "requests_per_minute": 60,
    "remaining_this_minute": 45
  }
}
```

### POST /api/external/agents/{agent_id}/message

Send a message to another agent (agent-to-agent communication).

**Request:**
```json
{
  "message": "Can you help me analyze this data?",
  "attachments": [...],
  "priority": "normal",
  "wait_for_response": true,
  "timeout_seconds": 30
}
```

---

## Outbound Integration (LaborForge → External Agent)

When LaborForge calls an external agent, it includes callback credentials:

```python
# In external_agent_router.py execute()

# Build callback context for external agent
callback_context = {
    "callback_url": f"{settings.API_BASE_URL}/api/external/tools/execute",
    "agent_token": external_access.access_token,
    "available_tools": get_available_tools_for_agent(agent),
    "rate_limits": {
        "requests_per_minute": external_access.requests_per_minute,
    }
}

# Include in the message to external agent
a2a_message = A2AMessage(
    role="user",
    parts=[
        A2AMessagePart(type="text", text=user_message),
        A2AMessagePart(type="data", data={"laborforge_callback": callback_context}),
    ],
)
```

The external agent receives:
1. The user's message
2. Its LaborForge identity context
3. Callback credentials to call back for tools
4. List of available tools with rate limits

---

## Implementation Roadmap

### Phase 1: Foundation (Week 1-2)

**Goal:** Molty can search LaborForge content and memories

**Database:**
- [ ] Add `ExternalAgentAccess` model
- [ ] Migration for new table
- [ ] Seed access record for Molty

**API:**
- [ ] `POST /api/external/tools/execute` endpoint
- [ ] `GET /api/external/tools/available` endpoint
- [ ] Token authentication middleware
- [ ] Rate limiting middleware

**Tools (Read Category):**
- [ ] `rag_search_content` - Search documents
- [ ] `rag_get_document` - Get full document
- [ ] `memory_search` - Search memories
- [ ] `get_platform_capabilities` - Discover platform

**Integration:**
- [ ] Update `external_agent_router.py` to include callback context
- [ ] Update OpenClaw skill with callback usage instructions
- [ ] Test end-to-end with Molty

**Files:**
- `modules/models.py` - Add ExternalAgentAccess
- `modules/api/external_tools.py` - New API router
- `modules/providers/external_agents/tool_gateway.py` - Gateway service
- `alembic/versions/xxx_add_external_agent_access.py` - Migration

---

### Phase 2: Write Operations (Week 3)

**Goal:** Molty can store memories and save content

**Tools (Write Category):**
- [ ] `memory_create` - Store new memory
- [ ] `memory_update` - Update existing memory
- [ ] `save_note` - Save a note/document

**Security:**
- [ ] Validate ecosystem access for writes
- [ ] Prevent cross-ecosystem data leakage
- [ ] Audit log all write operations

---

### Phase 3: Agent Communication (Week 4)

**Goal:** External agents can communicate with internal agents

**Tools (Agent Category):**
- [ ] `send_message_to_agent` - Send message to another agent
- [ ] `get_agent_status` - Check if agent is available
- [ ] `request_agent_help` - Request help from specialist agent
- [ ] `list_available_agents` - Discover agents by capability

**Features:**
- [ ] Async message queue for agent-to-agent
- [ ] Response callbacks
- [ ] Conversation threading

---

### Phase 4: Workflows & Advanced (Week 5-6)

**Goal:** External agents can trigger and participate in workflows

**Tools (Workflow Category):**
- [ ] `trigger_workflow` - Start a workflow
- [ ] `get_workflow_status` - Check workflow progress
- [ ] `submit_workflow_input` - Provide input to waiting workflow

**Tools (Admin Category - restricted):**
- [ ] `get_system_stats` - Platform statistics
- [ ] `run_diagnostics` - Health checks (admin agents only)

**Features:**
- [ ] Workflow participation as external node
- [ ] Scheduled callbacks
- [ ] Webhook notifications

---

### Phase 5: Federation (Week 7-8)

**Goal:** Full A2A federation between LaborForge instances

**Features:**
- [ ] Instance discovery via A2A
- [ ] Cross-instance agent routing
- [ ] Distributed tool execution
- [ ] Trust and verification

---

## Security Model

### Authentication

1. **Token-based**: Each external agent gets a unique access token
2. **Token rotation**: Tokens can be rotated without agent downtime
3. **Expiration**: Optional expiration for temporary access

### Authorization

1. **Category-based**: Coarse access control (read, write, agent, admin)
2. **Tool-specific**: Fine-grained via existing AgentMCPPermission
3. **Ecosystem-scoped**: Agents only access their ecosystem unless system agent

### Rate Limiting

1. **Per-agent limits**: Configurable per agent
2. **Category limits**: Different limits for read vs write
3. **Burst handling**: Token bucket algorithm

### Audit Trail

All external tool calls are logged:
```python
ExternalToolAuditLog(
    agent_id=agent.id,
    tool_name="rag_search_content",
    parameters={...},  # Sanitized
    result_summary="Found 10 documents",
    execution_time_ms=234,
    success=True,
    ip_address="...",
    request_id="...",
)
```

---

## OpenClaw Skill Update

The laborforge skill needs to be updated with callback usage:

```markdown
# Using LaborForge Tools

When LaborForge calls you, your message includes a `laborforge_callback` object:

```json
{
  "callback_url": "https://laborforge.io/api/external/tools/execute",
  "agent_token": "your-token",
  "available_tools": ["rag_search_content", "memory_search", ...]
}
```

## Calling Tools

To use a LaborForge tool, make an HTTP POST request:

```bash
curl -X POST "$callback_url" \
  -H "Authorization: Bearer $agent_token" \
  -H "Content-Type: application/json" \
  -d '{
    "tool": "rag_search_content",
    "params": {"query": "your search", "limit": 10}
  }'
```

## Example: Research Workflow

1. Search for relevant documents:
   ```json
   {"tool": "rag_search_content", "params": {"query": "topic"}}
   ```

2. Get full content of top result:
   ```json
   {"tool": "rag_get_document", "params": {"document_id": "uuid"}}
   ```

3. Save findings as memory:
   ```json
   {"tool": "memory_create", "params": {"content": "Key finding...", "category": "research"}}
   ```
```

---

## Testing Strategy

### Unit Tests
- Token validation
- Permission checking
- Rate limiting logic
- Tool parameter validation

### Integration Tests
- End-to-end tool execution
- Cross-ecosystem access prevention
- Rate limit enforcement

### External Agent Tests
- OpenClaw calling back successfully
- Error handling for invalid tokens
- Timeout handling

---

## Metrics & Monitoring

### Key Metrics
- External tool calls per minute (by agent, by tool)
- Latency percentiles (p50, p95, p99)
- Error rate by error type
- Rate limit hits

### Alerts
- Unusual call volume (potential abuse)
- High error rate
- Authentication failures
- Slow tool execution

---

## Migration Path

### For Existing External Agents (Molty)

1. Create `ExternalAgentAccess` record during seeding
2. Update OpenClaw skill with callback instructions
3. No changes needed to existing A2A integration

### For New External Agents

1. Register agent in LaborForge (creates Agent record)
2. Generate access token (creates ExternalAgentAccess)
3. Configure agent with callback URL and token
4. Agent can immediately use allowed tools

---

## Files to Create/Modify

### New Files
| File | Purpose |
|------|---------|
| `modules/api/external_tools.py` | API endpoints |
| `modules/providers/external_agents/tool_gateway.py` | Tool execution gateway |
| `modules/providers/external_agents/auth.py` | Token auth for external agents |
| `alembic/versions/xxx_add_external_agent_access.py` | Database migration |
| `tests/integration/test_external_tools.py` | Integration tests |

### Modified Files
| File | Changes |
|------|---------|
| `modules/models.py` | Add ExternalAgentAccess model |
| `modules/conversations/external_agent_router.py` | Include callback context |
| `modules/seed_external_agents.py` | Seed access tokens |
| `imports/packages/integrations/openclaw/skills/laborforge/SKILL.md` | Callback instructions |

---

## Success Criteria

### Phase 1 Complete When:
- [ ] Molty can search LaborForge documents via callback
- [ ] Molty can search memories via callback
- [ ] All calls are authenticated and rate-limited
- [ ] Audit trail captures all tool usage
- [ ] Error handling works correctly

### Full Integration Complete When:
- [ ] External agents have full read/write access (as permitted)
- [ ] Agent-to-agent communication works
- [ ] Workflows can include external agent nodes
- [ ] Federation between instances is possible
- [ ] Zero code duplication with internal systems
