"""
Tests for the enhanced logging system

Tests cover:
- StructuredLogger / MultiTenantLogger (database-backed logging)
- LoggingContext (preferred context management)
- PerformanceMetrics
- Error categorization
- Middleware integration
"""

import pytest
import json
import logging
import warnings
from unittest.mock import patch, MagicMock
from modules.log_handlers_utils import (
    StructuredLogger,
    ErrorCategory,
    PerformanceMetrics,
    get_logger,
    performance_logger,
    MultiTenantLogger,
)
from modules.log_handlers.database_handler import LoggingContext, DatabaseHandler
from modules.middleware import LoggingMiddleware, ErrorHandlingMiddleware
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


class TestStructuredLogger:
    """Test the StructuredLogger class"""

    def test_logger_creation(self):
        """Test logger creation and basic functionality"""
        logger = StructuredLogger("test_logger")
        assert logger.logger.name == "test_logger"
        assert logger.request_id is None

    def test_set_request_id_deprecated(self):
        """Test that set_request_id emits deprecation warning"""
        logger = StructuredLogger("test_logger")
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            logger.set_request_id("req-123")
            assert len(w) == 1
            assert issubclass(w[0].category, DeprecationWarning)
            assert "LoggingContext" in str(w[0].message)
        # Value should still be set for backward compatibility
        assert logger.request_id == "req-123"

    def test_set_user_context_deprecated(self):
        """Test that set_user_context emits deprecation warning"""
        logger = StructuredLogger("test_logger")
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            logger.set_user_context(user_id="123", ecosystem_id="1")
            assert len(w) == 1
            assert issubclass(w[0].category, DeprecationWarning)
        assert logger.user_id == "123"
        assert logger.ecosystem_id == "1"

    def test_log_formats(self):
        """Test different log levels"""
        logger = StructuredLogger("test_logger")

        with patch.object(logger.logger, 'log') as mock_log:
            logger.info("Test message", {"key": "value"})
            mock_log.assert_called_once()

            # Verify JSON format
            call_args = mock_log.call_args
            log_entry = json.loads(call_args[0][1])
            assert log_entry["message"] == "Test message"
            assert log_entry["key"] == "value"

    def test_error_categorization(self):
        """Test error categorization"""
        logger = StructuredLogger("test_logger")

        # Test HTTPException with status code
        http_error = HTTPException(status_code=500, detail="Server error")
        error_info = logger._categorize_error(http_error)
        assert error_info["category"] == ErrorCategory.SERVER_ERROR
        assert error_info["status_code"] == 500

        # Test 404 error
        not_found_error = HTTPException(status_code=404, detail="Not found")
        error_info = logger._categorize_error(not_found_error)
        assert error_info["category"] == ErrorCategory.RESOURCE_ERROR

        # Test 422 validation error
        validation_error = HTTPException(status_code=422, detail="Validation failed")
        error_info = logger._categorize_error(validation_error)
        assert error_info["category"] == ErrorCategory.VALIDATION_ERROR


class TestLoggingContext:
    """Test the LoggingContext context manager (preferred approach)"""

    def test_context_sets_handler_attributes(self):
        """Test that LoggingContext sets attributes on DatabaseHandler"""
        handler = DatabaseHandler()
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)

        try:
            with LoggingContext(
                ecosystem_id=1,
                user_id=123,
                agent_id=456,
                request_id="req-abc"
            ):
                # Inside context, handler should have values set
                assert handler.ecosystem_id == 1
                assert handler.user_id == 123
                assert handler.agent_id == 456
                assert handler.request_id == "req-abc"

            # Outside context, handler should be cleared
            assert handler.ecosystem_id is None
            assert handler.user_id is None
        finally:
            root_logger.removeHandler(handler)

    def test_context_manager_clears_on_exception(self):
        """Test that context is cleared even when exception occurs"""
        handler = DatabaseHandler()
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)

        try:
            with pytest.raises(ValueError):
                with LoggingContext(ecosystem_id=99):
                    assert handler.ecosystem_id == 99
                    raise ValueError("test error")

            # Context should still be cleared after exception
            assert handler.ecosystem_id is None
        finally:
            root_logger.removeHandler(handler)

    def test_context_sets_workflow_and_task_id(self):
        """Test that LoggingContext sets workflow_id and task_id on DatabaseHandler"""
        handler = DatabaseHandler()
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)

        try:
            with LoggingContext(
                ecosystem_id=1,
                workflow_id="42",
                task_id="exec-123"
            ):
                # Inside context, handler should have values set
                assert handler.ecosystem_id == 1
                assert handler.workflow_id == "42"
                assert handler.task_id == "exec-123"

            # Outside context, handler should be cleared
            assert handler.workflow_id is None
            assert handler.task_id is None
        finally:
            root_logger.removeHandler(handler)


class TestPerformanceMetrics:
    """Test the PerformanceMetrics class"""

    def test_metrics_creation(self):
        """Test metrics creation and timing"""
        metrics = PerformanceMetrics().start("test_operation")
        assert metrics.operation_name == "test_operation"
        assert metrics.start_time is not None
        assert metrics.end_time is None

        metrics.end(success=True)
        assert metrics.success is True
        assert metrics.duration_ms is not None
        assert metrics.duration_ms > 0

    def test_metrics_to_dict(self):
        """Test metrics serialization"""
        metrics = PerformanceMetrics().start("test_operation")
        metrics.end(success=True)

        data = metrics.to_dict()
        # Note: key is "operation_name" not "operation"
        assert data["operation_name"] == "test_operation"
        assert data["success"] is True
        assert data["duration_ms"] is not None
        assert "context" in data


class TestErrorCategories:
    """Test error categorization"""
    
    def test_server_errors(self):
        """Test 5xx error categorization"""
        logger = StructuredLogger("test")
        
        for status_code in [500, 502, 503, 504]:
            error = HTTPException(status_code=status_code)
            error_info = logger._categorize_error(error)
            assert error_info["category"] == ErrorCategory.SERVER_ERROR
    
    def test_client_errors(self):
        """Test 4xx error categorization"""
        logger = StructuredLogger("test")
        
        # Test specific client errors
        test_cases = [
            (401, ErrorCategory.AUTH_ERROR),
            (403, ErrorCategory.PERMISSION_ERROR),
            (404, ErrorCategory.RESOURCE_ERROR),
            (422, ErrorCategory.VALIDATION_ERROR),
            (400, ErrorCategory.CLIENT_ERROR),
        ]
        
        for status_code, expected_category in test_cases:
            error = HTTPException(status_code=status_code)
            error_info = logger._categorize_error(error)
            assert error_info["category"] == expected_category


class TestMiddleware:
    """Test middleware functionality"""
    
    def test_logging_middleware(self):
        """Test logging middleware"""
        app = FastAPI()
        middleware = LoggingMiddleware(app)
        
        # Mock request and response
        mock_request = MagicMock()
        mock_request.method = "GET"
        mock_request.url.path = "/test"
        mock_request.client.host = "127.0.0.1"
        mock_request.headers = {}
        
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {}
        
        mock_call_next = MagicMock(return_value=mock_response)
        
        # Test middleware execution
        with patch.object(middleware.logger, 'info') as mock_info:
            response = middleware.dispatch(mock_request, mock_call_next)
            assert response == mock_response
            assert mock_info.called
    
    def test_error_handling_middleware(self):
        """Test error handling middleware"""
        app = FastAPI()
        middleware = ErrorHandlingMiddleware(app)
        
        mock_request = MagicMock()
        mock_request.url.path = "/test"
        mock_request.method = "GET"
        
        # Test HTTPException handling
        def raise_http_error():
            raise HTTPException(status_code=404, detail="Not found")
        
        mock_call_next = MagicMock(side_effect=raise_http_error)
        
        with patch.object(middleware.logger, 'log_error') as mock_log_error:
            response = middleware.dispatch(mock_request, mock_call_next)
            assert response.status_code == 404
            assert mock_log_error.called


class TestDecorators:
    """Test logging decorators"""
    
    def test_performance_logger(self):
        """Test performance logger decorator"""
        
        @performance_logger("test_operation")
        def test_function():
            return "success"
        
        # Test successful execution
        with patch('modules.log_handlers_utils.StructuredLogger') as mock_logger:
            result = test_function()
            assert result == "success"
    
    def test_performance_logger_with_error(self):
        """Test performance logger with error"""
        
        @performance_logger("test_operation")
        def test_function():
            raise ValueError("Test error")
        
        # Test error handling
        with patch('modules.log_handlers_utils.StructuredLogger') as mock_logger:
            with pytest.raises(ValueError):
                test_function()


def test_get_logger():
    """Test get_logger function"""
    logger = get_logger("test_module")
    assert isinstance(logger, StructuredLogger)
    assert logger.logger.name == "test_module"


class TestDatabaseHandler:
    """Test the DatabaseHandler class"""

    def test_handler_creation(self):
        """Test DatabaseHandler can be created"""
        handler = DatabaseHandler()
        assert handler.ecosystem_id is None
        assert handler.user_id is None

    def test_set_context(self):
        """Test setting context on handler"""
        handler = DatabaseHandler()
        handler.set_context(
            ecosystem_id=1,
            user_id=123,
            agent_id=456,
            request_id="req-abc"
        )
        assert handler.ecosystem_id == 1
        assert handler.user_id == 123
        assert handler.agent_id == 456
        assert handler.request_id == "req-abc"

    def test_set_context_with_workflow_and_task(self):
        """Test setting workflow_id and task_id context on handler"""
        handler = DatabaseHandler()
        handler.set_context(
            ecosystem_id=1,
            workflow_id="42",
            task_id="exec-123"
        )
        assert handler.ecosystem_id == 1
        assert handler.workflow_id == "42"
        assert handler.task_id == "exec-123"

    def test_clear_context(self):
        """Test clearing context on handler"""
        handler = DatabaseHandler()
        handler.set_context(ecosystem_id=1, user_id=123, workflow_id="42", task_id="exec-123")
        handler.clear_context()
        assert handler.ecosystem_id is None
        assert handler.user_id is None
        assert handler.workflow_id is None
        assert handler.task_id is None

    def test_level_to_severity(self):
        """Test level to severity conversion"""
        handler = DatabaseHandler()
        assert handler._level_to_severity(logging.CRITICAL) == 'critical'
        assert handler._level_to_severity(logging.ERROR) == 'high'
        assert handler._level_to_severity(logging.WARNING) == 'medium'
        assert handler._level_to_severity(logging.INFO) == 'low'
        assert handler._level_to_severity(logging.DEBUG) == 'low'

    def test_determine_log_scope_ecosystem(self):
        """Test log scope determination for ecosystem logs"""
        handler = DatabaseHandler()
        # With ecosystem_id and agent category -> ecosystem scope
        scope = handler._determine_log_scope(1, 'agent', 'test.logger')
        assert scope == 'ecosystem'

        scope = handler._determine_log_scope(1, 'conversation', 'test.logger')
        assert scope == 'ecosystem'

    def test_determine_log_scope_global(self):
        """Test log scope determination for global logs"""
        handler = DatabaseHandler()
        # No ecosystem_id and startup category -> global scope
        scope = handler._determine_log_scope(None, 'startup', 'test.logger')
        assert scope == 'global'

        scope = handler._determine_log_scope(None, 'migration', 'alembic')
        assert scope == 'global'

    def test_determine_log_scope_multi_ecosystem(self):
        """Test log scope determination for multi-ecosystem logs"""
        handler = DatabaseHandler()
        # No ecosystem_id and non-system category -> multi_ecosystem scope
        scope = handler._determine_log_scope(None, 'api', 'scheduler')
        assert scope == 'multi_ecosystem'


class TestNoFileLogging:
    """Tests to verify file-based logging has been removed"""

    def test_no_ecosystem_log_dir_attribute(self):
        """Verify MultiTenantLogger no longer has ecosystem_log_dir"""
        logger = MultiTenantLogger("test")
        assert not hasattr(logger, 'ecosystem_log_dir')

    def test_no_file_handler_created(self):
        """Verify no FileHandler is created when setting tenant context"""
        logger = MultiTenantLogger("test")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            logger.set_tenant_context(tenant_id="t1", ecosystem_id="1")

        # Check no FileHandler in logger's handlers
        for handler in logger.logger.handlers:
            assert not isinstance(handler, logging.FileHandler)


# Note: API endpoint tests (get_tenant_error_summary, get_error_details,
# get_error_trends, get_actionable_errors) require database access and
# should be in tests/integration/test_logging_api.py


if __name__ == "__main__":
    pytest.main([__file__]) 