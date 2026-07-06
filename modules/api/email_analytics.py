"""
Email Analytics API Endpoints

Provides analytics and statistics for email system including
email providers, agent email addresses, and email conversations.

Uses EmailDataService for consistent data access.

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
from modules.services.email_data_service import EmailDataService
from modules.log_handlers_utils import get_logger
from modules.error_handler import create_safe_500_error

logger = get_logger("api.email_analytics")
router = APIRouter(prefix="/api/email", tags=["email-analytics"])


@router.get("/stats")
async def get_email_stats(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID. If not provided, returns platform-wide stats."),
    time_range: str = Query("7d", pattern="^(1d|7d|30d|90d)$"),
    include_providers: bool = Query(True, description="Include provider details"),
    include_agents: bool = Query(True, description="Include email agent details"),
    include_configuration: bool = Query(True, description="Include configuration status"),
    agent_limit: int = Query(10, ge=1, le=100, description="Max agents to return"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get comprehensive email system statistics.
    
    **New in v0.32.4**: Unified endpoint for all email analytics.
    
    Returns:
    - Provider overview (provider counts, types: SMTP/SendGrid/SES/Mailgun/Postmark)
    - Agent email mapping (agents with email addresses configured)
    - Conversation stats (email conversations, messages)
    - Activity from logs (estimated send/receive counts)
    - Optional: Provider details (per-provider info, capabilities)
    - Optional: Email agents (agents with most email activity)
    - Optional: Configuration status (integration readiness)
    
    **Note**: Email analytics currently rely on logs and conversation data.
    Future enhancement: dedicated EmailAnalytics table for detailed tracking.
    
    **Multi-Database Aware**: Automatically routes to correct database.
    **Supports**: Platform-wide (superuser) and ecosystem-specific queries.
    """
    try:
        # Check ecosystem access if specified
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        # Create service
        service = EmailDataService(db, ecosystem_id=ecosystem_id)
        
        # Get comprehensive stats
        stats = service.get_all_stats(
            time_range=time_range,
            include_providers=include_providers,
            include_agents=include_agents,
            include_configuration=include_configuration,
            agent_limit=agent_limit
        )
        
        return {
            "success": True,
            "data": stats,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting email stats", logger)


@router.get("/providers")
async def get_email_providers(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get detailed information about email providers.
    
    Returns providers with configuration status and capabilities.
    
    **New in v0.32.4**
    """
    try:
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        service = EmailDataService(db, ecosystem_id=ecosystem_id)
        providers = service.get_provider_details()
        
        return {
            "success": True,
            "data": providers,
            "total": len(providers),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting email providers", logger)


@router.get("/agents")
async def get_email_agents(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get agents with email addresses and activity.
    
    Returns agents with most email conversations.
    
    **New in v0.32.4**
    """
    try:
        if ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership(db, current_user, ecosystem_id)
        
        service = EmailDataService(db, ecosystem_id=ecosystem_id)
        agents = service.get_email_agents(limit)
        
        return {
            "success": True,
            "data": agents,
            "total": len(agents),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting email agents", logger)


@router.get("/configuration")
async def get_email_configuration_status(
    ecosystem_id: int = Query(..., description="Ecosystem ID to check configuration for"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Get email configuration completeness status.
    
    Returns whether email integration is ready (providers configured, agents have emails).
    
    **New in v0.32.4**
    """
    try:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        require_ecosystem_membership(db, current_user, ecosystem_id)
        
        service = EmailDataService(db, ecosystem_id=ecosystem_id)
        config_status = service.get_email_configuration_status()
        
        return {
            "success": True,
            "data": config_status,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "getting email configuration status", logger)

