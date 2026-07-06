# Conversation Analysis Workflow - Implementation Plan

## Current State: Dead Code Analysis

**Status**: Partial implementation - triggers created, agent configured, but execution is placeholder  
**Location**: Conversation analysis task system  
**Impact**: High - this is a foundational pattern for autonomous agent workflows

---

## Executive Summary

The conversation analysis workflow is a **critical architectural pattern** that needs to be completed. It represents a scalable approach for agents to:
1. Observe interactions/content
2. Analyze quality/patterns/issues
3. Take autonomous follow-up actions (create tasks, store insights, escalate)

**Currently**: Tasks are created and triggered, but the agent never actually analyzes anything. The `_execute_custom_task` method returns fake success without invoking the Summarizer Agent.

**Need**: Complete agent task execution pipeline + configurable triggering system + extensible analysis patterns.

---

## Part 1: Understanding What Exists

### 1.1 Task Creation (✅ Working)
**File**: `modules/conversations/graph_executor.py` (lines 789-891)

**Current Trigger**: `_trigger_conversation_analysis_workflow()` is called after EVERY conversation turn by default.

```python
# Line 202 in execute_turn()
await self._trigger_conversation_analysis_workflow(conversation)
```

**What It Does**:
- Extracts the last user message and agent response
- Builds a structured prompt for the Summarizer Agent
- Creates a task in the database with:
  - `task_type`: "agent"
  - `function_name`: None (signals custom execution)
  - `input_data`: The full analysis prompt
  - `target_agent_id`: Summarizer Agent ID
  - `ecosystem_id`: Conversation's ecosystem
  - `priority`: "high"

**Prompt Structure**:
```
Analyze the following conversation for quality, sentiment, and escalation needs.

**Conversation ID**: {id}
**Agent**: {agent.name}
**Ecosystem**: {ecosystem.name}

**User Message**: {truncated to 500 chars}
**Agent Response**: {truncated to 500 chars}

**Your Task**:
1. Analyze interaction quality and sentiment
2. Identify flags: needs_human_review, agent_performance_issue, escalation_required, positive_interaction
3. Store analysis in conversation metadata
4. Create follow-up tasks if flags are set
5. Save insights to memory

Tools available: create_agent_task(), save_agent_memory()
```

### 1.2 Agent Configuration (✅ Working)
**File**: `imports/ecosystems/admin/agents.yaml` (lines 365-486)

**Summarizer Agent**:
- Model: `openai/gpt-oss-120b`
- Confidence: 0.85
- System Agent: Yes (cascades to all ecosystems)
- Instructions: 2,000+ characters of detailed analysis workflow
- Tools: 15 tools including `create_agent_task`, `save_agent_memory`, vector search, notifications

**Design Intent**: Background analysis that users don't see, creates institutional knowledge.

### 1.3 Task Scheduling (✅ Working)
**File**: `modules/scheduler/__init__.py`

- Task is saved to database
- Scheduler finds pending tasks every cycle
- Status updates: `pending` → `running` → `completed`
- Logs show correct state transitions

### 1.4 Task Execution (❌ DEAD CODE)
**File**: `modules/scheduler/__init__.py` (lines 1469-1499)

```python
async def _execute_custom_task(self, task: Task) -> Dict[str, Any]:
    """Execute custom task"""
    try:
        result = {
            "custom_task_executed": True,
            "task_id": task.task_id,
            "executed_at": datetime.now(timezone.utc).isoformat()
        }
        # ... debate_start_tool special case ...
        return result
```

**Problem**: Returns fake success without actually invoking the agent. No LangGraph call, no LLM interaction, no analysis performed.

---

## Part 2: What Needs to Be Built

### 2.1 Agent Task Execution Pipeline (CRITICAL)

**Objective**: When a task has `task_type="agent"`, actually invoke that agent with the task prompt.

**Implementation Needed**:

#### A. Detect Agent Tasks
```python
# In modules/scheduler/__init__.py::_execute_task()
if task.task_type == "agent" and task.target_agent_id:
    result = await self._execute_agent_task(task, db)
```

#### B. New Method: `_execute_agent_task()`
**File**: `modules/scheduler/__init__.py`

**Responsibilities**:
1. Load target agent from database
2. Create or retrieve a "system conversation" for this agent
   - Separate from user conversations
   - Used for background/system-initiated interactions
   - Persisted for audit trail
3. Format the task as a user message
4. Invoke LangGraph executor with the agent
5. Wait for agent's response (including tool calls)
6. Extract analysis results from response
7. Parse tool call outputs (created tasks, saved memories, etc.)
8. Update task with results
9. Handle errors gracefully

**Pseudocode**:
```python
async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
    """
    Execute a task by invoking an AI agent.
    
    This is the core of autonomous agent workflows:
    - Agent receives task prompt
    - Agent uses tools to perform work
    - System captures results and artifacts
    
    Flow:
    1. Load agent configuration
    2. Create/retrieve system conversation
    3. Send task.input_data as user message
    4. Execute agent (LangGraph)
    5. Extract response and tool usage
    6. Update conversation metadata (if analysis task)
    7. Return structured results
    """
    try:
        # 1. Load agent
        agent = db.query(Agent).filter(Agent.id == task.target_agent_id).first()
        if not agent:
            raise ValueError(f"Agent {task.target_agent_id} not found")
        
        # 2. Get or create system conversation for this agent
        system_conversation = self._get_or_create_system_conversation(agent, task, db)
        
        # 3. Create user message with task prompt
        user_message = Message(
            conversation_id=system_conversation.id,
            sender="system",
            content=task.input_data or task.description,
            role="user",
            content_type="text",
            message_metadata={
                "source": "task_execution",
                "task_id": task.task_id,
                "task_type": task.task_type
            }
        )
        db.add(user_message)
        db.commit()
        
        # 4. Execute agent via LangGraph
        from modules.conversations.graph_executor import GraphConversationExecutor
        
        executor = GraphConversationExecutor(db)
        response = await executor.execute_turn(
            conversation=system_conversation,
            user_input=None,  # Already created message above
            agent_override=agent
        )
        
        # 5. Extract agent's response
        agent_message = response.get("agent_message")
        tool_usage = response.get("tool_usage", [])
        
        # 6. For analysis tasks, update conversation metadata
        if "analysis" in task.task_id or task.task_category == "conversation_analysis":
            await self._process_analysis_results(task, agent_message, tool_usage, db)
        
        # 7. Build result structure
        result = {
            "success": True,
            "agent_id": agent.id,
            "agent_name": agent.name,
            "conversation_id": system_conversation.id,
            "response_content": agent_message.content if agent_message else None,
            "tools_used": [t.get("tool_name") for t in tool_usage],
            "artifacts": agent_message.artifact if agent_message else None,
            "tasks_created": [t for t in tool_usage if t.get("tool_name") == "create_agent_task"],
            "memories_saved": [t for t in tool_usage if t.get("tool_name") == "save_agent_memory"],
            "executed_at": datetime.now(timezone.utc).isoformat()
        }
        
        return result
        
    except Exception as e:
        logger.error(f"Agent task execution failed: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "executed_at": datetime.now(timezone.utc).isoformat()
        }
```

#### C. Helper: System Conversation Management
```python
def _get_or_create_system_conversation(
    self, 
    agent: Agent, 
    task: Task, 
    db: Session
) -> Conversation:
    """
    Get or create a persistent conversation for system-initiated agent interactions.
    
    System conversations:
    - Not visible in user chat history
    - Persist for audit trail and debugging
    - One per (agent, task_category) combination
    - Reused for similar tasks to maintain context
    """
    # Check if system conversation exists for this agent + category
    system_conv = db.query(Conversation).filter(
        Conversation.agent_id == agent.id,
        Conversation.conversation_type == "system",
        Conversation.conversation_metadata["task_category"].astext == task.task_category
    ).first()
    
    if system_conv:
        return system_conv
    
    # Create new system conversation
    system_conv = Conversation(
        agent_id=agent.id,
        ecosystem_id=agent.ecosystem_id,
        conversation_type="system",
        title=f"System Tasks: {task.task_category}",
        conversation_metadata={
            "task_category": task.task_category,
            "created_by": "scheduler",
            "purpose": "system_agent_tasks",
            "visibility": "system_only"
        }
    )
    db.add(system_conv)
    db.commit()
    
    return system_conv
```

#### D. Helper: Analysis Result Processing
```python
async def _process_analysis_results(
    self,
    task: Task,
    agent_message: Message,
    tool_usage: List[Dict],
    db: Session
):
    """
    Extract analysis results from agent's response and update conversation metadata.
    
    Expected in agent's response or tool calls:
    - summary (str)
    - intent (str)
    - sentiment (str: positive/neutral/negative)
    - quality_score (float: 0.0-1.0)
    - flags (dict): needs_human_review, agent_performance_issue, etc.
    - recommendations (list of str)
    """
    # Extract conversation_id from task input_data (original prompt)
    # Parse agent's response (may be structured JSON or tool call outputs)
    # Update conversation.conversation_metadata with analysis
    # Mark analysis_complete = True
    pass
```

---

### 2.2 Configurable Triggering System (CRITICAL)

**Problem**: Current code triggers analysis after EVERY message in EVERY conversation. This is:
- Expensive (LLM calls for every turn)
- Noisy (most conversations don't need analysis)
- Not scalable

**Solution**: Implement trigger rules and conditions.

#### A. Trigger Configuration Schema
**File**: `modules/models.py` (add to Ecosystem or new AnalysisTriggerConfig model)

```python
class AnalysisTriggerConfig(Base):
    """
    Defines when to trigger automated analysis for conversations.
    
    Allows per-ecosystem customization of analysis behavior:
    - When to analyze (after N turns, on keywords, manual only)
    - What to analyze (sentiment, escalation, quality)
    - Which agent to use (Summarizer, custom analyzer)
    """
    __tablename__ = "analysis_trigger_configs"
    
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    
    # Trigger conditions
    enabled = Column(Boolean, default=True)
    trigger_mode = Column(String, default="conditional")  # always, conditional, manual
    
    # When to trigger
    min_turns = Column(Integer, default=3)  # Only analyze after N turns
    max_turns = Column(Integer, default=None)  # Stop after N turns
    trigger_interval = Column(Integer, default=10)  # Every Nth turn
    
    # Conditional triggers
    sentiment_threshold = Column(Float, default=-0.5)  # Trigger on negative sentiment
    keyword_triggers = Column(ARRAY(String), default=[])  # ["error", "broken", "frustrated"]
    confidence_threshold = Column(Float, default=0.6)  # Trigger on low confidence
    
    # What to analyze
    analysis_types = Column(ARRAY(String), default=["quality", "sentiment", "escalation"])
    
    # Which agent performs analysis
    analyzer_agent_id = Column(Integer, ForeignKey("agents.id"))  # Defaults to Summarizer
    
    # Sampling (for high-volume ecosystems)
    sample_rate = Column(Float, default=1.0)  # 0.0-1.0, 1.0 = analyze everything
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
```

#### B. Smart Trigger Logic
**File**: `modules/conversations/graph_executor.py`

```python
async def _should_trigger_analysis(self, conversation: Conversation) -> bool:
    """
    Determine if this conversation should trigger automated analysis.
    
    Checks:
    1. Ecosystem trigger config
    2. Conversation turn count
    3. Agent confidence scores
    4. Keyword presence
    5. Sampling rate
    6. Existing analysis status
    """
    # Load trigger config for ecosystem
    trigger_config = self.db.query(AnalysisTriggerConfig).filter(
        AnalysisTriggerConfig.ecosystem_id == conversation.ecosystem_id
    ).first()
    
    if not trigger_config or not trigger_config.enabled:
        return False
    
    # Check trigger mode
    if trigger_config.trigger_mode == "manual":
        return False
    elif trigger_config.trigger_mode == "always":
        return True
    
    # Conditional logic
    turn_count = conversation.message_count // 2  # User + agent = 1 turn
    
    # Min turns not met
    if turn_count < trigger_config.min_turns:
        return False
    
    # Max turns exceeded
    if trigger_config.max_turns and turn_count > trigger_config.max_turns:
        return False
    
    # Check interval (e.g., every 10th turn)
    if trigger_config.trigger_interval:
        if turn_count % trigger_config.trigger_interval != 0:
            return False
    
    # Check if already analyzed recently
    last_analysis = conversation.conversation_metadata.get("last_analysis_turn")
    if last_analysis and (turn_count - last_analysis) < trigger_config.trigger_interval:
        return False
    
    # Sampling (probabilistic trigger)
    if trigger_config.sample_rate < 1.0:
        import random
        if random.random() > trigger_config.sample_rate:
            logger.info(f"Conversation {conversation.id} not sampled for analysis")
            return False
    
    # Check keyword triggers
    if trigger_config.keyword_triggers:
        last_message = conversation.messages[-1].content.lower()
        if any(keyword in last_message for keyword in trigger_config.keyword_triggers):
            logger.info(f"Conversation {conversation.id} triggered by keyword")
            return True
    
    # Default: trigger based on turn count and interval
    return True
```

#### C. Update Call Site
**File**: `modules/conversations/graph_executor.py` (line 202)

```python
# BEFORE
await self._trigger_conversation_analysis_workflow(conversation)

# AFTER
if await self._should_trigger_analysis(conversation):
    await self._trigger_conversation_analysis_workflow(conversation)
else:
    logger.debug(f"Skipping analysis for conversation {conversation.id}")
```

---

### 2.3 Extensible Analysis Patterns (SCALING)

**Objective**: The Summarizer → follow-up action pattern should work for MANY scenarios, not just conversation analysis.

#### A. Analysis Task Types (Taxonomy)

| Task Type | Trigger | Input | Agent | Output |
|-----------|---------|-------|-------|--------|
| **conversation_analysis** | After N turns | User/agent exchange | Summarizer | Sentiment, escalation flags, tasks |
| **document_review** | After upload | Document content | Summarizer/Verifier | Summary, key facts, Q&A suggestions |
| **agent_performance** | Daily/weekly | Agent metrics | Robopsychologist | Performance review, coaching tasks |
| **system_health** | Hourly | System metrics | Admin Agent | Health report, alert tasks |
| **content_moderation** | On publish | User-generated content | Moderation Agent | Safety flags, action tasks |
| **workflow_completion** | End of workflow | Workflow results | Orchestrator | Success analysis, improvement tasks |
| **memory_synthesis** | Weekly | Agent memories | Summarizer | Pattern detection, insight tasks |

#### B. Generic Task Template System
**File**: `modules/tasks/templates.py` (NEW)

```python
class AnalysisTaskTemplate:
    """
    Template for creating analysis tasks with consistent structure.
    
    Enables:
    - Reusable prompts
    - Configurable parameters
    - Standard outputs
    - Tool requirements
    """
    def __init__(
        self,
        template_id: str,
        name: str,
        description: str,
        prompt_template: str,
        required_tools: List[str],
        output_schema: Dict[str, Any],
        default_agent_slug: str = "summarizer"
    ):
        self.template_id = template_id
        self.name = name
        self.description = description
        self.prompt_template = prompt_template
        self.required_tools = required_tools
        self.output_schema = output_schema
        self.default_agent_slug = default_agent_slug
    
    def render(self, **context) -> str:
        """Render prompt template with context variables."""
        return self.prompt_template.format(**context)
    
    def validate_output(self, output: Dict) -> bool:
        """Validate agent output matches expected schema."""
        # JSONSchema validation or Pydantic
        pass

# Example templates
CONVERSATION_ANALYSIS = AnalysisTaskTemplate(
    template_id="conversation_analysis",
    name="Conversation Quality Analysis",
    description="Analyze conversation for quality, sentiment, and escalation needs",
    prompt_template="""
Analyze the following conversation:

**Conversation ID**: {conversation_id}
**Participants**: {participants}
**Turn Count**: {turn_count}

**Recent Exchange**:
{recent_messages}

Assess: {analysis_types}

Actions: {required_actions}
""",
    required_tools=["create_agent_task", "save_agent_memory"],
    output_schema={
        "summary": "str",
        "sentiment": "str",
        "quality_score": "float",
        "flags": "dict",
        "actions_taken": "list"
    },
    default_agent_slug="summarizer"
)

DOCUMENT_REVIEW = AnalysisTaskTemplate(
    template_id="document_review",
    name="Document Content Review",
    description="Analyze uploaded document for summary and insights",
    prompt_template="""
Review the following document:

**Document ID**: {document_id}
**Title**: {title}
**Type**: {document_type}

**Content** (first 2000 chars):
{content_preview}

Extract:
1. Executive summary
2. Key facts and figures
3. Main topics
4. Suggested follow-up questions
5. Related documents to link

Store insights using save_agent_memory().
""",
    required_tools=["vector_search_documents_tool", "save_agent_memory", "create_document_file"],
    output_schema={
        "summary": "str",
        "key_facts": "list",
        "topics": "list",
        "questions": "list",
        "related_docs": "list"
    },
    default_agent_slug="summarizer"
)
```

#### C. Task Factory with Template Support
**File**: `modules/tasks/factory.py` (NEW)

```python
class AnalysisTaskFactory:
    """
    Factory for creating analysis tasks from templates.
    
    Benefits:
    - Consistent task structure
    - Reusable logic
    - Easy to add new analysis types
    - Testable (mock templates)
    """
    
    @staticmethod
    def create_from_template(
        template: AnalysisTaskTemplate,
        context: Dict[str, Any],
        ecosystem_id: int,
        priority: str = "normal",
        db: Session = None
    ) -> Task:
        """
        Create a task from a template with context.
        
        Args:
            template: AnalysisTaskTemplate instance
            context: Variables to render prompt
            ecosystem_id: Target ecosystem
            priority: Task priority
            db: Database session
        
        Returns:
            Created Task object
        """
        # Get analyzer agent
        agent = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.slug == template.default_agent_slug
        ).first()
        
        if not agent:
            raise ValueError(f"Analyzer agent '{template.default_agent_slug}' not found")
        
        # Render prompt
        rendered_prompt = template.render(**context)
        
        # Verify agent has required tools
        agent_tools = set(agent.tools or [])
        missing_tools = set(template.required_tools) - agent_tools
        if missing_tools:
            logger.warning(
                f"Agent {agent.name} missing tools for {template.name}: {missing_tools}"
            )
        
        # Create task
        task = Task(
            task_id=f"{template.template_id}_{context.get('entity_id', 'unknown')}_{uuid.uuid4().hex[:8]}",
            task_type="agent",
            task_category=template.template_id,
            description=rendered_prompt[:500],  # Truncated for display
            input_data=rendered_prompt,  # Full prompt
            target_agent_id=agent.id,
            ecosystem_id=ecosystem_id,
            priority=priority,
            status="pending",
            function_name=None,  # Signals custom execution
            function_params={
                "template_id": template.template_id,
                "output_schema": template.output_schema,
                **context
            }
        )
        
        db.add(task)
        db.commit()
        
        return task
```

#### D. Update Conversation Analysis to Use Template
**File**: `modules/conversations/graph_executor.py`

```python
async def _trigger_conversation_analysis_workflow(self, conversation: Conversation):
    """Create analysis task using template system."""
    from modules.tasks.templates import CONVERSATION_ANALYSIS
    from modules.tasks.factory import AnalysisTaskFactory
    
    # Gather context
    messages = conversation.messages[-4:]  # Last 2 turns
    context = {
        "conversation_id": conversation.id,
        "entity_id": conversation.id,  # For task_id generation
        "participants": f"{conversation.agent.name} <> User",
        "turn_count": conversation.message_count // 2,
        "recent_messages": "\n".join([
            f"{m.sender}: {m.content[:200]}" for m in messages
        ]),
        "analysis_types": "quality, sentiment, escalation",
        "required_actions": "flag issues, create tasks, save insights"
    }
    
    # Create task from template
    task = AnalysisTaskFactory.create_from_template(
        template=CONVERSATION_ANALYSIS,
        context=context,
        ecosystem_id=conversation.ecosystem_id,
        priority="high",
        db=self.db
    )
    
    logger.info(f"Created conversation analysis task: {task.task_id}")
```

---

### 2.4 Result Validation & Storage

**Objective**: Ensure analysis results are structured, validated, and stored correctly.

#### A. Output Schema Validation
**File**: `modules/tasks/validators.py` (NEW)

```python
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

class ConversationAnalysisOutput(BaseModel):
    """Expected output from conversation analysis tasks."""
    summary: str = Field(..., description="Brief summary of interaction")
    intent: str = Field(..., description="User's primary intent")
    sentiment: str = Field(..., description="Overall sentiment: positive/neutral/negative")
    quality_score: float = Field(..., ge=0.0, le=1.0, description="Interaction quality (0-1)")
    
    flags: Dict[str, bool] = Field(default_factory=dict, description="Issue flags")
    # flags = {
    #     "needs_human_review": bool,
    #     "agent_performance_issue": bool,
    #     "escalation_required": bool,
    #     "positive_interaction": bool
    # }
    
    recommendations: List[str] = Field(default_factory=list)
    tasks_created: List[str] = Field(default_factory=list, description="Task IDs created")
    memories_saved: List[str] = Field(default_factory=list, description="Memory IDs saved")
    
    analyzed_at: str = Field(..., description="ISO timestamp")
    analyzer_agent: str = Field(..., description="Agent that performed analysis")

class DocumentReviewOutput(BaseModel):
    """Expected output from document review tasks."""
    summary: str
    key_facts: List[str]
    topics: List[str]
    questions: List[str]
    related_documents: List[str]
    confidence: float = Field(ge=0.0, le=1.0)

# Registry of validators
OUTPUT_VALIDATORS = {
    "conversation_analysis": ConversationAnalysisOutput,
    "document_review": DocumentReviewOutput,
    # ... more types ...
}
```

#### B. Extract & Validate in Task Execution
**File**: `modules/scheduler/__init__.py` (in `_execute_agent_task`)

```python
# After agent execution
from modules.tasks.validators import OUTPUT_VALIDATORS

# Extract structured output
if agent_message.artifact and isinstance(agent_message.artifact, dict):
    analysis_output = agent_message.artifact
elif agent_message.content:
    # Try to parse JSON from content
    try:
        analysis_output = json.loads(agent_message.content)
    except:
        analysis_output = {"raw_content": agent_message.content}
else:
    analysis_output = {}

# Validate against expected schema
validator_class = OUTPUT_VALIDATORS.get(task.task_category)
if validator_class:
    try:
        validated_output = validator_class(**analysis_output)
        result["validated_output"] = validated_output.dict()
        result["validation_passed"] = True
    except ValidationError as e:
        logger.warning(f"Output validation failed for {task.task_id}: {e}")
        result["validation_errors"] = str(e)
        result["validation_passed"] = False
        result["raw_output"] = analysis_output
else:
    result["raw_output"] = analysis_output
```

#### C. Store Results in Conversation Metadata
**File**: `modules/scheduler/__init__.py` (in `_process_analysis_results`)

```python
async def _process_analysis_results(
    self,
    task: Task,
    agent_message: Message,
    tool_usage: List[Dict],
    db: Session
):
    """Update conversation with analysis results."""
    # Extract conversation_id from task
    conversation_id = task.function_params.get("conversation_id")
    if not conversation_id:
        logger.warning(f"No conversation_id in task {task.task_id}")
        return
    
    conversation = db.query(Conversation).get(conversation_id)
    if not conversation:
        logger.error(f"Conversation {conversation_id} not found")
        return
    
    # Extract validated output
    if agent_message.artifact:
        analysis = agent_message.artifact
    else:
        # Parse from content
        try:
            analysis = json.loads(agent_message.content)
        except:
            analysis = {"raw": agent_message.content}
    
    # Update conversation metadata
    if not conversation.conversation_metadata:
        conversation.conversation_metadata = {}
    
    conversation.conversation_metadata.update({
        "analysis": analysis,
        "analysis_task_id": task.task_id,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "analyzer_agent_id": task.target_agent_id,
        "last_analysis_turn": conversation.message_count // 2
    })
    
    # If flags are set, mark for review
    flags = analysis.get("flags", {})
    if flags.get("needs_human_review") or flags.get("escalation_required"):
        conversation.conversation_metadata["requires_review"] = True
        conversation.conversation_metadata["review_reason"] = [
            k for k, v in flags.items() if v
        ]
    
    db.commit()
    logger.info(f"Stored analysis results for conversation {conversation_id}")
```

---

### 2.5 UI for Analysis Results

**Objective**: Make analysis results visible and actionable.

#### A. Conversation Analysis Tab (Frontend)
**File**: `frontend/src/components/ConversationAnalysis.tsx` (NEW)

```tsx
/**
 * Display conversation analysis results to admins/users.
 * 
 * Shows:
 * - Analysis summary
 * - Sentiment indicator
 * - Quality score
 * - Flags (escalation, review needed)
 * - Tasks created by analyzer
 * - Insights saved to memory
 */
interface ConversationAnalysisProps {
  conversationId: number;
}

export function ConversationAnalysis({ conversationId }: ConversationAnalysisProps) {
  const [analysis, setAnalysis] = useState<any>(null);
  
  // Fetch from conversation metadata
  // Display in cards/sections
  // Link to created tasks
  // Show timeline of analyses
}
```

#### B. Admin Dashboard Widget
Show high-level stats:
- Conversations analyzed today
- Escalations created
- Positive interactions captured
- Agent performance issues

#### C. API Endpoints
**File**: `modules/api/analytics.py`

```python
@router.get("/conversations/{conversation_id}/analysis")
def get_conversation_analysis(
    conversation_id: int,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get analysis results for a conversation."""
    # Return conversation.conversation_metadata["analysis"]
    pass

@router.get("/analytics/analysis-summary")
def get_analysis_summary(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    days: int = 7,
    db: Session = Depends(get_db)
):
    """Get aggregate analysis statistics."""
    # Count analyses, flags, quality scores over time
    pass
```

---

## Part 3: Implementation Roadmap

### Phase 1: Complete Core Execution (Highest Priority)
**Goal**: Make existing code actually work

1. ✅ Implement `_execute_agent_task()` in scheduler
   - Load agent
   - Create system conversation
   - Invoke LangGraph
   - Extract results
   - **Time**: 4-6 hours

2. ✅ Implement `_get_or_create_system_conversation()`
   - New conversation type: "system"
   - Persistence for audit trail
   - **Time**: 2 hours

3. ✅ Implement `_process_analysis_results()`
   - Update conversation metadata
   - Store validated output
   - **Time**: 2 hours

4. ✅ Test end-to-end
   - Trigger analysis
   - Verify agent executes
   - Check results stored
   - Verify follow-up tasks created
   - **Time**: 2 hours

**Total Phase 1**: ~10-12 hours

### Phase 2: Smart Triggering (Critical for Scale)
**Goal**: Don't analyze everything

1. Create `AnalysisTriggerConfig` model
   - Migration
   - Seed default configs
   - **Time**: 2 hours

2. Implement `_should_trigger_analysis()`
   - Load config
   - Check conditions
   - Sampling logic
   - **Time**: 3 hours

3. Update call site in `graph_executor.py`
   - Conditional trigger
   - **Time**: 1 hour

4. Create admin UI for trigger configuration
   - Per-ecosystem settings
   - **Time**: 4 hours

**Total Phase 2**: ~10 hours

### Phase 3: Extensible Patterns (Scaling)
**Goal**: Reuse for other analysis types

1. Create template system
   - `AnalysisTaskTemplate` class
   - Built-in templates (conversation, document, agent performance)
   - **Time**: 4 hours

2. Create `AnalysisTaskFactory`
   - Template rendering
   - Context validation
   - **Time**: 3 hours

3. Refactor existing conversation analysis
   - Use templates
   - **Time**: 2 hours

4. Add new analysis types
   - Document review
   - Agent performance
   - **Time**: 6 hours (2 hours each)

**Total Phase 3**: ~15 hours

### Phase 4: Validation & UI (Polish)
**Goal**: Make results visible and trustworthy

1. Output schema validation
   - Pydantic models
   - Registry
   - **Time**: 3 hours

2. Frontend components
   - ConversationAnalysis component
   - Admin dashboard widget
   - **Time**: 6 hours

3. API endpoints
   - Get analysis
   - Analytics summaries
   - **Time**: 3 hours

4. Documentation
   - User guide
   - Admin guide
   - Developer guide
   - **Time**: 4 hours

**Total Phase 4**: ~16 hours

---

## Part 4: Testing Strategy

### Unit Tests
- `_execute_agent_task()` with mock agent
- `_should_trigger_analysis()` with different configs
- Template rendering
- Output validation

### Integration Tests
- End-to-end: Create conversation → Trigger analysis → Check results
- Task execution with real LangGraph
- Tool calls (create_agent_task, save_agent_memory)
- Metadata updates

### Performance Tests
- High-volume conversations (trigger sampling)
- Concurrent task execution
- Database query performance

### User Acceptance Tests
- Admin reviews analysis results
- Follow-up tasks are actionable
- No false positives/negatives in flags

---

## Part 5: Risks & Mitigations

### Risk 1: LLM Costs
**Problem**: Analyzing every conversation is expensive

**Mitigation**:
- Smart triggering (only analyze when needed)
- Sampling for high-volume ecosystems
- Use cheaper models for routine analysis
- Cache results, don't re-analyze

### Risk 2: Analysis Quality
**Problem**: Agent might miss issues or hallucinate

**Mitigation**:
- Output validation (schema enforcement)
- Confidence scoring
- Human review for high-severity flags
- Feedback loop (improve prompts based on results)

### Risk 3: System Overload
**Problem**: Too many tasks queued

**Mitigation**:
- Task prioritization
- Rate limiting
- Async execution (don't block conversations)
- Circuit breaker (disable if queue too long)

### Risk 4: Privacy
**Problem**: Analyzing user conversations

**Mitigation**:
- Per-ecosystem opt-in/opt-out
- Anonymize PII before analysis
- Secure storage of results
- Retention policies

---

## Part 6: Success Metrics

### Functional Metrics
- ✅ Agent tasks execute successfully (>95% success rate)
- ✅ Analysis results stored in conversation metadata
- ✅ Follow-up tasks created correctly
- ✅ No crashes or errors in task execution

### Performance Metrics
- ⏱️ Analysis completes in <30 seconds
- ⏱️ Task queue stays <100 pending
- 💰 Cost per analysis <$0.01

### Quality Metrics
- 🎯 Escalation accuracy >90% (verified by human review)
- 🎯 Sentiment detection accuracy >85%
- 🎯 False positive rate <10%

### Usage Metrics
- 📊 X conversations analyzed per day
- 📊 Y tasks created from analyses
- 📊 Z insights saved to memory
- 📊 Admin satisfaction with analysis results

---

## Part 7: Future Enhancements

### 7.1 Multi-Agent Analysis
Have multiple agents review the same conversation:
- Summarizer: Quality and sentiment
- Robopsychologist: Agent performance
- Safety Agent: Content moderation

Combine their outputs into a comprehensive report.

### 7.2 Real-Time Analysis
Analyze conversations in progress (streaming):
- Detect escalation mid-conversation
- Suggest responses to agent
- Alert human supervisor immediately

### 7.3 Trend Detection
Aggregate analyses over time:
- "Users frustrated with Feature X this week"
- "Agent Y improving in quality"
- "Topic Z increasing in popularity"

### 7.4 Custom Analyzers
Allow ecosystems to define their own:
- Custom prompts
- Custom output schemas
- Custom follow-up actions
- Domain-specific analysis (legal, medical, financial)

### 7.5 Explainable Analysis
Add reasoning traces:
- Why was this flagged?
- What evidence supports the sentiment?
- How confident is each conclusion?

---

## Summary: What's Needed

### Core Implementation (MUST HAVE)
1. **Complete agent task execution** - Make `_execute_agent_task()` actually invoke agents
2. **System conversations** - Persistent audit trail for agent work
3. **Result extraction** - Parse agent responses and tool calls
4. **Metadata storage** - Store analysis in conversation metadata

### Smart Triggering (SHOULD HAVE)
5. **Trigger configuration** - Per-ecosystem rules for when to analyze
6. **Conditional logic** - Turn count, keywords, sampling
7. **Admin UI** - Configure triggers without code changes

### Extensibility (NICE TO HAVE)
8. **Template system** - Reusable analysis patterns
9. **Task factory** - Easy creation of new analysis types
10. **Output validation** - Ensure quality of results
11. **Frontend components** - Display analysis results

### Total Effort Estimate
- **Phase 1 (Core)**: 10-12 hours
- **Phase 2 (Triggering)**: 10 hours  
- **Phase 3 (Extensibility)**: 15 hours
- **Phase 4 (UI/Polish)**: 16 hours

**Grand Total**: ~51-53 hours (1.5 weeks for one developer)

---

## Why This Matters

This isn't just about conversation analysis. It's a **foundational pattern** for:
- **Autonomous agent workflows** - Agents doing background work
- **System intelligence** - Learning from interactions
- **Proactive assistance** - Catching issues before users complain
- **Institutional knowledge** - Building memory and insights over time

Getting this right enables:
- Document review agents
- Performance coaching agents
- Content moderation agents
- Workflow orchestration agents
- System health monitoring agents

**This is the core of an autonomous AI ecosystem.**

