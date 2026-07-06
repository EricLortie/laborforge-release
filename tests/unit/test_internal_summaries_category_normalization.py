from modules.api.internal_summaries import CreateSummaryRequest


def test_internal_summary_category_accepts_synonyms():
    # These historically show up from summarizer pipelines ("document", "documentation", "reference")
    for cat in ("document", "documentation", "reference"):
        req = CreateSummaryRequest(
            subject_type="document",
            subject_id=1,
            title="0123456789 title",
            summary="x" * 60,
            key_points=["a"],
            tags=["t1"],
            category=cat,
        )
        assert req.category == cat


