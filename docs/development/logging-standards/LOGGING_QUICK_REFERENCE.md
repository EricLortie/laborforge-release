# Logging Quick Reference

## 🚀 **Essential Logging Checklist**

### **For Every Function**
```python
def my_function(param1: str, ecosystem_id: int = 1):
    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # ✅ ENTRY LOGGING
    logger.info("🔵 Function entry: my_function", {
        "ecosystem_id": ecosystem_id,
        "param1": param1,
        "function": "my_function"
    })

    try:
        # Function logic
        result = do_something()

        # ✅ SUCCESS LOGGING
        logger.info("✅ Function completed: my_function", {
            "ecosystem_id": ecosystem_id,
            "result_size": len(str(result)),
            "function": "my_function"
        })

        return result

    except Exception as e:
        # ✅ ERROR LOGGING
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "param1": param1,
            "function": "my_function"
        })
        raise
```

### **For Database Operations**
```python
def update_database_record(record_id: int, data: dict, ecosystem_id: int = 1):
    # ✅ DATABASE INTENT
    logger.info("💾 Database operation: update_record", {
        "ecosystem_id": ecosystem_id,
        "record_id": record_id,
        "data_keys": list(data.keys()),
        "operation": "UPDATE"
    })

    try:
        db = SessionLocal()

        # ✅ QUERY LOGGING
        logger.debug("🔍 Executing database query", {
            "ecosystem_id": ecosystem_id,
            "query_type": "UPDATE",
            "table": "my_table"
        })

        # Database operations
        record = db.query(MyModel).filter_by(id=record_id).first()
        record.update(data)
        db.commit()

        # ✅ COMMIT LOGGING
        logger.info("💾 Database commit successful", {
            "ecosystem_id": ecosystem_id,
            "record_id": record_id,
            "commit_success": True
        })

        return record

    except Exception as e:
        # ✅ DATABASE ERROR
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "record_id": record_id,
            "data": data,  # Sanitized
            "operation": "UPDATE"
        })
        db.rollback()
        raise
```

### **For API Endpoints**
```python
@router.post("/api/my-endpoint")
async def my_endpoint(request: Request, data: dict, ecosystem_id: int = Depends(get_current_ecosystem_id)):
    logger = get_logger(__name__)

    # ✅ API REQUEST
    logger.info("🌐 API Request: POST /api/my-endpoint", {
        "ecosystem_id": ecosystem_id,
        "request_size": len(str(data)),
        "endpoint": "/api/my-endpoint",
        "method": "POST"
    })

    try:
        # Process request
        result = process_request(data, ecosystem_id)

        # ✅ API RESPONSE
        logger.info("✅ API Response: POST /api/my-endpoint", {
            "ecosystem_id": ecosystem_id,
            "response_size": len(str(result)),
            "status_code": 200
        })

        return result

    except Exception as e:
        # ✅ API ERROR
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "endpoint": "/api/my-endpoint",
            "method": "POST"
        })
        raise HTTPException(status_code=500)
```

## 📋 **Context Requirements**

### **Mandatory Context Fields**
```python
# ✅ TENANT CONTEXT (Always required)
logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

# ✅ USER CONTEXT (For user-facing operations)
logger.set_user_context(user_id=str(user.id), ecosystem_id=str(ecosystem_id))

# ✅ AGENT CONTEXT (For agent operations)
logger.set_agent_context(
    agent_id=str(agent.id),
    conversation_id=str(conversation.id)
)

# ✅ LLM CONTEXT (For provider operations)
logger.set_llm_context(provider=provider, model=model)
```

### **Structured Log Format**
```python
# ✅ CONSISTENT STRUCTURE
logger.info("Operation completed", {
    "ecosystem_id": ecosystem_id,      # Always include
    "user_id": user_id,               # When applicable
    "operation": "operation_name",    # What happened
    "function": "function_name",       # Where it happened
    "result": "success/failure",      # Outcome
    "metadata": {...}                 # Additional context
})
```

## 🎯 **Event Categories**

### **Use Appropriate Categories**
```python
from modules.logging_utils import EventCategory

# ✅ SYSTEM EVENTS
logger.info("System operation", category=EventCategory.SYSTEM)

# ✅ API EVENTS
logger.info("API request", category=EventCategory.API)

# ✅ DATABASE EVENTS
logger.info("Database operation", category=EventCategory.DATABASE)

# ✅ AGENT EVENTS
logger.info("Agent action", category=EventCategory.AGENT)

# ✅ TOOL EVENTS
logger.info("Tool operation", category=EventCategory.TOOL)

# ✅ LLM EVENTS
logger.info("LLM interaction", category=EventCategory.LLM)

# ✅ SECURITY EVENTS
logger.warning("Security event", category=EventCategory.SECURITY)

# ✅ PERFORMANCE EVENTS
logger.info("Performance metric", category=EventCategory.PERFORMANCE)
```

## ⚡ **Performance Logging**

### **Function Performance**
```python
from modules.logging_utils import performance_logger

@performance_logger("database_query")
def query_database(user_id: int, ecosystem_id: int = 1):
    # Function implementation
    pass

# ✅ Manual performance logging
logger.info("⚡ Performance metric", {
    "ecosystem_id": ecosystem_id,
    "operation": "database_query",
    "duration_ms": execution_time,
    "performance_category": "database"
}, category=EventCategory.PERFORMANCE)
```

## 🔒 **Security Logging**

### **Authentication & Authorization**
```python
# ✅ LOGIN ATTEMPTS
logger.info("🔐 Login attempt", {
    "user_id": user_id,
    "success": True/False,
    "ip_address": request.client.host,
    "user_agent": request.headers.get("user-agent")
}, category=EventCategory.SECURITY)

# ✅ PERMISSION CHECKS
logger.info("🔒 Permission check", {
    "user_id": user_id,
    "resource": "sensitive_data",
    "action": "read",
    "granted": True/False
}, category=EventCategory.SECURITY)

# ✅ SUSPICIOUS ACTIVITY
logger.warning("🚨 Suspicious activity", {
    "user_id": user_id,
    "activity_type": "multiple_failed_logins",
    "ip_address": request.client.host
}, category=EventCategory.SECURITY)
```

## 📊 **Error Logging Standards**

### **Comprehensive Error Context**
```python
try:
    # Some operation
    result = risky_operation()
except Exception as e:
    # ✅ DETAILED ERROR LOGGING
    logger.log_error(e, {
        "ecosystem_id": ecosystem_id,
        "user_id": user_id,
        "operation": "risky_operation",
        "error_stage": "data_processing",
        "input_data": input_data,  # Sanitized
        "error_context": {
            "function": "process_data",
            "line": 123,
            "attempts": 3
        }
    })
    raise
```

### **Error Categorization**
```python
from modules.logging_utils import ErrorSeverity

# ✅ APPROPRIATE SEVERITY
logger.log_error(e, severity=ErrorSeverity.CRITICAL)  # System-breaking
logger.log_error(e, severity=ErrorSeverity.HIGH)      # Important but recoverable
logger.log_error(e, severity=ErrorSeverity.MEDIUM)    # Expected with retry logic
logger.log_error(e, severity=ErrorSeverity.LOW)       # Minor issues
```

## 🛠️ **Debugging Patterns**

### **Step-by-Step Debugging**
```python
def complex_function(data: dict, ecosystem_id: int = 1):
    logger.info("🔍 Step 1: Data validation", {
        "ecosystem_id": ecosystem_id,
        "data_size": len(str(data))
    })

    # Step 1: Validate data
    validation_result = validate_data(data)
    logger.debug("🔍 Step 1 result", {
        "validation_success": validation_result.success,
        "validation_errors": validation_result.errors
    })

    logger.info("🔍 Step 2: Data processing", {
        "ecosystem_id": ecosystem_id,
        "data_size": len(str(data))
    })

    # Step 2: Process data
    processed_data = process_data(data)
    logger.debug("🔍 Step 2 result", {
        "processed_data_size": len(str(processed_data))
    })

    logger.info("🔍 Step 3: Result formatting", {
        "ecosystem_id": ecosystem_id
    })

    # Step 3: Format result
    result = format_result(processed_data)
    logger.debug("🔍 Step 3 result", {
        "result_size": len(str(result))
    })

    return result
```

### **Conditional Debugging**
```python
# ✅ DEBUG MODE LOGGING
if os.getenv("DEBUG_MODE") == "true":
    logger.debug("🔍 Detailed debug info", {
        "ecosystem_id": ecosystem_id,
        "internal_state": internal_state,
        "debug_context": debug_context
    })

# ✅ DEVELOPMENT ENVIRONMENT LOGGING
if os.getenv("ENVIRONMENT") == "development":
    logger.info("🔍 Development mode logging", {
        "ecosystem_id": ecosystem_id,
        "development_context": context
    })
```

## 📈 **Monitoring & Analytics**

### **Business Metrics**
```python
# ✅ BUSINESS EVENT LOGGING
logger.info("📊 Business event: user_action", {
    "ecosystem_id": ecosystem_id,
    "user_id": user_id,
    "action_type": "data_export",
    "business_value": "high",
    "feature_used": "export_functionality"
}, category=EventCategory.BUSINESS)

# ✅ FEATURE USAGE TRACKING
logger.info("📊 Feature usage: advanced_search", {
    "ecosystem_id": ecosystem_id,
    "user_id": user_id,
    "search_complexity": "advanced",
    "filters_used": 5,
    "results_returned": 150
}, category=EventCategory.ANALYTICS)
```

## 🏁 **Summary Checklist**

### **Before Committing Code**
- [ ] **Entry Logging**: Every function logs its entry
- [ ] **Exit Logging**: Every function logs successful completion
- [ ] **Error Logging**: All exceptions are logged with context
- [ ] **Tenant Context**: All logs include ecosystem_id
- [ ] **Performance Logging**: Critical paths have performance tracking
- [ ] **Security Logging**: Auth and authz events are logged
- [ ] **Structured Format**: All logs use structured format
- [ ] **Appropriate Categories**: Events use correct EventCategory
- [ ] **Context Completeness**: All required context fields present
- [ ] **Error Handling**: Comprehensive error handling with logging

### **Quick Log Patterns**
```python
# ✅ STANDARD FUNCTION LOGGING
logger.info("🔵 Function entry", context)
# ... function logic ...
logger.info("✅ Function success", context)
# ... error handling ...
logger.log_error(e, context)

# ✅ DATABASE LOGGING
logger.info("💾 Database operation", context)
logger.info("💾 Database commit", context)

# ✅ API LOGGING
logger.info("🌐 API request", context)
logger.info("✅ API response", context)

# ✅ ERROR LOGGING
logger.log_error(e, context, category=EventCategory.SYSTEM)
```

**Remember**: Good logging makes debugging easy and operations smooth. Every log entry is an investment in system reliability and developer productivity!
