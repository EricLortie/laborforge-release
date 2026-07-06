from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.unit
def test_toolbox_agent_seed_is_narrow_and_uses_lightweight_platform_model():
    agent_path = ROOT / "imports" / "packages" / "agents" / "toolbox" / "agent.yaml"
    manifest_path = ROOT / "imports" / "packages" / "agents" / "toolbox" / "manifest.json"
    ecosystem_path = ROOT / "imports" / "packages" / "platform" / "ecosystems" / "admin" / "ecosystem.yaml"
    agent = yaml.safe_load(agent_path.read_text())
    manifest = yaml.safe_load(manifest_path.read_text())
    ecosystem = yaml.safe_load(ecosystem_path.read_text())

    assert agent["slug"] == "toolbox"
    assert agent["is_platform_agent"] is True
    assert agent["ecosystem_name"] == "admin"
    assert "consult_toolbox" in agent["tools"]
    assert "search_available_tools" in agent["tools"]
    assert agent["provider"] == "openrouter"
    assert agent["model"] == "deepseek/deepseek-v4-flash"
    assert len(agent["tools"]) <= 8
    assert agent["settings"]["tool_preferences"]["skip_ecosystem_default_tools"] is True
    assert agent["settings"]["tool_preferences"]["skip_ecosystem_default_jobs"] is True
    assert agent["settings"]["tool_preferences"]["skip_inherited_jobs"] is True
    assert agent["settings"]["tool_preferences"]["skip_ambient_tool_injections"] is True
    assert agent["avatar_enabled"] is True
    assert agent["avatar_config"]["avatar_type"] == "visualizer"
    assert agent["avatar_config"]["visualizer_type"] == "neural"
    assert manifest["package_type"] == "agent"
    assert manifest["agent_slug"] == "toolbox"
    assert manifest["target_ecosystem"] == "admin"
    assert manifest["default_provider"] == agent["provider"]
    assert manifest["default_model"] == agent["model"]
    assert "toolbox" in ecosystem["agent_packages"]


@pytest.mark.unit
def test_toolbox_job_seed_assigns_only_toolbox_agent():
    job_path = ROOT / "imports" / "packages" / "jobs" / "toolbox-discovery" / "job.yaml"
    manifest_path = ROOT / "imports" / "packages" / "jobs" / "toolbox-discovery" / "manifest.json"
    job = yaml.safe_load(job_path.read_text())
    manifest = yaml.safe_load(manifest_path.read_text())

    assert job["slug"] == "toolbox-discovery"
    assert job["tool_policy"]["fallback_to_all"] is False
    assert "consult_toolbox" in job["tool_policy"]["always_include"]
    assert "search_available_tools" in job["tool_policy"]["always_include"]
    assert job["seed_assignments"] == [{"ecosystem_slug": "admin", "agent_slug": "toolbox"}]
    assert manifest["package_type"] == "job"
    assert manifest["job_slug"] == "toolbox-discovery"
    assert manifest["target_ecosystems"] == ["admin"]


@pytest.mark.unit
def test_system_full_access_installs_into_admin_for_admin_agent():
    job_path = ROOT / "imports" / "packages" / "jobs" / "system-full-access" / "job.yaml"
    manifest_path = ROOT / "imports" / "packages" / "jobs" / "system-full-access" / "manifest.json"
    job = yaml.safe_load(job_path.read_text())
    manifest = yaml.safe_load(manifest_path.read_text())

    assert job["tool_policy"]["fallback_to_all"] is True
    assert job["seed_installs"] == ["admin"]
    assert job["seed_assignments"] == [{"ecosystem_slug": "admin", "agent_slug": "admin"}]
    assert manifest["target_ecosystems"] == ["admin"]
