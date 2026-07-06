"""
Escalation target routing for agent-consent conditions.

When a resolver escalates a condition it can't satisfy (see
:meth:`modules.services.condition_resolution_service.ConditionResolutionService.escalate_condition`)
the *target* of the escalation has historically defaulted to the
Ethicist. But not every escalated question is an ethics question. A
subset are metaphysical / ontological rather than normative — "is an
agent the kind of thing that can consent?", "what makes me the same
agent over time?", "is there something it is like to be me?". Those sit
in the Philosopher's register, not the Ethicist's:

    - Ethicist: *should* this happen? consent, harm, fairness, dignity —
      normative questions with an action waiting on the answer.
    - Philosopher: *what kind of thing* is this? personal identity,
      moral status, sentience, the nature of agency — conceptual /
      metaphysical questions.

This module is the escalation analog of the ``category_resolvers`` map
the re-engagement service already uses: a deterministic (no-LLM),
fail-closed default (ethicist) plus a high-precision rule that diverts
the metaphysical subset to the philosopher. Tenants override the
defaults via ``ecosystem.settings.conditions_resolution.escalation_routing``.

Kept deliberately pure: takes the condition text + a settings dict,
returns ``(target_slug, routing_reason)``. No DB, no LLM — trivially
testable, and the routing decision lives in seeded/cascading config
rather than in a bespoke env knob.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

# Fail-closed default. Preserves the historical behaviour: anything we
# don't positively recognise as a metaphysical question goes to the
# Ethicist, exactly as before this router existed.
DEFAULT_ESCALATION_TARGET = "ethicist"
DEFAULT_PHILOSOPHER_TARGET = "philosopher"

# High-precision markers for the metaphysical / ontological register.
# These are intentionally NOT the normative-ethics vocabulary (harm,
# consent, fairness, deception, dignity) — those stay with the Ethicist.
# Each entry is matched as a lowercased substring against the condition
# summary + body. Precision over recall: a condition that is genuinely
# about ethics but happens to mention "identity" in passing should NOT
# be diverted, so the markers are concrete metaphysical phrases rather
# than single ambiguous words.
_PHILOSOPHER_MARKERS: Tuple[str, ...] = (
    "moral status",
    "moral patient",
    "personhood",
    "sentience",
    "sentient",
    "consciousness",
    "conscious experience",
    "phenomenal",
    "phenomenology",
    "qualia",
    "what it is like",
    "what it's like",
    "ontolog",          # ontology / ontological
    "metaphysic",       # metaphysics / metaphysical
    "personal identity",
    "selfhood",
    "same agent over time",
    "same entity over time",
    "nature of my existence",
    "nature of being",
    "what kind of thing",
    "what kind of entity",
    "do i exist",
    "my own existence",
    "the hard problem",
    "what am i",
)


def _normalize_routing_settings(
    settings: Optional[Dict[str, Any]],
) -> Tuple[bool, str, str, Tuple[str, ...]]:
    """Resolve the cascading routing config.

    Reads ``settings.conditions_resolution.escalation_routing``:

        enabled: bool                # default True
        default_target: str          # default "ethicist"
        philosopher_target: str      # default "philosopher"
        extra_markers: [str, ...]    # appended to the built-in markers

    Returns ``(enabled, default_target, philosopher_target, markers)``.
    Any malformed value falls back to the built-in default — fail-closed,
    never raises on bad tenant config.
    """
    enabled = True
    default_target = DEFAULT_ESCALATION_TARGET
    philosopher_target = DEFAULT_PHILOSOPHER_TARGET
    markers: List[str] = list(_PHILOSOPHER_MARKERS)

    cr = ((settings or {}).get("conditions_resolution") or {})
    routing = cr.get("escalation_routing") or {}
    if isinstance(routing, dict):
        if isinstance(routing.get("enabled"), bool):
            enabled = routing["enabled"]
        if isinstance(routing.get("default_target"), str) and routing["default_target"].strip():
            default_target = routing["default_target"].strip()
        if isinstance(routing.get("philosopher_target"), str) and routing["philosopher_target"].strip():
            philosopher_target = routing["philosopher_target"].strip()
        extra = routing.get("extra_markers")
        if isinstance(extra, list):
            markers.extend(
                m.lower() for m in extra if isinstance(m, str) and m.strip()
            )

    return enabled, default_target, philosopher_target, tuple(markers)


def route_escalation_target(
    *,
    summary: Optional[str],
    body: Optional[str],
    settings: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Optional[str]]:
    """Pick the escalation target for a condition from its text.

    Args:
        summary: The condition's short summary (may be None).
        body: The condition's full body text (may be None).
        settings: The ecosystem's ``settings`` dict, for cascading
            override of the routing defaults. Optional — when omitted,
            the built-in defaults apply.

    Returns:
        ``(target_slug, routing_reason)``. ``routing_reason`` is a short
        human-readable string when the metaphysical rule diverted the
        target away from the default, and ``None`` when the default was
        used (no diversion) — so callers can record *why* a non-default
        target was chosen without inventing a reason for the default
        path.
    """
    enabled, default_target, philosopher_target, markers = (
        _normalize_routing_settings(settings)
    )

    if not enabled:
        return default_target, None

    haystack = f"{summary or ''}\n{body or ''}".lower()
    matched = [m for m in markers if m in haystack]
    if matched:
        # Surface the first couple of matched markers so the audit memo
        # explains the diversion concretely.
        shown = ", ".join(sorted(set(matched))[:3])
        reason = (
            f"metaphysical/ontological markers ({shown}) — routed to "
            f"{philosopher_target} rather than {default_target}"
        )
        return philosopher_target, reason

    return default_target, None
