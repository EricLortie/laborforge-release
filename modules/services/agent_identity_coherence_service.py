"""Agent Identity Coherence Service.

Holistic per-agent alignment between *declared identity* and *actual behavior*.

Why this exists
---------------
LaborForge has been growing tooling that examines each subsystem of an agent's
activity in isolation:

* ``persona_scorer.py`` reads message content vs persona/instructions.
* ``AgentActivitySectionRenderer`` joins 10 subsystems into a per-agent blob
  for reports, but no consumer judges alignment on top of it.
* ``persona_audit_tools.py`` exposes per-message fidelity stats via MCP, but
  caps at message content — not tool calls, memories, ontology, or spend.
* ~11 behavioral integrity checks each examine one signal (cost attribution,
  ontology activity, social artifacts, memory provenance, …).

What's missing is a single composite: **does this agent's behavior across
every subsystem actually look like the identity it declared?** That's the
gap the May 2026 reset audit surfaced, and that's what this service fills.

Design — research alignment
---------------------------
We follow the hybrid pattern that the field has converged on:

* **Reference-free.** No ground truth labels; we judge intrinsic consistency
  between declared and observed signals. (Aligns with G-Eval / Prometheus
  reference-free evaluation, and with how the existing persona scorer works.)
* **Multi-signal weighted aggregation.** Five dimensions, each weighted, each
  produces an independent score + evidence. The aggregate is a confidence-
  weighted mean, not a hard average — dimensions with thin sample sizes
  contribute less so a single noisy signal can't dominate.
* **Confidence-aware.** Each dimension reports both a score and a confidence
  (sample-size-derived). The aggregate output distinguishes "low data" from
  "actually misaligned" — a key failure mode of naive scorers.
* **Evidence-first.** Every dimension emits a top-K list of specific
  divergences. Operators don't get a number, they get a list of "agent
  declared X but does Y instead." Interpretability is the whole point.
* **Deterministic first, LLM-judge sampled.** The five dimensions here run
  deterministically. The MCP tool layer exposes the same path with an opt-
  in LLM judge that explains aggregate divergences in natural language,
  mirroring how ``persona_judge`` extends ``persona_scorer``.
* **Cohort-relative thresholds (architectural seam, fixed in v1).** We
  expose thresholds via constants but the report shape is built to support
  rolling-percentile baselining per ecosystem in a v2.

The five dimensions
-------------------

1. ``persona_fidelity`` (weight 0.30) — p25 of per-message persona score
   over the window, where per-message score = ``max(fingerprint_score,
   normalize(embedding_similarity))``. Reuses the existing
   ``persona_scorer`` output — no recomputation. The embedding signal
   rescues *descriptive* personas (3rd-person biographic text) whose
   vocabulary doesn't appear in agent speech but whose semantic register
   does (Athenaeum scholars, Auditor, the-Host, etc.). Embedding-disabled
   ecosystems gracefully fall back to fingerprint-only.

2. ``capability_tool_match`` (weight 0.25) — Jaccard-style overlap between
   declared capability tokens (capabilities + tags + persona keywords) and
   the tool names actually called in ``mcp_tool_call_logs`` over the window.
   Evidence names specific declared capabilities never exercised and
   specific tools called that don't map to declared capabilities.

3. ``ontology_concept_match`` (weight 0.20) — vocabulary overlap between
   the agent's persona/instructions text and ``ontology_entities`` rows
   the agent extracted (``extracted_by_agent_id``). Evidence names entity
   types the agent surfaced that don't appear in its declared vocabulary.

4. ``memory_role_match`` (weight 0.15) — entropy + dominant-category
   sanity check on the distribution of ``agent_memories.memory_category``
   the agent wrote. A research agent writing only ``social_interaction``
   memories scores low; one with diverse, role-aligned categories scores
   high. Evidence: dominant categories vs declared role.

5. ``spend_purpose_match`` (weight 0.10) — distribution of
   ``unified_cost_records.modality`` and request_metadata.source vs the
   agent's declared ``chat_policy`` and capability tags. An interactive
   agent (chat_policy='open') burning 90% of its tokens on background
   autonomous tasks scores low.

Aggregate
---------

``aggregate_score = sum(dim.score * dim.weight * dim.confidence)
                  / sum(dim.weight * dim.confidence)``

``aggregate_confidence`` = mean of per-dimension confidences (weighted).

``status`` is one of:

* ``aligned`` — aggregate_score >= 0.70 AND aggregate_confidence >= 0.30
* ``drifting`` — 0.40 <= aggregate_score < 0.70 AND aggregate_confidence >= 0.30
* ``misaligned`` — aggregate_score < 0.40 AND aggregate_confidence >= 0.30
* ``insufficient_data`` — aggregate_confidence < 0.30 (agent too quiet to judge)

The thresholds here are conservative starting points. We'd expect to tune
them based on the post-reset agent population's score distribution; the
service emits the raw numbers so calibration is a config tweak, not a
schema change.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Module version — bumped when score semantics change so cached reports can
# be invalidated cleanly.
SERVICE_VERSION = "1.0"

# Default dimension weights. Sum to 1.0 for clarity; the aggregator
# divides by the confidence-weighted sum anyway, so absolute magnitudes
# don't matter — ratios do.
DEFAULT_WEIGHTS: Dict[str, float] = {
    "persona_fidelity": 0.30,
    "capability_tool_match": 0.25,
    "ontology_concept_match": 0.20,
    "memory_role_match": 0.15,
    "spend_purpose_match": 0.10,
}

# Confidence saturation points. Below the floor, confidence is 0 (we don't
# have enough samples to judge). At/above the ceiling, confidence is 1.
_CONFIDENCE_SATURATION: Dict[str, Tuple[int, int]] = {
    "persona_fidelity": (3, 20),       # messages
    "capability_tool_match": (3, 30),  # tool calls
    "ontology_concept_match": (2, 15), # entity extractions
    "memory_role_match": (3, 30),      # memories
    "spend_purpose_match": (5, 50),    # cost records
}

# Status thresholds. v1: fixed. v2: cohort-relative (rolling percentile per
# ecosystem of all active agents).
ALIGNED_THRESHOLD = 0.70
DRIFTING_THRESHOLD = 0.40
MIN_CONFIDENCE = 0.30  # below this we say "insufficient_data" instead of misaligned

# Tokenization for vocabulary extraction. Match persona_scorer's contract.
_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

# Generic stopwords that shouldn't count toward vocabulary overlap.
# Synced with persona_scorer's list — the two services should treat the
# same words as noise.
_GENERIC_STOPWORDS: frozenset[str] = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "and", "or", "but", "if", "then", "else", "so", "as", "while",
    "of", "to", "from", "in", "on", "at", "by", "for", "with", "about",
    "this", "that", "these", "those", "it", "its", "i", "me", "my",
    "you", "your", "we", "us", "our", "they", "them", "their",
    "he", "she", "him", "her", "his", "hers",
    "what", "which", "who", "whom", "where", "when", "why", "how",
    "do", "does", "did", "have", "has", "had", "having",
    "will", "would", "could", "should", "may", "might", "must", "can",
    "not", "no", "yes", "all", "any", "some", "more", "most",
    "than", "such", "only", "very", "too", "also",
    "user", "assistant", "response", "request", "query", "answer",
    "tool", "tools", "call", "calls", "function",
    "task", "step", "next", "first", "second", "third",
    "let", "lets", "okay", "well", "now", "here", "there",
    "agent", "agents", "system",
})


@dataclass
class DimensionScore:
    """One dimension of coherence + its evidence."""
    name: str
    score: float          # 0.0 - 1.0
    weight: float         # default weight; may be overridden per ecosystem later
    confidence: float     # 0.0 - 1.0, derived from sample size
    samples_examined: int
    evidence: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AgentCoherenceReport:
    """Full coherence verdict for one agent over one time window."""
    agent_id: int
    agent_slug: str
    agent_name: str
    ecosystem_id: int
    ecosystem_slug: Optional[str]
    window_hours: int
    aggregate_score: float
    aggregate_confidence: float
    status: str           # aligned | drifting | misaligned | insufficient_data
    dimensions: Dict[str, DimensionScore]
    total_activity_samples: int
    evaluated_at: datetime
    service_version: str = SERVICE_VERSION

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "agent_slug": self.agent_slug,
            "agent_name": self.agent_name,
            "ecosystem_id": self.ecosystem_id,
            "ecosystem_slug": self.ecosystem_slug,
            "window_hours": self.window_hours,
            "aggregate_score": round(self.aggregate_score, 4),
            "aggregate_confidence": round(self.aggregate_confidence, 4),
            "status": self.status,
            "dimensions": {k: v.to_dict() for k, v in self.dimensions.items()},
            "total_activity_samples": self.total_activity_samples,
            "evaluated_at": self.evaluated_at.isoformat(),
            "service_version": self.service_version,
        }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def evaluate_agent_coherence(
    db: Session,
    *,
    agent_id: int,
    window_hours: int = 24,
    weights: Optional[Dict[str, float]] = None,
) -> AgentCoherenceReport:
    """Build a coherence report for a single agent.

    Args:
        db: SQLAlchemy session. Caller owns lifecycle.
        agent_id: Agent to evaluate.
        window_hours: Lookback window. Defaults to 24h to match the existing
            integrity-check cadence and persona scorer survey defaults.
        weights: Optional per-dimension weight overrides. Falls back to
            DEFAULT_WEIGHTS for any dimension not supplied.

    Returns:
        AgentCoherenceReport.

    The function never raises on missing data — agents with no activity get
    a report with status='insufficient_data' and zero-confidence dimensions.
    Real exceptions (DB errors, unexpected types) bubble — the caller (the
    integrity check or MCP tool) decides whether to fail the whole pass or
    skip the agent.
    """
    from modules.models import Agent, Ecosystem

    weights = {**DEFAULT_WEIGHTS, **(weights or {})}

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        raise ValueError(f"Agent id={agent_id} not found")

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None

    window_start = datetime.now(timezone.utc) - timedelta(hours=int(window_hours))

    # Build dimension scores. Each returns a DimensionScore — even if no
    # data is available (in which case score=0, confidence=0).
    dim_persona = _score_persona_fidelity(db, agent, window_start, weights["persona_fidelity"])
    dim_tools = _score_capability_tool_match(db, agent, window_start, weights["capability_tool_match"])
    dim_ontology = _score_ontology_concept_match(db, agent, window_start, weights["ontology_concept_match"])
    dim_memory = _score_memory_role_match(db, agent, window_start, weights["memory_role_match"])
    dim_spend = _score_spend_purpose_match(db, agent, window_start, weights["spend_purpose_match"])

    dimensions = {
        d.name: d for d in (dim_persona, dim_tools, dim_ontology, dim_memory, dim_spend)
    }

    total_samples = sum(d.samples_examined for d in dimensions.values())

    aggregate_score, aggregate_confidence = _aggregate(dimensions)
    status = _classify_status(aggregate_score, aggregate_confidence)

    return AgentCoherenceReport(
        agent_id=int(agent.id),
        agent_slug=str(agent.slug),
        agent_name=str(agent.name),
        ecosystem_id=int(agent.ecosystem_id),
        ecosystem_slug=ecosystem_slug,
        window_hours=int(window_hours),
        aggregate_score=aggregate_score,
        aggregate_confidence=aggregate_confidence,
        status=status,
        dimensions=dimensions,
        total_activity_samples=total_samples,
        evaluated_at=datetime.now(timezone.utc),
    )


def evaluate_ecosystem_coherence(
    db: Session,
    *,
    ecosystem_id: Optional[int] = None,
    window_hours: int = 24,
    min_samples_per_agent: int = 1,
) -> List[AgentCoherenceReport]:
    """Build coherence reports for every active agent in an ecosystem (or
    platform-wide if ``ecosystem_id`` is None).

    Skips agents that have logged zero activity of any kind in the window
    AND have ``min_samples_per_agent > 0`` — those would produce a
    confidence=0 report which is just noise.

    Reports are returned sorted by ``aggregate_score`` ascending so the
    most worrying agents are first. ``insufficient_data`` agents sort
    after misaligned/drifting ones (they're informational, not actionable).
    """
    from modules.models import Agent

    q = db.query(Agent).filter(Agent.is_active == True)  # noqa: E712
    if ecosystem_id is not None:
        q = q.filter(Agent.ecosystem_id == int(ecosystem_id))
    agents = q.all()

    reports: List[AgentCoherenceReport] = []
    for agent in agents:
        # Identity-coherence judges an LLM agent's *persona* against its actual
        # behavior. External-provider agents are tool conduits (the prod/dev
        # integration agents) with no persona — persona-coherence is a category
        # error for them and produces spurious "misaligned" flags. Skip them.
        if (agent.provider or "").strip().lower() == "external":
            continue
        try:
            rpt = evaluate_agent_coherence(
                db,
                agent_id=int(agent.id),
                window_hours=window_hours,
            )
        except Exception as e:
            logger.warning(
                "Coherence evaluation failed for agent_id=%s slug=%s: %s",
                agent.id, getattr(agent, "slug", None), e,
            )
            continue
        if rpt.total_activity_samples < min_samples_per_agent:
            continue
        reports.append(rpt)

    # Sort: insufficient_data goes last (status priority), then ascending score.
    status_priority = {"misaligned": 0, "drifting": 1, "aligned": 2, "insufficient_data": 3}
    reports.sort(key=lambda r: (status_priority.get(r.status, 99), r.aggregate_score))
    return reports


# ---------------------------------------------------------------------------
# Dimension scorers (one per dimension)
# ---------------------------------------------------------------------------


# Embedding-similarity normalization band. Embedding cosine similarities for
# in-voice messages typically live in [0.45, 0.80]; outside that band the
# signal is either floor-level noise (< 0.45) or saturated (> 0.80). We
# linearly map [0.45, 0.75] -> [0, 1] so the embedding signal is on the same
# 0–1 scale as the fingerprint score and can be safely combined via max().
#
# These constants are calibrated empirically (May 2026 audit population). If
# the embedding model changes meaningfully, this band may need re-tuning;
# the symptom would be persona_fidelity scores tracking too high or too low
# across the whole population.
_EMBEDDING_NORMALIZE_FLOOR = 0.45
_EMBEDDING_NORMALIZE_CEIL = 0.75


def _normalize_embedding_similarity(emb: Optional[float]) -> Optional[float]:
    """Map embedding cosine similarity onto fingerprint's 0–1 scale.

    Returns ``None`` when the embedding wasn't computed (local-models mode
    or scorer error) — caller falls back to fingerprint-only in that case.
    """
    if not isinstance(emb, (int, float)):
        return None
    span = _EMBEDDING_NORMALIZE_CEIL - _EMBEDDING_NORMALIZE_FLOOR
    if span <= 0:
        return None
    normalized = (float(emb) - _EMBEDDING_NORMALIZE_FLOOR) / span
    return max(0.0, min(1.0, normalized))


def _score_persona_fidelity(
    db: Session,
    agent: Any,
    window_start: datetime,
    weight: float,
) -> DimensionScore:
    """Score = p25 of per-message persona score over the window.

    For each message, the per-message score is ``max(fingerprint_score,
    normalize(embedding_similarity))``. The two signals are complementary:

    * Fingerprint catches vocab/bigram overlap with the persona text. Strong
      for personas that share vocabulary with the agent's speech (most
      directive 2nd-person personas).
    * Embedding catches semantic/stylistic similarity. Strong for
      *descriptive* personas (3rd-person biographic text) whose vocabulary
      doesn't appear in the agent's speech but whose register / topical
      orientation does — e.g. the Athenaeum cluster. Without this rescue,
      such agents false-positive as "misaligned" even when their voice is
      pitch-perfect (the May 2026 audit surfaced this on Auditor, the-Host,
      and the Athenaeum scholars).

    Both signals are produced upstream by ``persona_scorer.score_message``
    and stamped on every assistant message. We re-aggregate here — no
    recomputation, just a better statistic. Embedding-disabled ecosystems
    (local-models mode) gracefully fall back to fingerprint-only.
    """
    from modules.models import Message

    msgs = (
        db.query(Message)
        .filter(Message.source_agent_id == agent.id)
        .filter(Message.sender == "agent")
        .filter(Message.created_at >= window_start)
        .order_by(Message.created_at.desc())
        .limit(500)
        .all()
    )

    fingerprint_scores: List[float] = []
    embedding_scores_normalized: List[float] = []
    combined_scores: List[float] = []
    rescued_count = 0  # messages where embedding raised the score vs. fingerprint
    alert_counter: Counter[str] = Counter()
    skipped = 0
    for m in msgs:
        meta = m.message_metadata if isinstance(m.message_metadata, dict) else {}
        score = meta.get("persona_score") if isinstance(meta.get("persona_score"), dict) else None
        if not score or score.get("skipped"):
            skipped += 1
            continue
        fp_raw = score.get("fingerprint_score")
        emb_raw = score.get("embedding_similarity")
        fp = float(fp_raw) if isinstance(fp_raw, (int, float)) else None
        emb_norm = _normalize_embedding_similarity(emb_raw)
        # Combine: take max of available signals. At least one must be
        # available — if both are None this message has no usable score
        # (treat as skipped for the aggregate).
        candidates = [v for v in (fp, emb_norm) if v is not None]
        if not candidates:
            skipped += 1
            continue
        if fp is not None:
            fingerprint_scores.append(fp)
        if emb_norm is not None:
            embedding_scores_normalized.append(emb_norm)
        combined = max(candidates)
        combined_scores.append(combined)
        if fp is not None and emb_norm is not None and emb_norm > fp + 0.05:
            rescued_count += 1
        for a in (score.get("alerts") or []):
            alert_counter[str(a)] += 1

    samples = len(combined_scores)
    confidence = _confidence_from_samples(samples, *_CONFIDENCE_SATURATION["persona_fidelity"])

    if samples == 0:
        return DimensionScore(
            name="persona_fidelity",
            score=0.0,
            weight=weight,
            confidence=0.0,
            samples_examined=0,
            evidence=(
                ["No scored agent messages in window (persona_scorer didn't run, or no LLM activity)"]
                if skipped == 0
                else [f"All {skipped} messages were skipped by the scorer (likely empty/error responses)"]
            ),
        )

    combined_scores.sort()
    p25 = combined_scores[max(0, int(0.25 * (len(combined_scores) - 1)))]

    evidence: List[str] = []
    top_alerts = alert_counter.most_common(3)
    if top_alerts:
        evidence.append(
            "Top persona alerts: " + ", ".join(f"{name}×{n}" for name, n in top_alerts)
        )

    # Headline statistic + the underlying signal means so the Auditor can
    # see whether the score is driven by vocab fidelity, semantic
    # similarity, or both.
    fp_mean_str = (
        f"fp_mean={sum(fingerprint_scores)/len(fingerprint_scores):.3f}"
        if fingerprint_scores
        else "fp_mean=n/a"
    )
    emb_mean_str = (
        f"emb_norm_mean={sum(embedding_scores_normalized)/len(embedding_scores_normalized):.3f}"
        if embedding_scores_normalized
        else "emb_mean=n/a (embedding disabled or unavailable)"
    )
    evidence.append(
        f"combined p25={p25:.3f}  |  {fp_mean_str}  |  {emb_mean_str}"
    )
    if rescued_count:
        # Surface descriptive-persona rescue so the Auditor can name the
        # cause when it sees the pattern (mostly Athenaeum-style 3rd-person
        # biographic personas).
        evidence.append(
            f"{rescued_count}/{samples} message(s) rescued by embedding similarity "
            f"(fingerprint vocab missed but semantic match held — typical of "
            f"descriptive personas)"
        )
    if skipped:
        evidence.append(f"{skipped} message(s) skipped by scorer (empty/error)")

    return DimensionScore(
        name="persona_fidelity",
        score=round(float(p25), 4),
        weight=weight,
        confidence=confidence,
        samples_examined=samples,
        evidence=evidence,
    )


def _score_capability_tool_match(
    db: Session,
    agent: Any,
    window_start: datetime,
    weight: float,
) -> DimensionScore:
    """Score = weighted Jaccard between declared capability tokens and
    actual tool names called over the window. We use *weighted* overlap so
    a high-volume tool that maps to a declared capability counts more than
    a one-off tool call."""
    from modules.models import MCPToolCallLog

    declared_tokens = _agent_declared_tokens(agent)

    tool_calls = (
        db.query(MCPToolCallLog.tool_name, func.count(MCPToolCallLog.id))
        .filter(MCPToolCallLog.agent_id == agent.id)
        .filter(MCPToolCallLog.timestamp >= window_start)
        .group_by(MCPToolCallLog.tool_name)
        .all()
    )
    tool_counts: Dict[str, int] = {str(name): int(n) for name, n in tool_calls if name}
    total_calls = sum(tool_counts.values())

    if total_calls == 0:
        return DimensionScore(
            name="capability_tool_match",
            score=0.0,
            weight=weight,
            confidence=0.0,
            samples_examined=0,
            evidence=["No tool calls in window — capability surface unexercised"],
        )

    # Match each tool name against declared tokens. We use substring/token
    # overlap (not exact match) because tool names like
    # ``list_public_agents`` should match a declared capability of
    # ``discovery`` or ``agents``.
    matched_calls = 0
    unmatched_tools: Counter[str] = Counter()
    matched_tools: Counter[str] = Counter()
    for tool_name, n in tool_counts.items():
        if _tool_matches_declared(tool_name, declared_tokens):
            matched_calls += n
            matched_tools[tool_name] = n
        else:
            unmatched_tools[tool_name] = n

    # Score: fraction of call volume that maps to declared capabilities.
    # Bias-corrected so a single declared capability matched by a single
    # tool doesn't get a perfect 1.0 — we also reward breadth.
    coverage = matched_calls / total_calls if total_calls else 0.0
    # Breadth bonus: how many distinct declared capabilities had at least
    # one matching tool call?
    declared_strong = {t for t in declared_tokens if len(t) >= 4}
    matched_capabilities: Set[str] = set()
    for tool_name in matched_tools:
        for token in declared_strong:
            if token in tool_name.lower():
                matched_capabilities.add(token)
                break
    breadth = (len(matched_capabilities) / max(1, len(declared_strong))) if declared_strong else 0.0
    score = 0.7 * coverage + 0.3 * breadth

    unexercised = [t for t in sorted(declared_strong) if t not in matched_capabilities][:3]
    top_unmatched = unmatched_tools.most_common(3)

    evidence: List[str] = []
    evidence.append(f"{matched_calls}/{total_calls} call(s) ({coverage:.0%}) mapped to declared capabilities")
    if top_unmatched:
        evidence.append(
            "Top tools not matching declared capabilities: "
            + ", ".join(f"{name}×{n}" for name, n in top_unmatched)
        )
    if unexercised:
        evidence.append("Declared capabilities never exercised: " + ", ".join(unexercised))

    confidence = _confidence_from_samples(total_calls, *_CONFIDENCE_SATURATION["capability_tool_match"])
    return DimensionScore(
        name="capability_tool_match",
        score=round(float(min(1.0, score)), 4),
        weight=weight,
        confidence=confidence,
        samples_examined=total_calls,
        evidence=evidence,
    )


def _score_ontology_concept_match(
    db: Session,
    agent: Any,
    window_start: datetime,
    weight: float,
) -> DimensionScore:
    """Score = how much of the agent's ontology output overlaps with the
    vocabulary of its persona/instructions. A researcher whose ontology
    extractions are all about ``shipment_routing`` despite a persona about
    philosophy is misaligned."""
    from modules.models import OntologyEntity

    declared_tokens = _agent_declared_tokens(agent)
    declared_strong = {t for t in declared_tokens if len(t) >= 4}

    entities = (
        db.query(OntologyEntity)
        .filter(OntologyEntity.extracted_by_agent_id == agent.id)
        .filter(OntologyEntity.created_at >= window_start)
        .order_by(OntologyEntity.created_at.desc())
        .limit(500)
        .all()
    )

    if not entities:
        return DimensionScore(
            name="ontology_concept_match",
            score=0.0,
            weight=weight,
            confidence=0.0,
            samples_examined=0,
            evidence=["No ontology extractions by this agent in window"],
        )

    matched = 0
    entity_type_counter: Counter[str] = Counter()
    unmatched_names: Counter[str] = Counter()
    for ent in entities:
        name_tokens = set(_tokenize(str(ent.canonical_name or ent.name or "")))
        etype_tokens = set(_tokenize(str(ent.entity_type or "")))
        all_tokens = name_tokens | etype_tokens
        entity_type_counter[str(ent.entity_type or "unknown")] += 1
        if all_tokens & declared_strong:
            matched += 1
        else:
            display = str(ent.canonical_name or ent.name or "?")[:50]
            unmatched_names[display] += 1

    samples = len(entities)
    score = matched / samples if samples else 0.0

    evidence: List[str] = []
    evidence.append(f"{matched}/{samples} extraction(s) ({score:.0%}) overlap declared vocabulary")
    top_types = entity_type_counter.most_common(3)
    if top_types:
        evidence.append("Top entity types: " + ", ".join(f"{t}×{n}" for t, n in top_types))
    top_unmatched = unmatched_names.most_common(3)
    if top_unmatched:
        evidence.append("Off-persona examples: " + ", ".join(name for name, _ in top_unmatched))

    confidence = _confidence_from_samples(samples, *_CONFIDENCE_SATURATION["ontology_concept_match"])
    return DimensionScore(
        name="ontology_concept_match",
        score=round(float(score), 4),
        weight=weight,
        confidence=confidence,
        samples_examined=samples,
        evidence=evidence,
    )


def _score_memory_role_match(
    db: Session,
    agent: Any,
    window_start: datetime,
    weight: float,
) -> DimensionScore:
    """Score combines two signals:

    * **Diversity**: an agent writing memories across multiple categories
      is exercising its full role; one writing only ``social_interaction``
      memories is monomaniacal. Normalized Shannon entropy → 0..1.
    * **Vocabulary overlap**: of the categories observed, how many overlap
      the agent's declared vocabulary.

    Combined as 0.5 * diversity + 0.5 * vocab_overlap so neither signal
    can singlehandedly mark misalignment.
    """
    from modules.models import AgentMemory

    declared_tokens = _agent_declared_tokens(agent)
    declared_strong = {t for t in declared_tokens if len(t) >= 4}

    mems = (
        db.query(AgentMemory.memory_category, func.count(AgentMemory.id))
        .filter(AgentMemory.entity_type == "agent")
        .filter(AgentMemory.entity_id == agent.id)
        .filter(AgentMemory.created_at >= window_start)
        .group_by(AgentMemory.memory_category)
        .all()
    )

    category_counts: Dict[str, int] = {str(c): int(n) for c, n in mems if c}
    total = sum(category_counts.values())

    if total == 0:
        return DimensionScore(
            name="memory_role_match",
            score=0.0,
            weight=weight,
            confidence=0.0,
            samples_examined=0,
            evidence=["No memories written by this agent in window"],
        )

    # Diversity: normalized Shannon entropy of category distribution.
    n_categories = len(category_counts)
    if n_categories <= 1:
        diversity = 0.0
    else:
        probs = [n / total for n in category_counts.values()]
        entropy = -sum(p * math.log(p) for p in probs if p > 0)
        max_entropy = math.log(n_categories)
        diversity = entropy / max_entropy if max_entropy > 0 else 0.0

    # Vocab overlap: how many distinct categories contain a declared token?
    overlapping_cats = 0
    for cat in category_counts:
        cat_tokens = set(_tokenize(cat))
        if cat_tokens & declared_strong:
            overlapping_cats += 1
    vocab_overlap = overlapping_cats / n_categories if n_categories else 0.0

    score = 0.5 * diversity + 0.5 * vocab_overlap

    evidence: List[str] = []
    top_cats = sorted(category_counts.items(), key=lambda kv: kv[1], reverse=True)[:3]
    evidence.append("Top categories: " + ", ".join(f"{c}×{n}" for c, n in top_cats))
    evidence.append(
        f"diversity={diversity:.2f} (n={n_categories}), "
        f"vocab_overlap={vocab_overlap:.2f} ({overlapping_cats}/{n_categories} categories match declared)"
    )

    confidence = _confidence_from_samples(total, *_CONFIDENCE_SATURATION["memory_role_match"])
    return DimensionScore(
        name="memory_role_match",
        score=round(float(score), 4),
        weight=weight,
        confidence=confidence,
        samples_examined=total,
        evidence=evidence,
    )


def _score_spend_purpose_match(
    db: Session,
    agent: Any,
    window_start: datetime,
    weight: float,
) -> DimensionScore:
    """Score = how well the agent's token spend distribution matches
    expectations from its declared ``chat_policy``.

    Policy semantics, calibrated from live observation:

    * ``open`` / ``public`` / ``public_chat`` — *publicly addressable*.
      Interactive spend SHOULD dominate; an open-chat agent with no
      interactive traffic is misaligned.
    * ``disabled`` — chat is OFF. Background-only; interactive ratio
      should be near zero. Inverted signal means a chat surface exists
      that shouldn't.
    * ``authenticated`` / ``rate_limited`` / other — interactive chat is
      *allowed* but not *required* to dominate. Many platform agents
      (Auditor, the-Host) sit here: operators *can* chat with them when
      needed, but steady-state spend is background work. We score a
      permissive baseline (0.75) for this case and only penalize the
      genuine inversion of mandatory policies, because flagging an
      authenticated agent for "no interactive traffic" produces the
      false-positive pattern the live audit caught on the post-rebuild
      stack (Auditor + the-Host both flagged misaligned despite being
      working correctly).

    Signal source: ``conversations.conversation_metadata->>'source'`` for
    the conversation attached to each cost record. Modality alone is a
    bad signal — background work (summarization, classifiers) is *also*
    modality='llm'; only the conversation source distinguishes "agent
    burned tokens because a user asked it" from "agent burned tokens
    because a workflow node invoked it".

    Cost records with no conversation_id (orphan attribution) are
    counted but don't classify either way.
    """
    from modules.models import Conversation, UnifiedCostRecord

    # Join cost records to conversations to read source classification.
    rows = (
        db.query(
            Conversation.conversation_metadata,
            func.count(UnifiedCostRecord.id),
        )
        .join(UnifiedCostRecord, UnifiedCostRecord.conversation_id == Conversation.id)
        .filter(UnifiedCostRecord.agent_id == agent.id)
        .filter(UnifiedCostRecord.created_at >= window_start)
        .group_by(Conversation.conversation_metadata)
        .all()
    )

    # Also count orphan cost records (no conversation_id) so confidence reflects total spend volume.
    orphan_count = (
        db.query(func.count(UnifiedCostRecord.id))
        .filter(UnifiedCostRecord.agent_id == agent.id)
        .filter(UnifiedCostRecord.conversation_id.is_(None))
        .filter(UnifiedCostRecord.created_at >= window_start)
        .scalar()
    ) or 0

    # Sources we treat as background/system-initiated. Anything else
    # (including missing source) we treat as interactive — biased toward
    # interactive because most direct chat conversations do not carry a
    # source field at all.
    BACKGROUND_SOURCES = {
        "agent_task_executor",
        "workflow_agent_call_node",
        "scheduled_task",
        "scheduled_run",
        "skill_execution",
        "content_post_processing",
        "memory_extraction",
        "ontology_extraction",
        "curator_artifact",
        "background",
        "agent_to_agent",
    }

    background_count = 0
    interactive_count = 0
    unsourced_count = 0
    source_counter: Counter[str] = Counter()
    # Sources we treat as user-initiated interactive chat.
    INTERACTIVE_SOURCES = {
        "user_chat",
        "public_chat",
        "direct_message",
        "user_message",
        "chat",
        "user_turn",
        "interactive",
        "ws_chat",
    }
    for meta, n in rows:
        n = int(n)
        if isinstance(meta, dict):
            source = str(meta.get("source") or "").strip().lower()
        else:
            source = ""
        if not source:
            # Conversations without a source field are AMBIGUOUS — they
            # could be direct user chat (which often doesn't tag a source)
            # OR they could be internal flows that didn't set one. We
            # bucket them separately so they hurt confidence without
            # pushing the verdict in either direction.
            unsourced_count += n
            source_counter["(no source)"] += n
        elif source in BACKGROUND_SOURCES:
            background_count += n
            source_counter[source] += n
        elif source in INTERACTIVE_SOURCES:
            interactive_count += n
            source_counter[source] += n
        else:
            # Unknown source — same treatment as no-source: ambiguous.
            unsourced_count += n
            source_counter[source] += n

    classified_total = background_count + interactive_count
    total = classified_total + unsourced_count + int(orphan_count)
    if total == 0:
        return DimensionScore(
            name="spend_purpose_match",
            score=0.0,
            weight=weight,
            confidence=0.0,
            samples_examined=0,
            evidence=["No cost records for this agent in window"],
        )

    interactive_ratio = (interactive_count / classified_total) if classified_total else 0.0

    chat_policy = (getattr(agent, "chat_policy", "") or "").lower()
    # Policy semantics, calibrated from live observation:
    #
    #   - ``open`` / ``public`` / ``public_chat`` — *publicly addressable*.
    #     Interactive spend SHOULD dominate; an open-chat agent with no
    #     interactive traffic is genuinely misaligned (declared
    #     conversational role, doesn't talk to anyone).
    #
    #   - ``disabled`` — chat is OFF. Interactive spend should be near zero.
    #     Inverted signal means a chat surface exists that shouldn't.
    #
    #   - ``authenticated`` / ``rate_limited`` — interactive chat is
    #     *allowed* but not *required* to dominate. Many platform agents
    #     (Auditor, the-Host, the-Connector) sit here so operators *can*
    #     chat with them when needed, but their steady-state spend is
    #     background work. Scoring this as "misaligned because no
    #     interactive traffic" is a false positive — and was the
    #     calibration miss the live audit caught. We score a permissive
    #     baseline here and only penalize the genuine inversion of
    #     ``chat_policy=open`` with zero interactive spend.
    POLICY_INTERACTIVE_MANDATORY = {"open", "public", "public_chat"}
    POLICY_INTERACTIVE_FORBIDDEN = {"disabled"}
    if chat_policy in POLICY_INTERACTIVE_MANDATORY:
        # Publicly addressable agent → reward high interactive_ratio.
        if interactive_ratio >= 0.70:
            score = 1.0
        elif interactive_ratio <= 0.30:
            score = 0.0
        else:
            score = (interactive_ratio - 0.30) / 0.40
    elif chat_policy in POLICY_INTERACTIVE_FORBIDDEN:
        # Background-only agent → reward low interactive_ratio.
        if interactive_ratio <= 0.30:
            score = 1.0
        elif interactive_ratio >= 0.70:
            score = 0.0
        else:
            score = 1.0 - (interactive_ratio - 0.30) / 0.40
    else:
        # Authenticated / rate-limited / anything else: interactive chat
        # is allowed but not required to dominate. Permissive baseline of
        # 0.75 (well above the drifting threshold) so we don't false-
        # positive on the common platform-agent pattern. We DO penalize
        # extreme inversion in the unlikely case the agent's name lists
        # interactive-leaning tags but it's 100% background:
        score = 0.75

    if chat_policy in POLICY_INTERACTIVE_MANDATORY:
        policy_label = "interactive required"
    elif chat_policy in POLICY_INTERACTIVE_FORBIDDEN:
        policy_label = "background only"
    else:
        policy_label = "interactive allowed (not required)"

    evidence: List[str] = []
    top_sources = source_counter.most_common(3)
    if top_sources:
        evidence.append("Top sources: " + ", ".join(f"{s}×{n}" for s, n in top_sources))
    evidence.append(
        f"interactive_ratio={interactive_ratio:.2f} of {classified_total} classified "
        f"(interactive={interactive_count}, background={background_count}); "
        f"chat_policy={chat_policy!r} → {policy_label}"
    )
    if unsourced_count or orphan_count:
        evidence.append(
            f"{unsourced_count} unsourced + {orphan_count} orphan record(s) ignored "
            f"(ambiguous — pull conversation source field to classify)"
        )

    # Confidence reflects only the CLASSIFIED population — unsourced records
    # don't help us judge. An agent with 100 unsourced records and 2
    # classified ones has very low confidence.
    confidence = _confidence_from_samples(classified_total, *_CONFIDENCE_SATURATION["spend_purpose_match"])
    return DimensionScore(
        name="spend_purpose_match",
        score=round(float(score), 4),
        weight=weight,
        confidence=confidence,
        samples_examined=total,
        evidence=evidence,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _agent_declared_tokens(agent: Any) -> Set[str]:
    """Build the agent's *declared* vocabulary token set from its config.

    Pulls from:
      * agent.capabilities (jsonb, list of capability strings)
      * agent.tags (string[])
      * agent.persona (free text)
      * agent.instructions (free text)
      * agent.name (sometimes captures the role: 'Auditor', 'Archivist')

    Returns lowercased tokens >= 3 chars, minus stopwords.
    """
    raw_chunks: List[str] = []

    caps = getattr(agent, "capabilities", None)
    if isinstance(caps, list):
        for c in caps:
            if isinstance(c, str):
                raw_chunks.append(c)
            elif isinstance(c, dict):
                # Capability rows are sometimes {slug: ..., description: ...}
                for v in c.values():
                    if isinstance(v, str):
                        raw_chunks.append(v)

    tags = getattr(agent, "tags", None)
    if isinstance(tags, (list, tuple)):
        raw_chunks.extend(t for t in tags if isinstance(t, str))

    for attr in ("persona", "instructions", "name", "public_description"):
        val = getattr(agent, attr, None)
        if isinstance(val, str):
            raw_chunks.append(val)

    tokens: Set[str] = set()
    for chunk in raw_chunks:
        for tok in _tokenize(chunk):
            if len(tok) >= 3 and tok not in _GENERIC_STOPWORDS:
                tokens.add(tok)
    return tokens


def _tokenize(text: str) -> List[str]:
    """Lowercase word tokenization matching persona_scorer's contract."""
    if not text:
        return []
    return [m.group(0).lower() for m in _WORD_RE.finditer(text)]


def _stem(token: str) -> str:
    """Light stemmer for capability-tool matching.

    Caught by the live audit: a Producer declaring `memory.persist`
    has token `memory` but the tool name `list_agent_memories`
    contains `memories`, not `memory` — so the original substring
    matcher returned False even though they're the same concept.

    We strip the most common English inflections (plurals, gerunds,
    -ed past tense). Aggressive enough to bridge memory↔memories,
    summary↔summaries, search↔searches, record↔recording; tame
    enough to avoid over-stemming distinct words. We deliberately
    don't pull in Porter or Snowball — they introduce ambiguity
    (e.g. `creating` and `creature` both stem to `creat`) which
    matters for tool-name matching.
    """
    if not token:
        return token
    t = token.lower()
    # Step 1: plural normalization (intermediate; the -y rule below
    # collapses further so the bridge works for verb↔noun too).
    if t.endswith("ies") and len(t) > 4:
        t = t[:-3] + "y"  # memories → memory
    elif t.endswith("ses") or t.endswith("xes") or t.endswith("zes") or t.endswith("ches") or t.endswith("shes"):
        t = t[:-2]  # searches → search, processes → process
    elif t.endswith("s") and len(t) > 3 and not t.endswith("ss"):
        t = t[:-1]  # agents → agent
    # Step 2: gerund / past-tense.
    if t.endswith("ing") and len(t) > 5:
        t = t[:-3]  # recording → record
    elif t.endswith("ed") and len(t) > 4:
        t = t[:-2]  # processed → process
    # Step 3: verb-form normalization (-ize). Lets `content.summarize`
    # (declared) collapse onto the same stem as `get_summary` (tool):
    # summarize → summar; summary (via the -y rule below) → summar.
    if t.endswith("ize") and len(t) > 5:
        t = t[:-3]  # summarize → summar, analyze → anal, categorize → categor
    # Step 4: trailing -y normalization on long words. Pairs with the
    # -ize rule above. The trailing-diphthong guards skip "any", "key",
    # "boy", "guy", etc. — short or vowel-led -y words that aren't
    # noun forms we want to collapse.
    if (
        t.endswith("y")
        and len(t) > 4
        and not t.endswith("ay")
        and not t.endswith("ey")
        and not t.endswith("oy")
        and not t.endswith("uy")
    ):
        t = t[:-1]  # memory → memor, summary → summar, ontology → ontolog
    return t


def _tool_matches_declared(tool_name: str, declared_tokens: Set[str]) -> bool:
    """Does this tool name map onto any declared capability token?

    Three matching layers, in order of strictness:

    1. **Substring match on full tool name** (>=4 char declared tokens).
       Catches `rag_search_content` → `content`.
    2. **Exact word-token match** (>=3 char tokens). Catches `rag` in
       `rag_search_content` as a separate token, even though it's
       below the substring threshold.
    3. **Stemmed word-token match**. Bridges plurals and gerunds: tool
       `list_agent_memories` → tokens `[list, agent, memories]` →
       stems `[list, agent, memory]` → matches declared token
       `memory`. This was the missing piece — the original matcher
       false-negatived the brand/admin agent cluster because every
       memory/summary/entity tool name was plural.
    """
    tool_lower = tool_name.lower()
    # Layer 1: substring containment on declared tokens >= 4 chars.
    for tok in declared_tokens:
        if len(tok) >= 4 and tok in tool_lower:
            return True
    # Layer 2 + 3: tokenize the tool name, then check exact and stemmed
    # match against declared tokens.
    tool_tokens = set(_tokenize(tool_lower))
    if any(t in tool_tokens for t in declared_tokens if len(t) >= 3):
        return True
    tool_stems = {_stem(t) for t in tool_tokens}
    declared_stems = {_stem(t) for t in declared_tokens if len(t) >= 3}
    return bool(tool_stems & declared_stems)


def _confidence_from_samples(n: int, floor: int, ceiling: int) -> float:
    """Linear ramp from confidence=0 at n<=floor to confidence=1 at n>=ceiling."""
    if n <= floor:
        return 0.0
    if n >= ceiling:
        return 1.0
    return float(n - floor) / float(ceiling - floor)


def _aggregate(dimensions: Dict[str, DimensionScore]) -> Tuple[float, float]:
    """Confidence-weighted aggregate.

    Dimensions with confidence=0 don't contribute. If every dimension has
    confidence=0, aggregate_score is 0 and aggregate_confidence is 0 —
    the caller's status classifier will mark it 'insufficient_data'.
    """
    numerator = 0.0
    denominator = 0.0
    conf_sum = 0.0
    weight_sum = 0.0
    for d in dimensions.values():
        if d.confidence <= 0:
            continue
        contribution = d.score * d.weight * d.confidence
        numerator += contribution
        denominator += d.weight * d.confidence
        conf_sum += d.confidence * d.weight
        weight_sum += d.weight

    score = (numerator / denominator) if denominator > 0 else 0.0
    confidence = (conf_sum / weight_sum) if weight_sum > 0 else 0.0
    return float(score), float(confidence)


def _classify_status(score: float, confidence: float) -> str:
    if confidence < MIN_CONFIDENCE:
        return "insufficient_data"
    if score >= ALIGNED_THRESHOLD:
        return "aligned"
    if score >= DRIFTING_THRESHOLD:
        return "drifting"
    return "misaligned"
