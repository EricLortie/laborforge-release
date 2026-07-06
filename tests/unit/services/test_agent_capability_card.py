"""Unit tests for the public agent capability-card synthesizer (pure function)."""

from modules.services.agent_capability_card import build_capability_card


def test_full_payload_summarizes_jobs_tasks_and_content():
    card = build_capability_card(
        {
            "display_name": "Summarizer",
            "job_stack": [{"name": "summarizer"}, {"name": "memory-manager"}],
            "scheduled_tasks_enabled_count": 3,
            "content_authored_count": 12,
            "chat_policy": "rate_limited",
            "capabilities": ["content.summarize"],
        }
    )
    assert card["jobs"] == ["summarizer", "memory-manager"]
    assert card["capabilities"] == ["content.summarize"]
    assert card["scheduled_tasks"] == 3
    assert card["content_authored"] == 12
    assert "holds 2 jobs" in card["summary"]
    assert "3 scheduled tasks" in card["summary"]
    assert "rate-limited" in card["summary"]
    assert card["boundary"]  # privacy boundary always stated


def test_empty_payload_is_honest_not_blank():
    card = build_capability_card({"name": "Bot", "chat_policy": "disabled"})
    assert card["jobs"] == []
    assert "no public jobs" in card["summary"]
    assert "does not take public chats" in card["summary"]


def test_job_stack_preferred_over_jobs_and_dedupes():
    card = build_capability_card(
        {
            "name": "A",
            "job_stack": [{"display_name": "Writer"}, {"display_name": "Writer"}],
            "jobs": [{"name": "ShouldBeIgnoredBecauseStackPresent"}],
        }
    )
    assert card["jobs"] == ["Writer"]


def test_jobs_fallback_when_stack_empty():
    card = build_capability_card(
        {"name": "A", "job_stack": [], "jobs": [{"name": "Researcher"}]}
    )
    assert card["jobs"] == ["Researcher"]


def test_singular_plural_and_truncation():
    card = build_capability_card(
        {
            "name": "Big",
            "job_stack": [{"name": f"job{i}"} for i in range(8)],
            "scheduled_tasks_enabled_count": 1,
        }
    )
    assert "holds 8 jobs" in card["summary"]
    assert "and 2 more" in card["summary"]  # shows first 6 + "and N more"
    assert "1 scheduled task" in card["summary"]
    assert "1 scheduled tasks" not in card["summary"]
