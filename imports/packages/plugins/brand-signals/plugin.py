"""Brand Signals — deterministic brand-strength scoring plugin.

A single pure function turns three subjective 0-10 component scores an agent (or
a form) supplies — clarity, consistency, distinctiveness — into a deterministic
weighted brand-strength score. No I/O, no non-stdlib imports, no network — the
safest execution class (``deterministic: true``). This is what makes the brand
ecosystem's ``brand_strength_score`` custom field *computed* rather than
LLM-approximated: at read time CustomFieldService passes the entity's sibling
custom-field values in as ``components`` and reduces this function's output to a
scalar. See docs/architecture/DYNAMIC_CUSTOM_FIELDS.md.
"""


def _coerce(components, key):
    """Read a component score by field name, coerced to float, defaulting to 0.

    Never raises on a missing / None / non-numeric key — a computed field must
    never break a read.
    """
    if not isinstance(components, dict):
        return 0.0
    try:
        return float(components.get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def _band(score):
    """High / moderate / low reading by tertile of the 0-10 scale."""
    if score >= 6.6:
        return "high"
    if score >= 3.3:
        return "moderate"
    return "low"


def brand_strength(components=None, **_kw):
    """Weighted brand-strength score on a 0-10 scale.

    score = round(0.4*clarity + 0.35*consistency + 0.25*distinctiveness, 2)

    ``components`` is a mapping of sibling custom-field values keyed by field
    name (``clarity``, ``consistency``, ``distinctiveness``), each expected in
    [0, 10]. Weights sum to 1.0, so the output stays on the 0-10 scale.
    """
    clarity = _coerce(components, "clarity")
    consistency = _coerce(components, "consistency")
    distinctiveness = _coerce(components, "distinctiveness")

    score = round(0.4 * clarity + 0.35 * consistency + 0.25 * distinctiveness, 2)

    return {
        "brand_strength_score": score,
        "components": {
            "clarity": clarity,
            "consistency": consistency,
            "distinctiveness": distinctiveness,
        },
        "interpretation": _band(score),
    }
