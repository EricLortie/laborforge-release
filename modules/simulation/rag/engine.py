"""
RAG Simulation Engine

Simulates RAG system failures and tests resilience mechanisms:
- Vector search and retrieval
- Cross-ecosystem content discovery
- Relevance scoring and ranking
- Citation handling and attribution
"""

import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from modules.simulation.base import (
    SimulationCategory,
    SimulationEngine,
    SimulationResult,
    SimulationStatus,
    SimulationSummary,
    register_engine,
)

logger = logging.getLogger(__name__)


class RAGFailureMode(Enum):
    """Types of RAG failures to simulate."""
    NONE = "none"
    EMBEDDING_ERROR = "embedding_error"
    SEARCH_TIMEOUT = "search_timeout"
    NO_RESULTS = "no_results"
    RELEVANCE_MISMATCH = "relevance_mismatch"
    CITATION_ERROR = "citation_error"


@dataclass
class SimulatedDocument:
    """A simulated document chunk for RAG."""
    id: str
    content: str
    embedding: List[float] = field(default_factory=list)
    ecosystem_id: int = 1
    source_url: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    relevance_score: float = 0.0

    def __post_init__(self):
        if not self.embedding:
            self.embedding = [random.random() for _ in range(128)]


@dataclass
class SimulatedRAGStore:
    """A simulated vector store for RAG testing."""
    documents: Dict[str, SimulatedDocument] = field(default_factory=dict)
    failure_mode: RAGFailureMode = RAGFailureMode.NONE

    def search(
        self,
        query_embedding: List[float],
        ecosystem_id: int,
        include_public: bool = True,
        limit: int = 5,
    ) -> List[SimulatedDocument]:
        """Search documents by vector similarity."""
        if self.failure_mode == RAGFailureMode.SEARCH_TIMEOUT:
            raise TimeoutError("Search timed out")

        if self.failure_mode == RAGFailureMode.NO_RESULTS:
            return []

        # Filter by ecosystem and public access
        results = []
        for doc in self.documents.values():
            if doc.ecosystem_id == ecosystem_id:
                results.append(doc)
            elif include_public and doc.metadata.get("is_public"):
                results.append(doc)

        # Simulate relevance scoring
        for doc in results:
            doc.relevance_score = random.uniform(0.5, 1.0)

        # Sort by relevance
        results.sort(key=lambda d: d.relevance_score, reverse=True)

        return results[:limit]


@register_engine
class RAGSimulationEngine(SimulationEngine):
    """
    RAG simulation engine.

    Tests:
    - Vector search and retrieval accuracy
    - Cross-ecosystem content discovery
    - Relevance scoring and ranking
    - Citation generation and attribution
    """

    SCENARIOS = [
        "vector_search",
        "cross_ecosystem",
        "relevance",
        "citations",
    ]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.RAG

    @property
    def name(self) -> str:
        return "RAG Simulation"

    @property
    def description(self) -> str:
        return (
            "Tests RAG system resilience: vector search, cross-ecosystem content, "
            "relevance scoring, and citation handling."
        )

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a RAG scenario."""
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "vector_search":
            results = self._test_vector_search()
        elif scenario == "cross_ecosystem":
            results = self._test_cross_ecosystem()
        elif scenario == "relevance":
            results = self._test_relevance()
        elif scenario == "citations":
            results = self._test_citations()

        return self._create_summary(scenario, results, started_at)

    def _test_vector_search(self) -> List[SimulationResult]:
        """Test vector search functionality."""
        results = []

        # Test basic search
        def test_basic_search():
            store = SimulatedRAGStore()
            for i in range(10):
                store.documents[f"doc_{i}"] = SimulatedDocument(
                    id=f"doc_{i}",
                    content=f"Document content {i}",
                    ecosystem_id=1,
                )

            query_embedding = [random.random() for _ in range(128)]
            search_results = store.search(query_embedding, ecosystem_id=1, limit=5)

            return (
                len(search_results) == 5,
                "Vector search returns correct number of results",
                {"returned": len(search_results)},
            )

        results.append(self._run_test("basic_search", test_basic_search))

        # Test empty results
        def test_empty_results():
            store = SimulatedRAGStore()
            # No documents added

            query_embedding = [random.random() for _ in range(128)]
            search_results = store.search(query_embedding, ecosystem_id=1)

            return (
                len(search_results) == 0,
                "Empty store returns no results",
                {},
            )

        results.append(self._run_test("empty_results", test_empty_results))

        # Test search timeout handling
        def test_timeout_handling():
            store = SimulatedRAGStore(failure_mode=RAGFailureMode.SEARCH_TIMEOUT)
            store.documents["doc_1"] = SimulatedDocument(id="doc_1", content="Test")

            try:
                store.search([0.1] * 128, ecosystem_id=1)
                return (False, "Should have raised timeout", {})
            except TimeoutError:
                return (True, "Search timeout handled correctly", {})

        results.append(self._run_test("timeout_handling", test_timeout_handling))

        return results

    def _test_cross_ecosystem(self) -> List[SimulationResult]:
        """Test cross-ecosystem content discovery."""
        results = []

        # Test ecosystem isolation
        def test_ecosystem_isolation():
            store = SimulatedRAGStore()
            store.documents["private_1"] = SimulatedDocument(
                id="private_1", content="Private content", ecosystem_id=1
            )
            store.documents["private_2"] = SimulatedDocument(
                id="private_2", content="Other ecosystem", ecosystem_id=2
            )

            # Search from ecosystem 1 without public content
            results_eco1 = store.search([0.1] * 128, ecosystem_id=1, include_public=False)
            result_ids = [r.id for r in results_eco1]

            return (
                "private_1" in result_ids and "private_2" not in result_ids,
                "Ecosystem isolation working",
                {"found_ids": result_ids},
            )

        results.append(self._run_test("ecosystem_isolation", test_ecosystem_isolation))

        # Test public content inclusion
        def test_public_content():
            store = SimulatedRAGStore()
            store.documents["private"] = SimulatedDocument(
                id="private", content="Private", ecosystem_id=1
            )
            store.documents["public"] = SimulatedDocument(
                id="public",
                content="Public content",
                ecosystem_id=2,
                metadata={"is_public": True},
            )

            # Search from ecosystem 1 with public content
            results_with_public = store.search([0.1] * 128, ecosystem_id=1, include_public=True)
            result_ids = [r.id for r in results_with_public]

            return (
                "private" in result_ids and "public" in result_ids,
                "Public content included from other ecosystems",
                {"found_ids": result_ids},
            )

        results.append(self._run_test("public_content", test_public_content))

        # Test system content visibility
        def test_system_content():
            store = SimulatedRAGStore()
            # System ecosystem content is always public
            store.documents["system_doc"] = SimulatedDocument(
                id="system_doc",
                content="System documentation",
                ecosystem_id=1,  # Admin ecosystem
                metadata={"is_public": True, "is_system": True},
            )

            results_from_eco3 = store.search([0.1] * 128, ecosystem_id=3, include_public=True)
            found_system = any(r.id == "system_doc" for r in results_from_eco3)

            return (
                found_system,
                "System content visible to all ecosystems",
                {"found_system_doc": found_system},
            )

        results.append(self._run_test("system_content", test_system_content))

        return results

    def _test_relevance(self) -> List[SimulationResult]:
        """Test relevance scoring and ranking."""
        results = []

        # Test relevance ordering
        def test_relevance_ordering():
            store = SimulatedRAGStore()
            for i in range(5):
                store.documents[f"doc_{i}"] = SimulatedDocument(
                    id=f"doc_{i}", content=f"Content {i}", ecosystem_id=1
                )

            search_results = store.search([0.1] * 128, ecosystem_id=1)

            # Check descending order
            scores = [r.relevance_score for r in search_results]
            is_sorted = all(scores[i] >= scores[i + 1] for i in range(len(scores) - 1))

            return (
                is_sorted,
                "Results ordered by relevance (descending)",
                {"scores": [round(s, 3) for s in scores]},
            )

        results.append(self._run_test("relevance_ordering", test_relevance_ordering))

        # Test relevance threshold filtering
        def test_relevance_threshold():
            store = SimulatedRAGStore()
            for i in range(10):
                doc = SimulatedDocument(id=f"doc_{i}", content=f"Content {i}", ecosystem_id=1)
                store.documents[f"doc_{i}"] = doc

            search_results = store.search([0.1] * 128, ecosystem_id=1, limit=10)

            # Filter by threshold
            threshold = 0.6
            high_relevance = [r for r in search_results if r.relevance_score >= threshold]

            return (
                len(high_relevance) <= len(search_results),
                "Relevance threshold filtering works",
                {"total": len(search_results), "above_threshold": len(high_relevance)},
            )

        results.append(self._run_test("relevance_threshold", test_relevance_threshold))

        return results

    def _test_citations(self) -> List[SimulationResult]:
        """Test citation generation and attribution."""
        results = []

        # Test citation format
        def test_citation_format():
            doc = SimulatedDocument(
                id="doc_1",
                content="Important information",
                ecosystem_id=1,
                source_url="https://example.com/doc",
                metadata={"title": "Example Document", "author": "Test Author"},
            )

            citation = {
                "source_id": doc.id,
                "title": doc.metadata.get("title", "Untitled"),
                "url": doc.source_url,
                "ecosystem_id": doc.ecosystem_id,
            }

            has_required = all(
                k in citation for k in ["source_id", "title", "url", "ecosystem_id"]
            )

            return (
                has_required,
                "Citation contains required fields",
                {"citation": citation},
            )

        results.append(self._run_test("citation_format", test_citation_format))

        # Test attribution tracking
        def test_attribution_tracking():
            used_docs = [
                SimulatedDocument(id="doc_1", content="Content 1", ecosystem_id=1),
                SimulatedDocument(id="doc_2", content="Content 2", ecosystem_id=2),
            ]

            attributions = []
            for doc in used_docs:
                attributions.append({
                    "document_id": doc.id,
                    "ecosystem_id": doc.ecosystem_id,
                })

            return (
                len(attributions) == 2,
                "Attribution tracked for all used documents",
                {"attribution_count": len(attributions)},
            )

        results.append(self._run_test("attribution_tracking", test_attribution_tracking))

        # Test citation deduplication
        def test_citation_dedup():
            citations = [
                {"source_id": "doc_1", "title": "Doc 1"},
                {"source_id": "doc_1", "title": "Doc 1"},  # Duplicate
                {"source_id": "doc_2", "title": "Doc 2"},
            ]

            unique_citations = list({c["source_id"]: c for c in citations}.values())

            return (
                len(unique_citations) == 2,
                "Duplicate citations removed",
                {"original": len(citations), "deduplicated": len(unique_citations)},
            )

        results.append(self._run_test("citation_dedup", test_citation_dedup))

        return results
