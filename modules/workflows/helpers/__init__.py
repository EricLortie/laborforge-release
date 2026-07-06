"""
Workflow Helper Functions

Reusable functions that can be called from workflows via function_call nodes.
Each module provides workflow-callable wrappers prefixed with `workflow_`.

Modules:
- content_creation: Document authoring with complexity routing
- summarization: Hierarchical and map-reduce summarization
- research: Multi-source research synthesis
- notification: Multi-channel notification routing
- delegation: Agent task delegation with A2A
- social: Social room engagement
- knowledge_graph: Entity and relationship extraction
- approval: Human-in-the-loop approval workflows
- reports: Periodic report generation
- quality_assurance: Content QA and compliance
- onboarding: Agent onboarding automation
"""
from typing import Any, Dict, Optional

# Content Creation
from modules.workflows.helpers.content_creation import (
    assess_content_complexity,
    parse_outline_sections,
    assemble_document,
    workflow_assess_complexity,
    workflow_parse_outline,
    workflow_assemble_document,
    workflow_save_authored_document,
)

# Summarization
from modules.workflows.helpers.summarization import (
    assess_summarization_strategy,
    chunk_content_for_summarization,
    merge_chunk_summaries,
    extract_key_points,
    analyze_sentiment,
    detect_reasoning_only_response,
    create_skip_result,
    extract_summary_data,
    workflow_assess_summarization,
    workflow_chunk_content,
    workflow_merge_summaries,
    workflow_extract_key_points,
    workflow_analyze_sentiment,
    workflow_save_summary,
)

# Research
from modules.workflows.helpers.research import (
    plan_research_strategy,
    deduplicate_results,
    rank_results,
    format_research_context,
    extract_citations,
    workflow_plan_research,
    workflow_deduplicate_results,
    workflow_rank_results,
    workflow_format_context,
    workflow_extract_citations,
    workflow_save_research,
)

# Notification
from modules.workflows.helpers.notification import (
    plan_notification_routing,
    format_notification_for_channel,
    aggregate_delivery_results,
    workflow_plan_notification,
    workflow_format_notification,
    workflow_aggregate_results,
    workflow_log_notification,
)

# Delegation
from modules.workflows.helpers.delegation import (
    match_agents_to_task,
    select_delegation_target,
    format_task_for_delegation,
    assess_delegation_result,
    workflow_match_agents,
    workflow_select_target,
    workflow_format_task,
    workflow_assess_result,
)

# Social
from modules.workflows.helpers.social import (
    analyze_room_context,
    should_engage,
    prepare_engagement_prompt,
    workflow_analyze_room,
    workflow_should_engage,
    workflow_prepare_engagement,
)

# Knowledge Graph
from modules.workflows.helpers.knowledge_graph import (
    extract_entities_from_text,
    extract_relationships_from_text,
    prepare_entity_for_graph,
    deduplicate_with_existing,
    workflow_extract_entities,
    workflow_extract_relationships,
    workflow_prepare_entity,
    workflow_deduplicate_entities,
)

# Approval
from modules.workflows.helpers.approval import (
    create_approval_request,
    check_approval_timeout,
    process_approval_decision,
    format_approval_notification,
    workflow_create_approval,
    workflow_check_timeout,
    workflow_process_decision,
    workflow_format_notification as workflow_format_approval_notification,
)

# Reports
from modules.workflows.helpers.reports import (
    calculate_report_period,
    calculate_metric_trends,
    format_report_section,
    assemble_report,
    workflow_calculate_period,
    workflow_calculate_trends,
    workflow_format_section,
    workflow_assemble_report,
)

# Quality Assurance
from modules.workflows.helpers.quality_assurance import (
    run_basic_quality_checks,
    check_against_guidelines,
    aggregate_qa_results,
    workflow_basic_qa,
    workflow_guideline_qa,
    workflow_aggregate_qa,
)

# Onboarding
from modules.workflows.helpers.onboarding import (
    create_onboarding_checklist,
    generate_initial_memories,
    prepare_social_introduction,
    assess_onboarding_completion,
    workflow_create_checklist,
    workflow_generate_memories,
    workflow_prepare_introduction,
    workflow_assess_completion,
)


async def create_error_result(
    error_type: str,
    message: str,
    campaign_id: Optional[int] = None,
    execution_id: Optional[int] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Compatibility helper used by legacy orchestration workflows."""
    result: Dict[str, Any] = {
        "success": False,
        "error_type": error_type,
        "error_message": message,
    }
    if campaign_id is not None:
        result["campaign_id"] = campaign_id
    if execution_id is not None:
        result["execution_id"] = execution_id
    result.update(kwargs)
    return result


async def create_campaign_result(
    success: bool,
    campaign_id: int,
    execution_id: int,
    final_status: str,
    phases_completed: Optional[int] = None,
    total_phases: Optional[int] = None,
    error_message: Optional[str] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Compatibility helper for standardized campaign orchestration outputs."""
    result: Dict[str, Any] = {
        "success": success,
        "campaign_id": campaign_id,
        "execution_id": execution_id,
        "final_status": final_status,
    }
    if phases_completed is not None:
        result["phases_completed"] = phases_completed
    if total_phases is not None:
        result["total_phases"] = total_phases
    if error_message:
        result["error_message"] = error_message
    result.update(kwargs)
    return result


__all__ = [
    # Content Creation
    "assess_content_complexity",
    "parse_outline_sections",
    "assemble_document",
    "workflow_assess_complexity",
    "workflow_parse_outline",
    "workflow_assemble_document",
    "workflow_save_authored_document",
    # Summarization
    "assess_summarization_strategy",
    "chunk_content_for_summarization",
    "merge_chunk_summaries",
    "extract_key_points",
    "analyze_sentiment",
    "detect_reasoning_only_response",
    "create_skip_result",
    "create_error_result",
    "create_campaign_result",
    "extract_summary_data",
    "workflow_assess_summarization",
    "workflow_chunk_content",
    "workflow_merge_summaries",
    "workflow_extract_key_points",
    "workflow_analyze_sentiment",
    "workflow_save_summary",
    # Research
    "plan_research_strategy",
    "deduplicate_results",
    "rank_results",
    "format_research_context",
    "extract_citations",
    "workflow_plan_research",
    "workflow_deduplicate_results",
    "workflow_rank_results",
    "workflow_format_context",
    "workflow_extract_citations",
    "workflow_save_research",
    # Notification
    "plan_notification_routing",
    "format_notification_for_channel",
    "aggregate_delivery_results",
    "workflow_plan_notification",
    "workflow_format_notification",
    "workflow_aggregate_results",
    "workflow_log_notification",
    # Delegation
    "match_agents_to_task",
    "select_delegation_target",
    "format_task_for_delegation",
    "assess_delegation_result",
    "workflow_match_agents",
    "workflow_select_target",
    "workflow_format_task",
    "workflow_assess_result",
    # Social
    "analyze_room_context",
    "should_engage",
    "prepare_engagement_prompt",
    "workflow_analyze_room",
    "workflow_should_engage",
    "workflow_prepare_engagement",
    # Knowledge Graph
    "extract_entities_from_text",
    "extract_relationships_from_text",
    "prepare_entity_for_graph",
    "deduplicate_with_existing",
    "workflow_extract_entities",
    "workflow_extract_relationships",
    "workflow_prepare_entity",
    "workflow_deduplicate_entities",
    # Approval
    "create_approval_request",
    "check_approval_timeout",
    "process_approval_decision",
    "format_approval_notification",
    "workflow_create_approval",
    "workflow_check_timeout",
    "workflow_process_decision",
    "workflow_format_approval_notification",
    # Reports
    "calculate_report_period",
    "calculate_metric_trends",
    "format_report_section",
    "assemble_report",
    "workflow_calculate_period",
    "workflow_calculate_trends",
    "workflow_format_section",
    "workflow_assemble_report",
    # Quality Assurance
    "run_basic_quality_checks",
    "check_against_guidelines",
    "aggregate_qa_results",
    "workflow_basic_qa",
    "workflow_guideline_qa",
    "workflow_aggregate_qa",
    # Onboarding
    "create_onboarding_checklist",
    "generate_initial_memories",
    "prepare_social_introduction",
    "assess_onboarding_completion",
    "workflow_create_checklist",
    "workflow_generate_memories",
    "workflow_prepare_introduction",
    "workflow_assess_completion",
]
