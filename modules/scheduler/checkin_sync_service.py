"""
Check-In Sync Service

Background service that periodically syncs check-in tasks across all ecosystems.
Ensures check-in tasks stay in sync with configuration changes.
"""

import logging
from typing import Dict, Any
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Ecosystem
from modules.scheduler.agent_checkin_manager import sync_checkin_tasks_for_ecosystem
from modules.scheduler.agent_autonomy_manager import sync_autonomy_tasks_for_ecosystem

logger = logging.getLogger(__name__)


def sync_all_ecosystem_checkins(db: Session = None) -> Dict[str, Any]:
    """
    Sync scheduled agent automation tasks for all ecosystems.
    
    Backward-compatible name: historically this synced check-ins only.
    It now also syncs "moment of autonomy" tasks.
    
    Args:
        db: Optional database session (creates new if not provided)
    
    Returns:
        Dict with overall sync results
    """
    if db is None:
        db = SessionLocal()
        should_close = True
    else:
        should_close = False
    
    try:
        # Get all active ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        
        logger.info(f"Starting check-in sync for {len(ecosystems)} ecosystems")
        
        overall_results = {
            "ecosystems_processed": 0,
            "ecosystems_succeeded": 0,
            "ecosystems_failed": 0,
            "total_tasks_created": 0,
            "total_tasks_updated": 0,
            "total_tasks_paused": 0,
            "total_tasks_skipped": 0,
            "autonomy_tasks_created": 0,
            "autonomy_tasks_updated": 0,
            "autonomy_tasks_paused": 0,
            "autonomy_tasks_skipped": 0,
            "errors": []
        }
        
        for ecosystem in ecosystems:
            try:
                logger.info(f"Syncing check-in tasks for ecosystem {ecosystem.id} ({ecosystem.name})")
                
                # 1) Check-ins (maintenance loop)
                result = sync_checkin_tasks_for_ecosystem(ecosystem.id, db)

                # 2) Autonomy moments (self-directed loop)
                autonomy_result = sync_autonomy_tasks_for_ecosystem(ecosystem.id, db)
                
                overall_results["ecosystems_processed"] += 1
                
                if result.get("errors") and len(result["errors"]) > 0:
                    overall_results["ecosystems_failed"] += 1
                    overall_results["errors"].extend([
                        f"Ecosystem {ecosystem.id}: {error}" 
                        for error in result["errors"]
                    ])
                else:
                    overall_results["ecosystems_succeeded"] += 1
                
                overall_results["total_tasks_created"] += result.get("tasks_created", 0)
                overall_results["total_tasks_updated"] += result.get("tasks_updated", 0)
                overall_results["total_tasks_paused"] += result.get("tasks_paused", 0)
                overall_results["total_tasks_skipped"] += result.get("tasks_skipped", 0)

                overall_results["autonomy_tasks_created"] += autonomy_result.get("tasks_created", 0)
                overall_results["autonomy_tasks_updated"] += autonomy_result.get("tasks_updated", 0)
                overall_results["autonomy_tasks_paused"] += autonomy_result.get("tasks_paused", 0)
                overall_results["autonomy_tasks_skipped"] += autonomy_result.get("tasks_skipped", 0)
            
            except Exception as e:
                error_msg = f"Ecosystem {ecosystem.id} ({ecosystem.name}): {str(e)}"
                overall_results["errors"].append(error_msg)
                overall_results["ecosystems_failed"] += 1
                logger.error(error_msg, exc_info=True)
        
        logger.info(
            f"Check-in sync complete: "
            f"ecosystems={overall_results['ecosystems_processed']} "
            f"(succeeded={overall_results['ecosystems_succeeded']}, "
            f"failed={overall_results['ecosystems_failed']}), "
            f"tasks created={overall_results['total_tasks_created']}, "
            f"updated={overall_results['total_tasks_updated']}, "
            f"paused={overall_results['total_tasks_paused']}, "
            f"skipped={overall_results['total_tasks_skipped']}"
        )
        
        return overall_results
    
    except Exception as e:
        logger.error(f"Error in sync_all_ecosystem_checkins: {e}", exc_info=True)
        return {
            "error": str(e),
            "ecosystems_processed": 0
        }
    
    finally:
        if should_close:
            db.close()


