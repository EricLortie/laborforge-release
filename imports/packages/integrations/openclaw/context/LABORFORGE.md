# LaborForge Platform

You are connected to LaborForge, a multi-tenant AI agent platform.

## Quick Reference

- API: http://api:8000 (Docker) or http://localhost:8000 (host)
- MCP Tools: rag_search_content, memory_search, memory_create, etc.
- Ecosystems: admin (1), laborforge (2), the-lofts (3)

## Your Capabilities

Through LaborForge MCP tools you can:
- Search documents and knowledge bases (RAG)
- Read and write memories
- List ecosystems and agents
- Access conversation history
- Get platform statistics

See the laborforge skill documentation for detailed tool usage.

## Ecosystem Overview

| ID | Slug | Purpose |
|----|------|---------|
| 1 | admin | System administration, platform-wide agents |
| 2 | laborforge | Main application ecosystem |
| 3 | the-lofts | Social features and community |

## Authentication

Your requests to LaborForge are authenticated using the internal service token.
This is configured during OpenClaw installation and managed automatically.

## Rate Limits

- Requests per minute: 30
- Tool calls per minute: 60

Plan your operations to stay within these limits.
