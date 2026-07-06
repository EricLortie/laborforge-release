# Agent Discovery Protocol (ADP) - Simplified Specification

**Version**: 0.2.0-draft  
**Status**: Proposal (Revised)  
**Date**: 2025-01-09  
**Inspired By**: Model Context Protocol (MCP) simplicity

---

## The Problem (One Sentence)

**How does Agent A discover and communicate with Agent B?**

That's it. Everything else is feature creep.

---

## The Solution (MCP-Style Simplicity)

### **ADP is JSON-RPC 2.0 with 3 primitives:**

1. **Agents** - Discoverable agent directory (like MCP Resources)
2. **Capabilities** - What agents can do (like MCP Tools)
3. **Messages** - How to communicate (like MCP Prompts)

**Architecture**: Client-server, just like MCP.

---

## Core Primitives

### 1. **Agents** (Agent Registry)

**Purpose**: List discoverable agents

**Endpoint**: `GET /api/adp/v1/agents`

**Response**:
```json
{
  "agents": [
    {
      "id": "admin-agent",
      "name": "Admin Agent",
      "slug": "admin",
      "capabilities": ["analytics", "reporting", "administration"],
      "endpoint": "https://laborforge.ai/api/adp/v1/agents/admin",
      "ecosystem_id": 1
    }
  ]
}
```

**That's the registry. Simple list.**

---

### 2. **Capabilities** (Agent Descriptor)

**Purpose**: Describe what an agent can do

**Endpoint**: `GET /api/adp/v1/agents/:id`

**Response**:
```json
{
  "id": "admin-agent",
  "name": "Admin Agent",
  "description": "System administration and analytics agent",
  "capabilities": {
    "tools": ["get_system_stats", "analyze_usage", "generate_report"],
    "languages": ["en"],
    "max_context_length": 4096
  },
  "endpoints": {
    "chat": "/api/chat/agents/admin",
    "invoke": "/api/adp/v1/agents/admin/invoke"
  },
  "metadata": {
    "version": "1.0.0",
    "ecosystem": "admin"
  }
}
```

**Like MCP's server info. Simple descriptor.**

---

### 3. **Messages** (Agent Communication)

**Purpose**: Invoke an agent or send it a message

**Endpoint**: `POST /api/adp/v1/agents/:id/invoke`

**Request**:
```json
{
  "method": "invoke",
  "params": {
    "message": "Analyze user growth from last month",
    "context": {
      "conversation_id": "conv-123",
      "user_id": "user-456"
    }
  }
}
```

**Response**:
```json
{
  "result": {
    "message": "User growth was 15% last month...",
    "actions": [],
    "metadata": {
      "tokens_used": 245,
      "response_time_ms": 1230
    }
  }
}
```

**Like MCP tool calls. Simple invocation.**

---

## Agent Tagging (@mentions)

**Syntax**: `@agent-name` (intra-ecosystem only for MVP)

**How it works**:
1. User types `@admin`
2. Chat frontend queries `/api/adp/v1/agents?search=admin`
3. Autocomplete shows matching agents
4. User selects, agent ID embedded in message
5. Backend notifies agent: `POST /api/adp/v1/agents/admin/invoke` with context
6. Agent joins conversation (optional)

**That's it. No federation, no OAuth2, no trust scoring.**

---

## Implementation (3 Phases, Not 7)

### **Phase 1: Registry (Week 1)**
- [ ] Create `AgentRegistry` model
- [ ] Implement `GET /api/adp/v1/agents`
- [ ] Implement `GET /api/adp/v1/agents/:id`
- [ ] Basic agent list UI

**Deliverable**: Can list agents via API

---

### **Phase 2: Tagging (Week 2)**
- [ ] @mention parser in chat
- [ ] Autocomplete component
- [ ] Implement `POST /api/adp/v1/agents/:id/invoke`
- [ ] Agent notification when tagged

**Deliverable**: Can @mention agents in chat

---

### **Phase 3: Multi-Agent (Week 3)**
- [ ] Multiple agents in same conversation
- [ ] Agent-to-agent tool for one agent to invoke another
- [ ] Basic conversation history for agents

**Deliverable**: Multi-agent conversations work

---

## What We're NOT Doing (Feature Creep)

❌ **Federation** - Cross-platform is out of scope for MVP  
❌ **Trust/Reputation** - Not needed for internal agent discovery  
❌ **Marketplace** - Feature for later  
❌ **OAuth2 flows** - Use existing LaborForge auth  
❌ **DNS-like hierarchical naming** - Over-engineered  
❌ **Review systems** - Not needed  
❌ **Analytics dashboards** - Use existing monitoring  
❌ **Agent status/presence** - Nice-to-have, not MVP

---

## Files to Create (Minimal)

### Backend:
```
modules/models.py                  # Add AgentRegistry model (optional, can use existing Agent model)
modules/api/adp.py                # 3 endpoints (list, get, invoke)
modules/services/mention_parser.py # @mention parsing
```

### Frontend:
```
frontend/src/api/adp.ts           # ADP client
frontend/src/hooks/useMentionAutocomplete.ts
frontend/src/components/chat/MentionAutocomplete.tsx
```

**That's ~5 files total. Not 20+.**

---

## Architecture (Simple Client-Server)

```
┌─────────────────────────────────────────┐
│         LaborForge Frontend             │
│                                         │
│  ┌──────────────┐                      │
│  │  Chat Input  │──────▶ @mention      │
│  │  with @...   │        parser        │
│  └──────────────┘           │           │
│                             ▼           │
│                    ┌────────────────┐   │
│                    │  ADP Client    │   │
│                    │  (fetch API)   │   │
│                    └────────┬───────┘   │
└─────────────────────────────┼───────────┘
                              │
                    ┌─────────▼──────────┐
                    │   ADP Server       │
                    │   (FastAPI)        │
                    │                    │
                    │  GET  /agents      │
                    │  GET  /agents/:id  │
                    │  POST /agents/:id/invoke │
                    └────────────────────┘
```

**No federation layer. No external registries. Just internal agent discovery.**

---

## Comparison: MCP vs ADP (Both Simple)

| Aspect | MCP | ADP |
|--------|-----|-----|
| **Purpose** | AI ↔ Data/Tools | Agent ↔ Agent |
| **Architecture** | Client-server | Client-server |
| **Protocol** | JSON-RPC 2.0 | JSON-RPC 2.0 |
| **Primitives** | Resources, Tools, Prompts | Agents, Capabilities, Messages |
| **Scope** | Access external data | Discover internal agents |
| **Auth** | API keys | Existing LaborForge auth |
| **Federation** | No | No (not in MVP) |
| **Complexity** | Low | Low |

---

## Integration Points (Minimal)

### 1. **Chat** (`modules/api/chat.py`)
- Parse @mentions in user messages
- Resolve agent IDs
- Notify tagged agents

### 2. **Agents** (`modules/api/agents.py`)
- Already have agent CRUD
- Just add ADP endpoints that wrap existing data

### 3. **Agent Tools** (`modules/tools/`)
- Add `invoke_agent(agent_id, message)` tool
- Agents can now call other agents

**That's it. 3 integration points.**

---

## Success Metrics (Focused)

### MVP Success:
- [ ] Users can type `@agent-name` and get autocomplete
- [ ] Tagged agents receive notifications
- [ ] Agents can join conversations
- [ ] Agents can invoke other agents via tools
- [ ] Zero security vulnerabilities

### Not Measuring (Out of Scope):
- ~~Cross-platform adoption~~
- ~~Trust scores~~
- ~~Agent marketplace revenue~~
- ~~Network effects~~

---

## Security (Reuse Existing)

**Auth**: Use existing LaborForge JWT auth  
**Permissions**: Use existing ecosystem membership checks  
**Rate Limiting**: Use existing FastAPI rate limiting  
**Audit Logs**: Use existing logging infrastructure

**Don't build new security. Reuse what works.**

---

## Roadmap (Realistic)

### Week 1: Registry
- Build 3 ADP endpoints
- Create agent list UI
- Wire up existing agent data

### Week 2: Tagging  
- Build @mention parser
- Create autocomplete component
- Implement agent notifications

### Week 3: Multi-Agent
- Enable multiple agents in conversations
- Create `invoke_agent` tool
- Test agent-to-agent communication

### Week 4: Polish & Documentation
- Write API docs
- Add tests
- Fix bugs
- Ship it

**Total: 4 weeks, not 14.**

---

## Future (Post-MVP)

**If ADP proves useful**, we can add:
- Cross-ecosystem support (@agent@other-ecosystem)
- External platform federation (v2.0)
- Trust/reputation (if needed)
- Agent marketplace (separate feature)

**But let's validate the core concept first.**

---

## Why This is Better

### Original ADP Proposal:
- 1,126 lines of documentation
- 7 phases, 14 weeks
- $240k budget
- Federated registries, OAuth2, reputation systems
- **Solving problems we don't have yet**

### Simplified ADP:
- 200 lines of documentation
- 3 phases, 4 weeks
- ~$40k budget (1-2 engineers)
- JSON-RPC endpoints, @mention parsing
- **Solving the actual problem: agent discovery**

---

## The MCP Lesson

**MCP succeeded because it's simple:**
- 3 primitives
- JSON-RPC 2.0
- Client-server
- Solves one problem well

**ADP should follow the same philosophy:**
- 3 primitives
- JSON-RPC 2.0  
- Client-server
- Solves agent discovery, nothing more

---

## Conclusion

**Original Question**: "How does Agent A discover and communicate with Agent B?"

**Original Answer**: 7 phases, federated registries, trust systems, marketplaces

**Correct Answer**: 3 API endpoints, @mention parsing, agent invocation

**Ship the simple version. Iterate based on real usage.**

---

**Document Version**: 0.2.0-draft (Simplified)  
**Last Updated**: 2025-01-09  
**Philosophy**: "Make it work, then make it better"

---

## Appendix: Complete API Spec

### List Agents
```
GET /api/adp/v1/agents?search=admin&ecosystem_id=1
→ { agents: [...] }
```

### Get Agent Details
```
GET /api/adp/v1/agents/admin
→ { id, name, capabilities, endpoints, ... }
```

### Invoke Agent
```
POST /api/adp/v1/agents/admin/invoke
{ message: "...", context: {...} }
→ { result: { message: "...", actions: [...] } }
```

**3 endpoints. That's the whole protocol.**

---

**End of Simplified Specification**

