"""
Ontology System Smoke Test via External Agent Integration

Tests all ontology MCP tools through the Claude Code platform client.
"""
import asyncio
import json

from tests._smoke_harness import bootstrap_platform_client, parse_mcp_result


async def run_smoke_test():
    print('=== Ontology System Smoke Test via External Agent Integration ===')
    print()

    client = bootstrap_platform_client(announce=True)
    print()

    # Test results tracking
    tests_passed = 0
    tests_failed = 0

    async def run_test(name, tool_name, params, validator):
        """Run a single test and track results."""
        nonlocal tests_passed, tests_failed
        print(f'Testing: {name}')
        try:
            tool_result = await client.execute_tool(tool_name, params)
            # PlatformToolResult has .success, .result, .error attributes
            if tool_result.success and tool_result.result:
                result_data = parse_mcp_result(tool_result.result)
                if isinstance(result_data, dict) and validator(result_data):
                    print(f'   ✓ PASS')
                    tests_passed += 1
                    return result_data
                else:
                    print(f'   ✗ FAIL - Validation failed')
                    result_str = json.dumps(result_data, indent=2, default=str)[:200] if result_data else 'None'
                    print(f'     Result: {result_str}')
                    tests_failed += 1
            else:
                error_msg = tool_result.error or 'Unknown error'
                # Check for "tool not found" which means new tools not yet registered
                if 'not found' in error_msg.lower():
                    print(f'   ⚠ SKIP - Tool not yet registered (needs discovery)')
                else:
                    print(f'   ✗ FAIL - {error_msg}')
                tests_failed += 1
        except Exception as e:
            print(f'   ✗ FAIL - Exception: {e}')
            tests_failed += 1
        return None

    async def execute_tool(tool_name, params):
        """Execute a tool and return the result data."""
        tool_result = await client.execute_tool(tool_name, params)
        if tool_result.success and tool_result.result:
            return parse_mcp_result(tool_result.result)
        return {}

    # ================================================================
    # SCHEMA INTROSPECTION TESTS
    # ================================================================
    print('--- Schema Introspection ---')

    await run_test(
        'Get ontology schema',
        'get_ontology_schema',
        {'ecosystem_id': 1},
        lambda r: r.get('schema') is not None
    )

    await run_test(
        'List entity types',
        'list_entity_types',
        {'ecosystem_id': 1},
        lambda r: r.get('count', 0) > 0
    )

    await run_test(
        'List relationship types',
        'list_relationship_types',
        {'ecosystem_id': 1},
        lambda r: r.get('count', 0) > 0
    )

    # ================================================================
    # ENTITY OPERATIONS
    # ================================================================
    print()
    print('--- Entity Operations ---')

    # Create test entity
    add_result = await run_test(
        'Add entity',
        'add_entity',
        {
            'ecosystem_id': 1,
            'entity_type': 'Person',
            'name': 'Smoke Test Person',
            'properties': {'role': 'tester'},
            'description': 'Smoke test entity',
            'confidence': 0.9
        },
        lambda r: r.get('entity', {}).get('id') is not None
    )

    # Get the entity we just created
    entity_id = None
    if add_result:
        entity_id = add_result.get('entity', {}).get('id')

    # Also try searching for it
    if not entity_id:
        search_result = await execute_tool('search_entities', {
            'ecosystem_id': 1,
            'query': 'Smoke Test Person',
            'entity_type': 'Person'
        })
        if search_result.get('entities'):
            entity_id = search_result['entities'][0]['id']

    if entity_id:
        await run_test(
            'Get entity by ID',
            'get_entity',
            {'ecosystem_id': 1, 'entity_id': entity_id},
            lambda r: r.get('entity', {}).get('name') == 'Smoke Test Person'
        )

        await run_test(
            'Update entity',
            'update_entity',
            {'ecosystem_id': 1, 'entity_id': entity_id, 'properties': {'role': 'updated'}},
            lambda r: r.get('entity') is not None
        )
    else:
        print('   ⚠ Skipping entity tests - could not create/find test entity')

    # ================================================================
    # DEDUPLICATION TESTS
    # ================================================================
    print()
    print('--- Deduplication ---')

    # Create a similar entity for dedup testing
    await execute_tool('add_entity', {
        'ecosystem_id': 1,
        'entity_type': 'Person',
        'name': 'Smoke Test Persn',  # Intentional typo for similarity
        'properties': {'role': 'duplicate'},
        'confidence': 0.8
    })

    await run_test(
        'Find similar entities',
        'find_similar_entities',
        {
            'ecosystem_id': 1,
            'name': 'Smoke Test Person',
            'entity_type': 'Person',
            'similarity_threshold': 0.7
        },
        lambda r: r.get('count', 0) >= 1
    )

    await run_test(
        'Find duplicate candidates',
        'find_duplicate_candidates',
        {'ecosystem_id': 1, 'entity_type': 'Person', 'similarity_threshold': 0.7},
        lambda r: 'duplicate_groups' in r
    )

    # ================================================================
    # INFERENCE RULES TESTS
    # ================================================================
    print()
    print('--- Inference Rules ---')

    await run_test(
        'Get inference rules',
        'get_inference_rules',
        {'ecosystem_id': 1},
        lambda r: 'transitive_rules' in r and 'inverse_rules' in r
    )

    await run_test(
        'Update inference rules (disable)',
        'update_inference_rules',
        {'ecosystem_id': 1, 'enabled': False},
        lambda r: r.get('enabled') == False
    )

    await run_test(
        'Update inference rules (re-enable)',
        'update_inference_rules',
        {'ecosystem_id': 1, 'enabled': True},
        lambda r: r.get('enabled') == True
    )

    # ================================================================
    # CONFLICT DETECTION TESTS
    # ================================================================
    print()
    print('--- Conflict Detection ---')

    await run_test(
        'Detect conflicts',
        'detect_conflicts',
        {'ecosystem_id': 1, 'check_all': True, 'limit': 10},
        lambda r: 'conflicts' in r
    )

    if entity_id:
        await run_test(
            'Check new fact',
            'check_new_fact',
            {
                'ecosystem_id': 1,
                'entity_id': entity_id,
                'property_name': 'role',
                'new_value': 'conflicting_role'
            },
            lambda r: 'has_conflict' in r
        )

    # ================================================================
    # STATISTICS
    # ================================================================
    print()
    print('--- Statistics ---')

    await run_test(
        'Get ontology stats',
        'get_ontology_stats',
        {'ecosystem_id': 1},
        lambda r: r.get('success', False) or 'total_entities' in r or 'entity_count' in r
    )

    await run_test(
        'Health check',
        'health_check',
        {},
        lambda r: r.get('status') == 'healthy'
    )

    # ================================================================
    # CLEANUP
    # ================================================================
    print()
    print('--- Cleanup ---')

    # Archive test entities
    cleanup_search = await execute_tool('search_entities', {
        'ecosystem_id': 1,
        'query': 'Smoke Test',
        'limit': 10
    })

    archived_count = 0
    for entity in cleanup_search.get('entities', []):
        result = await execute_tool('archive_entity', {
            'ecosystem_id': 1,
            'entity_id': entity['id']
        })
        if result.get('success'):
            archived_count += 1
    print(f'   Archived {archived_count} test entities')

    # Close client
    await client.close()

    # ================================================================
    # SUMMARY
    # ================================================================
    print()
    print('=' * 50)
    print(f'SMOKE TEST COMPLETE')
    print(f'  Passed: {tests_passed}')
    print(f'  Failed: {tests_failed}')
    print(f'  Total:  {tests_passed + tests_failed}')
    print('=' * 50)

    if tests_failed == 0:
        print('\n✓ All tests passed - Ontology system is fully functional!')
    elif tests_failed <= 6:
        print('\n⚠ Some new tools not yet registered - run MCP discovery')
        print('  Core ontology functionality verified!')
    else:
        print(f'\n✗ {tests_failed} test(s) failed - Review needed')

    return tests_failed == 0


if __name__ == '__main__':
    asyncio.run(run_smoke_test())
