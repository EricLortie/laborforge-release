"""
Typed RoutingDecision schema for multi-agent supervisor turns.

Each time the supervisor (Orchestrator or another supervisor-capable agent)
decides which agent speaks next — or whether to fan out parallel subagents,
or whether to terminate the conversation — it emits a structured
``RoutingDecision`` payload that's persisted to ``Message.routing_decision``
on the supervisor's response message.

Two consumers depend on this contract:

1. **the supervised-group executor (graph_executor)** — reads the most-recent decision to know what
   the supervisor *intended* (helpful when the orchestrator's prose response
   is ambiguous or empty).
2. **plan reconstruction** — walks the chronological list of decisions plus
   the workflow trace (for skill-backed branches) to emit a structured
   "what happened and why" plan post-hoc, without LLM inference.

The schema is intentionally permissive at the parse layer (we accept any
shape and validate softly) so that supervisor models which produce slightly
malformed JSON still land *something* useful in the column. Strict
consumers should use ``RoutingDecision.parse()`` and accept ``None`` on
parse failure.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Canonical decision kinds — keep this list short and meaningful. If you find
# yourself wanting a sixth, prefer encoding the variation inside an existing
# kind rather than expanding the enum.
DECISION_KIND_ROUTE = "route"            # send the next turn to a single named agent
DECISION_KIND_FANOUT = "fanout"          # spawn parallel subagents (subtasks list)
DECISION_KIND_TOOL_CALL = "tool_call"    # supervisor itself calls a tool (no agent transfer)
DECISION_KIND_AWAIT_USER = "await_user"  # pause for human input
DECISION_KIND_COMPLETE = "complete"      # conversation goal reached; terminate

VALID_DECISION_KINDS = (
    DECISION_KIND_ROUTE,
    DECISION_KIND_FANOUT,
    DECISION_KIND_TOOL_CALL,
    DECISION_KIND_AWAIT_USER,
    DECISION_KIND_COMPLETE,
)

# Schema version on the persisted payload — bump when a breaking change
# lands so reconstruction code can branch by version.
ROUTING_DECISION_SCHEMA_VERSION = 1


@dataclass(slots=True)
class SubtaskSpec:
    """One worker spec inside a fan-out decision."""
    description: str
    target_agent_slug: Optional[str] = None
    expected_output: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "description": self.description,
            "target_agent_slug": self.target_agent_slug,
            "expected_output": self.expected_output,
        }


@dataclass(slots=True)
class RoutingDecision:
    """
    Structured supervisor decision attached to a message.

    Fields:
        kind            — one of VALID_DECISION_KINDS
        reason          — human-readable rationale (one sentence ideally)
        next_agent_slug — for kind='route', the target agent slug
        expected_output — for kind='route', what the supervisor wants back
        subtasks        — for kind='fanout', the list of worker specs
        scratchpad_slot — for kind='fanout', destination slot for aggregation
        tool_name       — for kind='tool_call', the tool the supervisor invoked
        tool_arguments  — for kind='tool_call', the tool's arguments
        completion_summary — for kind='complete', short closing summary
        decided_at      — UTC timestamp string
        schema_version  — int, bumped on breaking changes
    """
    kind: str
    reason: str = ""
    next_agent_slug: Optional[str] = None
    expected_output: Optional[str] = None
    subtasks: List[SubtaskSpec] = field(default_factory=list)
    scratchpad_slot: Optional[str] = None
    tool_name: Optional[str] = None
    tool_arguments: Optional[Dict[str, Any]] = None
    completion_summary: Optional[str] = None
    decided_at: Optional[str] = None
    schema_version: int = ROUTING_DECISION_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.decided_at is None:
            self.decided_at = datetime.now(timezone.utc).isoformat()

    def validate(self) -> List[str]:
        """Return a list of validation problems (empty if valid)."""
        errs: List[str] = []
        if self.kind not in VALID_DECISION_KINDS:
            errs.append(f"kind must be one of {VALID_DECISION_KINDS}; got {self.kind!r}")
        if self.kind == DECISION_KIND_ROUTE and not self.next_agent_slug:
            errs.append("kind='route' requires next_agent_slug")
        if self.kind == DECISION_KIND_FANOUT:
            if not self.subtasks:
                errs.append("kind='fanout' requires at least one subtask")
            if not self.scratchpad_slot:
                errs.append("kind='fanout' requires scratchpad_slot")
        if self.kind == DECISION_KIND_TOOL_CALL and not self.tool_name:
            errs.append("kind='tool_call' requires tool_name")
        return errs

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["subtasks"] = [s.to_dict() if isinstance(s, SubtaskSpec) else dict(s) for s in self.subtasks]
        return d

    @classmethod
    def parse(cls, raw: Any) -> Optional["RoutingDecision"]:
        """
        Soft-parse ``raw`` (dict or JSON string) into a RoutingDecision.

        Returns None on un-recoverable parse failure. Logs a debug-level
        warning so callers don't drown when supervisor output is messy.
        """
        if raw is None:
            return None

        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError as e:
                logger.debug("routing_decision: not valid JSON: %s", e)
                return None

        if not isinstance(raw, dict):
            return None

        try:
            subtasks_raw = raw.get("subtasks") or []
            subtasks = []
            for s in subtasks_raw:
                if isinstance(s, dict):
                    subtasks.append(
                        SubtaskSpec(
                            description=s.get("description", ""),
                            target_agent_slug=s.get("target_agent_slug"),
                            expected_output=s.get("expected_output"),
                        )
                    )

            return cls(
                kind=raw.get("kind", "route"),
                reason=raw.get("reason", ""),
                next_agent_slug=raw.get("next_agent_slug"),
                expected_output=raw.get("expected_output"),
                subtasks=subtasks,
                scratchpad_slot=raw.get("scratchpad_slot"),
                tool_name=raw.get("tool_name"),
                tool_arguments=raw.get("tool_arguments"),
                completion_summary=raw.get("completion_summary"),
                decided_at=raw.get("decided_at"),
                schema_version=int(raw.get("schema_version") or ROUTING_DECISION_SCHEMA_VERSION),
            )
        except Exception as e:  # noqa: BLE001
            logger.debug("routing_decision: parse failed: %s", e)
            return None


# JSON-Schema rendering for prompt injection — what the supervisor should
# emit. Keep this in sync with the dataclass shape; reconstruction tooling
# uses both. The schema is what we tell the supervisor; the dataclass is
# what we parse out.
ROUTING_DECISION_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "schema_version": {"type": "integer", "default": ROUTING_DECISION_SCHEMA_VERSION},
        "kind": {"type": "string", "enum": list(VALID_DECISION_KINDS)},
        "reason": {"type": "string"},
        "next_agent_slug": {"type": ["string", "null"]},
        "expected_output": {"type": ["string", "null"]},
        "subtasks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "target_agent_slug": {"type": ["string", "null"]},
                    "expected_output": {"type": ["string", "null"]},
                },
                "required": ["description"],
            },
        },
        "scratchpad_slot": {"type": ["string", "null"]},
        "tool_name": {"type": ["string", "null"]},
        "tool_arguments": {"type": ["object", "null"]},
        "completion_summary": {"type": ["string", "null"]},
    },
    "required": ["kind"],
}


# Convenience prompt fragment — the supervisor agent gets this in its
# instructions so it knows the contract. Imported and concatenated by the
# the supervised-group path when building the orchestrator prompt.
ROUTING_DECISION_PROMPT_GUIDANCE: str = """\
After your prose response, emit a fenced ```routing_decision JSON block with
your structured decision. Schema:

```routing_decision
{
  "schema_version": %d,
  "kind": "route" | "fanout" | "tool_call" | "await_user" | "complete",
  "reason": "one-sentence why",
  "next_agent_slug": "slug-when-kind-is-route",
  "expected_output": "what you want back",
  "subtasks": [{"description": "...", "target_agent_slug": "bot"}],
  "scratchpad_slot": "slot-key-when-kind-is-fanout",
  "tool_name": "when-supervisor-itself-calls-a-tool",
  "tool_arguments": {...},
  "completion_summary": "when-kind-is-complete"
}
```

Only include the fields relevant to the chosen `kind`. If the JSON block is
missing or malformed, the executor falls back to parsing your prose.
""" % ROUTING_DECISION_SCHEMA_VERSION


# Regex-friendly extractor — keep loose so we accept ``` ``` and minor
# formatting drift. Imported by the executor.
import re

_FENCED_DECISION_RE = re.compile(
    r"```routing_decision\s*(\{.*?\})\s*```",
    re.DOTALL | re.IGNORECASE,
)


def extract_routing_decision_from_text(text: str) -> Optional[RoutingDecision]:
    """
    Pull a RoutingDecision out of a supervisor's free-text response.

    Looks for a fenced ```routing_decision``` block first; falls back to
    the last JSON object in the text if no fenced block is found. Returns
    None if no parsable JSON is present.
    """
    if not text:
        return None

    m = _FENCED_DECISION_RE.search(text)
    if m:
        return RoutingDecision.parse(m.group(1))

    # Loose fallback: last balanced {...} block. Cheap heuristic — good
    # enough for supervisor output, which is JSON-aware. We deliberately
    # prefer the *last* block so a chain-of-thought "I'm thinking about
    # {options...}" earlier in the response doesn't mislead the parser.
    last_open = text.rfind("{")
    last_close = text.rfind("}")
    if 0 <= last_open < last_close:
        return RoutingDecision.parse(text[last_open : last_close + 1])

    return None
