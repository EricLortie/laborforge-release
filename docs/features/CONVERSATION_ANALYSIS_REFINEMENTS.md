# Conversation Analysis Workflow - Architectural Refinements

## Meta-Analysis: Agents-as-Code Philosophy

**Date**: 2025-10-27  
**Context**: External architectural review of conversation analysis workflow implementation plan  
**Status**: Enhancement proposals for Phase 1-4 implementation

---

## Executive Summary

The conversation analysis workflow is not just a feature—it's the **canonical pattern for autonomous agent workflows** in the LaborForge ecosystem. This document captures architectural refinements that strengthen the implementation plan by treating agents as composable, versioned, testable software components with defined I/O contracts.

**Core Insight**: By formalizing `_execute_agent_task()` as a universal agent-invocation pathway, we create a **meta-runtime** for autonomous AI workflows that scales across all analysis types, multi-tenant contexts, and self-reflective loops.

---

## Part 1: Integration with Broader Stack

### 1.1 Multi-Tenant Context Routing

**Enhancement**: Ensure agent task execution respects per-tenant model and provider configuration.

**Implementation** (add to `_execute_agent_task`):

```python
async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
    """Execute agent task with tenant-aware context."""
    
    # Load tenant-specific configuration
    from modules.cascading_config import CascadingConfigManager
    
    eco_cfg = CascadingConfigManager(db).get_ecosystem_config(task.ecosystem_id)
    
    # Resolve model for this agent (respects ecosystem overrides)
    effective_model = eco_cfg.get_model_for_capability(
        agent_id=task.target_agent_id,
        capability="text_generation"
    )
    
    # Apply tenant-specific budget constraints
    cost_budget = eco_cfg.get_analysis_budget()  # e.g., $0.50/analysis
    token_budget = eco_cfg.get_token_budget()    # e.g., 4000 tokens
    
    # Execute with tenant context
    executor = GraphConversationExecutor(
        db=db,
        ecosystem_config=eco_cfg,  # Pass full tenant context
        cost_limit=cost_budget,
        token_limit=token_budget
    )
    
    response = await executor.execute_turn(...)
    
    # Track tenant-specific costs
    await self._track_tenant_costs(
        ecosystem_id=task.ecosystem_id,
        cost=response.get("llm_cost", 0),
        tokens=response.get("tokens_used", 0)
    )
```

**Benefits**:
- Each tenant's analysis runs with their configured model
- Cost governance at ecosystem level
- Token budgets prevent runaway analysis costs
- Ties into existing `PromptBudgetManager` infrastructure

**Database Schema Addition**:
```python
# Add to Ecosystem.settings JSONB field
{
    "analysis": {
        "cost_budget_per_analysis": 0.50,
        "token_budget_per_analysis": 4000,
        "default_model": "openai/gpt-4o-mini",
        "enable_streaming": false
    }
}
```

---

### 1.2 Cross-Agent Task Cascading

**Enhancement**: Enable agents to recursively spawn follow-up tasks, creating autonomous reflection loops.

**Implementation** (add to `_process_analysis_results`):

```python
async def _process_analysis_results(
    self,
    task: Task,
    agent_message: Message,
    tool_usage: List[Dict],
    db: Session
):
    """Process analysis results and cascade to other agents if needed."""
    
    # ... existing metadata storage ...
    
    # Check for cascade conditions
    flags = analysis.get("flags", {})
    
    # Cascade 1: Agent performance issue → Robopsychologist
    if flags.get("agent_performance_issue"):
        await self._cascade_to_robopsychologist(
            conversation_id=conversation.id,
            performance_data=analysis.get("agent_assessment", {}),
            ecosystem_id=task.ecosystem_id,
            db=db
        )
    
    # Cascade 2: Escalation required → Admin Agent
    if flags.get("escalation_required") or flags.get("needs_human_review"):
        await self._cascade_to_admin(
            conversation_id=conversation.id,
            escalation_reason=analysis.get("escalation_reason", "Unknown"),
            severity=analysis.get("severity", "medium"),
            ecosystem_id=task.ecosystem_id,
            db=db
        )
    
    # Cascade 3: Positive interaction → Memory Synthesizer (weekly batch)
    if flags.get("positive_interaction"):
        await self._queue_memory_synthesis(
            conversation_id=conversation.id,
            insights=analysis.get("insights", []),
            ecosystem_id=task.ecosystem_id,
            db=db
        )

async def _cascade_to_robopsychologist(
    self,
    conversation_id: int,
    performance_data: Dict,
    ecosystem_id: int,
    db: Session
):
    """Create coaching task for Robopsychologist agent."""
    from modules.tasks.templates import AGENT_PERFORMANCE_REVIEW
    from modules.tasks.factory import AnalysisTaskFactory
    
    context = {
        "conversation_id": conversation_id,
        "entity_id": conversation_id,
        "agent_name": performance_data.get("agent_name"),
        "issues": performance_data.get("issues", []),
        "context": performance_data.get("context", "")
    }
    
    coaching_task = AnalysisTaskFactory.create_from_template(
        template=AGENT_PERFORMANCE_REVIEW,
        context=context,
        ecosystem_id=ecosystem_id,
        priority="high",
        db=db
    )
    
    logger.info(f"Cascaded to Robopsychologist: {coaching_task.task_id}")
```

**Benefits**:
- Autonomous multi-agent workflows
- Self-healing system (poor performance triggers coaching)
- Reduces human intervention
- Creates audit trail of agent-to-agent interactions

**Example Cascade Flow**:
```
User conversation
    ↓
Summarizer analyzes (finds agent error)
    ↓
Robopsychologist reviews agent performance
    ↓
Creates coaching plan + follow-up task
    ↓
Admin Agent notified if no improvement after 3 sessions
```

---

### 1.3 Memory Synchronization with Vector Store

**Enhancement**: Push analysis insights into long-term vector memory for cross-conversation learning.

**Implementation** (add to `_process_analysis_results`):

```python
# After storing in conversation metadata
analysis_insight = {
    "source": "conversation_analysis",
    "conversation_id": conversation.id,
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "summary": analysis.get("summary"),
    "sentiment": analysis.get("sentiment"),
    "topics": analysis.get("topics", []),
    "lessons": analysis.get("lessons_learned", []),
    "quality_score": analysis.get("quality_score")
}

# Store in vector DB for future retrieval
from modules.services.vector_embedding_service import VectorEmbeddingService

vector_service = VectorEmbeddingService(db, task.ecosystem_id)

await vector_service.store_document(
    content=json.dumps(analysis_insight, indent=2),
    metadata={
        "type": "analysis_insight",
        "conversation_id": conversation.id,
        "ecosystem_id": task.ecosystem_id,
        "analyzed_at": analysis_insight["timestamp"],
        "tags": ["analysis", "insight", f"sentiment:{analysis.get('sentiment')}"]
    },
    collection_name=f"ecosystem_{task.ecosystem_id}_insights"
)

logger.info(f"Stored analysis insight in vector memory for ecosystem {task.ecosystem_id}")
```

**Query Pattern** (for future agent use):
```python
# Any agent can now query: "What have we learned from recent user sentiment?"
from modules.conversations.tools.vector_search import vector_search_documents_tool

results = vector_search_documents_tool.invoke({
    "query": "negative user sentiment patterns",
    "collection": "insights",
    "filter": {"type": "analysis_insight", "sentiment": "negative"},
    "limit": 10
})
```

**Benefits**:
- Agents learn from past analyses
- Cross-conversation pattern detection
- Institutional knowledge accumulates
- Enables "meta-learning" agents

---

### 1.4 Autonomy Loop Hooks

**Enhancement**: Enable self-bootstrapping autonomous reflection loops.

**Implementation** (add to `_execute_agent_task`):

```python
# After agent execution, check for self-generated follow-up flags
if agent_message.artifact and isinstance(agent_message.artifact, dict):
    follow_up_flags = agent_message.artifact.get("follow_up", {})
    
    # Agent requested follow-up analysis
    if follow_up_flags.get("requires_deeper_analysis"):
        await self._create_follow_up_task(
            original_task=task,
            follow_up_type=follow_up_flags.get("analysis_type", "detailed_review"),
            context=follow_up_flags.get("context", {}),
            db=db
        )
    
    # Agent detected pattern requiring system-level action
    if follow_up_flags.get("system_pattern_detected"):
        await self._create_system_investigation_task(
            pattern=follow_up_flags.get("pattern", {}),
            scope="ecosystem" if follow_up_flags.get("ecosystem_wide") else "local",
            db=db
        )
    
    # Agent suggests proactive outreach
    if follow_up_flags.get("suggest_proactive_contact"):
        await self._create_proactive_engagement_task(
            user_id=follow_up_flags.get("user_id"),
            reason=follow_up_flags.get("reason"),
            db=db
        )
```

**Example Autonomy Loop**:
```
1. Summarizer analyzes 10 conversations
2. Detects pattern: "Users confused about Feature X"
3. Sets follow_up.system_pattern_detected = True
4. System creates investigation task for Data Retriever
5. Data Retriever searches docs, finds outdated explanation
6. Creates task for Admin Agent: "Update Feature X documentation"
7. Admin Agent updates docs, notifies users
```

**Benefits**:
- System becomes self-aware
- Proactive problem solving
- Reduces reactive support burden
- Creates learning feedback loops

---

## Part 2: Design Refinements

### 2.1 Tenant Safety (Sandbox Execution)

**Problem**: Runaway background costs from misconfigured analysis or agent loops.

**Solution**: Wrap agent execution in per-ecosystem sandbox with hard limits.

**Implementation**:

```python
class AgentExecutionSandbox:
    """
    Sandboxed environment for agent task execution.
    
    Enforces:
    - Cost budgets (halt if exceeded)
    - Rate limits (max tasks per hour)
    - Token limits (prevent context overflow)
    - Timeout limits (prevent hanging)
    - Recursion limits (prevent infinite cascades)
    """
    
    def __init__(
        self,
        ecosystem_id: int,
        cost_limit: float,
        rate_limit: int,
        token_limit: int,
        timeout_seconds: int,
        max_recursion_depth: int,
        db: Session
    ):
        self.ecosystem_id = ecosystem_id
        self.cost_limit = cost_limit
        self.rate_limit = rate_limit
        self.token_limit = token_limit
        self.timeout_seconds = timeout_seconds
        self.max_recursion_depth = max_recursion_depth
        self.db = db
        
        self.current_cost = 0.0
        self.current_tokens = 0
        self.start_time = None
    
    async def __aenter__(self):
        """Check pre-execution limits."""
        self.start_time = datetime.now(timezone.utc)
        
        # Check rate limit (tasks executed in last hour)
        recent_tasks = self.db.query(Task).filter(
            Task.ecosystem_id == self.ecosystem_id,
            Task.task_type == "agent",
            Task.last_run >= datetime.now(timezone.utc) - timedelta(hours=1)
        ).count()
        
        if recent_tasks >= self.rate_limit:
            raise RateLimitExceeded(
                f"Ecosystem {self.ecosystem_id} exceeded rate limit: "
                f"{recent_tasks}/{self.rate_limit} tasks/hour"
            )
        
        # Check accumulated cost (today)
        daily_cost = self._get_daily_cost()
        if daily_cost >= self.cost_limit:
            raise CostLimitExceeded(
                f"Ecosystem {self.ecosystem_id} exceeded daily cost limit: "
                f"${daily_cost:.2f}/${self.cost_limit:.2f}"
            )
        
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Record execution metrics."""
        elapsed = (datetime.now(timezone.utc) - self.start_time).total_seconds()
        
        # Log execution metrics
        logger.info(
            f"Sandbox execution complete: "
            f"ecosystem={self.ecosystem_id}, "
            f"cost=${self.current_cost:.4f}, "
            f"tokens={self.current_tokens}, "
            f"elapsed={elapsed:.2f}s"
        )
        
        # Update cost tracking
        await self._record_cost(self.current_cost, self.current_tokens)
    
    def track_llm_call(self, cost: float, tokens: int):
        """Track individual LLM call metrics."""
        self.current_cost += cost
        self.current_tokens += tokens
        
        # Check real-time limits
        if self.current_cost > self.cost_limit:
            raise CostLimitExceeded(f"Task exceeded cost limit: ${self.current_cost:.4f}")
        
        if self.current_tokens > self.token_limit:
            raise TokenLimitExceeded(f"Task exceeded token limit: {self.current_tokens}")
        
        elapsed = (datetime.now(timezone.utc) - self.start_time).total_seconds()
        if elapsed > self.timeout_seconds:
            raise TimeoutExceeded(f"Task exceeded timeout: {elapsed:.0f}s")

# Usage in _execute_agent_task
async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
    # Load sandbox config for ecosystem
    sandbox_config = self._get_sandbox_config(task.ecosystem_id, db)
    
    async with AgentExecutionSandbox(
        ecosystem_id=task.ecosystem_id,
        cost_limit=sandbox_config.get("cost_limit", 1.0),
        rate_limit=sandbox_config.get("rate_limit", 100),
        token_limit=sandbox_config.get("token_limit", 10000),
        timeout_seconds=sandbox_config.get("timeout", 300),
        max_recursion_depth=sandbox_config.get("max_depth", 3),
        db=db
    ) as sandbox:
        # Execute agent
        executor = GraphConversationExecutor(db, sandbox=sandbox)
        response = await executor.execute_turn(...)
        
        # Track costs
        sandbox.track_llm_call(
            cost=response.get("llm_cost", 0),
            tokens=response.get("tokens_used", 0)
        )
        
        return response
```

**Database Schema**:
```python
# Add to Ecosystem.settings
{
    "agent_sandbox": {
        "cost_limit_daily": 10.0,  # $10/day for all agent tasks
        "rate_limit_hourly": 100,   # 100 tasks/hour max
        "token_limit_per_task": 10000,
        "timeout_seconds": 300,
        "max_recursion_depth": 3,
        "enable_circuit_breaker": true
    }
}
```

**Benefits**:
- Prevents cost overruns
- Protects against infinite loops
- Fair resource allocation
- Admin alerts on limit breaches

---

### 2.2 Structured Observability

**Problem**: No visibility into agent task execution performance, costs, errors.

**Solution**: Emit structured logs for every `_execute_agent_task` run.

**Implementation**:

```python
import structlog

# Configure structured logger
agent_task_logger = structlog.get_logger("agent_tasks")

async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
    # Start span
    with agent_task_logger.bind(
        task_id=task.task_id,
        task_type=task.task_type,
        task_category=task.task_category,
        agent_id=task.target_agent_id,
        ecosystem_id=task.ecosystem_id
    ):
        start_time = datetime.now(timezone.utc)
        
        try:
            agent_task_logger.info("agent_task_started")
            
            # ... execution ...
            
            # Log success metrics
            agent_task_logger.info(
                "agent_task_completed",
                duration_ms=(datetime.now(timezone.utc) - start_time).total_seconds() * 1000,
                cost_usd=response.get("llm_cost", 0),
                tokens_used=response.get("tokens_used", 0),
                tools_called=len(tool_usage),
                cascade_count=response.get("cascaded_tasks", 0),
                validation_passed=result.get("validation_passed", False)
            )
            
            return result
            
        except Exception as e:
            # Log failure with context
            agent_task_logger.error(
                "agent_task_failed",
                error_type=type(e).__name__,
                error_message=str(e),
                duration_ms=(datetime.now(timezone.utc) - start_time).total_seconds() * 1000,
                stack_trace=traceback.format_exc()
            )
            raise
```

**Structured Log Output** (JSON):
```json
{
  "event": "agent_task_completed",
  "timestamp": "2025-10-27T00:45:23.456Z",
  "task_id": "analysis_15_1360c6b8",
  "task_type": "agent",
  "task_category": "conversation_analysis",
  "agent_id": 5,
  "agent_name": "Summarizer",
  "ecosystem_id": 1,
  "duration_ms": 1234.56,
  "cost_usd": 0.0023,
  "tokens_used": 1842,
  "tools_called": 2,
  "cascade_count": 1,
  "validation_passed": true
}
```

**Analytics Queries** (enabled by structured logs):
- Average cost per analysis type
- Slowest agents
- Most expensive ecosystems
- Failure rates by agent
- Tool usage patterns
- Cascade depth distribution

**Benefits**:
- Governance dashboards
- Cost attribution
- Performance optimization
- Debugging aid
- Compliance auditing

---

### 2.3 Schema Registry (Versioned Validation)

**Problem**: Hardcoded validators don't allow tenant-specific output schemas.

**Solution**: Move validation schemas to database with versioning.

**Implementation**:

```python
class AnalysisOutputSchema(Base):
    """
    Versioned output schemas for analysis tasks.
    
    Allows:
    - Tenant-specific validation rules
    - Schema evolution over time
    - Custom analysis types per ecosystem
    """
    __tablename__ = "analysis_output_schemas"
    
    id = Column(Integer, primary_key=True)
    schema_id = Column(String, unique=True, nullable=False)  # "conversation_analysis_v1"
    version = Column(Integer, default=1)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)  # NULL = global
    
    # JSONSchema definition
    schema_json = Column(JSON, nullable=False)
    
    # Metadata
    description = Column(Text)
    created_by_user_id = Column(Integer, ForeignKey("users.id"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    deprecated_at = Column(DateTime(timezone=True), nullable=True)
    
    # Governance
    is_active = Column(Boolean, default=True)
    is_required = Column(Boolean, default=False)  # If True, validation must pass

# Example schema entry
{
    "schema_id": "conversation_analysis_v1",
    "version": 1,
    "ecosystem_id": null,  # Global schema
    "schema_json": {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "required": ["summary", "sentiment", "quality_score"],
        "properties": {
            "summary": {"type": "string", "minLength": 10},
            "sentiment": {"type": "string", "enum": ["positive", "neutral", "negative"]},
            "quality_score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "flags": {
                "type": "object",
                "properties": {
                    "needs_human_review": {"type": "boolean"},
                    "agent_performance_issue": {"type": "boolean"},
                    "escalation_required": {"type": "boolean"}
                }
            }
        }
    }
}

# Custom tenant override
{
    "schema_id": "conversation_analysis_custom",
    "version": 1,
    "ecosystem_id": 5,  # Tenant-specific
    "schema_json": {
        # ... same base, plus custom fields ...
        "properties": {
            # ... base fields ...
            "compliance_check": {"type": "boolean"},  # Custom field
            "regulatory_flags": {"type": "array"}     # Custom field
        }
    }
}
```

**Validation Function**:
```python
def validate_analysis_output(
    output: Dict,
    task_category: str,
    ecosystem_id: int,
    db: Session
) -> Tuple[bool, Optional[str]]:
    """Validate output against registered schema."""
    
    # Load schema (tenant-specific or global)
    schema = db.query(AnalysisOutputSchema).filter(
        AnalysisOutputSchema.schema_id.like(f"{task_category}%"),
        or_(
            AnalysisOutputSchema.ecosystem_id == ecosystem_id,
            AnalysisOutputSchema.ecosystem_id.is_(None)
        ),
        AnalysisOutputSchema.is_active == True
    ).order_by(
        AnalysisOutputSchema.ecosystem_id.desc(),  # Prefer tenant-specific
        AnalysisOutputSchema.version.desc()
    ).first()
    
    if not schema:
        # No schema registered, skip validation
        return True, None
    
    # Validate using jsonschema
    from jsonschema import validate as jsonschema_validate, ValidationError
    
    try:
        jsonschema_validate(instance=output, schema=schema.schema_json)
        return True, None
    except ValidationError as e:
        return False, str(e)
```

**Benefits**:
- Tenants can define custom validation
- Schema evolution without code changes
- Backwards compatibility (version history)
- Regulatory compliance (required fields)

---

### 2.4 Advanced Prompt Templating

**Problem**: Plain `.format()` strings are prone to injection and hard to maintain.

**Solution**: Use Jinja2 with filters and safety features.

**Implementation**:

```python
from jinja2 import Environment, FileSystemLoader, select_autoescape

# Configure Jinja environment
jinja_env = Environment(
    loader=FileSystemLoader("modules/tasks/templates/prompts"),
    autoescape=select_autoescape(),
    trim_blocks=True,
    lstrip_blocks=True
)

# Add custom filters
def truncate_smart(text: str, length: int = 500) -> str:
    """Truncate at sentence boundary."""
    if len(text) <= length:
        return text
    truncated = text[:length]
    last_period = truncated.rfind('.')
    if last_period > length * 0.7:  # At least 70% of target
        return truncated[:last_period + 1]
    return truncated + "..."

jinja_env.filters['truncate_smart'] = truncate_smart

# Template file: modules/tasks/templates/prompts/conversation_analysis.j2
"""
Analyze the following conversation for quality, sentiment, and escalation needs.

**Conversation ID**: {{ conversation_id }}
**Agent**: {{ agent_name }}
**Ecosystem**: {{ ecosystem_name }}

**Recent Exchange** (last {{ turn_count }} turns):
{% for message in recent_messages %}
- {{ message.sender }}: {{ message.content | truncate_smart(200) }}
{% endfor %}

**Your Task**:
1. Analyze the interaction quality and sentiment
2. Identify any flags requiring action:
{% for flag, description in flags.items() %}
   - {{ flag }}: {{ description }}
{% endfor %}
3. Store analysis results in conversation metadata
4. If flags are set:
{% for condition, action in flag_actions.items() %}
   - IF {{ condition }}: {{ action }}
{% endfor %}

Use the following tools:
{% for tool in available_tools %}
- {{ tool }}()
{% endfor %}
"""

# Render template
class AnalysisTaskTemplate:
    def render(self, **context) -> str:
        """Render Jinja2 template with context."""
        template = jinja_env.get_template(f"{self.template_id}.j2")
        return template.render(**context)
```

**Benefits**:
- Safer (auto-escaping)
- More readable (control structures)
- Reusable (macros, includes)
- Easier to maintain (separate files)

---

### 2.5 Streaming Hooks for Real-Time Supervision

**Problem**: Background analysis is opaque - admins can't see what's happening.

**Solution**: Optional WebSocket streaming for task execution.

**Implementation**:

```python
class AgentTaskStreamManager:
    """Manage WebSocket streams for agent task execution."""
    
    active_streams: Dict[str, Set[websocket.WebSocket]] = {}
    
    @classmethod
    async def subscribe(cls, task_id: str, ws: websocket.WebSocket):
        """Subscribe to task execution stream."""
        if task_id not in cls.active_streams:
            cls.active_streams[task_id] = set()
        cls.active_streams[task_id].add(ws)
    
    @classmethod
    async def emit(cls, task_id: str, event: str, data: Dict):
        """Emit event to all subscribers."""
        if task_id not in cls.active_streams:
            return
        
        message = json.dumps({"event": event, "data": data})
        
        for ws in cls.active_streams[task_id]:
            try:
                await ws.send_text(message)
            except Exception:
                cls.active_streams[task_id].discard(ws)

# In _execute_agent_task
async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
    # Start streaming
    await AgentTaskStreamManager.emit(task.task_id, "started", {
        "agent_name": agent.name,
        "timestamp": datetime.now(timezone.utc).isoformat()
    })
    
    # Stream LLM tokens
    async for chunk in executor.execute_turn_streaming(...):
        await AgentTaskStreamManager.emit(task.task_id, "token", {
            "content": chunk
        })
    
    # Stream tool calls
    await AgentTaskStreamManager.emit(task.task_id, "tool_call", {
        "tool_name": "create_agent_task",
        "args": {...}
    })
    
    # Stream completion
    await AgentTaskStreamManager.emit(task.task_id, "completed", {
        "result": result
    })

# WebSocket endpoint
@router.websocket("/ws/tasks/{task_id}/stream")
async def stream_task_execution(
    websocket: WebSocket,
    task_id: str,
    user: User = Depends(ws_current_user)
):
    await websocket.accept()
    await AgentTaskStreamManager.subscribe(task_id, websocket)
    
    try:
        while True:
            await websocket.receive_text()  # Keep alive
    except WebSocketDisconnect:
        pass
```

**Frontend Usage**:
```tsx
// Real-time task monitoring
const ws = new WebSocket(`ws://api/ws/tasks/${taskId}/stream`);

ws.onmessage = (event) => {
  const { event: eventType, data } = JSON.parse(event.data);
  
  if (eventType === 'token') {
    // Stream agent's response in real-time
    appendToConsole(data.content);
  } else if (eventType === 'tool_call') {
    // Show tool usage
    addToolBadge(data.tool_name);
  } else if (eventType === 'completed') {
    // Show final result
    displayResult(data.result);
  }
};
```

**Benefits**:
- Real-time supervision
- Debugging visibility
- Admin confidence
- User transparency (optional)

---

## Part 3: Implementation Priority (Refined)

### Phase 0: Foundation (Pre-Phase 1)
**Before** implementing `_execute_agent_task`, ensure these exist:
1. ✅ `AgentExecutionSandbox` class
2. ✅ Structured logging setup
3. ✅ Cost tracking infrastructure
4. ✅ Schema registry (can start with in-memory, migrate to DB in Phase 2)

**Time**: 6 hours

### Phase 1: Core Execution (Original Plan + Enhancements)
1. Implement `_execute_agent_task` with sandbox
2. Add tenant-aware context routing
3. Implement structured observability
4. Add cascade hooks for follow-up tasks
5. Test end-to-end with Summarizer

**Time**: 14 hours (was 10-12)

### Phase 2: Smart Triggering + Memory Sync
1. `AnalysisTriggerConfig` model
2. `_should_trigger_analysis` logic
3. Vector store integration for insights
4. Autonomy loop hooks

**Time**: 14 hours (was 10)

### Phase 3: Extensible Patterns + Schema Registry
1. Jinja2 template system
2. Move schemas to database
3. Add 2-3 new analysis types (document review, agent performance)
4. Task factory with validation

**Time**: 18 hours (was 15)

### Phase 4: UI + Streaming
1. Frontend components for analysis results
2. WebSocket streaming for task execution
3. Admin dashboard with analytics
4. Tenant configuration UI

**Time**: 20 hours (was 16)

**Updated Total**: ~72 hours (~2 weeks for one developer)

---

## Part 4: Architectural Validation

### ✅ Meets "Agents-as-Code" Principles

| Principle | Implementation |
|-----------|----------------|
| **Defined I/O contracts** | Jinja2 templates + Pydantic/JSONSchema validation |
| **Registered dependencies** | Tool lists in agent config |
| **Lifecycle hooks** | Sandbox, trigger config, scheduler, audit log |
| **Versioning** | Schema registry with version history |
| **Testability** | Mock templates, validate outputs |
| **Composability** | Cascade hooks, template reuse |
| **Observability** | Structured logs, streaming, metrics |

### ✅ Scalable Across Tenants

- Tenant-specific model resolution
- Per-ecosystem cost budgets
- Custom validation schemas
- Rate limits and sandboxing

### ✅ Self-Reflective Loops

- Autonomy hooks for follow-up tasks
- Cascade to specialized agents
- Vector memory for learning
- Pattern detection and system improvements

---

## Conclusion

These refinements strengthen the original implementation plan by:

1. **Hardening tenant isolation** (sandbox, budgets, rate limits)
2. **Enabling autonomous workflows** (cascades, follow-up hooks, memory sync)
3. **Improving observability** (structured logs, streaming, metrics)
4. **Increasing flexibility** (schema registry, Jinja2 templates)

The enhanced plan maintains the original 4-phase structure but adds critical production-readiness features. The additional ~20 hours of work (72 vs 52) is justified by:
- Cost protection (prevents runaway expenses)
- Operational visibility (debugging and governance)
- Tenant customization (schema registry)
- Self-improvement loops (autonomy hooks)

**The conversation analysis workflow is now positioned as the canonical agent runtime pattern** for the entire LaborForge ecosystem—not just a feature, but the foundational meta-runtime for autonomous AI workflows.

