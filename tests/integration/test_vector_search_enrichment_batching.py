"""Integration tests for VectorSearchService._enrich_search_results batching.

`_enrich_search_results` is the hot path behind the ``rag_search_content`` MCP
tool. It used to issue a fistful of DB lookups *per result* (chunk, document,
collection, previous/next neighbour chunk, and a per-document COUNT) — a classic
N+1 that contributed to mcp-content being slow under the ~724-doc convergence
load (2026-06-13/14 prod forensics). PR #838 landed the safe, behaviour-
preserving subset (dropped per-result INFO log spam + cached the per-document
COUNT). This suite guards the *larger* change: rewriting the per-result lookups
into batched ``IN (...)`` queries.

The change must be **behaviour-identical**: same ``SearchResult`` objects, same
ordering, same neighbour-context expansion, same skip behaviour for unparseable
ids and missing chunks.

Strategy
--------
* ``_reference_enrich_search_results`` is a **frozen copy** of the pre-batch
  (post-#838) implementation, with logging stripped. It is the behavioural
  oracle. The production method must produce byte-identical output to it over a
  real fixture corpus.
* A fixture corpus of several documents (multiple chunks each, across two
  collections, with neighbour context) exercises every branch: middle / first /
  last chunks, both vector-id formats, defaults, an unparseable id, and a
  parseable-but-missing chunk.
* Golden tests pin the human-meaningful invariants (ordering, skips, neighbour
  non-bleed across documents, per-result collection mapping) so the suite still
  documents intent even if the oracle is ever removed.
* A query-count test proves the N+1 is actually gone (bounded query count,
  independent of the number of results) — this one is red before the refactor
  and green after.

Run:
    docker exec laborforge-dev-api-1 \
        python -m pytest tests/integration/test_vector_search_enrichment_batching.py -v
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import event

from modules.models.vector_db import (
    EcosystemDocument,
    EcosystemDocumentChunk,
    EcosystemVectorCollection,
    EcosystemVectorProvider,
)
from modules.vector_search import SearchResult, VectorSearchService


# ---------------------------------------------------------------------------
# Frozen behavioural oracle: the pre-batch (post-#838) N+1 implementation.
# Logging stripped (output-only). The batched production method MUST produce
# byte-identical SearchResult output to this over the same fixture corpus.
# DO NOT "improve" this copy — its whole job is to encode the legacy behaviour.
# ---------------------------------------------------------------------------
def _reference_enrich_search_results(db, vector_results):
    enriched_results = []
    total_chunks_by_doc = {}

    for i, result in enumerate(vector_results):
        try:
            vector_id = result.get("id", "")

            document_id = None
            chunk_index = None

            if "_chunk_" in vector_id:
                parts = vector_id.split("_chunk_")
                if len(parts) == 2:
                    document_id = int(parts[0].replace("doc_", ""))
                    chunk_index = int(parts[1])
            elif vector_id.startswith("chunk_") and vector_id.count("_") >= 2:
                parts = vector_id.split("_")
                if len(parts) >= 3:
                    document_id = int(parts[1])
                    chunk_index = int(parts[2])

            if document_id is None or chunk_index is None:
                continue

            chunk = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == document_id,
                EcosystemDocumentChunk.chunk_index == chunk_index,
            ).first()

            if chunk:
                document = db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == document_id
                ).first()

                collection = db.query(EcosystemVectorCollection).filter(
                    EcosystemVectorCollection.id == chunk.collection_id
                ).first()

                previous_chunk = db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.document_id == document_id,
                    EcosystemDocumentChunk.chunk_index == chunk_index - 1,
                ).first()

                next_chunk = db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.document_id == document_id,
                    EcosystemDocumentChunk.chunk_index == chunk_index + 1,
                ).first()

                total_chunks = total_chunks_by_doc.get(document_id)
                if total_chunks is None:
                    total_chunks = db.query(EcosystemDocumentChunk).filter(
                        EcosystemDocumentChunk.document_id == document_id
                    ).count()
                    total_chunks_by_doc[document_id] = total_chunks

                similarity_score = result.get("similarity_score", 0.5)
                distance_metric = result.get("distance_metric", "unknown")
                raw_distance = result.get("distance", 0.0)

                enhanced_metadata = {
                    "chunk_id": chunk.id,
                    "chunk_index": chunk.chunk_index,
                    "total_chunks_in_document": total_chunks,
                    "chunk_position": f"{chunk_index + 1} of {total_chunks}",
                    "start_token": chunk.start_token,
                    "end_token": chunk.end_token,
                    "tokens_used": chunk.tokens_used,
                    "chunk_type": chunk.chunk_type,
                    "document_id": document_id,
                    "document_title": document.title or document.filename,
                    "document_author": document.author,
                    "document_source": document.source_url,
                    "document_mime_type": document.mime_type,
                    "document_file_size_bytes": document.file_size_bytes,
                    "document_uploaded_at": document.uploaded_at.isoformat() if document.uploaded_at else None,
                    "document_processed_at": document.processed_at.isoformat() if document.processed_at else None,
                    "collection_id": collection.id if collection else None,
                    "collection_name": collection.collection_name if collection else None,
                    "collection_embedding_dimension": collection.embedding_dimension if collection else None,
                    "collection_distance_metric": collection.distance_metric if collection else None,
                    "collection_is_agent_specific": collection.is_agent_specific if collection else None,
                    "collection_agent_id": collection.agent_id if collection else None,
                    "ecosystem_id": document.ecosystem_id if document else None,
                    "previous_chunk_index": previous_chunk.chunk_index if previous_chunk else None,
                    "previous_chunk_id": previous_chunk.id if previous_chunk else None,
                    "next_chunk_index": next_chunk.chunk_index if next_chunk else None,
                    "next_chunk_id": next_chunk.id if next_chunk else None,
                    "search_similarity_score": similarity_score,
                    "search_distance_metric": distance_metric,
                    "search_raw_distance": raw_distance,
                    "chunk_quality_score": chunk.chunk_quality_score,
                    "chunk_semantic_hash": chunk.semantic_hash,
                    "document_language": getattr(document, 'language', None),
                    "document_reading_level": getattr(document, 'reading_level', None),
                    "document_content_type": getattr(document, 'content_type', None),
                    "document_tags": getattr(document, 'tags', []),
                    "can_navigate_previous": previous_chunk is not None,
                    "can_navigate_next": next_chunk is not None,
                    "chunk_percentage": (chunk_index + 1) / total_chunks if total_chunks > 0 else 0,
                    "llm_tool_suggestions": [
                        "get_document_content",
                        "get_adjacent_chunks",
                        "get_document_metadata",
                        "search_similar_chunks",
                        "get_collection_info",
                    ],
                }

                search_result = SearchResult(
                    document_id=document_id,
                    chunk_id=chunk.id,
                    content=result.get("content", ""),
                    similarity_score=similarity_score,
                    metadata=enhanced_metadata,
                    source_document={
                        "id": document.id if document else None,
                        "filename": document.filename if document else None,
                        "title": document.title if document else None,
                        "author": document.author if document.author else None,
                        "uploaded_at": document.uploaded_at.isoformat() if document and document.uploaded_at else None,
                        "source_url": document.source_url if document else None,
                        "mime_type": document.mime_type if document else None,
                        "file_size_bytes": document.file_size_bytes if document else None,
                        "total_chunks": total_chunks,
                        "total_tokens": document.total_tokens if document else None,
                        "embedding_model": document.embedding_model_used if document else None,
                        "language": getattr(document, 'language', None),
                        "reading_level": getattr(document, 'reading_level', None),
                        "content_type": getattr(document, 'content_type', None),
                        "tags": getattr(document, 'tags', []),
                    } if document else None,
                )

                enriched_results.append(search_result)
        except Exception:
            continue

    return enriched_results


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _serialize(results):
    """Flatten SearchResult objects to plain comparable structures."""
    return [
        {
            "document_id": r.document_id,
            "chunk_id": r.chunk_id,
            "content": r.content,
            "similarity_score": r.similarity_score,
            "metadata": r.metadata,
            "source_document": r.source_document,
        }
        for r in results
    ]


@contextmanager
def _count_select_queries(engine):
    """Count SELECT statements emitted on ``engine`` within the block."""
    counter = {"selects": 0, "statements": []}

    def _after(conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            counter["selects"] += 1
            counter["statements"].append(statement)

    event.listen(engine, "after_cursor_execute", _after)
    try:
        yield counter
    finally:
        event.remove(engine, "after_cursor_execute", _after)


_NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


def _mk_chunk(db, document, collection, idx, **overrides):
    fields = dict(
        document_id=document.id,
        collection_id=collection.id,
        chunk_index=idx,
        content=f"chunk-content-d{document.id}-i{idx}",
        content_hash=f"hash-d{document.id}-i{idx}",
        vector_id=f"chunk_{document.id}_{idx}",
        embedding_dimension=collection.embedding_dimension,
        start_token=idx * 100,
        end_token=(idx + 1) * 100,
        chunk_type="text",
        tokens_used=100 + idx,
        chunk_quality_score=0.5 + idx / 100,
        semantic_hash=f"sem-d{document.id}-i{idx}",
    )
    fields.update(overrides)
    chunk = EcosystemDocumentChunk(**fields)
    db.add(chunk)
    return chunk


@pytest.fixture
def corpus(database_session, test_ecosystem):
    """A small but branch-complete fixture corpus.

    * 2 collections with distinguishable fields (dim 1536/cosine vs 768/dot).
    * Doc1 -> coll A, 4 chunks (rich metadata, processed_at set).
    * Doc2 -> coll A, 2 chunks (title/author None -> filename fallback branch).
    * Doc3 -> coll B, 3 chunks (second collection, to test per-result mapping).

    All documents number their chunks from index 0, so neighbour lookups MUST be
    keyed on (document_id, chunk_index) — a batch keyed on chunk_index alone
    would bleed neighbours across documents. That is the headline hazard.
    """
    db = database_session
    eco_id = test_ecosystem.id

    provider = EcosystemVectorProvider(
        ecosystem_id=eco_id,
        provider_name="enrich-test-provider",
        connection_config={},
        embedding_model="test-embed",
    )
    db.add(provider)
    db.flush()

    coll_a = EcosystemVectorCollection(
        ecosystem_id=eco_id,
        provider_id=provider.id,
        collection_name="enrich-coll-a",
        embedding_dimension=1536,
        distance_metric="cosine",
        is_agent_specific=False,
        agent_id=None,
    )
    coll_b = EcosystemVectorCollection(
        ecosystem_id=eco_id,
        provider_id=provider.id,
        collection_name="enrich-coll-b",
        embedding_dimension=768,
        distance_metric="dot",
        is_agent_specific=False,
        agent_id=None,
    )
    db.add_all([coll_a, coll_b])
    db.flush()

    doc1 = EcosystemDocument(
        ecosystem_id=eco_id,
        collection_id=coll_a.id,
        filename="alpha.md",
        file_path="seed/alpha.md",
        file_size_bytes=1000,
        mime_type="text/markdown",
        title="Alpha Title",
        author="Author A",
        source_url="https://example.org/alpha",
        total_tokens=400,
        embedding_model_used="emb-A",
        language="en",
        reading_level="college",
        content_type="article",
        tags=["x", "y"],
        uploaded_at=_NOW,
        processed_at=_NOW + timedelta(hours=1),
    )
    doc2 = EcosystemDocument(
        ecosystem_id=eco_id,
        collection_id=coll_a.id,
        filename="beta.md",
        file_path="seed/beta.md",
        file_size_bytes=200,
        mime_type=None,
        title=None,          # exercises `document.title or document.filename`
        author=None,         # exercises `... if document.author else None`
        source_url=None,
        total_tokens=50,
        embedding_model_used=None,
        language=None,
        reading_level=None,
        content_type=None,
        tags=[],
        uploaded_at=_NOW,
        processed_at=None,   # exercises the None branch
    )
    doc3 = EcosystemDocument(
        ecosystem_id=eco_id,
        collection_id=coll_b.id,
        filename="gamma.md",
        file_path="seed/gamma.md",
        file_size_bytes=3000,
        mime_type="text/plain",
        title="Gamma",
        author="Author G",
        source_url="https://example.org/gamma",
        total_tokens=900,
        embedding_model_used="emb-B",
        language="fr",
        reading_level="grade-8",
        content_type="notes",
        tags=["g"],
        uploaded_at=_NOW,
        processed_at=_NOW,
    )
    db.add_all([doc1, doc2, doc3])
    db.flush()

    doc1_chunks = [_mk_chunk(db, doc1, coll_a, i) for i in range(4)]
    doc2_chunks = [_mk_chunk(db, doc2, coll_a, i) for i in range(2)]
    doc3_chunks = [_mk_chunk(db, doc3, coll_b, i) for i in range(3)]

    db.commit()
    for obj in (doc1, doc2, doc3, coll_a, coll_b, *doc1_chunks, *doc2_chunks, *doc3_chunks):
        db.refresh(obj)

    # Synthetic provider results fed to enrichment. Order is meaningful:
    # enrichment preserves input order (it does NOT sort). Two ids are
    # intentionally non-enriching (one unparseable, one parseable-but-missing).
    vector_results = [
        {"id": f"chunk_{doc1.id}_1", "content": "RES d1c1", "similarity_score": 0.91, "distance_metric": "cosine", "distance": 0.09},   # middle: prev+next
        {"id": f"doc_{doc1.id}_chunk_0", "content": "RES d1c0", "similarity_score": 0.80, "distance_metric": "cosine", "distance": 0.20},  # first: format-1 id, no prev
        {"id": f"chunk_{doc1.id}_3", "content": "RES d1c3"},                                                                              # last: no next, ALL score/distance defaults
        {"id": "garbage-id-no-format", "content": "skip me"},                                                                            # unparseable -> skipped
        {"id": f"chunk_{doc2.id}_0", "content": "RES d2c0", "similarity_score": 0.65, "distance_metric": "cosine", "distance": 0.35},     # doc2 first: neighbour non-bleed vs doc1
        {"id": f"chunk_{doc3.id}_1", "content": "RES d3c1", "similarity_score": 0.60, "distance_metric": "dot", "distance": 0.40},        # doc3 middle: collection B
        {"id": f"chunk_{doc1.id}_99", "content": "missing"},                                                                             # parseable, chunk missing -> skipped
        {"id": f"chunk_{doc2.id}_1", "content": "RES d2c1", "similarity_score": 0.55, "distance_metric": "cosine", "distance": 0.45},     # doc2 last: prev=doc2c0, no next
    ]

    data = SimpleNamespace(
        db=db,
        eco_id=eco_id,
        provider=provider,
        coll_a=coll_a,
        coll_b=coll_b,
        doc1=doc1,
        doc2=doc2,
        doc3=doc3,
        doc1_chunks=doc1_chunks,
        doc2_chunks=doc2_chunks,
        doc3_chunks=doc3_chunks,
        vector_results=vector_results,
    )

    try:
        yield data
    finally:
        # Best-effort teardown (the isolated schema is dropped at session end,
        # but clean up so we don't perturb other tests in this run).
        try:
            chunk_ids = [c.id for c in (*doc1_chunks, *doc2_chunks, *doc3_chunks)]
            db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.id.in_(chunk_ids)
            ).delete(synchronize_session=False)
            db.query(EcosystemDocument).filter(
                EcosystemDocument.id.in_([doc1.id, doc2.id, doc3.id])
            ).delete(synchronize_session=False)
            db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.id.in_([coll_a.id, coll_b.id])
            ).delete(synchronize_session=False)
            db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.id == provider.id
            ).delete(synchronize_session=False)
            db.commit()
        except Exception:
            db.rollback()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def test_batched_enrichment_is_byte_identical_to_reference(corpus):
    """The production method must produce output identical to the frozen N+1
    oracle — every field of every SearchResult, in the same order."""
    service = VectorSearchService(corpus.db, corpus.eco_id)

    produced = service._enrich_search_results(corpus.vector_results)
    expected = _reference_enrich_search_results(corpus.db, corpus.vector_results)

    assert _serialize(produced) == _serialize(expected)


def test_enrichment_preserves_order_and_skips_bad_results(corpus):
    """Unparseable ids and parseable-but-missing chunks are skipped; the rest
    keep their input order (enrichment does not sort)."""
    service = VectorSearchService(corpus.db, corpus.eco_id)
    results = service._enrich_search_results(corpus.vector_results)

    # 8 inputs, 2 non-enriching (garbage id + missing chunk) -> 6 results.
    assert len(results) == 6

    expected_order = [
        (corpus.doc1.id, corpus.doc1_chunks[1].id),
        (corpus.doc1.id, corpus.doc1_chunks[0].id),
        (corpus.doc1.id, corpus.doc1_chunks[3].id),
        (corpus.doc2.id, corpus.doc2_chunks[0].id),
        (corpus.doc3.id, corpus.doc3_chunks[1].id),
        (corpus.doc2.id, corpus.doc2_chunks[1].id),
    ]
    assert [(r.document_id, r.chunk_id) for r in results] == expected_order

    # content + scores come from the provider result dict, not the chunk row.
    assert results[0].content == "RES d1c1"
    assert results[0].similarity_score == 0.91
    # the all-defaults result (no score/distance in the input dict).
    last_d1 = results[2]
    assert last_d1.similarity_score == 0.5
    assert last_d1.metadata["search_distance_metric"] == "unknown"
    assert last_d1.metadata["search_raw_distance"] == 0.0


def test_neighbour_context_does_not_bleed_across_documents(corpus):
    """The key batching hazard: every document numbers chunks from 0, so
    neighbours must be keyed on (document_id, chunk_index). doc2's chunk 0 must
    point at doc2's chunk 1 as `next` — never doc1's chunk 1 — and have no
    previous, even though doc1 also has a chunk at index 1."""
    service = VectorSearchService(corpus.db, corpus.eco_id)
    by_chunk = {r.chunk_id: r for r in service._enrich_search_results(corpus.vector_results)}

    # doc1 chunk 1 (middle): prev=doc1c0, next=doc1c2
    m = by_chunk[corpus.doc1_chunks[1].id].metadata
    assert m["previous_chunk_id"] == corpus.doc1_chunks[0].id
    assert m["next_chunk_id"] == corpus.doc1_chunks[2].id
    assert m["can_navigate_previous"] is True
    assert m["can_navigate_next"] is True

    # doc1 chunk 0 (first): no prev, next=doc1c1
    first = by_chunk[corpus.doc1_chunks[0].id].metadata
    assert first["previous_chunk_id"] is None
    assert first["can_navigate_previous"] is False
    assert first["next_chunk_id"] == corpus.doc1_chunks[1].id

    # doc1 chunk 3 (last): prev=doc1c2, no next
    last = by_chunk[corpus.doc1_chunks[3].id].metadata
    assert last["previous_chunk_id"] == corpus.doc1_chunks[2].id
    assert last["next_chunk_id"] is None
    assert last["can_navigate_next"] is False

    # doc2 chunk 0: NO previous (index -1), next is doc2's own chunk 1.
    d2c0 = by_chunk[corpus.doc2_chunks[0].id].metadata
    assert d2c0["previous_chunk_id"] is None
    assert d2c0["next_chunk_id"] == corpus.doc2_chunks[1].id
    assert d2c0["next_chunk_id"] != corpus.doc1_chunks[1].id  # non-bleed

    # doc2 chunk 1 (last of doc2): prev is doc2's own chunk 0, NOT doc1's chunk 0.
    d2c1 = by_chunk[corpus.doc2_chunks[1].id].metadata
    assert d2c1["previous_chunk_id"] == corpus.doc2_chunks[0].id
    assert d2c1["previous_chunk_id"] != corpus.doc1_chunks[0].id  # non-bleed
    assert d2c1["next_chunk_id"] is None


def test_per_document_total_chunks_and_collection_mapping(corpus):
    """total_chunks is per-document and each result carries ITS chunk's
    collection metadata (two collections in play)."""
    service = VectorSearchService(corpus.db, corpus.eco_id)
    by_chunk = {r.chunk_id: r for r in service._enrich_search_results(corpus.vector_results)}

    d1 = by_chunk[corpus.doc1_chunks[1].id]
    assert d1.metadata["total_chunks_in_document"] == 4
    assert d1.metadata["chunk_position"] == "2 of 4"
    assert d1.metadata["collection_id"] == corpus.coll_a.id
    assert d1.metadata["collection_embedding_dimension"] == 1536
    assert d1.metadata["collection_distance_metric"] == "cosine"
    assert d1.source_document["total_chunks"] == 4

    d2 = by_chunk[corpus.doc2_chunks[0].id]
    assert d2.metadata["total_chunks_in_document"] == 2
    # doc2 has no title -> falls back to filename, in metadata AND source_document.
    assert d2.metadata["document_title"] == "beta.md"
    assert d2.source_document["title"] is None
    assert d2.metadata["collection_id"] == corpus.coll_a.id

    d3 = by_chunk[corpus.doc3_chunks[1].id]
    assert d3.metadata["total_chunks_in_document"] == 3
    assert d3.metadata["collection_id"] == corpus.coll_b.id
    assert d3.metadata["collection_embedding_dimension"] == 768
    assert d3.metadata["collection_distance_metric"] == "dot"


def test_batched_enrichment_reduces_db_queries(corpus):
    """The whole point: query count is bounded and independent of result count.

    Red before the refactor (the method IS the N+1), green after. We also
    re-assert output equality so a "fast but wrong" implementation can't pass.
    """
    service = VectorSearchService(corpus.db, corpus.eco_id)
    engine = corpus.db.get_bind()

    corpus.db.expire_all()
    with _count_select_queries(engine) as prod_counter:
        produced = service._enrich_search_results(corpus.vector_results)

    corpus.db.expire_all()
    with _count_select_queries(engine) as ref_counter:
        expected = _reference_enrich_search_results(corpus.db, corpus.vector_results)

    assert _serialize(produced) == _serialize(expected)

    # 6 enriching results across 3 documents / 2 collections. The reference is
    # N+1 (~5 lookups per result + per-doc counts). The batched version should
    # issue a small, fixed number of statements regardless of result count.
    assert prod_counter["selects"] <= 8, (
        f"expected a bounded number of SELECTs, got {prod_counter['selects']}:\n"
        + "\n".join(prod_counter["statements"])
    )
    assert prod_counter["selects"] < ref_counter["selects"]
