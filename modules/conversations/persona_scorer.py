"""
Persona fidelity scorer (mechanical layer).

This is the *quantitative* counterpart to ``persona_audit.py``. Where
``persona_audit`` answers "is this a real response, or is it
empty / a runtime blob / a thinking leak", this module answers "does
this response sound like the agent it's attributed to."

Three layers, in order of cost:

1. **Fingerprint score (always on)** — extract characteristic vocabulary
   and stylistic markers from the agent's persona + instructions text at
   read time (cached per agent), then score a message against that
   fingerprint. Deterministic, no external dependencies, runs in
   sub-millisecond per message.

2. **Embedding similarity (when embeddings configured)** — embed the
   agent's persona+instructions blob once (cached, content-hashed) and
   embed the message content; report cosine similarity. Skipped
   gracefully when ``capability_models.embedding == "disabled:none"``
   (local-models mode without a 1536-dim local embedder).

3. **LLM-as-judge (opt-in, sampled / on-demand)** — lives in
   ``modules.evals.persona_judge``. Runs via the Auditor agent on a
   sample of messages or any flagged message, returns a rubric score
   plus reasoning. Costs tokens; gated behind cascading config.

The output of layers 1+2 is stored on every assistant message at
``message_metadata.persona_score`` so dashboards / SQL can surface
per-agent fidelity trends without re-deriving anything:

::

    message_metadata.persona_score = {
        "version": "1.0",
        "fingerprint_score": 0.42,
        "fingerprint_signals": {
            "vocab_overlap": 0.31,
            "ngram_overlap": 0.18,
            "first_person_rate": 0.04,
            "marker_hits": ["constable", "skibidy"],
        },
        "embedding_similarity": 0.71,           # null when disabled
        "alerts": ["fingerprint_below_threshold"],
        "skipped": false,                        # true for empty / error blobs
    }

All thresholds live in cascading config (``persona_scoring.*``), with
admin-ecosystem defaults defined in
``imports/packages/platform/ecosystems/admin/ecosystem.yaml``. Tenants
that want stricter / laxer judgement override per-ecosystem.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter
from dataclasses import dataclass, field, asdict
from threading import Lock
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

SCORER_VERSION = "1.0"

# Generic vocabulary words that DON'T count toward persona fingerprint.
# These are words any LLM would use regardless of persona. The list is
# deliberately small — narrow enough to keep most domain-specific words
# (research, finance, philosophy, etc.) eligible as fingerprint markers,
# wide enough to filter the truly generic LLM scaffold.
_GENERIC_STOPWORDS: frozenset[str] = frozenset({
    # English stopwords (truncated NLTK list)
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
    # LLM-instructional filler
    "user", "assistant", "response", "request", "query", "answer",
    "tool", "tools", "call", "calls", "function",
    "task", "step", "next", "first", "second", "third",
    "let", "lets", "okay", "well", "now", "here", "there",
})

# Minimum content length to bother scoring. Below this, signals are
# too noisy to be meaningful; the message will be skipped.
_MIN_CONTENT_LEN = 20

# Tokenization: words = sequences of letters/digits, lowercased.
_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?|\d+")


@dataclass
class PersonaFingerprint:
    """Cached fingerprint extracted from an agent's persona+instructions text.

    A fingerprint is "what makes this agent's voice distinctive" reduced
    to a few cheap-to-score features. We do NOT try to capture
    everything — we capture the things that survive 8B-quant models and
    structured output schemas, which are vocabulary markers and a few
    style ratios.
    """

    agent_id: int
    content_hash: str
    # Vocabulary markers: distinctive non-stopword words from persona/
    # instructions, weighted by frequency. Filters out generic LLM words.
    markers: Dict[str, float]
    # Distinctive bigrams (2-word phrases) from persona/instructions.
    bigrams: frozenset[str]
    # Total token count of the source text (for sanity / debug).
    source_token_count: int


@dataclass
class PersonaScoreResult:
    """Per-message score output, serialized into message_metadata.persona_score."""

    version: str = SCORER_VERSION
    fingerprint_score: Optional[float] = None
    fingerprint_signals: Dict[str, Any] = field(default_factory=dict)
    embedding_similarity: Optional[float] = None
    alerts: List[str] = field(default_factory=list)
    skipped: bool = False
    skip_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        out = asdict(self)
        # Round floats so we don't bloat metadata with 17-digit precision.
        if self.fingerprint_score is not None:
            out["fingerprint_score"] = round(self.fingerprint_score, 3)
        if self.embedding_similarity is not None:
            out["embedding_similarity"] = round(self.embedding_similarity, 3)
        for k, v in list(out["fingerprint_signals"].items()):
            if isinstance(v, float):
                out["fingerprint_signals"][k] = round(v, 3)
        return out


# Process-local cache of fingerprints. Keyed by (agent_id, content_hash)
# so updates to persona/instructions invalidate automatically. Bounded
# only by agent count — in practice <500 entries per process.
_FINGERPRINT_CACHE: Dict[Tuple[int, str], PersonaFingerprint] = {}
_FINGERPRINT_LOCK = Lock()


def _tokenize(text: str) -> List[str]:
    return [m.group(0).lower() for m in _WORD_RE.finditer(text or "")]


def _persona_source_text(agent: Any) -> str:
    """Combine the text we treat as the agent's voice source."""
    parts: List[str] = []
    for attr in ("name", "persona", "instructions"):
        val = getattr(agent, attr, None)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
    return "\n\n".join(parts)


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def _extract_fingerprint(agent: Any) -> Optional[PersonaFingerprint]:
    """Pull the persona source text and reduce it to a fingerprint.

    Returns ``None`` for unscored cases (agent missing, no source text,
    source text too short to mean anything).
    """
    agent_id = getattr(agent, "id", None)
    if not agent_id:
        return None

    source = _persona_source_text(agent)
    if len(source) < 40:
        return None

    chash = _content_hash(source)
    cache_key = (int(agent_id), chash)
    with _FINGERPRINT_LOCK:
        cached = _FINGERPRINT_CACHE.get(cache_key)
        if cached is not None:
            return cached

    tokens = _tokenize(source)
    if len(tokens) < 15:
        return None

    # Marker words: non-stopword tokens, weighted by frequency. Cap at
    # the 40 most-distinctive so the marker check stays cheap.
    counts = Counter(t for t in tokens if t not in _GENERIC_STOPWORDS and len(t) > 2)
    total = max(sum(counts.values()), 1)
    top = counts.most_common(40)
    markers = {word: round(c / total, 4) for word, c in top}

    # Bigrams: keep distinctive 2-grams (both halves non-stopword).
    bigrams: List[str] = []
    for a, b in zip(tokens, tokens[1:]):
        if a in _GENERIC_STOPWORDS or b in _GENERIC_STOPWORDS:
            continue
        if len(a) < 3 or len(b) < 3:
            continue
        bigrams.append(f"{a} {b}")
    bigram_set = frozenset(Counter(bigrams).most_common(80))
    bigram_keys = frozenset(b for b, _ in bigram_set)

    fp = PersonaFingerprint(
        agent_id=int(agent_id),
        content_hash=chash,
        markers=markers,
        bigrams=bigram_keys,
        source_token_count=len(tokens),
    )
    with _FINGERPRINT_LOCK:
        _FINGERPRINT_CACHE[cache_key] = fp
    return fp


def _score_fingerprint(
    fp: PersonaFingerprint, content: str
) -> Tuple[float, Dict[str, Any]]:
    """Compute a 0-1 fingerprint score for one message.

    The score combines three signals:

      * vocab_overlap: fraction of marker words that appear in the message
      * ngram_overlap: fraction of marker bigrams that appear in the message
      * marker_hits: explicit list of which markers fired (for debug)

    None of these alone is decisive — strong personas can have full vocab
    overlap on a generic response (the model parrots the prompt), or
    zero overlap on a faithful response that just doesn't happen to use
    any marker words this turn. The composite is gentle: scores in the
    0.3-0.7 band are normal noise, <0.1 is an alert.
    """
    msg_tokens = _tokenize(content)
    if len(msg_tokens) < 5:
        return 0.0, {"reason": "too_short"}

    msg_token_set = set(msg_tokens)
    msg_bigrams = set(f"{a} {b}" for a, b in zip(msg_tokens, msg_tokens[1:]))

    # Vocab overlap weighted by marker frequency in source.
    weighted_total = sum(fp.markers.values()) or 1.0
    weighted_hits = sum(weight for word, weight in fp.markers.items() if word in msg_token_set)
    vocab_overlap = weighted_hits / weighted_total

    # Bigram overlap (unweighted, just fraction).
    if fp.bigrams:
        ngram_hits = len(fp.bigrams & msg_bigrams)
        ngram_overlap = ngram_hits / len(fp.bigrams)
    else:
        ngram_overlap = 0.0
        ngram_hits = 0

    # First-person rate — personas often live in 1st person, and tool-
    # narration template prose is mostly third-person ("The tool response
    # indicates..."). This isn't decisive but it's a useful diagnostic.
    first_person = sum(1 for t in msg_tokens if t in {"i", "i'm", "im", "me", "my", "mine"})
    fp_rate = first_person / max(len(msg_tokens), 1)

    # Composite: 60% vocab, 30% bigram, 10% first-person rate (capped at 0.2).
    composite = 0.6 * vocab_overlap + 0.3 * ngram_overlap + 0.1 * min(fp_rate * 5, 1.0)
    composite = max(0.0, min(1.0, composite))

    marker_hits = [w for w in fp.markers if w in msg_token_set][:10]

    return composite, {
        "vocab_overlap": vocab_overlap,
        "ngram_overlap": ngram_overlap,
        "first_person_rate": fp_rate,
        "marker_hits": marker_hits,
        "ngram_hits": ngram_hits,
    }


def _read_config(db: Any, ecosystem_id: int) -> Dict[str, Any]:
    """Pull persona_scoring.* settings via the cascading config manager.

    Returns a dict with normalized defaults so callers don't have to
    handle missing keys.
    """
    defaults: Dict[str, Any] = {
        "enabled": True,
        "fingerprint": {
            "enabled": True,
            "alert_threshold": 0.15,
        },
        "embedding": {
            "enabled": True,
            "alert_threshold": 0.55,
        },
        "judge": {
            "enabled": False,
            "sample_rate": 0.01,
            "auditor_slug": "auditor",
        },
        "skip_content_classes": [
            "empty_or_tiny",
            "no_response_placeholder",
            "provider_failure",
            "runtime_error_blob",
            "tool_summary_only",
        ],
    }
    try:
        from modules.cascading_config import CascadingConfigManager
        mgr = CascadingConfigManager(db)
        configured = mgr.get_setting(ecosystem_id, "persona_scoring", default=None)
    except Exception:
        return defaults

    if not isinstance(configured, dict):
        return defaults

    merged: Dict[str, Any] = dict(defaults)
    for key, value in configured.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


# --------------------------------------------------------------------------
# Embedding similarity layer
# --------------------------------------------------------------------------

# Cache embedding vectors for agent persona text. Hash-keyed so persona
# edits invalidate, and limited in scope to the current process.
_EMBEDDING_CACHE: Dict[Tuple[int, str], Optional[Sequence[float]]] = {}
_EMBEDDING_LOCK = Lock()


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> Optional[float]:
    if not a or not b or len(a) != len(b):
        return None
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0 or nb == 0:
        return None
    return dot / (na * nb)


def _embed(db: Any, ecosystem_id: int, text: str) -> Optional[Sequence[float]]:
    """Lazy embedding via the existing memory_store machinery.

    Returns ``None`` when embeddings are disabled for this ecosystem
    (local-models mode) — caller treats that as "skip the embedding
    layer", not as an error. Also returns ``None`` on any provider error
    so the scorer stays cheap-failure.
    """
    try:
        from modules.conversations.memory_store import LaborForgeMemoryStore

        store = LaborForgeMemoryStore(db, ecosystem_id=ecosystem_id)
        if store.embedding_model in (None, "", "disabled:none"):
            return None
        return store._get_embedding(text)
    except Exception as e:
        logger.debug("Embedding for persona scorer failed (non-fatal): %s", e)
        return None


def _embed_persona_cached(db: Any, ecosystem_id: int, agent: Any) -> Optional[Sequence[float]]:
    source = _persona_source_text(agent)
    if not source:
        return None
    chash = _content_hash(source)
    agent_id = int(getattr(agent, "id", 0) or 0)
    if not agent_id:
        return None
    cache_key = (agent_id, chash)
    with _EMBEDDING_LOCK:
        if cache_key in _EMBEDDING_CACHE:
            return _EMBEDDING_CACHE[cache_key]
    vec = _embed(db, ecosystem_id, source[:8000])
    with _EMBEDDING_LOCK:
        _EMBEDDING_CACHE[cache_key] = vec
    return vec


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def score_message(
    db: Any,
    agent: Any,
    content: str,
    content_class: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
) -> Optional[PersonaScoreResult]:
    """Score one assistant message against its agent's persona.

    Returns ``None`` when scoring is fully disabled for the ecosystem
    (caller should not stamp ``persona_score`` metadata in that case).
    Returns a ``PersonaScoreResult`` with ``skipped=True`` when scoring
    is enabled but this particular message shouldn't be scored
    (too-short, error blob, etc.) — caller should still stamp the
    metadata so the skip is observable.

    Never raises; failures degrade to ``None`` or a skipped result.
    """
    if agent is None or not isinstance(content, str):
        return None

    eco_id = ecosystem_id if ecosystem_id is not None else getattr(agent, "ecosystem_id", None)
    if eco_id is None:
        # No ecosystem context = no config = use safe defaults.
        eco_id = 1

    try:
        config = _read_config(db, int(eco_id))
    except Exception:
        config = {"enabled": True, "fingerprint": {"enabled": True}, "embedding": {"enabled": True},
                  "skip_content_classes": []}

    if not config.get("enabled", True):
        return None

    result = PersonaScoreResult()

    # Skip rules: configurable list of content_classes we don't score
    # (typically error blobs and empty messages — scoring them would just
    # produce noise).
    skip_classes = set(config.get("skip_content_classes") or [])
    if content_class and content_class in skip_classes:
        result.skipped = True
        result.skip_reason = f"content_class={content_class}"
        return result

    text = content.strip()
    if len(text) < _MIN_CONTENT_LEN:
        result.skipped = True
        result.skip_reason = "too_short"
        return result

    # --- Layer 1: fingerprint --------------------------------------------
    fingerprint_cfg = config.get("fingerprint") or {}
    if fingerprint_cfg.get("enabled", True):
        try:
            fp = _extract_fingerprint(agent)
            if fp is not None:
                score, signals = _score_fingerprint(fp, text)
                result.fingerprint_score = score
                result.fingerprint_signals = signals
                fp_threshold = float(fingerprint_cfg.get("alert_threshold", 0.15))
                if score < fp_threshold:
                    result.alerts.append("fingerprint_below_threshold")
        except Exception as e:
            logger.debug("Fingerprint scoring failed (non-fatal): %s", e)

    # --- Layer 2: embedding similarity -----------------------------------
    embedding_cfg = config.get("embedding") or {}
    if embedding_cfg.get("enabled", True):
        try:
            persona_vec = _embed_persona_cached(db, int(eco_id), agent)
            if persona_vec is not None:
                msg_vec = _embed(db, int(eco_id), text[:4000])
                if msg_vec is not None:
                    cos = _cosine_similarity(persona_vec, msg_vec)
                    if cos is not None:
                        result.embedding_similarity = cos
                        emb_threshold = float(embedding_cfg.get("alert_threshold", 0.55))
                        if cos < emb_threshold:
                            result.alerts.append("embedding_below_threshold")
        except Exception as e:
            logger.debug("Embedding-similarity scoring failed (non-fatal): %s", e)

    return result


def clear_caches() -> None:
    """Reset in-process caches. Mostly a test hook."""
    with _FINGERPRINT_LOCK:
        _FINGERPRINT_CACHE.clear()
    with _EMBEDDING_LOCK:
        _EMBEDDING_CACHE.clear()


def get_fingerprint_for_debug(agent: Any) -> Optional[PersonaFingerprint]:
    """Public hook so the Auditor can inspect what a fingerprint looks like."""
    return _extract_fingerprint(agent)
