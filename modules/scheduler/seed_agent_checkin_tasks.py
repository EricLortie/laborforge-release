"""
Seed Agent Check-In Tasks

Creates scheduled tasks for agents to perform self-check-ins based on
ecosystem and agent-level configuration.

This module now uses the agent_checkin_manager for consistency.
The seed function is maintained for backward compatibility but delegates
to the sync functions.

Usage:
    python modules/scheduler/seed_agent_checkin_tasks.py
    
Or call from another module:
    from modules.scheduler.seed_agent_checkin_tasks import seed_agent_checkin_tasks
    seed_agent_checkin_tasks()

Created: 2025-11-02
Updated: 2025-11-25 - Now uses agent_checkin_manager
"""

import logging
from typing import List, Optional
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def seed_agent_checkin_tasks(
    db: Session,
    ecosystem_id: Optional[int] = None,
    agent_ids: Optional[List[int]] = None,
    schedule_hour: int = 9,  # 9 AM default (deprecated - now uses config)
    enabled: bool = True  # Deprecated - now uses config
) -> dict:
    """
    Seed check-in tasks for agents using the new sync manager.
    
    This function now delegates to sync_checkin_tasks_for_ecosystem() or
    sync_checkin_tasks_for_agent() for consistency with the new configuration system.
    
    Args:
        db: Database session
        ecosystem_id: Ecosystem ID (syncs for all ecosystems if None)
        agent_ids: Specific agent IDs (syncs for all agents if None) - DEPRECATED
        schedule_hour: Hour of day (deprecated - now from config)
        enabled: Whether enabled (deprecated - now from config)
    
    Returns:
        Dict with counts of created, updated, paused, and skipped tasks
    """
    from modules.scheduler.agent_checkin_manager import (
        sync_checkin_tasks_for_ecosystem,
        sync_checkin_tasks_for_agent
    )
    from modules.models import Ecosystem
    
    logger.info(
        f"[SEED_CHECKINS] Starting seed (using sync manager) | "
        f"ecosystem_id={ecosystem_id}, agent_ids={agent_ids}"
    )
    
    try:
        if agent_ids:
            # Sync specific agents
            results = {
                "created": 0,
                "updated": 0,
                "paused": 0,
                "skipped": 0,
                "failed": 0,
                "task_ids": []
            }
            
            for agent_id in agent_ids:
                try:
                    sync_result = sync_checkin_tasks_for_agent(agent_id, db)
                    if sync_result.get("success"):
                        action = sync_result.get("action", "unknown")
                        if action == "created":
                            results["created"] += 1
                        elif action == "updated":
                            results["updated"] += 1
                        elif action == "paused":
                            results["paused"] += 1
                        elif action == "skipped":
                            results["skipped"] += 1
                        
                        if sync_result.get("task_id"):
                            results["task_ids"].append(sync_result["task_id"])
                    else:
                        results["failed"] += 1
                except Exception as e:
                    logger.error(f"Failed to sync check-in for agent {agent_id}: {e}")
                    results["failed"] += 1
            
            return results
        
        elif ecosystem_id:
            # Sync single ecosystem
            return sync_checkin_tasks_for_ecosystem(ecosystem_id, db)
        
        else:
            # Sync all ecosystems
            from modules.scheduler.checkin_sync_service import sync_all_ecosystem_checkins
            return sync_all_ecosystem_checkins(db)
    
    except Exception as e:
        logger.error(f"[SEED_CHECKINS] Error seeding check-in tasks: {e}", exc_info=True)
        return {
            "created": 0,
            "updated": 0,
            "paused": 0,
            "skipped": 0,
            "failed": 1,
            "error": str(e)
        }


def remove_agent_checkin_tasks(
    db: Session,
    ecosystem_id: Optional[int] = None,
    agent_ids: Optional[List[int]] = None
) -> dict:
    """
    Remove agent check-in tasks (cleanup utility).
    
    Args:
        db: Database session
        ecosystem_id: Ecosystem ID (removes for all ecosystems if None)
        agent_ids: Specific target agent IDs (removes all if None)
    
    Returns:
        Dict with count of removed tasks
    """
    from modules.models import Task
    
    logger.info(
        f"[REMOVE_CHECKINS] Starting removal | ecosystem_id={ecosystem_id}, agent_ids={agent_ids}"
    )
    
    try:
        # Build query
        query = db.query(Task).filter(Task.task_type == "agent_check_in")
        
        if ecosystem_id:
            query = query.filter(Task.ecosystem_id == ecosystem_id)
        
        if agent_ids:
            query = query.filter(Task.task_metadata["target_agent_id"].as_integer().in_(agent_ids))
        
        tasks = query.all()
        count = len(tasks)
        
        for task in tasks:
            db.delete(task)
        
        db.commit()
        
        logger.info(f"[REMOVE_CHECKINS] Removed {count} check-in tasks")
        
        return {"removed": count}
    
    except Exception as e:
        logger.error(f"[REMOVE_CHECKINS] Error removing check-in tasks: {e}", exc_info=True)
        db.rollback()
        raise


if __name__ == "__main__":
    """
    CLI usage: python modules/scheduler/seed_agent_checkin_tasks.py
    """
    from modules.database import SessionLocal
    
    # Configure logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
    
    db = SessionLocal()
    try:
        # Seed check-in tasks for all agents in all ecosystems
        results = seed_agent_checkin_tasks(
            db=db,
            schedule_hour=9,  # 9 AM
            enabled=True
        )
        
        print("\n" + "="*60)
        print("AGENT CHECK-IN TASK SEEDING COMPLETE")
        print("="*60)
        print(f"Created: {results['created']}")
        print(f"Skipped: {results['skipped']}")
        print(f"Failed: {results['failed']}")
        
        if results['task_ids']:
            print(f"\nTask IDs: {', '.join(results['task_ids'])}")
        
        print("="*60 + "\n")
    
    finally:
        db.close()

