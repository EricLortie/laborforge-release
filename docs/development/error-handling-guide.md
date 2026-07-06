# Error Handling Guide

## Current Error Handling Status

Our LangGraph integration includes basic error handling, but we need to implement comprehensive error management for production deployment. This document outlines current capabilities and what needs to be implemented.

## ✅ What's Already Implemented

### 1. **Basic Error Handling**
- **Infinite loop prevention**: Iteration limits and proper routing
- **State validation**: Basic state structure validation
- **Tool execution errors**: Graceful fallback when tools fail
- **LLM errors**: Basic error catching and logging

### 2. **Error Prevention**
- **Graph structure validation**: Prevents circular references
- **Tool validation**: Ensures tools have required methods
- **State serialization**: Prevents serialization errors
- **Iteration limits**: Prevents runaway execution

## 🚨 Critical Error Scenarios

### 1. **Infinite Loop Prevention (Already Fixed)**

#### **What We Fixed**
```python
# Before: Circular graph edges caused infinite loops
workflow.add_edge("agent", "tools")
workflow.add_edge("tools", "agent")  # ❌ Infinite loop!

# After: Proper conditional routing prevents loops
workflow.add_conditional_edges(
    "agent",
    self._should_use_tools,
    {
        "tools": "tools",
        "end": END
    }
)
workflow.add_edge("tools", END)  # ✅ Proper termination
```

#### **Current Safeguards**
- **Maximum iterations**: 3 per conversation turn
- **Conditional routing**: Smart decision-making between tools and completion
- **State tracking**: Iteration count prevents re-execution

### 2. **Tool Execution Errors**

#### **Current Implementation**
```python
def _tools_node(self, state):
    try:
        # Execute tool
        tool_result = tavily_tool.run(search_query)
        return update_state_with_result(state, tool_result)
    except Exception as tool_error:
        logger.error(f"❌ Tool execution failed: {tool_error}")
        # Fall back to the original response
        return state
```

#### **What Needs Enhancement**
- **Error categorization**: Classify errors by type and severity
- **Recovery strategies**: Implement retry logic and fallbacks
- **User communication**: Inform users when tools fail
- **Error tracking**: Monitor error patterns for debugging

## 🔧 Comprehensive Error Handling Implementation

### 1. **Error Categorization System**

#### **Error Types and Severity**
```python
from enum import Enum
from typing import Dict, Any

class ErrorSeverity(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

class ErrorCategory(Enum):
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    AUTHENTICATION = "authentication"
    TOOL_FAILURE = "tool_failure"
    LLM_ERROR = "llm_error"
    STATE_ERROR = "state_error"
    NETWORK_ERROR = "network_error"
    UNKNOWN = "unknown"

class ErrorInfo:
    def __init__(self, category: ErrorCategory, severity: ErrorSeverity, 
                 message: str, recovery_strategy: str, retry_count: int = 0):
        self.category = category
        self.severity = severity
        self.message = message
        self.recovery_strategy = recovery_strategy
        self.retry_count = retry_count
        self.timestamp = datetime.utcnow()
        self.retryable = self._is_retryable()
    
    def _is_retryable(self) -> bool:
        """Determine if this error can be retried"""
        retryable_categories = [
            ErrorCategory.TIMEOUT,
            ErrorCategory.RATE_LIMIT,
            ErrorCategory.NETWORK_ERROR,
            ErrorCategory.TOOL_FAILURE
        ]
        return self.category in retryable_categories and self.retry_count < 3
```

#### **Error Categorization Logic**
```python
def categorize_error(error_message: str, context: Dict[str, Any] = None) -> ErrorInfo:
    """Categorize errors based on message content and context"""
    error_lower = error_message.lower()
    
    # Timeout errors
    if any(term in error_lower for term in ["timeout", "timed out", "deadline exceeded"]):
        return ErrorInfo(
            category=ErrorCategory.TIMEOUT,
            severity=ErrorSeverity.MEDIUM,
            message=error_message,
            recovery_strategy="exponential_backoff"
        )
    
    # Rate limit errors
    elif any(term in error_lower for term in ["rate limit", "quota exceeded", "too many requests"]):
        return ErrorInfo(
            category=ErrorCategory.RATE_LIMIT,
            severity=ErrorSeverity.HIGH,
            message=error_message,
            recovery_strategy="queue_and_retry"
        )
    
    # Authentication errors
    elif any(term in error_lower for term in ["authentication", "unauthorized", "invalid key", "permission"]):
        return ErrorInfo(
            category=ErrorCategory.AUTHENTICATION,
            severity=ErrorSeverity.CRITICAL,
            message=error_message,
            recovery_strategy="immediate_alert"
        )
    
    # Tool execution errors
    elif any(term in error_lower for term in ["tool failed", "execution error", "runtime error"]):
        return ErrorInfo(
            category=ErrorCategory.TOOL_FAILURE,
            severity=ErrorSeverity.MEDIUM,
            message=error_message,
            recovery_strategy="fallback_response"
        )
    
    # Network errors
    elif any(term in error_lower for term in ["connection", "network", "unreachable", "refused"]):
        return ErrorInfo(
            category=ErrorCategory.NETWORK_ERROR,
            severity=ErrorSeverity.MEDIUM,
            message=error_message,
            recovery_strategy="retry_with_backoff"
        )
    
    # Default to unknown
    else:
        return ErrorInfo(
            category=ErrorCategory.UNKNOWN,
            severity=ErrorSeverity.LOW,
            message=error_message,
            recovery_strategy="log_and_continue"
        )
```

### 2. **Enhanced Error Handling in Nodes**

#### **Agent Node Error Handling**
```python
def _agent_node(self, state):
    """Enhanced agent node with comprehensive error handling"""
    try:
        # Check iteration limits
        iteration_count = state.get("iteration_count", 0)
        max_iterations = state.get("max_iterations", 3)
        
        if iteration_count >= max_iterations:
            logger.warning(f"Maximum iterations ({max_iterations}) reached")
            return self._handle_iteration_limit(state)
        
        # Process request normally
        return self._process_agent_request(state)
        
    except Exception as e:
        error_info = categorize_error(str(e), {"node": "agent", "state": state})
        logger.error(f"Agent node error: {error_info.message}")
        
        # Handle error based on category and severity
        return self._handle_node_error(state, error_info)
    
    def _handle_iteration_limit(self, state):
        """Handle conversation that exceeds iteration limits"""
        final_state = state.copy()
        final_state["output"] = (
            "I've reached the maximum number of processing steps. "
            "Let me provide you with the best answer I can based on what I know."
        )
        final_state["needs_tools"] = False
        final_state["iteration_count"] = state.get("iteration_count", 0) + 1
        final_state["error_info"] = {
            "type": "iteration_limit",
            "message": "Maximum iterations reached",
            "severity": "medium"
        }
        return final_state
    
    def _handle_node_error(self, state, error_info):
        """Handle errors in agent node based on error type"""
        error_state = state.copy()
        error_state["iteration_count"] = state.get("iteration_count", 0) + 1
        
        if error_info.category == ErrorCategory.LLM_ERROR:
            # LLM-specific error handling
            error_state["output"] = (
                "I'm experiencing some technical difficulties with my language model. "
                "Please try again in a moment."
            )
            error_state["needs_tools"] = False
            error_state["error_info"] = error_info.__dict__
            
        elif error_info.category == ErrorCategory.STATE_ERROR:
            # State corruption error handling
            error_state["output"] = (
                "I encountered an issue with my conversation state. "
                "Let me start fresh with your request."
            )
            error_state["messages"] = []
            error_state["error_info"] = error_info.__dict__
            
        else:
            # Generic error handling
            error_state["output"] = (
                "I encountered an unexpected error while processing your request. "
                "Please try again or rephrase your question."
            )
            error_state["error_info"] = error_info.__dict__
        
        return error_state
```

#### **Tools Node Error Handling**
```python
def _tools_node(self, state):
    """Enhanced tools node with comprehensive error handling"""
    try:
        # Check if tools are needed
        needs_tools = state.get("needs_tools", False)
        if not needs_tools:
            return state
        
        # Execute tools with error handling
        return self._execute_tools_safely(state)
        
    except Exception as e:
        error_info = categorize_error(str(e), {"node": "tools", "state": state})
        logger.error(f"Tools node error: {error_info.message}")
        
        return self._handle_tools_error(state, error_info)
    
    def _execute_tools_safely(self, state):
        """Execute tools with comprehensive error handling"""
        tool_request = state.get("tool_request", "")
        available_tools = self.tools
        
        # Determine which tool to use
        selected_tool = self._select_appropriate_tool(tool_request, available_tools)
        
        if not selected_tool:
            return self._handle_no_tool_available(state, tool_request)
        
        try:
            # Execute tool with timeout
            tool_result = self._execute_tool_with_timeout(selected_tool, tool_request)
            
            # Update state with successful result
            return self._update_state_with_tool_result(state, selected_tool, tool_result)
            
        except Exception as tool_error:
            error_info = categorize_error(str(tool_error), {
                "tool": selected_tool.name,
                "request": tool_request
            })
            
            return self._handle_tool_execution_error(state, selected_tool, error_info)
    
    def _execute_tool_with_timeout(self, tool, input_data, timeout=30):
        """Execute tool with timeout protection"""
        import signal
        
        def timeout_handler(signum, frame):
            raise TimeoutError(f"Tool {tool.name} execution timed out after {timeout} seconds")
        
        # Set timeout handler
        signal.signal(signal.SIGALRM, timeout_handler)
        signal.alarm(timeout)
        
        try:
            result = tool.run(input_data)
            signal.alarm(0)  # Cancel timeout
            return result
        except Exception as e:
            signal.alarm(0)  # Cancel timeout
            raise e
    
    def _handle_tool_execution_error(self, state, tool, error_info):
        """Handle tool execution errors with recovery strategies"""
        error_state = state.copy()
        error_state["iteration_count"] = state.get("iteration_count", 0) + 1
        
        if error_info.category == ErrorCategory.TIMEOUT:
            # Tool timeout - try alternative approach
            error_state["output"] = (
                f"The {tool.name} tool is taking longer than expected. "
                "Let me provide you with information based on what I already know."
            )
            error_state["needs_tools"] = False
            
        elif error_info.category == ErrorCategory.RATE_LIMIT:
            # Rate limit - inform user and suggest retry
            error_state["output"] = (
                f"The {tool.name} tool is currently experiencing high demand. "
                "Please try again in a few moments."
            )
            error_state["needs_tools"] = False
            
        elif error_info.category == ErrorCategory.TOOL_FAILURE:
            # Tool failure - fall back to agent response
            error_state["output"] = (
                f"I'm unable to use the {tool.name} tool at the moment. "
                "Let me answer your question based on my existing knowledge."
            )
            error_state["needs_tools"] = False
            
        else:
            # Unknown error - generic fallback
            error_state["output"] = (
                "I encountered an issue while trying to use external tools. "
                "Let me provide you with the best answer I can."
            )
            error_state["needs_tools"] = False
        
        # Add error information to state
        error_state["error_info"] = error_info.__dict__
        error_state["failed_tool"] = tool.name
        
        return error_state
```

### 3. **Error Recovery Strategies**

#### **Retry Logic with Exponential Backoff**
```python
import time
import random

class RetryManager:
    def __init__(self, max_retries=3, base_delay=1.0, max_delay=60.0):
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay
    
    def execute_with_retry(self, func, *args, **kwargs):
        """Execute function with retry logic and exponential backoff"""
        last_exception = None
        
        for attempt in range(self.max_retries + 1):
            try:
                return func(*args, **kwargs)
                
            except Exception as e:
                last_exception = e
                
                if attempt < self.max_retries:
                    # Calculate delay with exponential backoff and jitter
                    delay = min(
                        self.base_delay * (2 ** attempt) + random.uniform(0, 1),
                        self.max_delay
                    )
                    
                    logger.warning(
                        f"Attempt {attempt + 1} failed: {str(e)}. "
                        f"Retrying in {delay:.2f} seconds..."
                    )
                    
                    time.sleep(delay)
                else:
                    logger.error(f"All {self.max_retries + 1} attempts failed")
                    raise last_exception
    
    def should_retry(self, error_info: ErrorInfo) -> bool:
        """Determine if an error should be retried"""
        return error_info.retryable and error_info.retry_count < self.max_retries
```

#### **Circuit Breaker Pattern**
```python
class CircuitBreaker:
    def __init__(self, failure_threshold=5, recovery_timeout=60):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time = None
        self.state = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
    
    def call(self, func, *args, **kwargs):
        """Execute function with circuit breaker protection"""
        if self.state == "OPEN":
            if self._should_attempt_reset():
                self.state = "HALF_OPEN"
            else:
                raise Exception("Circuit breaker is OPEN")
        
        try:
            result = func(*args, **kwargs)
            self._on_success()
            return result
            
        except Exception as e:
            self._on_failure()
            raise e
    
    def _on_success(self):
        """Handle successful execution"""
        self.failure_count = 0
        self.state = "CLOSED"
    
    def _on_failure(self):
        """Handle execution failure"""
        self.failure_count += 1
        self.last_failure_time = time.time()
        
        if self.failure_count >= self.failure_threshold:
            self.state = "OPEN"
    
    def _should_attempt_reset(self):
        """Check if enough time has passed to attempt reset"""
        if self.last_failure_time is None:
            return True
        
        return time.time() - self.last_failure_time >= self.recovery_timeout
```

### 4. **Error Reporting and Monitoring**

#### **Structured Error Logging**
```python
import json
from datetime import datetime

class ErrorLogger:
    def __init__(self, log_file="error_log.jsonl"):
        self.log_file = log_file
    
    def log_error(self, error_info: ErrorInfo, context: Dict[str, Any]):
        """Log structured error information"""
        error_entry = {
            "timestamp": datetime.utcnow().isoformat(),
            "error_id": str(uuid.uuid4()),
            "category": error_info.category.value,
            "severity": error_info.severity.value,
            "message": error_info.message,
            "recovery_strategy": error_info.recovery_strategy,
            "retry_count": error_info.retry_count,
            "context": context,
            "stack_trace": self._get_stack_trace()
        }
        
        # Write to structured log file
        with open(self.log_file, "a") as f:
            f.write(json.dumps(error_entry) + "\n")
        
        # Also log to standard logger
        logger.error(f"Error logged: {error_entry}")
    
    def _get_stack_trace(self):
        """Get current stack trace for debugging"""
        import traceback
        return traceback.format_stack()
    
    def get_error_summary(self, hours=24):
        """Get error summary for monitoring"""
        errors = []
        cutoff_time = datetime.utcnow() - timedelta(hours=hours)
        
        with open(self.log_file, "r") as f:
            for line in f:
                try:
                    error = json.loads(line.strip())
                    error_time = datetime.fromisoformat(error["timestamp"])
                    if error_time >= cutoff_time:
                        errors.append(error)
                except json.JSONDecodeError:
                    continue
        
        # Analyze errors
        error_counts = {}
        severity_counts = {}
        
        for error in errors:
            category = error["category"]
            severity = error["severity"]
            
            error_counts[category] = error_counts.get(category, 0) + 1
            severity_counts[severity] = severity_counts.get(severity, 0) + 1
        
        return {
            "total_errors": len(errors),
            "error_counts": error_counts,
            "severity_counts": severity_counts,
            "time_period": f"Last {hours} hours"
        }
```

#### **Error Alerting System**
```python
class ErrorAlerter:
    def __init__(self, alert_config: Dict[str, Any]):
        self.alert_config = alert_config
        self.alert_history = {}
    
    def check_and_alert(self, error_info: ErrorInfo):
        """Check if error should trigger an alert"""
        if error_info.severity in [ErrorSeverity.HIGH, ErrorSeverity.CRITICAL]:
            self._send_alert(error_info)
    
    def _send_alert(self, error_info: ErrorInfo):
        """Send error alert through configured channels"""
        alert_message = self._format_alert_message(error_info)
        
        # Send through configured channels
        if "email" in self.alert_config.get("channels", []):
            self._send_email_alert(alert_message)
        
        if "slack" in self.alert_config.get("channels", []):
            self._send_slack_alert(alert_message)
        
        if "pagerduty" in self.alert_config.get("channels", []):
            self._send_pagerduty_alert(alert_message)
    
    def _format_alert_message(self, error_info: ErrorInfo) -> str:
        """Format error information for alerting"""
        return f"""
🚨 ERROR ALERT 🚨

Category: {error_info.category.value}
Severity: {error_info.severity.value}
Message: {error_info.message}
Recovery Strategy: {error_info.recovery_strategy}
Timestamp: {error_info.timestamp}

Please investigate this error immediately.
        """.strip()
```

## 📊 Error Handling Metrics

### **Key Metrics to Track**
```python
error_metrics = {
    "error_rate": {
        "calculation": "Errors per 100 requests",
        "target": "< 1%",
        "alert_threshold": "> 5%"
    },
    "error_recovery_rate": {
        "calculation": "Successfully recovered errors / Total errors",
        "target": "> 95%",
        "alert_threshold": "< 80%"
    },
    "mean_time_to_recovery": {
        "calculation": "Average time from error to recovery",
        "target": "< 30 seconds",
        "alert_threshold": "> 5 minutes"
    },
    "error_severity_distribution": {
        "calculation": "Distribution of errors by severity level",
        "target": "Critical < 1%, High < 5%",
        "alert_threshold": "Critical > 5%, High > 15%"
    }
}
```

## 🚀 Implementation Roadmap

### **Phase 1: Foundation (Week 1)**
- Implement error categorization system
- Add basic error handling to all nodes
- Set up structured error logging

### **Phase 2: Recovery (Week 2)**
- Implement retry logic with exponential backoff
- Add circuit breaker pattern for external services
- Implement fallback strategies

### **Phase 3: Monitoring (Week 3)**
- Set up error alerting system
- Implement error metrics dashboard
- Add performance monitoring

### **Phase 4: Optimization (Week 4)**
- Analyze error patterns and optimize
- Implement predictive error prevention
- Document error handling procedures

## Summary

Our current error handling provides basic protection against infinite loops and tool failures. To achieve production readiness, we need to implement:

1. **Comprehensive error categorization**: Classify errors by type and severity
2. **Recovery strategies**: Implement retry logic and fallbacks
3. **Error monitoring**: Track error patterns and alert on issues
4. **User communication**: Inform users when errors occur

The enhanced error handling will make our system more robust, user-friendly, and maintainable in production environments. 