"""
MCP paradigm smoke test via external agent integration.

Validates that the external tools gateway can operate against:
1. A legacy ecosystem with normal seeded content
2. Hipster Energy as an Obsidian-backed ontology-oriented tenant
3. Sonder Uncertainly as an Obsidian-backed memory-oriented tenant

This focuses on MCP-visible surfaces that are ready in the running stack:
content listing plus ontology-present vs ontology-absent behavior. Knowledge-
vault memory import is not directly exposed through a dedicated MCP tool today,
so Sonder is validated via imported content retrieval and the absence of
ontology entities for the same notes.
"""

import asyncio
import json

from tests._smoke_harness import bootstrap_platform_client, parse_mcp_result


async def run_smoke_test():
    from modules.database import SessionLocal
    from modules.models import Content, Ecosystem

    print("=== MCP Paradigm Matrix Smoke Test ===")
    print()

    client = bootstrap_platform_client()

    db = SessionLocal()
    tests_passed = 0
    tests_failed = 0

    try:
        tool_defs = await client.list_available_tools()
        tool_names = {tool.get("name") for tool in tool_defs}

        expected_tools = {"list_ecosystem_content", "search_entities", "get_entity"}
        missing_tools = sorted(expected_tools - tool_names)
        if missing_tools:
            print(f"Missing required tools: {missing_tools}")
            return False

        print(f"Discovered {len(tool_defs)} tools through external agent integration.")
        print()

        def get_ecosystem_id(slug: str):
            ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
            return ecosystem.id if ecosystem else None

        def choose_legacy_ecosystem():
            for slug in ("brand", "eric", "public", "admin"):
                ecosystem_id = get_ecosystem_id(slug)
                if not ecosystem_id:
                    continue
                has_content = (
                    db.query(Content)
                    .filter(Content.ecosystem_id == ecosystem_id)
                    .first()
                    is not None
                )
                if has_content:
                    return slug, ecosystem_id
            return None, None

        legacy_slug, legacy_id = choose_legacy_ecosystem()
        hipster_id = get_ecosystem_id("hipster-energy")
        sonder_id = get_ecosystem_id("sonder-uncertainly")

        if not legacy_id or not hipster_id or not sonder_id:
            print("Required ecosystems are missing from the current database state.")
            return False

        async def run_test(name, tool_name, params, validator):
            nonlocal tests_passed, tests_failed
            print(f"Testing: {name}")
            try:
                tool_result = await client.execute_tool(tool_name, params)
                if tool_result.success and tool_result.result:
                    result_data = parse_mcp_result(tool_result.result)
                    if validator(result_data):
                        print("   PASS")
                        tests_passed += 1
                        return result_data

                    print("   FAIL - Validation failed")
                    print(f"   Result: {json.dumps(result_data, default=str)[:300]}")
                    tests_failed += 1
                    return None

                print(f"   FAIL - {tool_result.error or 'Unknown error'}")
                tests_failed += 1
                return None
            except Exception as exc:
                print(f"   FAIL - Exception: {exc}")
                tests_failed += 1
                return None

        await run_test(
            f"legacy content list ({legacy_slug})",
            "list_ecosystem_content",
            {"ecosystem_id": legacy_id, "limit": 5},
            lambda r: bool(r.get("content") or r.get("items") or r.get("documents") or (isinstance(r, list) and r)),
        )

        await run_test(
            "hipster vault content list",
            "list_ecosystem_content",
            {"ecosystem_id": hipster_id, "limit": 10},
            lambda r: "extended-reality-map.md" in json.dumps(r).lower(),
        )

        hipster_search = await run_test(
            "hipster ontology search",
            "search_entities",
            {"ecosystem_id": hipster_id, "query": "Extended Reality Map"},
            lambda r: "extended reality map" in json.dumps(r).lower(),
        )

        hipster_entity_id = None
        if hipster_search:
            entities = hipster_search.get("entities") or []
            if entities:
                hipster_entity_id = entities[0].get("id")

        if hipster_entity_id:
            await run_test(
                "hipster ontology entity lookup",
                "get_entity",
                {"ecosystem_id": hipster_id, "entity_id": hipster_entity_id},
                lambda r: "extended reality map" in json.dumps(r).lower(),
            )

        await run_test(
            "sonder vault content list",
            "list_ecosystem_content",
            {"ecosystem_id": sonder_id, "limit": 10},
            lambda r: "threshold-notes.md" in json.dumps(r).lower(),
        )

        await run_test(
            "sonder ontology remains off",
            "search_entities",
            {"ecosystem_id": sonder_id, "query": "Threshold Notes"},
            lambda r: (r.get("count") == 0) and not r.get("entities"),
        )

        print()
        print("Knowledge-vault memory import remains indirectly validated here.")
        print("There is no dedicated MCP tool yet for querying ecosystem-scope imported vault memories.")
        print()
        print(f"Passed: {tests_passed}")
        print(f"Failed: {tests_failed}")
        return tests_failed == 0
    finally:
        db.close()
        await client.close()


if __name__ == "__main__":
    success = asyncio.run(run_smoke_test())
    raise SystemExit(0 if success else 1)
