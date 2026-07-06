"""
Security Configuration

Cascading configuration system for security settings.
Supports ecosystem-specific overrides via CascadingConfigManager.
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Default security configuration
DEFAULT_SECURITY_CONFIG: Dict[str, Any] = {
    # Tier 0: Deterministic checker
    "tier0_enabled": True,
    "tier0_max_message_length": 50000,
    "tier0_max_word_repetitions": 50,
    "tier0_custom_blocked_patterns": [],

    # Tier 1: Safety classifier
    "tier1_enabled": False,
    "tier1_model": None,
    "tier1_timeout_seconds": 10.0,
    "tier1_confidence_threshold": 0.7,
    "tier1_max_message_length": 4000,

    # Tier 2: Context injection
    "tier2_enabled": True,
    "tier2_include_issue_details": True,
    "tier2_max_guidelines": 5,
    "tier2_agent_context_message": None,  # Custom message to inject

    # Tier 3: Output validation
    "tier3_enabled": True,
    "tier3_check_system_prompt_leak": True,
    "tier3_check_manipulation": True,
    "tier3_check_harmful_content": True,
    "tier3_check_sensitive_data": True,
    "tier3_custom_blocked_patterns": [],

    # Tier 4: Guard escalation
    "tier4_enabled": True,
    "tier4_auto_escalate_threshold": 0.8,  # Confidence threshold for auto-escalation
    "tier4_escalate_after_n_flags": 3,  # Escalate after N flags in conversation
    "tier4_guard_agent_slug": "guard",

    # General settings
    "sensitivity": "normal",  # "low", "normal", "high", "strict"
    "log_all_checks": False,  # Log all security checks (even passes)
    "additional_guidelines": [],  # Extra guidelines for context injection
}

# Sensitivity presets
SENSITIVITY_PRESETS: Dict[str, Dict[str, Any]] = {
    "low": {
        "tier0_enabled": True,
        "tier1_enabled": False,  # Skip LLM classification
        "tier1_confidence_threshold": 0.9,
        "tier3_check_manipulation": False,
    },
    "normal": {
        # Use defaults
    },
    "high": {
        "tier1_confidence_threshold": 0.6,
        "tier3_check_manipulation": True,
        "tier4_escalate_after_n_flags": 2,
    },
    "strict": {
        "tier1_confidence_threshold": 0.5,
        "tier1_enabled": True,
        "tier3_check_manipulation": True,
        "tier3_check_harmful_content": True,
        "tier4_escalate_after_n_flags": 1,
        "tier4_auto_escalate_threshold": 0.6,
    },
}


@dataclass
class SecurityConfig:
    """Security configuration with all tier settings."""

    # Tier 0: Deterministic
    tier0_enabled: bool = True
    tier0_max_message_length: int = 50000
    tier0_max_word_repetitions: int = 50
    tier0_custom_blocked_patterns: List[str] = field(default_factory=list)

    # Tier 1: Classifier
    tier1_enabled: bool = False
    tier1_model: Optional[str] = None
    tier1_timeout_seconds: float = 10.0
    tier1_confidence_threshold: float = 0.7
    tier1_max_message_length: int = 4000

    # Tier 2: Context injection
    tier2_enabled: bool = True
    tier2_include_issue_details: bool = True
    tier2_max_guidelines: int = 5
    tier2_agent_context_message: Optional[str] = None

    # Tier 3: Output validation
    tier3_enabled: bool = True
    tier3_check_system_prompt_leak: bool = True
    tier3_check_manipulation: bool = True
    tier3_check_harmful_content: bool = True
    tier3_check_sensitive_data: bool = True
    tier3_custom_blocked_patterns: List[str] = field(default_factory=list)

    # Tier 4: Guard escalation
    tier4_enabled: bool = True
    tier4_auto_escalate_threshold: float = 0.8
    tier4_escalate_after_n_flags: int = 3
    tier4_guard_agent_slug: str = "guard"

    # General
    sensitivity: str = "normal"
    log_all_checks: bool = False
    additional_guidelines: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SecurityConfig":
        """Create a SecurityConfig from a dictionary."""
        # Start with defaults
        config_data = dict(DEFAULT_SECURITY_CONFIG)

        # Apply overrides from data first
        for key, value in data.items():
            if key in config_data:
                config_data[key] = value

        # Apply sensitivity preset AFTER user values (presets override for their fields)
        sensitivity = data.get("sensitivity", "normal")
        if sensitivity in SENSITIVITY_PRESETS:
            config_data.update(SENSITIVITY_PRESETS[sensitivity])

        # Create instance
        return cls(
            tier0_enabled=config_data.get("tier0_enabled", True),
            tier0_max_message_length=config_data.get("tier0_max_message_length", 50000),
            tier0_max_word_repetitions=config_data.get("tier0_max_word_repetitions", 50),
            tier0_custom_blocked_patterns=config_data.get("tier0_custom_blocked_patterns", []),
            tier1_enabled=config_data.get("tier1_enabled", False),
            tier1_model=config_data.get("tier1_model"),
            tier1_timeout_seconds=config_data.get("tier1_timeout_seconds", 10.0),
            tier1_confidence_threshold=config_data.get("tier1_confidence_threshold", 0.7),
            tier1_max_message_length=config_data.get("tier1_max_message_length", 4000),
            tier2_enabled=config_data.get("tier2_enabled", True),
            tier2_include_issue_details=config_data.get("tier2_include_issue_details", True),
            tier2_max_guidelines=config_data.get("tier2_max_guidelines", 5),
            tier2_agent_context_message=config_data.get("tier2_agent_context_message"),
            tier3_enabled=config_data.get("tier3_enabled", True),
            tier3_check_system_prompt_leak=config_data.get("tier3_check_system_prompt_leak", True),
            tier3_check_manipulation=config_data.get("tier3_check_manipulation", True),
            tier3_check_harmful_content=config_data.get("tier3_check_harmful_content", True),
            tier3_check_sensitive_data=config_data.get("tier3_check_sensitive_data", True),
            tier3_custom_blocked_patterns=config_data.get("tier3_custom_blocked_patterns", []),
            tier4_enabled=config_data.get("tier4_enabled", True),
            tier4_auto_escalate_threshold=config_data.get("tier4_auto_escalate_threshold", 0.8),
            tier4_escalate_after_n_flags=config_data.get("tier4_escalate_after_n_flags", 3),
            tier4_guard_agent_slug=config_data.get("tier4_guard_agent_slug", "guard"),
            sensitivity=sensitivity,
            log_all_checks=config_data.get("log_all_checks", False),
            additional_guidelines=config_data.get("additional_guidelines", []),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "tier0_enabled": self.tier0_enabled,
            "tier0_max_message_length": self.tier0_max_message_length,
            "tier0_max_word_repetitions": self.tier0_max_word_repetitions,
            "tier0_custom_blocked_patterns": self.tier0_custom_blocked_patterns,
            "tier1_enabled": self.tier1_enabled,
            "tier1_model": self.tier1_model,
            "tier1_timeout_seconds": self.tier1_timeout_seconds,
            "tier1_confidence_threshold": self.tier1_confidence_threshold,
            "tier1_max_message_length": self.tier1_max_message_length,
            "tier2_enabled": self.tier2_enabled,
            "tier2_include_issue_details": self.tier2_include_issue_details,
            "tier2_max_guidelines": self.tier2_max_guidelines,
            "tier2_agent_context_message": self.tier2_agent_context_message,
            "tier3_enabled": self.tier3_enabled,
            "tier3_check_system_prompt_leak": self.tier3_check_system_prompt_leak,
            "tier3_check_manipulation": self.tier3_check_manipulation,
            "tier3_check_harmful_content": self.tier3_check_harmful_content,
            "tier3_check_sensitive_data": self.tier3_check_sensitive_data,
            "tier3_custom_blocked_patterns": self.tier3_custom_blocked_patterns,
            "tier4_enabled": self.tier4_enabled,
            "tier4_auto_escalate_threshold": self.tier4_auto_escalate_threshold,
            "tier4_escalate_after_n_flags": self.tier4_escalate_after_n_flags,
            "tier4_guard_agent_slug": self.tier4_guard_agent_slug,
            "sensitivity": self.sensitivity,
            "log_all_checks": self.log_all_checks,
            "additional_guidelines": self.additional_guidelines,
        }


def get_security_config(
    ecosystem_id: int,
    db: Optional["Session"] = None,
) -> SecurityConfig:
    """
    Get security configuration for an ecosystem with cascading.

    Tries ecosystem-specific settings first, then falls back to admin ecosystem,
    then defaults.

    Args:
        ecosystem_id: The ecosystem ID to get config for
        db: Optional database session (will create one if not provided)

    Returns:
        SecurityConfig for the ecosystem
    """
    try:
        from modules.cascading_config import CascadingConfigManager
        from modules.database import SessionLocal

        close_db = False
        if db is None:
            db = SessionLocal()
            close_db = True

        try:
            cfg_manager = CascadingConfigManager(db)
            settings = cfg_manager.get_setting(
                ecosystem_id=ecosystem_id,
                setting_name="security",
                default=DEFAULT_SECURITY_CONFIG,
            )

            return SecurityConfig.from_dict(settings if isinstance(settings, dict) else DEFAULT_SECURITY_CONFIG)

        finally:
            if close_db:
                db.close()

    except Exception as e:
        logger.warning(f"Error loading security config for ecosystem {ecosystem_id}: {e}")
        return SecurityConfig()


def update_security_config(
    ecosystem_id: int,
    updates: Dict[str, Any],
    db: Optional["Session"] = None,
) -> SecurityConfig:
    """
    Update security configuration for an ecosystem.

    Args:
        ecosystem_id: The ecosystem ID to update
        updates: Dictionary of settings to update
        db: Optional database session

    Returns:
        Updated SecurityConfig
    """
    try:
        from modules.database import SessionLocal
        from modules.models import Ecosystem
        import json

        close_db = False
        if db is None:
            db = SessionLocal()
            close_db = True

        try:
            # Get current settings
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise ValueError(f"Ecosystem {ecosystem_id} not found")

            # Get current security config
            settings = ecosystem.settings or {}
            if not isinstance(settings, dict):
                settings = {}

            security_settings = settings.get("security", {})
            if not isinstance(security_settings, dict):
                security_settings = {}

            # Merge updates
            security_settings.update(updates)
            settings["security"] = security_settings

            # Update ecosystem
            ecosystem.settings = settings
            db.commit()

            logger.info(f"Updated security config for ecosystem {ecosystem_id}")

            return SecurityConfig.from_dict(security_settings)

        finally:
            if close_db:
                db.close()

    except Exception as e:
        logger.error(f"Error updating security config for ecosystem {ecosystem_id}: {e}")
        raise


# Module-level config cache
_config_cache: Dict[int, SecurityConfig] = {}


def get_cached_security_config(ecosystem_id: int) -> SecurityConfig:
    """
    Get security config with caching.

    Args:
        ecosystem_id: Ecosystem ID

    Returns:
        SecurityConfig (potentially cached)
    """
    if ecosystem_id not in _config_cache:
        _config_cache[ecosystem_id] = get_security_config(ecosystem_id)
    return _config_cache[ecosystem_id]


def clear_config_cache(ecosystem_id: Optional[int] = None):
    """
    Clear the config cache.

    Args:
        ecosystem_id: Specific ecosystem to clear, or None for all
    """
    global _config_cache
    if ecosystem_id is not None:
        _config_cache.pop(ecosystem_id, None)
    else:
        _config_cache.clear()
