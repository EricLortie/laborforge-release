"""
Enhanced Error Handling for Workflow Execution

Provides comprehensive error handling with:
- Detailed error messages with context
- Error categorization
- Retry strategies
- Partial state recovery
- Error aggregation and reporting
"""

import logging
import traceback
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from enum import Enum

logger = logging.getLogger(__name__)


class ErrorCategory(Enum):
    """Categories of workflow errors for better diagnostics."""
    COMPILATION = "compilation"
    VALIDATION = "validation"
    CONFIGURATION = "configuration"
    NODE_EXECUTION = "node_execution"
    STATE_MANAGEMENT = "state_management"
    PROVIDER = "provider"
    NETWORK = "network"
    TIMEOUT = "timeout"
    RESOURCE = "resource"
    PERMISSION = "permission"
    RUNTIME = "runtime"  # General runtime errors during execution
    UNKNOWN = "unknown"


class ErrorSeverity(Enum):
    """Error severity levels."""
    FATAL = "fatal"  # Cannot continue, workflow must fail
    ERROR = "error"  # Node failed, but workflow might continue
    WARNING = "warning"  # Issue detected, but execution continues
    INFO = "info"  # Informational, not an error


class WorkflowError:
    """
    Structured error information with context.
    
    Provides rich error information for debugging and user feedback.
    """
    
    def __init__(
        self,
        error: Exception,
        category: ErrorCategory = ErrorCategory.UNKNOWN,
        severity: ErrorSeverity = ErrorSeverity.ERROR,
        node_id: Optional[str] = None,
        node_type: Optional[str] = None,
        execution_id: Optional[int] = None,
        workflow_id: Optional[int] = None,
        state_snapshot: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
        recommendations: Optional[List[str]] = None
    ):
        """
        Initialize workflow error with context.
        
        Args:
            error: The original exception
            category: Error category for better diagnostics
            severity: Error severity level
            node_id: ID of node where error occurred
            node_type: Type of node that failed
            execution_id: Workflow execution ID
            workflow_id: Workflow ID
            state_snapshot: State at time of error
            context: Additional context information
            recommendations: User-facing recommendations
        """
        self.error = error
        self.category = category
        self.severity = severity
        self.node_id = node_id
        self.node_type = node_type
        self.execution_id = execution_id
        self.workflow_id = workflow_id
        self.state_snapshot = state_snapshot or {}
        self.context = context or {}
        self.recommendations = recommendations or []
        self.timestamp = datetime.now(timezone.utc)
        self.stack_trace = traceback.format_exc()
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "error_message": str(self.error),
            "error_type": type(self.error).__name__,
            "category": self.category.value,
            "severity": self.severity.value,
            "node_id": self.node_id,
            "node_type": self.node_type,
            "execution_id": self.execution_id,
            "workflow_id": self.workflow_id,
            "timestamp": self.timestamp.isoformat(),
            "context": self.context,
            "recommendations": self.recommendations,
            "stack_trace": self.stack_trace
        }
    
    def get_user_message(self) -> str:
        """Get user-friendly error message."""
        base_message = f"Error in workflow execution"
        
        if self.node_id:
            base_message += f" at node '{self.node_id}'"
        
        if self.node_type:
            base_message += f" (type: {self.node_type})"
        
        base_message += f": {str(self.error)}"
        
        if self.recommendations:
            base_message += "\n\nRecommendations:"
            for rec in self.recommendations:
                base_message += f"\n  - {rec}"
        
        return base_message
    
    def should_retry(self) -> bool:
        """Determine if error is retryable."""
        # Network errors are usually retryable
        if self.category == ErrorCategory.NETWORK:
            return True
        
        # Timeouts are retryable
        if self.category == ErrorCategory.TIMEOUT:
            return True
        
        # Provider errors might be transient
        if self.category == ErrorCategory.PROVIDER:
            return True
        
        # Configuration and validation errors are not retryable
        if self.category in [ErrorCategory.CONFIGURATION, ErrorCategory.VALIDATION]:
            return False
        
        # Fatal errors are not retryable
        if self.severity == ErrorSeverity.FATAL:
            return False
        
        return False


class ErrorHandler:
    """
    Handles workflow errors with enhanced diagnostics and recovery.
    """
    
    def __init__(self):
        """Initialize error handler."""
        self.errors: List[WorkflowError] = []
    
    def categorize_error(self, error: Exception, context: Optional[Dict[str, Any]] = None) -> ErrorCategory:
        """
        Categorize error based on exception type and context.
        
        Args:
            error: Exception to categorize
            context: Additional context for categorization
            
        Returns:
            ErrorCategory
        """
        error_str = str(error).lower()
        error_type = type(error).__name__
        
        # Import-related errors
        if "cannot import" in error_str or "no module named" in error_str:
            return ErrorCategory.CONFIGURATION
        
        # Compilation errors
        if "compilation" in error_str or "CompilationError" in error_type:
            return ErrorCategory.COMPILATION
        
        # Validation errors
        if "validation" in error_str or "ValidationError" in error_type:
            return ErrorCategory.VALIDATION
        
        # Node execution errors
        if "NodeExecutionError" in error_type or "node" in error_str:
            return ErrorCategory.NODE_EXECUTION
        
        # State errors
        if "state" in error_str or "StateError" in error_type:
            return ErrorCategory.STATE_MANAGEMENT
        
        # Provider errors
        if "provider" in error_str or "ProviderError" in error_type:
            return ErrorCategory.PROVIDER
        
        # Network errors
        if any(keyword in error_str for keyword in ["connection", "timeout", "network", "unreachable", "dns"]):
            return ErrorCategory.NETWORK
        
        # Timeout errors
        if "timeout" in error_str or "TimeoutError" in error_type:
            return ErrorCategory.TIMEOUT
        
        # Resource errors
        if any(keyword in error_str for keyword in ["memory", "disk", "resource", "quota"]):
            return ErrorCategory.RESOURCE
        
        # Permission errors
        if any(keyword in error_str for keyword in ["permission", "forbidden", "unauthorized", "access denied"]):
            return ErrorCategory.PERMISSION
        
        return ErrorCategory.UNKNOWN
    
    def generate_recommendations(self, error: Exception, category: ErrorCategory, context: Optional[Dict[str, Any]] = None) -> List[str]:
        """
        Generate user-facing recommendations based on error.
        
        Args:
            error: Exception that occurred
            category: Error category
            context: Additional context
            
        Returns:
            List of recommendation strings
        """
        recommendations = []
        error_str = str(error).lower()
        
        if category == ErrorCategory.COMPILATION:
            recommendations.append("Check that all node types are valid and properly configured")
            recommendations.append("Verify workflow definition structure")
            if "missing" in error_str:
                recommendations.append("Ensure all required nodes are present in the workflow")
        
        elif category == ErrorCategory.VALIDATION:
            recommendations.append("Review node configuration for required fields")
            recommendations.append("Check that all referenced state keys exist")
            if "required" in error_str:
                recommendations.append("Add missing required configuration fields")
        
        elif category == ErrorCategory.CONFIGURATION:
            recommendations.append("Verify all required configuration values are set")
            recommendations.append("Check ecosystem settings for missing providers")
            if "api_key" in error_str or "token" in error_str:
                recommendations.append("Ensure API keys and tokens are configured")
        
        elif category == ErrorCategory.NODE_EXECUTION:
            recommendations.append("Check node logs for detailed error information")
            recommendations.append("Verify input data meets node requirements")
            if context and context.get("node_type"):
                recommendations.append(f"Review {context['node_type']} node documentation")
        
        elif category == ErrorCategory.PROVIDER:
            recommendations.append("Check provider configuration and credentials")
            recommendations.append("Verify provider service is accessible")
            recommendations.append("Review provider-specific error messages")
        
        elif category == ErrorCategory.NETWORK:
            recommendations.append("Check network connectivity")
            recommendations.append("Verify external service endpoints are correct")
            recommendations.append("Retry the operation")
        
        elif category == ErrorCategory.TIMEOUT:
            recommendations.append("Increase timeout value in workflow configuration")
            recommendations.append("Check if external services are responding")
            recommendations.append("Consider breaking workflow into smaller steps")
        
        elif category == ErrorCategory.RESOURCE:
            recommendations.append("Check system resources (memory, disk space)")
            recommendations.append("Consider reducing workflow complexity")
            recommendations.append("Review resource limits and quotas")
        
        elif category == ErrorCategory.PERMISSION:
            recommendations.append("Verify user permissions for this workflow")
            recommendations.append("Check ecosystem access controls")
            recommendations.append("Ensure all required resources are accessible")
        
        else:
            recommendations.append("Check workflow logs for more details")
            recommendations.append("Contact support if issue persists")
        
        return recommendations
    
    def handle_error(
        self,
        error: Exception,
        node_id: Optional[str] = None,
        node_type: Optional[str] = None,
        execution_id: Optional[int] = None,
        workflow_id: Optional[int] = None,
        state_snapshot: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None
    ) -> WorkflowError:
        """
        Handle error with enhanced diagnostics.
        
        Args:
            error: Exception that occurred
            node_id: ID of node where error occurred
            node_type: Type of node that failed
            execution_id: Workflow execution ID
            workflow_id: Workflow ID
            state_snapshot: State at time of error
            context: Additional context information
            
        Returns:
            WorkflowError with full context
        """
        # Categorize error
        category = self.categorize_error(error, context)
        
        # Determine severity
        severity = ErrorSeverity.ERROR
        if category == ErrorCategory.COMPILATION:
            severity = ErrorSeverity.FATAL
        elif category == ErrorCategory.VALIDATION:
            severity = ErrorSeverity.FATAL
        elif "fatal" in str(error).lower():
            severity = ErrorSeverity.FATAL
        elif "warning" in str(error).lower():
            severity = ErrorSeverity.WARNING
        
        # Generate recommendations
        full_context = context or {}
        if node_type:
            full_context["node_type"] = node_type
        
        recommendations = self.generate_recommendations(error, category, full_context)
        
        # Create workflow error
        workflow_error = WorkflowError(
            error=error,
            category=category,
            severity=severity,
            node_id=node_id,
            node_type=node_type,
            execution_id=execution_id,
            workflow_id=workflow_id,
            state_snapshot=state_snapshot,
            context=full_context,
            recommendations=recommendations
        )
        
        # Store error
        self.errors.append(workflow_error)
        
        # Log error with full context
        log_message = f"Workflow error [{category.value}/{severity.value}]"
        if execution_id:
            log_message += f" Execution {execution_id}"
        if node_id:
            log_message += f" Node {node_id}"
        log_message += f": {str(error)}"
        
        if severity == ErrorSeverity.FATAL:
            logger.error(log_message, exc_info=True)
        elif severity == ErrorSeverity.ERROR:
            logger.error(log_message)
        elif severity == ErrorSeverity.WARNING:
            logger.warning(log_message)
        else:
            logger.info(log_message)
        
        return workflow_error
    
    def get_error_summary(self) -> Dict[str, Any]:
        """
        Get summary of all errors encountered.
        
        Returns:
            Dict with error statistics and details
        """
        if not self.errors:
            return {
                "total_errors": 0,
                "by_category": {},
                "by_severity": {},
                "errors": []
            }
        
        # Count by category
        by_category = {}
        for error in self.errors:
            category = error.category.value
            by_category[category] = by_category.get(category, 0) + 1
        
        # Count by severity
        by_severity = {}
        for error in self.errors:
            severity = error.severity.value
            by_severity[severity] = by_severity.get(severity, 0) + 1
        
        return {
            "total_errors": len(self.errors),
            "by_category": by_category,
            "by_severity": by_severity,
            "errors": [error.to_dict() for error in self.errors]
        }
    
    def clear_errors(self):
        """Clear all stored errors."""
        self.errors = []
    
    def get_retry_strategy(self, error: WorkflowError) -> Optional[Dict[str, Any]]:
        """
        Get retry strategy for an error.
        
        Args:
            error: WorkflowError to analyze
            
        Returns:
            Dict with retry strategy or None if not retryable
        """
        if not error.should_retry():
            return None
        
        strategy = {
            "retryable": True,
            "max_retries": 3,
            "backoff": "exponential",
            "initial_delay": 1,
            "max_delay": 60
        }
        
        # Adjust strategy based on error category
        if error.category == ErrorCategory.NETWORK:
            strategy["max_retries"] = 5
            strategy["initial_delay"] = 2
        
        elif error.category == ErrorCategory.TIMEOUT:
            strategy["max_retries"] = 2
            strategy["initial_delay"] = 5
        
        elif error.category == ErrorCategory.PROVIDER:
            strategy["max_retries"] = 3
            strategy["backoff"] = "linear"
        
        return strategy


# Global error handler instance
_error_handler = ErrorHandler()


def get_error_handler() -> ErrorHandler:
    """Get global error handler instance."""
    return _error_handler

