"""Platform UI-Compose MCP Server.

Exposes the shortcode catalog and a validator tool so agents can
self-check their `[card]…[/card]` markup before emitting it. The
frontend's remark plugin uses the same registry to render the
matching GameTheme component at display time — single source of truth.

See `modules/services/component_shortcodes/` for the parser and
registry.
"""

from modules.mcp_servers.ui_compose.server import UIComposeServer

__all__ = ["UIComposeServer"]
