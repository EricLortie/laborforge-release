# Phase 2: Testing Standards & Patterns

## 🎯 **Objective**

Implement consistent test standards and patterns that ensure all tests in LaborForge can properly connect to the multi-tenant app, respect ecosystem boundaries, and provide consistent, actionable results.

## 📋 **Test Standards Overview**

### **Key Principles**

1. **Multi-Tenant Awareness**: All tests must respect ecosystem boundaries and user permissions
2. **Standardized Input/Output**: Consistent schemas for test inputs and results
3. **Long-Term Storage**: Tests are learning experiences, not disposable validation tools
4. **Proper Isolation**: Tests must not interfere with each other or production data
5. **Comprehensive Results**: Rich output data for analysis and improvement

## 🔧 **Standard Test Input Schema**

### **Required Schema Implementation**

```python
from pydantic import BaseModel, validator
from typing import Dict, List, Any, Optional, Literal
from datetime import datetime

class StandardTestInput(BaseModel):
    """Standard input schema for all LaborForge tests."""
    
    # Required: Authentication & Context
    ecosystem_id: int                    # Which ecosystem context
    user_id: int                        # Who is running the test
    test_scope: Literal["system", "ecosystem", "agent", "user"]
    
    # Required: Test Configuration
    test_type: Literal["functional", "performance", "security", "integration", "prompt"]
    test_category: Literal["health", "capability", "workflow", "validation", "benchmark"]
    
    # Required: Execution Parameters
    timeout_seconds: int = 300
    max_retries: int = 0
    parallel_execution: bool = False
    
    # Optional: Test-Specific Data
    test_data: Optional[Dict[str, Any]] = {}
    variables: Optional[Dict[str, Any]] = {}
    prompts: Optional[List[Dict[str, Any]]] = []
    
    # Required: Resource Requirements
    required_agents: Optional[List[int]] = []
    required_tools: Optional[List[str]] = []
    required_permissions: Optional[List[str]] = []
    
    # Validation
    @validator('ecosystem_id')
    def validate_ecosystem_access(cls, v, values):
        # Ensure user has access to specified ecosystem
        pass
    
    @validator('test_scope')
    def validate_scope_permissions(cls, v, values):
        # Ensure user has permission for test scope
        pass
```

### **Input Schema Requirements by Test Type**

#### **Prompt Tests**
```python
{
    "ecosystem_id": 1,
    "user_id": 123,
    "test_scope": "agent",
    "test_type": "prompt",
    "test_category": "capability",
    "prompts": [
        {
            "name": "Agent Capability Test",
            "content": "You are testing your ability to use tools. Please search for current weather in Halifax.",
            "expected_tools": ["tavily_search_tool"],
            "expected_response_pattern": r"weather.*Halifax",
            "max_tokens": 500
        }
    ],
    "agent_id": 123,
    "validation_rules": {
        "response_time_ms": {"max": 30000},
        "tool_usage": {"required": True, "min_count": 1},
        "content_quality": {"min_length": 50, "max_length": 1000}
    }
}
```

#### **System Tests**
```python
{
    "ecosystem_id": 1,
    "user_id": 1,
    "test_scope": "system",
    "test_type": "functional",
    "test_category": "health",
    "test_data": {
        "endpoints": ["/api/health", "/api/status", "/api/metrics"],
        "expected_status_codes": [200],
        "response_time_thresholds": {"p95": 1000, "p99": 2000}
    }
}
```

#### **Integration Tests**
```python
{
    "ecosystem_id": 1,
    "user_id": 123,
    "test_scope": "ecosystem",
    "test_type": "integration",
    "test_category": "workflow",
    "test_data": {
        "workflow_steps": [
            {"action": "create_conversation", "expected": "success"},
            {"action": "send_message", "expected": "success"},
            {"action": "agent_response", "expected": "success", "timeout": 30000}
        ],
        "data_persistence": True,
        "rollback_on_failure": False
    }
}
```

## 📊 **Standard Test Output Schema**

### **Required Output Schema Implementation**

```python
class StandardTestOutput(BaseModel):
    """Standard output schema for all LaborForge tests."""
    
    # Required: Test Identification
    test_id: str
    test_name: str
    test_type: str
    test_category: str
    ecosystem_id: int
    
    # Required: Execution Results
    status: Literal["passed", "failed", "skipped", "error", "timeout"]
    execution_time_ms: int
    start_time: datetime
    end_time: datetime
    
    # Required: Results Data
    results: Dict[str, Any] = {}
    metrics: Dict[str, Union[int, float, str]] = {}
    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []
    
    # Required: Performance Data
    memory_usage_mb: Optional[float] = None
    cpu_usage_percent: Optional[float] = None
    tokens_used: Optional[int] = None
    cost: Optional[float] = None
    
    # Required: Context & Metadata
    system_state: Dict[str, Any] = {}
    environment_info: Dict[str, Any] = {}
    test_artifacts: List[str] = []
    
    # Required: Validation Results
    validation_passed: bool
    validation_errors: List[str] = []
    quality_score: Optional[float] = None
    
    # Required: Ecosystem Context
    user_id: int
    user_roles: List[str]
    ecosystem_permissions: Dict[str, Any]
    
    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }
```

### **Output Requirements by Test Type**

#### **Prompt Test Outputs**
```python
{
    "status": "passed",
    "results": {
        "prompt_responses": [
            {
                "prompt_name": "Agent Capability Test",
                "response_content": "I found the current weather in Halifax...",
                "response_time_ms": 2500,
                "tokens_used": 150,
                "tools_used": ["tavily_search_tool"],
                "validation_passed": True,
                "quality_score": 0.95
            }
        ],
        "overall_quality": 0.95,
        "tool_usage_efficiency": 0.9,
        "response_consistency": 0.85
    },
    "metrics": {
        "total_tokens": 150,
        "total_cost": 0.003,
        "avg_response_time_ms": 2500,
        "tool_usage_count": 1
    }
}
```

#### **System Test Outputs**
```python
{
    "status": "passed",
    "results": {
        "endpoint_health": {
            "/api/health": {"status": 200, "response_time_ms": 45},
            "/api/status": {"status": 200, "response_time_ms": 67},
            "/api/metrics": {"status": 200, "response_time_ms": 89}
        },
        "system_metrics": {
            "database_connections": 5,
            "active_agents": 12,
            "memory_usage_percent": 23.4,
            "cpu_usage_percent": 15.7
        }
    },
    "metrics": {
        "p95_response_time_ms": 89,
        "p99_response_time_ms": 120,
        "system_health_score": 0.98
    }
}
```

## 🔐 **Permission & Security Model**

### **Access Control Matrix**

```python
# Test execution permissions by scope:

TEST_PERMISSIONS = {
    "system": {
        "required_role": "superuser",
        "scope": "global",
        "description": "System-wide tests (health, database, infrastructure)",
        "examples": ["database_connectivity", "api_health", "system_resources"],
        "validation": "is_superuser"
    },
    "ecosystem": {
        "required_role": "admin",
        "scope": "ecosystem",
        "description": "Ecosystem-specific tests (agents, tools, configuration)",
        "examples": ["ecosystem_health", "agent_availability", "tool_configuration"],
        "validation": "has_ecosystem_admin_role"
    },
    "agent": {
        "required_role": "user",
        "scope": "agent",
        "description": "Agent-specific tests (capabilities, prompts, tools)",
        "examples": ["prompt_validation", "tool_usage", "capability_assessment"],
        "validation": "has_agent_access"
    },
    "user": {
        "required_role": "user",
        "scope": "user",
        "description": "User-specific tests (preferences, settings, data)",
        "examples": ["user_preferences", "data_access", "personal_settings"],
        "validation": "is_own_user_or_admin"
    }
}
```

### **Permission Validation Implementation**

```python
class PermissionValidator:
    """Validates test execution permissions."""
    
    def __init__(self, db_session: Session):
        self.db = db_session
    
    async def validate_test_permission(
        self, 
        user_id: int, 
        ecosystem_id: int, 
        test_scope: str,
        required_resources: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Validate user has permission to run test."""
        
        # Get user and ecosystem membership
        user = self.db.query(User).filter(User.id == user_id).first()
        if not user:
            raise PermissionError(f"User {user_id} not found")
        
        membership = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user_id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).first()
        
        if not membership:
            raise PermissionError(f"User {user_id} not member of ecosystem {ecosystem_id}")
        
        # Validate scope permissions
        scope_permission = TEST_PERMISSIONS.get(test_scope)
        if not scope_permission:
            raise PermissionError(f"Invalid test scope: {test_scope}")
        
        # Check role requirements
        if not self._validate_role_requirement(user, membership, scope_permission):
            raise PermissionError(f"Insufficient role for {test_scope} tests")
        
        # Validate resource access
        resource_validation = await self._validate_resource_access(
            user_id, ecosystem_id, required_resources
        )
        
        return {
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "user_roles": [membership.role],
            "ecosystem_permissions": resource_validation,
            "test_scope": test_scope,
            "permission_granted": True
        }
    
    def _validate_role_requirement(
        self, 
        user: User, 
        membership: UserEcosystemMembership, 
        scope_permission: Dict[str, Any]
    ) -> bool:
        """Validate user meets role requirements for test scope."""
        
        required_role = scope_permission["required_role"]
        
        if required_role == "superuser":
            return user.is_superuser
        
        if required_role == "admin":
            return membership.role in ["admin", "superuser"] or user.is_superuser
        
        if required_role == "user":
            return True  # All authenticated users can run user-scoped tests
        
        return False
```

## 🧪 **Test Categories & Requirements**

### **Test Type Definitions**

#### **Functional Tests**
- **Purpose**: Validate core functionality and business logic
- **Scope**: Individual components, API endpoints, workflows
- **Requirements**: 
  - Must test specific functionality
  - Must validate expected outcomes
  - Must handle error conditions
  - Must be deterministic

#### **Performance Tests**
- **Purpose**: Validate system performance and scalability
- **Scope**: Response times, throughput, resource usage
- **Requirements**:
  - Must measure specific metrics
  - Must establish performance baselines
  - Must validate against thresholds
  - Must be repeatable

#### **Security Tests**
- **Purpose**: Validate security controls and access restrictions
- **Scope**: Authentication, authorization, data isolation
- **Requirements**:
  - Must test security boundaries
  - Must validate permission enforcement
  - Must test data isolation
  - Must not compromise security

#### **Integration Tests**
- **Purpose**: Validate component interactions and workflows
- **Scope**: Multi-component workflows, data flow, system integration
- **Requirements**:
  - Must test component interactions
  - Must validate end-to-end workflows
  - Must test data consistency
  - Must handle failure scenarios

#### **Prompt Tests**
- **Purpose**: Validate AI agent capabilities and responses
- **Scope**: Agent behavior, tool usage, response quality
- **Requirements**:
  - Must test specific prompts
  - Must validate response quality
  - Must test tool usage
  - Must measure performance metrics

### **Test Category Requirements**

#### **Health Tests**
```python
HEALTH_TEST_REQUIREMENTS = {
    "response_time": {"max_ms": 1000, "p95_ms": 500},
    "availability": {"min_uptime": 0.99},
    "resource_usage": {"max_memory_percent": 80, "max_cpu_percent": 80},
    "error_rate": {"max_percent": 1.0}
}
```

#### **Capability Tests**
```python
CAPABILITY_TEST_REQUIREMENTS = {
    "response_quality": {"min_score": 0.8},
    "tool_usage": {"success_rate": 0.95},
    "response_time": {"max_ms": 30000},
    "token_efficiency": {"max_tokens_per_response": 1000}
}
```

#### **Workflow Tests**
```python
WORKFLOW_TEST_REQUIREMENTS = {
    "completion_rate": {"min_percent": 0.95},
    "data_consistency": {"required": True},
    "error_handling": {"graceful_failure": True},
    "performance": {"max_duration_ms": 60000}
}
```

## 🔄 **Test Data Management**

### **Test Isolation Requirements**

```python
# Every test must:
1. Use isolated database transactions
2. Reset state between test runs
3. Clean up created resources
4. Not interfere with other tests
5. Be idempotent (can run multiple times)

# Test data management:
- Use unique identifiers for all created entities
- Implement proper cleanup in teardown methods
- Avoid hardcoded IDs or references
- Use factory patterns for test data creation
```

### **Factory Pattern Implementation**

```python
from modules.test_factories import (
    EcosystemFactory, 
    AgentFactory, 
    UserFactory
)

class TestDataFactory:
    """Factory for creating test data."""
    
    @staticmethod
    def create_test_ecosystem(**kwargs) -> Ecosystem:
        """Create a test ecosystem with default values."""
        defaults = {
            "name": f"Test Ecosystem {uuid.uuid4().hex[:8]}",
            "slug": f"test-eco-{uuid.uuid4().hex[:8]}",
            "description": "Test ecosystem for automated testing",
            "is_active": True
        }
        defaults.update(kwargs)
        return EcosystemFactory(**defaults)
    
    @staticmethod
    def create_test_agent(ecosystem_id: int, **kwargs) -> Agent:
        """Create a test agent with default values."""
        defaults = {
            "name": f"Test Agent {uuid.uuid4().hex[:8]}",
            "slug": f"test-agent-{uuid.uuid4().hex[:8]}",
            "ecosystem_id": ecosystem_id,
            "enabled": True,
            "is_platform_agent": False
        }
        defaults.update(kwargs)
        return AgentFactory(**defaults)
```

## 📝 **Test Writing Standards**

### **Test Structure Template**

```python
import pytest
from typing import Dict, Any
from modules.test_engine import TestExecutionEngine
from modules.models import StandardTestInput, StandardTestOutput

class TestExample(TestExecutionEngine):
    """Example test following LaborForge standards."""
    
    async def execute_test(
        self, 
        test_input: StandardTestInput
    ) -> StandardTestOutput:
        """Execute the test with standardized input/output."""
        
        # 1. Validate permissions
        await self._validate_permissions(test_input)
        
        # 2. Setup test environment
        test_context = await self._setup_test_environment(test_input)
        
        try:
            # 3. Execute test logic
            results = await self._execute_test_logic(test_input, test_context)
            
            # 4. Validate results
            validation = await self._validate_results(results, test_input)
            
            # 5. Generate standardized output
            return self._generate_standard_output(results, validation, test_input)
            
        finally:
            # 6. Cleanup
            await self._cleanup_test_environment(test_context)
    
    async def _execute_test_logic(
        self, 
        test_input: StandardTestInput, 
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Implement the actual test logic here."""
        # Your test implementation goes here
        pass
```

### **Naming Conventions**

```python
# Test file naming:
test_<module>_<functionality>.py
test_<ecosystem>_<feature>.py
test_<agent>_<capability>.py

# Test class naming:
Test<Module><Functionality>
Test<Ecosystem><Feature>
Test<Agent><Capability>

# Test method naming:
test_<scenario>_<expected_outcome>
test_<condition>_<behavior>
test_<input>_<validation>
```

## 🎯 **Success Criteria**

### **Standards Compliance**
- ✅ 100% of tests conform to input/output schemas
- ✅ All tests implement proper permission validation
- ✅ Test isolation and cleanup mechanisms working
- ✅ Consistent naming conventions across all tests

### **Test Quality**
- ✅ Tests are deterministic and repeatable
- ✅ Tests provide comprehensive result data
- ✅ Tests handle error conditions gracefully
- ✅ Tests include proper validation and assertions

### **Documentation**
- ✅ Test standards documented and accessible
- ✅ Examples and templates provided
- ✅ Best practices clearly defined
- ✅ Validation requirements specified

## 🚀 **Next Phase Preparation**

Once Phase 2 is complete, the standardized testing framework will be ready for:
- **Phase 3**: Integrating launcher with in-app testing API
- **Phase 4**: Building ecosystem admin test creation features
- **Phase 5**: Implementing AI-powered testing intelligence

This standardized foundation ensures that all subsequent phases can build upon consistent, reliable testing patterns. 