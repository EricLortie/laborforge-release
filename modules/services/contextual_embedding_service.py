"""
Contextual Embedding Service

Implements contextual retrieval / late-chunking pattern where each chunk
is enriched with document context before embedding. This preserves cross-chunk
context that would otherwise be lost in traditional chunk-first approaches.

Reference: Anthropic's "Contextual Retrieval" (2024)
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class ContextualChunk:
    """A chunk with contextual prefix for improved embedding."""
    chunk_id: int
    original_text: str
    context_prefix: str
    contextualized_text: str
    document_id: int
    chunk_index: int
    metadata: Dict[str, Any]


class ContextualEmbeddingService:
    """
    Enhances chunk embeddings by prepending document context.

    Traditional RAG: chunk → embed → store
    Contextual RAG: chunk → add_context → embed → store

    The context prefix provides each chunk with awareness of:
    - Document title and type
    - Document summary or key points
    - Section/heading context
    - Position in document

    This dramatically improves retrieval for chunks that would otherwise
    be ambiguous without their document context.
    """

    # Maximum tokens for context prefix (prevents excessive prefix size)
    MAX_CONTEXT_PREFIX_TOKENS = 150

    # Template for context prefix
    CONTEXT_PREFIX_TEMPLATE = """<document_context>
Document: {title}
{summary_section}
Section: {section_heading}
Position: Chunk {chunk_index} of {total_chunks}
</document_context>

"""

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        max_context_tokens: int = 150,
    ):
        """
        Initialize the contextual embedding service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID
            max_context_tokens: Maximum tokens for context prefix
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.max_context_tokens = max_context_tokens

    def create_contextual_chunks(
        self,
        chunks: List[Dict[str, Any]],
        document_metadata: Dict[str, Any],
    ) -> List[ContextualChunk]:
        """
        Add context prefixes to chunks for improved embeddings.

        Args:
            chunks: List of chunk dicts with 'text', 'chunk_id', etc.
            document_metadata: Document metadata with title, summary, sections

        Returns:
            List of ContextualChunk with context prefixes
        """
        contextual_chunks = []

        # Extract document context
        title = document_metadata.get('title') or document_metadata.get('filename', 'Untitled')
        summary = document_metadata.get('summary', '')
        total_chunks = len(chunks)
        section_headings = document_metadata.get('section_headings', {})

        # Build summary section (truncate if needed)
        summary_section = ""
        if summary:
            # Truncate summary to fit within budget
            max_summary_chars = 200  # Roughly 50 tokens
            if len(summary) > max_summary_chars:
                summary = summary[:max_summary_chars] + "..."
            summary_section = f"Summary: {summary}"

        for chunk in chunks:
            chunk_id = chunk.get('chunk_id', 0)
            chunk_index = chunk.get('chunk_index', chunk_id)
            original_text = chunk.get('text', '')

            # Determine section heading for this chunk
            section_heading = self._get_section_for_chunk(
                chunk_index,
                section_headings,
                total_chunks
            )

            # Build context prefix
            context_prefix = self.CONTEXT_PREFIX_TEMPLATE.format(
                title=title,
                summary_section=summary_section,
                section_heading=section_heading or "Main content",
                chunk_index=chunk_index + 1,
                total_chunks=total_chunks,
            )

            # Create contextualized text (context + original)
            contextualized_text = context_prefix + original_text

            contextual_chunks.append(ContextualChunk(
                chunk_id=chunk_id,
                original_text=original_text,
                context_prefix=context_prefix,
                contextualized_text=contextualized_text,
                document_id=document_metadata.get('document_id', 0),
                chunk_index=chunk_index,
                metadata={
                    **chunk.get('metadata', {}),
                    'has_context_prefix': True,
                    'context_prefix_tokens': self._estimate_tokens(context_prefix),
                    'section_heading': section_heading,
                },
            ))

        logger.info(
            "Created %d contextual chunks for document '%s'",
            len(contextual_chunks),
            title
        )

        return contextual_chunks

    def _get_section_for_chunk(
        self,
        chunk_index: int,
        section_headings: Dict[int, str],
        total_chunks: int,
    ) -> Optional[str]:
        """
        Determine which section a chunk belongs to.

        Args:
            chunk_index: Index of the chunk
            section_headings: Dict mapping chunk index to section heading
            total_chunks: Total number of chunks

        Returns:
            Section heading or None
        """
        if not section_headings:
            return None

        # Find the most recent section heading at or before this chunk
        current_section = None
        for idx in sorted(section_headings.keys()):
            if idx <= chunk_index:
                current_section = section_headings[idx]
            else:
                break

        return current_section

    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count for text."""
        # Rough estimate: 1 token ≈ 4 characters
        return len(text) // 4

    async def generate_document_context(
        self,
        document_id: int,
        document_text: str,
        filename: str,
        mime_type: str = "text/plain",
    ) -> Dict[str, Any]:
        """
        Generate context metadata for a document using LLM.

        This creates the summary and section structure needed for
        contextual embeddings.

        Args:
            document_id: Document ID
            document_text: Full document text
            filename: Document filename
            mime_type: Document MIME type

        Returns:
            Document metadata with summary and sections
        """
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.factory import get_llm_client

        config_manager = CascadingConfigManager(self.db)

        # Get configured model for summarization
        model_config = config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
        llm_config = model_config.get('model_config', {}).get('text_generation', {})
        if not llm_config.get('provider') or not llm_config.get('model'):
            llm_config = config_manager.get_default_model_config(
                self.ecosystem_id,
                'text_generation',
            ) or {}
        provider_name = llm_config.get('provider')
        model_name = llm_config.get('model')

        try:
            if not provider_name or not model_name:
                raise RuntimeError(
                    f"No text_generation model configured for ecosystem {self.ecosystem_id}"
                )

            # Create LLM provider
            llm = get_llm_client(
                provider_name,
                {
                    "providers": {provider_name: {"model": model_name}},
                    "providers_config": {provider_name: {"enabled": True}},
                },
                ecosystem_id=self.ecosystem_id,
                use_litellm=True,
            )

            # Generate summary and extract sections
            # Use a small context window (first 4000 chars) for efficiency
            sample_text = document_text[:4000]

            prompt = f"""Analyze this document and provide:
1. A concise 1-2 sentence summary of its main topic/purpose
2. Key section headings if present (as a list)

Document filename: {filename}
Document type: {mime_type}

Content (first portion):
{sample_text}

Respond in this exact JSON format:
{{"summary": "...", "sections": ["Section 1", "Section 2", ...]}}"""

            # Run inside call_context so the litellm cost callback attributes
            # the resulting UnifiedCostRecord to this ecosystem. The estimated
            # token-count fallback that lived here was inaccurate (prompt//4
            # for input, hardcoded 100 for output) and now double-counts with
            # the callback's row, so it's gone. The `operation` tag lands in
            # request_metadata.task_id so the attribution-quality integrity
            # check recognizes vectorization context-generation calls.
            from modules.providers.litellm_cost_callback import call_context
            with call_context(
                ecosystem_id=self.ecosystem_id,
                operation="vectorization.document_context",
            ):
                response = llm.completion(prompt, max_tokens=300)

            # Parse response
            import json
            try:
                # Extract JSON from response
                if hasattr(response, "choices"):
                    response_text = response.choices[0].message.content
                elif isinstance(response, dict):
                    response_text = str(response.get("content") or response)
                else:
                    response_text = str(response)
                # Find JSON in response
                start = response_text.find('{')
                end = response_text.rfind('}') + 1
                if start >= 0 and end > start:
                    result = json.loads(response_text[start:end])
                else:
                    result = {"summary": "", "sections": []}
            except (json.JSONDecodeError, IndexError):
                logger.warning("Failed to parse document context response")
                result = {"summary": "", "sections": []}

            return {
                "document_id": document_id,
                "title": self._extract_title(filename, document_text),
                "filename": filename,
                "summary": result.get("summary", ""),
                "section_headings": self._sections_to_chunk_map(
                    result.get("sections", []),
                    document_text,
                ),
            }

        except Exception as e:
            logger.warning("Failed to generate document context: %s", e)
            return {
                "document_id": document_id,
                "title": self._extract_title(filename, document_text),
                "filename": filename,
                "summary": "",
                "section_headings": {},
            }

    def _extract_title(self, filename: str, document_text: str) -> str:
        """Extract document title from filename or first line."""
        # Try to use filename without extension
        import os
        name = os.path.splitext(filename)[0]

        # Clean up common patterns
        name = name.replace('_', ' ').replace('-', ' ')

        # If it looks like a good title, use it
        if len(name) > 3 and len(name) < 100:
            return name.title()

        # Otherwise try first line of document
        first_line = document_text.split('\n')[0].strip()
        if first_line and len(first_line) < 100:
            # Remove markdown headers
            if first_line.startswith('#'):
                first_line = first_line.lstrip('#').strip()
            return first_line

        return filename

    def _sections_to_chunk_map(
        self,
        sections: List[str],
        document_text: str,
    ) -> Dict[int, str]:
        """
        Map section headings to approximate chunk indices.

        This is a heuristic - we estimate chunk boundaries based on
        where sections appear in the document.
        """
        if not sections:
            return {}

        section_map = {}
        doc_length = len(document_text)

        # Assume ~1000 chars per chunk (rough estimate)
        chars_per_chunk = 1000

        for section in sections:
            # Find section in document
            pos = document_text.lower().find(section.lower())
            if pos >= 0:
                # Estimate chunk index
                chunk_idx = pos // chars_per_chunk
                section_map[chunk_idx] = section

        return section_map


def create_contextual_chunks_for_document(
    db: Session,
    ecosystem_id: int,
    chunks: List[Dict[str, Any]],
    document_metadata: Dict[str, Any],
) -> List[ContextualChunk]:
    """
    Convenience function to create contextual chunks.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        chunks: List of chunk dicts
        document_metadata: Document metadata

    Returns:
        List of ContextualChunk
    """
    service = ContextualEmbeddingService(db, ecosystem_id)
    return service.create_contextual_chunks(chunks, document_metadata)
