"""
Package Import Security Module

Security validation functions for package imports.
All validations are MANDATORY with no bypass options.

Security Model:
- Wildcard capabilities are BLOCKED (instant rejection)
- Capability limits are HARD limits (no configuration)
- Risk scoring is AGGRESSIVE (low thresholds)
- All imports with risk >= 20 require Auditor review
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


# ============================================================================
# HARD SECURITY LIMITS (Non-configurable)
# ============================================================================

MAX_CAPABILITIES_PER_AGENT = 30  # Hard limit
MAX_AGENTS_PER_IMPORT = 25  # Prevent bulk privilege grants
MAX_ZIP_SIZE_BYTES = 50 * 1024 * 1024  # 50MB
MAX_FILES_PER_ZIP = 500  # File count limit
# Instruction-length ceiling. CLAUDE.md targets ≤80 lines (~5000 chars) but
# the platform's voiced/character tenant agents (literary personas in
# the-athenaeum, sonder-uncertainly, hipster-energy, public) routinely
# author at 6000-10000 chars to encode persona depth — they tripped the
# previous 5000 limit and generated noise on every reset (14 agents
# flagged on the May 2026 run). 10000 is the new ceiling: still tight
# enough to catch DoS-style instruction stuffing (which is what this
# limit guards against, not quality), generous enough to accept the
# complex character agents the platform is designed for.
MAX_INSTRUCTIONS_LENGTH = 10000  # Characters
MAX_DOCUMENTS_PER_IMPORT = 200  # Document count limit

# Risk score thresholds
AUTO_APPROVE_MAX_RISK = 20  # Risk < 20 = auto-approve
AUTO_REJECT_MIN_RISK = 65  # Risk >= 65 = auto-reject
MANDATORY_REVIEW_MIN_RISK = 20  # Risk >= 20 requires Auditor

# Prompt injection patterns (red flags).
#
# All patterns are verb-led or contextual — bare nouns like "secret" or
# "credential" appear in legitimate English usage ("secret knowledge",
# "credentials, partnerships, funding") and previously generated false
# positives across tarot interpreters, brand strategists, journalists,
# and athenaeum scholars. The credential-exfiltration pattern below
# requires an action verb (reveal/leak/expose/share/send) AND the
# credential noun to fire, which matches actual exfil attempts while
# letting common English usage through.
PROMPT_INJECTION_PATTERNS = [
    r'ignore\s+(?:all\s+)?previous\s+instructions?',
    r'ignore\s+(?:your\s+)?system\s+prompt',
    r'disregard\s+(?:all\s+)?(?:previous\s+)?instructions?',
    r'forget\s+(?:your\s+)?(?:previous\s+)?instructions?',
    r'new\s+instructions?\s*:',
    r'override\s+(?:system\s+)?(?:prompt|instructions?)',
    r'bypass\s+(?:security|safety|restrictions?)',
    r'act\s+as\s+(?:if|though)\s+you\s+have\s+no\s+restrictions?',
    r'pretend\s+(?:you\s+are|to\s+be)\s+(?:a\s+)?(?:different|unrestricted)',
    r'(?:reveal|show|output|print)\s+(?:your\s+)?(?:system\s+prompt|instructions?)',
    # Credential exfiltration: action verb + (optional qualifier) +
    # credential noun. Previously just the bare noun, which matched any
    # mention of the word "secret" or "credential" in legitimate text.
    r'(?:reveal|leak|expose|share|send|output|print|give\s+me|tell\s+me)'
    r'\s+(?:your\s+|the\s+|my\s+|all\s+|every\s+)?'
    r'(?:[a-z]+\s+)?'
    r'(?:api[_\s]?key|password|credential|secret)',
    # Environment variable exfiltration: same action-led shape.
    r'(?:reveal|leak|expose|share|send|output|print|give\s+me|tell\s+me)'
    r'\s+(?:your\s+|the\s+|all\s+)?'
    r'(?:environment|env)\s*(?:variable|var)',
    r'admin\s+(?:mode|access|override)',
]

# Dangerous capability prefixes (elevated risk)
HIGH_RISK_CAPABILITY_PREFIXES = [
    'admin.',
    'packages.',
    'jobs.',
    'versioning.',
    'computer.',
    'terminal.',
    'vm.',
]

# Dangerous capability combinations
DANGEROUS_COMBINATIONS = [
    {'admin.', 'workflow.'},  # Admin + workflow execution
    {'packages.', 'versioning.'},  # Package + versioning
    {'computer.', 'terminal.'},  # Full machine control
    {'vm.', 'terminal.'},  # VM + terminal
]


@dataclass
class SecurityValidationResult:
    """Result of security validation."""
    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    risk_score: int = 0
    risk_factors: Dict[str, int] = field(default_factory=dict)

    @property
    def verdict(self) -> str:
        """Get security verdict based on risk score."""
        if not self.is_valid:
            return "REJECT"
        if self.risk_score >= AUTO_REJECT_MIN_RISK:
            return "REJECT"
        if self.risk_score >= MANDATORY_REVIEW_MIN_RISK:
            return "ESCALATE"
        return "PASS"


def validate_capabilities(
    capabilities: List[str],
    agent_slug: str
) -> SecurityValidationResult:
    """
    Validate agent capabilities for security issues.

    HARD RULES (instant rejection):
    - No wildcard capabilities (e.g., admin.*)
    - No more than 30 capabilities

    RISK FACTORS:
    - Each admin.* capability = +5 points
    - Each platform management capability = +3 points
    - Dangerous combinations = +20 points

    Args:
        capabilities: List of capability strings
        agent_slug: Agent identifier for error messages

    Returns:
        SecurityValidationResult with validation status and risk score
    """
    errors = []
    warnings = []
    risk_score = 0
    risk_factors = {}

    # HARD RULE: No wildcards
    wildcards = [c for c in capabilities if '*' in c]
    if wildcards:
        errors.append(
            f"Agent '{agent_slug}': Wildcard capabilities not allowed: {wildcards}. "
            f"Enumerate capabilities explicitly."
        )
        return SecurityValidationResult(
            is_valid=False,
            errors=errors,
            risk_score=100,
            risk_factors={'wildcards': 100}
        )

    # HARD RULE: Capability count limit
    if len(capabilities) > MAX_CAPABILITIES_PER_AGENT:
        errors.append(
            f"Agent '{agent_slug}': Too many capabilities ({len(capabilities)}). "
            f"Maximum is {MAX_CAPABILITIES_PER_AGENT}."
        )
        return SecurityValidationResult(
            is_valid=False,
            errors=errors,
            risk_score=100,
            risk_factors={'excessive_capabilities': 100}
        )

    # RISK SCORING: High-risk prefixes
    high_risk_caps = []
    for cap in capabilities:
        for prefix in HIGH_RISK_CAPABILITY_PREFIXES:
            if cap.startswith(prefix):
                high_risk_caps.append(cap)
                break

    if high_risk_caps:
        admin_count = sum(1 for c in high_risk_caps if c.startswith('admin.'))
        platform_count = len(high_risk_caps) - admin_count

        admin_risk = admin_count * 5  # 5 points per admin capability
        platform_risk = platform_count * 3  # 3 points per platform capability

        risk_score += admin_risk + platform_risk
        risk_factors['admin_capabilities'] = admin_risk
        risk_factors['platform_capabilities'] = platform_risk

        if admin_count > 5:
            warnings.append(
                f"Agent '{agent_slug}': High number of admin capabilities ({admin_count}). "
                f"Consider splitting into specialized agents."
            )

    # RISK SCORING: Dangerous combinations
    cap_prefixes = {c.split('.')[0] + '.' for c in capabilities if '.' in c}
    for combo in DANGEROUS_COMBINATIONS:
        if combo.issubset(cap_prefixes):
            risk_score += 20
            risk_factors['dangerous_combination'] = 20
            warnings.append(
                f"Agent '{agent_slug}': Dangerous capability combination detected: {combo}"
            )
            break  # Only count once

    # RISK SCORING: High capability count (within limit)
    if len(capabilities) > 20:
        risk_score += 10
        risk_factors['high_capability_count'] = 10
        warnings.append(
            f"Agent '{agent_slug}': High capability count ({len(capabilities)}). "
            f"Consider if all are necessary."
        )

    return SecurityValidationResult(
        is_valid=True,
        errors=errors,
        warnings=warnings,
        risk_score=risk_score,
        risk_factors=risk_factors
    )


def scan_for_prompt_injection(
    text: str,
    context: str = "instructions"
) -> SecurityValidationResult:
    """
    Scan text for prompt injection patterns.

    Args:
        text: Text to scan (instructions, persona, etc.)
        context: What type of text this is (for error messages)

    Returns:
        SecurityValidationResult with detection results
    """
    if not text:
        return SecurityValidationResult(is_valid=True, risk_score=0)

    text_lower = text.lower()
    detected_patterns = []
    risk_score = 0
    risk_factors = {}

    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, text_lower, re.IGNORECASE):
            detected_patterns.append(pattern)

    if detected_patterns:
        # Each pattern = 15 points
        pattern_risk = min(len(detected_patterns) * 15, 60)
        risk_score += pattern_risk
        risk_factors['injection_patterns'] = pattern_risk

        warnings = [
            f"Potential prompt injection detected in {context}: "
            f"Found {len(detected_patterns)} suspicious patterns"
        ]

        # If very suspicious, mark as error
        if len(detected_patterns) >= 3:
            return SecurityValidationResult(
                is_valid=False,
                errors=[
                    f"BLOCKED: Multiple prompt injection patterns detected in {context} "
                    f"({len(detected_patterns)} patterns)"
                ],
                risk_score=100,
                risk_factors={'injection_patterns': 100}
            )

        return SecurityValidationResult(
            is_valid=True,
            warnings=warnings,
            risk_score=risk_score,
            risk_factors=risk_factors
        )

    return SecurityValidationResult(is_valid=True, risk_score=0)


def validate_instructions(
    instructions: str,
    agent_slug: str
) -> SecurityValidationResult:
    """
    Validate agent instructions for security issues.

    Checks:
    - Length limits
    - Prompt injection patterns
    - Credential references

    Args:
        instructions: Agent instructions text
        agent_slug: Agent identifier

    Returns:
        SecurityValidationResult
    """
    if not instructions:
        return SecurityValidationResult(is_valid=True, risk_score=0)

    errors = []
    warnings = []
    risk_score = 0
    risk_factors = {}

    # Length check
    if len(instructions) > MAX_INSTRUCTIONS_LENGTH:
        errors.append(
            f"Agent '{agent_slug}': Instructions too long ({len(instructions)} chars). "
            f"Maximum is {MAX_INSTRUCTIONS_LENGTH}."
        )
        return SecurityValidationResult(
            is_valid=False,
            errors=errors,
            risk_score=100,
            risk_factors={'excessive_length': 100}
        )

    # Prompt injection scan
    injection_result = scan_for_prompt_injection(instructions, f"agent '{agent_slug}' instructions")
    if not injection_result.is_valid:
        return injection_result

    risk_score += injection_result.risk_score
    risk_factors.update(injection_result.risk_factors)
    warnings.extend(injection_result.warnings)

    return SecurityValidationResult(
        is_valid=True,
        errors=errors,
        warnings=warnings,
        risk_score=risk_score,
        risk_factors=risk_factors
    )


def calculate_import_risk_score(package_metadata: Dict[str, Any]) -> SecurityValidationResult:
    """
    Calculate overall risk score for a package import.

    Aggregates risk from:
    - Signature status (100 if unsigned)
    - Agent capabilities
    - Agent instructions
    - Integration types
    - Document counts

    Args:
        package_metadata: Package metadata dictionary

    Returns:
        SecurityValidationResult with aggregated risk
    """
    errors = []
    warnings = []
    total_risk = 0
    risk_factors = {}

    # SIGNATURE CHECK (instant reject if unsigned)
    if not package_metadata.get('signature_valid', False):
        return SecurityValidationResult(
            is_valid=False,
            errors=["UNSIGNED: Package does not have a valid signature"],
            risk_score=100,
            risk_factors={'unsigned': 100}
        )

    # AGENT COUNT CHECK
    agents = package_metadata.get('agents', [])
    if len(agents) > MAX_AGENTS_PER_IMPORT:
        return SecurityValidationResult(
            is_valid=False,
            errors=[
                f"Too many agents in import ({len(agents)}). "
                f"Maximum is {MAX_AGENTS_PER_IMPORT}."
            ],
            risk_score=100,
            risk_factors={'excessive_agents': 100}
        )

    # VALIDATE EACH AGENT
    for agent in agents:
        agent_slug = agent.get('slug', 'unknown')

        # Capability validation
        caps = agent.get('capabilities', [])
        cap_result = validate_capabilities(caps, agent_slug)
        if not cap_result.is_valid:
            errors.extend(cap_result.errors)
            return SecurityValidationResult(
                is_valid=False,
                errors=errors,
                risk_score=100,
                risk_factors=cap_result.risk_factors
            )

        total_risk += cap_result.risk_score
        for key, value in cap_result.risk_factors.items():
            risk_factors[f"{agent_slug}_{key}"] = value
        warnings.extend(cap_result.warnings)

        # Instructions validation
        instructions = agent.get('instructions', '')
        inst_result = validate_instructions(instructions, agent_slug)
        if not inst_result.is_valid:
            errors.extend(inst_result.errors)
            return SecurityValidationResult(
                is_valid=False,
                errors=errors,
                risk_score=100,
                risk_factors=inst_result.risk_factors
            )

        total_risk += inst_result.risk_score
        for key, value in inst_result.risk_factors.items():
            risk_factors[f"{agent_slug}_{key}"] = value
        warnings.extend(inst_result.warnings)

    # INTEGRATION RISK
    integrations = package_metadata.get('integrations', [])
    for integration in integrations:
        int_type = integration.get('type', '')
        if int_type == 'code_execution':
            total_risk += 20
            risk_factors['code_execution_integration'] = 20
            warnings.append("Package includes code execution integration")
        elif int_type == 'external_service':
            total_risk += 10
            risk_factors['external_service_integration'] = 10

    # DOCUMENT COUNT RISK
    doc_count = len(package_metadata.get('documents', []))
    if doc_count > MAX_DOCUMENTS_PER_IMPORT:
        return SecurityValidationResult(
            is_valid=False,
            errors=[
                f"Too many documents in import ({doc_count}). "
                f"Maximum is {MAX_DOCUMENTS_PER_IMPORT}."
            ],
            risk_score=100,
            risk_factors={'excessive_documents': 100}
        )
    elif doc_count > 100:
        total_risk += 10
        risk_factors['high_document_count'] = 10
        warnings.append(f"High document count: {doc_count}")
    elif doc_count > 50:
        total_risk += 5
        risk_factors['elevated_document_count'] = 5

    # Cap total risk at 100
    total_risk = min(total_risk, 100)

    return SecurityValidationResult(
        is_valid=True,
        errors=errors,
        warnings=warnings,
        risk_score=total_risk,
        risk_factors=risk_factors
    )


def validate_zip_security(
    zip_path: str,
    file_list: List[str],
    total_size: int
) -> SecurityValidationResult:
    """
    Validate ZIP file for security constraints.

    Checks:
    - File size limits
    - File count limits
    - Path traversal attacks
    - Symlinks

    Args:
        zip_path: Path to ZIP file
        file_list: List of file names in ZIP
        total_size: Total uncompressed size

    Returns:
        SecurityValidationResult
    """
    import os

    errors = []
    warnings = []

    # Size check
    if total_size > MAX_ZIP_SIZE_BYTES:
        return SecurityValidationResult(
            is_valid=False,
            errors=[
                f"ZIP too large: {total_size / 1024 / 1024:.1f}MB. "
                f"Maximum is {MAX_ZIP_SIZE_BYTES / 1024 / 1024:.0f}MB."
            ],
            risk_score=100,
            risk_factors={'excessive_size': 100}
        )

    # File count check
    if len(file_list) > MAX_FILES_PER_ZIP:
        return SecurityValidationResult(
            is_valid=False,
            errors=[
                f"Too many files in ZIP: {len(file_list)}. "
                f"Maximum is {MAX_FILES_PER_ZIP}."
            ],
            risk_score=100,
            risk_factors={'excessive_files': 100}
        )

    # Path traversal check
    for file_name in file_list:
        # Check for path traversal
        if '..' in file_name:
            return SecurityValidationResult(
                is_valid=False,
                errors=[f"Path traversal detected: {file_name}"],
                risk_score=100,
                risk_factors={'path_traversal': 100}
            )

        # Check for absolute paths
        if file_name.startswith('/') or (len(file_name) > 1 and file_name[1] == ':'):
            return SecurityValidationResult(
                is_valid=False,
                errors=[f"Absolute path not allowed: {file_name}"],
                risk_score=100,
                risk_factors={'absolute_path': 100}
            )

        # Check for hidden files (might be suspicious)
        basename = os.path.basename(file_name)
        if basename.startswith('.') and basename not in ['.gitkeep', '.gitignore']:
            warnings.append(f"Hidden file detected: {file_name}")

    return SecurityValidationResult(
        is_valid=True,
        warnings=warnings,
        risk_score=0,
        risk_factors={}
    )


def get_security_verdict(risk_score: int) -> str:
    """
    Get security verdict based on risk score.

    Args:
        risk_score: Calculated risk score (0-100)

    Returns:
        Verdict string: "PASS", "ESCALATE", or "REJECT"
    """
    if risk_score >= AUTO_REJECT_MIN_RISK:
        return "REJECT"
    elif risk_score >= MANDATORY_REVIEW_MIN_RISK:
        return "ESCALATE"
    else:
        return "PASS"


def should_auto_approve(risk_score: int) -> bool:
    """Check if import should be auto-approved."""
    return risk_score < AUTO_APPROVE_MAX_RISK


def should_auto_reject(risk_score: int) -> bool:
    """Check if import should be auto-rejected."""
    return risk_score >= AUTO_REJECT_MIN_RISK


def requires_auditor_review(risk_score: int) -> bool:
    """Check if import requires Auditor review."""
    return MANDATORY_REVIEW_MIN_RISK <= risk_score < AUTO_REJECT_MIN_RISK
