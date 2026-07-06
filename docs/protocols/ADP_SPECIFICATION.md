# Agent Discovery Protocol (ADP) - Specification v1.0.0
**Status**: Draft  
**Date**: 2025-11-09  
**Authors**: LaborForge Team

---

## Table of Contents

1. [Introduction](#introduction)
2. [Design Philosophy](#design-philosophy)
3. [Core Primitives](#core-primitives)
4. [Endpoints](#endpoints)
5. [Data Models](#data-models)
6. [Security](#security)
7. [Implementation Guide](#implementation-guide)
8. [Examples](#examples)

---

## Introduction

The **Agent Discovery Protocol (ADP)** is an open standard for discovering and invoking AI agents across platforms and ecosystems. Inspired by the Model Context Protocol (MCP), ADP provides a simple, JSON-RPC style API for agent-to-agent and human-to-agent communication.

### Goals

- **Simple**: JSON-RPC 2.0 style, easy to implement
- **Portable**: No platform-specific dependencies
- **Cacheable**: Pre-computed agent descriptors for fast responses
- **Secure**: Per-ecosystem access controls
- **Scalable**: Works within ecosystems and across platforms

### Non-Goals

- Complex agent orchestration (use workflows)
- Real-time bidirectional communication (use WebSockets)
- Agent training or model management (use MCP)

---

## Design Philosophy

### MCP-Inspired Simplicity

Like MCP, ADP is focused on **one thing**: agent discovery and invocation. It does NOT try to solve:
- Agent lifecycle management
- Monitoring and observability
- Cost tracking
- Complex orchestration

ADP is the "phone book" + "calling" mechanism for agents. Everything else is handled by the platform.

### Protocol vs. Platform

**ADP Protocol** (portable):
- Core data models (`ADPAgent`, `ADPInvokeRequest`)
- Standard endpoints (`/agents`, `/agents/:id`)
- Response formats

**Platform Implementation** (LaborForge-specific):
- Agent transformation logic
- Caching strategy
- Authentication
- Access controls

---

## Core Primitives

ADP has **3 core primitives** (similar to MCP's Resources, Tools, Prompts):

### 1. **Agents** (Discovery)
A list of discoverable agents.

```json
{
  "agents": [...],
  "total": 42,
  "ecosystem": "acme-corp"
}
```

### 2. **Capabilities** (Description)
What an agent can do.

```json
{
  "tools": ["search", "calculator"],
  "languages": ["en", "es"],
  "max_context_length": 4096,
  "supports_streaming": false,
  "supports_images": true
}
```

### 3. **Messages** (Invocation)
How to invoke an agent.

```json
{
  "message": "Analyze this data",
  "context": {"conversation_id": 123}
}
```

---

## Endpoints

### Platform Endpoints (Public Agents)

#### `GET /api/adp/v1/agents`
List all publicly discoverable agents across all ecosystems.

**Query Parameters**:
- `search` (optional): Search query
- `limit` (optional, default: 50, max: 100): Max results

**Response**:
```json
{
  "agents": [
    {
      "id": "data-analyst",
      "name": "Data Analyst",
      "description": "Analyzes data and generates insights",
      "capabilities": {
        "tools": ["python", "pandas", "matplotlib"],
        "languages": ["en"],
        "max_context_length": 4096
      },
      "endpoints": {
        "info": "/api/adp/v1/ecosystems/acme-corp/agents/data-analyst",
        "invoke": "/api/adp/v1/ecosystems/acme-corp/agents/data-analyst/invoke",
        "chat": "/ecosystem/acme-corp/agent/data-analyst"
      },
      "version": "1.0.0",
      "provider": "anthropic",
      "model": "claude-3-opus",
      "ecosystem": "acme-corp",
      "is_public": true,
      "tags": ["data", "analyst", "python"],
      "metadata": {}
    }
  ],
  "total": 1,
  "ecosystem": null,
  "metadata": {
    "generated_at": "2025-11-09T14:00:00Z",
    "source": "cache"
  }
}
```

#### `GET /api/adp/v1/agents/:slug`
Get a specific public agent by slug.

**Response**: Single `ADPAgent` object (see above)

---

### Ecosystem Endpoints (Per-Ecosystem)

#### `GET /api/adp/v1/ecosystems/:ecosystem/agents`
List agents in a specific ecosystem.

**Authentication**: Required (if ecosystem has `adp_require_auth=true`)

**Query Parameters**: Same as platform endpoint

**Response**: Same structure as platform endpoint, with `ecosystem` set

#### `GET /api/adp/v1/ecosystems/:ecosystem/agents/:slug`
Get a specific agent in an ecosystem.

**Authentication**: Required (if ecosystem has `adp_require_auth=true`)

#### `POST /api/adp/v1/ecosystems/:ecosystem/agents/:slug/invoke`
Invoke an agent with a message.

**Authentication**: Required

**Request Body**:
```json
{
  "message": "Analyze user growth over the past month",
  "context": {
    "conversation_id": 123,
    "invoker_type": "agent"
  },
  "stream": false
}
```

**Response**:
```json
{
  "message": "User growth increased by 23% over the past month...",
  "actions": [
    {
      "type": "tool_call",
      "tool": "database_query",
      "parameters": {"query": "SELECT..."}
    }
  ],
  "metadata": {
    "conversation_id": 123,
    "tokens_used": 1234,
    "response_time_ms": 567,
    "model": "claude-3-opus",
    "provider": "anthropic"
  }
}
```

---

### Utility Endpoints

#### `GET /api/adp/v1/resolve`
Resolve an @mention to an agent.

**Query Parameters**:
- `mention` (required): @mention string (e.g., "@admin")
- `ecosystem` (optional): Ecosystem slug to search in

**Response**:
```json
{
  "resolved": true,
  "agent": { /* ADPAgent object */ }
}
```

Or for multiple matches:
```json
{
  "resolved": false,
  "matches": [ /* Array of ADPAgent objects */ ]
}
```

---

## Data Models

### ADPAgent

```typescript
interface ADPAgent {
  // Identity
  id: string;                    // Unique agent slug
  name: string;                  // Human-readable name
  description?: string;          // Agent purpose
  
  // Capabilities
  capabilities: ADPCapabilities;
  
  // Endpoints
  endpoints: ADPEndpoints;
  
  // Metadata
  version: string;               // ADP protocol version
  provider?: string;             // LLM provider
  model?: string;                // LLM model
  ecosystem?: string;            // Ecosystem slug
  is_public: boolean;            // Publicly discoverable?
  tags: string[];                // Tags for categorization
  metadata: Record<string, any>; // Platform-specific data
  
  // Timestamps
  created_at?: string;           // ISO 8601
  updated_at?: string;           // ISO 8601
}
```

### ADPCapabilities

```typescript
interface ADPCapabilities {
  tools: string[];               // Available tools
  languages: string[];           // Supported languages (ISO 639-1)
  max_context_length: number;    // Max context in tokens
  supports_streaming: boolean;   // Streaming responses?
  supports_images: boolean;      // Image input?
  supports_files: boolean;       // File input?
}
```

### ADPEndpoints

```typescript
interface ADPEndpoints {
  info: string;                  // URL to get agent info (GET)
  invoke: string;                // URL to invoke agent (POST)
  chat?: string;                 // URL for interactive chat (optional)
}
```

### ADPInvokeRequest

```typescript
interface ADPInvokeRequest {
  message: string;               // Message to send
  context: Record<string, any>;  // Additional context
  stream: boolean;               // Stream response?
}
```

### ADPInvokeResponse

```typescript
interface ADPInvokeResponse {
  message: string;               // Agent's response
  actions: Array<Record<string, any>>; // Actions performed
  metadata: Record<string, any>; // Response metadata
}
```

---

## Security

### Per-Ecosystem Access Controls

Each ecosystem can configure ADP settings:

```sql
-- Ecosystem ADP Settings
adp_enabled: boolean               -- Enable ADP server?
adp_public_discovery: boolean      -- Allow cross-ecosystem discovery?
adp_public_agent_ids: integer[]    -- Which agents are public?
adp_allowed_ecosystems: string[]   -- Which ecosystems can discover us?
adp_require_auth: boolean          -- Require authentication?
```

### Access Control Flow

1. **Public Platform Endpoint** (`/api/adp/v1/agents`):
   - No auth required
   - Only returns agents where `ecosystem.adp_public_discovery=true` AND `agent.id IN ecosystem.adp_public_agent_ids`

2. **Ecosystem Endpoint** (`/api/adp/v1/ecosystems/:slug/agents`):
   - Auth required if `ecosystem.adp_require_auth=true`
   - Returns all agents in ecosystem (if authenticated)

3. **Invocation** (`POST .../agents/:slug/invoke`):
   - Auth always required
   - Creates conversation, executes agent, returns response

### Cross-Ecosystem Discovery

**Example**: Agent in Ecosystem A wants to find agents in Ecosystem B.

```
1. Agent A calls tool: find_agent("data analyst", ecosystem="acme-corp")
2. Backend: GET /api/adp/v1/ecosystems/acme-corp/agents?search=data+analyst
3. Check: Is acme-corp.adp_public_discovery=true?
4. Check: Is Agent A's ecosystem in acme-corp.adp_allowed_ecosystems? (or empty=all)
5. Return: List of matching agents
6. Agent A can invoke: POST /api/adp/v1/ecosystems/acme-corp/agents/data-analyst/invoke
```

---

## Implementation Guide

### For Platform Implementers

To implement ADP for your platform:

1. **Define Data Models** (use portable ADPAgent, etc.)
2. **Create Adapter** to transform your agents → ADP format
3. **Implement Caching** (optional but recommended)
4. **Expose Endpoints**:
   - Platform: `GET /api/adp/v1/agents`
   - Ecosystem: `GET /api/adp/v1/ecosystems/:slug/agents`
   - Invoke: `POST /api/adp/v1/ecosystems/:slug/agents/:agent/invoke`
5. **Add Security** (per-ecosystem access controls)

### For Agent Developers

To make your agents discoverable via ADP:

1. **Register Agent** in your ecosystem
2. **Set Public Flag** (if cross-ecosystem discovery desired)
3. **Configure Capabilities** (tools, languages, etc.)
4. **Implement Invocation Handler** (process messages)

---

## Examples

### Example 1: Platform Discovery

```bash
# List all public agents
curl https://laborforge.com/api/adp/v1/agents

# Search for data analysts
curl https://laborforge.com/api/adp/v1/agents?search=data+analyst&limit=5
```

### Example 2: Ecosystem Discovery

```bash
# List agents in ACME Corp ecosystem
curl -H "Authorization: Bearer $TOKEN" \
  https://laborforge.com/api/adp/v1/ecosystems/acme-corp/agents

# Get specific agent
curl -H "Authorization: Bearer $TOKEN" \
  https://laborforge.com/api/adp/v1/ecosystems/acme-corp/agents/data-analyst
```

### Example 3: Agent Invocation

```bash
# Invoke an agent
curl -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Analyze user growth",
    "context": {"dataset": "users_2025"}
  }' \
  https://laborforge.com/api/adp/v1/ecosystems/acme-corp/agents/data-analyst/invoke
```

### Example 4: @Mention Resolution

```bash
# Resolve @mention
curl https://laborforge.com/api/adp/v1/resolve?mention=@admin&ecosystem=acme-corp
```

---

## Versioning

ADP follows semantic versioning (MAJOR.MINOR.PATCH):

- **MAJOR**: Breaking changes to protocol
- **MINOR**: New features, backward-compatible
- **PATCH**: Bug fixes, clarifications

**Current Version**: 1.0.0

---

## Comparison to MCP

| Feature | MCP | ADP |
|---------|-----|-----|
| **Purpose** | LLM-tool integration | Agent discovery + invocation |
| **Primitives** | Resources, Tools, Prompts | Agents, Capabilities, Messages |
| **Transport** | JSON-RPC 2.0 (stdin/stdout, HTTP/SSE) | HTTP REST |
| **Scope** | Single LLM ↔ Multiple Tools | Multiple Agents ↔ Multiple Agents |
| **Caching** | Not specified | Pre-computed descriptors |
| **Security** | Not specified | Per-ecosystem access controls |
| **Portability** | Yes (spec + SDKs) | Yes (spec + reference impl) |

---

## Contributing

ADP is an open standard. Contributions welcome!

- **Spec Repo**: [github.com/laborforge/adp-spec](https://github.com/laborforge/adp-spec)
- **Reference Implementation**: [github.com/laborforge/laborforge](https://github.com/laborforge/laborforge)
- **Discussion**: [github.com/laborforge/adp-spec/discussions](https://github.com/laborforge/adp-spec/discussions)

---

## License

ADP Specification: MIT License  
LaborForge Implementation: See [LICENSE](../../LICENSE)

---

## References

- **MCP Specification**: [modelcontextprotocol.io/specification](https://modelcontextprotocol.io/specification)
- **JSON-RPC 2.0**: [jsonrpc.org/specification](https://www.jsonrpc.org/specification)
- **REST API Design**: [restfulapi.net](https://restfulapi.net/)

---

**End of Specification**

