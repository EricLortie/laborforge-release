"""
MCP Elicitation Manager

Manages the lifecycle of elicitation requests.
"""

import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List, Callable, Awaitable

from modules.mcp.elicitation.models import (
    ElicitationMode,
    ElicitationState,
    ElicitationRequest,
    ElicitationResult,
    ElicitationInfo,
    validate_form_schema,
)

logger = logging.getLogger(__name__)

# Default elicitation TTL (5 minutes)
DEFAULT_ELICITATION_TTL_SECONDS = 300

# Redis key prefix for elicitations
ELICITATION_KEY_PREFIX = "mcp:elicitation:"


class ElicitationManager:
    """
    Manages MCP elicitation lifecycle.

    Provides:
    - Create form and URL elicitations
    - Track pending elicitations
    - Complete elicitations with user data
    - Callback notifications

    Usage:
        manager = ElicitationManager.get_default()

        # Server creates elicitation
        elicitation = await manager.create_form_elicitation(
            session_id="session-123",
            schema={"type": "object", "properties": {...}},
            title="Enter details",
        )

        # Client completes elicitation
        result = await manager.complete_elicitation(
            elicitation_id=elicitation.elicitation_id,
            data={"name": "John", "email": "john@example.com"},
        )
    """

    def __init__(self, redis_client=None):
        """
        Initialize elicitation manager.

        Args:
            redis_client: Redis client for state persistence
        """
        self._redis = redis_client

        # In-memory storage
        self._elicitations: Dict[str, ElicitationInfo] = {}

        # Completion callbacks (task_id -> callbacks)
        self._callbacks: Dict[str, List[Callable[[ElicitationResult], Awaitable[None]]]] = {}

    @classmethod
    def get_default(cls) -> "ElicitationManager":
        """Get default elicitation manager."""
        try:
            from modules.cache_manager import get_redis_client
            redis_client = get_redis_client()
            return cls(redis_client=redis_client)
        except Exception as e:
            logger.warning(f"Failed to get Redis client for elicitations: {e}")
            return cls(redis_client=None)

    def _generate_elicitation_id(self) -> str:
        """Generate a unique elicitation ID."""
        return f"elicit_{secrets.token_urlsafe(24)}"

    async def create_form_elicitation(
        self,
        session_id: Optional[str],
        schema: Dict[str, Any],
        title: Optional[str] = None,
        description: Optional[str] = None,
        task_id: Optional[str] = None,
        ttl: int = DEFAULT_ELICITATION_TTL_SECONDS,
    ) -> ElicitationRequest:
        """
        Create a form-mode elicitation.

        Args:
            session_id: Associated session ID
            schema: JSON Schema for the form (restricted subset)
            title: Form title
            description: Optional form description
            task_id: Associated MCP task ID
            ttl: Time-to-live in seconds

        Returns:
            ElicitationRequest

        Raises:
            ValueError: If schema is invalid
        """
        # Validate schema
        valid, error = validate_form_schema(schema)
        if not valid:
            raise ValueError(f"Invalid form schema: {error}")

        now = datetime.now(timezone.utc)

        request = ElicitationRequest(
            elicitation_id=self._generate_elicitation_id(),
            session_id=session_id,
            task_id=task_id,
            mode=ElicitationMode.FORM,
            schema=schema,
            title=title,
            description=description,
            state=ElicitationState.PENDING,
            created_at=now,
            expires_at=now + timedelta(seconds=ttl),
        )

        info = ElicitationInfo(request=request)
        await self._persist_elicitation(info)

        logger.info(
            f"Created form elicitation {request.elicitation_id[:16]}... "
            f"for session {session_id[:8] if session_id else 'None'}..."
        )

        return request

    async def create_url_elicitation(
        self,
        session_id: Optional[str],
        url: str,
        title: Optional[str] = None,
        description: Optional[str] = None,
        task_id: Optional[str] = None,
        ttl: int = DEFAULT_ELICITATION_TTL_SECONDS,
    ) -> ElicitationRequest:
        """
        Create a URL-mode elicitation.

        Used for OAuth flows or sensitive data entry via external URLs.

        Args:
            session_id: Associated session ID
            url: External URL to redirect to
            title: Link/button title
            description: Optional description
            task_id: Associated MCP task ID
            ttl: Time-to-live in seconds

        Returns:
            ElicitationRequest
        """
        now = datetime.now(timezone.utc)

        request = ElicitationRequest(
            elicitation_id=self._generate_elicitation_id(),
            session_id=session_id,
            task_id=task_id,
            mode=ElicitationMode.URL,
            url=url,
            title=title,
            description=description,
            state=ElicitationState.PENDING,
            created_at=now,
            expires_at=now + timedelta(seconds=ttl),
        )

        info = ElicitationInfo(request=request)
        await self._persist_elicitation(info)

        logger.info(
            f"Created URL elicitation {request.elicitation_id[:16]}... "
            f"for session {session_id[:8] if session_id else 'None'}..."
        )

        return request

    async def get_elicitation(self, elicitation_id: str) -> Optional[ElicitationInfo]:
        """Get an elicitation by ID."""
        # Check Redis first
        if self._redis:
            try:
                key = f"{ELICITATION_KEY_PREFIX}{elicitation_id}"
                data = self._redis.get(key)
                if data:
                    info_data = json.loads(data)
                    request = ElicitationRequest.from_dict(info_data["request"])
                    result = None
                    if info_data.get("result"):
                        result = ElicitationResult(**info_data["result"])
                    return ElicitationInfo(request=request, result=result)
            except Exception as e:
                logger.error(f"Redis error getting elicitation: {e}")

        # Fallback to memory
        return self._elicitations.get(elicitation_id)

    async def complete_elicitation(
        self,
        elicitation_id: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> Optional[ElicitationResult]:
        """
        Complete an elicitation with user-provided data.

        Args:
            elicitation_id: Elicitation ID
            data: User-provided form data (for form mode)

        Returns:
            ElicitationResult if successful, None if not found or expired
        """
        info = await self.get_elicitation(elicitation_id)
        if not info:
            return None

        if info.request.is_expired():
            info.request.state = ElicitationState.EXPIRED
            await self._persist_elicitation(info)
            return None

        if not info.is_pending():
            logger.warning(f"Elicitation {elicitation_id} is not pending")
            return None

        # Validate form data against schema if form mode
        if info.request.mode == ElicitationMode.FORM and info.request.schema:
            try:
                import jsonschema
                jsonschema.validate(data, info.request.schema)
            except jsonschema.ValidationError as e:
                logger.warning(f"Form validation failed: {e.message}")
                raise ValueError(f"Form validation failed: {e.message}")
            except ImportError:
                # jsonschema not installed, skip validation
                pass

        # Create result
        result = ElicitationResult(
            elicitation_id=elicitation_id,
            state=ElicitationState.COMPLETED,
            data=data,
            completed_at=datetime.now(timezone.utc),
        )

        # Update info
        info.request.state = ElicitationState.COMPLETED
        info.result = result

        await self._persist_elicitation(info)

        # Notify callbacks
        await self._notify_completion(info)

        logger.info(f"Elicitation {elicitation_id[:16]}... completed")

        return result

    async def cancel_elicitation(self, elicitation_id: str) -> bool:
        """
        Cancel an elicitation.

        Args:
            elicitation_id: Elicitation ID

        Returns:
            True if cancelled, False if not found or not pending
        """
        info = await self.get_elicitation(elicitation_id)
        if not info:
            return False

        if not info.is_pending():
            return False

        info.request.state = ElicitationState.CANCELLED
        info.result = ElicitationResult(
            elicitation_id=elicitation_id,
            state=ElicitationState.CANCELLED,
            completed_at=datetime.now(timezone.utc),
        )

        await self._persist_elicitation(info)

        # Notify callbacks
        await self._notify_completion(info)

        logger.info(f"Elicitation {elicitation_id[:16]}... cancelled")

        return True

    async def list_pending(
        self,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> List[ElicitationRequest]:
        """
        List pending elicitations.

        Args:
            session_id: Filter by session ID
            task_id: Filter by task ID

        Returns:
            List of pending ElicitationRequest objects
        """
        pending = []

        for info in self._elicitations.values():
            if not info.is_pending():
                continue
            if info.request.is_expired():
                continue
            if session_id and info.request.session_id != session_id:
                continue
            if task_id and info.request.task_id != task_id:
                continue
            pending.append(info.request)

        return pending

    def subscribe_completion(
        self,
        task_id: str,
        callback: Callable[[ElicitationResult], Awaitable[None]],
    ) -> Callable[[], None]:
        """
        Subscribe to elicitation completion for a task.

        Args:
            task_id: Task ID to subscribe to
            callback: Async function to call on completion

        Returns:
            Unsubscribe function
        """
        if task_id not in self._callbacks:
            self._callbacks[task_id] = []
        self._callbacks[task_id].append(callback)

        def unsubscribe():
            if task_id in self._callbacks:
                if callback in self._callbacks[task_id]:
                    self._callbacks[task_id].remove(callback)

        return unsubscribe

    async def _persist_elicitation(self, info: ElicitationInfo) -> None:
        """Persist elicitation to storage."""
        elicitation_id = info.request.elicitation_id

        # Calculate TTL
        if info.request.expires_at:
            ttl = int((info.request.expires_at - datetime.now(timezone.utc)).total_seconds())
            if ttl <= 0:
                ttl = 60  # Minimum 60 seconds for cleanup
        else:
            ttl = DEFAULT_ELICITATION_TTL_SECONDS

        # Prepare data
        data = {
            "request": info.request.to_dict(),
            "result": info.result.to_dict() if info.result else None,
        }

        # Save to Redis
        if self._redis:
            try:
                key = f"{ELICITATION_KEY_PREFIX}{elicitation_id}"
                self._redis.setex(key, ttl, json.dumps(data))
            except Exception as e:
                logger.error(f"Redis error persisting elicitation: {e}")

        # Always keep in memory
        self._elicitations[elicitation_id] = info

    async def _notify_completion(self, info: ElicitationInfo) -> None:
        """Notify completion callbacks."""
        if not info.request.task_id:
            return

        callbacks = self._callbacks.get(info.request.task_id, [])
        for callback in callbacks:
            try:
                if info.result:
                    await callback(info.result)
            except Exception as e:
                logger.error(f"Error in elicitation callback: {e}")

    async def cleanup_expired(self) -> int:
        """
        Clean up expired elicitations.

        Returns:
            Number of elicitations cleaned up
        """
        expired = []
        for elicitation_id, info in self._elicitations.items():
            if info.request.is_expired() and info.is_pending():
                expired.append(elicitation_id)

        for elicitation_id in expired:
            info = self._elicitations[elicitation_id]
            info.request.state = ElicitationState.EXPIRED
            del self._elicitations[elicitation_id]

        if expired:
            logger.info(f"Cleaned up {len(expired)} expired elicitations")

        return len(expired)

    def stats(self) -> Dict[str, Any]:
        """Get elicitation manager statistics."""
        by_state = {}
        for info in self._elicitations.values():
            state = info.request.state.value
            by_state[state] = by_state.get(state, 0) + 1

        return {
            "total_elicitations": len(self._elicitations),
            "by_state": by_state,
            "redis_connected": self._redis is not None,
        }


# Singleton instance
_elicitation_manager: Optional[ElicitationManager] = None


def get_elicitation_manager() -> ElicitationManager:
    """Get the singleton elicitation manager instance."""
    global _elicitation_manager
    if _elicitation_manager is None:
        _elicitation_manager = ElicitationManager.get_default()
    return _elicitation_manager
