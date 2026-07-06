"""Integration test: the support-category filter on get_public_links_for_subject.

Verifies that the donate page's link query (categories=SUPPORT_LINK_CATEGORIES)
returns only links whose platform is in a support/crowdfunding category, while
the unfiltered call returns everything for the subject.
"""

from modules.models import EntityLink, LinkPlatform
from modules.services.entity_link_service import (
    SUPPORT_LINK_CATEGORIES,
    get_public_links_for_subject,
)


def test_support_categories_filter(database_session):
    db = database_session
    # Unique slugs so we don't collide with seeded link_platforms rows.
    db.add(LinkPlatform(slug="zzz-test-kofi", display_name="Test Kofi", category="support"))
    db.add(LinkPlatform(slug="zzz-test-code", display_name="Test Code", category="code"))
    db.flush()

    subject_id = 987654  # arbitrary ecosystem subject id, isolated to this test
    db.add(
        EntityLink(
            subject_type="ecosystem",
            subject_id=subject_id,
            platform_slug="zzz-test-kofi",
            url="https://ko-fi.com/example",
            visible=True,
        )
    )
    db.add(
        EntityLink(
            subject_type="ecosystem",
            subject_id=subject_id,
            platform_slug="zzz-test-code",
            url="https://github.com/example",
            visible=True,
        )
    )
    db.flush()

    all_links = get_public_links_for_subject(db, "ecosystem", subject_id)
    support = get_public_links_for_subject(
        db, "ecosystem", subject_id, categories=SUPPORT_LINK_CATEGORIES
    )

    assert len(all_links) == 2
    assert len(support) == 1
    assert support[0].url == "https://ko-fi.com/example"
    assert support[0].platform is not None
    assert support[0].platform.category == "support"
