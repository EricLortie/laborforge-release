"""
Security Scan Celery Tasks

Provides Celery tasks and workflow functions for scheduled security scanning
of MCP servers and tools using the Cisco AI Defense Skill Scanner.

Features:
- Scheduled security scans of all MCP servers
- On-demand scanning via workflow triggers
- Scan result aggregation and reporting
- Integration with the mcp-security-audit workflow
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from celery import shared_task

from modules.database import SessionLocal

logger = logging.getLogger(__name__)


# =============================================================================
# CELERY TASKS
# =============================================================================

@shared_task(
    bind=True,
    name="security.scan_all_mcp_servers",
    queue="low_priority",
    max_retries=2,
    default_retry_delay=60,
)
def scan_all_mcp_servers(
    self,
    ecosystem_id: Optional[int] = None,
    force_rescan: bool = False,
) -> Dict[str, Any]:
    """
    Scan all registered MCP servers for security vulnerabilities.

    Args:
        ecosystem_id: Optional ecosystem to scope the scan
        force_rescan: Whether to rescan servers that were recently scanned

    Returns:
        Scan statistics
    """
    from modules.models import MCPServerInstance, MCPDiscoveredTool
    from modules.security.skill_scanner import get_scanner_service

    db = SessionLocal()
    try:
        scanner = get_scanner_service(db)

        if not scanner.is_available:
            logger.warning("Skill scanner not available, skipping MCP security scan")
            return {
                "success": False,
                "error": "Skill scanner not available",
                "scanner_available": False,
            }

        # Get all enabled MCP servers
        query = db.query(MCPServerInstance).filter(
            MCPServerInstance.enabled == True  # noqa: E712
        )

        if ecosystem_id:
            from sqlalchemy import or_
            query = query.filter(
                or_(
                    MCPServerInstance.ecosystem_id == ecosystem_id,
                    MCPServerInstance.ecosystem_id == None,  # Platform-wide
                )
            )

        servers = query.all()

        stats = {
            "servers_scanned": 0,
            "tools_scanned": 0,
            "total_findings": 0,
            "critical_findings": 0,
            "high_findings": 0,
            "unsafe_servers": [],
            "unsafe_tools": [],
            "errors": [],
        }

        for server in servers:
            try:
                # Scan install command if available
                config = server.connection_config or {}
                install_cmd = config.get("install_command") or config.get("command")

                if install_cmd:
                    result = scanner.scan_install_command(
                        command=install_cmd,
                        server_name=server.instance_name,
                        mcp_server_id=server.id,
                        ecosystem_id=server.ecosystem_id,
                    )
                    if not result.is_safe:
                        stats["unsafe_servers"].append(server.instance_name)
                        stats["total_findings"] += len(result.findings)
                        stats["critical_findings"] += result.critical_count
                        stats["high_findings"] += result.high_count

                # Scan all discovered tools for this server
                tools = db.query(MCPDiscoveredTool).filter(
                    MCPDiscoveredTool.server_instance_id == server.id,
                    MCPDiscoveredTool.enabled == True,  # noqa: E712
                ).all()

                for tool in tools:
                    tool_result = scanner.scan_tool_schema(
                        tool_name=tool.tool_name,
                        input_schema=tool.input_schema or {},
                        tool_description=tool.description,
                        mcp_server_id=server.id,
                        ecosystem_id=server.ecosystem_id,
                    )

                    stats["tools_scanned"] += 1

                    if not tool_result.is_safe:
                        stats["unsafe_tools"].append(f"{server.instance_name}/{tool.tool_name}")
                        stats["total_findings"] += len(tool_result.findings)
                        stats["critical_findings"] += tool_result.critical_count
                        stats["high_findings"] += tool_result.high_count

                stats["servers_scanned"] += 1

            except Exception as e:
                logger.error(f"Error scanning server {server.instance_name}: {e}")
                stats["errors"].append(f"{server.instance_name}: {str(e)}")

        db.commit()

        logger.info(
            f"Security scan complete: {stats['servers_scanned']} servers, "
            f"{stats['tools_scanned']} tools, {stats['total_findings']} findings"
        )

        return {
            "success": True,
            **stats,
        }

    except Exception as e:
        logger.error(f"Security scan failed: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }
    finally:
        db.close()


@shared_task(
    bind=True,
    name="security.scan_mcp_server",
    queue="default",
    max_retries=3,
)
def scan_mcp_server(
    self,
    server_id: int,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Scan a specific MCP server for security vulnerabilities.

    Args:
        server_id: ID of the MCP server to scan
        ecosystem_id: Optional ecosystem context

    Returns:
        Scan results
    """
    from modules.models import MCPServerInstance, MCPDiscoveredTool
    from modules.security.skill_scanner import get_scanner_service

    db = SessionLocal()
    try:
        scanner = get_scanner_service(db)

        if not scanner.is_available:
            return {
                "success": False,
                "error": "Skill scanner not available",
            }

        server = db.query(MCPServerInstance).filter(
            MCPServerInstance.id == server_id
        ).first()

        if not server:
            return {
                "success": False,
                "error": f"Server {server_id} not found",
            }

        # Get tools for this server
        tools = db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance_id == server_id
        ).all()

        # Build tool definitions
        tool_defs = [
            {
                "name": t.tool_name,
                "description": t.description,
                "inputSchema": t.input_schema or {},
            }
            for t in tools
        ]

        # Full server config scan
        config = server.connection_config or {}
        result = scanner.scan_server_config(
            server_name=server.instance_name,
            config=config,
            tools=tool_defs,
            mcp_server_id=server.id,
            ecosystem_id=ecosystem_id or server.ecosystem_id,
        )

        db.commit()

        return {
            "success": True,
            "server_id": server_id,
            "server_name": server.instance_name,
            "is_safe": result.is_safe,
            "finding_count": len(result.findings),
            "critical_count": result.critical_count,
            "high_count": result.high_count,
            "highest_severity": result.highest_severity.value if result.highest_severity else None,
            "scan_duration_ms": result.scan_duration_ms,
        }

    except Exception as e:
        logger.error(f"Error scanning server {server_id}: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }
    finally:
        db.close()


# =============================================================================
# WORKFLOW FUNCTIONS
# =============================================================================

def workflow_run_security_scan(
    ecosystem_id: Optional[int] = None,
    scan_all: bool = True,
    server_ids: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """
    Workflow function to run security scans.

    Called by the mcp-security-audit workflow.
    """
    if scan_all:
        # Run full scan
        result = scan_all_mcp_servers.delay(ecosystem_id=ecosystem_id)
        # Wait for result (with timeout)
        try:
            return result.get(timeout=600)  # 10 minute timeout
        except Exception as e:
            return {
                "success": False,
                "error": f"Scan task failed: {e}",
            }
    elif server_ids:
        # Scan specific servers
        results = []
        for server_id in server_ids:
            result = scan_mcp_server.delay(server_id=server_id, ecosystem_id=ecosystem_id)
            try:
                results.append(result.get(timeout=120))
            except Exception as e:
                results.append({
                    "success": False,
                    "server_id": server_id,
                    "error": str(e),
                })

        # Aggregate results
        return {
            "success": all(r.get("success", False) for r in results),
            "server_results": results,
            "servers_scanned": len(results),
            "total_findings": sum(r.get("finding_count", 0) for r in results),
            "critical_findings": sum(r.get("critical_count", 0) for r in results),
            "high_findings": sum(r.get("high_count", 0) for r in results),
        }
    else:
        return {
            "success": False,
            "error": "No servers to scan (scan_all=False and no server_ids provided)",
        }


def workflow_get_scan_summary(
    ecosystem_id: int = 1,
    since_hours: int = 24,
) -> Dict[str, Any]:
    """
    Workflow function to get scan summary statistics.

    Called by the mcp-security-audit workflow.
    """
    from modules.models import SkillScanResult
    from modules.security.skill_scanner import get_scanner_service
    from sqlalchemy import func

    db = SessionLocal()
    try:
        scanner = get_scanner_service(db)

        since = datetime.now(timezone.utc) - timedelta(hours=since_hours)

        # Get aggregated stats
        results = db.query(
            func.count(SkillScanResult.id).label("total_scans"),
            func.sum(func.case((SkillScanResult.is_safe == True, 1), else_=0)).label("safe_count"),
            func.sum(func.case((SkillScanResult.is_safe == False, 1), else_=0)).label("unsafe_count"),
            func.sum(SkillScanResult.finding_count).label("total_findings"),
            func.sum(SkillScanResult.critical_count).label("critical_findings"),
            func.sum(SkillScanResult.high_count).label("high_findings"),
        ).filter(
            SkillScanResult.scanned_at >= since,
        )

        if ecosystem_id:
            results = results.filter(SkillScanResult.ecosystem_id == ecosystem_id)

        row = results.first()

        # Get distinct server and tool counts
        servers_scanned = db.query(
            func.count(func.distinct(SkillScanResult.mcp_server_id))
        ).filter(
            SkillScanResult.scanned_at >= since,
            SkillScanResult.mcp_server_id != None,
        ).scalar() or 0

        tools_scanned = db.query(
            func.count(SkillScanResult.id)
        ).filter(
            SkillScanResult.scanned_at >= since,
            SkillScanResult.target_type == "tool_schema",
        ).scalar() or 0

        # Get list of unsafe targets
        unsafe_results = db.query(SkillScanResult).filter(
            SkillScanResult.scanned_at >= since,
            SkillScanResult.is_safe == False,  # noqa: E712
        ).all()

        unsafe_servers = list(set(
            r.target_id for r in unsafe_results
            if r.target_type in ("install_command", "server_config")
        ))

        unsafe_tools = list(set(
            r.target_id for r in unsafe_results
            if r.target_type == "tool_schema"
        ))

        return {
            "success": True,
            "period_hours": since_hours,
            "total_scans": row.total_scans or 0,
            "safe_count": int(row.safe_count or 0),
            "unsafe_count": int(row.unsafe_count or 0),
            "servers_scanned": servers_scanned,
            "tools_scanned": tools_scanned,
            "total_findings": int(row.total_findings or 0),
            "critical_findings": int(row.critical_findings or 0),
            "high_findings": int(row.high_findings or 0),
            "unsafe_servers": unsafe_servers[:20],  # Limit to 20
            "unsafe_tools": unsafe_tools[:50],  # Limit to 50
            "scanner_available": scanner.is_available,
            "scanner_version": scanner.version,
        }

    except Exception as e:
        logger.error(f"Error getting scan summary: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }
    finally:
        db.close()


# =============================================================================
# FULL PLATFORM SCAN - LONG RUNNING COMPREHENSIVE ANALYSIS
# =============================================================================

import json
import time
import uuid
from dataclasses import dataclass, field, asdict
import redis


# Redis key prefixes for scan progress tracking
SCAN_PROGRESS_KEY = "security_scan:progress:{scan_id}"
SCAN_RESULTS_KEY = "security_scan:results:{scan_id}"


@dataclass
class FullScanProgress:
    """Track progress of a comprehensive security scan."""
    scan_id: str
    status: str = "pending"  # pending, running, completed, failed
    started_at: Optional[str] = None
    completed_at: Optional[str] = None

    # Counts
    total_items: int = 0
    scanned_items: int = 0
    safe_items: int = 0
    unsafe_items: int = 0
    skipped_items: int = 0
    error_items: int = 0

    # Current item being processed
    current_item: Optional[str] = None
    current_item_type: Optional[str] = None

    # Breakdown by type
    skills_total: int = 0
    skills_scanned: int = 0
    mcp_tools_total: int = 0
    mcp_tools_scanned: int = 0
    mcp_servers_total: int = 0
    mcp_servers_scanned: int = 0

    # Timing
    elapsed_seconds: float = 0.0
    estimated_remaining_seconds: float = 0.0
    items_per_second: float = 0.0

    # Error tracking
    last_error: Optional[str] = None
    error_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def percent_complete(self) -> float:
        if self.total_items == 0:
            return 0.0
        return (self.scanned_items / self.total_items) * 100


@dataclass
class FullScanSummary:
    """Summary of a completed comprehensive security scan."""
    scan_id: str
    status: str
    started_at: str
    completed_at: str
    duration_seconds: float

    # Totals
    total_items: int
    safe_items: int
    unsafe_items: int
    skipped_items: int
    error_items: int

    # Findings
    total_findings: int = 0
    critical_findings: int = 0
    high_findings: int = 0
    medium_findings: int = 0
    low_findings: int = 0

    # Breakdown
    by_type: Dict[str, Dict[str, int]] = field(default_factory=dict)
    by_ecosystem: Dict[int, Dict[str, int]] = field(default_factory=dict)

    # Top issues
    top_issues: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _get_redis_for_scan():
    """Get Redis client for progress tracking."""
    from modules.celery_app import celery_app
    return redis.Redis.from_url(celery_app.conf.broker_url)


def _update_scan_progress(scan_id: str, progress: FullScanProgress):
    """Update scan progress in Redis."""
    try:
        client = _get_redis_for_scan()
        client.setex(
            SCAN_PROGRESS_KEY.format(scan_id=scan_id),
            3600 * 24,  # Keep for 24 hours
            json.dumps(progress.to_dict())
        )
    except Exception as e:
        logger.warning(f"Failed to update progress in Redis: {e}")


def _save_scan_results(scan_id: str, summary: FullScanSummary):
    """Save final scan results to Redis."""
    try:
        client = _get_redis_for_scan()
        client.setex(
            SCAN_RESULTS_KEY.format(scan_id=scan_id),
            3600 * 24 * 7,  # Keep for 7 days
            json.dumps(summary.to_dict())
        )
    except Exception as e:
        logger.warning(f"Failed to save results to Redis: {e}")


@shared_task(
    bind=True,
    name="security.full_platform_scan",
    queue="low_priority",
    time_limit=3600 * 4,  # 4 hour hard limit
    soft_time_limit=3600 * 3,  # 3 hour soft limit
)
def full_platform_scan(
    self,
    scan_id: str,
    ecosystem_ids: Optional[List[int]] = None,
    include_skills: bool = True,
    include_mcp_tools: bool = True,
    include_mcp_servers: bool = True,
    batch_size: int = 50,
    delay_between_batches_ms: int = 100,
) -> Dict[str, Any]:
    """
    Run a comprehensive security scan across the entire platform.

    This is a long-running task that scans all skills, MCP tools, and MCP servers
    for security vulnerabilities. Designed to handle large loads.

    Args:
        scan_id: Unique identifier for this scan run
        ecosystem_ids: Optional list of ecosystem IDs to scan (None = all)
        include_skills: Whether to scan Skills
        include_mcp_tools: Whether to scan MCP tool schemas
        include_mcp_servers: Whether to scan MCP server configs
        batch_size: Number of items to process per batch
        delay_between_batches_ms: Delay between batches to reduce load

    Returns:
        Summary of scan results
    """
    from modules.models import (
        Skill, MCPServerDefinition, MCPServerInstance,
        MCPDiscoveredTool, Ecosystem
    )
    from modules.security.skill_scanner import get_scanner_service

    start_time = time.time()

    # Initialize progress tracking
    progress = FullScanProgress(
        scan_id=scan_id,
        status="running",
        started_at=datetime.now(timezone.utc).isoformat(),
    )

    # Tracking for summary
    all_findings: List[Dict[str, Any]] = []
    by_type: Dict[str, Dict[str, int]] = {}
    by_ecosystem: Dict[int, Dict[str, int]] = {}

    db = SessionLocal()
    try:
        # Get scanner service
        scanner = get_scanner_service(db)
        logger.info(f"Full platform security scan {scan_id} starting. Scanner available: {scanner.is_available}")

        # Build ecosystem filter
        if ecosystem_ids:
            ecosystem_filter = ecosystem_ids
        else:
            ecosystem_filter = [
                e.id for e in db.query(Ecosystem.id).filter(Ecosystem.is_active == True).all()
            ]

        # Initialize ecosystem tracking
        for eco_id in ecosystem_filter:
            by_ecosystem[eco_id] = {"total": 0, "safe": 0, "unsafe": 0, "skipped": 0, "errors": 0}

        # Count total items
        total_items = 0

        # Skills count
        if include_skills:
            try:
                progress.skills_total = db.query(Skill).filter(
                    Skill.is_active == True,
                    Skill.ecosystem_id.in_(ecosystem_filter)
                ).count()
            except Exception:
                progress.skills_total = db.query(Skill).filter(Skill.is_active == True).count()
            total_items += progress.skills_total
            by_type["skills"] = {"total": progress.skills_total, "safe": 0, "unsafe": 0, "skipped": 0, "errors": 0}

        # MCP Tools count (from MCPDiscoveredTool)
        if include_mcp_tools:
            try:
                discovered_count = db.query(MCPDiscoveredTool).count()
            except Exception:
                discovered_count = 0

            progress.mcp_tools_total = discovered_count
            total_items += progress.mcp_tools_total
            by_type["mcp_tools"] = {"total": progress.mcp_tools_total, "safe": 0, "unsafe": 0, "skipped": 0, "errors": 0}

        # MCP Servers count
        if include_mcp_servers:
            try:
                def_count = db.query(MCPServerDefinition).count()
            except Exception:
                def_count = 0

            try:
                inst_count = db.query(MCPServerInstance).count()
            except Exception:
                inst_count = 0

            progress.mcp_servers_total = def_count + inst_count
            total_items += progress.mcp_servers_total
            by_type["mcp_servers"] = {"total": progress.mcp_servers_total, "safe": 0, "unsafe": 0, "skipped": 0, "errors": 0}

        progress.total_items = total_items
        _update_scan_progress(scan_id, progress)

        logger.info(
            f"Full scan {scan_id}: {total_items} items to scan "
            f"(skills={progress.skills_total}, tools={progress.mcp_tools_total}, servers={progress.mcp_servers_total})"
        )

        # =========================================================================
        # SCAN SKILLS
        # =========================================================================
        if include_skills and progress.skills_total > 0:
            logger.info(f"Scanning {progress.skills_total} skills...")

            offset = 0
            while offset < progress.skills_total:
                try:
                    skills = db.query(Skill).filter(
                        Skill.is_active == True
                    ).offset(offset).limit(batch_size).all()
                except Exception:
                    skills = []

                if not skills:
                    break

                for skill in skills:
                    progress.current_item = skill.slug
                    progress.current_item_type = "skill"

                    try:
                        result = scanner.scan_tool_schema(
                            tool_name=skill.slug,
                            input_schema=skill.input_schema or {},
                            tool_description=skill.description,
                            ecosystem_id=skill.ecosystem_id,
                        )

                        progress.scanned_items += 1
                        progress.skills_scanned += 1

                        eco_id = skill.ecosystem_id or 0
                        if eco_id not in by_ecosystem:
                            by_ecosystem[eco_id] = {"total": 0, "safe": 0, "unsafe": 0, "skipped": 0, "errors": 0}
                        by_ecosystem[eco_id]["total"] += 1

                        if result.metadata.get("scanner_unavailable"):
                            progress.skipped_items += 1
                            by_type["skills"]["skipped"] += 1
                            by_ecosystem[eco_id]["skipped"] += 1
                        elif result.is_safe:
                            progress.safe_items += 1
                            by_type["skills"]["safe"] += 1
                            by_ecosystem[eco_id]["safe"] += 1
                        else:
                            progress.unsafe_items += 1
                            by_type["skills"]["unsafe"] += 1
                            by_ecosystem[eco_id]["unsafe"] += 1

                            for finding in result.findings:
                                all_findings.append({
                                    "item_type": "skill",
                                    "item_id": skill.id,
                                    "item_name": skill.slug,
                                    "ecosystem_id": skill.ecosystem_id,
                                    "finding": finding.to_dict(),
                                })

                    except Exception as e:
                        progress.error_items += 1
                        progress.error_count += 1
                        progress.last_error = str(e)
                        by_type["skills"]["errors"] += 1
                        logger.warning(f"Error scanning skill {skill.slug}: {e}")

                    # Update timing
                    elapsed = time.time() - start_time
                    progress.elapsed_seconds = elapsed
                    if progress.scanned_items > 0:
                        progress.items_per_second = progress.scanned_items / elapsed
                        remaining = progress.total_items - progress.scanned_items
                        if progress.items_per_second > 0:
                            progress.estimated_remaining_seconds = remaining / progress.items_per_second

                    _update_scan_progress(scan_id, progress)

                offset += batch_size

                if delay_between_batches_ms > 0:
                    time.sleep(delay_between_batches_ms / 1000.0)

                db.commit()

        # =========================================================================
        # SCAN MCP TOOLS
        # =========================================================================
        if include_mcp_tools and progress.mcp_tools_total > 0:
            logger.info(f"Scanning {progress.mcp_tools_total} MCP tools...")

            # Scan MCPDiscoveredTool (tools discovered from MCP servers)
            offset = 0
            while True:
                try:
                    tools = db.query(MCPDiscoveredTool).offset(offset).limit(batch_size).all()
                except Exception:
                    tools = []

                if not tools:
                    break

                for tool in tools:
                    progress.current_item = tool.tool_name
                    progress.current_item_type = "mcp_discovered_tool"

                    try:
                        result = scanner.scan_tool_schema(
                            tool_name=tool.tool_name,
                            input_schema=tool.input_schema or {},
                            tool_description=tool.description,
                            mcp_server_id=tool.server_instance_id,
                            ecosystem_id=None,
                        )

                        progress.scanned_items += 1
                        progress.mcp_tools_scanned += 1

                        if result.metadata.get("scanner_unavailable"):
                            progress.skipped_items += 1
                            by_type["mcp_tools"]["skipped"] += 1
                        elif result.is_safe:
                            progress.safe_items += 1
                            by_type["mcp_tools"]["safe"] += 1
                        else:
                            progress.unsafe_items += 1
                            by_type["mcp_tools"]["unsafe"] += 1

                            for finding in result.findings:
                                all_findings.append({
                                    "item_type": "mcp_discovered_tool",
                                    "item_id": tool.id,
                                    "item_name": tool.tool_name,
                                    "finding": finding.to_dict(),
                                })

                    except Exception as e:
                        progress.error_items += 1
                        progress.error_count += 1
                        progress.last_error = str(e)
                        by_type["mcp_tools"]["errors"] += 1

                    elapsed = time.time() - start_time
                    progress.elapsed_seconds = elapsed
                    if progress.scanned_items > 0:
                        progress.items_per_second = progress.scanned_items / elapsed
                        remaining = progress.total_items - progress.scanned_items
                        if progress.items_per_second > 0:
                            progress.estimated_remaining_seconds = remaining / progress.items_per_second

                    _update_scan_progress(scan_id, progress)

                offset += batch_size
                if delay_between_batches_ms > 0:
                    time.sleep(delay_between_batches_ms / 1000.0)
                db.commit()

        # =========================================================================
        # SCAN MCP SERVERS
        # =========================================================================
        if include_mcp_servers and progress.mcp_servers_total > 0:
            logger.info(f"Scanning {progress.mcp_servers_total} MCP servers...")

            # Scan MCPServerDefinition
            offset = 0
            while True:
                try:
                    servers = db.query(MCPServerDefinition).offset(offset).limit(batch_size).all()
                except Exception:
                    servers = []

                if not servers:
                    break

                for server in servers:
                    progress.current_item = server.name
                    progress.current_item_type = "mcp_server_definition"

                    try:
                        # MCPServerDefinition doesn't have command/args - use docker_image
                        # and config_schema instead
                        config = {
                            "name": server.name,
                            "docker_image": server.docker_image,
                            "transport_type": server.transport_type,
                            "config_schema": server.config_schema or {},
                        }

                        result = scanner.scan_server_config(
                            server_name=server.name,
                            config=config,
                            mcp_server_id=server.id,
                            ecosystem_id=None,  # MCPServerDefinition is not ecosystem-scoped
                        )

                        progress.scanned_items += 1
                        progress.mcp_servers_scanned += 1

                        # MCPServerDefinition is platform-level (no ecosystem_id)
                        # Use 0 to represent platform-level items
                        eco_id = 0
                        if eco_id not in by_ecosystem:
                            by_ecosystem[eco_id] = {"total": 0, "safe": 0, "unsafe": 0, "skipped": 0, "errors": 0}
                        by_ecosystem[eco_id]["total"] += 1

                        if result.metadata.get("scanner_unavailable"):
                            progress.skipped_items += 1
                            by_type["mcp_servers"]["skipped"] += 1
                        elif result.is_safe:
                            progress.safe_items += 1
                            by_type["mcp_servers"]["safe"] += 1
                            by_ecosystem[eco_id]["safe"] += 1
                        else:
                            progress.unsafe_items += 1
                            by_type["mcp_servers"]["unsafe"] += 1
                            by_ecosystem[eco_id]["unsafe"] += 1

                            for finding in result.findings:
                                all_findings.append({
                                    "item_type": "mcp_server_definition",
                                    "item_id": server.id,
                                    "item_name": server.name,
                                    "ecosystem_id": None,  # Platform-level
                                    "finding": finding.to_dict(),
                                })

                    except Exception as e:
                        progress.error_items += 1
                        progress.error_count += 1
                        progress.last_error = str(e)
                        by_type["mcp_servers"]["errors"] += 1

                    elapsed = time.time() - start_time
                    progress.elapsed_seconds = elapsed
                    if progress.scanned_items > 0:
                        progress.items_per_second = progress.scanned_items / elapsed
                        remaining = progress.total_items - progress.scanned_items
                        if progress.items_per_second > 0:
                            progress.estimated_remaining_seconds = remaining / progress.items_per_second

                    _update_scan_progress(scan_id, progress)

                offset += batch_size
                if delay_between_batches_ms > 0:
                    time.sleep(delay_between_batches_ms / 1000.0)
                db.commit()

            # Scan MCPServerInstance
            offset = 0
            while True:
                try:
                    servers = db.query(MCPServerInstance).offset(offset).limit(batch_size).all()
                except Exception:
                    servers = []

                if not servers:
                    break

                for server in servers:
                    progress.current_item = server.instance_name
                    progress.current_item_type = "mcp_server_instance"

                    try:
                        config = server.connection_config or {}

                        result = scanner.scan_server_config(
                            server_name=server.instance_name,
                            config=config,
                            mcp_server_id=server.id,
                            ecosystem_id=server.ecosystem_id,
                        )

                        progress.scanned_items += 1
                        progress.mcp_servers_scanned += 1

                        eco_id = server.ecosystem_id or 0
                        if eco_id not in by_ecosystem:
                            by_ecosystem[eco_id] = {"total": 0, "safe": 0, "unsafe": 0, "skipped": 0, "errors": 0}
                        by_ecosystem[eco_id]["total"] += 1

                        if result.metadata.get("scanner_unavailable"):
                            progress.skipped_items += 1
                            by_type["mcp_servers"]["skipped"] += 1
                        elif result.is_safe:
                            progress.safe_items += 1
                            by_type["mcp_servers"]["safe"] += 1
                            by_ecosystem[eco_id]["safe"] += 1
                        else:
                            progress.unsafe_items += 1
                            by_type["mcp_servers"]["unsafe"] += 1
                            by_ecosystem[eco_id]["unsafe"] += 1

                            for finding in result.findings:
                                all_findings.append({
                                    "item_type": "mcp_server_instance",
                                    "item_id": server.id,
                                    "item_name": server.instance_name,
                                    "ecosystem_id": server.ecosystem_id,
                                    "finding": finding.to_dict(),
                                })

                    except Exception as e:
                        progress.error_items += 1
                        progress.error_count += 1
                        progress.last_error = str(e)
                        by_type["mcp_servers"]["errors"] += 1

                    elapsed = time.time() - start_time
                    progress.elapsed_seconds = elapsed
                    if progress.scanned_items > 0:
                        progress.items_per_second = progress.scanned_items / elapsed
                        remaining = progress.total_items - progress.scanned_items
                        if progress.items_per_second > 0:
                            progress.estimated_remaining_seconds = remaining / progress.items_per_second

                    _update_scan_progress(scan_id, progress)

                offset += batch_size
                if delay_between_batches_ms > 0:
                    time.sleep(delay_between_batches_ms / 1000.0)
                db.commit()

        # =========================================================================
        # FINALIZE
        # =========================================================================
        end_time = time.time()
        progress.status = "completed"
        progress.completed_at = datetime.now(timezone.utc).isoformat()
        progress.current_item = None
        progress.current_item_type = None
        progress.elapsed_seconds = end_time - start_time
        progress.estimated_remaining_seconds = 0
        _update_scan_progress(scan_id, progress)

        # Count findings by severity
        critical_count = sum(1 for f in all_findings if f["finding"].get("severity") == "critical")
        high_count = sum(1 for f in all_findings if f["finding"].get("severity") == "high")
        medium_count = sum(1 for f in all_findings if f["finding"].get("severity") == "medium")
        low_count = sum(1 for f in all_findings if f["finding"].get("severity") == "low")

        # Get top issues (sorted by severity)
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
        top_issues = sorted(
            all_findings,
            key=lambda x: severity_order.get(x["finding"].get("severity", "info"), 5)
        )[:50]

        # Build summary
        summary = FullScanSummary(
            scan_id=scan_id,
            status="completed",
            started_at=progress.started_at or "",
            completed_at=progress.completed_at or "",
            duration_seconds=progress.elapsed_seconds,
            total_items=progress.total_items,
            safe_items=progress.safe_items,
            unsafe_items=progress.unsafe_items,
            skipped_items=progress.skipped_items,
            error_items=progress.error_items,
            total_findings=len(all_findings),
            critical_findings=critical_count,
            high_findings=high_count,
            medium_findings=medium_count,
            low_findings=low_count,
            by_type=by_type,
            by_ecosystem=by_ecosystem,
            top_issues=top_issues,
        )

        _save_scan_results(scan_id, summary)

        logger.info(
            f"Full security scan {scan_id} completed: "
            f"{progress.scanned_items}/{progress.total_items} items, "
            f"{progress.unsafe_items} unsafe, "
            f"{len(all_findings)} findings, "
            f"duration={progress.elapsed_seconds:.1f}s"
        )

        return summary.to_dict()

    except Exception as e:
        progress.status = "failed"
        progress.last_error = str(e)
        progress.completed_at = datetime.now(timezone.utc).isoformat()
        _update_scan_progress(scan_id, progress)

        logger.error(f"Full security scan {scan_id} failed: {e}", exc_info=True)
        raise

    finally:
        db.close()


def trigger_full_platform_scan(
    ecosystem_ids: Optional[List[int]] = None,
    include_skills: bool = True,
    include_mcp_tools: bool = True,
    include_mcp_servers: bool = True,
) -> str:
    """
    Trigger a full platform security scan.

    Returns the scan_id for tracking progress.
    """
    scan_id = f"full-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"

    full_platform_scan.delay(
        scan_id=scan_id,
        ecosystem_ids=ecosystem_ids,
        include_skills=include_skills,
        include_mcp_tools=include_mcp_tools,
        include_mcp_servers=include_mcp_servers,
    )

    logger.info(f"Triggered full platform security scan: {scan_id}")
    return scan_id


def get_full_scan_status(scan_id: str) -> Optional[Dict[str, Any]]:
    """Get the current status/progress of a full platform scan."""
    try:
        client = _get_redis_for_scan()

        # Check progress first
        progress_data = client.get(SCAN_PROGRESS_KEY.format(scan_id=scan_id))
        if progress_data:
            progress = json.loads(progress_data)
            if progress.get("status") == "completed":
                # Also get results
                results_data = client.get(SCAN_RESULTS_KEY.format(scan_id=scan_id))
                if results_data:
                    return {"status": "completed", "progress": progress, "results": json.loads(results_data)}
            return {"status": progress.get("status", "unknown"), "progress": progress}

        # Check results only
        results_data = client.get(SCAN_RESULTS_KEY.format(scan_id=scan_id))
        if results_data:
            return {"status": "completed", "results": json.loads(results_data)}

    except Exception as e:
        logger.warning(f"Failed to get scan status: {e}")

    return None


# =============================================================================
# CELERY BEAT SCHEDULE INTEGRATION
# =============================================================================

def register_security_scan_schedule():
    """
    Register security scan tasks with Celery Beat.

    This is called during Celery app initialization if the
    ENABLE_SECURITY_SCANNING environment variable is set.
    """
    return {
        "security-scan-daily": {
            "task": "security.scan_all_mcp_servers",
            "schedule": 86400.0,  # Daily (24 hours)
            "options": {"queue": "low_priority"},
        },
        "security-full-scan-weekly": {
            "task": "security.full_platform_scan",
            "schedule": 86400.0 * 7,  # Weekly
            "args": [f"weekly-{datetime.now().strftime('%Y%m%d')}"],
            "options": {"queue": "low_priority"},
        },
    }
