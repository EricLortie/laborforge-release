# LangGraph Migration: Testing Strategy

## Overview

This document outlines the comprehensive testing strategy for the LangGraph migration. Testing will be extensive and multi-layered to ensure no functionality is lost and all new features work correctly.

## 🎯 Testing Objectives

### Primary Goals
- **Zero Functionality Loss** - All existing features must work exactly as before
- **Performance Parity** - New system must perform at least as well as existing system
- **Reliability** - New system must be more reliable than existing system
- **User Experience** - No degradation in user experience

### Secondary Goals
- **Performance Improvement** - New system should be faster where possible
- **Feature Enhancement** - New features should work seamlessly
- **Scalability** - System should handle increased load better
- **Maintainability** - Code should be easier to test and maintain

## 🏗️ Testing Architecture

### Testing Pyramid
```
                    E2E Tests (10%)
                   /              \
              Integration Tests (20%)
             /                    \
        Unit Tests (70%)
```

### Test Types
1. **Unit Tests** - Individual components and functions
2. **Integration Tests** - Component interactions and API endpoints
3. **End-to-End Tests** - Complete user workflows
4. **Performance Tests** - Load testing and benchmarking
5. **Security Tests** - Authentication and authorization
6. **Accessibility Tests** - UI accessibility compliance

## 🧪 Unit Testing Strategy

### 1. Core LangGraph Components

#### Agent Testing
```python
# File: tests/unit/test_langgraph_agent.py
import pytest
from unittest.mock import Mock, patch
from modules.langgraph.core.agent import BaseLangGraphAgent
from modules.langgraph.core.state import AgentState

class TestBaseLangGraphAgent:
    """Test base LangGraph agent functionality."""
    
    def test_agent_initialization(self):
        """Test agent initialization with configuration."""
        config = {
            'name': 'Test Agent',
            'type': 'conversational',
            'max_iterations': 10
        }
        
        agent = BaseLangGraphAgent(config)
        assert agent.config == config
        assert agent.graph is not None
        assert agent.state_manager is not None
    
    def test_agent_invoke(self):
        """Test agent invocation with input data."""
        agent = BaseLangGraphAgent({'name': 'Test Agent'})
        
        # Mock the graph invoke method
        agent.graph.invoke = Mock(return_value={'result': 'test response'})
        
        input_data = {'input': 'Hello', 'context': 'test'}
        result = agent.invoke(input_data)
        
        assert result == {'result': 'test response'}
        agent.graph.invoke.assert_called_once()
    
    def test_agent_streaming(self):
        """Test agent streaming functionality."""
        agent = BaseLangGraphAgent({'name': 'Test Agent'})
        
        # Mock the graph stream method
        mock_stream = [
            {'agent': 'Hello'},
            {'agent': ' World'},
            {'complete': True}
        ]
        agent.graph.stream = Mock(return_value=mock_stream)
        
        input_data = {'input': 'Hello'}
        stream_result = list(agent.stream(input_data))
        
        assert len(stream_result) == 3
        assert stream_result[0] == {'agent': 'Hello'}
    
    def test_agent_capabilities(self):
        """Test agent capabilities reporting."""
        agent = BaseLangGraphAgent({
            'name': 'Test Agent',
            'type': 'tool_using',
            'tools': ['tool1', 'tool2']
        })
        
        capabilities = agent.get_capabilities()
        
        assert capabilities['type'] == 'Test Agent'
        assert capabilities['config']['type'] == 'tool_using'
        assert 'tool1' in capabilities['tools']
```

#### State Management Testing
```python
# File: tests/unit/test_state_management.py
import pytest
from datetime import datetime
from modules.langgraph.core.state import AgentState

class TestAgentState:
    """Test agent state management."""
    
    def test_state_creation(self):
        """Test state creation with all required fields."""
        state = AgentState(
            messages=[],
            tools=[],
            agent_config={},
            iteration_count=0,
            max_iterations=10,
            ecosystem_id=1,
            agent_id=1,
            conversation_id=1,
            user_id=1,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        
        assert state.iteration_count == 0
        assert state.max_iterations == 10
        assert state.ecosystem_id == 1
    
    def test_state_immutability(self):
        """Test that state updates create new instances."""
        original_state = AgentState(
            messages=[],
            tools=[],
            agent_config={},
            iteration_count=0,
            max_iterations=10,
            ecosystem_id=1,
            agent_id=1,
            conversation_id=1,
            user_id=1,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        
        updated_state = original_state.update(iteration_count=1)
        
        assert updated_state.iteration_count == 1
        assert original_state.iteration_count == 0
        assert updated_state is not original_state
    
    def test_message_addition(self):
        """Test adding messages to state."""
        from langchain_core.messages import HumanMessage
        
        state = AgentState(
            messages=[],
            tools=[],
            agent_config={},
            iteration_count=0,
            max_iterations=10,
            ecosystem_id=1,
            agent_id=1,
            conversation_id=1,
            user_id=1,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        
        message = HumanMessage(content="Hello")
        new_state = state.add_message(message)
        
        assert len(new_state.messages) == 1
        assert new_state.messages[0] == message
        assert len(state.messages) == 0  # Original unchanged
```

#### Tool Integration Testing
```python
# File: tests/unit/test_tool_integration.py
import pytest
from unittest.mock import Mock, patch
from modules.langgraph.tools.executor import LangGraphToolExecutor

class TestLangGraphToolExecutor:
    """Test tool execution functionality."""
    
    def test_tool_registration(self):
        """Test tool registration and management."""
        executor = LangGraphToolExecutor(ecosystem_id=1)
        
        # Mock tool loading
        with patch('modules.langchain_tools.get_tools_by_names') as mock_get_tools:
            mock_tools = [
                Mock(name='tool1', description='Test tool 1'),
                Mock(name='tool2', description='Test tool 2')
            ]
            mock_get_tools.return_value = mock_tools
            
            tool_node = executor.register_tools(['tool1', 'tool2'])
            
            assert tool_node is not None
            assert len(executor.tools) == 2
            assert 'tool1' in executor.tools
            assert 'tool2' in executor.tools
    
    def test_tool_execution(self):
        """Test individual tool execution."""
        executor = LangGraphToolExecutor(ecosystem_id=1)
        
        # Mock tool
        mock_tool = Mock()
        mock_tool.name = 'test_tool'
        mock_tool.run = Mock(return_value='tool result')
        
        executor.tools = {'test_tool': mock_tool}
        
        result = executor.execute_tool('test_tool', {'input': 'test'})
        
        assert result['success'] is True
        assert result['tool_name'] == 'test_tool'
        assert result['output'] == 'tool result'
        mock_tool.run.assert_called_once_with({'input': 'test'}, ecosystem_id=1)
    
    def test_tool_execution_failure(self):
        """Test tool execution error handling."""
        executor = LangGraphToolExecutor(ecosystem_id=1)
        
        # Mock tool that raises an exception
        mock_tool = Mock()
        mock_tool.name = 'failing_tool'
        mock_tool.run = Mock(side_effect=Exception('Tool failed'))
        
        executor.tools = {'failing_tool': mock_tool}
        
        result = executor.execute_tool('failing_tool', {'input': 'test'})
        
        assert result['success'] is False
        assert result['tool_name'] == 'failing_tool'
        assert 'Tool failed' in result['error']
```

### 2. Configuration Integration Testing

#### Configuration Manager Testing
```python
# File: tests/unit/test_config_integration.py
import pytest
from unittest.mock import Mock, patch
from modules.langgraph.integration.config import LangGraphConfigManager

class TestLangGraphConfigManager:
    """Test configuration integration."""
    
    def test_agent_config_retrieval(self):
        """Test agent configuration retrieval with cascading fallback."""
        config_manager = LangGraphConfigManager()
        
        # Mock cascading config
        with patch.object(config_manager.cascading_config, 'get_ecosystem_config') as mock_eco:
            with patch.object(config_manager.cascading_config, 'get_agent_config') as mock_agent:
                mock_eco.return_value = {
                    'langgraph': {
                        'default_max_iterations': 15,
                        'default_tool_timeout': 45
                    }
                }
                
                mock_agent.return_value = {
                    'langgraph': {
                        'max_iterations': 20,
                        'temperature': 0.8
                    }
                }
                
                config = config_manager.get_agent_config(ecosystem_id=1, agent_id=1)
                
                assert config['max_iterations'] == 20  # Agent config takes precedence
                assert config['tool_timeout'] == 45    # Ecosystem config fallback
                assert config['temperature'] == 0.8    # Agent config
                assert config['ecosystem_id'] == 1     # Added fields
                assert config['agent_id'] == 1
    
    def test_tool_config_retrieval(self):
        """Test tool configuration retrieval."""
        config_manager = LangGraphConfigManager()
        
        with patch.object(config_manager.cascading_config, 'get_tool_config') as mock_tool:
            mock_tool.return_value = {
                'is_enabled': True,
                'api_key': 'test_key',
                'config_data': {'max_results': 10}
            }
            
            config = config_manager.get_tool_config(ecosystem_id=1, tool_name='test_tool')
            
            assert config['is_enabled'] is True
            assert config['api_key'] == 'test_key'
            assert config['config_data']['max_results'] == 10
```

## 🔗 Integration Testing Strategy

### 1. API Endpoint Testing

#### Conversation API Testing
```python
# File: tests/integration/test_conversation_api.py
import pytest
from fastapi.testclient import TestClient
from unittest.mock import Mock, patch
from modules.api.conversations.langgraph import router

class TestLangGraphConversationAPI:
    """Test LangGraph conversation API endpoints."""
    
    @pytest.fixture
    def client(self):
        """Create test client."""
        return TestClient(router)
    
    @pytest.fixture
    def mock_agent(self):
        """Mock LangGraph agent."""
        agent = Mock()
        agent.invoke = Mock(return_value={'result': 'test response'})
        agent.stream = Mock(return_value=[
            {'agent': 'Hello'},
            {'agent': ' World'},
            {'complete': True}
        ])
        return agent
    
    def test_send_message_non_streaming(self, client, mock_agent):
        """Test non-streaming message sending."""
        with patch('modules.langgraph.agents.factory.LangGraphAgentFactory.create_agent') as mock_factory:
            mock_factory.return_value = mock_agent
            
            response = client.post(
                "/conversations/123/messages",
                json={
                    "content": "Hello",
                    "stream": False
                }
            )
            
            assert response.status_code == 200
            data = response.json()
            assert 'result' in data
            assert data['result'] == 'test response'
    
    def test_send_message_streaming(self, client, mock_agent):
        """Test streaming message sending."""
        with patch('modules.langgraph.agents.factory.LangGraphAgentFactory.create_agent') as mock_factory:
            mock_factory.return_value = mock_agent
            
            response = client.post(
                "/conversations/123/messages/stream",
                json={
                    "content": "Hello"
                }
            )
            
            assert response.status_code == 200
            assert response.headers['content-type'] == 'text/plain; charset=utf-8'
            
            # Verify streaming response
            content = response.text
            assert 'Hello' in content
            assert 'World' in content
    
    def test_conversation_state_retrieval(self, client):
        """Test conversation state retrieval."""
        response = client.get("/conversations/123/state")
        
        assert response.status_code == 200
        data = response.json()
        assert 'conversation_id' in data
        assert 'current_state' in data
        assert 'iteration' in data
```

#### Agent Management API Testing
```python
# File: tests/integration/test_agent_api.py
import pytest
from fastapi.testclient import TestClient
from modules.api.agents.langgraph import router

class TestLangGraphAgentAPI:
    """Test LangGraph agent management API."""
    
    @pytest.fixture
    def client(self):
        """Create test client."""
        return TestClient(router)
    
    def test_create_langgraph_agent(self, client):
        """Test creating a new LangGraph agent."""
        agent_data = {
            "name": "Test Agent",
            "type": "tool_using",
            "personality": "You are a helpful test agent.",
            "tools": ["tavily_search_tool"],
            "ecosystem_id": 1,
            "config": {
                "temperature": 0.7,
                "max_iterations": 15
            }
        }
        
        response = client.post("/agents/langgraph", json=agent_data)
        
        assert response.status_code == 201
        data = response.json()
        assert data['name'] == "Test Agent"
        assert data['type'] == "tool_using"
        assert 'id' in data
    
    def test_get_agent_capabilities(self, client):
        """Test retrieving agent capabilities."""
        response = client.get("/agents/123/capabilities")
        
        assert response.status_code == 200
        data = response.json()
        assert 'agent_id' in data
        assert 'type' in data
        assert 'capabilities' in data
        assert 'tools' in data['capabilities']
        assert 'memory' in data['capabilities']
        assert 'execution' in data['capabilities']
    
    def test_update_agent_configuration(self, client):
        """Test updating agent configuration."""
        update_data = {
            "config": {
                "temperature": 0.8,
                "max_iterations": 20
            }
        }
        
        response = client.put("/agents/123/langgraph", json=update_data)
        
        assert response.status_code == 200
        data = response.json()
        assert data['config']['temperature'] == 0.8
        assert data['config']['max_iterations'] == 20
```

### 2. Database Integration Testing

#### Database Operations Testing
```python
# File: tests/integration/test_database_integration.py
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from modules.database import Base
from modules.models import Agent, LangGraphAgent, Conversation, ConversationState

class TestDatabaseIntegration:
    """Test database integration for LangGraph components."""
    
    @pytest.fixture(scope="function")
    def db_session(self):
        """Create test database session."""
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)
        session = Session()
        
        yield session
        
        session.close()
        Base.metadata.drop_all(engine)
    
    def test_agent_langgraph_relationship(self, db_session):
        """Test relationship between Agent and LangGraphAgent."""
        # Create agent
        agent = Agent(
            name="Test Agent",
            persona="Test persona",
            provider="gemini",
            model="gemini-1.5-flash",
            ecosystem_id=1
        )
        db_session.add(agent)
        db_session.commit()
        
        # Create LangGraph configuration
        langgraph_config = LangGraphAgent(
            agent_id=agent.id,
            agent_type="tool_using",
            graph_config={"nodes": ["agent", "tools"]},
            execution_config={"max_iterations": 10},
            memory_config={"max_messages": 20},
            tool_config={"enabled_tools": ["tool1"]}
        )
        db_session.add(langgraph_config)
        db_session.commit()
        
        # Test relationship
        assert agent.langgraph_config is not None
        assert agent.langgraph_config.agent_type == "tool_using"
        assert agent.is_langgraph_agent() is True
    
    def test_conversation_state_persistence(self, db_session):
        """Test conversation state persistence."""
        # Create conversation
        conversation = Conversation(
            agent_id=1,
            ecosystem_id=1,
            title="Test Conversation"
        )
        db_session.add(conversation)
        db_session.commit()
        
        # Create conversation state
        state_data = {
            "messages": [
                {"type": "human", "content": "Hello"},
                {"type": "ai", "content": "Hi there!"}
            ],
            "tools": [],
            "agent_config": {"agent_id": 1},
            "tool_results": [],
            "iteration_count": 1,
            "max_iterations": 10
        }
        
        conversation_state = ConversationState(
            conversation_id=conversation.id,
            state_hash="test_hash",
            state_data=state_data,
            iteration_count=1,
            current_node="agent"
        )
        db_session.add(conversation_state)
        db_session.commit()
        
        # Test state retrieval
        retrieved_state = conversation.get_current_state()
        assert retrieved_state is not None
        assert retrieved_state.iteration_count == 1
        assert retrieved_state.current_node == "agent"
        assert len(retrieved_state.state_data["messages"]) == 2
```

## 🚀 End-to-End Testing Strategy

### 1. Complete User Workflow Testing

#### Conversation Flow Testing
```python
# File: tests/e2e/test_conversation_workflow.py
import pytest
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

class TestConversationWorkflow:
    """Test complete conversation workflows end-to-end."""
    
    @pytest.fixture
    def driver(self):
        """Set up web driver for testing."""
        driver = webdriver.Chrome()
        driver.implicitly_wait(10)
        yield driver
        driver.quit()
    
    def test_basic_conversation_flow(self, driver):
        """Test basic conversation from start to finish."""
        # Navigate to chat interface
        driver.get("http://localhost:3000/chat")
        
        # Wait for chat to load
        chat_input = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='chat-input']"))
        )
        
        # Send a message
        chat_input.send_keys("Hello, how are you?")
        send_button = driver.find_element(By.CSS_SELECTOR, "[data-testid='send-button']")
        send_button.click()
        
        # Wait for response
        response_element = WebDriverWait(driver, 30).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='ai-response']"))
        )
        
        # Verify response
        response_text = response_element.text
        assert len(response_text) > 0
        assert "Hello" in response_text or "hi" in response_text.lower()
    
    def test_tool_using_conversation(self, driver):
        """Test conversation that uses tools."""
        # Navigate to chat interface
        driver.get("http://localhost:3000/chat")
        
        # Wait for chat to load
        chat_input = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='chat-input']"))
        )
        
        # Send a message that should trigger tool usage
        chat_input.send_keys("What's the latest news about AI?")
        send_button = driver.find_element(By.CSS_SELECTOR, "[data-testid='send-button']")
        send_button.click()
        
        # Wait for tool execution indicator
        tool_indicator = WebDriverWait(driver, 30).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='tool-execution']"))
        )
        
        # Verify tool execution
        assert "tavily_search_tool" in tool_indicator.text or "search" in tool_indicator.text.lower()
        
        # Wait for final response
        response_element = WebDriverWait(driver, 60).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='ai-response']"))
        )
        
        # Verify response contains search results
        response_text = response_element.text
        assert len(response_text) > 50  # Should be substantial response
        assert any(word in response_text.lower() for word in ["ai", "artificial", "intelligence", "news"])
    
    def test_conversation_memory(self, driver):
        """Test that conversation memory is maintained."""
        # Navigate to chat interface
        driver.get("http://localhost:3000/chat")
        
        # Wait for chat to load
        chat_input = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='chat-input']"))
        )
        
        # Send first message
        chat_input.send_keys("My name is John")
        send_button = driver.find_element(By.CSS_SELECTOR, "[data-testid='send-button']")
        send_button.click()
        
        # Wait for response
        WebDriverWait(driver, 30).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='ai-response']"))
        )
        
        # Send follow-up message
        chat_input.clear()
        chat_input.send_keys("What's my name?")
        send_button.click()
        
        # Wait for response
        response_element = WebDriverWait(driver, 30).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='ai-response']"))
        )
        
        # Verify memory is maintained
        response_text = response_element.text
        assert "John" in response_text or "john" in response_text.lower()
```

### 2. Agent Configuration Testing

#### Agent Setup Workflow Testing
```python
# File: tests/e2e/test_agent_configuration.py
import pytest
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

class TestAgentConfiguration:
    """Test agent configuration workflows end-to-end."""
    
    @pytest.fixture
    def driver(self):
        """Set up web driver for testing."""
        driver = webdriver.Chrome()
        driver.implicitly_wait(10)
        yield driver
        driver.quit()
    
    def test_create_langgraph_agent(self, driver):
        """Test creating a new LangGraph agent through the UI."""
        # Navigate to agent creation
        driver.get("http://localhost:3000/agents/new")
        
        # Wait for form to load
        name_input = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='agent-name']"))
        )
        
        # Fill out agent form
        name_input.send_keys("Test LangGraph Agent")
        
        # Select agent type
        type_select = driver.find_element(By.CSS_SELECTOR, "[data-testid='agent-type']")
        type_select.click()
        tool_using_option = driver.find_element(By.CSS_SELECTOR, "[data-testid='type-tool-using']")
        tool_using_option.click()
        
        # Add personality
        personality_input = driver.find_element(By.CSS_SELECTOR, "[data-testid='agent-personality']")
        personality_input.send_keys("You are a helpful research assistant.")
        
        # Select tools
        tool_selector = driver.find_element(By.CSS_SELECTOR, "[data-testid='tool-selector']")
        tool_selector.click()
        tavily_tool = driver.find_element(By.CSS_SELECTOR, "[data-testid='tool-tavily_search_tool']")
        tavily_tool.click()
        
        # Configure execution settings
        max_iterations_input = driver.find_element(By.CSS_SELECTOR, "[data-testid='max-iterations']")
        max_iterations_input.clear()
        max_iterations_input.send_keys("15")
        
        # Save agent
        save_button = driver.find_element(By.CSS_SELECTOR, "[data-testid='save-agent']")
        save_button.click()
        
        # Wait for success message
        success_message = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='success-message']"))
        )
        
        assert "Agent created successfully" in success_message.text
        
        # Verify agent was created
        driver.get("http://localhost:3000/agents")
        agent_list = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='agent-list']"))
        )
        
        assert "Test LangGraph Agent" in agent_list.text
```

## 📊 Performance Testing Strategy

### 1. Load Testing

#### Concurrent User Testing
```python
# File: tests/performance/test_load_performance.py
import pytest
import asyncio
import aiohttp
import time
from concurrent.futures import ThreadPoolExecutor

class TestLoadPerformance:
    """Test system performance under load."""
    
    @pytest.mark.asyncio
    async def test_concurrent_conversations(self):
        """Test multiple concurrent conversations."""
        async def send_conversation(session, conversation_id):
            """Send a single conversation message."""
            start_time = time.time()
            
            async with session.post(
                f"http://localhost:8000/conversations/{conversation_id}/messages",
                json={"content": "Hello, this is a test message"}
            ) as response:
                response_text = await response.text()
                end_time = time.time()
                
                return {
                    'status': response.status,
                    'response_time': end_time - start_time,
                    'response_length': len(response_text)
                }
        
        # Create multiple conversations
        conversation_ids = list(range(1, 101))  # 100 conversations
        
        async with aiohttp.ClientSession() as session:
            # Send messages to all conversations concurrently
            tasks = [send_conversation(session, conv_id) for conv_id in conversation_ids]
            results = await asyncio.gather(*tasks)
        
        # Analyze results
        successful_responses = [r for r in results if r['status'] == 200]
        failed_responses = [r for r in results if r['status'] != 200]
        
        response_times = [r['response_time'] for r in successful_responses]
        avg_response_time = sum(response_times) / len(response_times) if response_times else 0
        max_response_time = max(response_times) if response_times else 0
        
        # Performance assertions
        assert len(successful_responses) >= 95  # 95% success rate
        assert avg_response_time < 5.0  # Average response time < 5 seconds
        assert max_response_time < 15.0  # Max response time < 15 seconds
        
        print(f"Load test results:")
        print(f"  Total requests: {len(results)}")
        print(f"  Successful: {len(successful_responses)}")
        print(f"  Failed: {len(failed_responses)}")
        print(f"  Success rate: {len(successful_responses)/len(results)*100:.1f}%")
        print(f"  Average response time: {avg_response_time:.2f}s")
        print(f"  Max response time: {max_response_time:.2f}s")
    
    @pytest.mark.asyncio
    async def test_streaming_performance(self):
        """Test streaming performance under load."""
        async def test_streaming(session, conversation_id):
            """Test streaming response performance."""
            start_time = time.time()
            
            async with session.post(
                f"http://localhost:8000/conversations/{conversation_id}/messages/stream",
                json={"content": "Tell me a long story"}
            ) as response:
                chunks = []
                async for chunk in response.content:
                    chunks.append(chunk)
                
                end_time = time.time()
                
                return {
                    'status': response.status,
                    'response_time': end_time - start_time,
                    'chunk_count': len(chunks),
                    'total_bytes': sum(len(chunk) for chunk in chunks)
                }
        
        # Test streaming with multiple conversations
        conversation_ids = list(range(1, 21))  # 20 streaming conversations
        
        async with aiohttp.ClientSession() as session:
            tasks = [test_streaming(session, conv_id) for conv_id in conversation_ids]
            results = await asyncio.gather(*tasks)
        
        # Analyze streaming results
        successful_streams = [r for r in results if r['status'] == 200]
        response_times = [r['response_time'] for r in successful_streams]
        chunk_counts = [r['chunk_count'] for r in successful_streams]
        
        avg_response_time = sum(response_times) / len(response_times) if response_times else 0
        avg_chunk_count = sum(chunk_counts) / len(chunk_counts) if chunk_counts else 0
        
        # Streaming performance assertions
        assert len(successful_streams) >= 18  # 90% success rate
        assert avg_response_time < 10.0  # Average streaming time < 10 seconds
        assert avg_chunk_count > 10  # Should have multiple chunks
        
        print(f"Streaming performance results:")
        print(f"  Total streams: {len(results)}")
        print(f"  Successful: {len(successful_streams)}")
        print(f"  Average response time: {avg_response_time:.2f}s")
        print(f"  Average chunk count: {avg_chunk_count:.1f}")
```

### 2. Memory and Resource Testing

#### Resource Usage Testing
```python
# File: tests/performance/test_resource_usage.py
import pytest
import psutil
import time
import threading
from concurrent.futures import ThreadPoolExecutor

class TestResourceUsage:
    """Test system resource usage under load."""
    
    def test_memory_usage_under_load(self):
        """Test memory usage during concurrent operations."""
        import requests
        
        def send_request():
            """Send a single request."""
            try:
                response = requests.post(
                    "http://localhost:8000/conversations/1/messages",
                    json={"content": "Test message for memory usage"},
                    timeout=30
                )
                return response.status_code == 200
            except Exception as e:
                print(f"Request failed: {e}")
                return False
        
        # Monitor system resources
        process = psutil.Process()
        initial_memory = process.memory_info().rss / 1024 / 1024  # MB
        initial_cpu = process.cpu_percent()
        
        print(f"Initial memory usage: {initial_memory:.2f} MB")
        print(f"Initial CPU usage: {initial_cpu:.2f}%")
        
        # Send concurrent requests
        with ThreadPoolExecutor(max_workers=20) as executor:
            futures = [executor.submit(send_request) for _ in range(100)]
            results = [future.result() for future in futures]
        
        # Check final resource usage
        final_memory = process.memory_info().rss / 1024 / 1024  # MB
        final_cpu = process.cpu_percent()
        
        memory_increase = final_memory - initial_memory
        cpu_increase = final_cpu - initial_cpu
        
        print(f"Final memory usage: {final_memory:.2f} MB")
        print(f"Final CPU usage: {final_cpu:.2f}%")
        print(f"Memory increase: {memory_increase:.2f} MB")
        print(f"CPU increase: {cpu_increase:.2f}%")
        
        # Resource usage assertions
        assert memory_increase < 500  # Memory increase < 500 MB
        assert final_memory < 2000   # Total memory < 2 GB
        assert final_cpu < 80        # CPU usage < 80%
        
        # Success rate assertion
        success_rate = sum(results) / len(results)
        assert success_rate >= 0.95  # 95% success rate
    
    def test_conversation_state_memory(self):
        """Test memory usage of conversation state management."""
        import requests
        
        # Create multiple conversations
        conversation_ids = []
        for i in range(10):
            response = requests.post(
                "http://localhost:8000/conversations",
                json={"agent_id": 1, "title": f"Memory test conversation {i}"}
            )
            if response.status_code == 201:
                conversation_ids.append(response.json()['id'])
        
        # Send messages to each conversation
        for conv_id in conversation_ids:
            for msg_num in range(5):
                requests.post(
                    f"http://localhost:8000/conversations/{conv_id}/messages",
                    json={"content": f"Message {msg_num} in conversation {conv_id}"}
                )
        
        # Check memory usage
        process = psutil.Process()
        memory_usage = process.memory_info().rss / 1024 / 1024  # MB
        
        print(f"Memory usage after creating {len(conversation_ids)} conversations: {memory_usage:.2f} MB")
        
        # Memory usage assertions
        assert memory_usage < 1000  # Should use < 1 GB for 10 conversations
        
        # Clean up conversations
        for conv_id in conversation_ids:
            try:
                requests.delete(f"http://localhost:8000/conversations/{conv_id}")
            except:
                pass
```

## 🔒 Security Testing Strategy

### 1. Authentication and Authorization Testing

#### Access Control Testing
```python
# File: tests/security/test_access_control.py
import pytest
from fastapi.testclient import TestClient
from modules.api.conversations.langgraph import router

class TestAccessControl:
    """Test security and access control."""
    
    @pytest.fixture
    def client(self):
        """Create test client."""
        return TestClient(router)
    
    def test_unauthenticated_access_denied(self, client):
        """Test that unauthenticated users cannot access endpoints."""
        # Test conversation endpoint without authentication
        response = client.post(
            "/conversations/123/messages",
            json={"content": "Test message"}
        )
        
        assert response.status_code == 401  # Unauthorized
    
    def test_ecosystem_isolation(self, client):
        """Test that users cannot access conversations from other ecosystems."""
        # Mock authenticated user from ecosystem 1
        with patch('modules.api.auth.current_active_user') as mock_user:
            mock_user.return_value = Mock(ecosystem_id=1)
            
            # Try to access conversation from ecosystem 2
            response = client.post(
                "/conversations/456/messages",  # Conversation from ecosystem 2
                json={"content": "Test message"}
            )
            
            assert response.status_code == 403  # Forbidden
    
    def test_agent_access_control(self, client):
        """Test that users can only access agents in their ecosystem."""
        # Mock authenticated user
        with patch('modules.api.auth.current_active_user') as mock_user:
            mock_user.return_value = Mock(ecosystem_id=1)
            
            # Try to access agent from different ecosystem
            response = client.get("/agents/789/capabilities")  # Agent from ecosystem 2
            
            assert response.status_code == 403  # Forbidden
```

### 2. Input Validation Testing

#### Security Input Testing
```python
# File: tests/security/test_input_validation.py
import pytest
from fastapi.testclient import TestClient
from modules.api.conversations.langgraph import router

class TestInputValidation:
    """Test input validation and security."""
    
    @pytest.fixture
    def client(self):
        """Create test client."""
        return TestClient(router)
    
    def test_sql_injection_prevention(self, client):
        """Test that SQL injection attempts are prevented."""
        malicious_inputs = [
            "'; DROP TABLE conversations; --",
            "' OR 1=1; --",
            "'; INSERT INTO users VALUES ('hacker', 'password'); --"
        ]
        
        for malicious_input in malicious_inputs:
            response = client.post(
                "/conversations/123/messages",
                json={"content": malicious_input}
            )
            
            # Should not crash or allow SQL injection
            assert response.status_code in [400, 401, 403, 404]  # Appropriate error response
    
    def test_xss_prevention(self, client):
        """Test that XSS attempts are prevented."""
        xss_inputs = [
            "<script>alert('xss')</script>",
            "javascript:alert('xss')",
            "<img src=x onerror=alert('xss')>"
        ]
        
        for xss_input in xss_inputs:
            response = client.post(
                "/conversations/123/messages",
                json={"content": xss_input}
            )
            
            # Should handle XSS input safely
            assert response.status_code in [400, 401, 403, 404]  # Appropriate error response
    
    def test_rate_limiting(self, client):
        """Test rate limiting functionality."""
        # Send multiple requests rapidly
        responses = []
        for i in range(100):
            response = client.post(
                "/conversations/123/messages",
                json={"content": f"Message {i}"}
            )
            responses.append(response.status_code)
        
        # Should have rate limiting (some requests should be rate limited)
        rate_limited = responses.count(429)  # Too Many Requests
        assert rate_limited > 0  # Should have some rate limiting
```

## ♿ Accessibility Testing Strategy

### 1. UI Accessibility Testing

#### Screen Reader Testing
```python
# File: tests/accessibility/test_screen_reader.py
import pytest
from selenium import webdriver
from selenium.webdriver.common.by import By

class TestScreenReaderAccessibility:
    """Test screen reader accessibility."""
    
    @pytest.fixture
    def driver(self):
        """Set up web driver for accessibility testing."""
        driver = webdriver.Chrome()
        driver.implicitly_wait(10)
        yield driver
        driver.quit()
    
    def test_chat_interface_accessibility(self, driver):
        """Test that chat interface is accessible to screen readers."""
        driver.get("http://localhost:3000/chat")
        
        # Check for proper ARIA labels
        chat_input = driver.find_element(By.CSS_SELECTOR, "[data-testid='chat-input']")
        assert chat_input.get_attribute("aria-label") or chat_input.get_attribute("aria-labelledby")
        
        # Check for proper heading structure
        headings = driver.find_elements(By.TAG_NAME, "h1")
        assert len(headings) > 0
        
        # Check for proper button labels
        send_button = driver.find_element(By.CSS_SELECTOR, "[data-testid='send-button']")
        assert send_button.get_attribute("aria-label") or send_button.text.strip()
    
    def test_tool_execution_accessibility(self, driver):
        """Test that tool execution indicators are accessible."""
        driver.get("http://localhost:3000/chat")
        
        # Send a message that triggers tool usage
        chat_input = driver.find_element(By.CSS_SELECTOR, "[data-testid='chat-input']")
        chat_input.send_keys("Search for AI news")
        
        send_button = driver.find_element(By.CSS_SELECTOR, "[data-testid='send-button']")
        send_button.click()
        
        # Wait for tool execution indicator
        tool_indicator = WebDriverWait(driver, 30).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "[data-testid='tool-execution']"))
        )
        
        # Check accessibility attributes
        assert tool_indicator.get_attribute("role") in ["status", "log", "region"]
        assert tool_indicator.get_attribute("aria-live") in ["polite", "assertive"]
```

## 📋 Testing Checklist

### Pre-Migration Testing
- [ ] **Unit tests** for all new LangGraph components
- [ ] **Integration tests** for API endpoints
- [ ] **Database tests** for new schema and migrations
- [ ] **Security tests** for access control and input validation

### Migration Testing
- [ ] **Data migration tests** with production-like data
- [ ] **Performance tests** to ensure no degradation
- [ ] **End-to-end tests** for complete user workflows
- [ ] **Rollback tests** to ensure clean rollback capability

### Post-Migration Testing
- [ ] **Production monitoring** setup and validation
- [ ] **User acceptance testing** with real users
- [ ] **Performance monitoring** and optimization
- [ ] **Error rate monitoring** and alerting

## 🚀 Testing Automation

### 1. CI/CD Pipeline Integration
- **Automated testing** on every commit
- **Performance regression** detection
- **Security scanning** integration
- **Automated deployment** after testing

### 2. Test Data Management
- **Synthetic test data** generation
- **Production data anonymization** for testing
- **Test environment** isolation
- **Data cleanup** after tests

### 3. Monitoring and Alerting
- **Test failure alerts** for critical paths
- **Performance regression** alerts
- **Security vulnerability** alerts
- **Coverage reporting** and tracking

## 📊 Success Metrics

### Testing Coverage
- [ ] **Unit test coverage** ≥ 90%
- [ ] **Integration test coverage** ≥ 80%
- [ ] **End-to-end test coverage** ≥ 70%
- [ ] **Security test coverage** ≥ 95%

### Performance Metrics
- [ ] **Response time** ≤ existing system
- [ ] **Throughput** ≥ existing system
- [ ] **Error rate** ≤ existing system
- [ ] **Resource usage** ≤ existing system

### Quality Metrics
- [ ] **Zero critical bugs** in production
- [ ] **User satisfaction** maintained or improved
- [ ] **Support ticket volume** maintained or reduced
- [ ] **System uptime** ≥ 99.9%

## 🔍 Next Steps

1. **Review testing strategy** and provide feedback
2. **Approve testing approach** and coverage requirements
3. **Set up testing environment** and automation
4. **Begin test development** for critical components
5. **Plan testing timeline** and resource allocation 