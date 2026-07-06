"""Shortcode parser + registry for the component-composer system.

Agents emit `[name attr="val"]content[/name]` shortcodes inline inside
regular markdown messages. The frontend's remark plugin renders the
matching GameTheme React component. This module supplies the
authoritative grammar so the validator MCP tool, the pytest suite, and
anything else server-side that needs to inspect agent output all agree
with what the frontend will accept.
"""

from modules.services.component_shortcodes.parser import (
    Shortcode,
    ValidationResult,
    parse,
    validate,
)
from modules.services.component_shortcodes.registry import (
    REGISTRY,
    SHORTCODE_TAGS,
    ShortcodeSpec,
    catalog_summary,
)

__all__ = [
    "Shortcode",
    "ValidationResult",
    "parse",
    "validate",
    "REGISTRY",
    "SHORTCODE_TAGS",
    "ShortcodeSpec",
    "catalog_summary",
]
