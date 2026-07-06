"""
Osprey data contracts (Pydantic v2).

OspreyEventV1: canonical outbound event from LaborForge to Osprey.
OspreyVerdictV1: canonical inbound verdict from Osprey to LaborForge.

All fields are explicitly typed with strict validation. Optional fields
are clearly marked. Payload redaction is the caller's responsibility
before constructing these objects.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Outbound event
# ---------------------------------------------------------------------------

class EventSource(BaseModel):
    service: str = "laborforge-api"
    environment: str = "development"
    region: str = "local"


class EventTenant(BaseModel):
    ecosystem_id: int
    ecosystem_slug: Optional[str] = None
    policy_bundle_version: Optional[str] = None


class EventActor(BaseModel):
    actor_type: str  # "agent" | "user" | "system"
    agent_id: Optional[int] = None
    user_id: Optional[int] = None


class EventContext(BaseModel):
    conversation_id: Optional[int] = None
    message_id: Optional[int] = None
    task_id: Optional[str] = None
    workflow_id: Optional[int] = None


class EventAction(BaseModel):
    type: str  # e.g. "tool.call.completed"
    name: Optional[str] = None
    risk_level: str = "low"
    is_side_effecting: bool = False


class OspreyEventV1(BaseModel):
    schema_version: str = "osprey_event_v1"
    event_id: str
    correlation_id: Optional[str] = None
    occurred_at: datetime
    source: EventSource = Field(default_factory=EventSource)
    tenant: EventTenant
    actor: EventActor
    context: EventContext = Field(default_factory=EventContext)
    action: EventAction
    payload: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("event_id")
    @classmethod
    def event_id_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("event_id must be non-empty")
        return v.strip()

    @field_validator("schema_version")
    @classmethod
    def validate_schema_version(cls, v: str) -> str:
        if v != "osprey_event_v1":
            raise ValueError(f"Unsupported schema version: {v}")
        return v


# ---------------------------------------------------------------------------
# Inbound verdict
# ---------------------------------------------------------------------------

VALID_OUTCOMES = frozenset({"allow", "challenge", "reject", "escalate", "label_only"})


class VerdictTenant(BaseModel):
    ecosystem_id: int


class VerdictDecision(BaseModel):
    outcome: str
    severity: Optional[str] = None
    confidence: Optional[float] = None

    @field_validator("outcome")
    @classmethod
    def validate_outcome(cls, v: str) -> str:
        if v not in VALID_OUTCOMES:
            raise ValueError(f"Invalid outcome '{v}'; must be one of {sorted(VALID_OUTCOMES)}")
        return v

    @field_validator("confidence")
    @classmethod
    def confidence_range(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and not (0.0 <= v <= 1.0):
            raise ValueError("confidence must be between 0.0 and 1.0")
        return v


class VerdictEffect(BaseModel):
    effect_type: str
    target_type: str
    target_id: str
    params: Dict[str, Any] = Field(default_factory=dict)


class VerdictExplanation(BaseModel):
    rule_hits: List[str] = Field(default_factory=list)
    reason: Optional[str] = None


class OspreyVerdictV1(BaseModel):
    schema_version: str = "osprey_verdict_v1"
    verdict_id: str
    event_id: str
    correlation_id: Optional[str] = None
    decided_at: datetime
    tenant: VerdictTenant
    decision: VerdictDecision
    effects: List[VerdictEffect] = Field(default_factory=list)
    explanations: VerdictExplanation = Field(default_factory=VerdictExplanation)

    @field_validator("verdict_id", "event_id")
    @classmethod
    def ids_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("verdict_id and event_id must be non-empty")
        return v.strip()

    @field_validator("schema_version")
    @classmethod
    def validate_schema_version(cls, v: str) -> str:
        if v != "osprey_verdict_v1":
            raise ValueError(f"Unsupported verdict schema version: {v}")
        return v
