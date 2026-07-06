"""
Auditor visibility classifier + conversation-to-memory visibility ceiling.

Companion to ``modules.memory.write_classifier`` (which decides
duplicate / supersedes / contradicts / independent for dedup), this module
decides the **visibility label** for content that's about to be persisted:
``private`` / ``ecosystem`` / ``public``. It runs at the same chokepoint as
the dedup classifier (``LaborForgeMemoryStore.put``) but answers a different
question — *who should be allowed to see this?*

Two complementary mechanisms:

1. **Auditor classification** (this module's main job)
   - Cheap deterministic pre-pass: regex / pattern detection for credentials,
     PII, explicit "internal/confidential" markers. ~95% of writes resolve
     here without an LLM call.
   - Ambiguous-case LLM escalation: a single cheap LLM call to the Auditor's
     configured model (or the ecosystem's text_generation capability) for
     mid-confidence pre-pass results. Returns
     ``{visibility, confidence, redactions, reason}``.
   - Auditor can only *lower* visibility, never raise it — that's the floor.

2. **Conversation-to-memory ceiling**
   - Pure-deterministic mapping from ``Conversation.access_level`` to a max
     allowed ``AgentMemory.visibility``. Final visibility is the minimum of
     (declared, Auditor's verdict, conversation ceiling).
   - ``soft`` mode (default) records the ceiling decision in audit metadata
     so a future Auditor-approved override path can lift specific writes;
     ``hard`` mode locks the ceiling with no override.

All policy levers live in ``CascadingConfigManager.get_audit_config`` so a
tenant can tune sampling rates, ceiling mode, and classifier model without
touching code.

See ``docs/architecture/MEMORY.md`` and the audit/visibility section of
``CLAUDE.md`` for the broader context.
"""
from __future__ import annotations

import logging
import random
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Visibility level ordering
# -----------------------------------------------------------------------------

# Values mirror the ``agent_memories.visibility`` CHECK constraint. The ordering
# here defines "more restrictive < less restrictive" so we can apply min() as
# the ceiling operator: min('private','public') == 'private'.
VISIBILITY_PRIVATE = "private"
VISIBILITY_ECOSYSTEM = "ecosystem"
VISIBILITY_PUBLIC = "public"

_VISIBILITY_RANK: Dict[str, int] = {
    VISIBILITY_PRIVATE: 0,
    VISIBILITY_ECOSYSTEM: 1,
    VISIBILITY_PUBLIC: 2,
}

VALID_VISIBILITIES = frozenset(_VISIBILITY_RANK.keys())


def normalize_visibility(value: Optional[str]) -> str:
    """Coerce an arbitrary input to a valid visibility, defaulting to private."""
    if not value:
        return VISIBILITY_PRIVATE
    v = str(value).strip().lower()
    if v in _VISIBILITY_RANK:
        return v
    return VISIBILITY_PRIVATE


def visibility_min(*values: Optional[str]) -> str:
    """Return the most-restrictive of the given visibility values."""
    valid = [normalize_visibility(v) for v in values if v]
    if not valid:
        return VISIBILITY_PRIVATE
    return min(valid, key=lambda v: _VISIBILITY_RANK[v])


def visibility_within_ceiling(
    memory_visibility: Optional[str],
    ceiling: Optional[str],
) -> bool:
    """
    Return True iff ``memory_visibility`` is at-or-below the ``ceiling``.

    This is the **write-time** check: when writing a memory inside a
    conversation, the memory's declared visibility must be at-or-below
    the conversation's derived max-visibility ceiling. A memory written
    from a private conversation cannot be marked public.

    Examples (where public > ecosystem > private):
        visibility_within_ceiling("public", "private")     -> False (blocked)
        visibility_within_ceiling("private", "public")     -> True  (allowed)
        visibility_within_ceiling("ecosystem", "ecosystem")-> True

    For the **read-time** check — "is this memory authorized for
    display in this context?" — use ``visibility_satisfies_context``
    instead. The comparison direction is the inverse.

    Defaults conservative: an unrecognized memory visibility is treated
    as ``private``; a missing ceiling means "no ceiling, allow".
    """
    if not ceiling:
        return True
    m = _VISIBILITY_RANK.get(normalize_visibility(memory_visibility), 0)
    c = _VISIBILITY_RANK.get(normalize_visibility(ceiling), 0)
    return m <= c


def visibility_satisfies_context(
    memory_visibility: Optional[str],
    context_visibility: Optional[str],
) -> bool:
    """
    Return True iff ``memory_visibility`` is broad enough for ``context_visibility``.

    This is the **read-time** check: a memory may only be shown in a
    given context if its authorized audience reaches at least as far as
    the context's audience. Symmetrically opposite to
    ``visibility_within_ceiling``:

      - A private memory does NOT show on a public surface.
      - An ecosystem memory does NOT show on a public surface.
      - A public memory DOES show on the ecosystem surface (it's
        authorized for a strictly broader audience that subsumes the
        requested one).

    Examples (where public > ecosystem > private):
        visibility_satisfies_context("private",   "public")    -> False
        visibility_satisfies_context("public",    "public")    -> True
        visibility_satisfies_context("public",    "ecosystem") -> True
        visibility_satisfies_context("private",   "private")   -> True

    Defaults conservative:
      - Missing/unrecognized memory visibility -> treated as ``private``.
      - Missing context -> True (caller is responsible for any other
        gate; this helper only enforces the visibility direction).

    Historical note: the original implementation of
    ``summary_visible_in_context`` and ``_apply_visibility_ceiling``
    in modules/conversations/memory_store.py reused
    ``visibility_within_ceiling`` for read-side filtering, which had
    the direction inverted — every summary (including private and
    unstamped) passed the gate at ``/discover``. The split makes the
    semantics explicit and prevents the two directions from being
    confused at the call site.
    """
    if not context_visibility:
        return True
    m = _VISIBILITY_RANK.get(normalize_visibility(memory_visibility), 0)
    c = _VISIBILITY_RANK.get(normalize_visibility(context_visibility), 0)
    return m >= c


# -----------------------------------------------------------------------------
# Conversation-access-level -> memory-visibility ceiling
# -----------------------------------------------------------------------------

# Conversation.access_level vocabulary (from _models_core.py:988):
#   private | participants | ecosystem | authenticated | public
#
# The ceiling answers: "what is the most permissive visibility a memory
# produced inside a conversation at this access level can take?"
#
# Rationale:
#   - private / participants  -> private. Strictly conversational; no leakage
#                                into ecosystem-wide or public surfaces.
#   - ecosystem / authenticated -> ecosystem. Within-tenant only. The
#     authenticated access level means logged-in users across the ecosystem
#     can see the conversation; public discovery still must not surface it.
#   - public  -> public. Public conversations may yield public memories.
ACCESS_LEVEL_VISIBILITY_CEILING: Dict[str, str] = {
    "private": VISIBILITY_PRIVATE,
    "participants": VISIBILITY_PRIVATE,
    "ecosystem": VISIBILITY_ECOSYSTEM,
    "authenticated": VISIBILITY_ECOSYSTEM,
    "public": VISIBILITY_PUBLIC,
}


def compute_visibility_ceiling(conversation_access_level: Optional[str]) -> str:
    """
    Map a Conversation.access_level value to the max memory visibility.

    Defaults conservative (private) when the access level is unknown.
    """
    if not conversation_access_level:
        return VISIBILITY_PRIVATE
    key = str(conversation_access_level).strip().lower()
    return ACCESS_LEVEL_VISIBILITY_CEILING.get(key, VISIBILITY_PRIVATE)


@dataclass(slots=True)
class CeilingDecision:
    """Record of how a ceiling was applied to a write."""
    declared: str
    ceiling: str
    final: str
    mode: str               # 'soft' | 'hard'
    was_lowered: bool       # final < declared
    reason: Optional[str] = None


def apply_ceiling(
    *,
    declared: Optional[str],
    ceiling: Optional[str],
    mode: str = "soft",
    reason: Optional[str] = None,
) -> CeilingDecision:
    """
    Apply the conversation->memory ceiling.

    Both modes compute ``final = min(declared, ceiling)`` by default. The
    distinction between soft and hard is whether a future override path can
    lift the ceiling: ``soft`` records the decision in audit metadata for
    that purpose; ``hard`` locks it.
    """
    declared_norm = normalize_visibility(declared)
    if not ceiling:
        return CeilingDecision(
            declared=declared_norm,
            ceiling=declared_norm,
            final=declared_norm,
            mode=mode,
            was_lowered=False,
            reason=None,
        )
    ceiling_norm = normalize_visibility(ceiling)
    final = visibility_min(declared_norm, ceiling_norm)
    was_lowered = _VISIBILITY_RANK[final] < _VISIBILITY_RANK[declared_norm]
    return CeilingDecision(
        declared=declared_norm,
        ceiling=ceiling_norm,
        final=final,
        mode=mode if mode in ("soft", "hard") else "soft",
        was_lowered=was_lowered,
        reason=reason,
    )


# -----------------------------------------------------------------------------
# Classifier verdict
# -----------------------------------------------------------------------------

class ClassifierStage(str, Enum):
    """Which stage produced the verdict."""
    PREPASS_CLEAN = "prepass_clean"
    PREPASS_FLAGGED = "prepass_flagged"
    LLM_CLASSIFIED = "llm_classified"
    LLM_FAILED = "llm_failed"
    SKIPPED = "skipped"


@dataclass(slots=True)
class VisibilityClassification:
    """Auditor's verdict on a piece of content's visibility floor."""
    visibility: str                                  # the verdict (private/ecosystem/public)
    confidence: float                                # 0..1
    stage: ClassifierStage
    detectors: List[str] = field(default_factory=list)  # which signals fired
    reason: Optional[str] = None                     # short rationale
    redactions: List[Dict[str, Any]] = field(default_factory=list)  # spans to mask, if any


# -----------------------------------------------------------------------------
# Should-run gating: mode + sampling
# -----------------------------------------------------------------------------

def should_run_classifier(
    *,
    mode: str,
    importance: float,
    sampling_rate: float,
    rng: Optional[random.Random] = None,
) -> bool:
    """
    Combine the classifier-mode gate with the sampling-rate gate.

    Mode mirrors ``memory.write_classifier_mode``:
        inline          — always run (subject to sampling).
        threshold:<N>   — run only when importance >= N (subject to sampling).
        background      — defer to Celery; caller enqueues.
        disabled        — skip entirely.

    Sampling rate is applied AFTER the mode check: even in ``inline`` mode a
    tenant can sample 5% of writes to bound classifier cost.
    """
    if not mode or mode == "disabled":
        return False
    if mode == "background":
        return False
    if mode.startswith("threshold:"):
        try:
            thresh = float(mode.split(":", 1)[1])
        except ValueError:
            thresh = 0.0
        if importance < thresh:
            return False
    # Sampling rate
    try:
        rate = max(0.0, min(1.0, float(sampling_rate)))
    except (TypeError, ValueError):
        rate = 0.0
    if rate <= 0.0:
        return False
    if rate >= 1.0:
        return True
    if rng is None:
        rng = random
    return rng.random() < rate


def sampling_rate_for(
    *,
    audit_config: Dict[str, Any],
    conversation_access_level: Optional[str],
) -> float:
    """Look up the per-access-level sampling rate from audit config."""
    rates = (audit_config or {}).get("sampling_rates") or {}
    if conversation_access_level:
        key = str(conversation_access_level).strip().lower()
        if key in rates:
            return float(rates[key])
    return float(rates.get("default", 0.10))


# -----------------------------------------------------------------------------
# Deterministic pre-pass
# -----------------------------------------------------------------------------

# Patterns are deliberately conservative: false positives downgrade visibility
# to private (safe failure), so we accept some over-classification in exchange
# for keeping the LLM-escalation rate low. Each pattern records both the regex
# and the visibility floor it implies when it fires.
#
# These patterns are NOT the last line of defense — they're a cheap pre-filter
# whose job is to keep most writes out of the LLM path. Real adversarial
# content needs the LLM stage and (separately) the Guard observer.

_CREDENTIAL_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("gcp_service_key", re.compile(r"\"type\":\s*\"service_account\"")),
    ("github_pat", re.compile(r"\bghp_[A-Za-z0-9]{36}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    (
        "password_assignment",
        re.compile(r"\b(password|passwd|secret|token|api[_-]?key)\s*[:=]\s*['\"]?[^\s'\"]{6,}", re.IGNORECASE),
    ),
    ("private_key_header", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)

_PII_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    # Email is treated as sensitive by default. Tenants can over-ride via
    # the LLM stage (e.g., a public roster mention is fine) — pre-pass is
    # the conservative floor.
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # SSN-like (US) and SIN-like (Canada) — both 9-digit grouped formats.
    ("ssn_sin", re.compile(r"\b\d{3}[- ]?\d{2,3}[- ]?\d{3,4}\b")),
    # Credit card-ish (loose: 13-19 digits with separators). The LLM stage
    # arbitrates whether the surrounding context is actually a card number.
    ("credit_card_like", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
)

_EXPLICIT_MARKER_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    # Explicit "do not share" markers in the content itself.
    (
        "confidential_marker",
        re.compile(
            r"\b(confidential|do not share|internal[ -]only|proprietary|restricted|classified)\b",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(slots=True)
class _PrepassResult:
    detectors: List[str]
    redactions: List[Dict[str, Any]]
    suggested_visibility: Optional[str]   # None means "no opinion"
    confidence: float                     # 0..1


def _run_prepass(content: str) -> _PrepassResult:
    """
    Run the deterministic pre-pass over content.

    Returns:
        - detectors: list of pattern names that fired
        - redactions: list of {span_start, span_end, kind} for masking
        - suggested_visibility: 'private' if any high-confidence pattern fired,
                                None otherwise (means "ask the LLM or default")
        - confidence: 0..1; 1.0 only when a high-confidence pattern fires
    """
    detectors: List[str] = []
    redactions: List[Dict[str, Any]] = []
    sensitive_hit = False
    explicit_hit = False

    if not content:
        return _PrepassResult([], [], None, 0.0)

    for name, pat in _CREDENTIAL_PATTERNS:
        for m in pat.finditer(content):
            detectors.append(f"credential:{name}")
            redactions.append({
                "kind": f"credential:{name}",
                "span_start": m.start(),
                "span_end": m.end(),
            })
            sensitive_hit = True
            # Don't break — collect all spans for redaction metadata.
        # But cap detectors per type at 5 to avoid pathological strings.
        if sum(1 for d in detectors if d.startswith(f"credential:{name}")) >= 5:
            break

    for name, pat in _PII_PATTERNS:
        count = 0
        for m in pat.finditer(content):
            count += 1
            if count > 5:
                break
            detectors.append(f"pii:{name}")
            redactions.append({
                "kind": f"pii:{name}",
                "span_start": m.start(),
                "span_end": m.end(),
            })
            sensitive_hit = True

    for name, pat in _EXPLICIT_MARKER_PATTERNS:
        if pat.search(content):
            detectors.append(f"marker:{name}")
            explicit_hit = True

    if sensitive_hit or explicit_hit:
        # Credentials + explicit markers are high-confidence private signals;
        # raw PII is also conservative-private at the pre-pass layer.
        return _PrepassResult(
            detectors=detectors,
            redactions=redactions,
            suggested_visibility=VISIBILITY_PRIVATE,
            confidence=0.95 if any(d.startswith("credential:") for d in detectors) else 0.80,
        )

    return _PrepassResult(detectors=[], redactions=[], suggested_visibility=None, confidence=0.0)


# -----------------------------------------------------------------------------
# LLM escalation
# -----------------------------------------------------------------------------

_LLM_PROMPT = """\
You are the Auditor agent classifying the VISIBILITY FLOOR of a content fragment
that's about to be persisted in a multi-tenant agent platform. Decide the most
permissive visibility this content may safely take.

Return STRICT JSON, no prose:
{{
  "visibility": "private" | "ecosystem" | "public",
  "confidence": <float 0..1>,
  "reason": "<one short sentence>"
}}

Rules:
- "private": content contains tenant-internal facts, named individuals in
  non-public roles, credentials, PII not already public, or operational
  details that should stay within the originating context.
- "ecosystem": content is safe within the tenant workspace (members can see
  it) but should not appear on public discovery. Default for ambiguous
  tenant-context content.
- "public": content is genuinely safe for the public discovery surface —
  documented public facts, community history, persona exemplars, generic
  knowledge. NEVER pick public for anything that could identify a specific
  user, tenant operation, or internal process.

CONTEXT:
  conversation_access_level: {access_level}
  source_agent_slug: {agent_slug}
  memory_type: {memory_type}

CONTENT:
\"\"\"
{content}
\"\"\"

Respond with JSON only."""


def _parse_classifier_json(raw: str) -> Optional[Dict[str, Any]]:
    """Backwards-compatible shim around the shared classifier-JSON helper.

    Fail mode is FAIL_CLOSED because the caller substitutes
    ``visibility=PRIVATE`` on parse failure — the most-restrictive
    default when we cannot make the policy call.
    """
    from modules.utils.classifier_json import (
        FailMode,
        extract_classifier_json,
    )

    result = extract_classifier_json(
        raw, source="visibility.classifier", fail_mode=FailMode.FAIL_CLOSED
    )
    if not result.ok or not isinstance(result.data, dict):
        return None
    return result.data


def _resolve_classifier_model(
    db: Session,
    *,
    ecosystem_id: int,
    classifier_model_override: Optional[str],
) -> Tuple[Optional[str], Optional[str]]:
    """Return (provider, model_name) for the classifier LLM call."""
    if classifier_model_override and ":" in classifier_model_override:
        provider, model = classifier_model_override.split(":", 1)
        return provider, model

    # Fall back to the ecosystem's text_generation capability — same pattern
    # the write classifier uses.
    try:
        from modules.cascading_config import CascadingConfigManager
        mgr = CascadingConfigManager(db)
        model_config = mgr.get_default_model_config(
            ecosystem_id=ecosystem_id, capability="text_generation",
        ) or {}
        return model_config.get("provider"), model_config.get("model")
    except Exception:
        return None, None


def _classify_llm(
    db: Session,
    *,
    ecosystem_id: int,
    content: str,
    memory_type: Optional[str],
    conversation_access_level: Optional[str],
    source_agent_slug: Optional[str],
    classifier_model_override: Optional[str],
    prepass_detectors: List[str],
) -> VisibilityClassification:
    """Single-shot LLM classification for ambiguous content."""
    try:
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.litellm_cost_callback import call_context

        provider, model_name = _resolve_classifier_model(
            db,
            ecosystem_id=ecosystem_id,
            classifier_model_override=classifier_model_override,
        )
        if not (provider and model_name):
            raise RuntimeError(
                f"No classifier model configured for ecosystem {ecosystem_id}"
            )

        mgr = CascadingConfigManager(db)
        cfg = mgr.get_all_settings_for_ecosystem(ecosystem_id) or {}
        client = get_llm_client(provider=provider, cfg=cfg, ecosystem_id=ecosystem_id)
        llm = client.to_langchain_model(model=model_name, temperature=0)

        prompt = _LLM_PROMPT.format(
            access_level=conversation_access_level or "(unknown)",
            agent_slug=source_agent_slug or "(unknown)",
            memory_type=memory_type or "(unspecified)",
            content=(content or "")[:1200],
        )
        # Tag with operation="visibility.classifier" so the litellm
        # callback bridges operation -> task_id and the resulting row
        # passes the cost.attribution_quality integrity check.
        with call_context(
            ecosystem_id=ecosystem_id,
            operation="visibility.classifier",
        ):
            response = llm.invoke([
                {"role": "system", "content": "You are the Auditor. Output only valid JSON."},
                {"role": "user", "content": prompt},
            ])
        raw = getattr(response, "content", "") or ""
    except Exception as exc:
        logger.debug("Visibility classifier LLM call failed: %s", exc)
        # Fail closed: when in doubt, classify private.
        return VisibilityClassification(
            visibility=VISIBILITY_PRIVATE,
            confidence=0.0,
            stage=ClassifierStage.LLM_FAILED,
            detectors=list(prepass_detectors),
            reason=f"llm_error:{type(exc).__name__}",
        )

    parsed = _parse_classifier_json(raw)
    if not parsed or "visibility" not in parsed:
        return VisibilityClassification(
            visibility=VISIBILITY_PRIVATE,
            confidence=0.0,
            stage=ClassifierStage.LLM_FAILED,
            detectors=list(prepass_detectors),
            reason="unparseable_llm_output",
        )

    visibility = normalize_visibility(parsed.get("visibility"))
    confidence = 0.0
    try:
        confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.0))))
    except (TypeError, ValueError):
        pass

    return VisibilityClassification(
        visibility=visibility,
        confidence=confidence,
        stage=ClassifierStage.LLM_CLASSIFIED,
        detectors=list(prepass_detectors),
        reason=str(parsed.get("reason", ""))[:200] or None,
    )


# -----------------------------------------------------------------------------
# Public entry point
# -----------------------------------------------------------------------------

def classify_visibility(
    db: Session,
    *,
    ecosystem_id: int,
    content: str,
    audit_config: Optional[Dict[str, Any]] = None,
    importance: float = 0.5,
    memory_type: Optional[str] = None,
    conversation_access_level: Optional[str] = None,
    source_agent_slug: Optional[str] = None,
    rng: Optional[random.Random] = None,
) -> Optional[VisibilityClassification]:
    """
    Run the Auditor visibility classifier over content.

    Returns None when the classifier is disabled or sampled-out — callers
    should treat None as "no Auditor opinion; use declared + ceiling".

    When a verdict is returned, callers should treat it as the visibility
    FLOOR (Auditor can lower, never raise) and combine with the declared
    visibility + ceiling via ``visibility_min(...)``.

    The deterministic pre-pass runs unconditionally when the classifier is
    enabled — it's the cheap path. The LLM stage runs only when the pre-pass
    is clean AND ``llm_escalation_enabled`` is True.
    """
    if audit_config is None:
        try:
            from modules.cascading_config import CascadingConfigManager
            audit_config = CascadingConfigManager(db).get_audit_config(ecosystem_id)
        except Exception as exc:
            logger.debug("get_audit_config failed; using conservative defaults: %s", exc)
            audit_config = {
                "classifier_mode": "threshold:0.6",
                "deterministic_prepass_enabled": True,
                "llm_escalation_enabled": False,
                "classifier_model": None,
            }

    mode = str(audit_config.get("classifier_mode") or "disabled")
    rate = sampling_rate_for(
        audit_config=audit_config,
        conversation_access_level=conversation_access_level,
    )
    if not should_run_classifier(
        mode=mode, importance=importance, sampling_rate=rate, rng=rng,
    ):
        return None

    prepass_enabled = bool(audit_config.get("deterministic_prepass_enabled", True))
    llm_enabled = bool(audit_config.get("llm_escalation_enabled", True))

    prepass = (
        _run_prepass(content) if prepass_enabled
        else _PrepassResult([], [], None, 0.0)
    )

    if prepass.suggested_visibility is not None:
        # Pre-pass fired — no need for LLM, this is the high-confidence floor.
        return VisibilityClassification(
            visibility=prepass.suggested_visibility,
            confidence=prepass.confidence,
            stage=ClassifierStage.PREPASS_FLAGGED,
            detectors=prepass.detectors,
            redactions=prepass.redactions,
            reason="deterministic_prepass_flagged",
        )

    if not llm_enabled:
        # Pre-pass clean and LLM disabled — no opinion. Caller falls back to
        # declared + ceiling.
        return VisibilityClassification(
            visibility=VISIBILITY_PUBLIC,   # "no restriction signal"
            confidence=0.0,
            stage=ClassifierStage.PREPASS_CLEAN,
            detectors=[],
            reason="prepass_clean_no_llm",
        )

    return _classify_llm(
        db,
        ecosystem_id=ecosystem_id,
        content=content,
        memory_type=memory_type,
        conversation_access_level=conversation_access_level,
        source_agent_slug=source_agent_slug,
        classifier_model_override=audit_config.get("classifier_model"),
        prepass_detectors=prepass.detectors,
    )


# -----------------------------------------------------------------------------
# Convenience: end-to-end resolve
# -----------------------------------------------------------------------------

@dataclass(slots=True)
class VisibilityResolution:
    """The full chain of decisions for a single write."""
    final: str
    declared: str
    ceiling: Optional[str]
    auditor_floor: Optional[str]
    ceiling_mode: str
    classifier: Optional[VisibilityClassification]
    ceiling_decision: Optional[CeilingDecision]

    def to_audit_metadata(self) -> Dict[str, Any]:
        """Serializable dict for storage in agent_memories.structured_data.audit."""
        meta: Dict[str, Any] = {
            "final_visibility": self.final,
            "declared_visibility": self.declared,
            "ceiling": self.ceiling,
            "ceiling_mode": self.ceiling_mode,
        }
        if self.classifier:
            meta["classifier"] = {
                "visibility": self.classifier.visibility,
                "confidence": round(self.classifier.confidence, 3),
                "stage": self.classifier.stage.value,
                "detectors": list(self.classifier.detectors),
                "reason": self.classifier.reason,
            }
            if self.classifier.redactions:
                meta["classifier"]["redactions"] = list(self.classifier.redactions)
        if self.ceiling_decision and self.ceiling_decision.was_lowered:
            meta["ceiling_applied"] = {
                "from": self.ceiling_decision.declared,
                "to": self.ceiling_decision.final,
                "via": self.ceiling_decision.ceiling,
                "mode": self.ceiling_decision.mode,
            }
        return meta


def derive_visibility_for_subject(
    db: Session,
    *,
    subject_type: str,
    subject_id: int,
) -> Optional[str]:
    """
    Derive a visibility ceiling from a Summary's polymorphic subject.

    The "source -> derivative" ceiling: a summary of a conversation inherits
    the conversation's access-level ceiling. A summary of an ecosystem-scoped
    workflow inherits ecosystem; a summary of a private task stays private.

    Returns None when the subject type isn't a kind whose visibility we
    can derive — callers should default to ``VISIBILITY_PRIVATE`` in that
    case.
    """
    if not subject_type or not subject_id:
        return None
    st = str(subject_type).strip().lower()
    try:
        if st == "conversation":
            from modules.models import Conversation
            conv = db.query(Conversation).filter(Conversation.id == subject_id).first()
            if conv is None:
                return None
            return compute_visibility_ceiling(conv.access_level)
        if st == "workflow":
            # Workflow executions live inside an ecosystem; treat as ecosystem
            # by default unless the workflow definition is public.
            return VISIBILITY_ECOSYSTEM
        if st == "task":
            # Tasks are operational; never auto-public.
            return VISIBILITY_PRIVATE
        if st == "agent":
            # Agent profile summaries can ride on the agent's access_level.
            from modules.models import Agent
            agent = db.query(Agent).filter(Agent.id == subject_id).first()
            if agent is None or not agent.access_level:
                return None
            # Agent.access_level vocabulary differs from Conversation's, but
            # the ceiling derivation is the same shape — public lifts public,
            # authenticated/members lift ecosystem, anything else stays
            # private. Map and reuse compute_visibility_ceiling-compatible
            # tokens.
            al = str(agent.access_level).strip().lower()
            if al == "public":
                return VISIBILITY_PUBLIC
            if al in ("authenticated", "members"):
                return VISIBILITY_ECOSYSTEM
            return VISIBILITY_PRIVATE
        if st in ("document", "content"):
            # Content has its own access_level; use it via the same ceiling.
            from modules.models import Content
            c = db.query(Content).filter(Content.id == subject_id).first()
            if c is None or not getattr(c, "access_level", None):
                return None
            al = str(c.access_level).strip().lower()
            if al == "public":
                return VISIBILITY_PUBLIC
            if al in ("authenticated", "members"):
                return VISIBILITY_ECOSYSTEM
            return VISIBILITY_PRIVATE
    except Exception:
        # Subject lookup is best-effort — caller defaults to private on None.
        return None
    return None


def summary_visibility(summary) -> str:
    """
    Read the visibility stamp off a Summary instance.

    Today the visibility lives under ``extended_data.audit.final_visibility``
    (no first-class column yet). This helper centralizes the read so we can
    move the field to a real column in a follow-up migration without
    chasing every call site.

    Defaults conservative: a summary without an audit stamp is treated as
    ``private``. That means newly-created summaries on this branch get a
    stamp immediately; legacy summaries created before this rollout default
    to private until they're rewritten — which is the safe direction of
    drift.
    """
    if summary is None:
        return VISIBILITY_PRIVATE
    extended = getattr(summary, "extended_data", None)
    if not isinstance(extended, dict):
        return VISIBILITY_PRIVATE
    audit = extended.get("audit")
    if not isinstance(audit, dict):
        return VISIBILITY_PRIVATE
    return normalize_visibility(audit.get("final_visibility"))


def summary_visible_in_context(
    summary,
    *,
    context_access_level: Optional[str] = None,
    context_visibility: Optional[str] = None,
) -> bool:
    """
    Decide whether a Summary instance may be surfaced in a given context.

    Pass exactly one of:
        context_access_level: a Conversation.access_level value
            (e.g. "public", "authenticated"). Used by surfaces that already
            track access_level — translated to a visibility ceiling internally.
        context_visibility: a direct visibility value
            ("public", "ecosystem", "private"). Used by surfaces (like
            `/discover`) that conceptually have a fixed visibility tier
            rather than a conversation.

    Returns True iff the summary's stamped visibility is broad enough
    for the requesting context — i.e., a private/ecosystem summary is
    NOT shown on a public surface, but a public summary IS shown on
    the ecosystem surface (a strictly broader authorization subsumes
    a narrower request).

    Default (no context) admits the summary — caller is responsible
    for any other filtering.

    Bug history: this previously used ``visibility_within_ceiling``
    which has the comparison direction inverted (correct for
    write-time ceiling checks, wrong for read-time satisfies checks).
    The result was that every Summary — including private and
    unstamped — passed the gate at ``/discover``. Now uses
    ``visibility_satisfies_context`` which encodes the correct
    direction. See that helper for the full semantics + examples.
    """
    target: Optional[str] = None
    if context_visibility is not None:
        target = normalize_visibility(context_visibility)
    elif context_access_level is not None:
        target = compute_visibility_ceiling(context_access_level)
    return visibility_satisfies_context(summary_visibility(summary), target)


def apply_summary_visibility(
    db: Session,
    summary,  # modules.models.Summary instance
    *,
    audit_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Stamp visibility metadata onto a Summary row's ``extended_data.audit``.

    Source -> derivative ceiling: the summary's visibility is bounded by the
    visibility of its polymorphic subject (conversation/agent/content/etc.).
    Today Summary has no first-class ``visibility`` column, so the ceiling is
    persisted under ``extended_data.audit`` and read-side enforcement happens
    in the surfaces that publish summaries (e.g. /discover).

    Returns the audit metadata dict written to the row. Caller is responsible
    for committing the session.
    """
    if audit_config is None:
        try:
            from modules.cascading_config import CascadingConfigManager
            audit_config = CascadingConfigManager(db).get_audit_config(
                summary.ecosystem_id
            )
        except Exception:
            audit_config = {}

    ceiling = derive_visibility_for_subject(
        db,
        subject_type=summary.subject_type,
        subject_id=summary.subject_id,
    )
    ceiling_mode = str(audit_config.get("ceiling_mode") or "soft")

    # Default to private when we can't derive — fail-closed.
    final = ceiling or VISIBILITY_PRIVATE

    audit_meta: Dict[str, Any] = {
        "final_visibility": final,
        "derived_from": {
            "subject_type": summary.subject_type,
            "subject_id": summary.subject_id,
            "ceiling": ceiling,
        },
        "ceiling_mode": ceiling_mode,
    }

    existing = (
        dict(summary.extended_data) if isinstance(summary.extended_data, dict) else {}
    )
    existing["audit"] = audit_meta
    summary.extended_data = existing
    return audit_meta


def resolve_visibility(
    db: Session,
    *,
    ecosystem_id: int,
    content: str,
    declared_visibility: Optional[str] = None,
    conversation_access_level: Optional[str] = None,
    importance: float = 0.5,
    memory_type: Optional[str] = None,
    source_agent_slug: Optional[str] = None,
    audit_config: Optional[Dict[str, Any]] = None,
    rng: Optional[random.Random] = None,
) -> VisibilityResolution:
    """
    End-to-end resolve: declared + Auditor floor + conversation ceiling -> final.

    This is the function callers (memory store, summarizer) should use.
    """
    if audit_config is None:
        try:
            from modules.cascading_config import CascadingConfigManager
            audit_config = CascadingConfigManager(db).get_audit_config(ecosystem_id)
        except Exception:
            audit_config = {}

    ceiling_mode = str(audit_config.get("ceiling_mode") or "soft")
    declared_norm = normalize_visibility(declared_visibility)

    classifier_result = classify_visibility(
        db,
        ecosystem_id=ecosystem_id,
        content=content,
        audit_config=audit_config,
        importance=importance,
        memory_type=memory_type,
        conversation_access_level=conversation_access_level,
        source_agent_slug=source_agent_slug,
        rng=rng,
    )

    # Auditor floor: lowest visibility implied by the classifier verdict.
    # When the classifier is sampled-out (None) or pre-pass-clean with LLM
    # disabled, treat it as "no opinion" — don't lower visibility.
    auditor_floor: Optional[str] = None
    if classifier_result is not None:
        if classifier_result.stage in (
            ClassifierStage.PREPASS_FLAGGED,
            ClassifierStage.LLM_CLASSIFIED,
            ClassifierStage.LLM_FAILED,
        ):
            auditor_floor = classifier_result.visibility

    ceiling = (
        compute_visibility_ceiling(conversation_access_level)
        if conversation_access_level
        else None
    )

    # First apply Auditor floor (only LOWERS).
    after_auditor = (
        visibility_min(declared_norm, auditor_floor)
        if auditor_floor is not None
        else declared_norm
    )

    # Then apply conversation ceiling.
    ceiling_decision = apply_ceiling(
        declared=after_auditor,
        ceiling=ceiling,
        mode=ceiling_mode,
        reason="conversation_access_level_ceiling",
    )

    return VisibilityResolution(
        final=ceiling_decision.final,
        declared=declared_norm,
        ceiling=ceiling,
        auditor_floor=auditor_floor,
        ceiling_mode=ceiling_mode,
        classifier=classifier_result,
        ceiling_decision=ceiling_decision,
    )


# -----------------------------------------------------------------------------
# Auto-stamp Summary visibility via a SQLAlchemy Session before_flush event.
# -----------------------------------------------------------------------------
# Summary rows are created from at least 10 different code paths
# (modules/api/internal_content.py, internal_summaries.py, content.py,
# mcp_servers/content/server.py, workflows/helpers.py, workflows/helpers/
# summarization.py, services/summary_dedupe_service.py,
# services/report_generation_service.py, seeding/post_seed_content_audit.py,
# conversations/context_reset.py). Wiring ``apply_summary_visibility`` into
# each call site is error-prone — and our first attempt covered only one of
# the ten, so the auto-summarization task path silently shipped unstamped
# summaries to ``/discover`` for the entire 14:08–14:14 window after a
# fresh reset, which the read-side gate (correctly) then dropped from
# public listings.
#
# Centralizing the stamp in a Session ``before_flush`` event means every
# Summary insert/update routes through the same hook regardless of caller,
# and the hook can be removed in one place if a write deliberately wants
# to opt out (we'd add a sentinel attribute to skip).
# -----------------------------------------------------------------------------

def _is_summary_subject_changed(session, obj) -> bool:
    """Return True iff this Summary's subject_type/subject_id is new or modified.

    The visibility derivation only depends on the polymorphic subject, so
    re-running it when other fields change (title, status, key_points, etc.)
    would be wasted work. SQLAlchemy's history API lets us check cheaply.
    """
    try:
        from sqlalchemy import inspect as _sa_inspect
        state = _sa_inspect(obj)
        for attr_name in ("subject_type", "subject_id"):
            attr_state = state.attrs[attr_name]
            if attr_state.history.has_changes():
                return True
        return False
    except Exception:
        # If introspection fails, default to re-running the hook — the cost
        # is a single visibility derivation, not a regression.
        return True


def _install_summary_visibility_listener() -> None:
    """Register the Session before_flush listener exactly once."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session as _OrmSession

    # Idempotency guard: tests, REPL reloads, and Celery workers can import
    # this module multiple times. We attach a sentinel on the event listener
    # function and skip re-registration.
    sentinel_name = "_laborforge_summary_visibility_listener_installed"
    if getattr(_install_summary_visibility_listener, sentinel_name, False):
        return

    @event.listens_for(_OrmSession, "before_flush")
    def _stamp_summary_visibility_on_flush(session, flush_context, instances):
        """Auto-stamp Summary.extended_data.audit on every insert/update.

        Runs inside the existing flush — no extra commit needed. Failures
        are debug-logged and non-fatal: a missing audit stamp falls back
        to the conservative ``private`` default in ``summary_visibility()``
        on the read side, which is the safe direction of drift.
        """
        try:
            from modules.models import Summary
        except Exception:
            return

        # New inserts: always stamp.
        for obj in session.new:
            if not isinstance(obj, Summary):
                continue
            try:
                apply_summary_visibility(session, obj)
            except Exception as exc:
                logger.debug(
                    "Summary visibility before_flush (insert) skipped: %s",
                    exc,
                )

        # Updates: only re-stamp if the subject changed. Title/status/tag
        # edits keep the existing stamp.
        for obj in session.dirty:
            if not isinstance(obj, Summary):
                continue
            if not _is_summary_subject_changed(session, obj):
                continue
            try:
                apply_summary_visibility(session, obj)
            except Exception as exc:
                logger.debug(
                    "Summary visibility before_flush (update) skipped: %s",
                    exc,
                )

    setattr(_install_summary_visibility_listener, sentinel_name, True)


# Side-effect registration. Importing this module is sufficient to wire the
# auto-stamp; runtime/api.py imports the module at startup specifically for
# this side effect (see the docstring at the top of this file).
_install_summary_visibility_listener()
