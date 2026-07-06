# Comprehensive Logging Standards Guide

## Overview

This guide establishes mandatory logging standards for all LaborForge development. Building upon the existing multi-tenant logging architecture, these standards ensure comprehensive observability, debugging capabilities, and operational excellence across all components.

## 🎯 **Core Principles**

### **1. Log Everything That Matters**
- **User Actions**: Every user interaction with significant business impact
- **System Events**: All state changes, configuration updates, and lifecycle events
- **Errors & Exceptions**: All failures with full context and categorization
- **Performance Metrics**: Response times, resource usage, and throughput
- **Business Logic**: Key decision points and data transformations

### **2. Context is King**
Every log entry must include:
- **Tenant Context**: `ecosystem_id`, `ecosystem_name`, `tenant_id`
- **User Context**: `user_id`, `session_id`
- **Request Context**: `request_id`, `correlation_id`
- **Component Context**: `agent_id`, `conversation_id`, `tool_name`
- **Technical Context**: `provider`, `model`, `function_name`

### **3. Structured Logging Required**
All logs must use structured format with:
- **Consistent Fields**: Standardized field names and data types
- **Machine-Readable**: JSON-compatible structure
- **Queryable**: Fields that support efficient searching and filtering
- **Hierarchical**: Nested objects for complex context

## 📋 **Mandatory Logging Standards**

### **1. Function Entry/Exit Logging**

#### **All Functions Must Log Entry**
```python
def process_user_request(user_id: int, request_data: dict, ecosystem_id: int = 1):
    """Process user request with comprehensive logging."""

    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # MANDATORY: Log function entry
    logger.info("🔵 Function entry: process_user_request", {
        "user_id": user_id,
        "ecosystem_id": ecosystem_id,
        "request_data_keys": list(request_data.keys()),
        "request_data_size": len(str(request_data)),
        "function": "process_user_request",
        "operation": "user_request_processing"
    }, category=EventCategory.SYSTEM)

    try:
        # Function logic here

        # MANDATORY: Log successful completion
        logger.info("✅ Function completed: process_user_request", {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "processing_time_ms": processing_time,
            "result_size": len(str(result)),
            "success": True,
            "function": "process_user_request",
            "operation": "user_request_processing"
        }, category=EventCategory.SYSTEM)

        return result

    except Exception as e:
        # MANDATORY: Log failure with full context
        logger.log_error(e, {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "request_data": request_data,  # Sanitized
            "error_stage": "request_processing",
            "function": "process_user_request",
            "operation": "user_request_processing"
        }, category=EventCategory.SYSTEM)
        raise
```

#### **Async Functions**
```python
async def async_data_processor(data: dict, ecosystem_id: int = 1):
    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # MANDATORY: Log async function entry
    logger.info("🔄 Async function start: async_data_processor", {
        "ecosystem_id": ecosystem_id,
        "data_type": type(data).__name__,
        "data_size": len(str(data)),
        "is_async": True,
        "function": "async_data_processor",
        "operation": "async_data_processing"
    }, category=EventCategory.SYSTEM)

    try:
        # Async operations
        result = await some_async_operation()

        # MANDATORY: Log async completion
        logger.info("✅ Async function completed: async_data_processor", {
            "ecosystem_id": ecosystem_id,
            "result_type": type(result).__name__,
            "success": True,
            "function": "async_data_processor",
            "operation": "async_data_processing"
        }, category=EventCategory.SYSTEM)

        return result

    except Exception as e:
        # MANDATORY: Log async failure
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "data": data,  # Sanitized
            "async_operation": "some_async_operation",
            "function": "async_data_processor",
            "operation": "async_data_processing"
        }, category=EventCategory.SYSTEM)
        raise
```

### **2. Database Operations Logging**

#### **All Database Operations**
```python
def update_user_preferences(user_id: int, preferences: dict, ecosystem_id: int = 1):
    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # MANDATORY: Log database operation intent
    logger.info("💾 Database operation: update_user_preferences", {
        "user_id": user_id,
        "ecosystem_id": ecosystem_id,
        "preference_keys": list(preferences.keys()),
        "operation_type": "UPDATE",
        "table": "user_preferences",
        "function": "update_user_preferences"
    }, category=EventCategory.DATABASE)

    try:
        # Database operation
        db = SessionLocal()
        user_pref = db.query(UserPreferences).filter_by(
            user_id=user_id,
            ecosystem_id=ecosystem_id
        ).first()

        if user_pref:
            # Update existing
            logger.debug("📝 Updating existing user preferences", {
                "user_id": user_id,
                "ecosystem_id": ecosystem_id,
                "existing_keys": list(user_pref.preferences.keys()) if user_pref.preferences else []
            })

            user_pref.preferences.update(preferences)
            user_pref.updated_at = datetime.utcnow()

            # MANDATORY: Log update operation
            logger.info("📝 Database update successful", {
                "user_id": user_id,
                "ecosystem_id": ecosystem_id,
                "updated_fields": list(preferences.keys()),
                "operation": "UPDATE",
                "table": "user_preferences"
            })
        else:
            # Create new
            logger.debug("➕ Creating new user preferences", {
                "user_id": user_id,
                "ecosystem_id": ecosystem_id
            })

            user_pref = UserPreferences(
                user_id=user_id,
                ecosystem_id=ecosystem_id,
                preferences=preferences
            )
            db.add(user_pref)

            # MANDATORY: Log create operation
            logger.info("➕ Database create successful", {
                "user_id": user_id,
                "ecosystem_id": ecosystem_id,
                "created_fields": list(preferences.keys()),
                "operation": "CREATE",
                "table": "user_preferences"
            })

        db.commit()
        db.refresh(user_pref)

        # MANDATORY: Log commit success
        logger.info("💾 Database commit successful", {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "commit_operation": "preferences_update",
            "function": "update_user_preferences"
        })

        return user_pref

    except Exception as e:
        # MANDATORY: Log database failure
        logger.log_error(e, {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "preferences": preferences,  # Sanitized
            "operation_type": "UPDATE",
            "table": "user_preferences",
            "function": "update_user_preferences"
        }, category=EventCategory.DATABASE)

        # Rollback handling
        try:
            db.rollback()
            logger.info("🔄 Database rollback executed", {
                "user_id": user_id,
                "ecosystem_id": ecosystem_id,
                "rollback_reason": "update_user_preferences_error"
            })
        except Exception as rollback_error:
            logger.error(f"❌ Rollback failed: {rollback_error}")

        raise

    finally:
        db.close()
        logger.debug("🔌 Database connection closed", {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id
        })
```

### **3. API Endpoint Logging**

#### **FastAPI Endpoints**
```python
from fastapi import Request
from modules.logging_utils import get_logger

@router.post("/api/users/{user_id}/preferences")
async def update_user_preferences(
    user_id: int,
    preferences: UserPreferencesSchema,
    request: Request,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """Update user preferences with comprehensive logging."""

    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))
    logger.set_user_context(user_id=str(current_user.id), ecosystem_id=str(ecosystem_id))

    # MANDATORY: Log API request start
    logger.info("🌐 API Request: POST /api/users/{user_id}/preferences", {
        "user_id": user_id,
        "current_user_id": current_user.id,
        "ecosystem_id": ecosystem_id,
        "request_headers": dict(request.headers),
        "request_body_size": len(str(preferences.dict())),
        "endpoint": "/api/users/{user_id}/preferences",
        "method": "POST",
        "function": "update_user_preferences"
    }, category=EventCategory.API)

    try:
        # Validate permissions
        if current_user.id != user_id and not current_user.is_superuser:
            logger.warning("🚫 Permission denied: User attempting to update another user's preferences", {
                "user_id": user_id,
                "current_user_id": current_user.id,
                "ecosystem_id": ecosystem_id,
                "permission_check": "cross_user_preference_update"
            }, category=EventCategory.SECURITY)
            raise HTTPException(status_code=403, detail="Not authorized")

        # MANDATORY: Log permission validation success
        logger.info("✅ Permission validation passed", {
            "user_id": user_id,
            "current_user_id": current_user.id,
            "ecosystem_id": ecosystem_id,
            "permission_type": "preference_update"
        })

        # Process request
        result = update_user_preferences_logic(user_id, preferences.dict(), ecosystem_id)

        # MANDATORY: Log API response
        logger.info("✅ API Response: POST /api/users/{user_id}/preferences", {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "response_status": 200,
            "response_size": len(str(result)),
            "processing_successful": True,
            "endpoint": "/api/users/{user_id}/preferences",
            "method": "POST"
        }, category=EventCategory.API)

        return result

    except HTTPException:
        # Re-raise HTTP exceptions (already logged by middleware)
        raise

    except Exception as e:
        # MANDATORY: Log API error
        logger.log_error(e, {
            "user_id": user_id,
            "current_user_id": current_user.id,
            "ecosystem_id": ecosystem_id,
            "endpoint": "/api/users/{user_id}/preferences",
            "method": "POST",
            "error_stage": "api_processing"
        }, category=EventCategory.API)
        raise HTTPException(status_code=500, detail="Internal server error")
```

### **4. Agent System Logging**

#### **Agent Lifecycle Logging**
```python
class AgentManager:
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.logger = get_logger("agent_manager")
        self.logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

        # MANDATORY: Log agent manager initialization
        self.logger.info("🤖 Agent Manager initialized", {
            "ecosystem_id": ecosystem_id,
            "initialization_stage": "manager_setup",
            "function": "AgentManager.__init__"
        }, category=EventCategory.AGENT)

    def create_agent(self, agent_config: dict):
        """Create agent with comprehensive logging."""

        # MANDATORY: Log agent creation start
        self.logger.info("🤖 Agent creation started", {
            "ecosystem_id": self.ecosystem_id,
            "agent_config_keys": list(agent_config.keys()),
            "agent_type": agent_config.get("type", "unknown"),
            "provider": agent_config.get("provider"),
            "model": agent_config.get("model"),
            "function": "create_agent",
            "operation": "agent_creation"
        }, category=EventCategory.AGENT)

        try:
            # Validate agent configuration
            self._validate_agent_config(agent_config)

            # MANDATORY: Log configuration validation
            self.logger.info("✅ Agent configuration validated", {
                "ecosystem_id": self.ecosystem_id,
                "validation_checks_passed": len(agent_config),
                "function": "create_agent"
            })

            # Create agent instance
            agent = Agent(config=agent_config, ecosystem_id=self.ecosystem_id)

            # Setup agent tools
            self.logger.debug("🛠️ Setting up agent tools", {
                "ecosystem_id": self.ecosystem_id,
                "tool_count": len(agent_config.get("tools", [])),
                "tool_names": agent_config.get("tools", [])
            })

            agent.setup_tools()

            # MANDATORY: Log tool setup
            self.logger.info("🛠️ Agent tools setup completed", {
                "ecosystem_id": self.ecosystem_id,
                "tools_configured": len(agent_config.get("tools", [])),
                "function": "create_agent"
            })

            # Test agent functionality
            self.logger.debug("🧪 Testing agent functionality", {
                "ecosystem_id": self.ecosystem_id,
                "test_type": "basic_functionality"
            })

            test_result = agent.test_basic_functionality()

            # MANDATORY: Log functionality test
            self.logger.info("🧪 Agent functionality test completed", {
                "ecosystem_id": self.ecosystem_id,
                "test_result": test_result,
                "test_success": test_result.get("success", False),
                "function": "create_agent"
            })

            # MANDATORY: Log successful agent creation
            self.logger.info("✅ Agent creation completed successfully", {
                "ecosystem_id": self.ecosystem_id,
                "agent_id": agent.id,
                "agent_name": agent.name,
                "tools_count": len(agent.tools),
                "function": "create_agent",
                "operation": "agent_creation"
            }, category=EventCategory.AGENT)

            return agent

        except Exception as e:
            # MANDATORY: Log agent creation failure
            self.logger.log_error(e, {
                "ecosystem_id": self.ecosystem_id,
                "agent_config": agent_config,  # Sanitized
                "error_stage": "agent_creation",
                "function": "create_agent",
                "operation": "agent_creation"
            }, category=EventCategory.AGENT)
            raise
```

#### **Agent Conversation Logging**
```python
def log_conversation_event(self, event_type: str, message: str, context: dict = None):
    """Log agent conversation events with full context."""

    # MANDATORY: Log all conversation events
    self.logger.info(f"💬 Conversation Event: {event_type}", {
        "ecosystem_id": self.ecosystem_id,
        "agent_id": self.agent_id,
        "conversation_id": self.conversation_id,
        "session_id": self.session_id,
        "user_id": self.user_id,
        "event_type": event_type,
        "message_length": len(message),
        "context_keys": list((context or {}).keys()),
        "function": "log_conversation_event",
        "operation": "conversation_logging"
    }, category=EventCategory.CONVERSATION)

    # Additional specific logging for different event types
    if event_type == "message_received":
        self.logger.debug("📨 Message received details", {
            "message_preview": message[:100] + "..." if len(message) > 100 else message,
            "message_has_attachments": "attachments" in (context or {}),
            "message_tokens": context.get("token_count", 0)
        })

    elif event_type == "tool_called":
        self.logger.info("🛠️ Tool called during conversation", {
            "tool_name": context.get("tool_name"),
            "tool_arguments": context.get("tool_args", {}),  # Sanitized
            "tool_expected_duration": context.get("expected_duration_ms", 0)
        })

    elif event_type == "response_generated":
        self.logger.info("📝 Agent response generated", {
            "response_length": len(message),
            "response_tokens": context.get("token_count", 0),
            "response_has_tools": "tool_calls" in message,
            "response_confidence": context.get("confidence", 0)
        })
```

### **5. Tool System Logging**

#### **Tool Creation Logging**
```python
def create_tool_with_logging(self, tool_name: str, tool_config: dict, ecosystem_id: int):
    """Create tool with comprehensive logging."""

    logger = get_logger("tool_factory")
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # MANDATORY: Log tool creation start
    logger.info("🛠️ Tool creation started", {
        "ecosystem_id": ecosystem_id,
        "tool_name": tool_name,
        "tool_config_keys": list(tool_config.keys()),
        "tool_type": tool_config.get("type", "unknown"),
        "function": "create_tool_with_logging",
        "operation": "tool_creation"
    }, category=EventCategory.TOOL)

    try:
        # Validate tool configuration
        logger.debug("🔍 Validating tool configuration", {
            "ecosystem_id": ecosystem_id,
            "tool_name": tool_name,
            "required_fields_present": self._check_required_fields(tool_config)
        })

        validation_result = self.validate_tool_config(tool_config)

        # MANDATORY: Log validation result
        logger.info("🔍 Tool configuration validation", {
            "ecosystem_id": ecosystem_id,
            "tool_name": tool_name,
            "validation_success": validation_result.get("success", False),
            "validation_errors": validation_result.get("errors", [])
        })

        if not validation_result["success"]:
            logger.warning("⚠️ Tool configuration invalid", {
                "ecosystem_id": ecosystem_id,
                "tool_name": tool_name,
                "validation_errors": validation_result["errors"]
            })
            return None

        # Create tool instance
        logger.debug("🏗️ Creating tool instance", {
            "ecosystem_id": ecosystem_id,
            "tool_name": tool_name,
            "tool_class": tool_config.get("class_name", "unknown")
        })

        tool = self._create_tool_instance(tool_config)

        # MANDATORY: Log instance creation
        logger.info("🏗️ Tool instance created", {
            "ecosystem_id": ecosystem_id,
            "tool_name": tool_name,
            "tool_class": type(tool).__name__,
            "tool_has_required_methods": hasattr(tool, "run") and hasattr(tool, "validate")
        })

        # Test tool functionality
        logger.debug("🧪 Testing tool functionality", {
            "ecosystem_id": ecosystem_id,
            "tool_name": tool_name,
            "test_type": "basic_functionality"
        })

        test_result = self.test_tool_functionality(tool)

        # MANDATORY: Log functionality test
        logger.info("🧪 Tool functionality test completed", {
            "ecosystem_id": ecosystem_id,
            "tool_name": tool_name,
            "test_success": test_result.get("success", False),
            "test_duration_ms": test_result.get("duration_ms", 0),
            "test_errors": test_result.get("errors", [])
        })

        # MANDATORY: Log successful tool creation
        logger.info("✅ Tool creation completed successfully", {
            "ecosystem_id": ecosystem_id,
            "tool_name": tool_name,
            "tool_type": type(tool).__name__,
            "tool_ready": True,
            "function": "create_tool_with_logging",
            "operation": "tool_creation"
        }, category=EventCategory.TOOL)

        return tool

    except Exception as e:
        # MANDATORY: Log tool creation failure
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "tool_name": tool_name,
            "tool_config": tool_config,  # Sanitized
            "error_stage": "tool_creation",
            "function": "create_tool_with_logging",
            "operation": "tool_creation"
        }, category=EventCategory.TOOL)
        raise
```

#### **Tool Execution Logging**
```python
def execute_tool_with_logging(self, tool, input_data: dict, context: dict = None):
    """Execute tool with comprehensive logging."""

    logger = get_logger("tool_executor")
    logger.set_tenant_context(ecosystem_id=str(context.get("ecosystem_id", 1)))

    # MANDATORY: Log tool execution start
    logger.info("🛠️ Tool execution started", {
        "ecosystem_id": context.get("ecosystem_id"),
        "agent_id": context.get("agent_id"),
        "conversation_id": context.get("conversation_id"),
        "tool_name": tool.name,
        "tool_type": type(tool).__name__,
        "input_data_size": len(str(input_data)),
        "input_data_keys": list(input_data.keys()),
        "function": "execute_tool_with_logging",
        "operation": "tool_execution"
    }, category=EventCategory.TOOL)

    try:
        # Pre-execution validation
        logger.debug("🔍 Pre-execution validation", {
            "ecosystem_id": context.get("ecosystem_id"),
            "tool_name": tool.name,
            "input_validation": "started"
        })

        validation_result = tool.validate_input(input_data)

        # MANDATORY: Log validation result
        logger.info("🔍 Tool input validation", {
            "ecosystem_id": context.get("ecosystem_id"),
            "tool_name": tool.name,
            "validation_success": validation_result.get("success", False),
            "validation_warnings": validation_result.get("warnings", [])
        })

        if not validation_result["success"]:
            logger.warning("⚠️ Tool input validation failed", {
                "ecosystem_id": context.get("ecosystem_id"),
                "tool_name": tool.name,
                "validation_errors": validation_result["errors"]
            })
            return {"error": "Invalid input", "validation_errors": validation_result["errors"]}

        # Execute tool
        logger.debug("⚙️ Tool execution in progress", {
            "ecosystem_id": context.get("ecosystem_id"),
            "tool_name": tool.name,
            "execution_stage": "started"
        })

        start_time = datetime.utcnow()
        result = tool.run(input_data)
        execution_time = (datetime.utcnow() - start_time).total_seconds() * 1000

        # MANDATORY: Log execution completion
        logger.info("⚙️ Tool execution completed", {
            "ecosystem_id": context.get("ecosystem_id"),
            "agent_id": context.get("agent_id"),
            "conversation_id": context.get("conversation_id"),
            "tool_name": tool.name,
            "execution_time_ms": execution_time,
            "result_type": type(result).__name__,
            "result_size": len(str(result)),
            "success": True,
            "function": "execute_tool_with_logging",
            "operation": "tool_execution"
        }, category=EventCategory.TOOL)

        # Post-execution analysis
        logger.debug("📊 Tool execution analysis", {
            "ecosystem_id": context.get("ecosystem_id"),
            "tool_name": tool.name,
            "execution_time_ms": execution_time,
            "result_analysis": "completed"
        })

        return result

    except Exception as e:
        # MANDATORY: Log tool execution failure
        logger.log_error(e, {
            "ecosystem_id": context.get("ecosystem_id"),
            "agent_id": context.get("agent_id"),
            "conversation_id": context.get("conversation_id"),
            "tool_name": tool.name,
            "input_data": input_data,  # Sanitized
            "error_stage": "tool_execution",
            "function": "execute_tool_with_logging",
            "operation": "tool_execution"
        }, category=EventCategory.TOOL)
        raise
```

### **6. Provider System Logging**

#### **LLM Provider Logging**
```python
def log_llm_interaction(self, operation: str, provider: str, model: str, context: dict):
    """Log LLM provider interactions with full context."""

    # MANDATORY: Log all LLM interactions
    self.logger.info(f"🤖 LLM {operation}: {provider}/{model}", {
        "ecosystem_id": context.get("ecosystem_id"),
        "agent_id": context.get("agent_id"),
        "conversation_id": context.get("conversation_id"),
        "user_id": context.get("user_id"),
        "provider": provider,
        "model": model,
        "operation": operation,
        "temperature": context.get("temperature"),
        "max_tokens": context.get("max_tokens"),
        "function": "log_llm_interaction",
        "operation_type": "llm_interaction"
    }, category=EventCategory.LLM)

    # Specific logging for different operations
    if operation == "chat_completion":
        self.logger.debug("💬 Chat completion details", {
            "provider": provider,
            "model": model,
            "message_count": len(context.get("messages", [])),
            "total_tokens": context.get("total_tokens", 0),
            "expected_response_tokens": context.get("max_tokens", 0)
        })

    elif operation == "embedding":
        self.logger.debug("🔢 Embedding generation details", {
            "provider": provider,
            "model": model,
            "input_length": len(context.get("input_text", "")),
            "input_tokens": context.get("input_tokens", 0)
        })

    elif operation == "token_counting":
        self.logger.debug("📊 Token counting details", {
            "provider": provider,
            "model": model,
            "text_length": len(context.get("text", "")),
            "token_count": context.get("token_count", 0)
        })
```

## 📊 **Performance Logging Standards**

### **1. Function Performance Tracking**
```python
from modules.logging_utils import performance_logger

@performance_logger("database_query")
def query_user_data(user_id: int, ecosystem_id: int = 1):
    """Query user data with performance tracking."""

    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # MANDATORY: Log performance context
    logger.info("⚡ Performance tracking: database_query", {
        "user_id": user_id,
        "ecosystem_id": ecosystem_id,
        "query_type": "user_data_lookup",
        "function": "query_user_data"
    })

    start_time = datetime.utcnow()

    try:
        db = SessionLocal()
        user = db.query(User).filter_by(id=user_id).first()
        db.close()

        # Calculate performance metrics
        query_time = (datetime.utcnow() - start_time).total_seconds() * 1000

        # MANDATORY: Log performance results
        logger.info("⚡ Performance results: database_query", {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "query_time_ms": query_time,
            "user_found": user is not None,
            "performance_category": "database",
            "function": "query_user_data"
        })

        return user

    except Exception as e:
        query_time = (datetime.utcnow() - start_time).total_seconds() * 1000

        # MANDATORY: Log performance failure
        logger.log_error(e, {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "query_time_ms": query_time,
            "error_stage": "database_query",
            "function": "query_user_data"
        })
        raise
```

### **2. Resource Usage Tracking**
```python
def log_resource_usage(self, operation: str, resource_type: str, usage_data: dict):
    """Log resource usage with detailed metrics."""

    # MANDATORY: Log resource usage
    self.logger.info(f"📊 Resource Usage: {operation}", {
        "ecosystem_id": self.ecosystem_id,
        "resource_type": resource_type,
        "operation": operation,
        "memory_mb": usage_data.get("memory_mb", 0),
        "cpu_percent": usage_data.get("cpu_percent", 0),
        "disk_io_mb": usage_data.get("disk_io_mb", 0),
        "network_io_mb": usage_data.get("network_io_mb", 0),
        "function": "log_resource_usage",
        "operation_type": "resource_monitoring"
    }, category=EventCategory.PERFORMANCE)

    # Threshold checking
    if usage_data.get("memory_mb", 0) > 1000:  # High memory usage
        self.logger.warning("⚠️ High memory usage detected", {
            "ecosystem_id": self.ecosystem_id,
            "memory_mb": usage_data.get("memory_mb", 0),
            "memory_threshold_mb": 1000,
            "resource_type": resource_type,
            "usage_severity": "high"
        }, category=EventCategory.PERFORMANCE)

    if usage_data.get("cpu_percent", 0) > 80:  # High CPU usage
        self.logger.warning("⚠️ High CPU usage detected", {
            "ecosystem_id": self.ecosystem_id,
            "cpu_percent": usage_data.get("cpu_percent", 0),
            "cpu_threshold_percent": 80,
            "resource_type": resource_type,
            "usage_severity": "high"
        }, category=EventCategory.PERFORMANCE)
```

## 🔒 **Security Event Logging**

### **1. Authentication Events**
```python
def log_auth_event(self, event_type: str, user_id: int, ecosystem_id: int, details: dict):
    """Log authentication events with security context."""

    # MANDATORY: Log all auth events
    self.logger.info(f"🔐 Auth Event: {event_type}", {
        "ecosystem_id": ecosystem_id,
        "user_id": user_id,
        "event_type": event_type,
        "ip_address": details.get("ip_address"),
        "user_agent": details.get("user_agent", "")[:100],  # Truncate for privacy
        "auth_method": details.get("auth_method", "unknown"),
        "session_duration": details.get("session_duration"),
        "function": "log_auth_event",
        "operation_type": "authentication"
    }, category=EventCategory.SECURITY)

    # Alert on suspicious activity
    if event_type in ["login_failed", "suspicious_activity", "brute_force_attempt"]:
        self.logger.warning(f"🚨 Security Alert: {event_type}", {
            "ecosystem_id": ecosystem_id,
            "user_id": user_id,
            "event_type": event_type,
            "alert_severity": "high",
            "requires_investigation": True
        }, category=EventCategory.SECURITY)
```

### **2. Authorization Events**
```python
def log_permission_check(self, user_id: int, resource: str, action: str,
                        granted: bool, ecosystem_id: int):
    """Log permission checks and access control decisions."""

    # MANDATORY: Log permission checks
    self.logger.info("🔒 Permission Check", {
        "ecosystem_id": ecosystem_id,
        "user_id": user_id,
        "resource": resource,
        "action": action,
        "permission_granted": granted,
        "access_level": "granted" if granted else "denied",
        "function": "log_permission_check",
        "operation_type": "authorization"
    }, category=EventCategory.SECURITY)

    # Alert on denied access
    if not granted:
        self.logger.warning("🚫 Access Denied", {
            "ecosystem_id": ecosystem_id,
            "user_id": user_id,
            "resource": resource,
            "action": action,
            "denial_reason": "insufficient_permissions",
            "access_denied": True
        }, category=EventCategory.SECURITY)
```

## 🛠️ **Implementation Checklist**

### **For Every Function**
- [ ] **Entry Logging**: Log function entry with all parameters
- [ ] **Exit Logging**: Log successful completion with results
- [ ] **Error Logging**: Log all exceptions with full context
- [ ] **Context Setting**: Set tenant context early in execution
- [ ] **Performance Tracking**: Use `@performance_logger` decorator

### **For Database Operations**
- [ ] **Operation Intent**: Log what database operation is being performed
- [ ] **Query Details**: Log query parameters and filters
- [ ] **Commit Logging**: Log successful commits
- [ ] **Rollback Logging**: Log transaction rollbacks
- [ ] **Connection Management**: Log connection open/close

### **For API Endpoints**
- [ ] **Request Logging**: Log incoming requests with headers and body
- [ ] **Permission Checks**: Log authorization decisions
- [ ] **Response Logging**: Log response status and size
- [ ] **Error Responses**: Log API errors with context
- [ ] **Request Context**: Include request_id and correlation_id

### **For Agent Operations**
- [ ] **Agent Lifecycle**: Log creation, initialization, and cleanup
- [ ] **Conversation Events**: Log all conversation interactions
- [ ] **Tool Usage**: Log tool selection and execution
- [ ] **LLM Interactions**: Log provider calls and responses
- [ ] **Decision Points**: Log key decision-making logic

### **For Tool Operations**
- [ ] **Tool Creation**: Log tool instantiation and configuration
- [ ] **Tool Validation**: Log input validation results
- [ ] **Tool Execution**: Log execution start, progress, and completion
- [ ] **Tool Results**: Log execution results and errors
- [ ] **Tool Performance**: Log execution times and resource usage

## 📈 **Log Level Guidelines**

### **INFO Level** (Most Common)
- Function entry/exit points
- Successful operations
- State changes
- User actions
- Configuration changes

### **DEBUG Level** (Detailed Tracking)
- Internal function calls
- Variable values
- Loop iterations
- Conditional logic paths
- Performance measurements

### **WARNING Level** (Attention Required)
- Deprecated functionality
- Suboptimal performance
- Recoverable errors
- Configuration issues
- Resource warnings

### **ERROR Level** (Problems)
- Failed operations
- Exception details
- Data validation failures
- Authentication failures
- Permission denials

## ✅ **Quality Assurance**

### **Log Review Checklist**
- [ ] **Context Completeness**: All required context fields present
- [ ] **Error Handling**: All exceptions properly logged
- [ ] **Performance Tracking**: Critical paths have performance logging
- [ ] **Security Events**: Authentication and authorization logged
- [ ] **Business Logic**: Key decisions and transformations logged

### **Log Testing**
- [ ] **Unit Tests**: Verify logging calls in test assertions
- [ ] **Integration Tests**: Verify end-to-end logging behavior
- [ ] **Performance Tests**: Ensure logging doesn't impact performance
- [ ] **Security Tests**: Verify sensitive data is sanitized

## 📚 **Example Implementations**

See the following files for complete examples:
- `modules/api/agents.py` - Agent system logging
- `modules/tools/base_tool_factory.py` - Tool system logging
- `modules/providers/factory.py` - Provider system logging
- `modules/database.py` - Database operation logging

## 🎯 **Summary**

This comprehensive logging guide ensures that every aspect of the LaborForge system is properly instrumented for observability, debugging, and operational excellence. By following these standards, developers will create a system that is:

- **Fully Observable**: Every important event is logged with context
- **Debuggable**: Issues can be traced through detailed logging
- **Performant**: Logging overhead is minimized and optimized
- **Secure**: Sensitive data is protected and access is controlled
- **Maintainable**: Consistent patterns make the system easier to understand

**Remember**: Good logging is not just about recording errors—it's about creating a complete operational picture of your system's behavior.
