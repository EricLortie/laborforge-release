"""
Unit Tests for Artifact Validation and Security

Tests the ArtifactValidator system that ensures structured output artifacts
are secure, within size limits, and properly validated before storage.

Test Coverage:
- Size limit enforcement (4MB total, 2MB per artifact)
- URL validation and sanitization
- XSS detection and prevention
- Table limit enforcement (10k rows, 100 columns)
- Schema validation
- Rate limiting for exports
"""

import pytest
import json
from typing import List, Dict, Any

from modules.conversations.artifact_validator import (
    ArtifactValidator,
    ExportRateLimiter,
    MAX_ARTIFACTS_TOTAL_SIZE,
    MAX_SINGLE_ARTIFACT_SIZE,
    MAX_TABLE_ROWS,
    MAX_TABLE_COLUMNS,
    MAX_STRING_LENGTH,
    ALLOWED_URL_SCHEMES
)


# ============================================================================
# SIZE VALIDATION TESTS
# ============================================================================

def test_validate_artifacts_within_size_limit():
    """Test that artifacts within size limits pass validation"""
    validator = ArtifactValidator()
    
    artifacts = [
        {
            "artifact_id": "test-1",
            "display_type": "table",
            "data": {
                "headers": ["Name", "Age"],
                "rows": [["Alice", 30], ["Bob", 25]]
            }
        }
    ]
    
    is_valid, errors = validator.validate_artifacts(artifacts)
    
    assert is_valid is True
    assert len(errors) == 0


def test_validate_artifacts_exceeds_total_size_limit():
    """Test that artifacts exceeding 4MB total fail validation"""
    validator = ArtifactValidator()
    
    # Create artifacts that exceed 4MB total
    large_data = "A" * (2 * 1024 * 1024)  # 2MB of data
    artifacts = [
        {
            "artifact_id": f"large-{i}",
            "display_type": "code",
            "data": {"code": large_data}
        }
        for i in range(3)  # 3 x 2MB = 6MB total
    ]
    
    is_valid, errors = validator.validate_artifacts(artifacts)
    
    assert is_valid is False
    assert any("exceeds maximum" in err or "4MB" in err for err in errors)


def test_validate_artifacts_single_artifact_too_large():
    """Test that a single artifact exceeding 2MB fails validation"""
    validator = ArtifactValidator()
    
    # Create a single artifact larger than 2MB
    large_data = "B" * (3 * 1024 * 1024)  # 3MB
    artifacts = [
        {
            "artifact_id": "huge",
            "display_type": "code",
            "data": {"code": large_data}
        }
    ]
    
    is_valid, errors = validator.validate_artifacts(artifacts)
    
    assert is_valid is False
    assert any("exceeds" in err for err in errors)


def test_validate_artifacts_empty_list():
    """Test that empty artifact list passes validation"""
    validator = ArtifactValidator()
    
    is_valid, errors = validator.validate_artifacts([])
    
    assert is_valid is True
    assert len(errors) == 0


# ============================================================================
# URL VALIDATION TESTS
# ============================================================================

def test_validate_url_https():
    """Test that https URLs pass validation"""
    validator = ArtifactValidator()
    
    is_valid, error = validator._validate_url("https://example.com/page")
    
    assert is_valid is True
    assert error is None


def test_validate_url_http():
    """Test that http URLs pass validation"""
    validator = ArtifactValidator()
    
    is_valid, error = validator._validate_url("http://example.com/page")
    
    assert is_valid is True
    assert error is None


def test_validate_url_javascript_blocked():
    """Test that javascript: URLs are blocked"""
    validator = ArtifactValidator()
    
    is_valid, error = validator._validate_url("javascript:alert('XSS')")
    
    assert is_valid is False
    assert "dangerous" in error.lower()


def test_validate_url_data_html_blocked():
    """Test that data:text/html URLs are blocked"""
    validator = ArtifactValidator()
    
    is_valid, error = validator._validate_url("data:text/html,<script>alert('XSS')</script>")
    
    assert is_valid is False
    assert "dangerous" in error.lower()


def test_validate_url_file_blocked():
    """Test that file: URLs are blocked"""
    validator = ArtifactValidator()
    
    is_valid, error = validator._validate_url("file:///etc/passwd")
    
    assert is_valid is False


def test_validate_url_mailto_allowed():
    """Test that mailto: URLs are allowed"""
    validator = ArtifactValidator()
    
    is_valid, error = validator._validate_url("mailto:user@example.com")
    
    assert is_valid is True
    assert error is None


def test_validate_url_invalid_format():
    """Test that malformed URLs are rejected"""
    validator = ArtifactValidator()
    
    is_valid, error = validator._validate_url("not a url at all")
    
    assert is_valid is False


# ============================================================================
# XSS DETECTION TESTS
# ============================================================================

def test_detect_xss_clean_text():
    """Test that clean text passes XSS detection"""
    validator = ArtifactValidator()
    
    has_xss, issues = validator._detect_xss("Hello, world! This is safe text.")
    
    assert has_xss is False
    assert len(issues) == 0


def test_detect_xss_script_tag():
    """Test that <script> tags are detected"""
    validator = ArtifactValidator()
    
    has_xss, issues = validator._detect_xss("<script>alert('XSS')</script>")
    
    assert has_xss is True
    assert any("<script>" in issue for issue in issues)


def test_detect_xss_event_handler():
    """Test that event handlers (onclick, onload, etc.) are detected"""
    validator = ArtifactValidator()
    
    has_xss, issues = validator._detect_xss("<img onclick='alert(1)' />")
    
    assert has_xss is True
    assert any("event handler" in issue.lower() for issue in issues)


def test_detect_xss_nested_script():
    """Test that nested/obfuscated scripts are detected"""
    validator = ArtifactValidator()
    
    has_xss, issues = validator._detect_xss("<div><SCRIPT>alert('xss')</SCRIPT></div>")
    
    assert has_xss is True


def test_detect_xss_safe_html():
    """Test that safe HTML (like markdown-rendered content) passes"""
    validator = ArtifactValidator()
    
    safe_html = "<p>This is a <strong>paragraph</strong> with <a href='https://example.com'>a link</a>.</p>"
    has_xss, issues = validator._detect_xss(safe_html)
    
    # Should pass (no script tags or event handlers)
    assert has_xss is False
    assert len(issues) == 0


# ============================================================================
# TABLE VALIDATION TESTS
# ============================================================================

def test_validate_table_within_limits():
    """Test that tables within limits pass validation"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "table-1",
        "display_type": "table",
        "data": {
            "headers": ["Col1", "Col2", "Col3"],
            "rows": [[1, 2, 3], [4, 5, 6], [7, 8, 9]]
        }
    }
    
    is_valid, errors = validator.validate_artifacts([artifact])
    
    assert is_valid is True
    assert len(errors) == 0


def test_validate_table_too_many_rows():
    """Test that tables with >10k rows fail validation"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "huge-table",
        "display_type": "table",
        "data": {
            "headers": ["Col1"],
            "rows": [[i] for i in range(15000)]  # 15k rows
        }
    }
    
    is_valid, errors = validator.validate_artifacts([artifact])
    
    assert is_valid is False
    assert any("10000 rows" in err or "too many rows" in err.lower() for err in errors)


def test_validate_table_too_many_columns():
    """Test that tables with >100 columns fail validation"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "wide-table",
        "display_type": "table",
        "data": {
            "headers": [f"Col{i}" for i in range(150)],  # 150 columns
            "rows": [[i for i in range(150)]]
        }
    }
    
    is_valid, errors = validator.validate_artifacts([artifact])
    
    assert is_valid is False
    assert any("100 columns" in err or "too many columns" in err.lower() for err in errors)


def test_validate_table_malformed_data():
    """Test that malformed table data fails validation gracefully"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "bad-table",
        "display_type": "table",
        "data": {
            "headers": ["Col1"],
            "rows": "not a list"  # Invalid format
        }
    }
    
    is_valid, errors = validator.validate_artifacts([artifact])
    
    # Should handle gracefully and report error
    assert is_valid is False or len(errors) > 0


# ============================================================================
# SANITIZATION TESTS
# ============================================================================

def test_sanitize_artifact_removes_dangerous_urls():
    """Test that sanitization removes dangerous URLs"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "card-1",
        "display_type": "card_list",
        "data": {
            "cards": [
                {
                    "title": "Card 1",
                    "url": "javascript:alert('XSS')"
                }
            ]
        }
    }
    
    sanitized = validator.sanitize_artifact(artifact)
    
    # Should remove or sanitize the dangerous URL
    assert "javascript:" not in json.dumps(sanitized)


def test_sanitize_artifact_truncates_long_strings():
    """Test that extremely long strings are truncated"""
    validator = ArtifactValidator()
    
    long_string = "A" * (MAX_STRING_LENGTH + 1000)
    artifact = {
        "artifact_id": "code-1",
        "display_type": "code",
        "data": {
            "code": long_string
        }
    }
    
    sanitized = validator.sanitize_artifact(artifact)
    
    # Should truncate to MAX_STRING_LENGTH
    assert len(sanitized["data"]["code"]) <= MAX_STRING_LENGTH


def test_sanitize_artifact_preserves_valid_data():
    """Test that valid artifact data is preserved during sanitization"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "table-1",
        "display_type": "table",
        "data": {
            "title": "User Data",
            "headers": ["Name", "Email"],
            "rows": [
                ["Alice", "alice@example.com"],
                ["Bob", "bob@example.com"]
            ]
        }
    }
    
    sanitized = validator.sanitize_artifact(artifact)
    
    # Should preserve all valid data
    assert sanitized["artifact_id"] == "table-1"
    assert sanitized["display_type"] == "table"
    assert len(sanitized["data"]["rows"]) == 2
    assert sanitized["data"]["headers"] == ["Name", "Email"]


# ============================================================================
# COMPREHENSIVE ARTIFACT VALIDATION TESTS
# ============================================================================

def test_validate_artifacts_with_urls_in_table():
    """Test that table artifacts with URLs are validated"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "urls-table",
        "display_type": "table",
        "data": {
            "headers": ["Name", "Website"],
            "rows": [
                ["Alice", "https://alice.com"],
                ["Bob", "javascript:void(0)"],  # Dangerous URL
                ["Charlie", "https://charlie.com"]
            ]
        }
    }
    
    is_valid, errors = validator.validate_artifacts([artifact])
    
    # Should detect the dangerous URL
    assert is_valid is False
    assert any("javascript:" in err.lower() or "url" in err.lower() for err in errors)


def test_validate_artifacts_with_xss_in_code():
    """Test that code artifacts with XSS patterns are detected"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "code-1",
        "display_type": "code",
        "data": {
            "language": "javascript",
            "code": "<script>alert('XSS')</script>"
        }
    }
    
    is_valid, errors = validator.validate_artifacts([artifact])
    
    # Code artifacts should be allowed to contain script tags (it's code!)
    # But we should detect if it's being passed as HTML
    # This test verifies the validator doesn't false-positive on code
    # (Code artifacts are meant to display code, not execute it)
    assert is_valid is True or "script" not in errors[0].lower()


def test_validate_multiple_artifacts_mixed():
    """Test validation of multiple artifacts with mixed validity"""
    validator = ArtifactValidator()
    
    artifacts = [
        {
            "artifact_id": "valid-1",
            "display_type": "table",
            "data": {"headers": ["A"], "rows": [[1]]}
        },
        {
            "artifact_id": "invalid-1",
            "display_type": "card_list",
            "data": {
                "cards": [{
                    "title": "Card",
                    "url": "javascript:alert(1)"
                }]
            }
        },
        {
            "artifact_id": "valid-2",
            "display_type": "code",
            "data": {"code": "print('hello')"}
        }
    ]
    
    is_valid, errors = validator.validate_artifacts(artifacts)
    
    # Should fail due to invalid artifact
    assert is_valid is False
    assert len(errors) > 0


# ============================================================================
# RATE LIMITING TESTS
# ============================================================================

def test_rate_limiter_allows_within_limit():
    """Test that rate limiter allows requests within limit"""
    limiter = ExportRateLimiter(max_requests=5, window_seconds=60)
    
    user_id = 123
    
    # First 5 requests should succeed
    for _ in range(5):
        allowed, wait_time = limiter.check_rate_limit(user_id)
        assert allowed is True
        assert wait_time == 0


def test_rate_limiter_blocks_over_limit():
    """Test that rate limiter blocks requests over limit"""
    limiter = ExportRateLimiter(max_requests=3, window_seconds=60)
    
    user_id = 123
    
    # First 3 requests succeed
    for _ in range(3):
        allowed, wait_time = limiter.check_rate_limit(user_id)
        assert allowed is True
    
    # 4th request should be blocked
    allowed, wait_time = limiter.check_rate_limit(user_id)
    assert allowed is False
    assert wait_time > 0


def test_rate_limiter_resets_after_window():
    """Test that rate limiter resets after time window"""
    limiter = ExportRateLimiter(max_requests=2, window_seconds=1)
    
    user_id = 123
    
    # Use up the limit
    for _ in range(2):
        allowed, wait_time = limiter.check_rate_limit(user_id)
        assert allowed is True
    
    # Should be blocked now
    allowed, wait_time = limiter.check_rate_limit(user_id)
    assert allowed is False
    
    # Wait for window to expire
    import time
    time.sleep(1.1)
    
    # Should be allowed again
    allowed, wait_time = limiter.check_rate_limit(user_id)
    assert allowed is True


def test_rate_limiter_different_users_independent():
    """Test that different users have independent rate limits"""
    limiter = ExportRateLimiter(max_requests=2, window_seconds=60)
    
    user1 = 123
    user2 = 456
    
    # User 1 uses up limit
    for _ in range(2):
        allowed, wait_time = limiter.check_rate_limit(user1)
        assert allowed is True
    
    # User 1 should be blocked
    allowed, wait_time = limiter.check_rate_limit(user1)
    assert allowed is False
    
    # User 2 should still be allowed
    allowed, wait_time = limiter.check_rate_limit(user2)
    assert allowed is True


# ============================================================================
# EDGE CASES
# ============================================================================

def test_validate_artifacts_none_input():
    """Test that None input is handled gracefully"""
    validator = ArtifactValidator()
    
    is_valid, errors = validator.validate_artifacts(None)
    
    # Should handle None gracefully
    assert is_valid is True or len(errors) == 0


def test_validate_artifacts_malformed_json():
    """Test that malformed artifact structure is caught"""
    validator = ArtifactValidator()
    
    artifacts = [
        {
            # Missing required fields
            "data": {"some": "data"}
        }
    ]
    
    is_valid, errors = validator.validate_artifacts(artifacts)
    
    # Should catch missing fields
    assert is_valid is False or len(errors) > 0


def test_sanitize_artifact_nested_urls():
    """Test that deeply nested URLs are found and validated"""
    validator = ArtifactValidator()
    
    artifact = {
        "artifact_id": "nested",
        "display_type": "card_list",
        "data": {
            "cards": [
                {
                    "title": "Card 1",
                    "metadata": {
                        "links": [
                            {"url": "https://safe.com"},
                            {"url": "javascript:alert(1)"}
                        ]
                    }
                }
            ]
        }
    }
    
    is_valid, errors = validator.validate_artifacts([artifact])
    
    # Should find the nested dangerous URL
    assert is_valid is False
    assert any("javascript:" in err.lower() for err in errors)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


