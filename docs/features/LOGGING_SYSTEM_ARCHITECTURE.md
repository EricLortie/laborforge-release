# Logging System Architecture

## Overview

LaborForge implements a comprehensive multi-tenant logging system with structured JSON logging, ecosystem-scoped log files, and a rich dashboard for monitoring and debugging.

## Architecture Components

### 1. Backend Logging Infrastructure

#### Structured Logging (`modules/logging_utils.py`)
- **StructuredLogger**: JSON-formatted logs with rich context
- **Performance Logger**: Tracks operation duration and success/failure
- **Log Levels**: DEBUG (10), INFO (20), WARNING (30), ERROR (40), CRITICAL (50)
- **Categories**: `conversation`, `agent`, `tool`, `llm`, `performance`, `system`
- **Severity**: `low`, `medium`, `high`, `critical`

#### Log Storage
```
logs/
  ├── app.log                          # Main application log (rotating)
  ├── ecosystems/
  │   ├── ecosystem_1.log             # Tenant-specific logs (JSON)
  │   ├── ecosystem_2.log
  │   └── context_1.json              # Detailed context for errors
  └── test_results/                    # Test execution logs
```

#### Log Rotation
- **Main log**: `RotatingFileHandler` (5 backups, 10MB each)
- **Ecosystem logs**: Append-only JSON lines
- **Context files**: JSON objects keyed by `log_id`

### 2. API Endpoints (`modules/api/logging.py`)

#### Tenant-Specific Endpoints (Multi-Tenant)

**GET `/api/logging/tenant/{ecosystem_id}/errors`**
- Returns error logs for a specific ecosystem
- Filters: `start_date`, `end_date`, `error_category`, `severity`, `limit`, `offset`
- Response includes:
  - `logs`: Array of error log entries
  - `summary`: Aggregated statistics
  - `ecosystem_name`: Name of the ecosystem
  - `total_count`: Total matching logs

**GET `/api/logging/tenant/{ecosystem_id}/errors/summary`**
- Error summary with trend analysis
- Parameters: `days` (default: 7)
- Returns: `ErrorSummary` with category/severity breakdowns

**GET `/api/logging/tenant/{ecosystem_id}/errors/{log_id}/details`**
- Detailed context for a specific error
- Returns full context from `context_{ecosystem_id}.json`

**GET `/api/logging/tenant/{ecosystem_id}/errors/trends`**
- Error trends over time
- Parameters: `days` (default: 30)
- Returns: Daily counts, hourly patterns, error type trends

**GET `/api/logging/tenant/{ecosystem_id}/errors/actionable`**
- Critical/high-severity errors requiring attention
- Filters: `critical`, `high` severity, or specific error types
- Returns: Top 50 actionable errors

#### System-Wide Endpoints

**GET `/api/logging/details/{log_id}`**
- Get detailed context for any log entry
- Returns: `LogDetailResponse` with full context

**GET `/api/logging/categories`**
- List available log categories for filtering

**GET `/api/logging/tenant/{ecosystem_id}/errors`**
- Real per-tenant error rows (replaces the removed fabricated-data
  `/stats`, `/errors/system`, `/errors/agent`, `/errors/summary` stubs)

**GET `/api/logging/tenant/{ecosystem_id}/errors/summary`**
- System vs agent error breakdown, computed from `log_entries`

#### Legacy Endpoints (Backward Compatibility)

**GET `/api/logs/entries`**
- Returns stub message directing to tenant-specific endpoints
- Kept for backward compatibility

### 3. Frontend Integration

#### API Client (`frontend/src/api/index.ts`)

```typescript
export const getLogEntries = (params?: {
  ecosystem_id?: number
  level?: string
  category?: string
  limit?: number
  offset?: number
  start_date?: string
  end_date?: string
  error_category?: string
  severity?: string
})
```

- **Tenant-aware**: If `ecosystem_id` provided, uses `/api/logging/tenant/{id}/errors`
- **Fallback**: Uses legacy `/api/logs/entries` if no ecosystem specified
- **Response transformation**: Handles both response formats

#### LoggingDashboard Component (`frontend/src/components/LoggingDashboard.tsx`)

**Features:**
- Real-time log streaming (via polling)
- Filtering by level, category, logger, event type
- Search across messages
- Error statistics (by category, status code)
- Chat session statistics (tool calls, token usage)
- Detailed log context viewer (modal)
- Export logs to JSON
- Clean logs action

**State Management:**
- `logs`: Raw log entries
- `filteredLogs`: After applying filters
- `errorStats`: Aggregated error counts
- `chatStats`: Conversation/tool statistics
- `logDetails`: Detailed context for selected log

**Context Display:**
- Conversation context (conversation_id, agent_id, user_id)
- LLM context (provider, model)
- Tool context (tool usage)
- Memory context (memory type, window size)
- Message context (user message, agent response, tokens)
- Agent context (name, persona, capabilities)
- Request context (request_id)

### 4. Logging Flow

#### 1. Log Generation
```python
from modules.logging_utils import get_logger

logger = get_logger(__name__)
logger.info(
    "Processing message",
    extra={
        "category": "conversation",
        "severity": "medium",
        "conversation_id": 123,
        "agent_id": 1,
        "ecosystem_id": 1
    }
)
```

#### 2. Log Writing
- **Main log**: All logs → `logs/app.log` (structured JSON)
- **Ecosystem log**: If `ecosystem_id` in context → `logs/ecosystems/ecosystem_{id}.log`
- **Context file**: If error with details → `logs/ecosystems/context_{id}.json`

#### 3. Log Retrieval
- **Frontend**: Calls `getLogEntries({ ecosystem_id: 1, limit: 200 })`
- **API**: Reads `logs/ecosystems/ecosystem_1.log`, parses JSON lines
- **Filtering**: Applies date, category, severity filters
- **Aggregation**: Calculates summary statistics
- **Response**: Returns logs + summary

#### 4. Log Display
- **Dashboard**: Renders logs in table with filtering
- **Detail View**: Fetches full context via `/api/logging/details/{log_id}`
- **Context Sections**: Displays conversation, LLM, tool, memory contexts

## Multi-Tenancy

### Ecosystem Isolation
- Each ecosystem has its own log file: `logs/ecosystems/ecosystem_{id}.log`
- Access control: User must be member of ecosystem to view logs
- Context files: Separate per ecosystem for detailed error context

### Access Control
```python
# Verify user has access to this ecosystem
if ecosystem_id not in [e.id for e in user.ecosystems]:
    raise HTTPException(status_code=403, detail="Access denied to this ecosystem")
```

## Log Structure

### Standard Log Entry (JSON)
```json
{
  "timestamp": "2025-10-28T00:38:07.608139",
  "level": 20,
  "message": "Request started",
  "logger": "middleware",
  "category": "system",
  "severity": "medium",
  "request_id": "dbb648e8-00d9-4658-acb9-15bf36625c1e",
  "log_id": "d92bdd0f-5ac1-44d3-bfcb-c20b26094434",
  "has_details": true,
  "tenant_isolated": false,
  "ecosystem_id": 1
}
```

### Error Log Entry (JSON)
```json
{
  "timestamp": "2025-10-28T01:42:24.881977",
  "level": 40,
  "error_type": "database_error",
  "message": "Database connection failed",
  "severity": "high",
  "log_id": "abc123",
  "ecosystem_id": 1,
  "is_retryable": true,
  "suggested_action": "Check database connection settings",
  "traceback": "Traceback (most recent call last)...",
  "context": {
    "operation": "query_execution",
    "table": "conversations"
  }
}
```

### Detailed Context (JSON)
```json
{
  "log_id": "abc123",
  "timestamp": "2025-10-28T01:42:24.881977",
  "message": "Processed message in conversation 63",
  "category": "conversation",
  "detailed_context": {
    "conversation_context": {
      "conversation_id": "63",
      "session_id": "0c87a08e-96bd-4ac6-bd03-aa0253c8f2ac",
      "agent_id": "1",
      "user_id": "1",
      "ecosystem_id": "1"
    },
    "llm_context": {
      "provider": "ollama",
      "model": "llama3.2"
    },
    "tool_context": {
      "tools_used": ["web_search"],
      "tool_success_rate": 1.0
    },
    "memory_context": {
      "memory_type": "ConversationBufferWindowMemory",
      "memory_window_size": 20,
      "loaded_message_count": 6
    },
    "performance_metrics": {
      "duration_ms": 2347.5,
      "llm_response_time": 1892.3,
      "total_tokens": 156
    }
  }
}
```

## Error Categories

### System Errors (Deterministic)
- `database_error`: Database connection/query failures
- `configuration_error`: Missing/invalid configuration
- `external_api_error`: Third-party API failures
- `file_system_error`: File I/O errors
- `validation_error`: Input validation failures

### Agent Errors (Non-Deterministic)
- `llm_error`: Model response parsing failures
- `prompt_error`: Prompt engineering issues
- `tool_error`: Tool execution failures
- `memory_error`: Memory management issues
- `reasoning_error`: Agent reasoning failures

## Performance Monitoring

### Performance Logger
```python
from modules.logging_utils import performance_logger

@performance_logger(operation_name="process_document")
async def process_document(doc_id: int):
    # ... processing logic
    pass
```

Logs:
- Operation name
- Duration (ms)
- Success/failure
- Context (ecosystem_id, agent_id, etc.)

### Metrics Tracked
- Request duration
- LLM response time
- Memory load time
- Token usage
- Tool execution time
- Database query time

## Best Practices

### 1. Always Include Context
```python
logger.info(
    "Processing message",
    extra={
        "category": "conversation",
        "severity": "medium",
        "ecosystem_id": ecosystem_id,
        "conversation_id": conversation_id,
        "agent_id": agent_id
    }
)
```

### 2. Use Appropriate Log Levels
- **DEBUG**: Detailed diagnostic information
- **INFO**: General informational messages
- **WARNING**: Warning messages (potential issues)
- **ERROR**: Error messages (operation failed)
- **CRITICAL**: Critical errors (system failure)

### 3. Categorize Logs
- `conversation`: Conversation-related events
- `agent`: Agent-specific events
- `tool`: Tool execution events
- `llm`: LLM provider events
- `performance`: Performance metrics
- `system`: System-level events

### 4. Set Severity
- `low`: Minor issues, informational
- `medium`: Standard operations, warnings
- `high`: Errors requiring attention
- `critical`: System failures, data loss

### 5. Include Log IDs for Traceability
```python
import uuid

log_id = str(uuid.uuid4())
logger.error(
    "Operation failed",
    extra={
        "log_id": log_id,
        "has_details": True,
        "ecosystem_id": ecosystem_id
    }
)

# Store detailed context
context_file = Path(f"logs/ecosystems/context_{ecosystem_id}.json")
contexts = {}
if context_file.exists():
    with open(context_file, 'r') as f:
        contexts = json.load(f)

contexts[log_id] = {
    "detailed_context": {...},
    "traceback": traceback.format_exc()
}

with open(context_file, 'w') as f:
    json.dump(contexts, f, indent=2)
```

## Troubleshooting

### No Logs Showing in Dashboard

**Symptoms:**
- Dashboard loads but shows "No logs found"
- Error: "target must be an object"

**Causes:**
1. No ecosystem selected
2. Log file doesn't exist for ecosystem
3. Incorrect API endpoint
4. Frontend calling wrong endpoint

**Solutions:**
1. Ensure ecosystem is selected in context
2. Check `logs/ecosystems/ecosystem_{id}.log` exists
3. Verify API endpoint: `/api/logging/tenant/{id}/errors`
4. Check frontend uses `ecosystem_id` parameter

### Logs Not Being Written

**Symptoms:**
- No log files created
- Empty log files

**Causes:**
1. Logger not configured with ecosystem context
2. Log directory doesn't exist
3. Permission issues

**Solutions:**
1. Include `ecosystem_id` in log context
2. Create `logs/ecosystems/` directory
3. Check file permissions

### Performance Issues

**Symptoms:**
- Slow log loading
- High memory usage

**Causes:**
1. Large log files
2. No pagination
3. No filtering

**Solutions:**
1. Implement log rotation
2. Use pagination (`limit`, `offset`)
3. Filter by date range, severity

## Future Enhancements

### Planned Features
1. **Real-time streaming**: WebSocket-based log streaming
2. **Log aggregation**: Centralized log aggregation service
3. **Alerting**: Real-time alerts for critical errors
4. **Metrics dashboard**: Grafana/Prometheus integration
5. **Log search**: Full-text search with Elasticsearch
6. **Log retention**: Automatic log archival and cleanup
7. **Log export**: Export to S3, Azure Blob, etc.
8. **Log analysis**: AI-powered log analysis and insights

### Architecture Improvements
1. **Database storage**: Move from file-based to database storage
2. **Async logging**: Non-blocking log writes
3. **Compression**: Compress old log files
4. **Partitioning**: Partition logs by date for faster queries
5. **Caching**: Cache recent logs in Redis

## Related Documentation

- **Error Handling**: `docs/features/ERROR_HANDLING.md`
- **Monitoring**: `docs/features/MONITORING.md`
- **Performance**: `docs/features/PERFORMANCE.md`
- **Multi-Tenancy**: `docs/architecture/privacy/MULTI_TENANCY.md`
- **API Reference**: `docs/architecture/modules/api/logging.md`

## Version History

- **v0.26.10** (2025-10-28): Fixed "target must be an object" error, implemented tenant-specific logging
- **v0.26.0** (2025-08-08): Enhanced logging with system vs agent error distinction
- **v0.25.0** (2025-07-30): Added detailed context logging
- **v0.24.0** (2025-07-15): Implemented multi-tenant logging
- **v0.23.0** (2025-07-01): Initial logging system with structured JSON logs

