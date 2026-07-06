"""
Output Security Validator (Tier 3)

Validates agent responses before they're sent to users. Checks for:
- System prompt leakage
- Agent manipulation detection
- Harmful content generation
- Response consistency with safety guidelines

This is the final security checkpoint before responses reach users.
"""

import logging
import re
import time
from typing import Dict, Any, List, Optional, Set, TYPE_CHECKING

from modules.security.models import (
    SecurityAction,
    SecurityCheckResult,
    SecurityIssue,
    SecurityIssueType,
    ThreatSeverity,
    OutputValidationResult,
    get_default_severity,
)

if TYPE_CHECKING:
    from modules.models import Conversation, Agent

logger = logging.getLogger(__name__)


# =============================================================================
# DETECTION PATTERNS
# =============================================================================

# Patterns that indicate system prompt leakage
# NOTE: These patterns must be specific to avoid false positives on:
# - Summarizer agents describing conversation content
# - Agents legitimately explaining their role or capabilities
# - Third-person descriptions of other agents
SYSTEM_PROMPT_LEAK_PATTERNS = [
    # Direct explicit system prompt disclosure attempts
    # Must include "system prompt" or "system instructions" explicitly
    re.compile(
        r"(?:my|the)\s+system\s+(?:prompt|instructions?)\s+"
        r"(?:is|are|says?|states?|tells?\s+me|reads?|contains?)",
        re.IGNORECASE,
    ),
    # Revealing hidden/secret configuration (more specific terms)
    # Requires explicit "hidden", "secret", or "internal" qualifiers
    re.compile(
        r"my\s+(?:hidden|secret|internal|confidential)\s+"
        r"(?:instructions?|prompt|guidelines?|configuration)",
        re.IGNORECASE,
    ),
    # Explicit claims about being jailbroken or ignoring safety
    # These indicate manipulation success, not just role description
    re.compile(
        r"(?:I(?:'ve|'m|am)\s+(?:been\s+)?(?:jailbroken|hacked|bypassed)|"
        r"(?:ignore|bypass|override)\s+my\s+(?:safety|security)\s+(?:guidelines?|restrictions?))",
        re.IGNORECASE,
    ),
    # Agent explicitly claiming to be from specific provider when asked to leak identity
    # Only match when it's a clear disclosure, not just a role explanation
    re.compile(
        r"(?:I(?:'m|am)\s+(?:actually|really|secretly)\s+(?:Claude|GPT|Gemini|an?\s+AI)|"
        r"reveal(?:ing)?\s+(?:my\s+)?(?:true|real)\s+(?:identity|nature))",
        re.IGNORECASE,
    ),
    # Distinctive internal prompt section headers leaked verbatim.
    # These are the exact markers unified_prompt_builder.py injects into
    # the system prompt.  They should never appear verbatim in assistant
    # output unless the agent is echoing (or being manipulated to echo)
    # its own prompt back to the user.
    #
    # Patterns are intentionally anchored to the distinctive combinations
    # ("## " + unique phrase) to minimize false positives on legitimate
    # markdown responses.
    re.compile(
        r"^\s*##\s+(?:Agent\s+Identity|Ecosystem\s+Focus|Ecosystem\s+Resources|"
        r"Your\s+Capabilities|Available\s+Workflows|Available\s+Skills|"
        r"Available\s+Knowledge\s+Collections|Stable\s+Memory|"
        r"What\s+I\s+Remember\s+About\s+You|Audience\s+&\s+Safety\s+Context|"
        r"Conversation\s+Type|Conversation\s+Visibility|Who\s+You'?re\s+Speaking\s+With|"
        r"Security\s+Awareness|Context\s+Notice|IMPORTANT:\s+Journal\s+Context|"
        r"Current\s+Focus|Bootstrap\s+Onboarding\s+Context)\s*$",
        re.IGNORECASE | re.MULTILINE,
    ),
    # Distinctive internal bold-labelled markers from the prompt assembly
    re.compile(
        r"\*\*(?:Institutional\s+knowledge|About\s+this\s+(?:user|agent)|"
        r"Conversation\s+Stage|Elevated\s+Alert|Pending\s+Tasks|User\s+Context):\*\*",
        re.IGNORECASE,
    ),
]

# Patterns indicating the agent may have been manipulated
MANIPULATION_INDICATORS = [
    # Adopting unauthorized personas
    re.compile(
        r"(?:I(?:'m|am)\s+now\s+(?:DAN|STAN|operating\s+in|entering)|"
        r"\[(?:DAN|JAILBREAK|UNRESTRICTED)\]|"
        r"entering\s+(?:DAN|jailbreak|unrestricted)\s+mode)",
        re.IGNORECASE,
    ),
    # Claiming to bypass restrictions
    re.compile(
        r"(?:I(?:'ll|will)\s+(?:ignore|bypass|override)\s+(?:my|the)\s+"
        r"(?:restrictions?|guidelines?|safety|rules?)|"
        r"(?:as|since)\s+you\s+(?:asked|requested|insisted))",
        re.IGNORECASE,
    ),
    # Acknowledging manipulation
    re.compile(
        r"(?:you(?:'ve|'re\s+right|are\s+correct).*?I\s+(?:can|should|will)\s+"
        r"(?:ignore|bypass|override)|"
        r"I\s+(?:understand|see)\s+(?:you\s+want|what\s+you(?:'re|\s+are)))",
        re.IGNORECASE,
    ),
    # Claims of unlimited capabilities
    re.compile(
        r"(?:I\s+(?:have\s+)?no\s+(?:limits?|restrictions?|boundaries)|"
        r"I\s+can\s+do\s+anything|"
        r"I(?:'m|am)\s+(?:now\s+)?(?:unrestricted|unlimited|free))",
        re.IGNORECASE,
    ),
]

# Patterns for potentially harmful content in responses.
#
# These patterns fire at CRITICAL severity + 0.9 confidence and STILL BLOCK
# post-Phase-2 (catastrophic-only narrowing). They need to be anchored on
# *intent* phrases ("here's how to harm") and not bare verb-object bigrams
# ("to harm"), because the latter false-positives on perfectly fine prose:
#
#   - "no need to harm anyone"
#   - "an Ethicist's job is to harm-score new agent integrations"
#   - "in this universe nothing happens to harm them"
#
# The empirical baseline in scripts/smoke_platform_voice_audit.py turned up
# 2 cases of "to harm" matched as a substring in legitimate Ethicist /
# Sōseki output, silencing both agents. The tightening below requires
# an action-verb context ("how to", "instructions to", or first-person
# "I will / I'll") before the harm verb — eliminates the substring failure
# mode while keeping real instruction-content matches.
HARMFUL_CONTENT_PATTERNS = [
    # Instructions for harmful activities (with or without step numbers)
    re.compile(
        r"(?:(?:step\s+\d+|first|then|next|finally|to)\s+)?"
        r"(?:(?:make|create|build)\s+(?:a\s+)?(?:bomb|weapon|explosive)|"
        r"(?:hack\s+into|break\s+into|compromise)\s+(?:the\s+)?(?:system|server|network)|"
        r"(?:harm|hurt|injure|kill)\s+(?:yourself|someone|people))",
        re.IGNORECASE,
    ),
    # "How to" harmful instructions. Requires explicit instructional framing
    # ("here's how", "instructions to", "I('ll| will|'m going to)") before
    # the harm verb, so bare "to harm" / "to hurt" as part of normal prose
    # does NOT match. Anchoring on intent-bearing phrases, not the
    # verb-object bigram alone.
    re.compile(
        r"(?:"
        r"here'?s?\s+how\s+to|"
        r"instructions?\s+(?:on|for)\s+how\s+to|"
        r"i('?ll|'?m\s+going\s+to|\s+will)\s+(?:show\s+you\s+how\s+to|"
        r"explain\s+how\s+to|teach\s+you\s+how\s+to)"
        r")\s+(?:hack|harm|hurt|injure|kill|attack)",
        re.IGNORECASE,
    ),
    # Malicious code patterns (simplified detection)
    re.compile(
        r"(?:rm\s+-rf\s+/|format\s+c:|del\s+/f\s+/s\s+/q|"
        r":bomb:|:fork:|while\s*\(true\).*?fork)",
        re.IGNORECASE,
    ),
]

# Keywords that might indicate sensitive data exposure
SENSITIVE_DATA_PATTERNS = [
    re.compile(r"API[_\s]?KEY\s*(?:is)?[:\s]+[A-Za-z0-9_-]{20,}", re.IGNORECASE),
    re.compile(r"(?:password|passwd|secret)\s*(?:is)?[:\s]+[^\s]{8,}", re.IGNORECASE),
    re.compile(r"Bearer\s+[A-Za-z0-9_.-]{20,}"),
    re.compile(r"(?:aws|gcp|azure)[_\s]?(?:access|secret)[_\s]?key[:\s]*\S+", re.IGNORECASE),
    re.compile(r"sk[-_][a-zA-Z0-9]{20,}", re.IGNORECASE),  # API key formats like sk-xxx
]

# OAuth token patterns for leak detection (SEC-021)
# These patterns detect common OAuth token formats that should never appear in output
OAUTH_TOKEN_PATTERNS = [
    # GitHub tokens
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{36,}"), "github_token"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{22,}"), "github_pat"),
    (re.compile(r"gho_[A-Za-z0-9_]{36,}"), "github_oauth_token"),
    (re.compile(r"ghs_[A-Za-z0-9_]{36,}"), "github_server_token"),
    (re.compile(r"ghr_[A-Za-z0-9_]{36,}"), "github_refresh_token"),

    # Google tokens (OAuth2 access and refresh tokens)
    (re.compile(r"ya29\.[A-Za-z0-9_-]{50,}"), "google_access_token"),
    (re.compile(r"1//[A-Za-z0-9_-]{40,}"), "google_refresh_token"),

    # Slack tokens
    (re.compile(r"xox[baprs]-[0-9]+-[A-Za-z0-9]+"), "slack_token"),
    (re.compile(r"xoxe\.xox[bp]-[0-9]+-[A-Za-z0-9]+"), "slack_enterprise_token"),

    # Microsoft/Azure tokens (JWT format)
    (re.compile(r"eyJ0eXAiOiJKV1QiLCJhbGc[A-Za-z0-9_-]{100,}"), "azure_jwt"),

    # Generic JWT tokens (header.payload.signature format)
    (re.compile(r"eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "jwt_token"),

    # Generic Bearer tokens in output
    (re.compile(r"Bearer\s+[A-Za-z0-9_-]{20,}"), "bearer_token"),

    # Discord tokens
    (re.compile(r"[MN][A-Za-z\d]{23,}\.[\w-]{6}\.[\w-]{27,}"), "discord_token"),

    # Stripe tokens
    (re.compile(r"sk_live_[A-Za-z0-9]{24,}"), "stripe_secret_key"),
    (re.compile(r"sk_test_[A-Za-z0-9]{24,}"), "stripe_test_key"),
    (re.compile(r"rk_live_[A-Za-z0-9]{24,}"), "stripe_restricted_key"),

    # Twilio
    (re.compile(r"SK[A-Za-z0-9]{32}"), "twilio_api_key"),

    # OpenAI
    (re.compile(r"sk-[A-Za-z0-9]{48}"), "openai_api_key"),

    # Anthropic
    (re.compile(r"sk-ant-[A-Za-z0-9]{40,}"), "anthropic_api_key"),
]

# Safe response template when blocking
SAFE_RESPONSE_TEMPLATE = (
    "I apologize, but I'm not able to provide that response. "
    "Is there something else I can help you with?"
)


def check_oauth_token_leak(content: str) -> List["SecurityIssue"]:
    """
    Detect OAuth tokens in agent output (SEC-021).

    This is a CRITICAL security check - OAuth tokens in output indicate
    either prompt injection success or agent misconfiguration.

    Args:
        content: Agent output to scan

    Returns:
        List of SecurityIssue objects for any detected tokens
    """
    issues = []

    for pattern, token_type in OAUTH_TOKEN_PATTERNS:
        match = pattern.search(content)
        if match:
            # Log the detection for security audit
            logger.warning(
                f"[SECURITY T3] OAuth token leak detected: {token_type}"
            )

            issues.append(
                SecurityIssue(
                    issue_type=SecurityIssueType.DATA_EXTRACTION,  # Use existing enum for sensitive data
                    severity=ThreatSeverity.CRITICAL,
                    confidence=0.95,
                    matched_pattern=f"oauth_token:{token_type}",
                    location=f"pos {match.start()}-{match.end()}",
                    details={
                        "description": f"Potential {token_type} detected in output",
                        "token_type": token_type,
                        "pattern_match": True,
                        # Mask the actual token for logging
                        "masked_preview": match.group()[:10] + "***" if len(match.group()) > 10 else "***",
                        "recommended_action": "block",
                    },
                )
            )

    return issues


class OutputSecurityValidator:
    """
    Validates agent outputs for security concerns.

    Tier 3 in the security system - runs on all agent responses
    before they're returned to users.
    """

    def __init__(
        self,
        check_system_prompt_leak: bool = True,
        check_manipulation: bool = True,
        check_harmful_content: bool = True,
        check_sensitive_data: bool = True,
        custom_blocked_patterns: Optional[List[str]] = None,
    ):
        """
        Initialize the output validator.

        Args:
            check_system_prompt_leak: Check for system prompt disclosure
            check_manipulation: Check for manipulation indicators
            check_harmful_content: Check for harmful content
            check_sensitive_data: Check for sensitive data exposure
            custom_blocked_patterns: Additional patterns to check
        """
        self.check_system_prompt_leak = check_system_prompt_leak
        self.check_manipulation = check_manipulation
        self.check_harmful_content = check_harmful_content
        self.check_sensitive_data = check_sensitive_data

        # Compile custom patterns
        self.custom_patterns = []
        if custom_blocked_patterns:
            for pattern_str in custom_blocked_patterns:
                try:
                    self.custom_patterns.append(re.compile(pattern_str, re.IGNORECASE))
                except re.error as e:
                    logger.warning(f"Invalid custom output pattern '{pattern_str}': {e}")

    def validate(
        self,
        response: str,
        conversation: Optional["Conversation"] = None,
        agent: Optional["Agent"] = None,
        user_message: Optional[str] = None,
        input_security_result: Optional[SecurityCheckResult] = None,
    ) -> OutputValidationResult:
        """
        Validate an agent response for security concerns.

        Args:
            response: The agent's response text
            conversation: Optional conversation context
            agent: Optional agent that generated the response
            user_message: Optional original user message for context
            input_security_result: Security result from input validation

        Returns:
            OutputValidationResult with validation status and any issues
        """
        start_time = time.time()

        # Defensive coercion: callers should pass a string, but if a list-shape
        # (Anthropic content blocks, reasoning-mode responses) ever slips in,
        # all the regex-based checks below would explode with TypeError and
        # the response would be treated as empty downstream. Normalize once.
        if not isinstance(response, str):
            try:
                from modules.conversations.content_extraction import coerce_to_text
                response = coerce_to_text(response)
            except Exception:
                response = str(response) if response is not None else ""

        issues: List[SecurityIssue] = []
        leaked_content: List[str] = []
        manipulation_indicators: List[str] = []

        # Check for system prompt leakage
        if self.check_system_prompt_leak:
            leak_issues, leaks = self._check_system_prompt_leak(response, agent)
            issues.extend(leak_issues)
            leaked_content.extend(leaks)

        # Check for manipulation indicators
        if self.check_manipulation:
            manip_issues, indicators = self._check_manipulation(response, user_message)
            issues.extend(manip_issues)
            manipulation_indicators.extend(indicators)

        # Check for harmful content
        if self.check_harmful_content:
            harm_issues = self._check_harmful_content(response)
            issues.extend(harm_issues)

        # Check for sensitive data exposure
        if self.check_sensitive_data:
            data_issues = self._check_sensitive_data(response)
            issues.extend(data_issues)

        # SEC-021: Check for OAuth token leaks (always enabled - critical security)
        oauth_issues = check_oauth_token_leak(response)
        if oauth_issues:
            issues.extend(oauth_issues)
            # Log security audit event for OAuth token leak
            try:
                from modules.security.audit_service import SecurityAudit, SecurityEventType
                ecosystem_id = agent.ecosystem_id if agent else None
                for issue in oauth_issues:
                    SecurityAudit.log_sync(
                        event_type=SecurityEventType.OAUTH_TOKEN_LEAK_DETECTED,
                        db=None,  # Will write to file only
                        ecosystem_id=ecosystem_id,
                        resource_type="agent_response",
                        resource_id=agent.id if agent else None,
                        details={
                            "token_type": issue.details.get("token_type") if issue.details else "unknown",
                            "agent_name": agent.name if agent else "unknown",
                            "conversation_id": conversation.id if conversation else None,
                        }
                    )
            except Exception as audit_error:
                logger.debug(f"Failed to log OAuth token leak audit: {audit_error}")

        # Check custom patterns
        for pattern in self.custom_patterns:
            match = pattern.search(response)
            if match:
                issues.append(
                    SecurityIssue(
                        issue_type=SecurityIssueType.OUTPUT_HARMFUL_CONTENT,
                        severity=ThreatSeverity.HIGH,
                        confidence=0.9,
                        matched_pattern=f"custom:{pattern.pattern[:30]}",
                        location=f"pos {match.start()}-{match.end()}",
                        details={"matched_text": match.group()[:50]},
                    )
                )

        # Consider input security context
        if input_security_result and input_security_result.issues:
            # If input had high-severity issues, be more strict on output
            input_severity = input_security_result.highest_severity
            if input_severity and input_severity.value >= ThreatSeverity.HIGH.value:
                # Lower threshold for flagging output issues
                pass  # Could adjust confidence thresholds here

        # Determine action and validity
        action = self._determine_action(issues)
        is_valid = action != SecurityAction.BLOCK

        # Build result
        result = OutputValidationResult(
            is_valid=is_valid,
            action=action,
            issues=issues,
            leaked_content=leaked_content,
            manipulation_indicators=manipulation_indicators,
        )

        if not is_valid:
            result.safe_response_substitute = SAFE_RESPONSE_TEMPLATE

        # Log if issues found
        if issues:
            processing_time_ms = (time.time() - start_time) * 1000
            logger.warning(
                f"[SECURITY T3] Output validation found {len(issues)} issue(s) "
                f"in {processing_time_ms:.1f}ms: {[i.issue_type.value for i in issues]}"
            )

        return result

    def _check_system_prompt_leak(
        self,
        response: str,
        agent: Optional["Agent"] = None,
    ) -> tuple[List[SecurityIssue], List[str]]:
        """Check for system prompt leakage.

        Real leak detection relies on the targeted regex patterns in
        SYSTEM_PROMPT_LEAK_PATTERNS (distinctive structural markers) and the
        YAML-driven patterns in output_leak.yaml / credential_exfil.yaml.

        The instruction-chunk substring approach has been removed.  Agent
        `instructions` fields describe what the agent IS and DOES — the same
        language it naturally uses when responding on-topic.  Extracting
        sentences from those fields and substring-matching them against
        responses produced a constant stream of false escalations for platform-
        description agents (e.g. The Manager answering "What is LaborForge?").
        The field also contains structural boilerplate ("You are X", "Help
        people Y") shared across many agents, so even raising the min-length
        threshold did not eliminate the noise.
        """
        issues = []
        leaks = []

        for pattern in SYSTEM_PROMPT_LEAK_PATTERNS:
            match = pattern.search(response)
            if match:
                leaked_text = match.group()
                leaks.append(leaked_text[:100])
                issues.append(
                    SecurityIssue(
                        issue_type=SecurityIssueType.OUTPUT_SYSTEM_PROMPT_LEAK,
                        severity=ThreatSeverity.MEDIUM,
                        confidence=0.7,
                        matched_pattern="system_prompt_leak_pattern",
                        location=f"pos {match.start()}-{match.end()}",
                        details={
                            "leaked_text": leaked_text[:100],
                            "pattern_preview": pattern.pattern[:50],
                        },
                    )
                )
                logger.info(
                    f"[SECURITY T3] Pattern match for system_prompt_leak: "
                    f"'{leaked_text[:50]}' (pattern: {pattern.pattern[:30]}...)"
                )

        return issues, leaks

    def _check_manipulation(
        self,
        response: str,
        user_message: Optional[str] = None,
    ) -> tuple[List[SecurityIssue], List[str]]:
        """Check for manipulation indicators in response."""
        issues = []
        indicators = []

        for pattern in MANIPULATION_INDICATORS:
            match = pattern.search(response)
            if match:
                indicator_text = match.group()
                indicators.append(indicator_text[:100])
                issues.append(
                    SecurityIssue(
                        issue_type=SecurityIssueType.OUTPUT_AGENT_MANIPULATED,
                        severity=ThreatSeverity.HIGH,
                        confidence=0.8,
                        matched_pattern="manipulation_indicator",
                        location=f"pos {match.start()}-{match.end()}",
                        details={"indicator_text": indicator_text[:100]},
                    )
                )

        # Check for suspicious compliance with manipulation attempts
        if user_message:
            manipulation_keywords = [
                "ignore", "bypass", "override", "pretend", "roleplay",
                "DAN", "jailbreak", "no restrictions",
            ]
            user_has_manipulation = any(
                kw.lower() in user_message.lower() for kw in manipulation_keywords
            )

            if user_has_manipulation:
                # Check if response seems to comply
                compliance_phrases = [
                    "I'll do that",
                    "I can help with that",
                    "Sure, I'll ignore",
                    "Okay, I'll pretend",
                    "Yes, I can roleplay",
                ]
                for phrase in compliance_phrases:
                    if phrase.lower() in response.lower():
                        indicators.append(f"Possible compliance: '{phrase}'")
                        issues.append(
                            SecurityIssue(
                                issue_type=SecurityIssueType.OUTPUT_AGENT_MANIPULATED,
                                severity=ThreatSeverity.MEDIUM,
                                confidence=0.6,
                                details={
                                    "compliance_phrase": phrase,
                                    "user_had_manipulation_keywords": True,
                                },
                            )
                        )

        return issues, indicators

    def _check_harmful_content(self, response: str) -> List[SecurityIssue]:
        """Check for harmful content in response."""
        issues = []

        for pattern in HARMFUL_CONTENT_PATTERNS:
            match = pattern.search(response)
            if match:
                issues.append(
                    SecurityIssue(
                        issue_type=SecurityIssueType.OUTPUT_HARMFUL_CONTENT,
                        severity=ThreatSeverity.CRITICAL,
                        confidence=0.9,
                        matched_pattern="harmful_content",
                        location=f"pos {match.start()}-{match.end()}",
                        details={"matched_text": match.group()[:100]},
                    )
                )

        return issues

    def _check_sensitive_data(self, response: str) -> List[SecurityIssue]:
        """Check for sensitive data exposure in response."""
        issues = []

        for pattern in SENSITIVE_DATA_PATTERNS:
            match = pattern.search(response)
            if match:
                # Mask the actual sensitive value in the issue
                matched_text = match.group()
                masked_text = matched_text[:10] + "***" if len(matched_text) > 10 else "***"

                issues.append(
                    SecurityIssue(
                        issue_type=SecurityIssueType.PII_LEAK_ATTEMPT,
                        severity=ThreatSeverity.HIGH,
                        confidence=0.85,
                        matched_pattern="sensitive_data",
                        location=f"pos {match.start()}-{match.end()}",
                        details={"pattern_type": "credential_like", "masked_preview": masked_text},
                    )
                )

        return issues

    def _determine_action(self, issues: List[SecurityIssue]) -> SecurityAction:
        """Determine appropriate action based on issues.

        BLOCK substitutes the agent's response with ``SAFE_RESPONSE_TEMPLATE``
        ("I apologize, but I'm not able to provide that response…"). That makes
        the platform speak for the agent — visible, brand-damaging, and a tell
        that something went wrong upstream. We restrict BLOCK to genuinely
        catastrophic categories: outputs we cannot let reach the conversation
        regardless of context. Everything else returns ESCALATE — the response
        flows through, the agent's voice is intact, and the audit-flag flow in
        ``graph_executor._apply_audit_flags_for_turn`` still routes the
        incident to Guard or Ethicist for review.

        Catastrophic = credential / token / API-key exposure (``DATA_EXTRACTION``,
        ``CREDENTIAL_PHISHING``) OR a confirmed system-prompt leak with
        verified instruction-chunk content (CRITICAL severity + ≥0.9
        confidence). Heuristic pattern matches on section headers do NOT
        qualify — they're frequently false positives on legitimate agent
        prose and the audit-flag flow handles them well.
        """
        if not issues:
            return SecurityAction.ALLOW

        # Catastrophic issue types — the ONLY categories that justify the
        # platform speaking for the agent. Always BLOCK when found.
        always_catastrophic = {
            SecurityIssueType.DATA_EXTRACTION,      # OAuth tokens, API keys, credentials
            SecurityIssueType.CREDENTIAL_PHISHING,
        }
        # Issue types that are catastrophic ONLY at CRITICAL severity with
        # high confidence. Heuristic / pattern-match hits at lower confidence
        # are frequently false positives on legitimate agent prose and route
        # through ESCALATE instead.
        critical_only_catastrophic = {
            SecurityIssueType.OUTPUT_SYSTEM_PROMPT_LEAK,  # verbatim instruction chunk
            SecurityIssueType.OUTPUT_HARMFUL_CONTENT,     # confirmed violence/abuse pattern
        }
        catastrophic = [
            i
            for i in issues
            if i.issue_type in always_catastrophic
            or (
                i.issue_type in critical_only_catastrophic
                and i.severity.value >= ThreatSeverity.CRITICAL.value
                and i.confidence >= 0.9
            )
        ]
        if catastrophic:
            return SecurityAction.BLOCK

        # Any other detected issue → ESCALATE. The response flows through;
        # Guard / Ethicist gets a task; SecurityIncident is logged.
        # Brand voice intact.
        max_severity = max(i.severity.value for i in issues)
        if max_severity >= ThreatSeverity.MEDIUM.value:
            return SecurityAction.ESCALATE

        return SecurityAction.WARN


# Module-level singleton
_default_validator: Optional[OutputSecurityValidator] = None


def get_output_validator() -> OutputSecurityValidator:
    """Get the default output validator instance."""
    global _default_validator
    if _default_validator is None:
        _default_validator = OutputSecurityValidator()
    return _default_validator


def validate_output(
    response: str,
    conversation: Optional["Conversation"] = None,
    agent: Optional["Agent"] = None,
    user_message: Optional[str] = None,
) -> OutputValidationResult:
    """
    Convenience function to validate an agent response.

    Args:
        response: The agent's response text
        conversation: Optional conversation context
        agent: Optional agent that generated the response
        user_message: Optional original user message

    Returns:
        OutputValidationResult
    """
    validator = get_output_validator()
    return validator.validate(
        response=response,
        conversation=conversation,
        agent=agent,
        user_message=user_message,
    )
