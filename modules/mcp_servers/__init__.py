"""
MCP (Model Context Protocol) Servers

This module implements MCP-like servers that expose tools and resources
to AI agents for system administration and automation tasks.

MCP Concept:
- Tools: Functions that agents can call to perform actions
- Resources: Data endpoints that agents can read
- Server: Exposes tools and resources via a standard interface

Current Servers:
- admin: Infrastructure management (capability updates, config validation, etc.)

Future Servers:
- documents: Document management and search
- users: User and permission management
- tools: Tool registry and configuration
"""
