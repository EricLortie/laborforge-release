"""Platform Signals — deterministic release "blast radius" impact scoring.

A single pure entry point, ``release_impact``, computes a 0-100 impact score for
a platform release from its typed custom fields. No I/O, no non-stdlib imports,
no network — the safest execution class (``deterministic: true``). This is what
turns a release-notes record's "how big a deal is this?" question from an
LLM guess into a *computed* field on the admin ecosystem's ``release`` content
type. See docs/plans/TENANT_PLUGIN_SYSTEM.md.

Wiring: the computed-field hook (CustomFieldService._compute_field_value) passes
the record's *sibling* custom-field values wrapped as
``{"components": {<field_name>: <value>, ...}}``. So the ``components`` argument
here is that sibling mapping; the release's own affected-components list lives at
key ``"components"`` inside it, alongside ``channel`` and ``breaking``.
"""


# Stability weight per release channel: the more stable the channel, the smaller
# the incremental blast radius contribution from channel risk.
_CHANNEL_STABILITY = {
    "stable": 1.0,
    "beta": 0.6,
    "canary": 0.3,
}


def _coerce_list(value):
    """Best-effort coercion of an affected-components value to a list.

    Accepts a real list, a single string (one component), or None/missing.
    Never raises.
    """
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [value] if value else []
    # Any other scalar: treat as a single affected component.
    return [value]


def _coerce_bool(value):
    """Best-effort truthiness for the ``breaking`` flag (bool/str/number)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "y", "on")
    try:
        return bool(float(value))
    except (TypeError, ValueError):
        return bool(value)


def release_impact(components=None, **_kw):
    """Compute a 0-100 blast-radius impact score for a release.

    Inputs are read defensively from the sibling mapping ``components``:
      - ``components`` (a LIST of affected component names) — more affected
        components means a wider blast radius.
      - ``breaking`` (bool) — a breaking release adds a fixed weight.
      - ``channel`` (str: stable|beta|canary) — less-stable channels carry more
        latent risk, so a lower stability weight adds to the score.

    Formula (deterministic):
        impact = min(100,
                     len(affected) * 15
                     + (40 if breaking else 0)
                     + (1 - stability_weight) * 30)

    Returns ``{"release_impact_score": <0-100 float>, "interpretation": ...}``.
    Never raises on missing/None keys.
    """
    data = components if isinstance(components, dict) else {}

    affected = _coerce_list(data.get("components"))
    breaking = _coerce_bool(data.get("breaking", False))

    channel = data.get("channel")
    channel_key = channel.strip().lower() if isinstance(channel, str) else ""
    stability_weight = _CHANNEL_STABILITY.get(channel_key, 1.0)

    raw = (
        len(affected) * 15
        + (40 if breaking else 0)
        + (1.0 - stability_weight) * 30
    )
    impact = round(min(100.0, float(raw)), 2)

    if impact >= 66:
        interpretation = "high"
    elif impact >= 33:
        interpretation = "moderate"
    else:
        interpretation = "low"

    return {
        "release_impact_score": impact,
        "interpretation": interpretation,
    }
