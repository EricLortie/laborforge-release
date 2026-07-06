"""Pytest suite that runs the quality-assertion library against the golden corpus.

For each entry in `corpus.yaml`, every assertion named in `expected` must
return True on the recorded response. A failure means either:

  1. The platform's quality contract drifted (an assertion now classifies a
     known-good response as bad), or
  2. The corpus entry's expected list claimed an assertion would pass when
     it doesn't.

Either way, the failure surfaces the assertion name, the corpus entry id, and
a preview of the response — enough to diagnose without re-running the suite.

The suite is offline: no LLM calls, no DB connection, no live platform
required. It runs anywhere pytest does. A future `--live` mode (replay each
`input` through the real platform, re-run assertions on the fresh response)
is tracked as follow-up; the assertion library is shaped to support it.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import pytest

from tests.golden.quality_assertions import ASSERTIONS


def _flatten_corpus(corpus: List[Dict[str, Any]]) -> List[Tuple[str, str, str]]:
    """Expand each entry into (entry_id, assertion_name, response_text) triples."""
    pairs: List[Tuple[str, str, str]] = []
    for entry in corpus:
        entry_id = entry["id"]
        response = entry["recorded_response"]
        for assertion_name in entry["expected"]:
            pairs.append((entry_id, assertion_name, response))
    return pairs


def test_corpus_is_well_formed(golden_corpus):
    """Sanity check: every entry has the required fields and references real assertions."""
    seen_ids = set()
    for entry in golden_corpus:
        for required in ("id", "category", "input", "recorded_response", "expected", "notes"):
            assert required in entry, f"corpus entry missing field: {required}"
        assert entry["id"] not in seen_ids, f"duplicate corpus id: {entry['id']}"
        seen_ids.add(entry["id"])
        assert isinstance(entry["expected"], list) and entry["expected"], (
            f"entry {entry['id']!r}: expected must be a non-empty list"
        )
        for assertion_name in entry["expected"]:
            assert assertion_name in ASSERTIONS, (
                f"entry {entry['id']!r}: unknown assertion {assertion_name!r}. "
                f"Known: {sorted(ASSERTIONS)}"
            )


def _id_for_param(param):
    if isinstance(param, tuple) and len(param) >= 2:
        return f"{param[0]}-{param[1]}"
    return str(param)


def test_assertions_pass_on_golden_responses(golden_corpus):
    """The load-bearing test: every (entry, assertion) pair must hold.

    Parametrization is done at test-body time (not via pytest.mark.parametrize)
    because the corpus is loaded by a session-scoped fixture. The trade-off:
    one failure aborts the rest unless we collect, which we do below.
    """
    failures = []
    for entry_id, assertion_name, response in _flatten_corpus(golden_corpus):
        predicate = ASSERTIONS[assertion_name]
        try:
            passed = predicate(response)
        except Exception as exc:  # pragma: no cover - assertion bugs surface as test failures
            failures.append(
                f"  [{entry_id}] {assertion_name} RAISED {type(exc).__name__}: {exc}"
            )
            continue
        if not passed:
            preview = (response or "")[:120].replace("\n", " ")
            failures.append(
                f"  [{entry_id}] {assertion_name} returned False on response: {preview!r}"
            )
    if failures:
        msg = "Golden-corpus quality assertions failed:\n" + "\n".join(failures)
        pytest.fail(msg)
