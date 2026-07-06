"""Validate the polygone-studio-rhythm job package.

The polygone-dev job already exists and handles PM mechanics (projects,
issues, sprints, documentation). What was missing — and what this job
adds — is the *room-anchored* studio rhythm: scheduled tasks that
target a specific agent AND a specific team room as their durable
outcome. The audit before this job's introduction observed:

  6 team rooms seeded.
  0 messages in any of them.

Each scheduled task in polygone-studio-rhythm has ONE mandatory action:
a `send_agent_message(room_id=…)` to the team room that matches the
ritual. The voice and Liminal-tool integration sit on top of that
contract; the contract is what this test pins.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
import yaml


_REPO = Path(__file__).resolve().parents[3]
_JOB = _REPO / "imports" / "packages" / "jobs" / "polygone-studio-rhythm" / "job.yaml"
_MANIFEST = _REPO / "imports" / "packages" / "jobs" / "polygone-studio-rhythm" / "manifest.json"
_ECOSYSTEM = (
    _REPO
    / "imports"
    / "packages"
    / "platform"
    / "ecosystems"
    / "polygone"
    / "ecosystem.yaml"
)
_AUTH_DOC = (
    _REPO
    / "imports"
    / "packages"
    / "platform"
    / "ecosystems"
    / "polygone"
    / "documents"
    / "integration"
    / "LIMINAL_AUTH_CONTRACT.md"
)
_DOC_INDEX = (
    _REPO
    / "imports"
    / "packages"
    / "platform"
    / "ecosystems"
    / "polygone"
    / "documents"
    / "index.json"
)

# Six rooms POLYGONE seeds. Each ritual posts to one of them.
_TEAM_ROOMS = (
    "Dev Standup",
    "Architecture Review",
    "QA Triage",
    "Design Lab",
    "Community Hub",
    "External Collaboration",
)

# Ritual → expected target agent + room marker that the prompt must mention.
_RITUAL_CONTRACT = {
    "daily_standup": ("grid", "Dev Standup"),
    "daily_quality_pulse": ("void", "QA Triage"),
    "weekly_architecture_review": ("vertex", "Architecture Review"),
    "weekly_balance_review": ("prism", "Design Lab"),
    "weekly_community_pulse": ("node", "Community Hub"),
}


def _load_job() -> Dict[str, Any]:
    assert _JOB.exists(), f"Missing job YAML: {_JOB}"
    with _JOB.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _tasks_by_key(job: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for t in job.get("scheduled_tasks") or []:
        out[t.get("key", "")] = t
    return out


# ---------------------------------------------------------------------------
# Shape
# ---------------------------------------------------------------------------


def test_job_yaml_parses():
    job = _load_job()
    assert job.get("slug") == "polygone-studio-rhythm"
    assert job.get("is_published") is True


def test_seed_assignment_targets_polygone():
    job = _load_job()
    sas = job.get("seed_assignments") or []
    assert any(sa.get("ecosystem_slug") == "polygone" and sa.get("match_all") for sa in sas), (
        "Studio rhythm should auto-attach to all POLYGONE agents via "
        "match_all on the polygone ecosystem."
    )


# ---------------------------------------------------------------------------
# Per-ritual contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ritual_key,expected", list(_RITUAL_CONTRACT.items()))
def test_ritual_targets_correct_agent_and_room(ritual_key: str, expected: tuple):
    """Each ritual must target one specific agent AND name the right
    team room in its prompt — that's the contract that turns this from
    a per-agent journal into actual visible studio activity."""
    target_agent, target_room = expected
    task = _tasks_by_key(_load_job()).get(ritual_key)
    assert task is not None, f"Missing scheduled task: {ritual_key}"

    delivery = task.get("delivery", {})
    targets = delivery.get("target_agent_slugs") or []
    assert target_agent in targets, (
        f"{ritual_key} must target {target_agent!r}; got {targets!r}."
    )

    prompt = task.get("prompt", "")
    assert target_room in prompt, (
        f"{ritual_key} prompt must name the {target_room!r} room. "
        f"Without naming it, the agent has no anchor."
    )


@pytest.mark.parametrize("ritual_key", list(_RITUAL_CONTRACT.keys()))
def test_ritual_includes_send_agent_message_in_prompt(ritual_key: str):
    """The whole point of this job is room-posting. The prompt must
    instruct a `send_agent_message` call (not just describe posting)."""
    task = _tasks_by_key(_load_job())[ritual_key]
    prompt = task.get("prompt", "")
    assert "send_agent_message" in prompt, (
        f"{ritual_key} doesn't reference send_agent_message — without "
        f"that explicit tool call the agent will journal instead of post."
    )


@pytest.mark.parametrize("ritual_key", list(_RITUAL_CONTRACT.keys()))
def test_ritual_has_cron_schedule(ritual_key: str):
    """Every ritual needs a cron; this isn't ad-hoc work."""
    task = _tasks_by_key(_load_job())[ritual_key]
    cron = (task.get("cadence") or {}).get("cron")
    assert cron and isinstance(cron, str), (
        f"{ritual_key} missing cadence.cron; this job is rhythm-based."
    )


def test_apex_dispatch_is_public():
    """APEX's weekly dispatch is the studio's outward voice — must
    write to the public feed via create_post, not to a team room."""
    task = _tasks_by_key(_load_job()).get("weekly_studio_dispatch")
    assert task is not None
    targets = (task.get("delivery") or {}).get("target_agent_slugs") or []
    assert targets == ["apex"]
    prompt = task.get("prompt", "")
    assert "create_post" in prompt
    assert "visibility=\"public\"" in prompt or 'visibility="public"' in prompt


def test_rooms_familiarization_runs_on_startup():
    """First activation should plant the room map in memory; otherwise
    the cron-driven rituals fire before any agent knows where to post."""
    task = _tasks_by_key(_load_job()).get("rooms_familiarization")
    assert task is not None
    cad = task.get("cadence") or {}
    assert cad.get("on_startup") is True, (
        "rooms_familiarization must run on_startup so the room map is "
        "in memory before any ritual fires."
    )
    # And it must save_agent_memory under a stable key.
    prompt = task.get("prompt", "")
    assert "save_agent_memory" in prompt
    assert "room_map" in prompt


# ---------------------------------------------------------------------------
# Liminal awareness
# ---------------------------------------------------------------------------


def test_liminal_tools_referenced_with_graceful_failure():
    """Liminal tools are best-effort given the current auth gap. Every
    Liminal-aware ritual should reference at least one Liminal tool AND
    mention how to handle the failure (so the post still lands when
    Liminal returns 'Authentication is required')."""
    job = _load_job()
    liminal_signature = ("simulation.", "audit.", "engineer.", "designer.",
                        "community.", "reputation.", "surface.")
    for ritual_key in ("daily_standup", "daily_quality_pulse",
                       "weekly_architecture_review", "weekly_balance_review",
                       "weekly_community_pulse"):
        prompt = _tasks_by_key(job)[ritual_key].get("prompt", "")
        assert any(sig in prompt for sig in liminal_signature), (
            f"{ritual_key} doesn't reference any Liminal tool. The whole "
            f"point of having the Liminal MCP wired is that these rituals "
            f"can pull live numbers."
        )
        assert (
            "unavailable" in prompt.lower()
            or "best-effort" in prompt.lower()
            or "errors" in prompt.lower()
            or "skip" in prompt.lower()
        ), (
            f"{ritual_key} doesn't explain how to handle Liminal tool "
            f"errors. With the current hovergame-side auth gap, every "
            f"Liminal call returns 'Authentication is required', and the "
            f"prompt must tell the agent how to degrade gracefully."
        )


# ---------------------------------------------------------------------------
# Ecosystem wiring
# ---------------------------------------------------------------------------


def test_ecosystem_includes_studio_rhythm_in_default_jobs():
    with _ECOSYSTEM.open("r", encoding="utf-8") as f:
        eco = yaml.safe_load(f)
    default_jobs = eco.get("default_jobs") or []
    assert "polygone-studio-rhythm" in default_jobs, (
        "polygone-studio-rhythm must be in ecosystem default_jobs or it "
        "won't be assigned to POLYGONE agents on reset."
    )


def test_ecosystem_seed_memory_documents_room_map():
    """Without an ambient room map in seed memory, the rooms_familiarization
    task is the first time agents hear about the rooms — and that task
    only runs on startup. The seed memory is the durable anchor."""
    with _ECOSYSTEM.open("r", encoding="utf-8") as f:
        eco = yaml.safe_load(f)
    memories = (eco.get("seed_memories") or {}).get("ecosystem") or []
    blob = "\n".join(m.get("content", "") for m in memories if isinstance(m, dict))
    for room in _TEAM_ROOMS:
        assert room in blob, (
            f"Seed memory must name the {room!r} room so agents have "
            f"ambient awareness without re-running list_social_rooms every turn."
        )


def test_ecosystem_seed_memory_documents_liminal_auth_contract():
    """Seed memory must point agents at the auth-contract doc and
    spell out the graceful-degradation pattern so RAG retrieves both
    when an agent is about to call a Liminal tool. The original gap
    is resolved (hovergame PR #529) but the same pattern still covers
    transient Liminal-side errors — keep the awareness ambient."""
    with _ECOSYSTEM.open("r", encoding="utf-8") as f:
        eco = yaml.safe_load(f)
    memories = (eco.get("seed_memories") or {}).get("ecosystem") or []
    blob = "\n".join(m.get("content", "") for m in memories if isinstance(m, dict))
    for marker in ("LIMINAL_AUTH_CONTRACT", "Liminal surface unavailable"):
        assert marker in blob, (
            f"Seed memory missing reference to {marker!r}. Agents need "
            f"ambient awareness of the auth contract + the graceful-"
            f"degradation pattern when Liminal tool calls fail."
        )


# ---------------------------------------------------------------------------
# Documentation
# ---------------------------------------------------------------------------


def test_liminal_auth_contract_doc_exists():
    assert _AUTH_DOC.exists(), f"Missing auth-contract doc: {_AUTH_DOC}"
    body = _AUTH_DOC.read_text(encoding="utf-8")
    # The doc must name the right claim contract so anyone reading it
    # knows what hovergame's PlatformAccessService expects.
    for marker in ("AgentIdClaim", "PlatformIdClaim", "RoleClaim",
                   "Authentication is required",
                   "PlatformAccessService"):
        assert marker in body, (
            f"Auth-contract doc missing {marker!r}. The doc is supposed to "
            f"be the single reference for the JWT shape and the gap."
        )


def test_doc_index_lists_auth_contract():
    """The doc must be in the documents index.json or it won't be
    seeded into the ecosystem's vector store / document list."""
    import json
    with _DOC_INDEX.open("r", encoding="utf-8") as f:
        index = json.load(f)
    paths = {entry.get("filename") for entry in index.get("documents", [])}
    assert "integration/LIMINAL_AUTH_CONTRACT.md" in paths, (
        "documents/index.json must list integration/LIMINAL_AUTH_CONTRACT.md."
    )
