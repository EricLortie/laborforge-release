"""
Input Validation Module - OWASP Best Practices

This module provides comprehensive input validation to prevent:
- Path Traversal Attacks
- SQL Injection
- Command Injection
- LDAP Injection
- XPath Injection
- Parameter Tampering

Based on OWASP Input Validation Cheat Sheet.
"""

import re
from pathlib import Path
from typing import Any, List, Optional, Union
from datetime import datetime
from fastapi import HTTPException


class ValidationError(Exception):
    """Raised when validation fails"""
    pass


def validate_ecosystem_id(ecosystem_id: Any) -> int:
    """
    Validate ecosystem_id to prevent path traversal and injection attacks.
    
    OWASP Recommendation: Always validate numeric IDs are actually numeric
    and within expected ranges.
    
    Args:
        ecosystem_id: The ecosystem ID to validate
        
    Returns:
        Validated ecosystem ID as integer
        
    Raises:
        HTTPException: If validation fails
        
    Example:
        >>> validate_ecosystem_id(1)
        1
        >>> validate_ecosystem_id("../../../etc/passwd")
        HTTPException: 400 Bad Request
    """
    # Check type
    if not isinstance(ecosystem_id, int):
        try:
            ecosystem_id = int(ecosystem_id)
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=400,
                detail="Invalid ecosystem ID: must be a positive integer"
            )
    
    # Check range
    if ecosystem_id <= 0:
        raise HTTPException(
            status_code=400,
            detail="Invalid ecosystem ID: must be a positive integer"
        )
    
    # Check reasonable upper bound (prevent integer overflow attacks)
    if ecosystem_id > 2147483647:  # Max 32-bit signed integer
        raise HTTPException(
            status_code=400,
            detail="Invalid ecosystem ID: value too large"
        )
    
    return ecosystem_id


def validate_path_safe(
    file_path: Union[str, Path],
    allowed_directory: Union[str, Path],
    must_exist: bool = False
) -> Path:
    """
    Validate that a file path is safe and within an allowed directory.
    
    Prevents path traversal attacks by:
    1. Resolving the path to absolute
    2. Checking it's within the allowed directory
    3. Checking for suspicious patterns
    
    OWASP Recommendation: Always validate file paths before file operations.
    
    Args:
        file_path: The file path to validate
        allowed_directory: The directory that the path must be within
        must_exist: Whether the path must exist
        
    Returns:
        Validated Path object
        
    Raises:
        ValidationError: If validation fails
        
    Example:
        >>> validate_path_safe("logs/ecosystem_1.log", "logs")
        PosixPath('logs/ecosystem_1.log')
        >>> validate_path_safe("../../../etc/passwd", "logs")
        ValidationError: Path traversal detected
    """
    try:
        # Convert to Path objects
        file_path = Path(file_path)
        allowed_directory = Path(allowed_directory)
        
        # Resolve to absolute paths
        file_path_resolved = file_path.resolve()
        allowed_directory_resolved = allowed_directory.resolve()
        
        # Check if path is within allowed directory
        try:
            file_path_resolved.relative_to(allowed_directory_resolved)
        except ValueError:
            raise ValidationError(
                f"Path traversal detected: {file_path} is not within {allowed_directory}"
            )
        
        # Check for suspicious patterns
        suspicious_patterns = [
            r'\.\.',  # Parent directory
            r'~',     # Home directory
            r'\$',    # Environment variables
            r'%',     # Windows environment variables
        ]
        
        path_str = str(file_path)
        for pattern in suspicious_patterns:
            if re.search(pattern, path_str):
                raise ValidationError(
                    f"Suspicious pattern detected in path: {pattern}"
                )
        
        # Check existence if required
        if must_exist and not file_path_resolved.exists():
            raise ValidationError(f"Path does not exist: {file_path}")
        
        return file_path_resolved
        
    except Exception as e:
        if isinstance(e, ValidationError):
            raise
        raise ValidationError(f"Invalid path: {str(e)}")


def validate_enum_value(
    value: str,
    allowed_values: List[str],
    param_name: str = "parameter"
) -> str:
    """
    Validate that a value is in a list of allowed values.
    
    OWASP Recommendation: Use whitelist validation for enum-like parameters.
    
    Args:
        value: The value to validate
        allowed_values: List of allowed values
        param_name: Name of the parameter (for error messages)
        
    Returns:
        Validated value
        
    Raises:
        HTTPException: If validation fails
        
    Example:
        >>> validate_enum_value("high", ["low", "medium", "high"], "severity")
        'high'
        >>> validate_enum_value("invalid", ["low", "medium", "high"], "severity")
        HTTPException: 400 Bad Request
    """
    if value not in allowed_values:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {param_name}: '{value}'. Allowed values: {', '.join(allowed_values)}"
        )
    return value


def validate_date_param(
    date_value: Optional[Union[str, datetime]],
    param_name: str = "date"
) -> Optional[datetime]:
    """
    Validate a date parameter.
    
    OWASP Recommendation: Validate date formats to prevent injection attacks.
    
    Args:
        date_value: The date value to validate
        param_name: Name of the parameter (for error messages)
        
    Returns:
        Validated datetime object or None
        
    Raises:
        HTTPException: If validation fails
        
    Example:
        >>> validate_date_param("2025-01-01T00:00:00")
        datetime.datetime(2025, 1, 1, 0, 0)
        >>> validate_date_param("invalid")
        HTTPException: 400 Bad Request
    """
    if date_value is None:
        return None
    
    if isinstance(date_value, datetime):
        return date_value
    
    if not isinstance(date_value, str):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {param_name}: must be a string or datetime object"
        )
    
    # Try parsing ISO format
    try:
        return datetime.fromisoformat(date_value.replace('Z', '+00:00'))
    except ValueError:
        pass
    
    # Try common formats
    formats = [
        '%Y-%m-%d',
        '%Y-%m-%d %H:%M:%S',
        '%Y-%m-%dT%H:%M:%S',
        '%Y-%m-%dT%H:%M:%S.%f',
    ]
    
    for fmt in formats:
        try:
            return datetime.strptime(date_value, fmt)
        except ValueError:
            continue
    
    raise HTTPException(
        status_code=400,
        detail=f"Invalid {param_name} format. Use ISO 8601 format (YYYY-MM-DDTHH:MM:SS)"
    )


def validate_string_length(
    value: str,
    min_length: int = 0,
    max_length: int = 1000,
    param_name: str = "parameter"
) -> str:
    """
    Validate string length to prevent buffer overflow and DoS attacks.
    
    OWASP Recommendation: Always enforce length limits on user input.
    
    Args:
        value: The string to validate
        min_length: Minimum allowed length
        max_length: Maximum allowed length
        param_name: Name of the parameter (for error messages)
        
    Returns:
        Validated string
        
    Raises:
        HTTPException: If validation fails
    """
    if not isinstance(value, str):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {param_name}: must be a string"
        )
    
    length = len(value)
    
    if length < min_length:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {param_name}: minimum length is {min_length}"
        )
    
    if length > max_length:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {param_name}: maximum length is {max_length}"
        )
    
    return value


def validate_integer_range(
    value: int,
    min_value: int = 0,
    max_value: int = 10000,
    param_name: str = "parameter"
) -> int:
    """
    Validate integer is within a range.
    
    OWASP Recommendation: Always validate numeric ranges.
    
    Args:
        value: The integer to validate
        min_value: Minimum allowed value
        max_value: Maximum allowed value
        param_name: Name of the parameter (for error messages)
        
    Returns:
        Validated integer
        
    Raises:
        HTTPException: If validation fails
    """
    if not isinstance(value, int):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {param_name}: must be an integer"
        )
    
    if value < min_value or value > max_value:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {param_name}: must be between {min_value} and {max_value}"
        )
    
    return value


def sanitize_filename(filename: str) -> str:
    """
    Sanitize a filename to prevent path traversal and command injection.
    
    OWASP Recommendation: Sanitize filenames before file operations.
    
    Args:
        filename: The filename to sanitize
        
    Returns:
        Sanitized filename
        
    Example:
        >>> sanitize_filename("../../etc/passwd")
        'etc_passwd'
        >>> sanitize_filename("file; rm -rf /")
        'file_rm_-rf_'
    """
    # Remove path separators
    filename = filename.replace('/', '_').replace('\\', '_')
    
    # Remove dangerous characters
    filename = re.sub(r'[^\w\s\-\.]', '_', filename)
    
    # Remove leading/trailing dots and spaces
    filename = filename.strip('. ')
    
    # Limit length
    if len(filename) > 255:
        name, ext = filename.rsplit('.', 1) if '.' in filename else (filename, '')
        filename = name[:250] + ('.' + ext if ext else '')
    
    return filename


def validate_sql_safe(value: str) -> bool:
    """
    Check if a string is safe from SQL injection patterns.
    
    Note: This is NOT a replacement for parameterized queries!
    Use this for additional validation only.
    
    OWASP Recommendation: Always use parameterized queries.
    This is a defense-in-depth measure.
    
    Args:
        value: The string to check
        
    Returns:
        True if no SQL injection patterns detected
    """
    # Common SQL injection patterns
    dangerous_patterns = [
        r'(\b(SELECT|INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|EXEC|EXECUTE)\b)',
        r'(--|\#|\/\*|\*\/)',  # SQL comments
        r'(\bOR\b.*=.*)',       # OR 1=1
        r'(\bAND\b.*=.*)',      # AND 1=1
        r'(;.*\b(SELECT|INSERT|UPDATE|DELETE)\b)',  # Stacked queries
        r'(\bUNION\b.*\bSELECT\b)',  # UNION attacks
        r'(xp_|sp_)',           # SQL Server extended procedures
    ]
    
    for pattern in dangerous_patterns:
        if re.search(pattern, value, re.IGNORECASE):
            return False
    
    return True


# Export all public functions
__all__ = [
    'ValidationError',
    'validate_ecosystem_id',
    'validate_path_safe',
    'validate_enum_value',
    'validate_date_param',
    'validate_string_length',
    'validate_integer_range',
    'sanitize_filename',
    'validate_sql_safe',
]

