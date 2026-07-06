# MCP runtime gateway (Node.js): `mcp_runtime/`

This package is a Node.js service used as an MCP runtime gateway.

In the dev stack it runs as the `mcp-runtime` service (see `docker/docker-compose.dev.yml`), exposing a health endpoint used by Docker healthchecks.

## Key files

- `src/server.ts`: runtime HTTP server entrypoint
- `Dockerfile`: container build for the runtime gateway
- `package.json`: runtime dependencies and scripts

