"""
Content Structure Service

Stores and retrieves document structure data (headings, TOC, reading time, etc.)
extracted from content files.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import ContentStructure, FileRecord

logger = logging.getLogger(__name__)


class ContentStructureService:
    """
    Service for managing extracted content structure data.

    Handles:
    - Storing heading/TOC structure
    - Content statistics (word count, reading time, etc.)
    - Link and image counts
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the content structure service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID for multi-tenancy
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    async def store_structure(
        self,
        file_id: int,
        content_structure: Dict[str, Any],
        content_stats: Dict[str, Any],
    ) -> ContentStructure:
        """
        Store or update content structure for a file.

        Args:
            file_id: The FileRecord ID
            content_structure: Heading/TOC structure from extraction
            content_stats: Content statistics from extraction

        Returns:
            The created or updated ContentStructure
        """
        # Check for existing structure
        existing = self.db.query(ContentStructure).filter(
            ContentStructure.file_id == file_id
        ).first()

        if existing:
            # Update existing
            existing.headings = content_structure.get("headings", [])
            existing.heading_count = content_structure.get("heading_count", 0)
            existing.max_heading_depth = content_structure.get("max_heading_depth", 0)
            existing.word_count = content_stats.get("word_count")
            existing.reading_time_minutes = content_stats.get("reading_time_minutes")
            existing.character_count = content_stats.get("character_count")
            existing.paragraph_count = content_stats.get("paragraph_count")
            existing.sentence_count = content_stats.get("sentence_count")
            existing.internal_link_count = content_stats.get("internal_link_count", 0)
            existing.external_link_count = content_stats.get("external_link_count", 0)
            existing.image_count = content_stats.get("image_count", 0)
            existing.updated_at = datetime.now(timezone.utc)
            self.db.commit()
            self.db.refresh(existing)
            return existing

        # Create new structure
        structure = ContentStructure(
            file_id=file_id,
            headings=content_structure.get("headings", []),
            heading_count=content_structure.get("heading_count", 0),
            max_heading_depth=content_structure.get("max_heading_depth", 0),
            word_count=content_stats.get("word_count"),
            reading_time_minutes=content_stats.get("reading_time_minutes"),
            character_count=content_stats.get("character_count"),
            paragraph_count=content_stats.get("paragraph_count"),
            sentence_count=content_stats.get("sentence_count"),
            internal_link_count=content_stats.get("internal_link_count", 0),
            external_link_count=content_stats.get("external_link_count", 0),
            image_count=content_stats.get("image_count", 0),
        )
        self.db.add(structure)
        self.db.commit()
        self.db.refresh(structure)
        return structure

    async def get_structure(self, file_id: int) -> Optional[ContentStructure]:
        """
        Get content structure for a file.

        Args:
            file_id: The FileRecord ID

        Returns:
            ContentStructure or None if not found
        """
        return self.db.query(ContentStructure).filter(
            ContentStructure.file_id == file_id
        ).first()

    async def get_toc(self, file_id: int) -> List[Dict[str, Any]]:
        """
        Get table of contents (heading hierarchy) for a file.

        Args:
            file_id: The FileRecord ID

        Returns:
            List of heading dictionaries
        """
        structure = await self.get_structure(file_id)
        if not structure:
            return []
        return structure.headings or []

    async def get_reading_time(self, file_id: int) -> Optional[int]:
        """
        Get estimated reading time for a file.

        Args:
            file_id: The FileRecord ID

        Returns:
            Reading time in minutes or None
        """
        structure = await self.get_structure(file_id)
        if not structure:
            return None
        return structure.reading_time_minutes

    async def get_content_summary(self, file_id: int) -> Dict[str, Any]:
        """
        Get a summary of content metrics for a file.

        Args:
            file_id: The FileRecord ID

        Returns:
            Dictionary with content summary
        """
        structure = await self.get_structure(file_id)
        if not structure:
            return {}

        return {
            "word_count": structure.word_count,
            "reading_time_minutes": structure.reading_time_minutes,
            "heading_count": structure.heading_count,
            "max_heading_depth": structure.max_heading_depth,
            "paragraph_count": structure.paragraph_count,
            "internal_link_count": structure.internal_link_count,
            "external_link_count": structure.external_link_count,
            "image_count": structure.image_count,
        }

    async def delete_structure(self, file_id: int) -> bool:
        """
        Delete content structure for a file.

        Args:
            file_id: The FileRecord ID

        Returns:
            True if deleted, False if not found
        """
        structure = await self.get_structure(file_id)
        if structure:
            self.db.delete(structure)
            self.db.commit()
            return True
        return False

    async def batch_get_structures(
        self,
        file_ids: List[int]
    ) -> Dict[int, ContentStructure]:
        """
        Get content structures for multiple files.

        Args:
            file_ids: List of FileRecord IDs

        Returns:
            Dictionary mapping file_id to ContentStructure
        """
        structures = self.db.query(ContentStructure).filter(
            ContentStructure.file_id.in_(file_ids)
        ).all()

        return {s.file_id: s for s in structures}
