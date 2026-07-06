"""
Dashboard API

Endpoints for pre-computed dashboard snapshots.
Replaces 13+ individual dashboard API calls with a single optimized endpoint.

Performance improvement: 5-10ms response time (vs 500-2000ms for 13+ calls).
"""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.models import User, UserEcosystemMembership
from modules.services.dashboard_snapshot_service import DashboardSnapshotService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/snapshot")
async def get_dashboard_snapshot(
    scope: str = Query("platform", pattern="^(platform|ecosystem)$", description="Snapshot scope: 'platform' or 'ecosystem'"),
    ecosystem_id: Optional[int] = Query(None, description="Required if scope='ecosystem'"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get the latest pre-computed dashboard snapshot.
    
    **Performance**: Returns in 5-10ms (single DB query) vs 500-2000ms for 13+ API calls.
    
    **Scope**:
    - `platform`: Complete platform statistics (superuser only)
    - `ecosystem`: Ecosystem-specific statistics (requires ecosystem_id)
    
    **Returns**: Complete dashboard data including:
    - Platform/Ecosystem stats
    - System metrics (CPU, memory, disk)
    - Workflow analytics
    - Tool analytics
    - RAG analytics
    - Storage analytics
    - Email analytics
    - Leaderboards (popular agents, expensive conversations)
    
    **Snapshot Age**: Data is updated every 30 minutes by scheduled task
    (`dashboard-snapshot-every-30-minutes` in `modules/celery_app.py`).
    
    **Example**:
    ```
    GET /api/dashboard/snapshot?scope=platform
    GET /api/dashboard/snapshot?scope=ecosystem&ecosystem_id=2
    ```
    
    **Response**:
    ```json
    {
      "success": true,
      "data": {
        "scopeType": "platform",
        "ecosystemId": null,
        "snapshotAt": "2025-11-08T23:45:00Z",
        "generationTimeMs": 3250,
        "platform": {
          "stats": {...},
          "comprehensive_metrics": {...},
          "workflow_stats": {...},
          "tool_stats": {...},
          ...
        }
      },
      "timestamp": "2025-11-08T23:47:15Z"
    }
    ```
    """
    try:
        # ============================================
        # PERMISSION CHECKS
        # ============================================
        
        # Platform scope requires superuser
        if scope == "platform" and not user.is_superuser:
            raise HTTPException(
                status_code=403,
                detail="Platform dashboard requires superuser privileges"
            )
        
        # Ecosystem scope requires ecosystem_id
        if scope == "ecosystem" and not ecosystem_id:
            raise HTTPException(
                status_code=400,
                detail="ecosystem_id parameter is required when scope='ecosystem'"
            )
        
        # Verify user has access to the specified ecosystem
        if not user.is_superuser:
            membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == user.id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
            ).first()

            if not membership:
                raise HTTPException(
                    status_code=403,
                    detail="You do not have access to this ecosystem"
                )
        
        # ============================================
        # RETRIEVE SNAPSHOT
        # ============================================
        
        service = DashboardSnapshotService(db)
        snapshot = service.get_latest_snapshot(scope=scope, ecosystem_id=ecosystem_id)
        
        if not snapshot:
            # No snapshot exists yet (system just started, or generation task not run)
            raise HTTPException(
                status_code=404,
                detail=(
                    f"No {scope} dashboard snapshot available yet. "
                    "Dashboard snapshots are generated every 10 minutes by a scheduled task. "
                    "Please try again in a few moments."
                )
            )
        
        # ============================================
        # RETURN SNAPSHOT DATA
        # ============================================
        
        # Calculate snapshot age (for debugging/monitoring)
        snapshot_age_seconds = (datetime.now(timezone.utc) - snapshot.snapshot_at).total_seconds()
        
        logger.info(
            f"Returning {scope} dashboard snapshot: "
            f"ID={snapshot.id}, "
            f"age={snapshot_age_seconds:.0f}s, "
            f"generation_time={snapshot.generation_time_ms}ms"
        )
        
        # Format response to match frontend expectations
        response_data = {
            "scopeType": snapshot.scope,
            "ecosystemId": snapshot.ecosystem_id,
            "snapshotAt": snapshot.snapshot_at.isoformat(),
            "generationTimeMs": snapshot.generation_time_ms,
            "snapshotAgeSeconds": int(snapshot_age_seconds)
        }
        
        # Add dashboard data under the scope key
        if snapshot.scope == "platform":
            response_data["platform"] = snapshot.dashboard_data
        else:
            response_data["ecosystem"] = snapshot.dashboard_data
        
        return {
            "success": True,
            "data": response_data,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    
    except HTTPException:
        # Re-raise HTTP exceptions (permission denied, not found, etc.)
        raise
    except Exception as e:
        logger.error(f"Error retrieving dashboard snapshot: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve dashboard snapshot"
        )


@router.post("/snapshot/generate")
async def trigger_snapshot_generation(
    scope: Optional[str] = Query(None, pattern="^(platform|ecosystem|all)$"),
    ecosystem_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Manually trigger dashboard snapshot generation.
    
    **Requires superuser privileges.**
    
    Useful for:
    - Testing snapshot generation
    - Forcing immediate update after major data changes
    - Initial setup/debugging
    
    **Scope**:
    - `platform`: Generate platform snapshot only
    - `ecosystem`: Generate specific ecosystem snapshot (requires ecosystem_id)
    - `all`: Generate platform + all ecosystem snapshots (default)
    
    **Note**: Snapshot generation can take 1-5 seconds depending on data volume.
    
    **Example**:
    ```
    POST /api/dashboard/snapshot/generate?scope=all
    POST /api/dashboard/snapshot/generate?scope=ecosystem&ecosystem_id=2
    ```
    """
    # Require superuser
    if not user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Snapshot generation requires superuser privileges"
        )
    
    try:
        from modules.models import Ecosystem
        
        service = DashboardSnapshotService(db)
        results = {"generated": [], "errors": []}
        
        # Generate platform snapshot
        if scope in [None, "all", "platform"]:
            try:
                logger.info("Manual trigger: Generating platform snapshot...")
                platform_data = service.generate_platform_snapshot()
                platform_snapshot = service.save_snapshot(platform_data)
                results["generated"].append({
                    "scope": "platform",
                    "snapshot_id": platform_snapshot.id,
                    "generation_time_ms": platform_snapshot.generation_time_ms
                })
            except Exception as e:
                error_msg = f"Platform snapshot generation failed: {e}"
                logger.error(error_msg, exc_info=True)
                results["errors"].append(error_msg)
        
        # Generate ecosystem snapshot(s)
        if scope == "ecosystem" and ecosystem_id:
            # Single ecosystem
            try:
                logger.info(f"Manual trigger: Generating ecosystem {ecosystem_id} snapshot...")
                eco_data = service.generate_ecosystem_snapshot(ecosystem_id)
                eco_snapshot = service.save_snapshot(eco_data)
                results["generated"].append({
                    "scope": "ecosystem",
                    "ecosystem_id": ecosystem_id,
                    "snapshot_id": eco_snapshot.id,
                    "generation_time_ms": eco_snapshot.generation_time_ms
                })
            except Exception as e:
                error_msg = f"Ecosystem {ecosystem_id} snapshot generation failed: {e}"
                logger.error(error_msg, exc_info=True)
                results["errors"].append(error_msg)
        
        elif scope in [None, "all"]:
            # All ecosystems
            ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
            logger.info(f"Manual trigger: Generating snapshots for {len(ecosystems)} ecosystems...")
            
            for ecosystem in ecosystems:
                try:
                    eco_data = service.generate_ecosystem_snapshot(ecosystem.id)
                    eco_snapshot = service.save_snapshot(eco_data)
                    results["generated"].append({
                        "scope": "ecosystem",
                        "ecosystem_id": ecosystem.id,
                        "ecosystem_slug": ecosystem.slug,
                        "snapshot_id": eco_snapshot.id,
                        "generation_time_ms": eco_snapshot.generation_time_ms
                    })
                except Exception as e:
                    error_msg = f"Ecosystem {ecosystem.slug} snapshot failed: {e}"
                    logger.error(error_msg)
                    results["errors"].append(error_msg)
        
        return {
            "success": True,
            "message": f"Generated {len(results['generated'])} snapshot(s)",
            "data": results,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    
    except Exception as e:
        logger.error(f"Snapshot generation trigger failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to generate snapshots"
        )

