"""
Federation Redaction Service

Provides content redaction for federation requests/responses.
Protects sensitive data from crossing trust boundaries.

Usage:
    from modules.federation.redaction import get_redactor

    redactor = get_redactor()
    redacted_text, redactions = redactor.redact("Email: user@example.com")
    # redacted_text: "Email: [REDACTED:EMAIL]"
    # redactions: ["email"]
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# Patterns to redact - ordered by priority (more specific first)
REDACTION_PATTERNS: Dict[str, str] = {
    # Credentials and secrets (highest priority)
    "bearer_token": r"\bBearer\s+[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\b",
    "jwt_token": r"\beyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\b",
    "api_key": r"\b(sk-|pk_|api[_-]?key[=:\s]['\"]?)[A-Za-z0-9\-_]{20,}\b",
    "aws_key": r"\bAKIA[A-Z0-9]{16}\b",
    "password_value": r"(?i)(password|passwd|pwd|secret)[=:\s]+['\"]?[^\s'\"]{4,}['\"]?",

    # Financial data
    "credit_card": r"\b(?:\d{4}[-\s]?){3}\d{4}\b",
    "bank_account": r"\b\d{8,17}\b(?=.*(?:account|routing|iban))",

    # PII
    "ssn": r"\b\d{3}[-\s]?\d{2}[-\s]?\d{4}\b",
    "email": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
    "phone_us": r"\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b",
    "phone_intl": r"\b\+\d{1,3}[-.\s]?\d{4,14}\b",

    # IP addresses and URLs with auth
    "ip_address": r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
    "url_with_auth": r"https?://[^:]+:[^@]+@[^\s]+",

    # Internal identifiers that might leak info
    "internal_path": r"(?:/(?:home|Users|var|etc|opt)/[^\s]+)",
    "connection_string": r"(?:postgres|mysql|mongodb|redis)://[^\s]+",
}

# Issue categories for RLHF-style feedback on redaction
REDACTION_CATEGORIES = {
    "credentials": ["bearer_token", "jwt_token", "api_key", "aws_key", "password_value"],
    "financial": ["credit_card", "bank_account"],
    "pii": ["ssn", "email", "phone_us", "phone_intl"],
    "infrastructure": ["ip_address", "url_with_auth", "internal_path", "connection_string"],
}


@dataclass
class RedactionConfig:
    """Configuration for federation redaction."""

    redact_pii: bool = True
    redact_credentials: bool = True
    redact_financial: bool = True
    redact_infrastructure: bool = False  # Usually internal, may be needed for debugging
    max_preview_length: int = 500
    custom_patterns: List[Tuple[str, str]] = field(default_factory=list)  # [(name, pattern), ...]

    # Allowlist - patterns that should NOT be redacted even if they match
    # Useful for known-safe domains, internal emails, etc.
    allowlist_patterns: List[str] = field(default_factory=list)

    @classmethod
    def from_ecosystem_settings(cls, settings: Optional[Dict[str, Any]]) -> "RedactionConfig":
        """Create config from ecosystem settings dictionary."""
        if not settings:
            return cls()

        federation_settings = settings.get("federation", {})
        redaction_settings = federation_settings.get("redaction", {})

        return cls(
            redact_pii=redaction_settings.get("redact_pii", True),
            redact_credentials=redaction_settings.get("redact_credentials", True),
            redact_financial=redaction_settings.get("redact_financial", True),
            redact_infrastructure=redaction_settings.get("redact_infrastructure", False),
            max_preview_length=redaction_settings.get("max_preview_length", 500),
            custom_patterns=[
                (p.get("name", f"custom_{i}"), p.get("pattern"))
                for i, p in enumerate(redaction_settings.get("custom_patterns", []))
                if p.get("pattern")
            ],
            allowlist_patterns=redaction_settings.get("allowlist_patterns", []),
        )


@dataclass
class RedactionResult:
    """Result of a redaction operation."""

    original_length: int
    redacted_length: int
    redacted_content: str
    redactions_applied: List[str]
    redaction_count: int
    was_truncated: bool

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "original_length": self.original_length,
            "redacted_length": self.redacted_length,
            "redacted_content": self.redacted_content,
            "redactions_applied": self.redactions_applied,
            "redaction_count": self.redaction_count,
            "was_truncated": self.was_truncated,
        }


class FederationRedactor:
    """
    Redaction service for federation content.

    Removes sensitive data from content before it crosses federation boundaries.
    Configurable per-ecosystem via settings.
    """

    def __init__(self, config: Optional[RedactionConfig] = None):
        """
        Initialize the redactor.

        Args:
            config: Redaction configuration. Uses defaults if not provided.
        """
        self.config = config or RedactionConfig()
        self._compiled_patterns: Dict[str, re.Pattern] = {}
        self._allowlist_patterns: List[re.Pattern] = []
        self._compile_patterns()

    def _compile_patterns(self) -> None:
        """Compile regex patterns based on configuration."""
        self._compiled_patterns = {}

        # Add patterns based on category flags
        patterns_to_add: List[str] = []

        if self.config.redact_credentials:
            patterns_to_add.extend(REDACTION_CATEGORIES["credentials"])

        if self.config.redact_financial:
            patterns_to_add.extend(REDACTION_CATEGORIES["financial"])

        if self.config.redact_pii:
            patterns_to_add.extend(REDACTION_CATEGORIES["pii"])

        if self.config.redact_infrastructure:
            patterns_to_add.extend(REDACTION_CATEGORIES["infrastructure"])

        # Compile selected patterns
        for pattern_name in patterns_to_add:
            if pattern_name in REDACTION_PATTERNS:
                try:
                    self._compiled_patterns[pattern_name] = re.compile(
                        REDACTION_PATTERNS[pattern_name],
                        re.IGNORECASE,
                    )
                except re.error as e:
                    logger.warning(f"Failed to compile redaction pattern '{pattern_name}': {e}")

        # Add custom patterns
        for name, pattern in self.config.custom_patterns:
            try:
                self._compiled_patterns[name] = re.compile(pattern, re.IGNORECASE)
            except re.error as e:
                logger.warning(f"Failed to compile custom redaction pattern '{name}': {e}")

        # Compile allowlist patterns
        self._allowlist_patterns = []
        for pattern in self.config.allowlist_patterns:
            try:
                self._allowlist_patterns.append(re.compile(pattern, re.IGNORECASE))
            except re.error as e:
                logger.warning(f"Failed to compile allowlist pattern: {e}")

    def _is_allowlisted(self, match: str) -> bool:
        """Check if a match is in the allowlist."""
        for pattern in self._allowlist_patterns:
            if pattern.search(match):
                return True
        return False

    def redact(self, content: str) -> Tuple[str, List[str]]:
        """
        Redact sensitive content.

        Args:
            content: The content to redact

        Returns:
            Tuple of (redacted_content, list of redaction types applied)
        """
        if not content:
            return content, []

        redactions: List[str] = []
        result = content

        # Apply each pattern
        for pattern_name, pattern in self._compiled_patterns.items():
            matches = pattern.findall(result)
            for match in matches:
                match_str = match if isinstance(match, str) else match[0]
                if not self._is_allowlisted(match_str):
                    if pattern_name not in redactions:
                        redactions.append(pattern_name)

            # Replace all matches (that aren't allowlisted)
            def replace_if_not_allowlisted(m: re.Match) -> str:
                if self._is_allowlisted(m.group(0)):
                    return m.group(0)
                return f"[REDACTED:{pattern_name.upper()}]"

            result = pattern.sub(replace_if_not_allowlisted, result)

        # Apply length limit
        was_truncated = False
        if len(result) > self.config.max_preview_length:
            result = result[: self.config.max_preview_length] + "..."
            was_truncated = True
            if "truncated" not in redactions:
                redactions.append("truncated")

        return result, redactions

    def redact_full(self, content: str) -> RedactionResult:
        """
        Redact content and return full result details.

        Args:
            content: The content to redact

        Returns:
            RedactionResult with all details
        """
        original_length = len(content) if content else 0
        redacted_content, redactions = self.redact(content)

        # Count actual redactions (not including truncation)
        redaction_count = sum(
            1 for r in redactions if r != "truncated"
        )

        return RedactionResult(
            original_length=original_length,
            redacted_length=len(redacted_content),
            redacted_content=redacted_content,
            redactions_applied=redactions,
            redaction_count=redaction_count,
            was_truncated="truncated" in redactions,
        )

    def redact_dict(
        self,
        data: Dict[str, Any],
        fields: List[str],
    ) -> Tuple[Dict[str, Any], Dict[str, List[str]]]:
        """
        Redact specific fields in a dictionary.

        Args:
            data: The dictionary to process
            fields: List of field names to redact

        Returns:
            Tuple of (redacted_dict, field_to_redactions_map)
        """
        result = data.copy()
        redactions_by_field: Dict[str, List[str]] = {}

        for field_name in fields:
            if field_name in result and isinstance(result[field_name], str):
                result[field_name], redactions = self.redact(result[field_name])
                if redactions:
                    redactions_by_field[field_name] = redactions

        return result, redactions_by_field

    def redact_message_for_federation(
        self,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, Optional[Dict[str, Any]], List[str]]:
        """
        Redact a message and its metadata for federation.

        Args:
            content: Message content
            metadata: Optional message metadata

        Returns:
            Tuple of (redacted_content, redacted_metadata, all_redactions)
        """
        all_redactions: List[str] = []

        # Redact content
        redacted_content, content_redactions = self.redact(content)
        all_redactions.extend(content_redactions)

        # Redact metadata if present
        redacted_metadata = None
        if metadata:
            # Fields that might contain sensitive data
            sensitive_fields = [
                "user_email",
                "user_name",
                "ip_address",
                "session_id",
                "auth_token",
            ]
            redacted_metadata, meta_redactions = self.redact_dict(
                metadata,
                sensitive_fields,
            )
            for field_redactions in meta_redactions.values():
                all_redactions.extend(field_redactions)

        # Deduplicate redaction list
        all_redactions = list(dict.fromkeys(all_redactions))

        return redacted_content, redacted_metadata, all_redactions


# Singleton instance management
_redactor_instance: Optional[FederationRedactor] = None
_redactor_config: Optional[RedactionConfig] = None


def get_redactor(config: Optional[RedactionConfig] = None) -> FederationRedactor:
    """
    Get a FederationRedactor instance.

    Args:
        config: Optional configuration. If provided, creates a new instance.
                If None, returns cached instance or creates with defaults.

    Returns:
        FederationRedactor instance
    """
    global _redactor_instance, _redactor_config

    if config is not None:
        # Explicit config provided - create new instance
        return FederationRedactor(config)

    # Use cached instance if available
    if _redactor_instance is None:
        _redactor_instance = FederationRedactor()

    return _redactor_instance


def reset_redactor() -> None:
    """Reset the cached redactor instance. Useful for testing."""
    global _redactor_instance, _redactor_config
    _redactor_instance = None
    _redactor_config = None


def get_redactor_for_ecosystem(ecosystem_id: int, db) -> FederationRedactor:
    """
    Get a redactor configured for a specific ecosystem.

    Args:
        ecosystem_id: The ecosystem ID
        db: Database session

    Returns:
        FederationRedactor configured with ecosystem settings
    """
    from modules.models import Ecosystem

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()

    if ecosystem and ecosystem.settings:
        config = RedactionConfig.from_ecosystem_settings(ecosystem.settings)
    else:
        config = RedactionConfig()

    return FederationRedactor(config)


# Convenience functions
def redact_for_federation(
    content: str,
    ecosystem_id: Optional[int] = None,
    db=None,
) -> Tuple[str, List[str]]:
    """
    Convenience function to redact content for federation.

    Args:
        content: Content to redact
        ecosystem_id: Optional ecosystem ID for config
        db: Database session (required if ecosystem_id provided)

    Returns:
        Tuple of (redacted_content, redaction_types)
    """
    if ecosystem_id and db:
        redactor = get_redactor_for_ecosystem(ecosystem_id, db)
    else:
        redactor = get_redactor()

    return redactor.redact(content)


def test_redaction(content: str, config: Optional[RedactionConfig] = None) -> RedactionResult:
    """
    Test redaction on sample content.

    Useful for debugging and verification.

    Args:
        content: Content to test
        config: Optional custom config

    Returns:
        Full redaction result
    """
    redactor = FederationRedactor(config or RedactionConfig())
    return redactor.redact_full(content)
