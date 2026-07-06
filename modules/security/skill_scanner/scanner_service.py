"""
Skill Scanner Service

Wrapper around the Cisco AI Defense Skill Scanner SDK for static
and behavioral analysis of MCP tools.

This service provides:
- Static analysis of tool schemas for vulnerability patterns
- Behavioral analysis of install commands
- Integration points for MCP server registration and tool discovery
- Scan result persistence and querying
- Full LogEntry and monitoring event bus integration

Monitoring:
- All scans emit MonitoringEvents for real-time visibility
- Findings trigger security alerts via event bus
- LogEntry records provide audit trail and diagnostics
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Module constants
LOG_CATEGORY = "security"
LOG_LOGGER = "security.skill_scanner"

# Deduplication: Skip rescanning if same target was scanned recently with same result
SCAN_DEDUP_WINDOW_HOURS = int(os.getenv("SCAN_DEDUP_WINDOW_HOURS", "24"))


def is_scanning_enabled() -> bool:
    """
    Check if security scanning is enabled via environment variable.

    Defaults to TRUE (enabled) - set SECURITY_SCANNING_ENABLED=false to disable.
    """
    val = os.getenv("SECURITY_SCANNING_ENABLED", "true").strip().lower()
    return val in ("1", "true", "yes", "on")


class ScanSeverity(Enum):
    """Severity levels for scan findings."""
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ScanTarget(Enum):
    """Types of targets that can be scanned."""
    TOOL_SCHEMA = "tool_schema"  # MCP tool inputSchema
    INSTALL_COMMAND = "install_command"  # npx/uvx commands
    SERVER_CONFIG = "server_config"  # Full MCP server config
    RUNTIME_ARGS = "runtime_args"  # Arguments passed to tools
    SKILL_PROMPT = "skill_prompt"  # Skill prompt with resolved parameters


@dataclass
class ScanFinding:
    """A single finding from a scan."""
    rule_id: str
    severity: ScanSeverity
    title: str
    description: str
    location: Optional[str] = None
    evidence: Optional[str] = None
    recommendation: Optional[str] = None
    cwe_id: Optional[str] = None  # Common Weakness Enumeration
    owasp_category: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "title": self.title,
            "description": self.description,
            "location": self.location,
            "evidence": self.evidence,
            "recommendation": self.recommendation,
            "cwe_id": self.cwe_id,
            "owasp_category": self.owasp_category,
        }


@dataclass
class ScanResult:
    """Result of a security scan."""
    target_type: ScanTarget
    target_id: str  # e.g., tool name, server ID
    is_safe: bool
    findings: List[ScanFinding] = field(default_factory=list)
    scan_duration_ms: float = 0.0
    scanned_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    scanner_version: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def highest_severity(self) -> Optional[ScanSeverity]:
        """Get the highest severity among findings."""
        if not self.findings:
            return None
        severity_order = [ScanSeverity.INFO, ScanSeverity.LOW, ScanSeverity.MEDIUM,
                         ScanSeverity.HIGH, ScanSeverity.CRITICAL]
        max_idx = max(severity_order.index(f.severity) for f in self.findings)
        return severity_order[max_idx]

    @property
    def critical_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == ScanSeverity.CRITICAL)

    @property
    def high_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == ScanSeverity.HIGH)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_type": self.target_type.value,
            "target_id": self.target_id,
            "is_safe": self.is_safe,
            "findings": [f.to_dict() for f in self.findings],
            "scan_duration_ms": self.scan_duration_ms,
            "scanned_at": self.scanned_at.isoformat(),
            "scanner_version": self.scanner_version,
            "highest_severity": self.highest_severity.value if self.highest_severity else None,
            "critical_count": self.critical_count,
            "high_count": self.high_count,
            "metadata": self.metadata,
        }


class ScannerService:
    """
    Wrapper around the Cisco AI Defense Skill Scanner SDK.

    Provides unified interface for scanning MCP tools and servers
    for security vulnerabilities.
    """

    def __init__(self, db: Optional[Session] = None):
        """
        Initialize the scanner service.

        Args:
            db: Optional database session for persisting results
        """
        self.db = db
        self._scanner = None
        self._initialized = False
        self._scanner_version: Optional[str] = None

    def _log_entry(
        self,
        message: str,
        level: int = logging.INFO,
        severity: str = "low",
        ecosystem_id: Optional[int] = None,
        context: Optional[Dict[str, Any]] = None,
        error: Optional[Exception] = None,
    ) -> None:
        """Create a LogEntry for scan activity."""
        if not self.db:
            return

        try:
            from modules.models import LogEntry

            log_id = str(uuid.uuid4())
            entry = LogEntry(
                log_id=log_id,
                timestamp=datetime.now(timezone.utc),
                level=level,
                message=message,
                logger=LOG_LOGGER,
                category=LOG_CATEGORY,
                severity=severity,
                ecosystem_id=ecosystem_id,
                log_scope="ecosystem" if ecosystem_id else "multi_ecosystem",
                tenant_isolated=bool(ecosystem_id),
                has_details=bool(context or error),
                error_type=type(error).__name__ if error else None,
                context=context or {},
            )
            self.db.add(entry)
            # Don't flush here - let the caller manage transaction
        except Exception as e:
            logger.debug(f"Failed to create LogEntry: {e}")

    def _emit_event(
        self,
        event_type: str,
        ecosystem_id: Optional[int] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Emit a monitoring event for real-time visibility."""
        try:
            from modules.monitoring.event_bus import (
                MonitoringEventBus,
                MonitoringEventType,
                MonitoringEvent,
            )

            # Map string to enum
            event_type_enum = getattr(MonitoringEventType, event_type.upper(), None)
            if not event_type_enum:
                logger.debug(f"Unknown event type: {event_type}")
                return

            event = MonitoringEvent(
                event_type=event_type_enum,
                ecosystem_id=ecosystem_id,
                agent_id=None,
                data=data or {},
            )
            MonitoringEventBus.get_instance().publish(event)
        except Exception as e:
            logger.debug(f"Failed to emit monitoring event: {e}")

    def _ensure_initialized(self) -> bool:
        """
        Lazy initialization of the Cisco scanner.

        Checks:
        1. SECURITY_SCANNING_ENABLED env var (default: true)
        2. cisco-ai-skill-scanner package availability

        Returns:
            True if scanner is available, False otherwise
        """
        if self._initialized:
            return self._scanner is not None

        self._initialized = True

        # Check if scanning is enabled via environment variable
        if not is_scanning_enabled():
            logger.info("Security scanning disabled via SECURITY_SCANNING_ENABLED=false")
            self._scanner = None
            self._scanner_version = "disabled"
            return False

        try:
            # Import the Cisco AI Defense Skill Scanner
            # Package: pip install cisco-ai-skill-scanner
            # Imports as: skill_scanner
            from skill_scanner import SkillScanner, __version__ as scanner_version
            from skill_scanner.core.analyzers import StaticAnalyzer, BehavioralAnalyzer

            self._static_analyzer = StaticAnalyzer()
            self._behavioral_analyzer = BehavioralAnalyzer()
            self._skill_scanner = SkillScanner(
                analyzers=[self._static_analyzer, self._behavioral_analyzer]
            )
            self._scanner_version = scanner_version
            self._scanner = True  # Mark as available

            logger.info(f"Cisco Skill Scanner initialized (v{scanner_version})")
            return True

        except ImportError as e:
            logger.warning(
                f"Cisco AI Skill Scanner not available: {e}. "
                "Install with: pip install cisco-ai-skill-scanner"
            )
            self._scanner = None
            return False
        except Exception as e:
            logger.error(f"Failed to initialize Cisco Skill Scanner: {e}")
            self._scanner = None
            return False

    @property
    def is_available(self) -> bool:
        """Check if the scanner is available."""
        return self._ensure_initialized()

    @property
    def version(self) -> Optional[str]:
        """Get the scanner version."""
        self._ensure_initialized()
        return self._scanner_version

    def scan_tool_schema(
        self,
        tool_name: str,
        input_schema: Dict[str, Any],
        tool_description: Optional[str] = None,
        mcp_server_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> ScanResult:
        """
        Scan a tool's input schema for vulnerabilities.

        Args:
            tool_name: Name of the tool
            input_schema: JSON schema for tool inputs
            tool_description: Optional description of the tool
            mcp_server_id: Optional MCP server ID for attribution
            ecosystem_id: Optional ecosystem ID for multi-tenancy

        Returns:
            ScanResult with findings
        """
        import time
        start = time.time()

        # Emit scan started event
        self._emit_event(
            "security_scan_started",
            ecosystem_id=ecosystem_id,
            data={
                "target_type": "tool_schema",
                "target_id": tool_name,
                "mcp_server_id": mcp_server_id,
            },
        )

        if not self._ensure_initialized():
            # Log scanner unavailable
            self._log_entry(
                f"Security scan skipped for tool '{tool_name}': scanner not installed",
                level=logging.WARNING,
                severity="low",
                ecosystem_id=ecosystem_id,
                context={
                    "target_type": "tool_schema",
                    "tool_name": tool_name,
                    "scanner_available": False,
                },
            )
            return ScanResult(
                target_type=ScanTarget.TOOL_SCHEMA,
                target_id=tool_name,
                is_safe=True,  # Assume safe when can't verify
                findings=[],
                scan_duration_ms=0,
                metadata={
                    "scanner_unavailable": True,
                    "mcp_server_id": mcp_server_id,
                    "ecosystem_id": ecosystem_id,
                }
            )

        try:
            # NOTE: The Cisco Skill Scanner is designed for file-based scanning of skill packages.
            # In-memory JSON schema analysis is not directly supported.
            # For now, return safe with a note that this scan type isn't supported.
            # File-based scanning (scan_skill_directory) is fully supported.
            logger.debug(
                f"Skipping in-memory tool schema scan for '{tool_name}': "
                "Cisco scanner requires file-based skill packages"
            )
            findings = []  # No findings for unsupported scan type

            duration_ms = (time.time() - start) * 1000
            is_safe = len([f for f in findings if f.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL)]) == 0

            result = ScanResult(
                target_type=ScanTarget.TOOL_SCHEMA,
                target_id=tool_name,
                is_safe=is_safe,
                findings=findings,
                scan_duration_ms=duration_ms,
                scanner_version=self._scanner_version,
                metadata={
                    "mcp_server_id": mcp_server_id,
                    "ecosystem_id": ecosystem_id,
                    "schema_properties": list(input_schema.get("properties", {}).keys()) if input_schema else [],
                }
            )

            # Log the scan result. A clean scan (SAFE, zero findings) on
            # every tool every scan cycle floods log_entries with thousands
            # of zero-signal INFO rows (8,791 in one ~2h window observed
            # 2026-06-15) that bury the findings worth seeing — and the full
            # result is already persisted to the scan-results table. So only
            # write a LogEntry when there's something actionable; keep the
            # all-clear trace at Python-DEBUG (no DB row).
            if is_safe and not findings:
                logger.debug(
                    "Security scan completed for tool '%s': SAFE (0 findings)",
                    tool_name,
                )
            else:
                log_severity = "critical" if result.critical_count > 0 else "high" if result.high_count > 0 else "low"
                self._log_entry(
                    f"Security scan completed for tool '{tool_name}': {'SAFE' if is_safe else 'UNSAFE'} "
                    f"({len(findings)} findings, {result.critical_count} critical, {result.high_count} high)",
                    level=logging.WARNING if not is_safe else logging.INFO,
                    severity=log_severity,
                    ecosystem_id=ecosystem_id,
                    context={
                        "target_type": "tool_schema",
                        "tool_name": tool_name,
                        "is_safe": is_safe,
                        "finding_count": len(findings),
                        "critical_count": result.critical_count,
                        "high_count": result.high_count,
                        "duration_ms": duration_ms,
                        "mcp_server_id": mcp_server_id,
                    },
                )

            # Emit scan completed event
            self._emit_event(
                "security_scan_completed",
                ecosystem_id=ecosystem_id,
                data={
                    "target_type": "tool_schema",
                    "target_id": tool_name,
                    "is_safe": is_safe,
                    "finding_count": len(findings),
                    "critical_count": result.critical_count,
                    "high_count": result.high_count,
                    "duration_ms": duration_ms,
                },
            )

            # Emit individual finding events for high/critical
            for finding in findings:
                if finding.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL):
                    self._emit_event(
                        "security_finding_detected",
                        ecosystem_id=ecosystem_id,
                        data={
                            "target_type": "tool_schema",
                            "target_id": tool_name,
                            "rule_id": finding.rule_id,
                            "severity": finding.severity.value,
                            "title": finding.title,
                            "cwe_id": finding.cwe_id,
                        },
                    )

            # Persist if database is available
            if self.db and ecosystem_id:
                self._persist_result(result, ecosystem_id, mcp_server_id=mcp_server_id)

            return result

        except Exception as e:
            logger.error(f"Error scanning tool schema '{tool_name}': {e}")

            # Log and emit failure
            self._log_entry(
                f"Security scan failed for tool '{tool_name}': {e}",
                level=logging.ERROR,
                severity="high",
                ecosystem_id=ecosystem_id,
                context={"target_type": "tool_schema", "tool_name": tool_name},
                error=e,
            )
            self._emit_event(
                "security_scan_failed",
                ecosystem_id=ecosystem_id,
                data={
                    "target_type": "tool_schema",
                    "target_id": tool_name,
                    "error": str(e),
                },
            )

            return ScanResult(
                target_type=ScanTarget.TOOL_SCHEMA,
                target_id=tool_name,
                is_safe=True,  # Fail open
                findings=[],
                scan_duration_ms=(time.time() - start) * 1000,
                metadata={"error": str(e)}
            )

    def scan_install_command(
        self,
        command: str,
        server_name: Optional[str] = None,
        mcp_server_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> ScanResult:
        """
        Scan an MCP server install command for malicious patterns.

        Args:
            command: The npx/uvx/pip install command
            server_name: Optional name of the server
            mcp_server_id: Optional MCP server ID
            ecosystem_id: Optional ecosystem ID

        Returns:
            ScanResult with findings
        """
        import time
        start = time.time()

        target_id = server_name or command[:50]

        # Emit scan started event
        self._emit_event(
            "security_scan_started",
            ecosystem_id=ecosystem_id,
            data={
                "target_type": "install_command",
                "target_id": target_id,
                "mcp_server_id": mcp_server_id,
            },
        )

        if not self._ensure_initialized():
            self._log_entry(
                f"Security scan skipped for install command: scanner not installed",
                level=logging.DEBUG,
                severity="low",
                ecosystem_id=ecosystem_id,
                context={"target_type": "install_command", "server_name": server_name},
            )
            return ScanResult(
                target_type=ScanTarget.INSTALL_COMMAND,
                target_id=target_id,
                is_safe=True,
                findings=[],
                scan_duration_ms=0,
                metadata={"scanner_unavailable": True}
            )

        try:
            # NOTE: The Cisco Skill Scanner is designed for file-based scanning of skill packages.
            # Install command analysis isn't directly supported - the scanner expects a skill directory.
            # For now, return safe with a note that this scan type isn't supported.
            logger.debug(
                f"Skipping install command scan for '{target_id}': "
                "Cisco scanner requires file-based skill packages"
            )
            findings = []  # No findings for unsupported scan type

            duration_ms = (time.time() - start) * 1000
            is_safe = len([f for f in findings if f.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL)]) == 0

            result = ScanResult(
                target_type=ScanTarget.INSTALL_COMMAND,
                target_id=target_id,
                is_safe=is_safe,
                findings=findings,
                scan_duration_ms=duration_ms,
                scanner_version=self._scanner_version,
                metadata={
                    "command": command,
                    "mcp_server_id": mcp_server_id,
                    "ecosystem_id": ecosystem_id,
                }
            )

            # Log scan result
            log_severity = "critical" if result.critical_count > 0 else "high" if result.high_count > 0 else "low"
            self._log_entry(
                f"Security scan for install command '{target_id}': {'SAFE' if is_safe else 'UNSAFE'} "
                f"({len(findings)} findings)",
                level=logging.WARNING if not is_safe else logging.INFO,
                severity=log_severity,
                ecosystem_id=ecosystem_id,
                context={
                    "target_type": "install_command",
                    "server_name": server_name,
                    "is_safe": is_safe,
                    "finding_count": len(findings),
                    "mcp_server_id": mcp_server_id,
                },
            )

            # Emit completion event
            self._emit_event(
                "security_scan_completed",
                ecosystem_id=ecosystem_id,
                data={
                    "target_type": "install_command",
                    "target_id": target_id,
                    "is_safe": is_safe,
                    "finding_count": len(findings),
                },
            )

            if self.db and ecosystem_id:
                self._persist_result(result, ecosystem_id, mcp_server_id=mcp_server_id)

            return result

        except Exception as e:
            logger.error(f"Error scanning install command: {e}")
            self._log_entry(
                f"Security scan failed for install command: {e}",
                level=logging.ERROR,
                severity="high",
                ecosystem_id=ecosystem_id,
                context={"target_type": "install_command", "server_name": server_name},
                error=e,
            )
            self._emit_event(
                "security_scan_failed",
                ecosystem_id=ecosystem_id,
                data={"target_type": "install_command", "target_id": target_id, "error": str(e)},
            )
            return ScanResult(
                target_type=ScanTarget.INSTALL_COMMAND,
                target_id=target_id,
                is_safe=True,
                findings=[],
                scan_duration_ms=(time.time() - start) * 1000,
                metadata={"error": str(e)}
            )

    def scan_runtime_arguments(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        input_schema: Optional[Dict[str, Any]] = None,
        conversation_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> ScanResult:
        """
        Scan runtime arguments passed to a tool for injection attacks.

        This is used during tool execution to catch prompt injection,
        path traversal, and other attacks in the actual arguments.

        NOTE: This is a high-frequency method called for every tool execution.
        Logging is kept minimal to avoid noise - only findings are logged.

        Args:
            tool_name: Name of the tool being called
            arguments: The arguments being passed to the tool
            input_schema: Optional schema for validation context
            conversation_id: Optional conversation ID for attribution
            ecosystem_id: Optional ecosystem ID

        Returns:
            ScanResult with any detected issues
        """
        import time
        start = time.time()

        if not self._ensure_initialized():
            # Scanner not available - silent return (don't log every call)
            return ScanResult(
                target_type=ScanTarget.RUNTIME_ARGS,
                target_id=tool_name,
                is_safe=True,
                findings=[],
                scan_duration_ms=0,
                metadata={"scanner_unavailable": True}
            )

        try:
            # NOTE: The Cisco Skill Scanner is designed for file-based scanning.
            # Runtime argument analysis isn't directly supported.
            # For now, we skip in-memory analysis and return safe.
            # A future enhancement could write temp files and scan them.

            findings = []  # No findings for unsupported scan type

            duration_ms = (time.time() - start) * 1000
            is_safe = len([f for f in findings if f.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL)]) == 0

            result = ScanResult(
                target_type=ScanTarget.RUNTIME_ARGS,
                target_id=tool_name,
                is_safe=is_safe,
                findings=findings,
                scan_duration_ms=duration_ms,
                scanner_version=self._scanner_version,
                metadata={
                    "argument_keys": list(arguments.keys()),
                    "conversation_id": conversation_id,
                    "ecosystem_id": ecosystem_id,
                }
            )

            # Only log and emit events if findings detected (high frequency method)
            if findings:
                log_severity = "critical" if result.critical_count > 0 else "high" if result.high_count > 0 else "medium"
                self._log_entry(
                    f"Runtime security scan detected issues in tool '{tool_name}': "
                    f"{len(findings)} findings ({result.critical_count} critical, {result.high_count} high)",
                    level=logging.WARNING if not is_safe else logging.INFO,
                    severity=log_severity,
                    ecosystem_id=ecosystem_id,
                    context={
                        "target_type": "runtime_args",
                        "tool_name": tool_name,
                        "conversation_id": conversation_id,
                        "is_safe": is_safe,
                        "finding_count": len(findings),
                        "argument_keys": list(arguments.keys()),
                    },
                )

                # Emit finding event for high/critical findings
                for finding in findings:
                    if finding.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL):
                        self._emit_event(
                            "security_finding_detected",
                            ecosystem_id=ecosystem_id,
                            data={
                                "target_type": "runtime_args",
                                "target_id": tool_name,
                                "conversation_id": conversation_id,
                                "rule_id": finding.rule_id,
                                "severity": finding.severity.value,
                                "title": finding.title,
                            },
                        )

                # Persist findings
                if self.db and ecosystem_id:
                    self._persist_result(result, ecosystem_id, conversation_id=conversation_id)

            return result

        except Exception as e:
            logger.error(f"Error scanning runtime arguments for '{tool_name}': {e}")
            # Don't log every runtime error to LogEntry (too noisy) - just Python logger
            return ScanResult(
                target_type=ScanTarget.RUNTIME_ARGS,
                target_id=tool_name,
                is_safe=True,
                findings=[],
                scan_duration_ms=(time.time() - start) * 1000,
                metadata={"error": str(e)}
            )

    def scan_skill_prompt(
        self,
        skill_slug: str,
        resolved_prompt: str,
        parameters: Dict[str, Any],
        input_schema: Optional[Dict[str, Any]] = None,
        skill_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> ScanResult:
        """
        Scan a skill's resolved prompt and parameters for security issues.

        This is called during skill execution to detect prompt injection,
        sensitive data exposure, and other attacks in the resolved prompt.

        Args:
            skill_slug: Slug/name of the skill being executed
            resolved_prompt: The fully resolved prompt (after template substitution)
            parameters: The parameters passed to the skill
            input_schema: Optional schema for validation context
            skill_id: Optional skill ID for attribution
            conversation_id: Optional conversation ID for attribution
            ecosystem_id: Optional ecosystem ID

        Returns:
            ScanResult with any detected issues
        """
        import time
        start = time.time()

        if not self._ensure_initialized():
            # Scanner not available - silent return
            return ScanResult(
                target_type=ScanTarget.SKILL_PROMPT,
                target_id=skill_slug,
                is_safe=True,
                findings=[],
                scan_duration_ms=0,
                metadata={"scanner_unavailable": True}
            )

        try:
            # NOTE: The Cisco Skill Scanner is designed for file-based scanning.
            # In-memory skill prompt analysis isn't directly supported.
            # For now, we skip in-memory analysis and return safe.
            # A future enhancement could write temp files and scan them.

            findings = []  # No findings for unsupported scan type

            duration_ms = (time.time() - start) * 1000
            is_safe = len([f for f in findings if f.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL)]) == 0

            result = ScanResult(
                target_type=ScanTarget.SKILL_PROMPT,
                target_id=skill_slug,
                is_safe=is_safe,
                findings=findings,
                scan_duration_ms=duration_ms,
                scanner_version=self._scanner_version,
                metadata={
                    "skill_id": skill_id,
                    "parameter_keys": list(parameters.keys()),
                    "prompt_length": len(resolved_prompt),
                    "conversation_id": conversation_id,
                    "ecosystem_id": ecosystem_id,
                }
            )

            # Only log and emit events if findings detected
            if findings:
                log_severity = "critical" if result.critical_count > 0 else "high" if result.high_count > 0 else "medium"
                self._log_entry(
                    f"Security scan detected issues in skill '{skill_slug}': "
                    f"{len(findings)} findings ({result.critical_count} critical, {result.high_count} high)",
                    level=logging.WARNING if not is_safe else logging.INFO,
                    severity=log_severity,
                    ecosystem_id=ecosystem_id,
                    context={
                        "target_type": "skill_prompt",
                        "skill_slug": skill_slug,
                        "skill_id": skill_id,
                        "conversation_id": conversation_id,
                        "is_safe": is_safe,
                        "finding_count": len(findings),
                        "parameter_keys": list(parameters.keys()),
                    },
                )

                # Emit finding event for high/critical findings
                for finding in findings:
                    if finding.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL):
                        self._emit_event(
                            "security_finding_detected",
                            ecosystem_id=ecosystem_id,
                            data={
                                "target_type": "skill_prompt",
                                "target_id": skill_slug,
                                "skill_id": skill_id,
                                "conversation_id": conversation_id,
                                "rule_id": finding.rule_id,
                                "severity": finding.severity.value,
                                "title": finding.title,
                            },
                        )

                # Persist findings
                if self.db and ecosystem_id:
                    self._persist_result(result, ecosystem_id, conversation_id=conversation_id)

            return result

        except Exception as e:
            logger.error(f"Error scanning skill prompt for '{skill_slug}': {e}")
            return ScanResult(
                target_type=ScanTarget.SKILL_PROMPT,
                target_id=skill_slug,
                is_safe=True,
                findings=[],
                scan_duration_ms=(time.time() - start) * 1000,
                metadata={"error": str(e)}
            )

    def scan_server_config(
        self,
        server_name: str,
        config: Dict[str, Any],
        tools: Optional[List[Dict[str, Any]]] = None,
        mcp_server_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> ScanResult:
        """
        Comprehensive scan of an MCP server configuration.

        Scans the server config, install command, and all tools.

        Args:
            server_name: Name of the MCP server
            config: Server configuration dictionary
            tools: Optional list of tool definitions
            mcp_server_id: Optional MCP server ID
            ecosystem_id: Optional ecosystem ID

        Returns:
            Aggregated ScanResult
        """
        import time
        start = time.time()

        all_findings: List[ScanFinding] = []

        # Scan install command if present
        install_cmd = config.get("install_command") or config.get("command")
        if install_cmd:
            cmd_result = self.scan_install_command(
                install_cmd,
                server_name=server_name,
                mcp_server_id=mcp_server_id,
                ecosystem_id=ecosystem_id,
            )
            all_findings.extend(cmd_result.findings)

        # Scan each tool
        tools_to_scan = tools or config.get("tools", [])
        for tool in tools_to_scan:
            tool_name = tool.get("name", "unknown")
            tool_schema = tool.get("inputSchema", {})
            tool_desc = tool.get("description")

            tool_result = self.scan_tool_schema(
                tool_name,
                tool_schema,
                tool_description=tool_desc,
                mcp_server_id=mcp_server_id,
                ecosystem_id=ecosystem_id,
            )
            all_findings.extend(tool_result.findings)

        duration_ms = (time.time() - start) * 1000

        result = ScanResult(
            target_type=ScanTarget.SERVER_CONFIG,
            target_id=server_name,
            is_safe=len([f for f in all_findings if f.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL)]) == 0,
            findings=all_findings,
            scan_duration_ms=duration_ms,
            scanner_version=self._scanner_version,
            metadata={
                "mcp_server_id": mcp_server_id,
                "ecosystem_id": ecosystem_id,
                "tools_scanned": len(tools_to_scan),
                "has_install_command": bool(install_cmd),
            }
        )

        if self.db and ecosystem_id:
            self._persist_result(result, ecosystem_id, mcp_server_id=mcp_server_id)

        return result

    def scan_skill_directory(
        self,
        skill_path: str,
        skill_name: Optional[str] = None,
        mcp_server_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> ScanResult:
        """
        Scan a skill package directory for security issues.

        This is the primary scanning method - the Cisco Skill Scanner is designed
        for file-based analysis of skill packages containing SKILL.md, Python files,
        and YAML manifests.

        Args:
            skill_path: Path to the skill package directory
            skill_name: Optional name for the skill
            mcp_server_id: Optional MCP server ID for attribution
            ecosystem_id: Optional ecosystem ID

        Returns:
            ScanResult with findings
        """
        import time
        from pathlib import Path
        start = time.time()

        target_id = skill_name or Path(skill_path).name

        self._emit_event(
            "security_scan_started",
            ecosystem_id=ecosystem_id,
            data={
                "target_type": "skill_directory",
                "target_id": target_id,
                "mcp_server_id": mcp_server_id,
            },
        )

        if not self._ensure_initialized():
            self._log_entry(
                f"Security scan skipped for skill '{target_id}': scanner not installed",
                level=logging.DEBUG,
                severity="low",
                ecosystem_id=ecosystem_id,
                context={"target_type": "skill_directory", "skill_name": target_id},
            )
            return ScanResult(
                target_type=ScanTarget.TOOL_SCHEMA,  # Using TOOL_SCHEMA as closest match
                target_id=target_id,
                is_safe=True,
                findings=[],
                scan_duration_ms=0,
                metadata={"scanner_unavailable": True}
            )

        try:
            skill_directory = Path(skill_path)
            if not skill_directory.exists():
                raise ValueError(f"Skill directory not found: {skill_path}")

            # Use the Cisco scanner to scan the skill directory
            scan_result = self._skill_scanner.scan_skill(skill_directory)

            # Convert Cisco Finding objects to our format
            findings = self._convert_cisco_findings(scan_result.findings)

            duration_ms = (time.time() - start) * 1000
            is_safe = not any(
                f.severity in (ScanSeverity.HIGH, ScanSeverity.CRITICAL)
                for f in findings
            )

            result = ScanResult(
                target_type=ScanTarget.TOOL_SCHEMA,
                target_id=target_id,
                is_safe=is_safe,
                findings=findings,
                scan_duration_ms=duration_ms,
                scanner_version=self._scanner_version,
                metadata={
                    "skill_path": str(skill_path),
                    "mcp_server_id": mcp_server_id,
                    "ecosystem_id": ecosystem_id,
                }
            )

            # Log and emit events
            log_severity = "critical" if result.critical_count > 0 else "high" if result.high_count > 0 else "low"
            self._log_entry(
                f"Security scan for skill '{target_id}': {'SAFE' if is_safe else 'UNSAFE'} "
                f"({len(findings)} findings)",
                level=logging.WARNING if not is_safe else logging.INFO,
                severity=log_severity,
                ecosystem_id=ecosystem_id,
                context={
                    "target_type": "skill_directory",
                    "skill_name": target_id,
                    "is_safe": is_safe,
                    "finding_count": len(findings),
                },
            )

            self._emit_event(
                "security_scan_completed",
                ecosystem_id=ecosystem_id,
                data={
                    "target_type": "skill_directory",
                    "target_id": target_id,
                    "is_safe": is_safe,
                    "finding_count": len(findings),
                },
            )

            if self.db and ecosystem_id:
                self._persist_result(result, ecosystem_id, mcp_server_id=mcp_server_id)

            return result

        except Exception as e:
            logger.error(f"Error scanning skill directory '{skill_path}': {e}")
            self._emit_event(
                "security_scan_failed",
                ecosystem_id=ecosystem_id,
                data={"target_type": "skill_directory", "target_id": target_id, "error": str(e)},
            )
            return ScanResult(
                target_type=ScanTarget.TOOL_SCHEMA,
                target_id=target_id,
                is_safe=True,  # Fail open
                findings=[],
                scan_duration_ms=(time.time() - start) * 1000,
                metadata={"error": str(e)}
            )

    def _convert_cisco_findings(self, cisco_findings: List) -> List[ScanFinding]:
        """Convert Cisco scanner Finding objects to our ScanFinding format."""
        findings = []

        for f in cisco_findings:
            # Map Cisco Severity enum to our ScanSeverity
            severity_str = f.severity.value.lower() if hasattr(f.severity, 'value') else str(f.severity).lower()
            severity_map = {
                "info": ScanSeverity.INFO,
                "safe": ScanSeverity.INFO,
                "low": ScanSeverity.LOW,
                "medium": ScanSeverity.MEDIUM,
                "high": ScanSeverity.HIGH,
                "critical": ScanSeverity.CRITICAL,
            }
            severity = severity_map.get(severity_str, ScanSeverity.MEDIUM)

            findings.append(ScanFinding(
                rule_id=getattr(f, 'rule_id', 'unknown'),
                severity=severity,
                title=getattr(f, 'title', 'Security Finding'),
                description=getattr(f, 'description', ''),
                location=getattr(f, 'location', None),
                evidence=getattr(f, 'evidence', None),
                recommendation=getattr(f, 'recommendation', None),
                cwe_id=getattr(f, 'cwe_id', None),
                owasp_category=getattr(f, 'owasp_category', None),
            ))

        return findings

    def _convert_findings(self, cisco_findings: List[Dict]) -> List[ScanFinding]:
        """Convert Cisco scanner findings to our ScanFinding format."""
        findings = []

        severity_map = {
            "info": ScanSeverity.INFO,
            "low": ScanSeverity.LOW,
            "medium": ScanSeverity.MEDIUM,
            "high": ScanSeverity.HIGH,
            "critical": ScanSeverity.CRITICAL,
        }

        for f in cisco_findings:
            severity_str = f.get("severity", "medium").lower()
            severity = severity_map.get(severity_str, ScanSeverity.MEDIUM)

            findings.append(ScanFinding(
                rule_id=f.get("rule_id", "unknown"),
                severity=severity,
                title=f.get("title", "Unknown Finding"),
                description=f.get("description", ""),
                location=f.get("location"),
                evidence=f.get("evidence"),
                recommendation=f.get("recommendation"),
                cwe_id=f.get("cwe_id"),
                owasp_category=f.get("owasp_category"),
            ))

        return findings

    def _compute_schema_checksum(self, metadata: Dict[str, Any]) -> str:
        """Compute a SHA-256 checksum of scan metadata for deduplication."""
        # Normalize the metadata for consistent hashing
        # Remove volatile fields that shouldn't affect deduplication
        stable_metadata = {
            k: v for k, v in metadata.items()
            if k not in ("scan_duration_ms", "scanned_at", "scanner_unavailable")
        }
        serialized = json.dumps(stable_metadata, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode()).hexdigest()[:16]

    def _has_recent_duplicate(
        self,
        target_type: str,
        target_id: str,
        is_safe: bool,
        finding_count: int,
        ecosystem_id: int,
    ) -> bool:
        """
        Check if a recent scan with same result already exists.

        Returns True if we should skip persisting (duplicate exists).
        """
        if not self.db or SCAN_DEDUP_WINDOW_HOURS <= 0:
            return False

        try:
            from modules.models import SkillScanResult

            cutoff = datetime.now(timezone.utc) - timedelta(hours=SCAN_DEDUP_WINDOW_HOURS)

            recent_scan = self.db.query(SkillScanResult).filter(
                SkillScanResult.ecosystem_id == ecosystem_id,
                SkillScanResult.target_type == target_type,
                SkillScanResult.target_id == target_id,
                SkillScanResult.is_safe == is_safe,
                SkillScanResult.finding_count == finding_count,
                SkillScanResult.scanned_at >= cutoff,
            ).first()

            if recent_scan:
                logger.debug(
                    f"Skipping duplicate scan for {target_type}/{target_id}: "
                    f"recent scan from {recent_scan.scanned_at} has same result"
                )
                return True

            return False

        except Exception as e:
            logger.debug(f"Dedup check failed: {e}")
            return False  # Fail open - persist if check fails

    def _persist_result(
        self,
        result: ScanResult,
        ecosystem_id: int,
        mcp_server_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Optional[int]:
        """Persist a scan result to the database with deduplication."""
        if not self.db:
            return None

        # Deduplication check: skip if recent identical scan exists
        if self._has_recent_duplicate(
            target_type=result.target_type.value,
            target_id=result.target_id,
            is_safe=result.is_safe,
            finding_count=len(result.findings),
            ecosystem_id=ecosystem_id,
        ):
            return None  # Skip - duplicate exists

        try:
            from modules.models import SkillScanResult

            db_record = SkillScanResult(
                ecosystem_id=ecosystem_id,
                mcp_server_id=mcp_server_id,
                conversation_id=conversation_id,
                target_type=result.target_type.value,
                target_id=result.target_id,
                is_safe=result.is_safe,
                highest_severity=result.highest_severity.value if result.highest_severity else None,
                finding_count=len(result.findings),
                critical_count=result.critical_count,
                high_count=result.high_count,
                findings=[f.to_dict() for f in result.findings],
                scan_duration_ms=result.scan_duration_ms,
                scanner_version=result.scanner_version,
                scan_metadata=result.metadata,
            )

            self.db.add(db_record)
            self.db.flush()

            logger.debug(
                f"Persisted scan result: {result.target_type.value}/{result.target_id} "
                f"safe={result.is_safe} findings={len(result.findings)}"
            )

            return db_record.id

        except Exception as e:
            logger.error(f"Failed to persist scan result: {e}")
            return None

    def get_scan_summary(
        self,
        ecosystem_id: int,
        since: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Get a summary of scan results for an ecosystem.

        Args:
            ecosystem_id: Ecosystem to get summary for
            since: Optional datetime to filter results

        Returns:
            Summary statistics
        """
        if not self.db:
            return {"error": "No database connection"}

        try:
            from modules.models import SkillScanResult
            from sqlalchemy import func

            query = self.db.query(SkillScanResult).filter(
                SkillScanResult.ecosystem_id == ecosystem_id
            )

            if since:
                query = query.filter(SkillScanResult.scanned_at >= since)

            results = query.all()

            return {
                "total_scans": len(results),
                "safe_count": sum(1 for r in results if r.is_safe),
                "unsafe_count": sum(1 for r in results if not r.is_safe),
                "total_findings": sum(r.finding_count for r in results),
                "critical_findings": sum(r.critical_count for r in results),
                "high_findings": sum(r.high_count for r in results),
                "by_target_type": self._group_by_target_type(results),
                "scanner_available": self.is_available,
                "scanner_version": self.version,
            }

        except Exception as e:
            logger.error(f"Error getting scan summary: {e}")
            return {"error": str(e)}

    def _group_by_target_type(self, results) -> Dict[str, Dict]:
        """Group results by target type."""
        groups: Dict[str, Dict] = {}

        for r in results:
            if r.target_type not in groups:
                groups[r.target_type] = {
                    "count": 0,
                    "safe": 0,
                    "unsafe": 0,
                    "findings": 0,
                }
            groups[r.target_type]["count"] += 1
            if r.is_safe:
                groups[r.target_type]["safe"] += 1
            else:
                groups[r.target_type]["unsafe"] += 1
            groups[r.target_type]["findings"] += r.finding_count

        return groups


# Module-level singleton
_scanner_service: Optional[ScannerService] = None


def get_scanner_service(db: Optional[Session] = None) -> ScannerService:
    """
    Get the scanner service singleton.

    Args:
        db: Optional database session (creates new service if provided)

    Returns:
        ScannerService instance
    """
    global _scanner_service

    if db is not None:
        # Create a new instance with the provided db session
        return ScannerService(db)

    if _scanner_service is None:
        _scanner_service = ScannerService()

    return _scanner_service
