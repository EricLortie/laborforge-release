"""
Fetch State Manager for Data Source Tools

Tracks paginated fetch sessions in Redis with automatic TTL cleanup.
Supports aggregation across multiple fetch_page calls.
"""

import json
import logging
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# TTL for fetch sessions (1 hour)
FETCH_SESSION_TTL = 3600


@dataclass
class FetchRecord:
    """Record of a single fetch_page call."""
    fetch_id: str
    source_id: str
    endpoint: str
    params: Dict[str, Any]
    cursor: Optional[str]
    results_count: int
    sample: List[Dict[str, Any]]  # First few results for aggregation
    timestamp: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FetchRecord":
        return cls(**data)


@dataclass
class FetchSession:
    """Aggregated state across multiple fetches for a source."""
    session_id: str
    source_id: str
    ecosystem_id: int
    fetches: List[FetchRecord] = field(default_factory=list)
    total_records: int = 0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "source_id": self.source_id,
            "ecosystem_id": self.ecosystem_id,
            "fetches": [f.to_dict() for f in self.fetches],
            "total_records": self.total_records,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FetchSession":
        fetches = [FetchRecord.from_dict(f) for f in data.get("fetches", [])]
        return cls(
            session_id=data["session_id"],
            source_id=data["source_id"],
            ecosystem_id=data["ecosystem_id"],
            fetches=fetches,
            total_records=data.get("total_records", 0),
            created_at=data.get("created_at", datetime.now(timezone.utc).isoformat()),
        )


class FetchStateManager:
    """
    Manages fetch state in Redis for paginated data source queries.

    State is keyed by ecosystem_id + source_id to allow multiple
    concurrent fetch sessions per ecosystem.
    """

    def __init__(self):
        self._redis = None

    def _get_redis(self):
        """Lazy Redis connection via cache manager."""
        if self._redis is None:
            try:
                from modules.cache_manager import cache_manager
                if cache_manager._is_available():
                    self._redis = cache_manager.redis_client
            except Exception as e:
                logger.warning(f"Redis not available for fetch state: {e}")
                self._redis = None
        return self._redis

    def _session_key(self, ecosystem_id: int, source_id: str) -> str:
        """Generate Redis key for a fetch session."""
        return f"fetch_session:{ecosystem_id}:{source_id}"

    def _fetch_key(self, fetch_id: str) -> str:
        """Generate Redis key for a single fetch record."""
        return f"fetch_record:{fetch_id}"

    def generate_fetch_id(self) -> str:
        """Generate unique fetch ID."""
        return f"f_{uuid.uuid4().hex[:12]}"

    def generate_session_id(self) -> str:
        """Generate unique session ID."""
        return f"s_{uuid.uuid4().hex[:12]}"

    async def record_fetch(
        self,
        ecosystem_id: int,
        source_id: str,
        endpoint: str,
        params: Dict[str, Any],
        cursor: Optional[str],
        results: List[Dict[str, Any]],
    ) -> str:
        """
        Record a fetch_page result and return fetch_id.

        Args:
            ecosystem_id: Ecosystem making the request
            source_id: Data source identifier
            endpoint: API endpoint called
            params: Query parameters used
            cursor: Pagination cursor (if any)
            results: Results from this page

        Returns:
            fetch_id for this fetch
        """
        redis = self._get_redis()
        fetch_id = self.generate_fetch_id()

        # Create fetch record with sample (first 5 results)
        record = FetchRecord(
            fetch_id=fetch_id,
            source_id=source_id,
            endpoint=endpoint,
            params=params,
            cursor=cursor,
            results_count=len(results),
            sample=results[:5] if results else [],
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

        if redis:
            try:
                # Get or create session
                session_key = self._session_key(ecosystem_id, source_id)
                session_data = redis.get(session_key)

                if session_data:
                    session = FetchSession.from_dict(json.loads(session_data))
                else:
                    session = FetchSession(
                        session_id=self.generate_session_id(),
                        source_id=source_id,
                        ecosystem_id=ecosystem_id,
                    )

                # Add this fetch to session
                session.fetches.append(record)
                session.total_records += len(results)

                # Store updated session
                redis.setex(
                    session_key,
                    FETCH_SESSION_TTL,
                    json.dumps(session.to_dict()),
                )

                # Also store individual fetch record
                redis.setex(
                    self._fetch_key(fetch_id),
                    FETCH_SESSION_TTL,
                    json.dumps(record.to_dict()),
                )

            except Exception as e:
                logger.warning(f"Failed to store fetch state in Redis: {e}")

        return fetch_id

    async def get_session(
        self,
        ecosystem_id: int,
        source_id: str,
    ) -> Optional[FetchSession]:
        """Get fetch session for a source."""
        redis = self._get_redis()
        if not redis:
            return None

        try:
            session_key = self._session_key(ecosystem_id, source_id)
            session_data = redis.get(session_key)

            if session_data:
                return FetchSession.from_dict(json.loads(session_data))
        except Exception as e:
            logger.warning(f"Failed to get fetch session: {e}")

        return None

    async def get_fetch(self, fetch_id: str) -> Optional[FetchRecord]:
        """Get a single fetch record by ID."""
        redis = self._get_redis()
        if not redis:
            return None

        try:
            fetch_data = redis.get(self._fetch_key(fetch_id))
            if fetch_data:
                return FetchRecord.from_dict(json.loads(fetch_data))
        except Exception as e:
            logger.warning(f"Failed to get fetch record: {e}")

        return None

    async def aggregate_session(
        self,
        ecosystem_id: int,
        source_id: str,
    ) -> Dict[str, Any]:
        """
        Aggregate statistics across all fetches for a source.

        Returns summary suitable for agent synthesis decisions.
        """
        session = await self.get_session(ecosystem_id, source_id)

        if not session or not session.fetches:
            return {
                "status": "no_data",
                "message": "No fetch data found for this source",
            }

        # Collect all samples
        all_samples = []
        for fetch in session.fetches:
            all_samples.extend(fetch.sample)

        # Extract unique field names from samples
        field_names = set()
        for sample in all_samples:
            if isinstance(sample, dict):
                field_names.update(sample.keys())

        # Build aggregation
        return {
            "status": "success",
            "session_id": session.session_id,
            "source_id": source_id,
            "total_records": session.total_records,
            "pages_fetched": len(session.fetches),
            "endpoints_used": list(set(f.endpoint for f in session.fetches)),
            "fields_observed": sorted(field_names),
            "sample_records": all_samples[:10],  # Representative sample
            "first_fetch": session.fetches[0].timestamp if session.fetches else None,
            "last_fetch": session.fetches[-1].timestamp if session.fetches else None,
            "ready_for_synthesis": session.total_records > 0,
            "recommendation": self._generate_recommendation(session),
        }

    def _generate_recommendation(self, session: FetchSession) -> str:
        """Generate a recommendation for the agent."""
        total = session.total_records
        pages = len(session.fetches)

        if total == 0:
            return "No data fetched yet. Try adjusting query parameters."
        elif total < 10:
            return f"Small dataset ({total} records). May need broader query or different source."
        elif total < 100:
            return f"Moderate dataset ({total} records across {pages} pages). Good for focused analysis."
        elif total < 1000:
            return f"Large dataset ({total} records). Consider grouping/aggregating before synthesis."
        else:
            return f"Very large dataset ({total} records). Use transform_data to reduce before synthesis."

    async def clear_session(self, ecosystem_id: int, source_id: str) -> bool:
        """Clear fetch session for a source."""
        redis = self._get_redis()
        if not redis:
            return False

        try:
            session_key = self._session_key(ecosystem_id, source_id)
            redis.delete(session_key)
            return True
        except Exception as e:
            logger.warning(f"Failed to clear fetch session: {e}")
            return False


# Singleton instance
_fetch_state_manager: Optional[FetchStateManager] = None


def get_fetch_state_manager() -> FetchStateManager:
    """Get singleton fetch state manager."""
    global _fetch_state_manager
    if _fetch_state_manager is None:
        _fetch_state_manager = FetchStateManager()
    return _fetch_state_manager
