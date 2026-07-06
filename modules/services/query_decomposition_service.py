"""
Query Decomposition Service

Breaks down complex multi-hop queries into simpler sub-queries
for better RAG retrieval on compound questions.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.services.unified_cost_service import UnifiedCostService, UsageRecord, MODALITY_LLM

logger = logging.getLogger(__name__)


class AggregationStrategy(str, Enum):
    """Strategy for aggregating results from sub-queries."""
    UNION = "union"  # Combine all results
    INTERSECTION = "intersection"  # Only common results
    SEQUENTIAL = "sequential"  # Chain results (answer feeds next query)
    WEIGHTED = "weighted"  # Weight sub-query results differently


@dataclass
class QueryDecomposition:
    """Represents a decomposed query."""
    original_query: str
    is_complex: bool
    sub_queries: List[str]
    aggregation_strategy: AggregationStrategy
    reasoning: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def get_all_queries(self) -> List[str]:
        """Get all queries to execute."""
        if self.is_complex and self.sub_queries:
            return self.sub_queries
        return [self.original_query]


class QueryDecompositionService:
    """
    Multi-hop query decomposition service.

    Detects complex queries that require multiple search steps
    and breaks them down into simpler sub-queries.

    Examples of complex queries:
    - "How does X relate to Y?" (relationship query)
    - "Compare X and Y" (comparison query)
    - "What is X and how does it affect Y?" (compound query)
    - "Find examples of X that also involve Y" (filtered compound)
    """

    # Patterns that indicate complex/multi-hop queries
    COMPLEXITY_PATTERNS = [
        # Comparison patterns
        r"\b(compare|comparison|versus|vs\.?|differ|difference)\b",
        r"\b(better|worse|advantage|disadvantage)\b.+\b(than|over|compared)\b",
        # Relationship patterns
        r"\b(relate|relationship|connection|between|interact)\b",
        r"\bhow\s+does\s+.+\s+(affect|impact|influence|connect)\b",
        # Compound question patterns
        r"\b(and|also|additionally)\b.+\?",
        r"\bwhat\s+is\s+.+\s+and\s+(how|why|when|where)\b",
        # Multi-part patterns
        r"\b(first|second|then|after|before)\b.+\b(then|after|next)\b",
        r"\b(both|either|neither)\b.+\b(and|or)\b",
        # Causal/reasoning patterns
        r"\bwhy\s+does\s+.+\s+(cause|lead|result)\b",
        r"\bwhat\s+(causes|leads|results)\s+.+\s+to\b",
    ]

    # Prompt for LLM-based decomposition
    DECOMPOSITION_PROMPT = """Analyze this search query and determine if it should be broken into sub-queries.

Query: "{query}"

If the query is simple (can be answered with a single search), respond with:
{{"is_complex": false, "sub_queries": [], "strategy": "union", "reasoning": "Simple query"}}

If the query is complex (requires multiple searches), break it into 2-{max_sub_queries} sub-queries:
{{"is_complex": true, "sub_queries": ["sub-query 1", "sub-query 2"], "strategy": "union|sequential|weighted", "reasoning": "explanation"}}

Strategies:
- union: Combine all results (default for most cases)
- sequential: Results from earlier queries inform later ones
- weighted: Some sub-queries are more important

Return ONLY valid JSON, no other text."""

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        max_sub_queries: int = 4,
        auto_detect_complexity: bool = True,
    ):
        """
        Initialize the query decomposition service.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: The ecosystem ID for LLM access
            max_sub_queries: Maximum number of sub-queries to generate
            auto_detect_complexity: Use heuristics before LLM
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.max_sub_queries = max_sub_queries
        self.auto_detect_complexity = auto_detect_complexity
        self._compiled_patterns = [
            re.compile(p, re.IGNORECASE)
            for p in self.COMPLEXITY_PATTERNS
        ]

    async def decompose(
        self,
        query: str,
        force_decomposition: bool = False,
    ) -> QueryDecomposition:
        """
        Analyze and potentially decompose a query.

        Args:
            query: The original search query
            force_decomposition: Skip heuristic check, use LLM

        Returns:
            QueryDecomposition with sub-queries if complex
        """
        if not query or not query.strip():
            return QueryDecomposition(
                original_query=query,
                is_complex=False,
                sub_queries=[],
                aggregation_strategy=AggregationStrategy.UNION,
            )

        clean_query = query.strip()

        # First, use heuristics to detect complexity
        if self.auto_detect_complexity and not force_decomposition:
            heuristic_complex = self._detect_complexity_heuristic(clean_query)
            if not heuristic_complex:
                return QueryDecomposition(
                    original_query=clean_query,
                    is_complex=False,
                    sub_queries=[],
                    aggregation_strategy=AggregationStrategy.UNION,
                    reasoning="Heuristic: simple query",
                )

        # Use LLM for decomposition
        try:
            decomposition = await self._decompose_with_llm(clean_query)
            return decomposition
        except Exception as e:
            logger.warning("LLM decomposition failed, using original: %s", e)
            return QueryDecomposition(
                original_query=clean_query,
                is_complex=False,
                sub_queries=[],
                aggregation_strategy=AggregationStrategy.UNION,
                reasoning=f"Decomposition failed: {str(e)}",
            )

    def _detect_complexity_heuristic(self, query: str) -> bool:
        """
        Use regex patterns to detect likely complex queries.

        This is a fast pre-filter before LLM decomposition.
        """
        # Check for multiple question marks
        if query.count("?") > 1:
            return True

        # Check for explicit conjunctions with questions
        if re.search(r"\b(and|or)\b.*\?", query, re.IGNORECASE):
            if len(query.split()) > 10:  # Only for longer queries
                return True

        # Check against complexity patterns
        for pattern in self._compiled_patterns:
            if pattern.search(query):
                return True

        # Check query length (long queries often complex)
        if len(query.split()) > 20:
            return True

        return False

    async def _decompose_with_llm(self, query: str) -> QueryDecomposition:
        """
        Use LLM to decompose the query.
        """
        try:
            from modules.providers.factory import get_llm_client
            from modules.models import Ecosystem

            # Get ecosystem config
            ecosystem = self.db.query(Ecosystem).filter_by(
                id=self.ecosystem_id
            ).first()

            if not ecosystem:
                raise ValueError(f"Ecosystem {self.ecosystem_id} not found")

            # Resolve via the canonical cascading config (ecosystem → admin
            # → fail). Capability is ``background_text_generation`` — Tier 2
            # (fast/cheap) work, NOT the main text_generation tier. Query
            # decomposition is non-chat NLP work where speed + cost matter
            # more than reasoning quality, so it deserves its own tier in
            # the seeded model_config rather than borrowing the chat tier's
            # model. Originally this had a hardcoded
            # ``google/gemini-2.5-flash-lite`` fallback; moved to seeded
            # YAML at admin/ecosystem.yaml::model_config.background_text_generation.
            from modules.cascading_config import CascadingConfigManager
            cc = CascadingConfigManager(self.db)
            resolved = cc.get_default_model_config(self.ecosystem_id, "background_text_generation")
            if not resolved or not resolved.get("provider") or not resolved.get("model"):
                raise RuntimeError(
                    "query_decomposition_service: no background_text_generation "
                    f"model configured for ecosystem {self.ecosystem_id} and no "
                    "admin default — set settings.model_config."
                    "background_text_generation in the seed YAML."
                )
            provider = resolved["provider"]
            model = resolved["model"]

            # Build prompt
            prompt = self.DECOMPOSITION_PROMPT.format(
                query=query,
                max_sub_queries=self.max_sub_queries,
            )

            # Get LLM client
            cfg = {
                "providers": {
                    provider: {"model": model}
                },
                "providers_config": {
                    provider: {"enabled": True}
                },
            }

            client = get_llm_client(
                provider,
                cfg,
                ecosystem_id=self.ecosystem_id,
                use_litellm=True,
            )

            # Generate response
            response = client.completion(
                prompt,
                temperature=0.3,  # Lower temperature for structured output
                max_tokens=500,
            )

            # Track cost for query decomposition
            response_text = response
            try:
                usage = None
                if hasattr(response, 'usage'):
                    usage = response.usage
                    response_text = response.choices[0].message.content if hasattr(response, 'choices') else str(response)
                elif isinstance(response, dict) and 'usage' in response:
                    usage = response['usage']
                    response_text = response.get('content', str(response))

                if usage:
                    input_tokens = getattr(usage, 'prompt_tokens', None) or usage.get('prompt_tokens', 0)
                    output_tokens = getattr(usage, 'completion_tokens', None) or usage.get('completion_tokens', 0)

                    if input_tokens or output_tokens:
                        cost_service = UnifiedCostService(self.db)
                        cost_service.record_usage(UsageRecord(
                            provider=provider,
                            model_name=model,
                            modality=MODALITY_LLM,
                            ecosystem_id=self.ecosystem_id,
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                            request_metadata={"source": "query_decomposition"},
                        ))
            except Exception as cost_err:
                logger.debug(f"Failed to record query decomposition cost: {cost_err}")

            # Parse response
            return self._parse_decomposition(query, response_text if isinstance(response_text, str) else str(response_text))

        except Exception as e:
            logger.warning("LLM decomposition failed: %s", e)
            # Return non-complex on failure (graceful degradation)
            return QueryDecomposition(
                original_query=query,
                is_complex=False,
                sub_queries=[],
                aggregation_strategy=AggregationStrategy.UNION,
                reasoning=f"LLM unavailable: {str(e)}",
            )

    def _parse_decomposition(
        self,
        original_query: str,
        response: str,
    ) -> QueryDecomposition:
        """
        Parse LLM response into QueryDecomposition.
        """
        from modules.utils.classifier_json import (
            FailMode,
            extract_classifier_json,
        )

        # Fail policy: FAIL_OPEN — fall back to a single-query (no
        # decomposition) result on parse failure. Retrieval still works
        # without query splitting; this is opportunistic optimisation.
        # Operators see fail-open frequency via
        # ``[CLASSIFIER_JSON] source=services.query_decomposition`` INFO logs.
        result = extract_classifier_json(
            response,
            source="services.query_decomposition",
            fail_mode=FailMode.FAIL_OPEN,
        )

        if not result.ok or not isinstance(result.data, dict):
            return QueryDecomposition(
                original_query=original_query,
                is_complex=False,
                sub_queries=[],
                aggregation_strategy=AggregationStrategy.UNION,
                reasoning=f"Parse error: {result.error or 'unparseable'}",
            )

        try:
            data = result.data
            is_complex = data.get("is_complex", False)
            sub_queries = data.get("sub_queries", [])
            strategy_str = data.get("strategy", "union").lower()
            reasoning = data.get("reasoning", "")

            # Map strategy
            strategy_map = {
                "union": AggregationStrategy.UNION,
                "sequential": AggregationStrategy.SEQUENTIAL,
                "intersection": AggregationStrategy.INTERSECTION,
                "weighted": AggregationStrategy.WEIGHTED,
            }
            strategy = strategy_map.get(strategy_str, AggregationStrategy.UNION)

            # Validate sub-queries
            if is_complex and not sub_queries:
                is_complex = False
            if sub_queries:
                sub_queries = [
                    str(q).strip()
                    for q in sub_queries[:self.max_sub_queries]
                    if q and str(q).strip()
                ]
                if not sub_queries:
                    is_complex = False

            return QueryDecomposition(
                original_query=original_query,
                is_complex=is_complex,
                sub_queries=sub_queries,
                aggregation_strategy=strategy,
                reasoning=reasoning,
            )
        except Exception as e:
            # Coercion failure on otherwise-parseable JSON — keep same
            # fail-open behaviour for resilience.
            logger.warning("Decomposition field coercion failed: %s", e)
            return QueryDecomposition(
                original_query=original_query,
                is_complex=False,
                sub_queries=[],
                aggregation_strategy=AggregationStrategy.UNION,
                reasoning=f"Error: {str(e)}",
            )

    def decompose_sync(
        self,
        query: str,
        force_decomposition: bool = False,
    ) -> QueryDecomposition:
        """
        Synchronous wrapper for decompose().
        """
        import asyncio

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # In async context, just use heuristics
                is_complex = self._detect_complexity_heuristic(query.strip())
                return QueryDecomposition(
                    original_query=query.strip(),
                    is_complex=is_complex,
                    sub_queries=[],  # Can't call LLM synchronously in async context
                    aggregation_strategy=AggregationStrategy.UNION,
                    reasoning="Sync fallback in async context",
                )
            return loop.run_until_complete(
                self.decompose(query, force_decomposition)
            )
        except RuntimeError:
            return asyncio.run(self.decompose(query, force_decomposition))
