"""
Pydantic Schemas for Skill Scanner API

Provides request/response models for the scan management API endpoints.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ScanFindingSchema(BaseModel):
    """A single finding from a scan."""
    rule_id: str
    severity: str
    title: str
    description: str
    location: Optional[str] = None
    evidence: Optional[str] = None
    recommendation: Optional[str] = None
    cwe_id: Optional[str] = None
    owasp_category: Optional[str] = None


class SkillScanResultSchema(BaseModel):
    """Response schema for a scan result."""
    id: Optional[int] = None
    ecosystem_id: int
    mcp_server_id: Optional[int] = None
    conversation_id: Optional[int] = None
    target_type: str
    target_id: str
    is_safe: bool
    highest_severity: Optional[str] = None
    finding_count: int = 0
    critical_count: int = 0
    high_count: int = 0
    findings: List[ScanFindingSchema] = Field(default_factory=list)
    scan_duration_ms: float = 0.0
    scanner_version: Optional[str] = None
    scanned_at: datetime
    scan_metadata: Dict[str, Any] = Field(default_factory=dict)

    class Config:
        from_attributes = True


class SkillScanRequestSchema(BaseModel):
    """Request schema for scanning a single tool."""
    tool_name: str = Field(..., description="Name of the tool to scan")
    input_schema: Dict[str, Any] = Field(..., description="JSON schema for tool inputs")
    tool_description: Optional[str] = Field(None, description="Description of the tool")
    mcp_server_id: Optional[int] = Field(None, description="MCP server ID for attribution")


class InstallCommandScanRequestSchema(BaseModel):
    """Request schema for scanning an install command."""
    command: str = Field(..., description="Install command (npx/uvx/pip)")
    server_name: Optional[str] = Field(None, description="Name of the server")
    mcp_server_id: Optional[int] = Field(None, description="MCP server ID for attribution")


class RuntimeArgsScanRequestSchema(BaseModel):
    """Request schema for scanning runtime arguments."""
    tool_name: str = Field(..., description="Name of the tool being called")
    arguments: Dict[str, Any] = Field(..., description="Arguments being passed")
    input_schema: Optional[Dict[str, Any]] = Field(None, description="Optional input schema")
    conversation_id: Optional[int] = Field(None, description="Conversation ID for attribution")


class ServerConfigScanRequestSchema(BaseModel):
    """Request schema for scanning a full server config."""
    server_name: str = Field(..., description="Name of the MCP server")
    config: Dict[str, Any] = Field(..., description="Server configuration")
    tools: Optional[List[Dict[str, Any]]] = Field(None, description="Tool definitions")
    mcp_server_id: Optional[int] = Field(None, description="MCP server ID")


class BulkScanRequestSchema(BaseModel):
    """Request schema for bulk scanning."""
    mcp_server_ids: Optional[List[int]] = Field(None, description="Specific servers to scan")
    rescan_all: bool = Field(False, description="Rescan all registered servers")
    include_tools: bool = Field(True, description="Scan tools in addition to install commands")


class BulkScanResultSchema(BaseModel):
    """Response schema for bulk scan operation."""
    servers_scanned: int
    tools_scanned: int
    total_findings: int
    critical_findings: int
    high_findings: int
    unsafe_servers: List[str]
    unsafe_tools: List[str]
    scan_duration_ms: float
    errors: List[str] = Field(default_factory=list)


class SkillScanSummarySchema(BaseModel):
    """Summary of scan results for an ecosystem."""
    total_scans: int
    safe_count: int
    unsafe_count: int
    total_findings: int
    critical_findings: int
    high_findings: int
    by_target_type: Dict[str, Dict[str, int]]
    scanner_available: bool
    scanner_version: Optional[str] = None


class ScannerStatusSchema(BaseModel):
    """Status of the scanner service."""
    available: bool
    version: Optional[str] = None
    last_scan_at: Optional[datetime] = None
    total_scans: int = 0
    pending_scans: int = 0
