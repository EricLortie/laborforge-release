"""
Memory Metrics Service

Provides unified analytics and metrics across all memory providers.
Tracks operations, latencies, storage usage, and provider health.
"""

import logging
import time
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta, timezone
from collections import defaultdict

from sqlalchemy.orm import Session
from sqlalchemy import func, and_

from modules.models import AgentMemory, Ecosystem, MemoryExtractionTracking

logger = logging.getLogger(__name__)


class MemoryMetricsService:
    """
    Unified metrics service for memory operations across all providers.

    Provides:
    - Operation tracking (put, get, search, delete)
    - Latency monitoring
    - Storage usage statistics
    - Provider health status
    - Extraction backlog monitoring
    """

    def __init__(self, db: Session):
        """
        Initialize the memory metrics service.

        Args:
            db: SQLAlchemy database session
        """
        self.db = db
        # In-memory metrics buffer (would use Redis in production)
        self._operation_buffer: Dict[str, List[Dict]] = defaultdict(list)

    def record_operation(
        self,
        operation: str,
        provider: str,
        ecosystem_id: int,
        duration_ms: int,
        success: bool,
        metadata: Optional[Dict] = None
    ) -> None:
        """
        Record a memory operation for analytics.

        Args:
            operation: Operation type (put, get, search, delete, prune)
            provider: Provider name (native, mem0, zep)
            ecosystem_id: Ecosystem ID
            duration_ms: Operation duration in milliseconds
            success: Whether operation succeeded
            metadata: Additional operation metadata
        """
        record = {
            "operation": operation,
            "provider": provider,
            "ecosystem_id": ecosystem_id,
            "duration_ms": duration_ms,
            "success": success,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "metadata": metadata or {},
        }

        # Buffer operations (in production, push to Redis/time-series DB)
        key = f"{ecosystem_id}:{provider}"
        self._operation_buffer[key].append(record)

        # Keep buffer size manageable
        if len(self._operation_buffer[key]) > 1000:
            self._operation_buffer[key] = self._operation_buffer[key][-500:]

        logger.debug(
            f"Memory operation recorded: {operation} on {provider} "
            f"(duration={duration_ms}ms, success={success})"
        )

    def get_provider_stats(
        self,
        ecosystem_id: int,
        days: int = 7
    ) -> Dict[str, Any]:
        """
        Get aggregated statistics for memory providers.

        Args:
            ecosystem_id: Ecosystem ID
            days: Number of days to aggregate

        Returns:
            Dict with provider statistics:
            {
                "provider": "native" | "mem0" | "zep",
                "operations": {
                    "total": int,
                    "by_type": {operation: count},
                },
                "latency": {
                    "avg_ms": float,
                    "p50_ms": float,
                    "p95_ms": float,
                    "p99_ms": float,
                },
                "error_rate": float,
                "storage": {
                    "total_memories": int,
                    "by_category": {category: count},
                },
            }
        """
        # Get provider config
        from modules.cascading_config import CascadingConfigManager
        config = CascadingConfigManager(self.db)
        provider_config = config.get_memory_provider_config(ecosystem_id)
        provider = provider_config.get("provider", "native")

        # Get storage stats from database (for native provider)
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)

        total_memories = self.db.query(func.count(AgentMemory.id)).filter(
            AgentMemory.ecosystem_id == ecosystem_id
        ).scalar() or 0

        category_counts = dict(
            self.db.query(
                AgentMemory.memory_category,
                func.count(AgentMemory.id)
            ).filter(
                AgentMemory.ecosystem_id == ecosystem_id
            ).group_by(AgentMemory.memory_category).all()
        )

        # Calculate operation stats from buffer
        buffer_key = f"{ecosystem_id}:{provider}"
        operations = self._operation_buffer.get(buffer_key, [])

        # Filter to time window
        recent_ops = [
            op for op in operations
            if datetime.fromisoformat(op["timestamp"]) >= cutoff
        ]

        op_counts = defaultdict(int)
        latencies = []
        error_count = 0

        for op in recent_ops:
            op_counts[op["operation"]] += 1
            latencies.append(op["duration_ms"])
            if not op["success"]:
                error_count += 1

        # Calculate percentiles
        latencies.sort()
        n = len(latencies)
        avg_latency = sum(latencies) / n if n else 0
        p50 = latencies[int(n * 0.5)] if n else 0
        p95 = latencies[int(n * 0.95)] if n else 0
        p99 = latencies[int(n * 0.99)] if n else 0

        error_rate = error_count / len(recent_ops) if recent_ops else 0

        return {
            "provider": provider,
            "period_days": days,
            "operations": {
                "total": len(recent_ops),
                "by_type": dict(op_counts),
            },
            "latency": {
                "avg_ms": round(avg_latency, 2),
                "p50_ms": p50,
                "p95_ms": p95,
                "p99_ms": p99,
            },
            "error_rate": round(error_rate, 4),
            "storage": {
                "total_memories": total_memories,
                "by_category": category_counts,
            },
        }

    def get_memory_health(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get memory system health metrics.

        Args:
            ecosystem_id: Ecosystem ID

        Returns:
            Dict with health metrics:
            {
                "provider": str,
                "provider_status": "healthy" | "degraded" | "unhealthy",
                "extraction_backlog": int,
                "storage_usage": {
                    "total_memories": int,
                    "capacity_percent": float,
                },
                "last_extraction": datetime | None,
                "recommendations": [str],
            }
        """
        from modules.providers.memory import get_memory_provider

        # Get provider and check health
        provider = get_memory_provider(self.db, ecosystem_id)
        health = provider.health_check()
        provider_name = health.get("provider", "unknown")

        # Get extraction backlog
        backlog = self.db.query(func.count(MemoryExtractionTracking.id)).filter(
            and_(
                MemoryExtractionTracking.ecosystem_id == ecosystem_id,
                MemoryExtractionTracking.extraction_status == "pending"
            )
        ).scalar() or 0

        # Get last extraction time
        last_extraction = self.db.query(
            func.max(MemoryExtractionTracking.last_extraction_at)
        ).filter(
            and_(
                MemoryExtractionTracking.ecosystem_id == ecosystem_id,
                MemoryExtractionTracking.extraction_status == "completed"
            )
        ).scalar()

        # Get storage stats
        total_memories = self.db.query(func.count(AgentMemory.id)).filter(
            AgentMemory.ecosystem_id == ecosystem_id
        ).scalar() or 0

        # Get limits from config
        from modules.cascading_config import CascadingConfigManager
        config = CascadingConfigManager(self.db)
        provider_config = config.get_memory_provider_config(ecosystem_id)
        limits = provider_config.get("limits", {})
        max_memories = limits.get("max_memories_per_entity", 1000)

        # Estimate capacity (rough - actual limit is per-entity)
        capacity_percent = min(100.0, (total_memories / max_memories) * 100)

        # Build recommendations
        recommendations = []
        if backlog > 10:
            recommendations.append(
                f"High extraction backlog ({backlog} pending). "
                "Consider increasing extraction frequency."
            )
        if capacity_percent > 80:
            recommendations.append(
                f"Storage near capacity ({capacity_percent:.1f}%). "
                "Consider pruning old memories."
            )
        if health.get("status") != "healthy":
            recommendations.append(
                f"Provider {provider_name} is {health.get('status')}. "
                f"Error: {health.get('error', 'Unknown')}"
            )

        return {
            "provider": provider_name,
            "provider_status": health.get("status", "unknown"),
            "provider_latency_ms": health.get("latency_ms"),
            "extraction_backlog": backlog,
            "storage_usage": {
                "total_memories": total_memories,
                "capacity_percent": round(capacity_percent, 2),
                "max_per_entity": max_memories,
            },
            "last_extraction": last_extraction.isoformat() if last_extraction else None,
            "recommendations": recommendations,
            "capabilities": provider.get_capabilities(),
        }

    def get_retrieval_metrics(self, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Get memory retrieval hit rate metrics.

        Args:
            ecosystem_id: Optional ecosystem filter. If None, returns all.

        Returns:
            Dict with retrieval statistics including hit rates.
        """
        from modules.conversations.memory_store import get_retrieval_metrics

        return get_retrieval_metrics(ecosystem_id)

    def get_ecosystem_memory_summary(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get a summary of memory usage for an ecosystem.

        Args:
            ecosystem_id: Ecosystem ID

        Returns:
            Summary dict with memory counts and distribution
        """
        # Total memories
        total = self.db.query(func.count(AgentMemory.id)).filter(
            AgentMemory.ecosystem_id == ecosystem_id
        ).scalar() or 0

        # By entity type
        by_entity_type = dict(
            self.db.query(
                AgentMemory.entity_type,
                func.count(AgentMemory.id)
            ).filter(
                AgentMemory.ecosystem_id == ecosystem_id
            ).group_by(AgentMemory.entity_type).all()
        )

        # By category
        by_category = dict(
            self.db.query(
                AgentMemory.memory_category,
                func.count(AgentMemory.id)
            ).filter(
                AgentMemory.ecosystem_id == ecosystem_id
            ).group_by(AgentMemory.memory_category).all()
        )

        # Recent activity (last 7 days)
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        recent_created = self.db.query(func.count(AgentMemory.id)).filter(
            and_(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.created_at >= week_ago
            )
        ).scalar() or 0

        recent_accessed = self.db.query(func.count(AgentMemory.id)).filter(
            and_(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.last_accessed_at >= week_ago
            )
        ).scalar() or 0

        # Average importance
        avg_importance = self.db.query(
            func.avg(AgentMemory.importance_score)
        ).filter(
            AgentMemory.ecosystem_id == ecosystem_id
        ).scalar() or 0.5

        # Get provider info
        from modules.cascading_config import CascadingConfigManager
        config = CascadingConfigManager(self.db)
        provider_config = config.get_memory_provider_config(ecosystem_id)

        # Get retrieval hit rate metrics
        retrieval_metrics = self.get_retrieval_metrics(ecosystem_id)

        return {
            "ecosystem_id": ecosystem_id,
            "provider": provider_config.get("provider", "native"),
            "total_memories": total,
            "by_entity_type": by_entity_type,
            "by_category": by_category,
            "recent_activity": {
                "created_last_7_days": recent_created,
                "accessed_last_7_days": recent_accessed,
            },
            "average_importance": round(avg_importance, 3),
            "retrieval": retrieval_metrics,
        }
