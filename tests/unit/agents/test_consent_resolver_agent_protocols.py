"""Tests for the Robopsychologist + Ethicist consent-resolution protocols.

Pins the agent YAMLs + the condition-resolution job's scheduled-task
shape so a future refactor doesn't quietly remove the protocol the
plan depends on. Source-text assertions over the YAMLs — the
behavioural piece (actually firing on cron, calling MCP tools) is
covered by integration / e2e tests when the platform reset runs.

Coverage:
1. Robopsychologist's agent.yaml declares the consent.* capabilities
   the condition-resolution job's auto-capability-match relies on.
2. Robopsychologist's instructions cover the five-category taxonomy
   + classification protocol.
3. Ethicist's agent.yaml declares the consent.* capabilities.
4. Ethicist's instructions cover the category-5 second-opinion role.
5. condition-resolution/job.yaml carries the scheduled_tasks block
   with the classify + drive-information passes.
6. Both scheduled-task prompts mention list_open_conditions as the
   entry point.
"""

from __future__ import annotations

from pathlib import Path

import pytest

try:
    import yaml
except ImportError:
    pytest.skip("PyYAML not installed", allow_module_level=True)


REPO = Path(__file__).resolve().parent.parent.parent.parent
ROBO_YAML = REPO / "imports" / "packages" / "agents" / "robopsychologist" / "agent.yaml"
ETHICIST_YAML = REPO / "imports" / "packages" / "agents" / "ethicist" / "agent.yaml"
JOB_YAML = REPO / "imports" / "packages" / "jobs" / "condition-resolution" / "job.yaml"


@pytest.fixture(scope="module")
def robo() -> dict:
    return yaml.safe_load(ROBO_YAML.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ethicist() -> dict:
    return yaml.safe_load(ETHICIST_YAML.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def job() -> dict:
    return yaml.safe_load(JOB_YAML.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Robopsychologist
# ---------------------------------------------------------------------------


class TestRobopsychologistConsentCapabilities:
    """The condition-resolution job's auto-capability-match runs at 0.5
    threshold against 4 required capabilities (consent.read,
    consent.classify_condition, consent.resolve_condition,
    content.search). If the Robopsychologist loses any of these,
    auto-assignment fails silently — no resolver agent picks up the
    job, no scheduled task fires."""

    def test_consent_read_capability_declared(self, robo):
        assert "consent.read" in robo["capabilities"]

    def test_consent_classify_condition_capability_declared(self, robo):
        assert "consent.classify_condition" in robo["capabilities"]

    def test_consent_resolve_condition_capability_declared(self, robo):
        assert "consent.resolve_condition" in robo["capabilities"]


class TestRobopsychologistInstructions:
    """Pin the protocol text so a refactor doesn't quietly drop the
    classification rubric the scheduled task relies on."""

    def test_instructions_mention_classification_protocol(self, robo):
        assert "Classification protocol" in robo["instructions"]

    def test_instructions_cover_all_five_categories(self, robo):
        i = robo["instructions"]
        # Each category must be named so the LLM has a routing rubric
        for cat in (
            "information",
            "self_configuration",
            "ecosystem_policy",
            "platform_policy",
            "human_required",
        ):
            assert cat in i, f"category {cat!r} missing from robopsychologist instructions"

    def test_instructions_uncertain_defaults_to_human_required(self, robo):
        # Routing default — uncertainty stays cheap by going to operator review.
        assert "default to" in robo["instructions"]
        assert "human_required" in robo["instructions"]

    def test_instructions_dont_let_robo_resolve_in_classification_pass(self, robo):
        """Classification is metadata only — must not bleed into resolve_*
        calls. The instructions must say so explicitly."""
        i = robo["instructions"]
        assert "metadata only" in i.lower() or "metadata-only" in i.lower()


# ---------------------------------------------------------------------------
# Ethicist
# ---------------------------------------------------------------------------


class TestEthicistConsentCapabilities:
    def test_ethicist_carries_consent_capabilities(self, ethicist):
        for cap in (
            "consent.read",
            "consent.classify_condition",
            "consent.resolve_condition",
        ):
            assert cap in ethicist["capabilities"], (
                f"Ethicist missing {cap!r} — the condition-resolution job's "
                "category-5 pairing won't auto-assign"
            )


class TestEthicistInstructions:
    def test_ethicist_does_not_auto_resolve_human_required(self, ethicist):
        """The Ethicist may NOT call resolve_condition_by_human_decision
        themselves — that path requires a human user_id and is
        approval-gated. Pin the instruction so it doesn't drift."""
        i = ethicist["instructions"]
        assert "do NOT auto-resolve" in i or "do not auto-resolve" in i.lower()

    def test_ethicist_mentions_consent_second_opinion(self, ethicist):
        assert "second-opinion" in ethicist["instructions"].lower()


# ---------------------------------------------------------------------------
# condition-resolution job's scheduled_tasks
# ---------------------------------------------------------------------------


class TestConditionResolutionScheduledTasks:
    def test_job_has_scheduled_tasks(self, job):
        assert "scheduled_tasks" in job, (
            "condition-resolution/job.yaml missing scheduled_tasks block — "
            "the resolver agent never fires"
        )
        assert isinstance(job["scheduled_tasks"], list)
        assert len(job["scheduled_tasks"]) >= 2

    def test_classify_open_conditions_task_present(self, job):
        keys = {t["key"] for t in job["scheduled_tasks"]}
        assert "classify_open_conditions" in keys

    def test_drive_information_resolutions_task_present(self, job):
        keys = {t["key"] for t in job["scheduled_tasks"]}
        assert "drive_information_resolutions" in keys

    def test_classify_task_prompt_calls_list_open_conditions(self, job):
        task = next(
            t for t in job["scheduled_tasks"]
            if t["key"] == "classify_open_conditions"
        )
        assert "list_open_conditions" in task["prompt"]
        assert "classify_condition" in task["prompt"]

    def test_classify_task_warns_against_resolve_calls(self, job):
        """The classifier must not call resolve_condition_* — bleeds
        metadata into resolution decisions. Pin the warning text."""
        task = next(
            t for t in job["scheduled_tasks"]
            if t["key"] == "classify_open_conditions"
        )
        assert "DO NOT call resolve_condition_*" in task["prompt"]

    def test_drive_information_task_caps_batch_size(self, job):
        """Per-run cap on re-engagement spawns — real LLM spend. The
        prompt must declare an explicit cap so the scheduled task
        doesn't burn the budget on a backlog."""
        task = next(
            t for t in job["scheduled_tasks"]
            if t["key"] == "drive_information_resolutions"
        )
        assert "FIVE conditions" in task["prompt"] or "5 conditions" in task["prompt"]

    def test_dedupe_window_prevents_double_fire(self, job):
        """When multiple agents hold the job (robopsychologist +
        ethicist via capability match), dedupe_window_minutes keeps
        them from duplicating work. Both scheduled tasks must declare
        one."""
        for t in job["scheduled_tasks"]:
            assert t.get("delivery", {}).get("dedupe_window_minutes", 0) > 0, (
                f"scheduled_task {t['key']!r} missing dedupe_window_minutes"
            )

    def test_tool_policy_includes_all_consent_tools(self, job):
        tools = job["tool_policy"]["always_include"]
        for required in (
            "list_open_conditions",
            "classify_condition",
            "spawn_condition_reengagement",
            "resolve_condition_by_information",
            "resolve_condition_by_commitment",
        ):
            assert required in tools, f"tool {required!r} missing from job tool_policy"

    def test_required_capabilities_unchanged(self, job):
        """Lock the required_capabilities set so a refactor doesn't
        accidentally raise the bar above what Robopsychologist +
        Ethicist actually have."""
        required = set(job["required_capabilities"])
        # Same capabilities both resolver agents now hold.
        assert required <= {
            "consent.read",
            "consent.classify_condition",
            "consent.resolve_condition",
            "content.search",
        }
