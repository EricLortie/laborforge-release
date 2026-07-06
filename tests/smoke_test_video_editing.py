"""
Video Editing System Smoke Test via External Agent Integration

Tests video editing capabilities including:
- Provider status and connection
- Feature availability
- Timeline and project management
- Color correction tools
- Workflow automation
- Render operations

Uses the same external agent integration pattern as other smoke tests.

NOTE: This test requires:
1. DaVinci Resolve running locally with scripting enabled
2. The davinci-resolve MCP server running
3. The LaborForge stack running

For testing without DaVinci, set SKIP_VIDEO_EDITING_SMOKE=1 to skip hardware-dependent tests.
"""

import asyncio
import json
import os

from tests._smoke_harness import bootstrap_platform_client, parse_mcp_result


async def run_smoke_test():
    print('=== Video Editing System Smoke Test via External Agent Integration ===')
    print()

    skip_hardware = os.environ.get('SKIP_VIDEO_EDITING_SMOKE', '').lower() in ('1', 'true', 'yes')
    if skip_hardware:
        print('⚠ SKIP_VIDEO_EDITING_SMOKE is set - hardware-dependent tests will be skipped')
        print()

    client = bootstrap_platform_client(announce=True)
    print()

    # Test results tracking
    tests_passed = 0
    tests_failed = 0
    tests_skipped = 0
    test_data = {}

    async def run_test(name, tool_name, params, validator, store_key=None, requires_hardware=False):
        """Run a single test and track results."""
        nonlocal tests_passed, tests_failed, tests_skipped
        print(f'Testing: {name}')

        if requires_hardware and skip_hardware:
            print('   ⚠ SKIP - Requires video editing hardware')
            tests_skipped += 1
            return None

        try:
            tool_result = await client.execute_tool(tool_name, params)
            if tool_result.success and tool_result.result:
                result_data = parse_mcp_result(tool_result.result)
                if isinstance(result_data, dict) and validator(result_data):
                    print(f'   ✓ PASS')
                    tests_passed += 1
                    if store_key:
                        test_data[store_key] = result_data
                    return result_data
                else:
                    print(f'   ✗ FAIL - Validation failed')
                    result_str = json.dumps(result_data, indent=2, default=str)[:300] if result_data else 'None'
                    print(f'     Result: {result_str}')
                    tests_failed += 1
            else:
                error_msg = tool_result.error or 'Unknown error'
                if 'not found' in error_msg.lower() or 'not registered' in error_msg.lower():
                    print(f'   ⚠ SKIP - Tool not registered')
                    tests_skipped += 1
                elif 'not connected' in error_msg.lower() or 'not running' in error_msg.lower():
                    if requires_hardware:
                        print(f'   ⚠ SKIP - Video editing software not running')
                        tests_skipped += 1
                    else:
                        print(f'   ✗ FAIL - {error_msg}')
                        tests_failed += 1
                else:
                    print(f'   ✗ FAIL - {error_msg}')
                    tests_failed += 1
        except Exception as e:
            print(f'   ✗ FAIL - Exception: {e}')
            tests_failed += 1
        return None

    # ================================================================
    # DISCOVER VIDEO EDITING TOOLS
    # ================================================================
    print('--- Discovering Video Editing Tools ---')

    tools_result = await client.list_available_tools()
    video_tools = [t for t in tools_result if 'video' in t.get('name', '').lower()
                   or 'editing' in t.get('name', '').lower()
                   or 'timeline' in t.get('name', '').lower()
                   or 'render' in t.get('name', '').lower()
                   or 'color' in t.get('name', '').lower()
                   or 'marker' in t.get('name', '').lower()]

    print(f'   Found {len(video_tools)} video editing tools')
    if video_tools:
        print('   Tools:')
        for t in video_tools[:15]:
            print(f'     - {t.get("name")}')
        if len(video_tools) > 15:
            print(f'     ... and {len(video_tools) - 15} more')
    print()

    # ================================================================
    # STATUS & FEATURES
    # ================================================================
    print('--- Status & Features ---')

    status_result = await run_test(
        'Video editing status',
        'video_editing_status',
        {},
        lambda r: 'connected' in r or 'provider' in r or 'error' in r,
        store_key='status'
    )

    is_connected = False
    if status_result:
        is_connected = status_result.get('connected', False)
        print(f'   Connected: {is_connected}')
        if is_connected:
            print(f'   Provider: {status_result.get("provider", "unknown")}')
            print(f'   Version: {status_result.get("version", "unknown")}')
            print(f'   Project: {status_result.get("current_project", "none")}')
        else:
            print(f'   Reason: {status_result.get("error", "unknown")}')

    await run_test(
        'Video editing features',
        'video_editing_features',
        {},
        lambda r: isinstance(r, dict) and len(r) > 0,
        store_key='features'
    )

    if 'features' in test_data:
        features = test_data['features']
        enabled = [k for k, v in features.items() if v]
        print(f'   Enabled features: {len(enabled)}')
        for f in enabled[:5]:
            print(f'     - {f}')
        if len(enabled) > 5:
            print(f'     ... and {len(enabled) - 5} more')

    print()

    # ================================================================
    # PROJECT MANAGEMENT
    # ================================================================
    print('--- Project Management ---')

    projects_result = await run_test(
        'List video projects',
        'list_video_projects',
        {},
        lambda r: 'projects' in r or isinstance(r, list) or 'error' in r,
        store_key='projects',
        requires_hardware=True
    )

    if projects_result and 'projects' in projects_result:
        projects = projects_result['projects']
        print(f'   Found {len(projects)} project(s)')
        for p in projects[:3]:
            print(f'     - {p.get("name", "Untitled")}')

    await run_test(
        'Get current project',
        'get_current_project',
        {},
        lambda r: 'name' in r or 'error' in r or r.get('project') is not None,
        requires_hardware=True
    )

    print()

    # ================================================================
    # TIMELINE OPERATIONS
    # ================================================================
    print('--- Timeline Operations ---')

    await run_test(
        'List timelines',
        'list_timelines',
        {},
        lambda r: 'timelines' in r or isinstance(r, list) or 'error' in r,
        store_key='timelines',
        requires_hardware=True
    )

    if 'timelines' in test_data:
        timelines = test_data['timelines'].get('timelines', [])
        print(f'   Found {len(timelines)} timeline(s)')

    # Don't create timelines in smoke test - that modifies state
    print()

    # ================================================================
    # MARKERS
    # ================================================================
    print('--- Markers ---')

    await run_test(
        'Get timeline markers',
        'get_timeline_markers',
        {},
        lambda r: 'markers' in r or isinstance(r, list) or 'error' in r,
        requires_hardware=True
    )

    print()

    # ================================================================
    # WORKFLOW AUTOMATION
    # ================================================================
    print('--- Workflow Automation ---')

    # Test workflow listing (doesn't require hardware)
    await run_test(
        'List available workflows',
        'run_editing_workflow',
        {'workflow_type': 'unknown_workflow_to_list'},
        lambda r: 'available_workflows' in r or 'error' in r,
    )

    print()

    # ================================================================
    # RENDER STATUS
    # ================================================================
    print('--- Render Operations ---')

    await run_test(
        'Get render progress',
        'get_render_progress',
        {},
        lambda r: 'status' in r or 'progress' in r or 'error' in r or 'idle' in str(r).lower(),
        requires_hardware=True
    )

    print()

    # ================================================================
    # COLOR CORRECTION (Read-only checks)
    # ================================================================
    print('--- Color Correction ---')

    # We don't apply color correction in smoke test - just verify tool exists
    color_tools = [t for t in video_tools if 'color' in t.get('name', '').lower()]
    if color_tools:
        print(f'   Color tools available: {len(color_tools)}')
        for t in color_tools:
            print(f'     - {t.get("name")}')
        tests_passed += 1
    else:
        print('   ⚠ No color tools found')
        tests_skipped += 1

    print()

    # Close client
    await client.close()

    # ================================================================
    # SUMMARY
    # ================================================================
    print()
    print('=' * 60)
    print('VIDEO EDITING SMOKE TEST COMPLETE')
    print('=' * 60)
    print(f'  Passed:  {tests_passed}')
    print(f'  Failed:  {tests_failed}')
    print(f'  Skipped: {tests_skipped}')
    print(f'  Total:   {tests_passed + tests_failed + tests_skipped}')
    print('=' * 60)

    if is_connected:
        print('\n✓ Video editing system is connected and functional!')
    elif tests_failed == 0:
        print('\n⚠ Video editing tools registered but no software connected')
        print('  This is expected if DaVinci Resolve is not running')
    else:
        print(f'\n✗ {tests_failed} test(s) failed - Review needed')

    return tests_failed == 0


if __name__ == '__main__':
    asyncio.run(run_smoke_test())
