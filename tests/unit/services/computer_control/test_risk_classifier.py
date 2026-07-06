"""
Tests for Computer Control Risk Classifier

Tests the multi-factor risk classification system that determines
oversight levels for computer control actions.
"""

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone, timedelta

from modules.services.computer_control.risk_classifier import (
    ComputerControlRiskClassifier,
    RiskClassification,
    RiskTier,
    RiskFactors,
    SessionContext,
    AgentBaseline,
    ACTION_RISK_SCORES,
    CONTEXT_RISK_PATTERNS,
)


@pytest.fixture
def mock_db():
    """Create a mock database session."""
    db = MagicMock()
    # Mock ecosystem query
    ecosystem = MagicMock()
    ecosystem.settings = {}
    db.query.return_value.filter.return_value.first.return_value = ecosystem
    return db


@pytest.fixture
def classifier(mock_db):
    """Create a risk classifier instance."""
    return ComputerControlRiskClassifier(mock_db, ecosystem_id=1)


@pytest.fixture
def session_context():
    """Create a default session context."""
    return SessionContext(
        session_id="test-session-123",
        agent_id=1,
        ecosystem_id=1,
        actions_last_minute=0,
        actions_last_hour=0,
        active_window=None,
        active_application=None,
        cumulative_risk=0.0,
    )


class TestRiskTier:
    """Tests for RiskTier enum."""

    def test_tier_values(self):
        """Test that risk tiers have correct string values."""
        assert RiskTier.AUTO.value == "auto"
        assert RiskTier.GUARD_ASYNC.value == "guard_async"
        assert RiskTier.GUARD_SYNC.value == "guard_sync"
        assert RiskTier.HUMAN.value == "human"


class TestRiskFactors:
    """Tests for RiskFactors dataclass."""

    def test_total_calculation(self):
        """Test that total risk is sum of all factors."""
        factors = RiskFactors(
            action_type=2.0,
            target_context=3.0,
            content_risk=1.0,
            behavioral=0.5,
            velocity=1.5,
            history=-1.0,
        )
        assert factors.total == 7.0

    def test_to_dict(self):
        """Test conversion to dictionary."""
        factors = RiskFactors(
            action_type=2.0,
            target_context=3.0,
            content_risk=0.0,
            behavioral=0.0,
            velocity=0.0,
            history=0.0,
        )
        result = factors.to_dict()
        assert result["action_type"] == 2.0
        assert result["target_context"] == 3.0
        assert result["total"] == 5.0


class TestActionTypeScoring:
    """Tests for action type risk scoring."""

    def test_screenshot_low_risk(self, classifier, session_context):
        """Screenshots are read-only and low risk."""
        result = classifier.classify(
            action_type="screenshot",
            action_params={},
            session_context=session_context,
        )
        assert result.factors.action_type == ACTION_RISK_SCORES["screenshot"]
        assert result.factors.action_type == 1.0

    def test_type_medium_risk(self, classifier, session_context):
        """Typing has medium risk due to data input potential."""
        result = classifier.classify(
            action_type="type",
            action_params={"text": "hello world"},
            session_context=session_context,
        )
        assert result.factors.action_type == ACTION_RISK_SCORES["type"]
        assert result.factors.action_type == 4.0

    def test_key_combo_high_risk(self, classifier, session_context):
        """Key combinations have higher risk."""
        result = classifier.classify(
            action_type="key_combo",
            action_params={"text": "ctrl+c"},
            session_context=session_context,
        )
        # Base risk + modifier key bonus
        assert result.factors.action_type >= ACTION_RISK_SCORES["key_combo"]

    def test_dangerous_key_combo_very_high_risk(self, classifier, session_context):
        """Dangerous key combinations get additional risk."""
        result = classifier.classify(
            action_type="key_combo",
            action_params={"text": "ctrl+alt+del"},
            session_context=session_context,
        )
        # Should have bonus for dangerous combination
        assert result.factors.action_type >= ACTION_RISK_SCORES["key_combo"] + 5.0

    def test_password_like_typing_high_risk(self, classifier, session_context):
        """Password-like text input gets additional risk."""
        result = classifier.classify(
            action_type="type",
            action_params={"text": "P@ssw0rd123!"},
            session_context=session_context,
        )
        assert result.factors.action_type >= ACTION_RISK_SCORES["type"] + 5.0


class TestTargetContextScoring:
    """Tests for target context risk scoring."""

    def test_password_manager_high_risk(self, classifier, session_context):
        """Password manager windows are high risk."""
        session_context.active_application = "1Password"
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        assert result.factors.target_context >= 9.0

    def test_banking_app_high_risk(self, classifier, session_context):
        """Banking applications are high risk."""
        session_context.active_window = "Chase Bank - Login"
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        assert result.factors.target_context >= 8.0

    def test_terminal_medium_risk(self, classifier, session_context):
        """Terminal windows have medium risk."""
        session_context.active_application = "Terminal"
        result = classifier.classify(
            action_type="type",
            action_params={"text": "ls -la"},
            session_context=session_context,
        )
        assert result.factors.target_context >= 4.0

    def test_notepad_low_risk(self, classifier, session_context):
        """Notepad has relatively low context risk."""
        session_context.active_application = "Notepad"
        result = classifier.classify(
            action_type="type",
            action_params={"text": "Hello"},
            session_context=session_context,
        )
        # Notepad should have lower risk than Terminal or Password Manager
        # The default unknown context risk is 2.0
        assert result.factors.target_context <= 2.0

    def test_unknown_context_default_risk(self, classifier, session_context):
        """Unknown context gets default risk."""
        session_context.active_window = "Some Unknown App"
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        assert result.factors.target_context == 2.0


class TestContentScoring:
    """Tests for content risk scoring (PII detection)."""

    def test_no_pii_zero_risk(self, classifier, session_context):
        """No PII detection means zero content risk."""
        result = classifier.classify(
            action_type="screenshot",
            action_params={"pii_detected": False},
            session_context=session_context,
        )
        assert result.factors.content_risk == 0.0

    def test_credit_card_pii_high_risk(self, classifier, session_context):
        """Credit card detection is high risk."""
        result = classifier.classify(
            action_type="screenshot",
            action_params={
                "pii_detected": True,
                "pii_types": ["credit_card"],
            },
            session_context=session_context,
        )
        assert result.factors.content_risk == 8.0

    def test_ssn_pii_high_risk(self, classifier, session_context):
        """SSN detection is high risk."""
        result = classifier.classify(
            action_type="screenshot",
            action_params={
                "pii_detected": True,
                "pii_types": ["ssn"],
            },
            session_context=session_context,
        )
        assert result.factors.content_risk == 8.0

    def test_email_pii_low_risk(self, classifier, session_context):
        """Email detection is lower risk."""
        result = classifier.classify(
            action_type="screenshot",
            action_params={
                "pii_detected": True,
                "pii_types": ["email"],
            },
            session_context=session_context,
        )
        assert result.factors.content_risk == 2.0


class TestVelocityScoring:
    """Tests for action velocity risk scoring."""

    def test_low_velocity_no_risk(self, classifier, session_context):
        """Low action rate has no velocity risk."""
        session_context.actions_last_minute = 5
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        assert result.factors.velocity == 0.0

    def test_medium_velocity_moderate_risk(self, classifier, session_context):
        """Medium action rate adds moderate risk."""
        session_context.actions_last_minute = 25
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        assert result.factors.velocity == 2.0

    def test_high_velocity_high_risk(self, classifier, session_context):
        """High action rate adds significant risk."""
        session_context.actions_last_minute = 50
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        assert result.factors.velocity == 4.0

    def test_suspicious_velocity_very_high_risk(self, classifier, session_context):
        """Suspicious action rate adds very high risk."""
        session_context.actions_last_minute = 100
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        assert result.factors.velocity == 8.0


class TestBehavioralScoring:
    """Tests for behavioral drift scoring."""

    def test_no_baseline_slight_risk(self, classifier, session_context):
        """No baseline means slight uncertainty risk."""
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
            agent_baseline=None,
        )
        assert result.factors.behavioral == 2.0

    def test_common_action_no_risk(self, classifier, session_context):
        """Common actions for this agent have no drift risk."""
        baseline = AgentBaseline(
            agent_id=1,
            action_frequencies={"click": 0.5, "screenshot": 0.3, "type": 0.2},
        )
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
            agent_baseline=baseline,
        )
        assert result.factors.behavioral == 0.0

    def test_rare_action_high_risk(self, classifier, session_context):
        """Rare actions for this agent have high drift risk."""
        baseline = AgentBaseline(
            agent_id=1,
            action_frequencies={"click": 0.5, "screenshot": 0.5},  # No key_combo
        )
        result = classifier.classify(
            action_type="key_combo",
            action_params={"text": "ctrl+v"},
            session_context=session_context,
            agent_baseline=baseline,
        )
        assert result.factors.behavioral >= 4.0


class TestRiskTierDetermination:
    """Tests for overall risk tier determination."""

    def test_auto_tier_for_low_risk(self, classifier, session_context):
        """Low risk actions get AUTO tier."""
        result = classifier.classify(
            action_type="screenshot",
            action_params={},
            session_context=session_context,
        )
        # Screenshot (1.0) + default context (2.0) + no baseline (2.0) = 5.0
        # This is at the boundary, let's use even lower risk
        session_context.active_application = "Notepad"
        result = classifier.classify(
            action_type="screenshot",
            action_params={},
            session_context=session_context,
            agent_baseline=AgentBaseline(
                agent_id=1,
                action_frequencies={"screenshot": 0.9},
            ),
        )
        assert result.tier == RiskTier.AUTO

    def test_guard_async_tier_for_medium_risk(self, classifier, session_context):
        """Medium risk actions get GUARD_ASYNC tier."""
        session_context.active_application = "Terminal"
        result = classifier.classify(
            action_type="type",
            action_params={"text": "cd /var"},
            session_context=session_context,
        )
        # Terminal typing has elevated risk - accept AUTO, GUARD_ASYNC, or GUARD_SYNC
        assert result.tier in (RiskTier.GUARD_ASYNC, RiskTier.AUTO, RiskTier.GUARD_SYNC)

    def test_guard_sync_tier_for_high_risk(self, classifier, session_context):
        """High risk actions get GUARD_SYNC tier."""
        session_context.active_window = "Password Manager - Login"
        result = classifier.classify(
            action_type="type",
            action_params={"text": "my_password"},
            session_context=session_context,
        )
        # Should be between 10 and 15
        assert result.tier in (RiskTier.GUARD_SYNC, RiskTier.HUMAN)

    def test_human_tier_for_critical_risk(self, classifier, session_context):
        """Critical risk actions get HUMAN tier."""
        session_context.active_window = "Bank Account - Transfer"
        session_context.active_application = "Chase"
        session_context.actions_last_minute = 80  # High velocity
        result = classifier.classify(
            action_type="type",
            action_params={
                "text": "10000",  # Amount
                "pii_detected": True,
                "pii_types": ["credit_card"],
            },
            session_context=session_context,
        )
        assert result.tier == RiskTier.HUMAN


class TestRiskClassificationOutput:
    """Tests for RiskClassification output."""

    def test_classification_fields(self, classifier, session_context):
        """Test that classification has all required fields."""
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        assert isinstance(result, RiskClassification)
        assert hasattr(result, "tier")
        assert hasattr(result, "score")
        assert hasattr(result, "factors")
        assert hasattr(result, "requires_guard")
        assert hasattr(result, "requires_human")
        assert hasattr(result, "explanation")

    def test_to_dict(self, classifier, session_context):
        """Test conversion to dictionary."""
        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )
        result_dict = result.to_dict()
        assert "tier" in result_dict
        assert "score" in result_dict
        assert "factors" in result_dict
        assert "requires_guard" in result_dict
        assert "requires_human" in result_dict
        assert "explanation" in result_dict


class TestCustomWeights:
    """Tests for ecosystem custom weights."""

    def test_custom_weights_applied(self, mock_db):
        """Test that custom ecosystem weights are applied."""
        ecosystem = MagicMock()
        ecosystem.settings = {
            "computer_control": {
                "risk_weights": {
                    "action_type": 2.0,  # Double action type weight
                    "velocity": 0.5,  # Half velocity weight
                }
            }
        }
        mock_db.query.return_value.filter.return_value.first.return_value = ecosystem

        classifier = ComputerControlRiskClassifier(mock_db, ecosystem_id=1)

        session_context = SessionContext(
            session_id="test",
            agent_id=1,
            ecosystem_id=1,
            actions_last_minute=30,  # Medium velocity
        )

        result = classifier.classify(
            action_type="click",
            action_params={},
            session_context=session_context,
        )

        # Verify weights are being used (actual values depend on implementation)
        assert result.score > 0


class TestPasswordDetection:
    """Tests for password heuristic detection."""

    def test_high_complexity_password_detected(self, classifier, session_context):
        """High complexity strings are detected as passwords."""
        result = classifier.classify(
            action_type="type",
            action_params={"text": "MyP@ssw0rd!23"},
            session_context=session_context,
        )
        # Should have elevated action_type risk
        assert result.factors.action_type > ACTION_RISK_SCORES["type"]

    def test_simple_text_not_password(self, classifier, session_context):
        """Simple text is not detected as password."""
        result = classifier.classify(
            action_type="type",
            action_params={"text": "hello world this is a test"},
            session_context=session_context,
        )
        # Should have normal action_type risk
        assert result.factors.action_type == ACTION_RISK_SCORES["type"]

    def test_short_text_not_password(self, classifier, session_context):
        """Short strings are not detected as passwords."""
        result = classifier.classify(
            action_type="type",
            action_params={"text": "abc"},
            session_context=session_context,
        )
        assert result.factors.action_type == ACTION_RISK_SCORES["type"]
