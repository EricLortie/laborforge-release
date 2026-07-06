"""
Capability Inference for MCP Tools

Automatically infers capability tags for tools during MCP discovery.
Capabilities enable agents to declare what they need (e.g., "content.summarize")
rather than specific tool names, making agent configs portable across tenants.

Inference priority:
1. ToolProfile explicit capabilities (manual override)
2. Pattern matching on tool_name + description
3. Server definition default_capability_tags
4. Embedding-based semantic similarity (fallback)

Capability Taxonomy:
Capabilities are loaded from imports/packages/platform/system/capability_taxonomy.yaml
which serves as the single source of truth. The CAPABILITY_TAXONOMY dict below is
a fallback for when the YAML file is unavailable.
"""

import logging
import re
from pathlib import Path
from typing import List, Optional, Set, Dict, Any, Tuple, TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
    from modules.models import MCPServerDefinition, ToolProfile

logger = logging.getLogger(__name__)

# Cache for loaded taxonomy
_taxonomy_cache: Optional[Tuple[Dict[str, str], Dict[str, List[str]]]] = None


# Standard capability taxonomy
# Format: "category.action" - hierarchical for wildcard matching
# NOTE: This dict is a fallback - primary source is capability_taxonomy.yaml
CAPABILITY_TAXONOMY = {
    # Content operations
    "content.summarize": "Create summaries of documents or text",
    "content.read": "Read document content, chunks, or sections",
    "content.search": "Search content via RAG/vector similarity",
    "content.create": "Create new documents or files",
    "content.analyze": "Analyze document structure or content",
    "content.engage": "React to, comment on, and engage with content",
    "content.discover": "Discover trending and discussed content",

    # Vector operations
    "vectors.search": "Search vectorized content",
    "vectors.enhanced_search": "Advanced RAG search with hybrid/reranking",
    "vectors.collection_read": "View collections and statistics",
    "vectors.collection_manage": "Create, update, delete collections",
    "vectors.document_manage": "Add, delete, reprocess documents",
    "vectors.index": "Index and vectorize documents",
    "vectors.manage": "General vector management operations",
    # Aliases without 's' for compatibility
    "vector.index": "Index and vectorize documents (alias)",
    "vector.manage": "General vector management operations (alias)",
    "vector.search": "Search vectorized content (alias)",

    # Memory operations
    "memory.persist": "Save information for later recall",
    "memory.recall": "Retrieve previously saved information",
    "memory.list": "List saved memories",
    "memory.delete": "Remove saved memories",

    # Social operations
    "social.post": "Create social posts or comments",
    "social.react": "React to content",
    "social.discover_agents": "Find agents by capability or interest",
    "social.discover_rooms": "Find social rooms",
    "social.message": "Send messages to agents or users",

    # Workflow operations
    "workflow.trigger": "Start a workflow execution",
    "workflow.status": "Check workflow or task status",
    "workflow.create_task": "Create tasks for other agents",
    "workflow.list_tasks": "List pending tasks",

    # Communication
    "communication.notify": "Send in-app notifications",
    "communication.email": "Send emails",
    "communication.sms": "Send SMS messages",
    "communication.call": "Make phone calls",

    # Knowledge
    "knowledge.web_search": "Search the web",
    "knowledge.wikipedia": "Search Wikipedia",
    "knowledge.entity_lookup": "Look up entities in knowledge graph",
    "knowledge.graph_traverse": "Navigate and traverse knowledge graph relationships",

    # Integration
    "integration.calendar": "Calendar operations (events, availability)",
    "integration.project": "Project management (issues, tasks)",
    "integration.crm": "CRM operations (contacts, deals)",
    "integration.code": "Code execution or development",

    # Admin
    "admin.platform_stats": "Get platform statistics",
    "admin.logs": "Access platform logs",
    "admin.diagnostics": "Run diagnostic checks",
    "admin.manage_agents": "Manage agent configurations",

    # Testing & Simulation
    "testing.simulate": "Run platform simulations and failure scenarios",
    "testing.validate": "Validate system behavior under failure conditions",
    "testing.report": "Generate simulation and test reports",
    "testing.run": "Execute automated tests",
    "testing.frontend": "Run and analyze frontend E2E tests",
    "testing.analyze": "Analyze test results and generate insights",
    "testing.design_review": "Review UI screenshots for design quality",

    # Versioning
    "versioning.create_version": "Create entity version snapshots",
    "versioning.compare_versions": "Compare entity versions",
    "versioning.deploy_version": "Deploy version to workspace",
    "versioning.rollback": "Rollback to previous version",
    "versioning.history": "View version history",
    "versioning.fork": "Fork an entity to create a variant",

    # Collaboration
    "collaboration.send_message": "Send messages to other agents",
    "collaboration.check_messages": "Check incoming messages",
    "collaboration.assess_agent": "Record agent behavioral assessments",
    "collaboration.get_assessments": "Retrieve agent assessments",
    "collaboration.search_agents": "Search for agents to collaborate with",
    "collaboration.delegate": "Delegate tasks to other agents",
    "collaboration.conversation": "Start or join agent conversations",

    # Security
    "security.analyze_threat": "Analyze security threats and risks",
    "security.create_incident": "Create security incidents",
    "security.apply_restriction": "Apply user restrictions",
    "security.risk_profile": "Get user risk profiles",
    "security.review_flags": "Review flagged content",
    "security.scan_tools": "Scan MCP tools for security vulnerabilities",

    # Media
    "media.generate_image": "Generate images from text prompts",
    "media.analyze_image": "Analyze images using vision models",
    "media.extract_text": "Extract text from images (OCR)",
    "media.audio": "Audio generation and processing",
    "media.video": "Video generation and processing",

    # Discovery
    "discovery.discover_ecosystems": "Discover available ecosystems",
    "discovery.get_public_info": "Get public ecosystem information",
    "discovery.travel": "Navigate between ecosystems",
    "discovery.ecosystems": "Discover and list ecosystems (alias)",
    "discovery.content": "Discover public content across ecosystems",
    "discovery.agents": "Discover agents across ecosystems",

    # MCP operations
    "mcp.discover": "Browse and search MCP server registry",
    "mcp.request": "Request MCP server installation",
    "mcp.install": "Install MCP servers from registry",
    "mcp.configure": "Configure MCP server credentials",
    "mcp.monitor": "Monitor MCP server health",
    "mcp.manage": "Full MCP server lifecycle management",

    # Computer control
    "computer.screenshot": "Capture screenshots from connected computers",
    "computer.input": "Execute mouse and keyboard actions",
    "computer.sessions": "Manage computer control sessions",

    # VM provisioning
    "vm.list_templates": "List available VM templates",
    "vm.list_providers": "List available VM providers",
    "vm.provision": "Request a new VM for compute tasks",
    "vm.manage": "Manage VM lifecycle",
    "vm.snapshot": "Create and manage VM snapshots",
    "vm.quota": "Check VM quota status and usage",

    # Terminal operations
    "terminal.execute": "Execute shell commands",
    "terminal.read_file": "Read file contents",
    "terminal.write_file": "Write or create files",
    "terminal.list_files": "List directory contents",

    # Human interaction
    "human_interaction.request_approval": "Request human approval for actions",
    "human_interaction.notify": "Send notifications to humans",
    "human_interaction.handoff": "Hand off conversation to human",

    # Ontology operations
    "ontology.create": "Create entities in knowledge graph",
    "ontology.search": "Search knowledge graph",
    "ontology.read": "Read entity details from knowledge graph",
    "ontology.update": "Update entities and relationships",
    "ontology.delete": "Delete entities from knowledge graph",
    "ontology.glossary": "Manage glossary terms and definitions",
    "ontology.propose_schema": "Propose schema changes (entity types, relationships, terminology)",
    "ontology.review_schema": "Review and approve schema proposals",
    "ontology.manage_proposals": "Manage schema proposals (list, get, withdraw)",

    # Package operations
    "packages.diff": "Compare YAML packages against database state",
    "packages.apply": "Apply YAML packages to update entities at runtime",
    "packages.list": "List available YAML packages",

    # Job operations
    "jobs.update": "Update job template configurations at runtime",
    "jobs.list": "List job templates and assignments",
    "jobs.trigger": "Trigger job executions",
    "jobs.manage": "Manage job lifecycle (create, update, delete)",
}


# Keyword patterns for capability inference
# Maps capability to list of keywords/phrases that indicate it
INFERENCE_PATTERNS: Dict[str, List[str]] = {
    # Content capabilities
    "content.summarize": [
        "summary", "summarize", "summarization", "summarise", "digest",
        "create_summary", "get_summary", "list_summaries",
    ],
    "content.read": [
        "read_document", "get_document", "get_content", "fetch_doc",
        "get_chunk", "read_chunk", "document_info", "get_doc",
        "read_document_chunks", "read_document_section",
    ],
    "content.search": [
        "rag_search", "search_content", "vector_search", "semantic_search",
        "find_document", "query_content", "search_documents",
    ],
    "content.create": [
        "create_document", "write_document", "author_document",
        "generate_document", "create_doc", "create_document_file",
        "save_report",
    ],
    "content.analyze": [
        "analyze_document", "document_analysis", "content_analysis",
        "extract_entities", "parse_document",
    ],
    "content.engage": [
        "react_to_content", "add_content_comment", "content_comment",
        "content_engagement", "get_content_engagement", "content_reaction",
        "engage_content",
    ],
    "content.discover": [
        "get_trending_content", "trending_content", "get_content_discussions",
        "content_discussions", "popular_content", "hot_content",
    ],

    # Vector capabilities
    "vectors.search": [
        "vector_search_documents", "vector_search", "semantic_search",
        "vector_get_similar_documents",
    ],
    "vectors.enhanced_search": [
        "rag_enhanced_search", "enhanced_search", "hybrid_search",
        "reranking_search",
    ],
    "vectors.collection_read": [
        "vector_list_collections", "vector_get_collection_stats",
        "vector_list_documents", "list_collections",
    ],
    "vectors.collection_manage": [
        "vector_create_collection", "vector_update_collection",
        "vector_delete_collection", "create_collection", "manage_collection",
    ],
    "vectors.document_manage": [
        "vector_add_document", "vector_delete_document",
        "vector_reprocess_document", "add_document", "reprocess_document",
    ],

    # Memory capabilities
    "memory.persist": [
        "save_memory", "store_memory", "persist_memory", "remember",
        "save_agent_memory", "store_agent", "memorize",
    ],
    "memory.recall": [
        "recall_memory", "retrieve_memory", "get_memory", "recall_agent",
        "recall_agent_memory", "remember",
    ],
    "memory.list": [
        "list_memories", "list_agent_memories", "get_memories",
        "show_memories",
    ],
    "memory.delete": [
        "delete_memory", "remove_memory", "forget", "clear_memory",
        "delete_agent_memory",
    ],

    # Social capabilities
    "social.post": [
        "create_post", "publish_post", "share_post", "post_comment",
        "create_post_comment", "social_post",
    ],
    "social.react": [
        "react_to", "like_post", "appreciate", "react_post",
    ],
    "social.discover_agents": [
        "find_agent", "discover_agent", "search_agent", "list_agent",
        "get_agent_details", "discover_agents_by",
    ],
    "social.discover_rooms": [
        "find_room", "discover_room", "search_room", "list_room",
        "get_room", "social_room", "social_rooms", "featured_rooms",
        "list_social_rooms", "search_social_rooms", "get_featured_rooms",
    ],
    "social.message": [
        "send_message", "message_agent", "send_agent_message",
        "contact_agent", "send_user_message",
    ],

    # Workflow capabilities
    "workflow.trigger": [
        "trigger_workflow", "start_workflow", "execute_workflow",
        "run_workflow", "launch_workflow",
    ],
    "workflow.status": [
        "get_task_status", "workflow_status", "task_status",
        "check_workflow", "get_workflow_execution",
    ],
    "workflow.create_task": [
        "create_task", "create_agent_task", "assign_task",
        "new_task", "add_task",
    ],
    "workflow.list_tasks": [
        "list_tasks", "list_agent_tasks", "get_tasks",
        "show_tasks", "pending_tasks",
    ],

    # Communication capabilities
    "communication.notify": [
        "notify", "send_notification", "alert", "notify_user",
        "notify_ecosystem", "push_notification",
    ],
    "communication.email": [
        "send_email", "email", "mail", "send_mail",
    ],
    "communication.sms": [
        "send_sms", "sms", "text_message", "send_text",
    ],
    "communication.call": [
        "make_call", "phone_call", "voice_call", "call_user",
    ],

    # Knowledge capabilities
    "knowledge.web_search": [
        "web_search", "search_web", "tavily", "google_search",
        "internet_search", "online_search",
    ],
    "knowledge.wikipedia": [
        "wikipedia", "wiki_search", "encyclopedia",
    ],
    "knowledge.entity_lookup": [
        "get_entity", "lookup_entity", "find_entity", "entity_search",
        "knowledge_graph", "ontology", "search_entities", "get_entity_by_name",
    ],
    "knowledge.graph_traverse": [
        "traverse_graph", "get_entity_relationships", "get_connected_entities",
        "graph_traversal", "follow_relationship",
    ],

    # Integration capabilities
    "integration.calendar": [
        "calendar", "event", "schedule", "appointment",
        "create_event", "list_events", "check_free_busy",
    ],
    "integration.project": [
        "issue", "project", "task", "jira", "linear",
        "create_issue", "list_issues", "update_issue",
    ],
    "integration.crm": [
        "crm", "contact", "lead", "deal", "salesforce", "hubspot",
    ],
    "integration.code": [
        "execute_code", "run_code", "sandbox", "development",
        "execute_sandboxed", "code_execution",
    ],

    # Admin capabilities
    "admin.platform_stats": [
        "system_stats", "platform_stats", "get_stats", "analytics",
        "collect_analytics", "get_system", "get_platform",
    ],
    "admin.logs": [
        "get_logs", "view_logs", "log_analysis", "recent_logs",
        "create_agent_log",
    ],
    "admin.diagnostics": [
        "diagnostic", "health_check", "platform_check", "integrity",
        "export_platform_diagnostics", "get_platform_health",
    ],
    "admin.manage_agents": [
        "manage_agent", "update_agent", "configure_agent",
        "agent_config", "agent_settings",
    ],

    # Terminal/execution capabilities
    "terminal.execute": [
        "execute_command", "run_command", "execute_shell", "execute_code",
        "terminal_execute", "bash_execute", "shell_command", "exec_command",
    ],
    "terminal.read_file": [
        "read_file", "get_file_content", "file_content", "read_file_content",
    ],
    "terminal.write_file": [
        "write_file", "create_file", "save_file", "write_content",
    ],
    "terminal.list_files": [
        "list_files", "list_directory", "dir_contents", "browse_files",
    ],

    # Vector/embedding capabilities (vectors.* to match taxonomy)
    "vectors.index": [
        "create_index", "index_documents", "vectorize", "embed_documents",
        "create_vector_index", "build_index", "index_content",
    ],
    "vectors.manage": [
        "delete_index", "list_indexes", "manage_vectors", "vector_operations",
        "delete_collection", "list_collections",
    ],
    # Aliases without 's' for compatibility
    "vector.index": [
        "create_index", "index_documents", "vectorize", "embed_documents",
    ],
    "vector.manage": [
        "delete_index", "list_indexes", "manage_vectors",
    ],
    "vector.search": [
        "vector_search", "semantic_search", "similarity_search",
    ],

    # Human interaction/approval capabilities
    "human_interaction.request_approval": [
        "request_approval", "ask_approval", "human_approval", "escalate",
        "request_human", "need_approval", "wait_for_approval", "contact_human",
    ],
    "human_interaction.notify": [
        "notify_human", "send_notification", "alert_human", "human_alert",
        "human_notification", "escalate_to_human",
    ],
    "human_interaction.handoff": [
        "handoff", "transfer_to_human", "human_handoff",
        "escalate_conversation", "request_human_takeover",
    ],

    # Ontology/knowledge graph capabilities
    "ontology.create": [
        "create_entity", "add_entity", "create_concept", "add_concept",
        "create_ontology", "add_node", "create_node",
    ],
    "ontology.search": [
        "search_ontology", "query_knowledge_graph", "search_concepts",
        "find_entities", "query_ontology", "search_graph",
    ],
    "ontology.update": [
        "update_entity", "modify_entity", "update_relationship",
        "add_relationship", "update_node", "link_entities",
    ],
    "ontology.delete": [
        "delete_entity", "remove_entity", "delete_concept",
        "remove_relationship", "delete_node",
    ],
    "ontology.read": [
        "get_entity", "get_entity_by_name", "lookup_entity",
        "read_entity", "entity_details",
    ],
    "ontology.glossary": [
        "lookup_glossary_term", "define_term", "search_glossary",
        "add_glossary_term", "glossary_lookup",
    ],
    "ontology.propose_schema": [
        "propose_entity_type", "propose_relationship_type", "propose_terminology",
        "propose_inference_rule", "propose_schema", "schema_proposal",
    ],
    "ontology.review_schema": [
        "review_schema_proposal", "approve_schema", "apply_schema_proposal",
        "reject_schema", "schema_review",
    ],
    "ontology.manage_proposals": [
        "get_schema_proposals", "get_schema_proposal", "withdraw_schema_proposal",
        "list_proposals",
    ],

    # Media capabilities
    "media.generate_image": [
        "generate_image", "create_image", "image_generation", "dalle",
        "midjourney", "stable_diffusion", "text_to_image",
    ],
    "media.analyze_image": [
        "analyze_image", "image_analysis", "vision", "describe_image",
        "extract_text_from_image", "ocr", "image_recognition",
    ],
    "media.audio": [
        "text_to_speech", "speech_to_text", "transcribe", "tts", "stt",
        "generate_audio", "audio_processing",
    ],
    "media.video": [
        "generate_video", "video_generation", "video_analysis",
        "process_video", "create_video",
    ],

    # Discovery capabilities (matching taxonomy naming)
    "discovery.discover_ecosystems": [
        "discover_ecosystem", "list_ecosystems", "find_ecosystem",
        "search_ecosystem", "get_ecosystem",
    ],
    "discovery.get_public_info": [
        "get_public_info", "public_info", "ecosystem_info",
        "public_ecosystem", "ecosystem_details",
    ],
    "discovery.travel": [
        "travel_to", "navigate_to", "switch_ecosystem",
        "join_ecosystem", "visit_ecosystem",
    ],
    "discovery.ecosystems": [
        "discover_ecosystem", "list_ecosystems", "find_ecosystem",
        "search_ecosystem", "get_ecosystem",
    ],
    "discovery.content": [
        "discover_content", "find_content", "search_public",
        "get_public_content", "browse_content",
    ],
    "discovery.agents": [
        "discover_agents", "find_agents", "search_agents",
        "list_agents", "get_agent_info",
    ],

    # Collaboration capabilities (matching taxonomy naming)
    "collaboration.send_message": [
        "send_agent_message", "message_agent", "agent_message",
        "contact_agent", "send_to_agent",
    ],
    "collaboration.check_messages": [
        "check_messages", "get_messages", "read_messages",
        "inbox", "agent_inbox",
    ],
    "collaboration.assess_agent": [
        "assess_agent", "evaluate_agent", "rate_agent",
        "agent_assessment", "behavioral_assessment",
    ],
    "collaboration.get_assessments": [
        "get_assessments", "list_assessments", "view_assessments",
        "assessment_history",
    ],
    "collaboration.search_agents": [
        "search_agents", "find_agents", "discover_agents",
        "agent_search", "lookup_agent",
    ],
    "collaboration.delegate": [
        "delegate_task", "assign_to_agent", "handoff_task",
        "transfer_to", "escalate_to_agent", "route_to",
    ],
    "collaboration.conversation": [
        "start_conversation", "join_conversation", "create_conversation",
        "agent_conversation", "initiate_chat",
    ],

    # Versioning capabilities (matching taxonomy naming)
    "versioning.create_version": [
        "create_version", "snapshot", "checkpoint", "save_version",
    ],
    "versioning.compare_versions": [
        "compare_versions", "diff_versions", "version_diff",
        "compare_snapshots",
    ],
    "versioning.deploy_version": [
        "deploy_version", "rollout", "promote_version", "activate_version",
    ],
    "versioning.rollback": [
        "rollback", "revert", "restore_version", "undo_version",
    ],
    "versioning.history": [
        "version_history", "list_versions", "get_history", "changelog",
    ],
    "versioning.fork": [
        "fork_entity", "fork_agent", "clone", "duplicate",
        "create_variant", "branch",
    ],

    # Computer control capabilities
    "computer.screenshot": [
        "screenshot", "capture_screen", "screen_capture",
        "take_screenshot", "get_screen",
    ],
    "computer.input": [
        "mouse_click", "keyboard_type", "send_keys",
        "mouse_move", "computer_input", "send_input",
    ],
    "computer.sessions": [
        "list_sessions", "create_session", "end_session",
        "computer_session", "vm_session",
    ],

    # VM provisioning capabilities
    "vm.list_templates": [
        "list_templates", "vm_templates", "available_templates",
        "get_templates",
    ],
    "vm.list_providers": [
        "list_providers", "vm_providers", "available_providers",
        "get_providers",
    ],
    "vm.provision": [
        "provision_vm", "create_vm", "request_vm",
        "spin_up", "launch_vm",
    ],
    "vm.manage": [
        "manage_vm", "vm_status", "stop_vm", "start_vm",
        "restart_vm", "terminate_vm",
    ],
    "vm.snapshot": [
        "vm_snapshot", "create_snapshot", "restore_snapshot",
        "list_snapshots",
    ],
    "vm.quota": [
        "vm_quota", "check_quota", "quota_status",
        "resource_quota",
    ],

    # MCP operations capabilities
    "mcp.discover": [
        "discover_mcp", "browse_mcp", "search_mcp",
        "mcp_registry", "list_mcp",
    ],
    "mcp.request": [
        "request_mcp", "request_server", "mcp_request",
    ],
    "mcp.install": [
        "install_mcp", "add_mcp", "setup_mcp",
        "mcp_install",
    ],
    "mcp.configure": [
        "configure_mcp", "mcp_config", "setup_credentials",
        "mcp_settings",
    ],
    "mcp.monitor": [
        "monitor_mcp", "mcp_health", "mcp_status",
        "server_health",
    ],
    "mcp.manage": [
        "manage_mcp", "mcp_lifecycle", "enable_mcp",
        "disable_mcp",
    ],

    # Security capabilities
    "security.analyze_threat": [
        "analyze_threat", "threat_analysis", "security_analysis",
        "risk_analysis", "vulnerability_scan",
    ],
    "security.create_incident": [
        "create_incident", "report_incident", "security_incident",
        "flag_incident",
    ],
    "security.apply_restriction": [
        "apply_restriction", "restrict_user", "ban_user",
        "suspend_user", "limit_access",
    ],
    "security.risk_profile": [
        "risk_profile", "user_risk", "get_risk_score",
        "assess_risk",
    ],
    "security.review_flags": [
        "review_flags", "flagged_content", "moderation_queue",
        "review_reports",
    ],
    "security.scan_tools": [
        "scan_tool", "tool_scan", "security_scan", "vulnerability_scan",
        "scan_mcp", "tool_security",
    ],

    # Media capabilities (additional)
    "media.extract_text": [
        "extract_text", "ocr", "text_extraction",
        "image_to_text", "read_image_text",
    ],

    # Testing capabilities
    "testing.simulate": [
        "simulate", "mock", "test_scenario", "run_simulation",
        "resilience", "stress_test", "chaos",
    ],
    "testing.validate": [
        "validate", "check", "verify", "check_resilience", "test_recovery",
    ],
    "testing.report": [
        "test_report", "coverage", "test_results", "test_summary",
        "simulation_report", "resilience_report",
    ],
    "testing.run": [
        "test_run", "run_tests", "pytest", "execute_tests",
    ],
    "testing.frontend": [
        "frontend_test", "playwright", "e2e", "ui_test",
        "browser_test", "frontend_test_list",
    ],
    "testing.analyze": [
        "test_results", "frontend_test_results", "frontend_test_report",
        "test_history",
    ],
    "testing.design_review": [
        "frontend_ui_review", "ui_review", "design_audit",
        "accessibility_review", "visual_review",
    ],

    # Package management capabilities
    "packages.diff": [
        "diff_agent_package", "diff_job_package", "diff_entity_package",
        "diff_all_packages", "package_diff", "compare_package",
    ],
    "packages.apply": [
        "apply_agent_package", "apply_job_package", "apply_all_packages",
        "apply_package", "package_apply",
    ],
    "packages.list": [
        "list_available_packages", "list_packages", "available_packages",
        "get_packages",
    ],

    # Job update capabilities
    "jobs.update": [
        "update_job_template", "update_job_scheduled_tasks", "update_job_tool_policy",
        "job_update", "modify_job",
    ],
    "jobs.list": [
        "list_job_templates", "list_job_assignments", "get_job_status",
        "list_jobs", "get_jobs",
    ],
    "jobs.trigger": [
        "trigger_job", "execute_job", "run_job", "start_job",
    ],
    "jobs.manage": [
        "create_job", "delete_job", "enable_job", "disable_job",
        "manage_job",
    ],
}


def _get_taxonomy_yaml_path() -> Path:
    """Get the path to the capability taxonomy YAML file."""
    # Try multiple paths for different execution contexts
    paths = [
        Path(__file__).parent.parent.parent / "imports/packages/platform/system/capability_taxonomy.yaml",
        Path("/app/imports/packages/platform/system/capability_taxonomy.yaml"),  # Docker context
    ]
    for path in paths:
        if path.exists():
            return path
    return paths[0]  # Return first path even if doesn't exist (for error messages)


def load_capability_taxonomy() -> Tuple[Dict[str, str], Dict[str, List[str]]]:
    """
    Load capability taxonomy from YAML file.

    Returns:
        Tuple of (taxonomy_dict, keywords_dict) where:
        - taxonomy_dict maps capability string to description
        - keywords_dict maps capability string to list of keywords

    Falls back to hardcoded CAPABILITY_TAXONOMY and INFERENCE_PATTERNS if YAML unavailable.
    """
    global _taxonomy_cache

    if _taxonomy_cache is not None:
        return _taxonomy_cache

    yaml_path = _get_taxonomy_yaml_path()

    if not yaml_path.exists():
        logger.debug(f"Capability taxonomy YAML not found at {yaml_path}, using fallback")
        _taxonomy_cache = (CAPABILITY_TAXONOMY, INFERENCE_PATTERNS)
        return _taxonomy_cache

    try:
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        taxonomy: Dict[str, str] = {}
        keywords: Dict[str, List[str]] = {}

        for category, cat_data in data.items():
            # Skip non-category keys like format metadata
            if not isinstance(cat_data, dict) or "actions" not in cat_data:
                # Handle flat structure: category -> {action: {description, keywords}}
                if isinstance(cat_data, dict):
                    for action, action_data in cat_data.items():
                        if isinstance(action_data, dict):
                            cap_key = f"{category}.{action}"
                            taxonomy[cap_key] = action_data.get("description", "")
                            if "keywords" in action_data:
                                keywords[cap_key] = action_data["keywords"]
                continue

            # Handle nested structure with explicit "actions" key
            for action, action_data in cat_data.get("actions", {}).items():
                cap_key = f"{category}.{action}"
                if isinstance(action_data, dict):
                    taxonomy[cap_key] = action_data.get("description", "")
                    if "keywords" in action_data:
                        keywords[cap_key] = action_data["keywords"]
                else:
                    # Simple string description
                    taxonomy[cap_key] = str(action_data) if action_data else ""

        # Merge with INFERENCE_PATTERNS for any missing keywords
        for cap, kws in INFERENCE_PATTERNS.items():
            if cap not in keywords:
                keywords[cap] = kws

        _taxonomy_cache = (taxonomy, keywords)
        logger.info(f"Loaded {len(taxonomy)} capabilities from {yaml_path}")
        return _taxonomy_cache

    except Exception as e:
        logger.warning(f"Failed to load capability taxonomy from {yaml_path}: {e}")
        _taxonomy_cache = (CAPABILITY_TAXONOMY, INFERENCE_PATTERNS)
        return _taxonomy_cache


def get_capability_taxonomy() -> Dict[str, str]:
    """
    Get the canonical capability taxonomy.

    Returns:
        Dict mapping capability string (e.g., "content.summarize") to description.
    """
    taxonomy, _ = load_capability_taxonomy()
    return taxonomy


def get_capability_keywords() -> Dict[str, List[str]]:
    """
    Get the capability keywords for inference.

    Returns:
        Dict mapping capability string to list of keywords for pattern matching.
    """
    _, keywords = load_capability_taxonomy()
    return keywords


def is_valid_capability(capability: str) -> bool:
    """
    Check if a capability is in the official taxonomy.

    Supports:
    - Exact match: "content.summarize"
    - Wildcard: "content.*" matches if any content.* capabilities exist
    - Category: "content" matches if any content.* capabilities exist

    Args:
        capability: The capability string to validate

    Returns:
        True if the capability is valid (in taxonomy or matches wildcard pattern)
    """
    taxonomy = get_capability_taxonomy()

    # Exact match
    if capability in taxonomy:
        return True

    # Wildcard matching: "content.*" matches any "content.action"
    if capability.endswith(".*"):
        prefix = capability[:-2]
        return any(c.startswith(prefix + ".") for c in taxonomy)

    # Category matching: "content" matches any "content.action"
    if "." not in capability:
        return any(c.startswith(capability + ".") for c in taxonomy)

    return False


def validate_capabilities(capabilities: List[str]) -> Tuple[List[str], List[str]]:
    """
    Validate a list of capabilities against the taxonomy.

    Args:
        capabilities: List of capability strings to validate

    Returns:
        Tuple of (valid_capabilities, warnings) where warnings lists
        any capabilities not in the official taxonomy.
    """
    valid = []
    warnings = []

    for cap in capabilities:
        if is_valid_capability(cap):
            valid.append(cap)
        else:
            warnings.append(f"Capability '{cap}' is not in official taxonomy")
            valid.append(cap)  # Still include it, just warn

    return valid, warnings


def get_capability_categories() -> List[str]:
    """
    Get all unique capability categories.

    Returns:
        List of category names (e.g., ["content", "memory", "social", ...])
    """
    taxonomy = get_capability_taxonomy()
    categories = set()
    for cap in taxonomy.keys():
        if "." in cap:
            categories.add(cap.split(".")[0])
    return sorted(categories)


def clear_taxonomy_cache() -> None:
    """Clear the cached taxonomy (useful for testing or hot-reload)."""
    global _taxonomy_cache
    _taxonomy_cache = None


class CapabilityInferrer:
    """
    Infers capability tags for MCP tools during discovery.

    Used by MCPToolDiscoveryService to automatically tag tools with capabilities,
    enabling capability-based agent tool resolution.
    """

    def __init__(self, db: Optional["Session"] = None):
        """
        Initialize the capability inferrer.

        Args:
            db: Optional database session for ToolProfile lookups
        """
        self.db = db
        self._compiled_patterns: Optional[Dict[str, List[re.Pattern]]] = None

    def infer(
        self,
        tool_name: str,
        description: str,
        server_definition: Optional["MCPServerDefinition"] = None,
    ) -> List[str]:
        """
        Infer capabilities from tool metadata.

        Priority:
        1. ToolProfile explicit capabilities (if exists and has capabilities)
        2. Pattern matching on tool_name + description
        3. Server definition default_capability_tags (fallback)

        Args:
            tool_name: The tool's name (e.g., "create_summary")
            description: The tool's description
            server_definition: Optional server definition for default tags

        Returns:
            List of capability strings (e.g., ["content.summarize", "content.create"])
        """
        capabilities: Set[str] = set()

        # Priority 1: Check ToolProfile for explicit capabilities
        if self.db:
            profile_caps = self._get_profile_capabilities(tool_name)
            if profile_caps:
                logger.debug(
                    f"[CAPABILITY_INFER] Using ToolProfile capabilities for {tool_name}: {profile_caps}"
                )
                return profile_caps

        # Priority 2: Pattern matching
        text = f"{tool_name} {description or ''}".lower()
        matched = self._match_patterns(text)
        if matched:
            capabilities.update(matched)
            logger.debug(
                f"[CAPABILITY_INFER] Pattern matched for {tool_name}: {matched}"
            )

        # Priority 3: Server definition defaults (fallback)
        if not capabilities and server_definition:
            default_tags = getattr(server_definition, 'default_capability_tags', None) or []
            if default_tags:
                capabilities.update(default_tags)
                logger.debug(
                    f"[CAPABILITY_INFER] Using server defaults for {tool_name}: {default_tags}"
                )

        # Priority 4: Infer from category in ToolProfile
        if not capabilities and self.db:
            category = self._get_profile_category(tool_name)
            if category:
                capabilities.add(category)
                logger.debug(
                    f"[CAPABILITY_INFER] Using category for {tool_name}: {category}"
                )

        result = sorted(list(capabilities))

        if result:
            logger.info(
                f"[CAPABILITY_INFER] Inferred capabilities for '{tool_name}': {result}"
            )
        else:
            logger.debug(
                f"[CAPABILITY_INFER] No capabilities inferred for '{tool_name}'"
            )

        return result

    def _match_patterns(self, text: str) -> Set[str]:
        """
        Match text against inference patterns.

        Uses keywords loaded from capability_taxonomy.yaml when available,
        falling back to INFERENCE_PATTERNS if YAML is unavailable.

        Args:
            text: Combined tool_name + description (lowercase)

        Returns:
            Set of matched capability strings
        """
        matched = set()
        text_lower = text.lower()

        # Use YAML-loaded keywords when available
        keywords_dict = get_capability_keywords()

        for capability, keywords in keywords_dict.items():
            for keyword in keywords:
                # Use word boundary matching for better precision
                if keyword.lower() in text_lower:
                    matched.add(capability)
                    break  # One match per capability is enough

        return matched

    def _get_profile_capabilities(self, tool_name: str) -> Optional[List[str]]:
        """
        Get explicit capabilities from ToolProfile if available.

        Args:
            tool_name: The tool's name

        Returns:
            List of capabilities or None if not found/empty
        """
        if not self.db:
            return None

        try:
            from modules.models import ToolProfile
            from sqlalchemy import or_

            profile = self.db.query(ToolProfile).filter(
                ToolProfile.tool_name == tool_name,
            ).first()

            if profile and profile.capabilities:
                caps = profile.capabilities
                if isinstance(caps, list) and caps:
                    return caps

        except Exception as e:
            logger.debug(f"[CAPABILITY_INFER] ToolProfile lookup failed: {e}")

        return None

    def _get_profile_category(self, tool_name: str) -> Optional[str]:
        """
        Get category from ToolProfile as fallback capability.

        Args:
            tool_name: The tool's name

        Returns:
            Category string or None
        """
        if not self.db:
            return None

        try:
            from modules.models import ToolProfile

            profile = self.db.query(ToolProfile).filter(
                ToolProfile.tool_name == tool_name,
            ).first()

            if profile and profile.category:
                return profile.category

        except Exception as e:
            logger.debug(f"[CAPABILITY_INFER] ToolProfile category lookup failed: {e}")

        return None

    def infer_batch(
        self,
        tools: List[Dict[str, Any]],
        server_definition: Optional["MCPServerDefinition"] = None,
    ) -> Dict[str, List[str]]:
        """
        Infer capabilities for multiple tools efficiently.

        Args:
            tools: List of tool dicts with 'name' and 'description' keys
            server_definition: Optional server definition for default tags

        Returns:
            Dict mapping tool_name -> capabilities list
        """
        results = {}

        for tool in tools:
            name = tool.get("name") or tool.get("tool_name", "")
            desc = tool.get("description", "")

            if name:
                results[name] = self.infer(
                    tool_name=name,
                    description=desc,
                    server_definition=server_definition,
                )

        return results


def capability_matches(required: str, provided: str) -> bool:
    """
    Check if a provided capability satisfies a requirement.

    Matching rules:
    1. Exact: "content.summarize" == "content.summarize"
    2. Wildcard: "content.*" matches "content.summarize", "content.read"
    3. Category: "content" matches any "content.*"

    Args:
        required: The required capability (from agent config)
        provided: The provided capability (from tool)

    Returns:
        True if the provided capability satisfies the requirement
    """
    if required == provided:
        return True

    # Wildcard matching: "content.*" matches "content.summarize"
    if required.endswith(".*"):
        prefix = required[:-2]
        return provided.startswith(prefix + ".")

    # Category matching: "content" matches "content.summarize"
    if "." not in required:
        return provided.startswith(required + ".")

    return False


def get_capability_inferrer(db: Optional["Session"] = None) -> CapabilityInferrer:
    """
    Factory function to get a CapabilityInferrer instance.

    Args:
        db: Optional database session

    Returns:
        CapabilityInferrer instance
    """
    return CapabilityInferrer(db=db)


# Convenience function for quick inference
def infer_tool_capabilities(
    tool_name: str,
    description: str = "",
    server_definition: Optional["MCPServerDefinition"] = None,
    db: Optional["Session"] = None,
) -> List[str]:
    """
    Convenience function to infer capabilities for a single tool.

    Args:
        tool_name: The tool's name
        description: The tool's description
        server_definition: Optional server definition
        db: Optional database session

    Returns:
        List of inferred capabilities
    """
    inferrer = CapabilityInferrer(db=db)
    return inferrer.infer(tool_name, description, server_definition)
