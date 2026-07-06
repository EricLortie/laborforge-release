"""
Reranker Service

LLM-based cross-encoder reranking for improved RAG precision.
Supports multiple reranking providers with graceful fallback.
"""

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.services.unified_cost_service import UnifiedCostService, UsageRecord, MODALITY_LLM

logger = logging.getLogger(__name__)


@dataclass
class RerankedResult:
    """Result after reranking."""
    chunk_id: int
    document_id: int
    content: str
    original_score: float
    rerank_score: float
    final_score: float
    rank: int
    metadata: Dict[str, Any]


@dataclass
class DocumentForReranking:
    """Document to be reranked."""
    chunk_id: int
    document_id: int
    content: str
    original_score: float
    metadata: Dict[str, Any]


class BaseRerankerProvider(ABC):
    """Abstract base class for reranking providers."""

    @abstractmethod
    async def rerank(
        self,
        query: str,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """
        Rerank documents by relevance to query.

        Args:
            query: The search query
            documents: List of documents to rerank
            top_k: Number of top results to return

        Returns:
            List of RerankedResult sorted by relevance
        """
        pass

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the provider name."""
        pass


class LLMRerankerProvider(BaseRerankerProvider):
    """
    LLM-based reranker using cross-encoder style scoring.

    Uses the ecosystem's configured LLM to score document relevance.
    """

    # Prompt template for reranking
    RERANK_PROMPT = """Rate how relevant each document is to the query on a scale of 0.0 to 1.0.
Only consider semantic relevance to the query, not document quality.

Query: "{query}"

Documents to rate:
{documents}

Return a JSON array with scores in the same order as the documents.
Example: [0.95, 0.72, 0.45, 0.88]

Scores (one per document, in order):"""

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        min_score: float = 0.3,
    ):
        """
        Initialize the LLM reranker.

        Args:
            db: Database session
            ecosystem_id: Ecosystem for LLM access
            min_score: Minimum score to include in results
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.min_score = min_score

    @property
    def provider_name(self) -> str:
        return "llm"

    async def rerank(
        self,
        query: str,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """Rerank documents using LLM scoring."""
        if not documents:
            return []

        try:
            # Get relevance scores from LLM
            scores = await self._get_relevance_scores(query, documents)

            # Combine with original scores and create results
            results = []
            for i, (doc, rerank_score) in enumerate(zip(documents, scores)):
                # Combine scores (weighted average: 70% rerank, 30% original)
                final_score = (rerank_score * 0.7) + (doc.original_score * 0.3)

                if final_score >= self.min_score:
                    results.append(RerankedResult(
                        chunk_id=doc.chunk_id,
                        document_id=doc.document_id,
                        content=doc.content,
                        original_score=doc.original_score,
                        rerank_score=rerank_score,
                        final_score=final_score,
                        rank=0,  # Will be set after sorting
                        metadata=doc.metadata,
                    ))

            # Sort by final score and assign ranks
            results.sort(key=lambda x: x.final_score, reverse=True)
            for i, result in enumerate(results[:top_k]):
                result.rank = i + 1

            return results[:top_k]

        except Exception as e:
            logger.warning("LLM reranking failed: %s", e)
            # Fallback: return original order with passthrough scores
            return self._passthrough_results(documents, top_k)

    async def _get_relevance_scores(
        self,
        query: str,
        documents: List[DocumentForReranking],
    ) -> List[float]:
        """
        Get relevance scores from LLM.
        """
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
        # (fast/cheap), NOT the chat tier. Reranker is non-chat structured
        # output work; it deserves its own tier in seeded YAML. See
        # query_decomposition_service for the same pattern.
        from modules.cascading_config import CascadingConfigManager
        cc = CascadingConfigManager(self.db)
        resolved = cc.get_default_model_config(self.ecosystem_id, "background_text_generation")
        if not resolved or not resolved.get("provider") or not resolved.get("model"):
            raise RuntimeError(
                "reranker_service: no background_text_generation model "
                f"configured for ecosystem {self.ecosystem_id} and no admin "
                "default — set settings.model_config.background_text_generation "
                "in the seed YAML."
            )
        provider = resolved["provider"]
        model = resolved["model"]

        # Format documents for prompt (truncate long content)
        doc_texts = []
        for i, doc in enumerate(documents):
            content = doc.content[:500] if len(doc.content) > 500 else doc.content
            doc_texts.append(f"[{i+1}] {content}")

        prompt = self.RERANK_PROMPT.format(
            query=query,
            documents="\n\n".join(doc_texts),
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

        # Generate inside call_context so the litellm cost callback writes
        # the cost row tagged with this ecosystem. The explicit record_usage
        # block that lived here was removed (the callback now produces an
        # equivalent row from `litellm_call_id`; recording again would
        # duplicate it). The `operation` tag lands in the row's
        # request_metadata.task_id so the attribution-quality integrity
        # check recognizes this background path as attributed.
        from modules.providers.litellm_cost_callback import call_context
        with call_context(
            ecosystem_id=self.ecosystem_id,
            operation="rag.reranker",
        ):
            response = client.completion(
                prompt,
                temperature=0.1,  # Low temperature for consistent scoring
                max_tokens=200,
            )

        response_text = response
        if hasattr(response, "choices"):
            try:
                response_text = response.choices[0].message.content
            except (AttributeError, IndexError, KeyError):
                response_text = str(response)
        elif isinstance(response, dict) and "content" in response:
            response_text = response.get("content", str(response))

        # Parse scores
        return self._parse_scores(response_text if isinstance(response_text, str) else str(response_text), len(documents))

    def _parse_scores(self, response: str, expected_count: int) -> List[float]:
        """Parse LLM response to extract scores."""
        try:
            response = response.strip()

            # Handle markdown code blocks
            if response.startswith("```"):
                lines = response.split("\n")
                json_lines = [l for l in lines if not l.startswith("```")]
                response = "\n".join(json_lines).strip()

            # Try JSON array parsing
            scores = json.loads(response)

            if isinstance(scores, list):
                # Validate and normalize scores
                parsed = []
                for s in scores[:expected_count]:
                    try:
                        score = float(s)
                        # Clamp to 0-1 range
                        score = max(0.0, min(1.0, score))
                        parsed.append(score)
                    except (ValueError, TypeError):
                        parsed.append(0.5)  # Default score

                # Pad if needed
                while len(parsed) < expected_count:
                    parsed.append(0.5)

                return parsed

        except json.JSONDecodeError:
            pass

        # Fallback: try to extract numbers from response
        import re
        numbers = re.findall(r"0?\.\d+|\d+\.?\d*", response)
        scores = []
        for n in numbers[:expected_count]:
            try:
                score = float(n)
                if score > 1.0:
                    score = score / 100.0  # Handle percentage format
                scores.append(max(0.0, min(1.0, score)))
            except ValueError:
                scores.append(0.5)

        # Pad if needed
        while len(scores) < expected_count:
            scores.append(0.5)

        return scores[:expected_count]

    def _passthrough_results(
        self,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """Return documents in original order (fallback)."""
        results = []
        for i, doc in enumerate(documents[:top_k]):
            results.append(RerankedResult(
                chunk_id=doc.chunk_id,
                document_id=doc.document_id,
                content=doc.content,
                original_score=doc.original_score,
                rerank_score=doc.original_score,  # Use original as rerank
                final_score=doc.original_score,
                rank=i + 1,
                metadata=doc.metadata,
            ))
        return results


class CohereRerankerProvider(BaseRerankerProvider):
    """
    Cohere Rerank API provider.

    Cost-effective cloud reranking (~$1 per 1000 reranks).
    Uses Cohere's dedicated rerank endpoint - no LLM token costs.
    Cost is attributed to the ecosystem via UnifiedCostService.
    """

    # Cohere rerank models
    DEFAULT_MODEL = "rerank-v3.5"  # Latest, best quality
    MULTILINGUAL_MODEL = "rerank-multilingual-v3.0"

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        model: str = "rerank-v3.5",
        min_score: float = 0.3,
    ):
        """
        Initialize the Cohere reranker.

        Args:
            db: Database session
            ecosystem_id: Ecosystem for API key lookup and cost attribution
            model: Cohere rerank model name
            min_score: Minimum score to include in results
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.model = model
        self.min_score = min_score
        self._client = None

    @property
    def provider_name(self) -> str:
        return "cohere"

    def _get_client(self):
        """Get or create Cohere client."""
        if self._client is not None:
            return self._client

        try:
            import cohere
            from modules.services.unified_credential_service import UnifiedCredentialService

            # Get API key from ecosystem credentials
            cred_service = UnifiedCredentialService(self.db)
            api_key = cred_service.get_credential(
                ecosystem_id=self.ecosystem_id,
                provider="cohere",
                credential_type="api_key",
            )

            if not api_key:
                raise ValueError("Cohere API key not configured for ecosystem")

            self._client = cohere.Client(api_key)
            return self._client

        except ImportError:
            logger.warning("cohere package not installed")
            raise
        except Exception as e:
            logger.error("Failed to initialize Cohere client: %s", e)
            raise

    async def rerank(
        self,
        query: str,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """Rerank documents using Cohere Rerank API."""
        if not documents:
            return []

        try:
            import asyncio

            # Run sync API call in executor
            loop = asyncio.get_event_loop()
            results = await loop.run_in_executor(
                None,
                self._rerank_sync,
                query,
                documents,
                top_k,
            )
            return results

        except Exception as e:
            logger.warning("Cohere reranking failed: %s", e)
            return self._passthrough_results(documents, top_k)

    def _rerank_sync(
        self,
        query: str,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """Synchronous reranking implementation."""
        client = self._get_client()

        # Prepare documents for Cohere API
        doc_texts = []
        for doc in documents:
            # Truncate to avoid API limits (Cohere supports up to 4096 tokens per doc)
            content = doc.content[:4000] if len(doc.content) > 4000 else doc.content
            doc_texts.append(content)

        # Call Cohere rerank API
        response = client.rerank(
            query=query,
            documents=doc_texts,
            model=self.model,
            top_n=min(top_k * 2, len(documents)),  # Get extra for filtering
        )

        # Track cost (Cohere rerank is ~$1 per 1000 searches)
        try:
            # Cohere charges per search, not per document
            # Approximate cost: $0.001 per rerank call
            from modules.services.unified_cost_service import (
                UnifiedCostService,
                UsageRecord,
            )

            # Use a custom modality for reranking
            MODALITY_RERANK = "rerank"

            cost_service = UnifiedCostService(self.db)
            cost_service.record_usage(UsageRecord(
                provider="cohere",
                model_name=self.model,
                modality=MODALITY_RERANK,
                ecosystem_id=self.ecosystem_id,
                input_tokens=len(documents),  # Use doc count as proxy
                output_tokens=0,
                request_metadata={
                    "source": "reranking",
                    "document_count": len(documents),
                    "top_k": top_k,
                },
            ))
        except Exception as cost_err:
            logger.debug("Failed to record Cohere rerank cost: %s", cost_err)

        # Build results from Cohere response
        results = []
        for i, result in enumerate(response.results):
            doc_idx = result.index
            rerank_score = result.relevance_score
            doc = documents[doc_idx]

            # Combine scores (weighted: 70% rerank, 30% original)
            final_score = (rerank_score * 0.7) + (doc.original_score * 0.3)

            if final_score >= self.min_score:
                results.append(RerankedResult(
                    chunk_id=doc.chunk_id,
                    document_id=doc.document_id,
                    content=doc.content,
                    original_score=doc.original_score,
                    rerank_score=rerank_score,
                    final_score=final_score,
                    rank=i + 1,
                    metadata=doc.metadata,
                ))

        logger.debug(
            "Cohere reranking complete: model=%s docs=%d results=%d",
            self.model,
            len(documents),
            len(results[:top_k])
        )

        return results[:top_k]

    def _passthrough_results(
        self,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """Return documents in original order (fallback)."""
        results = []
        for i, doc in enumerate(documents[:top_k]):
            results.append(RerankedResult(
                chunk_id=doc.chunk_id,
                document_id=doc.document_id,
                content=doc.content,
                original_score=doc.original_score,
                rerank_score=doc.original_score,
                final_score=doc.original_score,
                rank=i + 1,
                metadata=doc.metadata,
            ))
        return results


class RerankerService:
    """
    Service for reranking search results.

    Supports multiple providers with graceful fallback.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        provider: str = "llm",
        candidate_multiplier: int = 3,
        min_rerank_score: float = 0.3,
    ):
        """
        Initialize the reranker service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID for configuration
            provider: Reranker provider ("llm" or future options)
            candidate_multiplier: Multiply top_k by this for candidate pool
            min_rerank_score: Minimum score to include in results
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.provider_name = provider
        self.candidate_multiplier = candidate_multiplier
        self.min_rerank_score = min_rerank_score
        self._provider: Optional[BaseRerankerProvider] = None

    def _get_provider(self) -> Optional[BaseRerankerProvider]:
        """
        Get the configured reranking provider.

        Providers:
        - "cohere": Cohere Rerank API (~$1/1000 reranks, fast, accurate)
        - "llm": LLM-based reranking (uses ecosystem's LLM budget)

        Returns None if provider is unavailable (graceful degradation).
        """
        if self._provider is not None:
            return self._provider

        try:
            if self.provider_name == "cohere":
                self._provider = CohereRerankerProvider(
                    db=self.db,
                    ecosystem_id=self.ecosystem_id,
                    min_score=self.min_rerank_score,
                )
            elif self.provider_name == "llm":
                self._provider = LLMRerankerProvider(
                    db=self.db,
                    ecosystem_id=self.ecosystem_id,
                    min_score=self.min_rerank_score,
                )
            else:
                logger.warning("Unknown reranker provider: %s", self.provider_name)
                return None

            return self._provider

        except Exception as e:
            logger.warning("Failed to initialize reranker provider: %s", e)
            return None

    async def rerank(
        self,
        query: str,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """
        Rerank documents by relevance to query.

        Gracefully falls back to original order if reranking fails.

        Args:
            query: The search query
            documents: Documents to rerank
            top_k: Number of results to return

        Returns:
            List of RerankedResult
        """
        if not documents:
            return []

        provider = self._get_provider()

        if provider is None:
            logger.debug("No reranker available, using original order")
            return self._passthrough(documents, top_k)

        try:
            results = await provider.rerank(query, documents, top_k)

            logger.debug(
                "Reranking complete: provider=%s docs=%s results=%s",
                provider.provider_name,
                len(documents),
                len(results)
            )

            return results

        except Exception as e:
            logger.warning("Reranking failed, using original order: %s", e)
            return self._passthrough(documents, top_k)

    def _passthrough(
        self,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """Return documents in original order (fallback)."""
        results = []
        for i, doc in enumerate(documents[:top_k]):
            results.append(RerankedResult(
                chunk_id=doc.chunk_id,
                document_id=doc.document_id,
                content=doc.content,
                original_score=doc.original_score,
                rerank_score=doc.original_score,
                final_score=doc.original_score,
                rank=i + 1,
                metadata=doc.metadata,
            ))
        return results

    def rerank_sync(
        self,
        query: str,
        documents: List[DocumentForReranking],
        top_k: int,
    ) -> List[RerankedResult]:
        """Synchronous wrapper for rerank()."""
        import asyncio

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # In async context, return passthrough
                return self._passthrough(documents, top_k)
            return loop.run_until_complete(self.rerank(query, documents, top_k))
        except RuntimeError:
            return asyncio.run(self.rerank(query, documents, top_k))

    def is_available(self) -> bool:
        """Check if reranking is available."""
        return self._get_provider() is not None
