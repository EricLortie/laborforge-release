# Scheduled Tasks: Complete Analysis

## Executive Summary

**Current State**: 5 scheduled tasks are seeded automatically, but **they don't run immediately on startup**.

**Key Finding**: The scheduler uses **cron expressions** (weekly/daily schedules), so tasks only run at their designated times. This is **GOOD** - it prevents system overload at startup.

**Performance Impact**: ✅ **System is protected** from overwhelming concurrent execution by:
- Max concurrent jobs limit (10)
- Misfire grace time (5 minutes)
- Coalescing policy (latest only)
- Jitter (random delays to spread load)
- Smart retry delays (5 minutes default, exponential backoff)

---

## Seeded Scheduled Tasks (5 Total)

### 1. Weekly Model Sync (Monday 2 AM UTC)
**Schedule**: `0 2 * * 1` (Every Monday at 2 AM)
**Priority**: Normal
**Timeout**: 2 hours
**Retries**: 3 (1 hour delay each)

**Purpose**: Sync model metadata from all providers (OpenRouter, OpenAI, Anthropic, Google)

**What It Does**:
1. Calls `get_system_stats` to get baseline model counts
2. Calls `recall_agent_memory` to review previous syncs
3. For each provider: calls `sync_models_from_provider`
4. Analyzes new models, pricing changes, deprecated models
5. Uses `tavily_search` to research anomalies (>50 new models, >10 deprecated)
6. Calls `save_agent_memory` to store sync history
7. Provides comprehensive report with trends and insights

**Agent**: Admin Agent
**Task Type**: System maintenance
**Execution Time**: Estimated 30-60 minutes (4 provider syncs + analysis)

---

### 2. Weekly Codebase Analysis (Sunday 3 AM UTC)
**Schedule**: `0 3 * * 0` (Every Sunday at 3 AM)
**Priority**: Low
**Timeout**: 1 hour
**Retries**: 2 (1 hour delay each)

**Purpose**: Analyze repository structure and documentation organization

**What It Does**:
1. Analyzes documentation structure in `/docs`
2. Scans codebase structure
3. Generates repository status report
4. Provides findings about organization, potential issues, recommendations

**Agent**: Admin Agent
**Task Type**: System maintenance
**Execution Time**: Estimated 15-30 minutes

---

### 3. Daily Health Check (Every Day 3 AM UTC)
**Schedule**: `0 3 * * *` (Daily at 3 AM)
**Priority**: Normal
**Timeout**: 30 minutes
**Retries**: 2 (30 minutes delay each)

**Purpose**: System health monitoring with agent analysis

**What It Does**:
1. Calls `get_system_stats` (include_details=True) for real-time metrics
2. Calls `recall_agent_memory` (category='health_checks', limit=5) for trend analysis
3. Analyzes current metrics vs historical data
4. Identifies performance improvements/regressions, patterns, anomalies
5. Determines health status (EXCELLENT/GOOD/FAIR/DEGRADED/CRITICAL)
6. Calls `save_agent_memory` to store health check
7. Provides summary report with recommendations

**Agent**: Admin Agent
**Task Type**: System self-test
**Execution Time**: Estimated 5-10 minutes

---

### 4. Daily AI Research (Every Day 4 AM UTC)
**Schedule**: `0 4 * * *` (Daily at 4 AM)
**Priority**: Low
**Timeout**: 30 minutes
**Retries**: 2 (30 minutes delay each)

**Purpose**: Continuous learning about AI ecosystem developments

**What It Does**:
1. Uses `tavily_search` to research current AI developments
2. Searches for:
   - New model releases
   - AI research breakthroughs
   - Industry trends
   - Emerging capabilities/techniques
   - Best practices
3. For each significant finding, calls `save_agent_memory`:
   - category='research' (general findings, importance 0.6-0.8)
   - category='learnings' (capability-improving insights, importance 0.7-0.9)
4. Provides brief summary with key takeaways

**Agent**: Admin Agent
**Task Type**: System self-test
**Execution Time**: Estimated 10-15 minutes

---

### 5. Memory Extraction Task (Every 15 Minutes)
**Schedule**: Interval trigger (every 15 minutes)
**Priority**: Normal
**Timeout**: 10 minutes
**Retries**: 1 (5 minutes delay)

**Purpose**: Process conversation messages for memory extraction

**What It Does**:
1. Fetches recent conversation messages (last hour)
2. Analyzes for memorable content (important facts, decisions, context)
3. Extracts memories and stores in agent memory system
4. Consolidates related memories

**Agent**: System (automated, no specific agent)
**Task Type**: System maintenance
**Execution Time**: Estimated 1-3 minutes

**Note**: This is registered at startup, not seeded in database.

---

## Startup Behavior Analysis

### What Happens on Application Launch?

#### Step 1: Scheduler Initialization
```python
# runtime/api.py:171-172
scheduler = get_unified_task_scheduler()
await scheduler.start()
```

**Actions**:
- Creates `UnifiedTaskScheduler` instance
- Loads configuration from environment (or defaults)
- Initializes APScheduler with SQLAlchemy jobstore
- Sets up async executor (max 10 concurrent jobs)
- Configures misfire handling (5-minute grace time)

#### Step 2: Register Memory Extraction Task
```python
# Registered at startup, runs every 15 minutes
register_memory_extraction_task(scheduler._get_scheduler())
```

**Actions**:
- Adds interval trigger job to APScheduler
- **First run**: 15 minutes after startup
- Recurring every 15 minutes thereafter

#### Step 3: Load Scheduled Tasks from Database
**APScheduler automatically**:
- Queries `tasks` table for `schedule IS NOT NULL`
- Finds 5 seeded tasks
- Parses cron expressions
- Calculates next run times
- **Schedules them for future execution**

#### Step 4: Scheduler Starts
**Actions**:
- Background thread/async loop starts
- Checks every 1 second (`task_poll_interval`) for due tasks
- **DOES NOT execute tasks immediately**
- Waits for scheduled times

---

### Do Tasks Run Immediately?

**❌ NO** - Tasks do NOT run on startup (by design)

**Why**:
1. **Cron expressions** define specific times (e.g., Monday 2 AM)
2. If it's not Monday 2 AM, the task waits until next Monday 2 AM
3. `scheduled_for` field is set to `datetime.now(timezone.utc)` (current time)
4. But cron trigger overrides this with next cron occurrence

**Example**:
- System starts: Saturday 5 PM UTC
- Weekly Model Sync (Monday 2 AM): Scheduled for **Monday 2 AM** (1 day, 9 hours away)
- Daily Health Check (3 AM): Scheduled for **Sunday 3 AM** (10 hours away)
- Daily AI Research (4 AM): Scheduled for **Sunday 4 AM** (11 hours away)
- Memory Extraction (every 15 min): Scheduled for **Saturday 5:15 PM** (15 minutes away)

**First task to run**: Memory extraction (15 minutes after startup)
**Next task to run**: Health check (Sunday 3 AM)

---

## System Overload Protection

### ✅ Built-In Safeguards

#### 1. Concurrency Limits
```python
max_concurrent_jobs: int = 10  # Default from config.py
async_executor_max_jobs: int = 10
```

**What this means**:
- Maximum 10 tasks can run simultaneously
- 11th task waits in queue
- Prevents CPU/memory exhaustion

#### 2. Misfire Grace Time
```python
misfire_grace_time: timedelta = timedelta(minutes=5)
```

**What this means**:
- If a task is late by >5 minutes, **skip it**
- Example: If system is down Monday 2 AM - 2:10 AM, and comes back online at 2:10 AM:
  - If scheduled for 2:00 AM, grace period expires at 2:05 AM
  - At 2:10 AM, task is >5 minutes late → **SKIPPED**
  - Next run: Monday next week
- Prevents backlog buildup after downtime

#### 3. Coalescing Policy
```python
coalesce_policy: str = "latest"
```

**What this means**:
- If multiple runs are missed (e.g., system down for 3 days)
- Only run the **most recent** missed execution
- Don't run all 3 days' worth of tasks
- Prevents catch-up storm

#### 4. Jitter
```python
enable_jitter: bool = True
max_jitter: timedelta = timedelta(seconds=5)
```

**What this means**:
- Adds random delay (0-5 seconds) to scheduled time
- If 5 tasks all scheduled for 3:00:00 AM:
  - Task 1: 3:00:02 AM
  - Task 2: 3:00:04 AM
  - Task 3: 3:00:01 AM
  - Task 4: 3:00:05 AM
  - Task 5: 3:00:03 AM
- Spreads load, prevents thundering herd

#### 5. Retry Delays
```python
default_max_retries: int = 3
default_retry_delay: timedelta = timedelta(minutes=5)
exponential_backoff: bool = True
```

**What this means**:
- Failed task waits 5 minutes before retry
- Retry 1: 5 minutes
- Retry 2: 10 minutes (exponential backoff)
- Retry 3: 20 minutes
- After 3 failures: Task marked as failed
- Prevents rapid-fire retries that overload system

#### 6. Per-Task Instance Limits
```python
max_running_jobs_per_task: int = 1
```

**What this means**:
- Only 1 instance of "Weekly Model Sync" can run at once
- If previous run is still going, next scheduled run waits
- Prevents task pileup

---

## Performance Impact Analysis

### Current Load (5 Scheduled Tasks)

| Task | Frequency | Duration | Concurrent |
|------|-----------|----------|------------|
| Model Sync | Weekly | 30-60 min | No (Monday 2 AM) |
| Codebase Analysis | Weekly | 15-30 min | No (Sunday 3 AM) |
| Health Check | Daily | 5-10 min | No (Daily 3 AM) |
| AI Research | Daily | 10-15 min | No (Daily 4 AM) |
| Memory Extraction | Every 15 min | 1-3 min | **Yes** (15-min intervals) |

**Peak Concurrent Load**: 1-2 tasks at once (memory extraction + maybe one other)

**Daily 3 AM Window** (2 tasks scheduled):
- Health Check starts: 3:00:02 AM (with jitter)
- Codebase Analysis (Sundays only): 3:00:04 AM
- Both run concurrently: Total load = 2/10 max concurrent jobs
- **No overload risk**

**Weekly Window** (Monday 2 AM):
- Model Sync (longest task: 30-60 minutes)
- Only 1 task running: Total load = 1/10 max concurrent jobs
- **No overload risk**

**Memory Extraction**:
- Runs every 15 minutes
- Duration: 1-3 minutes
- 15-minute gap between runs prevents overlap
- **No overload risk**

### Worst-Case Scenario

**System down for 7 days, comes back online**:

1. **Missed executions**:
   - Model Sync: 1 missed (1 Monday)
   - Codebase Analysis: 1 missed (1 Sunday)
   - Health Check: 7 missed (7 days)
   - AI Research: 7 missed (7 days)
   - Memory Extraction: 672 missed (7 days × 24 hours × 4 per hour)

2. **What happens with current config**:
   - **Misfire grace time (5 minutes)**: All are >5 minutes late → **ALL SKIPPED**
   - Coalescing policy: `latest` → Run only most recent missed execution
   - But all are >5 minutes late, so nothing runs
   - Next run: Next scheduled occurrence (Monday 2 AM for Model Sync, etc.)

3. **Result**: ✅ **ZERO backlog, ZERO overload**

---

## Optimizations & Improvements

### ✅ Already Optimized

1. **Concurrency limit (10)**: Good default, prevents overload
2. **Misfire handling (5 min)**: Prevents backlog after downtime
3. **Coalescing (latest)**: Prevents catch-up storms
4. **Jitter (5 sec)**: Spreads load
5. **Exponential backoff**: Prevents retry storms
6. **Per-task limits (1)**: Prevents task pileup

### 🟡 Potential Improvements

#### 1. Dynamic Concurrency Based on System Load
**Current**: Fixed max 10 concurrent jobs
**Improvement**: Adjust based on CPU/memory
```python
# modules/scheduler/config.py
adaptive_concurrency: bool = True
min_concurrent_jobs: int = 5
max_concurrent_jobs: int = 20
cpu_threshold: float = 0.8  # Scale down if >80% CPU
```

**Benefit**: Automatically scale based on system resources

#### 2. Task Priority Queuing
**Current**: FIFO execution within concurrency limit
**Improvement**: Priority queue (critical > high > normal > low)
```python
# If 10 jobs waiting, prioritize:
# 1. Critical tasks (e.g., health checks during incidents)
# 2. High priority tasks
# 3. Normal priority tasks
# 4. Low priority tasks (e.g., codebase analysis)
```

**Benefit**: Ensures critical tasks run first

#### 3. Smarter Misfire Handling
**Current**: Skip if >5 minutes late
**Improvement**: Per-task misfire policies
```python
# For critical tasks (health check):
misfire_policy: "run_immediately"  # Always run, even if late

# For low-priority tasks (codebase analysis):
misfire_policy: "skip"  # Current behavior

# For medium-priority tasks (model sync):
misfire_policy: "run_if_within_24h"  # Run if late by <24h
```

**Benefit**: Flexible handling based on task criticality

#### 4. Load Shedding During High Load
**Current**: Queue tasks if max concurrent jobs reached
**Improvement**: Drop low-priority tasks during overload
```python
# If CPU >90% or memory >85%:
# - Drop low-priority tasks
# - Delay normal-priority tasks
# - Only run high/critical-priority tasks
```

**Benefit**: Protects system during resource exhaustion

#### 5. Intelligent Scheduling Windows
**Current**: All daily tasks at 3-4 AM
**Improvement**: Spread across low-traffic hours
```python
# Daily Health Check: 3 AM
# Daily AI Research: 5 AM  # 2-hour gap
# Memory Consolidation: 6 AM  # Another 1-hour gap
```

**Benefit**: Reduces concurrent load at 3 AM

#### 6. Task Execution Budgets
**Current**: No per-task cost tracking
**Improvement**: Track LLM API costs per task
```python
# modules/models.py - Task model
execution_cost: float  # $ spent on LLM API calls
cost_budget: float  # Max $ allowed per execution

# If cost > budget: Stop execution, alert admin
```

**Benefit**: Prevents runaway costs (e.g., infinite tool calling loop)

#### 7. Graceful Degradation
**Current**: Tasks fail if LLM provider down
**Improvement**: Fallback to secondary provider
```python
# If primary provider (OpenRouter) fails:
# 1. Try secondary provider (OpenAI)
# 2. Try tertiary provider (Anthropic)
# 3. If all fail: Retry with delay
```

**Benefit**: Higher reliability

#### 8. Task Result Caching
**Current**: Every task run calls all tools from scratch
**Improvement**: Cache recent results for tools
```python
# get_system_stats result cached for 5 minutes
# If Health Check and AI Research both call it within 5 min:
# - First call: Fetch real-time stats
# - Second call: Return cached result
```

**Benefit**: Reduces redundant work, faster execution

---

## Recommendations

### Immediate Actions (v0.25.1)
✅ **No changes needed** - System is already well-protected

Current configuration is **production-ready** for:
- Up to 50 scheduled tasks
- Up to 10 concurrent executions
- Typical LLM API response times (2-10 seconds)

### Future Enhancements (v0.26.0+)

1. **Add priority queuing** (Improvement #2)
   - Ensures critical tasks run first
   - Low effort, high impact

2. **Implement per-task misfire policies** (Improvement #3)
   - More flexible than global 5-minute grace time
   - Medium effort, medium impact

3. **Add task execution budgets** (Improvement #6)
   - Prevents runaway costs
   - Critical for production with real customers
   - Medium effort, high impact

4. **Spread scheduling windows** (Improvement #5)
   - Reduces 3 AM load spike
   - Low effort, low impact (current load is fine)

### Monitoring Recommendations

**Metrics to Track**:
1. Task queue length (should stay <5)
2. Average task execution time (should be <5 minutes)
3. Task failure rate (should be <1%)
4. Concurrent job count (should stay <10)
5. Misfire count (should be <1 per day)
6. LLM API costs per task (should be <$0.50)

**Alerts to Configure**:
1. Task queue length >10 → Warning
2. Task execution time >30 minutes → Warning
3. Task failure rate >5% → Critical
4. Concurrent jobs >8 → Warning
5. LLM API costs >$5/day → Warning

---

## Conclusion

**Current State**: ✅ **EXCELLENT**

The scheduled task system is **well-architected** with:
- Built-in overload protection (concurrency limits)
- Smart misfire handling (skip late tasks)
- Load spreading (jitter)
- Retry resilience (exponential backoff)
- **NO immediate startup overload**

**Why No Overload**:
1. Tasks use **cron schedules** (weekly/daily), not immediate execution
2. **Misfire grace time** prevents backlog buildup after downtime
3. **Coalescing policy** prevents catch-up storms
4. **Max 10 concurrent jobs** limits resource usage
5. Tasks are **spread across the week** (not all at once)

**What Happens on Startup**:
- Scheduler starts
- Tasks loaded from database
- Next run times calculated
- Tasks wait for scheduled time
- **Nothing runs immediately** (by design)
- First task: Memory extraction (15 minutes after startup)

**Recommended Action**: 
- ✅ Ship as-is for MVP
- ⏳ Add priority queuing in v0.26.0
- ⏳ Add cost budgets before public launch
- ⏳ Monitor metrics after launch

**System is ready for production use!** 🚀

