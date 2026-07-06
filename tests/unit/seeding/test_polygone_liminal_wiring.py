"""Validate the POLYGONE ↔ Liminal MCP wiring.

Pre-2026-05-22 audit, all 9 POLYGONE agents declared ``game.*`` capabilities
but none had a ``tools:`` block referencing the actual Liminal MCP tools.
The capability taxonomy also had no ``game`` category, so the
capability-driven resolver returned empty. Net result: agents claimed they
could drive The Liminal but had no usable toolbelt.

The 2026-05-22 in-stack inspection revealed an additional gap: the
liminal-game manifest.json's 12-tool list is stale documentation. The
running runtime advertises ~232 tools across 39 namespaces, with
**namespaced** names (``session.ConnectAgent``, ``command.Fire``,
``awareness.GetPerception``) — the plain names don't exist in the
catalog, so any agent wiring that uses them resolves to zero tools.

This test suite pins the wiring contract:

1. **Capability taxonomy** has a ``game`` category whose keywords are the
   namespaced tool names that match what the catalog advertises.

2. **Every POLYGONE agent has a ``tools:`` block** containing at least
   the Session-tier Liminal tools (so they can connect and observe).
   All tool names use the ``namespace.ToolName`` form.

3. **Role-appropriate tool tiers**:
     - Commander tier (GRID/EDGE/VOID/VECTOR) must have the action
       surface (command.Fire/SetDestination/SetTarget/etc.).
     - Director tier (APEX/PRISM) must have scope.IssueIntent but should
       NOT have command.* — pilots don't direct, directors don't pilot.
     - Observer tier (VERTEX/SIGNAL/NODE) must have NO command.* and no
       control.UseControlPreset — the spectator can't influence the match.

4. **Ecosystem seed memory mentions liminal-game** — the Unity-MCP memory
   exists; the Liminal-MCP memory parallels it so agents have ambient
   awareness of the tool surface, not just the product narrative.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Set

import pytest
import yaml


_REPO = Path(__file__).resolve().parents[3]
_AGENTS_DIR = _REPO / "imports" / "packages" / "agents"
_POLYGONE_DIR = _REPO / "imports" / "packages" / "platform" / "ecosystems" / "polygone"
_TAXONOMY = _REPO / "imports" / "packages" / "platform" / "system" / "capability_taxonomy.yaml"


# Source of truth for the Liminal tool tiers — using the live, namespaced
# names that the catalog actually advertises. The manifest.json is stale
# documentation; this list is what matches mcp_discovered_tools.tool_name.
_PERCEPTION_TOOLS = frozenset({
    "awareness.GetPerception",
    "body.GetBodyState",
    "body.GetPerception",
    "agent.GetNearbyAgents",
    "scope.GetEventFeed",
})
# The minimal commander action surface — pilot avatars + direct intent.
_ACTION_TOOLS = frozenset({
    "command.SetDestination",
    "command.SetTarget",
    "command.Fire",
    "scope.IssueIntent",
})
# Session lifecycle every agent needs to attach.
_SESSION_TOOLS = frozenset({
    "session.ConnectAgent",
    "session.DisconnectAgent",
    "session.GetSessionLease",
})
_ALL_LIMINAL_TOOLS = _PERCEPTION_TOOLS | _ACTION_TOOLS | _SESSION_TOOLS

# Pilot-tier command tools that distinguish piloting from directing.
# Directors must NOT have these; Observers must NOT have any command.*.
_PILOT_ACTIONS = frozenset({
    "command.SetDestination", "command.SetTarget", "command.Fire",
    "command.SetAimDirection", "command.StopFiring", "command.SetObjective",
})

# Role tiers — kept in one place so the test can enforce the contract.
_COMMANDER_TIER = ("grid", "edge", "void", "vector")
_DIRECTOR_TIER = ("apex", "prism")
_OBSERVER_TIER = ("vertex", "signal", "node")
_ALL_POLYGONE_AGENTS = _COMMANDER_TIER + _DIRECTOR_TIER + _OBSERVER_TIER


def _load_agent(slug: str) -> Dict[str, Any]:
    path = _AGENTS_DIR / slug / "agent.yaml"
    assert path.exists(), f"Missing agent YAML: {path}"
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _agent_tools(slug: str) -> Set[str]:
    data = _load_agent(slug)
    tools = data.get("tools") or []
    return set(tools)


def _load_ecosystem() -> Dict[str, Any]:
    with (_POLYGONE_DIR / "ecosystem.yaml").open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _load_taxonomy() -> Dict[str, Any]:
    with _TAXONOMY.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


# manifest tool inventory is stale (12 plain names vs ~232 namespaced live).
# We keep a curated "expected core" surface — the tools every Director-tier
# agent should reach. The full namespace coverage is too broad to pin per-
# agent without churn; we pin the tier discipline (below) instead.
_CORE_LIMINAL_SURFACE = _ALL_LIMINAL_TOOLS


# ---------------------------------------------------------------------------
# Capability taxonomy
# ---------------------------------------------------------------------------


def test_taxonomy_has_game_category():
    """``game`` must be a top-level key in the taxonomy — otherwise the
    capability-driven tool resolver has no entries to match against and
    every game.* capability declaration is decorative."""
    taxonomy = _load_taxonomy()
    assert "game" in taxonomy, (
        "capability_taxonomy.yaml is missing the `game` top-level category. "
        "POLYGONE agents declare game.* capabilities; without this entry "
        "they don't resolve to any tools."
    )


@pytest.mark.parametrize("subcap", [
    "observation", "perception", "session", "control", "movement",
    "combat", "bot_control", "match_management", "simulation",
    "entity_management",
])
def test_taxonomy_has_game_subcapability(subcap: str):
    """Every game.* subcapability the POLYGONE agents declare must have
    a matching taxonomy entry. Otherwise an agent declaring
    game.<subcap> gets resolved to "no tools" silently."""
    taxonomy = _load_taxonomy()
    game = taxonomy.get("game", {})
    assert subcap in game, (
        f"capability_taxonomy.yaml `game` section is missing `{subcap}`. "
        f"This subcapability is declared by at least one POLYGONE agent."
    )
    entry = game[subcap]
    assert isinstance(entry, dict)
    assert isinstance(entry.get("keywords"), list) and entry["keywords"]


def test_taxonomy_game_keywords_use_namespaced_names():
    """Every keyword that looks like a Liminal tool name must be
    namespaced (contain a dot). The catalog advertises tools as
    ``namespace.ToolName``; plain names like ``Fire`` don't exist and
    would never match. Free-form keywords (single words like ``perception``,
    ``combat``) are allowed for fuzzy capability matching — only
    capitalized identifiers without a namespace prefix are forbidden."""
    taxonomy = _load_taxonomy()
    game = taxonomy.get("game", {})
    plain_camelcase = []
    for subcap, entry in game.items():
        if not isinstance(entry, dict):
            continue
        for kw in entry.get("keywords", []):
            # Heuristic: if it starts with an uppercase letter and has no
            # dot, it's a tool-name shape that should be namespaced.
            if (
                isinstance(kw, str)
                and kw
                and kw[0].isupper()
                and "." not in kw
            ):
                plain_camelcase.append((subcap, kw))
    assert not plain_camelcase, (
        f"Taxonomy keywords reference plain (un-namespaced) tool names: "
        f"{plain_camelcase}. The live runtime uses namespaced names like "
        f"'awareness.GetPerception' — plain names won't match the catalog."
    )


# ---------------------------------------------------------------------------
# Per-agent tools block
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("slug", _ALL_POLYGONE_AGENTS)
def test_polygone_agent_has_tools_block(slug: str):
    """Every POLYGONE agent must have a ``tools:`` list. Capability
    declarations alone don't make tools available — the platform expects
    an explicit allowlist for fine-grained access control."""
    data = _load_agent(slug)
    tools = data.get("tools")
    assert isinstance(tools, list) and tools, (
        f"{slug} has no `tools:` block. Even with game.* capabilities, "
        f"agents need an explicit tool allowlist or they get nothing from "
        f"the liminal-game server."
    )


@pytest.mark.parametrize("slug", _ALL_POLYGONE_AGENTS)
def test_polygone_agent_has_session_tools(slug: str):
    """Every POLYGONE agent — even Observers — must have the Session-tier
    tools (session.ConnectAgent + session.GetSessionLease) so they can
    attach to a running match at all. session.DisconnectAgent is the
    cleanup half of that contract."""
    tools = _agent_tools(slug)
    for required in (
        "session.ConnectAgent", "session.DisconnectAgent", "session.GetSessionLease",
    ):
        assert required in tools, (
            f"{slug} is missing {required!r}. "
            f"Without it the agent can't open or close a Liminal session."
        )


@pytest.mark.parametrize("slug", _ALL_POLYGONE_AGENTS)
def test_polygone_agent_has_perception_tools(slug: str):
    """Every POLYGONE agent must have core Perception. Even action-only
    flows need to read state between calls; even Director-tier needs to
    see the match they're directing."""
    tools = _agent_tools(slug)
    missing = _PERCEPTION_TOOLS - tools
    assert not missing, f"{slug} missing perception tools: {sorted(missing)}"


@pytest.mark.parametrize("slug", _COMMANDER_TIER)
def test_commander_tier_has_full_action_surface(slug: str):
    """Commander-tier agents (GRID/EDGE/VOID/VECTOR) drive simulation
    end-to-end. Anything less than the full action surface (movement +
    combat + intent) means they can't run a full Holodeck scenario."""
    tools = _agent_tools(slug)
    missing = _ACTION_TOOLS - tools
    assert not missing, (
        f"{slug} is a Commander-tier agent missing action tools: "
        f"{sorted(missing)}. Commanders need the full surface."
    )
    assert "control.UseControlPreset" in tools, (
        f"{slug}: Commander needs control.UseControlPreset to switch control schemes."
    )


@pytest.mark.parametrize("slug", _DIRECTOR_TIER)
def test_director_tier_has_intent_not_pilot(slug: str):
    """Director-tier (APEX/PRISM) directs via scope.IssueIntent but does
    NOT fly avatars directly. Keeping command.* off these agents is a
    role-discipline contract — directors describe outcomes, commanders
    execute them."""
    tools = _agent_tools(slug)
    assert "scope.IssueIntent" in tools, (
        f"{slug}: Director needs scope.IssueIntent for strategic direction."
    )
    leaked = _PILOT_ACTIONS & tools
    assert not leaked, (
        f"{slug} is a Director-tier agent but has pilot actions: "
        f"{sorted(leaked)}. Directors direct; commanders pilot."
    )


@pytest.mark.parametrize("slug", _OBSERVER_TIER)
def test_observer_tier_has_no_action_tools(slug: str):
    """Observer-tier (VERTEX/SIGNAL/NODE) is read-only by design. Any
    command.* tool here is a safety violation — the spectator must not
    be able to influence the match they're watching."""
    tools = _agent_tools(slug)
    command_tools = {t for t in tools if t.startswith("command.")}
    assert not command_tools, (
        f"{slug} is an Observer-tier agent but has command.* tools: "
        f"{sorted(command_tools)}. Observers must stay read-only."
    )
    # Observers don't need control.UseControlPreset either — they don't switch presets.
    assert "control.UseControlPreset" not in tools, (
        f"{slug}: Observer-tier shouldn't claim control.UseControlPreset."
    )


# ---------------------------------------------------------------------------
# Surface coverage
# ---------------------------------------------------------------------------


def test_core_liminal_surface_claimed_by_at_least_one_agent():
    """Every tool in the curated _CORE_LIMINAL_SURFACE (Session +
    Perception + Action) must be claimed by at least one agent. We don't
    pin the full 232-tool surface — that's too volatile and not every tool
    needs an owner — but the core 12 must be reachable somewhere."""
    union: Set[str] = set()
    for slug in _ALL_POLYGONE_AGENTS:
        union |= _agent_tools(slug)
    unclaimed = _CORE_LIMINAL_SURFACE - union
    assert not unclaimed, (
        f"Core Liminal tools not claimed by any POLYGONE agent: "
        f"{sorted(unclaimed)}. These are the Session + Perception + Action "
        f"baseline the studio needs to be functional."
    )


def test_polygone_agent_tools_are_namespaced():
    """All Liminal-shaped tool names in any POLYGONE agent must be
    namespaced (contain a dot). Plain names like 'Fire' or 'GetPerception'
    don't exist in the catalog and would resolve to nothing.

    Heuristic: we look at every tool whose name starts with an uppercase
    letter (i.e. matches the ToolName / CamelCase shape used by Liminal,
    distinguishing it from the snake_case platform tools).
    """
    bad_per_agent: Dict[str, List[str]] = {}
    for slug in _ALL_POLYGONE_AGENTS:
        plain = [
            t for t in _agent_tools(slug)
            if t and t[0].isupper() and "." not in t
        ]
        if plain:
            bad_per_agent[slug] = sorted(plain)
    assert not bad_per_agent, (
        f"POLYGONE agents reference plain (un-namespaced) Liminal tool "
        f"names: {bad_per_agent}. Use the 'namespace.ToolName' form that "
        f"matches the live catalog (e.g. 'awareness.GetPerception')."
    )


# ---------------------------------------------------------------------------
# Ecosystem seed memory
# ---------------------------------------------------------------------------


def test_ecosystem_seed_memory_mentions_liminal_mcp_tool_surface():
    """An agent that only ever sees the persona/instructions blob doesn't
    learn the *tool inventory* from those — it learns it from seed
    memories. Unity-MCP has one; Liminal-MCP must too, or agents won't
    have ambient awareness of how to invoke the toolbelt. The references
    must use the namespaced names that match the catalog."""
    eco = _load_ecosystem()
    seed = (eco.get("seed_memories") or {}).get("ecosystem") or []
    assert seed, "ecosystem.yaml has no seed_memories.ecosystem entries"
    blob = "\n".join(m.get("content", "") for m in seed if isinstance(m, dict))
    # The memory should name the server and at least one namespaced tool
    # from each tier so RAG snippets stay useful and don't teach the model
    # to call non-existent plain names.
    for marker in (
        "liminal-game",
        "session.ConnectAgent",
        "awareness.GetPerception",
        "scope.IssueIntent",
        "command.",
    ):
        assert marker in blob, (
            f"Liminal seed memory is missing reference to {marker!r}. "
            f"The whole point of the memory is to put the tool surface in "
            f"the agent's ambient context with namespaced names."
        )


def test_ecosystem_seed_memory_distinguishes_tiers():
    """The memory should name the Director / Commander / Observer tiers
    so the agent knows which subset of tools its role implies — without
    this the agent guesses, and either over-uses or under-uses the
    surface."""
    eco = _load_ecosystem()
    seed = (eco.get("seed_memories") or {}).get("ecosystem") or []
    blob = "\n".join(m.get("content", "") for m in seed if isinstance(m, dict))
    for tier in ("Director", "Commander", "Observer"):
        assert tier in blob, (
            f"Liminal seed memory doesn't reference the {tier!r} tier. "
            f"Agents need this to map their persona to a tool subset."
        )
