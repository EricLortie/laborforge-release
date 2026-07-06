"""
MCP Admin Server

Provides administrative tools and resources for system agents to maintain
the LaborForge infrastructure, including:
- Model capability management
- Provider configuration validation
- Model synchronization
- Audit logging

This server implements the Model Context Protocol (MCP) specification.
"""

from .server import AdminServer, create_admin_server

__all__ = ["AdminServer", "create_admin_server"]
