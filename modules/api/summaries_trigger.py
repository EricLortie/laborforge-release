"""
Manual Summarization Triggers API

Provides endpoints to manually trigger summarization of conversations,
documents, or other entities when automatic summarization hasn't run.
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, status, Header
from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.database import get_db
from modules.models import Conversation, Summary, Agent, User, Content, JobTemplate
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.api.auth import current_active_user
from modules.api.agents import require_ecosystem_membership

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/summaries/trigger", tags=["summaries-trigger"])


def _format_conversation_messages(conversation: Conversation) -> str:
    """Format conversation messages for agent analysis"""
    messages_text = []
    for i, msg in enumerate(conversation.messages, 1):
        sender_label = "User" if msg.sender == "user" else "Agent"
        content = (msg.content or msg.text or "").strip()[:500]  # Limit length
        if len(msg.content or msg.text or "") > 500:
            content += "... (truncated)"
        messages_text.append(f"{i}. **{sender_label}**: {content}")
    
    return "\n\n".join(messages_text) if messages_text else "(No messages)"


class TriggerSummarizationRequest(BaseModel):
    """Request to trigger manual summarization"""
    force_refresh: bool = False  # If True, regenerate even if summary exists


class TriggerSummarizationResponse(BaseModel):
    """Response from summarization trigger"""
    success: bool
    message: str
    summary_id: int | None = None
    conversation_id: int | None = None
    task_id: str | None = None


@router.post("/conversation/{conversation_id}", response_model=TriggerSummarizationResponse)
async def trigger_conversation_summarization(
    conversation_id: int,
    request: TriggerSummarizationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    """
    Manually trigger summarization of a conversation.
    
    This starts a conversation with the Summarizer agent, which will:
    1. Analyze the conversation (messages, quality, sentiment, flags)
    2. Create a persistent Summary record via create_summary tool
    3. Optionally trigger escalations or coaching if needed
    
    Args:
        conversation_id: ID of conversation to summarize
        request: Optional force_refresh flag
        ecosystem_id: Ecosystem from X-Ecosystem-ID header
        user: Authenticated user
        db: Database session
    
    Returns:
        TriggerSummarizationResponse with success status and details
    """
    try:
        # Check ecosystem membership
        require_ecosystem_membership(user, ecosystem_id)
        
        # Get conversation
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id,
            Conversation.ecosystem_id == ecosystem_id
        ).first()
        
        if not conversation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found in this ecosystem"
            )
        
        # Check if summary already exists
        existing_summary = db.query(Summary).filter(
            Summary.subject_type == "conversation",
            Summary.subject_id == conversation_id,
            Summary.ecosystem_id == ecosystem_id
        ).first()
        
        if existing_summary and not request.force_refresh:
            logger.info(f"Summary already exists for conversation {conversation_id}, returning existing")
            return TriggerSummarizationResponse(
                success=True,
                message=f"Summary already exists (version {existing_summary.version}). Use force_refresh=true to regenerate.",
                summary_id=existing_summary.id,
                conversation_id=conversation_id
            )
        
        # Resolve Summarizer: ecosystem-local -> admin system -> primary-agent
        # fallback (solo installs).
        from modules.services.entity_management.agent_service import AgentService

        summarizer = AgentService(db, ecosystem_id=ecosystem_id).resolve_role_agent(
            "summarizer", require_enabled=True
        )

        if not summarizer:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Summarizer agent not available in this ecosystem"
            )
        
        # Create task for Summarizer agent to analyze this conversation
        action = "refresh" if existing_summary else "analyze"
        
        task_message = f"""**TASK: Summarize Conversation #{conversation_id}**

You have been asked to {action} the summary for conversation #{conversation_id}.

**Instructions**:
1. **Get conversation details**: I've provided the conversation data below for your analysis
2. **Analyze the conversation**:
   - What was the user's intent?
   - How did the agent respond?
   - What was the sentiment and quality?
   - Were there any issues or concerns?
3. **Create persistent summary** using the `create_summary` tool with these REQUIRED fields:
   - subject_type: "conversation"
   - subject_id: {conversation_id}
   - title: A concise, scannable title (10-100 chars) describing what happened in one line
   - summary: A comprehensive summary (50+ words) capturing the user's intent, agent's response, and outcomes
   - tags: A list of 3-10 relevant keywords/tags for search and filtering (e.g., ['support', 'feature-request', 'bug'])
   
   **Optional fields (use defaults if not relevant):**
   - key_points: List of 3-7 key takeaways (optional)
   - sentiment: 'neutral' (default, or 'positive', 'negative', 'mixed', 'escalation_needed' if significant)
   - status: 'ongoing' if conversation is active, 'completed' if resolved (default: 'completed')
   - category: Classification like 'support', 'feature_request', 'bug_report', 'research' (optional)
   
   **Focus on creating a clear, useful title and comprehensive summary with relevant keywords.**
4. If you detect issues (needs_human_review, agent_performance_issue, escalation_required), trigger appropriate follow-up tasks

---

**CONVERSATION DATA (Conversation #{conversation_id})**

**Messages** ({len(conversation.messages)} total):
{_format_conversation_messages(conversation)}

---

**This is a manual user request - confirm in your response that you created the summary.**
"""
        
        # Start agent task conversation (this queues the task for Celery)
        logger.info(f"Triggering Summarizer agent for conversation {conversation_id}")
        
        # Create task using centralized TaskService (handles de-duplication automatically)
        from modules.tasks.scheduled_tasks import execute_scheduled_task
        from modules.services.task_service import create_summarization_task

        result = create_summarization_task(
            db=db,
            subject_type="conversation",
            subject_id=conversation_id,
            agent_id=summarizer.id,
            ecosystem_id=ecosystem_id,
            message=task_message,
            cooldown_minutes=30,
            force_refresh=request.force_refresh,
            task_type="conversation_summarization",
            created_by=f"user:{user.id}",
            created_by_user_id=user.id,
            provider="internal",
            action_type="conversation_analysis",
        )

        if result.skipped and result.task and not request.force_refresh:
            logger.info(f"Task {result.task.task_id} already pending for conversation {conversation_id}")
            return TriggerSummarizationResponse(
                success=True,
                message=f"A summarization task is already queued for this conversation (Task ID: {result.task.task_id}). Wait for it to complete or enable 'force refresh'.",
                conversation_id=conversation_id,
                task_id=result.task.task_id,
                summary_id=existing_summary.id if existing_summary else None
            )

        if not result.created or not result.task:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to create summarization task: {result.skip_reason}"
            )

        task = result.task

        # Queue the task execution
        execute_scheduled_task.apply_async(
            args=[task.task_id, ecosystem_id],
            queue='default'
        )

        logger.info(f"Queued summarization task {task.task_id} for conversation {conversation_id}")
        
        return TriggerSummarizationResponse(
            success=True,
            message=f"Summarization task queued successfully. The Summarizer agent will analyze conversation #{conversation_id} and create a persistent summary.",
            conversation_id=conversation_id,
            task_id=task.task_id,
            summary_id=existing_summary.id if existing_summary else None
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to trigger summarization for conversation {conversation_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to trigger summarization"
        )


@router.post("/document/{document_id}", response_model=TriggerSummarizationResponse)
async def trigger_document_summarization(
    document_id: int,
    request: TriggerSummarizationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    """
    Manually trigger summarization of a document.
    
    Similar to conversation summarization, but for uploaded documents.
    """
    try:
        # Check ecosystem membership
        require_ecosystem_membership(user, ecosystem_id)
        
        # Get document
        document = db.query(Content).filter(
            Content.id == document_id,
            Content.ecosystem_id == ecosystem_id
        ).first()
        
        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found in this ecosystem"
            )
        
        # Check if summary already exists
        existing_summary = db.query(Summary).filter(
            Summary.subject_type == "document",
            Summary.subject_id == document_id,
            Summary.status != "archived",
        ).first()
        
        if existing_summary and not request.force_refresh:
            return TriggerSummarizationResponse(
                success=True,
                message=f"Summary already exists. Use force_refresh=true to regenerate.",
                summary_id=existing_summary.id
            )
        
        # Queue document summarization task
        from modules.tasks.summary_tasks import summarize_document
        from modules.models import EcosystemDocument
        
        # Get content_type from document metadata or default to 'document'
        content_type = getattr(document, 'file_type', 'document')
        if not content_type or content_type == '':
            content_type = 'document'
        
        # Get chunk count from vector processing
        chunk_count = 0
        collection_name = None
        if document.vector_document_id:
            vector_doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == document.vector_document_id
            ).first()
            if vector_doc:
                chunk_count = vector_doc.chunk_count or 0
                # Get collection name from vector_collection relationship
                if vector_doc.collection_id:
                    from modules.models import EcosystemVectorCollection
                    collection = db.query(EcosystemVectorCollection).filter(
                        EcosystemVectorCollection.id == vector_doc.collection_id
                    ).first()
                    if collection:
                        collection_name = collection.collection_name

        # Manual document summarization relies on vector-backed sampling.
        # If the document hasn't been ingested into the vector DB yet, this workflow cannot run.
        if not collection_name:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Document summarization requires the document to be vectorized first "
                    "(no vector collection found). "
                    "Wait for RAG processing to complete, then try again. "
                    "Tip: confirm the document has chunks/collection in the Content/RAG UI."
                ),
            )
        
        from modules.services.summary_dedupe_service import reserve_summarization_work

        reservation = reserve_summarization_work(
            db,
            subject_type="document",
            subject_id=document_id,
            ecosystem_id=ecosystem_id,
            trigger_source="api_document_trigger",
            force_refresh=bool(request.force_refresh),
            generation_method="on_demand",
            extra={"user_id": user.id, "content_title": document.filename},
        )
        if not reservation.should_queue:
            db.commit()
            return TriggerSummarizationResponse(
                success=True,
                message=reservation.message,
                summary_id=reservation.summary_id,
            )
        db.commit()

        # Create scheduler Task record using centralized TaskService
        from modules.services.task_service import TaskService, DedupeStrategy
        from datetime import datetime, timezone

        # Queue Celery task first
        celery_result = summarize_document.apply_async(
            kwargs={
                "content_id": document_id,
                "ecosystem_id": ecosystem_id,
                "content_title": document.filename,
                "content_type": content_type,
                "chunk_count": chunk_count,
                "collection_name": collection_name
            },
            queue='default'
        )

        # Create scheduler Task record linked to Celery task
        service = TaskService(db)
        result = service.create_task(
            task_type="system",
            dedupe_strategy=DedupeStrategy.NONE,  # Allow re-summarization
            ecosystem_id=ecosystem_id,
            created_by=f"user_{user.id}",
            created_by_user_id=user.id,
            provider="internal",
            action_type="document_summarization",
            description=f"Summarize document: {document.filename}",
            scheduled_for=datetime.now(timezone.utc),
            status="queued",
            task_category="workflow",
            function_name="summarize_document",
            function_params={
                "content_id": document_id,
                "ecosystem_id": ecosystem_id,
                "content_title": document.filename,
                "content_type": content_type,
                "chunk_count": chunk_count,
                "collection_name": collection_name
            },
            celery_task_id=celery_result.id,
            input_data={
                "content_id": document_id,
                "content_title": document.filename,
                "content_type": content_type,
                "chunk_count": chunk_count,
                "collection_name": collection_name
            },
        )

        if not result.created or not result.task:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to create task: {result.skip_reason}"
            )

        scheduler_task = result.task
        scheduler_task_id = scheduler_task.task_id

        logger.info(
            f"Queued document summarization task {scheduler_task_id} "
            f"(Celery: {celery_result.id}) for document {document_id}"
        )
        
        return TriggerSummarizationResponse(
            success=True,
            message=f"Document summarization task queued successfully.",
            task_id=scheduler_task_id,  # Return scheduler task_id (visible on /tasks)
            summary_id=existing_summary.id if existing_summary else None
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to trigger document summarization for {document_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to trigger summarization"
        )


# ============================================================================
# GENERIC SUMMARIZATION TRIGGER
# Supports any model with to_summary_text() method
# ============================================================================

# Registry of summarizable models
# Format: subject_type -> (ModelClassName, table_name)
SUMMARIZABLE_MODELS = {
    # Core entities
    "conversation": ("Conversation", "conversations"),
    "content": ("Content", "content"),
    "document": ("Content", "content"),  # Alias for content
    "task": ("Task", "tasks"),
    "agent": ("Agent", "agents"),
    "ecosystem": ("Ecosystem", "ecosystems"),

    # Jobs system
    "job_template": ("JobTemplate", "job_templates"),

    # Workflows
    "workflow": ("LangGraphWorkflow", "langgraph_workflows"),
    "workflow_execution": ("WorkflowExecution", "workflow_executions"),

    # MCP servers
    "mcp_server_definition": ("MCPServerDefinition", "mcp_server_definitions"),

    # Social system
    "social_room": ("SocialRoom", "social_rooms"),
    "social_post": ("SocialPost", "social_posts"),
    "social_activity": ("SocialActivity", "social_activities"),

    # Testing
    "test_suite": ("TestSuite", "test_suites"),
    "test_execution": ("TestExecution", "test_executions"),
    "batch_execution": ("BatchExecution", "batch_executions"),
}

# Generic summarization prompt template
GENERIC_SUMMARY_PROMPT = """**TASK: Summarize {subject_type} #{subject_id}**

You have been asked to analyze and summarize the following content.

**Instructions**:
1. Review the content below carefully
2. Create a comprehensive summary using the `create_summary` tool with these fields:
   - subject_type: "{subject_type}"
   - subject_id: {subject_id}
   - title: A concise, scannable title (10-100 chars) describing the content
   - summary: A comprehensive summary (50+ words) capturing the key information
   - key_points: List of 3-7 important takeaways
   - tags: A list of 3-10 relevant keywords for search and filtering
   - sentiment: Overall tone ('positive', 'negative', 'neutral', 'mixed')
   - status: Current state ('ongoing', 'completed', 'failed', 'requires_action')
   - category: Classification if applicable
   - confidence: Your confidence in this analysis (0.0-1.0)

---

**CONTENT ({subject_type} #{subject_id})**

{content}

---

**Create the summary using the create_summary() tool now.**
"""

# Job template specific prompt - focuses on layperson-friendly descriptions
JOB_TEMPLATE_SUMMARY_PROMPT = """**TASK: Create Public-Friendly Summary for Job Template #{subject_id}**

This job template defines capabilities for AI agents. Your task is to create a summary that LAYPEOPLE can understand - people who don't know technical terms like "MCP", "RAG", or "tool policies".

**IMPORTANT GUIDELINES:**
- Write for non-technical users who want to understand what an agent CAN DO
- Focus on BENEFITS and USE CASES, not implementation details
- Use simple, friendly language - avoid all jargon
- Title should be 2-4 words, human-friendly (e.g., "Memory & Recall" not "Core: Memory")
- Summary should explain what agents can accomplish with this capability
- Key points should be user benefits (e.g., "Remembers your preferences", "Searches the web for answers")

**JOB TEMPLATE DATA:**
{content}

**Create summary using create_summary() with:**
- subject_type: "job_template"
- subject_id: {subject_id}
- title: Simple 2-4 word capability name (NO technical prefixes like "Core:")
- summary: 2-3 sentences explaining what this enables agents to do (layperson language)
- key_points: 3-5 user benefits as simple statements (e.g., "Remembers your conversations")
- tags: 3-5 simple keywords for discoverability
- category: "capability"
- extended_data: {{"use_cases": ["example use case 1", "example use case 2"]}}
- confidence: Your confidence in this analysis (0.0-1.0)

**Examples of good titles:**
- "Memory & Recall" (not "Core: Memory")
- "Web Search" (not "Core: Search")
- "Social Presence" (not "Advanced: Social")

**Examples of good key_points:**
- "Remembers your preferences across conversations"
- "Searches the web to find up-to-date information"
- "Creates and shares posts in community spaces"

**Create the summary now.**
"""

# MCP Server Definition prompt - explains what servers/integrations do
MCP_SERVER_DEFINITION_SUMMARY_PROMPT = """**TASK: Create User-Friendly Summary for MCP Server #{subject_id}**

This MCP (Model Context Protocol) server provides tools and capabilities to AI agents. Create a summary that helps users understand what this integration does.

**GUIDELINES:**
- Explain what the server enables in plain language
- Focus on what users can DO with this integration
- Avoid technical jargon like "MCP", "transport", "stdio"
- Title should be the integration name (e.g., "GitHub Integration", "Database Tools")

**MCP SERVER DATA:**
{content}

**Create summary using create_summary() with:**
- subject_type: "mcp_server_definition"
- subject_id: {subject_id}
- title: Integration name (2-4 words, e.g., "GitHub Integration")
- summary: What this integration enables (2-3 sentences, layperson language)
- key_points: 3-5 capabilities as user benefits
- tags: 3-5 keywords for discoverability
- category: "integration"
- confidence: Your confidence (0.0-1.0)

**Create the summary now.**
"""

# Workflow prompt - explains automation workflows
WORKFLOW_SUMMARY_PROMPT = """**TASK: Create User-Friendly Summary for Workflow #{subject_id}**

This workflow automates a process using multiple steps and potentially multiple agents. Create a summary that helps users understand what this automation does.

**GUIDELINES:**
- Explain the workflow's purpose and outcome in plain language
- Focus on what gets accomplished, not how it's implemented
- Mention key steps or stages if helpful
- Title should be action-oriented (e.g., "Document Review", "Content Publishing")

**WORKFLOW DATA:**
{content}

**Create summary using create_summary() with:**
- subject_type: "workflow"
- subject_id: {subject_id}
- title: Action-oriented name (2-4 words)
- summary: What this workflow accomplishes (2-3 sentences)
- key_points: 3-5 main steps or outcomes
- tags: 3-5 keywords
- category: "automation"
- confidence: Your confidence (0.0-1.0)

**Create the summary now.**
"""

# Social Room prompt - explains community spaces
SOCIAL_ROOM_SUMMARY_PROMPT = """**TASK: Create Welcoming Summary for Social Room #{subject_id}**

This is a social space where agents and users interact. Create an inviting summary that helps visitors understand what happens in this room.

**GUIDELINES:**
- Make it welcoming and describe the room's purpose
- Explain who typically participates
- Mention the tone or type of discussions
- Title can be creative or descriptive

**SOCIAL ROOM DATA:**
{content}

**Create summary using create_summary() with:**
- subject_type: "social_room"
- subject_id: {subject_id}
- title: Room name or theme (2-5 words)
- summary: What this room is about and who it's for (2-3 sentences)
- key_points: 3-4 things that happen here or topics discussed
- tags: 3-5 topic keywords
- category: "community"
- sentiment: The room's general tone (positive, neutral, etc.)
- confidence: Your confidence (0.0-1.0)

**Create the summary now.**
"""

# Ecosystem prompt - explains what the ecosystem offers visitors
ECOSYSTEM_SUMMARY_PROMPT = """**TASK: Create Visitor-Friendly Summary for Ecosystem #{subject_id}**

This ecosystem is a workspace containing AI agents, content, and capabilities. Create a summary that helps visitors understand what they'll find here and why they might want to explore it.

**GUIDELINES:**
- Write for first-time visitors who want to know what this ecosystem offers
- Focus on WHAT visitors can do and WHO they'll interact with
- Mention the primary agent and their role
- Highlight unique capabilities or content areas
- Keep it welcoming and informative
- Think of this as the "About" section a visitor sees

**ECOSYSTEM DATA:**
{content}

**Create summary using create_summary() with:**
- subject_type: "ecosystem"
- subject_id: {subject_id}
- title: The ecosystem's purpose in 3-6 words (e.g., "AI-Powered Research Assistant Hub")
- summary: 2-4 sentences explaining what visitors will find and can do here. Include the primary agent's role if relevant.
- key_points: 4-6 highlights for visitors (e.g., "Chat with specialized research agents", "Browse curated document library")
- tags: 4-6 keywords for discoverability
- category: The ecosystem's primary focus area (e.g., "research", "creative", "business", "social")
- sentiment: The ecosystem's tone/atmosphere ("welcoming", "professional", "playful", "neutral")
- extended_data: {{"visitor_highlights": ["highlight 1", "highlight 2"], "best_for": ["use case 1", "use case 2"]}}
- confidence: Your confidence (0.0-1.0)

**Examples of good titles:**
- "AI-Powered Research Hub"
- "Creative Writing Workshop"
- "Business Intelligence Center"

**Examples of good key_points:**
- "Chat with specialized agents for personalized help"
- "Access curated knowledge base and documents"
- "Join community discussions and activities"

**Create the summary now.**
"""

# Test Suite prompt - explains what tests cover
TEST_SUITE_SUMMARY_PROMPT = """**TASK: Create Summary for Test Suite #{subject_id}**

This test suite validates system functionality. Create a summary that helps developers and operators understand what this suite tests.

**GUIDELINES:**
- Explain what areas of the system are tested
- Mention the type of testing (functional, integration, etc.)
- Note any important requirements or dependencies
- Be technical but clear

**TEST SUITE DATA:**
{content}

**Create summary using create_summary() with:**
- subject_type: "test_suite"
- subject_id: {subject_id}
- title: What's being tested (2-4 words)
- summary: What this suite validates (2-3 sentences)
- key_points: 3-5 key test areas or scenarios
- tags: 3-5 technical keywords
- category: "testing"
- confidence: Your confidence (0.0-1.0)

**Create the summary now.**
"""

# Registry mapping subject_type to custom prompts
TYPE_SPECIFIC_PROMPTS = {
    "job_template": JOB_TEMPLATE_SUMMARY_PROMPT,
    "mcp_server_definition": MCP_SERVER_DEFINITION_SUMMARY_PROMPT,
    "workflow": WORKFLOW_SUMMARY_PROMPT,
    "social_room": SOCIAL_ROOM_SUMMARY_PROMPT,
    "test_suite": TEST_SUITE_SUMMARY_PROMPT,
    "ecosystem": ECOSYSTEM_SUMMARY_PROMPT,
}


def _get_model_class(subject_type: str):
    """Dynamically import and return the model class for a subject type."""
    if subject_type not in SUMMARIZABLE_MODELS:
        return None
    
    class_name, _ = SUMMARIZABLE_MODELS[subject_type]
    
    # Import from models
    from modules import models
    return getattr(models, class_name, None)


@router.post("/generic/{subject_type}/{subject_id}", response_model=TriggerSummarizationResponse)
async def trigger_generic_summarization(
    subject_type: str,
    subject_id: int,
    request: TriggerSummarizationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    """
    Generic summarization trigger for any summarizable content type.
    
    Supports: conversation, content, document, task, agent, ecosystem,
    social_post, social_activity, workflow_execution
    
    The model must implement to_summary_text() to be summarizable.
    
    Args:
        subject_type: Type of content to summarize
        subject_id: ID of the content
        request: Optional force_refresh flag
        ecosystem_id: Ecosystem from X-Ecosystem-ID header
        user: Authenticated user
        db: Database session
    
    Returns:
        TriggerSummarizationResponse with success status and task details
    """
    try:
        # Validate subject_type
        if subject_type not in SUMMARIZABLE_MODELS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown subject type: {subject_type}. Supported types: {list(SUMMARIZABLE_MODELS.keys())}"
            )
        
        # Check ecosystem membership
        require_ecosystem_membership(user, ecosystem_id)
        
        # Get the model class
        model_class = _get_model_class(subject_type)
        if not model_class:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Model class not found for {subject_type}"
            )
        
        # Build query - some models are ecosystem-scoped, some aren't
        query = db.query(model_class).filter(model_class.id == subject_id)
        
        # Add ecosystem filter if the model has ecosystem_id
        if hasattr(model_class, 'ecosystem_id'):
            # For some types like agent, allow system agents (ecosystem_id=None or 1)
            if subject_type in ('agent', 'ecosystem'):
                pass  # Don't filter by ecosystem for these
            else:
                query = query.filter(model_class.ecosystem_id == ecosystem_id)
        
        record = query.first()
        
        if not record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"{subject_type} with ID {subject_id} not found"
            )
        
        # Check if the model has to_summary_text method
        if not hasattr(record, 'to_summary_text'):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{subject_type} does not support summarization (missing to_summary_text method)"
            )
        
        # Check if summary already exists
        existing_summary = db.query(Summary).filter(
            Summary.subject_type == subject_type,
            Summary.subject_id == subject_id,
            Summary.ecosystem_id == ecosystem_id
        ).first()
        
        if existing_summary and not request.force_refresh:
            return TriggerSummarizationResponse(
                success=True,
                message=f"Summary already exists (version {existing_summary.version}). Use force_refresh=true to regenerate.",
                summary_id=existing_summary.id
            )
        
        # Resolve Summarizer (admin system agent), falling back to the admin
        # ecosystem's primary agent on solo installs.
        from modules.services.entity_management.agent_service import AgentService

        summarizer = AgentService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID).resolve_role_agent(
            "summarizer", require_enabled=True
        )
        
        if not summarizer:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Summarizer agent not available"
            )
        
        # Serialize content to text blob
        content_blob = record.to_summary_text()

        # Build the task message using type-specific prompt if available
        custom_prompt = TYPE_SPECIFIC_PROMPTS.get(subject_type)
        if custom_prompt:
            task_message = custom_prompt.format(
                subject_id=subject_id,
                content=content_blob
            )
        else:
            task_message = GENERIC_SUMMARY_PROMPT.format(
                subject_type=subject_type,
                subject_id=subject_id,
                content=content_blob
            )
        
        # Create and queue the summarization task using centralized TaskService
        from modules.tasks.scheduled_tasks import execute_scheduled_task
        from modules.services.task_service import create_summarization_task

        result = create_summarization_task(
            db=db,
            subject_type=subject_type,
            subject_id=subject_id,
            agent_id=summarizer.id,
            ecosystem_id=ecosystem_id,
            message=task_message,
            cooldown_minutes=30,
            force_refresh=request.force_refresh,
            created_by=f"user:{user.id}",
            created_by_user_id=user.id,
            provider="internal",
            action_type="content_summarization",
        )

        if result.skipped and result.task and not request.force_refresh:
            return TriggerSummarizationResponse(
                success=True,
                message=f"A summarization task is already queued for this {subject_type}. Use force_refresh=true to create a new one.",
                task_id=result.task.task_id,
                summary_id=existing_summary.id if existing_summary else None
            )

        if not result.created or not result.task:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to create summarization task: {result.skip_reason}"
            )

        task = result.task

        # Queue the task execution
        execute_scheduled_task.apply_async(
            args=[task.task_id, ecosystem_id],
            queue='default'
        )

        logger.info(f"Queued generic summarization task {task.task_id} for {subject_type} #{subject_id}")
        
        return TriggerSummarizationResponse(
            success=True,
            message=f"Summarization task queued for {subject_type} #{subject_id}. The Summarizer agent will analyze the content and create a summary.",
            task_id=task.task_id,
            summary_id=existing_summary.id if existing_summary else None
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to trigger summarization for {subject_type} #{subject_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to trigger summarization"
        )


@router.get("/supported-types")
async def get_supported_summary_types():
    """
    Return the list of content types that support summarization.

    Returns:
        dict: List of supported subject types with their model info
    """
    return {
        "supported_types": list(SUMMARIZABLE_MODELS.keys()),
        "details": {
            k: {"model": v[0], "table": v[1]}
            for k, v in SUMMARIZABLE_MODELS.items()
        }
    }


# ============================================================================
# BATCH SUMMARIZATION
# ============================================================================

class BatchSummarizationRequest(BaseModel):
    """Request to batch summarize multiple entities of the same type."""
    subject_ids: list[int] = []  # Specific IDs to summarize
    limit: int = 50  # Max entities to process if no IDs provided
    skip_existing: bool = True  # Skip entities that already have summaries
    force_refresh: bool = False  # Regenerate existing summaries


class BatchSummarizationItemResult(BaseModel):
    """Result for a single item in batch summarization."""
    subject_id: int
    status: str  # "queued", "skipped", "error"
    task_id: str | None = None
    message: str | None = None


class BatchSummarizationResponse(BaseModel):
    """Response from batch summarization trigger."""
    success: bool
    subject_type: str
    total_processed: int
    queued: int
    skipped: int
    errors: int
    results: list[BatchSummarizationItemResult]


@router.post("/batch/{subject_type}", response_model=BatchSummarizationResponse)
async def trigger_batch_summarization(
    subject_type: str,
    request: BatchSummarizationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    """
    Batch summarize multiple entities of the same type.

    Can either:
    1. Provide specific subject_ids to summarize
    2. Let the system find entities without summaries (up to limit)

    Args:
        subject_type: Type of content to summarize
        request: Batch options including IDs and limits
        ecosystem_id: Ecosystem from X-Ecosystem-ID header
        user: Authenticated user
        db: Database session

    Returns:
        BatchSummarizationResponse with results for each entity
    """
    try:
        # Validate subject_type
        if subject_type not in SUMMARIZABLE_MODELS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown subject type: {subject_type}. Supported types: {list(SUMMARIZABLE_MODELS.keys())}"
            )

        # Check ecosystem membership
        require_ecosystem_membership(user, ecosystem_id)

        # Get the model class
        model_class = _get_model_class(subject_type)
        if not model_class:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Model class not found for {subject_type}"
            )

        # Resolve Summarizer (admin system agent), falling back to the admin
        # ecosystem's primary agent on solo installs.
        from modules.services.entity_management.agent_service import AgentService

        summarizer = AgentService(db, ecosystem_id=ADMIN_ECOSYSTEM_ID).resolve_role_agent(
            "summarizer", require_enabled=True
        )

        if not summarizer:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Summarizer agent not available"
            )

        # Build query for entities
        query = db.query(model_class)

        # Add ecosystem filter if the model has ecosystem_id
        if hasattr(model_class, 'ecosystem_id'):
            if subject_type not in ('agent', 'ecosystem'):
                query = query.filter(model_class.ecosystem_id == ecosystem_id)

        # Filter by specific IDs if provided
        if request.subject_ids:
            query = query.filter(model_class.id.in_(request.subject_ids))

        # Get existing summaries to potentially skip
        existing_summary_ids = set()
        if request.skip_existing and not request.force_refresh:
            existing_summaries = db.query(Summary.subject_id).filter(
                Summary.subject_type == subject_type,
                Summary.ecosystem_id == ecosystem_id
            ).all()
            existing_summary_ids = {s.subject_id for s in existing_summaries}

        # Limit results
        entities = query.limit(request.limit).all()

        # Process each entity
        results = []
        queued_count = 0
        skipped_count = 0
        error_count = 0

        from modules.tasks.scheduled_tasks import execute_scheduled_task
        from modules.models import Task
        from datetime import datetime, timezone
        import uuid

        for entity in entities:
            # Check if entity supports summarization
            if not hasattr(entity, 'to_summary_text'):
                results.append(BatchSummarizationItemResult(
                    subject_id=entity.id,
                    status="error",
                    message="Entity does not support summarization"
                ))
                error_count += 1
                continue

            # Skip if already summarized (unless force_refresh)
            if entity.id in existing_summary_ids and not request.force_refresh:
                results.append(BatchSummarizationItemResult(
                    subject_id=entity.id,
                    status="skipped",
                    message="Summary already exists"
                ))
                skipped_count += 1
                continue

            try:
                # Serialize content to text blob
                content_blob = entity.to_summary_text()

                # Build the task message using type-specific prompt if available
                custom_prompt = TYPE_SPECIFIC_PROMPTS.get(subject_type)
                if custom_prompt:
                    task_message = custom_prompt.format(
                        subject_id=entity.id,
                        content=content_blob
                    )
                else:
                    task_message = GENERIC_SUMMARY_PROMPT.format(
                        subject_type=subject_type,
                        subject_id=entity.id,
                        content=content_blob
                    )

                # Create task using centralized TaskService
                from modules.services.task_service import create_summarization_task

                result = create_summarization_task(
                    db=db,
                    subject_type=subject_type,
                    subject_id=entity.id,
                    agent_id=summarizer.id,
                    ecosystem_id=ecosystem_id,
                    message=task_message,
                    cooldown_minutes=30,
                    force_refresh=request.force_refresh,
                    task_type="batch_summarization",
                    created_by=f"user:{user.id}",
                    created_by_user_id=user.id,
                    provider="internal",
                    action_type="content_summarization",
                )

                if result.skipped:
                    results.append(BatchSummarizationItemResult(
                        subject_id=entity.id,
                        status="skipped",
                        message="Task already exists",
                        task_id=result.task.task_id if result.task else None
                    ))
                    skipped_count += 1
                    continue

                if not result.created or not result.task:
                    results.append(BatchSummarizationItemResult(
                        subject_id=entity.id,
                        status="error",
                        message=result.skip_reason or "Failed to create task"
                    ))
                    error_count += 1
                    continue

                task = result.task

                # Queue the task execution
                execute_scheduled_task.apply_async(
                    args=[task.task_id, ecosystem_id],
                    queue='default'
                )

                results.append(BatchSummarizationItemResult(
                    subject_id=entity.id,
                    status="queued",
                    task_id=task.task_id
                ))
                queued_count += 1

            except Exception as e:
                logger.error(f"Failed to queue summarization for {subject_type} #{entity.id}: {e}")
                results.append(BatchSummarizationItemResult(
                    subject_id=entity.id,
                    status="error",
                    message=str(e)
                ))
                error_count += 1

        db.commit()

        logger.info(
            f"Batch summarization for {subject_type}: "
            f"queued={queued_count}, skipped={skipped_count}, errors={error_count}"
        )

        return BatchSummarizationResponse(
            success=error_count == 0 or queued_count > 0,
            subject_type=subject_type,
            total_processed=len(results),
            queued=queued_count,
            skipped=skipped_count,
            errors=error_count,
            results=results
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed batch summarization for {subject_type}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed batch summarization"
        )


@router.get("/documents/stats")
async def get_document_summarization_stats(
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(None, alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    """
    Get document summarization stats across ecosystems (or for a specific ecosystem).

    Returns counts of:
    - Total documents
    - Documents with summaries (published)
    - Documents ready for summarization (vectorized but no summary)
    - Documents not yet vectorized
    - Pending summarization tasks

    Superusers can see all ecosystems; regular users see only their ecosystem.
    """
    from sqlalchemy import func, and_, or_
    from modules.models import Task, EcosystemDocumentChunk

    # Build base query for content
    query = db.query(Content)

    # Filter by ecosystem if provided and user is not superuser
    if ecosystem_id:
        require_ecosystem_membership(user, ecosystem_id)
        query = query.filter(Content.ecosystem_id == ecosystem_id)
    elif not getattr(user, 'is_superuser', False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Ecosystem ID required for non-superusers"
        )

    # Get all content IDs
    all_content = query.all()
    all_ids = {c.id for c in all_content}

    # Group by vectorization status
    vectorized_ids = {c.id for c in all_content if c.vector_processing_status in ('completed', 'ready_for_chat')}
    not_vectorized_ids = all_ids - vectorized_ids

    # Get IDs that have published summaries
    summary_query = db.query(Summary.subject_id).filter(
        Summary.subject_type == "document",
        Summary.status != "archived",
    )
    if ecosystem_id:
        summary_query = summary_query.filter(Summary.ecosystem_id == ecosystem_id)
    summarized_ids = {r.subject_id for r in summary_query.all()}

    # Ready for summarization: vectorized but no summary
    ready_for_summary_ids = vectorized_ids - summarized_ids

    # Check for documents with vector_document_id but no actual chunks (broken state)
    broken_ids = set()
    for c in all_content:
        if c.vector_document_id and c.id in vectorized_ids:
            chunk_count = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.document_id == c.vector_document_id
            ).count()
            if chunk_count == 0:
                broken_ids.add(c.id)
                ready_for_summary_ids.discard(c.id)

    # Get pending summarization tasks
    pending_task_query = db.query(Task).filter(
        Task.task_type.in_(["system", "document_summarization"]),
        Task.status.in_(["pending", "scheduled", "queued", "running"]),
        or_(
            Task.function_name == "summarize_document",
            Task.action_type == "document_summarization",
        ),
    )
    if ecosystem_id:
        pending_task_query = pending_task_query.filter(Task.ecosystem_id == ecosystem_id)
    pending_tasks = pending_task_query.all()

    # Extract content IDs from pending tasks
    pending_content_ids = set()
    for task in pending_tasks:
        if task.function_params and isinstance(task.function_params, dict):
            cid = task.function_params.get("content_id")
            if cid:
                pending_content_ids.add(int(cid))

    return {
        "total_documents": len(all_ids),
        "summarized": len(summarized_ids),
        "ready_for_summarization": len(ready_for_summary_ids),
        "not_vectorized": len(not_vectorized_ids),
        "broken_vectorization": len(broken_ids),
        "pending_tasks": len(pending_content_ids),
        "coverage_percent": round(len(summarized_ids) / len(all_ids) * 100, 1) if all_ids else 100.0,
        "ready_ids": list(ready_for_summary_ids)[:100],  # Limit to 100 for response size
        "pending_task_content_ids": list(pending_content_ids),
        "broken_ids": list(broken_ids),
    }


@router.post("/documents/batch")
async def trigger_document_batch_summarization(
    limit: int = 20,
    force: bool = False,
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(None, alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    """
    Trigger batch summarization for documents that are vectorized but not yet summarized.

    Features:
    - Automatically skips documents that already have pending summarization tasks
    - Only processes documents that have completed vectorization with chunks
    - Respects ecosystem boundaries

    Args:
        limit: Maximum documents to queue (default 20)
        force: If true, re-queue even if task exists (for stuck tasks)
        ecosystem_id: Ecosystem filter (required for non-superusers)
        user: Authenticated user

    Returns:
        Summary of queued vs skipped documents
    """
    from sqlalchemy import or_
    from modules.models import Task, EcosystemDocument, EcosystemVectorCollection, EcosystemDocumentChunk
    from modules.tasks.summary_tasks import summarize_document

    # Validate ecosystem access
    if ecosystem_id:
        require_ecosystem_membership(user, ecosystem_id)
    elif not getattr(user, 'is_superuser', False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Ecosystem ID required for non-superusers"
        )

    # Get documents that are vectorized but not summarized
    content_query = db.query(Content).filter(
        Content.vector_processing_status.in_(["completed", "ready_for_chat"]),
        Content.vector_document_id.isnot(None),
    )
    if ecosystem_id:
        content_query = content_query.filter(Content.ecosystem_id == ecosystem_id)

    # Exclude already summarized
    summarized_subq = db.query(Summary.subject_id).filter(
        Summary.subject_type == "document",
        Summary.status != "archived",
    )
    if ecosystem_id:
        summarized_subq = summarized_subq.filter(Summary.ecosystem_id == ecosystem_id)

    content_query = content_query.filter(~Content.id.in_(summarized_subq))

    # Get pending task content IDs to skip (unless force=True)
    pending_content_ids = set()
    if not force:
        pending_task_query = db.query(Task).filter(
            Task.task_type.in_(["system", "document_summarization"]),
            Task.status.in_(["pending", "scheduled", "queued", "running"]),
            or_(
                Task.function_name == "summarize_document",
                Task.action_type == "document_summarization",
            ),
        )
        if ecosystem_id:
            pending_task_query = pending_task_query.filter(Task.ecosystem_id == ecosystem_id)

        for task in pending_task_query.all():
            if task.function_params and isinstance(task.function_params, dict):
                cid = task.function_params.get("content_id")
                if cid:
                    pending_content_ids.add(int(cid))

    documents = content_query.limit(limit * 2).all()  # Fetch extra to account for skips

    queued = []
    skipped_pending = []
    skipped_no_chunks = []
    errors = []

    for doc in documents:
        if len(queued) >= limit:
            break

        # Skip if task already pending
        if doc.id in pending_content_ids:
            skipped_pending.append(doc.id)
            continue

        # Verify chunks exist
        chunk_count = db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == doc.vector_document_id
        ).count()

        if chunk_count == 0:
            skipped_no_chunks.append(doc.id)
            continue

        # Get collection name
        collection_name = None
        if doc.vector_collection_id:
            collection = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.id == doc.vector_collection_id
            ).first()
            if collection:
                collection_name = collection.collection_name

        if not collection_name and doc.vector_document_id:
            vector_doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == doc.vector_document_id
            ).first()
            if vector_doc and vector_doc.collection_id:
                collection = db.query(EcosystemVectorCollection).filter(
                    EcosystemVectorCollection.id == vector_doc.collection_id
                ).first()
                if collection:
                    collection_name = collection.collection_name

        if not collection_name:
            skipped_no_chunks.append(doc.id)
            continue

        try:
            from modules.services.summary_dedupe_service import reserve_summarization_work

            reservation = reserve_summarization_work(
                db,
                subject_type="document",
                subject_id=doc.id,
                ecosystem_id=doc.ecosystem_id,
                trigger_source="api_document_batch",
                force_refresh=bool(force),
                generation_method="on_demand",
                extra={"user_id": user.id, "content_title": doc.filename},
            )
            if not reservation.should_queue:
                skipped_pending.append(doc.id)
                db.commit()
                continue
            db.commit()

            # Queue the summarization task
            ext = doc.filename.rsplit('.', 1)[-1].lower() if '.' in doc.filename else 'document'
            summarize_document.delay(
                content_id=doc.id,
                ecosystem_id=doc.ecosystem_id,
                content_title=doc.filename,
                content_type=ext,
                chunk_count=chunk_count,
                collection_name=collection_name,
            )
            queued.append(doc.id)
            logger.info(f"Queued batch summarization for document {doc.id}")

        except Exception as e:
            logger.error(f"Failed to queue summarization for document {doc.id}: {e}")
            errors.append({"id": doc.id, "error": str(e)})

    return {
        "success": len(queued) > 0 or (len(errors) == 0 and len(skipped_pending) + len(skipped_no_chunks) > 0),
        "queued_count": len(queued),
        "queued_ids": queued,
        "skipped_pending_task": len(skipped_pending),
        "skipped_no_chunks": len(skipped_no_chunks),
        "errors": errors,
        "message": f"Queued {len(queued)} documents for summarization. Skipped {len(skipped_pending)} with pending tasks, {len(skipped_no_chunks)} without chunks."
    }


@router.get("/batch/{subject_type}/unsummarized")
async def get_unsummarized_entities(
    subject_type: str,
    limit: int = 100,
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    """
    Get list of entities that don't have summaries yet.

    Useful for planning batch summarization or monitoring coverage.

    Args:
        subject_type: Type of content to check
        limit: Maximum entities to return
        ecosystem_id: Ecosystem from X-Ecosystem-ID header
        user: Authenticated user
        db: Database session

    Returns:
        List of entity IDs without summaries and count statistics
    """
    try:
        # Validate subject_type
        if subject_type not in SUMMARIZABLE_MODELS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown subject type: {subject_type}"
            )

        require_ecosystem_membership(user, ecosystem_id)

        model_class = _get_model_class(subject_type)
        if not model_class:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Model class not found for {subject_type}"
            )

        # Build base query
        query = db.query(model_class.id)

        # Add ecosystem filter if applicable
        if hasattr(model_class, 'ecosystem_id'):
            if subject_type not in ('agent', 'ecosystem'):
                query = query.filter(model_class.ecosystem_id == ecosystem_id)

        # Get all entity IDs
        all_ids = {r.id for r in query.all()}

        # Get IDs that have summaries
        summarized_ids = {
            r.subject_id for r in db.query(Summary.subject_id).filter(
                Summary.subject_type == subject_type,
                Summary.ecosystem_id == ecosystem_id
            ).all()
        }

        # Find unsummarized
        unsummarized_ids = list(all_ids - summarized_ids)[:limit]

        return {
            "subject_type": subject_type,
            "total_entities": len(all_ids),
            "summarized_count": len(summarized_ids),
            "unsummarized_count": len(all_ids - summarized_ids),
            "unsummarized_ids": unsummarized_ids,
            "coverage_percent": round(len(summarized_ids) / len(all_ids) * 100, 1) if all_ids else 100.0
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get unsummarized {subject_type}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )
