# Unit Tests

## 🎯 **Purpose**

Unit tests in LaborForge are **fast, mocked, and isolated** tests that validate individual functions, classes, and logic without external dependencies. These tests are designed for:

- **Development validation** - Quick feedback during development
- **CI/CD pipeline** - Fast execution in automated testing
- **Regression testing** - Ensuring changes don't break existing functionality
- **Code quality** - Validating logic and edge cases

## 🚀 **Characteristics**

- **Fast execution** - Typically run in milliseconds
- **Mocked dependencies** - No external API calls or database connections
- **Deterministic results** - Same outcome every time
- **Isolated execution** - Tests don't affect each other
- **Offline capable** - Can run without internet or external services

## 📁 **Test Categories**

### **`tests/unit/imports/`** - Data Import & Parsing
**Purpose**: Test CSV parsing, JSON parsing, and import logic
**Files**:
- `test_csv_parser.py` - CSV file parsing and validation
- `test_import.py` - General import functionality
- `test_import_step.py` - Step-by-step import processes
- `test_json_parsing.py` - JSON data parsing and validation

**Test Focus**:
- File format validation
- Data parsing accuracy
- Error handling for malformed data
- Import workflow validation

### **`tests/unit/system/`** - System Utilities & Scripts
**Purpose**: Test reset scripts, system checks, and utility functions
**Files**:
- `test_system_check.py` - System health and configuration validation
- `test_simple.py` - Basic system functionality
- `test_output.py` - Output and communication testing
- `test_reset_start.py` - System reset initialization
- `test_improved_reset.py` - Enhanced reset functionality
- `test_modular_reset.py` - Modular reset system

**Test Focus**:
- System initialization
- Reset functionality
- Configuration validation
- Utility function behavior

### **`tests/unit/agents/`** - Agent Factory & Configuration
**Purpose**: Test agent creation, configuration validation, and model loading
**Files**:
- `test_agents.py` - Agent factory and basic functionality
- `test_404s.py` - Error handling and edge cases
- `test_health_and_metrics.py` - Health monitoring and metrics
- `test_rlhf_signals.py` - RLHF signal processing

**Test Focus**:
- Agent instantiation
- Configuration validation
- Model loading and validation
- Error handling and edge cases

### **`tests/unit/api/`** - API Endpoint Logic
**Purpose**: Test API endpoint logic, validation, and middleware
**Files**:
- `test_simple_api.py` - Basic API functionality
- `test_scheduler_endpoint.py` - Scheduler API endpoints

**Test Focus**:
- Request validation
- Response formatting
- Error handling
- Middleware functionality

### **`tests/unit/database/`** - Database Models & Queries
**Purpose**: Test database models, migrations, and queries
**Files**:
- `test_migration.py` - Database migration functionality

**Test Focus**:
- Model validation
- Query correctness
- Migration processes
- Data integrity

### **`tests/unit/auth/`** - Authentication Logic
**Purpose**: Test authentication logic, permission checks, and security
**Files**:
- `test_auth_endpoints.py` - Authentication endpoint functionality
- `test_jwt_refresh.py` - JWT token refresh logic

**Test Focus**:
- Authentication flows
- Permission validation
- Token management
- Security measures

### **`tests/unit/tasks/`** - Task Management Logic
**Purpose**: Test task management logic, scheduling, and workflows
**Files**:
- `test_task_approval.py` - Task approval workflows
- `test_complex_task_approval.py` - Complex approval scenarios
- `test_multi_tenant_task_management.py` - Multi-tenant task handling
- `test_tasks.py` - General task functionality

**Test Focus**:
- Task creation and validation
- Approval workflows
- Multi-tenant isolation
- Scheduling logic

### **`tests/unit/installer/`** - Installer Functionality
**Purpose**: Test installer functionality, setup scripts, and configuration
**Files**:
- `test_installer.py` - Installer system functionality

**Test Focus**:
- Installation processes
- Configuration management
- Setup validation
- Error handling

### **`tests/unit/scheduler/`** - Task Scheduling
**Purpose**: Test task scheduling, cron jobs, and timing logic
**Files**:
- `test_debate_postboot.py` - Post-boot scheduling functionality

**Test Focus**:
- Schedule validation
- Timing accuracy
- Job execution
- Error handling

### **`tests/unit/users/`** - User Management
**Purpose**: Test user management, permissions, and role handling
**Files**:
- `test_superuser.py` - Superuser functionality and permissions

**Test Focus**:
- User creation and validation
- Permission management
- Role assignment
- Access control

### **`tests/unit/providers/`** - LLM Provider Integration
**Purpose**: Test LLM provider integration, model loading, and API handling
**Files**:
- `test_gemini_api.py` - Google Gemini API integration
- `test_gemini_library.py` - Gemini library functionality
- `test_gemini_pricing.py` - Gemini pricing calculations
- `test_current_models.py` - Current model availability

**Test Focus**:
- API integration
- Model loading
- Pricing calculations
- Error handling

### **`tests/unit/analytics/`** - Analytics Calculations
**Purpose**: Test analytics calculations, data processing, and reporting
**Files**:
- `test_analytics_system.py` - Core analytics functionality
- `test_cost_panels.py` - Cost analysis and panels
- `test_dashboard_data.py` - Dashboard data processing

**Test Focus**:
- Calculation accuracy
- Data aggregation
- Report generation
- Performance metrics

### **`tests/unit/pricing/`** - Pricing Calculations
**Purpose**: Test pricing calculations, cost tracking, and fallback logic
**Files**:
- `test_pricing_fallback.py` - Pricing fallback mechanisms
- `test_pricing_fetch.py` - Pricing data retrieval
- `test_realistic_pricing.py` - Realistic pricing scenarios

**Test Focus**:
- Price calculation accuracy
- Fallback mechanisms
- Data validation
- Cost tracking

### **`tests/unit/frontend/`** - Frontend Components
**Purpose**: Test frontend components, UI logic, and user interactions
**Files**: Currently empty - ready for frontend tests

**Test Focus**:
- Component rendering
- User interactions
- State management
- UI validation

## 🧪 **Running Unit Tests**

### **Via Launcher**
```bash
# Interactive launcher
python -m installer

# Select: Testing → Specific Test Categories → Unit Tests
```

### **Via Test Runner**
```bash
# Run all unit tests
python scripts/run_phase1_tests.py --test-type unit

# Run with verbose output
python scripts/run_phase1_tests.py --test-type unit --verbose
```

### **Via pytest**
```bash
# Run all unit tests
python -m pytest tests/unit/

# Run specific subcategory
python -m pytest tests/unit/imports/

# Run specific test file
python -m pytest tests/unit/imports/test_csv_parser.py
```

## 📊 **Test Statistics**

- **Total Test Files**: 31
- **Total Test Functions**: Varies by file
- **Estimated Duration**: ~0.1s per test function
- **Dependencies**: Minimal (mostly mocked)

## 🔧 **Best Practices**

1. **Keep tests fast** - Unit tests should run in milliseconds
2. **Mock external dependencies** - Don't make real API calls
3. **Test edge cases** - Include boundary conditions and error scenarios
4. **Use descriptive names** - Test names should explain what they're testing
5. **Isolate tests** - Each test should be independent
6. **Validate both success and failure** - Test error handling

## 🚨 **Common Issues**

- **Slow tests** - Usually indicates unmocked external calls
- **Failing tests** - Check for missing mocks or configuration
- **Test isolation** - Ensure tests don't share state
- **Dependency issues** - Verify all required modules are available

## 📈 **Adding New Unit Tests**

1. **Create test file** in appropriate subcategory directory
2. **Follow naming convention** - `test_*.py`
3. **Use pytest fixtures** from `tests/conftest.py`
4. **Mock external dependencies** - Use `monkeypatch` fixture
5. **Test both success and failure** scenarios
6. **Add to appropriate category** in this README

## 🔗 **Related Documentation**

- [Main Testing README](../README.md)
- [Integration Tests](../integration/README.md)
- [Performance Tests](../performance/README.md)
- [E2E Tests](../e2e/README.md)
- [Test Discovery System](../../modules/test_discovery.py) 