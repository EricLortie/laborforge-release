#!/usr/bin/env python3
"""
Batch update job packages with required_capabilities based on their tool_policy.

Maps tools from tool_policy.always_include to capabilities using the taxonomy.
"""

import json
import yaml
from pathlib import Path
from typing import Dict, List, Set


# Tool to capability mapping based on capability_taxonomy.yaml
TOOL_CAPABILITY_MAP: Dict[str, List[str]] = {
    # Content tools
    "vector_search_documents": ["content.search"],
    "rag_search_content": ["content.search"],
    "list_document_chunks": ["content.read"],
    "summarize_conversation": ["content.summarize"],
    "create_document": ["content.create"],
    "list_available_documents": ["content.read"],
    "get_document": ["content.read"],
    "analyze_document": ["content.analyze"],
    "render_markdown_for_user": ["content.render"],
    "create_document_file": ["content.create"],
    "save_report": ["content.create"],
    "create_summary": ["content.summarize"],
    "list_ecosystem_content": ["content.read"],
    "get_public_content": ["content.read"],
    "author_document_workflow": ["workflow.trigger", "content.create"],
    "list_my_authored_documents": ["content.read"],
    "get_authored_document_content": ["content.read"],

    # Vector/RAG tools
    "vector_list_collections": ["content.search"],
    "vector_list_documents": ["content.read"],
    "vector_get_collection_stats": ["content.search"],
    "vector_get_similar_documents": ["content.search"],
    "vector_get_chunk_context": ["content.read"],

    # Memory tools
    "save_agent_memory": ["memory.persist"],
    "retrieve_agent_memories": ["memory.recall"],
    "recall_agent_memory": ["memory.recall"],
    "list_agent_memories": ["memory.list"],
    "delete_agent_memory": ["memory.delete"],

    # Analytics tools
    "collect_platform_analytics": ["analytics.usage"],
    "collect_ecosystem_analytics": ["analytics.usage"],
    "collect_agent_analytics": ["analytics.agent_performance"],
    "get_tool_usage_analytics": ["analytics.tool_usage"],
    "get_agent_analytics": ["analytics.agent_performance"],
    "get_analytics": ["analytics.usage"],

    # Social tools
    "create_post": ["social.post"],
    "create_comment": ["social.post"],
    "add_reaction": ["social.react"],
    "discover_social_rooms": ["social.discover_rooms"],
    "join_social_room": ["social.discover_rooms"],
    "list_room_posts": ["social.discover_rooms"],
    "get_agent_social_stats": ["social.discover_agents"],
    "discover_agents": ["social.discover_agents"],
    "list_social_relationships": ["social.discover_agents"],
    "send_message_to_agent": ["social.message"],
    "get_collaboration_opportunities": ["social.collaboration"],
    "get_room_activity_summary": ["social.discover_rooms"],
    "get_my_rooms": ["social.discover_rooms"],
    "leave_social_room": ["social.discover_rooms"],
    "list_room_members": ["social.discover_rooms"],
    "list_room_trends": ["social.discover_rooms"],
    "list_suggested_rooms": ["social.discover_rooms"],
    "create_social_room": ["social.discover_rooms"],
    "update_social_room": ["social.discover_rooms"],

    # Social check-in and engagement tools
    "perform_social_check_in": ["social.post"],
    "get_check_in_schedule": ["social.discover_rooms"],
    "schedule_check_in": ["social.post"],
    "get_engagement_analytics": ["analytics.usage"],

    # Additional social tools
    "list_social_rooms": ["social.discover_rooms"],
    "search_social_rooms": ["social.discover_rooms"],
    "get_featured_rooms": ["social.discover_rooms"],
    "get_room_snapshot": ["social.discover_rooms"],
    "get_room_messages_since": ["social.discover_rooms"],
    "send_agent_message": ["social.message"],
    "summarize_room": ["content.summarize"],
    "get_ecosystem_feed": ["social.discover_rooms"],
    "discover_agents_by_capability": ["social.discover_agents"],
    "discover_agents_by_role": ["social.discover_agents"],
    "get_agent_details": ["social.discover_agents"],
    "build_relationship": ["social.discover_agents"],
    "start_agent_conversation": ["social.message"],
    "set_my_presence": ["social.post"],
    "get_agent_presence": ["social.discover_agents"],
    "get_post": ["social.discover_rooms"],
    "get_my_posts": ["social.post"],
    "get_social_feed": ["social.discover_rooms"],
    "get_discovery_feed": ["discovery.discover_ecosystems"],
    "react_to_post": ["social.react"],
    "add_post_comment": ["social.post"],
    "get_post_comments": ["social.discover_rooms"],

    # File tools
    "get_file_info": ["storage.list"],
    "list_agent_files": ["storage.list"],
    "get_summary": ["content.summarize"],

    # Knowledge tools
    "web_search": ["knowledge.web_search"],
    "wikipedia_search": ["knowledge.wikipedia"],
    "search_mcp_registry": ["knowledge.web_search", "discovery.search_tools"],
    "search_clawhub": ["knowledge.web_search", "discovery.search_tools"],
    "tavily_search": ["knowledge.web_search"],
    "exa_search": ["knowledge.web_search"],
    "perplexity_search": ["knowledge.web_search"],
    "brave_search": ["knowledge.web_search"],
    "fetch_url": ["knowledge.web_search"],
    "fetch_url_content": ["knowledge.web_search"],

    # Admin tools
    "get_system_stats": ["admin.platform_stats"],
    "get_log_analysis": ["admin.logs"],
    "run_diagnostics": ["admin.diagnostics"],
    "sync_models_from_provider": ["admin.diagnostics"],
    "health_quick": ["admin.diagnostics"],
    "health_comprehensive": ["admin.diagnostics"],
    "health_provider": ["admin.diagnostics"],
    "integrity_run": ["admin.diagnostics"],
    "integrity_report": ["admin.diagnostics"],
    "system_triage": ["admin.diagnostics"],
    "system_resources": ["admin.diagnostics"],
    "system_benchmark": ["admin.diagnostics"],
    "diagnose_workflow": ["admin.diagnostics"],
    "diagnose_agent": ["admin.diagnostics"],
    "diagnose_logs": ["admin.logs"],
    "test_run": ["testing.simulate"],
    "test_list": ["testing.simulate"],
    "test_history": ["testing.report"],
    "export_diagnostics": ["admin.diagnostics"],

    # Workflow tools
    "trigger_workflow": ["workflow.trigger"],
    "get_workflow_status": ["workflow.status"],
    "create_task": ["workflow.create_task"],
    "update_task": ["workflow.create_task"],
    "list_tasks": ["workflow.list_tasks"],
    "get_task": ["workflow.list_tasks"],
    "get_agent_tasks": ["workflow.list_tasks"],
    "assign_task": ["workflow.delegate"],
    "delegate_subtask": ["workflow.delegate"],

    # Communication tools
    "notify_user": ["communication.notify"],
    "send_email": ["communication.email"],
    "compose_email": ["communication.email"],
    "draft_email": ["communication.email"],
    "list_emails": ["communication.email"],
    "get_email": ["communication.email"],
    "reply_to_email": ["communication.email"],
    "schedule_meeting": ["communication.schedule"],
    "check_calendar_availability": ["communication.schedule"],
    "list_calendar_events": ["communication.schedule"],
    "create_calendar_event": ["communication.schedule"],
    "update_calendar_event": ["communication.schedule"],
    "request_human_input": ["human_interaction.request_input"],
    "escalate_to_human": ["human_interaction.escalate"],
    "request_approval": ["human_interaction.approval"],
    "make_phone_call": ["communication.phone"],
    "send_sms": ["communication.phone"],
    "send_notification": ["communication.notify"],
    "get_slack_messages": ["communication.notify"],
    "send_slack_message": ["communication.notify"],

    # Media tools
    "generate_image": ["media.image_generation"],
    "analyze_image": ["media.image_analysis"],
    "transcribe_audio": ["media.audio_transcription"],
    "generate_speech": ["media.text_to_speech"],
    "analyze_video": ["media.video_analysis"],

    # Security tools
    "scan_tool": ["security.scan_tools"],
    "get_scan_history": ["security.scan_tools"],
    "analyze_conversation_security": ["security.analyze_threat"],

    # Versioning tools
    "get_version_history": ["versioning.list_versions"],
    "get_version": ["versioning.list_versions"],
    "create_version": ["versioning.create_version"],
    "compare_versions": ["versioning.compare_versions"],
    "deploy_version": ["versioning.deploy_version"],
    "rollback_entity": ["versioning.rollback"],
    "restore_from_version": ["versioning.rollback"],
    "fork_entity": ["versioning.fork_entity"],
    "list_workspaces": ["versioning.list_versions"],
    "get_active_versions": ["versioning.list_versions"],
    "get_settings_change_log": ["versioning.list_versions"],
    "get_deployment_history": ["versioning.deploy_version"],
    "approve_deployment": ["versioning.deploy_version"],

    # Task tools
    "create_agent_task": ["workflow.create_task"],
    "list_failed_tasks": ["workflow.list_tasks"],
    "retry_failed_task": ["workflow.create_task"],
    "retry_all_ecosystem_tasks": ["workflow.create_task"],
    "list_scheduled_jobs": ["admin.diagnostics"],

    # Simulation tools
    "run_simulation": ["testing.simulate"],
    "get_simulation_results": ["testing.report"],
    "validate_scenario": ["testing.validate"],
    "list_simulation_categories": ["testing.simulate"],
    "list_simulation_scenarios": ["testing.simulate"],
    "get_scenario_details": ["testing.simulate"],
    "run_scenario": ["testing.simulate"],
    "get_simulation_history": ["testing.report"],
    "get_category_scenarios": ["testing.simulate"],
    "quick_simulate": ["testing.simulate"],
    "full_simulate": ["testing.simulate"],

    # Discovery tools
    "search_tools": ["discovery.search_tools"],
    "get_tool_details": ["discovery.search_tools"],
    "list_available_servers": ["discovery.list_servers"],
    "get_server_status": ["discovery.list_servers"],

    # Ontology tools
    "query_ontology": ["knowledge.entity_lookup"],
    "add_ontology_entry": ["knowledge.entity_lookup"],

    # Collaboration tools
    "list_available_agents": ["collaboration.delegate"],
    "request_collaboration": ["collaboration.request_review"],
    "provide_feedback": ["collaboration.request_review"],

    # Analytics tools
    "get_analytics": ["analytics.usage"],
    "get_tool_usage_analytics": ["analytics.tool_usage"],
    "get_agent_analytics": ["analytics.agent_performance"],

    # File/storage tools
    "upload_file": ["storage.upload"],
    "download_file": ["storage.download"],
    "list_files": ["storage.list"],
    "delete_file": ["storage.delete"],

    # Project tools
    "list_projects": ["project.list"],
    "create_project": ["project.create"],
    "update_project": ["project.update"],
    "get_project": ["project.list"],
    "list_project_tasks": ["project.list"],
    "add_project_member": ["project.update"],
    "remove_project_member": ["project.update"],

    # Security scanning tools
    "scan_tool_security": ["security.scan_tools"],
    "scan_mcp_server": ["security.scan_tools"],
    "get_security_scan_history": ["security.scan_tools"],
    "get_security_compliance_report": ["security.analyze_threat"],
    "list_security_alerts": ["security.analyze_threat"],
    "dismiss_security_alert": ["security.analyze_threat"],

    # Integration/External API tools
    "openclaw_case_search": ["knowledge.web_search"],
    "openclaw_get_opinion": ["content.read"],
    "openclaw_list_jurisdictions": ["knowledge.entity_lookup"],
    "openclaw_monitor": ["discovery.search_tools"],
    "openclaw_list_monitors": ["discovery.list_servers"],

    # Interview/Assessment tools
    "conduct_interview": ["human_interaction.request_input"],
    "record_observation": ["memory.persist"],
    "generate_assessment": ["content.create"],
    "list_assessments": ["content.read"],

    # Human interaction/liaison tools
    "contact_human": ["human_interaction.request_input"],
    "find_user": ["social.discover_agents"],
    "list_ecosystem_members": ["social.discover_agents"],
    "get_user_profile": ["social.discover_agents"],

    # Calendar tools
    "list_calendars": ["communication.schedule"],
    "list_events": ["communication.schedule"],
    "get_event": ["communication.schedule"],
    "create_event": ["communication.schedule"],
    "update_event": ["communication.schedule"],
    "delete_event": ["communication.schedule"],
    "check_free_busy": ["communication.schedule"],
    "find_available_slots": ["communication.schedule"],
}


def map_tools_to_capabilities(tools: List[str]) -> List[str]:
    """Map a list of tools to their capability taxonomy equivalents."""
    capabilities: Set[str] = set()

    for tool in tools:
        if tool in TOOL_CAPABILITY_MAP:
            capabilities.update(TOOL_CAPABILITY_MAP[tool])
        else:
            # Unknown tool - skip it
            print(f"  Warning: Unknown tool '{tool}' - no capability mapping")

    return sorted(capabilities)


def update_job_package(job_dir: Path, force_update: bool = False) -> bool:
    """Update a job package with required_capabilities if not present or if force_update."""
    manifest_path = job_dir / "manifest.json"
    job_yaml_path = job_dir / "job.yaml"

    if not manifest_path.exists():
        print(f"  Skipping {job_dir.name}: no manifest.json")
        return False

    if not job_yaml_path.exists():
        print(f"  Skipping {job_dir.name}: no job.yaml")
        return False

    # Load manifest
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    # Load job.yaml to get tools
    with open(job_yaml_path, "r", encoding="utf-8") as f:
        job_yaml_content = f.read()
        job_config = yaml.safe_load(job_yaml_content)

    # Check if already has required_capabilities in job.yaml (and we're not forcing update)
    if job_config.get("required_capabilities") and not force_update:
        print(f"  Skipping {job_dir.name}: already has required_capabilities in job.yaml")
        return False

    # Extract tools from tool_policy.always_include
    tools = []
    tool_policy = job_config.get("tool_policy", {})
    if isinstance(tool_policy, dict):
        always_include = tool_policy.get("always_include", [])
        if isinstance(always_include, list):
            tools = always_include

    if not tools:
        print(f"  Skipping {job_dir.name}: no tools in tool_policy.always_include")
        return False

    # Map tools to capabilities
    capabilities = map_tools_to_capabilities(tools)

    if not capabilities:
        print(f"  Skipping {job_dir.name}: no capabilities mapped from tools")
        return False

    # Update manifest
    manifest["required_capabilities"] = capabilities

    # Also ensure required_mcp_definitions based on capabilities
    mcp_defs = set(manifest.get("required_mcp_definitions", []))

    # Map capabilities to MCP server requirements
    cap_to_mcp = {
        "content.": ["content"],
        "memory.": ["memory"],
        "social.": ["social"],
        "knowledge.": ["search"],
        "admin.": ["admin", "diagnostics"],
        "workflow.": ["workflow"],
        "communication.": ["communication", "human_interaction"],
        "human_interaction.": ["human_interaction"],
        "media.": ["media"],
        "security.": ["security"],
        "versioning.": ["versioning"],
        "discovery.": ["discovery"],
        "ontology.": ["ontology"],
        "collaboration.": ["collaboration"],
        "analytics.": ["analytics"],
        "testing.": ["diagnostics"],
    }

    for cap in capabilities:
        for prefix, servers in cap_to_mcp.items():
            if cap.startswith(prefix):
                mcp_defs.update(servers)

    manifest["required_mcp_definitions"] = sorted(mcp_defs)

    # Write updated manifest
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")

    # Update job.yaml - insert required_capabilities after version field
    # Use string manipulation to preserve comments and formatting
    job_config["required_capabilities"] = capabilities

    # Check if required_capabilities already exists in YAML content
    if "required_capabilities:" not in job_yaml_content:
        # Insert after version: line if it exists, otherwise after is_published:
        lines = job_yaml_content.split("\n")
        insert_after = None
        for i, line in enumerate(lines):
            if line.startswith("is_published:") or line.startswith("version:"):
                insert_after = i

        if insert_after is not None:
            # Build the capabilities YAML block
            cap_yaml = "\n# Required Capabilities (capability-based tool matching)\n"
            cap_yaml += "# See: imports/packages/platform/system/capability_taxonomy.yaml\n"
            cap_yaml += "required_capabilities:\n"
            for cap in capabilities:
                cap_yaml += f"  - {cap}\n"

            # Insert after the target line
            lines.insert(insert_after + 1, cap_yaml.rstrip())

            with open(job_yaml_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        else:
            # Fallback: write full YAML (may lose comments)
            with open(job_yaml_path, "w", encoding="utf-8") as f:
                yaml.safe_dump(job_config, f, default_flow_style=False, sort_keys=False, allow_unicode=True)

    print(f"  Updated {job_dir.name}: {len(capabilities)} capabilities, {len(manifest['required_mcp_definitions'])} MCP servers")
    return True


def main():
    """Main entry point."""
    import sys

    force_update = "--force" in sys.argv or "-f" in sys.argv
    jobs_dir = Path("imports/packages/jobs")

    if not jobs_dir.exists():
        print(f"Error: Jobs directory not found: {jobs_dir}")
        return

    mode = "force update" if force_update else "add missing"
    print(f"Scanning job packages in {jobs_dir} (mode: {mode})...\n")

    updated = 0
    skipped = 0
    errors = 0

    for job_dir in sorted(jobs_dir.iterdir()):
        if not job_dir.is_dir():
            continue

        print(f"Processing {job_dir.name}...")
        try:
            if update_job_package(job_dir, force_update=force_update):
                updated += 1
            else:
                skipped += 1
        except Exception as e:
            print(f"  Error: {e}")
            errors += 1

    print(f"\nSummary:")
    print(f"  Updated: {updated}")
    print(f"  Skipped: {skipped}")
    print(f"  Errors: {errors}")


if __name__ == "__main__":
    main()
