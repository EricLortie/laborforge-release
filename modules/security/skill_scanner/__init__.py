"""
Skill Scanner Module - Cisco AI Defense Integration

Provides static and behavioral analysis of:
- MCP tool schemas and installation commands
- Skill prompts and parameters at execution time

Detects malicious or vulnerable patterns including prompt injection,
sensitive data exposure, and other security threats.

Components:
- ScannerService: Core wrapper around Cisco SDK
- schemas: Pydantic models for API responses
- Integration hooks for MCP discovery, tool execution, and skill execution

Based on: https://github.com/cisco-ai-defense/skill-scanner
"""

from .scanner_service import (
    ScannerService,
    get_scanner_service,
    is_scanning_enabled,
    ScanResult,
    ScanSeverity,
    ScanTarget,
)
from .schemas import (
    SkillScanResultSchema,
    SkillScanRequestSchema,
    SkillScanSummarySchema,
    BulkScanRequestSchema,
    BulkScanResultSchema,
)

__all__ = [
    # Service
    "ScannerService",
    "get_scanner_service",
    "is_scanning_enabled",
    "ScanResult",
    "ScanSeverity",
    "ScanTarget",
    # Schemas
    "SkillScanResultSchema",
    "SkillScanRequestSchema",
    "SkillScanSummarySchema",
    "BulkScanRequestSchema",
    "BulkScanResultSchema",
]
