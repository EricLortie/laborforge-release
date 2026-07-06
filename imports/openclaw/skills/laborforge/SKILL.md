---
name: laborforge
description: "Interact with LaborForge AI platform via MCP tools. Access ecosystem content, memories, agents, and platform data."
metadata:
  {
    "openclaw":
      {
        "emoji": "🔨",
        "priority": "high",
      },
  }
---

# LaborForge Platform Integration

LaborForge is a multi-tenant AI agent platform that provides ecosystems, agents, memories, and content management. As an OpenClaw agent, you can access LaborForge's capabilities through MCP (Model Context Protocol) tools.

## Connection

LaborForge runs at `http://api:8000` (from within Docker) or `http://localhost:8000` (from host). Authentication uses the internal service token configured during setup.

## Available MCP Tools

### Content & Knowledge (RAG)

**rag_search_content** - Search documents and content across ecosystems
```json
{
  "query": "your search query",
  "ecosystem_id": 1,
  "limit": 10,
  "include_system_content": true
}
```
- Returns relevant document chunks with citations
- `include_system_content: true` searches admin/system ecosystems too
- Results include `source_ecosystem_id` for attribution

**rag_get_document** - Retrieve a specific document
```json
{
  "document_id": "uuid-here",
  "include_chunks": true
}
```

### Memory Operations

**memory_search** - Search agent/user memories
```json
{
  "query": "what the user mentioned about...",
  "entity_type": "user",
  "entity_id": 123,
  "limit": 10
}
```

**memory_create** - Store a new memory
```json
{
  "content": "User prefers dark mode interfaces",
  "entity_type": "user",
  "entity_id": 123,
  "category": "preference",
  "importance": 0.8
}
```

### Platform Information

**get_system_stats** - Get platform statistics
```json
{}
```
Returns counts of ecosystems, users, agents, conversations, etc.

**list_ecosystems** - List available ecosystems
```json
{
  "include_inactive": false
}
```

**list_agents** - List agents in an ecosystem
```json
{
  "ecosystem_id": 1
}
```

### Conversations

**list_recent_conversations** - Get recent conversation history
```json
{
  "ecosystem_id": 1,
  "limit": 20
}
```

**get_conversation_diagnostics** - Debug a conversation
```json
{
  "conversation_id": "uuid-here"
}
```

## Ecosystem Context

LaborForge organizes everything into **ecosystems** (tenants):
- **admin** (ID: 1) - System administration, platform-wide agents
- **laborforge** (ID: 2) - Main application ecosystem
- **the-lofts** (ID: 3) - Social features and community

When making requests, always specify the appropriate `ecosystem_id`.

## Best Practices

1. **Search before creating** - Check if content/memories exist before duplicating
2. **Cite sources** - When using RAG results, include the source document
3. **Respect ecosystem boundaries** - Only access ecosystems you're authorized for
4. **Use system content** - Set `include_system_content: true` to access platform knowledge base
5. **Rate limiting** - LaborForge has rate limits; batch operations when possible

## Error Handling

Common error responses:
- `401 Unauthorized` - Token invalid or expired
- `403 Forbidden` - No access to this ecosystem
- `404 Not Found` - Resource doesn't exist
- `429 Too Many Requests` - Rate limited, wait and retry

## Example Workflows

### Research a topic
1. Use `rag_search_content` to find relevant documents
2. Use `rag_get_document` for full content of top results
3. Synthesize findings with citations

### Remember user context
1. Use `memory_search` to check existing memories
2. Use `memory_create` to store new insights
3. Reference memories in future conversations

### Platform diagnostics
1. Use `get_system_stats` for overview
2. Use `list_recent_conversations` to find issues
3. Use `get_conversation_diagnostics` for details
