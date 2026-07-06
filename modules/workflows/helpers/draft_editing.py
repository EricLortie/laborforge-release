"""
Draft Editing Workflow Helpers

Functions to support multi-pass document authoring workflows:
- Draft review and analysis
- Section saving with history
- Draft finalization
- Export to FileRecord
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def workflow_review_draft(
    draft_id: int,
    ecosystem_id: int,
    agent_id: int,
    include_content: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """
    Review a draft and return analysis for workflow processing.

    This is a workflow-callable function that analyzes a draft's current state,
    identifying incomplete sections, word counts, and overall status.

    Args:
        draft_id: ID of the draft to review
        ecosystem_id: Ecosystem context
        agent_id: Agent performing the review
        include_content: Whether to include full section content

    Returns:
        Dict with draft analysis including:
        - sections status summary
        - word count totals
        - completeness assessment
        - recommendations for next steps
    """
    from modules.database import SessionLocal
    from modules.models import DocumentDraft, DocumentDraftSection

    db = SessionLocal()
    try:
        # Get draft
        draft = (
            db.query(DocumentDraft)
            .filter(
                DocumentDraft.id == draft_id,
                DocumentDraft.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not draft:
            return {
                "status": "not_found",
                "error": f"Draft {draft_id} not found",
            }

        # Get sections
        sections = (
            db.query(DocumentDraftSection)
            .filter(DocumentDraftSection.draft_id == draft_id)
            .order_by(DocumentDraftSection.order_index)
            .all()
        )

        # Analyze sections
        section_analysis = []
        total_words = 0
        pending_count = 0
        draft_count = 0
        complete_count = 0

        for section in sections:
            status = section.status or "draft"
            word_count = section.word_count or 0
            total_words += word_count

            if status == "pending":
                pending_count += 1
            elif status in ("draft", "needs_revision"):
                draft_count += 1
            elif status in ("approved", "complete"):
                complete_count += 1

            analysis = {
                "key": section.section_key,
                "title": section.title,
                "status": status,
                "word_count": word_count,
                "version": section.current_version,
                "has_content": bool(section.content and len(section.content.strip()) > 0),
            }

            if include_content:
                analysis["content"] = section.content

            if section.revision_notes:
                analysis["revision_notes"] = section.revision_notes

            section_analysis.append(analysis)

        # Calculate completeness
        total_sections = len(sections)
        completeness = (complete_count / total_sections * 100) if total_sections > 0 else 0

        # Generate recommendations
        recommendations = []
        if pending_count > 0:
            recommendations.append(f"Write content for {pending_count} pending section(s)")
        if draft_count > 0:
            recommendations.append(f"Review and finalize {draft_count} draft section(s)")
        if completeness == 100:
            recommendations.append("All sections complete - ready for export")
        elif completeness >= 75:
            recommendations.append("Draft is nearly complete - final review recommended")

        return {
            "status": "success",
            "draft_id": draft_id,
            "title": draft.title,
            "draft_status": draft.status,
            "version": draft.current_version,
            "project_id": draft.project_id,
            "sections": section_analysis,
            "summary": {
                "total_sections": total_sections,
                "pending": pending_count,
                "in_progress": draft_count,
                "complete": complete_count,
                "total_words": total_words,
                "completeness_percent": round(completeness, 1),
            },
            "recommendations": recommendations,
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        logger.error(f"Failed to review draft: {e}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
        }
    finally:
        db.close()


def workflow_save_section(
    draft_id: int,
    section_key: str,
    content: str,
    ecosystem_id: int,
    agent_id: int,
    title: Optional[str] = None,
    status: Optional[str] = None,
    revision_notes: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Save a revised section with automatic history tracking.

    This is a workflow-callable wrapper around the draft section save functionality.

    Args:
        draft_id: ID of the draft
        section_key: Key of the section to save
        content: New section content
        ecosystem_id: Ecosystem context
        agent_id: Agent making the change
        title: Optional new title
        status: Optional new status
        revision_notes: Notes about the revision

    Returns:
        Dict with save result
    """
    from modules.database import SessionLocal
    from modules.models import DocumentDraft, DocumentDraftSection, DocumentDraftSectionHistory

    db = SessionLocal()
    try:
        # Verify draft exists
        draft = (
            db.query(DocumentDraft)
            .filter(
                DocumentDraft.id == draft_id,
                DocumentDraft.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not draft:
            return {
                "status": "not_found",
                "error": f"Draft {draft_id} not found",
            }

        # Get or create section
        section = (
            db.query(DocumentDraftSection)
            .filter(
                DocumentDraftSection.draft_id == draft_id,
                DocumentDraftSection.section_key == section_key,
            )
            .first()
        )

        if section:
            # Save to history before update
            old_version = section.current_version
            history = DocumentDraftSectionHistory(
                section_id=section.id,
                version=old_version,
                content=section.content,
                word_count=section.word_count,
                change_type="updated",
                change_summary=revision_notes or "Workflow update",
                edited_by_agent_id=agent_id,
            )
            db.add(history)

            # Update section
            section.content = content
            section.word_count = len(content.split())
            section.current_version = old_version + 1
            if title:
                section.title = title
            if status:
                section.status = status
            if revision_notes:
                section.revision_notes = revision_notes
        else:
            # Create new section
            max_order = (
                db.query(DocumentDraftSection.order_index)
                .filter(DocumentDraftSection.draft_id == draft_id)
                .order_by(DocumentDraftSection.order_index.desc())
                .first()
            )
            new_order = (max_order[0] + 1) if max_order else 0

            section = DocumentDraftSection(
                draft_id=draft_id,
                section_key=section_key,
                title=title or section_key.replace("_", " ").title(),
                order_index=new_order,
                level=1,
                content=content,
                word_count=len(content.split()),
                status=status or "draft",
                current_version=1,
                revision_notes=revision_notes,
                section_metadata={},
            )
            db.add(section)
            db.flush()

            # Create initial history
            history = DocumentDraftSectionHistory(
                section_id=section.id,
                version=1,
                content=content,
                word_count=section.word_count,
                change_type="created",
                change_summary="Created via workflow",
                edited_by_agent_id=agent_id,
            )
            db.add(history)

        db.commit()
        db.refresh(section)

        return {
            "status": "success",
            "draft_id": draft_id,
            "section_key": section_key,
            "section_id": section.id,
            "version": section.current_version,
            "word_count": section.word_count,
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        logger.error(f"Failed to save section: {e}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
        }
    finally:
        db.close()


def workflow_finalize_draft(
    draft_id: int,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Mark a draft as finalized, ready for export.

    This updates the draft status and validates that all sections are complete.

    Args:
        draft_id: ID of the draft to finalize
        ecosystem_id: Ecosystem context
        agent_id: Optional agent performing finalization

    Returns:
        Dict with finalization result
    """
    from modules.database import SessionLocal
    from modules.models import DocumentDraft, DocumentDraftSection

    db = SessionLocal()
    try:
        draft = (
            db.query(DocumentDraft)
            .filter(
                DocumentDraft.id == draft_id,
                DocumentDraft.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not draft:
            return {
                "status": "not_found",
                "error": f"Draft {draft_id} not found",
            }

        # Check section statuses
        sections = (
            db.query(DocumentDraftSection)
            .filter(DocumentDraftSection.draft_id == draft_id)
            .all()
        )

        incomplete_sections = []
        for section in sections:
            if section.status in ("pending",) or not section.content:
                incomplete_sections.append(section.section_key)

        if incomplete_sections:
            return {
                "status": "incomplete",
                "message": "Draft has incomplete sections",
                "incomplete_sections": incomplete_sections,
            }

        # Update draft status
        draft.status = "finalized"
        draft.current_version += 1
        draft.draft_metadata = {
            **(draft.draft_metadata or {}),
            "finalized_at": datetime.now(timezone.utc).isoformat(),
            "finalized_by_agent_id": agent_id,
        }

        db.commit()

        return {
            "status": "success",
            "draft_id": draft_id,
            "new_status": "finalized",
            "version": draft.current_version,
            "message": f"Draft '{draft.title}' finalized successfully",
            "finalized_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        logger.error(f"Failed to finalize draft: {e}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
        }
    finally:
        db.close()


async def workflow_export_draft(
    draft_id: int,
    ecosystem_id: int,
    agent_id: int,
    include_abstract: bool = True,
    include_metadata_header: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """
    Export a draft to a FileRecord.

    This is an async workflow-callable function that assembles all sections
    and creates a final published document.

    Args:
        draft_id: ID of the draft to export
        ecosystem_id: Ecosystem context
        agent_id: Agent performing the export
        include_abstract: Whether to include abstract
        include_metadata_header: Whether to include type/audience header

    Returns:
        Dict with export result including file_id
    """
    from modules.database import SessionLocal
    from modules.models import DocumentDraft, DocumentDraftSection, FileRecord, FileStorageProvider
    import hashlib
    import uuid

    db = SessionLocal()
    try:
        draft = (
            db.query(DocumentDraft)
            .filter(
                DocumentDraft.id == draft_id,
                DocumentDraft.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not draft:
            return {
                "status": "not_found",
                "error": f"Draft {draft_id} not found",
            }

        # Get sections
        sections = (
            db.query(DocumentDraftSection)
            .filter(DocumentDraftSection.draft_id == draft_id)
            .order_by(DocumentDraftSection.order_index)
            .all()
        )

        # Assemble document
        parts = []

        # Title
        parts.append(f"# {draft.title}\n")

        # Metadata header
        if include_metadata_header:
            meta_parts = []
            if draft.document_type:
                meta_parts.append(f"**Document Type:** {draft.document_type}")
            if draft.target_audience:
                meta_parts.append(f"**Audience:** {draft.target_audience}")
            if meta_parts:
                parts.append("\n".join(meta_parts) + "\n")

        # Abstract
        if include_abstract and draft.abstract:
            parts.append("## Abstract\n")
            parts.append(draft.abstract.strip() + "\n")

        # Sections
        for section in sections:
            header_prefix = "#" * (section.level + 1)
            parts.append(f"\n{header_prefix} {section.title}\n")
            if section.content:
                parts.append(section.content.strip() + "\n")

        full_content = "\n".join(parts)
        word_count = len(full_content.split())

        # Get storage provider
        provider = (
            db.query(FileStorageProvider)
            .filter(
                FileStorageProvider.ecosystem_id == ecosystem_id,
                FileStorageProvider.is_default == True,
            )
            .first()
        )

        if not provider:
            provider = (
                db.query(FileStorageProvider)
                .filter(
                    FileStorageProvider.ecosystem_id == ecosystem_id,
                    FileStorageProvider.is_active == True,
                )
                .first()
            )

        if not provider:
            return {"status": "error", "error": "No storage provider configured"}

        # Create file record
        content_bytes = full_content.encode("utf-8")
        file_hash = hashlib.sha256(content_bytes).hexdigest()
        file_size = len(content_bytes)
        file_uuid = str(uuid.uuid4())

        safe_title = "".join(c if c.isalnum() or c in " -_" else "" for c in draft.title)
        safe_title = safe_title.replace(" ", "_")[:50]
        filename = f"{safe_title}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.md"

        now = datetime.now(timezone.utc)
        canonical_key = f"eco/{ecosystem_id}/agent/{agent_id}/{now.year}/{now.month:02d}/{now.day:02d}/{file_uuid}_{filename}"

        file_record = FileRecord(
            ecosystem_id=ecosystem_id,
            storage_provider_id=provider.id,
            agent_id=agent_id,
            canonical_key=canonical_key,
            original_filename=filename,
            content_type="text/markdown",
            size_bytes=file_size,
            sha256_hash=file_hash,
            lf_ecosystem_id=ecosystem_id,
            lf_agent_id=agent_id,
            lf_kind="authored_document",
            lf_content_type_normalized="text/markdown",
            provider_object_key=canonical_key,
            processing_status="uploaded",
            processing_metadata={
                "source": "draft_workflow_export",
                "draft_id": draft_id,
                "draft_version": draft.current_version,
                "document_type": draft.document_type,
                "project_id": draft.project_id,
                "word_count": word_count,
                "section_count": len(sections),
                "cached_content": full_content,
            },
        )
        db.add(file_record)
        db.flush()

        # Update draft
        draft.published_file_id = file_record.id
        draft.published_at = now
        draft.status = "published"

        db.commit()

        # =================================================================
        # Post-processing: Extract embeds, headings, content stats
        # =================================================================
        post_processing_queued = False
        try:
            import asyncio
            from modules.services.content_extraction_service import ContentExtractionService

            extraction_service = ContentExtractionService(db, ecosystem_id)

            # Run extraction on the markdown content
            async def run_extraction():
                embed_urls = []
                content_structure = {}
                content_stats = {}

                if hasattr(extraction_service, '_extract_embed_urls'):
                    embed_urls = await extraction_service._extract_embed_urls(full_content)

                if hasattr(extraction_service, '_extract_headings'):
                    content_structure = await extraction_service._extract_headings(full_content)

                if hasattr(extraction_service, '_calculate_content_stats'):
                    content_stats = await extraction_service._calculate_content_stats(full_content)

                return embed_urls, content_structure, content_stats

            embed_urls, content_structure, content_stats = asyncio.run(run_extraction())

            # Queue post-processing task if we have anything to process
            if embed_urls or content_structure.get('headings') or content_stats:
                from modules.tasks.content_post_processing_tasks import process_content_metadata

                process_content_metadata.delay(
                    file_id=file_record.id,
                    ecosystem_id=ecosystem_id,
                    embed_urls=embed_urls,
                    content_structure=content_structure,
                    content_stats=content_stats,
                )
                post_processing_queued = True
                logger.info(
                    f"Queued post-processing for exported draft {file_record.id}: "
                    f"{len(embed_urls)} embeds, {len(content_structure.get('headings', []))} headings"
                )
        except Exception as e:
            # Log but don't fail the export operation
            logger.warning(f"Failed to queue post-processing for exported draft: {e}")

        return {
            "status": "success",
            "file_id": file_record.id,
            "filename": filename,
            "draft_id": draft_id,
            "word_count": word_count,
            "section_count": len(sections),
            "exported_at": now.isoformat(),
            "message": f"Draft exported to file {file_record.id}",
            "post_processing_queued": post_processing_queued,
        }
    except Exception as e:
        logger.error(f"Failed to export draft: {e}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
        }
    finally:
        db.close()


def workflow_get_draft_summary(
    draft_id: int,
    ecosystem_id: int,
    **kwargs,
) -> Dict[str, Any]:
    """
    Get a brief summary of a draft for workflow decision-making.

    Args:
        draft_id: ID of the draft
        ecosystem_id: Ecosystem context

    Returns:
        Brief dict with key draft info
    """
    from modules.database import SessionLocal
    from modules.models import DocumentDraft, DocumentDraftSection

    db = SessionLocal()
    try:
        draft = (
            db.query(DocumentDraft)
            .filter(
                DocumentDraft.id == draft_id,
                DocumentDraft.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not draft:
            return {"status": "not_found", "error": f"Draft {draft_id} not found"}

        # Count sections and words
        sections = (
            db.query(DocumentDraftSection)
            .filter(DocumentDraftSection.draft_id == draft_id)
            .all()
        )

        total_words = sum(s.word_count or 0 for s in sections)
        complete_sections = sum(1 for s in sections if s.status in ("approved", "complete"))

        return {
            "status": "success",
            "draft_id": draft_id,
            "title": draft.title,
            "draft_status": draft.status,
            "section_count": len(sections),
            "complete_sections": complete_sections,
            "total_words": total_words,
            "project_id": draft.project_id,
            "is_published": draft.published_file_id is not None,
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}
    finally:
        db.close()
