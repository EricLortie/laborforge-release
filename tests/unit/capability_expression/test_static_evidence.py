"""Unit tests for the file-only static-evidence builder.

These run against the real committed package files (like ``test_public_capabilities.py`` runs
against the real census artifact), so they also guard that the taxonomy + packages stay parseable
and internally coherent.
"""
from modules.capability_expression.contract import StaticEvidence
from modules.capability_expression.static_evidence import (
    build_static_evidence,
    declaration_matches,
    summarize_static,
)


# --- declaration matching (pure) ---------------------------------------------------------------

def test_exact_match():
    assert declaration_matches("content.summarize", "content.summarize")
    assert not declaration_matches("content.summarize", "content.read")


def test_wildcard_match():
    assert declaration_matches("content.*", "content.summarize")
    assert not declaration_matches("content.*", "memory.persist")


def test_category_match():
    assert declaration_matches("memory", "memory.persist")
    assert not declaration_matches("memory", "content.read")


def test_global_match():
    assert declaration_matches("*", "anything.at.all")


# --- builder against the real repo -------------------------------------------------------------

def test_builds_evidence_for_the_full_taxonomy():
    ev = build_static_evidence()
    # The taxonomy is substantial; this guards it stays loaded + flattened.
    assert len(ev) > 200
    # Every entry is declared (we iterate the taxonomy itself).
    assert all(e.declared for e in ev.values())
    assert all(isinstance(e, StaticEvidence) for e in ev.values())


def test_a_widely_used_capability_is_built():
    ev = build_static_evidence()
    # content.search is referenced by many jobs/agents and bound to real tools — it must be built.
    assert "content.search" in ev
    assert ev["content.search"].is_built


def test_summary_partitions_total_into_built_and_orphaned():
    ev = build_static_evidence()
    s = summarize_static(ev)
    assert s["total"] == len(ev)
    assert s["built"] + s["orphaned"] == s["total"]
    assert isinstance(s["orphans"], list)
    # built capabilities should dominate — an all-orphan result would mean the scan broke.
    assert s["built"] > s["orphaned"]


def test_orphan_detection_on_a_synthetic_map():
    # Construct evidence directly to assert the built/orphan partition is the is_built rule, not
    # an artifact of the repo scan.
    ev = {
        "real.cap": StaticEvidence(declared=True, implementing_tools=2, code_sites=3),
        "orphan.cap": StaticEvidence(declared=True, implementing_tools=0, code_sites=0),
    }
    s = summarize_static(ev)
    assert s["built"] == 1
    assert s["orphaned"] == 1
    assert s["orphans"] == ["orphan.cap"]
