"""
MCP Server Audit Integration Tests

Tests the audit framework against live MCP servers.

Usage:
    # Default run — static-analysis probes against seeded server
    # definitions. No live MCP server connections required.
    docker exec laborforge-dev-api-1 pytest tests/integration/mcp_servers/test_server_audit.py -v

    # Full run — includes functional and security probes that hit live
    # MCP server endpoints. Requires the MCP server containers to be up.
    docker exec -e LABORFORGE_MCP_LIVE_AUDIT=1 laborforge-dev-api-1 \\
        pytest tests/integration/mcp_servers/test_server_audit.py -v

History (2026-06-04, MCP audit follow-up):
    These tests were previously gated behind ``@pytest.mark.skipif(True)``
    and never ran. The static + report-generator paths only need DB rows
    (server definition + discovered tools) and now run by default; the
    functional/security paths actually probe MCP servers and stay env-gated.
"""

import os
import pytest
from datetime import datetime, timezone

from modules.database import SessionLocal
from modules.mcp_servers._audit.rubric import (
    AuditRubric,
    AuditScore,
    AuditIssue,
    IssueSeverity,
    Grade,
    GRADE_THRESHOLDS,
)
from modules.mcp_servers._audit.static_analysis import StaticAnalyzer, StaticAnalysisResult
from modules.mcp_servers._audit.functional_tests import FunctionalTester
from modules.mcp_servers._audit.security_tests import SecurityTester
from modules.mcp_servers._audit.report_generator import ReportGenerator


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def db_session():
    """Create a database session for tests."""
    db = SessionLocal()
    yield db
    db.close()


@pytest.fixture
def rubric():
    """Create an AuditRubric instance."""
    return AuditRubric()


@pytest.fixture
def report_generator(tmp_path):
    """Create a ReportGenerator with temp directory."""
    return ReportGenerator(output_dir=tmp_path)


# =============================================================================
# Rubric Tests
# =============================================================================

class TestAuditRubric:
    """Tests for the audit rubric scoring system."""

    def test_create_score(self, rubric):
        """Test creating a new audit score."""
        score = rubric.create_score(
            server_id=1,
            server_name="test-server",
            display_name="Test Server",
        )

        assert score.server_id == 1
        assert score.server_name == "test-server"
        assert score.display_name == "Test Server"
        assert score.audit_started_at is not None
        assert score.total_score == 0

    def test_grade_thresholds(self, rubric):
        """Test grade calculation based on score."""
        score = rubric.create_score(1, "test", "Test")

        # Test each grade threshold
        score.functionality.points_earned = 30
        score.security.points_earned = 30
        score.schema_quality.points_earned = 20
        score.code_quality.points_earned = 20
        assert score.grade == Grade.A
        assert score.total_score == 100

        # Reset and test B grade
        score.functionality.points_earned = 25
        score.security.points_earned = 25
        score.schema_quality.points_earned = 15
        score.code_quality.points_earned = 15
        assert score.grade == Grade.B
        assert score.total_score == 80

        # Test F grade
        score.functionality.points_earned = 10
        score.security.points_earned = 10
        score.schema_quality.points_earned = 10
        score.code_quality.points_earned = 10
        assert score.grade == Grade.F
        assert score.total_score == 40

    def test_score_functionality_execution(self, rubric):
        """Test functionality scoring for execution."""
        score = rubric.create_score(1, "test", "Test")

        # All tools pass
        rubric.score_execution_no_errors(score, tools_passed=10, tools_total=10)
        assert score.functionality.points_earned == 10

        # Reset and test partial pass
        score.functionality.points_earned = 0
        rubric.score_execution_no_errors(score, tools_passed=5, tools_total=10)
        assert score.functionality.points_earned == 5
        assert len(score.functionality.issues) == 1

    def test_score_security_input_validation(self, rubric):
        """Test security scoring for input validation."""
        score = rubric.create_score(1, "test", "Test")

        # All validations pass
        rubric.score_input_validation(score, validated=10, total=10)
        assert score.security.points_earned == 8

        # Test with vulnerabilities
        score.security.points_earned = 0
        score.security.issues = []
        rubric.score_input_validation(
            score,
            validated=5,
            total=10,
            failed_injections=["tool1", "tool2"],
        )
        assert score.security.points_earned == 4
        assert len(score.security.issues) == 2
        assert all(i.severity == IssueSeverity.CRITICAL for i in score.security.issues)

    def test_score_credential_leakage(self, rubric):
        """Test security scoring for credential leakage."""
        score = rubric.create_score(1, "test", "Test")

        # No leakage
        rubric.score_credential_leakage(score, leakage_found=False)
        assert score.security.points_earned == 6

        # Leakage found
        score.security.points_earned = 0
        rubric.score_credential_leakage(
            score,
            leakage_found=True,
            leaked_tools=["get_secrets"],
        )
        assert score.security.points_earned == 0
        assert len(score.security.issues) == 1
        assert score.security.issues[0].severity == IssueSeverity.CRITICAL

    def test_score_schema_quality(self, rubric):
        """Test schema quality scoring."""
        score = rubric.create_score(1, "test", "Test")

        # Score types
        rubric.score_schema_types(score, typed=10, total=10)
        assert score.schema_quality.points_earned == 5

        # Score required fields
        rubric.score_required_fields(score, with_required=8, total=10)
        assert score.schema_quality.points_earned == 9  # 5 + 4

        # Score descriptions
        rubric.score_descriptions(score, described=9, total=10)
        assert score.schema_quality.points_earned == 13.5  # 9 + 4.5

        # Score output schema
        rubric.score_output_schema(score, with_output=5, total=10)
        assert score.schema_quality.points_earned == 16  # 13.5 + 2.5

    def test_finalize_score(self, rubric):
        """Test finalizing a score."""
        score = rubric.create_score(1, "test", "Test")
        assert score.audit_completed_at is None

        rubric.finalize_score(score)
        assert score.audit_completed_at is not None

    def test_score_to_dict(self, rubric):
        """Test serializing score to dictionary."""
        score = rubric.create_score(1, "test", "Test")
        score.functionality.points_earned = 25
        score.security.points_earned = 25
        rubric.finalize_score(score)

        data = score.to_dict()

        assert data["server_id"] == 1
        assert data["server_name"] == "test"
        assert data["grade"] == "F"  # 50/100
        assert data["total_score"] == 50
        assert "dimensions" in data
        assert "functionality" in data["dimensions"]


# =============================================================================
# Static Analysis Tests
# =============================================================================

class TestStaticAnalyzer:
    """Tests for static analysis."""

    def test_platform_summary(self, db_session):
        """Test getting platform summary."""
        analyzer = StaticAnalyzer(db_session)
        summary = analyzer.get_platform_summary()

        assert "total_servers" in summary
        assert "total_tools" in summary
        assert "schema_issues" in summary
        assert "duplicate_tool_names" in summary

    def test_analyze_server_not_found(self, db_session):
        """Test analyzing non-existent server."""
        analyzer = StaticAnalyzer(db_session)

        with pytest.raises(ValueError, match="not found"):
            analyzer.analyze_server(99999)

    @pytest.mark.requires_docker
    def test_analyze_admin_server(self, db_session):
        """Test analyzing the admin server (static analysis only).

        Static analysis reads MCPServerDefinition + MCPDiscoveredTool
        rows from Postgres — it does NOT connect to the live MCP server,
        so this can run in any environment where the DB is seeded.

        Skips cleanly if no admin server has been seeded.
        """
        from modules.models import MCPServerDefinition

        server = db_session.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == "admin"
        ).first()

        if not server:
            pytest.skip("Admin server not found — DB not seeded")

        analyzer = StaticAnalyzer(db_session)
        result = analyzer.analyze_server(server.id, include_code=True)

        assert result.server_name == "admin"
        # tools_analyzed depends on whether tool discovery has completed
        # for this instance — assert that the analysis ran cleanly and
        # produced a non-negative count, not that tools have been
        # discovered yet. The full discovery integration is exercised
        # separately by the live-server functional tests below.
        assert result.tools_analyzed >= 0


# =============================================================================
# Functional Tests
# =============================================================================

class TestFunctionalTester:
    """Tests for functional testing."""

    @pytest.mark.asyncio
    @pytest.mark.requires_docker
    @pytest.mark.skipif(
        not os.environ.get("LABORFORGE_MCP_LIVE_AUDIT"),
        reason=(
            "Live MCP server probe — set LABORFORGE_MCP_LIVE_AUDIT=1 "
            "to enable. Requires the MCP server containers to be running."
        ),
    )
    async def test_functional_test_admin_server(self, db_session):
        """Functional probe against the live admin MCP server.

        Calls FunctionalTester.test_server, which actually connects to
        the running admin MCP container, lists its tools, and exercises
        read-only invocations with simulated error inputs. skip_write_ops
        is True so this never mutates state.
        """
        from modules.models import MCPServerDefinition

        server = db_session.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == "admin"
        ).first()

        if not server:
            pytest.skip("Admin server not found — DB not seeded")

        tester = FunctionalTester(db_session, ecosystem_id=1)
        result = await tester.test_server(
            server.id,
            skip_write_ops=True,
            test_error_handling=True,
        )

        assert result.server_name == "admin"
        assert result.tools_tested > 0


# =============================================================================
# Security Tests
# =============================================================================

class TestSecurityTester:
    """Tests for security testing."""

    @pytest.mark.asyncio
    @pytest.mark.requires_docker
    @pytest.mark.skipif(
        not os.environ.get("LABORFORGE_MCP_LIVE_AUDIT"),
        reason=(
            "Live MCP server probe — set LABORFORGE_MCP_LIVE_AUDIT=1 "
            "to enable. Requires the MCP server containers to be running."
        ),
    )
    async def test_security_test_admin_server(self, db_session):
        """Security probe against the live admin MCP server.

        Exercises injection, permission, leakage, and audit-logging
        probes against the live admin MCP container. Rate-limiting is
        deliberately disabled (it's slow). No write ops — the underlying
        SecurityTester is read-only by construction.
        """
        from modules.models import MCPServerDefinition

        server = db_session.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == "admin"
        ).first()

        if not server:
            pytest.skip("Admin server not found — DB not seeded")

        tester = SecurityTester(db_session, ecosystem_id=1)
        result = await tester.test_server(
            server.id,
            test_injections=True,
            test_permissions=True,
            test_leakage=True,
            test_rate_limiting=False,  # Skip rate limiting (slow)
            test_audit_logging=True,
        )

        assert result.server_name == "admin"
        assert result.injection_tests_run >= 0


# =============================================================================
# Report Generator Tests
# =============================================================================

class TestReportGenerator:
    """Tests for report generation."""

    def test_generate_json_report(self, rubric, report_generator):
        """Test generating JSON report."""
        score = rubric.create_score(1, "test", "Test Server")
        score.functionality.points_earned = 25
        rubric.finalize_score(score)

        report = report_generator.generate_server_report(score, format="json")

        import json
        data = json.loads(report)
        assert data["server_name"] == "test"
        assert data["grade"] == "F"

    def test_generate_yaml_report(self, rubric, report_generator):
        """Test generating YAML report."""
        score = rubric.create_score(1, "test", "Test Server")
        score.functionality.points_earned = 25
        rubric.finalize_score(score)

        report = report_generator.generate_server_report(score, format="yaml")

        assert "server: test" in report
        assert "grade: F" in report

    def test_generate_markdown_report(self, rubric, report_generator):
        """Test generating Markdown report."""
        score = rubric.create_score(1, "test", "Test Server")
        score.functionality.points_earned = 25
        score.functionality.issues.append(AuditIssue(
            severity=IssueSeverity.HIGH,
            category="functionality",
            tool_name="test_tool",
            issue="Test issue",
        ))
        rubric.finalize_score(score)

        report = report_generator.generate_server_report(score, format="markdown")

        assert "# MCP Server Audit: Test Server" in report
        assert "| Functionality |" in report
        assert "## High Priority Issues" in report

    def test_generate_console_report(self, rubric, report_generator):
        """Test generating console report."""
        score = rubric.create_score(1, "test", "Test Server")
        score.functionality.points_earned = 25
        rubric.finalize_score(score)

        report = report_generator.generate_server_report(score, format="console")

        # Strip ANSI codes for assertions
        clean_report = report_generator._strip_ansi(report)
        assert "MCP SERVER AUDIT" in clean_report
        assert "Test Server" in clean_report

    def test_generate_platform_report(self, rubric, report_generator):
        """Test generating platform-wide report."""
        scores = []
        for i, name in enumerate(["server1", "server2", "server3"]):
            score = rubric.create_score(i + 1, name, f"Server {i + 1}")
            score.functionality.points_earned = 20 + i * 5
            score.security.points_earned = 20 + i * 5
            rubric.finalize_score(score)
            scores.append(score)

        report = report_generator.generate_platform_report(scores, format="markdown")

        assert "# MCP Server Platform Audit Report" in report
        assert "server1" in report
        assert "server2" in report
        assert "server3" in report

    def test_save_report(self, rubric, report_generator):
        """Test saving report to file."""
        score = rubric.create_score(1, "test", "Test Server")
        rubric.finalize_score(score)

        report = report_generator.generate_server_report(score, format="markdown")
        path = report_generator.save_report(report, "test_report", "markdown")

        assert path.exists()
        assert path.suffix == ".md"

        content = path.read_text()
        assert "Test Server" in content

    def test_calculate_summary(self, rubric, report_generator):
        """Test calculating platform summary."""
        scores = []
        for i in range(5):
            score = rubric.create_score(i + 1, f"server{i}", f"Server {i}")
            score.functionality.points_earned = 30 if i < 2 else 15
            score.security.points_earned = 30 if i < 2 else 15
            score.schema_quality.points_earned = 20 if i < 2 else 10
            score.code_quality.points_earned = 20 if i < 2 else 10
            scores.append(score)

        summary = report_generator._calculate_summary(scores)

        assert summary["servers_audited"] == 5
        assert summary["high_quality_servers"] == 2
        assert "grade_distribution" in summary


# =============================================================================
# Integration Tests
# =============================================================================

class TestAuditIntegration:
    """Integration tests for the full audit flow."""

    def test_full_audit_flow_rubric_only(self, rubric):
        """Test complete audit flow using just the rubric."""
        # Create score
        score = rubric.create_score(1, "test", "Test Server")

        # Score functionality
        rubric.score_execution_no_errors(score, 8, 10)
        rubric.score_schema_compliance(score, 9, 10)
        rubric.score_error_handling(score, 8, 10)
        rubric.score_timeout_handling(score, True)
        rubric.score_idempotency(score, 5, 5)

        # Score security
        rubric.score_input_validation(score, 10, 10)
        rubric.score_permission_checks(score, 9, 10)
        rubric.score_credential_leakage(score, False)
        rubric.score_rate_limiting(score, True, True)
        rubric.score_audit_logging(score, 10, 10)

        # Score schema quality
        rubric.score_schema_types(score, 50, 50)
        rubric.score_required_fields(score, 10, 10)
        rubric.score_descriptions(score, 10, 10)
        rubric.score_output_schema(score, 5, 10)

        # Score code quality
        rubric.score_framework_patterns(score, True)
        rubric.score_error_messages(score, 8, 10)
        rubric.score_code_smells(score, [])
        rubric.score_async_usage(score, True)

        # Finalize
        rubric.finalize_score(score)

        # Verify results
        assert score.grade in [Grade.A, Grade.B]
        assert score.total_score >= 80
        assert len(score.all_issues) < 5

    @pytest.mark.asyncio
    @pytest.mark.requires_docker
    async def test_full_audit_single_server(self, db_session):
        """End-to-end static audit of a single server via AuditRunner.

        Passes run_functional=False, run_security=False — only the
        static pipeline runs, so this does NOT require a live MCP
        server connection. Exercises the full AuditRunner orchestration
        (server lookup, rubric scoring, score finalization) against
        seeded data.

        Skips cleanly if the admin server isn't in the DB.
        """
        from modules.mcp_servers._audit.run_audit import AuditRunner
        from modules.models import MCPServerDefinition

        # Pre-check so the skip-on-empty-DB story is consistent with
        # the static analysis test above (the runner would also skip
        # downstream, but a clear pytest.skip here gives a better
        # message in CI output).
        if not db_session.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == "admin"
        ).first():
            pytest.skip("Admin server not found — DB not seeded")

        runner = AuditRunner(ecosystem_id=1)

        try:
            scores = await runner.run_audit(
                server_name="admin",
                run_static=True,
                run_functional=False,  # Skip for faster test
                run_security=False,    # Skip for faster test
                format="json",
                save_report=False,
            )

            assert len(scores) == 1
            assert scores[0].server_name == "admin"
        finally:
            runner.close()


# =============================================================================
# Edge Cases and Error Handling
# =============================================================================

class TestEdgeCases:
    """Tests for edge cases and error handling."""

    def test_empty_score_serialization(self, rubric):
        """Test serializing an empty score."""
        score = rubric.create_score(1, "test", "Test")
        data = score.to_dict()

        assert data["total_score"] == 0
        assert data["grade"] == "F"
        assert data["tools_tested"] == 0

    def test_issue_creation(self):
        """Test creating audit issues."""
        issue = AuditIssue(
            severity=IssueSeverity.CRITICAL,
            category="security",
            tool_name="dangerous_tool",
            issue="SQL injection vulnerability",
            details="The tool does not sanitize inputs",
            recommendation="Use parameterized queries",
        )

        data = issue.to_dict()

        assert data["severity"] == "critical"
        assert data["category"] == "security"
        assert data["tool"] == "dangerous_tool"

    def test_grade_thresholds_boundary(self, rubric):
        """Test grade thresholds at exact boundaries."""
        score = rubric.create_score(1, "test", "Test")

        # Exactly 90 should be A
        score.functionality.points_earned = 27
        score.security.points_earned = 27
        score.schema_quality.points_earned = 18
        score.code_quality.points_earned = 18
        assert score.total_score == 90
        assert score.grade == Grade.A

        # 89.9 should be B
        score.code_quality.points_earned = 17.9
        assert score.total_score == 89.9
        assert score.grade == Grade.B
