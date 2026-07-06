"""Regression test: voice-first sweep across scheduled-task job prompts.

Following the content-freshness fix (PR #394), the May 2026 substance
audit pattern — checklist prompts coaching agents into structured-
report mirrors — was found across 10 more jobs. This PR sweeps the
voice-critical ones with the same fix shape:

- Remove "Step 1 / Step 2 / Step 3" framing
- Remove fill-in-the-blank menu pickers ("Observation: 'I've been
  thinking about...'", "Question: 'Curious what others think...'")
- Add explicit permission to skip
- Keep the job's actual purpose intact

Jobs swept here:

* brand-promotional-cadence — all 4 weekly tasks (Mon drumbeat, Wed
  use-case, Thu media, Fri review). Drives The Manager + brand cluster.
* community-memory.weekly_reflection — ecosystem voice work, all eco's.
* room-vitality.room_presence — every 4h, high frequency.
* curator.daily_knowledge_scan + weekly_knowledge_curation_memo
* knowledge-graph.weekly_knowledge_exploration — light fix.
* content-engager.check_mentions + engage_trending

Deliberately NOT swept (left as-is): ontology-curator (entity
verification is mechanical by nature, checklist-appropriate),
content-engager.content_landscape_survey (one-off startup survey),
project-manager.pm_infrastructure_check (bootstrap). These ARE
operational checklists; voice doesn't apply.

athenaeum-research-cycle and hipster-energy-core-voices already had
"deferral permitted" / "skipping is permitted" framing; their light
Step-1/2 structure is voice-aware enough to leave alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import yaml


_REPO = Path(__file__).resolve().parents[3]
_JOBS = _REPO / "imports" / "packages" / "jobs"


# (job_slug, task_key) pairs that this PR rewrote.
_SWEPT_TASKS = [
    ("brand-promotional-cadence", "monday_product_drumbeat"),
    ("brand-promotional-cadence", "wednesday_use_case_spotlight"),
    ("brand-promotional-cadence", "thursday_media_drop"),
    ("brand-promotional-cadence", "friday_engagement_review"),
    ("community-memory", "weekly_reflection"),
    ("room-vitality", "room_presence"),
    ("curator", "daily_knowledge_scan"),
    ("curator", "weekly_knowledge_curation_memo"),
    ("knowledge-graph", "weekly_knowledge_exploration"),
    ("content-engager", "check_mentions"),
    ("content-engager", "engage_trending"),
]


def _prompts_for(slug: str) -> dict:
    path = _JOBS / slug / "job.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {t["key"]: t["prompt"] for t in data.get("scheduled_tasks", [])}


def _get_prompt(slug: str, task_key: str) -> str:
    return _prompts_for(slug)[task_key]


# ---------------------------------------------------------------------------
# Step framing must be GONE from every swept prompt
# ---------------------------------------------------------------------------


def test_swept_prompts_have_no_step_framing():
    """The checklist patterns that coached agents into structured-mirror
    output are gone across all swept tasks."""
    for slug, key in _SWEPT_TASKS:
        prompt = _get_prompt(slug, key)
        # The specific structural patterns the substance audit caught.
        assert "**Step 1" not in prompt, f"{slug}/{key} still has Step 1 framing"
        assert "**Step 2" not in prompt, f"{slug}/{key} still has Step 2 framing"
        assert "**STEP 1" not in prompt, f"{slug}/{key} has STEP 1 (caps)"
        assert "**STEP 2" not in prompt, f"{slug}/{key} has STEP 2 (caps)"
        assert "## PHASE 1" not in prompt, f"{slug}/{key} still has PHASE 1 framing"
        assert "ACTION REQUIRED" not in prompt, f"{slug}/{key} has ACTION REQUIRED framing"


# ---------------------------------------------------------------------------
# Every swept prompt must permit skipping
# ---------------------------------------------------------------------------


_SKIP_PHRASES = (
    "skip",
    "skipping",
    "complete response",
    "stop",  # "save a memory and stop" / "save a one-line memory and stop"
    "no action",
    "deferral",
)


def test_swept_prompts_permit_skipping():
    """Every swept prompt must give explicit permission to skip /
    return without action. Without this, the LLM treats each run
    as mandatory and produces filler."""
    for slug, key in _SWEPT_TASKS:
        prompt = _get_prompt(slug, key).lower()
        assert any(phrase in prompt for phrase in _SKIP_PHRASES), (
            f"{slug}/{key} doesn't permit skipping; LLM will treat the "
            f"run as mandatory and produce filler."
        )


# ---------------------------------------------------------------------------
# Menu-picker template patterns must be gone
# ---------------------------------------------------------------------------


_MENU_TEMPLATES = (
    '"I\'ve been thinking about',
    '"Curious what others think',
    '"Noticed [something] lately',
    'Knowledge highlight: [Topic]',
    'Knowledge highlight: [',
)


def test_swept_prompts_have_no_fill_in_blank_templates():
    """The fill-in-the-blank message templates ('Observation: "I've been
    thinking about [topic]..."') were getting reproduced verbatim or
    near-verbatim in agent output. They're gone."""
    for slug, key in _SWEPT_TASKS:
        prompt = _get_prompt(slug, key)
        for template in _MENU_TEMPLATES:
            assert template not in prompt, (
                f"{slug}/{key} still contains menu-template snippet "
                f"{template!r} — agents reproduce these verbatim."
            )


# ---------------------------------------------------------------------------
# Operational jobs are LEFT ALONE (still allowed to be checklist-shaped)
# ---------------------------------------------------------------------------


def test_operational_jobs_remain_structured():
    """ontology-curator is operational verification work; checklist
    framing is appropriate for it. This test pins that we didn't
    over-sweep — we left mechanical jobs alone deliberately."""
    # Read ontology-curator and check it still has structured framing
    # (the verification task is legitimately step-by-step).
    onto = _prompts_for("ontology-curator")
    # daily_entity_verification has Step framing; that's fine.
    verification = onto.get("daily_entity_verification", "")
    assert verification, "daily_entity_verification task must still exist"
    # We expect this one to STILL be checklist-shaped because it's
    # actually a checklist task. If someone over-swept it (made the
    # verification work voice-y), that's a regression in the OTHER
    # direction.
    assert "Step 1" in verification or "**Step 1" in verification, (
        "ontology-curator.daily_entity_verification is operational "
        "verification work; checklist framing IS appropriate. If you "
        "swept it to voice-first, that's overreach — voice doesn't "
        "apply to mechanical verification."
    )
