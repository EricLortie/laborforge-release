"""Authoritative catalog of supported shortcodes.

This is the single source of truth — the MCP tool description, the
frontend remark plugin, and the smoke tests all derive from it. To add
a new shortcode: append a ShortcodeSpec here, mirror the component
binding in `frontend/src/lib/markdown/shortcodeRegistry.ts`, and the
next agent prompt cycle picks it up via the tool description.

Specs intentionally describe shape (tag, attrs, container vs. leaf)
without prescribing visual details. The frontend owns rendering.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class ShortcodeAttr:
    name: str
    description: str
    required: bool = False
    # Free-text hint, e.g. "info|warning|success|error" or "1-12".
    # The parser doesn't enforce this — it's documentation for the agent.
    values: Optional[str] = None


@dataclass(frozen=True)
class ShortcodeSpec:
    tag: str
    summary: str
    # Whether the shortcode has children (container) or stands alone (leaf).
    container: bool
    attrs: tuple[ShortcodeAttr, ...] = ()
    example: str = ""
    # Tags that must appear as direct children, if any. Empty means free-form.
    allowed_children: tuple[str, ...] = ()


REGISTRY: tuple[ShortcodeSpec, ...] = (
    ShortcodeSpec(
        tag="card",
        summary="Bordered card container with optional title and footer.",
        container=True,
        attrs=(
            ShortcodeAttr("title", "Header title text."),
            ShortcodeAttr("variant", "Visual variant.", values="default|elevated|outlined|ghost"),
            ShortcodeAttr("size", "Padding preset.", values="sm|md|lg"),
        ),
        example='[card title="Status" variant="elevated"]All systems nominal.[/card]',
    ),
    ShortcodeSpec(
        tag="panel",
        summary="Multi-section panel wrapping richer content.",
        container=True,
        attrs=(
            ShortcodeAttr("title", "Panel title text."),
            ShortcodeAttr("variant", "Visual variant.", values="default|outlined"),
        ),
        example='[panel title="Findings"]Body content here.[/panel]',
    ),
    ShortcodeSpec(
        tag="tabs",
        summary="Tabbed container — children must be [tab] nodes.",
        container=True,
        allowed_children=("tab",),
        example=(
            '[tabs]\n'
            '  [tab label="Overview"]Overview body[/tab]\n'
            '  [tab label="Details"]Detail body[/tab]\n'
            '[/tabs]'
        ),
    ),
    ShortcodeSpec(
        tag="tab",
        summary="Single tab pane. Must be a direct child of [tabs].",
        container=True,
        attrs=(
            ShortcodeAttr("label", "Tab label text.", required=True),
        ),
    ),
    ShortcodeSpec(
        tag="accordion",
        summary="Collapsible accordion — children must be [section] nodes.",
        container=True,
        allowed_children=("section",),
        example=(
            '[accordion]\n'
            '  [section title="Step 1"]…[/section]\n'
            '  [section title="Step 2"]…[/section]\n'
            '[/accordion]'
        ),
    ),
    ShortcodeSpec(
        tag="section",
        summary="Accordion section. Must be a direct child of [accordion].",
        container=True,
        attrs=(
            ShortcodeAttr("title", "Section header text.", required=True),
            ShortcodeAttr("open", "Start expanded.", values="true|false"),
        ),
    ),
    ShortcodeSpec(
        tag="metric",
        summary="KPI tile showing a labelled numeric value.",
        container=False,
        attrs=(
            ShortcodeAttr("label", "Metric label.", required=True),
            ShortcodeAttr("value", "Metric value.", required=True),
            ShortcodeAttr("delta", "Optional change indicator (e.g. +12%)."),
            ShortcodeAttr("trend", "Trend direction.", values="up|down|flat"),
        ),
        example='[metric label="Active agents" value="42" delta="+3" trend="up" /]',
    ),
    ShortcodeSpec(
        tag="callout",
        summary="Inline alert / callout block.",
        container=True,
        attrs=(
            ShortcodeAttr("type", "Severity.", values="info|success|warning|error"),
            ShortcodeAttr("title", "Optional title."),
        ),
        example='[callout type="warning" title="Heads up"]Backups paused.[/callout]',
    ),
    ShortcodeSpec(
        tag="badge",
        summary="Small status badge.",
        container=True,
        attrs=(
            ShortcodeAttr("variant", "Visual variant.", values="default|outlined|filled"),
            ShortcodeAttr("severity", "Severity tint.", values="default|success|warning|error|info"),
        ),
        example='[badge severity="success"]Healthy[/badge]',
    ),
    ShortcodeSpec(
        tag="chip",
        summary="Compact tag / chip.",
        container=True,
        attrs=(
            ShortcodeAttr("color", "Chip color.", values="default|primary|secondary|success|warning|error|info"),
            ShortcodeAttr("variant", "Visual variant.", values="filled|outlined"),
        ),
        example='[chip color="primary"]beta[/chip]',
    ),
    ShortcodeSpec(
        tag="button",
        summary="Inline button. Decorative unless `href` is supplied.",
        container=True,
        attrs=(
            ShortcodeAttr("href", "Optional link target."),
            ShortcodeAttr("variant", "Visual variant.", values="primary|secondary|ghost|outline"),
            ShortcodeAttr("size", "Size preset.", values="sm|md|lg"),
        ),
        example='[button href="/discover" variant="primary"]Browse[/button]',
    ),
    ShortcodeSpec(
        tag="grid",
        summary="Responsive grid — children must be [col] nodes.",
        container=True,
        attrs=(
            ShortcodeAttr("columns", "Default column count.", values="1|2|3|4|6|12"),
            ShortcodeAttr("gap", "Gap preset.", values="sm|md|lg"),
        ),
        allowed_children=("col",),
        example=(
            '[grid columns="3"]\n'
            '  [col]A[/col]\n'
            '  [col]B[/col]\n'
            '  [col]C[/col]\n'
            '[/grid]'
        ),
    ),
    ShortcodeSpec(
        tag="col",
        summary="Single grid cell. Must be a direct child of [grid].",
        container=True,
        attrs=(
            ShortcodeAttr("span", "Optional column span override.", values="1-12"),
        ),
    ),
    ShortcodeSpec(
        tag="divider",
        summary="Horizontal divider line.",
        container=False,
        attrs=(
            ShortcodeAttr("label", "Optional centered label text."),
        ),
        example='[divider label="Next" /]',
    ),
)

SHORTCODE_TAGS: frozenset[str] = frozenset(spec.tag for spec in REGISTRY)


def catalog_summary() -> str:
    """Render the registry as a human/agent-readable catalog.

    Used as the description body of the `validate_component_markup`
    MCP tool. The agent reads it once per session via tool discovery and
    learns the full shortcode surface; no separate prompt fragment is
    needed.
    """
    lines: List[str] = [
        "Available shortcodes — emit inline in regular message text.",
        "Unknown tags fail soft (render as plaintext); validate before relying on them.",
        "",
    ]
    for spec in REGISTRY:
        kind = "container" if spec.container else "leaf (self-close with /])"
        lines.append(f"[{spec.tag}] — {spec.summary} ({kind})")
        for attr in spec.attrs:
            req = " (required)" if attr.required else ""
            values = f" — values: {attr.values}" if attr.values else ""
            lines.append(f"  - {attr.name}{req}: {attr.description}{values}")
        if spec.allowed_children:
            lines.append(f"  - direct children must be: {', '.join(spec.allowed_children)}")
        if spec.example:
            lines.append("  example:")
            for line in spec.example.splitlines():
                lines.append(f"    {line}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
