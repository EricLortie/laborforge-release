# Security Quick Reference Guide

**For Developers**: How to use the security modules in your code

---

## Import Statement

```python
from modules.security import (
    # Sanitization
    sanitize_for_logging,
    sanitize_dict,
    sanitize_exception,
    sanitize_url,
    # Validation
    validate_ecosystem_id,
    validate_path_safe,
    validate_enum_value,
    validate_date_param,
    validate_integer_range,
)
```

---

## Common Use Cases

### 1. Logging with Sensitive Data

**❌ DON'T**:
```python
logger.info(f"User {username} logged in with password {password}")
logger.error(f"API key invalid: {api_key}")
```

**✅ DO**:
```python
from modules.security import sanitize_for_logging

logger.info(sanitize_for_logging(f"User {username} logged in with password {password}"))
# Result: "User john logged in with password ***REDACTED***"

logger.error(sanitize_for_logging(f"API key invalid: {api_key}"))
# Result: "API key invalid: ***REDACTED***"
```

### 2. API Responses with User Data

**❌ DON'T**:
```python
return {"user": user_dict}  # May contain password, api_key, etc.
```

**✅ DO**:
```python
from modules.security import sanitize_dict

return {"user": sanitize_dict(user_dict)}
# Automatically redacts: password, api_key, token, secret, etc.
```

### 3. Validating Ecosystem/Agent IDs

**❌ DON'T**:
```python
@router.get("/agents/{agent_id}")
async def get_agent(agent_id: int):
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
```

**✅ DO**:
```python
from modules.security import validate_integer_range

@router.get("/agents/{agent_id}")
async def get_agent(agent_id: int):
    agent_id = validate_integer_range(agent_id, 1, 2147483647, "agent_id")
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
```

### 4. File Operations

**❌ DON'T**:
```python
file_path = f"data/uploads/{user_filename}"
with open(file_path, 'r') as f:
    content = f.read()
```

**✅ DO**:
```python
from modules.security import validate_path_safe, sanitize_filename

safe_filename = sanitize_filename(user_filename)
file_path = validate_path_safe(
    Path("data/uploads") / safe_filename,
    Path("data/uploads")
)
with open(file_path, 'r') as f:
    content = f.read()
```

### 5. Query Parameters

**❌ DON'T**:
```python
@router.get("/logs")
async def get_logs(severity: Optional[str] = None):
    if severity:
        logs = logs.filter(severity=severity)  # SQL injection risk!
```

**✅ DO**:
```python
from modules.security import validate_enum_value

ALLOWED_SEVERITIES = ['low', 'medium', 'high', 'critical']

@router.get("/logs")
async def get_logs(severity: Optional[str] = None):
    if severity:
        severity = validate_enum_value(severity, ALLOWED_SEVERITIES, "severity")
        logs = logs.filter(severity=severity)
```

### 6. Error Handling

**❌ DON'T**:
```python
except Exception as e:
    return {"error": str(e)}  # May expose sensitive data!
```

**✅ DO**:
```python
from modules.security import sanitize_exception, get_safe_error_message

except Exception as e:
    # Log full error (sanitized)
    logger.error("Operation failed", extra=sanitize_exception(e, include_traceback=True))
    
    # Return safe message to user
    return {"error": get_safe_error_message(e, "Operation failed. Please try again.")}
```

---

## Cheat Sheet

| Task | Function | Example |
|------|----------|---------|
| Sanitize log message | `sanitize_for_logging(msg)` | `logger.info(sanitize_for_logging(msg))` |
| Sanitize dict/JSON | `sanitize_dict(data)` | `return sanitize_dict(user_data)` |
| Sanitize exception | `sanitize_exception(e)` | `logger.error("Error", extra=sanitize_exception(e))` |
| Sanitize URL | `sanitize_url(url)` | `logger.info(f"Calling {sanitize_url(url)}")` |
| Validate ecosystem ID | `validate_ecosystem_id(id)` | `id = validate_ecosystem_id(ecosystem_id)` |
| Validate file path | `validate_path_safe(path, allowed_dir)` | `path = validate_path_safe(file_path, "data/uploads")` |
| Validate enum | `validate_enum_value(val, allowed, name)` | `severity = validate_enum_value(severity, SEVERITIES, "severity")` |
| Validate date | `validate_date_param(date, name)` | `start = validate_date_param(start_date, "start_date")` |
| Validate int range | `validate_integer_range(val, min, max, name)` | `limit = validate_integer_range(limit, 1, 1000, "limit")` |
| Sanitize filename | `sanitize_filename(name)` | `safe_name = sanitize_filename(user_filename)` |

---

## When to Use Each Function

### Sanitization (Output)

Use **before** sending data to:
- Logs
- API responses
- Error messages
- External systems

### Validation (Input)

Use **after** receiving data from:
- URL parameters
- Query parameters
- Request body
- File uploads
- User input

---

## Security Checklist for New Endpoints

- [ ] Validate all input parameters
- [ ] Sanitize all log messages
- [ ] Sanitize API responses
- [ ] Use parameterized queries (never string concatenation)
- [ ] Validate file paths before file operations
- [ ] Check user permissions
- [ ] Log security events (failed auth, invalid input, etc.)
- [ ] Return safe error messages to users
- [ ] Use HTTPS only
- [ ] Implement rate limiting (for public endpoints)

---

## Examples from Codebase

### Logging API (`modules/api/logging.py`)

```python
@router.get("/tenant/{ecosystem_id}/errors")
async def get_tenant_errors(
    ecosystem_id: int,
    error_category: Optional[str] = None,
    severity: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    ...
):
    # Validate all inputs
    ecosystem_id = validate_ecosystem_id(ecosystem_id)
    if error_category:
        error_category = validate_enum_value(error_category, ALLOWED_ERROR_CATEGORIES, "error_category")
    if severity:
        severity = validate_enum_value(severity, ALLOWED_SEVERITIES, "severity")
    limit = validate_integer_range(limit, 1, 1000, "limit")
    offset = validate_integer_range(offset, 0, 1000000, "offset")
    
    # Validate path
    log_file = validate_path_safe(
        Path("logs") / "ecosystems" / f"ecosystem_{ecosystem_id}.log",
        Path("logs") / "ecosystems"
    )
    
    # Sanitize response
    for log_entry in logs:
        log_entry = sanitize_dict(log_entry, SanitizationContext.LOGGING)
    
    return logs
```

---

## Testing Your Code

### Unit Test Example

```python
from modules.security import sanitize_for_logging, validate_ecosystem_id
import pytest

def test_sanitize_api_key():
    message = "Failed with API key: AKIA1234567890ABCDEF"
    result = sanitize_for_logging(message)
    assert "AKIA***REDACTED***" in result
    assert "1234567890ABCDEF" not in result

def test_validate_ecosystem_id_valid():
    assert validate_ecosystem_id(1) == 1
    assert validate_ecosystem_id(100) == 100

def test_validate_ecosystem_id_invalid():
    with pytest.raises(HTTPException):
        validate_ecosystem_id(-1)
    with pytest.raises(HTTPException):
        validate_ecosystem_id("../../../etc/passwd")
```

---

## Common Mistakes

### ❌ Mistake 1: Logging User Input Directly

```python
logger.info(f"User search query: {user_query}")
# If user_query = "password=secret123", it gets logged!
```

**✅ Fix**:
```python
logger.info(f"User search query: {sanitize_for_logging(user_query)}")
```

### ❌ Mistake 2: Returning Raw Database Objects

```python
return {"user": user.to_dict()}
# May contain password_hash, api_key, etc.
```

**✅ Fix**:
```python
return {"user": sanitize_dict(user.to_dict())}
```

### ❌ Mistake 3: Not Validating IDs

```python
agent = db.query(Agent).filter(Agent.id == agent_id).first()
# agent_id could be "../../../etc/passwd"!
```

**✅ Fix**:
```python
agent_id = validate_integer_range(agent_id, 1, 2147483647, "agent_id")
agent = db.query(Agent).filter(Agent.id == agent_id).first()
```

### ❌ Mistake 4: Exposing Technical Errors

```python
except Exception as e:
    return {"error": str(e)}
# May expose: "Database password incorrect: secret123"
```

**✅ Fix**:
```python
except Exception as e:
    logger.error("Operation failed", extra=sanitize_exception(e))
    return {"error": get_safe_error_message(e, "Operation failed")}
```

---

## Performance Tips

1. **Sanitize once, not multiple times**:
   ```python
   # ❌ Inefficient
   logger.info(sanitize_for_logging(msg))
   logger.debug(sanitize_for_logging(msg))
   
   # ✅ Efficient
   safe_msg = sanitize_for_logging(msg)
   logger.info(safe_msg)
   logger.debug(safe_msg)
   ```

2. **Validate at API boundary, not in business logic**:
   ```python
   # ✅ Validate once at endpoint
   @router.get("/agents/{agent_id}")
   async def get_agent(agent_id: int):
       agent_id = validate_integer_range(agent_id, 1, 2147483647, "agent_id")
       return get_agent_logic(agent_id)  # No need to validate again
   
   def get_agent_logic(agent_id: int):
       # Business logic - assume agent_id is valid
       ...
   ```

3. **Use context-aware sanitization**:
   ```python
   # For logs (more aggressive)
   sanitize_dict(data, SanitizationContext.LOGGING)
   
   # For API responses (less aggressive, keeps more data)
   sanitize_dict(data, SanitizationContext.API_RESPONSE)
   
   # For audit logs (keeps even more data)
   sanitize_dict(data, SanitizationContext.AUDIT_LOG)
   ```

---

## Questions?

See full documentation:
- `docs/security/LOGGING_SECURITY_FIXES_SUMMARY.md` - Complete implementation details
- `docs/security/LOGGING_SECURITY_AUDIT.md` - Security audit and recommendations
- `modules/security/sanitization.py` - Sanitization module source
- `modules/security/validation.py` - Validation module source

---

**Remember**: Security is not optional. Always sanitize outputs and validate inputs!

