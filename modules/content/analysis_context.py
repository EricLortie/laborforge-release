"""
Analysis Context Formatter - Prepare document data for Summarizer agent.

This module formats document data and sampled chunks into a structure optimized
for LLM-based document summarization.
"""

import logging
from typing import Dict, Any, List

logger = logging.getLogger(__name__)


async def prepare_document_context(
    document_data: Dict[str, Any],
    sampled_content: Dict[str, Any],
    chunk_count: int,
    trigger_reason: str
) -> Dict[str, Any]:
    """
    Format document data and chunks for Summarizer agent consumption.
    
    This function transforms raw document and chunk data into a structured format
    that's optimized for LLM analysis, including:
    - Formatted chunk text (with chunk numbers)
    - Document metadata
    - Sampling information
    - Analysis hints based on document type
    
    Args:
        document_data: Raw document data from content_loader
        sampled_content: Sampled chunks from document_sampler
        chunk_count: Total number of chunks created during RAG
        trigger_reason: Why this summarization was triggered
    
    Returns:
        Dictionary containing:
        - content_id: ID of document
        - filename: Document filename
        - content_reference: Tool usage instructions for reading content
        - preview: Brief preview from first chunk (300 chars max)
        - sample_count: Number of chunks sampled
        - chunk_count: Total chunks in document
        - coverage_estimate: How much of document is represented
        - size_formatted: Human-readable file size
        - uploader_name: Who uploaded the document
        - trigger_reason: Why summarization was triggered
        - document_hints: Suggested focus areas
    
    Example:
        context = await prepare_document_context(
            document_data={...},
            sampled_content={...},
            chunk_count=50,
            trigger_reason="rag_complete"
        )
        # Returns formatted context ready for LLM prompt
    """
    try:
        logger.debug(
            f"Preparing document analysis context for content "
            f"{document_data.get('content_id')} (trigger={trigger_reason})"
        )
        
        content_id = document_data.get("content_id")
        filename = document_data.get("filename", "unknown")
        content_type = document_data.get("content_type", "application/octet-stream")
        
        # Get chunks for preview/reference
        chunks = sampled_content.get("chunks", [])
        
        # Calculate sampling metrics
        sample_count = sampled_content.get("sample_count", 0)
        total_chunks = sampled_content.get("total_chunks", chunk_count)
        coverage_estimate = sampled_content.get("coverage_estimate", 0.0)
        strategy_used = sampled_content.get("strategy_used", "unknown")
        
        # Generate analysis hints based on document characteristics
        document_hints = _generate_document_hints(
            filename=filename,
            content_type=content_type,
            size_bytes=document_data.get("size_bytes", 0),
            chunk_count=total_chunks,
            coverage=coverage_estimate
        )
        
        # Build result
        result = {
            "content_id": content_id,
            "filename": filename,
            "content_type": content_type,
            "content_reference": _build_content_reference(content_id, sample_count, total_chunks, strategy_used),
            "preview": _get_preview_text(chunks),
            "sample_count": sample_count,
            "chunk_count": total_chunks,
            "coverage_estimate": coverage_estimate,
            "sampling_strategy": strategy_used,
            "size_formatted": document_data.get("size_formatted", "Unknown"),
            "size_bytes": document_data.get("size_bytes", 0),
            "uploader_name": document_data.get("uploader_name", "Unknown"),
            "uploaded_at": document_data.get("uploaded_at"),
            "trigger_reason": trigger_reason,
            "document_hints": document_hints,
            "rag_status": document_data.get("rag_status", "unknown"),
        }
        
        logger.info(
            f"Prepared document analysis context for {filename}: "
            f"{sample_count}/{total_chunks} chunks ({coverage_estimate:.0%} coverage)"
        )
        
        return result
    
    except Exception as e:
        logger.error(
            f"Failed to prepare document analysis context: {e}",
            exc_info=True
        )
        raise RuntimeError(f"Failed to prepare document context: {str(e)}")


def _format_chunks_for_llm(chunks: List[Dict[str, Any]]) -> str:
    """
    Format document chunks into a readable text for LLM analysis.
    
    Args:
        chunks: List of chunk dictionaries
    
    Returns:
        Formatted string suitable for LLM prompt
    """
    if not chunks:
        return "(No chunks available - document may be empty or processing failed)"
    
    formatted_lines = []
    formatted_lines.append(f"Total chunks provided: {len(chunks)}")
    formatted_lines.append("")
    
    for i, chunk in enumerate(chunks, 1):
        text = chunk.get("text", "").strip()
        chunk_index = chunk.get("chunk_index", i - 1)
        
        # Truncate very long chunks
        if len(text) > 1500:
            text = text[:1497] + "..."
        
        formatted_lines.append(f"--- Chunk {chunk_index + 1} ---")
        formatted_lines.append(text)
        formatted_lines.append("")  # Blank line between chunks
    
    return "\n".join(formatted_lines)


def _generate_document_hints(
    filename: str,
    content_type: str,
    size_bytes: int,
    chunk_count: int,
    coverage: float
) -> List[str]:
    """
    Generate analysis hints based on document characteristics.
    
    Args:
        filename: Document filename
        content_type: MIME type
        size_bytes: File size
        chunk_count: Number of chunks
        coverage: Sampling coverage (0-1)
    
    Returns:
        List of hints for the Summarizer agent
    """
    hints = []
    
    # File type hints
    extension = filename.split('.')[-1].lower() if '.' in filename else None
    
    if extension in ['pdf']:
        hints.append("PDF document - may contain structured sections and headings")
    elif extension in ['md', 'markdown']:
        hints.append("Markdown document - look for headers and structured formatting")
    elif extension in ['txt', 'text']:
        hints.append("Plain text document - focus on content organization")
    elif extension in ['doc', 'docx']:
        hints.append("Word document - may contain formal structure")
    elif extension in ['py', 'js', 'ts', 'java', 'cpp', 'go']:
        hints.append("Source code - identify purpose, main components, and functionality")
    elif extension in ['json', 'yaml', 'yml', 'xml']:
        hints.append("Structured data - identify schema and purpose")
    
    # Size hints
    if size_bytes < 10000:  # < 10 KB
        hints.append("Small document - likely concise and focused")
    elif size_bytes > 1000000:  # > 1 MB
        hints.append("Large document - focus on high-level structure and main themes")
    
    # Chunk count hints
    if chunk_count < 5:
        hints.append("Few chunks - document is brief, be comprehensive")
    elif chunk_count > 50:
        hints.append("Many chunks - document is extensive, focus on key concepts")
    
    # Coverage hints
    if coverage < 0.5:
        hints.append(f"Limited sampling ({coverage:.0%} coverage) - focus on general themes")
    elif coverage >= 0.9:
        hints.append(f"Near-complete sampling ({coverage:.0%} coverage) - detailed analysis possible")
    
    # Content type hints
    if 'image' in content_type:
        hints.append("Image file - summarization may be limited without OCR")
    elif 'video' in content_type or 'audio' in content_type:
        hints.append("Media file - summarization limited to metadata")
    
    # General guidance
    hints.append("Identify document purpose, key topics, and practical applications")
    hints.append("Note any prerequisites, dependencies, or related concepts")

    return hints


def _build_content_reference(content_id: int, sample_count: int, total_chunks: int, strategy: str) -> str:
    """
    Build tool usage instructions for the agent.

    Provides guidance on how to read document content based on size,
    directing agents to appropriate MCP tools.

    Args:
        content_id: ID of the content/document
        sample_count: Number of chunks sampled
        total_chunks: Total chunks in document
        strategy: Sampling strategy used

    Returns:
        String with tool usage instructions
    """
    if total_chunks <= 5:
        return f"Small document ({total_chunks} chunks). Use `read_document_chunks(content_id={content_id})` to read all content."
    elif total_chunks <= 30:
        return f"Medium document ({total_chunks} chunks). Use `read_document_chunks(content_id={content_id}, limit=15)` then continue if needed."
    else:
        return f"Large document ({total_chunks} chunks). Use `rag_search_content` for key topics, then `read_document_chunks` for specific sections."


def _get_preview_text(chunks: List[Dict[str, Any]], max_chars: int = 300) -> str:
    """
    Get a brief preview from the first chunk.

    Provides quick context for the agent without including full content.

    Args:
        chunks: List of chunk dictionaries
        max_chars: Maximum characters for preview

    Returns:
        Preview text from first chunk
    """
    if not chunks:
        return "(No preview available)"
    first_chunk = chunks[0].get("text", "").strip()
    if len(first_chunk) > max_chars:
        return first_chunk[:max_chars] + "..."
    return first_chunk

