"""
Projects System Smoke Test via External Agent Integration

Tests project management, issues, comments, labels, and team assignments via MCP tools.
Uses the same external agent integration pattern as other smoke tests.

NOTE: This test requires a project provider to be configured. Supported providers:
- 'internal' - PostgreSQL-backed internal project management (no external API needed)
- 'linear' - Linear.app OAuth integration
- 'jira' - Jira OAuth integration
- 'github' - GitHub Issues integration

To configure an internal provider for testing:
```python
from modules.database import SessionLocal
from modules.models import ProjectProvider

db = SessionLocal()
provider = ProjectProvider(
    ecosystem_id=1,
    provider_name='internal',
    display_name='Internal Projects',
    is_active=True,
)
db.add(provider)
db.commit()
db.close()
```
"""
import asyncio
import json

from tests._smoke_harness import bootstrap_platform_client, parse_mcp_result


async def run_smoke_test():
    print('=== Projects System Smoke Test via External Agent Integration ===')
    print()

    client = bootstrap_platform_client(announce=True)
    print()

    # Test results tracking
    tests_passed = 0
    tests_failed = 0
    test_data = {}

    async def run_test(name, tool_name, params, validator, store_key=None):
        """Run a single test and track results."""
        nonlocal tests_passed, tests_failed
        print(f'Testing: {name}')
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
                else:
                    print(f'   ✗ FAIL - {error_msg}')
                tests_failed += 1
        except Exception as e:
            print(f'   ✗ FAIL - Exception: {e}')
            tests_failed += 1
        return None

    # ================================================================
    # DISCOVER AVAILABLE PROJECT TOOLS
    # ================================================================
    print('--- Discovering Project Tools ---')

    tools_result = await client.list_available_tools()
    project_tools = [t for t in tools_result if 'project' in t.get('name', '').lower()
                     or 'issue' in t.get('name', '').lower()
                     or 'label' in t.get('name', '').lower()
                     or 'assign' in t.get('name', '').lower()
                     or 'status' in t.get('name', '').lower()
                     or 'team' in t.get('name', '').lower()]

    print(f'   Found {len(project_tools)} project-related tools')
    if project_tools:
        print('   Tools:')
        for t in project_tools[:15]:
            print(f'     - {t.get("name")}')
        if len(project_tools) > 15:
            print(f'     ... and {len(project_tools) - 15} more')
    print()

    # ================================================================
    # PROJECT PROVIDERS
    # ================================================================
    print('--- Project Providers ---')

    providers_result = await run_test(
        'List project providers',
        'list_project_providers',
        {},
        lambda r: r.get('success', False) or 'providers' in r or isinstance(r.get('providers'), list),
        store_key='providers'
    )

    has_provider = False
    if providers_result:
        providers = providers_result.get('providers', [])
        print(f'   Found {len(providers)} provider(s)')
        for p in providers:
            print(f'     - {p.get("name", "Unknown")} ({p.get("type", "unknown")})')
            has_provider = True

    if not has_provider:
        print()
        print('   ⚠ NO PROJECT PROVIDER CONFIGURED')
        print('   The projects system requires a configured provider.')
        print('   See docstring at top of this file for setup instructions.')
        print()
        print('   Checking database for internal projects directly...')

        # Check if there are any internal projects in the database
        from modules.database import SessionLocal
        from modules.models import InternalProject, InternalIssue

        db = SessionLocal()
        try:
            internal_projects = db.query(InternalProject).filter(
                InternalProject.is_archived == False
            ).limit(5).all()
            internal_issues = db.query(InternalIssue).limit(5).all()

            print(f'   Internal projects in DB: {len(internal_projects)}')
            print(f'   Internal issues in DB: {db.query(InternalIssue).count()}')

            if internal_projects:
                print('   Projects:')
                for p in internal_projects[:3]:
                    print(f'     - {p.key}: {p.name}')
        finally:
            db.close()
    print()

    # ================================================================
    # LIST PROJECTS
    # ================================================================
    print('--- Projects ---')

    projects_result = await run_test(
        'List projects',
        'list_projects',
        {},
        lambda r: r.get('success', False) or 'projects' in r or isinstance(r, list),
        store_key='projects'
    )

    project_ids = []
    if projects_result:
        projects = projects_result.get('projects', projects_result if isinstance(projects_result, list) else [])
        print(f'   Found {len(projects)} project(s)')
        for p in projects[:5]:
            pid = p.get('id') or p.get('project_id') or p.get('key')
            if pid:
                project_ids.append(pid)
                name = p.get('name', p.get('title', 'Untitled'))[:50]
                print(f'     - {pid}: {name}')

    if not project_ids:
        print('   ⚠ No projects found - issue tests will be limited')
    print()

    # ================================================================
    # GET PROJECT DETAILS
    # ================================================================
    print('--- Get Project Details ---')

    if project_ids:
        await run_test(
            f'Get project details for {project_ids[0]}',
            'get_project',
            {'project_id': str(project_ids[0])},
            lambda r: r.get('success', False) or r.get('id') or r.get('key') or r.get('name')
        )
    else:
        print('   ⚠ Skipping get_project - no projects available')
    print()

    # ================================================================
    # ISSUES
    # ================================================================
    print('--- Issues ---')

    issue_ids = []

    # List issues
    issues_result = await run_test(
        'List issues',
        'list_issues',
        {'limit': 10},
        lambda r: r.get('success', False) or 'issues' in r or isinstance(r, list),
        store_key='issues'
    )

    if issues_result:
        issues = issues_result.get('issues', issues_result if isinstance(issues_result, list) else [])
        print(f'   Found {len(issues)} issue(s)')
        for i in issues[:5]:
            iid = i.get('id') or i.get('issue_id') or i.get('key')
            if iid:
                issue_ids.append(iid)
                title = i.get('title', i.get('summary', 'Untitled'))[:40]
                status = i.get('status', 'unknown')
                print(f'     - {iid}: {title} [{status}]')

    # Create a test issue if we have a project
    created_issue_id = None
    if project_ids:
        create_result = await run_test(
            f'Create test issue in project {project_ids[0]}',
            'create_issue',
            {
                'project_id': project_ids[0],
                'title': 'Smoke Test Issue - Projects System Test',
                'description': 'This is a test issue created by the projects smoke test.',
                'priority': 'medium',
            },
            lambda r: r.get('success', False) or r.get('issue_id') or r.get('id') or r.get('key'),
            store_key='created_issue'
        )
        if create_result:
            created_issue_id = create_result.get('issue_id') or create_result.get('id') or create_result.get('key')
            if created_issue_id:
                issue_ids.insert(0, created_issue_id)
                print(f'   Created issue ID: {created_issue_id}')
    else:
        print('   ⚠ Skipping issue creation - no projects available')

    # Get issue details
    if issue_ids:
        await run_test(
            f'Get issue details for {issue_ids[0]}',
            'get_issue',
            {'issue_id': str(issue_ids[0])},
            lambda r: r.get('success', False) or r.get('id') or r.get('issue_id') or r.get('title')
        )
    print()

    # ================================================================
    # ISSUE STATUS TRANSITIONS
    # ================================================================
    print('--- Status Transitions ---')

    # List available statuses
    await run_test(
        'List available statuses',
        'list_statuses',
        {'project_id': str(project_ids[0]) if project_ids else None},
        lambda r: r.get('success', False) or 'statuses' in r or isinstance(r, list)
    )

    # Transition an issue if we created one
    if created_issue_id:
        await run_test(
            f'Transition issue {created_issue_id} to in_progress',
            'transition_issue',
            {
                'issue_id': str(created_issue_id),
                'status': 'in_progress',
            },
            lambda r: r.get('success', False) or r.get('status') == 'in_progress' or 'transition' in str(r).lower()
        )
    else:
        print('   ⚠ Skipping transition test - no issue to transition')
    print()

    # ================================================================
    # ISSUE COMMENTS
    # ================================================================
    print('--- Issue Comments ---')

    comment_ids = []
    if issue_ids:
        # Add comment to issue
        comment_result = await run_test(
            f'Add comment to issue {issue_ids[0]}',
            'add_issue_comment',
            {
                'issue_id': str(issue_ids[0]),
                'body': 'This is a test comment from the projects smoke test. Testing issue comments!',
            },
            lambda r: r.get('success', False) or r.get('comment_id') or r.get('id'),
            store_key='comment'
        )
        if comment_result:
            cid = comment_result.get('comment_id') or comment_result.get('id')
            if cid:
                comment_ids.append(cid)
                print(f'   Created comment ID: {cid}')

        # List comments on issue
        await run_test(
            f'List comments on issue {issue_ids[0]}',
            'list_comments',
            {'issue_id': str(issue_ids[0])},
            lambda r: r.get('success', False) or 'comments' in r or isinstance(r, list)
        )
    else:
        print('   ⚠ Skipping comment tests - no issues available')
    print()

    # ================================================================
    # LABELS
    # ================================================================
    print('--- Labels ---')

    # List available labels
    labels_result = await run_test(
        'List available labels',
        'list_labels',
        {'project_id': str(project_ids[0]) if project_ids else None},
        lambda r: r.get('success', False) or 'labels' in r or isinstance(r, list),
        store_key='labels'
    )

    # Add labels to issue
    if issue_ids and labels_result:
        labels = labels_result.get('labels', [])
        if labels:
            label_names = [l.get('name') or l.get('id') for l in labels[:2] if l]
            if label_names:
                await run_test(
                    f'Add labels to issue {issue_ids[0]}',
                    'add_labels',
                    {
                        'issue_id': str(issue_ids[0]),
                        'labels': label_names,
                    },
                    lambda r: r.get('success', False) or 'labels' in r
                )

            # Remove one label again (folded in from smoke_test_project_tools)
            label_ids = [str(l.get('id')) for l in labels[:1] if l and l.get('id')]
            if label_ids:
                await run_test(
                    f'Remove labels from issue {issue_ids[0]}',
                    'remove_labels',
                    {
                        'issue_id': str(issue_ids[0]),
                        'label_ids': label_ids,
                    },
                    lambda r: r.get('success', False) or 'labels' in r or 'removed' in str(r).lower()
                )
        else:
            print('   ⚠ No labels available to add')
    print()

    # ================================================================
    # TEAM & ASSIGNMENTS
    # ================================================================
    print('--- Team & Assignments ---')

    # List team members
    team_result = await run_test(
        'List team members',
        'list_team_members',
        {'project_id': str(project_ids[0]) if project_ids else None},
        lambda r: r.get('success', False) or 'members' in r or 'users' in r or isinstance(r, list),
        store_key='team'
    )

    # Assign issue to team member
    if issue_ids and team_result:
        members = team_result.get('members', team_result.get('users', []))
        if members:
            member_id = members[0].get('id') or members[0].get('user_id') or members[0].get('username')
            if member_id:
                await run_test(
                    f'Assign issue {issue_ids[0]} to {member_id}',
                    'assign_issue',
                    {
                        'issue_id': str(issue_ids[0]),
                        'assignees': [str(member_id)],
                    },
                    lambda r: r.get('success', False) or 'assignees' in r or 'assigned' in str(r).lower()
                )

                # Unassign again (folded in from smoke_test_project_tools)
                await run_test(
                    f'Unassign issue {issue_ids[0]} from {member_id}',
                    'unassign_issue',
                    {
                        'issue_id': str(issue_ids[0]),
                        'assignee_ids': [str(member_id)],
                    },
                    lambda r: r.get('success', False) or 'assignees' in r or 'unassigned' in str(r).lower()
                )
        else:
            print('   ⚠ No team members available for assignment')
    print()

    # ================================================================
    # ISSUE UPDATE
    # ================================================================
    print('--- Issue Updates ---')

    if created_issue_id:
        await run_test(
            f'Update issue {created_issue_id}',
            'update_issue',
            {
                'issue_id': str(created_issue_id),
                'title': 'Smoke Test Issue - UPDATED',
                'priority': 'high',
            },
            lambda r: r.get('success', False) or r.get('updated', False) or 'issue' in r
        )
    else:
        print('   ⚠ Skipping update test - no created issue')
    print()

    # ================================================================
    # ISSUE COMPLETION & CLEANUP (folded in from smoke_test_project_tools)
    # ================================================================
    print('--- Issue Completion & Cleanup ---')

    if created_issue_id:
        await run_test(
            f'Transition issue {created_issue_id} to done',
            'transition_issue',
            {
                'issue_id': str(created_issue_id),
                'status': 'done',
            },
            lambda r: r.get('success', False) or r.get('status') == 'done'
        )
        await run_test(
            f'Delete issue {created_issue_id}',
            'delete_issue',
            {'issue_id': str(created_issue_id)},
            lambda r: r.get('success', False) or r.get('deleted') or r.get('archived')
        )
    else:
        print('   ⚠ Skipping completion/cleanup - no created issue')
    print()

    # ================================================================
    # HEALTH CHECK
    # ================================================================
    print('--- Projects Server Health ---')

    await run_test(
        'Projects server health check',
        'health_check',
        {},
        lambda r: r.get('status') == 'healthy' or r.get('success', False)
    )

    # Close client
    await client.close()

    # ================================================================
    # SUMMARY
    # ================================================================
    print()
    print('=' * 60)
    print('PROJECTS SYSTEM SMOKE TEST COMPLETE')
    print('=' * 60)
    print(f'  Passed: {tests_passed}')
    print(f'  Failed: {tests_failed}')
    print(f'  Total:  {tests_passed + tests_failed}')
    print('=' * 60)

    if tests_failed == 0:
        print('\n✓ All tests passed - Projects system is fully functional!')
    elif tests_passed > tests_failed:
        print('\n⚠ Most tests passed - Some features may need attention')
    else:
        print(f'\n✗ {tests_failed} test(s) failed - Review needed')

    return tests_failed == 0


if __name__ == '__main__':
    asyncio.run(run_smoke_test())
