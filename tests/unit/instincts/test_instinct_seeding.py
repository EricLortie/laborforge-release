"""Seeding-presence tests: the Instinct roster packages exist, are correctly
marked, and are registered in the admin ecosystem so they actually seed."""

import os

import yaml

from modules.services.instinct_contracts import INSTINCT_CONTRACTS

ROSTER = [
    "gonogo", "gatekeeper", "onvoice", "shipit", "router",
    "loveit", "tldr", "sentiment", "duplicate", "grounded",
]

# tests/unit/instincts/ -> repo root is three levels up.
_REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, os.pardir)
)
_AGENTS = os.path.join(_REPO_ROOT, "imports", "packages", "agents")
_ADMIN_ECO = os.path.join(
    _REPO_ROOT, "imports", "packages", "platform", "ecosystems", "admin", "ecosystem.yaml"
)


def _load_agent(slug):
    with open(os.path.join(_AGENTS, slug, "agent.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_each_roster_package_is_a_marked_reflex_instinct():
    for slug in ROSTER:
        a = _load_agent(slug)
        assert a["slug"] == slug
        assert a["is_platform_agent"] is True
        assert a["ecosystem_name"] == "admin"
        assert "instinct" in a["tags"]
        assert a["response_format"] == "json"
        assert a.get("tools") == []
        inst = a["settings"]["instinct"]
        assert inst["kind"] in INSTINCT_CONTRACTS, f"{slug}: kind not in registry"
        assert inst["reflex"] is True
        # No hardcoded model — packages inherit the cascade.
        assert "model_config" not in a.get("settings", {})


def test_roster_registered_in_admin_ecosystem():
    eco = yaml.safe_load(open(_ADMIN_ECO, encoding="utf-8"))
    registered = eco.get("agent_packages", [])
    for slug in ROSTER:
        assert slug in registered, f"{slug} not registered in admin agent_packages"


def test_bot_is_the_capable_end_instinct():
    bot = _load_agent("bot")
    assert "instinct" in bot["tags"]
    assert bot["settings"]["instinct"] == {"kind": "bot", "reflex": False}


def test_manifest_matches_agent_for_each_package():
    import json
    for slug in ROSTER:
        with open(os.path.join(_AGENTS, slug, "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
        assert m["agent_slug"] == slug
        assert m["package_id"] == slug
        assert m["is_platform_agent"] is True
        assert m["target_ecosystem"] == "admin"
