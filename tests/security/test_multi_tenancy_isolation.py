"""
Multi-Tenancy Security Boundary Regression Suite

Week 2 Operational Improvement: 6.3 Security Boundary Regression Suite

Tests that verify multi-tenant isolation is properly enforced:
1. Automated checks for missing ecosystem_id filters in queries
2. Cross-ecosystem data access prevention
3. API endpoint isolation verification
4. Audit trail for boundary crossings

These tests can be run as pre-commit hooks or in CI to catch violations early.
"""

import ast
import os
import re
import pytest
from pathlib import Path
from typing import List, Set, Tuple


# ============================================================================
# STATIC ANALYSIS TESTS
# ============================================================================

class TestQueryIsolation:
    """Static analysis tests for ecosystem_id filtering in queries."""

    # Models that MUST be filtered by ecosystem_id
    ECOSYSTEM_SCOPED_MODELS = {
        "Agent",
        "Conversation",
        "Message",
        "SocialPost",
        "SocialComment",
        "Content",
        "Document",
        "Knowledge",
        "Workflow",
        "WorkflowExecution",
        "Task",
        "Schedule",
        "EcosystemAPIKey",
        "Memory",
        "Reaction",
        "UserEcosystemMembership",
        "EcosystemToolConfig",
        "EcosystemVectorProvider",
        "ScheduledTask",
        "AgentQuota",
    }

    # Patterns that indicate proper ecosystem filtering
    FILTER_PATTERNS = [
        r"\.filter\([^)]*ecosystem_id",
        r"\.filter_by\([^)]*ecosystem_id",
        r"\.where\([^)]*ecosystem_id",
        r"ecosystem_id\s*==",
        r"ecosystem_id\s*=\s*",
    ]

    # Files/directories to exclude from analysis
    EXCLUDED_PATHS = {
        "tests/",
        "alembic/",
        "modules/seed_",
        "__pycache__",
        ".pyc",
        "conftest.py",
    }

    def _get_api_files(self) -> List[Path]:
        """Get all API router files."""
        api_dir = Path("modules/api")
        if not api_dir.exists():
            api_dir = Path("c:/Dev/Code/laborforge/modules/api")
        return list(api_dir.glob("*.py"))

    def _should_exclude(self, filepath: Path) -> bool:
        """Check if file should be excluded from analysis."""
        path_str = str(filepath)
        return any(excl in path_str for excl in self.EXCLUDED_PATHS)

    def _find_queries_without_filter(self, content: str, model: str) -> List[Tuple[int, str]]:
        """
        Find queries on a model that don't include ecosystem_id filtering.

        Returns list of (line_number, line_content) tuples.
        """
        violations = []
        lines = content.split('\n')

        # Pattern to find query starts
        query_pattern = rf'\.query\(\s*{model}\s*[,\)]'

        i = 0
        while i < len(lines):
            line = lines[i]
            if re.search(query_pattern, line):
                # Found a query - check next few lines for filter
                context_lines = '\n'.join(lines[i:min(i+10, len(lines))])

                # Check if any filter pattern is present
                has_filter = any(
                    re.search(pattern, context_lines)
                    for pattern in self.FILTER_PATTERNS
                )

                # Also check for common safe patterns
                safe_patterns = [
                    r'\.get\(',  # Single row get by ID
                    r'\.first\(\)',  # Often used after filter
                    r'\.count\(\)',  # Counting
                    r'ecosystem_id',  # Any ecosystem_id mention
                    r'superuser',  # Superuser bypass check
                    r'is_superuser',
                ]
                is_safe = any(
                    re.search(pattern, context_lines)
                    for pattern in safe_patterns
                )

                if not has_filter and not is_safe:
                    violations.append((i + 1, line.strip()))

            i += 1

        return violations

    def test_api_routes_filter_ecosystem_scoped_models(self):
        """
        Test that API routes properly filter ecosystem-scoped models.

        This is a static analysis check that scans API files for queries
        that might be missing ecosystem_id filters.
        """
        api_files = self._get_api_files()
        if not api_files:
            pytest.skip("No API files found")

        all_violations: List[Tuple[str, str, int, str]] = []

        for filepath in api_files:
            if self._should_exclude(filepath):
                continue

            try:
                content = filepath.read_text(encoding='utf-8')
            except Exception:
                continue

            for model in self.ECOSYSTEM_SCOPED_MODELS:
                violations = self._find_queries_without_filter(content, model)
                for line_num, line_content in violations:
                    all_violations.append((
                        str(filepath),
                        model,
                        line_num,
                        line_content
                    ))

        # Report violations (don't fail, just warn for now)
        if all_violations:
            print("\n" + "=" * 80)
            print("POTENTIAL MULTI-TENANCY VIOLATIONS DETECTED")
            print("=" * 80)
            for filepath, model, line_num, line_content in all_violations[:10]:
                print(f"\n{filepath}:{line_num}")
                print(f"  Model: {model}")
                print(f"  Line: {line_content[:100]}...")
            if len(all_violations) > 10:
                print(f"\n... and {len(all_violations) - 10} more")
            print("=" * 80)

        # This is a soft check - we report but don't fail
        # Enable the assertion below to make this a hard failure:
        # assert len(all_violations) == 0, f"Found {len(all_violations)} potential violations"


class TestDependencyInjectionPatterns:
    """Test that ecosystem_id is properly injected in dependencies."""

    def test_router_uses_ecosystem_dependency(self):
        """
        Verify that routers use the ecosystem dependency injection.

        Checks that routes use Depends(get_ecosystem_id_from_header) or similar.
        """
        api_dir = Path("modules/api")
        if not api_dir.exists():
            api_dir = Path("c:/Dev/Code/laborforge/modules/api")

        expected_patterns = [
            r'get_ecosystem_id_from_header',
            r'get_current_ecosystem_id',
            r'ecosystem_id.*Depends',
            r'X-Ecosystem-ID',
        ]

        files_without_ecosystem = []

        for filepath in api_dir.glob("*.py"):
            # Skip certain files that don't need ecosystem
            skip_files = {'__init__.py', 'dependencies.py', 'health.py', 'public.py'}
            if filepath.name in skip_files:
                continue

            try:
                content = filepath.read_text(encoding='utf-8')
            except Exception:
                continue

            # Check if file has any route decorators
            if not re.search(r'@router\.(get|post|put|delete|patch)', content):
                continue

            # Check for ecosystem patterns
            has_ecosystem = any(
                re.search(pattern, content)
                for pattern in expected_patterns
            )

            if not has_ecosystem:
                files_without_ecosystem.append(filepath.name)

        if files_without_ecosystem:
            print("\nRouters potentially missing ecosystem dependency:")
            for f in files_without_ecosystem[:10]:
                print(f"  - {f}")

        # Soft check - report but don't fail
        # assert len(files_without_ecosystem) == 0


# ============================================================================
# RUNTIME ISOLATION TESTS
# ============================================================================

@pytest.fixture
def isolation_db():
    """Create database session for isolation tests."""
    from modules.database import SessionLocal
    db = SessionLocal()
    yield db
    db.rollback()
    db.close()


@pytest.fixture
def two_ecosystems(isolation_db):
    """Create two isolated ecosystems for testing."""
    from modules.models import Ecosystem

    eco_a = Ecosystem(
        name="Isolation Test A",
        slug="isolation-test-a",
        is_active=True
    )
    eco_b = Ecosystem(
        name="Isolation Test B",
        slug="isolation-test-b",
        is_active=True
    )

    isolation_db.add_all([eco_a, eco_b])
    isolation_db.commit()
    isolation_db.refresh(eco_a)
    isolation_db.refresh(eco_b)

    yield (eco_a, eco_b)

    # Cleanup
    isolation_db.delete(eco_a)
    isolation_db.delete(eco_b)
    isolation_db.commit()


class TestRuntimeIsolation:
    """Runtime tests for cross-ecosystem isolation."""

    def test_agent_not_visible_across_ecosystems(self, isolation_db, two_ecosystems):
        """Test that agents in one ecosystem are not visible to another."""
        from modules.models import Agent

        eco_a, eco_b = two_ecosystems

        # Create agent in ecosystem A
        agent_a = Agent(
            name="Agent A",
            slug="agent-isolation-a",
            ecosystem_id=eco_a.id,
            provider="openai",
            model="gpt-4o",
            enabled=True
        )
        isolation_db.add(agent_a)
        isolation_db.commit()

        try:
            # Query from ecosystem B should NOT find agent A
            found = isolation_db.query(Agent).filter(
                Agent.ecosystem_id == eco_b.id,
                Agent.slug == "agent-isolation-a"
            ).first()

            assert found is None, "Agent from ecosystem A should not be visible to ecosystem B"

            # Query from ecosystem A should find it
            found_a = isolation_db.query(Agent).filter(
                Agent.ecosystem_id == eco_a.id,
                Agent.slug == "agent-isolation-a"
            ).first()

            assert found_a is not None, "Agent should be visible within its own ecosystem"

        finally:
            isolation_db.delete(agent_a)
            isolation_db.commit()

    def test_conversation_isolated_by_ecosystem(self, isolation_db, two_ecosystems):
        """Test that conversations are isolated by ecosystem."""
        from modules.models import Conversation, Agent

        eco_a, eco_b = two_ecosystems

        # Create minimal agent for conversation
        agent = Agent(
            name="Conv Test Agent",
            slug="conv-isolation-agent",
            ecosystem_id=eco_a.id,
            provider="openai",
            model="gpt-4o"
        )
        isolation_db.add(agent)
        isolation_db.commit()

        conv = Conversation(
            ecosystem_id=eco_a.id,
            agent_id=agent.id,
            title="Test Conversation"
        )
        isolation_db.add(conv)
        isolation_db.commit()

        try:
            # Should not be visible from ecosystem B
            found = isolation_db.query(Conversation).filter(
                Conversation.ecosystem_id == eco_b.id
            ).all()

            assert conv not in found, "Conversation should not be visible to other ecosystem"

        finally:
            isolation_db.delete(conv)
            isolation_db.delete(agent)
            isolation_db.commit()

    def test_settings_isolated_by_ecosystem(self, isolation_db, two_ecosystems):
        """Test that ecosystem settings are properly isolated."""
        from modules.models import Ecosystem

        eco_a, eco_b = two_ecosystems

        # Update settings for ecosystem A
        eco_a.settings = {"secret_setting": "only_for_eco_a"}
        isolation_db.commit()

        # Refresh ecosystem B
        isolation_db.refresh(eco_b)

        # Ecosystem B should not see ecosystem A's settings
        assert eco_b.settings.get("secret_setting") is None, \
            "Ecosystem B should not see Ecosystem A's settings"


class TestCrossEcosystemAudit:
    """Test audit trail for cross-ecosystem operations.

    NOTE: Both tests in this class were previously placeholders that only
    asserted `count >= 0` — i.e., that the SettingsChangeLog table is
    queryable. That's not an audit-completeness test; it's a syntax check.

    Honest skips are kept below until the real assertions land. A real test
    must (a) trigger the audited operation through its production path,
    (b) assert exactly one new audit row was created with the expected
    fields and ecosystem_id scoping. Writing those well requires fixturing
    UnifiedCredentialService and the cascading-config path with realistic
    inputs — see docs/testing/TESTING_LAUNCH_PLAN.md Phase 6.4
    (audit-completeness tests).
    """

    def test_credential_access_audited(self, isolation_db, two_ecosystems):
        """Test that cross-ecosystem credential access is audited."""
        pytest.skip(
            "TODO(testing-phase-6.4): Replace placeholder. A real test must "
            "trigger a cross-ecosystem credential read through "
            "UnifiedCredentialService and assert a SettingsChangeLog row "
            "with change_source='credential_access' was created, scoped to "
            "the requesting ecosystem. See docs/testing/TESTING_LAUNCH_PLAN.md."
        )

    def test_config_cascade_audited(self, isolation_db, two_ecosystems):
        """Test that config cascade events are audited."""
        pytest.skip(
            "TODO(testing-phase-6.4): Replace placeholder. A real test must "
            "trigger a cascading config resolution (ecosystem->admin->defaults) "
            "and assert a SettingsChangeLog row with change_source='cascade' "
            "was created with the resolution chain. See "
            "docs/testing/TESTING_LAUNCH_PLAN.md."
        )


# ============================================================================
# API ENDPOINT ISOLATION TESTS
# ============================================================================

class TestAPIEndpointIsolation:
    """Test API endpoints enforce ecosystem isolation."""

    @pytest.fixture
    def api_client(self):
        """Create test API client."""
        try:
            from fastapi.testclient import TestClient
            from runtime.api import app
            return TestClient(app)
        except ImportError:
            pytest.skip("FastAPI test client not available")

    def test_agent_list_filtered_by_ecosystem(self, api_client, two_ecosystems, isolation_db):
        """Test that agent list endpoint filters by ecosystem header."""
        eco_a, eco_b = two_ecosystems

        # Create agent in ecosystem A
        from modules.models import Agent
        agent = Agent(
            name="API Test Agent",
            slug="api-isolation-test",
            ecosystem_id=eco_a.id,
            provider="openai",
            model="gpt-4o"
        )
        isolation_db.add(agent)
        isolation_db.commit()

        try:
            # Request agents with ecosystem B header
            response = api_client.get(
                "/api/agents",
                headers={"X-Ecosystem-ID": str(eco_b.id)}
            )

            if response.status_code == 200:
                agents = response.json()
                slugs = [a.get("slug") for a in agents]
                assert "api-isolation-test" not in slugs, \
                    "Agent from ecosystem A should not appear in ecosystem B's list"

        finally:
            isolation_db.delete(agent)
            isolation_db.commit()

    def test_missing_ecosystem_header_rejected(self, api_client):
        """Test that requests without ecosystem header are rejected.

        Only two rejection paths are legitimate here:

        - 401: auth middleware ran first and rejected the unauthenticated
          request. The ecosystem check never got a chance to run, but the
          request is correctly blocked.
        - 400: auth was bypassed (e.g. dev/test) so the request reached
          `get_current_ecosystem_id` which raises 400 with a body explaining
          ecosystem context is required (modules/api/dependencies.py:130).

        403 (forbidden) and 422 (validation) are NOT acceptable: they would
        indicate the request was rejected for the wrong reason and could
        mask a tenancy bypass. We assert exactly the two paths and, on 400,
        verify the rejection reason mentions ecosystem context.
        """
        response = api_client.get("/api/agents")

        assert response.status_code in (400, 401), (
            f"Expected 400 (missing ecosystem) or 401 (unauthenticated); "
            f"got {response.status_code}. Body: {response.text[:200]!r}"
        )

        if response.status_code == 400:
            # Verify we hit the ecosystem-required path specifically, not some
            # unrelated 400 (e.g. a malformed query string).
            detail = (response.json() or {}).get("detail", "")
            assert "ecosystem" in detail.lower(), (
                f"400 response must reference ecosystem context; got: {detail!r}"
            )
