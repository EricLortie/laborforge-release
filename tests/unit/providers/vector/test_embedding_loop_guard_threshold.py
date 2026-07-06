"""Regression test: embedding-loop guard threshold + raise semantics.

The May 2026 reset audit found 6 chunks tripping the loop-detection ValueError
even though they ended up successfully embedded. Root cause: the original
threshold of 3 was lower than the legitimate retry budget for transient errors
(rate limits, transient network blips during seed). The guard fired and was
caught upstream, but it left noisy ValueError entries in log_entries.

This test pins:
- Warn threshold is 5 (log-only, no raise).
- Raise threshold is 25 (well past any legitimate retry budget).
- The literal `> 3` comparison in get_embedding is gone.

A behavioral test would need to mock the underlying provider chain; a source
guard is sufficient here because the precise constants matter and a one-line
typo regression is what we want to catch.
"""

from __future__ import annotations

import re
from pathlib import Path


_TARGET = (
    Path(__file__).resolve().parents[4]
    / "modules"
    / "providers"
    / "vector"
    / "base.py"
)


def _read_source() -> str:
    return _TARGET.read_text(encoding="utf-8")


def test_warn_and_raise_thresholds_are_pinned():
    """Both thresholds must remain explicit constants so a future operator
    bumping one knows they're touching the other."""
    source = _read_source()

    assert "_WARN_THRESHOLD = 5" in source, (
        "Warn threshold should remain at 5 — high enough to skip transient "
        "retries, low enough to surface real loops in diagnostics."
    )
    assert "_RAISE_THRESHOLD = 25" in source, (
        "Raise threshold should remain at 25 — comfortable margin past any "
        "legitimate retry budget."
    )


def test_get_embedding_no_longer_raises_at_three_calls():
    """The previous threshold (count > 3) caused false positives. Make sure
    nobody quietly reintroduces it inside the counter check."""
    source = _read_source()

    # Find the get_embedding method body and inspect just that region.
    start = source.find("def get_embedding(")
    assert start >= 0, "get_embedding must still exist on BaseVectorProvider"
    end = source.find("\n    def ", start + 1)
    body = source[start:end] if end > start else source[start:]

    # Within the get_embedding body, the only > comparison against a small
    # integer should reference _RAISE_THRESHOLD, not a bare 3.
    bad_pattern = re.compile(r"_call_counter\[text_hash\]\s*>\s*3\b")
    assert not bad_pattern.search(body), (
        "Reverting to `_call_counter[text_hash] > 3` brings back the false-"
        "positive guard. Use _RAISE_THRESHOLD instead."
    )
