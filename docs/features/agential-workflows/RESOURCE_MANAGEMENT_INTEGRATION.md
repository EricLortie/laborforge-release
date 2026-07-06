# Resource Management Integration for Agential Workflows

**Version**: 1.0.0  
**Date**: October 18, 2025  
**Status**: Implementation Guide

---

## Overview

This document details how **Cascading Agential Workflows** integrate with the **Resource Management System** to prevent runaway automation, enforce quotas, and ensure sustainable operation.

**Core Principle**: Every agential action costs action points. Agents must have quota available before executing.

---

## Resource Management System Components

### 1. **AgentQuota Model** (`modules/models.py`)

**Key Fields**:
```python
class AgentQuota(Base):
    __tablename__ = "agent_quotas"
    
    # Action Points
    action_points_enabled = Column(Boolean, default=True)
    current_action_points = Column(Integer, default=0)
    max_action_points = Column(Integer, default=1000)
    regeneration_rate = Column(Integer, default=100)  # Points per hour
    last_regeneration = Column(TIMESTAMP(timezone=True))
    
    # Rate Limits
    rate_limit_enabled = Column(Boolean, default=True)
    actions_per_minute = Column(Integer, default=10)
    actions_per_hour = Column(Integer, default=100)
    actions_per_day = Column(Integer, default=1000)
    
    # Current Usage (rolling windows)
    actions_last_minute = Column(Integer, default=0)
    actions_last_hour = Column(Integer, default=0)
    actions_today = Column(Integer, default=0)
    
    # Status
    quota_exhausted = Column(Boolean, default=False)
    suspended = Column(Boolean, default=False)
    
    # Concurrency Control
    actions_in_progress = Column(Integer, default=0)
    max_concurrent_actions = Column(Integer, default=1)
    assessment_required = Column(Boolean, default=True)
```

### 2. **QuotaManager** (`modules/resource_management/quota_manager.py`)

**Key Methods**:
- `check_action_allowed(agent_id, action_type, estimated_cost)` → `ActionResult`
- `create_assessment_record(...)` → Assessment ID
- `_regenerate_action_points(quota)` → Updates quota
- `_check_rate_limits(quota)` → `ActionResult`

### 3. **Agent Self-Assessment Workflow** (`imports/system/workflows.yaml`)

**Purpose**: Post-action cost assessment using honor system with Judge validation.

**Flow**:
```
Action Complete → Create Assessment Record → Request Self-Assessment →
Validation Needed? → (Judge Validates) → Check Patterns → Record & Deduct →
Release Action Slot → Return Result
```

---

## Integration Pattern for Agential Tools

Every agential tool follows this pattern:

```python
@tool
def my_agential_tool(param1: str, param2: int) -> Dict[str, Any]:
    """Tool description..."""
    
    # 1. Get calling agent context
    agent_id = get_calling_agent_id()  # From tool execution context
    ecosystem_id = get_calling_ecosystem_id()
    
    # 2. Pre-check quota
    quota_manager = QuotaManager(db)
    action_check = await quota_manager.check_action_allowed(
        agent_id=agent_id,
        action_type="tool_call",
        context={"tool_name": "my_agential_tool"},
        estimated_cost=5  # Tool-specific cost
    )
    
    # 3. If quota insufficient, defer or error
    if not action_check.allowed:
        logger.warning(
            f"[QUOTA_CHECK] Agent {agent_id} blocked from tool: {action_check.reason}"
        )
        return {
            "error": "insufficient_quota",
            "reason": action_check.reason,
            "retry_after": action_check.retry_after
        }
    
    # 4. Execute tool logic
    start_time = time.time()
    try:
        result = do_tool_work(param1, param2)
        success = True
    except Exception as e:
        logger.error(f"Tool execution failed: {e}")
        result = {"error": str(e)}
        success = False
    finally:
        duration_ms = int((time.time() - start_time) * 1000)
    
    # 5. Create assessment record
    assessment = quota_manager.create_assessment_record(
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        action_type="tool_call",
        action_details={
            "tool_name": "my_agential_tool",
            "parameters": {"param1": param1, "param2": param2},
            "result_summary": str(result)[:200]
        },
        duration_ms=duration_ms,
        success=success
    )
    
    # 6. Trigger agent-self-assessment workflow (async)
    # This will:
    # - Ask agent to self-assess cost
    # - Judge validates if cost > 10
    # - Deduct final cost from quota
    # - Release action slot
    asyncio.create_task(
        trigger_self_assessment_workflow(
            assessment_id=assessment["id"],
            agent_id=agent_id
        )
    )
    
    # 7. Return result immediately (don't wait for assessment)
    return result
```

**Key Points**:
- **Pre-check** (synchronous): Ensures agent has quota before executing
- **Post-assessment** (async): Agent self-reports actual cost after execution
- **Non-blocking**: Tool returns immediately, assessment happens in background
- **Honor system**: Agents self-report, Judge validates high-cost actions

---

## Tool Cost Assignments

| Tool | Cost (Action Points) | Rationale |
|------|----------------------|-----------|
| `create_agent_task` | 1 | Spawning work is cheap; execution costs more |
| `start_agent_conversation` | 5 | Coordination requires context loading, LLM invocation |
| `update_conversation_metadata` | 1 | Simple database write operation |
| `create_document_file` | 2 | IO operation (disk write) |
| `read_document_file` | 1 | Read operation (faster than write) |
| `list_documents` | 1 | Database query with indexes |
| `send_notification` | 5 | Prevent spam; email/SMTP has overhead |
| `query_conversation_data` | 10 | Complex database query, potential for large result sets |

**Composite Workflow Costs**:
- **Conversation Analysis** (Summarizer): ~15 points
  - LLM invocation: 10 points
  - Metadata update: 1 point
  - Memory save: 3 points
  - Task creation (optional): 1 point
- **Escalation Workflow** (Admin Agent): ~50 points
  - LLM invocation: 10 points
  - Conversation query: 10 points
  - Memory recall: 3 points
  - Document creation: 2 points
  - Memory save: 3 points
  - Notification: 5 points
  - Vector search: 5 points
  - Web search (optional): 10 points
- **Coaching Workflow** (Robopsychologist): ~30 points
  - Conversation query: 10 points
  - LLM analysis: 10 points
  - Start conversation: 5 points
  - Memory save: 3 points
  - Pattern analysis: 2 points

---

## System Agent Quotas

System agents (Summarizer, Admin Agent, Robopsychologist) have elevated quotas:

### **Summarizer Agent**
```yaml
quota:
  max_action_points: 5000
  regeneration_rate: 500  # 500 points/hour
  actions_per_hour: 200
  actions_per_day: 2000
  max_concurrent_actions: 3  # Can analyze 3 conversations simultaneously
```

**Rationale**: Summarizer analyzes every conversation (high volume), but each analysis is cheap (~15 points).

**Capacity**: 
- At 500 regen/hour, can analyze ~33 conversations/hour continuously
- With 5000 max, can handle burst of ~333 conversations

### **Admin Agent**
```yaml
quota:
  max_action_points: 2000
  regeneration_rate: 200  # 200 points/hour
  actions_per_hour: 100
  actions_per_day: 500
  max_concurrent_actions: 2  # Can handle 2 escalations simultaneously
```

**Rationale**: Escalations are expensive (~50 points) but less frequent.

**Capacity**:
- At 200 regen/hour, can handle ~4 escalations/hour continuously
- With 2000 max, can handle burst of ~40 escalations

### **Robopsychologist**
```yaml
quota:
  max_action_points: 1000
  regeneration_rate: 100  # 100 points/hour
  actions_per_hour: 50
  actions_per_day: 300
  max_concurrent_actions: 1  # One coaching session at a time
```

**Rationale**: Coaching workflows are moderately expensive (~30 points) and should be deliberate.

**Capacity**:
- At 100 regen/hour, can handle ~3 coaching sessions/hour
- With 1000 max, can handle burst of ~33 sessions

---

## Graceful Degradation When Quota Exhausted

### **Scenario 1: Summarizer Quota Exhausted**

**Symptoms**:
- `current_action_points < 15` (can't analyze conversations)
- `quota_exhausted = True`

**Behavior**:
- Analysis tasks created but deferred (status="deferred")
- Task scheduler retries every 30 minutes
- Quota regenerates at 500 points/hour (15 points in ~2 minutes)
- User conversations continue normally (not blocked)

**Alerting**:
- WARNING log: `[QUOTA] Summarizer quota exhausted, deferring analysis`
- Slack alert (if configured): "Summarizer quota exhausted, conversations not being analyzed"
- Admin dashboard shows red indicator

**Recovery**:
- Automatic: Quota regenerates, deferred tasks execute
- Manual: Admin can increase quota or disable analysis temporarily

### **Scenario 2: Admin Agent Quota Exhausted**

**Symptoms**:
- `current_action_points < 50` (can't generate escalation reports)
- Escalation tasks created but deferred

**Behavior**:
- Escalations queued
- Fallback email sent to admins: "Escalation pending due to system capacity"
- Admin Agent quota regenerates at 200 points/hour (~15 minutes for next escalation)

**Alerting**:
- ERROR log: `[QUOTA] Admin Agent quota exhausted, escalations queued`
- Email to admins: "Multiple escalations pending, system agent quota exhausted"
- Admin dashboard shows escalation queue

**Recovery**:
- Automatic: Quota regenerates, escalations process in order
- Manual: Admin can prioritize specific escalations or increase quota

### **Scenario 3: Robopsychologist Quota Exhausted**

**Symptoms**:
- `current_action_points < 30` (can't start coaching sessions)
- Coaching tasks deferred

**Behavior**:
- Coaching sessions postponed to next quota window
- No immediate user impact (coaching is background process)
- Agent continues normal operation

**Alerting**:
- INFO log: `[QUOTA] Robopsychologist quota exhausted, coaching deferred`
- Admin dashboard shows deferred coaching count

**Recovery**:
- Automatic: Quota regenerates, coaching resumes
- No manual intervention needed

---

## Circuit Breakers

To prevent cascading failures and runaway automation:

### **1. Task Creation Rate Limiter**

```python
class AgentialWorkflowCircuitBreaker:
    """Prevent runaway task creation."""
    
    MAX_TASKS_PER_HOUR = 100
    MAX_ESCALATIONS_PER_HOUR = 10
    MAX_COACHING_SESSIONS_PER_DAY = 20
    
    def check_task_creation_allowed(
        self,
        ecosystem_id: int,
        task_type: str
    ) -> bool:
        """Check if task creation is within limits."""
        
        # Count tasks created in last hour
        recent_tasks = db.query(Task).filter(
            Task.ecosystem_id == ecosystem_id,
            Task.created_at >= datetime.now() - timedelta(hours=1)
        ).count()
        
        if recent_tasks >= self.MAX_TASKS_PER_HOUR:
            logger.error(
                f"[CIRCUIT_BREAKER] Task creation rate exceeded: "
                f"{recent_tasks} tasks in last hour (max {self.MAX_TASKS_PER_HOUR})"
            )
            # Pause task creation for 1 hour
            self._trigger_cooldown(ecosystem_id, duration_hours=1)
            return False
        
        return True
```

**Triggers**:
- >100 agential tasks created in 1 hour → Pause analysis workflow for 1 hour
- >10 escalations in 1 hour → Pause escalation workflow, send alert to admins
- >20 coaching sessions in 1 day → Pause coaching workflow

**Actions**:
- Update `ecosystem_settings.agential_workflows_paused = True`
- Log circuit breaker activation
- Send alert to admins
- Auto-resume after cooldown period

### **2. System Agent Suspension Circuit Breaker**

```python
def check_system_agent_health():
    """Monitor system agent quotas and suspend workflows if needed."""
    
    summarizer = get_agent("summarizer")
    admin_agent = get_agent("admin-agent")
    robopsychologist = get_agent("robopsychologist")
    
    # If any system agent suspended, pause all agential workflows
    if summarizer.quota.suspended or admin_agent.quota.suspended:
        logger.critical(
            "[CIRCUIT_BREAKER] System agent suspended, "
            "pausing all agential workflows"
        )
        pause_all_agential_workflows()
        send_alert("System agent suspended, manual intervention required")
        return False
    
    # If Summarizer quota < 100 points, pause analysis
    if summarizer.quota.current_action_points < 100:
        logger.warning(
            "[CIRCUIT_BREAKER] Summarizer quota critically low, "
            "pausing conversation analysis"
        )
        pause_conversation_analysis()
        return False
    
    return True
```

**Monitored via**:
- Periodic health check task (every 5 minutes)
- Real-time quota monitoring in scheduler
- Admin dashboard alerts

---

## Monitoring & Observability

### **Metrics to Track**

```python
# Prometheus metrics
agential_action_points_consumed_total = Counter(
    'agential_action_points_consumed_total',
    'Total action points consumed by agential workflows',
    ['agent_slug', 'tool_name', 'ecosystem_id']
)

agential_quota_exhausted_events = Counter(
    'agential_quota_exhausted_events',
    'Number of times system agents ran out of quota',
    ['agent_slug']
)

agential_circuit_breaker_activations = Counter(
    'agential_circuit_breaker_activations',
    'Circuit breaker activations',
    ['trigger_type', 'ecosystem_id']
)

agential_task_deferrals = Counter(
    'agential_task_deferrals',
    'Tasks deferred due to quota exhaustion',
    ['task_type']
)

agential_quota_regeneration_rate = Gauge(
    'agential_quota_regeneration_rate',
    'Current quota regeneration rate (points/hour)',
    ['agent_slug']
)

agential_current_action_points = Gauge(
    'agential_current_action_points',
    'Current available action points',
    ['agent_slug']
)
```

### **Grafana Dashboard: "Agential Workflow Health"**

**Panels**:
1. **Action Points Over Time** (line graph)
   - Summarizer, Admin Agent, Robopsychologist current points
   - Shows regeneration and consumption patterns
2. **Task Creation Rate** (bar chart)
   - Tasks created per hour by type
   - Circuit breaker threshold line
3. **Quota Exhaustion Events** (event timeline)
   - When each system agent ran out of quota
   - Duration of exhaustion
4. **Deferred Tasks Queue** (gauge)
   - Number of tasks waiting for quota
   - By task type
5. **Circuit Breaker Status** (status panel)
   - Active circuit breakers
   - Cooldown remaining time
6. **Tool Usage Distribution** (pie chart)
   - Which tools consuming most action points
7. **Escalation Rate Trend** (line graph)
   - Escalations per day over time
   - Detect spikes

### **Alerts**

| Alert | Condition | Severity | Action |
|-------|-----------|----------|--------|
| System Agent Quota Exhausted | `current_action_points < 10` | WARNING | Slack notification |
| System Agent Suspended | `suspended = true` | CRITICAL | PagerDuty alert |
| Circuit Breaker Activated | Circuit breaker triggered | ERROR | Email to admins |
| Escalation Rate Spike | >20 escalations in 1 hour | WARNING | Review conversation analysis |
| Task Deferral Queue Growing | >50 deferred tasks | WARNING | Increase system agent quotas |
| Analysis Backlog | >100 conversations not analyzed | ERROR | Pause new conversations? |

---

## Admin Dashboard Integration

### **New Page: `/admin/agential-workflows`**

**Sections**:

1. **System Agent Status**
   - Current action points (progress bar)
   - Regeneration rate
   - Actions in progress
   - Quota exhausted (yes/no)
   - Last activity timestamp

2. **Active Workflows**
   - Table of running agential tasks
   - Columns: Task ID, Agent, Type, Started, Progress, Estimated completion
   - Actions: View details, Cancel

3. **Deferred Tasks Queue**
   - Table of tasks waiting for quota
   - Columns: Task ID, Agent, Type, Reason, Retry after
   - Actions: Prioritize, Cancel

4. **Circuit Breakers**
   - Active circuit breakers (if any)
   - Cooldown remaining
   - Actions: Override (manually resume)

5. **Recent Escalations**
   - List of recent escalations
   - Columns: Conversation ID, Severity, Generated at, Status (reviewed/pending)
   - Actions: View report, Mark as reviewed

6. **Coaching Sessions**
   - Agent-agent conversations tagged as coaching
   - Columns: Agent, Coach (Robopsychologist), Started, Status, Outcome
   - Actions: View conversation

7. **Resource Usage Summary**
   - Total action points consumed today
   - Cost breakdown by tool
   - Projected quota exhaustion time (if current rate continues)

8. **Configuration**
   - Enable/disable agential workflows globally
   - Enable/disable by type (analysis, escalation, coaching)
   - Adjust system agent quotas
   - Set circuit breaker thresholds

---

## Best Practices for Agent Instructions

When writing agent instructions that use agential tools:

### **1. Check Cost Before Taking Action**

```yaml
instructions: |
  Before using expensive tools (create_document_file, send_notification),
  consider if the action is necessary and will provide value.
  
  Examples of good judgment:
  - ✅ Create escalation report if severity is high or critical
  - ❌ Don't create report for every minor issue
  - ✅ Send notification if immediate human attention required
  - ❌ Don't spam notifications for informational updates
```

### **2. Use Memory to Avoid Redundancy**

```yaml
instructions: |
  Before starting a coaching session, use recall_agent_memory to check:
  - Have I coached this agent recently on the same issue?
  - If yes, skip coaching and just log the pattern
  - If no, proceed with coaching
  
  This prevents redundant coaching and conserves action points.
```

### **3. Batch Operations When Possible**

```yaml
instructions: |
  Instead of creating a task for each issue found,
  aggregate issues and create ONE task with all details.
  
  Example:
  - ❌ Create 5 separate tasks for 5 conversation issues
  - ✅ Create 1 task: "Review 5 conversations with issues: #42, #43, #44, #45, #46"
```

### **4. Provide Context for Cost Assessment**

```yaml
instructions: |
  When self-assessing action cost, provide detailed reasoning:
  
  "I used the following tools:
  - query_conversation_data (10 points) - Queried 50 conversations
  - create_document_file (2 points) - Generated 2KB report
  - send_notification (5 points) - Sent 1 email to 2 admins
  - Total self-assessed cost: 17 points"
  
  This helps the Judge validate your assessment.
```

---

## Appendix: Quota Configuration Examples

### **Development Environment** (Permissive)
```yaml
system_agents:
  summarizer:
    max_action_points: 10000
    regeneration_rate: 1000
    rate_limit_enabled: false
  admin_agent:
    max_action_points: 5000
    regeneration_rate: 500
    rate_limit_enabled: false
  robopsychologist:
    max_action_points: 3000
    regeneration_rate: 300
    rate_limit_enabled: false
```

### **Production Environment** (Conservative)
```yaml
system_agents:
  summarizer:
    max_action_points: 3000
    regeneration_rate: 300
    rate_limit_enabled: true
    actions_per_hour: 150
    actions_per_day: 1500
  admin_agent:
    max_action_points: 1000
    regeneration_rate: 100
    rate_limit_enabled: true
    actions_per_hour: 50
    actions_per_day: 300
  robopsychologist:
    max_action_points: 500
    regeneration_rate: 50
    rate_limit_enabled: true
    actions_per_hour: 25
    actions_per_day: 150
```

### **High-Volume Environment** (Aggressive)
```yaml
system_agents:
  summarizer:
    max_action_points: 10000
    regeneration_rate: 1000
    rate_limit_enabled: true
    actions_per_hour: 500
    actions_per_day: 5000
  admin_agent:
    max_action_points: 3000
    regeneration_rate: 300
    rate_limit_enabled: true
    actions_per_hour: 150
    actions_per_day: 1000
  robopsychologist:
    max_action_points: 2000
    regeneration_rate: 200
    rate_limit_enabled: true
    actions_per_hour: 100
    actions_per_day: 500
```

---

**Document History**:
- v1.0.0 (2025-10-18): Initial resource management integration guide

