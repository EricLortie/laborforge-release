"""Unit tests for modules.test_engine.TestExecutionEngine.

The engine is the surface platform agents use to drive pytest runs
via the diagnostics MCP server (`test_run`) and via the
`/settings/tests` UI. If its JSON-report parser corrupts results,
every agent-triggered test reports wrong status without anyone noticing.

Scope:
  - `_parse_pytest_results` — pure function, JSON dict -> List[TestResult].
    The actual contract that decides pass/fail. Most tests are here.
  - `_generate_result_summary` — pure function, List[TestResult] -> str.
    Determines what humans see in execution records.
  - `get_test_engine` — singleton accessor.
  - TestStatus / TestTrigger enums — value contracts.

Out of scope (heavy DB / subprocess mocking, integration territory):
  - `execute_test_suite` / `execute_test_suite_blocking`
  - `_execute_test_suite_async`
  - `_run_pytest`
  - `get_execution_status` / `cancel_execution`

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_test_engine.py -v
"""

from __future__ import annotations

import pytest

from modules.test_engine import (
    TestExecutionEngine,
    TestResult,
    TestStatus,
    TestTrigger,
    get_test_engine,
)


# ---------------------------------------------------------------------------
# _parse_pytest_results — JSON report -> List[TestResult]
# ---------------------------------------------------------------------------


def _make_pytest_test(
    *,
    nodeid: str = "tests/unit/example.py::test_foo",
    outcome: str = "passed",
    duration: float = 0.05,
    longrepr: str = None,
    location: list = None,
    stdout: str = None,
    stderr: str = None,
):
    """Construct one entry in a pytest --json-report `tests` array."""
    test = {
        "nodeid": nodeid,
        "outcome": outcome,
        "duration": duration,
        "location": location or ["tests/unit/example.py", 10, "test_foo"],
    }
    if longrepr is not None:
        test["call"] = {"longrepr": longrepr}
    if stdout is not None:
        test["stdout"] = stdout
    if stderr is not None:
        test["stderr"] = stderr
    return test


class TestParsePytestResults:
    """The JSON-report parser is the load-bearing contract."""

    def setup_method(self):
        self.engine = TestExecutionEngine()

    def test_empty_report_returns_empty_list(self):
        assert self.engine._parse_pytest_results({}) == []
        assert self.engine._parse_pytest_results({"tests": []}) == []

    def test_passed_test_produces_passed_result(self):
        report = {"tests": [_make_pytest_test(outcome="passed")]}
        results = self.engine._parse_pytest_results(report)
        assert len(results) == 1
        assert isinstance(results[0], TestResult)
        assert results[0].status == "passed"
        assert results[0].test_name == "tests/unit/example.py::test_foo"
        assert results[0].duration == 0.05
        assert results[0].error is None

    def test_failed_test_captures_error(self):
        report = {
            "tests": [
                _make_pytest_test(
                    outcome="failed", longrepr="AssertionError: nope"
                )
            ]
        }
        results = self.engine._parse_pytest_results(report)
        assert results[0].status == "failed"
        assert results[0].error == "AssertionError: nope"

    def test_error_outcome_preserved(self):
        # pytest emits "error" for collection errors / fixture errors.
        report = {
            "tests": [_make_pytest_test(outcome="error", longrepr="fixture broke")]
        }
        results = self.engine._parse_pytest_results(report)
        assert results[0].status == "error"
        assert results[0].error == "fixture broke"

    def test_skipped_test_has_no_error(self):
        report = {"tests": [_make_pytest_test(outcome="skipped")]}
        results = self.engine._parse_pytest_results(report)
        assert results[0].status == "skipped"
        assert results[0].error is None

    def test_unknown_outcome_falls_back_to_error(self):
        # Defensive: a future pytest version with a new outcome value
        # should not crash the parser; the engine treats it as "error".
        report = {"tests": [_make_pytest_test(outcome="mysterious-future-outcome")]}
        results = self.engine._parse_pytest_results(report)
        assert results[0].status == "error"

    def test_metadata_contains_pytest_outcome_and_location(self):
        report = {
            "tests": [
                _make_pytest_test(
                    nodeid="tests/integration/foo.py::TestBar::test_baz",
                    location=["tests/integration/foo.py", 42, "TestBar.test_baz"],
                )
            ]
        }
        results = self.engine._parse_pytest_results(report)
        meta = results[0].metadata
        assert meta["pytest_outcome"] == "passed"
        assert meta["test_file"] == "tests/integration/foo.py"
        assert meta["line_number"] == 42

    def test_stdout_and_stderr_propagated_into_result_data(self):
        report = {
            "tests": [
                _make_pytest_test(
                    stdout="captured stdout text",
                    stderr="captured stderr text",
                )
            ]
        }
        results = self.engine._parse_pytest_results(report)
        rdata = results[0].result
        assert rdata["stdout"] == "captured stdout text"
        assert rdata["stderr"] == "captured stderr text"

    def test_missing_nodeid_falls_back_to_unknown(self):
        report = {"tests": [{"outcome": "passed", "duration": 0.1}]}
        results = self.engine._parse_pytest_results(report)
        assert results[0].test_name == "unknown"

    def test_missing_outcome_treated_as_failed(self):
        # No outcome field → defaults to "failed" per the parser's default.
        report = {"tests": [{"nodeid": "t::test", "duration": 0.0}]}
        results = self.engine._parse_pytest_results(report)
        assert results[0].status == "failed"

    def test_mixed_outcomes_preserve_order(self):
        report = {
            "tests": [
                _make_pytest_test(nodeid="t1", outcome="passed"),
                _make_pytest_test(nodeid="t2", outcome="failed", longrepr="x"),
                _make_pytest_test(nodeid="t3", outcome="skipped"),
                _make_pytest_test(nodeid="t4", outcome="error", longrepr="y"),
            ]
        }
        results = self.engine._parse_pytest_results(report)
        statuses = [r.status for r in results]
        names = [r.test_name for r in results]
        assert statuses == ["passed", "failed", "skipped", "error"]
        assert names == ["t1", "t2", "t3", "t4"]


# ---------------------------------------------------------------------------
# _generate_result_summary — human-readable summary string
# ---------------------------------------------------------------------------


def _make_test_result(name: str, status: str, error: str = None) -> TestResult:
    return TestResult(
        test_name=name,
        status=status,
        duration=0.01,
        result={"outcome": status, "test_id": name, "duration": 0.01},
        error=error,
    )


class TestGenerateResultSummary:
    def setup_method(self):
        self.engine = TestExecutionEngine()

    def test_empty_results(self):
        summary = self.engine._generate_result_summary([])
        assert "Executed 0 tests" in summary

    def test_all_passed(self):
        results = [_make_test_result(f"t{i}", "passed") for i in range(3)]
        summary = self.engine._generate_result_summary(results)
        assert "Executed 3 tests" in summary
        assert "3 passed" in summary
        assert "0 failed" in summary
        # No "Failed tests:" section when nothing failed.
        assert "Failed tests" not in summary

    def test_failures_are_listed(self):
        results = [
            _make_test_result("t1", "passed"),
            _make_test_result("t2", "failed", error="AssertionError: nope"),
            _make_test_result("t3", "error", error="fixture broke"),
        ]
        summary = self.engine._generate_result_summary(results)
        assert "Executed 3 tests" in summary
        assert "1 passed" in summary
        assert "2 failed" in summary  # failed + error count together
        assert "Failed tests:" in summary
        assert "t2" in summary
        assert "t3" in summary
        assert "AssertionError" in summary
        assert "fixture broke" in summary

    def test_long_error_truncated(self):
        long_err = "A" * 500
        results = [_make_test_result("t1", "failed", error=long_err)]
        summary = self.engine._generate_result_summary(results)
        # The summary truncates at 200 chars + "..."
        assert long_err not in summary
        assert "..." in summary
        # The truncated piece is in there:
        assert "A" * 100 in summary

    def test_skipped_counted_separately(self):
        results = [
            _make_test_result("t1", "passed"),
            _make_test_result("t2", "skipped"),
            _make_test_result("t3", "skipped"),
        ]
        summary = self.engine._generate_result_summary(results)
        assert "Executed 3 tests" in summary
        assert "1 passed" in summary
        assert "0 failed" in summary
        assert "2 skipped" in summary


# ---------------------------------------------------------------------------
# get_test_engine — singleton accessor
# ---------------------------------------------------------------------------


class TestGetTestEngine:
    def test_returns_a_test_execution_engine(self):
        engine = get_test_engine()
        assert isinstance(engine, TestExecutionEngine)

    def test_returns_the_same_instance_each_call(self):
        # Singleton — agents should not get a fresh engine each call.
        e1 = get_test_engine()
        e2 = get_test_engine()
        assert e1 is e2


# ---------------------------------------------------------------------------
# Enum contracts — agents read these as the surface vocabulary
# ---------------------------------------------------------------------------


class TestEnums:
    def test_status_enum_values(self):
        # If these strings change, every consumer storing them in DB
        # silently sees old values mixed with new ones.
        assert TestStatus.PENDING.value == "pending"
        assert TestStatus.RUNNING.value == "running"
        assert TestStatus.COMPLETED.value == "completed"
        assert TestStatus.FAILED.value == "failed"
        assert TestStatus.CANCELLED.value == "cancelled"

    def test_trigger_enum_values(self):
        assert TestTrigger.MANUAL.value == "manual"
        assert TestTrigger.SYSTEM_START.value == "system_start"
        assert TestTrigger.SYSTEM_RESTART.value == "system_restart"
        assert TestTrigger.SCHEDULED.value == "scheduled"
        # AGENT_REQUESTED is the load-bearing one for agents-as-code testing.
        assert TestTrigger.AGENT_REQUESTED.value == "agent_requested"


# ---------------------------------------------------------------------------
# Engine instantiation smoke
# ---------------------------------------------------------------------------


class TestEngineInstantiation:
    def test_engine_can_be_constructed_without_args(self):
        engine = TestExecutionEngine()
        assert engine.active_executions == {}
        assert engine.project_root.name == "laborforge" or engine.project_root.exists()
