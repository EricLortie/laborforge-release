"""
Private Content Service
Handles creation, access control, and sharing of private content.

Private content is only visible to:
1. The creator (user or agent)
2. Entities explicitly shared with via ContentSharing records

This service provides:
- Private content creation with automatic private collection indexing
- Sharing management (share, revoke, list shares)
- Access verification for queries
- Citation tracking for private content
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from modules.models import Content, Agent, User
from modules.models.vector_db import (
    ContentSharing,
    EcosystemDocument,
    EcosystemVectorCollection,
    ChunkCitation,
)
from modules.services.tiered_collection_manager import TieredCollectionManager, SearchTier

logger = logging.getLogger(__name__)


class PrivateContentService:
    """
    Service for managing private content with sharing and access control.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the private content service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._collection_manager = TieredCollectionManager(db, ecosystem_id)

    async def create_private_content(
        self,
        filename: str,
        content_data: bytes,
        mime_type: str,
        *,
        owner_agent_id: Optional[int] = None,
        owner_user_id: Optional[int] = None,
        title: Optional[str] = None,
        category: Optional[str] = None,
        description: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        index_for_search: bool = True,
    ) -> Dict[str, Any]:
        """
        Create private content owned by an agent or user.

        Args:
            filename: Name of the file
            content_data: Raw content bytes
            mime_type: MIME type of the content
            owner_agent_id: Agent that owns the content
            owner_user_id: User that owns the content
            title: Optional title for the content
            category: Content category
            description: Content description
            metadata: Additional metadata
            index_for_search: Whether to index for RAG search

        Returns:
            Dict with creation result and content details
        """
        if not owner_agent_id and not owner_user_id:
            return {"success": False, "error": "Either owner_agent_id or owner_user_id is required"}

        try:
            # Create content record
            content = Content(
                ecosystem_id=self.ecosystem_id,
                filename=filename,
                mime_type=mime_type,
                title=title or filename,
                category=category or "private",
                description=description,
                # Privacy settings
                is_private=True,
                search_tier="private",
                private_owner_agent_id=owner_agent_id,
                private_owner_user_id=owner_user_id,
                # Metadata
                metadata=metadata or {},
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )

            self.db.add(content)
            self.db.flush()  # Get the ID

            # Store the file content
            storage_result = await self._store_content_file(content, content_data)
            if not storage_result.get("success"):
                self.db.rollback()
                return {"success": False, "error": storage_result.get("error", "Failed to store file")}

            content.path = storage_result["path"]
            content.file_size = len(content_data)

            # Index for search if requested
            if index_for_search:
                index_result = await self._index_private_content(content, content_data)
                if index_result.get("success"):
                    content.vector_processing_status = "completed"
                    content.vector_document_id = index_result.get("document_id")
                    content.vector_collection_id = index_result.get("collection_id")
                else:
                    content.vector_processing_status = "pending"
                    logger.warning(f"Failed to index private content {content.id}: {index_result.get('error')}")

            self.db.commit()

            return {
                "success": True,
                "content_id": content.id,
                "filename": content.filename,
                "is_private": True,
                "owner_agent_id": owner_agent_id,
                "owner_user_id": owner_user_id,
                "indexed": index_for_search and content.vector_processing_status == "completed",
            }

        except Exception as e:
            logger.error(f"Error creating private content: {e}", exc_info=True)
            self.db.rollback()
            return {"success": False, "error": str(e)}

    async def _store_content_file(
        self,
        content: Content,
        content_data: bytes,
    ) -> Dict[str, Any]:
        """Store content file using the configured storage provider."""
        try:
            from modules.services.file_storage_service import FileStorageService

            storage = FileStorageService(self.db, self.ecosystem_id)
            result = await storage.store_file(
                content_data,
                content.filename,
                content.mime_type,
                {"content_id": content.id, "is_private": True},
            )

            return {"success": True, "path": result.get("path")}

        except Exception as e:
            logger.error(f"Error storing private content file: {e}")
            return {"success": False, "error": str(e)}

    async def _index_private_content(
        self,
        content: Content,
        content_data: bytes,
    ) -> Dict[str, Any]:
        """Index content in the private collection for RAG search."""
        try:
            # Ensure private collection exists
            collection = await self._collection_manager.ensure_collection_exists(
                SearchTier.PRIVATE,
                agent_id=content.private_owner_agent_id,
                user_id=content.private_owner_user_id,
            )

            if not collection:
                return {"success": False, "error": "Could not create private collection"}

            # Create EcosystemDocument record
            from modules.document_processor import DocumentProcessor

            processor = DocumentProcessor(self.db, self.ecosystem_id)
            result = await processor.process_content(
                content,
                content_data,
                collection_name=collection.collection_name,
            )

            if result.get("success"):
                return {
                    "success": True,
                    "document_id": result.get("document_id"),
                    "collection_id": collection.id,
                    "chunks_created": result.get("chunks_created", 0),
                }
            else:
                return {"success": False, "error": result.get("error")}

        except Exception as e:
            logger.error(f"Error indexing private content: {e}")
            return {"success": False, "error": str(e)}

    def share_content(
        self,
        content_id: int,
        owner_agent_id: int,
        *,
        share_with_agent_id: Optional[int] = None,
        share_with_user_id: Optional[int] = None,
        share_with_team_id: Optional[int] = None,
        share_with_ecosystem_id: Optional[int] = None,
        permission_level: str = "read",
        expires_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Share private content with another entity.

        Args:
            content_id: ID of the content to share
            owner_agent_id: Agent sharing the content (must be owner)
            share_with_agent_id: Target agent
            share_with_user_id: Target user
            share_with_team_id: Target team
            share_with_ecosystem_id: Target ecosystem
            permission_level: read, comment, or edit
            expires_days: Days until sharing expires

        Returns:
            Dict with sharing result
        """
        try:
            # Verify content exists and ownership
            content = self.db.query(Content).filter(
                Content.id == content_id,
                Content.ecosystem_id == self.ecosystem_id,
            ).first()

            if not content:
                return {"success": False, "error": "Content not found"}

            if not content.is_private:
                return {"success": False, "error": "Content is not private"}

            if content.private_owner_agent_id != owner_agent_id:
                return {"success": False, "error": "Only the owner can share this content"}

            # Calculate expiration
            expires_at = None
            if expires_days:
                expires_at = datetime.now(timezone.utc) + timedelta(days=expires_days)

            # Check for existing sharing
            existing = self.db.query(ContentSharing).filter(
                ContentSharing.content_id == content_id,
                or_(
                    ContentSharing.shared_with_agent_id == share_with_agent_id,
                    ContentSharing.shared_with_user_id == share_with_user_id,
                    ContentSharing.shared_with_team_id == share_with_team_id,
                    ContentSharing.shared_with_ecosystem_id == share_with_ecosystem_id,
                ),
            ).first()

            if existing:
                # Update existing sharing
                existing.permission_level = permission_level
                existing.expires_at = expires_at
                existing.shared_at = datetime.now(timezone.utc)
                self.db.commit()
                return {
                    "success": True,
                    "sharing_id": existing.id,
                    "updated": True,
                }

            # Create new sharing
            sharing = ContentSharing(
                content_id=content_id,
                shared_with_agent_id=share_with_agent_id,
                shared_with_user_id=share_with_user_id,
                shared_with_team_id=share_with_team_id,
                shared_with_ecosystem_id=share_with_ecosystem_id,
                permission_level=permission_level,
                shared_by_agent_id=owner_agent_id,
                shared_at=datetime.now(timezone.utc),
                expires_at=expires_at,
            )

            self.db.add(sharing)
            self.db.commit()

            return {
                "success": True,
                "sharing_id": sharing.id,
                "updated": False,
            }

        except Exception as e:
            logger.error(f"Error sharing content: {e}", exc_info=True)
            self.db.rollback()
            return {"success": False, "error": str(e)}

    def revoke_sharing(
        self,
        content_id: int,
        owner_agent_id: int,
        sharing_id: Optional[int] = None,
        *,
        revoke_agent_id: Optional[int] = None,
        revoke_user_id: Optional[int] = None,
        revoke_team_id: Optional[int] = None,
        revoke_all: bool = False,
    ) -> Dict[str, Any]:
        """
        Revoke sharing of private content.

        Args:
            content_id: ID of the content
            owner_agent_id: Agent revoking (must be owner)
            sharing_id: Specific sharing to revoke
            revoke_agent_id: Revoke sharing with specific agent
            revoke_user_id: Revoke sharing with specific user
            revoke_team_id: Revoke sharing with specific team
            revoke_all: Revoke all sharings

        Returns:
            Dict with revocation result
        """
        try:
            # Verify ownership
            content = self.db.query(Content).filter(
                Content.id == content_id,
                Content.ecosystem_id == self.ecosystem_id,
            ).first()

            if not content or content.private_owner_agent_id != owner_agent_id:
                return {"success": False, "error": "Not authorized to revoke sharing"}

            query = self.db.query(ContentSharing).filter(
                ContentSharing.content_id == content_id
            )

            if sharing_id:
                query = query.filter(ContentSharing.id == sharing_id)
            elif revoke_agent_id:
                query = query.filter(ContentSharing.shared_with_agent_id == revoke_agent_id)
            elif revoke_user_id:
                query = query.filter(ContentSharing.shared_with_user_id == revoke_user_id)
            elif revoke_team_id:
                query = query.filter(ContentSharing.shared_with_team_id == revoke_team_id)
            elif not revoke_all:
                return {"success": False, "error": "Must specify what to revoke"}

            count = query.delete()
            self.db.commit()

            return {
                "success": True,
                "revoked_count": count,
            }

        except Exception as e:
            logger.error(f"Error revoking sharing: {e}", exc_info=True)
            self.db.rollback()
            return {"success": False, "error": str(e)}

    def get_sharings(
        self,
        content_id: int,
        owner_agent_id: int,
    ) -> Dict[str, Any]:
        """
        Get all sharings for a piece of content.

        Args:
            content_id: ID of the content
            owner_agent_id: Owner agent (for verification)

        Returns:
            Dict with list of sharings
        """
        try:
            # Verify ownership
            content = self.db.query(Content).filter(
                Content.id == content_id,
                Content.ecosystem_id == self.ecosystem_id,
            ).first()

            if not content or content.private_owner_agent_id != owner_agent_id:
                return {"success": False, "error": "Not authorized"}

            sharings = self.db.query(ContentSharing).filter(
                ContentSharing.content_id == content_id
            ).all()

            return {
                "success": True,
                "sharings": [
                    {
                        "id": s.id,
                        "shared_with_agent_id": s.shared_with_agent_id,
                        "shared_with_user_id": s.shared_with_user_id,
                        "shared_with_team_id": s.shared_with_team_id,
                        "shared_with_ecosystem_id": s.shared_with_ecosystem_id,
                        "permission_level": s.permission_level,
                        "shared_at": s.shared_at.isoformat() if s.shared_at else None,
                        "expires_at": s.expires_at.isoformat() if s.expires_at else None,
                        "access_count": s.access_count,
                    }
                    for s in sharings
                ],
            }

        except Exception as e:
            logger.error(f"Error getting sharings: {e}")
            return {"success": False, "error": str(e)}

    def can_access_content(
        self,
        content_id: int,
        *,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        team_ids: Optional[List[int]] = None,
    ) -> bool:
        """
        Check if an entity can access private content.

        Args:
            content_id: ID of the content
            agent_id: Agent attempting access
            user_id: User attempting access
            team_ids: Teams the accessor belongs to

        Returns:
            True if access is allowed
        """
        try:
            content = self.db.query(Content).filter(
                Content.id == content_id,
            ).first()

            if not content:
                return False

            # Not private = accessible (subject to other checks)
            if not content.is_private:
                return True

            # Check ownership
            if agent_id and content.private_owner_agent_id == agent_id:
                return True
            if user_id and content.private_owner_user_id == user_id:
                return True

            # Check sharing records
            query = self.db.query(ContentSharing).filter(
                ContentSharing.content_id == content_id,
                or_(
                    ContentSharing.expires_at.is_(None),
                    ContentSharing.expires_at > datetime.now(timezone.utc),
                ),
            )

            conditions = []
            if agent_id:
                conditions.append(ContentSharing.shared_with_agent_id == agent_id)
            if user_id:
                conditions.append(ContentSharing.shared_with_user_id == user_id)
            if team_ids:
                conditions.append(ContentSharing.shared_with_team_id.in_(team_ids))

            if conditions:
                query = query.filter(or_(*conditions))
                sharing = query.first()

                if sharing:
                    # Update access tracking
                    sharing.access_count = (sharing.access_count or 0) + 1
                    sharing.last_accessed_at = datetime.now(timezone.utc)
                    self.db.commit()
                    return True

            return False

        except Exception as e:
            logger.error(f"Error checking content access: {e}")
            return False

    def record_citation(
        self,
        chunk_id: str,
        document_id: int,
        conversation_id: int,
        agent_id: int,
        usage_type: str = "referenced",
    ) -> Dict[str, Any]:
        """
        Record that a chunk was cited in a conversation.

        Args:
            chunk_id: ID of the chunk cited
            document_id: ID of the source document
            conversation_id: ID of the conversation
            agent_id: ID of the citing agent
            usage_type: quoted, paraphrased, or referenced

        Returns:
            Dict with citation result
        """
        try:
            citation = ChunkCitation(
                chunk_id=chunk_id,
                document_id=document_id,
                conversation_id=conversation_id,
                agent_id=agent_id,
                usage_type=usage_type,
                cited_at=datetime.now(timezone.utc),
            )

            self.db.add(citation)

            # Update document citation stats
            document = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.id == document_id
            ).first()

            if document:
                document.citation_count = (document.citation_count or 0) + 1
                document.last_cited_at = datetime.now(timezone.utc)

            self.db.commit()

            return {
                "success": True,
                "citation_id": citation.id,
            }

        except Exception as e:
            logger.error(f"Error recording citation: {e}")
            self.db.rollback()
            return {"success": False, "error": str(e)}

    def get_content_citations(
        self,
        content_id: int,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Get citations for content.

        Args:
            content_id: ID of the content
            limit: Maximum citations to return

        Returns:
            Dict with citation list
        """
        try:
            content = self.db.query(Content).filter(
                Content.id == content_id,
                Content.ecosystem_id == self.ecosystem_id,
            ).first()

            if not content or not content.vector_document_id:
                return {"success": False, "error": "Content not found or not indexed"}

            citations = self.db.query(ChunkCitation).filter(
                ChunkCitation.document_id == content.vector_document_id
            ).order_by(
                ChunkCitation.cited_at.desc()
            ).limit(limit).all()

            return {
                "success": True,
                "citations": [
                    {
                        "id": c.id,
                        "chunk_id": c.chunk_id,
                        "conversation_id": c.conversation_id,
                        "agent_id": c.agent_id,
                        "usage_type": c.usage_type,
                        "cited_at": c.cited_at.isoformat() if c.cited_at else None,
                    }
                    for c in citations
                ],
                "total_citations": content.vector_document_id and self.db.query(ChunkCitation).filter(
                    ChunkCitation.document_id == content.vector_document_id
                ).count() or 0,
            }

        except Exception as e:
            logger.error(f"Error getting citations: {e}")
            return {"success": False, "error": str(e)}
