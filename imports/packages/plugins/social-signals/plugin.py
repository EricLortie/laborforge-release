"""Social Signals — deterministic engagement-potential formula plugin.

A single **pure function** for the ``social`` ecosystem (The Lofts). It takes the
subjective component scores a caller supplies (an agent drafting a signal post, a
form, or an upstream scoring step) and returns the deterministic weighted
aggregation. No I/O, no non-stdlib imports, no network — the safest execution
class (``deterministic: true``). This is what turns an engagement-potential
*estimate* from LLM-approximated into *computed*.

The formula weights the three levers of a scroll-stopping social post:
  - hook_strength (0.45) — does the opening line stop the scroll?
  - timeliness    (0.30) — is this riding a live moment / relevant now?
  - cta_clarity   (0.25) — is the ask/next-step unambiguous?

Runs sandboxed via PluginRuntime. See docs/plans/TENANT_PLUGIN_SYSTEM.md.
"""


def _coerce(value):
    """Best-effort float coercion; never raise on missing/None/garbage."""
    try:
        if value is None:
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _band(score):
    """High/moderate/low reading for a 0-10 engagement score."""
    if score >= 7.0:
        return "high"
    if score >= 4.0:
        return "moderate"
    return "low"


def engagement_potential(components=None, **_kwargs):
    """Engagement Potential — weighted blend of the three social-post levers.

    score = round(0.45*hook_strength + 0.30*timeliness + 0.25*cta_clarity, 2),
    each component on a 0-10 scale, read by field name from ``components``.
    """
    components = components or {}
    hook = _coerce(components.get("hook_strength"))
    timeliness = _coerce(components.get("timeliness"))
    cta = _coerce(components.get("cta_clarity"))

    score = round(0.45 * hook + 0.30 * timeliness + 0.25 * cta, 2)

    return {
        "engagement_potential_score": score,
        "components": {
            "hook_strength": hook,
            "timeliness": timeliness,
            "cta_clarity": cta,
        },
        "interpretation": _band(score),
    }
