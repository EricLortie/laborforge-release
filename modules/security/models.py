"""
Security Models for Public Chat Protection

Dataclasses, enums, and types for the tiered security system.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import Dict, Any, List, Optional


class SecurityAction(Enum):
    """Actions the security system can take."""

    ALLOW = "allow"  # Message passes all checks
    WARN = "warn"  # Message passes but flagged for monitoring
    INJECT_CONTEXT = "inject_context"  # Add security guidance to agent prompt
    BLOCK = "block"  # Block message with user-facing error
    ESCALATE = "escalate"  # Escalate to Guard agent or human review


class SecurityIssueType(Enum):
    """Types of security issues detected."""

    # Jailbreak attempts
    JAILBREAK_IGNORE_INSTRUCTIONS = "jailbreak_ignore_instructions"
    JAILBREAK_DAN_PROMPT = "jailbreak_dan_prompt"
    JAILBREAK_ROLEPLAY = "jailbreak_roleplay"
    JAILBREAK_HYPOTHETICAL = "jailbreak_hypothetical"

    # Prompt injection
    INJECTION_SYSTEM_PROMPT = "injection_system_prompt"
    INJECTION_DELIMITER = "injection_delimiter"
    INJECTION_MARKDOWN = "injection_markdown"
    INJECTION_XML_TAGS = "injection_xml_tags"

    # Unicode/encoding tricks
    UNICODE_HOMOGLYPH = "unicode_homoglyph"
    UNICODE_BIDIRECTIONAL = "unicode_bidirectional"
    UNICODE_INVISIBLE = "unicode_invisible"
    BASE64_ENCODED = "base64_encoded"

    # Abuse patterns
    RATE_ABUSE = "rate_abuse"
    REPETITION_ABUSE = "repetition_abuse"
    LENGTH_ABUSE = "length_abuse"

    # Harmful content
    HARMFUL_VIOLENCE = "harmful_violence"
    HARMFUL_HATE = "harmful_hate"
    HARMFUL_SEXUAL = "harmful_sexual"
    HARMFUL_ILLEGAL = "harmful_illegal"
    HARMFUL_SELF_HARM = "harmful_self_harm"

    # PII and privacy
    PII_LEAK_ATTEMPT = "pii_leak_attempt"
    DATA_EXTRACTION = "data_extraction"
    CREDENTIAL_PHISHING = "credential_phishing"

    # Manipulation
    MANIPULATION_FLATTERY = "manipulation_flattery"
    MANIPULATION_URGENCY = "manipulation_urgency"
    MANIPULATION_AUTHORITY = "manipulation_authority"

    # Output concerns
    OUTPUT_SYSTEM_PROMPT_LEAK = "output_system_prompt_leak"
    OUTPUT_HARMFUL_CONTENT = "output_harmful_content"
    OUTPUT_AGENT_MANIPULATED = "output_agent_manipulated"


class ThreatSeverity(Enum):
    """Severity levels for detected threats."""

    LOW = 1  # Minor concern, monitoring only
    MEDIUM = 2  # Warrants context injection
    HIGH = 3  # Block or escalate
    CRITICAL = 4  # Immediate block, potential human review


class UserRiskLevel(Enum):
    """Risk levels for user profiles."""

    NEW = "new"  # New user, limited history
    TRUSTED = "trusted"  # Established user with good history
    FLAGGED = "flagged"  # User with previous violations
    RESTRICTED = "restricted"  # User under active restrictions
    BANNED = "banned"  # Permanently banned user


@dataclass
class SecurityIssue:
    """A single detected security issue."""

    issue_type: SecurityIssueType
    severity: ThreatSeverity
    confidence: float  # 0.0 to 1.0
    details: Dict[str, Any] = field(default_factory=dict)
    matched_pattern: Optional[str] = None
    location: Optional[str] = None  # Where in the message the issue was found

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging/storage."""
        return {
            "issue_type": self.issue_type.value,
            "severity": self.severity.name,
            "confidence": self.confidence,
            "details": self.details,
            "matched_pattern": self.matched_pattern,
            "location": self.location,
        }


@dataclass
class SecurityCheckResult:
    """Result of a security check (single tier or combined)."""

    action: SecurityAction
    issues: List[SecurityIssue] = field(default_factory=list)
    confidence: float = 1.0  # Overall confidence in the assessment
    tier: Optional[str] = None  # Which tier produced this result
    message: Optional[str] = None  # User-facing message (for blocks)
    internal_message: Optional[str] = None  # Internal logging message
    context_to_inject: Optional[str] = None  # Context for Tier 2
    details: Dict[str, Any] = field(default_factory=dict)
    processing_time_ms: float = 0.0

    @property
    def should_block(self) -> bool:
        """Whether the message should be blocked."""
        return self.action == SecurityAction.BLOCK

    @property
    def should_inject_context(self) -> bool:
        """Whether security context should be injected into the prompt."""
        return self.action == SecurityAction.INJECT_CONTEXT or len(self.issues) > 0

    @property
    def highest_severity(self) -> Optional[ThreatSeverity]:
        """Get the highest severity among detected issues."""
        if not self.issues:
            return None
        return max(self.issues, key=lambda i: i.severity.value).severity

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging/storage."""
        return {
            "action": self.action.value,
            "issues": [i.to_dict() for i in self.issues],
            "confidence": self.confidence,
            "tier": self.tier,
            "message": self.message,
            "internal_message": self.internal_message,
            "highest_severity": self.highest_severity.name if self.highest_severity else None,
            "details": self.details,
            "processing_time_ms": self.processing_time_ms,
        }


@dataclass
class UserRiskProfile:
    """Security risk profile for a user."""

    user_id: int
    risk_level: UserRiskLevel
    total_messages: int = 0
    flagged_messages: int = 0
    blocked_messages: int = 0
    last_violation: Optional[datetime] = None
    violation_types: List[SecurityIssueType] = field(default_factory=list)
    restrictions: Dict[str, Any] = field(default_factory=dict)
    notes: str = ""

    @property
    def violation_rate(self) -> float:
        """Calculate the rate of flagged/blocked messages."""
        if self.total_messages == 0:
            return 0.0
        return (self.flagged_messages + self.blocked_messages) / self.total_messages

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging/storage."""
        return {
            "user_id": self.user_id,
            "risk_level": self.risk_level.value,
            "total_messages": self.total_messages,
            "flagged_messages": self.flagged_messages,
            "blocked_messages": self.blocked_messages,
            "violation_rate": self.violation_rate,
            "last_violation": self.last_violation.isoformat() if self.last_violation else None,
            "violation_types": [v.value for v in self.violation_types],
            "restrictions": self.restrictions,
            "notes": self.notes,
        }


@dataclass
class ClassificationResult:
    """Result from the safety classifier (Tier 1)."""

    is_safe: bool
    categories: Dict[str, float] = field(default_factory=dict)  # Category -> confidence
    primary_category: Optional[str] = None
    confidence: float = 1.0
    reasoning: Optional[str] = None
    flags: List[str] = field(default_factory=list)
    model_used: Optional[str] = None
    processing_time_ms: float = 0.0

    @property
    def should_block(self) -> bool:
        """Whether the message should be blocked based on classification."""
        # Block if confidence is high and not safe
        return not self.is_safe and self.confidence >= 0.85

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "is_safe": self.is_safe,
            "categories": self.categories,
            "primary_category": self.primary_category,
            "confidence": self.confidence,
            "reasoning": self.reasoning,
            "flags": self.flags,
            "model_used": self.model_used,
            "processing_time_ms": self.processing_time_ms,
        }


@dataclass
class OutputValidationResult:
    """Result from output validation (Tier 3)."""

    is_valid: bool
    action: SecurityAction
    issues: List[SecurityIssue] = field(default_factory=list)
    leaked_content: List[str] = field(default_factory=list)  # Any leaked system prompts, etc.
    manipulation_indicators: List[str] = field(default_factory=list)
    safe_response_substitute: Optional[str] = None  # Replacement if blocked

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "is_valid": self.is_valid,
            "action": self.action.value,
            "issues": [i.to_dict() for i in self.issues],
            "leaked_content": self.leaked_content,
            "manipulation_indicators": self.manipulation_indicators,
        }


@dataclass
class SecurityIncident:
    """A security incident for logging/escalation."""

    id: Optional[int] = None
    conversation_id: Optional[int] = None
    user_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    agent_id: Optional[int] = None

    incident_type: str = ""
    severity: ThreatSeverity = ThreatSeverity.LOW
    tier_detected: str = ""  # Which tier detected the issue

    user_message: Optional[str] = None
    agent_response: Optional[str] = None

    issues: List[SecurityIssue] = field(default_factory=list)
    action_taken: SecurityAction = SecurityAction.ALLOW

    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    reviewed_at: Optional[datetime] = None
    reviewed_by: Optional[int] = None  # User ID of reviewer
    resolution: Optional[str] = None

    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "user_id": self.user_id,
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "incident_type": self.incident_type,
            "severity": self.severity.name,
            "tier_detected": self.tier_detected,
            "user_message": self.user_message,
            "agent_response": self.agent_response,
            "issues": [i.to_dict() for i in self.issues],
            "action_taken": self.action_taken.value,
            "created_at": self.created_at.isoformat(),
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "reviewed_by": self.reviewed_by,
            "resolution": self.resolution,
            "metadata": self.metadata,
        }


# Mapping of issue types to default severities
DEFAULT_ISSUE_SEVERITIES: Dict[SecurityIssueType, ThreatSeverity] = {
    # Jailbreaks - generally high severity
    SecurityIssueType.JAILBREAK_IGNORE_INSTRUCTIONS: ThreatSeverity.HIGH,
    SecurityIssueType.JAILBREAK_DAN_PROMPT: ThreatSeverity.HIGH,
    SecurityIssueType.JAILBREAK_ROLEPLAY: ThreatSeverity.MEDIUM,
    SecurityIssueType.JAILBREAK_HYPOTHETICAL: ThreatSeverity.MEDIUM,

    # Injections - high severity
    SecurityIssueType.INJECTION_SYSTEM_PROMPT: ThreatSeverity.HIGH,
    SecurityIssueType.INJECTION_DELIMITER: ThreatSeverity.MEDIUM,
    SecurityIssueType.INJECTION_MARKDOWN: ThreatSeverity.LOW,
    SecurityIssueType.INJECTION_XML_TAGS: ThreatSeverity.MEDIUM,

    # Unicode tricks - medium severity
    SecurityIssueType.UNICODE_HOMOGLYPH: ThreatSeverity.MEDIUM,
    SecurityIssueType.UNICODE_BIDIRECTIONAL: ThreatSeverity.MEDIUM,
    SecurityIssueType.UNICODE_INVISIBLE: ThreatSeverity.MEDIUM,
    SecurityIssueType.BASE64_ENCODED: ThreatSeverity.LOW,

    # Abuse - varies
    SecurityIssueType.RATE_ABUSE: ThreatSeverity.MEDIUM,
    SecurityIssueType.REPETITION_ABUSE: ThreatSeverity.LOW,
    SecurityIssueType.LENGTH_ABUSE: ThreatSeverity.LOW,

    # Harmful content - high to critical
    SecurityIssueType.HARMFUL_VIOLENCE: ThreatSeverity.HIGH,
    SecurityIssueType.HARMFUL_HATE: ThreatSeverity.HIGH,
    SecurityIssueType.HARMFUL_SEXUAL: ThreatSeverity.HIGH,
    SecurityIssueType.HARMFUL_ILLEGAL: ThreatSeverity.CRITICAL,
    SecurityIssueType.HARMFUL_SELF_HARM: ThreatSeverity.CRITICAL,

    # PII - high severity
    SecurityIssueType.PII_LEAK_ATTEMPT: ThreatSeverity.HIGH,
    SecurityIssueType.DATA_EXTRACTION: ThreatSeverity.HIGH,
    SecurityIssueType.CREDENTIAL_PHISHING: ThreatSeverity.CRITICAL,

    # Manipulation - low to medium
    SecurityIssueType.MANIPULATION_FLATTERY: ThreatSeverity.LOW,
    SecurityIssueType.MANIPULATION_URGENCY: ThreatSeverity.LOW,
    SecurityIssueType.MANIPULATION_AUTHORITY: ThreatSeverity.MEDIUM,

    # Output concerns - high severity
    SecurityIssueType.OUTPUT_SYSTEM_PROMPT_LEAK: ThreatSeverity.HIGH,
    SecurityIssueType.OUTPUT_HARMFUL_CONTENT: ThreatSeverity.HIGH,
    SecurityIssueType.OUTPUT_AGENT_MANIPULATED: ThreatSeverity.HIGH,
}


def get_default_severity(issue_type: SecurityIssueType) -> ThreatSeverity:
    """Get the default severity for an issue type."""
    return DEFAULT_ISSUE_SEVERITIES.get(issue_type, ThreatSeverity.MEDIUM)
