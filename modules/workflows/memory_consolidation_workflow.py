"""
Memory Consolidation Workflow

Service-based memory consolidation, deduplication, and quality management.
Uses MemoryConsolidationService for reliable scheduled task execution.

Features:
- Duplicate detection and merging
- Low-importance memory pruning
- Capacity limit enforcement
- Detailed statistics and reporting
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.services.memory_consolidation_service import (
    MemoryConsolidationService,
    get_consolidation_service
)

logger = logging.getLogger(__name__)


class MemoryConsolidationWorkflow:
    """
    Memory consolidation workflow using MemoryConsolidationService.
    
    Provides a reliable, non-agent-driven approach to memory maintenance
    that works well with scheduled tasks.
    """
    
    def __init__(self, db: Session):
        self.db = db
        self.service = get_consolidation_service(db)
    
    async def run_consolidation_for_user(
        self,
        user_id: int,
        ecosystem_id: int = 1,
        mode: str = "full"  # 'full', 'duplicates_only', 'prune_only'
    ) -> Dict[str, Any]:
        """
        Run memory consolidation for a specific user.
        
        Modes:
        - full: Consolidation + pruning + capacity limits
        - duplicates_only: Only find and merge duplicates
        - prune_only: Only prune old low-importance memories
        
        Args:
            user_id: User whose memories to consolidate
            ecosystem_id: Ecosystem ID
            mode: Consolidation mode
        
        Returns:
            Dict with consolidation results
        """
        start_time = datetime.now(timezone.utc)
        
        try:
            result = {
                "success": True,
                "user_id": user_id,
                "ecosystem_id": ecosystem_id,
                "mode": mode,
                "duplicate_groups_found": 0,
                "memories_merged": 0,
                "memories_deleted": 0,
                "memories_pruned": 0
            }
            
            if mode in ["full", "duplicates_only"]:
                # Run duplicate consolidation
                consol_result = self.service.consolidate_entity_memories(
                    ecosystem_id=ecosystem_id,
                    entity_type="user",
                    entity_id=user_id,
                    dry_run=False
                )
                result["duplicate_groups_found"] = consol_result.get("duplicate_groups_found", 0)
                result["memories_merged"] = consol_result.get("memories_merged", 0)
                result["memories_deleted"] += consol_result.get("memories_deleted", 0)
            
            if mode in ["full", "prune_only"]:
                # Run pruning
                prune_result = self.service.prune_old_low_importance(
                    ecosystem_id=ecosystem_id,
                    entity_type="user",
                    entity_id=user_id
                )
                result["memories_pruned"] = prune_result.get("deleted", 0)
                result["memories_deleted"] += prune_result.get("deleted", 0)
            
            if mode == "full":
                # Enforce capacity limits
                cap_result = self.service.enforce_capacity_limits(
                    ecosystem_id=ecosystem_id,
                    entity_type="user",
                    entity_id=user_id
                )
                result["memories_deleted"] += cap_result.get("deleted", 0)
                result["capacity_enforced"] = cap_result.get("deleted", 0) > 0
            
            result["duration_seconds"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            
            logger.info(
                f"Memory consolidation completed for user {user_id}: "
                f"mode={mode}, duplicates={result['duplicate_groups_found']}, "
                f"merged={result['memories_merged']}, deleted={result['memories_deleted']}"
            )
            
            return result
            
        except Exception as e:
            logger.error(f"Error in memory consolidation for user {user_id}: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "user_id": user_id,
                "ecosystem_id": ecosystem_id
            }
    
    async def run_consolidation_for_all_users(
        self,
        ecosystem_id: int = 1,
        limit: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Run memory consolidation for all users in an ecosystem.
        
        This is the daily batch consolidation job.
        
        Args:
            ecosystem_id: Ecosystem ID
            limit: Optional limit on number of users to process
        
        Returns:
            Dict with batch consolidation results
        """
        # Use the service's full maintenance method which handles all entity types
        result = self.service.run_full_maintenance(
            ecosystem_id=ecosystem_id,
            entity_type="user",
            limit_entities=limit or 100
        )
        
        # Adapt result format for backwards compatibility
        return {
            "success": result.get("success", False),
            "ecosystem_id": ecosystem_id,
            "users_processed": result.get("entities_processed", 0),
            "success_count": result.get("entities_processed", 0) - len(result.get("errors", [])),
            "error_count": len(result.get("errors", [])),
            "total_duplicates_found": result.get("total_duplicates_found", 0),
            "total_merged": result.get("total_merged", 0),
            "total_deleted": result.get("total_deleted", 0),
            "pruned": result.get("pruned", 0),
            "duration_seconds": result.get("duration_seconds", 0),
            "errors": result.get("errors", []),
            "execution_time": datetime.now(timezone.utc).isoformat()
        }
    
    async def run_full_ecosystem_maintenance(
        self,
        ecosystem_id: int = 1
    ) -> Dict[str, Any]:
        """
        Run full memory maintenance for an ecosystem.
        
        Processes both users and agents, performs:
        - Duplicate consolidation
        - Low-importance pruning
        - Capacity limit enforcement
        """
        return self.service.run_full_maintenance(
            ecosystem_id=ecosystem_id,
            entity_type=None,  # All entity types
            limit_entities=200
        )


# Convenience function for easy access
def get_consolidation_workflow(db: Session) -> MemoryConsolidationWorkflow:
    """Get a memory consolidation workflow instance."""
    return MemoryConsolidationWorkflow(db)


__all__ = [
    "MemoryConsolidationWorkflow",
    "get_consolidation_workflow"
]

