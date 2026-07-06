"""
Security Module

Provides comprehensive security utilities for the LaborForge platform:
- Data sanitization (preventing sensitive data exposure)
- Input validation (preventing injection attacks)
- Path validation (preventing path traversal)
- Rate limiting utilities
- Audit logging
- **Public Chat Security** (tiered protection system)

Based on OWASP Security Best Practices.

Public Chat Security Tier Architecture:
- Tier 0: Deterministic pattern matching (<1ms latency)
- Tier 1: LLM-based classification (Haiku-class model)
- Tier 2: Security context injection into agent prompts
- Tier 3: Output validation before response delivery
- Tier 4: Guard agent escalation for complex cases
"""

from .sanitization import (
    SanitizationContext,
    SensitiveDataType,
    sanitize_for_logging,
    sanitize_dict,
    sanitize_value,
    sanitize_exception,
    sanitize_url,
    validate_no_sensitive_data,
    get_safe_error_message,
    sanitize_log_context,
    sanitize_api_response,
    sanitize_audit_log,
)

from .validation import (
    validate_ecosystem_id,
    validate_path_safe,
    validate_enum_value,
    validate_date_param,
    validate_integer_range,
    validate_string_length,
    sanitize_filename,
    ValidationError,
)

# Public Chat Security - Models and enums
from .models import (
    SecurityAction,
    SecurityCheckResult,
    SecurityIssue,
    SecurityIssueType,
    ThreatSeverity,
    UserRiskLevel,
    UserRiskProfile,
    ClassificationResult,
    OutputValidationResult,
    SecurityIncident,
    get_default_severity,
    DEFAULT_ISSUE_SEVERITIES,
)

# Public Chat Security - Tier 0: Deterministic checker
from .deterministic_checker import (
    DeterministicSecurityChecker,
    get_deterministic_checker,
    quick_check,
)

# Public Chat Security - Tier 1: Safety classifier
from .safety_classifier import (
    SafetyClassifier,
    get_safety_classifier,
    classify_message,
)

# Public Chat Security - Tier 2: Context injector
from .context_injector import (
    SecurityContextInjector,
    build_security_context,
    get_user_risk_profile,
)

# Public Chat Security - Tier 3: Output validator
from .output_validator import (
    OutputSecurityValidator,
    get_output_validator,
    validate_output,
)

# Public Chat Security - Configuration
from .config import (
    SecurityConfig,
    get_security_config,
    update_security_config,
    get_cached_security_config,
    clear_config_cache,
    DEFAULT_SECURITY_CONFIG,
    SENSITIVITY_PRESETS,
)

# File Upload Validation (SEC-016)
from .file_validator import (
    FileValidationError,
    validate_upload,
    validate_image_upload,
    validate_document_upload,
    detect_mime_type_by_magic,
    validate_file_extension,
    validate_file_size,
    BLOCKED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
)

# Security Audit Service (SEC-018)
from .audit_service import (
    SecurityAudit,
    SecurityEventType,
    SecurityEventCategory,
    SecurityEventSeverity,
    SecurityEventDefinition,
    SecurityEventRegistry,
    AuditContext,
    get_current_audit_context,
    set_audit_context,
    clear_audit_context,
    audit_action,
    audit_context_async,
    audit_context_sync,
    SecurityAuditMiddleware,
)

# OAuth Security (SEC-020)
from .oauth_security import (
    # Rate limiting
    OAuthRateLimiter,
    get_rate_limiter,
    rate_limit,
    RATE_LIMITS,
    # Redirect validation
    validate_redirect_url,
    sanitize_redirect_url,
    ALLOWED_REDIRECT_HOSTS,
    # PKCE
    validate_pkce_method,
    verify_pkce_challenge,
    # Utilities
    get_oauth_security_headers,
    log_oauth_security_event,
)

# OAuth Scope Policy (SEC-021)
from .oauth_scope_policy import (
    OAuthScopePolicy,
    ScopeFilterResult,
    ProviderScopePolicy,
    get_oauth_scope_policy,
    filter_oauth_scopes,
    DEFAULT_DENIED_SCOPES,
    DEFAULT_SAFE_SCOPES,
)

__all__ = [
    # Sanitization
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
    # Validation
    'validate_ecosystem_id',
    'validate_path_safe',
    'validate_enum_value',
    'validate_date_param',
    'validate_integer_range',
    'validate_string_length',
    'sanitize_filename',
    'ValidationError',
    # Public Chat Security - Models
    "SecurityAction",
    "SecurityCheckResult",
    "SecurityIssue",
    "SecurityIssueType",
    "ThreatSeverity",
    "UserRiskLevel",
    "UserRiskProfile",
    "ClassificationResult",
    "OutputValidationResult",
    "SecurityIncident",
    "get_default_severity",
    "DEFAULT_ISSUE_SEVERITIES",
    # Public Chat Security - Tier 0
    "DeterministicSecurityChecker",
    "get_deterministic_checker",
    "quick_check",
    # Public Chat Security - Tier 1
    "SafetyClassifier",
    "get_safety_classifier",
    "classify_message",
    # Public Chat Security - Tier 2
    "SecurityContextInjector",
    "build_security_context",
    "get_user_risk_profile",
    # Public Chat Security - Tier 3
    "OutputSecurityValidator",
    "get_output_validator",
    "validate_output",
    # Public Chat Security - Configuration
    "SecurityConfig",
    "get_security_config",
    "update_security_config",
    "get_cached_security_config",
    "clear_config_cache",
    "DEFAULT_SECURITY_CONFIG",
    "SENSITIVITY_PRESETS",
    # File Upload Validation (SEC-016)
    "FileValidationError",
    "validate_upload",
    "validate_image_upload",
    "validate_document_upload",
    "detect_mime_type_by_magic",
    "validate_file_extension",
    "validate_file_size",
    "BLOCKED_EXTENSIONS",
    "ALLOWED_MIME_TYPES",
    # Security Audit Service (SEC-018)
    "SecurityAudit",
    "SecurityEventType",
    "SecurityEventCategory",
    "SecurityEventSeverity",
    "SecurityEventDefinition",
    "SecurityEventRegistry",
    "AuditContext",
    "get_current_audit_context",
    "set_audit_context",
    "clear_audit_context",
    "audit_action",
    "audit_context_async",
    "audit_context_sync",
    "SecurityAuditMiddleware",
    # OAuth Security (SEC-020)
    "OAuthRateLimiter",
    "get_rate_limiter",
    "rate_limit",
    "RATE_LIMITS",
    "validate_redirect_url",
    "sanitize_redirect_url",
    "ALLOWED_REDIRECT_HOSTS",
    "validate_pkce_method",
    "verify_pkce_challenge",
    "get_oauth_security_headers",
    "log_oauth_security_event",
    # OAuth Scope Policy (SEC-021)
    "OAuthScopePolicy",
    "ScopeFilterResult",
    "ProviderScopePolicy",
    "get_oauth_scope_policy",
    "filter_oauth_scopes",
    "DEFAULT_DENIED_SCOPES",
    "DEFAULT_SAFE_SCOPES",
]

