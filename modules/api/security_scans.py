"""
Security Scan API Endpoints

Provides REST API endpoints for managing MCP security scans.

Endpoints:
- GET /security/scans - List scan results
- POST /security/scans/trigger - Trigger a new scan
- GET /security/scans/summary - Get scan summary statistics
- GET /security/scans/{id} - Get specific scan result
- GET /security/status - Get scanner status
"""

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.database import get_db
from modules.models import SkillScanResult, User

router = APIRouter(prefix="/security", tags=["security"])


# =============================================================================
# SCHEMAS
# =============================================================================

class ScanFindingResponse(BaseModel):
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


class ScanResultResponse(BaseModel):
    """Response schema for a scan result."""
    id: int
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
    findings: List[ScanFindingResponse] = Field(default_factory=list)
    scan_duration_ms: Optional[float] = None
    scanner_version: Optional[str] = None
    scanned_at: datetime
    scan_metadata: Optional[dict] = None

    class Config:
        from_attributes = True


class ScanListResponse(BaseModel):
    """Response for listing scans."""
    items: List[ScanResultResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


class ScanSummaryResponse(BaseModel):
    """Summary of scan results."""
    total_scans: int
    safe_count: int
    unsafe_count: int
    total_findings: int
    critical_findings: int
    high_findings: int
    servers_scanned: int
    tools_scanned: int
    by_target_type: dict
    scanner_available: bool
    scanner_version: Optional[str] = None


class ScannerStatusResponse(BaseModel):
    """Status of the scanner service."""
    available: bool
    version: Optional[str] = None
    last_scan_at: Optional[datetime] = None
    total_scans_24h: int = 0
    findings_24h: int = 0


class TriggerScanRequest(BaseModel):
    """Request to trigger a new scan."""
    ecosystem_id: Optional[int] = Field(None, description="Ecosystem to scan")
    server_ids: Optional[List[int]] = Field(None, description="Specific servers to scan")
    scan_all: bool = Field(True, description="Scan all servers if no server_ids provided")


class TriggerScanResponse(BaseModel):
    """Response for triggering a scan."""
    task_id: str
    message: str
    servers_to_scan: int


class FullScanRequest(BaseModel):
    """Request to trigger a full platform security scan."""
    ecosystem_ids: Optional[List[int]] = Field(None, description="Ecosystems to scan (all if not specified)")
    include_skills: bool = Field(True, description="Include Skills in the scan")
    include_mcp_tools: bool = Field(True, description="Include MCP tools in the scan")
    include_mcp_servers: bool = Field(True, description="Include MCP servers in the scan")
    batch_size: int = Field(50, ge=1, le=500, description="Items to process per batch")
    delay_between_batches_ms: int = Field(100, ge=0, le=5000, description="Delay between batches (ms)")


class FullScanProgressResponse(BaseModel):
    """Progress of a running full platform scan."""
    scan_id: str
    status: str  # pending, running, completed, failed
    started_at: Optional[str] = None
    completed_at: Optional[str] = None

    # Counts
    total_items: int = 0
    scanned_items: int = 0
    safe_items: int = 0
    unsafe_items: int = 0
    skipped_items: int = 0
    error_items: int = 0
    percent_complete: float = 0.0

    # Current item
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

    # Errors
    last_error: Optional[str] = None
    error_count: int = 0


class FullScanSummaryResponse(BaseModel):
    """Summary of a completed full platform scan."""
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

    # Breakdowns
    by_type: dict = Field(default_factory=dict)
    by_ecosystem: dict = Field(default_factory=dict)

    # Top issues
    top_issues: List[dict] = Field(default_factory=list)


class FullScanStatusResponse(BaseModel):
    """Combined status response for a full platform scan."""
    status: str
    progress: Optional[FullScanProgressResponse] = None
    results: Optional[FullScanSummaryResponse] = None


# =============================================================================
# ENDPOINTS
# =============================================================================

@router.get("/status", response_model=ScannerStatusResponse)
async def get_scanner_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get the status of the security scanner service.

    Returns whether the scanner is available, its version, and recent activity.
    """
    from modules.security.skill_scanner import get_scanner_service

    scanner = get_scanner_service(db)

    # Get recent scan stats
    since_24h = datetime.now(timezone.utc) - timedelta(hours=24)

    total_scans_24h = db.query(func.count(SkillScanResult.id)).filter(
        SkillScanResult.scanned_at >= since_24h
    ).scalar() or 0

    findings_24h = db.query(func.sum(SkillScanResult.finding_count)).filter(
        SkillScanResult.scanned_at >= since_24h
    ).scalar() or 0

    last_scan = db.query(SkillScanResult).order_by(
        desc(SkillScanResult.scanned_at)
    ).first()

    return ScannerStatusResponse(
        available=scanner.is_available,
        version=scanner.version,
        last_scan_at=last_scan.scanned_at if last_scan else None,
        total_scans_24h=total_scans_24h,
        findings_24h=int(findings_24h),
    )


@router.get("/scans", response_model=ScanListResponse)
async def list_scans(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem"),
    target_type: Optional[str] = Query(None, description="Filter by target type"),
    is_safe: Optional[bool] = Query(None, description="Filter by safety status"),
    since_hours: int = Query(24, description="Only show scans from last N hours"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    List security scan results.

    Supports filtering by ecosystem, target type, and safety status.
    """
    if ecosystem_id is None and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Platform security scans require superuser privileges")
    if ecosystem_id is not None:
        require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    since = datetime.now(timezone.utc) - timedelta(hours=since_hours)

    query = db.query(SkillScanResult).filter(
        SkillScanResult.scanned_at >= since
    )

    if ecosystem_id:
        query = query.filter(SkillScanResult.ecosystem_id == ecosystem_id)

    if target_type:
        query = query.filter(SkillScanResult.target_type == target_type)

    if is_safe is not None:
        query = query.filter(SkillScanResult.is_safe == is_safe)

    # Get total count
    total = query.count()

    # Apply pagination
    offset = (page - 1) * page_size
    results = query.order_by(desc(SkillScanResult.scanned_at)).offset(offset).limit(page_size).all()

    items = [
        ScanResultResponse(
            id=r.id,
            ecosystem_id=r.ecosystem_id,
            mcp_server_id=r.mcp_server_id,
            conversation_id=r.conversation_id,
            target_type=r.target_type,
            target_id=r.target_id,
            is_safe=r.is_safe,
            highest_severity=r.highest_severity,
            finding_count=r.finding_count,
            critical_count=r.critical_count,
            high_count=r.high_count,
            findings=[ScanFindingResponse(**f) for f in (r.findings or [])],
            scan_duration_ms=r.scan_duration_ms,
            scanner_version=r.scanner_version,
            scanned_at=r.scanned_at,
            scan_metadata=r.scan_metadata,
        )
        for r in results
    ]

    return ScanListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_more=offset + len(results) < total,
    )


@router.get("/scans/summary", response_model=ScanSummaryResponse)
async def get_scan_summary(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem"),
    since_hours: int = Query(24, description="Summarize scans from last N hours"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get summary statistics for security scans.

    Returns aggregated counts of scans, findings, and safety status.
    """
    if ecosystem_id is None and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Platform security scan summary requires superuser privileges")
    if ecosystem_id is not None:
        require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    from modules.security.skill_scanner import get_scanner_service

    scanner = get_scanner_service(db)
    since = datetime.now(timezone.utc) - timedelta(hours=since_hours)

    query = db.query(SkillScanResult).filter(
        SkillScanResult.scanned_at >= since
    )

    if ecosystem_id:
        query = query.filter(SkillScanResult.ecosystem_id == ecosystem_id)

    results = query.all()

    # Aggregate stats
    total_scans = len(results)
    safe_count = sum(1 for r in results if r.is_safe)
    unsafe_count = total_scans - safe_count
    total_findings = sum(r.finding_count for r in results)
    critical_findings = sum(r.critical_count for r in results)
    high_findings = sum(r.high_count for r in results)

    # Group by target type
    by_target_type = {}
    for r in results:
        if r.target_type not in by_target_type:
            by_target_type[r.target_type] = {
                "count": 0,
                "safe": 0,
                "unsafe": 0,
                "findings": 0,
            }
        by_target_type[r.target_type]["count"] += 1
        if r.is_safe:
            by_target_type[r.target_type]["safe"] += 1
        else:
            by_target_type[r.target_type]["unsafe"] += 1
        by_target_type[r.target_type]["findings"] += r.finding_count

    # Count distinct servers and tools
    servers_scanned = len(set(r.mcp_server_id for r in results if r.mcp_server_id))
    tools_scanned = sum(1 for r in results if r.target_type == "tool_schema")

    return ScanSummaryResponse(
        total_scans=total_scans,
        safe_count=safe_count,
        unsafe_count=unsafe_count,
        total_findings=total_findings,
        critical_findings=critical_findings,
        high_findings=high_findings,
        servers_scanned=servers_scanned,
        tools_scanned=tools_scanned,
        by_target_type=by_target_type,
        scanner_available=scanner.is_available,
        scanner_version=scanner.version,
    )


@router.get("/scans/{scan_id}", response_model=ScanResultResponse)
async def get_scan(
    scan_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get a specific scan result by ID.
    """
    result = db.query(SkillScanResult).filter(
        SkillScanResult.id == scan_id
    ).first()

    if not result:
        raise HTTPException(status_code=404, detail="Scan result not found")
    require_ecosystem_membership_or_superuser(db, current_user, int(result.ecosystem_id))

    return ScanResultResponse(
        id=result.id,
        ecosystem_id=result.ecosystem_id,
        mcp_server_id=result.mcp_server_id,
        conversation_id=result.conversation_id,
        target_type=result.target_type,
        target_id=result.target_id,
        is_safe=result.is_safe,
        highest_severity=result.highest_severity,
        finding_count=result.finding_count,
        critical_count=result.critical_count,
        high_count=result.high_count,
        findings=[ScanFindingResponse(**f) for f in (result.findings or [])],
        scan_duration_ms=result.scan_duration_ms,
        scanner_version=result.scanner_version,
        scanned_at=result.scanned_at,
        scan_metadata=result.scan_metadata,
    )


@router.post("/scans/trigger", response_model=TriggerScanResponse)
async def trigger_scan(
    request: TriggerScanRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser),
):
    """
    Trigger a new security scan.

    This endpoint requires superuser privileges. It queues a background task
    to scan all or specific MCP servers.
    """
    from modules.tasks.security_scan_tasks import scan_all_mcp_servers, scan_mcp_server
    from modules.models import MCPServerInstance

    if request.server_ids:
        # Scan specific servers
        for server_id in request.server_ids:
            scan_mcp_server.delay(
                server_id=server_id,
                ecosystem_id=request.ecosystem_id,
            )

        return TriggerScanResponse(
            task_id="multiple",
            message=f"Triggered scan for {len(request.server_ids)} server(s)",
            servers_to_scan=len(request.server_ids),
        )
    else:
        # Scan all servers
        task = scan_all_mcp_servers.delay(
            ecosystem_id=request.ecosystem_id,
            force_rescan=True,
        )

        # Count servers that will be scanned
        query = db.query(func.count(MCPServerInstance.id)).filter(
            MCPServerInstance.enabled == True  # noqa: E712
        )
        if request.ecosystem_id:
            from sqlalchemy import or_
            query = query.filter(
                or_(
                    MCPServerInstance.ecosystem_id == request.ecosystem_id,
                    MCPServerInstance.ecosystem_id == None,
                )
            )
        server_count = query.scalar() or 0

        return TriggerScanResponse(
            task_id=task.id,
            message=f"Triggered full security scan",
            servers_to_scan=server_count,
        )


# =============================================================================
# FULL PLATFORM SCAN ENDPOINTS
# =============================================================================

@router.post("/full-scan/trigger", response_model=dict)
async def trigger_full_platform_scan(
    request: FullScanRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser),
):
    """
    Trigger a comprehensive full platform security scan.

    This is a long-running task that scans ALL skills, MCP tools, and MCP servers
    across the platform. Progress can be monitored via the /full-scan/{scan_id} endpoint.

    Requires superuser privileges. Designed for periodic security audits.
    """
    from modules.tasks.security_scan_tasks import trigger_full_platform_scan as trigger_scan

    scan_id = trigger_scan(
        ecosystem_ids=request.ecosystem_ids,
        include_skills=request.include_skills,
        include_mcp_tools=request.include_mcp_tools,
        include_mcp_servers=request.include_mcp_servers,
    )

    return {
        "scan_id": scan_id,
        "message": "Full platform security scan triggered",
        "status": "pending",
        "monitor_url": f"/api/security/full-scan/{scan_id}",
    }


@router.get("/full-scan/{scan_id}", response_model=FullScanStatusResponse)
async def get_full_scan_status(
    scan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get the status/progress of a full platform security scan.

    Returns current progress if the scan is running, or full results if completed.
    """
    from modules.tasks.security_scan_tasks import get_full_scan_status as get_status

    status_data = get_status(scan_id)

    if not status_data:
        raise HTTPException(
            status_code=404,
            detail=f"Scan '{scan_id}' not found or expired"
        )

    status = status_data.get("status", "unknown")

    progress = None
    results = None

    if "progress" in status_data:
        prog = status_data["progress"]
        # Calculate percent complete
        total = prog.get("total_items", 0)
        scanned = prog.get("scanned_items", 0)
        percent = (scanned / total * 100) if total > 0 else 0.0

        progress = FullScanProgressResponse(
            scan_id=prog.get("scan_id", scan_id),
            status=prog.get("status", status),
            started_at=prog.get("started_at"),
            completed_at=prog.get("completed_at"),
            total_items=total,
            scanned_items=scanned,
            safe_items=prog.get("safe_items", 0),
            unsafe_items=prog.get("unsafe_items", 0),
            skipped_items=prog.get("skipped_items", 0),
            error_items=prog.get("error_items", 0),
            percent_complete=percent,
            current_item=prog.get("current_item"),
            current_item_type=prog.get("current_item_type"),
            skills_total=prog.get("skills_total", 0),
            skills_scanned=prog.get("skills_scanned", 0),
            mcp_tools_total=prog.get("mcp_tools_total", 0),
            mcp_tools_scanned=prog.get("mcp_tools_scanned", 0),
            mcp_servers_total=prog.get("mcp_servers_total", 0),
            mcp_servers_scanned=prog.get("mcp_servers_scanned", 0),
            elapsed_seconds=prog.get("elapsed_seconds", 0.0),
            estimated_remaining_seconds=prog.get("estimated_remaining_seconds", 0.0),
            items_per_second=prog.get("items_per_second", 0.0),
            last_error=prog.get("last_error"),
            error_count=prog.get("error_count", 0),
        )

    if "results" in status_data:
        res = status_data["results"]
        results = FullScanSummaryResponse(
            scan_id=res.get("scan_id", scan_id),
            status=res.get("status", "completed"),
            started_at=res.get("started_at", ""),
            completed_at=res.get("completed_at", ""),
            duration_seconds=res.get("duration_seconds", 0.0),
            total_items=res.get("total_items", 0),
            safe_items=res.get("safe_items", 0),
            unsafe_items=res.get("unsafe_items", 0),
            skipped_items=res.get("skipped_items", 0),
            error_items=res.get("error_items", 0),
            total_findings=res.get("total_findings", 0),
            critical_findings=res.get("critical_findings", 0),
            high_findings=res.get("high_findings", 0),
            medium_findings=res.get("medium_findings", 0),
            low_findings=res.get("low_findings", 0),
            by_type=res.get("by_type", {}),
            by_ecosystem=res.get("by_ecosystem", {}),
            top_issues=res.get("top_issues", [])[:20],  # Limit to 20 in API response
        )

    return FullScanStatusResponse(
        status=status,
        progress=progress,
        results=results,
    )


@router.get("/full-scan/recent", response_model=List[dict])
async def list_recent_full_scans(
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    List recent full platform security scans.

    Returns scan IDs and their status for quick overview.
    """
    import redis
    from modules.tasks.security_scan_tasks import (
        SCAN_PROGRESS_KEY, SCAN_RESULTS_KEY, _get_redis_for_scan
    )
    import json

    try:
        client = _get_redis_for_scan()

        # Scan for progress keys
        progress_keys = list(client.scan_iter(match="security_scan:progress:*", count=100))
        results_keys = list(client.scan_iter(match="security_scan:results:*", count=100))

        # Collect unique scan IDs
        scan_ids = set()
        for key in progress_keys + results_keys:
            key_str = key.decode() if isinstance(key, bytes) else key
            parts = key_str.split(":")
            if len(parts) >= 3:
                scan_ids.add(parts[2])

        # Get info for each scan
        scans = []
        for scan_id in list(scan_ids)[:limit]:
            progress_data = client.get(SCAN_PROGRESS_KEY.format(scan_id=scan_id))
            results_data = client.get(SCAN_RESULTS_KEY.format(scan_id=scan_id))

            info = {"scan_id": scan_id}

            if progress_data:
                prog = json.loads(progress_data)
                info["status"] = prog.get("status", "unknown")
                info["started_at"] = prog.get("started_at")
                info["total_items"] = prog.get("total_items", 0)
                info["scanned_items"] = prog.get("scanned_items", 0)
                if info["total_items"] > 0:
                    info["percent_complete"] = round(
                        info["scanned_items"] / info["total_items"] * 100, 1
                    )
                else:
                    info["percent_complete"] = 0

            if results_data:
                res = json.loads(results_data)
                info["status"] = "completed"
                info["completed_at"] = res.get("completed_at")
                info["duration_seconds"] = res.get("duration_seconds")
                info["unsafe_items"] = res.get("unsafe_items", 0)
                info["total_findings"] = res.get("total_findings", 0)
                info["critical_findings"] = res.get("critical_findings", 0)

            scans.append(info)

        # Sort by started_at descending
        scans.sort(key=lambda x: x.get("started_at", ""), reverse=True)

        return scans[:limit]

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Failed to list recent scans"
        )


@router.get("/scans/unsafe", response_model=List[ScanResultResponse])
async def list_unsafe_scans(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem"),
    min_severity: str = Query("high", description="Minimum severity (low, medium, high, critical)"),
    since_hours: int = Query(168, description="Only show scans from last N hours (default: 1 week)"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    List unsafe scan results that need attention.

    Returns scan results with high or critical findings, sorted by severity.
    """
    if ecosystem_id is None and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Platform unsafe scan view requires superuser privileges")
    if ecosystem_id is not None:
        require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    since = datetime.now(timezone.utc) - timedelta(hours=since_hours)

    severity_order = ["info", "low", "medium", "high", "critical"]
    min_idx = severity_order.index(min_severity.lower()) if min_severity.lower() in severity_order else 3

    query = db.query(SkillScanResult).filter(
        SkillScanResult.scanned_at >= since,
        SkillScanResult.is_safe == False,  # noqa: E712
    )

    if ecosystem_id:
        query = query.filter(SkillScanResult.ecosystem_id == ecosystem_id)

    # Filter by minimum severity
    if min_severity.lower() == "critical":
        query = query.filter(SkillScanResult.critical_count > 0)
    elif min_severity.lower() == "high":
        query = query.filter(
            (SkillScanResult.critical_count > 0) | (SkillScanResult.high_count > 0)
        )

    # Order by severity (critical first, then high count)
    results = query.order_by(
        desc(SkillScanResult.critical_count),
        desc(SkillScanResult.high_count),
        desc(SkillScanResult.scanned_at),
    ).limit(limit).all()

    return [
        ScanResultResponse(
            id=r.id,
            ecosystem_id=r.ecosystem_id,
            mcp_server_id=r.mcp_server_id,
            conversation_id=r.conversation_id,
            target_type=r.target_type,
            target_id=r.target_id,
            is_safe=r.is_safe,
            highest_severity=r.highest_severity,
            finding_count=r.finding_count,
            critical_count=r.critical_count,
            high_count=r.high_count,
            findings=[ScanFindingResponse(**f) for f in (r.findings or [])],
            scan_duration_ms=r.scan_duration_ms,
            scanner_version=r.scanner_version,
            scanned_at=r.scanned_at,
            scan_metadata=r.scan_metadata,
        )
        for r in results
    ]
