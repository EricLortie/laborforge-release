"""Regression test: EcosystemDocument.vector_processing_status must transition.

Before this fix, modules/services/content_vector_service.py created
EcosystemDocument rows with vector_processing_status='pending' and never
transitioned them — even after chunking and embedding succeeded. That made the
post-seed content audit and the platform integrity report perpetually misread
healthy data as pending work.

We assert two things in the source:
1. The success path (right after `document.chunk_count = chunks_created`)
   sets vector_processing_status to "completed".
2. The outer exception handler in _process_document_dynamically marks
   `vector_processing_status = "failed"` on the document row when the pipeline
   raised after the document was created.

A source-level test is sufficient here. The full happy path requires a real
chunker + embedding provider + vector store; mocking all of that would be
brittle. What we actually need is a tripwire: if someone deletes the status
transition again, this test fails immediately.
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


def test_success_path_marks_document_completed():
    """The success path of _process_document_dynamically must mark the
    EcosystemDocument as vector_processing_status='completed', set
    vector_processed=True, and stamp vector_processed_at."""
    source = _read_source()

    # The success block updates chunk_count and total_tokens, then the status.
    # We check that all three assignments live in the same neighborhood, in
    # the order required for the post-seed audit to read a coherent state.
    chunk_count_idx = source.find("document.chunk_count = chunks_created")
    assert chunk_count_idx >= 0, "Success block must still update chunk_count"

    # Window: success block is ~20 lines long; scan a generous slice.
    success_window = source[chunk_count_idx : chunk_count_idx + 2000]

    assert 'document.vector_processing_status = "completed"' in success_window, (
        "Success path must set vector_processing_status='completed' so the "
        "post-seed audit and integrity report stop reporting healthy docs as "
        "pending."
    )
    assert "document.vector_processed = True" in success_window, (
        "Success path must set vector_processed=True alongside the status "
        "transition; downstream code reads this boolean."
    )
    assert "document.vector_processed_at" in success_window, (
        "Success path must stamp vector_processed_at on completion."
    )


def test_failure_path_marks_document_failed():
    """If the pipeline raises after the EcosystemDocument was created, the
    outer exception handler must mark it failed and record the error,
    instead of leaving the row at chunk_count=0 / status='pending' with an
    empty processing_errors array (the exact silent-failure state we saw
    on 5 large markdown files in the May 2026 reset audit)."""
    source = _read_source()

    handler_idx = source.find("Error in dynamic document processing")
    assert handler_idx >= 0, "Outer exception logger must remain"

    # The status update sits inside the same except block as the error log.
    handler_window = source[handler_idx : handler_idx + 2000]

    assert 'failed_doc.vector_processing_status = "failed"' in handler_window, (
        "Outer exception handler must mark the document failed so the post-"
        "seed audit can distinguish 'tried and failed' from 'still pending'."
    )
    assert "failed_doc.processing_errors" in handler_window, (
        "Outer exception handler must append to processing_errors so the "
        "next operator looking at the row knows what went wrong."
    )
