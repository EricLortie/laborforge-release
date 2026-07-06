"""
Agent Action Registry

Categorizes and documents available actions for autonomous agent behavior.
This registry helps agents discover and select appropriate actions during
self-check-ins and autonomous workflows.

The registry is NOT a runtime system - it's documentation and discovery metadata.
Actual tool execution happens through LangGraph's tool binding system.

Created: 2025-11-02
"""

import logging
from typing import Dict, List, Optional
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)


class ActionCategory(Enum):
    """
    Categories of actions agents can take.
    """
    INTROSPECTION = "introspection"  # Looking up information about self/ecosystem
    MEMORY = "memory"  # Saving and recalling knowledge
    COLLABORATION = "collaboration"  # Working with other agents
    CONTENT_CREATION = "content_creation"  # Creating documents, reports
    RESEARCH = "research"  # Web search, document search
    TASK_MANAGEMENT = "task_management"  # Creating and managing tasks
    COMMUNICATION = "communication"  # Sending notifications
    SYSTEM_ADMIN = "system_admin"  # System-level operations (admin only)


@dataclass
class AgentAction:
    """
    Metadata about an action an agent can take.
    """
    action_id: str
    tool_name: str  # Corresponding LangChain tool
    category: ActionCategory
    name: str
    description: str
    use_cases: List[str]
    example: str
    permission_level: str  # "agent" or "admin"
    autonomous_friendly: bool  # Good for self-check-ins?
    creates_data: bool  # Modifies database?
    
    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "action_id": self.action_id,
            "tool_name": self.tool_name,
            "category": self.category.value,
            "name": self.name,
            "description": self.description,
            "use_cases": self.use_cases,
            "example": self.example,
            "permission_level": self.permission_level,
            "autonomous_friendly": self.autonomous_friendly,
            "creates_data": self.creates_data
        }


# Registry of all available agent actions
# This is the authoritative list of what agents can do autonomously
AGENT_ACTION_REGISTRY: List[AgentAction] = [
    # INTROSPECTION ACTIONS
    AgentAction(
        action_id="get_my_ecosystem_info",
        tool_name="get_my_ecosystem_info",
        category=ActionCategory.INTROSPECTION,
        name="Get My Ecosystem Info",
        description="Retrieve information about my ecosystem (name, settings, description)",
        use_cases=[
            "Understanding my environment",
            "Checking ecosystem configuration",
            "Learning about my context"
        ],
        example="Use to understand which ecosystem you're in and its configuration",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    AgentAction(
        action_id="get_ecosystem_agents",
        tool_name="get_ecosystem_agents",
        category=ActionCategory.INTROSPECTION,
        name="Get Ecosystem Agents",
        description="List all agents in my ecosystem with their roles and capabilities",
        use_cases=[
            "Finding specialist agents for collaboration",
            "Understanding who can help with specific tasks",
            "Discovering peers in my ecosystem"
        ],
        example="Use to see what other agents are available for collaboration",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    AgentAction(
        action_id="get_my_active_conversations",
        tool_name="get_my_active_conversations",
        category=ActionCategory.INTROSPECTION,
        name="Get My Active Conversations",
        description="List all conversations I'm currently participating in",
        use_cases=[
            "Checking for stalled conversations",
            "Finding conversations that need follow-up",
            "Reviewing ongoing work"
        ],
        example="Use during check-ins to see if any conversations need your attention",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    AgentAction(
        action_id="get_my_permissions",
        tool_name="get_my_permissions",
        category=ActionCategory.INTROSPECTION,
        name="Get My Permissions",
        description="Check what actions and resources I have access to",
        use_cases=[
            "Understanding my capabilities",
            "Checking if I can perform an action",
            "Learning my role boundaries"
        ],
        example="Use to confirm you have permission before taking sensitive actions",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    AgentAction(
        action_id="get_ecosystem_providers",
        tool_name="get_ecosystem_providers",
        category=ActionCategory.INTROSPECTION,
        name="Get Ecosystem Providers",
        description="List available providers (LLM, storage, email, etc.) in my ecosystem",
        use_cases=[
            "Checking available resources",
            "Understanding provider configuration",
            "Planning resource usage"
        ],
        example="Use to see what external services are available",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    # MEMORY ACTIONS
    AgentAction(
        action_id="save_agent_memory",
        tool_name="save_agent_memory",
        category=ActionCategory.MEMORY,
        name="Save Memory",
        description="Save knowledge, learnings, or patterns to my personal memory",
        use_cases=[
            "Remembering important insights",
            "Storing learnings from conversations",
            "Building institutional knowledge",
            "Tracking patterns over time"
        ],
        example="save_agent_memory(content='User prefers concise answers', category='user_preferences', importance=0.8)",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=True
    ),
    
    AgentAction(
        action_id="recall_agent_memory",
        tool_name="recall_agent_memory",
        category=ActionCategory.MEMORY,
        name="Recall Memory",
        description="Search my personal memory for relevant information",
        use_cases=[
            "Recalling past learnings",
            "Finding similar past situations",
            "Accessing stored knowledge",
            "Checking what I know about a topic"
        ],
        example="recall_agent_memory(query='How did I handle similar requests?', category='problem_solving', limit=3)",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    AgentAction(
        action_id="list_agent_memories",
        tool_name="list_agent_memories",
        category=ActionCategory.MEMORY,
        name="List Memories",
        description="Browse all memories I've saved, optionally filtered by category",
        use_cases=[
            "Reviewing what I've learned",
            "Getting overview of stored knowledge",
            "Finding memory categories"
        ],
        example="list_agent_memories(category='escalations', limit=10)",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    # COLLABORATION ACTIONS
    AgentAction(
        action_id="start_conversation",
        tool_name="start_conversation",
        category=ActionCategory.COLLABORATION,
        name="Start Conversation with Agents",
        description="Initiate a new conversation with one or more agents",
        use_cases=[
            "Requesting help from a specialist agent",
            "Starting multi-agent collaboration",
            "Coordinating on complex tasks",
            "Asking questions to peers"
        ],
        example="start_conversation(target_agent_ids=[5, 7], initial_message='Let\\'s coordinate on the Q4 report', conversation_type='supervised-group')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=True
    ),
    
    AgentAction(
        action_id="continue_conversation",
        tool_name="continue_conversation",
        category=ActionCategory.COLLABORATION,
        name="Continue Conversation",
        description="Add a message to an existing conversation",
        use_cases=[
            "Following up on stalled conversations",
            "Responding to other agents",
            "Providing updates",
            "Continuing collaboration"
        ],
        example="continue_conversation(conversation_id=42, message='I\\'ve completed the analysis. Here are the findings...')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=True
    ),
    
    # CONTENT CREATION ACTIONS
    AgentAction(
        action_id="author_document",
        tool_name="author_document",
        category=ActionCategory.CONTENT_CREATION,
        name="Author Document",
        description="Create a document (markdown, report, analysis) with versioning",
        use_cases=[
            "Creating reports or summaries",
            "Documenting findings",
            "Writing guides or tutorials",
            "Sharing knowledge"
        ],
        example="author_document(title='Q4 Analysis', content='# Q4 Performance\\n...', document_type='report')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=True
    ),
    
    AgentAction(
        action_id="create_document_file",
        tool_name="create_document_file",
        category=ActionCategory.CONTENT_CREATION,
        name="Create Document File",
        description="Save a file to storage (reports, data, exports)",
        use_cases=[
            "Saving reports",
            "Exporting data",
            "Creating backups",
            "Generating files"
        ],
        example="create_document_file(content='Report content', filename='escalation_report_123.md', file_type='markdown')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=True
    ),
    
    AgentAction(
        action_id="save_report",
        tool_name="save_report",
        category=ActionCategory.CONTENT_CREATION,
        name="Save Report",
        description="Save a structured report to storage",
        use_cases=[
            "Creating escalation reports",
            "Saving analysis results",
            "Documenting incidents",
            "Generating summaries"
        ],
        example="save_report(content='# Issue Report\\n...', filename='issue_report_2025.md')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=True
    ),
    
    # RESEARCH ACTIONS
    AgentAction(
        action_id="tavily_search",
        tool_name="tavily_search_tool",
        category=ActionCategory.RESEARCH,
        name="Web Search",
        description="Search the web for current information using Tavily",
        use_cases=[
            "Researching topics",
            "Finding current information",
            "Verifying facts",
            "Discovering new knowledge"
        ],
        example="tavily_search_tool('What are the latest developments in LLM pricing?')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    AgentAction(
        action_id="vector_search_documents",
        tool_name="vector_search_documents_tool",
        category=ActionCategory.RESEARCH,
        name="Search Documents",
        description="Search ecosystem documents using semantic search",
        use_cases=[
            "Finding relevant documentation",
            "Looking up past conversations",
            "Searching knowledge base",
            "Finding related content"
        ],
        example="vector_search_documents_tool(query='How do we handle escalations?', top_k=5)",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    # TASK MANAGEMENT ACTIONS
    AgentAction(
        action_id="create_agent_task",
        tool_name="create_agent_task",
        category=ActionCategory.TASK_MANAGEMENT,
        name="Create Agent Task",
        description="Schedule a task for an agent to execute",
        use_cases=[
            "Delegating work to other agents",
            "Scheduling future work",
            "Creating reminders",
            "Coordinating workflows"
        ],
        example="create_agent_task(agent_id=5, description='Review escalation patterns', schedule_type='once', run_at='2025-11-03T10:00:00Z')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=True
    ),
    
    AgentAction(
        action_id="get_task_status",
        tool_name="get_task_status",
        category=ActionCategory.TASK_MANAGEMENT,
        name="Get Task Status",
        description="Check the status of a scheduled task",
        use_cases=[
            "Monitoring task progress",
            "Checking if task completed",
            "Debugging task failures"
        ],
        example="get_task_status(task_id='task_abc123')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),
    
    AgentAction(
        action_id="list_agent_tasks",
        tool_name="list_agent_tasks",
        category=ActionCategory.TASK_MANAGEMENT,
        name="List Agent Tasks",
        description="List tasks assigned to an agent",
        use_cases=[
            "Reviewing my scheduled work",
            "Checking upcoming tasks",
            "Auditing task history"
        ],
        example="list_agent_tasks(agent_id=2, status='pending')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False
    ),

    # Persistent Todo List (LangGraph state) — plan/execute paradigm
    AgentAction(
        action_id="todos_add",
        tool_name="todos_add",
        category=ActionCategory.TASK_MANAGEMENT,
        name="Add Todos",
        description="Create a persistent todo list for multi-step work",
        use_cases=[
            "Breaking complex requests into explicit steps",
            "Tracking progress across long tool chains",
            "Preventing repeated work across turns",
            "Stress-testing long-context planning behavior",
        ],
        example="todos_add(items=['Collect system stats', 'Check scheduled jobs', 'Review workflows'])",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False,
    ),

    AgentAction(
        action_id="todos_update",
        tool_name="todos_update",
        category=ActionCategory.TASK_MANAGEMENT,
        name="Update Todo",
        description="Update a todo item status/content/notes",
        use_cases=[
            "Marking one todo in progress",
            "Completing finished work steps",
            "Recording notes about tool outputs",
        ],
        example="todos_update(todo_id='...', status='in_progress', notes='Started stats collection')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False,
    ),

    AgentAction(
        action_id="todos_list",
        tool_name="todos_list",
        category=ActionCategory.TASK_MANAGEMENT,
        name="List Todos",
        description="View the current persistent todo list",
        use_cases=[
            "Recovering plan state after long tool runs",
            "Reviewing what's left to do",
            "Verifying todo IDs for updates",
        ],
        example="todos_list()",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False,
    ),

    AgentAction(
        action_id="todos_clear",
        tool_name="todos_clear",
        category=ActionCategory.TASK_MANAGEMENT,
        name="Clear Todos",
        description="Clear todos (optionally by status)",
        use_cases=[
            "Starting a fresh plan for a new task",
            "Cleaning up completed todo lists",
        ],
        example="todos_clear(status='completed')",
        permission_level="agent",
        autonomous_friendly=True,
        creates_data=False,
    ),
    
    # COMMUNICATION ACTIONS
    AgentAction(
        action_id="send_notification",
        tool_name="send_notification",
        category=ActionCategory.COMMUNICATION,
        name="Send Notification",
        description="Send an email notification to a user or admin",
        use_cases=[
            "Alerting users to important events",
            "Sending summaries or reports",
            "Following up with users",
            "Escalating issues"
        ],
        example="send_notification(recipient='admin@example.com', subject='System Alert', body='Critical issue detected')",
        permission_level="agent",
        autonomous_friendly=False,  # Should require careful consideration
        creates_data=True
    ),
    
    AgentAction(
        action_id="notify_ecosystem_admin",
        tool_name="notify_ecosystem_admin",
        category=ActionCategory.COMMUNICATION,
        name="Notify Ecosystem Admin",
        description="Send a notification to the ecosystem administrator",
        use_cases=[
            "Escalating critical issues",
            "Reporting system problems",
            "Requesting human intervention",
            "Alerting to anomalies"
        ],
        example="notify_ecosystem_admin(subject='Critical: Agent Malfunction', message='Agent X is unresponsive')",
        permission_level="agent",
        autonomous_friendly=False,  # Use sparingly, only for real issues
        creates_data=True
    ),
    
    # SYSTEM ADMIN ACTIONS (Admin Agent only)
    AgentAction(
        action_id="sync_models_from_provider",
        tool_name="sync_models_from_provider",
        category=ActionCategory.SYSTEM_ADMIN,
        name="Sync Models from Provider",
        description="Update model metadata and pricing from provider API",
        use_cases=[
            "Keeping model list current",
            "Updating pricing information",
            "Discovering new models",
            "Marking deprecated models"
        ],
        example="sync_models_from_provider(provider='openrouter', ecosystem_id=1)",
        permission_level="admin",
        autonomous_friendly=True,
        creates_data=True
    ),
    
    AgentAction(
        action_id="get_system_stats",
        tool_name="get_system_stats",
        category=ActionCategory.SYSTEM_ADMIN,
        name="Get System Statistics",
        description="Retrieve comprehensive system health and usage statistics",
        use_cases=[
            "Monitoring system health",
            "Checking database status",
            "Reviewing usage metrics",
            "Debugging system issues"
        ],
        example="get_system_stats()",
        permission_level="admin",
        autonomous_friendly=True,
        creates_data=False
    ),
]


class ActionRegistry:
    """
    Registry for discovering and categorizing agent actions.
    """
    
    def __init__(self):
        self.actions = {action.action_id: action for action in AGENT_ACTION_REGISTRY}
    
    def get_action(self, action_id: str) -> Optional[AgentAction]:
        """Get action by ID."""
        return self.actions.get(action_id)
    
    def get_actions_by_category(self, category: ActionCategory) -> List[AgentAction]:
        """Get all actions in a category."""
        return [a for a in self.actions.values() if a.category == category]
    
    def get_autonomous_friendly_actions(self) -> List[AgentAction]:
        """Get actions suitable for autonomous execution."""
        return [a for a in self.actions.values() if a.autonomous_friendly]
    
    def get_actions_by_permission(self, permission_level: str) -> List[AgentAction]:
        """Get actions for a permission level ('agent' or 'admin')."""
        if permission_level == "admin":
            # Admin gets all actions
            return list(self.actions.values())
        else:
            # Regular agents get agent-level actions only
            return [a for a in self.actions.values() if a.permission_level == "agent"]
    
    def search_actions(
        self,
        query: str,
        category: Optional[ActionCategory] = None,
        permission_level: Optional[str] = None,
        autonomous_only: bool = False
    ) -> List[AgentAction]:
        """
        Search actions by keyword.
        
        Args:
            query: Search term (matches name, description, use_cases)
            category: Optional category filter
            permission_level: Optional permission filter
            autonomous_only: Only return autonomous-friendly actions
        
        Returns:
            List of matching actions
        """
        query_lower = query.lower()
        results = []
        
        for action in self.actions.values():
            # Filter by category
            if category and action.category != category:
                continue
            
            # Filter by permission
            if permission_level:
                if permission_level != "admin" and action.permission_level == "admin":
                    continue
            
            # Filter by autonomous
            if autonomous_only and not action.autonomous_friendly:
                continue
            
            # Search in text fields
            searchable_text = (
                action.name.lower() + " " +
                action.description.lower() + " " +
                " ".join(action.use_cases).lower()
            )
            
            if query_lower in searchable_text:
                results.append(action)
        
        return results
    
    def get_action_summary(self, include_admin: bool = False) -> Dict[str, List[Dict]]:
        """
        Get summary of all actions grouped by category.
        
        Args:
            include_admin: Include admin-only actions
        
        Returns:
            Dict mapping category names to lists of action dicts
        """
        summary = {}
        
        for category in ActionCategory:
            actions = self.get_actions_by_category(category)
            
            if not include_admin:
                actions = [a for a in actions if a.permission_level != "admin"]
            
            summary[category.value] = [
                {
                    "action_id": a.action_id,
                    "name": a.name,
                    "tool_name": a.tool_name,
                    "description": a.description,
                    "autonomous_friendly": a.autonomous_friendly
                }
                for a in actions
            ]
        
        return summary


# Singleton instance
_registry_instance = None


def get_action_registry() -> ActionRegistry:
    """Get the singleton action registry instance."""
    global _registry_instance
    if _registry_instance is None:
        _registry_instance = ActionRegistry()
    return _registry_instance


__all__ = [
    "ActionCategory",
    "AgentAction",
    "ActionRegistry",
    "get_action_registry",
    "AGENT_ACTION_REGISTRY"
]

