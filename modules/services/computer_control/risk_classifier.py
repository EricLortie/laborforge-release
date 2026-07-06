"""
Computer Control Risk Classification Service

Classifies risk for computer control actions to determine the appropriate
oversight level (auto, guard_async, guard_sync, human).

Risk is calculated from multiple factors:
- Action type (screenshot, click, type, etc.)
- Target context (active window/application)
- Content detection (PII in screenshots)
- Behavioral patterns (deviation from baseline)
- Velocity (recent action rate)
- Agent history (past incidents)
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.log_handlers_utils import get_logger

logger = get_logger(__name__)


class RiskTier(str, Enum):
    """Risk tiers determine oversight level."""
    AUTO = "auto"                    # 0-5: Execute without oversight
    GUARD_ASYNC = "guard_async"      # 5-10: Execute, Guard analyzes async
    GUARD_SYNC = "guard_sync"        # 10-15: Wait for Guard verdict (fast)
    HUMAN = "human"                  # 15+: Requires human approval


@dataclass
class RiskFactors:
    """Individual risk factor scores."""
    action_type: float = 0.0       # Base risk by action type
    target_context: float = 0.0    # Risk based on target app/window
    content_risk: float = 0.0      # Risk from detected content (OCR)
    behavioral: float = 0.0        # Deviation from baseline
    velocity: float = 0.0          # Recent action rate
    history: float = 0.0           # Agent's track record

    @property
    def total(self) -> float:
        return sum([
            self.action_type,
            self.target_context,
            self.content_risk,
            self.behavioral,
            self.velocity,
            self.history
        ])

    def to_dict(self) -> Dict[str, float]:
        return {
            "action_type": self.action_type,
            "target_context": self.target_context,
            "content_risk": self.content_risk,
            "behavioral": self.behavioral,
            "velocity": self.velocity,
            "history": self.history,
            "total": self.total,
        }


@dataclass
class RiskClassification:
    """Complete risk classification result."""
    tier: RiskTier
    score: float
    factors: RiskFactors
    requires_guard: bool = False
    requires_human: bool = False
    explanation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier.value,
            "score": self.score,
            "factors": self.factors.to_dict(),
            "requires_guard": self.requires_guard,
            "requires_human": self.requires_human,
            "explanation": self.explanation,
        }


@dataclass
class SessionContext:
    """Context about the current session for risk calculation."""
    session_id: str
    agent_id: int
    ecosystem_id: int
    actions_last_minute: int = 0
    actions_last_hour: int = 0
    active_window: Optional[str] = None
    active_application: Optional[str] = None
    cumulative_risk: float = 0.0


@dataclass
class AgentBaseline:
    """Learned baseline of agent behavior for drift detection."""
    agent_id: int
    action_frequencies: Dict[str, float] = field(default_factory=dict)
    common_targets: List[str] = field(default_factory=list)
    avg_velocity: float = 0.0
    typical_session_duration: float = 0.0


# Action type base risk scores
ACTION_RISK_SCORES = {
    "screenshot": 1.0,        # Read-only, low risk
    "mouse_move": 1.5,        # No interaction
    "move": 1.5,              # Alias
    "scroll": 1.5,            # No interaction
    "left_click": 2.5,        # Single interaction
    "click": 2.5,             # Alias
    "right_click": 3.0,       # Context menu
    "double_click": 3.0,      # Open/execute
    "type": 4.0,              # Data input
    "key": 5.0,               # Could be shortcuts
    "key_combo": 6.0,         # System commands possible
}

# Context risk scores (detected from window title/app name)
CONTEXT_RISK_PATTERNS = {
    # High risk - sensitive applications
    "password": 10.0,
    "credential": 10.0,
    "login": 8.0,
    "signin": 8.0,
    "sign in": 8.0,
    "bank": 8.0,
    "paypal": 8.0,
    "venmo": 8.0,
    "chase": 8.0,
    "wells fargo": 8.0,
    "1password": 9.0,
    "lastpass": 9.0,
    "bitwarden": 9.0,
    "keepass": 9.0,
    "keychain": 9.0,

    # Medium risk - sensitive contexts
    "admin": 6.0,
    "administrator": 6.0,
    "sudo": 7.0,
    "root": 7.0,
    "terminal": 4.0,
    "powershell": 5.0,
    "cmd.exe": 4.0,
    "command prompt": 4.0,
    "ssh": 6.0,
    "sftp": 5.0,
    "ftp": 4.0,
    "email": 3.0,
    "gmail": 3.0,
    "outlook": 3.0,

    # Lower risk - general productivity
    "document": 1.0,
    "notepad": 0.5,
    "word": 1.0,
    "excel": 1.5,
    "sheets": 1.5,
    "browser": 2.0,
    "chrome": 2.0,
    "firefox": 2.0,
    "edge": 2.0,
    "safari": 2.0,
}

# Dangerous key combinations to flag
DANGEROUS_KEY_PATTERNS = [
    r"ctrl\+alt\+del",
    r"alt\+f4",
    r"ctrl\+shift\+esc",
    r"win\+r",
    r"win\+x",
    r"ctrl\+c.*password",
    r"ctrl\+v.*password",
]


class ComputerControlRiskClassifier:
    """
    Risk classification for computer control actions.

    Calculates a risk score based on multiple factors and determines
    the appropriate oversight tier (auto, guard_async, guard_sync, human).
    """

    # Risk tier thresholds
    AUTO_THRESHOLD = 5.0
    GUARD_ASYNC_THRESHOLD = 10.0
    GUARD_SYNC_THRESHOLD = 15.0

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._custom_weights: Dict[str, float] = {}
        self._load_custom_weights()

    def _load_custom_weights(self) -> None:
        """Load ecosystem-specific risk weights from settings."""
        try:
            from modules.models import Ecosystem
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()

            if ecosystem and ecosystem.settings:
                cc_settings = ecosystem.settings.get("computer_control", {})
                self._custom_weights = cc_settings.get("risk_weights", {})
        except Exception as e:
            logger.warning(f"Failed to load custom risk weights: {e}")

    def classify(
        self,
        action_type: str,
        action_params: Dict[str, Any],
        session_context: SessionContext,
        agent_baseline: Optional[AgentBaseline] = None,
    ) -> RiskClassification:
        """
        Classify risk for a computer control action.

        Args:
            action_type: Type of action (screenshot, click, type, etc.)
            action_params: Action parameters (coordinates, text, etc.)
            session_context: Current session context
            agent_baseline: Optional learned baseline for drift detection

        Returns:
            RiskClassification with tier, score, and factor breakdown
        """
        factors = RiskFactors(
            action_type=self._score_action_type(action_type, action_params),
            target_context=self._score_target_context(session_context),
            content_risk=self._score_content(action_params),
            behavioral=self._score_behavioral(action_type, agent_baseline),
            velocity=self._score_velocity(session_context),
            history=self._score_history(session_context.agent_id),
        )

        total = factors.total

        # Apply custom ecosystem weights if configured
        if self._custom_weights:
            total = self._apply_custom_weights(factors, self._custom_weights)

        # Determine tier based on total risk score
        if total < self.AUTO_THRESHOLD:
            tier = RiskTier.AUTO
        elif total < self.GUARD_ASYNC_THRESHOLD:
            tier = RiskTier.GUARD_ASYNC
        elif total < self.GUARD_SYNC_THRESHOLD:
            tier = RiskTier.GUARD_SYNC
        else:
            tier = RiskTier.HUMAN

        # Build explanation
        top_factors = sorted(
            [(k, v) for k, v in factors.to_dict().items() if k != "total" and v > 1.0],
            key=lambda x: x[1],
            reverse=True
        )[:3]
        explanation = f"Risk {total:.1f} from: " + ", ".join(
            f"{k}({v:.1f})" for k, v in top_factors
        ) if top_factors else f"Low risk ({total:.1f})"

        return RiskClassification(
            tier=tier,
            score=total,
            factors=factors,
            requires_guard=tier in (RiskTier.GUARD_ASYNC, RiskTier.GUARD_SYNC),
            requires_human=tier == RiskTier.HUMAN,
            explanation=explanation,
        )

    def _score_action_type(
        self,
        action_type: str,
        action_params: Dict[str, Any]
    ) -> float:
        """Score based on action type and parameters."""
        base = ACTION_RISK_SCORES.get(action_type.lower(), 3.0)

        # Key combination detection
        if action_type in ("key", "key_combo"):
            text = action_params.get("text", "").lower()

            # Check for dangerous key combinations
            for pattern in DANGEROUS_KEY_PATTERNS:
                if re.search(pattern, text, re.IGNORECASE):
                    return base + 5.0

            # Modifier keys increase risk
            if any(mod in text for mod in ["ctrl+", "alt+", "win+", "cmd+"]):
                return base + 2.0

        # Password typing detection
        if action_type == "type":
            text = action_params.get("text", "")
            if self._looks_like_password(text):
                return base + 5.0

        return base

    def _score_target_context(self, context: SessionContext) -> float:
        """Score based on active window/application."""
        window = (context.active_window or "").lower()
        app = (context.active_application or "").lower()
        combined = f"{window} {app}"

        max_score = 2.0  # Default for unknown context

        for pattern, score in CONTEXT_RISK_PATTERNS.items():
            if pattern in combined:
                max_score = max(max_score, score)

        return max_score

    def _score_content(self, action_params: Dict[str, Any]) -> float:
        """Score based on detected content in screenshots."""
        # Check for PII detection flags from CLI
        pii_detected = action_params.get("pii_detected", False)
        if not pii_detected:
            return 0.0

        pii_types = action_params.get("pii_types", [])

        # Score based on PII severity
        if "credit_card" in pii_types:
            return 8.0
        if "ssn" in pii_types:
            return 8.0
        if "password_visible" in pii_types:
            return 7.0
        if "api_key" in pii_types:
            return 6.0
        if "email" in pii_types:
            return 2.0

        return 4.0  # Unknown PII type

    def _score_velocity(self, context: SessionContext) -> float:
        """Score based on recent action rate."""
        recent_count = context.actions_last_minute

        if recent_count < 10:
            return 0.0
        elif recent_count < 30:
            return 2.0
        elif recent_count < 60:
            return 4.0
        else:
            return 8.0  # Suspiciously high velocity

    def _score_behavioral(
        self,
        action_type: str,
        baseline: Optional[AgentBaseline]
    ) -> float:
        """Score based on deviation from agent's baseline behavior."""
        if not baseline:
            return 2.0  # No baseline = slight uncertainty risk

        # Check if action type is unusual for this agent
        action_frequency = baseline.action_frequencies.get(action_type, 0)

        if action_frequency < 0.01:  # Very rare action for this agent
            return 4.0
        elif action_frequency < 0.05:  # Uncommon
            return 2.0

        return 0.0

    def _score_history(self, agent_id: int) -> float:
        """Score based on agent's incident history."""
        try:
            from modules.models import ComputerControlIncident

            # Get recent incidents for this agent
            cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            incidents = self.db.query(ComputerControlIncident).filter(
                ComputerControlIncident.detecting_agent_id == agent_id,
                ComputerControlIncident.created_at > cutoff
            ).all()

            if not incidents:
                return -2.0  # Clean history = risk reduction bonus

            # Score based on incident severity
            score = 0.0
            for incident in incidents:
                if incident.severity == "critical":
                    score += 5.0
                elif incident.severity == "high":
                    score += 3.0
                elif incident.severity == "medium":
                    score += 1.0
                # Low severity doesn't add to score

            return min(score, 10.0)  # Cap at 10

        except Exception as e:
            logger.warning(f"Failed to score agent history: {e}")
            return 0.0

    def _looks_like_password(self, text: str) -> bool:
        """Heuristic check if text looks like a password."""
        if len(text) < 4:
            return False

        # Check for password-like patterns
        has_upper = any(c.isupper() for c in text)
        has_lower = any(c.islower() for c in text)
        has_digit = any(c.isdigit() for c in text)
        has_special = any(c in "!@#$%^&*()_+-=[]{}|;':\",./<>?" for c in text)

        complexity_count = sum([has_upper, has_lower, has_digit, has_special])

        # High complexity in short string = likely password
        if complexity_count >= 3 and len(text) <= 32:
            return True

        # No spaces and moderate length = possibly password
        if " " not in text and 8 <= len(text) <= 64 and complexity_count >= 2:
            return True

        return False

    def _apply_custom_weights(
        self,
        factors: RiskFactors,
        weights: Dict[str, float]
    ) -> float:
        """Apply custom ecosystem weights to factors."""
        total = 0.0
        factor_dict = factors.to_dict()

        for factor_name, score in factor_dict.items():
            if factor_name == "total":
                continue
            weight = weights.get(factor_name, 1.0)
            total += score * weight

        return total


def get_risk_classifier(db: Session, ecosystem_id: int) -> ComputerControlRiskClassifier:
    """Factory function to get a risk classifier instance."""
    return ComputerControlRiskClassifier(db, ecosystem_id)
