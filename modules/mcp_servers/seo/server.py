"""
SEO MCP Server - Core Implementation

Tool surface for agents to create/update standardized SEO metadata for public /discover/* pages.
Primary consumer: Summarizer agent (asynchronous post-summary hooks).
Migrated to standardized MCP framework.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

logger = logging.getLogger(__name__)


class SEOServer(BaseMCPServer):
    """
    SEO MCP Server implementation.

    Provides tools for managing SEO metadata for public pages.
    """

    SERVER_NAME = "seo-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "SEO metadata management for agents"

    @mcp_tool(
        name="upsert_seo_metadata",
        description="Upsert generated SEO metadata for a subject (Summarizer-driven). Writes generated_* fields.",
    )
    async def _upsert_seo_metadata(
        self,
        subject_type: str,
        subject_id: int,
        title: Optional[str] = None,
        description: Optional[str] = None,
        image_url: Optional[str] = None,
        page_type: Optional[str] = None,  # website | article | profile
        canonical_path: Optional[str] = None,
        source_summary_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Upsert generated SEO metadata for a subject.

        This writes generated_* fields; admin overrides are handled via the main API/UI.

        Args:
            subject_type: Type of subject (e.g., 'ecosystem', 'agent', 'content')
            subject_id: ID of the subject
            title: SEO title for the page
            description: SEO description (meta description)
            image_url: OG image URL
            page_type: Page type - 'website', 'article', or 'profile'
            canonical_path: Canonical URL path
            source_summary_id: ID of the summary that generated this metadata

        Returns:
            Status of the upsert operation
        """
        from modules.models import SeoMetadata

        if not subject_type or not subject_type.strip():
            return {"status": "error", "error": "subject_type is required"}
        if not subject_id or subject_id <= 0:
            return {"status": "error", "error": "subject_id must be a positive integer"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        subject_type = subject_type.strip().lower()

        # Truncate fields to match database column limits
        if title and len(title) > 255:
            title = title[:252] + "..."
        if description and len(description) > 500:
            description = description[:497] + "..."

        db = self._get_db_session()
        try:
            # Find existing metadata or create new
            existing = (
                db.query(SeoMetadata)
                .filter(
                    SeoMetadata.ecosystem_id == ecosystem_id,
                    SeoMetadata.subject_type == subject_type,
                    SeoMetadata.subject_id == subject_id,
                )
                .first()
            )

            if existing:
                # Update generated fields (don't overwrite admin overrides)
                if title is not None:
                    existing.generated_title = title
                if description is not None:
                    existing.generated_description = description
                if image_url is not None:
                    existing.generated_image_url = image_url
                if page_type is not None:
                    existing.generated_type = page_type
                if canonical_path is not None:
                    existing.generated_canonical_path = canonical_path
                if source_summary_id is not None:
                    existing.source_summary_id = source_summary_id

                existing.updated_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(existing)

                return {
                    "status": "success",
                    "action": "updated",
                    "metadata_id": existing.id,
                    "subject_type": subject_type,
                    "subject_id": subject_id,
                }
            else:
                # Create new metadata
                metadata = SeoMetadata(
                    ecosystem_id=ecosystem_id,
                    subject_type=subject_type,
                    subject_id=subject_id,
                    generated_title=title,
                    generated_description=description,
                    generated_image_url=image_url,
                    generated_type=page_type,
                    generated_canonical_path=canonical_path,
                    source_summary_id=source_summary_id,
                )
                db.add(metadata)
                db.commit()
                db.refresh(metadata)

                return {
                    "status": "success",
                    "action": "created",
                    "metadata_id": metadata.id,
                    "subject_type": subject_type,
                    "subject_id": subject_id,
                }

        except Exception as e:
            db.rollback()
            logger.exception(f"Failed to upsert SEO metadata: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_seo_metadata",
        description="Fetch the stored SEO metadata row for debugging/validation",
    )
    async def _get_seo_metadata(
        self,
        subject_type: str,
        subject_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fetch the stored SEO metadata row.

        Args:
            subject_type: Type of subject (e.g., 'ecosystem', 'agent', 'content')
            subject_id: ID of the subject

        Returns:
            SEO metadata if found, or error status
        """
        from modules.models import SeoMetadata

        if not subject_type or not subject_type.strip():
            return {"status": "error", "error": "subject_type is required"}
        if not subject_id or subject_id <= 0:
            return {"status": "error", "error": "subject_id must be a positive integer"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        subject_type = subject_type.strip().lower()

        db = self._get_db_session()
        try:
            metadata = (
                db.query(SeoMetadata)
                .filter(
                    SeoMetadata.ecosystem_id == ecosystem_id,
                    SeoMetadata.subject_type == subject_type,
                    SeoMetadata.subject_id == subject_id,
                )
                .first()
            )

            if not metadata:
                return {
                    "status": "not_found",
                    "message": f"No SEO metadata found for {subject_type}/{subject_id}",
                }

            return {
                "status": "success",
                "metadata": {
                    "id": metadata.id,
                    "ecosystem_id": metadata.ecosystem_id,
                    "subject_type": metadata.subject_type,
                    "subject_id": metadata.subject_id,
                    # Generated fields (from Summarizer)
                    "generated_title": metadata.generated_title,
                    "generated_description": metadata.generated_description,
                    "generated_image_url": metadata.generated_image_url,
                    "generated_type": metadata.generated_type,
                    "generated_canonical_path": metadata.generated_canonical_path,
                    # Admin override fields
                    "override_title": getattr(metadata, "override_title", None),
                    "override_description": getattr(metadata, "override_description", None),
                    "override_image_url": getattr(metadata, "override_image_url", None),
                    "override_type": getattr(metadata, "override_type", None),
                    "override_canonical_path": getattr(metadata, "override_canonical_path", None),
                    # Effective values (override takes precedence)
                    "effective_title": getattr(metadata, "override_title", None) or metadata.generated_title,
                    "effective_description": getattr(metadata, "override_description", None) or metadata.generated_description,
                    "effective_image_url": getattr(metadata, "override_image_url", None) or metadata.generated_image_url,
                    # Timestamps
                    "created_at": metadata.created_at.isoformat() if metadata.created_at else None,
                    "updated_at": metadata.updated_at.isoformat() if metadata.updated_at else None,
                    "source_summary_id": metadata.source_summary_id,
                },
            }

        except Exception as e:
            logger.exception(f"Failed to get SEO metadata: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the SEO MCP Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()
