# Integration Tests

## 🎯 **Purpose**

Integration tests in LaborForge are **live system tests** that validate actual LLM responses, tool usage, and system interactions. These tests are designed for:

- **System validation** - Ensuring components work together correctly
- **Tool integration testing** - Validating real API integrations
- **LLM capability verification** - Testing actual AI model responses
- **End-to-end workflows** - Validating complete user journeys
- **Multi-tenant functionality** - Testing ecosystem isolation and permissions

## 🚀 **Characteristics**

- **Real API calls** - Actual LLM interactions and external service calls
- **LLM interactions** - Tests real AI model responses and capabilities
- **Tool usage validation** - Tests actual tool integrations and APIs
- **Database persistence** - Tests real data storage and retrieval
- **Multi-tenant aware** - Tests ecosystem isolation and permissions
- **Network dependent** - Requires internet access and external services

## 📁 **Test Categories**

### **`tests/integration/agents/`** - Agent-to-Agent Communication
**Purpose**: Test agent creation, configuration, and inter-agent communication
**Files**:
- `test_adaptive_agents.py` - Adaptive agent behavior and learning
- `test_agent_to_agent_conversation.py` - Direct agent-to-agent communication
- `test_agent_to_agent_conversation_api.py` - API-based agent communication
- `test_hardcoded_prompt.py` - Hardcoded prompt validation

**Test Focus**:
- Agent instantiation and configuration
- Inter-agent communication protocols
- Prompt handling and validation
- Agent behavior and responses
- Multi-agent coordination

### **`tests/integration/tools/`** - Tool Integration & Usage
**Purpose**: Test tool usage with real APIs and external service integration
**Files**:
- `test_tool_usage_e2e.py` - End-to-end tool usage workflows
- `test_tools_and_retrieve.py` - Tool integration and retrieval functionality

**Test Focus**:
- Tool registration and discovery
- API integration with external services
- Tool execution and response handling
- Error handling and fallbacks
- Tool chaining and workflows

### **`tests/integration/conversations/`** - Conversation Management
**Purpose**: Test full conversation flows, memory persistence, and chat functionality
**Files**:
- `test_chat.py` - Basic chat functionality and validation
- `test_conversations.py` - Conversation management and persistence
- `test_conversation_matrix.py` - Complex conversation scenarios

**Test Focus**:
- Conversation creation and management
- Message handling and persistence
- Memory and context management
- Multi-turn conversations
- Conversation state validation

### **`tests/integration/ecosystems/`** - Multi-Tenant Functionality
**Purpose**: Test multi-tenant functionality, ecosystem isolation, and RBAC
**Files**:
- `test_ecosystem_creation.py` - Ecosystem creation and setup
- `test_invite_accept.py` - User invitation and acceptance workflows
- `test_rbac.py` - Role-based access control
- `test_rbac_expanded.py` - Extended RBAC functionality
- `test_tenant_admin.py` - Tenant administration features

**Test Focus**:
- Ecosystem creation and configuration
- User invitation and membership
- Role assignment and permissions
- Data isolation between ecosystems
- Admin functionality and controls

### **`tests/integration/auth/`** - Authentication Flows
**Purpose**: Test authentication flows, user sessions, and security
**Files**: Currently empty - ready for authentication integration tests

**Test Focus**:
- User login and logout flows
- Session management and persistence
- Permission validation
- Security measures and validation
- Multi-factor authentication

### **`tests/integration/`** - General Integration Tests
**Purpose**: Test general system integration and cross-component functionality
**Files**:
- `test_content.py` - Content management and processing
- `test_debates.py` - Debate system functionality
- `test_langchain_integration.py` - LangChain framework integration
- `test_memory.py` - Memory system and persistence
- `test_settings.py` - Configuration and settings management
- `test_tools.py` - General tool functionality

**Test Focus**:
- Cross-component integration
- System configuration and settings
- Content processing workflows
- Memory and persistence systems
- Framework integrations

## 🧪 **Running Integration Tests**

### **Via Launcher**
```bash
# Interactive launcher
python -m installer

# Select: Testing → Specific Test Categories → Integration Tests
```

### **Via Test Runner**
```bash
# Run all integration tests
python scripts/run_phase1_tests.py --test-type integration

# Run with verbose output
python scripts/run_phase1_tests.py --test-type integration --verbose
```

### **Via pytest**
```bash
# Run all integration tests
python -m pytest tests/integration/

# Run specific subcategory
python -m pytest tests/integration/agents/

# Run specific test file
python -m pytest tests/integration/agents/test_adaptive_agents.py
```

## 📊 **Test Statistics**

- **Total Test Files**: 26
- **Total Test Functions**: Varies by file
- **Estimated Duration**: ~2.0s per test function
- **Dependencies**: External APIs, LLM services, database

## 🔧 **Best Practices**

1. **Test real interactions** - Use actual APIs and services when possible
2. **Validate responses** - Check both success and error scenarios
3. **Test edge cases** - Include boundary conditions and error handling
4. **Use realistic data** - Test with data that represents real usage
5. **Test workflows** - Validate complete user journeys
6. **Handle timeouts** - Account for external service response times

## 🚨 **Common Issues**

- **API rate limits** - External services may throttle requests
- **Network timeouts** - External calls may be slow or fail
- **Authentication issues** - API keys may expire or be invalid
- **Data persistence** - Database state may affect test isolation
- **LLM variability** - AI responses may vary between runs

## 🌐 **External Dependencies**

### **Required Services**
- **LLM APIs** - OpenAI, Anthropic, Google Gemini
- **External Tools** - Web search, file processing, etc.
- **Database** - PostgreSQL or SQLite for persistence
- **Network** - Internet access for external API calls

### **Configuration**
- **API Keys** - Valid keys for external services
- **Environment Variables** - Proper configuration for test environment
- **Database Setup** - Test database with appropriate schema
- **Network Access** - Firewall and proxy configuration

## 📈 **Adding New Integration Tests**

1. **Create test file** in appropriate subcategory directory
2. **Follow naming convention** - `test_*.py`
3. **Use integration fixtures** from `tests/conftest.py`
4. **Test real interactions** - Use actual APIs and services
5. **Validate responses** - Check both success and error scenarios
6. **Add to appropriate category** in this README

## 🔗 **Related Documentation**

- [Main Testing README](../README.md)
- [Unit Tests](../unit/README.md)
- [Performance Tests](../performance/README.md)
- [E2E Tests](../e2e/README.md)
- [Test Discovery System](../../modules/test_discovery.py)

## 🎭 **Test Scenarios**

### **Agent Testing Scenarios**
- Agent creation and configuration
- Prompt handling and validation
- Response generation and quality
- Inter-agent communication
- Tool usage by agents

### **Tool Integration Scenarios**
- Tool registration and discovery
- API integration and authentication
- Response handling and parsing
- Error handling and fallbacks
- Tool chaining and workflows

### **Multi-Tenant Scenarios**
- Ecosystem creation and setup
- User invitation and membership
- Role assignment and permissions
- Data isolation and security
- Admin functionality and controls

### **Conversation Scenarios**
- Conversation creation and management
- Message handling and persistence
- Memory and context management
- Multi-turn conversations
- Conversation state validation 