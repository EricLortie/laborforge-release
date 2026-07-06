# Error Patterns

## Error Classification, Handling, and Recovery

**Version**: 1.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

The platform classifies errors by category, severity, and type (system vs agent). This enables appropriate retry strategies, logging, and user feedback. Understanding these patterns is essential for debugging and monitoring.

---

## Error Categories

| Category | HTTP Status | Retryable | Description |
|----------|-------------|-----------|-------------|
| `NETWORK` | 503 | Yes | Connection failures, DNS errors |
| `TIMEOUT` | 408 | Yes | Request exceeded time limit |
| `RATE_LIMIT` | 429 | Yes | Provider rate limit hit |
| `PROVIDER` | 500 | Yes | Provider returned error |
| `PARSING` | 500 | Yes (1x) | Response parsing failed |
| `AUTHENTICATION` | 401 | No | Invalid/expired credentials |
| `VALIDATION` | 400 | No | Request validation failed |
| `QUOTA_EXCEEDED` | 402 | No | Usage quota exhausted |
| `MODEL_NOT_FOUND` | 404 | No | Requested model doesn't exist |
| `INVALID_REQUEST` | 400 | No | Malformed request |
| `UNKNOWN` | 500 | Yes (1x) | Unclassified error |

---

## Error Types

### System Errors

Deterministic code issues that indicate bugs or infrastructure problems:

- Database connection failures
- Invalid configuration
- File system errors
- Missing dependencies
- Code exceptions

**Characteristics**:
- Same input always produces same error
- Requires code or config fix
- Should not retry indefinitely

### Agent Errors

Non-deterministic issues related to AI/LLM behavior:

- Model refusing request (content policy)
- Malformed model output
- Context window exceeded
- Tool call failures
- Prompt engineering issues

**Characteristics**:
- Same input may succeed on retry
- May require prompt adjustment
- Often benefits from retry

---

## Retry Strategies

### By Category

| Category | Max Retries | Base Delay | Max Delay | Backoff |
|----------|-------------|------------|-----------|---------|
| `NETWORK` | 3 | 1s | 30s | 2x |
| `RATE_LIMIT` | 5 | 5s | 300s | 2x |
| `TIMEOUT` | 2 | 2s | 10s | 1.5x |
| `PROVIDER` | 2 | 3s | 15s | 1.5x |
| `PARSING` | 1 | 1s | 5s | 1x |
| `UNKNOWN` | 1 | 1s | 5s | 1x |
| `AUTHENTICATION` | 0 | - | - | - |
| `VALIDATION` | 0 | - | - | - |
| `QUOTA_EXCEEDED` | 0 | - | - | - |

### Retry-After Header

Rate limit responses may include `Retry-After`:

```python
if error.retry_after:
    time.sleep(error.retry_after)
else:
    time.sleep(base_delay * (backoff ** attempt))
```

---

## Common Exception Classes

### Provider Errors

| Exception | Module | Use Case |
|-----------|--------|----------|
| `LLMTransientError` | providers | Retryable LLM errors |
| `LLMPermanentError` | providers | Non-retryable LLM errors |
| `CredentialExpiredError` | credential_service | API key needs rotation |
| `CredentialNotFoundError` | credential_service | No credential configured |

### Federation Errors

| Exception | Use Case |
|-----------|----------|
| `FederationError` | General federation failure |
| `FederationAuthError` | Peer authentication failed |

### MCP Errors

| Exception | Use Case |
|-----------|----------|
| `ToolSchemaValidationError` | Tool input validation failed |
| `PermissionCheckError` | Agent lacks tool permission |
| `ContextInvariantError` | Context requirements not met |
| `ManagerNotReadyError` | MCP manager not initialized |

### Registry Errors

| Exception | Use Case |
|-----------|----------|
| `RegistryNotFoundError` | Registry doesn't exist |
| `RegistryNotEnabledError` | Registry is disabled |
| `RegistryConnectionError` | Can't reach registry |
| `RegistryAuthenticationError` | Registry auth failed |
| `RegistryRateLimitError` | Registry rate limited |
| `SkillNotFoundError` | Skill doesn't exist in registry |

### Sub-Agent Errors

| Exception | Use Case |
|-----------|----------|
| `SubAgentNotFoundError` | Referenced agent doesn't exist |
| `SubAgentPermissionError` | Caller can't invoke agent |
| `SubAgentRecursionError` | Recursive call detected |
| `SubAgentExecutionError` | Agent execution failed |

---

## Error Severity Levels

| Level | Impact | Example |
|-------|--------|---------|
| `LOW` | Single operation affected | Parsing failure on one response |
| `MEDIUM` | Feature degraded | Provider rate limited |
| `HIGH` | Service significantly impacted | Database connection pool exhausted |
| `CRITICAL` | Platform-wide impact | All providers failing |

---

## LLM Error Classification

The graph executor classifies provider errors:

```python
def _classify_provider_error(error: Exception) -> tuple:
    """Returns (is_retryable, should_record_failure)"""

    error_str = str(error).lower()

    # Rate limits - retryable, don't count as failure
    if "rate limit" in error_str or "429" in error_str:
        return (True, False)

    # Auth failures - not retryable, record failure
    if "401" in error_str or "403" in error_str or "authentication" in error_str:
        return (False, True)

    # Server errors - retryable, record if persistent
    if "500" in error_str or "502" in error_str or "503" in error_str:
        return (True, True)

    # Default: not retryable, record failure
    return (False, True)
```

---

## Circuit Breaker Integration

When errors exceed thresholds, circuit breakers activate:

### Provider Level

| Error Type | Circuit Action |
|------------|----------------|
| Auth failure (401/403) | Immediate open, manual fix required |
| Rate limit (429) | Open with retry-after timer |
| Server errors (500+) | Open after 3 consecutive failures |

### Entity Level

| Threshold | Action |
|-----------|--------|
| 25% error rate | `degraded` state, monitoring active |
| 50% error rate | `disabled` state, entity offline |

---

## HTTP Status Code Mapping

```python
CATEGORY_STATUS_MAP = {
    ErrorCategory.AUTHENTICATION: 401,
    ErrorCategory.VALIDATION: 400,
    ErrorCategory.INVALID_REQUEST: 400,
    ErrorCategory.QUOTA_EXCEEDED: 402,
    ErrorCategory.MODEL_NOT_FOUND: 404,
    ErrorCategory.TIMEOUT: 408,
    ErrorCategory.RATE_LIMIT: 429,
    ErrorCategory.NETWORK: 503,
    ErrorCategory.PROVIDER: 500,
    ErrorCategory.PARSING: 500,
    ErrorCategory.UNKNOWN: 500,
}
```

---

## Logging Error Context

Structured logging includes error context:

```python
logger.error(
    "llm.provider_error",
    {
        "provider": "openai",
        "model": "gpt-4o",
        "error_category": ErrorCategory.RATE_LIMIT.value,
        "error_type": ErrorType.AGENT.value,
        "status_code": 429,
        "retry_after": 60,
        "ecosystem_id": 3,
        "agent_id": 42,
        "conversation_id": 123,
    },
    user_id=str(user.id) if user else None,
    ecosystem_id=str(ecosystem_id),
)
```

---

## Debugging Errors

### Check Recent Errors

```sql
SELECT category, message, created_at, metadata
FROM log_entries
WHERE level = 'error'
  AND ecosystem_id = [ECOSYSTEM_ID]
ORDER BY created_at DESC
LIMIT 20;
```

### Find Error Patterns

```sql
SELECT category, COUNT(*) as count
FROM log_entries
WHERE level = 'error'
  AND created_at > NOW() - INTERVAL '1 hour'
GROUP BY category
ORDER BY count DESC;
```

### Check Circuit Breakers

```python
from modules.services.provider_health_service import ProviderHealthService

service = ProviderHealthService()
for provider in ["openai", "anthropic", "openrouter"]:
    state = service.get_circuit_state(provider)
    print(f"{provider}: {state}")
```

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/error_handler.py` | Error categories, severity, retry strategies |
| `modules/registries/errors.py` | Registry-specific exceptions |
| `modules/conversations/sub_agent_executor.py` | Sub-agent exceptions |
| `modules/mcp/tool_execution.py` | MCP tool exceptions |
| `modules/conversations/graph_executor.py` | LLM error classification |

---

## Best Practices

1. **Classify before retry** - Check if error is retryable before attempting
2. **Use appropriate backoff** - Exponential for rate limits, fixed for transient
3. **Record for circuit breaker** - Track failures for health monitoring
4. **Include context** - Log ecosystem_id, agent_id, conversation_id
5. **Distinguish system vs agent** - Different handling for deterministic vs non-deterministic
