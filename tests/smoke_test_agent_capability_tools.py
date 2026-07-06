"""
Agent capability ↔ MCP tool smoke test (external agent integration).

Loads the Agent row linked to the Claude Code external token, reads declared
capabilities (YAML-style globs such as ``memory.*``, ``admin.*``), and executes
read-focused MCP tools whose categories match those capabilities via the same
`/api/external/tools/execute` path chat agents use.

Does not simulate an LLM planner; it deterministically picks one representative
tool per capability bucket when the intersection is non-empty.
"""

from __future__ import annotations

import asyncio
import json
from fnmatch import fnmatch
from typing import Any, Callable, Dict, List, Optional

from tests._smoke_harness import (
    bootstrap_platform_client,
    get_claude_code_token,
    parse_mcp_result,
)


def _patterns_match_capabilities(patterns: List[str], caps: Optional[List[str]]) -> bool:
    if not caps:
        return False
    for pat in patterns:
        for ac in caps:
            if ac and fnmatch(ac, pat):
                return True
    return False


def _exact_caps_match(required: List[str], caps: Optional[List[str]]) -> bool:
    if not caps:
        return False
    req = set(required)
    have = set(caps)
    return bool(req & have)


def _ok_generic(data: Any) -> bool:
    if data is None:
        return False
    if isinstance(data, dict):
        if data.get("success") is True:
            return True
        if data.get("status") == "success":
            return True
        if "states" in data or "workflows" in data or "tools" in data:
            return True
        if data.get("error") and not data.get("success", True):
            return False
    return bool(data)


async def run_smoke_test() -> bool:
    from modules.database import SessionLocal
    from modules.models import Agent, ExternalAgentAccess
    from modules.providers.external_agents.tool_gateway import hash_access_token

    print("=== Agent capability → MCP tool smoke test ===")
    print()

    token = get_claude_code_token()
    token_hash = hash_access_token(token)

    db = SessionLocal()
    try:
        access = (
            db.query(ExternalAgentAccess)
            .filter(
                ExternalAgentAccess.enabled == True,  # noqa: E712
                ExternalAgentAccess.access_token.in_([token_hash, token]),
            )
            .first()
        )
        if not access:
            print("FAIL: No ExternalAgentAccess row for local Claude Code token.")
            return False

        agent = db.query(Agent).filter(Agent.id == access.agent_id).first()
        if not agent:
            print("FAIL: Agent not found for external access record.")
            return False

        caps = agent.capabilities or []
        if isinstance(caps, dict):
            caps = list(caps.keys()) if caps else []

        print(f"External agent → Agent id={agent.id} slug={agent.slug} ecosystem_id={agent.ecosystem_id}")
        print(f"Declared capabilities ({len(caps)}): {caps[:25]}{'…' if len(caps) > 25 else ''}")
        print()

        ctx = {"eco_id": agent.ecosystem_id, "agent_id": agent.id}

        # Match order: try ``match`` callable(cap, patterns, caps); first True wins the case.
        capability_cases: List[Dict[str, Any]] = [
            {
                "label": "tool_discovery (mcp.* / admin.*)",
                "patterns": ["mcp.*", "admin.*"],
                "match": lambda p, c: _patterns_match_capabilities(p, c),
                "tool": "search_available_tools",
                "params": lambda c: {
                    "query": "platform health diagnostics",
                    "ecosystem_id": c["eco_id"],
                    "limit": 5,
                },
                "validator": lambda d: isinstance(d, dict)
                and (d.get("success") is not False or "tools" in d or "results" in d),
            },
            {
                "label": "memory read (memory.*)",
                "patterns": ["memory.*"],
                "match": lambda p, c: _patterns_match_capabilities(p, c),
                "tool": "list_agent_memories",
                "params": lambda c: {
                    "ecosystem_id": c["eco_id"],
                    "agent_id": c["agent_id"],
                    "limit": 5,
                },
                "validator": _ok_generic,
            },
            {
                "label": "content catalog (content.* / knowledge.*)",
                "patterns": ["content.*", "knowledge.*"],
                "match": lambda p, c: _patterns_match_capabilities(p, c),
                "tool": "list_ecosystem_content",
                "params": lambda c: {"ecosystem_id": c["eco_id"], "limit": 5},
                "validator": _ok_generic,
            },
            {
                "label": "workflows (workflow.*)",
                "patterns": ["workflow.*"],
                "match": lambda p, c: _patterns_match_capabilities(p, c),
                "tool": "list_available_workflows",
                "params": lambda c: {
                    "ecosystem_id": c["eco_id"],
                    "agent_id": c["agent_id"],
                    "include_system": True,
                },
                "validator": _ok_generic,
            },
            {
                "label": "degradation visibility (admin.*)",
                "patterns": ["admin.*"],
                "match": lambda p, c: _patterns_match_capabilities(p, c),
                "tool": "get_degradation_status",
                "params": lambda _c: {},
                "validator": lambda d: isinstance(d, dict) and (d.get("success") is True or "states" in d),
            },
            {
                "label": "quick diagnostics (testing.* / admin.*)",
                "patterns": ["testing.*", "admin.*"],
                "match": lambda p, c: _patterns_match_capabilities(p, c),
                "tool": "health_quick",
                "params": lambda _c: {},
                "validator": _ok_generic,
            },
            # Local / external coding agent registrations use concrete tags (no YAML globs).
            {
                "label": "test inventory (capability: testing)",
                "patterns": ["testing"],
                "match": lambda p, c: _exact_caps_match(p, c),
                "tool": "test_list",
                "params": lambda _c: {},
                "validator": _ok_generic,
            },
            {
                "label": "test history (capability: testing)",
                "patterns": ["testing"],
                "match": lambda p, c: _exact_caps_match(p, c),
                "tool": "test_history",
                "params": lambda _c: {"limit": 5},
                "validator": _ok_generic,
            },
            {
                "label": "tool discovery NL (caps: code_analysis / bug_fixing / refactoring)",
                "patterns": ["code_analysis", "bug_fixing", "refactoring"],
                "match": lambda p, c: _exact_caps_match(p, c),
                "tool": "search_available_tools",
                "params": lambda c: {
                    "query": "find and fix failing tests",
                    "ecosystem_id": c["eco_id"],
                    "limit": 5,
                },
                "validator": lambda d: isinstance(d, dict)
                and (d.get("success") is not False or "tools" in d or "results" in d),
            },
            {
                "label": "quick health (caps: code_analysis / bug_fixing)",
                "patterns": ["code_analysis", "bug_fixing"],
                "match": lambda p, c: _exact_caps_match(p, c),
                "tool": "health_quick",
                "params": lambda _c: {},
                "validator": _ok_generic,
            },
            {
                "label": "log diagnosis (capability: bug_fixing)",
                "patterns": ["bug_fixing"],
                "match": lambda p, c: _exact_caps_match(p, c),
                "tool": "diagnose_logs",
                "params": lambda c: {"hours": 2, "severity": "error"},
                "validator": _ok_generic,
            },
        ]

        client = bootstrap_platform_client(token=token)
        tool_defs = await client.list_available_tools()
        tool_names = {t.get("name") for t in tool_defs}
        print(f"MCP catalog for this external agent: {len(tool_defs)} tools")
        print()

        tests_passed = 0
        tests_failed = 0
        tests_skipped = 0

        executed_tools: set[str] = set()

        for case in capability_cases:
            label = case["label"]
            patterns: List[str] = case["patterns"]
            tool_name: str = case["tool"]
            matcher = case["match"]

            if not matcher(patterns, caps):
                print(f"SKIP (capability): {label}")
                tests_skipped += 1
                continue

            if tool_name not in tool_names:
                print(f"SKIP (not in catalog): {label} — missing tool `{tool_name}`")
                tests_skipped += 1
                continue

            if tool_name in executed_tools:
                print(f"SKIP (duplicate tool): {label} (`{tool_name}` already exercised)")
                tests_skipped += 1
                continue

            params = case["params"](ctx)
            validator: Callable[[Any], bool] = case["validator"]

            print(f"RUN: {label}")
            print(f"     → {tool_name}({params})")

            try:
                result = await client.execute_tool(tool_name, params)
                if not result.success:
                    print(f"     ✗ FAIL gateway: {result.error}")
                    tests_failed += 1
                    continue

                data = parse_mcp_result(result.result)
                if validator(data):
                    print("     ✓ PASS")
                    tests_passed += 1
                    executed_tools.add(tool_name)
                else:
                    snippet = json.dumps(data, default=str)[:280]
                    print(f"     ✗ FAIL validation: {snippet}")
                    tests_failed += 1
            except Exception as exc:
                print(f"     ✗ FAIL exception: {exc}")
                tests_failed += 1

            print()

        await client.close()

        print("=" * 60)
        print("AGENT CAPABILITY TOOL SMOKE COMPLETE")
        print("=" * 60)
        print(f"  Passed:  {tests_passed}")
        print(f"  Failed:  {tests_failed}")
        print(f"  Skipped: {tests_skipped}")
        print("=" * 60)

        return tests_failed == 0
    finally:
        db.close()


if __name__ == "__main__":
    ok = asyncio.run(run_smoke_test())
    raise SystemExit(0 if ok else 1)
