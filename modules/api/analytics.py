"""Analytics API Endpoints for tool call tracking and performance data."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta, timezone
from pydantic import BaseModel

from modules.database import get_db
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.analytics.tool_analytics import get_tool_analytics_service
from modules.models import User, Message, Conversation, Ecosystem, Agent, UserEcosystemMembership
from modules.log_handlers_utils import get_logger
from sqlalchemy import func
from modules.cache_manager import cache_manager
from modules.error_handler import create_safe_500_error

router = APIRouter(prefix="/analytics", tags=["analytics"])
logger = get_logger("analytics_api")

def _k(prefix: str, ecosystem_id: int, *parts: Any) -> str:
    # Always build keys after access control has been enforced.
    return cache_manager.build_key("api", "analytics", "v1", prefix, "eco", str(ecosystem_id), *[str(p) for p in parts])

class ToolUsageSummary(BaseModel):
    tool_id: str
    usage_count: int
    success_count: int
    error_count: int
    success_rate: float
    avg_response_time_ms: int
    last_used_at: Optional[datetime]

class ToolCallHistoryItem(BaseModel):
    id: int
    tool_name: str
    tool_input: Dict[str, Any]
    tool_output: str
    status: str
    timestamp: datetime
    response_time_ms: Optional[int]
    error_message: Optional[str]

@router.get("/tools/summary")
async def get_tool_performance_summary(
    ecosystem_id: Optional[int] = None,
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """Get a summary of tool performance across the platform."""
    try:
        if ecosystem_id is None:
            ecosystem_id = current_ecosystem_id
        
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)

        # Short TTL cache (read-mostly, safe staleness)
        try:
            key = _k("tools_summary", ecosystem_id, "days", days)
            cached = cache_manager.get_json(key)
            if cached is not None:
                return cached
        except Exception:
            pass
        
        analytics_service = get_tool_analytics_service(db)
        summary = analytics_service.get_tool_performance_summary(ecosystem_id, days)

        try:
            cache_manager.set_json(key, jsonable_encoder(summary), ttl=60)
        except Exception:
            pass
        
        logger.info(f"Retrieved tool performance summary for ecosystem {ecosystem_id}")
        return summary
        
    except Exception as e:
        logger.error(f"Failed to get tool performance summary: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve tool performance summary")

@router.get("/tools/usage", response_model=List[ToolUsageSummary])
async def get_tool_usage_analytics(
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    tool_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """Get detailed tool usage analytics with optional filters."""
    try:
        if ecosystem_id is None:
            ecosystem_id = current_ecosystem_id
        
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)

        try:
            key = _k(
                "tools_usage",
                ecosystem_id,
                "agent",
                agent_id if agent_id is not None else "all",
                "tool",
                tool_id if tool_id is not None else "all",
                "limit",
                limit,
            )
            cached = cache_manager.get_json(key)
            if cached is not None:
                return cached
        except Exception:
            key = None
        
        analytics_service = get_tool_analytics_service(db)
        analytics = analytics_service.get_tool_analytics(ecosystem_id, agent_id, tool_id, limit)
        
        results = []
        for record in analytics:
            success_rate = (record.success_count / record.usage_count) if record.usage_count > 0 else 0.0
            
            results.append(ToolUsageSummary(
                tool_id=record.tool_id,
                usage_count=record.usage_count,
                success_count=record.success_count,
                error_count=record.error_count,
                success_rate=round(success_rate * 100, 2),
                avg_response_time_ms=record.avg_response_time_ms or 0,
                last_used_at=record.last_used_at
            ))
        
        logger.info(f"Retrieved {len(results)} tool usage analytics records")

        try:
            if key:
                cache_manager.set_json(key, jsonable_encoder(results), ttl=60)
        except Exception:
            pass

        return results
        
    except Exception as e:
        logger.error(f"Failed to get tool usage analytics: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve tool usage analytics")

@router.get("/agents/{agent_id}/tools")
async def get_agent_tool_usage(
    agent_id: int,
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """Get tool usage patterns for a specific agent."""
    try:
        if not user.is_superuser:
            require_ecosystem_membership(user, current_ecosystem_id)
            from modules.models import Agent
            agent = db.query(Agent).filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == current_ecosystem_id
            ).first()
            if not agent:
                raise HTTPException(status_code=404, detail="Agent not found in current ecosystem")
        
        analytics_service = get_tool_analytics_service(db)
        usage_data = analytics_service.get_agent_tool_usage(agent_id, days)
        
        logger.info(f"Retrieved tool usage for agent {agent_id}")
        return usage_data
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get agent tool usage: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve agent tool usage")

@router.post("/tools/track")
async def track_tool_call(
    tool_id: str,
    agent_id: int,
    ecosystem_id: int,
    success: bool,
    response_time_ms: int,
    error_message: Optional[str] = None,
    tool_input: Optional[Dict[str, Any]] = None,
    tool_output: Optional[Dict[str, Any]] = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Track a tool call event for analytics."""
    try:
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)
        
        analytics_service = get_tool_analytics_service(db)
        analytics = analytics_service.track_tool_call(
            tool_id=tool_id,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            success=success,
            response_time_ms=response_time_ms,
            error_message=error_message,
            tool_input=tool_input,
            tool_output=tool_output
        )
        
        logger.info(f"Tracked tool call: {tool_id} by agent {agent_id}")
        return {
            "message": "Tool call tracked successfully",
            "analytics_id": analytics.id,
            "tool_id": tool_id,
            "agent_id": agent_id,
            "success": success
        }
        
    except Exception as e:
        logger.error(f"Failed to track tool call: {e}")
        raise HTTPException(status_code=500, detail="Failed to track tool call")


# ============================================================================
# Enhanced Tool Analytics Endpoints
# ============================================================================

@router.get("/tools/timeseries")
async def get_tool_usage_timeseries(
    ecosystem_id: Optional[int] = None,
    tool_id: Optional[str] = None,
    time_range: str = Query("7d", pattern="^(1d|7d|1m|3m|6m)$"),
    granularity: str = Query("hourly", pattern="^(hourly|daily)$"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Get time-series data for tool usage.
    
    Returns usage counts, success rates, and average latency over time.
    
    **Multi-Database Aware**: Routes query to ecosystem-specific database if configured.
    """
    try:
        from modules.models import MCPToolCallLog
        
        if ecosystem_id is None:
            ecosystem_id = current_ecosystem_id
        
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)

        # Short TTL cache for expensive aggregation
        try:
            key = _k(
                "tools_timeseries",
                ecosystem_id,
                "tool",
                tool_id if tool_id is not None else "all",
                "range",
                time_range,
                "gran",
                granularity,
            )
            cached = cache_manager.get_json(key)
            if cached is not None:
                return cached
        except Exception:
            key = None
        
        # Parse time range
        time_delta_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "1m": timedelta(days=30),
            "3m": timedelta(days=90),
            "6m": timedelta(days=180)
        }
        time_delta = time_delta_map.get(time_range, timedelta(days=7))
        start_date = datetime.now(timezone.utc) - time_delta
        
        # ToolUsageAnalytics was removed during MCP migration; compute analytics from MCPToolCallLog.
        # MCPToolCallLog lives in the primary database (not ecosystem DBs), so query `db` directly.
        ts_bucket = (
            func.date_trunc("day", MCPToolCallLog.timestamp)
            if granularity == "daily"
            else func.date_trunc("hour", MCPToolCallLog.timestamp)
        )

        q = db.query(
            ts_bucket.label("bucket"),
            func.count(MCPToolCallLog.id).label("usage_count"),
            func.sum(func.case((MCPToolCallLog.success == True, 1), else_=0)).label("success_count"),
            func.sum(func.case((MCPToolCallLog.success == False, 1), else_=0)).label("error_count"),
            func.avg(MCPToolCallLog.duration_ms).label("avg_latency_ms"),
        ).filter(
            MCPToolCallLog.ecosystem_id == ecosystem_id,
            MCPToolCallLog.timestamp >= start_date,
        )

        if tool_id:
            q = q.filter(MCPToolCallLog.tool_name == tool_id)

        rows = q.group_by("bucket").order_by("bucket").all()

        result = []
        for r in rows:
            usage_count = int(r.usage_count or 0)
            success_count = int(r.success_count or 0)
            error_count = int(r.error_count or 0)
            success_rate = (success_count / usage_count * 100.0) if usage_count > 0 else 0.0
            avg_latency = float(r.avg_latency_ms or 0)
            bucket_iso = r.bucket.isoformat() if getattr(r, "bucket", None) else None

            result.append({
                "timestamp": bucket_iso,
                "usage_count": usage_count,
                "success_rate": round(success_rate, 2),
                "avg_latency_ms": round(avg_latency, 2),
                "error_count": error_count,
            })
        
        response = {
            "success": True,
            "data": result,
            "metadata": {
                "time_range": time_range,
                "granularity": granularity,
                "ecosystem_id": ecosystem_id,
                "tool_id": tool_id
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        try:
            if key:
                cache_manager.set_json(key, jsonable_encoder(response), ttl=60)
        except Exception:
            pass

        return response
        
    except Exception as e:
        raise create_safe_500_error(e, "getting tool usage timeseries", logger)


@router.get("/tools/comparison")
async def get_tool_usage_comparison(
    ecosystem_id: Optional[int] = None,
    time_range: str = Query("7d", pattern="^(1d|7d|1m|3m|6m)$"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """
    Get comparative analytics for all tools.
    
    Returns rankings by usage, success rate, latency, and error count.
    
    **Multi-Database Aware**: Routes query to ecosystem-specific database if configured.
    """
    try:
        from modules.models import MCPToolCallLog
        
        if ecosystem_id is None:
            ecosystem_id = current_ecosystem_id
        
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)

        # Short TTL cache for expensive aggregation
        key = None
        try:
            key = _k("tools_comparison", ecosystem_id, "range", time_range, "limit", limit)
            cached = cache_manager.get_json(key)
            if cached is not None:
                return cached
        except Exception:
            key = None
        
        # Parse time range
        time_delta_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "1m": timedelta(days=30),
            "3m": timedelta(days=90),
            "6m": timedelta(days=180)
        }
        time_delta = time_delta_map.get(time_range, timedelta(days=7))
        start_date = datetime.now(timezone.utc) - time_delta
        
        # ToolUsageAnalytics was removed during MCP migration; compute analytics from MCPToolCallLog.
        # Use Postgres percentiles for latency to preserve response shape.
        latency = MCPToolCallLog.duration_ms
        q = db.query(
            MCPToolCallLog.tool_name.label("tool_id"),
            func.count(MCPToolCallLog.id).label("usage_count"),
            func.sum(func.case((MCPToolCallLog.success == True, 1), else_=0)).label("success_count"),
            func.sum(func.case((MCPToolCallLog.success == False, 1), else_=0)).label("error_count"),
            func.avg(latency).label("avg_latency_ms"),
            func.percentile_cont(0.5).within_group(latency).label("latency_p50"),
            func.percentile_cont(0.95).within_group(latency).label("latency_p95"),
            func.percentile_cont(0.99).within_group(latency).label("latency_p99"),
        ).filter(
            MCPToolCallLog.ecosystem_id == ecosystem_id,
            MCPToolCallLog.timestamp >= start_date,
        ).group_by(
            MCPToolCallLog.tool_name
        )

        rows = q.all()
        comparison = []
        for r in rows:
            usage_count = int(r.usage_count or 0)
            success_count = int(r.success_count or 0)
            error_count = int(r.error_count or 0)
            success_rate = (success_count / usage_count * 100.0) if usage_count > 0 else 0.0

            comparison.append({
                "tool_id": r.tool_id,
                "usage_count": usage_count,
                "success_count": success_count,
                "error_count": error_count,
                "success_rate": round(success_rate, 2),
                "latency_p50": round(float(r.latency_p50 or 0), 2),
                "latency_p95": round(float(r.latency_p95 or 0), 2),
                "latency_p99": round(float(r.latency_p99 or 0), 2),
                "avg_latency_ms": round(float(r.avg_latency_ms or 0), 2),
            })
        
        # Sort by usage count
        comparison.sort(key=lambda x: x["usage_count"], reverse=True)
        
        # Limit results
        comparison = comparison[:limit]
        
        response = {
            "success": True,
            "data": comparison,
            "metadata": {
                "time_range": time_range,
                "ecosystem_id": ecosystem_id,
                "total_tools": len(comparison)
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        try:
            if key:
                cache_manager.set_json(key, jsonable_encoder(response), ttl=60)
        except Exception:
            pass

        return response
        
    except Exception as e:
        raise create_safe_500_error(e, "getting tool usage comparison", logger)


@router.get("/conversations/{conversation_id}/tool-calls", response_model=List[ToolCallHistoryItem])
async def get_conversation_tool_calls(
    conversation_id: int,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id)
):
    """Get tool call history for a specific conversation."""
    try:
        if not user.is_superuser:
            require_ecosystem_membership(user, current_ecosystem_id)
        
        # Verify conversation belongs to user's ecosystem
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id,
            Conversation.ecosystem_id == current_ecosystem_id
        ).first()
        
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")
        
        # Get messages with tool calls for this conversation
        messages = db.query(Message).filter(
            Message.conversation_id == conversation_id,
            Message.has_tool_calls == True
        ).order_by(Message.created_at.desc()).limit(limit).all()
        
        tool_calls = []
        for message in messages:
            if message.tool_calls:
                for tool_call in message.tool_calls:
                    tool_calls.append(ToolCallHistoryItem(
                        id=message.id,
                        tool_name=tool_call.get('name', 'unknown'),
                        tool_input=tool_call.get('args', {}),
                        tool_output=tool_call.get('result', ''),
                        status=tool_call.get('status', 'completed'),
                        timestamp=message.created_at,
                        response_time_ms=tool_call.get('response_time_ms'),
                        error_message=tool_call.get('error_message')
                    ))
        
        logger.info(f"Retrieved {len(tool_calls)} tool calls for conversation {conversation_id}")
        return tool_calls
        
    except Exception as e:
        logger.error(f"Failed to get conversation tool calls: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve tool call history")


"""
Legacy cost endpoints (/api/analytics/costs/*) have been removed.

Use /api/cost-report/* for the canonical cost reporting surface (supports Unknown pricing).
"""


@router.get("/platform-stats")
async def get_platform_stats(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser)
):
    """
    Get comprehensive platform statistics including ecosystems, users, agents, conversations, and costs.
    Only accessible to superusers.
    
    Now uses PlatformDataService for unified data access.
    """
    try:
        from modules.services.platform_data_service import PlatformDataService
        
        # Use unified data service
        service = PlatformDataService(db)
        stats = service.get_all_stats(
            time_range="30d",
            include_ecosystem_breakdown=True,
            include_tasks=False,  # Not needed for this endpoint
            include_models=False,  # Not needed for this endpoint
            ecosystem_limit=50
        )
        
        # Transform to match existing API contract (for backward compatibility)
        overview = stats["overview"]
        health = stats["system_health"]
        costs = stats["costs"]
        performance = stats["performance"]
        ecosystem_breakdown = stats.get("ecosystem_breakdown", [])
        
        # Enhance ecosystem breakdown with cost data
        cost_by_ecosystem = costs["cost_by_ecosystem"]
        ecosystem_comparison = []
        for eco in ecosystem_breakdown:
            ecosystem_cost = cost_by_ecosystem.get(eco["ecosystem_name"], 0.0)
            if isinstance(ecosystem_cost, str):
                ecosystem_cost = 0.0
            
            ecosystem_comparison.append({
                "ecosystem_id": eco["ecosystem_id"],
                "ecosystem_name": eco["ecosystem_name"],
                "user_count": eco["user_count"],
                "agent_count": eco["agent_count"],
                "conversation_count": eco["conversation_count"],
                "cost": ecosystem_cost
            })
        
        # Return response matching existing API contract
        return {
            "total_ecosystems": overview["total_ecosystems"],
            "active_ecosystems": overview["active_ecosystems"],
            "total_platform_users": overview["total_users"],
            "total_platform_agents": overview["total_agents"],
            "total_platform_conversations": overview["total_conversations"],
            "total_platform_messages": overview["total_messages"],
            "total_platform_cost": costs["total_cost"],
            "system_uptime": health["uptime"],
            "average_response_time": performance["average_response_time"],
            "database_usage": performance["database_usage"],
            "storage_usage": performance["storage_usage"],
            "api_call_volume": performance["api_call_volume"],
            "cost_by_ecosystem": costs["cost_by_ecosystem"],
            "cost_by_provider": costs["cost_by_provider"],
            "ecosystem_comparison": ecosystem_comparison
        }
        
    except Exception as e:
        logger.error(f"Failed to get platform stats: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve platform statistics")


@router.get("/ecosystems/{ecosystem_id}/agent-performance")
async def get_ecosystem_agent_performance(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get agent performance metrics for a specific ecosystem.
    Returns conversation counts, message counts, and performance data for all agents.
    """
    # Verify ecosystem access
    require_ecosystem_membership(db, user, ecosystem_id)
    
    try:
        # Get all agents in the ecosystem
        agents = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()
        
        agent_performance = []
        for agent in agents:
            # Get conversation count
            conversation_count = db.query(Conversation).filter(
                Conversation.agent_id == agent.id
            ).count()
            
            # Get message count
            message_count = db.query(Message).join(Conversation).filter(
                Conversation.agent_id == agent.id
            ).count()
            
            # Calculate average response time (if available)
            avg_response_time = db.query(func.avg(Message.response_time_ms)).join(Conversation).filter(
                Conversation.agent_id == agent.id,
                Message.response_time_ms.isnot(None)
            ).scalar()
            
            # Calculate total cost (placeholder - would need actual cost tracking)
            total_cost = 0.0
            
            agent_performance.append({
                "agent_id": agent.id,
                "agent_name": agent.name,
                "conversation_count": conversation_count,
                "message_count": message_count,
                "avg_response_time": float(avg_response_time) if avg_response_time else None,
                "total_cost": total_cost
            })
        
        # Sort by conversation count descending
        agent_performance.sort(key=lambda x: x["conversation_count"], reverse=True)
        
        return {
            "agent_performance": agent_performance,
            "calculated_at": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"Failed to get agent performance for ecosystem {ecosystem_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve agent performance data")


@router.get("/ecosystems/{ecosystem_id}/user-engagement")
async def get_ecosystem_user_engagement(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get user engagement metrics for a specific ecosystem.
    Returns user counts, conversation activity, and engagement rates.
    """
    # Verify ecosystem access
    require_ecosystem_membership(db, user, ecosystem_id)
    
    try:
        # Get total users in ecosystem
        total_users = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).count()
        
        # Get active users in last 24 hours (users who created conversations or messages)
        twenty_four_hours_ago = datetime.now() - timedelta(hours=24)
        
        active_user_ids = set()
        
        # Users who created conversations
        active_conversation_users = db.query(Conversation.user_id).filter(
            Conversation.ecosystem_id == ecosystem_id,
            Conversation.created_at >= twenty_four_hours_ago,
            Conversation.user_id.isnot(None)
        ).distinct().all()
        active_user_ids.update([user_id[0] for user_id in active_conversation_users if user_id[0]])
        
        # Users who created messages
        active_message_users = db.query(Message.user_id).join(Conversation).filter(
            Conversation.ecosystem_id == ecosystem_id,
            Message.created_at >= twenty_four_hours_ago,
            Message.user_id.isnot(None)
        ).distinct().all()
        active_user_ids.update([user_id[0] for user_id in active_message_users if user_id[0]])
        
        active_users_24h = len(active_user_ids)
        
        # Get total conversations
        total_conversations = db.query(Conversation).filter(
            Conversation.ecosystem_id == ecosystem_id
        ).count()
        
        # Get recent conversations (last 24 hours)
        recent_conversations_24h = db.query(Conversation).filter(
            Conversation.ecosystem_id == ecosystem_id,
            Conversation.created_at >= twenty_four_hours_ago
        ).count()
        
        # Calculate engagement rate
        engagement_rate = (active_users_24h / total_users * 100) if total_users > 0 else 0.0
        
        return {
            "total_users": total_users,
            "active_users_24h": active_users_24h,
            "total_conversations": total_conversations,
            "recent_conversations_24h": recent_conversations_24h,
            "engagement_rate": round(engagement_rate, 2),
            "calculated_at": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"Failed to get user engagement for ecosystem {ecosystem_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve user engagement data")
