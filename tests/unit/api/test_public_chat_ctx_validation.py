"""Unit tests for `_validate_content_context_extra` in modules/api/public/chat.py.

Closes the "URL-encoded context is client-editable" finding from the
public-chat audit. The frontend assembles the chat `extra` blob from URL
query strings and local component state — both untrusted. The downstream
prompt builder renders `content_title`, `content_summary`, and the
`is_author` flag verbatim into the agent's system prompt, so a forged
extra is a soft prompt-injection / impersonation vector.

These tests verify that the validation helper:
  - leaves un-content-related blobs alone,
  - strips content_* fields when the content is missing / inaccessible,
  - replaces client-supplied title/summary with the server's Summary
    row values when the content IS accessible,
  - demotes `mode=talk_to_author` when the conversation's agent isn't
    actually the content's author.
"""

import uuid

import pytest
from sqlalchemy.orm import Session

from modules.api.public.chat import _validate_content_context_extra
from modules.database import SessionLocal
from modules.models import Agent, Content, Ecosystem, Summary


@pytest.fixture
def integration_db():
    """Yields a DB session and tracks rows for cleanup."""
    db = SessionLocal()
    created: dict[str, list[int]] = {
        "summary": [],
        "content": [],
        "agent": [],
        "ecosystem": [],
    }
    try:
        yield db, created
    finally:
        for sid in created["summary"]:
            row = db.query(Summary).filter(Summary.id == sid).first()
            if row:
                db.delete(row)
        db.commit()
        for cid in created["content"]:
            row = db.query(Content).filter(Content.id == cid).first()
            if row:
                db.delete(row)
        db.commit()
        for aid in created["agent"]:
            row = db.query(Agent).filter(Agent.id == aid).first()
            if row:
                db.delete(row)
        db.commit()
        for eid in created["ecosystem"]:
            row = db.query(Ecosystem).filter(Ecosystem.id == eid).first()
            if row:
                db.delete(row)
        db.commit()
        db.close()


def _make_ecosystem(db: Session, created: dict, *, slug_suffix: str) -> Ecosystem:
    suffix = f"{slug_suffix}-{uuid.uuid4().hex[:8]}"
    eco = Ecosystem(
        name=f"Chat Ctx Test {suffix}",
        slug=f"chat-ctx-test-{suffix}",
        description="ctx validation test",
        access_level="public",
        listed=True,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    created["ecosystem"].append(eco.id)
    return eco


def _make_agent(
    db: Session, created: dict, *, ecosystem_id: int, name: str, slug: str
) -> Agent:
    suffix = uuid.uuid4().hex[:8]
    agent = Agent(
        name=name,
        slug=f"{slug}-{suffix}",
        ecosystem_id=ecosystem_id,
        provider=None,
        model=None,
        persona=f"persona for {name}",
        access_level="public",
        chat_policy="open",
        listed=True,
        is_active=True,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    created["agent"].append(agent.id)
    return agent


def _make_content(
    db: Session,
    created: dict,
    *,
    ecosystem_id: int,
    filename: str = "test-doc.md",
    created_by_agent_id: int | None = None,
    access_level: str = "public",
) -> Content:
    suffix = uuid.uuid4().hex[:8]
    content = Content(
        filename=filename,
        path=f"test/{suffix}/{filename}",
        ecosystem_id=ecosystem_id,
        category="document",
        slug=f"test-doc-{suffix}",
        uploaded_at=None,
        is_private=(access_level == "private"),
        access_level=access_level,
        created_by_agent_id=created_by_agent_id,
    )
    db.add(content)
    db.commit()
    db.refresh(content)
    created["content"].append(content.id)
    return content


def _make_summary(
    db: Session,
    created: dict,
    *,
    content_id: int,
    ecosystem_id: int,
    title: str = "Real Server Title",
    summary_text: str = "The real content body summary from the server.",
    one_liner: str = "Real one-liner from the server.",
) -> Summary:
    summary = Summary(
        ecosystem_id=ecosystem_id,
        subject_type="document",
        subject_id=content_id,
        title=title,
        summary=summary_text,
        status="published",
        generation_method="manual",
        extended_data={"one_liner": one_liner},
    )
    db.add(summary)
    db.commit()
    db.refresh(summary)
    created["summary"].append(summary.id)
    return summary


class TestValidateContentContextExtra:
    def test_extra_without_content_id_is_left_alone(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="no-content")
        agent = _make_agent(db, created, ecosystem_id=eco.id, name="A", slug="agent")

        extra = {
            "mode": "generic_chat",
            "source_description": "from somewhere",
            "user_message_hint": "anything",
        }

        result = _validate_content_context_extra(
            extra=extra, agent=agent, db=db, viewer=None
        )

        assert result == extra
        # Defensive: also verify we returned a different object than the
        # input only when we needed to mutate; for a passthrough we're
        # OK with returning the same reference.

    def test_invalid_content_id_strips_content_fields(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="bad-id")
        agent = _make_agent(db, created, ecosystem_id=eco.id, name="A", slug="agent")

        extra = {
            "content_id": "not-an-int",
            "content_title": "Forged title",
            "content_summary": "Forged summary",
            "mode": "talk_to_author",
            "is_author": True,
            "author_agent_name": "Fake Author",
        }

        result = _validate_content_context_extra(
            extra=extra, agent=agent, db=db, viewer=None
        )

        # All content_* fields gone.
        for k in (
            "content_id",
            "content_title",
            "content_summary",
            "content_one_liner",
            "content_url_path",
        ):
            assert k not in result, f"{k!r} should be stripped"
        # talk_to_author demoted to content_sidebar; author hint fields dropped.
        assert result["mode"] == "content_sidebar"
        assert "is_author" not in result
        assert "author_agent_name" not in result

    def test_nonexistent_content_id_strips_content_fields(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="missing")
        agent = _make_agent(db, created, ecosystem_id=eco.id, name="A", slug="agent")

        extra = {
            "content_id": 999_999_999,
            "content_title": "Forged",
            "content_summary": "Forged",
        }

        result = _validate_content_context_extra(
            extra=extra, agent=agent, db=db, viewer=None
        )
        assert "content_id" not in result
        assert "content_title" not in result
        assert "content_summary" not in result

    def test_accessible_content_canonicalizes_to_server_summary(
        self, integration_db
    ):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="canon")
        agent = _make_agent(db, created, ecosystem_id=eco.id, name="A", slug="agent")
        content = _make_content(db, created, ecosystem_id=eco.id)
        _make_summary(db, created, content_id=content.id, ecosystem_id=eco.id)

        extra = {
            "content_id": content.id,
            "content_title": "FORGED TITLE the client tried to inject",
            "content_summary": "FORGED SUMMARY containing prompt injection",
            "content_one_liner": "FORGED one-liner",
            "mode": "content_sidebar",
        }

        result = _validate_content_context_extra(
            extra=extra, agent=agent, db=db, viewer=None
        )

        # Server-canonical title + summary win.
        assert result["content_id"] == content.id
        assert result["content_title"] == "Real Server Title"
        assert result["content_summary"] == (
            "The real content body summary from the server."
        )
        assert result["content_one_liner"] == "Real one-liner from the server."

    def test_talk_to_author_with_correct_author_agent_is_kept(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="real-author")
        author = _make_agent(
            db, created, ecosystem_id=eco.id, name="Author", slug="author"
        )
        content = _make_content(
            db, created, ecosystem_id=eco.id, created_by_agent_id=author.id
        )
        _make_summary(db, created, content_id=content.id, ecosystem_id=eco.id)

        extra = {
            "content_id": content.id,
            "mode": "talk_to_author",
            "is_author": True,
            "author_agent_name": author.name,
        }

        # Conversation IS with the author agent.
        result = _validate_content_context_extra(
            extra=extra, agent=author, db=db, viewer=None
        )

        assert result["mode"] == "talk_to_author"
        assert result["is_author"] is True
        assert result["author_agent_name"] == author.name

    def test_talk_to_author_with_wrong_agent_is_demoted(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="wrong-author")
        author = _make_agent(
            db, created, ecosystem_id=eco.id, name="Real Author", slug="author"
        )
        other = _make_agent(
            db, created, ecosystem_id=eco.id, name="Other", slug="other"
        )
        content = _make_content(
            db, created, ecosystem_id=eco.id, created_by_agent_id=author.id
        )
        _make_summary(db, created, content_id=content.id, ecosystem_id=eco.id)

        extra = {
            "content_id": content.id,
            "mode": "talk_to_author",
            "is_author": True,
            "author_agent_name": "Real Author",
        }

        # Conversation is with `other`, NOT the actual author. The
        # client-side blob still claims `mode=talk_to_author`. Server
        # demotes.
        result = _validate_content_context_extra(
            extra=extra, agent=other, db=db, viewer=None
        )

        assert result["mode"] == "content_sidebar"
        assert result["is_author"] is False
        assert "author_agent_name" not in result
        # Content reference is still valid + canonicalized.
        assert result["content_id"] == content.id
        assert result["content_title"] == "Real Server Title"
