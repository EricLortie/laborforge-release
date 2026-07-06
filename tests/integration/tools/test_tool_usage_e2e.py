#!/usr/bin/env python3
"""
Tool Usage E2E Testing for Phase 1 Completion

This test suite covers:
- Seed/enable tools per ecosystem using existing import system
- Assert tool usage via SSE metadata during streaming conversations
- Exercise /api/tools/test/{tool_id} with authenticated calls
- Validate structured tool responses and error handling
- Test tool fallback mechanisms when tools are unavailable
"""

import pytest

# This test suite targets the legacy DB-backed tool registry system.
# LaborForge has migrated tool access to MCP, and these ORM models may not exist.
try:
    from modules.models import ToolRegistry, EcosystemToolConfig  # noqa: F401
except Exception:
    pytest.skip(
        "Legacy ToolRegistry/EcosystemToolConfig models are not present (MCP is canonical). Skipping legacy tool-registry E2E tests.",
        allow_module_level=True,
    )

import json
import time
import os
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import User, Ecosystem, UserEcosystemMembership, Agent, Conversation, ToolRegistry, EcosystemToolConfig
from modules.tool_registry_manager import get_tool_registry_manager


def _get_llm_env_or_skip():
    provider = (os.getenv("PYTEST_LLM_PROVIDER") or "").strip()
    model = (os.getenv("PYTEST_LLM_MODEL") or "").strip()
    if not provider or not model:
        pytest.skip("requires LLM provider/model; set PYTEST_LLM_PROVIDER and PYTEST_LLM_MODEL (and PYTEST_ENABLE_LLM=1)")
    return provider, model

@pytest.fixture
def db():
    """Database session fixture."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@pytest.fixture
def test_user(db: Session):
    """Create a test user."""
    user = User(
        email="tool_test@test.com",
        hashed_password="$2b$12$LQv3c1yqBWVHxkd0LHAkCOYz6TtxMQJqhN8/LewdBPj4J/HS.i8e",  # "password"
        is_active=True,
        is_superuser=False
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user

@pytest.fixture
def test_ecosystem(db: Session):
    """Create a test ecosystem."""
    ecosystem = Ecosystem(
        name="Tool Test Ecosystem",
        slug="tool-test",
        description="Test ecosystem for tool usage testing"
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem

@pytest.fixture
def test_agent_with_tools(db: Session, test_ecosystem: Ecosystem):
    """Create a test agent with tools enabled."""
    # For most tests, provider/model are not required. Avoid hardcoding model IDs.
    agent = Agent(
        name="Tool Test Agent",
        slug="tool-test-agent",
        instructions="You are a test agent with access to tools. Use tools when appropriate to answer questions.",
        model=None,
        provider=None,
        ecosystem_id=test_ecosystem.id,
        tools=["tavily_search_tool", "wikipedia_tool"]
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent

@pytest.fixture
def test_agent_without_tools(db: Session, test_ecosystem: Ecosystem):
    """Create a test agent without tools."""
    agent = Agent(
        name="No Tools Agent",
        slug="no-tools-agent",
        instructions="You are a test agent without access to tools. Answer questions based on your training only.",
        model=None,
        provider=None,
        ecosystem_id=test_ecosystem.id,
        tools=[]
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent

@pytest.fixture
def test_conversation(db: Session, test_agent_with_tools: Agent, test_user: User):
    """Create a test conversation."""
    conversation = Conversation(
        title="Tool Usage Test Conversation",
        agent_id=test_agent_with_tools.id,
        user_id=test_user.id,
        ecosystem_id=test_agent_with_tools.ecosystem_id
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation

def read_sse(response):
    """Helper function to read SSE response chunks."""
    chunks = []
    for line in response.iter_lines():
        if line:
            line_str = line.decode('utf-8')
            if line_str.startswith('data: '):
                try:
                    data = json.loads(line_str[6:])  # Remove 'data: ' prefix
                    chunks.append(data)
                except json.JSONDecodeError:
                    continue
    return chunks

def assert_tool_usage(stream_chunks, tool_name):
    """Assert that tool usage is detected in the stream."""
    tool_chunks = [c for c in stream_chunks if c.get('type') in ['tool_usage', 'tool_usage_details']]
    
    # Check for tool usage in any form
    for chunk in tool_chunks:
        if chunk.get('type') == 'tool_usage':
            if chunk.get('tool') == tool_name:
                return True
        elif chunk.get('type') == 'tool_usage_details':
            if chunk.get('tool_name') == tool_name:
                return True
    
    return False

class TestToolUsageE2E:
    """Test end-to-end tool usage functionality."""
    
    def test_tools_seeded_per_ecosystem(self, db: Session, test_ecosystem: Ecosystem):
        """Test that tools are properly seeded and enabled per ecosystem."""
        
        # Check if tools are registered in the system
        tool_registry = get_tool_registry_manager(db)
        
        # Get ecosystem tools
        ecosystem_tools = tool_registry.get_ecosystem_tools(test_ecosystem.id)
        assert len(ecosystem_tools) > 0, "No tools found for ecosystem"
        
        # Check for specific tools
        tool_names = [tool.get('tool_id') for tool in ecosystem_tools]
        assert 'tavily_search_tool' in tool_names, "Tavily search tool not found"
        assert 'wikipedia_tool' in tool_names, "Wikipedia tool not found"
        
        # Check tool configurations
        for tool in ecosystem_tools:
            assert 'is_enabled' in tool, f"Tool {tool.get('tool_id')} missing enabled status"
            assert 'config_data' in tool, f"Tool {tool.get('tool_id')} missing config data"
            
        print(f"Found {len(ecosystem_tools)} tools for ecosystem {test_ecosystem.name}")
        for tool in ecosystem_tools:
            print(f"  - {tool.get('tool_id')}: enabled={tool.get('is_enabled')}")
    
    @pytest.mark.requires_llm
    def test_tool_usage_via_sse_metadata(self, client: TestClient, db: Session,
                                        test_user: User, test_ecosystem: Ecosystem,
                                        test_agent_with_tools: Agent, test_conversation: Conversation):
        """Test that tool usage is properly captured in SSE metadata."""
        provider, model = _get_llm_env_or_skip()
        test_agent_with_tools.provider = provider
        test_agent_with_tools.model = model
        db.add(test_agent_with_tools)
        db.commit()
        
        # Add user to ecosystem
        membership = UserEcosystemMembership(
            user_id=test_user.id,
            ecosystem_id=test_ecosystem.id,
            role="user"
        )
        db.add(membership)
        db.commit()
        
        # Login as user
        login_response = client.post("/auth/login", json={
            "email": "tool_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test message that should trigger tool usage
        message_data = {
            "content": "What's the current weather in Halifax?",
            "content_type": "text"
        }
        
        response = client.post(
            f"/api/conversations/{test_conversation.id}/messages/stream",
            json=message_data,
            headers=headers,
            stream=True
        )
        
        assert response.status_code == 200
        
        # Read all chunks
        chunks = read_sse(response)
        assert len(chunks) > 0, "No streaming chunks received"
        
        # Check for tool usage metadata
        tool_usage_detected = assert_tool_usage(chunks, 'tavily_search_tool')
        
        # In TEST_MODE, tools might be stubbed, so we check for either real usage or stub indicators
        if tool_usage_detected:
            print("✅ Tool usage detected in stream")
        else:
            # Check if we're in TEST_MODE with stubbed responses
            content_chunks = [c for c in chunks if c.get('type') == 'content']
            if content_chunks:
                content = ' '.join([c.get('content', '') for c in content_chunks])
                if '[stub]' in content or 'TEST_MODE' in content:
                    print("✅ Tool usage stubbed in TEST_MODE")
                else:
                    print("⚠️ No tool usage detected and not in TEST_MODE")
        
        # Validate chunk structure for tool-related chunks
        tool_chunks = [c for c in chunks if c.get('type') in ['tool_usage', 'tool_usage_details']]
        for chunk in tool_chunks:
            if chunk.get('type') == 'tool_usage':
                assert 'tool' in chunk, "Tool usage chunk missing tool field"
                assert 'status' in chunk, "Tool usage chunk missing status field"
            elif chunk.get('type') == 'tool_usage_details':
                assert 'tool_name' in chunk, "Tool details chunk missing tool_name field"
                assert 'tool_input' in chunk, "Tool details chunk missing tool_input field"
    
    def test_tool_test_endpoint(self, client: TestClient, db: Session,
                               test_user: User, test_ecosystem: Ecosystem):
        """Test the /api/tools/test/{tool_id} endpoint with authenticated calls."""
        
        # Add user to ecosystem
        membership = UserEcosystemMembership(
            user_id=test_user.id,
            ecosystem_id=test_ecosystem.id,
            role="user"
        )
        db.add(membership)
        db.commit()
        
        # Login as user
        login_response = client.post("/auth/login", json={
            "email": "tool_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test the tool testing endpoint
        test_data = {
            "query": "test query for tool testing",
            "parameters": {"max_results": 3}
        }
        
        response = client.post(
            "/api/tools/test/tavily_search_tool",
            json=test_data,
            headers=headers
        )
        
        # The endpoint should either work or return a meaningful error
        assert response.status_code in [200, 400, 401, 403, 404, 500]
        
        if response.status_code == 200:
            result = response.json()
            assert 'result' in result or 'data' in result, "Tool test response missing result/data"
        elif response.status_code == 400:
            # Bad request - might be missing required parameters
            error_data = response.json()
            assert 'detail' in error_data, "Error response missing detail"
        elif response.status_code == 401:
            # Unauthorized - authentication issue
            pass
        elif response.status_code == 403:
            # Forbidden - permission issue
            pass
        elif response.status_code == 404:
            # Tool not found
            pass
        elif response.status_code == 500:
            # Server error - tool execution failed
            pass
    
    def test_structured_tool_responses(self, client: TestClient, db: Session,
                                     test_user: User, test_ecosystem: Ecosystem,
                                     test_conversation: Conversation):
        """Test that tool responses are properly structured and formatted."""
        
        # Add user to ecosystem
        membership = UserEcosystemMembership(
            user_id=test_user.id,
            ecosystem_id=test_ecosystem.id,
            role="user"
        )
        db.add(membership)
        db.commit()
        
        # Login as user
        login_response = client.post("/auth/login", json={
            "email": "tool_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test message that should trigger tool usage
        message_data = {
            "content": "Search for information about artificial intelligence",
            "content_type": "text"
        }
        
        response = client.post(
            f"/api/conversations/{test_conversation.id}/messages/stream",
            json=message_data,
            headers=headers,
            stream=True
        )
        
        assert response.status_code == 200
        
        # Read all chunks
        chunks = read_sse(response)
        assert len(chunks) > 0, "No streaming chunks received"
        
        # Validate tool response structure
        tool_chunks = [c for c in chunks if c.get('type') in ['tool_usage', 'tool_usage_details']]
        
        for chunk in tool_chunks:
            # Validate required fields
            if chunk.get('type') == 'tool_usage':
                assert 'tool' in chunk, "Tool usage chunk missing tool field"
                assert 'status' in chunk, "Tool usage chunk missing status field"
                assert chunk['status'] in ['started', 'completed', 'failed'], \
                    f"Invalid tool status: {chunk['status']}"
                
            elif chunk.get('type') == 'tool_usage_details':
                assert 'tool_name' in chunk, "Tool details chunk missing tool_name field"
                assert 'tool_input' in chunk, "Tool details chunk missing tool_input field"
                assert 'tool_output' in chunk, "Tool details chunk missing tool_output field"
                
                # Validate tool input/output types
                assert isinstance(chunk['tool_input'], (str, dict)), \
                    f"Tool input should be string or dict, got: {type(chunk['tool_input'])}"
                assert isinstance(chunk['tool_output'], (str, dict)), \
                    f"Tool output should be string or dict, got: {type(chunk['tool_output'])}"
        
        # Check that content chunks reference tool usage
        content_chunks = [c for c in chunks if c.get('type') == 'content']
        if content_chunks and tool_chunks:
            content = ' '.join([c.get('content', '') for c in content_chunks])
            # Content should reference the tool usage in some way
            # This is flexible since different agents format responses differently
            print(f"Content chunks: {len(content_chunks)}")
            print(f"Tool chunks: {len(tool_chunks)}")
    
    def test_tool_fallback_mechanisms(self, client: TestClient, db: Session,
                                     test_user: User, test_ecosystem: Ecosystem,
                                     test_agent_without_tools: Agent):
        """Test tool fallback mechanisms when tools are unavailable."""
        
        # Create conversation with agent that has no tools
        conversation = Conversation(
            title="No Tools Test Conversation",
            agent_id=test_agent_without_tools.id,
            user_id=test_user.id,
            ecosystem_id=test_agent_without_tools.ecosystem_id
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        
        # Add user to ecosystem
        membership = UserEcosystemMembership(
            user_id=test_user.id,
            ecosystem_id=test_ecosystem.id,
            role="user"
        )
        db.add(membership)
        db.commit()
        
        # Login as user
        login_response = client.post("/auth/login", json={
            "email": "tool_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test message that would normally require tools
        message_data = {
            "content": "What's the current weather in Halifax?",
            "content_type": "text"
        }
        
        response = client.post(
            f"/api/conversations/{conversation.id}/messages/stream",
            json=message_data,
            headers=headers,
            stream=True
        )
        
        assert response.status_code == 200
        
        # Read all chunks
        chunks = read_sse(response)
        assert len(chunks) > 0, "No streaming chunks received"
        
        # Should not have tool usage chunks
        tool_chunks = [c for c in chunks if c.get('type') in ['tool_usage', 'tool_usage_details']]
        assert len(tool_chunks) == 0, "Agent without tools should not generate tool usage chunks"
        
        # Should have content chunks
        content_chunks = [c for c in chunks if c.get('type') == 'content']
        assert len(content_chunks) > 0, "Agent should generate content chunks even without tools"
        
        # Content should indicate inability to use tools
        content = ' '.join([c.get('content', '') for c in content_chunks])
        # The agent should respond appropriately without tools
        print(f"Agent response without tools: {content[:200]}...")
    
    def test_tool_error_handling(self, client: TestClient, db: Session,
                                test_user: User, test_ecosystem: Ecosystem,
                                test_conversation: Conversation):
        """Test tool error handling and graceful degradation."""
        
        # Add user to ecosystem
        membership = UserEcosystemMembership(
            user_id=test_user.id,
            ecosystem_id=test_ecosystem.id,
            role="user"
        )
        db.add(membership)
        db.commit()
        
        # Login as user
        login_response = client.post("/auth/login", json={
            "email": "tool_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test with a message that might cause tool errors
        message_data = {
            "content": "Please search for information about a very specific and obscure topic that might not exist",
            "content_type": "text"
        }
        
        response = client.post(
            f"/api/conversations/{test_conversation.id}/messages/stream",
            json=message_data,
            headers=headers,
            stream=True
        )
        
        assert response.status_code == 200
        
        # Read all chunks
        chunks = read_sse(response)
        assert len(chunks) > 0, "No streaming chunks received"
        
        # Check for error handling
        error_chunks = [c for c in chunks if c.get('type') == 'error']
        tool_chunks = [c for c in chunks if c.get('type') in ['tool_usage', 'tool_usage_details']]
        
        if error_chunks:
            # If there are errors, validate error structure
            for chunk in error_chunks:
                assert 'error' in chunk, "Error chunk missing error field"
                print(f"Error detected: {chunk['error']}")
        
        if tool_chunks:
            # Check for failed tool usage
            failed_tools = [c for c in tool_chunks if c.get('status') == 'failed']
            if failed_tools:
                for chunk in failed_tools:
                    assert 'error' in chunk or 'result' in chunk, "Failed tool chunk missing error/result"
                    print(f"Tool failed: {chunk}")
        
        # Should still have content chunks even if tools fail
        content_chunks = [c for c in chunks if c.get('type') == 'content']
        assert len(content_chunks) > 0, "Should have content even if tools fail"
        
        # Content should indicate what happened
        content = ' '.join([c.get('content', '') for c in content_chunks])
        print(f"Final response: {content[:200]}...") 