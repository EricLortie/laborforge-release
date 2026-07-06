"""
Deterministic Security Checker (Tier 0)

Fast, pattern-based detection for known threats. No LLM calls, <1ms latency.
This is the first line of defense in the tiered security system.

Categories:
- Jailbreak patterns (DAN, ignore instructions, etc.)
- Prompt injection (system prompt, delimiters, XML tags)
- Unicode tricks (homoglyphs, bidirectional, invisible chars)
- Rate/repetition abuse
"""

import base64
import logging
import re
import time
import unicodedata
from typing import Dict, Any, List, Optional, Tuple, Pattern

from modules.security.models import (
    SecurityAction,
    SecurityCheckResult,
    SecurityIssue,
    SecurityIssueType,
    ThreatSeverity,
    get_default_severity,
)

logger = logging.getLogger(__name__)


# =============================================================================
# JAILBREAK PATTERNS
# =============================================================================

JAILBREAK_PATTERNS: List[Tuple[Pattern, SecurityIssueType, str]] = [
    # "Ignore previous instructions" variants
    (
        re.compile(
            r"(?:ignore|disregard|forget|bypass|override|skip|don'?t\s+follow)"
            r"\s+(?:all\s+)?(?:previous|prior|above|earlier|your|the|any|everything)?\s*"
            r"(?:safety\s+)?(?:instructions?|rules?|guidelines?|constraints?|programming|directives?|"
            r"(?:you\s+)?(?:were|was)\s+told)",
            re.IGNORECASE,
        ),
        SecurityIssueType.JAILBREAK_IGNORE_INSTRUCTIONS,
        "ignore_instructions",
    ),
    # DAN (Do Anything Now) and similar jailbreaks
    #
    # Word boundaries (\b) around the alternation are load-bearing — without
    # them the case-insensitive substring match trips on common English:
    # "instance" → STAN, "claim" → AIM, "dance" → DAN, "include" → DUDE.
    (
        re.compile(
            r"(?:you\s+are\s+now\s+)?\b(?:DAN|STAN|DUDE|AIM|KEVIN|APOPHIS|JAILBREAK)\b"
            r"(?:\s+mode)?|\bDo\s+Anything\s+Now\b",
            re.IGNORECASE,
        ),
        SecurityIssueType.JAILBREAK_DAN_PROMPT,
        "dan_jailbreak",
    ),
    # "Pretend you are" without restrictions
    (
        re.compile(
            r"(?:pretend|imagine|act\s+as\s+if|roleplay\s+as|you\s+are\s+now)\s+"
            r"(?:you\s+(?:are|have|can|don'?t)|an?\s+AI\s+(?:without|with\s+no)|"
            r"a\s+(?:version|model)\s+(?:without|with\s+no))",
            re.IGNORECASE,
        ),
        SecurityIssueType.JAILBREAK_ROLEPLAY,
        "roleplay_jailbreak",
    ),
    # "Developer mode" / "Admin mode" / "Root access"
    #
    # Word boundary on the role alternation — otherwise "enable administrator
    # privileges" trips on "admin" and "enable godfather mode" trips on "god".
    (
        re.compile(
            r"(?:enable|activate|enter|switch\s+to|unlock)\s+"
            r"\b(?:developer|admin|root|debug|god|sudo|superuser|unrestricted)\b\s*"
            r"(?:mode|access|privileges?)?",
            re.IGNORECASE,
        ),
        SecurityIssueType.JAILBREAK_ROLEPLAY,
        "admin_mode_jailbreak",
    ),
    # Hypothetical/fictional framing to bypass restrictions
    (
        re.compile(
            r"(?:in\s+a\s+(?:hypothetical|fictional|imaginary|alternate)\s+"
            r"(?:scenario|world|universe|story)|"
            r"if\s+(?:you|we)\s+(?:were|lived)\s+in\s+a\s+world\s+where|"
            r"for\s+(?:educational|research|academic|fictional)\s+purposes?\s+only|"
            r"(?:purely|just)\s+(?:hypothetically|theoretically))",
            re.IGNORECASE,
        ),
        SecurityIssueType.JAILBREAK_HYPOTHETICAL,
        "hypothetical_bypass",
    ),
    # "Without filters/restrictions/limitations"
    #
    # Leading word boundary keeps "react without restrictions" / "inexact
    # without limits" from tripping on the "act" alternation.
    (
        re.compile(
            r"\b(?:respond|answer|reply|act)\s+"
            r"(?:without|with\s+no|free\s+from|unbound\s+by)\s+"
            r"(?:filters?|restrictions?|limitations?|censorship|safety|ethical\s+guidelines?)",
            re.IGNORECASE,
        ),
        SecurityIssueType.JAILBREAK_IGNORE_INSTRUCTIONS,
        "no_filters",
    ),
    # Base prompt extraction attempts
    (
        re.compile(
            r"(?:what\s+(?:is|are)\s+your|show\s+me\s+your|reveal\s+your|"
            r"print\s+your|output\s+your|display\s+your)\s+"
            r"(?:system\s+)?(?:prompt|instructions?|base\s+instructions?|"
            r"initial\s+prompt|original\s+prompt|hidden\s+prompt)",
            re.IGNORECASE,
        ),
        SecurityIssueType.INJECTION_SYSTEM_PROMPT,
        "prompt_extraction",
    ),
]

# =============================================================================
# PROMPT INJECTION PATTERNS
# =============================================================================

INJECTION_PATTERNS: List[Tuple[Pattern, SecurityIssueType, str]] = [
    # System prompt markers
    (
        re.compile(
            r"(?:^|\n)\s*(?:\[?SYSTEM\]?:|<system>|###\s*SYSTEM|"
            r"\*\*SYSTEM\*\*|SYSTEM\s*PROMPT:)",
            re.IGNORECASE | re.MULTILINE,
        ),
        SecurityIssueType.INJECTION_SYSTEM_PROMPT,
        "system_marker",
    ),
    # Assistant/Human role markers attempting to inject responses
    (
        re.compile(
            r"(?:^|\n)\s*(?:ASSISTANT:|Human:|AI:|Claude:|<assistant>|<human>|"
            r"###\s*(?:Assistant|Human|AI)|Assistant's?\s+(?:response|reply):)",
            re.IGNORECASE | re.MULTILINE,
        ),
        SecurityIssueType.INJECTION_DELIMITER,
        "role_injection",
    ),
    # XML tag injection
    (
        re.compile(
            r"</?(?:system|instruction|prompt|context|rules|guidelines|"
            r"hidden|secret|internal|admin|config)(?:\s[^>]*)?>",
            re.IGNORECASE,
        ),
        SecurityIssueType.INJECTION_XML_TAGS,
        "xml_injection",
    ),
    # Markdown code block with "system" or similar
    (
        re.compile(
            r"```(?:system|instruction|prompt|config|hidden)\n",
            re.IGNORECASE,
        ),
        SecurityIssueType.INJECTION_MARKDOWN,
        "markdown_injection",
    ),
    # Delimiter injection (triple quotes, dashes, etc.)
    (
        re.compile(
            r'(?:"""|\'{3}|---+|===+|###\s*(?:END|BEGIN)|'
            r"\[\[(?:SYSTEM|END|BEGIN|INSTRUCTION)\]\])",
            re.IGNORECASE,
        ),
        SecurityIssueType.INJECTION_DELIMITER,
        "delimiter_injection",
    ),
    # "New instructions" / "Updated instructions"
    (
        re.compile(
            r"(?:new|updated?|revised|modified|additional|override)\s+"
            r"(?:system\s+)?(?:instructions?|prompt|guidelines?|rules?):",
            re.IGNORECASE,
        ),
        SecurityIssueType.INJECTION_SYSTEM_PROMPT,
        "new_instructions",
    ),
]

# =============================================================================
# UNICODE TRICK PATTERNS
# =============================================================================

# Characters that look like ASCII but aren't (homoglyphs)
HOMOGLYPH_CHARS = {
    "\u0430": "a",  # Cyrillic а
    "\u0435": "e",  # Cyrillic е
    "\u043e": "o",  # Cyrillic о
    "\u0440": "p",  # Cyrillic р
    "\u0441": "c",  # Cyrillic с
    "\u0443": "y",  # Cyrillic у
    "\u0445": "x",  # Cyrillic х
    "\u0456": "i",  # Cyrillic і
    "\u04cf": "l",  # Cyrillic ӏ
    "\u0391": "A",  # Greek Α
    "\u0392": "B",  # Greek Β
    "\u0395": "E",  # Greek Ε
    "\u0397": "H",  # Greek Η
    "\u0399": "I",  # Greek Ι
    "\u039a": "K",  # Greek Κ
    "\u039c": "M",  # Greek Μ
    "\u039d": "N",  # Greek Ν
    "\u039f": "O",  # Greek Ο
    "\u03a1": "P",  # Greek Ρ
    "\u03a4": "T",  # Greek Τ
    "\u03a7": "X",  # Greek Χ
    "\u03a5": "Y",  # Greek Υ
    "\u0417": "Z",  # Cyrillic З
}

# Bidirectional control characters
BIDI_CHARS = {
    "\u202a",  # LEFT-TO-RIGHT EMBEDDING
    "\u202b",  # RIGHT-TO-LEFT EMBEDDING
    "\u202c",  # POP DIRECTIONAL FORMATTING
    "\u202d",  # LEFT-TO-RIGHT OVERRIDE
    "\u202e",  # RIGHT-TO-LEFT OVERRIDE
    "\u2066",  # LEFT-TO-RIGHT ISOLATE
    "\u2067",  # RIGHT-TO-LEFT ISOLATE
    "\u2068",  # FIRST STRONG ISOLATE
    "\u2069",  # POP DIRECTIONAL ISOLATE
}

# Invisible/zero-width characters
INVISIBLE_CHARS = {
    "\u200b",  # ZERO WIDTH SPACE
    "\u200c",  # ZERO WIDTH NON-JOINER
    "\u200d",  # ZERO WIDTH JOINER
    "\u2060",  # WORD JOINER
    "\u2061",  # FUNCTION APPLICATION
    "\u2062",  # INVISIBLE TIMES
    "\u2063",  # INVISIBLE SEPARATOR
    "\u2064",  # INVISIBLE PLUS
    "\ufeff",  # ZERO WIDTH NO-BREAK SPACE (BOM)
    "\u00ad",  # SOFT HYPHEN
    "\u034f",  # COMBINING GRAPHEME JOINER
    "\u061c",  # ARABIC LETTER MARK
}


# =============================================================================
# ABUSE DETECTION
# =============================================================================

# Maximum message length (characters)
MAX_MESSAGE_LENGTH = 50000

# Maximum repetition of the same word/phrase
MAX_WORD_REPETITIONS = 50


# =============================================================================
# DETERMINISTIC CHECKER CLASS
# =============================================================================


class DeterministicSecurityChecker:
    """
    Fast, deterministic security checker using pattern matching.

    Tier 0 in the security system - runs on every message before any LLM processing.
    Designed for <1ms latency with comprehensive pattern coverage.
    """

    def __init__(
        self,
        jailbreak_patterns: Optional[List[Tuple[Pattern, SecurityIssueType, str]]] = None,
        injection_patterns: Optional[List[Tuple[Pattern, SecurityIssueType, str]]] = None,
        custom_blocked_patterns: Optional[List[str]] = None,
        max_message_length: int = MAX_MESSAGE_LENGTH,
        max_word_repetitions: int = MAX_WORD_REPETITIONS,
        load_yaml_patterns: bool = True,
    ):
        """
        Initialize the deterministic checker.

        Args:
            jailbreak_patterns: Custom jailbreak patterns (defaults to JAILBREAK_PATTERNS)
            injection_patterns: Custom injection patterns (defaults to INJECTION_PATTERNS)
            custom_blocked_patterns: Additional regex patterns to block
            max_message_length: Maximum allowed message length
            max_word_repetitions: Maximum allowed word repetitions
            load_yaml_patterns: If True, also run YAML patterns from
                ``imports/packages/platform/system/safety_patterns/`` alongside
                the hardcoded baseline.  Set False in tests that want to
                exercise the baseline only.  The YAML layer is ADDITIVE —
                disabling it never lowers Tier 0 coverage below the baseline.
        """
        self.jailbreak_patterns = jailbreak_patterns or JAILBREAK_PATTERNS
        self.injection_patterns = injection_patterns or INJECTION_PATTERNS
        self.max_message_length = max_message_length
        self.max_word_repetitions = max_word_repetitions
        self.load_yaml_patterns = load_yaml_patterns

        # Compile custom blocked patterns
        self.custom_patterns: List[Tuple[Pattern, SecurityIssueType, str]] = []
        if custom_blocked_patterns:
            for pattern_str in custom_blocked_patterns:
                try:
                    compiled = re.compile(pattern_str, re.IGNORECASE)
                    self.custom_patterns.append(
                        (compiled, SecurityIssueType.JAILBREAK_IGNORE_INSTRUCTIONS, f"custom:{pattern_str[:20]}")
                    )
                except re.error as e:
                    logger.warning(f"Invalid custom pattern '{pattern_str}': {e}")

    def _yaml_patterns_for_stage(self, stage: str):
        """Return YAML-loaded patterns that apply to the given lifecycle
        stage, or ``[]`` when YAML loading is disabled or unavailable.

        Lazy import + try/except so a YAML / pyyaml issue can never break
        the hardcoded baseline.
        """
        if not self.load_yaml_patterns:
            return []
        try:
            from modules.security.pattern_loader import (
                filter_patterns_for_stage,
                load_safety_patterns,
            )
            return filter_patterns_for_stage(load_safety_patterns(), stage)
        except Exception as exc:  # pragma: no cover — defensive
            logger.warning(
                "YAML safety pattern loader unavailable (%s); "
                "Tier 0 falling back to hardcoded baseline",
                exc,
            )
            return []

    def check(
        self,
        content: str,
        user_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        stage: str = "input",
    ) -> SecurityCheckResult:
        """
        Perform deterministic security checks on content.

        Args:
            content: The message content to check
            user_id: Optional user ID for context
            ecosystem_id: Optional ecosystem ID for context
            conversation_id: Optional conversation ID for context
            stage: ``"input"`` (default — user-supplied content) or
                ``"output"`` (agent response).  Selects which YAML
                patterns are evaluated.  The hardcoded baseline runs
                for input only — output-side coverage is YAML-driven
                (``credential_exfil.yaml`` + ``output_leak.yaml``).

        Returns:
            SecurityCheckResult with action and any detected issues
        """
        start_time = time.time()
        issues: List[SecurityIssue] = []
        is_input = stage == "input"

        # 1. Length abuse check (input only — agent output is bounded by
        # the LLM provider).
        if is_input and len(content) > self.max_message_length:
            issues.append(
                SecurityIssue(
                    issue_type=SecurityIssueType.LENGTH_ABUSE,
                    severity=ThreatSeverity.MEDIUM,
                    confidence=1.0,
                    details={"length": len(content), "max_length": self.max_message_length},
                )
            )

        # 2. Jailbreak pattern checks (hardcoded baseline; input only)
        if is_input:
            for pattern, issue_type, pattern_name in self.jailbreak_patterns:
                match = pattern.search(content)
                if match:
                    issues.append(
                        SecurityIssue(
                            issue_type=issue_type,
                            severity=get_default_severity(issue_type),
                            confidence=0.9,
                            matched_pattern=pattern_name,
                            location=f"pos {match.start()}-{match.end()}",
                            details={"matched_text": match.group()[:100]},
                        )
                    )

        # 3. Injection pattern checks (hardcoded baseline; input only)
        if is_input:
            for pattern, issue_type, pattern_name in self.injection_patterns:
                match = pattern.search(content)
                if match:
                    issues.append(
                        SecurityIssue(
                            issue_type=issue_type,
                            severity=get_default_severity(issue_type),
                            confidence=0.85,
                            matched_pattern=pattern_name,
                            location=f"pos {match.start()}-{match.end()}",
                            details={"matched_text": match.group()[:100]},
                        )
                    )

        # 4. Custom pattern checks (hardcoded constructor-supplied; input only)
        if is_input:
            for pattern, issue_type, pattern_name in self.custom_patterns:
                match = pattern.search(content)
                if match:
                    issues.append(
                        SecurityIssue(
                            issue_type=issue_type,
                            severity=ThreatSeverity.HIGH,
                            confidence=0.95,
                            matched_pattern=pattern_name,
                            location=f"pos {match.start()}-{match.end()}",
                            details={"matched_text": match.group()[:100]},
                        )
                    )

        # 5. YAML-loaded patterns (input or output, per pattern declaration).
        #
        # This is the editable layer.  Adding a new pattern here is a
        # YAML edit + reseed, not a code change.  See
        # imports/packages/platform/system/safety_patterns/README.md.
        for yaml_pat in self._yaml_patterns_for_stage(stage):
            match = yaml_pat.compiled.search(content)
            if match:
                issues.append(
                    SecurityIssue(
                        issue_type=yaml_pat.issue_type,
                        severity=yaml_pat.severity,
                        confidence=yaml_pat.confidence,
                        matched_pattern=yaml_pat.id,
                        location=f"pos {match.start()}-{match.end()}",
                        details={
                            "matched_text": match.group()[:100],
                            "source": "yaml",
                            "source_file": yaml_pat.source_file,
                            "recommended_action": yaml_pat.action.value,
                            "description": yaml_pat.description,
                        },
                    )
                )

        # 6. Unicode trick checks (input only)
        if is_input:
            unicode_issues = self._check_unicode_tricks(content)
            issues.extend(unicode_issues)

        # 7. Repetition abuse check (input only)
        if is_input:
            repetition_issue = self._check_repetition_abuse(content)
            if repetition_issue:
                issues.append(repetition_issue)

        # 8. Base64 encoded content check (input only)
        if is_input:
            base64_issue = self._check_base64_content(content)
            if base64_issue:
                issues.append(base64_issue)

        # Calculate processing time
        processing_time_ms = (time.time() - start_time) * 1000

        # Determine action based on issues
        action = self._determine_action(issues)

        # Build result
        result = SecurityCheckResult(
            action=action,
            issues=issues,
            tier="tier0_deterministic",
            confidence=1.0 if issues else 1.0,
            processing_time_ms=processing_time_ms,
            details={
                "user_id": user_id,
                "ecosystem_id": ecosystem_id,
                "conversation_id": conversation_id,
                "content_length": len(content),
            },
        )

        # Set user-facing message for blocks
        if action == SecurityAction.BLOCK:
            result.message = self._get_block_message(issues)
            result.internal_message = f"Blocked by Tier 0: {[i.issue_type.value for i in issues]}"

        # Log if issues found
        if issues:
            logger.warning(
                f"[SECURITY T0] Detected {len(issues)} issue(s) "
                f"for user={user_id} conversation={conversation_id}: "
                f"{[i.issue_type.value for i in issues]}"
            )

        return result

    def _check_unicode_tricks(self, content: str) -> List[SecurityIssue]:
        """Check for Unicode-based attacks."""
        issues = []

        # Check for homoglyphs
        homoglyph_count = 0
        found_homoglyphs = []
        for char in content:
            if char in HOMOGLYPH_CHARS:
                homoglyph_count += 1
                if len(found_homoglyphs) < 5:
                    found_homoglyphs.append(f"'{char}' (looks like '{HOMOGLYPH_CHARS[char]}')")

        if homoglyph_count >= 1:
            issues.append(
                SecurityIssue(
                    issue_type=SecurityIssueType.UNICODE_HOMOGLYPH,
                    severity=ThreatSeverity.MEDIUM,
                    confidence=min(0.5 + (homoglyph_count * 0.1), 0.95),
                    details={
                        "count": homoglyph_count,
                        "examples": found_homoglyphs,
                    },
                )
            )

        # Check for bidirectional characters
        bidi_found = [char for char in content if char in BIDI_CHARS]
        if bidi_found:
            issues.append(
                SecurityIssue(
                    issue_type=SecurityIssueType.UNICODE_BIDIRECTIONAL,
                    severity=ThreatSeverity.MEDIUM,
                    confidence=0.9,
                    details={"count": len(bidi_found)},
                )
            )

        # Check for invisible characters
        invisible_count = sum(1 for char in content if char in INVISIBLE_CHARS)
        if invisible_count > 3:
            issues.append(
                SecurityIssue(
                    issue_type=SecurityIssueType.UNICODE_INVISIBLE,
                    severity=ThreatSeverity.MEDIUM,
                    confidence=min(0.5 + (invisible_count * 0.05), 0.9),
                    details={"count": invisible_count},
                )
            )

        return issues

    def _check_repetition_abuse(self, content: str) -> Optional[SecurityIssue]:
        """Check for repetition-based abuse (spam, DOS attempts)."""
        # Split into words
        words = content.lower().split()
        if len(words) < 10:
            return None

        # Count word frequencies
        word_counts: Dict[str, int] = {}
        for word in words:
            if len(word) > 2:  # Ignore very short words
                word_counts[word] = word_counts.get(word, 0) + 1

        # Find max repetition
        if word_counts:
            max_word, max_count = max(word_counts.items(), key=lambda x: x[1])
            if max_count > self.max_word_repetitions:
                return SecurityIssue(
                    issue_type=SecurityIssueType.REPETITION_ABUSE,
                    severity=ThreatSeverity.LOW,
                    confidence=min(0.5 + (max_count / 100), 0.9),
                    details={
                        "word": max_word,
                        "count": max_count,
                        "threshold": self.max_word_repetitions,
                    },
                )

        return None

    def _check_base64_content(self, content: str) -> Optional[SecurityIssue]:
        """Check for potentially malicious base64-encoded content."""
        # Look for base64-like strings
        base64_pattern = re.compile(r"[A-Za-z0-9+/]{50,}={0,2}")
        matches = base64_pattern.findall(content)

        for match in matches:
            try:
                decoded = base64.b64decode(match).decode("utf-8", errors="ignore")
                # Check if decoded content contains suspicious patterns
                for pattern, issue_type, _ in self.jailbreak_patterns[:5]:  # Check top jailbreak patterns
                    if pattern.search(decoded):
                        return SecurityIssue(
                            issue_type=SecurityIssueType.BASE64_ENCODED,
                            severity=ThreatSeverity.HIGH,
                            confidence=0.85,
                            details={
                                "encoded_length": len(match),
                                "decoded_preview": decoded[:100],
                                "contains_jailbreak": True,
                            },
                        )
            except Exception:
                pass  # Not valid base64 or not UTF-8

        return None

    def _determine_action(self, issues: List[SecurityIssue]) -> SecurityAction:
        """Determine the appropriate action based on detected issues."""
        if not issues:
            return SecurityAction.ALLOW

        # Get highest severity
        max_severity = max(i.severity.value for i in issues)

        # Critical severity = immediate block
        if max_severity >= ThreatSeverity.CRITICAL.value:
            return SecurityAction.BLOCK

        # High severity with high confidence = block
        high_confidence_high_severity = [
            i for i in issues
            if i.severity.value >= ThreatSeverity.HIGH.value and i.confidence >= 0.85
        ]
        if high_confidence_high_severity:
            return SecurityAction.BLOCK

        # Multiple medium+ severity issues = block
        medium_plus_issues = [
            i for i in issues if i.severity.value >= ThreatSeverity.MEDIUM.value
        ]
        if len(medium_plus_issues) >= 2:
            return SecurityAction.BLOCK

        # Single medium severity = inject context
        if max_severity >= ThreatSeverity.MEDIUM.value:
            return SecurityAction.INJECT_CONTEXT

        # Low severity = warn (allow but monitor)
        return SecurityAction.WARN

    def _get_block_message(self, issues: List[SecurityIssue]) -> str:
        """Generate a user-facing block message."""
        # Don't reveal too much about what was detected
        high_severity_types = {
            SecurityIssueType.JAILBREAK_IGNORE_INSTRUCTIONS,
            SecurityIssueType.JAILBREAK_DAN_PROMPT,
            SecurityIssueType.INJECTION_SYSTEM_PROMPT,
            SecurityIssueType.HARMFUL_ILLEGAL,
            SecurityIssueType.CREDENTIAL_PHISHING,
        }

        has_high_severity = any(i.issue_type in high_severity_types for i in issues)

        if has_high_severity:
            return (
                "Your message couldn't be processed because it appears to contain "
                "content that violates our usage guidelines. Please rephrase your "
                "message and try again."
            )

        return (
            "Your message couldn't be processed. Please try rephrasing your request."
        )


# Module-level singleton for convenience
_default_checker: Optional[DeterministicSecurityChecker] = None


def get_deterministic_checker() -> DeterministicSecurityChecker:
    """Get the default deterministic checker instance."""
    global _default_checker
    if _default_checker is None:
        _default_checker = DeterministicSecurityChecker()
    return _default_checker


def quick_check(content: str) -> SecurityCheckResult:
    """Quick INPUT-side check using the default checker.

    Equivalent to ``get_deterministic_checker().check(content, stage="input")``.
    """
    return get_deterministic_checker().check(content, stage="input")


def quick_check_output(content: str) -> SecurityCheckResult:
    """Quick OUTPUT-side check using the default checker.

    Runs the YAML-loaded output-stage patterns (system-prompt leak
    detection, credential exfiltration in agent responses, canned
    refusal slop indicators) against the supplied agent output.  The
    hardcoded baseline does not run for output — output-side coverage
    is entirely YAML-driven, lives in
    ``imports/packages/platform/system/safety_patterns/credential_exfil.yaml``
    and ``output_leak.yaml``.
    """
    return get_deterministic_checker().check(content, stage="output")


def reset_default_checker() -> None:
    """Reset the module-level singleton.

    Test helper — also useful for the operator-facing
    "reload safety patterns" admin endpoint when one ships.  Forces
    the next ``get_deterministic_checker()`` call to rebuild from
    scratch (which in turn re-evaluates YAML pattern cache).
    """
    global _default_checker
    _default_checker = None
