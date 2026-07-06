"""Seed-config contract for the Brave-only platform search posture.

Guards the consolidation decision: Brave is the single platform-funded
search provider; Tavily stays defined for tenant BYOK but must never creep
back into platform defaults, fallback chains, required secrets, or the
baseline tool floor.
"""
import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
SEARCH_PROVIDERS = REPO / "imports/packages/platform/system/search_providers.yaml"
SEARCH_MANIFEST = REPO / "imports/packages/mcp_servers/search/manifest.json"
BASELINE_JOB = REPO / "imports/packages/jobs/baseline-search/job.yaml"


def _load_yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_brave_is_platform_default_and_tavily_is_inactive():
    config = _load_yaml(SEARCH_PROVIDERS)
    assert config["defaults"]["search_provider"] == "brave"
    assert config["providers"]["brave"]["is_active"] is True
    assert config["providers"]["brave"]["is_default"] is True
    # Tavily stays defined (tenant BYOK) but must not be platform-active.
    assert config["providers"]["tavily"]["is_active"] is False
    assert config["providers"]["tavily"]["is_default"] is False


def test_platform_fallback_chains_do_not_contain_tavily():
    config = _load_yaml(SEARCH_PROVIDERS)
    assert "tavily" not in config["defaults"]["fallback_chain"]
    for plane, policy in (config.get("plane_policies") or {}).items():
        assert "tavily" not in (policy.get("fallback_chain") or []), (
            f"plane_policies.{plane} still carries tavily in its fallback chain"
        )


def test_search_package_requires_brave_key_only():
    manifest = json.loads(SEARCH_MANIFEST.read_text(encoding="utf-8"))
    assert manifest["required_secrets"] == ["BRAVE_API_KEY"]


def test_baseline_search_floor_is_brave_not_tavily():
    job = _load_yaml(BASELINE_JOB)
    include = job["tool_policy"]["always_include"]
    assert "brave_search" in include
    assert "web_search" in include
    assert "wikipedia_search" in include
    assert "tavily_search" not in include


def test_registry_code_fallback_matches_seeded_default():
    """The in-code last-resort literal must mirror the YAML default — it said
    'tavily' while the YAML default, plane policies, and the MCP web_search
    fallback order were all Brave-first."""
    source = (REPO / "modules/providers/search/registry.py").read_text(encoding="utf-8")
    assert '.get("search_provider", "brave")' in source
    assert '.get("search_provider", "tavily")' not in source
