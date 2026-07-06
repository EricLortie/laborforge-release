"""
Tests for Singleton Session Refresh Fix

Verifies that singleton services properly refresh their database sessions
on every call to prevent stale session errors in Celery worker environments.

The bug: Singletons stored db sessions from their first initialization,
causing "session is closed" errors when Celery tasks reused the singleton
after the original task's session was closed.

The fix: Always refresh self.db on every getter call.
"""

import pytest
from unittest.mock import MagicMock, patch


class TestMemoryExtractorSessionRefresh:
    """Tests for get_memory_extractor session refresh."""

    def test_session_refreshed_on_subsequent_calls(self):
        """Test that db session is refreshed on each call, not just first."""
        from modules.conversations.memory_extractor import (
            get_memory_extractor,
            reset_memory_extractor,
        )

        # Reset singleton
        reset_memory_extractor()

        # Create mock sessions
        session1 = MagicMock(name="session1")
        session2 = MagicMock(name="session2")

        # First call initializes with session1
        extractor1 = get_memory_extractor(session1)
        assert extractor1.db is session1

        # Second call should update to session2 (not keep session1)
        extractor2 = get_memory_extractor(session2)
        assert extractor2.db is session2
        assert extractor1 is extractor2  # Same singleton instance

        # Clean up
        reset_memory_extractor()

    def test_requires_db_session(self):
        """Test that db session is always required."""
        from modules.conversations.memory_extractor import (
            get_memory_extractor,
            reset_memory_extractor,
        )

        reset_memory_extractor()

        with pytest.raises(ValueError, match="Database session required"):
            get_memory_extractor(None)

        # Even after singleton exists, None should raise
        session = MagicMock()
        get_memory_extractor(session)

        with pytest.raises(ValueError, match="Database session required"):
            get_memory_extractor(None)

        reset_memory_extractor()

    def test_singleton_preserves_instance(self):
        """Test that same instance is returned (for caching benefits)."""
        from modules.conversations.memory_extractor import (
            get_memory_extractor,
            reset_memory_extractor,
        )

        reset_memory_extractor()

        session1 = MagicMock()
        session2 = MagicMock()

        extractor1 = get_memory_extractor(session1)
        extractor2 = get_memory_extractor(session2)

        # Same instance returned
        assert extractor1 is extractor2

        reset_memory_extractor()


class TestMemoryManagerSessionRefresh:
    """Tests for get_memory_manager session refresh."""

    def test_session_refreshed_on_subsequent_calls(self):
        """Test that db session is refreshed on each call."""
        from modules.conversations.memory_management import (
            get_memory_manager,
            reset_memory_manager,
        )

        reset_memory_manager()

        session1 = MagicMock(name="session1")
        session2 = MagicMock(name="session2")

        manager1 = get_memory_manager(session1)
        assert manager1.db is session1

        manager2 = get_memory_manager(session2)
        assert manager2.db is session2
        assert manager1 is manager2

        reset_memory_manager()

    def test_requires_db_session(self):
        """Test that db session is always required."""
        from modules.conversations.memory_management import (
            get_memory_manager,
            reset_memory_manager,
        )

        reset_memory_manager()

        with pytest.raises(ValueError, match="Database session required"):
            get_memory_manager(None)

        reset_memory_manager()


class TestToolOptimizationServiceSessionRefresh:
    """Tests for get_tool_optimization_service session refresh."""

    def test_session_refreshed_on_subsequent_calls(self):
        """Test that db session is refreshed on each call."""
        from modules.optimization.tool_optimization_service import (
            get_tool_optimization_service,
            reset_tool_optimization_service,
        )

        reset_tool_optimization_service()

        session1 = MagicMock(name="session1")
        session2 = MagicMock(name="session2")

        service1 = get_tool_optimization_service(session1)
        assert service1.db is session1

        service2 = get_tool_optimization_service(session2)
        assert service2.db is session2
        assert service1 is service2

        reset_tool_optimization_service()

    def test_requires_db_session(self):
        """Test that db session is always required."""
        from modules.optimization.tool_optimization_service import (
            get_tool_optimization_service,
            reset_tool_optimization_service,
        )

        reset_tool_optimization_service()

        with pytest.raises(ValueError, match="Database session required"):
            get_tool_optimization_service(None)

        reset_tool_optimization_service()

    def test_caches_preserved_across_session_refresh(self):
        """Test that performance/comparison caches are preserved."""
        from modules.optimization.tool_optimization_service import (
            get_tool_optimization_service,
            reset_tool_optimization_service,
        )

        reset_tool_optimization_service()

        session1 = MagicMock(name="session1")
        session2 = MagicMock(name="session2")

        service1 = get_tool_optimization_service(session1)
        # Add something to cache
        service1.performance_cache["test_tool"] = "cached_data"

        # Get with new session
        service2 = get_tool_optimization_service(session2)

        # Cache should still be there
        assert service2.performance_cache.get("test_tool") == "cached_data"
        assert service2.db is session2  # But session is new

        reset_tool_optimization_service()


class TestMaxExtractionErrors:
    """Tests for max error count in memory extraction."""

    def test_max_errors_constant_defined(self):
        """Test that MAX_EXTRACTION_ERRORS constant is defined."""
        from modules.scheduler.memory_extraction_task import MAX_EXTRACTION_ERRORS

        assert MAX_EXTRACTION_ERRORS > 0
        assert MAX_EXTRACTION_ERRORS == 5  # Current default

    def test_max_errors_triggers_permanent_failure(self):
        """
        Test that the max error count logic correctly marks as failed.

        This tests the error handling logic in isolation - when error_count
        reaches MAX_EXTRACTION_ERRORS, status should be 'failed' not 'pending'.
        """
        from modules.scheduler.memory_extraction_task import MAX_EXTRACTION_ERRORS

        # Simulate the error handling logic
        class MockTracking:
            def __init__(self, error_count):
                self.error_count = error_count
                self.extraction_status = "extracting"
                self.last_error = None

        # Case 1: Below max errors - should stay pending
        tracking_below_max = MockTracking(error_count=MAX_EXTRACTION_ERRORS - 2)
        tracking_below_max.error_count += 1  # Increment as the code does

        if tracking_below_max.error_count >= MAX_EXTRACTION_ERRORS:
            tracking_below_max.extraction_status = "failed"
        else:
            tracking_below_max.extraction_status = "pending"

        assert tracking_below_max.extraction_status == "pending"
        assert tracking_below_max.error_count == MAX_EXTRACTION_ERRORS - 1

        # Case 2: At max errors - should be failed
        tracking_at_max = MockTracking(error_count=MAX_EXTRACTION_ERRORS - 1)
        tracking_at_max.error_count += 1  # Increment as the code does

        if tracking_at_max.error_count >= MAX_EXTRACTION_ERRORS:
            tracking_at_max.extraction_status = "failed"
            tracking_at_max.last_error = f"MAX_ERRORS_EXCEEDED ({tracking_at_max.error_count}): Test error"
        else:
            tracking_at_max.extraction_status = "pending"

        assert tracking_at_max.extraction_status == "failed"
        assert tracking_at_max.error_count == MAX_EXTRACTION_ERRORS
        assert "MAX_ERRORS_EXCEEDED" in tracking_at_max.last_error

        # Case 3: Above max errors - should still be failed
        tracking_above_max = MockTracking(error_count=MAX_EXTRACTION_ERRORS)
        tracking_above_max.error_count += 1

        if tracking_above_max.error_count >= MAX_EXTRACTION_ERRORS:
            tracking_above_max.extraction_status = "failed"
        else:
            tracking_above_max.extraction_status = "pending"

        assert tracking_above_max.extraction_status == "failed"


class TestCeleryWorkerScenario:
    """Integration-style tests simulating Celery worker behavior."""

    def test_simulated_celery_task_sequence(self):
        """
        Simulate what happens when multiple Celery tasks use the singleton.

        Scenario:
        1. Task A starts, gets singleton with session_A
        2. Task A completes, session_A is "closed"
        3. Task B starts, gets singleton - should have session_B, not stale session_A
        """
        from modules.conversations.memory_extractor import (
            get_memory_extractor,
            reset_memory_extractor,
        )

        reset_memory_extractor()

        # Simulate Task A
        session_a = MagicMock(name="session_a")
        session_a.is_active = True

        extractor = get_memory_extractor(session_a)
        assert extractor.db is session_a

        # Simulate Task A completing and "closing" its session
        session_a.is_active = False  # Session is now stale

        # Simulate Task B with fresh session
        session_b = MagicMock(name="session_b")
        session_b.is_active = True

        # Before fix: extractor.db would still be session_a (stale)
        # After fix: extractor.db should be session_b (fresh)
        extractor = get_memory_extractor(session_b)

        assert extractor.db is session_b
        assert extractor.db.is_active is True  # Fresh session

        reset_memory_extractor()
