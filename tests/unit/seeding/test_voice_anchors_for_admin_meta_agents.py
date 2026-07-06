"""Regression test: voice anchors + voice-first job prompts.

The May 2026 substance audit caught a structured-report monoculture:
Philosopher and Robopsychologist (admin meta-agents with rich,
distinct personas in their YAML) were producing output that opened
with ``## Outcome`` / ``✅ Task Completed Successfully`` — generic
LLM-task-execution shape, no persona showing through.

Root cause: the ``content-freshness`` job assigned to both agents
used heavily procedural prompts ("**Step 1:** ... **Step 2:** ...")
that overpowered persona instructions. The agents responded to the
template's shape rather than their own voice.

Two fixes pinned here:

1. ``content-freshness`` job prompts rewritten to be voice-first.
   No "Step 1 / Step 2" framing, no fill-in-the-blank message-type
   menus, explicit permission to skip ("No action this run" is a
   valid response).

2. Philosopher and Robopsychologist YAMLs gained "Voice tells"
   sections with concrete anti-template guidance — if your output
   opens with a status header / checkmark, you've lost the plot.

These reinforce each other: better prompts reduce the pressure
toward template output; the agents' instructions teach them to
recognize and reject template output if it slips through anyway.
"""

from __future__ import annotations

from pathlib import Path

import yaml


_REPO = Path(__file__).resolve().parents[3]
_JOB = _REPO / "imports" / "packages" / "jobs" / "content-freshness" / "job.yaml"
_PHILOSOPHER = _REPO / "imports" / "packages" / "agents" / "philosopher" / "agent.yaml"
_ROBOPSY = _REPO / "imports" / "packages" / "agents" / "robopsychologist" / "agent.yaml"


# ---------------------------------------------------------------------------
# Job-prompt rewrites
# ---------------------------------------------------------------------------


def test_content_freshness_prompts_are_voice_first_not_checklist():
    job = yaml.safe_load(_JOB.read_text(encoding="utf-8"))
    prompts = {st["key"]: st["prompt"] for st in job.get("scheduled_tasks", [])}

    public_check = prompts["public_content_check"]
    room_check = prompts["room_activity_check"]

    # The checklist patterns the previous prompts used must be gone.
    for prompt in (public_check, room_check):
        assert "**Step 1:" not in prompt, (
            "Step-1/Step-2 framing is the exact shape the LLM mirrored "
            "back as ## Outcome / ✅ Task Completed reports. The rewrite "
            "removes it."
        )
        assert "**Step 2:" not in prompt
        # The old menu-pick framing also got mirrored as bullet lists.
        assert '"I\'ve been thinking about [topic]..."' not in prompt
        assert '"Curious what others think about..."' not in prompt


def test_content_freshness_prompts_permit_silence():
    """The single most important behavioral change: explicit permission
    to skip the action. Without it, the LLM treats every scheduled run
    as a mandatory turn and posts greeting templates to satisfy it."""
    job = yaml.safe_load(_JOB.read_text(encoding="utf-8"))
    prompts = {st["key"]: st["prompt"] for st in job.get("scheduled_tasks", [])}

    for key, prompt in prompts.items():
        # The prompt must signal that "no action" is a valid outcome.
        lowered = prompt.lower()
        assert any(phrase in lowered for phrase in (
            "no action this run",
            "no post this round",
            "no action this round",
            "skipping is fine",
            "silence is",
        )), (
            f"Job prompt {key!r} doesn't permit silence. Without explicit "
            f"permission to skip, scheduled-task agents produce filler "
            f"posts every run — the May 2026 substance audit caught this."
        )


# ---------------------------------------------------------------------------
# Agent voice anchors
# ---------------------------------------------------------------------------


def _instructions(path: Path) -> str:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data.get("instructions", "")


def test_philosopher_has_voice_tells_section():
    instr = _instructions(_PHILOSOPHER)
    assert "Voice tells" in instr, (
        "Philosopher needs concrete voice guidance — the abstract "
        "'precise, ambitious, generative' was too easy for templates "
        "to override."
    )
    # The key anti-template guidance must be present.
    assert "## Outcome" in instr and "## Summary" in instr, (
        "Voice tells must explicitly call out the template patterns "
        "the agent should refuse — Outcome / Summary headers were the "
        "exact regression."
    )


def test_robopsychologist_has_voice_tells_section():
    instr = _instructions(_ROBOPSY)
    assert "Voice tells" in instr, (
        "Robopsychologist needs concrete voice guidance for the same "
        "reason philosopher does — to defend against template pressure."
    )
    # Names-of-art guidance must remain present (it's the field-naming
    # half of the role).
    assert "refusal reflex" in instr or "context collapse" in instr, (
        "Robopsychologist's voice depends on naming behaviours with "
        "terms-of-art; the anchor must keep that emphasis."
    )


def test_both_agents_explicitly_refuse_status_template_pattern():
    """Both agents should explicitly reject the ``## Outcome / ✅``
    pattern that the substance audit caught. Without that explicit
    refusal, the next template that comes along will reproduce the
    same regression."""
    for path, name in ((_PHILOSOPHER, "philosopher"), (_ROBOPSY, "robopsychologist")):
        instr = _instructions(path)
        # Either "## Outcome" mention OR "✅" mention (both got used in
        # the live audit output).
        assert ("## Outcome" in instr) or ("✅" in instr) or ("Task Completed" in instr), (
            f"{name}'s voice anchor must explicitly call out the "
            f"status-header/checkmark pattern as off-voice. Otherwise "
            f"future templates will re-introduce it."
        )
