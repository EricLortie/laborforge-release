"""
Memory Consolidation Service

Provides memory management operations including:
- Finding and merging duplicate memories
- Pruning low-importance old memories
- Enforcing capacity limits
- Cross-category memory search

This service is used by scheduled tasks and can also be exposed via API.
"""

import logging
import hashlib
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, distinct

from modules.models import AgentMemory, Ecosystem, MemoryExtractionTracking
from modules.providers.memory import get_memory_provider

logger = logging.getLogger(__name__)


# Default capacity limits (can be overridden per ecosystem)
DEFAULT_MEMORY_LIMITS = {
    "max_memories_per_entity": 1000,  # Per user/agent
    "max_memories_per_category": 300,  # Per category within an entity
    "similarity_threshold": 0.85,     # For duplicate detection
    "prune_importance_threshold": 0.3, # Prune memories below this
    "prune_age_days": 180,            # Prune memories older than this
}


class MemoryConsolidationService:
    """
    Service for memory consolidation, deduplication, and capacity management.
    
    Unlike the agent-driven workflow, this service provides direct operations
    that can be called by scheduled tasks or API endpoints.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_memory_limits(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get memory limits for an ecosystem with cascading fallback.
        
        Uses CascadingConfigManager for proper cascading:
        ecosystem settings -> admin ecosystem -> defaults
        """
        try:
            from modules.cascading_config import CascadingConfigManager

            # Pass self.db to avoid creating new database connections
            config_manager = CascadingConfigManager(self.db)
            memory_config = config_manager.get_agent_memory_config(ecosystem_id)
            
            # Extract limits from the config
            limits = memory_config.get("limits", {})
            
            return {**DEFAULT_MEMORY_LIMITS, **limits}
            
        except Exception as e:
            logger.warning(f"Error getting memory limits for ecosystem {ecosystem_id}: {e}")
        
        return DEFAULT_MEMORY_LIMITS
    
    def find_duplicate_groups(
        self,
        ecosystem_id: int,
        entity_type: str,
        entity_id: int,
        category: Optional[str] = None,
        similarity_threshold: float = 0.85,
        limit_days: int = 90
    ) -> List[List[Dict[str, Any]]]:
        """
        Find groups of duplicate/similar memories.
        
        Returns list of groups, where each group contains memories
        that should be consolidated together.
        """
        store = get_memory_provider(self.db, ecosystem_id)
        
        # Query memories to check
        query = self.db.query(AgentMemory).filter(
            AgentMemory.ecosystem_id == ecosystem_id,
            AgentMemory.entity_type == entity_type,
            AgentMemory.entity_id == entity_id,
            AgentMemory.created_at >= datetime.now(timezone.utc) - timedelta(days=limit_days)
        )
        
        if category:
            query = query.filter(AgentMemory.memory_category == category)
        
        memories = query.order_by(AgentMemory.created_at.desc()).limit(500).all()
        
        if len(memories) < 2:
            return []
        
        # Track which memories have been grouped
        grouped_ids = set()
        duplicate_groups = []
        
        for i, memory in enumerate(memories):
            if memory.memory_id in grouped_ids:
                continue
            
            # Find similar memories to this one
            namespace = (ecosystem_id, entity_type, entity_id, memory.memory_category)
            similar = store.find_similar_memories(
                namespace,
                memory.content,
                similarity_threshold=similarity_threshold,
                limit_days=limit_days,
                max_results=20
            )
            
            # Filter to exclude self and already-grouped
            group = [
                {
                    "memory_id": memory.memory_id,
                    "content": memory.content,
                    "importance": memory.importance_score,
                    "category": memory.memory_category,
                    "created_at": memory.created_at.isoformat(),
                    "is_primary": True  # This is the reference memory
                }
            ]
            
            for sim in similar:
                if sim["memory_id"] != memory.memory_id and sim["memory_id"] not in grouped_ids:
                    group.append({
                        "memory_id": sim["memory_id"],
                        "content": sim["content"],
                        "importance": sim["importance"],
                        "category": sim.get("category", memory.memory_category),
                        "similarity": sim["similarity"],
                        "created_at": sim["created_at"],
                        "is_primary": False
                    })
                    grouped_ids.add(sim["memory_id"])
            
            if len(group) > 1:
                grouped_ids.add(memory.memory_id)
                duplicate_groups.append(group)
        
        return duplicate_groups
    
    def merge_memory_group(
        self,
        group: List[Dict[str, Any]],
        strategy: str = "keep_newest"
    ) -> Dict[str, Any]:
        """
        Merge a group of similar memories into one.

        Strategies:
        - keep_newest: Keep the newest memory, delete others
        - keep_highest_importance: Keep highest importance, delete others
        - combine_content: Combine content into a new memory (more complex)

        Uses atomic transaction to prevent partial updates.
        """
        if len(group) < 2:
            return {"merged": 0, "deleted": 0, "error": "Group too small"}

        # Sort by strategy
        if strategy == "keep_newest":
            sorted_group = sorted(group, key=lambda x: x["created_at"], reverse=True)
        elif strategy == "keep_highest_importance":
            sorted_group = sorted(group, key=lambda x: x["importance"], reverse=True)
        else:
            sorted_group = group

        # Keep the first one (best by strategy), delete the rest
        keep_memory = sorted_group[0]
        delete_ids = [m["memory_id"] for m in sorted_group[1:]]
        max_importance = max(m["importance"] for m in group)

        try:
            # All operations in one transaction
            # 1. Update kept memory with highest importance from group
            kept_memory_record = self.db.query(AgentMemory).filter(
                AgentMemory.memory_id == keep_memory["memory_id"]
            ).first()

            if not kept_memory_record:
                logger.warning(f"Could not find memory to keep: {keep_memory['memory_id']}")
                return {"merged": 0, "deleted": 0, "error": "Keep memory not found"}

            kept_memory_record.importance_score = max_importance
            kept_memory_record.updated_at = datetime.now(timezone.utc)
            kept_memory_record.accessed_count += 1

            # Ensure content_hash is set for the kept memory (backfill if missing)
            if not kept_memory_record.content_hash and kept_memory_record.content:
                kept_memory_record.content_hash = hashlib.sha256(
                    kept_memory_record.content.encode()
                ).hexdigest()

            # 2. Get source conversation IDs from memories being deleted
            # to update extraction tracking and prevent re-extraction
            deleted_memories = self.db.query(AgentMemory).filter(
                AgentMemory.memory_id.in_(delete_ids)
            ).all()

            deleted_conversation_ids = {
                m.source_conversation_id for m in deleted_memories
                if m.source_conversation_id is not None
            }

            # 3. Delete duplicates
            deleted_count = self.db.query(AgentMemory).filter(
                AgentMemory.memory_id.in_(delete_ids)
            ).delete(synchronize_session='fetch')

            # 4. Log consolidated conversations for debugging
            if deleted_conversation_ids:
                logger.debug(
                    f"Consolidated memories from {len(deleted_conversation_ids)} conversations into {keep_memory['memory_id']}"
                )

            # 5. Commit atomically
            self.db.commit()

            return {
                "merged": 1,
                "deleted": deleted_count,
                "kept_memory_id": keep_memory["memory_id"],
                "new_importance": max_importance
            }

        except Exception as e:
            # Rollback on any error to prevent partial state
            self.db.rollback()
            logger.error(f"Error merging memory group: {e}")
            return {"merged": 0, "deleted": 0, "error": str(e)}
    
    def consolidate_entity_memories(
        self,
        ecosystem_id: int,
        entity_type: str,
        entity_id: int,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """
        Run full consolidation for a single entity (user or agent).
        
        This:
        1. Finds duplicate groups
        2. Merges each group
        3. Returns statistics
        """
        limits = self.get_memory_limits(ecosystem_id)
        similarity_threshold = limits.get("similarity_threshold", 0.85)
        
        # Find duplicates across all categories
        groups = self.find_duplicate_groups(
            ecosystem_id=ecosystem_id,
            entity_type=entity_type,
            entity_id=entity_id,
            category=None,  # All categories
            similarity_threshold=similarity_threshold
        )
        
        if not groups:
            return {
                "entity_id": entity_id,
                "entity_type": entity_type,
                "duplicate_groups_found": 0,
                "memories_merged": 0,
                "memories_deleted": 0
            }
        
        total_merged = 0
        total_deleted = 0
        
        if not dry_run:
            for group in groups:
                result = self.merge_memory_group(group, strategy="keep_newest")
                total_merged += result.get("merged", 0)
                total_deleted += result.get("deleted", 0)
        
        return {
            "entity_id": entity_id,
            "entity_type": entity_type,
            "duplicate_groups_found": len(groups),
            "memories_merged": total_merged,
            "memories_deleted": total_deleted,
            "dry_run": dry_run
        }
    
    def prune_old_low_importance(
        self,
        ecosystem_id: int,
        entity_type: Optional[str] = None,
        entity_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Prune old, low-importance memories to prevent bloat.
        """
        limits = self.get_memory_limits(ecosystem_id)
        importance_threshold = limits.get("prune_importance_threshold", 0.3)
        age_days = limits.get("prune_age_days", 180)
        
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=age_days)
        
        query = self.db.query(AgentMemory).filter(
            AgentMemory.ecosystem_id == ecosystem_id,
            AgentMemory.importance_score < importance_threshold,
            AgentMemory.created_at < cutoff_date
        )
        
        if entity_type:
            query = query.filter(AgentMemory.entity_type == entity_type)
        if entity_id:
            query = query.filter(AgentMemory.entity_id == entity_id)
        
        deleted_count = query.delete(synchronize_session='fetch')
        self.db.commit()
        
        logger.info(
            f"Pruned {deleted_count} low-importance memories from ecosystem {ecosystem_id} "
            f"(threshold: {importance_threshold}, age: {age_days} days)"
        )
        
        return {
            "deleted": deleted_count,
            "importance_threshold": importance_threshold,
            "age_days": age_days
        }
    
    def enforce_capacity_limits(
        self,
        ecosystem_id: int,
        entity_type: str,
        entity_id: int
    ) -> Dict[str, Any]:
        """
        Enforce capacity limits for an entity, deleting oldest/lowest-importance
        memories if over limit.
        """
        limits = self.get_memory_limits(ecosystem_id)
        max_per_entity = limits.get("max_memories_per_entity", 1000)
        max_per_category = limits.get("max_memories_per_category", 300)
        
        # Count current memories
        total_count = self.db.query(AgentMemory).filter(
            AgentMemory.ecosystem_id == ecosystem_id,
            AgentMemory.entity_type == entity_type,
            AgentMemory.entity_id == entity_id
        ).count()
        
        deleted_total = 0
        
        # Enforce total limit
        if total_count > max_per_entity:
            excess = total_count - max_per_entity

            # Fetch IDs first to ensure ordering is preserved
            # (subquery ordering is not reliable across all databases)
            ids_to_delete = [
                row.id for row in self.db.query(AgentMemory.id).filter(
                    AgentMemory.ecosystem_id == ecosystem_id,
                    AgentMemory.entity_type == entity_type,
                    AgentMemory.entity_id == entity_id
                ).order_by(
                    AgentMemory.importance_score.asc(),
                    AgentMemory.created_at.asc()
                ).limit(excess).all()
            ]

            if ids_to_delete:
                deleted = self.db.query(AgentMemory).filter(
                    AgentMemory.id.in_(ids_to_delete)
                ).delete(synchronize_session='fetch')

                deleted_total += deleted
                logger.info(f"Deleted {deleted} memories to enforce entity limit ({max_per_entity})")
        
        # Enforce per-category limits
        categories = self.db.query(distinct(AgentMemory.memory_category)).filter(
            AgentMemory.ecosystem_id == ecosystem_id,
            AgentMemory.entity_type == entity_type,
            AgentMemory.entity_id == entity_id
        ).all()
        
        for (category,) in categories:
            cat_count = self.db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.entity_type == entity_type,
                AgentMemory.entity_id == entity_id,
                AgentMemory.memory_category == category
            ).count()
            
            if cat_count > max_per_category:
                excess = cat_count - max_per_category

                # Fetch IDs first to ensure ordering is preserved
                ids_to_delete = [
                    row.id for row in self.db.query(AgentMemory.id).filter(
                        AgentMemory.ecosystem_id == ecosystem_id,
                        AgentMemory.entity_type == entity_type,
                        AgentMemory.entity_id == entity_id,
                        AgentMemory.memory_category == category
                    ).order_by(
                        AgentMemory.importance_score.asc(),
                        AgentMemory.created_at.asc()
                    ).limit(excess).all()
                ]

                if ids_to_delete:
                    deleted = self.db.query(AgentMemory).filter(
                        AgentMemory.id.in_(ids_to_delete)
                    ).delete(synchronize_session='fetch')

                    deleted_total += deleted
                    logger.info(
                        f"Deleted {deleted} memories from category '{category}' "
                        f"to enforce limit ({max_per_category})"
                    )
        
        if deleted_total > 0:
            self.db.commit()
        
        return {
            "entity_id": entity_id,
            "entity_type": entity_type,
            "deleted": deleted_total,
            "max_per_entity": max_per_entity,
            "max_per_category": max_per_category
        }
    
    def run_full_maintenance(
        self,
        ecosystem_id: int,
        entity_type: Optional[str] = None,
        limit_entities: int = 100
    ) -> Dict[str, Any]:
        """
        Run full maintenance cycle for an ecosystem:
        1. Prune old low-importance memories
        2. Find and merge duplicates
        3. Enforce capacity limits
        
        This is intended to be called by scheduled tasks.
        """
        start_time = datetime.now(timezone.utc)
        
        stats = {
            "ecosystem_id": ecosystem_id,
            "entities_processed": 0,
            "total_duplicates_found": 0,
            "total_merged": 0,
            "total_deleted": 0,
            "errors": []
        }
        
        try:
            # Step 1: Prune old low-importance memories
            prune_result = self.prune_old_low_importance(
                ecosystem_id=ecosystem_id,
                entity_type=entity_type
            )
            stats["pruned"] = prune_result["deleted"]
            stats["total_deleted"] += prune_result["deleted"]
            
        except Exception as e:
            logger.error(f"Error in pruning: {e}")
            stats["errors"].append(f"Pruning failed: {e}")
        
        try:
            # Step 2: Get all entities with memories
            query = self.db.query(
                AgentMemory.entity_type,
                AgentMemory.entity_id
            ).filter(
                AgentMemory.ecosystem_id == ecosystem_id
            ).distinct()
            
            if entity_type:
                query = query.filter(AgentMemory.entity_type == entity_type)
            
            entities = query.limit(limit_entities).all()
            
            # Step 3: Process each entity
            for ent_type, ent_id in entities:
                try:
                    # Consolidate duplicates
                    consol_result = self.consolidate_entity_memories(
                        ecosystem_id=ecosystem_id,
                        entity_type=ent_type,
                        entity_id=ent_id,
                        dry_run=False
                    )
                    stats["total_duplicates_found"] += consol_result.get("duplicate_groups_found", 0)
                    stats["total_merged"] += consol_result.get("memories_merged", 0)
                    stats["total_deleted"] += consol_result.get("memories_deleted", 0)
                    
                    # Enforce capacity limits
                    cap_result = self.enforce_capacity_limits(
                        ecosystem_id=ecosystem_id,
                        entity_type=ent_type,
                        entity_id=ent_id
                    )
                    stats["total_deleted"] += cap_result.get("deleted", 0)
                    
                    stats["entities_processed"] += 1
                    
                except Exception as e:
                    logger.error(f"Error processing entity {ent_type}/{ent_id}: {e}")
                    stats["errors"].append(f"Entity {ent_type}/{ent_id}: {e}")
            
        except Exception as e:
            logger.error(f"Error in consolidation: {e}")
            stats["errors"].append(f"Consolidation failed: {e}")
        
        stats["duration_seconds"] = (datetime.now(timezone.utc) - start_time).total_seconds()
        stats["success"] = len(stats["errors"]) == 0
        
        return stats


def get_consolidation_service(db: Session) -> MemoryConsolidationService:
    """Factory function for memory consolidation service."""
    return MemoryConsolidationService(db)

