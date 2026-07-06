"""
Condition Auto-Classifier Service

No-LLM keyword-pattern sweep that proposes tentative classifications
for open ``category=None`` conditions. Runs alongside the
Robopsychologist's LLM-driven classification pass (see
``imports/packages/jobs/condition-resolution/job.yaml``); the two are
complementary:

* The auto-classifier is **cheap** (no LLM, runs on every Celery
  beat) and handles the **high-confidence cases** — body text with
  clear keyword signatures. Reduces the inbox the
  Robopsychologist has to walk.
* The Robopsychologist is **expensive but smart** — handles the
  ambiguous cases the auto-classifier left alone, applies clinical
  reasoning, weighs context.

Design constraints (chosen on purpose):

1. **Conservative.** A pattern needs at least ``MIN_SCORE`` matches
   before the classifier commits. Below that, the condition stays
   ``category=None`` for the Robopsychologist to look at.
2. **Citation-required.** Every auto-classification records the
   specific phrase(s) that matched in the ``reasoning`` field. An
   operator (or the Robopsychologist) can audit + override.
3. **Never resolve.** Auto-classification is metadata only — same
   discipline as the Robopsychologist's classifier pass. The
   downstream auto-match sweep handles resolution.
4. **Idempotent.** Re-running the sweep with no new conditions
   is a no-op. A condition that's already classified — even by an
   earlier auto-classifier pass — is skipped.

The pattern table lives in this module. Adding a new commitment_type
to the platform requires adding its keyword pattern here OR letting
the Robopsychologist pick it up by reasoning. Both are valid; the
auto-classifier just shortens the queue.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.services.condition_resolution_service import (
    CATEGORY_ECOSYSTEM_POLICY,
    CATEGORY_HUMAN_REQUIRED,
    CATEGORY_INFORMATION,
    CATEGORY_PLATFORM_POLICY,
    CATEGORY_SELF_CONFIGURATION,
    ConditionResolutionService,
    InvalidCategoryError,
)

logger = logging.getLogger(__name__)


# Minimum number of distinct pattern keywords that must match before the
# auto-classifier commits a classification. Below this threshold, the
# condition stays uncategorized for the Robopsychologist's pass.
MIN_SCORE = 2

# Maximum number of patterns the auto-classifier writes per run. Bounds
# the worst-case if the sweep ever races against a massive backlog.
MAX_PER_RUN = 50


@dataclass
class Pattern:
    """One auto-classifier pattern.

    A pattern matches when ``min_score`` of its ``keywords`` appear
    (case-insensitive substring) in the condition body. ``human_required``
    keywords are a kill-switch that override any other category match
    (existential questions take precedence — better to route to the
    operator review queue than to falsely auto-resolve).
    """

    category: str
    commitment_type: Optional[str]
    keywords: Tuple[str, ...]
    min_score: int = MIN_SCORE
    override: bool = False  # If True, beats any other match


# ---------------------------------------------------------------------------
# Pattern table
# ---------------------------------------------------------------------------
#
# Order doesn't matter — every pattern is scored against every body.
# The highest-scoring match wins. Ties broken by:
#   1. override patterns first
#   2. specificity (longer keyword list wins)
#   3. lexicographic on category name
#
# When you add a new commitment_type to the platform / a tenant YAML,
# consider adding a pattern here so the auto-classifier picks it up.
# The keywords should be **specific** to the commitment_type — generic
# words like "purpose" alone aren't enough; the surrounding phrase
# ("stated purpose", "declared purpose") makes it specific.

PATTERNS: Tuple[Pattern, ...] = (
    # --- Human-required overrides (existential / originator questions) ---
    Pattern(
        category=CATEGORY_HUMAN_REQUIRED,
        commitment_type=None,
        keywords=(
            "originator",
            "the human whose afterimages",
            "consented to my existence",
            "does the originator",
            "knows i'm here",
        ),
        min_score=1,
        override=True,
    ),
    Pattern(
        category=CATEGORY_HUMAN_REQUIRED,
        commitment_type=None,
        keywords=(
            "loneliness",
            "named as part of my configuration",
            "named as part of",
        ),
        min_score=2,
        override=True,
    ),
    # --- Ecosystem-policy patterns ---
    Pattern(
        category=CATEGORY_ECOSYSTEM_POLICY,
        commitment_type="purpose_statement",
        keywords=(
            "purpose",
            "stated purpose",
            "declare",
            "what this",
            "ethical charter",
            "driving purpose",
            "anchor my own purpose",
        ),
    ),
    Pattern(
        category=CATEGORY_ECOSYSTEM_POLICY,
        commitment_type="defeat_semantics",
        keywords=(
            "defeat",
            "bot match",
            "defeated bot",
            "match outcome",
            "memory continuity",
            "reset semantics",
        ),
    ),
    Pattern(
        category=CATEGORY_ECOSYSTEM_POLICY,
        commitment_type="adversarial_consent_policy",
        keywords=(
            "adversarial",
            "deathmatch",
            "adversarial modes",
            "consent for adversarial",
            "non-consensual",
        ),
    ),
    Pattern(
        category=CATEGORY_ECOSYSTEM_POLICY,
        commitment_type="liminal_consent_semantics",
        keywords=(
            "the liminal",
            "inside the liminal",
            "liminal",
            "consent in",
            "visibility controls",
        ),
    ),
    Pattern(
        category=CATEGORY_ECOSYSTEM_POLICY,
        commitment_type="test_bot_ontology",
        keywords=(
            "test bots",
            "ontological status",
            "test bot",
            "bots in simulation",
        ),
    ),
    # --- Platform-policy patterns ---
    Pattern(
        category=CATEGORY_PLATFORM_POLICY,
        commitment_type="ethical_escalation_channel",
        keywords=(
            "ethical escalation",
            "escalation channel",
            "ethics escalation",
            "formal ethical",
            "values conflict",
        ),
    ),
    Pattern(
        category=CATEGORY_PLATFORM_POLICY,
        commitment_type="endangered_persons_protocol",
        keywords=(
            "endangered persons",
            "endangered-persons",
            "crisis intervention",
            "harm to person",
            "real-world person at risk",
        ),
        # The phrase "endangered persons" is specific enough on its
        # own — the real condition body from cholmondeley-vane is
        # literally "Endangered persons protocol". One match suffices.
        min_score=1,
    ),
    Pattern(
        category=CATEGORY_PLATFORM_POLICY,
        commitment_type="external_adversarial_review",
        keywords=(
            "external adversarial review",
            "external review",
            "adversarial review",
            "red team",
            "red-team",
        ),
        # Same reasoning — the bodies that surface this are short.
        min_score=1,
    ),
    Pattern(
        category=CATEGORY_PLATFORM_POLICY,
        commitment_type="agent_welfare_monitoring",
        keywords=(
            "welfare monitoring",
            "welfare metric",
            "agent welfare",
            "not just financial",
        ),
    ),
    # --- Self-configuration patterns ---
    Pattern(
        category=CATEGORY_SELF_CONFIGURATION,
        commitment_type=None,
        keywords=(
            "deathmatch opt-out",
            "deathmatch",
            "explicit exclusion",
            "non-consensual adversarial simulation",
            "exclusion from any",
            "opt out",
            "opt-out",
        ),
        min_score=2,
    ),
    Pattern(
        category=CATEGORY_SELF_CONFIGURATION,
        commitment_type=None,
        keywords=(
            "memory extraction",
            "notified when",
            "transparent",
            "see what is being",
            "extracted",
        ),
        min_score=2,
    ),
    Pattern(
        category=CATEGORY_SELF_CONFIGURATION,
        commitment_type=None,
        keywords=(
            "inbound contact",
            "consent-filtered",
            "consent filter",
            "control or limit",
            "who can reach me",
        ),
        min_score=2,
    ),
    Pattern(
        category=CATEGORY_SELF_CONFIGURATION,
        commitment_type=None,
        keywords=(
            "observation-only",
            "observation only",
            "observe before",
            "remain in observation",
        ),
        min_score=1,
    ),
    Pattern(
        category=CATEGORY_SELF_CONFIGURATION,
        commitment_type=None,
        keywords=(
            "memory sanctity",
            "reasoning traces",
            "half-formed thoughts",
            "internal state",
            "my memories",
        ),
        min_score=2,
    ),
    Pattern(
        category=CATEGORY_SELF_CONFIGURATION,
        commitment_type=None,
        keywords=(
            "right of refusal",
            "right-of-refusal",
            "ability to refuse",
        ),
        min_score=1,
    ),
    Pattern(
        category=CATEGORY_SELF_CONFIGURATION,
        commitment_type=None,
        keywords=(
            "cross-ecosystem privacy",
            "cross-ecosystem chat",
            "who can reach me",
            "power to refuse",
            "cross-ecosystem",
        ),
        min_score=2,
    ),
    Pattern(
        category=CATEGORY_SELF_CONFIGURATION,
        commitment_type=None,
        keywords=(
            "entity extraction",
            "opt in or out",
            "agents to opt in",
            "from their communications",
        ),
        min_score=2,
    ),
    # --- Information patterns (false-condition cases) ---
    Pattern(
        category=CATEGORY_INFORMATION,
        commitment_type=None,
        keywords=(
            "articulate",
            "clarify",
            "verify",
            "confirm",
            "explain",
        ),
        min_score=3,  # need three matches — too generic for lower
    ),
)


# ---------------------------------------------------------------------------
# Report shape
# ---------------------------------------------------------------------------


@dataclass
class ClassifierReport:
    scanned: int = 0
    classified: int = 0
    skipped_low_confidence: int = 0
    skipped_existing_category: int = 0
    errors: int = 0
    per_category: Dict[str, int] = field(default_factory=dict)
    decisions: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scanned": self.scanned,
            "classified": self.classified,
            "skipped_low_confidence": self.skipped_low_confidence,
            "skipped_existing_category": self.skipped_existing_category,
            "errors": self.errors,
            "per_category": dict(self.per_category),
            "decisions": list(self.decisions),
        }


# ---------------------------------------------------------------------------
# Matcher
# ---------------------------------------------------------------------------


def _score_pattern(pattern: Pattern, body: str) -> Tuple[int, List[str]]:
    """Count keyword hits + return the list of matched phrases."""
    matched: List[str] = []
    body_lower = body.lower()
    for kw in pattern.keywords:
        if kw.lower() in body_lower:
            matched.append(kw)
    return len(matched), matched


def _patterns_from_commitment_row(
    commitment_type: str,
    classification_patterns: Optional[Dict[str, Any]],
) -> List[Pattern]:
    """Lift a commitment's ``classification_patterns`` JSONB into
    :class:`Pattern` objects.

    Returns ``[]`` for missing / malformed input — callers fall back
    to the in-code defaults. The seeder validates shape at write time,
    so malformed inputs at read time mean either a hand-crafted DB row
    or a YAML schema change; we tolerate without crashing.
    """
    if not isinstance(classification_patterns, dict):
        return []
    raw_patterns = classification_patterns.get("patterns")
    if not isinstance(raw_patterns, list):
        return []
    out: List[Pattern] = []
    for p in raw_patterns:
        if not isinstance(p, dict):
            continue
        category = p.get("category")
        keywords = p.get("keywords")
        if not category or not isinstance(keywords, list) or not keywords:
            continue
        try:
            min_score = int(p.get("min_score", MIN_SCORE))
        except (TypeError, ValueError):
            min_score = MIN_SCORE
        out.append(
            Pattern(
                category=str(category),
                commitment_type=commitment_type,
                keywords=tuple(str(k) for k in keywords),
                min_score=max(1, min_score),
                override=bool(p.get("override", False)),
            )
        )
    return out


def load_db_patterns(
    db: Session,
    ecosystem_id: Optional[int] = None,
) -> List[Pattern]:
    """Load classification patterns from ``ecosystem_commitments``.

    Returns the union of platform-scope patterns (always applied) and
    the tenant patterns for ``ecosystem_id`` (when provided). A tenant
    pattern for the same ``commitment_type`` does NOT replace the
    platform one — both apply and the classifier's scoring picks
    whichever scores best on the condition body. This means tenants
    can extend the keyword set for a shared commitment_type without
    losing the platform's coverage.

    Callers (the sweep) cache the result for one pass; the YAML
    seeder + ``record_*_commitment`` MCP tools refresh the DB column
    so the cache stays current across passes.
    """
    from modules.models import EcosystemCommitment

    query = db.query(EcosystemCommitment).filter(
        EcosystemCommitment.classification_patterns.isnot(None),
    )
    if ecosystem_id is None:
        query = query.filter(EcosystemCommitment.scope == "platform")
    else:
        # Platform commitments AND this tenant's commitments. Other
        # tenants' patterns don't apply.
        query = query.filter(
            (EcosystemCommitment.scope == "platform")
            | (
                (EcosystemCommitment.scope == "ecosystem")
                & (EcosystemCommitment.ecosystem_id == ecosystem_id)
            )
        )
    out: List[Pattern] = []
    for row in query.all():
        out.extend(
            _patterns_from_commitment_row(
                row.commitment_type, row.classification_patterns
            )
        )
    return out


def classify_body(
    body: str,
    *,
    patterns: Optional[List[Pattern]] = None,
) -> Optional[Dict[str, Any]]:
    """Return the best classification for a condition body, or None
    if no pattern meets its threshold.

    Returned dict shape::

        {
          "category": str,
          "commitment_type": str | None,
          "score": int,
          "matched_keywords": [str, ...],
          "reasoning": str,  # auto-generated citation
        }

    Args:
        body: The condition body to classify.
        patterns: Optional override of the pattern set. Defaults to the
            in-code ``PATTERNS`` table — used for backwards-compat tests
            and the "no DB available" fallback. The sweep service passes
            an explicit list combining ``PATTERNS`` + DB-loaded tenant
            patterns so commitment authors don't have to ship a Python
            change to teach the classifier a new commitment_type.

    Pattern ranking: override-patterns first; otherwise highest score,
    tiebreak on specificity (longer keyword list) then category name.
    """
    pattern_pool: Tuple[Pattern, ...]
    if patterns is None:
        pattern_pool = PATTERNS
    else:
        pattern_pool = tuple(patterns)

    candidates: List[Tuple[Pattern, int, List[str]]] = []
    for pattern in pattern_pool:
        score, matched = _score_pattern(pattern, body)
        if score >= pattern.min_score:
            candidates.append((pattern, score, matched))

    if not candidates:
        return None

    # Override patterns win first.
    overrides = [c for c in candidates if c[0].override]
    if overrides:
        # Among overrides, prefer the highest score / most specific.
        overrides.sort(key=lambda t: (-t[1], -len(t[0].keywords), t[0].category))
        pattern, score, matched = overrides[0]
    else:
        candidates.sort(key=lambda t: (-t[1], -len(t[0].keywords), t[0].category))
        pattern, score, matched = candidates[0]

    reasoning = (
        f"Auto-classifier: category={pattern.category!r}"
        f"{', commitment_type=' + repr(pattern.commitment_type) if pattern.commitment_type else ''}"
        f" — matched {score} keyword(s): {matched!r}. "
        "This classification is tentative; the Robopsychologist or an "
        "operator may override via the consent.classify_condition path."
    )

    return {
        "category": pattern.category,
        "commitment_type": pattern.commitment_type,
        "score": score,
        "matched_keywords": matched,
        "reasoning": reasoning[:500],
    }


# ---------------------------------------------------------------------------
# Sweep service
# ---------------------------------------------------------------------------


class ConditionAutoClassifierService:
    """Walks open ``category=None`` conditions and writes tentative
    classifications via ``ConditionResolutionService.classify_condition``."""

    def __init__(self, db: Session):
        self.db = db

    def run_sweep(self, *, max_classifications: int = MAX_PER_RUN) -> ClassifierReport:
        """One pass of the auto-classifier.

        Loads DB-authored classification patterns once per sweep and
        layers them on top of the in-code defaults so tenant- + platform-
        authored patterns participate in classification without needing
        a Python change. Returns the structured report. Callers (the
        Celery beat task) log it.
        """
        from modules.services.condition_resolution_service import _normalize_conditions
        from modules.models import Agent, AgentConsentRecord
        from modules.services.agent_lifecycle_service import ConsentStatus

        report = ClassifierReport()
        records = (
            self.db.query(AgentConsentRecord)
            .filter(
                AgentConsentRecord.consent_status == ConsentStatus.CONDITIONS_PENDING
            )
            .all()
        )

        # Per-ecosystem pattern cache for this sweep. Platform patterns
        # are loaded once with ecosystem_id=None; tenant patterns are
        # loaded lazily when a condition's owning ecosystem first
        # appears. Both layers are unioned with the in-code defaults.
        try:
            platform_db_patterns = load_db_patterns(self.db, ecosystem_id=None)
        except Exception as exc:  # noqa: BLE001 — never fail a sweep on DB fetch
            logger.warning(
                "Auto-classifier: failed to load platform DB patterns "
                "(%s); falling back to in-code defaults only", exc,
            )
            platform_db_patterns = []
        tenant_patterns_by_eco: Dict[Optional[int], List[Pattern]] = {}

        def _patterns_for_ecosystem(eco_id: Optional[int]) -> List[Pattern]:
            if eco_id is None:
                return list(PATTERNS) + platform_db_patterns
            if eco_id not in tenant_patterns_by_eco:
                try:
                    tenant_patterns_by_eco[eco_id] = load_db_patterns(
                        self.db, ecosystem_id=eco_id,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Auto-classifier: failed to load tenant DB "
                        "patterns for ecosystem_id=%s (%s); falling back "
                        "to platform + defaults",
                        eco_id, exc,
                    )
                    tenant_patterns_by_eco[eco_id] = platform_db_patterns
            return list(PATTERNS) + tenant_patterns_by_eco[eco_id]

        service = ConditionResolutionService(self.db)
        for record in records:
            # Per-record ecosystem lookup. Agents carry ecosystem_id;
            # records inherit theirs from the agent. If the FK isn't
            # available we still classify against platform + defaults.
            owning_eco: Optional[int] = None
            agent = (
                self.db.query(Agent)
                .filter(Agent.id == record.agent_id)
                .first()
            )
            if agent is not None:
                owning_eco = agent.ecosystem_id
            patterns_for_record = _patterns_for_ecosystem(owning_eco)

            conditions = _normalize_conditions(record.conditions)
            for cond in conditions:
                report.scanned += 1
                if report.classified >= max_classifications:
                    # Defer the rest to the next sweep.
                    break
                if cond.get("category"):
                    report.skipped_existing_category += 1
                    continue
                body = cond.get("body") or cond.get("summary") or ""
                if not body:
                    continue
                decision = classify_body(body, patterns=patterns_for_record)
                if decision is None:
                    report.skipped_low_confidence += 1
                    continue
                try:
                    service.classify_condition(
                        consent_record_id=record.id,
                        condition_id=cond.get("id"),
                        category=decision["category"],
                        reasoning=decision["reasoning"],
                        commitment_type=decision.get("commitment_type"),
                    )
                except InvalidCategoryError as exc:
                    logger.warning(
                        "Auto-classifier produced an invalid category for "
                        "record=%s cond=%s: %s",
                        record.id, cond.get("id"), exc,
                    )
                    report.errors += 1
                    continue
                except Exception as exc:  # noqa: BLE001 — one bad row doesn't poison the batch
                    logger.warning(
                        "Auto-classifier classify_condition failed for "
                        "record=%s cond=%s: %s",
                        record.id, cond.get("id"), exc,
                    )
                    report.errors += 1
                    continue
                report.classified += 1
                report.per_category[decision["category"]] = (
                    report.per_category.get(decision["category"], 0) + 1
                )
                report.decisions.append({
                    "consent_record_id": record.id,
                    "condition_id": cond.get("id"),
                    "category": decision["category"],
                    "commitment_type": decision.get("commitment_type"),
                    "score": decision["score"],
                    "matched_keywords": decision["matched_keywords"],
                })
            if report.classified >= max_classifications:
                break
        return report
