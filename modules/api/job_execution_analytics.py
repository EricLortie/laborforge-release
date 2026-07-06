"""
Job Execution Analytics API

Provides comprehensive numeric reporting on job executions, tool calls,
workflow runs, and output production (summaries, memories, social posts).

This endpoint answers: "What did our scheduled jobs actually DO?"
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, List
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, text, and_, or_, Integer
from pydantic import BaseModel

from modules.database import get_db
from modules.api.auth import get_current_superuser
from modules.models import (
    User, Task, MCPToolCallLog, Conversation, Message,
    SocialPost, SocialReaction,
    Summary, MemoryEntry, MemoryExtractionTracking,
    WorkflowExecution, LangGraphWorkflow,
    Agent, JobInstall, AgentJobAssignment, JobTemplate,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/job-analytics", tags=["Job Analytics"])


class JobExecutionSummary(BaseModel):
    """Summary of job execution activity."""
    period_hours: int
    generated_at: str

    # Task execution
    tasks_total: int
    tasks_by_status: Dict[str, int]
    tasks_by_type: Dict[str, int]

    # Tool calls
    tool_calls_total: int
    tool_calls_successful: int
    tool_calls_failed: int
    tool_calls_by_tool: Dict[str, int]
    tool_calls_by_agent: Dict[str, int]

    # Workflow execution
    workflow_runs_total: int
    workflow_runs_by_status: Dict[str, int]
    workflow_runs_by_workflow: Dict[str, int]

    # Output production
    summaries_created: int
    memories_created: int
    memory_extractions_completed: int
    memory_extractions_pending: int
    social_posts_created: int
    social_comments_created: int
    social_reactions_created: int

    # Conversations
    conversations_created: int
    messages_created: int
    agent_messages: int

    # Job-specific
    job_scheduled_work_completed: int
    job_scheduled_work_by_job: Dict[str, int]


class ToolCallDetail(BaseModel):
    """Detailed tool call breakdown."""
    tool_name: str
    call_count: int
    success_count: int
    failure_count: int
    success_rate: float
    avg_duration_ms: Optional[float]
    agents_using: List[str]


class JobTypeBreakdown(BaseModel):
    """Breakdown by job type."""
    job_slug: str
    job_display_name: str
    executions: int
    tool_calls: int
    unique_tools_used: int
    agents_assigned: int


@router.get("/summary", response_model=JobExecutionSummary)
async def get_job_execution_summary(
    hours: int = Query(24, ge=1, le=168, description="Hours to look back"),
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """
    Get comprehensive job execution analytics.

    Returns numeric breakdown of:
    - Tasks executed by type and status
    - Tool calls with success/failure rates
    - Workflow executions
    - Output production (summaries, memories, social posts)
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

    # === TASK EXECUTION ===
    task_query = db.query(Task).filter(Task.updated_at >= cutoff)
    if ecosystem_id:
        task_query = task_query.filter(Task.ecosystem_id == ecosystem_id)

    tasks = task_query.all()
    tasks_by_status = {}
    tasks_by_type = {}
    job_scheduled_work_count = 0

    for task in tasks:
        status = task.status or "unknown"
        task_type = task.action_type or "unknown"
        tasks_by_status[status] = tasks_by_status.get(status, 0) + 1
        tasks_by_type[task_type] = tasks_by_type.get(task_type, 0) + 1
        if task_type == "job_scheduled_work" and status == "completed":
            job_scheduled_work_count += 1

    # === TOOL CALLS ===
    tool_query = db.query(MCPToolCallLog).filter(MCPToolCallLog.timestamp >= cutoff)
    if ecosystem_id:
        tool_query = tool_query.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)

    tool_calls = tool_query.all()
    tool_calls_by_tool = {}
    tool_calls_by_agent = {}
    tool_success = 0
    tool_failed = 0

    # Get agent names for lookup
    agent_names = {a.id: a.name for a in db.query(Agent.id, Agent.name).all()}

    for tc in tool_calls:
        tool_name = tc.tool_name or "unknown"
        tool_calls_by_tool[tool_name] = tool_calls_by_tool.get(tool_name, 0) + 1

        agent_name = agent_names.get(tc.agent_id, f"agent_{tc.agent_id}")
        tool_calls_by_agent[agent_name] = tool_calls_by_agent.get(agent_name, 0) + 1

        if tc.success:
            tool_success += 1
        else:
            tool_failed += 1

    # === WORKFLOW EXECUTION ===
    wf_query = db.query(WorkflowExecution).filter(WorkflowExecution.started_at >= cutoff)
    if ecosystem_id:
        wf_query = wf_query.filter(WorkflowExecution.ecosystem_id == ecosystem_id)

    workflow_runs = wf_query.all()
    wf_by_status = {}
    wf_by_workflow = {}

    # Get workflow names
    wf_names = {w.id: w.name for w in db.query(LangGraphWorkflow.id, LangGraphWorkflow.name).all()}

    for wf in workflow_runs:
        status = wf.status or "unknown"
        wf_by_status[status] = wf_by_status.get(status, 0) + 1

        wf_name = wf_names.get(wf.workflow_id, f"workflow_{wf.workflow_id}")
        wf_by_workflow[wf_name] = wf_by_workflow.get(wf_name, 0) + 1

    # === OUTPUT PRODUCTION ===
    # Summaries
    summary_count = db.query(func.count(Summary.id)).filter(
        Summary.created_at >= cutoff
    ).scalar() or 0
    if ecosystem_id:
        summary_count = db.query(func.count(Summary.id)).filter(
            Summary.created_at >= cutoff,
            Summary.ecosystem_id == ecosystem_id
        ).scalar() or 0

    # Memories
    memory_count = db.query(func.count(MemoryEntry.id)).filter(
        MemoryEntry.created_at >= cutoff
    ).scalar() or 0
    if ecosystem_id:
        memory_count = db.query(func.count(MemoryEntry.id)).filter(
            MemoryEntry.created_at >= cutoff,
            MemoryEntry.ecosystem_id == ecosystem_id
        ).scalar() or 0

    # Memory extractions
    extraction_completed = db.query(func.count(MemoryExtractionTracking.id)).filter(
        MemoryExtractionTracking.status == "completed",
        MemoryExtractionTracking.updated_at >= cutoff
    ).scalar() or 0

    extraction_pending = db.query(func.count(MemoryExtractionTracking.id)).filter(
        MemoryExtractionTracking.status == "pending"
    ).scalar() or 0

    # Social posts
    posts_count = db.query(func.count(SocialPost.id)).filter(
        SocialPost.created_at >= cutoff
    ).scalar() or 0
    if ecosystem_id:
        posts_count = db.query(func.count(SocialPost.id)).filter(
            SocialPost.created_at >= cutoff,
            SocialPost.ecosystem_id == ecosystem_id
        ).scalar() or 0

    # Social comments (posts with parent_post_id = replies/comments)
    comments_count = db.query(func.count(SocialPost.id)).filter(
        SocialPost.created_at >= cutoff,
        SocialPost.parent_post_id.isnot(None)
    ).scalar() or 0

    # Social reactions
    reactions_count = db.query(func.count(SocialReaction.id)).filter(
        SocialReaction.created_at >= cutoff
    ).scalar() or 0

    # === CONVERSATIONS ===
    conv_count = db.query(func.count(Conversation.id)).filter(
        Conversation.created_at >= cutoff
    ).scalar() or 0
    if ecosystem_id:
        conv_count = db.query(func.count(Conversation.id)).filter(
            Conversation.created_at >= cutoff,
            Conversation.ecosystem_id == ecosystem_id
        ).scalar() or 0

    msg_count = db.query(func.count(Message.id)).filter(
        Message.timestamp >= cutoff
    ).scalar() or 0

    agent_msg_count = db.query(func.count(Message.id)).filter(
        Message.timestamp >= cutoff,
        Message.role == "assistant"
    ).scalar() or 0

    # === JOB SCHEDULED WORK BREAKDOWN ===
    # Get job_scheduled_work tasks and try to correlate with job templates
    job_work_by_job = {}
    job_work_tasks = db.query(Task).filter(
        Task.action_type == "job_scheduled_work",
        Task.updated_at >= cutoff,
        Task.status == "completed"
    ).all()

    for task in job_work_tasks:
        # Try to extract job info from input_data
        input_data = task.input_data or {}
        job_slug = input_data.get("job_slug") or input_data.get("job_template_slug") or "unknown"
        job_work_by_job[job_slug] = job_work_by_job.get(job_slug, 0) + 1

    return JobExecutionSummary(
        period_hours=hours,
        generated_at=datetime.now(timezone.utc).isoformat(),

        tasks_total=len(tasks),
        tasks_by_status=tasks_by_status,
        tasks_by_type=tasks_by_type,

        tool_calls_total=len(tool_calls),
        tool_calls_successful=tool_success,
        tool_calls_failed=tool_failed,
        tool_calls_by_tool=dict(sorted(tool_calls_by_tool.items(), key=lambda x: -x[1])[:20]),
        tool_calls_by_agent=dict(sorted(tool_calls_by_agent.items(), key=lambda x: -x[1])[:20]),

        workflow_runs_total=len(workflow_runs),
        workflow_runs_by_status=wf_by_status,
        workflow_runs_by_workflow=dict(sorted(wf_by_workflow.items(), key=lambda x: -x[1])[:20]),

        summaries_created=summary_count,
        memories_created=memory_count,
        memory_extractions_completed=extraction_completed,
        memory_extractions_pending=extraction_pending,
        social_posts_created=posts_count,
        social_comments_created=comments_count,
        social_reactions_created=reactions_count,

        conversations_created=conv_count,
        messages_created=msg_count,
        agent_messages=agent_msg_count,

        job_scheduled_work_completed=job_scheduled_work_count,
        job_scheduled_work_by_job=job_work_by_job,
    )


@router.get("/tool-calls", response_model=List[ToolCallDetail])
async def get_tool_call_analytics(
    hours: int = Query(24, ge=1, le=168),
    ecosystem_id: Optional[int] = Query(None),
    min_calls: int = Query(1, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """Get detailed tool call analytics grouped by tool."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

    query = db.query(
        MCPToolCallLog.tool_name,
        func.count(MCPToolCallLog.id).label("call_count"),
        func.sum(func.cast(MCPToolCallLog.success, Integer)).label("success_count"),
        func.avg(MCPToolCallLog.duration_ms).label("avg_duration"),
    ).filter(
        MCPToolCallLog.timestamp >= cutoff
    ).group_by(
        MCPToolCallLog.tool_name
    ).having(
        func.count(MCPToolCallLog.id) >= min_calls
    ).order_by(
        func.count(MCPToolCallLog.id).desc()
    )

    if ecosystem_id:
        query = query.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)

    results = []
    agent_names = {a.id: a.name for a in db.query(Agent.id, Agent.name).all()}

    for row in query.limit(50).all():
        tool_name = row.tool_name
        call_count = row.call_count or 0
        success_count = row.success_count or 0
        failure_count = call_count - success_count

        # Get agents using this tool
        agents_query = db.query(MCPToolCallLog.agent_id).filter(
            MCPToolCallLog.tool_name == tool_name,
            MCPToolCallLog.timestamp >= cutoff
        ).distinct().limit(10)

        agents_using = [
            agent_names.get(r.agent_id, f"agent_{r.agent_id}")
            for r in agents_query.all()
        ]

        results.append(ToolCallDetail(
            tool_name=tool_name,
            call_count=call_count,
            success_count=success_count,
            failure_count=failure_count,
            success_rate=round((success_count / call_count * 100) if call_count > 0 else 0, 2),
            avg_duration_ms=round(row.avg_duration, 2) if row.avg_duration else None,
            agents_using=agents_using,
        ))

    return results


@router.get("/gaps")
async def get_production_gaps(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """
    Identify gaps between expected and actual output production.

    Compares what SHOULD exist vs what DOES exist.
    """
    from modules.models import Content, EcosystemDocument

    # Documents vs Summaries
    total_docs = db.query(func.count(Content.id)).filter(
        Content.vector_processing_status == "completed"
    ).scalar() or 0

    total_summaries = db.query(func.count(Summary.id)).filter(
        Summary.subject_type == "document",
        Summary.status.notin_(["draft", "archived"])
    ).scalar() or 0

    # Conversations vs Memory Extractions
    total_conversations = db.query(func.count(Conversation.id)).scalar() or 0

    memory_extractions_completed = db.query(func.count(MemoryExtractionTracking.id)).filter(
        MemoryExtractionTracking.status == "completed"
    ).scalar() or 0

    memory_extractions_pending = db.query(func.count(MemoryExtractionTracking.id)).filter(
        MemoryExtractionTracking.status == "pending"
    ).scalar() or 0

    # Memories created
    total_memories = db.query(func.count(MemoryEntry.id)).scalar() or 0

    # Social posts vs agents with social jobs
    agents_with_social = db.query(func.count(AgentJobAssignment.id)).join(
        JobInstall, AgentJobAssignment.job_install_id == JobInstall.id
    ).join(
        JobTemplate, JobInstall.release_id == JobTemplate.id  # Simplified - actual join is more complex
    ).scalar() or 0  # This is a rough estimate

    total_social_posts = db.query(func.count(SocialPost.id)).filter(
        SocialPost.parent_post_id.is_(None)  # Top-level posts only
    ).scalar() or 0
    total_social_comments = db.query(func.count(SocialPost.id)).filter(
        SocialPost.parent_post_id.isnot(None)  # Replies/comments
    ).scalar() or 0

    # Job scheduled work in last 24h
    cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)
    job_work_completed = db.query(func.count(Task.id)).filter(
        Task.action_type == "job_scheduled_work",
        Task.status == "completed",
        Task.updated_at >= cutoff_24h
    ).scalar() or 0

    # Tool calls in last 24h
    tool_calls_24h = db.query(func.count(MCPToolCallLog.id)).filter(
        MCPToolCallLog.timestamp >= cutoff_24h
    ).scalar() or 0

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "gaps": {
            "summaries": {
                "documents_vectorized": total_docs,
                "summaries_created": total_summaries,
                "gap": total_docs - total_summaries,
                "gap_percent": round((total_docs - total_summaries) / max(total_docs, 1) * 100, 1),
                "status": "OK" if total_summaries >= total_docs * 0.9 else "MISSING",
            },
            "memory_extractions": {
                "conversations_total": total_conversations,
                "extractions_completed": memory_extractions_completed,
                "extractions_pending": memory_extractions_pending,
                "status": "OK" if memory_extractions_pending < 50 else "BACKLOGGED",
            },
            "memories": {
                "conversations_total": total_conversations,
                "memories_created": total_memories,
                "expected_minimum": total_conversations * 2,
                "status": "OK" if total_memories >= total_conversations else "LOW",
            },
            "social": {
                "posts_created": total_social_posts,
                "comments_created": total_social_comments,
                "status": "OK" if total_social_posts > 0 else "NONE",
            },
        },
        "activity_24h": {
            "job_scheduled_work_completed": job_work_completed,
            "tool_calls": tool_calls_24h,
            "tools_per_job": round(tool_calls_24h / max(job_work_completed, 1), 2),
        },
        "health_indicators": {
            "summary_pipeline": "healthy" if total_summaries >= total_docs * 0.5 else "broken",
            "memory_pipeline": "healthy" if memory_extractions_pending < 100 else "broken",
            "social_pipeline": "healthy" if total_social_posts > 0 else "inactive",
            "job_execution": "healthy" if job_work_completed > 0 else "inactive",
        },
    }
