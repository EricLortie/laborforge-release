"""
Query Expansion Service

LLM-based query expansion that generates semantic query variants
to improve RAG search recall.
"""

import json
import logging
from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy.orm import Session

from modules.services.unified_cost_service import UnifiedCostService, UsageRecord, MODALITY_LLM

logger = logging.getLogger(__name__)


@dataclass
class ExpandedQuery:
    """Represents an expanded query with variants."""
    original_query: str
    variants: List[str]
    include_original: bool

    def all_queries(self) -> List[str]:
        """Get all queries including original if configured."""
        if self.include_original:
            return [self.original_query] + self.variants
        return self.variants if self.variants else [self.original_query]


class QueryExpansionService:
    """
    LLM-based query expansion service.

    Generates semantic variants of a query to improve search recall:
    - Synonyms and paraphrases
    - Related concepts
    - Alternative phrasings

    Gracefully degrades if LLM is unavailable.
    """

    # Prompt template for query expansion
    EXPANSION_PROMPT = """Generate {max_variants} alternative search queries for the following query.
Each variant should capture the same intent but use different words or phrasings.
Focus on:
- Synonyms and paraphrases
- Related technical terms
- Alternative phrasings that might appear in documentation

Original query: "{query}"

Return ONLY a JSON array of strings with the alternative queries, no explanation.
Example format: ["alternative query 1", "alternative query 2"]

Alternative queries:"""

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        max_variants: int = 3,
        include_original: bool = True,
    ):
        """
        Initialize the query expansion service.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: The ecosystem ID for LLM access
            max_variants: Maximum number of query variants to generate
            include_original: Whether to include the original query in results
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.max_variants = max_variants
        self.include_original = include_original

    async def expand(
        self,
        query: str,
        max_variants: Optional[int] = None,
    ) -> ExpandedQuery:
        """
        Expand a query into semantic variants using LLM.

        Args:
            query: The original search query
            max_variants: Override for maximum variants

        Returns:
            ExpandedQuery with original and variants
        """
        if not query or not query.strip():
            return ExpandedQuery(
                original_query=query,
                variants=[],
                include_original=self.include_original,
            )

        variants_count = max_variants or self.max_variants

        try:
            # Get LLM client for expansion
            variants = await self._generate_variants(query.strip(), variants_count)

            logger.debug(
                "Query expansion: original=%r variants=%s",
                query[:50],
                len(variants)
            )

            return ExpandedQuery(
                original_query=query.strip(),
                variants=variants,
                include_original=self.include_original,
            )

        except Exception as e:
            logger.warning("Query expansion failed, using original only: %s", e)
            return ExpandedQuery(
                original_query=query.strip(),
                variants=[],
                include_original=self.include_original,
            )

    async def _generate_variants(
        self,
        query: str,
        max_variants: int,
    ) -> List[str]:
        """
        Generate query variants using LLM.

        Returns empty list on failure (graceful degradation).
        """
        try:
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager

            # Get model configuration
            config_manager = CascadingConfigManager(self.db)

            # Get text generation model from ecosystem config
            ecosystem = self.db.query(
                __import__('modules.models', fromlist=['Ecosystem']).Ecosystem
            ).filter_by(id=self.ecosystem_id).first()

            if not ecosystem:
                logger.warning("Ecosystem %s not found for query expansion", self.ecosystem_id)
                return []

            # Query expansion is structured pre-retrieval work (generating
            # alternate phrasings), the same class as query_decomposition and
            # the reranker — use the Tier-2 background model, not the working
            # chat tier.
            text_gen_config = config_manager.get_default_model_config(
                self.ecosystem_id,
                "background_text_generation",
            )
            if not text_gen_config or not text_gen_config.get("provider") or not text_gen_config.get("model"):
                logger.warning(
                    "No background_text_generation model configured for query expansion in ecosystem %s",
                    self.ecosystem_id,
                )
                return []

            provider = text_gen_config["provider"]
            model = text_gen_config["model"]

            # Build prompt
            prompt = self.EXPANSION_PROMPT.format(
                query=query,
                max_variants=max_variants,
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

            # Generate response inside call_context so the global litellm
            # cost callback attributes the resulting UnifiedCostRecord to
            # this ecosystem. The explicit record_usage that lived here
            # before now double-counts with the callback and was removed.
            # The `operation` tag carries the background-path identity into
            # request_metadata.task_id for the attribution-quality check.
            from modules.providers.litellm_cost_callback import call_context
            with call_context(
                ecosystem_id=self.ecosystem_id,
                operation="rag.query_expansion",
            ):
                response = client.completion(
                    prompt,
                    temperature=0.7,
                    max_tokens=500,
                )

            response_text = response
            if hasattr(response, "choices"):
                try:
                    response_text = response.choices[0].message.content
                except (AttributeError, IndexError, KeyError):
                    response_text = str(response)
            elif isinstance(response, dict) and "content" in response:
                response_text = response.get("content", str(response))

            # Parse JSON response
            variants = self._parse_variants(response_text if 'response_text' in dir() else response, max_variants)

            return variants

        except Exception as e:
            logger.warning("Failed to generate query variants: %s", e)
            return []

    def _parse_variants(self, response: str, max_variants: int) -> List[str]:
        """
        Parse LLM response to extract query variants.

        Handles various response formats gracefully.
        """
        if not response:
            return []

        try:
            # Try to parse as JSON array
            response = response.strip()

            # Handle markdown code blocks
            if response.startswith("```"):
                lines = response.split("\n")
                # Remove first and last lines (```json and ```)
                json_lines = [l for l in lines if not l.startswith("```")]
                response = "\n".join(json_lines).strip()

            # Try JSON parsing
            try:
                variants = json.loads(response)
                if isinstance(variants, list):
                    # Filter to strings only and limit count
                    return [
                        str(v).strip()
                        for v in variants[:max_variants]
                        if v and str(v).strip()
                    ]
            except json.JSONDecodeError:
                pass

            # Fallback: try to extract from numbered list or bullet points
            variants = []
            for line in response.split("\n"):
                line = line.strip()
                # Remove common prefixes
                for prefix in ["- ", "* ", "• "]:
                    if line.startswith(prefix):
                        line = line[len(prefix):]
                        break
                # Remove numbered prefixes like "1. ", "2) "
                if len(line) > 2 and line[0].isdigit() and line[1] in ".)":
                    line = line[2:].strip()
                elif len(line) > 3 and line[0:2].isdigit() and line[2] in ".)":
                    line = line[3:].strip()

                # Remove quotes
                line = line.strip('"\'')

                if line and len(line) > 3:
                    variants.append(line)

                if len(variants) >= max_variants:
                    break

            return variants

        except Exception as e:
            logger.warning("Failed to parse variants from response: %s", e)
            return []

    def expand_sync(
        self,
        query: str,
        max_variants: Optional[int] = None,
    ) -> ExpandedQuery:
        """
        Synchronous wrapper for expand().

        For use in non-async contexts.
        """
        import asyncio

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # We're in an async context, can't use run_until_complete
                # Return original only
                return ExpandedQuery(
                    original_query=query.strip() if query else "",
                    variants=[],
                    include_original=self.include_original,
                )
            return loop.run_until_complete(self.expand(query, max_variants))
        except RuntimeError:
            # No event loop, create one
            return asyncio.run(self.expand(query, max_variants))
