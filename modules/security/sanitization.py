"""
Security Sanitization Module - OWASP Best Practices

This module provides comprehensive data sanitization for logging, API responses,
and error messages to prevent sensitive data exposure.

Based on OWASP Cheat Sheet Series:
- Logging Security
- Sensitive Data Exposure Prevention
- Input Validation

Usage:
    from modules.security.sanitization import sanitize_for_logging, sanitize_dict
    
    # Sanitize a log message
    safe_message = sanitize_for_logging("User password: secret123")
    
    # Sanitize a dictionary (for API responses, logs, etc.)
    safe_data = sanitize_dict(user_data, context="api_response")
"""

import re
import json
from typing import Any, Dict, List, Optional, Union, Set
from enum import Enum
from copy import deepcopy
import logging

logger = logging.getLogger(__name__)


class SanitizationContext(Enum):
    """Context for sanitization - different contexts have different rules"""
    LOGGING = "logging"           # For log messages
    API_RESPONSE = "api_response" # For API responses
    ERROR_MESSAGE = "error_message" # For error messages
    AUDIT_LOG = "audit_log"       # For audit logs (keep more data)
    DEBUG = "debug"               # For debug output (most restrictive)


class SensitiveDataType(Enum):
    """Types of sensitive data to detect and sanitize"""
    API_KEY = "api_key"
    PASSWORD = "password"
    TOKEN = "token"
    SECRET = "secret"
    CREDIT_CARD = "credit_card"
    SSN = "ssn"
    EMAIL = "email"
    PHONE = "phone"
    IP_ADDRESS = "ip_address"
    SESSION_ID = "session_id"
    PRIVATE_KEY = "private_key"
    CONNECTION_STRING = "connection_string"
    BEARER_TOKEN = "bearer_token"


# OWASP-recommended patterns for sensitive data detection
SENSITIVE_PATTERNS = {
    SensitiveDataType.API_KEY: [
        # Generic API key patterns
        (r'api[_-]?key["\s:=]+([a-zA-Z0-9_\-]{20,})', 'api_key=***REDACTED***'),
        (r'apikey["\s:=]+([a-zA-Z0-9_\-]{20,})', 'apikey=***REDACTED***'),
        (r'key["\s:=]+([a-zA-Z0-9_\-]{32,})', 'key=***REDACTED***'),
        # AWS keys
        (r'AKIA[0-9A-Z]{16}', 'AKIA***REDACTED***'),
        # Google API keys
        (r'AIza[0-9A-Za-z\-_]{35}', 'AIza***REDACTED***'),
        # GitHub tokens
        (r'ghp_[a-zA-Z0-9]{36}', 'ghp_***REDACTED***'),
        (r'gho_[a-zA-Z0-9]{36}', 'gho_***REDACTED***'),
        (r'ghu_[a-zA-Z0-9]{36}', 'ghu_***REDACTED***'),
        # Slack tokens
        (r'xox[baprs]-[0-9]{10,13}-[0-9]{10,13}-[a-zA-Z0-9]{24,}', 'xox***REDACTED***'),
    ],
    SensitiveDataType.PASSWORD: [
        (r'password["\s:=]+([^\s,}"\']+)', 'password=***REDACTED***'),
        (r'passwd["\s:=]+([^\s,}"\']+)', 'passwd=***REDACTED***'),
        (r'pwd["\s:=]+([^\s,}"\']+)', 'pwd=***REDACTED***'),
        (r'"password"\s*:\s*"([^"]+)"', '"password":"***REDACTED***"'),
    ],
    SensitiveDataType.TOKEN: [
        (r'token["\s:=]+([a-zA-Z0-9_\.\-]{20,})', 'token=***REDACTED***'),
        (r'access[_-]?token["\s:=]+([a-zA-Z0-9_\.\-]{20,})', 'access_token=***REDACTED***'),
        (r'refresh[_-]?token["\s:=]+([a-zA-Z0-9_\.\-]{20,})', 'refresh_token=***REDACTED***'),
        (r'"token"\s*:\s*"([^"]+)"', '"token":"***REDACTED***"'),
    ],
    SensitiveDataType.BEARER_TOKEN: [
        (r'Bearer\s+([a-zA-Z0-9_\.\-]+)', 'Bearer ***REDACTED***'),
        (r'Authorization:\s*Bearer\s+([a-zA-Z0-9_\.\-]+)', 'Authorization: Bearer ***REDACTED***'),
    ],
    SensitiveDataType.SECRET: [
        # Require a real delimiter (: or =) and a secret-length value — NOT a bare
        # space. The old `["\s:=]+` treated a following space as the delimiter and
        # the next word as the "value", so ordinary prose like
        # "REFRESH_SECRET must be set..." was rewritten to a phantom
        # "secret=***REDACTED***" — which produced 7,239 misleading "secret leak"
        # rows in prod from a single config error message.
        (r'secret["\']?\s*[:=]\s*["\']?([^\s,}"\']{8,})', 'secret=***REDACTED***'),
        (r'client[_-]?secret["\']?\s*[:=]\s*["\']?([^\s,}"\']{8,})', 'client_secret=***REDACTED***'),
    ],
    SensitiveDataType.CREDIT_CARD: [
        # Visa, Mastercard, Amex, Discover
        (r'\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13}|6(?:011|5[0-9]{2})[0-9]{12})\b', 
         '****-****-****-****'),
    ],
    SensitiveDataType.SSN: [
        # US Social Security Number
        (r'\b\d{3}-\d{2}-\d{4}\b', '***-**-****'),
        (r'\b\d{9}\b', '*********'),
    ],
    SensitiveDataType.EMAIL: [
        # Email addresses (but keep domain for debugging)
        (r'\b([a-zA-Z0-9._%+-]+)@([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})\b', 
         r'***EMAIL***@\2'),
    ],
    SensitiveDataType.PHONE: [
        # US phone numbers
        (r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b', '***-***-****'),
        (r'\(\d{3}\)\s*\d{3}[-.]?\d{4}', '(***) ***-****'),
    ],
    SensitiveDataType.IP_ADDRESS: [
        # IPv4 (keep first octet for debugging)
        (r'\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b', r'\1.***.***.***'),
    ],
    SensitiveDataType.SESSION_ID: [
        (r'session[_-]?id["\s:=]+([a-zA-Z0-9\-]{20,})', 'session_id=***REDACTED***'),
        (r'sid["\s:=]+([a-zA-Z0-9\-]{20,})', 'sid=***REDACTED***'),
    ],
    SensitiveDataType.PRIVATE_KEY: [
        (r'-----BEGIN (?:RSA |EC )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC )?PRIVATE KEY-----', 
         '-----BEGIN PRIVATE KEY----- ***REDACTED*** -----END PRIVATE KEY-----'),
    ],
    SensitiveDataType.CONNECTION_STRING: [
        # Database connection strings
        (r'(mongodb(?:\+srv)?|mysql|postgresql|postgres):\/\/([^:]+):([^@]+)@', 
         r'\1://***USERNAME***:***PASSWORD***@'),
        (r'Server=([^;]+);.*Password=([^;]+)', 
         r'Server=***SERVER***;***PASSWORD_REDACTED***'),
    ],
}


# Field names that should always be redacted (case-insensitive)
SENSITIVE_FIELD_NAMES = {
    'password', 'passwd', 'pwd', 'secret', 'api_key', 'apikey', 'token',
    'access_token', 'refresh_token', 'bearer_token', 'auth_token',
    'private_key', 'client_secret', 'consumer_secret', 'encryption_key',
    'session_id', 'session_token', 'csrf_token', 'xsrf_token',
    'credit_card', 'card_number', 'cvv', 'ssn', 'social_security',
    'authorization', 'auth', 'credentials', 'connection_string',
    'database_url', 'db_password', 'db_pass', 'hashed_password',
}


def sanitize_for_logging(
    message: str,
    context: SanitizationContext = SanitizationContext.LOGGING
) -> str:
    """
    Sanitize a string message for safe logging.
    
    Based on OWASP recommendations for preventing sensitive data exposure in logs.
    
    Args:
        message: The message to sanitize
        context: The context in which sanitization is happening
        
    Returns:
        Sanitized message with sensitive data redacted
        
    Example:
        >>> sanitize_for_logging("User password: secret123")
        'User password: ***REDACTED***'
    """
    if not isinstance(message, str):
        message = str(message)
    
    sanitized = message
    
    # Apply all sensitive patterns
    for data_type, patterns in SENSITIVE_PATTERNS.items():
        for pattern, replacement in patterns:
            try:
                sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE)
            except Exception as e:
                logger.warning(f"Error applying sanitization pattern for {data_type}: {e}")
    
    return sanitized


def sanitize_dict(
    data: Dict[str, Any],
    context: SanitizationContext = SanitizationContext.LOGGING,
    max_depth: int = 10,
    _current_depth: int = 0
) -> Dict[str, Any]:
    """
    Recursively sanitize a dictionary by redacting sensitive fields.
    
    Based on OWASP recommendations for preventing sensitive data exposure.
    
    Args:
        data: Dictionary to sanitize
        context: The context in which sanitization is happening
        max_depth: Maximum recursion depth
        _current_depth: Internal tracking of current depth
        
    Returns:
        Sanitized dictionary with sensitive fields redacted
        
    Example:
        >>> sanitize_dict({"user": "john", "password": "secret"})
        {'user': 'john', 'password': '***REDACTED***'}
    """
    if _current_depth >= max_depth:
        return {"_truncated": "Max depth reached"}
    
    if not isinstance(data, dict):
        return data
    
    # Deep copy to avoid modifying original
    sanitized = {}
    
    for key, value in data.items():
        # Check if key is sensitive (case-insensitive)
        key_lower = key.lower()
        is_sensitive = any(sensitive in key_lower for sensitive in SENSITIVE_FIELD_NAMES)
        
        if is_sensitive:
            # Redact sensitive fields
            sanitized[key] = "***REDACTED***"
        elif isinstance(value, dict):
            # Recursively sanitize nested dictionaries
            sanitized[key] = sanitize_dict(value, context, max_depth, _current_depth + 1)
        elif isinstance(value, list):
            # Sanitize lists
            sanitized[key] = [
                sanitize_dict(item, context, max_depth, _current_depth + 1) 
                if isinstance(item, dict) else sanitize_value(item, context)
                for item in value
            ]
        elif isinstance(value, str):
            # Sanitize string values
            sanitized[key] = sanitize_for_logging(value, context)
        else:
            # Ensure value is JSON-serializable
            try:
                import json
                json.dumps(value)  # Test if serializable
                sanitized[key] = value
            except (TypeError, ValueError):
                # Not JSON serializable, convert to string representation
                sanitized[key] = f"<{type(value).__name__}>"
    
    return sanitized


def sanitize_value(
    value: Any,
    context: SanitizationContext = SanitizationContext.LOGGING
) -> Any:
    """
    Sanitize a single value.
    
    Args:
        value: Value to sanitize
        context: The context in which sanitization is happening
        
    Returns:
        Sanitized value
    """
    if isinstance(value, str):
        return sanitize_for_logging(value, context)
    elif isinstance(value, dict):
        return sanitize_dict(value, context)
    elif isinstance(value, list):
        return [sanitize_value(item, context) for item in value]
    else:
        # Ensure value is JSON-serializable
        try:
            import json
            json.dumps(value)  # Test if serializable
            return value
        except (TypeError, ValueError):
            # Not JSON serializable, convert to string representation
            return f"<{type(value).__name__}>"


def sanitize_exception(
    exception: Exception,
    include_traceback: bool = False
) -> Dict[str, Any]:
    """
    Sanitize exception data for safe logging.
    
    Args:
        exception: The exception to sanitize
        include_traceback: Whether to include traceback (sanitized)
        
    Returns:
        Sanitized exception data
        
    Example:
        >>> try:
        ...     raise ValueError("Password: secret123")
        ... except Exception as e:
        ...     sanitize_exception(e)
        {'type': 'ValueError', 'message': 'Password: ***REDACTED***'}
    """
    import traceback
    
    result = {
        "type": type(exception).__name__,
        "message": sanitize_for_logging(str(exception)),
    }
    
    if include_traceback:
        tb = traceback.format_exc()
        result["traceback"] = sanitize_for_logging(tb)
    
    return result


def sanitize_url(url: str) -> str:
    """
    Sanitize a URL by removing query parameters and credentials.
    
    Args:
        url: URL to sanitize
        
    Returns:
        Sanitized URL
        
    Example:
        >>> sanitize_url("https://user:pass@example.com/api?token=secret")
        'https://***:***@example.com/api?***QUERY_PARAMS***'
    """
    from urllib.parse import urlparse, urlunparse
    
    try:
        parsed = urlparse(url)
        
        # Redact credentials
        netloc = parsed.netloc
        if '@' in netloc:
            # Has credentials
            netloc = '***:***@' + netloc.split('@')[1]
        
        # Redact query parameters
        query = '***QUERY_PARAMS***' if parsed.query else ''
        
        # Reconstruct URL
        sanitized = urlunparse((
            parsed.scheme,
            netloc,
            parsed.path,
            parsed.params,
            query,
            ''  # Remove fragment
        ))
        
        return sanitized
    except Exception as e:
        logger.warning(f"Error sanitizing URL: {e}")
        return "***INVALID_URL***"


def validate_no_sensitive_data(
    data: Union[str, Dict],
    raise_on_found: bool = False
) -> bool:
    """
    Validate that data doesn't contain sensitive information.
    
    Useful for pre-validation before logging or storing data.
    
    Args:
        data: Data to validate
        raise_on_found: Whether to raise an exception if sensitive data is found
        
    Returns:
        True if no sensitive data found, False otherwise
        
    Raises:
        ValueError: If sensitive data is found and raise_on_found=True
        
    Example:
        >>> validate_no_sensitive_data("Hello world")
        True
        >>> validate_no_sensitive_data("Password: secret123")
        False
    """
    if isinstance(data, dict):
        data = json.dumps(data)
    elif not isinstance(data, str):
        data = str(data)
    
    # Check for sensitive patterns
    for data_type, patterns in SENSITIVE_PATTERNS.items():
        for pattern, _ in patterns:
            if re.search(pattern, data, re.IGNORECASE):
                if raise_on_found:
                    raise ValueError(
                        f"Sensitive data detected ({data_type.value}). "
                        "Cannot log or store this data."
                    )
                return False
    
    return True


def get_safe_error_message(
    exception: Exception,
    default_message: str = "An error occurred"
) -> str:
    """
    Get a safe error message for user-facing display.
    
    Strips technical details and sensitive information.
    
    Args:
        exception: The exception
        default_message: Default message if exception message is too technical
        
    Returns:
        Safe error message for users
        
    Example:
        >>> get_safe_error_message(ValueError("Database password incorrect"))
        'An error occurred'
    """
    message = str(exception)
    
    # If message contains sensitive data, use default
    if not validate_no_sensitive_data(message):
        return default_message
    
    # If message is too technical, use default
    technical_keywords = [
        'traceback', 'exception', 'stack', 'file', 'line',
        'module', 'function', 'class', 'object at 0x'
    ]
    if any(keyword in message.lower() for keyword in technical_keywords):
        return default_message
    
    # Sanitize and return
    return sanitize_for_logging(message, SanitizationContext.ERROR_MESSAGE)


# Convenience functions for common use cases

def sanitize_log_context(context: Dict[str, Any]) -> Dict[str, Any]:
    """Sanitize logging context (extra fields)"""
    return sanitize_dict(context, SanitizationContext.LOGGING)


def sanitize_api_response(response: Dict[str, Any]) -> Dict[str, Any]:
    """Sanitize API response data"""
    return sanitize_dict(response, SanitizationContext.API_RESPONSE)


def sanitize_audit_log(log_data: Dict[str, Any]) -> Dict[str, Any]:
    """Sanitize audit log data (keeps more information than regular logs)"""
    return sanitize_dict(log_data, SanitizationContext.AUDIT_LOG)


# Export all public functions
__all__ = [
    'SanitizationContext',
    'SensitiveDataType',
    'sanitize_for_logging',
    'sanitize_dict',
    'sanitize_value',
    'sanitize_exception',
    'sanitize_url',
    'validate_no_sensitive_data',
    'get_safe_error_message',
    'sanitize_log_context',
    'sanitize_api_response',
    'sanitize_audit_log',
]

