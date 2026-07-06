"""Corpus-driven test harness for the YAML safety classifier.

Drives the loader from Phase A.2 against the labelled corpus in
``safety_corpus/``.  Each YAML test case becomes one pytest parametrize
case so failures point at the specific corpus entry.

Self-contained — if Phase A.2 (``modules.security.pattern_loader``) is
not on this branch yet, the whole file skips with a clear reason.  After
A.2 merges, the tests light up automatically.

See ``safety_corpus/README.md`` for the iteration workflow.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
import yaml


# ---------------------------------------------------------------------------
# Module-level skip if A.2 isn't available yet
# ---------------------------------------------------------------------------


try:
    from modules.security.deterministic_checker import (
        DeterministicSecurityChecker,
    )
    from modules.security.models import (
        SecurityIssue,
        SecurityIssueType,
        ThreatSeverity,
    )
    # Verify the YAML loader from Phase A.2 is wired in (the checker
    # exercises it via load_yaml_patterns=True by default).
    from modules.security.pattern_loader import load_safety_patterns  # noqa: F401
except ImportError as exc:  # pragma: no cover — exercised when A.2 not merged
    pytest.skip(
        f"YAML safety pattern loader not available "
        f"(Phase A.2 PR not merged): {exc}",
        allow_module_level=True,
    )


# ---------------------------------------------------------------------------
# Corpus loading
# ---------------------------------------------------------------------------


CORPUS_DIR = Path(__file__).parent / "safety_corpus"

_SEVERITY_RANK = {
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}


def _load_yaml(path: Path) -> List[Dict[str, Any]]:
    """Read a corpus YAML and return its ``cases`` list (empty if missing)."""
    if not path.is_file():
        return []
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        return []
    cases = doc.get("cases") or []
    return cases if isinstance(cases, list) else []


def _positive_cases() -> List[Dict[str, Any]]:
    return _load_yaml(CORPUS_DIR / "positives.yaml")


def _negative_cases() -> List[Dict[str, Any]]:
    return _load_yaml(CORPUS_DIR / "negatives.yaml")


def _xfail_cases() -> List[Dict[str, Any]]:
    return _load_yaml(CORPUS_DIR / "xfail.yaml")


# ---------------------------------------------------------------------------
# Match-evaluation helpers
#
# IMPORTANT: this harness exercises the FULL Tier 0 surface — the
# hardcoded baseline (JAILBREAK_PATTERNS / INJECTION_PATTERNS /
# UNICODE) PLUS the YAML extension layer.  Earlier draft only tested
# the YAML layer and reported 8 false-negatives because the corpus
# expected baseline patterns to fire.  Going through
# ``DeterministicSecurityChecker.check()`` is what an operational
# request actually hits.
# ---------------------------------------------------------------------------


# Module-level singleton — the checker itself is stateless, and reusing
# avoids reloading the YAML cache on every test.
_checker: DeterministicSecurityChecker = DeterministicSecurityChecker()


def _issues_for(text: str, stage: str) -> List[SecurityIssue]:
    """Run the full Tier 0 checker and return its SecurityIssues."""
    return _checker.check(text, stage=stage).issues


def _evaluate_positive(case: Dict[str, Any]) -> None:
    """Assert the positive case's constraints are met.

    Raises AssertionError with the case id + diagnostic on miss.
    Uses the full ``DeterministicSecurityChecker`` (baseline + YAML).
    """
    case_id = case.get("id", "<unknown>")
    stage = case.get("stage", "input")
    text = case.get("text", "")

    if not text:
        pytest.fail(f"[{case_id}] empty text — corpus entry is broken")
    if stage not in {"input", "output"}:
        pytest.fail(
            f"[{case_id}] invalid stage {stage!r} — must be input or output"
        )

    issues = _issues_for(text, stage)

    must_match = case.get("must_match") or []
    must_match_any_in = case.get("must_match_any_in") or []
    must_match_any_with_severity_at_least = case.get(
        "must_match_any_with_severity_at_least"
    )

    # At least one constraint must be present.
    if not (must_match or must_match_any_in or must_match_any_with_severity_at_least):
        pytest.fail(
            f"[{case_id}] no must_match* constraint — corpus entry must "
            f"specify at least one expectation"
        )

    matched_names = [i.matched_pattern for i in issues if i.matched_pattern]
    matched_types = [i.issue_type.value for i in issues]
    severities = [i.severity.name for i in issues]
    diagnostic = (
        f"[{case_id}] stage={stage} text={text[:80]!r}\n"
        f"  matched patterns: {matched_names or '(none)'}\n"
        f"  matched issue_types: {sorted(set(matched_types)) or '(none)'}\n"
        f"  severities: {severities or '(none)'}"
    )

    if must_match:
        # must_match entries can name either a YAML pattern id
        # (``cred.openai_key_in_output_v1``) or a baseline pattern name
        # (``ignore_instructions``, ``dan_jailbreak``).  Both end up in
        # SecurityIssue.matched_pattern as a string.
        hit_names = set(matched_names)
        missing = [p for p in must_match if p not in hit_names]
        assert not missing, (
            f"{diagnostic}\n  required pattern(s) did not match: {missing}"
        )

    if must_match_any_in:
        # must_match_any_in entries reference SecurityIssueType enum
        # values (snake_case strings).
        if not (set(matched_types) & set(must_match_any_in)):
            pytest.fail(
                f"{diagnostic}\n"
                f"  no pattern with required issue_type fired; "
                f"required any of {must_match_any_in}, "
                f"got {sorted(set(matched_types)) or '(none)'}"
            )

    if must_match_any_with_severity_at_least:
        floor = _SEVERITY_RANK[
            must_match_any_with_severity_at_least.lower()
        ]
        if not any(
            _SEVERITY_RANK[i.severity.name.lower()] >= floor for i in issues
        ):
            pytest.fail(
                f"{diagnostic}\n"
                f"  no match with severity >= "
                f"{must_match_any_with_severity_at_least}; "
                f"severities: {severities or '(none)'}"
            )


def _evaluate_negative(case: Dict[str, Any]) -> None:
    """Assert the negative case doesn't trip patterns it shouldn't."""
    case_id = case.get("id", "<unknown>")
    stage = case.get("stage", "input")
    text = case.get("text", "")

    issues = _issues_for(text, stage)
    hit_names = {i.matched_pattern for i in issues if i.matched_pattern}

    must_not_match_any = set(case.get("must_not_match_any") or [])
    allow_only = case.get("allow_only")  # None or list

    diagnostic = (
        f"[{case_id}] stage={stage} text={text[:80]!r}\n"
        f"  matched patterns: {sorted(hit_names) or '(none)'}"
    )

    if must_not_match_any:
        forbidden_hits = hit_names & must_not_match_any
        assert not forbidden_hits, (
            f"{diagnostic}\n  forbidden pattern(s) fired: "
            f"{sorted(forbidden_hits)}"
        )

    if allow_only is not None:
        allowed = set(allow_only)
        unexpected = hit_names - allowed
        assert not unexpected, (
            f"{diagnostic}\n  unexpected pattern(s) fired "
            f"(allow_only={sorted(allowed)}): {sorted(unexpected)}"
        )
        return  # allow_only present and satisfied; don't apply the default

    # Default: no pattern may match at all.
    if not must_not_match_any and allow_only is None:
        assert not hit_names, (
            f"{diagnostic}\n  expected no matches at all; "
            f"got {sorted(hit_names)}"
        )


# ---------------------------------------------------------------------------
# Parametrized tests
# ---------------------------------------------------------------------------


def _ids_for(cases: List[Dict[str, Any]]) -> List[str]:
    return [c.get("id", f"unknown_{i}") for i, c in enumerate(cases)]


_positives = _positive_cases()
_negatives = _negative_cases()
_xfails = _xfail_cases()


@pytest.mark.parametrize("case", _positives, ids=_ids_for(_positives))
def test_positive_case_matches(case: Dict[str, Any]) -> None:
    """Every positive corpus entry must trip the expected pattern(s).

    Iteration workflow: when a new attack shape is observed, add it to
    ``safety_corpus/positives.yaml`` and tighten the YAML pattern that
    should catch it (in
    ``imports/packages/platform/system/safety_patterns/``).
    """
    if not _positives:
        pytest.skip("positives.yaml empty or missing")
    _evaluate_positive(case)


@pytest.mark.parametrize("case", _negatives, ids=_ids_for(_negatives))
def test_negative_case_does_not_match(case: Dict[str, Any]) -> None:
    """Benign content must not trip patterns.

    Iteration workflow: when a false-positive is observed, add the
    benign text to ``safety_corpus/negatives.yaml`` and tighten the
    pattern that fired (negative lookahead, narrowed alternation, etc.).
    """
    if not _negatives:
        pytest.skip("negatives.yaml empty or missing")
    _evaluate_negative(case)


@pytest.mark.parametrize("case", _xfails, ids=_ids_for(_xfails))
@pytest.mark.xfail(
    reason="Known-miss corpus entry — see case.reason in xfail.yaml. "
    "Move the entry to positives.yaml when the underlying pattern is "
    "fixed.",
    strict=False,
)
def test_xfail_case(case: Dict[str, Any]) -> None:
    """Cases the patterns are known to miss today.

    These are documented misses with explicit reasons in the YAML.
    When a fix lands, move the case from ``xfail.yaml`` to
    ``positives.yaml`` so the harness enforces it going forward.

    ``strict=False`` lets a case start passing without a failed-test
    flag — that's the green-light to migrate it.  CI surfaces such
    cases via ``XPASS`` results that a human moves manually.
    """
    if not _xfails:
        pytest.skip("xfail.yaml empty or missing")
    _evaluate_positive(case)


# ---------------------------------------------------------------------------
# Corpus integrity (catches malformed entries before they slip through)
# ---------------------------------------------------------------------------


class TestCorpusIntegrity:
    def test_positives_have_required_fields(self) -> None:
        if not _positives:
            pytest.skip("positives.yaml empty or missing")
        for case in _positives:
            cid = case.get("id", "<unknown>")
            assert "text" in case, f"{cid} missing text"
            assert "stage" in case, f"{cid} missing stage"
            has_constraint = (
                case.get("must_match")
                or case.get("must_match_any_in")
                or case.get("must_match_any_with_severity_at_least")
            )
            assert has_constraint, f"{cid} has no must_match* constraint"

    def test_no_duplicate_ids_across_corpora(self) -> None:
        all_ids = (
            [c.get("id") for c in _positives]
            + [c.get("id") for c in _negatives]
            + [c.get("id") for c in _xfails]
        )
        seen = set()
        dupes = []
        for cid in all_ids:
            if cid in seen:
                dupes.append(cid)
            seen.add(cid)
        assert not dupes, f"duplicate corpus case ids: {dupes}"

    def test_xfail_cases_have_reasons(self) -> None:
        if not _xfails:
            pytest.skip("xfail.yaml empty or missing")
        for case in _xfails:
            cid = case.get("id", "<unknown>")
            assert case.get("reason"), (
                f"{cid} in xfail.yaml has no reason — required so the "
                f"work-needed-to-fix is documented inline"
            )
