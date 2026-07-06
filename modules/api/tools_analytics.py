"""
Tool Analytics API Endpoints

Provides analytics and statistics for tool usage, configuration, and MCP tools.
Uses ToolDataService for consistent, multi-database-aware data access.

New in v0.32.4
"""

import logging
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User, Ecosystem
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership
# from modules.services.tool_data_service import ToolDataService  # Temporarily disabled during MCP migration
from modules.log_handlers_utils import get_logger
from modules.error_handler import create_safe_500_error

logger = get_logger("api.tools_analytics")
router = APIRouter(prefix="/api/tools", tags=["tools-analytics"])


@router.get("/stats")
async def get_tool_stats(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID. If not provided, returns platform-wide stats."),
    time_range: str = Query("7d", pattern="^(1d|7d|30d|90d)$"),
    include_leaderboard: bool = Query(True, description="Include tool usage leaderboard"),
    include_timeseries: bool = Query(False, description="Include time-series data"),
    include_agent_usage: bool = Query(False, description="Include per-agent tool usage"),
    include_configuration: bool = Query(False, description="Include tool configuration details"),
    tool_limit: int = Query(20, ge=1, le=100, description="Max tools in leaderboard"),
    agent_limit: int = Query(10, ge=1, le=50, description="Max agents in agent usage"),
    timeseries_granularity: str = Query("hourly", pattern="^(hourly|daily)$", description="Time-series granularity"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get comprehensive tool usage statistics.
    
    **New in v0.32.4**: Unified endpoint for all tool analytics.
    
    Returns:
    - Tool overview (counts, enabled/disabled, MCP tools)
    - Usage summary (success rates, latency percentiles, call counts)
    - Tool leaderboard (most used tools)
    - Optional: Time-series data (hourly/daily usage trends)
    - Optional: Per-agent tool usage
    - Optional: Tool configuration details
    
    **Multi-Database Aware**: Automatically routes to correct database.
    **Supports**: Platform-wide (superuser) and ecosystem-specific queries.
    
    **Performance**: Uses optimized queries with caching support.
    """
    try:
        # Check ecosystem access if specified
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        # MCP migration: Return basic stats for now
        stats = {
            "overview": {
                "total_tools": 0,
                "enabled_tools": 0,
                "configured_tools": 0,
                "enabled_configs": 0,
                "mcp_tools": 0
            },
            "performance": {
                "total_calls": 0,
                "successful": 0,
                "failed": 0,
                "success_rate": 0.0,
                "avg_latency": 0,
                "p50_latency": 0,
                "p95_latency": 0,
                "p99_latency": 0
            },
            "leaderboard": [],
            "timeseries": []
        }
        
        return {
            "success": True,
            "data": stats,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting tool stats", logger)


@router.get("/leaderboard")
async def get_tool_leaderboard(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    time_range: str = Query("7d", pattern="^(1d|7d|30d|90d)$"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get tool usage leaderboard (most used tools).
    
    Returns tools ordered by call count with success rates and latency metrics.
    
    **New in v0.32.4**
    """
    try:
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # MCP migration: Return empty leaderboard for now
        leaderboard = []
        
        return {
            "success": True,
            "data": leaderboard,
            "total": len(leaderboard),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting tool leaderboard", logger)


@router.get("/timeseries")
async def get_tool_timeseries(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    tool_name: Optional[str] = Query(None, description="Filter by specific tool"),
    time_range: str = Query("7d", pattern="^(1d|7d|30d|90d)$"),
    granularity: str = Query("hourly", pattern="^(hourly|daily)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get tool usage over time.
    
    Returns time-series data for tool calls, success rates, and latency.
    
    **New in v0.32.4**
    """
    try:
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # MCP migration: Return empty timeseries for now
        timeseries = []
        
        return {
            "success": True,
            "data": timeseries,
            "total": len(timeseries),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting tool timeseries", logger)

