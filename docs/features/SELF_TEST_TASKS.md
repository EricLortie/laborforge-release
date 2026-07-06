# Self-Testing Scheduled Tasks

## Overview

LaborForge includes three autonomous self-testing scheduled tasks that create real agent conversations to validate system functionality. These tasks run daily or weekly, exercising core features like message streaming, memory management, tool calling, and multi-agent coordination.

**Philosophy**: Instead of traditional mock tests, these tasks validate the system through actual use - creating real conversations, using real tools, and saving real memories. This provides continuous integration testing while generating useful test data.

## Task Summary

| Task | Schedule | Purpose | Key Features |
|------|----------|---------|--------------|
| **Daily Health Check** | 3 AM UTC Daily | Agent analyzes system health | Agent memory, health monitoring, trend analysis |
| **Weekly Agent Chat** | 2 AM UTC Sundays | Multi-agent collaboration | Team memory, agent coordination, knowledge sharing |
| **Daily AI Research** | 4 AM UTC Daily | Agent researches AI ecosystems | Tavily search, external APIs, memory storage |

## Task Details

### 1. Daily Agent Health Check

**Schedule**: Every day at 3 AM UTC  
**Category**: `self_test`  
**Agent**: Admin Agent  
**Priority**: Normal

**What It Does**:
- Runs system health check (database, task system, API)
- Admin agent analyzes the health check results
- Agent saves analysis to agent memory (category: `health_checks`)
- Agent recalls previous health checks to identify trends
- Agent provides assessment (healthy/degraded/critical)

**What It Tests**:
- Message streaming and persistence
- Agent memory (Phase 2) - save and recall
- Agent reasoning and analysis
- System introspection capabilities
- Database operations

**Expected Result**:
- New conversation created with title: "Daily Health Check - YYYY-MM-DD"
- Agent message analyzing system health
- Agent memories saved in `agent_memories` table
- Conversation persisted to database

### 2. Weekly Multi-Agent Group Chat

**Schedule**: Every Sunday at 2 AM UTC  
**Category**: `self_test`  
**Agent**: Admin Agent (primary) + all system agents  
**Priority**: Low

**What It Does**:
- Creates a multi-agent conversation (supervised-group type)
- All system agents invited to open-ended discussion
- Agents share observations, learnings, and insights
- Agents use team memory to collaborate
- Agents save valuable learnings to agent memory

**Suggested Discussion Topics** (agent-chosen):
- Patterns noticed in user interactions
- Recent learnings that other agents should know
- System improvements or observations to share
- Challenges or interesting problems encountered

**What It Tests**:
- Multi-agent conversations (Phase 4)
- Team memory (Phase 4) - shared context
- Agent-to-agent collaboration
- Agent memory (individual learnings)
- Open-ended agent discussions

**Expected Result**:
- New supervised-group conversation created
- Agent messages from multiple agents (if available)
- Team memories saved to `agent_memories` table
- Agent-specific memories from individual agents
- Demonstrates agent autonomy and collaboration

### 3. Daily AI Ecosystem Research

**Schedule**: Every day at 4 AM UTC  
**Category**: `self_test`  
**Agent**: Admin Agent  
**Priority**: Low

**What It Does**:
- Agent searches for "Autonomous AI Ecosystems" using Tavily
- Agent researches related topics:
  - Autonomous AI systems
  - Multi-agent AI ecosystems
  - AI agent frameworks (LangGraph, CrewAI, AutoGen)
  - Latest agentic AI developments
- Agent identifies 3-5 key insights
- Agent saves findings to agent memory with appropriate importance scores

**What It Tests**:
- Tavily search tool integration
- External API connectivity
- Tool calling and result processing
- Agent memory with importance scoring
- Memory categorization (research vs learnings)
- Agent research and synthesis capabilities

**Expected Result**:
- New conversation created with title: "AI Ecosystem Research - YYYY-MM-DD"
- Agent uses Tavily tool (visible in tool_usage_details)
- Agent message summarizing research findings
- Multiple agent memories saved (category: `research` and `learnings`)
- Importance scores reflect significance (0.7-0.9 for key findings)

## How Tasks Are Executed

### 1. Seeding

Tasks are seeded to the database during reset/seed via `seed_scheduled_tasks()`:

```python
# From modules/seed_complete_database.py
def seed_scheduled_tasks(db: Session):
    """Seed scheduled tasks including self-test tasks"""
    # ... creates Task records with:
    # - action_type="agent_conversation"
    # - task_category="self_test"
    # - cron_expression for scheduling
    # - input_data with agent_id and message
```

### 2. Execution

Tasks are executed by the existing task system (not a separate scheduler):

1. **Task Scheduler** checks for due tasks based on cron expressions
2. **Task Executor** identifies `action_type="agent_conversation"`
3. **Conversation API** creates new conversation with system agent
4. **Agent executes** using full graph capabilities (tools, memory, etc.)
5. **Results saved** to database (messages, memories, tool usage)

### 3. Persistence

- Tasks persist in database across restarts
- Re-seeding recreates tasks if missing
- Task history tracks executions
- Conversations and memories accumulate over time

## Verification

### Check Tasks Are Seeded

```sql
-- Query self-test tasks
SELECT 
    description,
    schedule,
    cron_expression,
    status,
    task_category
FROM tasks 
WHERE task_category = 'self_test'
ORDER BY schedule;
```

**Expected Results**: 3 tasks (health check, agent chat, research)

### Check Task Executions

```sql
-- Check recent self-test task executions
SELECT 
    t.description,
    t.status,
    t.last_run_at,
    t.next_run_at,
    t.execution_count
FROM tasks t
WHERE t.task_category = 'self_test'
ORDER BY t.last_run_at DESC;
```

### Check Generated Conversations

```sql
-- Check conversations created by self-test tasks
SELECT 
    id,
    title,
    created_at,
    conversation_type,
    (SELECT COUNT(*) FROM messages WHERE conversation_id = conversations.id) as message_count
FROM conversations
WHERE title LIKE '%Health Check%'
   OR title LIKE '%Agent Chat%'
   OR title LIKE '%AI Ecosystem Research%'
ORDER BY created_at DESC
LIMIT 10;
```

### Check Saved Memories

```sql
-- Check memories saved by self-test tasks
SELECT 
    id,
    category,
    importance_score,
    content,
    created_at
FROM agent_memories
WHERE category IN ('health_checks', 'research', 'learnings')
ORDER BY created_at DESC
LIMIT 20;
```

## Monitoring

### Logs

Search for task execution in logs:

```bash
# Docker logs
docker-compose -f docker/docker-compose.dev.yml logs api | grep "self_test"

# Look for:
# - "Created daily agent health check task"
# - "Created weekly multi-agent chat task"
# - "Created daily AI ecosystem research task"
# - "Executing task: [task_id]"
# - "Task completed: [task_id]"
```

### LangSmith

Self-test task executions appear in LangSmith:

1. Navigate to LangSmith project
2. Filter by:
   - **Tags**: Look for task-related tags
   - **Conversation ID**: Search by conversation titles
   - **Agent**: Filter by "Admin Agent"
3. Inspect traces to see:
   - Tool calls (Tavily, memory tools)
   - Agent reasoning
   - Memory saves

### Frontend

Self-test conversations are visible in the UI:

1. Navigate to **Conversations** page
2. Look for conversations titled:
   - "Daily Health Check - YYYY-MM-DD"
   - "System Agents Chat - YYYY-MM-DD"
   - "AI Ecosystem Research - YYYY-MM-DD"
3. Open conversation to see agent responses
4. Check tool usage modal for Tavily searches

## Manual Testing

### Trigger Task Manually

You can manually trigger a self-test task:

1. **Via UI**: Navigate to Tasks → Find self-test task → Click "Run Now"
2. **Via API**: 
   ```bash
   curl -X POST http://localhost:8000/api/tasks/{task_id}/execute \
     -H "Authorization: Bearer {token}"
   ```
3. **Via Database**: Update task's `next_run_at` to current time

### Inspect Results

After manual execution:

1. **Check Conversation**: Navigate to conversations, find newly created one
2. **Check Messages**: Verify user message and agent response
3. **Check Tool Usage**: Look for tool calls in tool_usage_details
4. **Check Memories**: Query `agent_memories` table for new entries
5. **Check LangSmith**: Find trace by conversation ID

## Troubleshooting

### Task Not Running

**Symptoms**: Task exists but never executes

**Checks**:
1. Verify task status is "scheduled" not "completed"
2. Check `next_run_at` is in the future
3. Verify cron expression is valid
4. Check task scheduler is running
5. Look for errors in logs

**Fix**:
```sql
-- Reset task to run immediately
UPDATE tasks 
SET status = 'scheduled',
    next_run_at = NOW()
WHERE task_category = 'self_test'
  AND status != 'scheduled';
```

### Task Fails

**Symptoms**: Task runs but fails with error

**Checks**:
1. Check task error logs
2. Verify admin agent exists
3. Check agent has access to tools (Tavily for research)
4. Verify memory tables exist (agent_memories)
5. Check database connectivity

**Common Errors**:
- **Agent not found**: Re-seed database to create admin agent
- **Tool not available**: Check tool registry and permissions
- **Memory error**: Verify `agent_memories` table exists
- **API key missing**: Add Tavily API key for research task

### No Memories Saved

**Symptoms**: Task runs successfully but no memories in database

**Checks**:
1. Verify agent uses memory tools in conversation
2. Check agent has access to memory tools
3. Verify `agent_memories` table exists
4. Check for memory tool errors in logs

**Query to check**:
```sql
-- Check if agent used memory tools
SELECT 
    m.content,
    m.tool_usage_details
FROM messages m
JOIN conversations c ON m.conversation_id = c.id
WHERE c.title LIKE '%Health Check%'
  OR c.title LIKE '%Research%'
ORDER BY m.created_at DESC;
```

### Tavily Tool Not Working

**Symptoms**: Research task fails or doesn't use Tavily

**Checks**:
1. Verify Tavily API key is configured
2. Check tool registry includes Tavily
3. Verify agent has permission to use Tavily
4. Check Tavily API rate limits

**Fix**:
```bash
# Check Tavily tool registration
SELECT * FROM tools WHERE tool_id = 'tavily_search_tool';

# Check agent tool permissions
SELECT * FROM agent_tools WHERE agent_id = (
    SELECT id FROM agents WHERE slug = 'admin-agent'
);
```

## Benefits

### Continuous Validation

- **Automatic**: Runs without manual intervention
- **Comprehensive**: Tests full stack (API → agent → tools → memory → database)
- **Real-world**: Uses actual workflows, not mocks
- **Early detection**: Catches regressions quickly

### Test Data Generation

- **Conversations**: Creates realistic multi-turn conversations
- **Memories**: Populates agent memory with actual learnings
- **Tool Usage**: Demonstrates tool integration in real scenarios
- **Multi-agent**: Shows agent collaboration patterns

### System Monitoring

- **Health Checks**: Daily agent analysis of system status
- **Trend Analysis**: Agents track improvements/regressions over time
- **Proactive**: Identifies issues before users encounter them
- **Self-documenting**: Conversations serve as health logs

### Agent Learning

- **Continuous**: Agents learn and remember daily
- **Collaborative**: Agents share knowledge weekly
- **Cumulative**: Knowledge builds over time
- **Practical**: Learning comes from real research and analysis

## Configuration

### Adjusting Schedules

Edit cron expressions in `modules/seed_complete_database.py`:

```python
# Daily at 3 AM UTC
schedule="0 3 * * *"

# Sundays at 2 AM UTC  
schedule="0 2 * * 0"

# Daily at 4 AM UTC
schedule="0 4 * * *"
```

### Customizing Messages

Modify `input_data.message` in task definitions to change agent instructions:

```python
input_data={
    "agent_id": admin_agent.id,
    "message": (
        "Your custom task prompt here..."
    )
}
```

### Adding New Self-Test Tasks

To add new self-test tasks:

1. **Edit** `modules/seed_complete_database.py`
2. **Add task** to `seed_scheduled_tasks()` function
3. **Use pattern**:
   ```python
   new_task = Task(
       task_id=str(uuid.uuid4()),
       ecosystem_id=admin_agent.ecosystem_id,
       created_by="system",
       action_type="agent_conversation",
       task_category="self_test",  # Important!
       description="Your task description",
       # ... rest of configuration
   )
   ```
4. **Test** by running reset/seed
5. **Verify** task appears in database

## Best Practices

### Task Design

- **Realistic**: Test real workflows, not contrived scenarios
- **Specific**: Clear objectives and success criteria
- **Autonomous**: No manual intervention required
- **Valuable**: Generate useful data while testing

### Scheduling

- **Off-peak**: Run during low-traffic hours (2-4 AM UTC)
- **Staggered**: Space tasks 1 hour apart to avoid contention
- **Frequency**: Daily for critical features, weekly for nice-to-haves
- **Timeouts**: Set reasonable execution timeouts (30-60 minutes)

### Memory Management

- **Categorize**: Use consistent categories (health_checks, research, learnings)
- **Importance**: Score accurately (0.7-0.9 for significant findings)
- **Lifecycle**: Old self-test memories can be pruned during consolidation
- **Context**: Include enough detail for future recall

### Error Handling

- **Retries**: Configure max_retries and retry_delay
- **Logging**: Comprehensive logging for debugging
- **Alerts**: Monitor task failures (future: integrate with alerting)
- **Graceful**: Tasks should fail gracefully without breaking system

## Future Enhancements

### Potential Additions

1. **Weekly Document Processing Test**
   - Upload test document
   - Verify vectorization and chunking
   - Test document search

2. **Monthly Model Capability Test**
   - Test all configured models
   - Verify tool calling works
   - Compare performance

3. **Daily Integration Test**
   - Test all external integrations
   - Verify API keys work
   - Check rate limits

4. **Weekly Workflow Test**
   - Execute sample workflows
   - Verify LangGraph execution
   - Test workflow versioning

### Observability

- **Metrics Dashboard**: Visualize task execution over time
- **Success Rate**: Track pass/fail rates
- **Performance**: Monitor execution times
- **Alerting**: Notify on failures or degradations

### Reporting

- **Daily Summary**: Agent generates summary of all self-tests
- **Trend Reports**: Weekly report showing trends over time
- **Health Score**: Overall system health score based on tests

## Conclusion

Self-testing scheduled tasks provide continuous validation of LaborForge functionality through real agent conversations. They exercise core features, generate useful test data, and enable agents to monitor system health autonomously. By integrating testing into the normal operation of the platform, we ensure reliability while demonstrating the capabilities of the system.

**Key Takeaway**: The best test of an AI agent platform is the platform testing itself.

