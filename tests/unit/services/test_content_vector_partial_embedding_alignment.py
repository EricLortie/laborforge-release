"""Regression test: partial embedding failures must not silently drop all chunks.

The May 2026 reset audit found 5 large markdown files (10-31 KB) stuck at
`chunk_count=0` with empty `processing_errors`. Root cause: the vector
pipeline's embedding loop produced an `embeddings` list shorter than the
input `chunks` list whenever any single embedding failed (rate limit,
transient network blip, etc.). Downstream, `_create_chunk_records` saw the
length mismatch and returned 0:

    if len(chunks) != len(embeddings):
        logger.error(f"Mismatch between chunks ({len(chunks)}) and embeddings ({len(embeddings)})")
        return 0

That made one failed chunk in a 40-chunk file kill every successful chunk
for that file. The pipeline returned `success=True`, the Content row got
marked `completed`, and the EcosystemDocument was left with chunk_count=0
and no error explaining why.

The fix keeps `chunks` aligned with `embeddings` by tracking a
`successful_chunks` list during embedding and replacing the original
`chunks` reference before chunk records are created. Partial-failure runs
now persist the successful chunks instead of throwing them all away, and
log a warning that names the first failure for diagnostics.

Source-level test is sufficient: a full behavioral test would need a real
chunker + provider chain. The constants and the alignment guarantee are
what we want pinned.
"""

from __future__ import annotations

from pathlib import Path


_TARGET = (
    Path(__file__).resolve().parents[3]
    / "modules"
    / "services"
    / "content_vector_service.py"
)


def _read_source() -> str:
    return _TARGET.read_text(encoding="utf-8")


def test_successful_chunks_list_introduced():
    """The fix introduces a parallel successful_chunks list. Without that
    bookkeeping, the alignment guarantee can't hold."""
    source = _read_source()

    assert "successful_chunks: List[Dict[str, Any]] = []" in source, (
        "The fix declares `successful_chunks` alongside `embeddings`. "
        "Removing it brings back the silent zero-chunk failure."
    )
    # Both append sites (threaded + sequential) must keep the list in sync.
    assert source.count("successful_chunks.append(chunk)") >= 2, (
        "Both embedding paths (threaded and sequential) must append to "
        "successful_chunks whenever they append to embeddings."
    )


def test_chunks_realigned_before_chunk_records_created():
    """After the embedding loop, the original `chunks` variable must be
    reassigned to the filtered list. _create_chunk_records reads `chunks`
    for content/length/level/start/end and zip(chunks, embeddings); they
    must have equal length."""
    source = _read_source()

    # The reassignment is the alignment guarantee.
    assert "chunks = successful_chunks" in source, (
        "Reassigning `chunks = successful_chunks` is the alignment "
        "guarantee. Without it, _create_chunk_records' length check "
        "returns 0 on any partial-failure run."
    )

    # The reassignment must happen BEFORE chunk records are created.
    realign_idx = source.find("chunks = successful_chunks")
    create_records_idx = source.find("self._create_chunk_records(")
    assert realign_idx >= 0 and create_records_idx >= 0
    assert realign_idx < create_records_idx, (
        "`chunks` must be realigned to successful_chunks BEFORE calling "
        "_create_chunk_records, otherwise the length check still fails."
    )


def test_partial_failure_logged_with_diagnostics():
    """When some chunks fail, the pipeline must log a warning with the
    counts and the first failure details so operators don't have to dig."""
    source = _read_source()

    assert "Embedding pipeline:" in source, (
        "A warning must surface partial-failure counts; without it the "
        "drop is invisible in logs."
    )
    assert "failed_chunk_count" in source, (
        "Track failed_chunk_count so the warning can report it."
    )
