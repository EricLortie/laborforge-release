"""Regression: a dependency outage must surface as ``degraded``, not silent-empty.

Phase 4 of the observability hardening. The bug class (see PR #741/#757 for the
memory/RAG variants): a semantic read returns zero results when its embedding
provider is down, which the caller cannot distinguish from "nothing matched".
These tests pin the contract at the tiered-search-aggregator and BM25 layers:

  * a genuine embedding *outage* -> ``AggregatedSearchResults.degraded is True``
  * embeddings being *unconfigured* (a steady state) -> NOT degraded
  * a BM25 backend failure -> ``_last_search_error`` is recorded (so a caller
    can tell the empty list apart from an empty corpus)

The aggregator path is driven with the real ``search()`` method and only its
pre-embedding collaborators stubbed, so it exercises the actual degraded
plumbing rather than a reimplementation.
"""
import asyncio
from unittest.mock import MagicMock

from modules.services.tiered_search_aggregator import (
    TieredSearchAggregator,
    AggregatedSearchResults,
    SearchContext,
    TieredSearchConfig,
)
from modules.services.bm25_search_service import BM25SearchService


def _aggregator() -> TieredSearchAggregator:
    agg = TieredSearchAggregator(db=MagicMock(), ecosystem_id=1)
    # Stub the collaborators that run before the embedding step so search()
    # reaches the embedding call deterministically. Authorized tiers must
    # intersect the config's include_tiers or search() returns early.
    cm = MagicMock()
    cm.get_authorized_tiers.return_value = list(TieredSearchConfig().include_tiers)
    cm.get_collections_for_search.return_value = {}
    agg._collection_manager = cm
    return agg


def _config() -> TieredSearchConfig:
    cfg = TieredSearchConfig()
    cfg.use_query_routing = False  # skip the query-router collaborator
    cfg.skip_cache = True          # skip the result-cache collaborator
    return cfg


def test_embedding_outage_marks_result_degraded():
    agg = _aggregator()

    async def _embed_fails(_query):
        agg._last_embedding_error = "embedding provider down (simulated)"
        return None

    agg._get_query_embedding = _embed_fails
    res = asyncio.run(agg.search("anything", SearchContext(agent_id=1, ecosystem_id=1), _config()))

    assert isinstance(res, AggregatedSearchResults)
    assert res.results == []
    assert res.degraded is True
    assert "down" in (res.degradation_reason or "")


def test_unconfigured_embeddings_are_not_degraded():
    """Embeddings intentionally off is a steady state, not an outage."""
    agg = _aggregator()

    async def _embed_unconfigured(_query):
        agg._last_embedding_error = None  # no error recorded == not configured
        return None

    agg._get_query_embedding = _embed_unconfigured
    res = asyncio.run(agg.search("anything", SearchContext(agent_id=1, ecosystem_id=1), _config()))

    assert res.results == []
    assert res.degraded is False
    assert res.degradation_reason is None


def test_bm25_records_last_search_error_on_backend_failure():
    svc = BM25SearchService(db=MagicMock(), ecosystem_id=1)
    assert svc._last_search_error is None  # clean on init

    # Force the query builder to raise so the except path runs.
    svc._build_search_query = MagicMock(side_effect=RuntimeError("pg full-text down"))
    out = svc.search("test query")

    assert out == []
    assert svc._last_search_error is not None
    assert "pg full-text down" in svc._last_search_error
