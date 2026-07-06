"""Regression: capability_taxonomy.yaml must have no duplicate top-level keys.

Duplicate top-level categories (`security:` x2, `packages:` x2) were silently
collapsed by yaml.safe_load (last occurrence wins), dropping the first block's
actions. That left security.remediate / security.check_patterns and
packages.scan/review/approve/reject as phantom capabilities (no taxonomy entry
at all). This guards against that rot recurring.
"""

import re
from pathlib import Path

from modules.mcp.capability_inference import get_capability_keywords

REPO = Path(__file__).resolve().parents[3]
TAXONOMY = REPO / "imports/packages/platform/system/capability_taxonomy.yaml"


def test_no_duplicate_top_level_keys():
    text = TAXONOMY.read_text(encoding="utf-8")
    keys = re.findall(r"^([a-zA-Z_][a-zA-Z0-9_]*):", text, flags=re.M)
    dupes = sorted({k for k in keys if keys.count(k) > 1})
    assert not dupes, (
        f"duplicate top-level capability categories — yaml.safe_load silently drops "
        f"the first block of each: {dupes}"
    )


def test_previously_dropped_capabilities_restored():
    kw = get_capability_keywords()
    for cap in (
        "security.remediate",
        "security.check_patterns",
        "packages.scan",
        "packages.review",
        "packages.approve",
        "packages.reject",
        "packages.diff",
        "packages.apply",
        "packages.list",
    ):
        assert cap in kw, f"{cap} missing from taxonomy (duplicate-key rot not fully fixed)"
