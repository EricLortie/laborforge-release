# LaborForge Logging Standards

## 🎯 **Mission**

Establish comprehensive logging standards that make every aspect of LaborForge observable, debuggable, and operationally excellent. These standards ensure that developers can quickly diagnose issues, monitor system health, and maintain the multi-tenant architecture effectively.

## 📚 **Documentation Overview**

This logging standards package provides everything developers need to implement proper logging throughout the LaborForge system:

### **Core Documents**

1. **[COMPREHENSIVE_LOGGING_GUIDE.md](COMPREHENSIVE_LOGGING_GUIDE.md)**
   - Complete logging standards and best practices
   - Detailed examples for all system components
   - Context requirements and structured logging format
   - Performance and security logging guidelines

2. **[LOGGING_QUICK_REFERENCE.md](LOGGING_QUICK_REFERENCE.md)**
   - Fast-reference checklist for developers
   - Copy-paste patterns for common scenarios
   - Context requirements and structured format
   - Essential logging patterns

3. **[LOGGING_TEMPLATE.py](LOGGING_TEMPLATE.py)**
   - Complete implementation templates
   - Ready-to-use function examples
   - Copy-and-adapt patterns for all use cases

## 🚀 **Quick Start**

### **For New Functions**
```python
def your_function(param: str, ecosystem_id: int = 1):
    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # ✅ Log function entry
    logger.info("🔵 Function entry: your_function", {
        "ecosystem_id": ecosystem_id,
        "param": param,
        "function": "your_function"
    })

    try:
        # Your logic here
        result = do_something()

        # ✅ Log success
        logger.info("✅ Function completed: your_function", {
            "ecosystem_id": ecosystem_id,
            "result": result,
            "function": "your_function"
        })

        return result

    except Exception as e:
        # ✅ Log errors
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "param": param,
            "function": "your_function"
        })
        raise
```

### **For Database Operations**
```python
def update_database(data: dict, ecosystem_id: int = 1):
    logger = get_logger(__name__)

    # ✅ Log database intent
    logger.info("💾 Database operation: update_record", {
        "ecosystem_id": ecosystem_id,
        "data_keys": list(data.keys()),
        "operation": "UPDATE"
    })

    try:
        db = SessionLocal()
        # Database operations
        db.commit()

        # ✅ Log commit success
        logger.info("💾 Database commit successful", {
            "ecosystem_id": ecosystem_id
        })

        return result

    except Exception as e:
        # ✅ Log database errors
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "data": data,  # Sanitized
            "operation": "UPDATE"
        })
        raise
```

### **For API Endpoints**
```python
@router.post("/your-endpoint")
async def your_endpoint(request: Request, data: dict, ecosystem_id: int = Depends(...)):
    logger = get_logger(__name__)

    # ✅ Log API request
    logger.info("🌐 API Request: POST /your-endpoint", {
        "ecosystem_id": ecosystem_id,
        "request_size": len(str(data))
    })

    try:
        result = process_request(data)

        # ✅ Log API response
        logger.info("✅ API Response: POST /your-endpoint", {
            "ecosystem_id": ecosystem_id,
            "response_size": len(str(result))
        })

        return result

    except Exception as e:
        # ✅ Log API errors
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "endpoint": "/your-endpoint"
        })
        raise
```

## 📋 **Mandatory Requirements**

### **Every Function Must Include**
- [ ] **Entry Logging**: Function start with all parameters
- [ ] **Exit Logging**: Successful completion with results
- [ ] **Error Logging**: All exceptions with full context
- [ ] **Tenant Context**: `ecosystem_id` in all logs
- [ ] **Structured Format**: JSON-compatible structure

### **Database Operations Must Include**
- [ ] **Operation Intent**: What database operation is happening
- [ ] **Query Details**: Parameters and filters used
- [ ] **Commit Logging**: Successful transaction commits
- [ ] **Rollback Logging**: Failed transaction rollbacks
- [ ] **Connection Management**: Connection lifecycle

### **API Endpoints Must Include**
- [ ] **Request Logging**: Incoming requests with metadata
- [ ] **Response Logging**: Outgoing responses with status
- [ ] **Error Logging**: Failed requests with context
- [ ] **Performance Tracking**: Response times and metrics
- [ ] **Security Logging**: Authentication and authorization

## 🎯 **Key Standards**

### **1. Context is Mandatory**
```python
# ✅ REQUIRED for all logs
logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

# ✅ REQUIRED for user-facing operations
logger.set_user_context(user_id=str(user.id), ecosystem_id=str(ecosystem_id))

# ✅ REQUIRED for agent operations
logger.set_agent_context(agent_id=str(agent.id), conversation_id=str(conv.id))

# ✅ REQUIRED for LLM operations
logger.set_llm_context(provider=provider, model=model)
```

### **2. Structured Logging Required**
```python
# ✅ CORRECT structure
logger.info("Operation completed", {
    "ecosystem_id": ecosystem_id,
    "user_id": user_id,
    "operation": "operation_name",
    "function": "function_name",
    "result": "success",
    "metadata": {...}
})

# ❌ AVOID generic messages
logger.info("Something happened")
```

### **3. Appropriate Event Categories**
```python
from modules.logging_utils import EventCategory

# Use appropriate categories
logger.info("System operation", category=EventCategory.SYSTEM)
logger.info("API request", category=EventCategory.API)
logger.info("Database operation", category=EventCategory.DATABASE)
logger.info("Security event", category=EventCategory.SECURITY)
```

## 🛠️ **Implementation Tools**

### **Performance Logging**
```python
from modules.logging_utils import performance_logger

@performance_logger("database_query")
def query_database(user_id: int, ecosystem_id: int = 1):
    # Function implementation with automatic performance tracking
    pass
```

### **Error Categorization**
```python
from modules.logging_utils import ErrorSeverity

logger.log_error(e, {
    "ecosystem_id": ecosystem_id,
    "error_context": context
}, severity=ErrorSeverity.CRITICAL)  # or HIGH, MEDIUM, LOW
```

## 📊 **Quality Assurance**

### **Pre-Commit Checklist**
- [ ] **Entry Logging**: Every function logs its entry
- [ ] **Exit Logging**: Every function logs successful completion
- [ ] **Error Logging**: All exceptions are logged with context
- [ ] **Tenant Context**: All logs include ecosystem_id
- [ ] **Performance Tracking**: Critical paths have performance logging
- [ ] **Security Events**: Auth and authz events are logged
- [ ] **Structured Format**: All logs use structured format
- [ ] **Appropriate Categories**: Events use correct EventCategory
- [ ] **Context Completeness**: All required context fields present
- [ ] **Error Handling**: Comprehensive error handling with logging

### **Testing Logging**
```python
# Test logging calls in unit tests
def test_function_logging():
    with patch('modules.logging_utils.get_logger') as mock_logger:
        result = your_function(test_param, test_ecosystem_id)

        # Verify entry logging
        mock_logger.return_value.info.assert_called_with(
            "🔵 Function entry: your_function",
            {"ecosystem_id": test_ecosystem_id, ...}
        )

        # Verify success logging
        mock_logger.return_value.info.assert_called_with(
            "✅ Function completed: your_function",
            {"ecosystem_id": test_ecosystem_id, ...}
        )
```

## 📈 **Benefits**

### **For Developers**
- **Faster Debugging**: Comprehensive logs make issues easy to trace
- **Better Context**: Full request/response context in every log
- **Consistent Patterns**: Standardized logging across all components
- **Easy Testing**: Logging patterns that are easy to mock and test

### **For Operations**
- **System Visibility**: Complete operational picture of system behavior
- **Performance Monitoring**: Built-in performance tracking and metrics
- **Security Auditing**: Comprehensive security event logging
- **Troubleshooting**: Detailed context for issue diagnosis

### **For Business**
- **Reliability**: Robust error handling and recovery
- **Observability**: Full system visibility for stakeholders
- **Compliance**: Audit trails and security logging
- **Quality**: Consistent logging standards improve code quality

## 🎉 **Success Metrics**

When these logging standards are properly implemented, you should see:

- **100% Function Coverage**: Every function logs entry, exit, and errors
- **Complete Context**: All logs include required tenant and user context
- **Structured Data**: All logs are machine-readable and queryable
- **Performance Tracking**: Critical paths have performance logging
- **Security Coverage**: All auth/authz events are logged
- **Error Visibility**: All errors are categorized and logged with context

## 📞 **Support & Resources**

### **Documentation**
- [Comprehensive Guide](COMPREHENSIVE_LOGGING_GUIDE.md) - Full standards and examples
- [Quick Reference](LOGGING_QUICK_REFERENCE.md) - Fast lookup for developers
- [Template File](LOGGING_TEMPLATE.py) - Copy-paste examples

### **Examples**
- `modules/api/agents.py` - Agent system logging implementation
- `modules/tools/base_tool_factory.py` - Tool system logging
- `modules/providers/factory.py` - Provider system logging

### **Tools**
- Multi-tenant logger with context tracking
- Performance monitoring decorators
- Error categorization system
- Structured logging formatters

**Remember**: Good logging is not just about recording errors—it's about creating a complete operational picture of your system's behavior. Every log entry is an investment in system reliability and developer productivity!
