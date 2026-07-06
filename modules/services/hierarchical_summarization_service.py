"""
Hierarchical Summarization Service

Creates multi-level summaries for large documents:
1. Chunk summaries (~50 tokens each)
2. Section summaries (combining chunk summaries)
3. Document summary (combining section summaries)

This enables efficient retrieval and context assembly for documents
that exceed the context window.

Leverages existing Summarizer agent infrastructure for consistent
summarization quality.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class ChunkSummary:
    """Summary of a single chunk."""
    chunk_id: int
    chunk_index: int
    original_tokens: int
    summary: str
    summary_tokens: int
    key_points: List[str] = field(default_factory=list)


@dataclass
class SectionSummary:
    """Summary of a document section."""
    section_name: str
    section_index: int
    chunk_summaries: List[ChunkSummary]
    summary: str
    summary_tokens: int
    key_points: List[str] = field(default_factory=list)


@dataclass
class DocumentSummary:
    """Complete hierarchical document summary."""
    document_id: int
    title: str
    document_summary: str
    summary_tokens: int
    section_summaries: List[SectionSummary]
    total_original_tokens: int
    total_summary_tokens: int
    compression_ratio: float
    key_insights: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class HierarchicalSummarizationService:
    """
    Creates hierarchical summaries for efficient retrieval.

    Architecture:
    1. Chunk Level: Summarize each chunk to ~50 tokens
    2. Section Level: Combine chunk summaries, summarize to ~200 tokens
    3. Document Level: Combine section summaries, summarize to ~500 tokens

    This creates a pyramid of summaries that allows:
    - Quick document-level matching
    - Efficient section-level drilling
    - Full chunk access when needed
    """

    # Target token counts for each level
    CHUNK_SUMMARY_TOKENS = 50
    SECTION_SUMMARY_TOKENS = 200
    DOCUMENT_SUMMARY_TOKENS = 500

    # Maximum chunks to process at once
    MAX_CHUNKS_PER_BATCH = 10

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        use_summarizer_agent: bool = True,
    ):
        """
        Initialize the hierarchical summarization service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID
            use_summarizer_agent: Use Summarizer agent (vs direct LLM)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.use_summarizer_agent = use_summarizer_agent

    async def create_document_summary(
        self,
        document_id: int,
        chunks: Optional[List[Dict[str, Any]]] = None,
        force_regenerate: bool = False,
    ) -> DocumentSummary:
        """
        Create hierarchical summary for a document.

        Args:
            document_id: Document ID
            chunks: Optional pre-loaded chunks (otherwise loaded from DB)
            force_regenerate: Regenerate even if cached

        Returns:
            DocumentSummary with all levels
        """
        from modules.models import EcosystemDocument, EcosystemDocumentChunk

        # Get document
        document = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == self.ecosystem_id,
        ).first()

        if not document:
            raise ValueError(f"Document {document_id} not found")

        # Check for cached summary
        rag_metadata = document.rag_metadata or {}
        if not force_regenerate and 'hierarchical_summary' in rag_metadata:
            cached = rag_metadata['hierarchical_summary']
            return self._deserialize_summary(cached, document_id, document.title)

        # Load chunks if not provided
        if chunks is None:
            db_chunks = self.db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id,
            ).order_by(EcosystemDocumentChunk.chunk_index).all()

            chunks = [
                {
                    'chunk_id': c.id,
                    'chunk_index': c.chunk_index,
                    'content': c.content,
                    'tokens': c.tokens_used or len(c.content) // 4,
                    'section_heading': (c.chunk_metadata or {}).get('section_heading'),
                }
                for c in db_chunks
            ]

        # Step 1: Create chunk summaries
        chunk_summaries = await self._summarize_chunks(chunks)

        # Step 2: Group by section and create section summaries
        sections = self._group_by_section(chunk_summaries)
        section_summaries = await self._summarize_sections(sections)

        # Step 3: Create document summary
        document_summary_text, key_insights = await self._summarize_document(
            section_summaries,
            document.title or document.filename,
        )

        # Calculate totals
        total_original = sum(c.get('tokens', 0) for c in chunks)
        total_summary = (
            sum(cs.summary_tokens for cs in chunk_summaries) +
            sum(ss.summary_tokens for ss in section_summaries) +
            self._estimate_tokens(document_summary_text)
        )

        summary = DocumentSummary(
            document_id=document_id,
            title=document.title or document.filename,
            document_summary=document_summary_text,
            summary_tokens=self._estimate_tokens(document_summary_text),
            section_summaries=section_summaries,
            total_original_tokens=total_original,
            total_summary_tokens=total_summary,
            compression_ratio=total_original / total_summary if total_summary > 0 else 0,
            key_insights=key_insights,
            metadata={
                'chunk_count': len(chunks),
                'section_count': len(section_summaries),
            },
        )

        # Cache the summary
        await self._cache_summary(document_id, summary)

        logger.info(
            "Created hierarchical summary for document %d: %d chunks → %d sections → 1 document (%.1fx compression)",
            document_id,
            len(chunks),
            len(section_summaries),
            summary.compression_ratio,
        )

        return summary

    async def _summarize_chunks(
        self,
        chunks: List[Dict[str, Any]],
    ) -> List[ChunkSummary]:
        """Create summaries for individual chunks."""
        chunk_summaries = []

        # Process in batches
        for i in range(0, len(chunks), self.MAX_CHUNKS_PER_BATCH):
            batch = chunks[i:i + self.MAX_CHUNKS_PER_BATCH]

            for chunk in batch:
                summary_text, key_points = await self._generate_summary(
                    chunk['content'],
                    target_tokens=self.CHUNK_SUMMARY_TOKENS,
                    context=f"Chunk {chunk['chunk_index']} of document",
                )

                chunk_summaries.append(ChunkSummary(
                    chunk_id=chunk['chunk_id'],
                    chunk_index=chunk['chunk_index'],
                    original_tokens=chunk.get('tokens', 0),
                    summary=summary_text,
                    summary_tokens=self._estimate_tokens(summary_text),
                    key_points=key_points,
                ))

        return chunk_summaries

    async def _summarize_sections(
        self,
        sections: Dict[str, List[ChunkSummary]],
    ) -> List[SectionSummary]:
        """Create summaries for document sections."""
        section_summaries = []

        for idx, (section_name, chunk_summaries) in enumerate(sections.items()):
            # Combine chunk summaries
            combined = "\n".join([
                f"- {cs.summary}"
                for cs in chunk_summaries
            ])

            summary_text, key_points = await self._generate_summary(
                combined,
                target_tokens=self.SECTION_SUMMARY_TOKENS,
                context=f"Section: {section_name}",
            )

            section_summaries.append(SectionSummary(
                section_name=section_name,
                section_index=idx,
                chunk_summaries=chunk_summaries,
                summary=summary_text,
                summary_tokens=self._estimate_tokens(summary_text),
                key_points=key_points,
            ))

        return section_summaries

    async def _summarize_document(
        self,
        section_summaries: List[SectionSummary],
        title: str,
    ) -> tuple[str, List[str]]:
        """Create document-level summary from section summaries."""
        # Combine section summaries
        combined = "\n\n".join([
            f"## {ss.section_name}\n{ss.summary}"
            for ss in section_summaries
        ])

        summary_text, key_insights = await self._generate_summary(
            combined,
            target_tokens=self.DOCUMENT_SUMMARY_TOKENS,
            context=f"Document: {title}",
            extract_insights=True,
        )

        return summary_text, key_insights

    async def _generate_summary(
        self,
        text: str,
        target_tokens: int,
        context: str = "",
        extract_insights: bool = False,
    ) -> tuple[str, List[str]]:
        """
        Generate a summary using LLM.

        Uses the Summarizer agent if configured, otherwise direct LLM call.
        """
        if self.use_summarizer_agent:
            return await self._summarize_with_agent(
                text, target_tokens, context, extract_insights
            )
        else:
            return await self._summarize_with_llm(
                text, target_tokens, context, extract_insights
            )

    async def _summarize_with_agent(
        self,
        text: str,
        target_tokens: int,
        context: str,
        extract_insights: bool,
    ) -> tuple[str, List[str]]:
        """Use Summarizer agent for summarization."""
        # Resolve Summarizer: ecosystem-local -> admin system cascade ->
        # primary-agent fallback (solo installs). Direct LLM stays the final
        # fallback if no primary agent is configured anywhere.
        from modules.services.entity_management.agent_service import AgentService

        summarizer = AgentService(
            self.db, ecosystem_id=self.ecosystem_id
        ).resolve_role_agent("summarizer", require_enabled=True)

        if not summarizer:
            logger.warning("Summarizer agent not found, using direct LLM")
            return await self._summarize_with_llm(
                text, target_tokens, context, extract_insights
            )

        try:
            from modules.conversations.conversation_runner import ConversationRunner

            # Create summarization request
            prompt = f"""Summarize the following text in approximately {target_tokens} tokens.
{f'Context: {context}' if context else ''}
{f'Also extract 3-5 key insights.' if extract_insights else ''}

Text to summarize:
{text[:8000]}  # Limit input size

Provide your response as:
SUMMARY: [your summary]
{f'INSIGHTS: [bullet points]' if extract_insights else ''}"""

            runner = ConversationRunner(self.db, self.ecosystem_id)
            response = await runner.run_single_turn(
                agent=summarizer,
                message=prompt,
                max_tokens=target_tokens * 2,
            )

            # Parse response
            summary, insights = self._parse_summary_response(
                response.content,
                extract_insights,
            )

            return summary, insights

        except Exception as e:
            logger.warning("Summarizer agent failed: %s, using direct LLM", e)
            return await self._summarize_with_llm(
                text, target_tokens, context, extract_insights
            )

    async def _summarize_with_llm(
        self,
        text: str,
        target_tokens: int,
        context: str,
        extract_insights: bool,
    ) -> tuple[str, List[str]]:
        """Use direct LLM call for summarization."""
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.factory import get_llm_client

        config_manager = CascadingConfigManager(self.db)
        model_config = config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
        llm_config = model_config.get('model_config', {}).get('text_generation', {})

        try:
            if not llm_config.get('provider') or not llm_config.get('model'):
                llm_config = config_manager.get_default_model_config(
                    self.ecosystem_id,
                    'text_generation',
                ) or {}

            if not llm_config.get('provider') or not llm_config.get('model'):
                raise RuntimeError(
                    f"No text_generation model configured for ecosystem {self.ecosystem_id}"
                )

            provider = llm_config['provider']
            model = llm_config['model']
            llm = get_llm_client(
                provider,
                {
                    "providers": {provider: {"model": model}},
                    "providers_config": {provider: {"enabled": True}},
                },
                ecosystem_id=self.ecosystem_id,
                use_litellm=True,
            )

            prompt = f"""Summarize the following text in approximately {target_tokens} tokens.
{f'Context: {context}' if context else ''}

Text:
{text[:8000]}

Provide a concise summary."""

            response = llm.completion(prompt, max_tokens=target_tokens * 2)
            if hasattr(response, "choices"):
                summary = response.choices[0].message.content.strip()
            elif isinstance(response, dict):
                summary = str(response.get("content") or response).strip()
            else:
                summary = str(response).strip()

            # Simple insight extraction
            insights = []
            if extract_insights:
                insights = self._extract_simple_insights(summary)

            return summary, insights

        except Exception as e:
            logger.error("LLM summarization failed: %s", e)
            # Return truncated text as fallback
            return text[:target_tokens * 4], []

    def _parse_summary_response(
        self,
        response: str,
        extract_insights: bool,
    ) -> tuple[str, List[str]]:
        """Parse summary response from agent."""
        summary = response
        insights = []

        if "SUMMARY:" in response:
            parts = response.split("SUMMARY:", 1)
            if len(parts) > 1:
                summary_part = parts[1]
                if "INSIGHTS:" in summary_part:
                    summary, insights_part = summary_part.split("INSIGHTS:", 1)
                    summary = summary.strip()
                    # Parse bullet points
                    for line in insights_part.strip().split('\n'):
                        line = line.strip().lstrip('-•*').strip()
                        if line:
                            insights.append(line)
                else:
                    summary = summary_part.strip()

        return summary, insights

    def _extract_simple_insights(self, text: str) -> List[str]:
        """Extract key sentences as insights."""
        sentences = text.replace('\n', ' ').split('.')
        # Take first 3 non-empty sentences
        insights = []
        for s in sentences:
            s = s.strip()
            if len(s) > 20:
                insights.append(s)
            if len(insights) >= 3:
                break
        return insights

    def _group_by_section(
        self,
        chunk_summaries: List[ChunkSummary],
    ) -> Dict[str, List[ChunkSummary]]:
        """Group chunk summaries by section."""
        # For now, group by chunk ranges (no section metadata)
        # Each ~5 chunks becomes a section
        sections: Dict[str, List[ChunkSummary]] = {}
        section_size = 5

        for i, cs in enumerate(chunk_summaries):
            section_idx = i // section_size
            section_name = f"Section {section_idx + 1}"
            if section_name not in sections:
                sections[section_name] = []
            sections[section_name].append(cs)

        return sections

    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count."""
        return len(text) // 4

    async def _cache_summary(
        self,
        document_id: int,
        summary: DocumentSummary,
    ):
        """Cache summary in document metadata."""
        from modules.models import EcosystemDocument

        doc = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
        ).first()

        if doc:
            rag_metadata = doc.rag_metadata or {}
            rag_metadata['hierarchical_summary'] = {
                'document_summary': summary.document_summary,
                'key_insights': summary.key_insights,
                'section_summaries': [
                    {
                        'name': ss.section_name,
                        'summary': ss.summary,
                    }
                    for ss in summary.section_summaries
                ],
                'compression_ratio': summary.compression_ratio,
            }
            doc.rag_metadata = rag_metadata
            self.db.commit()

    def _deserialize_summary(
        self,
        cached: Dict[str, Any],
        document_id: int,
        title: str,
    ) -> DocumentSummary:
        """Deserialize cached summary."""
        section_summaries = [
            SectionSummary(
                section_name=ss['name'],
                section_index=i,
                chunk_summaries=[],
                summary=ss['summary'],
                summary_tokens=self._estimate_tokens(ss['summary']),
            )
            for i, ss in enumerate(cached.get('section_summaries', []))
        ]

        return DocumentSummary(
            document_id=document_id,
            title=title,
            document_summary=cached.get('document_summary', ''),
            summary_tokens=self._estimate_tokens(cached.get('document_summary', '')),
            section_summaries=section_summaries,
            total_original_tokens=0,  # Not cached
            total_summary_tokens=0,
            compression_ratio=cached.get('compression_ratio', 0),
            key_insights=cached.get('key_insights', []),
        )

    async def get_summary_for_retrieval(
        self,
        document_id: int,
        max_tokens: int = 500,
    ) -> str:
        """
        Get a summary optimized for retrieval context.

        Combines document and section summaries within token budget.
        """
        summary = await self.create_document_summary(document_id)

        # Build context string
        parts = [f"# {summary.title}", "", summary.document_summary]

        current_tokens = self._estimate_tokens("\n".join(parts))

        # Add section summaries if budget allows
        for ss in summary.section_summaries:
            section_text = f"\n\n## {ss.section_name}\n{ss.summary}"
            section_tokens = self._estimate_tokens(section_text)

            if current_tokens + section_tokens <= max_tokens:
                parts.append(section_text)
                current_tokens += section_tokens
            else:
                break

        return "\n".join(parts)


async def create_document_summary(
    db: Session,
    ecosystem_id: int,
    document_id: int,
) -> DocumentSummary:
    """
    Convenience function to create document summary.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        document_id: Document ID

    Returns:
        DocumentSummary
    """
    service = HierarchicalSummarizationService(db, ecosystem_id)
    return await service.create_document_summary(document_id)
