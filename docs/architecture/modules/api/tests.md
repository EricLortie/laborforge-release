# Tests API

## Overview

The Tests API provides comprehensive functionality for managing and executing test suites in the LaborForge system. This module enables the creation, execution, and monitoring of automated tests for agents, tools, and system components, supporting continuous testing and quality assurance.

## Key Features

- **Test Suite Management**: Create, update, and manage test suites
- **Test Execution**: Execute tests with real-time monitoring
- **Test Results**: Detailed test results and analytics
- **Test Configuration**: Flexible test configuration and variables
- **Scheduling**: Automated test execution with cron scheduling
- **Multi-Tenant Support**: Ecosystem-isolated test management

## API Endpoints

### Test Suite Management

#### `POST /api/tests/suites`
Create a new test suite. The backend will generate a unique slug automatically when it is omitted or blank.

**Request Body:**
```json
{
  "name": "Customer Support Agent Tests",
  "description": "Comprehensive tests for customer support agents",
  "category": "functional",
  "test_type": "agent_behavior",
  "execution_mode": "manual",
  "schedule_cron": "0 2 * * *",
  "is_active": true,
  "requires_agents": false,
  "agent_ids": [],
  "ecosystem_id": 1,
  "test_config": {},
  "variables": {},
  "prompts": {},
  "timeout_seconds": 300,
  "max_retries": 0,
  "parallel_execution": false,
  "tags": []
}
```

**Response:**
```json
{
  "id": 42,
  "name": "Customer Support Agent Tests",
  "slug": "customer-support-agent-tests",
  "description": "Comprehensive tests for customer support agents",
  "category": "functional",
  "test_type": "agent_behavior",
  "execution_mode": "manual",
  "schedule_cron": null,
  "is_active": true,
  "requires_agents": false,
  "agent_ids": [],
  "ecosystem_id": 1,
  "test_config": {},
  "variables": {},
  "prompts": {},
  "timeout_seconds": 300,
  "max_retries": 0,
  "parallel_execution": false,
  "tags": [],
  "created_at": "2025-11-01T15:00:00Z",
  "updated_at": "2025-11-01T15:00:00Z"
}
```

#### `GET /api/tests/suites`
List test suites with filtering and pagination.

**Query Parameters:**
- `ecosystem_id` (int, optional): Filter by ecosystem
- `category` (str, optional): Filter by category
- `test_type` (str, optional): Filter by test type
- `is_active` (bool, optional): Filter by active status

**Response:**
```json
[
  {
    "id": 42,
    "name": "Customer Support Agent Tests",
    "slug": "customer-support-agent-tests",
    "category": "functional",
    "test_type": "agent_behavior",
    "execution_mode": "manual",
    "schedule_cron": null,
    "is_active": true,
    "requires_agents": false,
    "agent_ids": [],
    "ecosystem_id": 1,
    "timeout_seconds": 300,
    "max_retries": 0,
    "parallel_execution": false,
    "tags": [],
    "created_at": "2025-11-01T15:00:00Z",
    "updated_at": "2025-11-01T15:05:00Z"
  }
]
```

#### `GET /api/tests/suites/{suite_id}`
Get detailed information about a specific test suite.

**Parameters:**
- `suite_id` (path): Unique identifier for the test suite

**Response:**
```json
{
  "id": "suite_12345",
  "name": "Customer Support Agent Tests",
  "slug": "customer-support-tests",
  "description": "Comprehensive tests for customer support agents",
  "category": "functional",
  "test_type": "agent_behavior",
  "execution_mode": "automated",
  "schedule_cron": "0 2 * * *",
  "is_active": true,
  "requires_agents": true,
  "agent_ids": [123, 456],
  "ecosystem_id": 1,
  "test_config": {
    "timeout": 300,
    "retries": 3,
    "parallel_execution": true
  },
  "variables": {
    "test_customer_name": "John Doe",
    "test_issue_type": "billing"
  },
  "prompts": {
    "greeting_test": "Hello, I need help with my account",
    "billing_test": "I have a question about my bill"
  },
  "timeout_seconds": 300,
  "max_retries": 3,
  "created_at": "2024-01-01T10:00:00Z",
  "updated_at": "2024-01-01T10:00:00Z"
}
```

### Test Execution

#### `POST /api/tests/execute`
Execute a test suite.

**Optional Fields:**
- `ecosystem_slug` can override the suite's default ecosystem so the same suite can be replayed across tenants.

**Request Body:**
```json
{
  "test_suite_id": 42,
  "execution_mode": "manual",
  "triggered_by": "user",
  "ecosystem_slug": "laborforge",
  "variables": {
    "test_customer_name": "Jane Smith"
  }
}
```

**Response:**
```json
{
  "execution_id": "b6a30173-0a0d-4e12-80bf-736573b6c6de",
  "test_suite_id": 42,
  "status": "pending",
  "execution_mode": "manual",
  "triggered_by": "user",
  "start_time": "2025-11-01T15:10:00Z",
  "end_time": null,
  "duration_seconds": null,
  "result_summary": null,
  "success_count": 0,
  "failure_count": 0,
  "total_count": 0,
  "created_at": "2025-11-01T15:10:00Z",
  "suite": {
    "id": 42,
    "name": "Customer Support Agent Tests",
    "slug": "customer-support-agent-tests",
    "category": "functional",
    "test_type": "agent_behavior",
    "ecosystem_id": 1
  }
}
```

#### `GET /api/tests/executions`
List recent test executions with optional filters.

**Query Parameters:**
- `suite_id` (int, optional): Filter by test suite
- `status` (str, optional): Filter by execution status
- `triggered_by` (str, optional): Filter by trigger source
- `limit` (int, default=50): Maximum number of executions
- `offset` (int, default=0): Number of executions to skip
- `order` (`asc` | `desc`, default=`desc`): Sort by creation time

**Response:**
```json
{
  "total": 12,
  "items": [
    {
      "execution_id": "b6a30173-0a0d-4e12-80bf-736573b6c6de",
      "test_suite_id": 42,
      "status": "completed",
      "execution_mode": "manual",
      "triggered_by": "user",
      "start_time": "2025-11-01T15:10:00Z",
      "end_time": "2025-11-01T15:11:30Z",
      "duration_seconds": 90,
      "result_summary": "All checks passed",
      "success_count": 5,
      "failure_count": 0,
      "total_count": 5,
      "created_at": "2025-11-01T15:10:00Z",
      "suite": {
        "id": 42,
        "name": "Customer Support Agent Tests",
        "slug": "customer-support-agent-tests",
        "category": "functional",
        "test_type": "agent_behavior",
        "ecosystem_id": 1
      }
    }
  ]
}
```

#### `GET /api/tests/executions/{execution_id}`
Get status of a specific test execution.

**Parameters:**
- `execution_id` (path): Unique identifier for the execution

**Response:**
```json
{
  "execution_id": "b6a30173-0a0d-4e12-80bf-736573b6c6de",
  "status": "running",
  "start_time": "2025-11-01T15:10:00Z",
  "end_time": null,
  "duration_seconds": null,
  "success_count": 2,
  "failure_count": 0,
  "total_count": 5,
  "result_summary": "2/5 checks completed"
}
```

#### `GET /api/tests/executions/{execution_id}/results`
Get detailed results of a test execution.

**Parameters:**
- `execution_id` (path): Unique identifier for the execution

**Response:**
```json
{
  "execution_id": "exec_12345",
  "suite_id": "suite_12345",
  "status": "completed",
  "started_at": "2024-01-01T10:00:00Z",
  "completed_at": "2024-01-01T10:04:30Z",
  "duration": 270,
  "summary": {
    "total_tests": 10,
    "passed": 8,
    "failed": 2,
    "skipped": 0,
    "success_rate": 0.80
  },
  "test_results": [
    {
      "test_name": "greeting_test",
      "status": "passed",
      "duration": 15,
      "agent_id": 123,
      "response": "Hello! How can I help you today?",
      "assertions": [
        {
          "name": "response_contains_greeting",
          "status": "passed",
          "expected": "greeting",
          "actual": "Hello! How can I help you today?"
        }
      ]
    },
    {
      "test_name": "billing_test",
      "status": "failed",
      "duration": 25,
      "agent_id": 123,
      "response": "I can help with that",
      "error": "Response does not contain expected billing information",
      "assertions": [
        {
          "name": "response_contains_billing_info",
          "status": "failed",
          "expected": "billing information",
          "actual": "I can help with that"
        }
      ]
    }
  ]
}
```

### Test Analytics

#### `GET /api/tests/analytics/summary`
Get summary analytics for test executions.

**Query Parameters:**
- `ecosystem_id` (int, optional): Filter by ecosystem
- `suite_id` (int, optional): Filter by test suite
- `start_date` (datetime, optional): Start date filter
- `end_date` (datetime, optional): End date filter

**Response:**
```json
{
  "total_executions": 50,
  "success_rate": 0.85,
  "average_duration": 180,
  "executions_by_suite": {
    "suite_12345": {
      "total": 20,
      "passed": 18,
      "failed": 2,
      "success_rate": 0.90
    }
  },
  "executions_by_agent": {
    "agent_123": {
      "total": 30,
      "passed": 25,
      "failed": 5,
      "success_rate": 0.83
    }
  },
  "trends": {
    "daily_success_rate": [
      {"date": "2024-01-01", "rate": 0.85},
      {"date": "2024-01-02", "rate": 0.87}
    ]
  }
}
```

## Data Models

### TestSuiteCreate
Request model for creating a new test suite.

**Fields:**
- `name` (str): Test suite name
- `slug` (str): URL-friendly identifier
- `description` (Optional[str]): Test suite description
- `category` (str): Test category (functional, integration, performance)
- `test_type` (str): Type of tests (agent_behavior, tool_functionality, system)
- `execution_mode` (str): Execution mode (manual, automated, scheduled)
- `schedule_cron` (Optional[str]): Cron expression for scheduling
- `is_active` (bool): Whether the suite is active
- `requires_agents` (bool): Whether tests require agents
- `agent_ids` (Optional[List[int]]): List of agent IDs to test
- `ecosystem_id` (Optional[int]): Associated ecosystem
- `test_config` (Optional[Dict[str, Any]]): Test configuration
- `variables` (Optional[Dict[str, Any]]): Test variables
- `prompts` (Optional[Dict[str, Any]]): Test prompts
- `timeout_seconds` (int): Test timeout in seconds
- `max_retries` (int): Maximum retry attempts

### TestExecutionRequest
Request model for executing a test suite.

**Fields:**
- `test_suite_id` (int): Suite to execute
- `execution_mode` (str): Execution mode (manual, scheduled, triggered)
- `triggered_by` (str): Source of execution (user, system, scheduler)
- `ecosystem_slug` (Optional[str]): Override the target ecosystem
- `variables` (Optional[Dict[str, Any]]): Override variables

### TestResult
Response model for individual test results.

**Fields:**
- `test_name` (str): Name of the test
- `status` (str): Test status (passed, failed, skipped)
- `duration` (int): Test duration in seconds
- `agent_id` (Optional[int]): Agent used for the test
- `response` (Optional[str]): Agent response
- `error` (Optional[str]): Error message if failed
- `assertions` (List[Dict[str, Any]]): Test assertions

## Test Categories

### Functional Tests
Test core functionality and behavior:
- **Agent Behavior**: Test agent responses and interactions
- **Tool Functionality**: Test tool execution and results
- **API Endpoints**: Test API functionality and responses
- **Data Processing**: Test data handling and transformation

### Integration Tests
Test system integration and workflows:
- **End-to-End Workflows**: Test complete user workflows
- **Component Integration**: Test component interactions
- **External Service Integration**: Test third-party integrations
- **Database Integration**: Test database operations
- **Workflow Configuration**: Validate LangGraph workflow definitions are present and well formed
- **Tenant Isolation**: Confirm that multi-tenant boundaries remain intact during orchestrations
- **LangSmith Connectivity**: Verify LangSmith datasets and evaluations are reachable when configured

### Performance Tests
Test system performance and scalability:
- **Response Time**: Test response time requirements
- **Throughput**: Test system throughput capacity
- **Resource Usage**: Test memory and CPU usage
- **Concurrent Users**: Test multi-user scenarios

## Usage Examples

### Create a Test Suite
```python
import requests

# Create a new test suite
suite_data = {
    "name": "API Endpoint Tests",
    "slug": "api-endpoint-tests",
    "description": "Tests for API endpoint functionality",
    "category": "functional",
    "test_type": "api",
    "execution_mode": "automated",
    "is_active": True,
    "test_config": {
        "timeout": 60,
        "retries": 2
    },
    "variables": {
        "base_url": "https://api.example.com",
        "test_user_id": "test_user_123"
    }
}

response = requests.post("/api/tests/suites", json=suite_data)
suite = response.json()
print(f"Created test suite: {suite['id']}")
```

### Execute a Test Suite
```python
import requests

# Execute a test suite
execution_data = {
    "test_suite_id": suite["id"],
    "execution_mode": "manual",
    "triggered_by": "user",
    "variables": {
        "test_user_id": "user_456"
    }
}

response = requests.post("/api/tests/execute", json=execution_data)
execution = response.json()
print(f"Started execution: {execution['execution_id']}")
```

### Monitor Test Execution
```python
import requests
import time

# Monitor test execution
execution_id = "exec_12345"

while True:
    response = requests.get(f"/api/tests/executions/{execution_id}")
    status = response.json()
    
    print(f"Status: {status['status']}")
    
    if status['status'] in ['completed', 'failed']:
        break
    
    time.sleep(5)

# Get final results
response = requests.get(f"/api/tests/executions/{execution_id}/results")
results = response.json()
print(f"Success Rate: {results['summary']['success_rate']:.2%}")
```

## Security and Access Control

### Authentication
- All endpoints require valid user authentication
- Users must be authenticated to create, execute, or view tests

### Authorization
- Users can only access tests from their ecosystem
- Test execution is restricted to ecosystem members
- Superusers can access tests from any ecosystem

### Test Isolation
- Tests run in isolated environments
- No access to production data during testing
- Test results are isolated by ecosystem
- No cross-ecosystem test data leakage

## Error Handling

### Common Error Scenarios

**Test Suite Not Found:**
```json
{
  "detail": "Test suite not found"
}
```

**Execution Failed:**
```json
{
  "detail": "Test execution failed",
  "error": "Agent not available",
  "execution_id": "exec_12345"
}
```

**Invalid Configuration:**
```json
{
  "detail": "Invalid test configuration",
  "errors": [
    "Missing required agent_ids",
    "Invalid timeout value"
  ]
}
```

## Dependencies

- `modules.database.get_db_session`: Database session management
- `modules.models.TestSuite`: Test suite model
- `modules.models.TestExecution`: Test execution model
- `modules.models.TestPrompt`: Test prompt model
- `modules.models.TestVariable`: Test variable model
- `modules.models.User`: User model for authentication
- `modules.models.Ecosystem`: Ecosystem model
- `modules.models.Agent`: Agent model
- `modules.test_engine.test_engine`: Test execution engine
- `modules.test_discovery.test_discovery`: Test discovery system
- `modules.api.auth.current_active_user`: Authentication dependency
- `modules.api.auth.get_current_superuser`: Superuser authentication
