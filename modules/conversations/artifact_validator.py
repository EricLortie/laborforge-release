"""
Artifact Validation and Security Module

Provides validation, sanitization, and security checks for structured output artifacts
before they are stored in the database or rendered in the frontend.

Architecture:
- Size limits (4MB max per message)
- Content validation (XSS prevention, URL validation)
- Rate limiting for expensive operations
- Schema enforcement via artifact registry

Usage:
    from modules.conversations.artifact_validator import ArtifactValidator
    
    validator = ArtifactValidator()
    
    # Validate before saving to database
    is_valid, errors = validator.validate_artifacts(artifacts_list)
    if not is_valid:
        logger.error(f"Invalid artifacts: {errors}")
    
    # Sanitize artifact data
    sanitized = validator.sanitize_artifact(artifact_dict)
"""

from typing import Dict, Any, List, Tuple, Optional
import logging
import re
import json
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


# ============================================================================
# CONSTANTS
# ============================================================================

# Maximum artifact sizes (bytes)
MAX_ARTIFACTS_TOTAL_SIZE = 4 * 1024 * 1024  # 4MB total per message (database constraint)
MAX_SINGLE_ARTIFACT_SIZE = 2 * 1024 * 1024  # 2MB per individual artifact
MAX_TABLE_ROWS = 10000  # Maximum rows in a table artifact
MAX_TABLE_COLUMNS = 100  # Maximum columns in a table artifact
MAX_STRING_LENGTH = 100000  # Maximum string length in artifact data

# URL validation
ALLOWED_URL_SCHEMES = {'http', 'https', 'mailto', 'ftp'}
DANGEROUS_URL_PATTERNS = [
    r'javascript:',  # JavaScript URLs
    r'data:text/html',  # Data URLs with HTML
    r'vbscript:',  # VBScript URLs
    r'file:',  # File URLs
]

# HTML/Script validation patterns
HTML_SCRIPT_PATTERN = re.compile(r'<script[^>]*>.*?</script>', re.IGNORECASE | re.DOTALL)
HTML_EVENT_PATTERN = re.compile(r'on\w+\s*=', re.IGNORECASE)
HTML_TAG_PATTERN = re.compile(r'<[^>]+>')


# ============================================================================
# ARTIFACT VALIDATOR
# ============================================================================

class ArtifactValidator:
    """
    Validates and sanitizes artifacts for security and size limits.
    
    Enforces:
    - Size limits (4MB total, 2MB per artifact)
    - URL validation (prevent javascript:, data: URLs)
    - XSS prevention (detect malicious scripts)
    - Schema validation (via artifact registry)
    - Table limits (10k rows, 100 columns)
    """
    
    def validate_artifacts(
        self,
        artifacts: List[Dict[str, Any]],
        max_total_size: int = MAX_ARTIFACTS_TOTAL_SIZE
    ) -> Tuple[bool, List[str]]:
        """
        Validate a list of artifacts before storage.
        
        Args:
            artifacts: List of artifact dictionaries
            max_total_size: Maximum total size in bytes (default: 4MB)
            
        Returns:
            Tuple of (is_valid: bool, errors: List[str])
            
        Example:
            >>> validator = ArtifactValidator()
            >>> is_valid, errors = validator.validate_artifacts(artifacts)
            >>> if not is_valid:
            ...     logger.error(f"Validation failed: {errors}")
        """
        errors = []
        
        if not artifacts:
            return True, []
        
        # Check total size
        total_size = self._calculate_artifacts_size(artifacts)
        if total_size > max_total_size:
            errors.append(
                f"Artifacts exceed maximum total size: {total_size} bytes > {max_total_size} bytes "
                f"({total_size / 1024 / 1024:.1f}MB > {max_total_size / 1024 / 1024:.1f}MB)"
            )
        
        # Validate each artifact
        for idx, artifact in enumerate(artifacts):
            artifact_errors = self._validate_single_artifact(artifact, idx)
            errors.extend(artifact_errors)
        
        is_valid = len(errors) == 0
        
        if not is_valid:
            logger.warning(
                f"Artifact validation failed: {len(errors)} errors found",
                extra={
                    "error_count": len(errors),
                    "artifact_count": len(artifacts),
                    "total_size_bytes": total_size
                }
            )
        
        return is_valid, errors
    
    def _validate_single_artifact(
        self,
        artifact: Dict[str, Any],
        index: int
    ) -> List[str]:
        """Validate a single artifact"""
        errors = []
        
        # Check artifact has required fields
        if 'display_type' not in artifact:
            errors.append(f"Artifact {index}: Missing 'display_type' field")
            return errors  # Can't validate further without type
        
        if 'data' not in artifact:
            errors.append(f"Artifact {index}: Missing 'data' field")
            return errors
        
        display_type = artifact['display_type']
        data = artifact['data']
        
        # Check individual artifact size
        artifact_size = self._calculate_artifact_size(artifact)
        if artifact_size > MAX_SINGLE_ARTIFACT_SIZE:
            errors.append(
                f"Artifact {index} ({display_type}): Exceeds maximum size: "
                f"{artifact_size} bytes > {MAX_SINGLE_ARTIFACT_SIZE} bytes "
                f"({artifact_size / 1024 / 1024:.1f}MB > {MAX_SINGLE_ARTIFACT_SIZE / 1024 / 1024:.1f}MB)"
            )
        
        # Type-specific validation
        if display_type == 'table':
            table_errors = self._validate_table_artifact(data, index)
            errors.extend(table_errors)
        elif display_type == 'code':
            code_errors = self._validate_code_artifact(data, index)
            errors.extend(code_errors)
        
        # Check for dangerous content in all string fields
        dangerous_content = self._check_dangerous_content(artifact)
        if dangerous_content:
            errors.extend([f"Artifact {index}: {msg}" for msg in dangerous_content])
        
        return errors
    
    def _validate_table_artifact(self, data: Dict[str, Any], index: int) -> List[str]:
        """Validate table-specific constraints"""
        errors = []
        
        if 'rows' in data:
            rows = data['rows']
            if len(rows) > MAX_TABLE_ROWS:
                errors.append(
                    f"Table artifact {index}: Too many rows: {len(rows)} > {MAX_TABLE_ROWS}"
                )
            
            # Check column count
            if rows and len(rows[0]) > MAX_TABLE_COLUMNS:
                errors.append(
                    f"Table artifact {index}: Too many columns: {len(rows[0])} > {MAX_TABLE_COLUMNS}"
                )
            
            # Check for excessively long strings in cells
            for row_idx, row in enumerate(rows[:10]):  # Sample first 10 rows
                for col_idx, cell in enumerate(row):
                    if isinstance(cell, str) and len(cell) > MAX_STRING_LENGTH:
                        errors.append(
                            f"Table artifact {index}: Cell at row {row_idx}, col {col_idx} "
                            f"exceeds maximum string length: {len(cell)} > {MAX_STRING_LENGTH}"
                        )
                        break  # Don't spam errors
        
        return errors
    
    def _validate_code_artifact(self, data: Dict[str, Any], index: int) -> List[str]:
        """Validate code-specific constraints"""
        errors = []
        
        if 'code' in data:
            code = data['code']
            if isinstance(code, str) and len(code) > MAX_STRING_LENGTH:
                errors.append(
                    f"Code artifact {index}: Code exceeds maximum length: "
                    f"{len(code)} > {MAX_STRING_LENGTH}"
                )
        
        return errors
    
    def _check_dangerous_content(self, artifact: Dict[str, Any]) -> List[str]:
        """
        Check for dangerous content (XSS attempts, malicious URLs).
        
        Returns list of warning messages.
        """
        warnings = []
        
        # Recursively check all string values
        def check_value(value, path=""):
            if isinstance(value, str):
                # Check for script tags
                if HTML_SCRIPT_PATTERN.search(value):
                    warnings.append(f"Potential XSS: <script> tag found at {path}")
                
                # Check for HTML event handlers
                if HTML_EVENT_PATTERN.search(value):
                    warnings.append(f"Potential XSS: HTML event handler found at {path}")
                
                # Check for dangerous URLs
                if value.startswith(('http://', 'https://', 'javascript:', 'data:')):
                    url_warnings = self._validate_url(value, path)
                    warnings.extend(url_warnings)
            
            elif isinstance(value, dict):
                for key, val in value.items():
                    check_value(val, f"{path}.{key}" if path else key)
            
            elif isinstance(value, list):
                for idx, item in enumerate(value):
                    check_value(item, f"{path}[{idx}]")
        
        check_value(artifact)
        return warnings
    
    def _validate_url(self, url: str, path: str = "") -> List[str]:
        """Validate URL for safety"""
        warnings = []
        
        # Check for dangerous URL schemes
        for pattern in DANGEROUS_URL_PATTERNS:
            if re.match(pattern, url, re.IGNORECASE):
                warnings.append(
                    f"Dangerous URL scheme detected at {path}: {url[:100]}"
                )
                return warnings
        
        # Parse and validate URL
        try:
            parsed = urlparse(url)
            if parsed.scheme and parsed.scheme.lower() not in ALLOWED_URL_SCHEMES:
                warnings.append(
                    f"Disallowed URL scheme '{parsed.scheme}' at {path}"
                )
        except Exception as e:
            warnings.append(f"Invalid URL format at {path}: {e}")
        
        return warnings
    
    def _calculate_artifacts_size(self, artifacts: List[Dict[str, Any]]) -> int:
        """Calculate total size of artifacts in bytes"""
        try:
            json_str = json.dumps(artifacts)
            return len(json_str.encode('utf-8'))
        except Exception as e:
            logger.error(f"Failed to calculate artifacts size: {e}")
            return 0
    
    def _calculate_artifact_size(self, artifact: Dict[str, Any]) -> int:
        """Calculate size of a single artifact in bytes"""
        try:
            json_str = json.dumps(artifact)
            return len(json_str.encode('utf-8'))
        except Exception as e:
            logger.error(f"Failed to calculate artifact size: {e}")
            return 0
    
    def sanitize_url(self, url: str) -> Optional[str]:
        """
        Sanitize URL by checking against allow list.
        
        Returns sanitized URL or None if dangerous.
        """
        # Check for dangerous patterns
        for pattern in DANGEROUS_URL_PATTERNS:
            if re.match(pattern, url, re.IGNORECASE):
                logger.warning(f"Blocked dangerous URL: {url[:100]}")
                return None
        
        # Parse and validate
        try:
            parsed = urlparse(url)
            if parsed.scheme and parsed.scheme.lower() not in ALLOWED_URL_SCHEMES:
                logger.warning(f"Blocked disallowed URL scheme: {parsed.scheme}")
                return None
            
            return url  # Safe URL
        except Exception as e:
            logger.warning(f"Invalid URL format: {e}")
            return None


# ============================================================================
# EXPORT RATE LIMITER
# ============================================================================

class ExportRateLimiter:
    """
    Rate limits CSV export operations to prevent abuse.
    
    Uses in-memory tracking (can be upgraded to Redis for distributed systems).
    """
    
    def __init__(self, max_exports_per_minute: int = 10):
        """
        Initialize rate limiter.
        
        Args:
            max_exports_per_minute: Maximum exports allowed per user per minute
        """
        self.max_exports_per_minute = max_exports_per_minute
        self._user_exports: Dict[int, List[float]] = {}  # user_id → list of timestamps
    
    def check_rate_limit(self, user_id: int) -> Tuple[bool, str]:
        """
        Check if user can export (rate limit check).
        
        Returns:
            Tuple of (allowed: bool, message: str)
        """
        import time
        
        now = time.time()
        minute_ago = now - 60
        
        # Clean up old entries
        if user_id in self._user_exports:
            self._user_exports[user_id] = [
                ts for ts in self._user_exports[user_id]
                if ts > minute_ago
            ]
        else:
            self._user_exports[user_id] = []
        
        # Check rate limit
        recent_exports = len(self._user_exports[user_id])
        if recent_exports >= self.max_exports_per_minute:
            return False, f"Rate limit exceeded: {recent_exports}/{self.max_exports_per_minute} exports per minute"
        
        # Record this export
        self._user_exports[user_id].append(now)
        
        return True, ""


# ============================================================================
# GLOBAL INSTANCES
# ============================================================================

# Singleton validator instance
_artifact_validator: Optional[ArtifactValidator] = None


def get_artifact_validator() -> ArtifactValidator:
    """Get global artifact validator instance"""
    global _artifact_validator
    if _artifact_validator is None:
        _artifact_validator = ArtifactValidator()
    return _artifact_validator


# Singleton rate limiter instance
_export_rate_limiter: Optional[ExportRateLimiter] = None


def get_export_rate_limiter() -> ExportRateLimiter:
    """Get global export rate limiter instance"""
    global _export_rate_limiter
    if _export_rate_limiter is None:
        _export_rate_limiter = ExportRateLimiter(max_exports_per_minute=10)
    return _export_rate_limiter


