"""UI-Compose MCP Server.

Exposes the shortcode catalog + a validator agents can call before
emitting `[card]…[/card]`-style markup. The catalog is the canonical
spec — agents read the tool description to learn the surface, validate
their output here, then emit shortcodes inline in regular message
text. The frontend renders them via the matching GameTheme component.

This server is platform-scoped and stateless — there's nothing
tenant-specific about the shortcode grammar.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from modules.mcp_servers._framework import (
    BaseMCPServer,
    DurationEstimate,
    mcp_tool,
)
from modules.services.component_shortcodes import (
    SHORTCODE_TAGS,
    catalog_summary,
    validate,
)

logger = logging.getLogger(__name__)


# Tool description = the catalog. Built once at import time so agents
# see the same text on every discovery cycle.
_VALIDATOR_DESCRIPTION = (
    "Parse a markdown string and report which component shortcodes it "
    "contains, which tags are unknown, and any structural errors. Use "
    "this BEFORE sending a message that contains shortcodes — the "
    "frontend treats unknown tags as plaintext, so they fail silently "
    "if you guess at a tag the platform doesn't support.\n\n"
    + catalog_summary()
    + "\nReturns: {valid: bool, shortcodes_found: [{tag, attrs}], "
    "unknown_tags: [str], errors: [str]}."
)


class UIComposeServer(BaseMCPServer):
    """Stateless platform server: shortcode catalog + validator."""

    SERVER_NAME = "ui-compose"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = (
        "Component-composer surface — validates inline shortcode "
        "markup against the platform's registered GameTheme components."
    )

    @mcp_tool(
        name="validate_component_markup",
        title="Validate Component Shortcode Markup",
        description=_VALIDATOR_DESCRIPTION,
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
        cacheable=True,
        public=True,
    )
    async def _validate_component_markup(
        self,
        markdown: str,
    ) -> Dict[str, Any]:
        """Validate `markdown` against the registered shortcode catalog.

        Args:
            markdown: A markdown / message body that may contain
                `[tag attr="val"]content[/tag]` shortcodes.

        Returns:
            A dict with `valid` (bool), `shortcodes_found` (list of
            `{tag, attrs}`), `unknown_tags` (list of strings), and
            `errors` (list of human-readable parse errors).
        """
        if not isinstance(markdown, str):
            return {
                "success": False,
                "code": "INVALID_PARAMETER",
                "error": "markdown must be a string",
            }

        result = validate(markdown, known_tags=SHORTCODE_TAGS)
        return {
            "success": True,
            **result.to_dict(),
        }

    @mcp_tool(
        name="list_component_shortcodes",
        title="List Available Component Shortcodes",
        description=(
            "Return the full catalog of registered shortcodes — tag "
            "names, attribute schemas, container vs. leaf, and one "
            "example per tag. The same content is embedded in the "
            "`validate_component_markup` tool description, so calling "
            "this is only necessary when you want the catalog as data."
        ),
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
        cacheable=True,
        public=True,
    )
    async def _list_component_shortcodes(self) -> Dict[str, Any]:
        from modules.services.component_shortcodes.registry import REGISTRY

        return {
            "success": True,
            "tags": [
                {
                    "tag": spec.tag,
                    "summary": spec.summary,
                    "container": spec.container,
                    "allowed_children": list(spec.allowed_children),
                    "attrs": [
                        {
                            "name": attr.name,
                            "description": attr.description,
                            "required": attr.required,
                            "values": attr.values,
                        }
                        for attr in spec.attrs
                    ],
                    "example": spec.example,
                }
                for spec in REGISTRY
            ],
        }
