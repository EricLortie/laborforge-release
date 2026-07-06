"""
Content Creation Workflow Helpers

Functions to support the generalized content creation workflow:
- Complexity assessment
- Document assembly
- Section parsing
"""

import asyncio
import logging
import re
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def assess_content_complexity(
    topic: str,
    context: Optional[str] = None,
    length_target: Optional[str] = None,
    complexity_hint: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Assess whether content should be created via simple (one-pass) or structured (outline-first) approach.

    This is a heuristic function that can be overridden by explicit complexity_hint.

    Args:
        topic: The content topic
        context: Additional context about the content
        length_target: Target length (e.g., "short", "medium", "long", "500 words", "2000 words")
        complexity_hint: Override - "simple", "structured", or "auto" (default)

    Returns:
        Dict with:
            - approach: "simple" or "structured"
            - reason: Explanation for the choice
            - estimated_sections: For structured, suggested number of sections
            - confidence: 0.0-1.0 confidence in the assessment
    """
    # If explicit hint provided, use it
    if complexity_hint and complexity_hint.lower() in ("simple", "structured"):
        return {
            "approach": complexity_hint.lower(),
            "reason": f"Explicit complexity_hint='{complexity_hint}' provided",
            "estimated_sections": 3 if complexity_hint.lower() == "structured" else 1,
            "confidence": 1.0,
        }

    # Heuristics for complexity assessment
    complexity_score = 0.0
    reasons = []

    # 1. Topic complexity indicators
    complex_topic_keywords = [
        "comprehensive", "detailed", "in-depth", "analysis", "comparison",
        "guide", "tutorial", "manual", "report", "whitepaper", "proposal",
        "research", "study", "examination", "investigation", "review",
        "multi-part", "series", "chapter", "section",
    ]
    topic_lower = topic.lower()
    for keyword in complex_topic_keywords:
        if keyword in topic_lower:
            complexity_score += 0.15
            reasons.append(f"Topic contains complexity indicator: '{keyword}'")
            break  # Only count once for topic keywords

    # 2. Length target analysis
    if length_target:
        length_lower = length_target.lower()

        # Check for numeric word counts
        word_match = re.search(r'(\d+)\s*words?', length_lower)
        if word_match:
            word_count = int(word_match.group(1))
            if word_count >= 1500:
                complexity_score += 0.4
                reasons.append(f"High word count target: {word_count} words")
            elif word_count >= 800:
                complexity_score += 0.2
                reasons.append(f"Medium word count target: {word_count} words")

        # Check for descriptive length
        if any(x in length_lower for x in ["long", "detailed", "comprehensive", "extensive"]):
            complexity_score += 0.3
            reasons.append("Length target indicates detailed content")
        elif any(x in length_lower for x in ["short", "brief", "quick", "concise"]):
            complexity_score -= 0.2
            reasons.append("Length target indicates brief content")

    # 3. Context complexity
    if context:
        context_lower = context.lower()

        # Multiple aspects to cover
        aspect_indicators = ["also", "additionally", "furthermore", "and then", "as well as", "including"]
        aspect_count = sum(1 for ind in aspect_indicators if ind in context_lower)
        if aspect_count >= 2:
            complexity_score += 0.2
            reasons.append(f"Context mentions multiple aspects ({aspect_count} indicators)")

        # Structure requests
        structure_indicators = ["sections", "parts", "chapters", "outline", "structured", "organized"]
        if any(ind in context_lower for ind in structure_indicators):
            complexity_score += 0.3
            reasons.append("Context explicitly requests structured format")

    # 4. Topic length (longer topics often need more structure)
    if len(topic) > 100:
        complexity_score += 0.1
        reasons.append("Long topic description suggests complexity")

    # Determine approach based on score
    # Threshold at 0.4 for structured approach
    approach = "structured" if complexity_score >= 0.4 else "simple"

    # Estimate sections for structured approach
    estimated_sections = 1
    if approach == "structured":
        if complexity_score >= 0.7:
            estimated_sections = 5
        elif complexity_score >= 0.5:
            estimated_sections = 4
        else:
            estimated_sections = 3

    # Calculate confidence (higher score = more confident in structured, lower = more confident in simple)
    if approach == "structured":
        confidence = min(0.95, 0.5 + (complexity_score - 0.4) * 2)
    else:
        confidence = min(0.95, 0.5 + (0.4 - complexity_score) * 2)

    return {
        "approach": approach,
        "reason": "; ".join(reasons) if reasons else "Default assessment based on standard heuristics",
        "estimated_sections": estimated_sections,
        "confidence": round(confidence, 2),
        "complexity_score": round(complexity_score, 2),
    }


def parse_outline_sections(outline_text: str) -> List[Dict[str, Any]]:
    """
    Parse an outline into individual sections for expansion.

    Supports multiple outline formats:
    - Numbered sections (1. Section, 2. Section)
    - Markdown headers (## Section)
    - Roman numerals (I. Section, II. Section)
    - Bullet points (- Section, * Section)

    Args:
        outline_text: The outline text from the agent

    Returns:
        List of dicts with:
            - index: Section index (0-based)
            - title: Section title
            - description: Any description/notes under the section
            - level: Nesting level (1 = top level)
    """
    sections = []
    lines = outline_text.strip().split('\n')

    current_section = None
    current_description_lines = []

    # Patterns for section detection
    numbered_pattern = re.compile(r'^(\d+)[.\)]\s*(.+)$')
    markdown_h2_pattern = re.compile(r'^##\s+(.+)$')
    markdown_h3_pattern = re.compile(r'^###\s+(.+)$')
    roman_pattern = re.compile(r'^([IVXLC]+)[.\)]\s*(.+)$', re.IGNORECASE)
    bullet_pattern = re.compile(r'^[-*]\s+(.+)$')

    def save_current_section():
        nonlocal current_section, current_description_lines
        if current_section:
            current_section["description"] = '\n'.join(current_description_lines).strip()
            sections.append(current_section)
            current_description_lines = []

    for line in lines:
        line_stripped = line.strip()
        if not line_stripped:
            continue

        # Try each pattern
        match = None
        level = 1
        title = None

        # Numbered (1. Section)
        if not match:
            match = numbered_pattern.match(line_stripped)
            if match:
                title = match.group(2).strip()
                level = 1

        # Markdown H2 (## Section)
        if not match:
            match = markdown_h2_pattern.match(line_stripped)
            if match:
                title = match.group(1).strip()
                level = 1

        # Markdown H3 (### Section)
        if not match:
            match = markdown_h3_pattern.match(line_stripped)
            if match:
                title = match.group(1).strip()
                level = 2

        # Roman numerals (I. Section)
        if not match:
            match = roman_pattern.match(line_stripped)
            if match:
                title = match.group(2).strip()
                level = 1

        # Bullet points (- Section) - only if starts with bold or caps
        if not match:
            match = bullet_pattern.match(line_stripped)
            if match:
                potential_title = match.group(1).strip()
                # Only treat as section if it looks like a title (short, possibly bold)
                if len(potential_title) < 100 and (
                    potential_title.startswith('**') or
                    potential_title[0].isupper()
                ):
                    title = potential_title.strip('*').strip()
                    level = 1
                else:
                    match = None  # Not a section header

        if title:
            # Save previous section
            save_current_section()

            # Start new section
            current_section = {
                "index": len(sections),
                "title": title,
                "description": "",
                "level": level,
            }
        elif current_section:
            # This is description content for current section
            current_description_lines.append(line_stripped)

    # Save last section
    save_current_section()

    # If no sections found, create a single section from the whole text
    if not sections:
        sections = [{
            "index": 0,
            "title": "Main Content",
            "description": outline_text.strip(),
            "level": 1,
        }]

    return sections


def assemble_document(
    title: str,
    sections: List[Dict[str, Any]],
    introduction: Optional[str] = None,
    conclusion: Optional[str] = None,
    document_type: Optional[str] = None,
    target_audience: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Assemble expanded sections into a complete document.

    Args:
        title: Document title
        sections: List of dicts with 'title' and 'content' keys
        introduction: Optional introduction text
        conclusion: Optional conclusion text
        document_type: Type of document (article, report, guide, etc.)
        target_audience: Intended audience

    Returns:
        Dict with:
            - content: Full assembled document content (markdown)
            - word_count: Estimated word count
            - section_count: Number of sections
            - metadata: Document metadata
    """
    parts = []

    # Title
    parts.append(f"# {title}\n")

    # Metadata block (optional)
    if document_type or target_audience:
        meta_parts = []
        if document_type:
            meta_parts.append(f"**Type:** {document_type}")
        if target_audience:
            meta_parts.append(f"**Audience:** {target_audience}")
        if meta_parts:
            parts.append("\n".join(meta_parts) + "\n")

    # Introduction
    if introduction:
        parts.append("## Introduction\n")
        parts.append(introduction.strip() + "\n")

    # Main sections
    for section in sections:
        section_title = section.get("title", f"Section {section.get('index', 0) + 1}")
        section_content = section.get("content", section.get("expanded_content", ""))

        # Determine header level based on section level
        level = section.get("level", 1)
        header_prefix = "#" * (level + 1)  # ## for level 1, ### for level 2

        parts.append(f"{header_prefix} {section_title}\n")
        if section_content:
            parts.append(section_content.strip() + "\n")

    # Conclusion
    if conclusion:
        parts.append("## Conclusion\n")
        parts.append(conclusion.strip() + "\n")

    # Assemble full content
    full_content = "\n".join(parts)

    # Calculate word count
    word_count = len(full_content.split())

    return {
        "content": full_content,
        "word_count": word_count,
        "section_count": len(sections),
        "metadata": {
            "title": title,
            "document_type": document_type,
            "target_audience": target_audience,
            "has_introduction": bool(introduction),
            "has_conclusion": bool(conclusion),
            "assembled_at": datetime.now(timezone.utc).isoformat(),
        },
    }


# ============================================================================
# Image Embedding Helpers
# ============================================================================

def embed_images_in_section(content: str, images: List[Dict[str, Any]]) -> str:
    """
    Embed image URLs into markdown content.

    Each image dict should have:
    - url: The image URL
    - alt: Alt text for the image
    - position: Optional position ("before", "after", "inline")
    - caption: Optional caption text

    Args:
        content: The section content to embed images into
        images: List of image dicts with url, alt, and optional position/caption

    Returns:
        Content with embedded image markdown
    """
    if not images:
        return content

    # Process images
    before_images = []
    after_images = []
    inline_images = []

    for img in images:
        url = img.get("url", "")
        alt = img.get("alt", "Image")
        caption = img.get("caption", "")
        position = img.get("position", "after").lower()

        if not url:
            continue

        # Build markdown
        image_md = f"![{alt}]({url})"
        if caption:
            image_md += f"\n*{caption}*"

        if position == "before":
            before_images.append(image_md)
        elif position == "inline":
            inline_images.append(image_md)
        else:  # default: after
            after_images.append(image_md)

    # Assemble result
    parts = []

    # Add before images
    if before_images:
        parts.extend(before_images)
        parts.append("")  # Empty line separator

    # Add content
    parts.append(content.strip())

    # Add inline images (at end of content before after images)
    if inline_images:
        parts.append("")
        parts.extend(inline_images)

    # Add after images
    if after_images:
        parts.append("")
        parts.extend(after_images)

    return "\n".join(parts)


def extract_images_from_section_metadata(section_metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Extract image references from section metadata.

    Section metadata can contain:
    - images: List of image dicts
    - image_url: Single image URL
    - generated_images: List of generated image refs

    Returns:
        Normalized list of image dicts with url, alt, position
    """
    images = []

    # Handle images list
    if "images" in section_metadata:
        for img in section_metadata["images"]:
            if isinstance(img, dict) and img.get("url"):
                images.append({
                    "url": img["url"],
                    "alt": img.get("alt", "Section image"),
                    "position": img.get("position", "after"),
                    "caption": img.get("caption"),
                })
            elif isinstance(img, str):
                images.append({
                    "url": img,
                    "alt": "Section image",
                    "position": "after",
                })

    # Handle single image_url
    if "image_url" in section_metadata and section_metadata["image_url"]:
        images.append({
            "url": section_metadata["image_url"],
            "alt": section_metadata.get("image_alt", "Section image"),
            "position": "after",
        })

    # Handle generated_images
    if "generated_images" in section_metadata:
        for img in section_metadata["generated_images"]:
            if isinstance(img, dict) and img.get("url"):
                images.append({
                    "url": img["url"],
                    "alt": img.get("prompt", "Generated image")[:100],
                    "position": img.get("position", "after"),
                    "caption": img.get("caption"),
                })

    return images


def assemble_document_with_images(
    title: str,
    sections: List[Dict[str, Any]],
    introduction: Optional[str] = None,
    conclusion: Optional[str] = None,
    document_type: Optional[str] = None,
    target_audience: Optional[str] = None,
    cover_image: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Assemble a document with embedded images from section metadata.

    This extends the standard assemble_document to handle images.

    Args:
        title: Document title
        sections: List of section dicts with 'title', 'content', and optional 'section_metadata'
        introduction: Optional introduction text
        conclusion: Optional conclusion text
        document_type: Type of document
        target_audience: Intended audience
        cover_image: Optional cover image dict with url, alt

    Returns:
        Dict with assembled content and metadata
    """
    parts = []

    # Title
    parts.append(f"# {title}\n")

    # Cover image
    if cover_image and cover_image.get("url"):
        parts.append(f"![{cover_image.get('alt', 'Cover')}]({cover_image['url']})\n")

    # Metadata block
    if document_type or target_audience:
        meta_parts = []
        if document_type:
            meta_parts.append(f"**Type:** {document_type}")
        if target_audience:
            meta_parts.append(f"**Audience:** {target_audience}")
        if meta_parts:
            parts.append("\n".join(meta_parts) + "\n")

    # Introduction
    if introduction:
        parts.append("## Introduction\n")
        parts.append(introduction.strip() + "\n")

    # Main sections with embedded images
    for section in sections:
        section_title = section.get("title", f"Section {section.get('index', 0) + 1}")
        section_content = section.get("content", section.get("expanded_content", ""))
        section_metadata = section.get("section_metadata", {})

        # Determine header level
        level = section.get("level", 1)
        header_prefix = "#" * (level + 1)

        parts.append(f"{header_prefix} {section_title}\n")

        if section_content:
            # Extract and embed images
            images = extract_images_from_section_metadata(section_metadata)
            if images:
                section_content = embed_images_in_section(section_content, images)
            parts.append(section_content.strip() + "\n")

    # Conclusion
    if conclusion:
        parts.append("## Conclusion\n")
        parts.append(conclusion.strip() + "\n")

    full_content = "\n".join(parts)
    word_count = len(full_content.split())

    return {
        "content": full_content,
        "word_count": word_count,
        "section_count": len(sections),
        "has_images": cover_image is not None or any(
            section.get("section_metadata", {}).get("images") or
            section.get("section_metadata", {}).get("image_url") or
            section.get("section_metadata", {}).get("generated_images")
            for section in sections
        ),
        "metadata": {
            "title": title,
            "document_type": document_type,
            "target_audience": target_audience,
            "has_introduction": bool(introduction),
            "has_conclusion": bool(conclusion),
            "has_cover_image": cover_image is not None,
            "assembled_at": datetime.now(timezone.utc).isoformat(),
        },
    }


# ============================================================================
# Workflow-callable functions (compatible with function_call node)
# ============================================================================

def workflow_assess_complexity(
    topic: str,
    context: Optional[str] = None,
    length_target: Optional[str] = None,
    complexity_hint: Optional[str] = None,
    **kwargs,  # Accept extra workflow state
) -> Dict[str, Any]:
    """
    Workflow-callable wrapper for complexity assessment.

    Can be called from workflows via function_call node:
    ```yaml
    - id: assess
      type: function_call
      config:
        function: modules.workflows.helpers.content_creation.workflow_assess_complexity
        arguments:
          topic: "{{input.topic}}"
          context: "{{input.context}}"
          length_target: "{{input.length_target}}"
          complexity_hint: "{{input.complexity_hint | default('auto')}}"
        output_key: complexity_assessment
    ```
    """
    return assess_content_complexity(
        topic=topic,
        context=context,
        length_target=length_target,
        complexity_hint=complexity_hint,
    )


def workflow_parse_outline(
    outline_text: str,
    **kwargs,
) -> Dict[str, Any]:
    """
    Workflow-callable wrapper for outline parsing.

    Returns sections list in a dict for workflow state.
    """
    sections = parse_outline_sections(outline_text)
    return {
        "sections": sections,
        "section_count": len(sections),
        "section_titles": [s["title"] for s in sections],
    }


def workflow_assemble_document(
    title: str,
    sections: List[Dict[str, Any]],
    introduction: Optional[str] = None,
    conclusion: Optional[str] = None,
    document_type: Optional[str] = None,
    target_audience: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Workflow-callable wrapper for document assembly.
    """
    return assemble_document(
        title=title,
        sections=sections,
        introduction=introduction,
        conclusion=conclusion,
        document_type=document_type,
        target_audience=target_audience,
    )


async def workflow_save_authored_document(
    content: str,
    title: str,
    ecosystem_id: int,
    agent_id: int,
    document_type: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Save an authored document via the content MCP server's create_document_file.

    This is an async workflow-callable function for persisting authored content.
    """
    from modules.database import SessionLocal
    from modules.models import FileRecord, FileStorageProvider
    import hashlib
    import uuid

    db = SessionLocal()
    try:
        # Get default storage provider for ecosystem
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
            return {
                "status": "error",
                "error": "No storage provider configured for ecosystem",
            }

        # Generate file metadata
        content_bytes = content.encode("utf-8")
        file_hash = hashlib.sha256(content_bytes).hexdigest()
        file_size = len(content_bytes)
        file_uuid = str(uuid.uuid4())

        # Generate filename from title
        safe_title = "".join(c if c.isalnum() or c in " -_" else "" for c in title)
        safe_title = safe_title.replace(" ", "_")[:50]
        filename = f"{safe_title}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.md"

        # Generate canonical key
        now = datetime.now(timezone.utc)
        canonical_key = f"eco/{ecosystem_id}/agent/{agent_id}/{now.year}/{now.month:02d}/{now.day:02d}/{file_uuid}_{filename}"

        # Create file record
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
                "document_type": document_type,
                "title": title,
                "source": "content_creation_workflow",
                **(metadata or {}),
            },
        )

        db.add(file_record)
        db.commit()
        db.refresh(file_record)

        # =====================================================================
        # Post-processing: Extract embeds, headings, content stats
        # =====================================================================
        post_processing_queued = False
        try:
            from modules.services.content_extraction_service import ContentExtractionService

            extraction_service = ContentExtractionService(db, ecosystem_id)

            # Run extraction on the markdown content
            embed_urls = []
            content_structure = {}
            content_stats = {}

            if hasattr(extraction_service, '_extract_embed_urls'):
                embed_urls = await extraction_service._extract_embed_urls(content)

            if hasattr(extraction_service, '_extract_headings'):
                content_structure = await extraction_service._extract_headings(content)

            if hasattr(extraction_service, '_calculate_content_stats'):
                content_stats = await extraction_service._calculate_content_stats(content)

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
                    f"Queued post-processing for authored document {file_record.id}: "
                    f"{len(embed_urls)} embeds, {len(content_structure.get('headings', []))} headings"
                )
        except Exception as e:
            # Log but don't fail the save operation
            logger.warning(f"Failed to queue post-processing for authored document: {e}")

        return {
            "status": "success",
            "file_id": file_record.id,
            "filename": filename,
            "canonical_key": canonical_key,
            "size_bytes": file_size,
            "content_type": "text/markdown",
            "message": f"Document '{title}' saved successfully",
            "post_processing_queued": post_processing_queued,
        }
    except Exception as e:
        logger.error(f"Failed to save authored document: {e}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
        }
    finally:
        db.close()


# ============================================================================
# Research-report bundle: publish/finalize helpers
# ============================================================================
# Used by the system `research-report` workflow's terminal nodes. Reads the
# assembled draft sections from the conversation scratchpad and either
# publishes a Content row (verdict='publish') or returns a structured
# unpublished result (verdict in {'revise', 'escalate'}).

async def publish_assembled_report(
    *,
    conversation_id: int,
    ecosystem_id: int,
    topic: str,
    audience: str,
    outline: List[Dict[str, Any]],
    review: Dict[str, Any],
    author_agent_id: Optional[int] = None,
    access_level: Optional[str] = None,
    search_tier: Optional[str] = None,
    team_slug: Optional[str] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    document_type: str = "research_report",
    **kwargs,
) -> Dict[str, Any]:
    """
    Stitch scratchpad draft_sections into a published artifact.

    Uses the existing ``workflow_save_authored_document`` pipeline (FileRecord
    + tenant FileStorageProvider + content extraction queue), keeping the new
    research-report flow consistent with how every other authored document
    lands in the platform — we don't invent a parallel persistence path.

    Visibility overrides for tenant-specific publication discipline:

    - ``access_level``: 'private' | 'members' | 'authenticated' | 'public'.
      Routed into the FileRecord metadata; downstream services that
      materialize Content rows from authored documents read this to set
      Content.access_level. NULL = use ecosystem default.
    - ``search_tier``: 'platform' | 'public' | 'ecosystem' | 'team' |
      'agent' | 'conversation' | 'private'. Same routing.
    - ``team_slug``: when ``search_tier='team'``, the Team to scope to
      (resolved server-side to team_id and stored in the metadata).
    - ``extra_metadata``: arbitrary additional metadata fields the tenant
      workflow wants persisted alongside the standard ones.

    Used by the platform ``research-report`` workflow with defaults
    (ecosystem-tier visibility) and by the Athenaeum ``athenaeum-close-read-cycle``
    workflow with private-first overrides (``access_level='members'``,
    ``search_tier='team'``, ``team_slug='reading-circle'``).
    """
    from modules.database import AdminSessionLocal
    from modules.services.conversation_scratchpad_service import (
        ConversationScratchpadService,
    )

    db = AdminSessionLocal()
    resolved_team_id: Optional[int] = None
    try:
        svc = ConversationScratchpadService(db=db)
        snap = svc.read_slot(
            conversation_id=conversation_id,
            slot_key="draft_sections",
        )
        sections_value = snap.value if snap else {}
        if not isinstance(sections_value, dict):
            sections_value = {}

        # If a team_slug was requested, resolve to team_id server-side.
        # Lookup is best-effort — a missing team is logged and the publish
        # proceeds without team scoping rather than failing the workflow.
        if team_slug:
            try:
                from modules.models import Team
                team = (
                    db.query(Team)
                    .filter(Team.ecosystem_id == ecosystem_id, Team.slug == team_slug)
                    .first()
                )
                if team is not None:
                    resolved_team_id = int(team.id)
                else:
                    logger.warning(
                        "publish_assembled_report: team_slug=%r not found in "
                        "ecosystem %s; proceeding without team scoping",
                        team_slug,
                        ecosystem_id,
                    )
            except Exception as e:  # noqa: BLE001
                logger.warning("team lookup failed (non-fatal): %s", e)

        ordered_section_ids = [s.get("section_id") for s in (outline or []) if s.get("section_id")]
        body_parts: List[str] = [f"# {topic}\n\n_Audience: {audience}_\n"]
        word_count = 0
        section_count = 0
        for section_id in ordered_section_ids:
            section = sections_value.get(section_id)
            if not isinstance(section, dict):
                continue
            text = section.get("text") or ""
            if not text:
                continue
            section_title = next(
                (s.get("title") for s in outline if s.get("section_id") == section_id),
                section_id,
            )
            body_parts.append(f"## {section_title}\n\n{text}")
            word_count += int(section.get("word_count") or len(text.split()))
            section_count += 1

        body = "\n\n".join(body_parts).strip()
        if not body or section_count == 0:
            return {
                "status": "error",
                "error": "no draft_sections found in scratchpad to publish",
                "verdict": "publish",
            }
    finally:
        db.close()

    metadata: Dict[str, Any] = {
        "audience": audience,
        "topic": topic,
        "review_verdict": review.get("verdict") if isinstance(review, dict) else None,
        "produced_by": document_type,
        "source_conversation_id": conversation_id,
        "section_count": section_count,
        "word_count": word_count,
    }
    if access_level:
        metadata["access_level"] = access_level
    if search_tier:
        metadata["search_tier"] = search_tier
    if team_slug:
        metadata["team_slug"] = team_slug
    if resolved_team_id is not None:
        metadata["team_id"] = resolved_team_id
    if extra_metadata and isinstance(extra_metadata, dict):
        metadata.update(extra_metadata)

    save_result = await workflow_save_authored_document(
        content=body,
        title=f"{topic} — Research Report",
        ecosystem_id=ecosystem_id,
        agent_id=author_agent_id or 0,
        document_type=document_type,
        metadata=metadata,
    )

    if save_result.get("status") != "success":
        return {
            "status": "error",
            "error": save_result.get("error") or "save_authored_document failed",
            "verdict": "publish",
        }

    return {
        "status": "published",
        "verdict": "publish",
        "file_id": save_result.get("file_id"),
        "filename": save_result.get("filename"),
        "canonical_key": save_result.get("canonical_key"),
        "word_count": word_count,
        "section_count": section_count,
        "access_level": access_level,
        "search_tier": search_tier,
        "team_slug": team_slug,
        "team_id": resolved_team_id,
    }


def finalize_unpublished_report(
    *,
    conversation_id: int,
    review: Dict[str, Any],
    **kwargs,
) -> Dict[str, Any]:
    """Return a structured 'not published' result when verdict != publish."""
    verdict = review.get("verdict") if isinstance(review, dict) else "unknown"
    issues = review.get("issues") if isinstance(review, dict) else []
    return {
        "status": "not_published",
        "verdict": verdict,
        "content_id": None,
        "issues": issues,
        "conversation_id": conversation_id,
    }
