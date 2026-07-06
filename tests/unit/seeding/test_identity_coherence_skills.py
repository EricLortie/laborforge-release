"""Validate the agent-identity-coherence skill YAMLs.

We check:

1. Each skill YAML parses and has the required fields the skill loader
   expects (slug, name, prompt_template, input_schema, etc.).
2. The skills reference MCP tools that actually exist in the platform —
   no typos in `survey_identity_coherence`, no stale tool names. A
   skill that references a phantom tool is a broken playbook.
3. The skills are listed in the operations/index.json so the importer
   picks them up.
4. The Auditor agent.yaml's tool list includes the new coherence tools.

Source-level validation is the right level here — these are static
data files and we want the seed import to find them and have them
work. Behavioral tests would need the full skill execution path,
which is overkill for "the YAML is well-formed."
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Set

import pytest
import yaml


# The three new skills.
_SKILL_SLUGS = (
    "audit-agent-identity-coherence",
    "investigate-misaligned-agent",
    "triage-post-reset-agent-coherence",
)

# The two new MCP tools they should reference.
_NEW_MCP_TOOLS = (
    "survey_identity_coherence",
    "explain_identity_divergence",
)

# Repo paths.
_REPO = Path(__file__).resolve().parents[3]
_SKILLS_DIR = _REPO / "imports" / "packages" / "platform" / "system" / "skills" / "operations"
_INDEX = _SKILLS_DIR / "index.json"
_AUDITOR_YAML = _REPO / "imports" / "packages" / "agents" / "auditor" / "agent.yaml"
_COHERENCE_TOOLS_SOURCE = (
    _REPO / "modules" / "mcp_servers" / "admin" / "tools" / "identity_coherence_tools.py"
)


# ---------------------------------------------------------------------------
# Per-skill YAML shape
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("slug", _SKILL_SLUGS)
def test_skill_yaml_parses(slug: str):
    path = _SKILLS_DIR / f"{slug}.yaml"
    assert path.exists(), f"Missing skill YAML: {path}"
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    assert isinstance(data, dict)
    # Required top-level fields the skill loader checks.
    for key in ("slug", "name", "description", "category", "visibility",
                "prompt_template", "required_tools", "input_schema",
                "output_schema"):
        assert key in data, f"{slug}: missing required field {key!r}"
    assert data["slug"] == slug
    assert data["category"] == "operations"
    assert data["visibility"] == "system"
    assert isinstance(data["required_tools"], list) and data["required_tools"]
    assert isinstance(data["prompt_template"], str) and len(data["prompt_template"]) > 200


@pytest.mark.parametrize("slug", _SKILL_SLUGS)
def test_skill_input_schema_is_valid_json_schema_shape(slug: str):
    path = _SKILLS_DIR / f"{slug}.yaml"
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    schema = data["input_schema"]
    assert isinstance(schema, dict)
    assert schema.get("type") == "object"
    assert isinstance(schema.get("properties", {}), dict)
    # Each declared property must have a type (very lightweight check).
    for prop_name, prop_def in schema["properties"].items():
        assert isinstance(prop_def, dict), f"{slug}: property {prop_name} must be a dict"
        assert "type" in prop_def, f"{slug}: property {prop_name} missing type"


# ---------------------------------------------------------------------------
# Tool references must point at real MCP tools
# ---------------------------------------------------------------------------


def _coherence_tool_names_from_source() -> Set[str]:
    """Parse identity_coherence_tools.py for ``name="..."`` strings in
    the @mcp_tool decorators. This is the authoritative list of new
    tools — if a skill references a different name, it's a typo."""
    source = _COHERENCE_TOOLS_SOURCE.read_text(encoding="utf-8")
    import re
    return set(re.findall(r'name="([a-zA-Z_]+)"', source))


def test_new_mcp_tools_are_defined_in_source():
    names = _coherence_tool_names_from_source()
    for tool in _NEW_MCP_TOOLS:
        assert tool in names, (
            f"MCP tool {tool!r} not found in identity_coherence_tools.py "
            f"— tools defined: {sorted(names)}. Either the tool was "
            f"renamed (update the skills) or the source file was edited."
        )


@pytest.mark.parametrize("slug", _SKILL_SLUGS)
def test_skill_references_at_least_one_new_coherence_tool(slug: str):
    """Every coherence skill must reference at least one of the new MCP
    tools we just added — otherwise the skill isn't actually using
    the new capability."""
    path = _SKILLS_DIR / f"{slug}.yaml"
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    required = set(data["required_tools"])
    assert required & set(_NEW_MCP_TOOLS), (
        f"{slug}: required_tools doesn't reference either of the new "
        f"coherence MCP tools ({_NEW_MCP_TOOLS}). The skill exists to "
        f"compose those tools — if it doesn't use them it's mis-scoped."
    )


# ---------------------------------------------------------------------------
# Skills must be registered in the operations index
# ---------------------------------------------------------------------------


def test_index_lists_all_new_skills():
    with _INDEX.open("r", encoding="utf-8") as f:
        index = json.load(f)
    listed_slugs = {entry["slug"] for entry in index["skills"]}
    for slug in _SKILL_SLUGS:
        assert slug in listed_slugs, (
            f"Skill {slug!r} not listed in {_INDEX.name}. The importer "
            f"reads this index to discover skills — unlisted skills are "
            f"silently skipped."
        )


def test_index_skill_count_matches_listings():
    with _INDEX.open("r", encoding="utf-8") as f:
        index = json.load(f)
    assert index["skill_count"] == len(index["skills"])


def test_index_entries_point_at_existing_config_files():
    with _INDEX.open("r", encoding="utf-8") as f:
        index = json.load(f)
    for entry in index["skills"]:
        if entry["slug"] in _SKILL_SLUGS:
            path = _SKILLS_DIR / entry["config_file"]
            assert path.exists(), (
                f"Index entry for {entry['slug']!r} points at "
                f"{entry['config_file']!r} which doesn't exist."
            )


# ---------------------------------------------------------------------------
# Auditor must be wired to use the new tools
# ---------------------------------------------------------------------------


def test_auditor_yaml_lists_new_coherence_tools():
    """The Auditor's tool list must include the two new MCP tools.
    Without this, the Auditor agent can't invoke them even though
    the skills reference them."""
    with _AUDITOR_YAML.open("r", encoding="utf-8") as f:
        agent = yaml.safe_load(f)
    tools = set(agent.get("tools", []))
    for tool in _NEW_MCP_TOOLS:
        assert tool in tools, (
            f"Auditor.tools missing {tool!r}. Skills can reference the "
            f"tool but the Auditor won't be able to call it directly."
        )


def test_auditor_instructions_reference_coherence_skills():
    """The Auditor's instructions section must mention the new
    coherence skills by name. Without this, the agent has no
    awareness that the playbooks exist."""
    with _AUDITOR_YAML.open("r", encoding="utf-8") as f:
        agent = yaml.safe_load(f)
    instructions = agent.get("instructions", "")
    for slug in _SKILL_SLUGS:
        assert slug in instructions, (
            f"Auditor.instructions doesn't mention skill {slug!r}. "
            f"The agent needs to know the playbook exists to use it."
        )
