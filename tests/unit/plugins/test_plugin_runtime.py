"""Unit tests for the tenant plugin runtime (Phase 2).

Covers the pure runtime helpers and the LocalSandboxExecutor's isolation
guarantees (env scrub, timeout, no host-app import). The full DB-backed
PluginRuntime.invoke round-trip is exercised in the container (needs an approved
TenantPlugin row). See docs/plans/TENANT_PLUGIN_SYSTEM.md §2.
"""
import asyncio
import os

import pytest

from modules.services.plugin_runtime import (
    _OK,
    _ERR,
    _build_script,
    _parse_stdout,
    _select_executor,
    _validate_output,
)


# --- pure helpers ---------------------------------------------------------

def test_build_script_embeds_input_and_harness():
    s = _build_script("def f(x):\n    return {'y': x}\n", "f", {"x": 3}, block_network=True)
    assert "def f(x):" in s
    assert "__lf_no_net" in s            # network block installed
    assert "f(**__lf_input)" in s        # entry point called with the typed input
    assert _OK in s


def test_build_script_no_netblock_when_egress_allowed():
    s = _build_script("def f():\n    return 1\n", "f", {}, block_network=False)
    assert "__lf_no_net" not in s


def test_build_script_preserves_future_import_position():
    # __future__ must remain the first statement -> harness is appended, not prepended.
    src = "from __future__ import annotations\ndef f():\n    return 1\n"
    s = _build_script(src, "f", {}, block_network=True)
    assert s.startswith("from __future__ import annotations")


def test_parse_stdout_ok():
    out, err = _parse_stdout(f'noise\n{_OK}{{"a": 1}}\nmore\n')
    assert out == {"a": 1} and err is None


def test_parse_stdout_err():
    out, err = _parse_stdout(f'{_ERR}{{"error": "boom"}}\n')
    assert out is None and "boom" in err


def test_parse_stdout_none():
    out, err = _parse_stdout("just logs, no sentinel\n")
    assert out is None and err


def test_validate_output_required_keys():
    schema = {"type": "object", "required": ["biif_score"]}
    ok, _ = _validate_output({"biif_score": 1}, schema)
    assert ok
    bad_ok, bad_err = _validate_output({"nope": 1}, schema)
    assert not bad_ok and bad_err


def test_validate_output_no_schema_passes():
    ok, err = _validate_output({"anything": True}, None)
    assert ok and err is None


def test_select_executor_local_by_default(monkeypatch):
    monkeypatch.delenv("E2B_API_KEY", raising=False)
    _, name = _select_executor()
    assert name == "local_sandbox"


def test_select_executor_prefer_local_even_with_key(monkeypatch):
    monkeypatch.setenv("E2B_API_KEY", "x")
    _, name = _select_executor(prefer="local")
    assert name == "local_sandbox"


# --- LocalSandboxExecutor isolation (POSIX) -------------------------------

@pytest.mark.skipif(not hasattr(os, "setsid"), reason="POSIX sandbox only")
class TestLocalSandboxIsolation:
    def _run(self, cmd, t=10):
        from modules.mcp_servers.terminal.executors.base import ExecutionRequest
        from modules.mcp_servers.terminal.executors.local_sandbox import LocalSandboxExecutor

        return asyncio.run(LocalSandboxExecutor().execute(ExecutionRequest(command=cmd, timeout_seconds=t)))

    def test_environment_is_scrubbed(self, monkeypatch):
        monkeypatch.setenv("SEKRIT_TOKEN", "supersecret")
        r = self._run("import os; print('V=' + repr(os.environ.get('SEKRIT_TOKEN')))")
        assert r.success
        assert "V=None" in r.stdout          # secret not reachable in the sandbox

    def test_wall_clock_timeout(self):
        r = self._run("while True:\n    pass\n", t=2)
        assert not r.success
        assert r.status.value == "timeout"

    def test_cannot_import_host_app(self):
        r = self._run("import modules.database")
        assert not r.success
        assert "No module named 'modules'" in r.stderr

    def test_happy_compute(self):
        r = self._run("print('hello ' + str(6 * 7))")
        assert r.success and "hello 42" in r.stdout


# --- skill backend (Phase 3) ---------------------------------------------

def test_skill_backend_rejects_malformed_spec():
    """A skill backend must be 'plugin:<slug>.<entry_point>'."""
    from modules.models import Skill
    from modules.services.skill_execution_service import SkillExecutionService

    svc = SkillExecutionService(None, 1)
    skill = Skill(slug="x", name="X", prompt_template="", backend="plugin:missing_dot")
    with pytest.raises(ValueError):
        asyncio.run(svc._execute_via_plugin(skill, {}))
