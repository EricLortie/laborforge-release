from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import Content, ContentCategory, Ecosystem, Summary
from modules.models.vector_db import (
    EcosystemDocument,
    EcosystemDocumentChunk,
    EcosystemVectorCollection,
    EcosystemVectorProvider,
)
from modules.seeding.post_seed_content_audit import collect_post_seed_content_audit


@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _create_vector_stack(db_session, ecosystem_id: int, suffix: str) -> tuple[EcosystemVectorCollection, EcosystemDocument]:
    provider = EcosystemVectorProvider(
        ecosystem_id=ecosystem_id,
        provider_name=f"test-provider-{suffix}",
        connection_config={},
        embedding_model="test-embedding",
    )
    db_session.add(provider)
    db_session.flush()
    db_session.refresh(provider)

    collection = EcosystemVectorCollection(
        ecosystem_id=ecosystem_id,
        provider_id=provider.id,
        collection_name=f"test-collection-{suffix}",
        embedding_dimension=1536,
    )
    db_session.add(collection)
    db_session.flush()
    db_session.refresh(collection)

    document = EcosystemDocument(
        ecosystem_id=ecosystem_id,
        collection_id=collection.id,
        filename=f"doc-{suffix}.md",
        file_path=f"seed/{suffix}.md",
        file_size_bytes=128,
        processing_status="completed",
        vector_processed=True,
        vector_processing_status="completed",
    )
    db_session.add(document)
    db_session.flush()
    db_session.refresh(document)
    return collection, document


def test_collect_post_seed_content_audit_flags_pending_summary_and_public_gap(db_session):
    suffix = uuid4().hex[:8]
    ecosystem = Ecosystem(
        name=f"Audit Public {suffix}",
        slug=f"audit-public-{suffix}",
        description="Public audit test ecosystem",
        listed=True,
        access_level="public",
        is_active=True,
        settings={},
    )
    db_session.add(ecosystem)
    db_session.flush()
    db_session.refresh(ecosystem)

    category = ContentCategory(
        ecosystem_id=ecosystem.id,
        slug=f"guides-{suffix}",
        name="Guides",
        is_public=True,
    )
    db_session.add(category)
    db_session.flush()
    db_session.refresh(category)

    good_collection, good_document = _create_vector_stack(db_session, ecosystem.id, f"good-{suffix}")
    missing_collection, missing_summary_document = _create_vector_stack(db_session, ecosystem.id, f"missing-{suffix}")

    ready_with_summary = Content(
        ecosystem_id=ecosystem.id,
        filename="good.md",
        path="seed/good.md",
        category_id=category.id,
        vector_processing_status="completed",
        vector_document_id=good_document.id,
        vector_collection_id=good_collection.id,
    )
    ready_missing_summary = Content(
        ecosystem_id=ecosystem.id,
        filename="missing-summary.md",
        path="seed/missing-summary.md",
        category_id=category.id,
        vector_processing_status="completed",
        vector_document_id=missing_summary_document.id,
        vector_collection_id=missing_collection.id,
    )
    pending_vector = Content(
        ecosystem_id=ecosystem.id,
        filename="pending.md",
        path="seed/pending.md",
        category_id=category.id,
        vector_processing_status="queued",
    )
    db_session.add_all([ready_with_summary, ready_missing_summary, pending_vector])
    db_session.flush()
    db_session.refresh(ready_with_summary)
    db_session.refresh(ready_missing_summary)

    db_session.add(
        EcosystemDocumentChunk(
            document_id=good_document.id,
            collection_id=good_collection.id,
            chunk_index=0,
            content="good chunk",
            content_hash=f"hash-good-{suffix}",
            embedding_dimension=1536,
        )
    )
    db_session.add(
        EcosystemDocumentChunk(
            document_id=missing_summary_document.id,
            collection_id=missing_collection.id,
            chunk_index=0,
            content="missing summary chunk",
            content_hash=f"hash-missing-{suffix}",
            embedding_dimension=1536,
        )
    )
    db_session.add(
        Summary(
            ecosystem_id=ecosystem.id,
            subject_type="document",
            subject_id=ready_with_summary.id,
            title="Good summary",
            summary="A valid summary.",
            key_points=["good"],
            generation_method="workflow",
            status="completed",
        )
    )
    db_session.flush()

    report = collect_post_seed_content_audit(db_session)
    ecosystem_report = next(item for item in report["ecosystems"] if item["ecosystem_id"] == ecosystem.id)

    assert ecosystem_report["ok"] is False
    assert ecosystem_report["seeded_docs"] == 3
    assert ecosystem_report["vector_pending_docs"] == 1
    assert ecosystem_report["eligible_for_summary_docs"] == 2
    assert ecosystem_report["summarized_docs"] == 1
    assert ecosystem_report["summary_gap_docs"] == 1
    assert ecosystem_report["public_eligible_docs"] == 2
    assert ecosystem_report["public_listed_docs"] == 1
    assert ecosystem_report["public_gap_docs"] == 1


def test_collect_post_seed_content_audit_passes_when_public_content_is_ready(db_session):
    suffix = uuid4().hex[:8]
    ecosystem = Ecosystem(
        name=f"Audit Ready {suffix}",
        slug=f"audit-ready-{suffix}",
        description="Ready audit test ecosystem",
        listed=True,
        access_level="public",
        is_active=True,
        settings={},
    )
    db_session.add(ecosystem)
    db_session.flush()
    db_session.refresh(ecosystem)

    category = ContentCategory(
        ecosystem_id=ecosystem.id,
        slug=f"notes-{suffix}",
        name="Notes",
        is_public=True,
    )
    db_session.add(category)
    db_session.flush()
    db_session.refresh(category)

    collection, document = _create_vector_stack(db_session, ecosystem.id, f"ready-{suffix}")
    content = Content(
        ecosystem_id=ecosystem.id,
        filename="ready.md",
        path="seed/ready.md",
        category_id=category.id,
        vector_processing_status="completed",
        vector_document_id=document.id,
        vector_collection_id=collection.id,
    )
    db_session.add(content)
    db_session.flush()
    db_session.refresh(content)

    db_session.add(
        EcosystemDocumentChunk(
            document_id=document.id,
            collection_id=collection.id,
            chunk_index=0,
            content="ready chunk",
            content_hash=f"hash-ready-{suffix}",
            embedding_dimension=1536,
        )
    )
    db_session.add(
        Summary(
            ecosystem_id=ecosystem.id,
            subject_type="document",
            subject_id=content.id,
            title="Ready summary",
            summary="Everything is ready.",
            key_points=["ready"],
            generation_method="workflow",
            status="completed",
        )
    )
    db_session.flush()

    report = collect_post_seed_content_audit(db_session)
    ecosystem_report = next(item for item in report["ecosystems"] if item["ecosystem_id"] == ecosystem.id)

    assert ecosystem_report["ok"] is True
    assert ecosystem_report["seeded_docs"] == 1
    assert ecosystem_report["summary_gap_docs"] == 0
    assert ecosystem_report["public_gap_docs"] == 0


def test_collect_post_seed_content_audit_excludes_private_content_from_public_counts(db_session):
    suffix = uuid4().hex[:8]
    ecosystem = Ecosystem(
        name=f"Audit Private {suffix}",
        slug=f"audit-private-{suffix}",
        description="Private visibility audit test ecosystem",
        listed=True,
        access_level="public",
        is_active=True,
        settings={},
    )
    db_session.add(ecosystem)
    db_session.flush()
    db_session.refresh(ecosystem)

    category = ContentCategory(
        ecosystem_id=ecosystem.id,
        slug=f"private-notes-{suffix}",
        name="Private Notes",
        is_public=True,
    )
    db_session.add(category)
    db_session.flush()
    db_session.refresh(category)

    collection, document = _create_vector_stack(db_session, ecosystem.id, f"private-{suffix}")
    content = Content(
        ecosystem_id=ecosystem.id,
        filename="private.md",
        path="seed/private.md",
        category_id=category.id,
        access_level="private",
        vector_processing_status="completed",
        vector_document_id=document.id,
        vector_collection_id=collection.id,
    )
    db_session.add(content)
    db_session.flush()
    db_session.refresh(content)

    db_session.add(
        EcosystemDocumentChunk(
            document_id=document.id,
            collection_id=collection.id,
            chunk_index=0,
            content="private chunk",
            content_hash=f"hash-private-{suffix}",
            embedding_dimension=1536,
        )
    )
    db_session.add(
        Summary(
            ecosystem_id=ecosystem.id,
            subject_type="document",
            subject_id=content.id,
            title="Private summary",
            summary="This content is intentionally private.",
            key_points=["private"],
            generation_method="workflow",
            status="completed",
        )
    )
    db_session.flush()

    report = collect_post_seed_content_audit(db_session)
    ecosystem_report = next(item for item in report["ecosystems"] if item["ecosystem_id"] == ecosystem.id)

    assert ecosystem_report["eligible_for_summary_docs"] == 1
    assert ecosystem_report["summarized_docs"] == 1
    assert ecosystem_report["public_eligible_docs"] == 0
    assert ecosystem_report["public_listed_docs"] == 0
    assert ecosystem_report["public_gap_docs"] == 0
