"""Unit tests for scripts/maintenance/check_direct_orm_writes.py.

The analyzer is a CI guardrail; if its allow-list logic drifts, real
regressions will land silently. These tests pin the contract by writing
toy snippets to a tmp directory and confirming the analyzer reports
(or skips) them as expected.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


# The analyzer lives outside the package import path; load it directly.
_HERE = Path(__file__).resolve()
_REPO_ROOT = _HERE.parents[3]
_ANALYZER_PATH = _REPO_ROOT / "scripts" / "maintenance" / "check_direct_orm_writes.py"


def _load_analyzer():
    spec = importlib.util.spec_from_file_location("check_direct_orm_writes", _ANALYZER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def analyzer():
    return _load_analyzer()


@pytest.fixture
def fake_repo(tmp_path):
    """Build a minimal fake repo with a few files in it.

    Layout:
      tmp_path/
        modules/api/agents.py             <- offender candidate
        modules/services/entity_management/agent_service.py  <- allowlisted
        tests/test_thing.py               <- allowlisted
        scripts/oneoff.py                 <- allowlisted
        modules/yaml_seeder.py            <- per-file partial allowlist
        modules/services/package_apply_service.py  <- per-file partial allowlist
    """
    (tmp_path / "modules" / "api").mkdir(parents=True)
    (tmp_path / "modules" / "services" / "entity_management").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "scripts").mkdir()
    return tmp_path


def _write(path: Path, contents: str) -> None:
    path.write_text(contents, encoding="utf-8")


class TestForbiddenPatterns:
    def test_flags_direct_db_add_of_agent_in_api_file(self, analyzer, fake_repo):
        offender = fake_repo / "modules" / "api" / "agents.py"
        _write(offender, "def f(db):\n    db.add(Agent(name='x'))\n")
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        assert len(result.findings) == 1
        assert result.findings[0].entity == "Agent"
        assert result.findings[0].sink == "db.add"

    def test_flags_session_dot_add(self, analyzer, fake_repo):
        offender = fake_repo / "modules" / "api" / "agents.py"
        _write(offender, "def f(session):\n    session.add(LangGraphWorkflow(name='x'))\n")
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        assert len(result.findings) == 1
        assert result.findings[0].entity == "LangGraphWorkflow"
        assert result.findings[0].sink == "session.add"

    def test_flags_self_dot_db_add(self, analyzer, fake_repo):
        # The receiver chain `self.db.add(...)` must still be caught.
        offender = fake_repo / "modules" / "api" / "agents.py"
        _write(offender, "class C:\n    def f(self):\n        self.db.add(Ecosystem(name='x'))\n")
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        assert len(result.findings) == 1
        assert result.findings[0].entity == "Ecosystem"
        assert result.findings[0].sink == "self.db.add"

    def test_flags_two_step_ecosystem_ctor(self, analyzer, fake_repo):
        offender = fake_repo / "modules" / "api" / "agents.py"
        _write(
            offender,
            "def f(db):\n"
            "    eco = Ecosystem(name='x', slug='y')\n"
            "    db.add(eco)\n",
        )
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        assert len(result.findings) == 1
        assert result.findings[0].entity == "Ecosystem"
        assert result.findings[0].sink == "db.add"

    def test_flags_every_watched_entity(self, analyzer, fake_repo):
        offender = fake_repo / "modules" / "api" / "agents.py"
        # Hit each entity at least once -- if WATCHED_ENTITIES drifts,
        # this test surfaces the gap.
        watched = sorted(analyzer.WATCHED_ENTITIES)
        body = "\n".join(f"    db.add({e}(slug='x'))" for e in watched)
        _write(offender, f"def f(db):\n{body}\n")
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        entities = sorted(f.entity for f in result.findings)
        assert entities == watched


class TestAllowedPatterns:
    def test_entity_management_service_writes_are_allowed(self, analyzer, fake_repo):
        # Same shape as the offender test, but inside the services dir.
        path = (
            fake_repo / "modules" / "services" / "entity_management" / "agent_service.py"
        )
        _write(path, "def f(db):\n    db.add(Agent(name='x'))\n")
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        assert result.findings == []
        assert result.files_skipped_allowlist >= 1

    def test_tests_directory_is_allowlisted(self, analyzer, fake_repo):
        path = fake_repo / "tests" / "test_thing.py"
        _write(path, "def test_x(db):\n    db.add(Agent(name='x'))\n")
        # Pass an explicit glob that would catch it if not allow-listed.
        result = analyzer.scan_repo(fake_repo, include_globs=("tests/**/*.py",))
        assert result.findings == []

    def test_scripts_directory_is_allowlisted(self, analyzer, fake_repo):
        path = fake_repo / "scripts" / "oneoff.py"
        _write(path, "def main(db):\n    db.add(JobTemplate(slug='x'))\n")
        result = analyzer.scan_repo(fake_repo, include_globs=("scripts/**/*.py",))
        assert result.findings == []

    def test_per_file_partial_allowlist(self, analyzer, fake_repo):
        # yaml_seeder is allow-listed for AgentJobAssignment only; an
        # Agent write there must still be flagged. (Hypothetical, since
        # yaml_seeder doesn't write Agent rows today -- this pins the
        # contract.)
        path = fake_repo / "modules" / "yaml_seeder.py"
        _write(
            path,
            "def f(db):\n"
            "    db.add(AgentJobAssignment(agent_id=1, job_install_id=2))  # allowed\n"
            "    db.add(Agent(name='x'))  # flagged\n",
        )
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        entities = [f.entity for f in result.findings]
        assert "Agent" in entities
        assert "AgentJobAssignment" not in entities

    def test_read_queries_are_not_flagged(self, analyzer, fake_repo):
        # `db.query(Agent).filter(...)` is a read; must not flag.
        path = fake_repo / "modules" / "api" / "agents.py"
        _write(
            path,
            "def f(db):\n"
            "    return db.query(Agent).filter(Agent.id == 1).first()\n",
        )
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        assert result.findings == []

    def test_mutation_of_existing_row_is_not_flagged(self, analyzer, fake_repo):
        # `agent.name = "x"` is an UPDATE path; the convergence rule
        # covers CREATEs, not in-place mutations. Must not flag.
        path = fake_repo / "modules" / "api" / "agents.py"
        _write(
            path,
            "def f(agent):\n"
            "    agent.name = 'x'\n"
            "    agent.enabled = True\n",
        )
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        assert result.findings == []

    def test_unwatched_entity_is_not_flagged(self, analyzer, fake_repo):
        # Random ORM class that isn't in WATCHED_ENTITIES -- the analyzer
        # is intentionally narrow; broader policies live elsewhere.
        path = fake_repo / "modules" / "api" / "agents.py"
        _write(
            path,
            "def f(db):\n"
            "    db.add(SomeRandomModel(x=1))\n",
        )
        result = analyzer.scan_repo(fake_repo, include_globs=("modules/**/*.py",))
        assert result.findings == []


class TestExitCode:
    def test_main_returns_zero_when_clean(self, analyzer, fake_repo, monkeypatch, capsys):
        # No offenders, no allowed files either. Should still exit 0.
        rc = analyzer.main(["--root", str(fake_repo)])
        assert rc == 0

    def test_main_returns_one_with_findings(self, analyzer, fake_repo, capsys):
        path = fake_repo / "modules" / "api" / "agents.py"
        _write(path, "def f(db):\n    db.add(Agent(name='x'))\n")
        rc = analyzer.main(["--root", str(fake_repo)])
        assert rc == 1
        captured = capsys.readouterr()
        assert "FAIL" in captured.out
        assert "Agent" in captured.out
