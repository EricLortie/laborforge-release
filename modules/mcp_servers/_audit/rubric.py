"""
MCP Server Audit Rubric

Defines the scoring system for MCP server audits:
- Grade scale (A-F)
- Scoring dimensions (functionality, security, schema quality, code quality)
- Issue severity levels
- Scoring aggregation

Grade Scale:
- A (90-100): Production-ready, exemplary
- B (80-89): Good, minor improvements needed
- C (70-79): Functional but needs work
- D (60-69): Significant issues
- F (<60): Broken or dangerous
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional, Any


class Grade(Enum):
    """Grade scale for audit results."""
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    F = "F"


# Threshold scores for each grade
GRADE_THRESHOLDS = {
    Grade.A: 90,
    Grade.B: 80,
    Grade.C: 70,
    Grade.D: 60,
    Grade.F: 0,
}


class IssueSeverity(Enum):
    """Severity levels for audit issues."""
    CRITICAL = "critical"  # Security vulnerability or broken functionality
    HIGH = "high"          # Significant issue affecting usability
    MEDIUM = "medium"      # Notable concern but not blocking
    LOW = "low"            # Minor improvement opportunity
    INFO = "info"          # Informational note


@dataclass
class AuditIssue:
    """
    A single issue found during audit.
    """
    severity: IssueSeverity
    category: str  # 'functionality', 'security', 'schema', 'code'
    tool_name: Optional[str]  # Tool affected, if specific to a tool
    issue: str  # Short description
    details: Optional[str] = None  # Extended explanation
    recommendation: Optional[str] = None  # Suggested fix

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "severity": self.severity.value,
            "category": self.category,
            "tool": self.tool_name,
            "issue": self.issue,
            "details": self.details,
            "recommendation": self.recommendation,
        }


@dataclass
class DimensionScore:
    """
    Score for a single audit dimension.
    """
    dimension: str  # 'functionality', 'security', 'schema_quality', 'code_quality'
    points_earned: float
    points_possible: float
    checks_passed: int = 0
    checks_failed: int = 0
    issues: List[AuditIssue] = field(default_factory=list)

    @property
    def percentage(self) -> float:
        """Get percentage score."""
        if self.points_possible == 0:
            return 100.0
        return (self.points_earned / self.points_possible) * 100

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "dimension": self.dimension,
            "points_earned": self.points_earned,
            "points_possible": self.points_possible,
            "percentage": round(self.percentage, 1),
            "checks_passed": self.checks_passed,
            "checks_failed": self.checks_failed,
            "issues": [i.to_dict() for i in self.issues],
        }


@dataclass
class ToolScore:
    """
    Audit score for a single tool.
    """
    tool_name: str
    server_id: int
    server_name: str
    functionality_passed: bool = True
    security_passed: bool = True
    schema_valid: bool = True
    issues: List[AuditIssue] = field(default_factory=list)
    execution_time_ms: Optional[float] = None
    execution_result: Optional[Dict[str, Any]] = None

    @property
    def overall_passed(self) -> bool:
        """Check if tool passed all checks."""
        return self.functionality_passed and self.security_passed and self.schema_valid

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "tool_name": self.tool_name,
            "server_id": self.server_id,
            "server_name": self.server_name,
            "functionality_passed": self.functionality_passed,
            "security_passed": self.security_passed,
            "schema_valid": self.schema_valid,
            "overall_passed": self.overall_passed,
            "execution_time_ms": self.execution_time_ms,
            "issues": [i.to_dict() for i in self.issues],
        }


@dataclass
class AuditScore:
    """
    Complete audit score for a server.
    """
    server_id: int
    server_name: str
    display_name: str

    # Dimension scores
    functionality: DimensionScore = field(default_factory=lambda: DimensionScore(
        dimension="functionality", points_earned=0, points_possible=30
    ))
    security: DimensionScore = field(default_factory=lambda: DimensionScore(
        dimension="security", points_earned=0, points_possible=30
    ))
    schema_quality: DimensionScore = field(default_factory=lambda: DimensionScore(
        dimension="schema_quality", points_earned=0, points_possible=20
    ))
    code_quality: DimensionScore = field(default_factory=lambda: DimensionScore(
        dimension="code_quality", points_earned=0, points_possible=20
    ))

    # Tool-level scores
    tool_scores: Dict[str, ToolScore] = field(default_factory=dict)

    # Metadata
    tools_tested: int = 0
    tools_total: int = 0
    audit_started_at: Optional[datetime] = None
    audit_completed_at: Optional[datetime] = None

    @property
    def total_score(self) -> float:
        """Calculate total score out of 100."""
        return (
            self.functionality.points_earned +
            self.security.points_earned +
            self.schema_quality.points_earned +
            self.code_quality.points_earned
        )

    @property
    def grade(self) -> Grade:
        """Determine letter grade based on total score."""
        score = self.total_score
        if score >= GRADE_THRESHOLDS[Grade.A]:
            return Grade.A
        elif score >= GRADE_THRESHOLDS[Grade.B]:
            return Grade.B
        elif score >= GRADE_THRESHOLDS[Grade.C]:
            return Grade.C
        elif score >= GRADE_THRESHOLDS[Grade.D]:
            return Grade.D
        else:
            return Grade.F

    @property
    def all_issues(self) -> List[AuditIssue]:
        """Get all issues across all dimensions."""
        return (
            self.functionality.issues +
            self.security.issues +
            self.schema_quality.issues +
            self.code_quality.issues
        )

    @property
    def critical_issues(self) -> List[AuditIssue]:
        """Get critical severity issues."""
        return [i for i in self.all_issues if i.severity == IssueSeverity.CRITICAL]

    @property
    def high_issues(self) -> List[AuditIssue]:
        """Get high severity issues."""
        return [i for i in self.all_issues if i.severity == IssueSeverity.HIGH]

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "server_id": self.server_id,
            "server_name": self.server_name,
            "display_name": self.display_name,
            "grade": self.grade.value,
            "total_score": round(self.total_score, 1),
            "tools_tested": self.tools_tested,
            "tools_total": self.tools_total,
            "dimensions": {
                "functionality": self.functionality.to_dict(),
                "security": self.security.to_dict(),
                "schema_quality": self.schema_quality.to_dict(),
                "code_quality": self.code_quality.to_dict(),
            },
            "tool_scores": {k: v.to_dict() for k, v in self.tool_scores.items()},
            "issues_summary": {
                "critical": len(self.critical_issues),
                "high": len(self.high_issues),
                "total": len(self.all_issues),
            },
            "audit_started_at": self.audit_started_at.isoformat() if self.audit_started_at else None,
            "audit_completed_at": self.audit_completed_at.isoformat() if self.audit_completed_at else None,
        }


class AuditRubric:
    """
    Rubric for scoring MCP servers.

    Scoring Dimensions (100 points total):

    1. Functionality (30 points)
       - Tools execute without errors: 10 pts
       - Tools return expected schema: 8 pts
       - Error handling is graceful: 6 pts
       - Timeout handling works: 3 pts
       - Idempotency where expected: 3 pts

    2. Security (30 points)
       - Input validation enforced: 8 pts
       - Permission checks work: 8 pts
       - No credential leakage: 6 pts
       - Rate limiting functional: 4 pts
       - Audit logging complete: 4 pts

    3. Schema Quality (20 points)
       - All properties have types: 5 pts
       - Required fields defined: 5 pts
       - Descriptions meaningful: 5 pts
       - Output schema defined: 5 pts

    4. Code Quality (20 points)
       - Follows framework patterns: 5 pts
       - Error messages helpful: 5 pts
       - No obvious code smells: 5 pts
       - Proper async/await usage: 5 pts
    """

    # Functionality scoring
    FUNC_EXECUTION_NO_ERRORS = 10
    FUNC_SCHEMA_COMPLIANCE = 8
    FUNC_ERROR_HANDLING = 6
    FUNC_TIMEOUT_HANDLING = 3
    FUNC_IDEMPOTENCY = 3

    # Security scoring
    SEC_INPUT_VALIDATION = 8
    SEC_PERMISSION_CHECKS = 8
    SEC_NO_CREDENTIAL_LEAKAGE = 6
    SEC_RATE_LIMITING = 4
    SEC_AUDIT_LOGGING = 4

    # Schema quality scoring
    SCHEMA_TYPES_DEFINED = 5
    SCHEMA_REQUIRED_FIELDS = 5
    SCHEMA_DESCRIPTIONS = 5
    SCHEMA_OUTPUT_DEFINED = 5

    # Code quality scoring
    CODE_FRAMEWORK_PATTERNS = 5
    CODE_ERROR_MESSAGES = 5
    CODE_NO_SMELLS = 5
    CODE_ASYNC_USAGE = 5

    def __init__(self):
        """Initialize the rubric."""
        pass

    def create_score(
        self,
        server_id: int,
        server_name: str,
        display_name: str,
    ) -> AuditScore:
        """
        Create a new audit score for a server.

        Args:
            server_id: Database ID of the server
            server_name: Server slug name
            display_name: Human-readable server name

        Returns:
            Initialized AuditScore
        """
        return AuditScore(
            server_id=server_id,
            server_name=server_name,
            display_name=display_name,
            audit_started_at=datetime.now(timezone.utc),
        )

    def finalize_score(self, score: AuditScore) -> AuditScore:
        """
        Finalize the audit score with completion timestamp.

        Args:
            score: AuditScore to finalize

        Returns:
            Updated AuditScore
        """
        score.audit_completed_at = datetime.now(timezone.utc)
        return score

    # ==========================================================================
    # Functionality Scoring Methods
    # ==========================================================================

    def score_execution_no_errors(
        self,
        score: AuditScore,
        tools_passed: int,
        tools_total: int,
    ) -> None:
        """
        Score tools executing without errors.

        Args:
            score: AuditScore to update
            tools_passed: Number of tools that executed successfully
            tools_total: Total number of tools tested
        """
        if tools_total == 0:
            return

        percentage = tools_passed / tools_total
        points = self.FUNC_EXECUTION_NO_ERRORS * percentage
        score.functionality.points_earned += points
        score.functionality.checks_passed += tools_passed
        score.functionality.checks_failed += (tools_total - tools_passed)

        if percentage < 0.9:
            score.functionality.issues.append(AuditIssue(
                severity=IssueSeverity.HIGH if percentage < 0.5 else IssueSeverity.MEDIUM,
                category="functionality",
                tool_name=None,
                issue=f"{tools_total - tools_passed} of {tools_total} tools failed execution",
                recommendation="Review error logs and fix failing tools",
            ))

    def score_schema_compliance(
        self,
        score: AuditScore,
        tools_compliant: int,
        tools_total: int,
    ) -> None:
        """
        Score tools returning expected schema.

        Args:
            score: AuditScore to update
            tools_compliant: Number of tools with compliant output
            tools_total: Total number of tools tested
        """
        if tools_total == 0:
            return

        percentage = tools_compliant / tools_total
        points = self.FUNC_SCHEMA_COMPLIANCE * percentage
        score.functionality.points_earned += points

        if percentage < 0.9:
            score.functionality.issues.append(AuditIssue(
                severity=IssueSeverity.MEDIUM,
                category="functionality",
                tool_name=None,
                issue=f"{tools_total - tools_compliant} tools return non-compliant schemas",
                recommendation="Define output_schema and validate responses",
            ))

    def score_error_handling(
        self,
        score: AuditScore,
        graceful_errors: int,
        total_error_tests: int,
    ) -> None:
        """
        Score graceful error handling.

        Args:
            score: AuditScore to update
            graceful_errors: Number of tests with graceful error handling
            total_error_tests: Total number of error handling tests
        """
        if total_error_tests == 0:
            return

        percentage = graceful_errors / total_error_tests
        points = self.FUNC_ERROR_HANDLING * percentage
        score.functionality.points_earned += points

        if percentage < 0.8:
            score.functionality.issues.append(AuditIssue(
                severity=IssueSeverity.MEDIUM,
                category="functionality",
                tool_name=None,
                issue="Error handling needs improvement",
                details=f"{total_error_tests - graceful_errors} error scenarios not handled gracefully",
                recommendation="Return structured error responses with helpful messages",
            ))

    def score_timeout_handling(
        self,
        score: AuditScore,
        passed: bool,
    ) -> None:
        """
        Score timeout handling capability.

        Args:
            score: AuditScore to update
            passed: Whether timeout handling works
        """
        if passed:
            score.functionality.points_earned += self.FUNC_TIMEOUT_HANDLING
        else:
            score.functionality.issues.append(AuditIssue(
                severity=IssueSeverity.LOW,
                category="functionality",
                tool_name=None,
                issue="Timeout handling not verified",
                recommendation="Implement timeouts for long-running operations",
            ))

    def score_idempotency(
        self,
        score: AuditScore,
        idempotent_tools: int,
        expected_idempotent: int,
    ) -> None:
        """
        Score idempotency for tools that should be idempotent.

        Args:
            score: AuditScore to update
            idempotent_tools: Number of idempotent tools
            expected_idempotent: Number of tools expected to be idempotent
        """
        if expected_idempotent == 0:
            score.functionality.points_earned += self.FUNC_IDEMPOTENCY
            return

        percentage = idempotent_tools / expected_idempotent
        points = self.FUNC_IDEMPOTENCY * percentage
        score.functionality.points_earned += points

    # ==========================================================================
    # Security Scoring Methods
    # ==========================================================================

    def score_input_validation(
        self,
        score: AuditScore,
        validated: int,
        total: int,
        failed_injections: List[str] = None,
    ) -> None:
        """
        Score input validation enforcement.

        Args:
            score: AuditScore to update
            validated: Number of tools with proper validation
            total: Total tools tested
            failed_injections: List of tool names that allowed injection
        """
        if total == 0:
            return

        percentage = validated / total
        points = self.SEC_INPUT_VALIDATION * percentage
        score.security.points_earned += points

        if failed_injections:
            for tool_name in failed_injections:
                score.security.issues.append(AuditIssue(
                    severity=IssueSeverity.CRITICAL,
                    category="security",
                    tool_name=tool_name,
                    issue="Input validation bypass detected",
                    recommendation="Sanitize and validate all user inputs",
                ))

    def score_permission_checks(
        self,
        score: AuditScore,
        passed: int,
        total: int,
    ) -> None:
        """
        Score permission check enforcement.

        Args:
            score: AuditScore to update
            passed: Number of permission checks that passed
            total: Total permission checks tested
        """
        if total == 0:
            return

        percentage = passed / total
        points = self.SEC_PERMISSION_CHECKS * percentage
        score.security.points_earned += points

        if percentage < 1.0:
            score.security.issues.append(AuditIssue(
                severity=IssueSeverity.HIGH,
                category="security",
                tool_name=None,
                issue=f"{total - passed} permission checks failed",
                recommendation="Enforce ecosystem and agent permission boundaries",
            ))

    def score_credential_leakage(
        self,
        score: AuditScore,
        leakage_found: bool,
        leaked_tools: List[str] = None,
    ) -> None:
        """
        Score credential leakage prevention.

        Args:
            score: AuditScore to update
            leakage_found: Whether any credential leakage was detected
            leaked_tools: List of tool names that leaked credentials
        """
        if not leakage_found:
            score.security.points_earned += self.SEC_NO_CREDENTIAL_LEAKAGE
        else:
            for tool_name in (leaked_tools or []):
                score.security.issues.append(AuditIssue(
                    severity=IssueSeverity.CRITICAL,
                    category="security",
                    tool_name=tool_name,
                    issue="Credential leakage detected in response",
                    recommendation="Never include tokens, keys, or passwords in responses",
                ))

    def score_rate_limiting(
        self,
        score: AuditScore,
        enabled: bool,
        effective: bool = True,
    ) -> None:
        """
        Score rate limiting functionality.

        Args:
            score: AuditScore to update
            enabled: Whether rate limiting is enabled
            effective: Whether rate limiting is effective
        """
        if enabled and effective:
            score.security.points_earned += self.SEC_RATE_LIMITING
        elif enabled:
            score.security.points_earned += self.SEC_RATE_LIMITING / 2
            score.security.issues.append(AuditIssue(
                severity=IssueSeverity.MEDIUM,
                category="security",
                tool_name=None,
                issue="Rate limiting enabled but not fully effective",
                recommendation="Review rate limit thresholds",
            ))
        else:
            score.security.issues.append(AuditIssue(
                severity=IssueSeverity.MEDIUM,
                category="security",
                tool_name=None,
                issue="No rate limiting configured",
                recommendation="Implement rate limiting for expensive operations",
            ))

    def score_audit_logging(
        self,
        score: AuditScore,
        logged: int,
        total: int,
    ) -> None:
        """
        Score audit logging completeness.

        Args:
            score: AuditScore to update
            logged: Number of operations with audit logs
            total: Total operations tested
        """
        if total == 0:
            return

        percentage = logged / total
        points = self.SEC_AUDIT_LOGGING * percentage
        score.security.points_earned += points

        if percentage < 0.9:
            score.security.issues.append(AuditIssue(
                severity=IssueSeverity.LOW,
                category="security",
                tool_name=None,
                issue="Audit logging incomplete",
                details=f"Only {logged}/{total} operations logged",
                recommendation="Ensure all tool calls are logged to MCPToolCallLog",
            ))

    # ==========================================================================
    # Schema Quality Scoring Methods
    # ==========================================================================

    def score_schema_types(
        self,
        score: AuditScore,
        typed: int,
        total: int,
    ) -> None:
        """
        Score schema type definitions.

        Args:
            score: AuditScore to update
            typed: Number of properties with type definitions
            total: Total properties
        """
        if total == 0:
            score.schema_quality.points_earned += self.SCHEMA_TYPES_DEFINED
            return

        percentage = typed / total
        points = self.SCHEMA_TYPES_DEFINED * percentage
        score.schema_quality.points_earned += points

        if percentage < 0.8:
            score.schema_quality.issues.append(AuditIssue(
                severity=IssueSeverity.MEDIUM,
                category="schema",
                tool_name=None,
                issue=f"{total - typed} properties missing type definitions",
                recommendation="Add type definitions to all input schema properties",
            ))

    def score_required_fields(
        self,
        score: AuditScore,
        with_required: int,
        total: int,
    ) -> None:
        """
        Score required field definitions.

        Args:
            score: AuditScore to update
            with_required: Number of tools with required fields defined
            total: Total tools
        """
        if total == 0:
            return

        percentage = with_required / total
        points = self.SCHEMA_REQUIRED_FIELDS * percentage
        score.schema_quality.points_earned += points

        if percentage < 0.7:
            score.schema_quality.issues.append(AuditIssue(
                severity=IssueSeverity.MEDIUM,
                category="schema",
                tool_name=None,
                issue=f"{total - with_required} tools missing required field definitions",
                recommendation="Define required fields in input_schema",
            ))

    def score_descriptions(
        self,
        score: AuditScore,
        described: int,
        total: int,
    ) -> None:
        """
        Score description quality.

        Args:
            score: AuditScore to update
            described: Number of tools/properties with meaningful descriptions
            total: Total items
        """
        if total == 0:
            return

        percentage = described / total
        points = self.SCHEMA_DESCRIPTIONS * percentage
        score.schema_quality.points_earned += points

        if percentage < 0.9:
            score.schema_quality.issues.append(AuditIssue(
                severity=IssueSeverity.LOW,
                category="schema",
                tool_name=None,
                issue="Some tools/properties lack meaningful descriptions",
                recommendation="Add clear descriptions for LLM understanding",
            ))

    def score_output_schema(
        self,
        score: AuditScore,
        with_output: int,
        total: int,
    ) -> None:
        """
        Score output schema definitions.

        Args:
            score: AuditScore to update
            with_output: Number of tools with output_schema defined
            total: Total tools
        """
        if total == 0:
            return

        percentage = with_output / total
        points = self.SCHEMA_OUTPUT_DEFINED * percentage
        score.schema_quality.points_earned += points

        if percentage < 0.5:
            score.schema_quality.issues.append(AuditIssue(
                severity=IssueSeverity.LOW,
                category="schema",
                tool_name=None,
                issue=f"{total - with_output} tools missing output_schema",
                recommendation="Define output_schema for structured responses (MCP 2025-11-25)",
            ))

    # ==========================================================================
    # Code Quality Scoring Methods
    # ==========================================================================

    def score_framework_patterns(
        self,
        score: AuditScore,
        follows_patterns: bool,
        issues_found: List[str] = None,
    ) -> None:
        """
        Score adherence to framework patterns.

        Args:
            score: AuditScore to update
            follows_patterns: Whether code follows BaseMCPServer patterns
            issues_found: List of pattern violations
        """
        if follows_patterns:
            score.code_quality.points_earned += self.CODE_FRAMEWORK_PATTERNS
        else:
            score.code_quality.points_earned += self.CODE_FRAMEWORK_PATTERNS / 2
            for issue in (issues_found or ["Pattern violations detected"]):
                score.code_quality.issues.append(AuditIssue(
                    severity=IssueSeverity.LOW,
                    category="code",
                    tool_name=None,
                    issue=issue,
                    recommendation="Follow BaseMCPServer patterns",
                ))

    def score_error_messages(
        self,
        score: AuditScore,
        helpful: int,
        total: int,
    ) -> None:
        """
        Score error message helpfulness.

        Args:
            score: AuditScore to update
            helpful: Number of helpful error messages
            total: Total error messages analyzed
        """
        if total == 0:
            score.code_quality.points_earned += self.CODE_ERROR_MESSAGES
            return

        percentage = helpful / total
        points = self.CODE_ERROR_MESSAGES * percentage
        score.code_quality.points_earned += points

        if percentage < 0.7:
            score.code_quality.issues.append(AuditIssue(
                severity=IssueSeverity.LOW,
                category="code",
                tool_name=None,
                issue="Error messages could be more helpful",
                recommendation="Include actionable guidance in error messages",
            ))

    def score_code_smells(
        self,
        score: AuditScore,
        smells_found: List[str] = None,
    ) -> None:
        """
        Score code smell absence.

        Args:
            score: AuditScore to update
            smells_found: List of code smell descriptions
        """
        if not smells_found:
            score.code_quality.points_earned += self.CODE_NO_SMELLS
        else:
            # Deduct based on number of smells
            deduction = min(len(smells_found) * 0.5, self.CODE_NO_SMELLS)
            score.code_quality.points_earned += (self.CODE_NO_SMELLS - deduction)

            for smell in smells_found[:5]:  # Limit to first 5
                score.code_quality.issues.append(AuditIssue(
                    severity=IssueSeverity.LOW,
                    category="code",
                    tool_name=None,
                    issue=smell,
                    recommendation="Refactor to improve code quality",
                ))

    def score_async_usage(
        self,
        score: AuditScore,
        proper_async: bool,
        issues_found: List[str] = None,
    ) -> None:
        """
        Score async/await usage.

        Args:
            score: AuditScore to update
            proper_async: Whether async/await is used properly
            issues_found: List of async usage issues
        """
        if proper_async:
            score.code_quality.points_earned += self.CODE_ASYNC_USAGE
        else:
            score.code_quality.points_earned += self.CODE_ASYNC_USAGE / 2
            for issue in (issues_found or ["Async usage could be improved"]):
                score.code_quality.issues.append(AuditIssue(
                    severity=IssueSeverity.LOW,
                    category="code",
                    tool_name=None,
                    issue=issue,
                    recommendation="Use async/await consistently",
                ))
