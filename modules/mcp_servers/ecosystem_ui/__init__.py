"""
Platform Ecosystem UI MCP Server.

Generic, tenant-agnostic server that lets any ecosystem ship and
author inline UI artifacts (HTML / Remote-DOM) without writing any
platform code. Assets live on disk under
``imports/packages/platform/ecosystems/<slug>/ui-assets/`` and resolve
via the ``ui://ecosystem-ui/<slug>/<component>`` URI scheme.

This is the recommended pattern for any tenant wanting inline chat
rendering of their tools' outputs — see
``docs/architecture/TENANT_EXTERNAL_INTEGRATION.md``.
"""

from modules.mcp_servers.ecosystem_ui.server import EcosystemUIServer

__all__ = ["EcosystemUIServer"]
