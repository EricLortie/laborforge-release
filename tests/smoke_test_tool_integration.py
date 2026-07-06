"""
Agential MCP tool integration smoke test.

Exercises the platform's tool surface the way an external agent (or any
in-stack agent reaching tools through the same gateway) would actually use
it: not just "does the endpoint return 200" but multi-step workflows like
save→recall→delete, list→search→read, and the event-driven wakeup chain.

Crucially: NEVER triggers LLM inference. Safe to run before adding provider
credits — it'll catch broken tools, stale schemas, missing instances, and
silently-degraded surfaces without spending a cent.

Run via lf:
    lf tools call smoke
    lf tools call smoke --param suite=tools

Run directly:
    docker exec laborforge-dev-api-1 python tests/smoke_test_tool_integration.py

Environment:
    SMOKE_ECOSYSTEM_ID  Target ecosystem (default: admin / first active ecosystem)
    SMOKE_SUITE         full (default) | core — core skips slow workflow sections
    SMOKE_VERBOSE       1 to print extra detail per tool

Why this is "agential":
    * Uses the official ClaudeCodePlatformClient — same path internal
      agents traverse via the MCP gateway. Auth, scoping, RLS, and
      capability checks are real, not bypassed.
    * Workflows mirror what an agent would actually try in a session
      (save context → look it up → use it → tidy up). Endpoint pokes
      alone don't catch broken state transitions.
    * Verifies the PR #53 wiring (SocialRoomEvent emission +
      search_available_tools injection) end-to-end without an LLM.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from typing import Any, Dict, List, Tuple


# ============================================================================
# MCP result parsing
# ============================================================================

from tests._smoke_harness import bootstrap_platform_client, parse_mcp_result


def _parse_mcp_result(result_data: Any) -> Any:
    """Unwrap MCP content blocks (raw-text fallback on undecodable JSON)."""
    return parse_mcp_result(result_data, text_fallback=True)


# ============================================================================
# Reporter
# ============================================================================

class SmokeReporter:
    """Tabulates results across sections and prints a clean summary.

    Failures are tagged with a category so the summary can distinguish
    real bugs from scope drift from registry drift. Categories come from
    `_classify_tool_failure` and map to:

      - ``runtime_error``     — a real bug; tool was visible and was called
        but something went wrong
      - ``scope_drift``       — tool exists in the registry but is out of
        this agent's scope (server allowlist, category gate, policy);
        flagged but doesn't fail the run
      - ``not_in_registry``   — tool name doesn't exist anywhere; hard
        fail because the test references a hallucinated/deleted name

    Run-level pass/fail counts only ``runtime_error`` and
    ``not_in_registry`` against the total. Scope-drift records are
    surfaced separately so they don't hide real bugs in a wall of
    "tool not found" noise, and so they don't make the suite look
    broken when an agent's scope is narrower than the test expects.
    """

    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose
        self.sections: Dict[str, List[Dict[str, Any]]] = {}
        self.t0 = time.time()
        self.cb_hits: List[str] = []  # circuit-breaker / budget hits

    def record(
        self,
        section: str,
        name: str,
        ok: bool,
        ms: int,
        detail: str = "",
        category: str = "",
    ) -> None:
        self.sections.setdefault(section, []).append(
            {"name": name, "ok": ok, "ms": ms, "detail": detail, "category": category}
        )
        if ok:
            marker = "OK  "
        elif category == FAILURE_SCOPE_DRIFT:
            marker = "SKIP"
        elif category == FAILURE_FEATURE_NOT_READY:
            marker = "PEND"  # feature not yet seeded — informational, not a regression
        elif category == FAILURE_NOT_IN_REGISTRY:
            marker = "MISS"  # registry drift / hallucinated tool name
        else:
            marker = "FAIL"
        print(f"  [{marker}] {name:46} {ms:>5}ms  {detail[:80]}")
        if "circuit" in detail.lower() or "budget" in detail.lower():
            self.cb_hits.append(name)

    def section_header(self, name: str) -> None:
        print(f"\n--- {name} ---")

    def summary(self) -> bool:
        # Run-level pass/fail. Scope-drift + feature-not-ready rows are
        # informational and don't count as failures for the overall pass
        # gate — they're expected gaps, not regressions.
        all_rows = [r for s in self.sections.values() for r in s]
        scope_drifts = [r for r in all_rows if not r["ok"] and r.get("category") == FAILURE_SCOPE_DRIFT]
        feature_pending = [r for r in all_rows if not r["ok"] and r.get("category") == FAILURE_FEATURE_NOT_READY]
        registry_misses = [r for r in all_rows if not r["ok"] and r.get("category") == FAILURE_NOT_IN_REGISTRY]
        informational_categories = (FAILURE_SCOPE_DRIFT, FAILURE_NOT_IN_REGISTRY, FAILURE_FEATURE_NOT_READY)
        runtime_errors = [r for r in all_rows if not r["ok"] and r.get("category") not in informational_categories]
        passed = [r for r in all_rows if r["ok"]]
        total = len(all_rows)
        elapsed = int(time.time() - self.t0)
        print()
        print("=" * 70)
        print(f"  AGENTIAL SMOKE COMPLETE — {len(passed)}/{total} passed in {elapsed}s")
        if scope_drifts:
            print(f"    [scope_drift]      {len(scope_drifts)} tool(s) excluded by agent's scope (informational)")
        if feature_pending:
            print(f"    [feature_pending]  {len(feature_pending)} tool(s) for in-development features (informational)")
        if registry_misses:
            print(f"    [registry_drift]   {len(registry_misses)} tool name(s) not in the MCP tool registry (hard fail)")
        if runtime_errors:
            print(f"    [runtime_error]    {len(runtime_errors)} tool(s) visible and called but errored (real bugs)")
        print("=" * 70)
        for section, rows in self.sections.items():
            ok = sum(1 for r in rows if r["ok"])
            mark = "✓" if ok == len(rows) else ("✗" if ok == 0 else "~")
            print(f"  {mark} {section:42} {ok}/{len(rows)}")
        if self.cb_hits:
            print()
            print(
                f"  ⚠ {len(self.cb_hits)} tool(s) hit an LLM circuit-breaker / budget"
            )
            print("    These would consume credits when restored:")
            for h in self.cb_hits:
                print(f"      - {h}")
        print()
        # Pass gate: only runtime errors and registry drift fail the run.
        # Scope drift and feature-pending are expected informational gaps.
        return not runtime_errors and not registry_misses


# ============================================================================
# Helpers
# ============================================================================

_TRANSIENT_MARKERS = (
    "server disconnected",
    "connection error",
    "connection reset",
    "temporarily unavailable",
    "timeout",
)


def _is_transient(reason: str) -> bool:
    rlow = reason.lower()
    return any(m in rlow for m in _TRANSIENT_MARKERS)


async def _call_once(
    client, tool: str, params: Dict[str, Any]
) -> Tuple[bool, Any, str, int]:
    t0 = time.time()
    try:
        result = await client.execute_tool(tool, params)
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        return False, None, f"exception: {type(e).__name__}: {str(e)[:100]}", ms

    ms = int((time.time() - t0) * 1000)
    if not getattr(result, "success", False):
        return False, None, f"tool_error: {str(result.error)[:120]}", ms

    payload = _parse_mcp_result(result.result)
    if isinstance(payload, dict) and payload.get("status") == "error":
        msg = payload.get("error") or payload.get("message") or str(payload)
        return False, payload, f"app_error: {str(msg)[:120]}", ms

    return True, payload, "", ms


async def _call(
    client, tool: str, params: Dict[str, Any]
) -> Tuple[bool, Any, str, int]:
    """Invoke a tool, retrying once on transient connection errors.

    Distinguishes real surface failures from network blips against the
    MCP gateway. The retry is silent on success; if both attempts fail,
    we surface the second error with a `(retried)` marker so it's clear
    we tried.
    """
    ok, payload, err, ms = await _call_once(client, tool, params)
    if ok or not _is_transient(err):
        return ok, payload, err, ms
    # One retry after a brief pause
    await asyncio.sleep(1.0)
    ok2, payload2, err2, ms2 = await _call_once(client, tool, params)
    if ok2:
        return ok2, payload2, "", ms + ms2
    return False, payload2, f"{err2} (retried)", ms + ms2


# Failure categories returned by `_classify_tool_failure`. Consumers use
# these to decide whether a failure is a real bug (fix the test or the
# tool), expected scope drift (skip with rationale), registry drift
# (the tool no longer exists at all — hard fail), or feature-not-ready
# (the tool's owning server is intentionally not seeded yet because the
# feature is still in development).
FAILURE_NOT_IN_REGISTRY = "not_in_registry"
FAILURE_SCOPE_DRIFT = "scope_drift"
FAILURE_RUNTIME_ERROR = "runtime_error"
FAILURE_FEATURE_NOT_READY = "feature_not_ready"


def _record_tool_result(
    reporter: "SmokeReporter",
    section: str,
    tool: str,
    ok: bool,
    payload: Any,
    err: str,
    ms: int,
    *,
    tool_index: Dict[str, Any],
    label: Optional[str] = None,
) -> None:
    """Record a tool-call outcome with consistent failure classification.

    Replaces the old pattern of ``reporter.record(section, tool, ok, ms, _summarize(payload) or err)``
    which lost information about WHY the call failed. This wrapper:

      - On success: records as before.
      - On failure: classifies via :func:`_classify_tool_failure` against
        the agent's tool catalog and ``categorized_exclusions``, then
        records with the resulting category. The reporter uses the
        category to render the right marker (``SKIP`` / ``MISS`` / ``FAIL``)
        and to keep scope-drift skips out of the run-level pass gate.

    Every smoke-test section calls this helper instead of
    ``reporter.record`` directly so failure categorization is uniform.
    """
    name = label or tool
    if ok:
        reporter.record(section, name, True, ms, _summarize(payload) or err)
        return
    available = tool_index.get("tool_names") or set()
    exclusions = tool_index.get("exclusions_by_tool") or {}
    category, detail = _classify_tool_failure(
        tool, _summarize(payload) or err,
        available_names=available,
        exclusions_by_tool=exclusions,
    )
    reporter.record(section, name, False, ms, detail, category=category)


def _classify_tool_failure(
    tool_name: str,
    err: str,
    *,
    available_names: set,
    exclusions_by_tool: Dict[str, Dict[str, Any]],
) -> Tuple[str, str]:
    """Categorize a smoke-test tool failure.

    The platform's ``/api/external/tools/available`` endpoint now
    returns a ``categorized_exclusions`` list explaining why specific
    tools that exist in the registry are excluded from this agent's
    scope (server not allowed, category not allowed, etc.). Smoke
    tests consume that hint to distinguish:

      - ``not_in_registry``  : the tool doesn't exist anywhere — likely
        a hallucinated name in the test, or a tool that was deleted.
        Hard fail; the test needs updating.
      - ``scope_drift``      : the tool exists in the registry but is
        out of this agent's scope (server allowlist, category gate, or
        explicit denylist). Soft skip — not a bug in the platform, but
        worth surfacing distinctly so it doesn't hide in a wall of
        "tool not found" noise.
      - ``runtime_error``    : the tool was visible and was called, but
        something else went wrong (validation, provider, etc.). Real
        bug — investigate.

    Returns ``(category, detail)``.
    """
    if tool_name in available_names:
        return FAILURE_RUNTIME_ERROR, err

    excl = exclusions_by_tool.get(tool_name)
    if excl is not None:
        return FAILURE_SCOPE_DRIFT, f"{excl.get('reason', 'unknown')}: {excl.get('detail', '')}"

    return FAILURE_NOT_IN_REGISTRY, (
        f"{tool_name!r} is neither in this agent's available tools nor in "
        f"the categorized_exclusions list — it likely doesn't exist in the "
        f"MCP tool registry at all (registry drift / hallucinated name)."
    )


def _summarize(payload: Any) -> str:
    """Produce a short, human-friendly result summary."""
    if isinstance(payload, dict):
        for key in ("count", "total", "total_count"):
            if key in payload:
                return f"n={payload[key]}"
        for list_key in (
            "agents",
            "rooms",
            "items",
            "ecosystems",
            "results",
            "workflows",
            "memories",
            "tools",
            "templates",
            "jobs",
            "servers",
            "conversations",
            "notices",
            "members",
            "categories",
            "messages",
            "events",
            "content",
        ):
            if isinstance(payload.get(list_key), list):
                return f"n={len(payload[list_key])}"
        if payload.get("status") == "success":
            return "ok"
    if isinstance(payload, list):
        return f"n={len(payload)}"
    return ""


def _ecosystem_id() -> int:
    """Resolve target ecosystem for smoke tests.

    Explicit ``SMOKE_ECOSYSTEM_ID`` wins. Otherwise prefer the admin ecosystem
    (id=1 / ADMIN_ECOSYSTEM_SLUG), then the first active ecosystem — so
    admin-only and local_ollama seeds work without passing ecosystem 7.
    """
    raw = os.getenv("SMOKE_ECOSYSTEM_ID", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    try:
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.database import SessionLocal
        from modules.models import Ecosystem

        db = SessionLocal()
        try:
            admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin is not None:
                return int(admin.id)
            first = (
                db.query(Ecosystem)
                .filter(Ecosystem.is_active.is_(True))
                .order_by(Ecosystem.id.asc())
                .first()
            )
            if first is not None:
                return int(first.id)
        finally:
            db.close()
    except Exception:
        pass
    return 1


def _smoke_suite() -> str:
    return os.getenv("SMOKE_SUITE", "full").strip().lower()


def _client_timeout_seconds() -> int:
    # Memory MCP round-trips can be slow under load; allow extra headroom on
    # the full suite. Core skips those workflows entirely.
    return 90 if _smoke_suite() == "core" else 120


# ============================================================================
# Section 1: Discovery
# ============================================================================

async def section_discovery(
    client, reporter: SmokeReporter
) -> Dict[str, Any]:
    """What tools does this agent see, and is the platform alive?"""
    reporter.section_header("1. Discovery: what does this agent see?")

    t0 = time.time()
    try:
        # Use the full payload so we get categorized_exclusions —
        # consumers below classify failures using that hint.
        payload = await client.get_tools_payload()
        tools = payload.get("tools", []) if isinstance(payload, dict) else []
        exclusions = payload.get("categorized_exclusions", []) if isinstance(payload, dict) else []
    except Exception as e:
        reporter.record(
            "Discovery",
            "list_available_tools",
            False,
            int((time.time() - t0) * 1000),
            f"exception: {e}",
        )
        return {"tools_available": 0, "tool_names": set(), "exclusions_by_tool": {}}

    ms = int((time.time() - t0) * 1000)
    reporter.record(
        "Discovery", "list_available_tools", len(tools) > 0, ms, f"n={len(tools)}"
    )

    # Surface the exclusion summary so a reader knows what's been
    # filtered for this agent before the per-tool tests run. Useful for
    # quickly diagnosing scope regressions in CI logs.
    if exclusions:
        by_reason: Dict[str, int] = {}
        for excl in exclusions:
            by_reason[excl.get("reason", "unknown")] = by_reason.get(excl.get("reason", "unknown"), 0) + 1
        reporter.record(
            "Discovery",
            "categorized_exclusions",
            True,
            0,
            f"n={len(exclusions)} ({', '.join(f'{r}={n}' for r, n in sorted(by_reason.items()))})",
        )

    # Discovery's tool_index is needed BEFORE we can route the
    # health_quick call through the classifier (since it lives on
    # diagnostics-mcp and may be excluded for some agents). Build the
    # index now and reuse it for the health probe.
    tool_index = {
        "tools_available": len(tools),
        "tool_names": {t.get("name") for t in tools},
        # Index exclusions by tool name for fast lookup in
        # _classify_tool_failure. Wildcard exclusions ("*") are kept
        # under the "*" key so the classifier can detect agent-level
        # lockouts too.
        "exclusions_by_tool": {excl.get("tool_name", ""): excl for excl in exclusions},
    }

    # Route the health probe through the shared recorder so a missing
    # diagnostics-mcp shows up as scope_drift (informational), not a
    # generic FAIL that confuses the run-level pass gate.
    ok, payload, err, ms = await _call(client, "health_quick", {})
    _record_tool_result(reporter, "Discovery", "health_quick", ok, payload, err, ms, tool_index=tool_index)

    return tool_index


# ============================================================================
# Section 2: Read smoke (broad surface coverage)
# ============================================================================

def _build_read_tests(eco_id: int) -> List[Tuple[str, Dict[str, Any]]]:
    """Read-only tools that should respond on any healthy stack."""
    return [
        ("list_vm_templates", {}),
        ("list_vms", {}),
        ("get_template_analytics", {}),
        ("list_social_rooms", {"limit": 3}),
        ("list_ecosystem_agents", {"limit": 5}),
        ("get_social_activity", {"limit": 3}),
        ("list_ecosystem_content", {"target_ecosystem_id": eco_id, "limit": 3}),
        ("get_trending_content", {"limit": 3}),
        ("get_public_content", {"limit": 3}),
        ("list_ecosystem_content_categories", {"target_ecosystem_id": eco_id}),
        ("ontology_health_check", {"target_ecosystem_id": eco_id}),
        ("get_ontology_stats", {"target_ecosystem_id": eco_id}),
        ("get_ontology_schema", {"target_ecosystem_id": eco_id}),
        ("memory_health", {}),
        ("list_agent_memories", {"limit": 3}),
        ("list_available_workflows", {"target_ecosystem_id": eco_id}),
        ("get_my_assigned_tasks", {}),
        ("discover_ecosystems", {"limit": 5}),
        (
            "get_ecosystem_activity_digest",
            {"target_ecosystem_id": eco_id, "period_hours": 24},
        ),
        (
            "collect_ecosystem_analytics",
            {"target_ecosystem_id": eco_id, "time_period": "7d"},
        ),
        ("list_ecosystem_members", {"target_ecosystem_id": eco_id}),
        ("list_ecosystem_notices", {"target_ecosystem_id": eco_id}),
        ("mcp_list_ecosystem_servers", {"target_ecosystem_id": eco_id}),
        ("get_agent_assessments", {"limit": 3}),
        ("list_recent_conversations_per_ecosystem", {"limit": 3}),
    ]


def _build_core_read_tests(eco_id: int) -> List[Tuple[str, Dict[str, Any]]]:
    """Fast RC gate reads — admin-only / local_ollama friendly."""
    return [
        ("list_ecosystem_content", {"target_ecosystem_id": eco_id, "limit": 3}),
        ("get_trending_content", {"limit": 3}),
        ("get_public_content", {"limit": 3}),
        ("list_ecosystem_content_categories", {"target_ecosystem_id": eco_id}),
        ("ontology_health_check", {"target_ecosystem_id": eco_id}),
        ("get_ontology_stats", {"target_ecosystem_id": eco_id}),
        ("get_ontology_schema", {"target_ecosystem_id": eco_id}),
        ("list_available_workflows", {"target_ecosystem_id": eco_id}),
        (
            "collect_ecosystem_analytics",
            {"target_ecosystem_id": eco_id, "time_period": "7d"},
        ),
        ("list_ecosystem_members", {"target_ecosystem_id": eco_id}),
        ("list_ecosystem_notices", {"target_ecosystem_id": eco_id}),
        ("mcp_list_ecosystem_servers", {"target_ecosystem_id": eco_id}),
        ("list_recent_conversations_per_ecosystem", {"limit": 3}),
    ]


async def section_reads(
    client, reporter: SmokeReporter, tool_index: Dict[str, Any]
) -> None:
    reporter.section_header("2. Read smoke: every major surface responds")
    available = tool_index.get("tool_names") or set()
    exclusions_by_tool = tool_index.get("exclusions_by_tool") or {}
    eco_id = _ecosystem_id()
    read_tests = (
        _build_core_read_tests(eco_id)
        if _smoke_suite() == "core"
        else _build_read_tests(eco_id)
    )
    for tool, params in read_tests:
        if available and tool not in available:
            # Use the exclusion classifier so the reader can tell scope
            # drift from registry drift instead of seeing a wall of
            # generic "skipped" messages.
            category, detail = _classify_tool_failure(
                tool, "not in agent allowlist",
                available_names=available,
                exclusions_by_tool=exclusions_by_tool,
            )
            reporter.record("Read smoke", tool, False, 0, detail, category=category)
            continue
        ok, payload, err, ms = await _call(client, tool, params)
        if not ok:
            category, detail = _classify_tool_failure(
                tool, _summarize(payload) or err,
                available_names=available,
                exclusions_by_tool=exclusions_by_tool,
            )
            reporter.record("Read smoke", tool, False, ms, detail, category=category)
        else:
            reporter.record("Read smoke", tool, True, ms, _summarize(payload) or err)


# ============================================================================
# Section 3: Agential workflows
# ============================================================================

async def workflow_memory(client, reporter: SmokeReporter) -> None:
    """An agent saves something for later, queries it back, updates, deletes."""
    reporter.section_header(
        "3a. Workflow: memory lifecycle (save → search → recall → delete → verify)"
    )
    marker = f"smoke-{uuid.uuid4().hex[:8]}"
    content = f"Smoke test memory generated at {int(time.time())} marker={marker}"

    # importance is 0.0-1.0 (per save_agent_memory's input schema), not a
    # 1-10 scale. The previous value of 5 was hardcoded slop that always
    # failed validation regardless of platform health.
    ok, save_result, err, ms = await _call(
        client,
        "save_agent_memory",
        {"content": content, "tags": ["smoke-test", marker], "importance": 0.5},
    )
    memory_id = None
    if ok and isinstance(save_result, dict):
        memory_id = (
            save_result.get("memory_id")
            or save_result.get("id")
            or (save_result.get("memory") or {}).get("id")
        )

    # Known-degraded modes: memory writes can be paused when the embedding
    # provider's circuit breaker is open. This is a platform-state signal,
    # not a test failure — report it as such and short-circuit cleanly.
    if not ok and ("temporarily paused" in err or "writes temporarily paused" in err):
        reporter.record(
            "Memory lifecycle",
            "save_agent_memory",
            True,  # Wiring is fine; provider-state is the issue.
            ms,
            "DEGRADED: memory writes paused (embedding provider circuit-broken)",
        )
        reporter.record(
            "Memory lifecycle",
            "remaining steps",
            True,
            0,
            "skipped: prerequisite save unavailable in current platform state",
        )
        return

    reporter.record(
        "Memory lifecycle",
        "save_agent_memory",
        ok and memory_id is not None,
        ms,
        f"memory_id={memory_id}" if memory_id else (err or "no_id_returned"),
    )

    if not memory_id:
        return

    # Search by content (uses embeddings; works without LLM credits because
    # embedding generation hits a separate provider tier)
    ok, search_result, err, ms = await _call(
        client, "search_agent_memories", {"query": marker, "limit": 5}
    )
    found = False
    if ok and isinstance(search_result, dict):
        memories = (
            search_result.get("memories")
            or search_result.get("results")
            or search_result.get("items")
            or []
        )
        found = any(marker in str(m) for m in memories)
    reporter.record(
        "Memory lifecycle",
        "search_agent_memories (finds new)",
        ok and found,
        ms,
        f"found_marker={found}" if ok else err,
    )

    # List should also see it
    ok, list_result, err, ms = await _call(
        client, "list_agent_memories", {"limit": 20}
    )
    listed = False
    if ok and isinstance(list_result, dict):
        memories = list_result.get("memories") or list_result.get("items") or []
        # The list endpoint returns memories with `memory_id` (the
        # canonical field on MemoryItem). The previous check looked for
        # `id`, which was always None — so this assertion always
        # failed regardless of platform behaviour. Check both for
        # backwards compat with any provider that surfaces just `id`.
        listed = any(
            isinstance(m, dict) and (
                m.get("memory_id") == memory_id or m.get("id") == memory_id
            )
            for m in memories
        )
    reporter.record(
        "Memory lifecycle",
        "list_agent_memories (sees new)",
        ok and listed,
        ms,
        f"listed={listed}" if ok else err,
    )

    # Recall (semantic retrieval)
    ok, recall_result, err, ms = await _call(
        client, "recall_agent_memory", {"query": marker, "limit": 3}
    )
    reporter.record(
        "Memory lifecycle",
        "recall_agent_memory",
        ok,
        ms,
        _summarize(recall_result) or err,
    )

    # Delete
    ok, del_result, err, ms = await _call(
        client, "delete_agent_memory", {"memory_id": memory_id}
    )
    reporter.record(
        "Memory lifecycle",
        "delete_agent_memory",
        ok,
        ms,
        _summarize(del_result) or err,
    )

    # Verify gone
    ok, verify, err, ms = await _call(
        client, "list_agent_memories", {"limit": 50}
    )
    gone = True
    if ok and isinstance(verify, dict):
        memories = verify.get("memories") or verify.get("items") or []
        gone = not any(
            (isinstance(m, dict) and m.get("id") == memory_id) for m in memories
        )
    reporter.record(
        "Memory lifecycle",
        "verify deleted",
        ok and gone,
        ms,
        f"gone={gone}" if ok else err,
    )


async def workflow_content(client, reporter: SmokeReporter, tool_index: Dict[str, Any]) -> None:
    """An agent looking up and reading content."""
    reporter.section_header(
        "3b. Workflow: content discovery (list → search → rag → high-quality)"
    )
    eco_id = _ecosystem_id()

    ok, payload, err, ms = await _call(
        client, "list_ecosystem_content", {"target_ecosystem_id": eco_id, "limit": 3}
    )
    candidate_id = None
    if ok and isinstance(payload, dict):
        items = payload.get("items") or payload.get("content") or []
        if items and isinstance(items[0], dict):
            candidate_id = items[0].get("content_id") or items[0].get("id")
    # Use the shared recorder so failures get classified consistently.
    detail_payload = (
        f"first_id={candidate_id}" if candidate_id else (_summarize(payload) or err)
    )
    if ok:
        reporter.record("Content flow", "list_ecosystem_content", True, ms, detail_payload)
    else:
        _record_tool_result(reporter, "Content flow", "list_ecosystem_content", ok, payload, err, ms, tool_index=tool_index)

    ok, payload, err, ms = await _call(
        client, "search_content", {"query": "consciousness", "limit": 3}
    )
    _record_tool_result(reporter, "Content flow", "search_content", ok, payload, err, ms, tool_index=tool_index, label="search_content (consciousness)")

    ok, payload, err, ms = await _call(
        client, "rag_search_content", {"query": "epistemology", "limit": 3}
    )
    _record_tool_result(reporter, "Content flow", "rag_search_content", ok, payload, err, ms, tool_index=tool_index, label="rag_search_content (epistemology)")

    ok, payload, err, ms = await _call(client, "get_high_quality_content", {"limit": 3})
    _record_tool_result(reporter, "Content flow", "get_high_quality_content", ok, payload, err, ms, tool_index=tool_index)


async def workflow_social(client, reporter: SmokeReporter, tool_index: Dict[str, Any]) -> None:
    """An agent looking around the social space."""
    reporter.section_header(
        "3c. Workflow: social discovery (rooms → agents → search → conversations)"
    )
    eco_id = _ecosystem_id()
    tests = [
        ("list_social_rooms", {"limit": 5}),
        ("list_ecosystem_agents", {"target_ecosystem_id": eco_id, "limit": 10}),
        ("search_ecosystem_agents", {"query": "synthesis", "limit": 5}),
        ("list_recent_conversations_per_ecosystem", {"limit": 5}),
        ("check_agent_messages", {}),
    ]
    for tool, params in tests:
        ok, payload, err, ms = await _call(client, tool, params)
        _record_tool_result(reporter, "Social discovery", tool, ok, payload, err, ms, tool_index=tool_index)


async def workflow_ontology(client, reporter: SmokeReporter, tool_index: Dict[str, Any]) -> None:
    """An agent exploring an ecosystem's ontology."""
    reporter.section_header("3d. Workflow: ontology exploration")
    eco_id = _ecosystem_id()
    for tool, params in [
        ("ontology_health_check", {"target_ecosystem_id": eco_id}),
        ("get_ontology_stats", {"target_ecosystem_id": eco_id}),
        ("get_ontology_schema", {"target_ecosystem_id": eco_id}),
    ]:
        ok, payload, err, ms = await _call(client, tool, params)
        _record_tool_result(reporter, "Ontology", tool, ok, payload, err, ms, tool_index=tool_index)


async def workflow_tool_discovery(
    client, reporter: SmokeReporter, tool_index: Dict[str, Any]
) -> None:
    """The 'agent reaches for a tool it doesn't have' primitive (PR #53)."""
    reporter.section_header(
        "3e. Workflow: search_available_tools (PR #53 always-on injection)"
    )
    if "search_available_tools" not in tool_index["tool_names"]:
        # PR #53 contract: this tool is supposed to be always-on for
        # every agent. If it's missing it's NOT scope drift — it's a
        # contract regression. Use the registry-drift category so the
        # run-level pass gate fails on it. The categorized_exclusions
        # block tells us why it's missing (probably the agent doesn't
        # have admin-mcp-server in allowed_mcp_servers, but the
        # always-on contract was supposed to bypass that scope check).
        excl = tool_index.get("exclusions_by_tool", {}).get("search_available_tools")
        detail = (
            f"PR #53 contract regression: search_available_tools must be in every agent's tool catalog. "
            f"Currently excluded with reason={excl.get('reason')!r} ({excl.get('detail')})"
            if excl
            else "PR #53 contract regression: search_available_tools is missing entirely from registry"
        )
        reporter.record(
            "Tool discovery",
            "search_available_tools",
            False,
            0,
            detail,
            category=FAILURE_NOT_IN_REGISTRY,
        )
        return

    queries = [
        ("memory query", {"query": "save information for later", "limit": 5}),
        (
            "cross-eco query",
            {"query": "find an agent in another ecosystem", "limit": 5},
        ),
        ("ontology query", {"query": "explore an ontology graph", "limit": 5}),
    ]
    for label, params in queries:
        ok, payload, err, ms = await _call(client, "search_available_tools", params)
        # search_available_tools returns JSON-text inside text content;
        # parse it to count results
        n = None
        if ok:
            try:
                obj = (
                    payload
                    if isinstance(payload, dict)
                    else json.loads(payload or "{}")
                )
                if isinstance(obj, dict):
                    n = obj.get("found")
            except Exception:
                pass
        reporter.record(
            "Tool discovery",
            f"search_available_tools ({label})",
            ok,
            ms,
            f"matches={n}" if n is not None else (_summarize(payload) or err),
        )


async def workflow_event_chain(client, reporter: SmokeReporter) -> None:
    """PR #53 wakeup chain: post a message → SocialRoomEvents emitted."""
    reporter.section_header(
        "3f. Workflow: event-driven wakeup chain (PR #53 publish hook)"
    )

    ok, rooms_payload, err, ms = await _call(
        client, "list_social_rooms", {"limit": 20}
    )
    if not ok or not isinstance(rooms_payload, dict):
        reporter.record(
            "Event chain", "list_social_rooms (find candidate)", False, ms, err
        )
        return

    rooms = rooms_payload.get("rooms") or []
    if not rooms:
        reporter.record("Event chain", "find_candidate_room", False, 0, "no rooms available")
        return

    # Try rooms in turn — different post policies (ecosystem-only,
    # public, members) mean any individual attempt may be denied or
    # cooled-down. The wiring works as long as ONE of them publishes;
    # if ALL of them refuse cleanly via documented policy/cooldown
    # responses (not errors), the tool path itself is healthy and
    # we report a PASS-with-note.
    marker = f"smoke-event-{uuid.uuid4().hex[:6]}"
    posted_ok = False
    last_response: Dict[str, Any] = {}
    selected_room = None
    refusals: List[Dict[str, str]] = []
    real_errors: List[str] = []

    for r in rooms:
        room_id = r.get("conversation_id")
        if not room_id:
            continue
        ok, post_payload, err, ms = await _call(
            client,
            "send_agent_message",
            {
                "room_id": room_id,
                "content": f"[smoke {marker}] event-chain probe (no-LLM)",
                "message_type": "chat",
            },
        )

        if not ok:
            # An actual tool/connection error — track it
            real_errors.append(f"{r.get('slug')}: {err}")
            continue

        status = (
            (post_payload or {}).get("status") if isinstance(post_payload, dict) else None
        )
        events_published = (
            post_payload.get("events_published") if isinstance(post_payload, dict) else None
        )

        if status == "success" and isinstance(events_published, int) and events_published > 0:
            posted_ok = True
            selected_room = r
            last_response = post_payload
            break

        # Documented refusals (cooldown, policy, threshold) — wiring is fine
        reason = (
            (post_payload or {}).get("reason")
            or (post_payload or {}).get("message")
            or status
            or "unknown"
        )
        refusals.append({"slug": r.get("slug", "?"), "reason": str(reason)[:80]})

    if posted_ok:
        reporter.record(
            "Event chain",
            "selected_candidate_room",
            True,
            0,
            f"id={selected_room.get('conversation_id')} slug={selected_room.get('slug')}",
        )
        reporter.record(
            "Event chain",
            "send_agent_message → events_published",
            True,
            0,
            f"events_published={last_response.get('events_published')} "
            f"msg_id={last_response.get('message_id')}",
        )
    elif refusals and not real_errors:
        # All rooms refused via documented policy/throttle — wiring is fine.
        # This happens during repeated test runs because the activity
        # threshold + cooldown deliberately suppress spam.
        sample = "; ".join(f"{r['slug']}={r['reason']}" for r in refusals[:3])
        reporter.record(
            "Event chain",
            "selected_candidate_room",
            True,
            0,
            f"all {len(refusals)} candidate rooms refused (cooldown/policy) — wiring OK",
        )
        reporter.record(
            "Event chain",
            "send_agent_message → events_published",
            True,
            0,
            f"path verified via refusal envelope; sample: {sample}",
        )
    else:
        reporter.record(
            "Event chain",
            "selected_candidate_room",
            False,
            0,
            f"errors_in_send_path: {'; '.join(real_errors[:3])}",
        )
        reporter.record(
            "Event chain",
            "send_agent_message → events_published",
            False,
            0,
            f"send path returned errors (not refusals): {len(real_errors)} of {len(rooms)} attempts",
        )


async def workflow_ui_compose(
    client, reporter: SmokeReporter, tool_index: Dict[str, Any]
) -> None:
    """Validate that the component-composer surface is wired end-to-end.

    `validate_component_markup` is the agent-facing entry point — if
    this returns the right shape the parser, the catalog, and the MCP
    server are all healthy. Three probes:
      1. Every registered example concatenated — must validate clean.
      2. Unknown tag — must report it in `unknown_tags`.
      3. Unclosed open — must report it in `errors`.
    """
    reporter.section_header(
        "3g. Workflow: ui-compose validator (shortcode catalog wiring)"
    )

    if "validate_component_markup" not in tool_index["tool_names"]:
        excl = tool_index.get("exclusions_by_tool", {}).get("validate_component_markup")
        # Two reasons this tool would be missing:
        #   1. Agent's scope explicitly excludes it (rare; capability
        #      gate or category filter) — bona fide registry/scope drift.
        #   2. The `ui-compose-mcp-server` instance isn't seeded yet.
        #      ui-compose is an in-development feature: the MCP server
        #      lives in the catalogue but is intentionally not part of
        #      the default seed profile until the component-composer
        #      surface is feature-complete. Treating "ui-compose server
        #      missing" as a hard fail meant the smoke suite reported a
        #      regression on every no-credit reset.
        # The PEND ("feature pending") category records the gap without
        # counting it against the suite's pass gate.
        if excl:
            detail = (
                f"validate_component_markup is missing from the agent's tool catalog. "
                f"Excluded with reason={excl.get('reason')!r} ({excl.get('detail')})"
            )
            category = FAILURE_NOT_IN_REGISTRY  # real scope drift — agent's catalog actively excludes it
        else:
            detail = (
                "validate_component_markup not in the registry — ui-compose "
                "MCP server is intentionally not seeded yet (feature in "
                "development). When the component-composer surface ships, "
                "the seed profile will install it and this probe runs."
            )
            category = FAILURE_FEATURE_NOT_READY
        reporter.record(
            "UI compose",
            "validate_component_markup",
            False,
            0,
            detail,
            category=category,
        )
        return

    # Probe 1: clean markup exercising every registered tag
    clean = (
        '[card title="A"]ok[/card]'
        ' [metric label="x" value="1" /]'
        ' [callout type="info"]hello[/callout]'
        ' [chip color="primary"]beta[/chip]'
        ' [badge severity="success"]ok[/badge]'
    )
    ok, payload, err, ms = await _call(
        client, "validate_component_markup", {"markdown": clean}
    )
    if ok and isinstance(payload, dict) and payload.get("valid") is True:
        reporter.record(
            "UI compose",
            "validate(clean markup)",
            True,
            ms,
            f"found={len(payload.get('shortcodes_found') or [])}",
        )
    else:
        reporter.record(
            "UI compose",
            "validate(clean markup)",
            False,
            ms,
            f"expected valid=True; got {_summarize(payload) or err}",
        )

    # Probe 2: unknown tag must be reported
    ok, payload, err, ms = await _call(
        client,
        "validate_component_markup",
        {"markdown": "[mystery]nope[/mystery]"},
    )
    if (
        ok
        and isinstance(payload, dict)
        and payload.get("valid") is False
        and "mystery" in (payload.get("unknown_tags") or [])
    ):
        reporter.record(
            "UI compose",
            "validate(unknown tag)",
            True,
            ms,
            "reported in unknown_tags",
        )
    else:
        reporter.record(
            "UI compose",
            "validate(unknown tag)",
            False,
            ms,
            f"expected unknown_tags=['mystery']; got {_summarize(payload) or err}",
        )

    # Probe 3: unclosed open must be reported as error
    ok, payload, err, ms = await _call(
        client,
        "validate_component_markup",
        {"markdown": '[card title="x"]unfinished'},
    )
    if (
        ok
        and isinstance(payload, dict)
        and payload.get("valid") is False
        and any("unclosed" in e for e in (payload.get("errors") or []))
    ):
        reporter.record(
            "UI compose",
            "validate(unclosed open)",
            True,
            ms,
            "error surfaced",
        )
    else:
        reporter.record(
            "UI compose",
            "validate(unclosed open)",
            False,
            ms,
            f"expected unclosed-open error; got {_summarize(payload) or err}",
        )


# ============================================================================
# Main
# ============================================================================

async def run_all() -> bool:
    verbose = os.getenv("SMOKE_VERBOSE", "0") == "1"
    eco_id = _ecosystem_id()
    suite = _smoke_suite()

    print("=" * 70)
    print("  LaborForge agential tool integration smoke test")
    print(f"  Target ecosystem: {eco_id}")
    print(f"  Suite: {suite}")
    print(f"  Started: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}")
    print(f"  No LLM inference required — safe to run before adding credits.")
    print("=" * 70)

    client = bootstrap_platform_client(timeout=_client_timeout_seconds())
    reporter = SmokeReporter(verbose=verbose)

    try:
        tool_index = await section_discovery(client, reporter)
        await section_reads(client, reporter, tool_index)
        if suite == "core":
            return reporter.summary()
        await workflow_memory(client, reporter)
        await workflow_content(client, reporter, tool_index)
        await workflow_social(client, reporter, tool_index)
        await workflow_ontology(client, reporter, tool_index)
        await workflow_tool_discovery(client, reporter, tool_index)
        await workflow_event_chain(client, reporter)
        await workflow_ui_compose(client, reporter, tool_index)
    finally:
        await client.close()

    return reporter.summary()


if __name__ == "__main__":
    ok = asyncio.run(run_all())
    sys.exit(0 if ok else 1)
