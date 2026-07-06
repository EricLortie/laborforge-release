"""
Adaptive Context Window Management Service

Dynamically allocates context budget based on:
1. Query complexity (simple → complex multi-hop)
2. Available RAG content quality and quantity
3. Conversation stage (early → established)
4. Model context window size

Optimizes for Claude's 200K context while preventing waste
on low-complexity queries.
"""

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class QueryComplexity(Enum):
    """Query complexity levels."""
    SIMPLE = "simple"  # Single fact lookup, ~5K context
    MODERATE = "moderate"  # Multi-fact, comparison, ~15K context
    COMPLEX = "complex"  # Multi-hop, synthesis, ~40K context
    COMPREHENSIVE = "comprehensive"  # Research, analysis, ~100K context


@dataclass
class ContextBudgetAllocation:
    """Context budget allocation across sections."""
    total_budget: int
    system_prompt: int
    ecosystem_context: int
    agent_instructions: int
    memory_context: int
    rag_content: int
    conversation_history: int
    tools: int
    scratchpad: int
    reserved_for_response: int
    complexity: QueryComplexity
    rationale: str
    adjustments: List[str] = field(default_factory=list)


@dataclass
class RAGContentMetrics:
    """Metrics about available RAG content."""
    total_documents: int
    relevant_chunks: int
    avg_chunk_tokens: int
    total_available_tokens: int
    quality_score: float  # 0-1 based on similarity scores
    coverage_score: float  # 0-1 based on query coverage


class AdaptiveContextService:
    """
    Dynamically manages context allocation based on query characteristics.

    Allocation Strategy:
    1. Analyze query complexity
    2. Assess RAG content availability and quality
    3. Consider conversation stage
    4. Allocate context budget proportionally
    5. Adjust based on response requirements

    This prevents:
    - Wasting context on simple queries
    - Running out of context on complex queries
    - Including low-quality RAG content
    """

    # Base token budgets by complexity (for 200K context models)
    BASE_BUDGETS = {
        QueryComplexity.SIMPLE: {
            'total': 8000,
            'rag_content': 3000,
            'conversation_history': 2000,
            'reserved_for_response': 1500,
        },
        QueryComplexity.MODERATE: {
            'total': 25000,
            'rag_content': 12000,
            'conversation_history': 5000,
            'reserved_for_response': 3000,
        },
        QueryComplexity.COMPLEX: {
            'total': 60000,
            'rag_content': 35000,
            'conversation_history': 10000,
            'reserved_for_response': 5000,
        },
        QueryComplexity.COMPREHENSIVE: {
            'total': 150000,
            'rag_content': 100000,
            'conversation_history': 20000,
            'reserved_for_response': 10000,
        },
    }

    # Fixed allocations (same across complexity levels)
    FIXED_ALLOCATIONS = {
        'system_prompt': 1000,
        'ecosystem_context': 500,
        'agent_instructions': 1500,
        'memory_context': 1000,
        'tools': 2000,
        'scratchpad': 500,
    }

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        model_context_window: int = 200000,
    ):
        """
        Initialize the adaptive context service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID
            model_context_window: Model's maximum context window
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.model_context_window = model_context_window

    async def compute_budget_allocation(
        self,
        query: str,
        conversation_message_count: int = 0,
        rag_metrics: Optional[RAGContentMetrics] = None,
        force_complexity: Optional[QueryComplexity] = None,
    ) -> ContextBudgetAllocation:
        """
        Compute optimal context budget allocation for a query.

        Args:
            query: User query
            conversation_message_count: Number of messages so far
            rag_metrics: Metrics about available RAG content
            force_complexity: Override detected complexity

        Returns:
            ContextBudgetAllocation with section-by-section budgets
        """
        adjustments = []

        # Step 1: Determine query complexity
        if force_complexity:
            complexity = force_complexity
            adjustments.append(f"Complexity forced to {complexity.value}")
        else:
            complexity = await self._analyze_query_complexity(query)
            adjustments.append(f"Detected complexity: {complexity.value}")

        # Step 2: Get base budget for complexity
        base = self.BASE_BUDGETS[complexity].copy()

        # Step 3: Adjust based on conversation stage
        conversation_adjustment = self._adjust_for_conversation_stage(
            conversation_message_count,
            base,
        )
        if conversation_adjustment:
            adjustments.append(conversation_adjustment)

        # Step 4: Adjust based on RAG content quality
        if rag_metrics:
            rag_adjustment = self._adjust_for_rag_quality(rag_metrics, base)
            if rag_adjustment:
                adjustments.append(rag_adjustment)

        # Step 5: Ensure we don't exceed model limits
        total = base['total'] + sum(self.FIXED_ALLOCATIONS.values())
        if total > self.model_context_window * 0.9:  # Leave 10% margin
            scale = (self.model_context_window * 0.9) / total
            for key in base:
                base[key] = int(base[key] * scale)
            adjustments.append(f"Scaled down to fit model context ({self.model_context_window})")

        # Build rationale
        rationale = self._build_rationale(complexity, query, rag_metrics)

        return ContextBudgetAllocation(
            total_budget=base['total'],
            system_prompt=self.FIXED_ALLOCATIONS['system_prompt'],
            ecosystem_context=self.FIXED_ALLOCATIONS['ecosystem_context'],
            agent_instructions=self.FIXED_ALLOCATIONS['agent_instructions'],
            memory_context=self.FIXED_ALLOCATIONS['memory_context'],
            rag_content=base['rag_content'],
            conversation_history=base['conversation_history'],
            tools=self.FIXED_ALLOCATIONS['tools'],
            scratchpad=self.FIXED_ALLOCATIONS['scratchpad'],
            reserved_for_response=base['reserved_for_response'],
            complexity=complexity,
            rationale=rationale,
            adjustments=adjustments,
        )

    async def _analyze_query_complexity(self, query: str) -> QueryComplexity:
        """
        Analyze query to determine complexity level.

        Uses heuristics and optionally LLM for complex detection.
        """
        query_lower = query.lower()
        query_length = len(query.split())

        # Heuristic markers for complexity
        simple_markers = [
            'what is', 'who is', 'when was', 'where is',
            'define', 'meaning of', 'how much', 'how many',
        ]
        moderate_markers = [
            'compare', 'difference between', 'why', 'how does',
            'explain', 'describe', 'what are the', 'list',
        ]
        complex_markers = [
            'analyze', 'evaluate', 'synthesize', 'compare and contrast',
            'pros and cons', 'implications', 'relationship between',
            'how would', 'what if', 'design', 'create a plan',
        ]
        comprehensive_markers = [
            'research', 'comprehensive', 'in-depth', 'detailed analysis',
            'all aspects', 'full report', 'thorough', 'complete overview',
        ]

        # Check for markers
        for marker in comprehensive_markers:
            if marker in query_lower:
                return QueryComplexity.COMPREHENSIVE

        for marker in complex_markers:
            if marker in query_lower:
                return QueryComplexity.COMPLEX

        for marker in moderate_markers:
            if marker in query_lower:
                return QueryComplexity.MODERATE

        for marker in simple_markers:
            if marker in query_lower:
                return QueryComplexity.SIMPLE

        # Use query length as fallback
        if query_length <= 10:
            return QueryComplexity.SIMPLE
        elif query_length <= 25:
            return QueryComplexity.MODERATE
        elif query_length <= 50:
            return QueryComplexity.COMPLEX
        else:
            return QueryComplexity.COMPREHENSIVE

    def _adjust_for_conversation_stage(
        self,
        message_count: int,
        base: Dict[str, int],
    ) -> Optional[str]:
        """
        Adjust budget based on conversation stage.

        Early conversations need less history; established ones need more.
        """
        if message_count <= 2:
            # Early stage: reduce history, increase RAG
            base['conversation_history'] = int(base['conversation_history'] * 0.5)
            base['rag_content'] = int(base['rag_content'] * 1.2)
            return "Early conversation: reduced history, increased RAG"

        elif message_count >= 10:
            # Established: increase history, reduce RAG slightly
            base['conversation_history'] = int(base['conversation_history'] * 1.3)
            base['rag_content'] = int(base['rag_content'] * 0.9)
            return "Established conversation: increased history"

        return None

    def _adjust_for_rag_quality(
        self,
        metrics: RAGContentMetrics,
        base: Dict[str, int],
    ) -> Optional[str]:
        """
        Adjust RAG budget based on content quality and availability.
        """
        # If low quality, reduce RAG budget
        if metrics.quality_score < 0.5:
            base['rag_content'] = int(base['rag_content'] * 0.6)
            return f"Low RAG quality ({metrics.quality_score:.2f}): reduced RAG budget"

        # If high quality and lots available, increase
        if metrics.quality_score > 0.8 and metrics.total_available_tokens > base['rag_content']:
            increase = min(1.5, metrics.total_available_tokens / base['rag_content'])
            base['rag_content'] = int(base['rag_content'] * increase)
            return f"High RAG quality ({metrics.quality_score:.2f}): increased RAG budget"

        # If very little content available, reduce
        if metrics.total_available_tokens < base['rag_content'] * 0.3:
            base['rag_content'] = int(metrics.total_available_tokens * 1.1)
            return "Limited RAG content: adjusted to available"

        return None

    def _build_rationale(
        self,
        complexity: QueryComplexity,
        query: str,
        rag_metrics: Optional[RAGContentMetrics],
    ) -> str:
        """Build human-readable rationale for budget allocation."""
        parts = [f"Query complexity: {complexity.value}"]

        if complexity == QueryComplexity.SIMPLE:
            parts.append("Single-fact or lookup query, minimal context needed")
        elif complexity == QueryComplexity.MODERATE:
            parts.append("Multi-fact or comparison query, moderate context")
        elif complexity == QueryComplexity.COMPLEX:
            parts.append("Multi-hop or synthesis query, substantial context")
        else:
            parts.append("Research/analysis query, comprehensive context")

        if rag_metrics:
            parts.append(
                f"RAG: {rag_metrics.relevant_chunks} chunks, "
                f"quality={rag_metrics.quality_score:.2f}"
            )

        return "; ".join(parts)

    def get_rag_content_metrics(
        self,
        search_results: List[Any],
        query: str,
    ) -> RAGContentMetrics:
        """
        Calculate RAG content metrics from search results.

        Args:
            search_results: List of search results
            query: Original query

        Returns:
            RAGContentMetrics
        """
        if not search_results:
            return RAGContentMetrics(
                total_documents=0,
                relevant_chunks=0,
                avg_chunk_tokens=0,
                total_available_tokens=0,
                quality_score=0.0,
                coverage_score=0.0,
            )

        # Calculate metrics
        doc_ids = set()
        total_tokens = 0
        scores = []

        for result in search_results:
            doc_ids.add(result.document_id)
            tokens = result.metadata.get('tokens_used', len(result.content) // 4)
            total_tokens += tokens
            scores.append(result.similarity_score)

        avg_tokens = total_tokens // len(search_results) if search_results else 0
        quality_score = sum(scores) / len(scores) if scores else 0.0

        # Coverage score: how many query terms appear in results
        query_terms = set(query.lower().split())
        found_terms = 0
        all_content = " ".join(r.content.lower() for r in search_results)
        for term in query_terms:
            if term in all_content:
                found_terms += 1
        coverage = found_terms / len(query_terms) if query_terms else 0.0

        return RAGContentMetrics(
            total_documents=len(doc_ids),
            relevant_chunks=len(search_results),
            avg_chunk_tokens=avg_tokens,
            total_available_tokens=total_tokens,
            quality_score=quality_score,
            coverage_score=coverage,
        )


def get_adaptive_budget(
    db: Session,
    ecosystem_id: int,
    query: str,
    message_count: int = 0,
) -> ContextBudgetAllocation:
    """
    Synchronous convenience function to get adaptive budget.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        query: User query
        message_count: Conversation message count

    Returns:
        ContextBudgetAllocation
    """
    import asyncio

    service = AdaptiveContextService(db, ecosystem_id)

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # In async context, use simple heuristic
            return asyncio.get_event_loop().run_until_complete(
                service.compute_budget_allocation(query, message_count)
            )
        return loop.run_until_complete(
            service.compute_budget_allocation(query, message_count)
        )
    except RuntimeError:
        return asyncio.run(
            service.compute_budget_allocation(query, message_count)
        )
