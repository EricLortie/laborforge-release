"""Unit tests for public bug-report link-to-chat intake."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from modules.api.public import chat as public_chat
from modules.conversations.graph_factory import _filter_bug_intake_create_issue_tool
from modules.services.bug_report_opening_service import build_opening_prompt


def test_link_existing_bug_report_sets_conversation_id():
    db = MagicMock()
    report = SimpleNamespace(
        id=42,
        status="new",
        conversation_id=None,
    )
    db.query.return_value.filter.return_value.first.return_value = report
    conversation = SimpleNamespace(id=99)

    linked = public_chat._link_existing_bug_report(
        db,
        conversation=conversation,
        bug_report_id=42,
        viewer=None,
    )
    assert linked.id == 42
    assert report.conversation_id == 99
    db.commit.assert_called_once()


def test_link_existing_bug_report_rejects_active_duplicate():
    db = MagicMock()
    report = SimpleNamespace(id=5, status="new", conversation_id=10)
    conv_existing = SimpleNamespace(id=10, status="active")
    db.query.return_value.filter.return_value.first.side_effect = [report, conv_existing]
    conversation = SimpleNamespace(id=20)

    with pytest.raises(HTTPException) as exc:
        public_chat._link_existing_bug_report(
            db,
            conversation=conversation,
            bug_report_id=5,
            viewer=None,
        )
    assert exc.value.status_code == 409


def test_filter_bug_intake_strips_create_issue_when_disabled():
    conversation = SimpleNamespace(
        conversation_metadata={
            "conversation_context": {"extra": {"mode": "bug_report"}},
        }
    )
    create_tool = SimpleNamespace(name="create_issue", tool_name="create_issue", capabilities=["integration.project"])
    keep_tool = SimpleNamespace(name="triage_bug_report", tool_name="triage_bug_report", capabilities=["admin.*"])
    db = MagicMock()

    filtered = _filter_bug_intake_create_issue_tool([create_tool, keep_tool], conversation, db)
    names = {getattr(t, "name", "") for t in filtered}
    assert "create_issue" not in names
    assert "triage_bug_report" in names


def test_build_opening_prompt_acknowledges_form_submission():
    conversation = MagicMock()
    conversation.conversation_metadata = {
        "conversation_context": {"extra": {"page_path": "/discover"}},
    }
    bug_report = MagicMock()
    bug_report.reference_code = "BR-TEST"
    bug_report.what_happened = "The projects page is empty after login."
    bug_report.expected_behavior = "Should list LF issues."

    prompt = build_opening_prompt(conversation=conversation, bug_report=bug_report)
    assert "BR-TEST" in prompt
    assert "already submitted" in prompt.lower()
    assert "projects page is empty" in prompt


def test_build_opening_prompt_placeholder_uses_page_path():
    conversation = MagicMock()
    conversation.conversation_metadata = {
        "conversation_context": {"extra": {"page_path": "/discover/projects/LF"}},
    }
    bug_report = MagicMock()
    bug_report.reference_code = "BR-PEND"
    bug_report.what_happened = "[pending] bug report conversation from /discover/projects/LF"
    bug_report.expected_behavior = None

    prompt = build_opening_prompt(conversation=conversation, bug_report=bug_report)
    assert "/discover/projects/LF" in prompt
    assert "already submitted" not in prompt.lower()
