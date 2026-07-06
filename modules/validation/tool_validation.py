"""
Tool Call Validation Service

This module provides comprehensive validation and error handling for tool calls,
including input validation, parameter checking, and error recovery strategies.
"""

from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
from datetime import datetime, timezone
import re
import json
from modules.log_handlers_utils import get_logger

logger = get_logger("tool_validation")

class ValidationSeverity(Enum):
    """Severity levels for validation issues."""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"

@dataclass
class ValidationIssue:
    """Represents a validation issue found during tool call validation."""
    field: str
    message: str
    severity: ValidationSeverity
    suggested_fix: Optional[str] = None
    code: Optional[str] = None

@dataclass
class ValidationResult:
    """Result of tool call validation."""
    is_valid: bool
    issues: List[ValidationIssue]
    warnings: List[ValidationIssue]
    errors: List[ValidationIssue]
    critical_errors: List[ValidationIssue]

class ToolValidator:
    """Validates tool calls and their parameters."""
    
    def __init__(self):
        self.validators = {
            'tavily_search': self._validate_tavily_search,
            'calculator': self._validate_calculator,
            'web_search': self._validate_web_search,
            'file_operations': self._validate_file_operations,
            'database_query': self._validate_database_query,
            'api_call': self._validate_api_call
        }
        self._validation_outcomes = []
    
    def validate_tool_call(
        self, 
        tool_id: str, 
        tool_input: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None
    ) -> ValidationResult:
        """
        Validate a tool call and its parameters.
        
        Args:
            tool_id: Identifier for the tool
            tool_input: Input parameters for the tool
            context: Additional context for validation
            
        Returns:
            ValidationResult containing validation issues and recommendations
        """
        issues = []
        
        # Basic validation
        issues.extend(self._validate_basic_structure(tool_id, tool_input))
        
        # Tool-specific validation
        if tool_id in self.validators:
            issues.extend(self.validators[tool_id](tool_input, context))
        else:
            issues.append(ValidationIssue(
                field="tool_id",
                message=f"Unknown tool: {tool_id}",
                severity=ValidationSeverity.WARNING,
                suggested_fix="Verify tool ID is correct"
            ))
        
        # Categorize issues
        warnings = [i for i in issues if i.severity == ValidationSeverity.WARNING]
        errors = [i for i in issues if i.severity == ValidationSeverity.ERROR]
        critical_errors = [i for i in issues if i.severity == ValidationSeverity.CRITICAL]
        
        is_valid = len(errors) == 0 and len(critical_errors) == 0
        
        return ValidationResult(
            is_valid=is_valid,
            issues=issues,
            warnings=warnings,
            errors=errors,
            critical_errors=critical_errors
        )
    
    def track_validation_outcome(self, tool_id: str, validation_result: ValidationResult, 
                               context: Dict[str, Any] = None) -> None:
        """Track validation outcome for analytics."""
        try:
            # Log validation outcome for analytics
            outcome_data = {
                "tool_id": tool_id,
                "is_valid": validation_result.is_valid,
                "total_issues": len(validation_result.issues),
                "warnings": len(validation_result.warnings),
                "errors": len(validation_result.errors),
                "critical_errors": len(validation_result.critical_errors),
                "context": context or {},
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
            
            # Log the validation outcome
            logger.info(f"Validation outcome for {tool_id}: valid={validation_result.is_valid}, "
                       f"issues={len(validation_result.issues)} (warnings={len(validation_result.warnings)}, "
                       f"errors={len(validation_result.errors)}, critical={len(validation_result.critical_errors)})")
            
            # Store validation outcome in a simple way (could be enhanced with database storage)
            self._validation_outcomes.append(outcome_data)
            
        except Exception as e:
            logger.error(f"Failed to track validation outcome: {e}")
    
    def get_validation_stats(self, tool_id: str = None) -> Dict[str, Any]:
        """Get validation statistics."""
        if tool_id:
            outcomes = [o for o in self._validation_outcomes if o.get('tool_id') == tool_id]
        else:
            outcomes = self._validation_outcomes
        
        if not outcomes:
            return {
                "total_validations": 0,
                "valid_count": 0,
                "invalid_count": 0,
                "success_rate": 0.0,
                "avg_issues_per_validation": 0.0
            }
        
        valid_count = sum(1 for o in outcomes if o.get('is_valid', False))
        invalid_count = len(outcomes) - valid_count
        total_issues = sum(o.get('total_issues', 0) for o in outcomes)
        
        return {
            "total_validations": len(outcomes),
            "valid_count": valid_count,
            "invalid_count": invalid_count,
            "success_rate": (valid_count / len(outcomes)) * 100 if outcomes else 0.0,
            "avg_issues_per_validation": total_issues / len(outcomes) if outcomes else 0.0
        }
    
    def _validate_basic_structure(
        self, 
        tool_id: str, 
        tool_input: Dict[str, Any]
    ) -> List[ValidationIssue]:
        """Validate basic structure of tool call."""
        issues = []
        
        if not tool_id or not isinstance(tool_id, str):
            issues.append(ValidationIssue(
                field="tool_id",
                message="Tool ID is required and must be a string",
                severity=ValidationSeverity.CRITICAL,
                code="MISSING_TOOL_ID"
            ))
        
        if not tool_input or not isinstance(tool_input, dict):
            issues.append(ValidationIssue(
                field="tool_input",
                message="Tool input is required and must be a dictionary",
                severity=ValidationSeverity.CRITICAL,
                code="INVALID_INPUT_TYPE"
            ))
        
        return issues
    
    def _validate_tavily_search(
        self, 
        tool_input: Dict[str, Any], 
        context: Optional[Dict[str, Any]] = None
    ) -> List[ValidationIssue]:
        """Validate Tavily search tool parameters."""
        issues = []
        
        # Check required parameters
        if 'query' not in tool_input:
            issues.append(ValidationIssue(
                field="query",
                message="Query parameter is required for Tavily search",
                severity=ValidationSeverity.CRITICAL,
                code="MISSING_QUERY"
            ))
        else:
            query = tool_input['query']
            if not isinstance(query, str) or not query.strip():
                issues.append(ValidationIssue(
                    field="query",
                    message="Query must be a non-empty string",
                    severity=ValidationSeverity.ERROR,
                    code="INVALID_QUERY"
                ))
            elif len(query) > 500:
                issues.append(ValidationIssue(
                    field="query",
                    message="Query is too long (max 500 characters)",
                    severity=ValidationSeverity.WARNING,
                    suggested_fix="Consider shortening the query",
                    code="QUERY_TOO_LONG"
                ))
        
        # Check optional parameters
        if 'max_results' in tool_input:
            max_results = tool_input['max_results']
            if not isinstance(max_results, int) or max_results < 1 or max_results > 20:
                issues.append(ValidationIssue(
                    field="max_results",
                    message="max_results must be an integer between 1 and 20",
                    severity=ValidationSeverity.WARNING,
                    suggested_fix="Use a value between 1 and 20",
                    code="INVALID_MAX_RESULTS"
                ))
        
        if 'search_depth' in tool_input:
            search_depth = tool_input['search_depth']
            if search_depth not in ['basic', 'advanced']:
                issues.append(ValidationIssue(
                    field="search_depth",
                    message="search_depth must be 'basic' or 'advanced'",
                    severity=ValidationSeverity.WARNING,
                    suggested_fix="Use 'basic' or 'advanced'",
                    code="INVALID_SEARCH_DEPTH"
                ))
        
        return issues
    
    def _validate_calculator(
        self, 
        tool_input: Dict[str, Any], 
        context: Optional[Dict[str, Any]] = None
    ) -> List[ValidationIssue]:
        """Validate calculator tool parameters."""
        issues = []
        
        if 'expression' not in tool_input:
            issues.append(ValidationIssue(
                field="expression",
                message="Expression parameter is required for calculator",
                severity=ValidationSeverity.CRITICAL,
                code="MISSING_EXPRESSION"
            ))
        else:
            expression = tool_input['expression']
            if not isinstance(expression, str) or not expression.strip():
                issues.append(ValidationIssue(
                    field="expression",
                    message="Expression must be a non-empty string",
                    severity=ValidationSeverity.ERROR,
                    code="INVALID_EXPRESSION"
                ))
            else:
                # Check for potentially dangerous expressions
                dangerous_patterns = [
                    r'import\s+',
                    r'__.*__',
                    r'eval\s*\(',
                    r'exec\s*\(',
                    r'open\s*\(',
                    r'file\s*\('
                ]
                
                for pattern in dangerous_patterns:
                    if re.search(pattern, expression, re.IGNORECASE):
                        issues.append(ValidationIssue(
                            field="expression",
                            message=f"Expression contains potentially dangerous code: {pattern}",
                            severity=ValidationSeverity.ERROR,
                            suggested_fix="Use only mathematical expressions",
                            code="DANGEROUS_EXPRESSION"
                        ))
                        break
                
                # Check for basic mathematical validity
                if not re.match(r'^[0-9+\-*/().\s]+$', expression):
                    issues.append(ValidationIssue(
                        field="expression",
                        message="Expression contains invalid characters",
                        severity=ValidationSeverity.WARNING,
                        suggested_fix="Use only numbers and basic math operators",
                        code="INVALID_CHARACTERS"
                    ))
        
        return issues
    
    def _validate_web_search(
        self, 
        tool_input: Dict[str, Any], 
        context: Optional[Dict[str, Any]] = None
    ) -> List[ValidationIssue]:
        """Validate web search tool parameters."""
        issues = []
        
        if 'query' not in tool_input:
            issues.append(ValidationIssue(
                field="query",
                message="Query parameter is required for web search",
                severity=ValidationSeverity.CRITICAL,
                code="MISSING_QUERY"
            ))
        else:
            query = tool_input['query']
            if not isinstance(query, str) or not query.strip():
                issues.append(ValidationIssue(
                    field="query",
                    message="Query must be a non-empty string",
                    severity=ValidationSeverity.ERROR,
                    code="INVALID_QUERY"
                ))
        
        return issues
    
    def _validate_file_operations(
        self, 
        tool_input: Dict[str, Any], 
        context: Optional[Dict[str, Any]] = None
    ) -> List[ValidationIssue]:
        """Validate file operations tool parameters."""
        issues = []
        
        if 'operation' not in tool_input:
            issues.append(ValidationIssue(
                field="operation",
                message="Operation parameter is required for file operations",
                severity=ValidationSeverity.CRITICAL,
                code="MISSING_OPERATION"
            ))
        else:
            operation = tool_input['operation']
            valid_operations = ['read', 'write', 'list', 'delete', 'create']
            if operation not in valid_operations:
                issues.append(ValidationIssue(
                    field="operation",
                    message=f"Operation must be one of: {', '.join(valid_operations)}",
                    severity=ValidationSeverity.ERROR,
                    suggested_fix=f"Use one of: {', '.join(valid_operations)}",
                    code="INVALID_OPERATION"
                ))
        
        if 'path' in tool_input:
            path = tool_input['path']
            if not isinstance(path, str) or not path.strip():
                issues.append(ValidationIssue(
                    field="path",
                    message="Path must be a non-empty string",
                    severity=ValidationSeverity.ERROR,
                    code="INVALID_PATH"
                ))
            elif '..' in path or path.startswith('/'):
                issues.append(ValidationIssue(
                    field="path",
                    message="Path contains potentially dangerous elements",
                    severity=ValidationSeverity.ERROR,
                    suggested_fix="Use relative paths within allowed directories",
                    code="DANGEROUS_PATH"
                ))
        
        return issues
    
    def _validate_database_query(
        self, 
        tool_input: Dict[str, Any], 
        context: Optional[Dict[str, Any]] = None
    ) -> List[ValidationIssue]:
        """Validate database query tool parameters."""
        issues = []
        
        if 'query' not in tool_input:
            issues.append(ValidationIssue(
                field="query",
                message="Query parameter is required for database operations",
                severity=ValidationSeverity.CRITICAL,
                code="MISSING_QUERY"
            ))
        else:
            query = tool_input['query']
            if not isinstance(query, str) or not query.strip():
                issues.append(ValidationIssue(
                    field="query",
                    message="Query must be a non-empty string",
                    severity=ValidationSeverity.ERROR,
                    code="INVALID_QUERY"
                ))
            else:
                # Check for potentially dangerous SQL
                dangerous_patterns = [
                    r'drop\s+table',
                    r'drop\s+database',
                    r'delete\s+from.*where\s+1\s*=\s*1',
                    r'update.*set.*where\s+1\s*=\s*1',
                    r'insert\s+into.*values.*select',
                    r'union\s+select'
                ]
                
                query_lower = query.lower()
                for pattern in dangerous_patterns:
                    if re.search(pattern, query_lower):
                        issues.append(ValidationIssue(
                            field="query",
                            message=f"Query contains potentially dangerous SQL: {pattern}",
                            severity=ValidationSeverity.ERROR,
                            suggested_fix="Use parameterized queries and avoid dangerous operations",
                            code="DANGEROUS_SQL"
                        ))
                        break
        
        return issues
    
    def _validate_api_call(
        self, 
        tool_input: Dict[str, Any], 
        context: Optional[Dict[str, Any]] = None
    ) -> List[ValidationIssue]:
        """Validate API call tool parameters."""
        issues = []
        
        if 'url' not in tool_input:
            issues.append(ValidationIssue(
                field="url",
                message="URL parameter is required for API calls",
                severity=ValidationSeverity.CRITICAL,
                code="MISSING_URL"
            ))
        else:
            url = tool_input['url']
            if not isinstance(url, str) or not url.strip():
                issues.append(ValidationIssue(
                    field="url",
                    message="URL must be a non-empty string",
                    severity=ValidationSeverity.ERROR,
                    code="INVALID_URL"
                ))
            elif not url.startswith(('http://', 'https://')):
                issues.append(ValidationIssue(
                    field="url",
                    message="URL must start with http:// or https://",
                    severity=ValidationSeverity.ERROR,
                    suggested_fix="Use a valid HTTP/HTTPS URL",
                    code="INVALID_URL_PROTOCOL"
                ))
        
        if 'method' in tool_input:
            method = tool_input['method']
            valid_methods = ['GET', 'POST', 'PUT', 'DELETE', 'PATCH']
            if method.upper() not in valid_methods:
                issues.append(ValidationIssue(
                    field="method",
                    message=f"Method must be one of: {', '.join(valid_methods)}",
                    severity=ValidationSeverity.WARNING,
                    suggested_fix=f"Use one of: {', '.join(valid_methods)}",
                    code="INVALID_METHOD"
                ))
        
        return issues

def get_tool_validator() -> ToolValidator:
    """Factory function to create a ToolValidator instance."""
    return ToolValidator()
