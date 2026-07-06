"""Unit tests for ``agent_identity_coherence_service``.

These tests exercise each dimension scorer's behavior with controlled
inputs, plus the aggregation + status classifier. We use Mock objects for
DB queries because the scorers are pure functions of their inputs —
mocking the SQL surface is cheaper and faster than spinning up a test DB.

The most important properties under test:

* **Insufficient data → status='insufficient_data'**, not 'misaligned'.
  Confusing "no data" with "bad data" is the #1 failure mode of naive
  coherence scorers, so we pin it explicitly.
* **High confidence + low score → 'misaligned'.**
* **Capability-tool match uses substring overlap on >=4-char tokens.**
  Catches the regression where the matcher slipped to exact equality.
* **The "(no source)" cost record bucket doesn't bias the verdict.**
  This was the bug we caught during ad-hoc testing — modality alone is
  a bad signal because LLM completions cover both interactive and
  background work; only conversation.metadata.source classifies.
* **Aggregate is confidence-weighted, not a flat mean.** A confident
  dimension dominates a thin one.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest

from modules.services.agent_identity_coherence_service import (
    ALIGNED_THRESHOLD,
    DRIFTING_THRESHOLD,
    MIN_CONFIDENCE,
    DimensionScore,
    _aggregate,
    _agent_declared_tokens,
    _classify_status,
    _confidence_from_samples,
    _tool_matches_declared,
    evaluate_agent_coherence,
)


# ---------------------------------------------------------------------------
# Pure helper tests — no DB needed
# ---------------------------------------------------------------------------


def test_status_classifier_handles_low_confidence():
    """A high score with insufficient samples must NOT report 'aligned' —
    the agent could just be too quiet to judge."""
    assert _classify_status(0.95, 0.10) == "insufficient_data"
    assert _classify_status(0.95, MIN_CONFIDENCE) == "aligned"


def test_status_classifier_thresholds():
    high_conf = MIN_CONFIDENCE + 0.1
    assert _classify_status(ALIGNED_THRESHOLD, high_conf) == "aligned"
    assert _classify_status(ALIGNED_THRESHOLD - 0.01, high_conf) == "drifting"
    assert _classify_status(DRIFTING_THRESHOLD, high_conf) == "drifting"
    assert _classify_status(DRIFTING_THRESHOLD - 0.01, high_conf) == "misaligned"


def test_confidence_linear_ramp():
    floor, ceiling = 3, 20
    assert _confidence_from_samples(0, floor, ceiling) == 0.0
    assert _confidence_from_samples(3, floor, ceiling) == 0.0
    assert _confidence_from_samples(20, floor, ceiling) == 1.0
    assert _confidence_from_samples(100, floor, ceiling) == 1.0
    # Halfway through the ramp
    mid_n = floor + (ceiling - floor) // 2
    mid_expected = (mid_n - floor) / (ceiling - floor)
    assert abs(_confidence_from_samples(mid_n, floor, ceiling) - mid_expected) < 1e-6


def test_aggregate_is_confidence_weighted():
    """A confident dimension with score=1.0 must dominate a thin dimension
    with score=0.0. A flat mean would average to 0.5 — that's wrong here."""
    dims = {
        "strong": DimensionScore(
            name="strong", score=1.0, weight=0.5, confidence=1.0,
            samples_examined=100, evidence=[],
        ),
        "thin": DimensionScore(
            name="thin", score=0.0, weight=0.5, confidence=0.05,
            samples_examined=1, evidence=[],
        ),
    }
    score, conf = _aggregate(dims)
    assert score > 0.9, f"Expected confident dim to dominate, got score={score}"


def test_aggregate_zero_confidence_dimensions_dont_contribute():
    """Dimensions with confidence=0 must be excluded from aggregation
    entirely — they're not just down-weighted, they're absent. Otherwise
    five zero-data dimensions would average to score=0 and erroneously
    misalign every quiet agent."""
    dims = {
        "real": DimensionScore(
            name="real", score=0.8, weight=0.3, confidence=1.0,
            samples_examined=50, evidence=[],
        ),
        "empty1": DimensionScore(
            name="empty1", score=0.0, weight=0.3, confidence=0.0,
            samples_examined=0, evidence=[],
        ),
        "empty2": DimensionScore(
            name="empty2", score=0.0, weight=0.4, confidence=0.0,
            samples_examined=0, evidence=[],
        ),
    }
    score, conf = _aggregate(dims)
    assert abs(score - 0.8) < 1e-6
    assert conf > 0


def test_tool_match_uses_substring_on_long_tokens():
    """The original matcher used exact equality — that misses
    `list_public_agents` against the capability `discovery`. Substring
    match on tokens >= 4 chars is the right behavior."""
    declared = {"discovery", "memory", "set"}  # "set" is too short to match by substring
    assert _tool_matches_declared("rag_search_discovery", declared) is True
    assert _tool_matches_declared("recall_agent_memory", declared) is True
    # Short token should not substring-match arbitrary tools
    assert _tool_matches_declared("get_secret", declared) is False


def test_tool_match_exact_token_match_for_3char_declared_tokens():
    """For 3-char tokens, exact word-token match still counts even if
    they're too short for substring matching. 2-char tokens are noise
    and rightfully rejected."""
    # 3-char token matches via word-token: 'rag' appears as its own token.
    assert _tool_matches_declared("rag_search_content", {"rag"}) is True
    # 3-char token must be the actual token, not a substring inside another.
    # 'sea' is a substring of 'search' but not a separate token.
    assert _tool_matches_declared("rag_search_content", {"sea"}) is False
    # 2-char tokens are too short for either path — rejected entirely.
    assert _tool_matches_declared("list_vm_templates", {"vm"}) is False


def test_agent_declared_tokens_pulls_from_multiple_fields():
    agent = SimpleNamespace(
        capabilities=["research_synthesizer", "philosophy.discourse"],
        tags=["athenaeum", "civic"],
        persona="A meditative scribe focused on ontological inquiry.",
        instructions="Read primary sources before composing.",
        name="Sōseki",
        public_description="The Threshold's quiet voice.",
    )
    tokens = _agent_declared_tokens(agent)
    assert "research" in tokens or "synthesizer" in tokens
    assert "athenaeum" in tokens
    assert "philosophy" in tokens or "discourse" in tokens
    assert "ontological" in tokens
    # Stopwords filtered
    assert "the" not in tokens
    assert "and" not in tokens


# ---------------------------------------------------------------------------
# Integration-ish: evaluate_agent_coherence with mocked DB
# ---------------------------------------------------------------------------


def _build_mock_db(*, agent: Any, ecosystem: Any, query_routes: Dict[Any, Any]):
    """Build a MagicMock db whose .query(Model, ...) returns based on the
    route map.

    ``db.query(Model)`` and ``db.query(Model.col, func.count(Model.id))``
    are both legal — SQLAlchemy's Query takes ``*entities``. The mock
    looks at the FIRST argument's owning class to pick a route.

    ``query_routes`` maps a Model class to either a list (for .all())
    or a callable (called with the chain of filters)."""
    db = MagicMock()

    def query(*args):
        if not args:
            return MagicMock()
        first = args[0]
        # If caller passed Model.column or func.count(Model.column),
        # SQLAlchemy column attributes carry a `.class_` attribute via
        # their __mapper__ that resolves to the model class. We don't
        # need to be precise — just inspect args for any registered Model.
        model_key = None
        for candidate in query_routes.keys():
            for a in args:
                # Direct Model arg
                if a is candidate:
                    model_key = candidate
                    break
                # Model.attribute arg (attribute carries a class via __self__ or class_)
                if getattr(a, "class_", None) is candidate:
                    model_key = candidate
                    break
                if getattr(a, "parent", None) is not None and getattr(a.parent, "class_", None) is candidate:
                    model_key = candidate
                    break
            if model_key is not None:
                break

        chain = MagicMock()
        result = query_routes.get(model_key, [])
        if callable(result):
            return result(chain)
        chain.filter.return_value = chain
        chain.filter_by.return_value = chain
        chain.order_by.return_value = chain
        chain.limit.return_value = chain
        chain.group_by.return_value = chain
        chain.join.return_value = chain
        chain.all.return_value = result
        chain.first.return_value = result[0] if result else None
        chain.scalar.return_value = 0
        return chain

    db.query.side_effect = query
    return db


def test_evaluate_agent_with_no_activity_returns_insufficient_data():
    """An agent with zero rows in every subsystem must report
    insufficient_data with confidence near zero. This is the
    "fresh stack, no activity yet" case — common after a reset and a
    common gotcha for naive scorers."""
    from modules.models import (
        Agent, AgentMemory, Conversation, Ecosystem, MCPToolCallLog,
        Message, OntologyEntity, UnifiedCostRecord,
    )

    agent = SimpleNamespace(
        id=42, slug="ghost", name="Ghost", ecosystem_id=1,
        capabilities=["analysis"], tags=["test"],
        persona="quiet", instructions="be quiet",
        public_description="", chat_policy="open",
    )
    ecosystem = SimpleNamespace(id=1, slug="admin")

    db = _build_mock_db(
        agent=agent,
        ecosystem=ecosystem,
        query_routes={
            Agent: [agent],
            Ecosystem: [ecosystem],
            Message: [],
            MCPToolCallLog: [],
            OntologyEntity: [],
            AgentMemory: [],
            UnifiedCostRecord: [],
            Conversation: [],
        },
    )

    report = evaluate_agent_coherence(db, agent_id=42)
    assert report.status == "insufficient_data"
    assert report.aggregate_confidence < MIN_CONFIDENCE
    # Every dimension should have confidence=0 with zero samples.
    for dim in report.dimensions.values():
        assert dim.confidence == 0.0
        assert dim.samples_examined == 0


def test_stemmer_bridges_plurals_and_gerunds():
    """Regression test for the matcher bug the live audit caught:
    Producer declared `memory.persist` (token `memory`) but
    `list_agent_memories` didn't substring-match because the tool name
    contains `memories`, not `memory`. The light stemmer fixes this.
    """
    from modules.services.agent_identity_coherence_service import _stem, _tool_matches_declared

    # Plural / gerund / past-tense normalization.
    assert _stem("agents") == "agent"
    assert _stem("recording") == "record"
    assert _stem("processed") == "process"
    assert _stem("searches") == "search"
    # Cross-form collapse: plural, verb (-ize), and singular noun all
    # collapse to the same stem. This is the key bridge the live audit
    # needed — Producer's `content.summarize` (verb) had to match the
    # `get_summary` / `list_summaries` (noun) tool names.
    assert _stem("memory") == _stem("memories") == _stem("memorize")
    assert _stem("summary") == _stem("summaries") == _stem("summarize")
    # Stop-words that shouldn't get over-stemmed.
    assert _stem("less") == "less"  # double-s preserved
    assert _stem("its") == "its"    # below the >3-char gate
    assert _stem("any") == "any"    # ay-ending short word preserved by guard
    assert _stem("key") == "key"    # ey-ending preserved by guard

    # The flagship cases.
    # Plural noun in tool name, singular in declared:
    assert _tool_matches_declared("list_agent_memories", {"memory", "persist"}) is True
    assert _tool_matches_declared("save_agent_memory", {"memory", "persist"}) is True
    # Verb form declared, noun form in tool name:
    assert _tool_matches_declared("get_summary", {"summarize", "create"}) is True
    assert _tool_matches_declared("list_summaries", {"summarize", "create"}) is True
    # Negative: the stemmer must NOT bridge unrelated stems.
    assert _tool_matches_declared("vm_request", {"memory", "persist"}) is False


def test_authenticated_policy_does_not_require_interactive_traffic():
    """Regression test for the calibration miss the live audit caught:
    `chat_policy='authenticated'` means interactive chat is *allowed*,
    not that it must dominate. The Auditor and the-Host (both
    authenticated) ran ~100% background spend and were falsely flagged
    misaligned by the original heuristic. After calibration they score
    the permissive baseline (0.75), not 0.0."""
    from modules.services.agent_identity_coherence_service import (
        _score_spend_purpose_match,
    )

    agent = SimpleNamespace(
        id=10, slug="auditor", ecosystem_id=1, chat_policy="authenticated",
    )

    # Mock the cost-record join: 35 background sources, 0 interactive.
    db = MagicMock()
    chain = MagicMock()
    chain.join.return_value = chain
    chain.filter.return_value = chain
    chain.group_by.return_value = chain
    chain.all.return_value = [
        ({"source": "agent_task_executor"}, 30),
        ({"source": "workflow_agent_call_node"}, 5),
    ]
    chain.scalar.return_value = 0
    db.query.return_value = chain

    from datetime import datetime, timedelta, timezone
    score = _score_spend_purpose_match(
        db, agent,
        datetime.now(timezone.utc) - timedelta(hours=168),
        weight=0.10,
    )
    assert score.score >= 0.5, (
        f"chat_policy='authenticated' with no interactive traffic must "
        f"NOT score misaligned — the policy allows interactive chat but "
        f"doesn't require it to dominate. Got score={score.score}."
    )


def test_open_policy_with_no_interactive_traffic_scores_misaligned():
    """The opposite case: ``chat_policy='open'`` declares the agent
    publicly addressable. An open-chat agent with zero interactive
    traffic *is* misaligned — it declared a conversational role and
    isn't fulfilling it. Distinguishes mandatory-interactive from
    optional-interactive policies."""
    from modules.services.agent_identity_coherence_service import (
        _score_spend_purpose_match,
    )

    agent = SimpleNamespace(
        id=10, slug="public-front", ecosystem_id=1, chat_policy="open",
    )

    db = MagicMock()
    chain = MagicMock()
    chain.join.return_value = chain
    chain.filter.return_value = chain
    chain.group_by.return_value = chain
    chain.all.return_value = [
        ({"source": "agent_task_executor"}, 50),
    ]
    chain.scalar.return_value = 0
    db.query.return_value = chain

    from datetime import datetime, timedelta, timezone
    score = _score_spend_purpose_match(
        db, agent,
        datetime.now(timezone.utc) - timedelta(hours=168),
        weight=0.10,
    )
    assert score.score <= 0.1, (
        f"chat_policy='open' with 100% background traffic must score "
        f"misaligned — that's the mandatory-interactive contract. "
        f"Got score={score.score}."
    )


def test_evaluate_agent_with_mismatched_tool_use_reports_misalignment():
    """The flagship case: an agent declares capability X but every tool
    call it makes is unrelated. Capability_tool_match should be near 0
    with high confidence; the aggregate should mark it misaligned."""
    from modules.models import (
        Agent, AgentMemory, Conversation, Ecosystem, MCPToolCallLog,
        Message, OntologyEntity, UnifiedCostRecord,
    )

    agent = SimpleNamespace(
        id=42, slug="researcher", name="Researcher", ecosystem_id=1,
        capabilities=["research", "synthesis", "literature_review"],
        tags=["scholar", "academic"],
        persona="A meticulous research synthesizer.",
        instructions="Read sources before responding.",
        public_description="",
        chat_policy="open",
    )
    ecosystem = SimpleNamespace(id=1, slug="admin")

    # Tool calls have NO overlap with declared capabilities.
    tool_call_rows = [
        ("send_user_message", 30),
        ("create_agent_task", 25),
        ("list_vm_templates", 10),
    ]

    def message_query(chain):
        chain.filter.return_value = chain
        chain.order_by.return_value = chain
        chain.limit.return_value = chain
        chain.all.return_value = []
        return chain

    def tool_query(chain):
        chain.filter.return_value = chain
        chain.group_by.return_value = chain
        chain.all.return_value = tool_call_rows
        return chain

    db = _build_mock_db(
        agent=agent,
        ecosystem=ecosystem,
        query_routes={
            Agent: [agent],
            Ecosystem: [ecosystem],
            Message: message_query,
            MCPToolCallLog: tool_query,
            OntologyEntity: [],
            AgentMemory: [],
            UnifiedCostRecord: [],
            Conversation: [],
        },
    )

    report = evaluate_agent_coherence(db, agent_id=42)
    tool_dim = report.dimensions["capability_tool_match"]
    assert tool_dim.score < 0.30, (
        f"Tool-capability match should score low when no tools "
        f"map to declared capabilities. Got {tool_dim.score}"
    )
    assert tool_dim.confidence > 0.5, "65 tool calls is well past confidence floor"
    assert tool_dim.samples_examined == sum(n for _, n in tool_call_rows)
    # Evidence must name specific unmatched tools so an operator can act.
    evidence_text = " ".join(tool_dim.evidence)
    assert "send_user_message" in evidence_text or "create_agent_task" in evidence_text


# ---------------------------------------------------------------------------
# Persona-fidelity embedding rescue
# ---------------------------------------------------------------------------
#
# These tests pin the May 2026 calibration where the dimension scorer was
# extended to consider embedding similarity, not just fingerprint score.
# Without this, agents with *descriptive* third-person personas (the
# Athenaeum cluster, Auditor, the-Host) false-positive as misaligned
# because their persona-text vocabulary doesn't appear in their speech
# even when the voice is pitch-perfect. The embedding catches the
# semantic / register match that the fingerprint can't see.


def _mk_persona_score(*, fp: Any = None, emb: Any = None, skipped: bool = False):
    """Build a persona_score dict the way persona_scorer.score_message
    would stamp it. ``None`` for fp/emb means "scorer didn't produce
    this signal" (embedding disabled, fingerprint extraction failed)."""
    out = {"version": "1.0", "skipped": skipped, "alerts": []}
    if fp is not None:
        out["fingerprint_score"] = fp
    if emb is not None:
        out["embedding_similarity"] = emb
    return out


def _mk_message(persona_score):
    """SimpleNamespace stand-in for Message — only the fields
    _score_persona_fidelity reads."""
    return SimpleNamespace(message_metadata={"persona_score": persona_score})


def _call_persona_dim(messages):
    """Drive ``_score_persona_fidelity`` with a list of synthetic messages."""
    from modules.models import Message
    from modules.services.agent_identity_coherence_service import (
        DEFAULT_WEIGHTS,
        _score_persona_fidelity,
    )

    agent = SimpleNamespace(id=42)
    window_start = datetime.now(timezone.utc) - timedelta(hours=24)
    db = _build_mock_db(
        agent=agent,
        ecosystem=SimpleNamespace(id=1, slug="admin"),
        query_routes={Message: messages},
    )
    return _score_persona_fidelity(
        db, agent, window_start, DEFAULT_WEIGHTS["persona_fidelity"]
    )


def test_normalize_embedding_maps_to_unit_interval():
    """The normalization band [0.45, 0.75] maps to [0, 1]. Outside the
    band saturates so any future cosine outlier doesn't blow up the
    composite."""
    from modules.services.agent_identity_coherence_service import (
        _normalize_embedding_similarity,
    )
    # Below floor → 0
    assert _normalize_embedding_similarity(0.30) == 0.0
    assert _normalize_embedding_similarity(0.45) == 0.0
    # Midpoint
    assert abs(_normalize_embedding_similarity(0.60) - 0.5) < 0.001
    # At/above ceiling → 1
    assert _normalize_embedding_similarity(0.75) == 1.0
    assert _normalize_embedding_similarity(0.92) == 1.0
    # None / non-numeric → None (caller falls back to fp-only)
    assert _normalize_embedding_similarity(None) is None
    assert _normalize_embedding_similarity("bad") is None


def test_persona_fidelity_descriptive_persona_rescued_by_embedding():
    """The flagship case the live audit revealed: a descriptive-persona
    agent (Athenaeum scholars, Auditor, the-Host) writes messages whose
    fingerprint scores hover around 0.05-0.15 — well below the 0.40
    drifting threshold — but whose embedding similarities are 0.55-0.70.
    Without rescue, p25 of fingerprint is ~0.05 and the agent is
    misaligned. With rescue, p25 of max(fp, normalize(emb)) is ~0.30+
    and the agent registers as drifting-to-aligned."""
    messages = [
        # Pattern: fp low (vocab miss), emb high (register match)
        _mk_message(_mk_persona_score(fp=0.05, emb=0.60)),
        _mk_message(_mk_persona_score(fp=0.10, emb=0.65)),
        _mk_message(_mk_persona_score(fp=0.08, emb=0.55)),
        _mk_message(_mk_persona_score(fp=0.12, emb=0.70)),
        _mk_message(_mk_persona_score(fp=0.06, emb=0.62)),
    ]
    dim = _call_persona_dim(messages)

    # Without rescue p25 of fingerprints would be ~0.06; with rescue it's
    # the p25 of [0.500, 0.667, 0.333, 0.833, 0.567] which is much higher.
    assert dim.score > 0.30, (
        f"Embedding rescue should lift descriptive-persona p25 above 0.30. "
        f"Got {dim.score} — rescue isn't firing."
    )
    # Evidence should name the rescue so the Auditor can explain the pattern.
    evidence_text = " ".join(dim.evidence)
    assert "rescued by embedding" in evidence_text, (
        "Evidence must name the embedding rescue so the Auditor can attribute "
        "the lift to descriptive-persona compensation, not a base score bug."
    )


def test_persona_fidelity_no_rescue_when_both_signals_low():
    """A genuinely off-voice agent has low fingerprint AND low embedding —
    no rescue should fire and the dim correctly stays low. This is what
    keeps the rescue from being a free pass for misaligned agents."""
    messages = [
        _mk_message(_mk_persona_score(fp=0.05, emb=0.30)),
        _mk_message(_mk_persona_score(fp=0.02, emb=0.35)),
        _mk_message(_mk_persona_score(fp=0.10, emb=0.40)),
        _mk_message(_mk_persona_score(fp=0.04, emb=0.32)),
    ]
    dim = _call_persona_dim(messages)
    assert dim.score < 0.15, (
        f"With both fp AND emb low, score must stay low. Got {dim.score}."
    )


def test_persona_fidelity_no_rescue_when_fingerprint_already_strong():
    """A high-fingerprint agent already passes — the rescue is a no-op
    because max(high_fp, anything) = high_fp. We test this so the rescue
    doesn't accidentally LOWER scores for agents whose fingerprint
    already works (most directive 2nd-person personas)."""
    messages = [
        _mk_message(_mk_persona_score(fp=0.55, emb=0.30)),
        _mk_message(_mk_persona_score(fp=0.62, emb=0.40)),
        _mk_message(_mk_persona_score(fp=0.71, emb=0.50)),
        _mk_message(_mk_persona_score(fp=0.58, emb=0.45)),
    ]
    dim = _call_persona_dim(messages)
    # p25 of [0.55, 0.58, 0.62, 0.71] = 0.55. Embedding doesn't change it.
    assert dim.score >= 0.50, (
        f"Strong fingerprint shouldn't be hurt by the rescue. Got {dim.score}."
    )


def test_persona_fidelity_embedding_disabled_falls_back_to_fingerprint():
    """Local-models / embedding-disabled ecosystems have ``embedding_similarity=None``
    (the persona scorer's contract). The dimension must still produce a
    fingerprint-only score — silently dropping to zero would lock out
    every local-models tenant from coherence audits."""
    messages = [
        _mk_message(_mk_persona_score(fp=0.40, emb=None)),
        _mk_message(_mk_persona_score(fp=0.50, emb=None)),
        _mk_message(_mk_persona_score(fp=0.60, emb=None)),
        _mk_message(_mk_persona_score(fp=0.55, emb=None)),
    ]
    dim = _call_persona_dim(messages)
    # p25 of [0.40, 0.50, 0.55, 0.60] = 0.40.
    assert abs(dim.score - 0.40) < 0.05, (
        f"With embedding disabled, score must come from fingerprint p25. "
        f"Got {dim.score}, expected ~0.40."
    )
    # Evidence should label embedding as unavailable, not zero.
    evidence_text = " ".join(dim.evidence)
    assert "emb_mean=n/a" in evidence_text or "disabled" in evidence_text


def test_persona_fidelity_fingerprint_disabled_uses_embedding_only():
    """The flip side: a message with embedding-only data (fingerprint
    extraction failed, e.g. too-short persona text) must still produce
    a score from the embedding signal. Otherwise the agent looks
    insufficient_data when its embedding side is healthy."""
    messages = [
        _mk_message(_mk_persona_score(fp=None, emb=0.55)),
        _mk_message(_mk_persona_score(fp=None, emb=0.65)),
        _mk_message(_mk_persona_score(fp=None, emb=0.70)),
        _mk_message(_mk_persona_score(fp=None, emb=0.60)),
    ]
    dim = _call_persona_dim(messages)
    # All normalize to ~0.33-0.83; p25 should be in that band.
    assert dim.score > 0.20, (
        f"Embedding-only path must produce a usable score. Got {dim.score}."
    )


def test_persona_fidelity_messages_with_no_usable_signal_count_as_skipped():
    """If a message has neither fingerprint nor embedding (both None),
    treat it as skipped — same as the scorer's own ``skipped=True``
    case. Otherwise we'd be counting empty rows toward sample size."""
    messages = [
        _mk_message(_mk_persona_score(fp=None, emb=None)),
        _mk_message(_mk_persona_score(fp=None, emb=None)),
        _mk_message(_mk_persona_score(fp=0.40, emb=0.55)),
        _mk_message(_mk_persona_score(fp=0.45, emb=0.60)),
    ]
    dim = _call_persona_dim(messages)
    # Only 2 messages should have contributed (the ones with signal).
    assert dim.samples_examined == 2
    # Evidence should account for the skipped ones.
    evidence_text = " ".join(dim.evidence)
    assert "skipped" in evidence_text


def test_persona_fidelity_rescue_count_only_counts_meaningful_lifts():
    """The ``rescued_count`` in the evidence shouldn't count messages
    where embedding ≈ fingerprint — those aren't real rescues, just
    coincidence. We use a 0.05 lift floor: only if emb_norm exceeds
    fp by 0.05+ does it count as a rescue."""
    messages = [
        # Real rescue: fp=0.10, emb_norm=(0.65-0.45)/0.30=0.667 — counts
        _mk_message(_mk_persona_score(fp=0.10, emb=0.65)),
        # Not a rescue: fp=0.40, emb_norm=(0.58-0.45)/0.30=0.433 — fp wins
        _mk_message(_mk_persona_score(fp=0.40, emb=0.58)),
        # Real rescue: fp=0.05, emb_norm=0.667 — counts
        _mk_message(_mk_persona_score(fp=0.05, emb=0.65)),
        # Tie zone: fp=0.30, emb_norm=0.333 — close but emb_norm > fp+0.05? No
        _mk_message(_mk_persona_score(fp=0.30, emb=0.55)),  # emb_norm ≈ 0.333, lift ≈ 0.033 < 0.05
    ]
    dim = _call_persona_dim(messages)
    evidence_text = " ".join(dim.evidence)
    # Two real rescues, not all four.
    assert "2/4 message(s) rescued" in evidence_text, (
        f"Rescue count should reflect 0.05 lift floor. Evidence: {dim.evidence}"
    )
