"""
Federated Content Access Service

Handles content access requests from remote federated instances,
enforcing access policies, rate limits, and audit logging.
"""

import logging
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class FederatedContentAccessService:
    """
    Service for handling federated content access.

    Provides:
    - Content discovery for remote agents
    - Content reading with access control
    - RAG queries against federated content
    - Rate limiting per instance
    - Audit logging for all access
    """

    # Default rate limit if not specified in policy
    DEFAULT_RATE_LIMIT_PER_DAY = 100

    # Operations that are allowed
    VALID_OPERATIONS = {"search", "read", "summarize", "rag_query", "list", "metadata"}

    def __init__(self, db: Session):
        self.db = db

    async def check_access(
        self,
        content_id: int,
        instance_id: str,
        operation: str,
        trust_level: str = "unknown",
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if a remote instance can perform an operation on content.

        Returns:
            (allowed, error_message)
        """
        from modules.models import Content, Ecosystem, FederatedPeer, FederatedContentAccess

        # Validate operation
        if operation not in self.VALID_OPERATIONS:
            return False, f"Invalid operation: {operation}"

        # Get content
        content = self.db.query(Content).filter(Content.id == content_id).first()
        if not content:
            return False, "Content not found"

        # Check ecosystem-level federation setting (Phase 1 privacy fix)
        if content.ecosystem_id:
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == content.ecosystem_id
            ).first()
            if ecosystem and not ecosystem.ap_federation_enabled:
                logger.warning(
                    f"[Federation] Content access denied: ecosystem '{ecosystem.slug}' "
                    f"has federation disabled (content_id={content_id})"
                )
                return False, f"Federation is disabled for ecosystem '{ecosystem.slug}'"

        # Check federated_access level
        access_level = content.federated_access or "none"

        if access_level == "none":
            return False, "Content not available for federated access"

        # Map operations to required access levels
        operation_requirements = {
            "search": ["discoverable", "readable", "writable"],
            "list": ["discoverable", "readable", "writable"],
            "metadata": ["discoverable", "readable", "writable"],
            "read": ["readable", "writable"],
            "summarize": ["readable", "writable"],
            "rag_query": ["readable", "writable"],
        }

        required_levels = operation_requirements.get(operation, ["readable"])
        if access_level not in required_levels:
            return False, f"Content access level '{access_level}' does not permit '{operation}'"

        # Check policy
        policy = content.federated_access_policy or {}

        # Check allowed instances
        allowed_instances = policy.get("allowed_instances", ["*"])
        if allowed_instances != ["*"] and instance_id not in allowed_instances:
            return False, "Instance not in allowed list"

        # Check trust level requirements
        allowed_trust_levels = policy.get("allowed_trust_levels", ["trusted", "verified"])
        if trust_level not in allowed_trust_levels and "*" not in allowed_trust_levels:
            return False, f"Trust level '{trust_level}' not permitted (requires: {allowed_trust_levels})"

        # Check allowed operations
        allowed_ops = policy.get("allowed_operations")
        if allowed_ops and operation not in allowed_ops:
            return False, f"Operation '{operation}' not permitted by policy"

        # Check rate limit
        rate_limit = policy.get("rate_limit_per_day", self.DEFAULT_RATE_LIMIT_PER_DAY)
        today = date.today()

        daily_count = self.db.query(func.count(FederatedContentAccess.id)).filter(
            and_(
                FederatedContentAccess.content_id == content_id,
                FederatedContentAccess.instance_id == instance_id,
                FederatedContentAccess.access_date == today,
                FederatedContentAccess.success == True,
            )
        ).scalar() or 0

        if daily_count >= rate_limit:
            return False, f"Rate limit exceeded ({daily_count}/{rate_limit} per day)"

        return True, None

    async def log_access(
        self,
        content_id: int,
        instance_id: str,
        operation: str,
        success: bool,
        *,
        instance_name: Optional[str] = None,
        peer_id: Optional[int] = None,
        agent_id: Optional[str] = None,
        agent_name: Optional[str] = None,
        trust_level: Optional[str] = None,
        query_text: Optional[str] = None,
        trace_id: Optional[str] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        response_bytes: Optional[int] = None,
        response_time_ms: Optional[int] = None,
        request_ip: Optional[str] = None,
        request_path: Optional[str] = None,
        conversation_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        request_metadata: Optional[Dict] = None,
    ) -> None:
        """Log a content access attempt."""
        from modules.models import FederatedContentAccess, Content

        try:
            # Get ecosystem_id from content if not provided
            if ecosystem_id is None:
                content = self.db.query(Content).filter(Content.id == content_id).first()
                if content:
                    ecosystem_id = content.ecosystem_id

            access_log = FederatedContentAccess(
                content_id=content_id,
                conversation_id=conversation_id,
                ecosystem_id=ecosystem_id,
                instance_id=instance_id,
                instance_name=instance_name,
                peer_id=peer_id,
                agent_id=agent_id,
                agent_name=agent_name,
                trust_level=trust_level,
                operation=operation,
                request_path=request_path,
                query_text=query_text,
                trace_id=trace_id,
                success=success,
                error_code=error_code,
                error_message=error_message,
                response_bytes=response_bytes,
                response_time_ms=response_time_ms,
                access_date=date.today(),
                request_ip=request_ip,
                request_metadata=request_metadata,
            )
            self.db.add(access_log)

            # Update denormalized count on content
            if success:
                self.db.query(Content).filter(Content.id == content_id).update(
                    {Content.federated_access_log_count: Content.federated_access_log_count + 1}
                )

            self.db.commit()
        except Exception as e:
            logger.error(f"Failed to log federated content access: {e}")
            self.db.rollback()

    async def search_content(
        self,
        instance_id: str,
        trust_level: str,
        *,
        query: Optional[str] = None,
        ecosystem_slug: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """
        Search for content available to a federated instance.

        Returns discoverable content matching the query.
        """
        from modules.models import Content, Ecosystem

        start_time = datetime.now(timezone.utc)

        # Build base query for federated content
        query_builder = self.db.query(Content).filter(
            Content.federated_access.in_(["discoverable", "readable", "writable"])
        )

        # Filter by ecosystem if specified
        if ecosystem_slug:
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.slug == ecosystem_slug
            ).first()
            if ecosystem:
                query_builder = query_builder.filter(Content.ecosystem_id == ecosystem.id)

        # Filter by category
        if category:
            query_builder = query_builder.filter(Content.category == category)

        # Text search (basic ILIKE for now, could use full-text search)
        if query:
            search_pattern = f"%{query}%"
            query_builder = query_builder.filter(
                Content.filename.ilike(search_pattern) |
                Content.slug.ilike(search_pattern)
            )

        # Get total count
        total = query_builder.count()

        # Apply pagination and get results
        contents = query_builder.order_by(Content.uploaded_at.desc()).offset(offset).limit(limit).all()

        # Filter by access policy (instance/trust level checks)
        accessible_contents = []
        for content in contents:
            allowed, _ = await self.check_access(
                content.id, instance_id, "search", trust_level
            )
            if allowed:
                accessible_contents.append(self._content_to_discovery_result(content))

        elapsed_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

        return {
            "results": accessible_contents,
            "total": total,
            "limit": limit,
            "offset": offset,
            "query": query,
            "elapsed_ms": elapsed_ms,
        }

    async def read_content(
        self,
        content_id: int,
        instance_id: str,
        trust_level: str,
        *,
        agent_id: Optional[str] = None,
        agent_name: Optional[str] = None,
        trace_id: Optional[str] = None,
        request_ip: Optional[str] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Read content for a federated instance.

        Returns:
            (content_data, error_message)
        """
        from modules.models import Content, FederatedPeer

        start_time = datetime.now(timezone.utc)

        # Check access
        allowed, error = await self.check_access(content_id, instance_id, "read", trust_level)

        # Get peer info
        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        if not allowed:
            await self.log_access(
                content_id=content_id,
                instance_id=instance_id,
                operation="read",
                success=False,
                instance_name=peer.display_name if peer else None,
                peer_id=peer.id if peer else None,
                agent_id=agent_id,
                agent_name=agent_name,
                trust_level=trust_level,
                trace_id=trace_id,
                error_code="access_denied",
                error_message=error,
                request_ip=request_ip,
            )
            return None, error

        # Get content
        content = self.db.query(Content).filter(Content.id == content_id).first()
        if not content:
            return None, "Content not found"

        # Build response
        result = self._content_to_read_result(content)

        elapsed_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

        # Log successful access
        await self.log_access(
            content_id=content_id,
            instance_id=instance_id,
            operation="read",
            success=True,
            instance_name=peer.display_name if peer else None,
            peer_id=peer.id if peer else None,
            agent_id=agent_id,
            agent_name=agent_name,
            trust_level=trust_level,
            trace_id=trace_id,
            response_time_ms=elapsed_ms,
            request_ip=request_ip,
        )

        return result, None

    async def rag_query(
        self,
        content_ids: List[int],
        query: str,
        instance_id: str,
        trust_level: str,
        *,
        agent_id: Optional[str] = None,
        agent_name: Optional[str] = None,
        trace_id: Optional[str] = None,
        request_ip: Optional[str] = None,
        top_k: int = 5,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Execute a RAG query against federated content.

        Returns:
            (rag_results, error_message)
        """
        from modules.models import Content, FederatedPeer
        from modules.services.content_vector_service import ContentVectorService

        start_time = datetime.now(timezone.utc)

        # Check access for all content
        accessible_content_ids = []
        for content_id in content_ids:
            allowed, _ = await self.check_access(content_id, instance_id, "rag_query", trust_level)
            if allowed:
                accessible_content_ids.append(content_id)

        if not accessible_content_ids:
            return None, "No accessible content for RAG query"

        # Get peer info
        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        try:
            # Execute RAG query using content vector service
            vector_service = ContentVectorService(self.db)

            # Get content items to find their vector collections
            contents = self.db.query(Content).filter(
                Content.id.in_(accessible_content_ids)
            ).all()

            # Collect results from each content's vector collection
            all_results = []
            for content in contents:
                if content.vector_collection_id and content.vector_processing_status == "completed":
                    try:
                        results = await vector_service.search_content(
                            collection_id=content.vector_collection_id,
                            query=query,
                            top_k=top_k,
                        )
                        for result in results:
                            result["source_content_id"] = content.id
                            result["source_filename"] = content.filename
                            all_results.append(result)
                    except Exception as e:
                        logger.warning(f"RAG query failed for content {content.id}: {e}")

            # Sort by relevance score and limit
            all_results.sort(key=lambda x: x.get("score", 0), reverse=True)
            top_results = all_results[:top_k]

            elapsed_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

            # Log access for each content
            for content_id in accessible_content_ids:
                await self.log_access(
                    content_id=content_id,
                    instance_id=instance_id,
                    operation="rag_query",
                    success=True,
                    instance_name=peer.display_name if peer else None,
                    peer_id=peer.id if peer else None,
                    agent_id=agent_id,
                    agent_name=agent_name,
                    trust_level=trust_level,
                    query_text=query,
                    trace_id=trace_id,
                    response_time_ms=elapsed_ms,
                    request_ip=request_ip,
                )

            return {
                "query": query,
                "results": top_results,
                "content_count": len(accessible_content_ids),
                "elapsed_ms": elapsed_ms,
            }, None

        except Exception as e:
            logger.exception(f"RAG query failed: {e}")
            return None, f"RAG query failed: {str(e)}"

    async def list_accessible_content(
        self,
        instance_id: str,
        trust_level: str,
        *,
        ecosystem_id: Optional[int] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        List all content accessible to a federated instance.

        Used for building content catalogs for remote agents.
        """
        from modules.models import Content

        # Query for federated content
        query = self.db.query(Content).filter(
            Content.federated_access.in_(["discoverable", "readable", "writable"])
        )

        if ecosystem_id:
            query = query.filter(Content.ecosystem_id == ecosystem_id)

        contents = query.order_by(Content.uploaded_at.desc()).limit(limit).all()

        # Filter by policy
        results = []
        for content in contents:
            allowed, _ = await self.check_access(content.id, instance_id, "list", trust_level)
            if allowed:
                results.append(self._content_to_discovery_result(content))

        return results

    def _content_to_discovery_result(self, content) -> Dict[str, Any]:
        """Convert content to discovery result (minimal info for search)."""
        return {
            "id": content.id,
            "slug": content.slug,
            "filename": content.filename,
            "category": content.category,
            "ecosystem_id": content.ecosystem_id,
            "ecosystem_slug": content.ecosystem.slug if content.ecosystem else None,
            "federated_access": content.federated_access,
            "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
            "has_vectors": content.vector_processing_status == "completed",
        }

    def _content_to_read_result(self, content) -> Dict[str, Any]:
        """Convert content to read result (full info)."""
        policy = content.federated_access_policy or {}
        redact_fields = policy.get("redact_fields", [])

        result = {
            "id": content.id,
            "slug": content.slug,
            "filename": content.filename,
            "path": content.path,
            "category": content.category,
            "ecosystem_id": content.ecosystem_id,
            "ecosystem_slug": content.ecosystem.slug if content.ecosystem else None,
            "federated_access": content.federated_access,
            "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
            "vector_status": content.vector_processing_status,
            "has_vectors": content.vector_processing_status == "completed",
        }

        # Add author info if not redacted
        if "author" not in redact_fields:
            if content.created_by_user:
                result["created_by"] = {
                    "type": "user",
                    "name": content.created_by_user.display_name,
                }
            elif content.created_by_agent:
                result["created_by"] = {
                    "type": "agent",
                    "name": content.created_by_agent.name,
                }

        return result


def get_content_access_service(db: Session) -> FederatedContentAccessService:
    """Factory function for content access service."""
    return FederatedContentAccessService(db)
