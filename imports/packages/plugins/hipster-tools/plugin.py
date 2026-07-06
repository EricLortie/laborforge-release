"""Hipster Energy Tools — deterministic BDEF/ULM formula plugin.

Every entry point is a **pure function**: it takes the subjective component scores
the caller supplies (an agent, a form, or an upstream scoring step) and returns
the deterministic aggregation. No I/O, no non-stdlib imports, no network — the
safest execution class (``deterministic: true``). This is what turns the
hipster-energy formula *skills* from LLM-approximated into *computed*.

The full family:
  - BDEF: biif, biima, bima, bira  (belief-dynamics measures)
  - Standalone: cram, nera         (reality/coherence metrics)
  - ULM: ulm_living/growth/essence/dynamic     (universal life metrics)
  - E-ULM: eulm_adapt/anchor/ascend/ascent/brains/insight  (evolution metrics)

Most ULM/E-ULM/CRAM/NERA formulas are the mean of their named component scores;
the BDEF measures have their own closed forms. Runs sandboxed in Phase 2+.
See docs/plans/TENANT_PLUGIN_SYSTEM.md.
"""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _mean(components):
    """Mean of the numeric values in a components dict (order-independent)."""
    vals = [float(v) for v in components.values() if isinstance(v, (int, float))]
    return sum(vals) / len(vals) if vals else 0.0


def _band(score, hi):
    """Generic high/moderate/low reading, by tertile of [0, hi]."""
    if hi <= 0:
        return "n/a"
    ratio = score / hi
    if ratio >= 0.66:
        return "high"
    if ratio >= 0.33:
        return "moderate"
    return "low"


def _result(name, score, hi, extra=None):
    return {
        f"{name}_score": round(score, 4),
        "components": extra or {},
        "interpretation": _band(score, hi),
    }


def _avg_formula(name, components, hi):
    """The ULM / E-ULM / CRAM / NERA pattern: mean of the supplied scores."""
    return _result(name, _mean(components), hi, {"n": len(components)})


# ---------------------------------------------------------------------------
# BDEF — Belief Dynamics Evaluation Formulas
# ---------------------------------------------------------------------------

def biif(components):
    """BIIF — Belief Impact & Influence (averaged): Σ(Aᵢ×Iᵢ)/N."""
    items = components if isinstance(components, list) else [components]
    products = [
        float(it.get("alignment_of_actions", 0)) * float(it.get("influence", 0))
        for it in items
    ]
    score = sum(products) / (len(products) or 1)
    return {
        "biif_score": round(score, 4),
        "components": {"n": len(items)},
        "interpretation": _band(score, 100),
    }


def biima(components):
    """BIIMA — cumulative Belief Impact & Influence: Σ(Aᵢ×Iᵢ) (no averaging)."""
    items = components if isinstance(components, list) else [components]
    total = sum(
        float(it.get("alignment_of_actions", 0)) * float(it.get("influence", 0))
        for it in items
    )
    return {
        "biima_score": round(total, 4),
        "components": {"n": len(items)},
        "interpretation": _band(total, (100 * len(items)) or 1),
    }


def bima(components):
    """BIMA — Belief Intensity & Manifestation: Σ(Pᵢ×Eᵢ×Cᵢ×2Lᵢ)/N (double-weights L)."""
    items = components if isinstance(components, list) else [components]
    total = 0.0
    for it in items:
        p = float(it.get("perceived_possibility", 0))
        e = float(it.get("experienced_efficacy", 0))
        c = float(it.get("conviction", 0))
        l = float(it.get("likelihood", 0))
        total += p * e * c * (2 * l)
    score = total / (len(items) or 1)
    return {
        "bima_score": round(score, 4),
        "components": {"n": len(items)},
        "interpretation": _band(score, 2000),
    }


def bira(components):
    """BIRA — Belief Impact on Reality: (B/R)×(C+E+I)."""
    b = float(components.get("strength_of_belief", 0))
    r = float(components.get("reality_alignment", 0)) or 1.0
    c = float(components.get("cognitive_impact", 0))
    e = float(components.get("emotional_impact", 0))
    i = float(components.get("influence_on_others", 0))
    score = (b / r) * (c + e + i)
    return _result("bira", score, 150, {"B": b, "R": r})


# ---------------------------------------------------------------------------
# Standalone reality / coherence metrics
# ---------------------------------------------------------------------------

def cram(components):
    """CRAM — Comprehensive Reality Assessment: mean of E, C, T, P (each 0-20)."""
    return _avg_formula("cram", components, 20)


def nera(components):
    """NERA — Non-Empirical Reality Assessment: mean of NC, PC, TC, CC."""
    return _avg_formula("nera", components, 10)


# ---------------------------------------------------------------------------
# ULM — Universal Life Metrics (mean of named components)
# ---------------------------------------------------------------------------

def ulm_living(components):
    """ULM LIVING — mean of Learning/Intuition/Vitality/Imagination/Nurturing/Generosity."""
    return _avg_formula("living", components, 5)


def ulm_growth(components):
    """ULM GROWTH — mean of Genetic/Reproduction/Organization/Wisdom/Tolerance/Homeostasis."""
    return _avg_formula("growth", components, 5)


def ulm_essence(components):
    """ULM ESSENCE — mean of Existence/Sensation/Sentience/Energy/Nonlocality/Consciousness/Essence."""
    return _avg_formula("essence", components, 5)


def ulm_dynamic(components):
    """ULM DYNAMIC — mean of Diversity/Yield/Navigation/Adaptability/Memory/Influence/Communication."""
    return _avg_formula("dynamic", components, 5)


# ---------------------------------------------------------------------------
# E-ULM — Evolution metrics (mean of named components)
# ---------------------------------------------------------------------------

def eulm_adapt(components):
    """E-ULM ADAPT — mean of Awareness/Dynamism/Adaptability/Perseverance/Tenacity."""
    return _avg_formula("adapt", components, 5)


def eulm_anchor(components):
    """E-ULM ANCHOR — mean of Awareness/Navigability/Cohesion/Harmony/Optimism/Resilience."""
    return _avg_formula("anchor", components, 5)


def eulm_ascend(components):
    """E-ULM ASCEND — mean of Adaptability/Synergy/Creativity/Evolutionary/Navigation/Development."""
    return _avg_formula("ascend", components, 5)


def eulm_ascent(components):
    """E-ULM ASCENT — mean of Ambition/Self-awareness/Courage/Empowerment/Nurturing/Tenacity."""
    return _avg_formula("ascent", components, 5)


def eulm_brains(components):
    """E-ULM BRAINS — mean of Breadth/Reasoning/Adaptability/Insight/Nurture/Synthesis."""
    return _avg_formula("brains", components, 5)


def eulm_insight(components):
    """E-ULM INSIGHT — mean of Intuition/Narrative/Sensitivity/Intellect/Grit/Humility."""
    return _avg_formula("insight", components, 5)
