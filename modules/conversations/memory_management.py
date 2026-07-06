"""
Memory Lifecycle Management

Handles memory pruning, consolidation, and cleanup to prevent
database bloat and maintain memory quality.

Features:
- Low-importance memory pruning
- Old memory archival
- Duplicate detection and consolidation
- Memory health monitoring

Can be run as scheduled task or manual operation.
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy import and_, func

from modules.models import AgentMemory

logger = logging.getLogger(__name__)


class MemoryLifecycleManager:
    """
    Manages memory lifecycle and cleanup operations.
    
    Usage:
        manager = MemoryLifecycleManager(db)
        stats = manager.prune_old_low_importance_memories(age_days=180, importance_threshold=0.3)
    """
    
    def __init__(self, db: Session):
        """
        Initialize memory lifecycle manager.
        
        Args:
            db: SQLAlchemy database session
        """
        self.db = db
    
    def prune_old_low_importance_memories(
        self,
        age_days: int = 180,
        importance_threshold: float = 0.3,
        accessed_threshold: int = 0
    ) -> Dict[str, Any]:
        """
        Remove old, low-importance, rarely-accessed memories.
        
        Args:
            age_days: Remove memories older than this (default: 180 days)
            importance_threshold: Remove memories below this score (default: 0.3)
            accessed_threshold: Remove memories accessed less than this (default: 0)
        
        Returns:
            Dict with pruning statistics
        """
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=age_days)
        
        # Find memories to prune
        to_prune = self.db.query(AgentMemory).filter(
            and_(
                AgentMemory.importance_score < importance_threshold,
                AgentMemory.created_at < cutoff_date,
                AgentMemory.accessed_count <= accessed_threshold
            )
        ).all()
        
        if not to_prune:
            logger.info("No memories to prune")
            return {"pruned": 0, "age_days": age_days, "threshold": importance_threshold}
        
        # Delete memories
        for memory in to_prune:
            self.db.delete(memory)
        
        self.db.commit()
        
        logger.info(
            f"Pruned {len(to_prune)} low-importance memories "
            f"(older than {age_days} days, importance < {importance_threshold})"
        )
        
        return {
            "pruned": len(to_prune),
            "age_days": age_days,
            "threshold": importance_threshold,
            "accessed_threshold": accessed_threshold
        }
    
    def get_memory_stats(self, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Get memory statistics for monitoring.
        
        Args:
            ecosystem_id: Limit to specific ecosystem (optional)
        
        Returns:
            Dict with memory statistics
        """
        query = self.db.query(AgentMemory)
        
        if ecosystem_id:
            query = query.filter(AgentMemory.ecosystem_id == ecosystem_id)
        
        total = query.count()
        
        # Count by category — group by the ACTUAL memory_category values.
        # The previous version looped over a hardcoded taxonomy
        # ["preferences","facts","context","goals","general"] and counted each,
        # but memory_category is free-form (real values: summarization, research,
        # stewardship, testing, ...), so none matched and every bucket reported 0
        # while total_memories was correct. Group-by reflects what's actually there.
        category_counts = {
            (cat or "uncategorized"): int(count or 0)
            for cat, count in query.with_entities(
                AgentMemory.memory_category, func.count(AgentMemory.memory_id)
            ).group_by(AgentMemory.memory_category).all()
        }
        
        # Average importance
        avg_importance = query.with_entities(
            func.avg(AgentMemory.importance_score)
        ).scalar() or 0.0
        
        # Total accessed
        total_accessed = query.with_entities(
            func.sum(AgentMemory.accessed_count)
        ).scalar() or 0
        
        # Old memories (>180 days)
        cutoff = datetime.now(timezone.utc) - timedelta(days=180)
        old_memories = query.filter(AgentMemory.created_at < cutoff).count()
        
        # Low importance (<0.3)
        low_importance = query.filter(AgentMemory.importance_score < 0.3).count()
        
        return {
            "total_memories": total,
            "by_category": category_counts,
            "average_importance": round(float(avg_importance), 2),
            "total_accesses": int(total_accessed),
            "old_memories_180d": old_memories,
            "low_importance_count": low_importance,
            "ecosystem_id": ecosystem_id
        }
    
    def apply_decay_to_memories(
        self,
        ecosystem_id: Optional[int] = None,
        time_decay_factor: float = 0.01,
        access_decay_factor: float = 0.02,
        exempt_threshold: float = 0.8,
        min_importance: float = 0.1
    ) -> Dict[str, Any]:
        """
        Apply gradual decay to memories based on age and access patterns.
        
        Decay mechanisms:
        1. Time-based decay: Reduce importance by decay_factor per 30 days of no updates
        2. Access-based decay: Reduce importance by decay_factor per 90 days of no access
        
        Only applies to memories with importance < exempt_threshold (high-importance memories don't decay).
        
        Args:
            ecosystem_id: Limit to specific ecosystem (optional, applies to all if None)
            time_decay_factor: Amount to reduce importance per 30 days (default 0.01)
            access_decay_factor: Amount to reduce importance per 90 days (default 0.02)
            exempt_threshold: Memories above this importance don't decay (default 0.8)
            min_importance: Minimum importance after decay (floor, default 0.1)
        
        Returns:
            Dict with decay statistics
        """
        now = datetime.now(timezone.utc)
        
        # Build query
        query = self.db.query(AgentMemory).filter(
            AgentMemory.importance_score < exempt_threshold
        )
        
        if ecosystem_id:
            query = query.filter(AgentMemory.ecosystem_id == ecosystem_id)
        
        memories = query.all()
        
        if not memories:
            logger.info("No memories eligible for decay")
            return {
                "decayed": 0,
                "time_based_decays": 0,
                "access_based_decays": 0,
                "reached_minimum": 0
            }
        
        time_based_decays = 0
        access_based_decays = 0
        reached_minimum = 0
        total_decayed = 0
        
        for memory in memories:
            original_importance = memory.importance_score
            new_importance = original_importance
            decayed = False
            
            # Time-based decay: per 30 days since last update
            if memory.updated_at:
                days_since_update = (now - memory.updated_at).days
            else:
                days_since_update = (now - memory.created_at).days
            
            if days_since_update >= 30:
                # Calculate time decay units (30-day periods)
                time_units = days_since_update // 30
                time_decay = time_decay_factor * time_units
                new_importance = max(min_importance, new_importance - time_decay)
                if new_importance < original_importance:
                    time_based_decays += 1
                    decayed = True
            
            # Access-based decay: per 90 days since last access
            if memory.last_accessed_at:
                days_since_access = (now - memory.last_accessed_at).days
            else:
                # Never accessed, use creation date
                days_since_access = (now - memory.created_at).days
            
            if days_since_access >= 90:
                # Calculate access decay units (90-day periods)
                access_units = days_since_access // 90
                access_decay = access_decay_factor * access_units
                new_importance = max(min_importance, new_importance - access_decay)
                if new_importance < original_importance:
                    access_based_decays += 1
                    decayed = True
            
            # Apply decay if any occurred
            if decayed:
                # Ensure we don't go below minimum
                new_importance = max(min_importance, new_importance)
                
                memory.importance_score = new_importance
                memory.updated_at = now  # Update timestamp to reflect decay application
                
                if new_importance <= min_importance:
                    reached_minimum += 1
                
                total_decayed += 1
        
        if total_decayed > 0:
            self.db.commit()
            logger.info(
                f"Applied decay to {total_decayed} memories "
                f"(time-based: {time_based_decays}, access-based: {access_based_decays}, "
                f"reached minimum: {reached_minimum})"
            )
        
        return {
            "decayed": total_decayed,
            "time_based_decays": time_based_decays,
            "access_based_decays": access_based_decays,
            "reached_minimum": reached_minimum
        }
    
    def prune_decayed_memories(
        self,
        ecosystem_id: Optional[int] = None,
        min_importance: float = 0.1
    ) -> Dict[str, Any]:
        """
        Prune memories that have decayed below the minimum importance threshold.
        
        This is a separate step from decay - it removes memories that have been
        marked as low-importance through the decay process.
        
        Args:
            ecosystem_id: Limit to specific ecosystem (optional)
            min_importance: Prune memories below this importance (default 0.1)
        
        Returns:
            Dict with pruning statistics
        """
        query = self.db.query(AgentMemory).filter(
            AgentMemory.importance_score < min_importance
        )
        
        if ecosystem_id:
            query = query.filter(AgentMemory.ecosystem_id == ecosystem_id)
        
        to_prune = query.all()
        
        if not to_prune:
            logger.info("No decayed memories to prune")
            return {"pruned": 0, "min_importance": min_importance}
        
        # Delete memories
        for memory in to_prune:
            self.db.delete(memory)
        
        self.db.commit()
        
        logger.info(
            f"Pruned {len(to_prune)} decayed memories "
            f"(importance < {min_importance})"
        )
        
        return {
            "pruned": len(to_prune),
            "min_importance": min_importance
        }
    
    def cleanup_orphaned_memories(self) -> int:
        """
        Remove memories with invalid references.
        
        Returns:
            Number of memories cleaned up
        """
        # This would check for conversations/messages that no longer exist
        # For now, cascade deletes handle this automatically
        logger.info("Orphaned memory cleanup complete (handled by cascade deletes)")
        return 0


# Global manager instance
_memory_manager: Optional[MemoryLifecycleManager] = None


def get_memory_manager(db: Session = None) -> MemoryLifecycleManager:
    """
    Get or create global memory lifecycle manager.

    IMPORTANT: The db session is refreshed on every call to prevent stale session
    issues in Celery worker environments where tasks close their sessions after
    completion but the singleton persists across tasks.

    Args:
        db: SQLAlchemy session (required)

    Returns:
        MemoryLifecycleManager instance
    """
    global _memory_manager

    if db is None:
        raise ValueError("Database session required for memory manager")

    if _memory_manager is None:
        _memory_manager = MemoryLifecycleManager(db)
        logger.info("Initialized global memory lifecycle manager")
    else:
        # Always refresh the db session to prevent stale session errors
        # in Celery workers where tasks close their sessions after completion
        _memory_manager.db = db

    return _memory_manager


def reset_memory_manager():
    """Reset global memory manager (for testing)."""
    global _memory_manager
    _memory_manager = None

