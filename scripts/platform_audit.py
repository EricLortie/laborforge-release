#!/usr/bin/env python3
"""
Comprehensive Platform Health Audit

Checks all core agent functionality and identifies silent failures.
Run via: docker exec laborforge-dev-api-1 python scripts/platform_audit.py
"""

import asyncio
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from typing import List, Dict, Any, Tuple


def run_audit():
    from modules.database import SessionLocal
    from modules.models import (
        Agent, Ecosystem, Conversation, Message,
        MCPServerInstance, MCPToolCallLog, MCPDiscoveredTool,
        WorkflowExecution, SocialPost, SocialRoom,
        AgentMemory, Summary, LogEntry, DegradationEvent, DegradationState,
    )
    from sqlalchemy import func

    db = SessionLocal()
    now = datetime.now(timezone.utc)
    last_24h = now - timedelta(hours=24)
    last_1h = now - timedelta(hours=1)

    issues: List[str] = []
    warnings: List[str] = []

    print("=" * 70)
    print("COMPREHENSIVE PLATFORM HEALTH AUDIT")
    print(f"Time: {now.isoformat()}")
    print("=" * 70)
    print()

    # =========================================================================
    # 1. ECOSYSTEM HEALTH
    # =========================================================================
    print("1. ECOSYSTEM HEALTH")
    print("-" * 40)

    ecosystems = db.query(Ecosystem).all()
    for eco in ecosystems:
        status = "ACTIVE" if eco.is_active else "DISABLED"
        icon = "+" if eco.is_active else "X"
        print(f"  [{icon}] {eco.name} (id={eco.id}): {status}")
        if not eco.is_active:
            issues.append(f"Ecosystem {eco.name} is disabled")
    print()

    # =========================================================================
    # 2. AGENT HEALTH
    # =========================================================================
    print("2. AGENT HEALTH")
    print("-" * 40)

    agents = db.query(Agent).all()
    enabled_agents = [a for a in agents if a.enabled]
    disabled_agents = [a for a in agents if not a.enabled]

    print(f"  Total agents: {len(agents)}")
    print(f"  Enabled: {len(enabled_agents)}")
    print(f"  Disabled: {len(disabled_agents)}")

    if disabled_agents:
        print(f"\n  Disabled agents:")
        # Check if disabled by degradation (critical) or intentionally (informational)
        for a in disabled_agents[:10]:
            deg_state = db.query(DegradationState).filter(
                DegradationState.scope == "agent",
                DegradationState.entity_id == a.id
            ).first()
            if deg_state:
                print(f"    [X] {a.name} (eco={a.ecosystem_id}) - DEGRADED: {deg_state.status}")
                issues.append(f"Agent {a.name} is disabled (degraded)")
            else:
                print(f"    [-] {a.name} (eco={a.ecosystem_id}) - intentionally dormant")
                # Don't add to issues - intentionally disabled

    # Check agents with missing/invalid models (exclude external providers)
    agents_without_model = [
        a for a in enabled_agents
        if (not a.model or not a.provider) and a.provider != "external"
    ]
    if agents_without_model:
        print(f"\n  Agents without model config:")
        for a in agents_without_model[:5]:
            print(f"    [!] {a.name}: provider={a.provider}, model={a.model}")
            issues.append(f"Agent {a.name} has no model configured")
    print()

    # =========================================================================
    # 3. AGENT ACTIVITY (Last 24h)
    # =========================================================================
    print("3. AGENT ACTIVITY (Last 24h)")
    print("-" * 40)

    # Get agents with conversation activity in last 24h
    active_agent_ids = set(
        agent_id for (agent_id,) in db.query(
            Conversation.agent_id
        ).filter(
            Conversation.last_activity_at >= last_24h,
            Conversation.agent_id != None
        ).distinct().all()
    )
    inactive_enabled = [a for a in enabled_agents if a.id not in active_agent_ids]

    print(f"  Agents with messages (24h): {len(active_agent_ids)}")
    print(f"  Enabled but inactive (24h): {len(inactive_enabled)}")

    if inactive_enabled and len(inactive_enabled) <= 15:
        print(f"\n  Inactive enabled agents:")
        for a in inactive_enabled[:10]:
            print(f"    [?] {a.name} (eco={a.ecosystem_id})")
            if a.ecosystem_id == 1:  # System agents should be active
                warnings.append(f"System agent {a.name} had no activity in 24h")
    print()

    # =========================================================================
    # 4. TOOL EXECUTION
    # =========================================================================
    print("4. TOOL EXECUTION (Last 24h)")
    print("-" * 40)

    tool_calls_24h = db.query(MCPToolCallLog).filter(
        MCPToolCallLog.timestamp >= last_24h
    ).all()

    successful = [t for t in tool_calls_24h if t.success]
    failed = [t for t in tool_calls_24h if not t.success]

    total_calls = len(tool_calls_24h)
    success_rate = 100 * len(successful) / max(1, total_calls)

    print(f"  Total tool calls: {total_calls}")
    print(f"  Successful: {len(successful)} ({success_rate:.1f}%)")
    print(f"  Failed: {len(failed)}")

    if total_calls == 0:
        issues.append("No tool calls in last 24h - agents may not be using tools")
    elif len(failed) > len(successful) * 0.1:  # >10% failure rate
        warnings.append(f"High tool failure rate: {len(failed)}/{total_calls}")

    # Group failures by tool
    if failed:
        failure_by_tool: Dict[str, int] = defaultdict(int)
        for t in failed:
            failure_by_tool[t.tool_name] += 1
        print(f"\n  Top failing tools:")
        for tool, count in sorted(failure_by_tool.items(), key=lambda x: -x[1])[:5]:
            print(f"    [X] {tool}: {count} failures")
    print()

    # =========================================================================
    # 5. MCP SERVER HEALTH
    # =========================================================================
    print("5. MCP SERVER HEALTH")
    print("-" * 40)

    mcp_instances = db.query(MCPServerInstance).all()
    healthy = [i for i in mcp_instances if i.status in ("healthy", "active")]
    unhealthy = [i for i in mcp_instances if i.status not in ("healthy", "active")]

    print(f"  Total MCP instances: {len(mcp_instances)}")
    print(f"  Healthy/Active: {len(healthy)}")
    print(f"  Unhealthy: {len(unhealthy)}")

    # Optional servers that require external services
    OPTIONAL_SERVERS = {"vision", "browser", "federation", "claude", "playwright"}

    if unhealthy:
        print(f"\n  Unhealthy servers:")
        for i in unhealthy[:10]:
            name_lower = i.instance_name.lower()
            is_optional = any(opt in name_lower for opt in OPTIONAL_SERVERS)
            marker = "~" if is_optional else "X"  # ~ for optional, X for critical
            print(f"    [{marker}] {i.instance_name}: {i.status}")
            if i.last_error:
                error_msg = i.last_error[:60] + "..." if len(i.last_error) > 60 else i.last_error
                print(f"        Error: {error_msg}")
            if not is_optional:
                issues.append(f"MCP server {i.instance_name} is {i.status}")
            else:
                warnings.append(f"Optional MCP server {i.instance_name} is {i.status}")
    print()

    # =========================================================================
    # 6. WORKFLOW EXECUTION
    # =========================================================================
    print("6. WORKFLOW EXECUTION (Last 24h)")
    print("-" * 40)

    workflows = db.query(WorkflowExecution).filter(
        WorkflowExecution.started_at >= last_24h
    ).all()

    wf_completed = [w for w in workflows if w.status == "completed"]
    wf_failed = [w for w in workflows if w.status == "failed"]
    wf_running = [w for w in workflows if w.status in ("running", "pending")]

    print(f"  Workflow runs (24h): {len(workflows)}")
    print(f"  Completed: {len(wf_completed)}")
    print(f"  Failed: {len(wf_failed)}")
    print(f"  Running/Pending: {len(wf_running)}")

    if len(workflows) == 0:
        warnings.append("No workflow runs in last 24h")
    if wf_failed:
        warnings.append(f"{len(wf_failed)} workflows failed in last 24h")
    print()

    # =========================================================================
    # 7. SOCIAL ACTIVITY
    # =========================================================================
    print("7. SOCIAL ACTIVITY (Last 24h)")
    print("-" * 40)

    # Top-level posts (no parent)
    posts = db.query(SocialPost).filter(
        SocialPost.created_at >= last_24h,
        SocialPost.parent_post_id == None
    ).count()
    # Replies/comments (have parent_post_id)
    comments = db.query(SocialPost).filter(
        SocialPost.created_at >= last_24h,
        SocialPost.parent_post_id != None
    ).count()
    rooms = db.query(SocialRoom).count()

    print(f"  New posts (24h): {posts}")
    print(f"  New comments (24h): {comments}")
    print(f"  Total rooms: {rooms}")

    if posts == 0 and comments == 0:
        warnings.append("No social activity in last 24h")
    print()

    # =========================================================================
    # 8. MEMORY & SUMMARIZATION
    # =========================================================================
    print("8. MEMORY & SUMMARIZATION (Last 24h)")
    print("-" * 40)

    memories = db.query(AgentMemory).filter(AgentMemory.created_at >= last_24h).count()
    summaries = db.query(Summary).filter(
        Summary.created_at >= last_24h
    ).count()

    print(f"  New memories (24h): {memories}")
    print(f"  New summaries (24h): {summaries}")

    if memories == 0:
        warnings.append("No new memories created in last 24h")
    print()

    # =========================================================================
    # 9. CONVERSATION HEALTH
    # =========================================================================
    print("9. CONVERSATION HEALTH (Last 24h)")
    print("-" * 40)

    conversations = db.query(Conversation).filter(
        Conversation.created_at >= last_24h
    ).all()

    conv_with_responses = db.query(Conversation.id).join(
        Message, Message.conversation_id == Conversation.id
    ).filter(
        Conversation.created_at >= last_24h,
        Message.role == "assistant"
    ).distinct().count()

    print(f"  New conversations (24h): {len(conversations)}")
    print(f"  Conversations with agent responses: {conv_with_responses}")

    if len(conversations) > 0:
        response_rate = 100 * conv_with_responses / len(conversations)
        print(f"  Response rate: {response_rate:.1f}%")
        if response_rate < 90:
            warnings.append(f"Low conversation response rate: {response_rate:.1f}%")
    print()

    # =========================================================================
    # 10. ERROR LOG ANALYSIS
    # =========================================================================
    print("10. ERROR LOG ANALYSIS (Last 24h)")
    print("-" * 40)

    try:
        # LogEntry.level is integer: 10=DEBUG, 20=INFO, 30=WARNING, 40=ERROR, 50=CRITICAL
        errors = db.query(LogEntry).filter(
            LogEntry.timestamp >= last_24h,
            LogEntry.level >= 40  # ERROR or CRITICAL
        ).all()

        print(f"  Error log entries: {len(errors)}")

        if errors:
            # Group by category
            by_category: Dict[str, int] = defaultdict(int)
            for e in errors:
                cat = e.category or "unknown"
                by_category[cat] += 1

            print(f"\n  Errors by category:")
            for cat, count in sorted(by_category.items(), key=lambda x: -x[1])[:5]:
                print(f"    {cat}: {count}")

            if len(errors) > 500:
                issues.append(f"{len(errors)} error log entries in last 24h")
            elif len(errors) > 100:
                warnings.append(f"{len(errors)} error log entries in last 24h")
    except Exception as e:
        print(f"  Could not query logs: {e}")
    print()

    # =========================================================================
    # 11. DEGRADATION EVENTS
    # =========================================================================
    print("11. DEGRADATION EVENTS (Last 24h)")
    print("-" * 40)

    try:
        degradations = db.query(DegradationEvent).filter(
            DegradationEvent.created_at >= last_24h
        ).all()

        print(f"  Degradation events: {len(degradations)}")

        if degradations:
            by_type: Dict[str, int] = defaultdict(int)
            for d in degradations:
                by_type[d.event_type or "unknown"] += 1

            print(f"\n  By type:")
            for t, count in sorted(by_type.items(), key=lambda x: -x[1])[:5]:
                print(f"    {t}: {count}")

            if len(degradations) > 10:
                issues.append(f"{len(degradations)} degradation events in last 24h")
    except Exception as e:
        print(f"  Could not query degradation events: {e}")
    print()

    # =========================================================================
    # 12. TOOL DISCOVERY COVERAGE
    # =========================================================================
    print("12. TOOL DISCOVERY COVERAGE")
    print("-" * 40)

    discovered_tools = db.query(MCPDiscoveredTool).count()
    tools_by_server = db.query(
        MCPDiscoveredTool.server_instance_id,
        func.count(MCPDiscoveredTool.id)
    ).group_by(MCPDiscoveredTool.server_instance_id).all()

    servers_with_tools = len([s for s in tools_by_server if s[1] > 0])
    servers_without_tools = len(mcp_instances) - servers_with_tools

    print(f"  Total discovered tools: {discovered_tools}")
    print(f"  Servers with tools: {servers_with_tools}")
    print(f"  Servers without tools: {servers_without_tools}")

    if servers_without_tools > 5:
        warnings.append(f"{servers_without_tools} MCP servers have no discovered tools")
    print()

    # =========================================================================
    # SUMMARY
    # =========================================================================
    print("=" * 70)
    print("AUDIT SUMMARY")
    print("=" * 70)
    print()

    if issues:
        print(f"CRITICAL ISSUES ({len(issues)}):")
        for i, issue in enumerate(issues[:15], 1):
            print(f"  {i}. {issue}")
        print()

    if warnings:
        print(f"WARNINGS ({len(warnings)}):")
        for i, warning in enumerate(warnings[:15], 1):
            print(f"  {i}. {warning}")
        print()

    if not issues and not warnings:
        print("[+] No critical issues or warnings detected")
        print()

    # Health score
    issue_weight = len(issues) * 2
    warning_weight = len(warnings)
    score = max(0, 100 - (issue_weight * 5) - (warning_weight * 2))

    print(f"HEALTH SCORE: {score}/100")
    if score >= 90:
        print("STATUS: HEALTHY")
    elif score >= 70:
        print("STATUS: DEGRADED")
    else:
        print("STATUS: CRITICAL")

    db.close()
    return score, issues, warnings


if __name__ == "__main__":
    run_audit()
