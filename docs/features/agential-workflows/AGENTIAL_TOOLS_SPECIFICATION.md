# Agential Tools Specification

**Version**: 1.0.0  
**Date**: October 18, 2025  
**Status**: RFC - Ready for Implementation

---

## Overview

This document specifies the new tools required for **Cascading Agential Workflows**. These tools enable agents to:

- Create tasks that trigger other agents
- Start conversations with other agents
- Create and manage document files
- Send notifications to humans
- Update conversation metadata

**Critical Design Principle**: All tools integrate with the Resource Management System and cost action points.

---

## Tool Category 1: Task & Conversation Orchestration

### `create_agent_task`

**Purpose**: Enable agents to schedule work for other agents, creating cascading workflows.

**Function Signature**:
```python
@tool
def create_agent_task(
    agent_slug: str,
    task_description: str,
    task_message: str,
    priority: Literal["low", "normal", "high", "critical"] = "normal",
    execute_after_seconds: int = 0,
    ecosystem_id: Optional[int] = None,
    metadata: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Create a task that will trigger an agent conversation.
    
    This enables agents to schedule work for other agents, creating
    cascading workflows and autonomous orchestration.
    
    Args:
        agent_slug: Target agent slug (e.g., "admin-agent", "robopsychologist")
        task_description: Brief description of task purpose (max 200 chars)
        task_message: Detailed instructions for the agent (markdown supported)
        priority: Task priority affects scheduling order
        execute_after_seconds: Delay before execution (0 = immediate)
        ecosystem_id: Target ecosystem (defaults to calling agent's ecosystem)
        metadata: Optional metadata for tracking (e.g., {"source_conversation_id": 42})
    
    Returns:
        Dict with:
          - task_id: str - Unique task ID for tracking
          - status: str - "scheduled" or "deferred" (if quota check fails)
          - scheduled_for: datetime - When task will execute
          - estimated_cost: int - Estimated action points for task execution
    
    Raises:
        ValueError: If agent_slug not found or is disabled
        PermissionError: If calling agent lacks permission to create tasks
        QuotaError: If calling agent out of action points
    
    Example:
        result = create_agent_task(
            agent_slug="admin-agent",
            task_description="Review escalated conversation #42",
            task_message=\"\"\"
            # Escalation Review Request
            
            Conversation #42 has been flagged for human review.
            
            ## Flags Detected:
            - User frustration detected
            - Agent provided incorrect information
            
            ## Requested Actions:
            1. Review conversation transcript
            2. Generate escalation report
            3. Notify ecosystem admin
            \"\"\ "",
            priority="high",
            execute_after_seconds=60,
            metadata={"source_conversation_id": 42, "triggered_by": "summarizer"}
        )
        
        # Returns:
        # {
        #   "task_id": "550e8400-e29b-41d4-a716-446655440000",
        #   "status": "scheduled",
        #   "scheduled_for": "2025-10-18T12:35:00Z",
        #   "estimated_cost": 50
        # }
    """
```

**Implementation Location**: `modules/tools/agential_workflow_tools.py`

**Resource Cost**: **1 action point** (spawning work is cheap, execution costs more)

**Database Operations**:
1. Query Agent by slug (validate exists and enabled)
2. Check calling agent's quota (pre-check via `QuotaManager.check_action_allowed()`)
3. Create Task record with:
   - `function_name="execute_agent_task"`
   - `action_type="agent_conversation"`
   - `input_data={"agent_id": target_agent.id, "message": task_message}`
   - `parent_task_id=calling_task_id` (if called from task context)
4. Deduct 1 action point from calling agent
5. Return task details

**Error Handling**:
- If agent_slug invalid: Return `{"error": "Agent 'xyz' not found or disabled"}`
- If quota exhausted: Return `{"error": "Insufficient action points", "retry_after": 300}`
- If permission denied: Return `{"error": "Not authorized to create tasks in ecosystem X"}`

**Integration Points**:
- Used by: Summarizer (conversation analysis), Admin Agent (follow-ups), Robopsychologist (coaching scheduling)
- Triggers: `UnifiedTaskScheduler` picks up task and calls `_execute_agent_task()`
- Logging: `logger.info(f"[AGENTIAL_TOOL] Agent {calling_agent_id} created task {task_id} for agent {target_agent_slug}")`

---

### `start_agent_conversation`

**Purpose**: Enable agents to initiate conversations with other agents for consultation, coaching, or collaboration.

**Function Signature**:
```python
@tool
def start_agent_conversation(
    target_agent_slug: str,
    initial_message: str,
    conversation_type: Literal["agent-agent", "supervised-group"] = "agent-agent",
    title: Optional[str] = None,
    context_metadata: Optional[Dict[str, Any]] = None,
    wait_for_response: bool = False,
    timeout_seconds: int = 300
) -> Dict[str, Any]:
    """
    Start a conversation with another agent (agent-to-agent communication).
    
    Enables agents to:
    - Consult specialists for advice
    - Delegate tasks to other agents
    - Provide feedback or coaching
    - Collaborate on complex problems
    
    Args:
        target_agent_slug: Agent to start conversation with
        initial_message: Opening message to the agent
        conversation_type: "agent-agent" for 1:1, "supervised-group" for multi-agent
        title: Optional conversation title (defaults to "Consultation: {target_agent}")
        context_metadata: Optional metadata (e.g., {"related_conversation_id": 42})
        wait_for_response: If True, wait for target agent's reply before returning
        timeout_seconds: Max wait time if wait_for_response=True
    
    Returns:
        Dict with:
          - conversation_id: int - Created conversation ID
          - message_id: int - Initial message ID
          - response: Optional[str] - Target agent's response (if wait_for_response=True)
          - response_time_ms: Optional[int] - Response latency
    
    Raises:
        ValueError: If target_agent_slug not found or disabled
        QuotaError: If calling or target agent out of action points
        TimeoutError: If wait_for_response=True and timeout exceeded
    
    Example:
        # Consultation (async)
        result = start_agent_conversation(
            target_agent_slug="robopsychologist",
            initial_message="I detected concerning user sentiment in conversation #42. Can you analyze?",
            title="Consultation: User Sentiment Analysis",
            context_metadata={"source_conversation_id": 42},
            wait_for_response=False
        )
        
        # Coaching (sync)
        result = start_agent_conversation(
            target_agent_slug="creative-writer-agent",
            initial_message="I noticed your response quality dropped in recent conversations. Let's discuss.",
            title="Coaching Session: Response Quality",
            wait_for_response=True,
            timeout_seconds=60
        )
        
        # Returns:
        # {
        #   "conversation_id": 123,
        #   "message_id": 456,
        #   "response": "Thank you for bringing this to my attention...",
        #   "response_time_ms": 3500
        # }
    """
```

**Implementation Location**: `modules/tools/agential_workflow_tools.py`

**Resource Cost**: **5 action points** (coordination has moderate cost)

**Database Operations**:
1. Query target Agent by slug (validate exists and enabled)
2. Check both agents' quotas (calling agent + target agent)
3. Create Conversation record:
   - `conversation_type="agent-agent"` or `"supervised-group"`
   - `title=title or f"Consultation: {target_agent.name}"`
   - `agent_id=target_agent.id`
   - `ecosystem_id=calling_agent.ecosystem_id`
   - `metadata={"initiated_by_agent_id": calling_agent_id, **context_metadata}`
4. Create initial Message from calling agent
5. If `wait_for_response=True`:
   - Trigger target agent's response via `_generate_agent_response()`
   - Wait up to `timeout_seconds` for response
   - Return response content
6. Deduct 5 action points from calling agent
7. Return conversation details

**Error Handling**:
- If target agent invalid: Return `{"error": "Agent 'xyz' not found or disabled"}`
- If target agent quota exhausted: Create conversation but add note "Response pending quota regeneration"
- If timeout: Return `{"error": "Response timeout", "conversation_id": 123, "partial": true}`

**Integration Points**:
- Used by: Robopsychologist (coaching), Admin Agent (consultation), any agent needing specialist input
- Creates: Real conversation visible in UI under "Agent Conversations" section
- Triggers: LangGraph execution for target agent (async)
- UI: Agent-agent conversations have special badge/icon

---

### `update_conversation_metadata`

**Purpose**: Enable agents to save analysis results to conversation records.

**Function Signature**:
```python
@tool
def update_conversation_metadata(
    conversation_id: int,
    analysis_metadata: Optional[Dict[str, Any]] = None,
    summary: Optional[str] = None,
    quality_score: Optional[int] = None,
    tags: Optional[List[str]] = None,
    merge: bool = True
) -> Dict[str, str]:
    """
    Update conversation metadata with analysis results.
    
    Used to save Summarizer's analysis, quality ratings, and tags
    to the conversation record for future reference and reporting.
    
    Args:
        conversation_id: Target conversation ID
        analysis_metadata: JSON metadata (e.g., {"intent": "support", "sentiment": "positive"})
        summary: Brief conversation summary (max 500 chars)
        quality_score: Quality rating 0-100
        tags: List of tags (e.g., ["technical", "resolved", "escalation"])
        merge: If True, merge with existing metadata; if False, replace
    
    Returns:
        Dict with:
          - status: "success" or "error"
          - message: Result message
          - conversation_id: int
    
    Raises:
        ValueError: If conversation_id not found
        PermissionError: If calling agent lacks access to conversation's ecosystem
    
    Example:
        result = update_conversation_metadata(
            conversation_id=42,
            analysis_metadata={
                "intent": "technical_support",
                "sentiment": "negative",
                "flags": ["needs_human_review", "agent_performance_issue"],
                "quality_score": 35,
                "analyzed_by": "summarizer",
                "analyzed_at": "2025-10-18T12:30:00Z"
            },
            summary="User requested help with OAuth configuration. Agent provided incorrect guidance.",
            quality_score=35,
            tags=["technical", "escalation", "oauth"]
        )
        
        # Returns:
        # {
        #   "status": "success",
        #   "message": "Conversation metadata updated",
        #   "conversation_id": 42
        # }
    """
```

**Implementation Location**: `modules/tools/agential_workflow_tools.py`

**Resource Cost**: **1 action point** (simple database write)

**Database Operations**:
1. Query Conversation by ID (validate exists and calling agent has access)
2. If `merge=True`:
   - Load existing `analysis_metadata` JSON
   - Deep merge with provided `analysis_metadata`
3. If `merge=False`:
   - Replace `analysis_metadata` entirely
4. Update fields: `analysis_metadata`, `summary`, `quality_score`, `tags`
5. Commit transaction
6. Deduct 1 action point
7. Return success

---

## Tool Category 2: File Management

### `create_document_file`

**Purpose**: Enable agents to write reports, summaries, and documents to storage.

**Function Signature**:
```python
@tool
def create_document_file(
    filename: str,
    content: str,
    category: Literal["reports", "analysis", "logs", "summaries", "other"] = "reports",
    format: Literal["markdown", "text", "json", "html"] = "markdown",
    metadata: Optional[Dict[str, Any]] = None,
    ecosystem_id: Optional[int] = None,
    vectorize: bool = False
) -> Dict[str, Any]:
    """
    Create and save a document file to the ecosystem's document storage.
    
    Used for:
    - Escalation reports
    - Analysis summaries
    - System health reports
    - Coaching session notes
    - Audit logs
    
    Args:
        filename: File name (e.g., "escalation_report_2025-10-18.md")
                  Automatically prefixed with category and timestamp
        content: File content (markdown, JSON, text, HTML)
        category: Document category for organization
        format: File format (determines extension if not in filename)
        metadata: Optional metadata (e.g., {"conversation_id": 42, "severity": "high"})
        ecosystem_id: Target ecosystem (defaults to calling agent's ecosystem)
        vectorize: If True, also upload to vector store for searchability
    
    Returns:
        Dict with:
          - document_id: str - Unique document ID
          - file_path: str - Relative path in storage
          - full_path: str - Absolute path
          - size_bytes: int - File size
          - vectorized: bool - Whether added to vector store
          - url: str - URL to access document (if available)
    
    Raises:
        ValueError: If filename invalid or content empty
        IOError: If file write fails
        QuotaError: If calling agent out of action points
    
    Example:
        result = create_document_file(
            filename="escalation_report_conv_42.md",
            content=\"\"\"
            # Escalation Report: Conversation #42
            
            **Date**: 2025-10-18  
            **Severity**: High  
            **Flagged By**: Summarizer Agent
            
            ## Executive Summary
            
            User expressed frustration with OAuth configuration assistance.
            Agent provided incorrect guidance, leading to user confusion.
            
            ## Details
            
            ...
            \"\"\",
            category="reports",
            format="markdown",
            metadata={
                "conversation_id": 42,
                "severity": "high",
                "agent_id": 15,
                "generated_by": "admin-agent"
            },
            vectorize=True
        )
        
        # Returns:
        # {
        #   "document_id": "reports/2025-10-18/escalation_report_conv_42.md",
        #   "file_path": "data/uploads/ecosystem_1/reports/escalation_report_conv_42.md",
        #   "full_path": "/app/data/uploads/ecosystem_1/reports/escalation_report_conv_42.md",
        #   "size_bytes": 1523,
        #   "vectorized": true,
        #   "url": "https://app.laborforge.local/documents/reports/escalation_report_conv_42.md"
        # }
    """
```

**Implementation Location**: `modules/tools/file_management_tools.py`

**Resource Cost**: **2 action points** (IO operation)

**File Organization**:
```
data/uploads/ecosystem_{id}/
  ├── reports/
  │   ├── 2025-10-18/
  │   │   ├── escalation_report_conv_42.md
  │   │   └── system_health_report.md
  │   └── 2025-10-17/
  ├── analysis/
  │   ├── conversation_analysis_2025-10-18.json
  │   └── pattern_analysis_weekly.md
  ├── logs/
  │   └── agential_workflow_audit_2025-10-18.json
  └── summaries/
      └── daily_summary_2025-10-18.md
```

**Implementation**:
1. Validate filename (no path traversal, valid characters)
2. Generate full path: `data/uploads/ecosystem_{id}/{category}/{date}/{filename}`
3. Ensure directory exists (create if needed)
4. Write content to file
5. If `vectorize=True`:
   - Call `vector_upload_document_tool` with file path
   - Use collection name: `ecosystem_{id}_documents`
6. Store metadata in database (new table: `DocumentFiles`)
7. Deduct 2 action points
8. Return file details

**Database Schema** (New table):
```sql
CREATE TABLE document_files (
    id SERIAL PRIMARY KEY,
    document_id VARCHAR(500) UNIQUE NOT NULL,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    created_by_agent_id INTEGER REFERENCES agents(id),
    category VARCHAR(50) NOT NULL,
    filename VARCHAR(255) NOT NULL,
    file_path TEXT NOT NULL,
    size_bytes INTEGER,
    format VARCHAR(20),
    metadata JSONB,
    vectorized BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

**Integration with Vector Store**:
- If `vectorize=True`, document is chunked and embedded
- Searchable via `vector_search_documents_tool`
- Enables agents to recall past reports/analysis

---

### `read_document_file`

**Purpose**: Read existing documents created by agents.

**Function Signature**:
```python
@tool
def read_document_file(
    document_id: Optional[str] = None,
    filename: Optional[str] = None,
    category: Optional[str] = None,
    ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Read an existing document file from storage.
    
    Args:
        document_id: Unique document ID (from create_document_file)
        filename: Filename to search for (if document_id not provided)
        category: Filter by category (if searching by filename)
        ecosystem_id: Target ecosystem (defaults to calling agent's ecosystem)
    
    Returns:
        Dict with:
          - content: str - File content
          - metadata: Dict - Document metadata
          - size_bytes: int
          - created_at: datetime
          - created_by_agent: str - Agent name who created it
    
    Example:
        result = read_document_file(
            document_id="reports/2025-10-18/escalation_report_conv_42.md"
        )
        
        # Or search by filename
        result = read_document_file(
            filename="escalation_report_conv_42.md",
            category="reports"
        )
    """
```

**Resource Cost**: **1 action point** (read operation)

---

### `list_documents`

**Purpose**: List available documents by category/metadata.

**Function Signature**:
```python
@tool
def list_documents(
    category: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    metadata_filter: Optional[Dict[str, Any]] = None,
    limit: int = 50,
    ecosystem_id: Optional[int] = None
) -> List[Dict[str, Any]]:
    """
    List documents with optional filtering.
    
    Args:
        category: Filter by category ("reports", "analysis", etc.)
        date_from: ISO date string (e.g., "2025-10-01")
        date_to: ISO date string
        metadata_filter: Filter by metadata (e.g., {"severity": "high"})
        limit: Max results (default 50, max 200)
        ecosystem_id: Target ecosystem
    
    Returns:
        List of document summaries (without full content):
          - document_id: str
          - filename: str
          - category: str
          - size_bytes: int
          - created_at: datetime
          - metadata: Dict
    
    Example:
        # Get all escalation reports from last week
        docs = list_documents(
            category="reports",
            date_from="2025-10-11",
            metadata_filter={"severity": "high"},
            limit=20
        )
    """
```

**Resource Cost**: **1 action point** (query operation)

---

## Tool Category 3: Notifications

### `send_notification`

**Purpose**: Send notifications to ecosystem admins or users.

**Function Signature**:
```python
@tool
def send_notification(
    recipient_type: Literal["ecosystem_admin", "user", "email"] = "ecosystem_admin",
    recipient_id: Optional[int] = None,
    email_address: Optional[str] = None,
    subject: str = "",
    message: str = "",
    priority: Literal["normal", "high", "urgent"] = "normal",
    notification_type: Literal["info", "warning", "escalation", "success"] = "info",
    include_link: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    send_email: bool = True,
    send_in_app: bool = True
) -> Dict[str, Any]:
    """
    Send a notification to ecosystem admin, user, or email address.
    
    Supports:
    - In-app notifications (badge + notification center)
    - Email notifications (if SMTP configured)
    - Slack/Discord webhooks (future)
    
    Args:
        recipient_type: Who receives the notification
          - "ecosystem_admin": All admins in agent's ecosystem
          - "user": Specific user by ID
          - "email": Direct email address
        recipient_id: User ID (required if recipient_type="user")
        email_address: Email address (required if recipient_type="email")
        subject: Notification subject/title (max 200 chars)
        message: Notification body (markdown supported, max 2000 chars)
        priority: Affects UI styling and email routing
        notification_type: Affects icon/color in UI
        include_link: Optional link to conversation/document (relative path)
        metadata: Optional metadata for tracking
        send_email: Whether to send email (if SMTP configured)
        send_in_app: Whether to create in-app notification
    
    Returns:
        Dict with:
          - notification_id: str - Created notification ID (if in-app)
          - email_sent: bool - Whether email was sent
          - recipients: List[str] - Email addresses notified
          - status: str - "success", "partial", or "failed"
          - error: Optional[str] - Error message if failed
    
    Raises:
        ValueError: If recipient_type="user" but recipient_id not provided
        QuotaError: If calling agent out of action points (5 points)
        SMTPError: If email sending fails (logged, doesn't raise)
    
    Example:
        # Escalation to ecosystem admin
        result = send_notification(
            recipient_type="ecosystem_admin",
            subject="Escalation: Conversation #42 Requires Review",
            message=\"\"\"
            # Escalation Alert
            
            A conversation has been flagged for immediate review.
            
            **Conversation**: #42  
            **User**: user@example.com  
            **Issue**: Incorrect OAuth configuration guidance  
            **Severity**: High
            
            Please review the full escalation report attached.
            \"\"\",
            priority="high",
            notification_type="escalation",
            include_link="/conversations/42",
            metadata={"conversation_id": 42, "escalation_report_id": "reports/..."}
        )
        
        # Returns:
        # {
        #   "notification_id": "notif_123456",
        #   "email_sent": true,
        #   "recipients": ["admin1@example.com", "admin2@example.com"],
        #   "status": "success"
        # }
        
        # Coaching notification to specific agent
        result = send_notification(
            recipient_type="user",
            recipient_id=15,  # Agent's user_id
            subject="Performance Coaching Session Scheduled",
            message="A coaching session has been scheduled to discuss recent response quality...",
            priority="normal",
            notification_type="info",
            include_link="/conversations/456"
        )
    """
```

**Implementation Location**: `modules/tools/notification_tools.py`

**Resource Cost**: **5 action points** (to prevent notification spam)

**Rate Limiting** (Additional):
- Max 10 notifications per hour per agent
- Max 50 notifications per day per agent
- Enforced via `PublicInteractionLimit` table pattern

**Database Schema** (New table):
```sql
CREATE TABLE notifications (
    id SERIAL PRIMARY KEY,
    notification_id VARCHAR(100) UNIQUE NOT NULL,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    created_by_agent_id INTEGER REFERENCES agents(id),
    recipient_type VARCHAR(50) NOT NULL,
    recipient_user_id INTEGER REFERENCES users(id),
    recipient_email VARCHAR(255),
    subject VARCHAR(200) NOT NULL,
    message TEXT NOT NULL,
    priority VARCHAR(20) NOT NULL,
    notification_type VARCHAR(50) NOT NULL,
    link VARCHAR(500),
    metadata JSONB,
    read_at TIMESTAMP WITH TIME ZONE,
    email_sent BOOLEAN DEFAULT FALSE,
    email_sent_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX idx_notifications_recipient ON notifications(recipient_user_id, read_at);
CREATE INDEX idx_notifications_ecosystem ON notifications(ecosystem_id, created_at);
```

**Email Templates**:
- Templates stored in `modules/notifications/templates/`
- Variables: `{subject}`, `{message}`, `{link}`, `{ecosystem_name}`, `{priority}`
- Base template: `base_email.html`
- Specific templates:
  - `escalation_alert.html`
  - `coaching_notification.html`
  - `daily_summary.html` (future)

**SMTP Configuration**:
```yaml
# config/settings.yaml
notifications:
  email:
    enabled: true
    smtp_host: "smtp.example.com"
    smtp_port: 587
    smtp_username: "notifications@laborforge.local"
    smtp_password: "${SMTP_PASSWORD}"  # From environment
    from_address: "LaborForge Notifications <notifications@laborforge.local>"
    from_name: "LaborForge"
  in_app:
    enabled: true
    retention_days: 30  # Auto-delete read notifications after 30 days
```

**Integration Points**:
- Used by: Admin Agent (escalations), Robopsychologist (coaching), Summarizer (alerts)
- UI: Notifications appear in header badge (🔔 icon) and `/notifications` page
- Webhooks: Future support for Slack/Discord via `webhook_url` in metadata

---

## Tool Category 4: Database Queries

### `query_conversation_data`

**Purpose**: Enable agents to query conversation data for pattern analysis.

**Function Signature**:
```python
@tool
def query_conversation_data(
    conversation_ids: Optional[List[int]] = None,
    agent_id: Optional[int] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    quality_score_min: Optional[int] = None,
    quality_score_max: Optional[int] = None,
    tags: Optional[List[str]] = None,
    limit: int = 100,
    ecosystem_id: Optional[int] = None
) -> List[Dict[str, Any]]:
    """
    Query conversation data for analysis (read-only).
    
    Used for pattern detection, trend analysis, and reporting.
    
    Args:
        conversation_ids: Specific conversation IDs to retrieve
        agent_id: Filter by agent
        date_from: ISO date string
        date_to: ISO date string
        quality_score_min: Filter by quality score range
        quality_score_max: Filter by quality score range
        tags: Filter by tags (ANY match)
        limit: Max results (default 100, max 500)
        ecosystem_id: Target ecosystem
    
    Returns:
        List of conversation summaries:
          - conversation_id: int
          - title: str
          - agent_name: str
          - message_count: int
          - quality_score: int
          - summary: str
          - tags: List[str]
          - analysis_metadata: Dict
          - created_at: datetime
          - updated_at: datetime
    
    Example:
        # Find low-quality conversations from last week
        conversations = query_conversation_data(
            date_from="2025-10-11",
            quality_score_max=40,
            tags=["escalation"],
            limit=50
        )
        
        # Analyze specific agent's performance
        conversations = query_conversation_data(
            agent_id=15,
            date_from="2025-10-01",
            limit=200
        )
    """
```

**Resource Cost**: **10 action points** (database query can be expensive)

**Implementation Notes**:
- Read-only queries (no INSERT/UPDATE/DELETE)
- Results limited to calling agent's ecosystem (unless superuser)
- Query performance optimized with indexes
- Sensitive data (API keys, passwords) never returned

---

## Tool Registration

All tools must be registered in the tool system:

**Location**: `modules/tools/__init__.py`

```python
# Register agential workflow tools
from modules.tools.agential_workflow_tools import (
    create_agent_task,
    start_agent_conversation,
    update_conversation_metadata
)

from modules.tools.file_management_tools import (
    create_document_file,
    read_document_file,
    list_documents
)

from modules.tools.notification_tools import (
    send_notification
)

AGENTIAL_TOOLS = [
    create_agent_task,
    start_agent_conversation,
    update_conversation_metadata,
    create_document_file,
    read_document_file,
    list_documents,
    send_notification,
]

# Add to ALL_TOOLS registry
ALL_TOOLS.extend(AGENTIAL_TOOLS)
```

**Agent Configuration** (`imports/ecosystems/admin/agents.yaml`):

```yaml
- name: Summarizer
  slug: summarizer
  tools:
    - create_agent_task
    - update_conversation_metadata
    - save_agent_memory
    - recall_agent_memory
    - vector_search_documents_tool
    - tavily_search_tool

- name: Admin Agent
  slug: admin-agent
  tools:
    - create_agent_task
    - create_document_file
    - send_notification
    - query_conversation_data
    - get_system_stats
    - sync_models_from_provider
    - save_agent_memory
    - recall_agent_memory
    - vector_search_documents_tool
    - tavily_search_tool

- name: Robopsychologist
  slug: robopsychologist
  tools:
    - create_agent_task
    - start_agent_conversation
    - query_conversation_data
    - create_document_file
    - save_agent_memory
    - recall_agent_memory
    - vector_search_documents_tool
```

---

## Testing Strategy

### Unit Tests

**File**: `tests/unit/test_agential_tools.py`

Test cases:
- ✅ `test_create_agent_task_success` - Normal task creation
- ✅ `test_create_agent_task_invalid_agent` - Agent not found
- ✅ `test_create_agent_task_quota_exhausted` - Out of action points
- ✅ `test_start_agent_conversation_sync` - Conversation with wait_for_response=True
- ✅ `test_start_agent_conversation_async` - Conversation with wait_for_response=False
- ✅ `test_create_document_file` - File creation and storage
- ✅ `test_create_document_file_vectorize` - File creation with vectorization
- ✅ `test_send_notification_ecosystem_admin` - Notification to all admins
- ✅ `test_send_notification_rate_limit` - Rate limit enforcement
- ✅ `test_update_conversation_metadata` - Metadata update

### Integration Tests

**File**: `tests/integration/test_agential_workflow_tools.py`

Test cases:
- ✅ `test_cascading_tasks` - Agent creates task → Task executes → New task created
- ✅ `test_agent_conversation_full_flow` - Agent starts conversation → Target agent replies
- ✅ `test_document_vectorization` - Document created → Vectorized → Searchable
- ✅ `test_escalation_workflow` - Conversation → Analysis → Escalation → Email sent
- ✅ `test_resource_quota_integration` - Tool usage deducts action points correctly

### End-to-End Tests

**File**: `tests/e2e/test_agential_workflows.py`

Test scenarios:
- ✅ Conversation → Analysis → Escalation → Admin notified
- ✅ Conversation → Analysis → Coaching → Agent-agent conversation
- ✅ Multiple conversations → Pattern analysis → Weekly report generated
- ✅ System agent quota exhaustion → Graceful degradation

---

## Security Considerations

1. **Permission Checks**:
   - Tools validate calling agent has access to target ecosystem
   - Agent-agent conversations require both agents be in same or compatible ecosystems
   - Document access respects ecosystem boundaries

2. **Quota Enforcement**:
   - All tools pre-check action points via `QuotaManager.check_action_allowed()`
   - High-cost tools (>10 points) may require approval
   - Rate limits prevent spam (notifications, task creation)

3. **Input Validation**:
   - All string inputs sanitized (no SQL injection, XSS)
   - File paths validated (no path traversal)
   - Email addresses validated (proper format)

4. **Audit Trail**:
   - All tool calls logged with: agent_id, tool_name, parameters, result, cost
   - Audit log queryable via admin UI
   - Retention: 90 days (configurable)

5. **Rate Limiting**:
   - Notification tool: 10/hour, 50/day per agent
   - Task creation: 100/hour per ecosystem
   - Agent conversation: 20/hour per agent

---

## Migration Plan

### Phase 1: Tool Implementation
1. Create `modules/tools/agential_workflow_tools.py`
2. Create `modules/tools/file_management_tools.py`
3. Create `modules/tools/notification_tools.py`
4. Register tools in `modules/tools/__init__.py`
5. Run unit tests

### Phase 2: Database Schema
1. Create Alembic migration for new tables:
   - `document_files`
   - `notifications`
   - Update `conversations` table (add `analysis_metadata`, `summary`, `quality_score`)
   - Update `tasks` table (add `parent_task_id`)
2. Run migration: `alembic upgrade head`

### Phase 3: Agent Configuration
1. Enable Summarizer agent in `imports/ecosystems/admin/agents.yaml`
2. Add tools to agent tool lists
3. Reseed database

### Phase 4: Integration Testing
1. Run integration tests
2. Manual testing with real conversations
3. Verify quota integration
4. Verify notifications work

---

## Appendix: Tool Cost Summary

| Tool | Cost (Action Points) | Reason |
|------|----------------------|--------|
| `create_agent_task` | 1 | Spawning work is cheap |
| `start_agent_conversation` | 5 | Coordination has moderate cost |
| `update_conversation_metadata` | 1 | Simple database write |
| `create_document_file` | 2 | IO operation |
| `read_document_file` | 1 | Read operation |
| `list_documents` | 1 | Query operation |
| `send_notification` | 5 | Prevent spam |
| `query_conversation_data` | 10 | Expensive database query |

**Total for typical escalation workflow**: ~25 action points
- Analysis (10) + Task creation (1) + Document file (2) + Notification (5) + Metadata update (1) + Memory save (3) + Conversation query (3)

---

**Document History**:
- v1.0.0 (2025-10-18): Initial tool specifications

