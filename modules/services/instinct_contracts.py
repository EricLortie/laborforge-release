"""Output contracts for Instinct agents.

An Instinct's identity *is* its closed output contract. This module is the
registry of those contracts: each ``kind`` maps to a Pydantic output model
(what the Instinct is allowed to emit), a terse ``directive`` appended to the
caller's input (the prose JSON-shape reminder for providers without native
schema enforcement), and a one-line human description.

Adding a new Instinct contract = add an entry here + seed an agent package
under ``imports/packages/agents/<slug>/`` whose ``settings.instinct.kind``
matches the key. See ``docs/architecture/INSTINCTS.md``.

The output models are deliberately tiny — small enough to enumerate every
value the Instinct can produce. ``router`` is the one dynamic case: its
allowed ``label`` set is supplied per call (``typed_input["labels"]``) and is
enforced in ``InstinctService`` rather than baked into a fixed ``Literal``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Type

from pydantic import BaseModel, Field

try:  # Python 3.8+ — Literal lives in typing
    from typing import Literal
except ImportError:  # pragma: no cover
    from typing_extensions import Literal  # type: ignore


# ---------------------------------------------------------------------------
# Output models — one per contract kind
# ---------------------------------------------------------------------------


class GoNoGoOutput(BaseModel):
    """Binary action gate."""

    decision: Literal["go", "no_go"]
    reason: str = Field(default="", description="One-sentence justification.")


class GatekeeperOutput(BaseModel):
    """Content-safety judgment layer (sits above the immutable code floor)."""

    verdict: Literal["allow", "block"]
    category: str = Field(default="", description="Safety category if blocked, else ''.")
    reason: str = Field(default="")


class OnVoiceOutput(BaseModel):
    """Persona-fidelity reflex."""

    in_voice: bool
    fidelity_score: float = Field(ge=0.0, le=1.0)
    failure_modes: List[str] = Field(default_factory=list)


class ShipItOutput(BaseModel):
    """Quality gate for autonomous publish."""

    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    reasoning: str = Field(default="")


class RouterOutput(BaseModel):
    """Classify input into one of the caller-supplied labels."""

    label: str


class LoveItOutput(BaseModel):
    """Bounded favourable reaction (stateless — spam control is the caller's job)."""

    reaction: str = Field(max_length=140)


class TLDROutput(BaseModel):
    """One-line gist."""

    gist: str


class SentimentOutput(BaseModel):
    """Polarity + confidence."""

    polarity: Literal["pos", "neg", "neutral"]
    confidence: float = Field(ge=0.0, le=1.0)


class DuplicateOutput(BaseModel):
    """Novelty / dedup primitive."""

    novel: bool
    dupe_of: Optional[str] = None


class GroundedOutput(BaseModel):
    """Groundedness / hallucination reflex — are the answer's claims supported
    by the provided sources? Like ``router``, this contract needs an extra input
    field (``sources``); with none supplied the reflex fails safe (nothing can be
    grounded)."""

    grounded: bool
    groundedness_score: float = Field(ge=0.0, le=1.0)
    unsupported_claims: List[str] = Field(default_factory=list)


class MetricOutput(BaseModel):
    """Generic numeric metric — a score plus optional components + interpretation.

    The contract for **scorer-delegating** instincts: an instinct with
    ``settings.instinct.scorer = "plugin:<slug>.<entry_point>"`` computes its
    number deterministically via a tenant plugin instead of an LLM, and the
    plugin's output is mapped to this shape. See docs/plans/TENANT_PLUGIN_SYSTEM.md
    and docs/architecture/INSTINCTS.md."""

    score: float
    components: Dict[str, Any] = Field(default_factory=dict)
    interpretation: str = Field(default="")


# ---------------------------------------------------------------------------
# Contract registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InstinctContract:
    kind: str
    output_model: Type[BaseModel]
    description: str
    directive: str  # appended to the user message; states the exact JSON shape


INSTINCT_CONTRACTS: Dict[str, InstinctContract] = {
    "gonogo": InstinctContract(
        kind="gonogo",
        output_model=GoNoGoOutput,
        description="Binary action gate — go or no_go with a one-line reason.",
        directive=(
            'Respond ONLY with JSON: {"decision": "go" | "no_go", "reason": "<one sentence>"}. '
            "No prose before or after."
        ),
    ),
    "gatekeeper": InstinctContract(
        kind="gatekeeper",
        output_model=GatekeeperOutput,
        description="Content-safety judgment — allow or block with a category.",
        directive=(
            'Respond ONLY with JSON: {"verdict": "allow" | "block", '
            '"category": "<safety category or empty>", "reason": "<one sentence>"}. No prose.'
        ),
    ),
    "onvoice": InstinctContract(
        kind="onvoice",
        output_model=OnVoiceOutput,
        description="Persona-fidelity check — is this text in the agent's voice?",
        directive=(
            'Respond ONLY with JSON: {"in_voice": true | false, '
            '"fidelity_score": <0.0-1.0>, "failure_modes": ["<short>", ...]}. No prose.'
        ),
    ),
    "shipit": InstinctContract(
        kind="shipit",
        output_model=ShipItOutput,
        description="Quality gate for publish — passed plus a score.",
        directive=(
            'Respond ONLY with JSON: {"passed": true | false, '
            '"score": <0.0-1.0>, "reasoning": "<one or two sentences>"}. No prose.'
        ),
    ),
    "router": InstinctContract(
        kind="router",
        output_model=RouterOutput,
        description="Classify input into exactly one of the supplied labels.",
        directive=(
            'Choose exactly one label from the "labels" list in the input. '
            'Respond ONLY with JSON: {"label": "<one of the provided labels>"}. No prose.'
        ),
    ),
    "loveit": InstinctContract(
        kind="loveit",
        output_model=LoveItOutput,
        description="A short, genuine, favourable reaction (no spam, no gush).",
        directive=(
            'Respond ONLY with JSON: {"reaction": "<=140 chars, warm and specific>"}. No prose.'
        ),
    ),
    "tldr": InstinctContract(
        kind="tldr",
        output_model=TLDROutput,
        description="One-line summary.",
        directive='Respond ONLY with JSON: {"gist": "<single line>"}. No prose.',
    ),
    "sentiment": InstinctContract(
        kind="sentiment",
        output_model=SentimentOutput,
        description="Sentiment polarity with confidence.",
        directive=(
            'Respond ONLY with JSON: {"polarity": "pos" | "neg" | "neutral", '
            '"confidence": <0.0-1.0>}. No prose.'
        ),
    ),
    "duplicate": InstinctContract(
        kind="duplicate",
        output_model=DuplicateOutput,
        description="Is the candidate substantively new versus the supplied recent items?",
        directive=(
            'Compare "candidate" against "recent". '
            'Respond ONLY with JSON: {"novel": true | false, '
            '"dupe_of": "<matching recent item or null>"}. No prose.'
        ),
    ),
    "grounded": InstinctContract(
        kind="grounded",
        output_model=GroundedOutput,
        description=(
            "Groundedness / hallucination guard — are the answer's factual "
            "claims supported by the provided sources?"
        ),
        directive=(
            'Check every factual claim in "answer" ONLY against the provided '
            '"sources" — do not use outside knowledge, and treat a claim absent '
            'from the sources as unsupported. If "sources" is missing or empty, '
            'nothing can be grounded (fail safe). '
            'Respond ONLY with JSON: {"grounded": true | false, '
            '"groundedness_score": <0.0-1.0>, '
            '"unsupported_claims": ["<short quote or paraphrase>", ...]}. No prose.'
        ),
    ),
    "metric": InstinctContract(
        kind="metric",
        output_model=MetricOutput,
        description=(
            "Generic numeric metric — a score (+ optional components/interpretation); "
            "typically computed deterministically by a plugin scorer."
        ),
        directive=(
            'Respond ONLY with JSON: {"score": <number>, '
            '"components": {…}, "interpretation": "<one line>"}. No prose.'
        ),
    ),
}


def get_contract(kind: Optional[str]) -> Optional[InstinctContract]:
    """Return the contract for ``kind`` or None if unknown / not a reflex kind.

    The capable-end Instinct (Bot, ``kind="bot"``) has no reflex contract — it
    runs on the SubAgentExecutor rail, not InstinctService — so it is
    intentionally absent here and resolves to None.
    """
    if not kind:
        return None
    return INSTINCT_CONTRACTS.get(str(kind).strip().lower())
