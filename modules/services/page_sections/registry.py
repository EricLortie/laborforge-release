"""Authoritative catalog of page-composition section types — the backend
shape mirror of the frontend section registry.

A page is an ordered list of section descriptors (``{type, props}``); the
frontend ``SectionRenderer`` maps each ``type`` to a GameTheme-composed
component (``frontend/src/lib/pages/sectionRegistry.tsx``). This module is the
server-side mirror — it describes the *shape* of each section (which props are
required) without prescribing rendering, exactly as
``modules/services/component_shortcodes/registry.py`` mirrors the shortcode
bindings.

Used for:
  - ``validate_composition`` — envelope + per-section shape checks, so a seeded
    or agent-authored composition is rejected before it reaches the renderer.
  - ``catalog_summary`` — the description body of the page-authoring MCP tool, so
    an agent learns the section surface through tool discovery (no separate
    prompt fragment).

Validation is intentionally shallow: it checks the envelope and the presence of
each section's required top-level props. The frontend registry remains the
source of truth for deep prop shapes and fails soft on unknown section types.

To add a section type: append a ``SectionSpec`` here and mirror the binding in
the frontend ``sectionRegistry.tsx``.

See ``docs/architecture/DYNAMIC_PAGES.md``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class PropSpec:
    name: str
    description: str
    required: bool = False


@dataclass(frozen=True)
class SectionSpec:
    type: str
    summary: str
    # Static sections carry all their content in the descriptor. Data-bound
    # sections also pull live `/api/public/*` feeds at render time (the
    # descriptor only carries the surrounding copy).
    data_bound: bool
    props: Tuple[PropSpec, ...] = ()
    # If set, agents may not author this section until the named gate is met.
    # `rich` renders author-supplied markdown+shortcodes and needs the
    # allowlist sanitizer before agent authoring (see DYNAMIC_PAGES.md).
    authoring_gate: Optional[str] = None


_INTRO = PropSpec("intro", "Centered band intro: { heading (required), subheading? }.", required=True)

REGISTRY: Tuple[SectionSpec, ...] = (
    SectionSpec(
        type="hero",
        summary="Hero band: badge, headline, subheadline, CTAs, plus the live agent constellation and platform stats bar (from context).",
        data_bound=True,
        props=(
            PropSpec("badge", "Short eyebrow chip text."),
            PropSpec("headline", "Main headline.", required=True),
            PropSpec("subheadline", "Supporting sentence.", required=True),
            PropSpec("primaryCta", "Primary CTA: { label, to, icon?, glowColor? }.", required=True),
            PropSpec("secondaryCta", "Secondary CTA; may carry whenAuthenticated overrides."),
        ),
    ),
    SectionSpec(
        type="ecosystems",
        summary="Ecosystem discovery band (intro + platform/featured ecosystem carousels).",
        data_bound=True,
        props=(_INTRO,),
    ),
    SectionSpec(
        type="agents-content",
        summary="Agents + published content + rooms band (intro + carousels).",
        data_bound=True,
        props=(_INTRO,),
    ),
    SectionSpec(
        type="use-cases",
        summary="Static grid(s) of use-case tiles.",
        data_bound=False,
        props=(
            _INTRO,
            PropSpec("rows", "List of rows; each row is a list of tiles { title, description, icon?, color? }.", required=True),
        ),
    ),
    SectionSpec(
        type="statement",
        summary="Centered editorial statement (eyebrow + colored emphasis segments + lead).",
        data_bound=False,
        props=(
            PropSpec("eyebrow", "Uppercase eyebrow line."),
            PropSpec("segments", "List of { text, color? } emphasis clauses.", required=True),
            PropSpec("lead", "Optional closing paragraph."),
        ),
    ),
    SectionSpec(
        type="architecture",
        summary="Architecture band: intro + feature strip + optional code artifact + CTA.",
        data_bound=False,
        props=(
            _INTRO,
            PropSpec("features", "List of feature tiles { title, description, icon?, color? }.", required=True),
            PropSpec("footnote", "Optional footnote under the strip."),
            PropSpec("artifact", "Optional { heading, body, code, codeLabel?, cta? } code showcase."),
            PropSpec("cta", "Optional closing CTA."),
        ),
    ),
    SectionSpec(
        type="jobs-skills",
        summary="Jobs + skills band (intro + carousels).",
        data_bound=True,
        props=(_INTRO,),
    ),
    SectionSpec(
        type="alignment",
        summary="Alignment / governance editorial band.",
        data_bound=False,
        props=(
            PropSpec("eyebrow", "Uppercase eyebrow line."),
            PropSpec("headline", "Emphasis headline.", required=True),
            PropSpec("paragraphs", "List of paragraph strings.", required=True),
        ),
    ),
    SectionSpec(
        type="cta",
        summary="Final call-to-action band.",
        data_bound=False,
        props=(
            PropSpec("heading", "CTA heading.", required=True),
            PropSpec("body", "CTA supporting text.", required=True),
            PropSpec("cta", "CTA button { label, to, icon?, glowColor? }.", required=True),
        ),
    ),
    SectionSpec(
        type="rich",
        summary="Freeform markdown (+ component shortcodes) escape hatch when no first-class section fits.",
        data_bound=False,
        props=(PropSpec("markdown", "Markdown body; may embed component shortcodes.", required=True),),
        authoring_gate="rich-markdown-sanitizer",
    ),
)

SECTION_TYPES: frozenset[str] = frozenset(spec.type for spec in REGISTRY)
_BY_TYPE: Dict[str, SectionSpec] = {spec.type: spec for spec in REGISTRY}


@dataclass
class ValidationResult:
    ok: bool
    errors: List[str] = field(default_factory=list)


def validate_composition(
    composition: Any,
    *,
    authoring: bool = False,
) -> ValidationResult:
    """Validate a page composition's envelope and per-section shape.

    Shallow by design — checks the envelope (`version` + `sections` list), that
    each section has a known `type`, and that each section's required top-level
    props are present. Deep prop validation stays with the frontend registry,
    which fails soft on unknown types.

    When ``authoring=True`` (an agent/operator authoring path rather than a
    trusted seed), section types with an ``authoring_gate`` are rejected until
    that gate is met.
    """
    errors: List[str] = []

    if not isinstance(composition, dict):
        return ValidationResult(False, ["composition must be an object"])
    if composition.get("version") != 1:
        errors.append("composition.version must be 1")
    sections = composition.get("sections")
    if not isinstance(sections, list):
        return ValidationResult(False, errors + ["composition.sections must be a list"])

    for i, section in enumerate(sections):
        where = f"sections[{i}]"
        if not isinstance(section, dict):
            errors.append(f"{where} must be an object")
            continue
        stype = section.get("type")
        if stype not in SECTION_TYPES:
            errors.append(f"{where}.type '{stype}' is not a known section type")
            continue
        spec = _BY_TYPE[stype]
        if authoring and spec.authoring_gate:
            errors.append(
                f"{where}.type '{stype}' cannot be authored yet (gated on {spec.authoring_gate})"
            )
        props = section.get("props")
        if not isinstance(props, dict):
            errors.append(f"{where}.props must be an object")
            continue
        for prop in spec.props:
            if prop.required and props.get(prop.name) in (None, "", [], {}):
                errors.append(f"{where} ({stype}) missing required prop '{prop.name}'")

    return ValidationResult(len(errors) == 0, errors)


def catalog_summary(*, authoring: bool = False) -> str:
    """Human/agent-readable catalog of section types.

    Used as the description body of the page-authoring MCP tool. When
    ``authoring=True``, gated section types are annotated as unavailable.
    """
    lines: List[str] = [
        "Page sections — a page is { version: 1, sections: [ { type, props } ] }.",
        "Static sections carry all content in props; data-bound sections also pull live feeds.",
        "",
    ]
    for spec in REGISTRY:
        kind = "data-bound" if spec.data_bound else "static"
        gated = ""
        if spec.authoring_gate:
            gated = (
                " — NOT author-able yet (gated)"
                if authoring
                else f" — authoring-gated on {spec.authoring_gate}"
            )
        lines.append(f"[{spec.type}] ({kind}){gated}: {spec.summary}")
        for prop in spec.props:
            req = " (required)" if prop.required else ""
            lines.append(f"  - {prop.name}{req}: {prop.description}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
