"""
Content Engagement Smoke Test via External Agent Integration

Tests content comments, reactions, and engagement tracking via MCP tools.
This tests the polymorphic Comment and Reaction models with subject_type='content'.
"""
import asyncio
import json

from tests._smoke_harness import bootstrap_platform_client, parse_mcp_result


async def run_smoke_test():
    print('=== Content Engagement Smoke Test via External Agent Integration ===')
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
                if 'not found' in error_msg.lower():
                    print(f'   ⚠ SKIP - Tool not registered')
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
    # DISCOVER AVAILABLE CONTENT TOOLS
    # ================================================================
    print('--- Discovering Content Tools ---')

    tools_result = await client.list_available_tools()
    content_tools = [t for t in tools_result if 'content' in t.get('name', '').lower()
                     or 'document' in t.get('name', '').lower()
                     or 'comment' in t.get('name', '').lower()
                     or 'reaction' in t.get('name', '').lower()
                     or 'engage' in t.get('name', '').lower()]

    print(f'   Found {len(content_tools)} content/engagement-related tools')
    if content_tools:
        print('   Tools:')
        for t in content_tools[:20]:
            print(f'     - {t.get("name")}')
        if len(content_tools) > 20:
            print(f'     ... and {len(content_tools) - 20} more')
    print()

    # ================================================================
    # FIND EXISTING CONTENT
    # ================================================================
    print('--- Finding Content to Engage With ---')

    # List ecosystem content
    search_result = await run_test(
        'List ecosystem content',
        'list_ecosystem_content',
        {'limit': 10},
        lambda r: r.get('status') == 'success' or 'content' in r or 'items' in r or isinstance(r, list),
        store_key='content'
    )

    content_ids = []
    if search_result:
        # Handle different response formats
        items = (
            search_result.get('content') or
            search_result.get('items') or
            search_result.get('documents') or
            (search_result if isinstance(search_result, list) else [])
        )
        print(f'   Found {len(items)} content items')
        for item in items[:5]:
            content_id = item.get('id') or item.get('content_id') or item.get('document_id')
            if content_id:
                content_ids.append(content_id)
                title = item.get('title', 'Untitled')[:50]
                print(f'     - ID {content_id}: {title}')

    if not content_ids:
        # Fallback: query database directly to get content IDs
        print('   Checking database for content...')
        from modules.database import SessionLocal
        from modules.models import Content
        db = SessionLocal()
        try:
            contents = db.query(Content).limit(10).all()
            for c in contents:
                content_ids.append(c.id)
            if content_ids:
                print(f'   Found {len(content_ids)} content items in database')
        finally:
            db.close()

    if not content_ids:
        print('   ⚠ No content found - some tests will be skipped')
    print()

    # ================================================================
    # CONTENT COMMENTS
    # ================================================================
    print('--- Content Comments ---')

    comment_ids = []
    if content_ids:
        # Add comments to different content items
        for i, content_id in enumerate(content_ids[:3]):
            comment_result = await run_test(
                f'Add comment to content {content_id}',
                'add_content_comment',
                {
                    'content_id': content_id,
                    'text': f'This is a test comment #{i+1} from Claude Code smoke test. Testing content engagement!',
                },
                lambda r: r.get('status') == 'success' or r.get('comment_id') or r.get('id'),
                store_key=f'comment_{content_id}'
            )
            if comment_result:
                cid = comment_result.get('comment_id') or comment_result.get('id')
                if cid:
                    comment_ids.append(cid)
                    print(f'   Created comment ID: {cid}')

        # Get comments on content (via get_content_engagement with include_comments)
        if content_ids:
            await run_test(
                f'Get comments on content {content_ids[0]}',
                'get_content_engagement',
                {'content_id': content_ids[0], 'include_comments': True, 'include_reactions': False},
                lambda r: r.get('status') == 'success' and 'comments' in r
            )
    else:
        print('   ⚠ Skipping comment tests - no content available')

    # ================================================================
    # CONTENT REACTIONS
    # ================================================================
    print()
    print('--- Content Reactions ---')

    if content_ids:
        # Add reactions to content (valid: appreciate, curious, insightful, inspiring, playful)
        reaction_types = ['appreciate', 'curious', 'insightful', 'inspiring']
        for i, content_id in enumerate(content_ids[:4]):
            reaction_type = reaction_types[i % len(reaction_types)]
            await run_test(
                f'Add {reaction_type} reaction to content {content_id}',
                'react_to_content',
                {
                    'content_id': content_id,
                    'reaction_type': reaction_type,
                },
                lambda r: r.get('status') == 'success' or r.get('reaction_id') or 'reaction' in str(r).lower()
            )

        # Get content engagement (includes reactions)
        await run_test(
            f'Get content engagement for {content_ids[0]}',
            'get_content_engagement',
            {'content_id': content_ids[0]},
            lambda r: r.get('status') == 'success' or 'reactions' in r or 'engagement' in r
        )
    else:
        print('   ⚠ Skipping reaction tests - no content available')

    # ================================================================
    # REPLY TO COMMENTS (NESTED COMMENTS)
    # ================================================================
    print()
    print('--- Nested Comments (Replies) ---')

    if comment_ids and content_ids:
        await run_test(
            f'Reply to comment {comment_ids[0]}',
            'add_content_comment',
            {
                'content_id': content_ids[0],
                'text': 'This is a reply to the previous comment - testing nested comments!',
                'reply_to_comment_id': comment_ids[0],
            },
            lambda r: r.get('status') == 'success' or r.get('comment_id') or r.get('id')
        )
    else:
        print('   ⚠ Skipping nested comment test - no comments to reply to')

    # ================================================================
    # ENGAGEMENT STATS
    # ================================================================
    print()
    print('--- Engagement Stats ---')

    # Get content discussions
    await run_test(
        'Get content discussions',
        'get_content_discussions',
        {'limit': 10},
        lambda r: r.get('status') == 'success' or 'discussions' in r or isinstance(r, list)
    )

    # Get trending content
    await run_test(
        'Get trending content',
        'get_trending_content',
        {'limit': 5},
        lambda r: r.get('status') == 'success' or 'content' in r or 'trending' in r or isinstance(r, list)
    )

    # Get agent mentions
    await run_test(
        'Get agent mentions',
        'get_agent_mentions',
        {'limit': 10},
        lambda r: r.get('status') == 'success' or 'mentions' in r or isinstance(r, list)
    )

    # ================================================================
    # CROSS-ECOSYSTEM CONTENT ENGAGEMENT
    # ================================================================
    print()
    print('--- Cross-Ecosystem Engagement ---')

    # Get public content (cross-ecosystem)
    await run_test(
        'Get public content (cross-ecosystem)',
        'get_public_content',
        {'limit': 5},
        lambda r: r.get('status') == 'success' or 'content' in r or isinstance(r, list)
    )

    # ================================================================
    # HEALTH CHECK
    # ================================================================
    print()
    print('--- Content Server Health ---')

    await run_test(
        'Content server health check',
        'health_check',
        {},
        lambda r: r.get('status') == 'healthy' or r.get('success', False)
    )

    # Close client
    await client.close()

    # ================================================================
    # VERIFY DATABASE STATE
    # ================================================================
    print()
    print('--- Verifying Database State ---')

    from modules.database import SessionLocal
    from modules.models import Comment, Reaction
    from sqlalchemy import func

    db = SessionLocal()
    try:
        # Check comments by subject type
        comment_counts = db.query(
            Comment.subject_type,
            func.count(Comment.id)
        ).group_by(Comment.subject_type).all()

        print('   Comments by subject_type:')
        total_comments = 0
        for subject_type, count in comment_counts:
            print(f'     {subject_type}: {count}')
            total_comments += count
        if not comment_counts:
            print('     (none)')

        # Check reactions by subject type
        reaction_counts = db.query(
            Reaction.subject_type,
            func.count(Reaction.id)
        ).group_by(Reaction.subject_type).all()

        print('   Reactions by subject_type:')
        total_reactions = 0
        for subject_type, count in reaction_counts:
            print(f'     {subject_type}: {count}')
            total_reactions += count
        if not reaction_counts:
            print('     (none)')

        # Content-specific counts
        content_comments = db.query(Comment).filter(Comment.subject_type == 'content').count()
        content_reactions = db.query(Reaction).filter(Reaction.subject_type == 'content').count()

        print()
        print(f'   Content engagement totals:')
        print(f'     Content comments: {content_comments}')
        print(f'     Content reactions: {content_reactions}')

    finally:
        db.close()

    # ================================================================
    # SUMMARY
    # ================================================================
    print()
    print('=' * 60)
    print('CONTENT ENGAGEMENT SMOKE TEST COMPLETE')
    print('=' * 60)
    print(f'  Passed: {tests_passed}')
    print(f'  Failed: {tests_failed}')
    print(f'  Total:  {tests_passed + tests_failed}')
    print('=' * 60)

    if tests_failed == 0:
        print('\n✓ All tests passed - Content engagement is fully functional!')
    elif tests_passed > tests_failed:
        print('\n⚠ Most tests passed - Some features may need attention')
    else:
        print(f'\n✗ {tests_failed} test(s) failed - Review needed')

    return tests_failed == 0


if __name__ == '__main__':
    asyncio.run(run_smoke_test())
