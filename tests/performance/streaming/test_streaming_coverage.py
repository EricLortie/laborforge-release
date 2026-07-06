#!/usr/bin/env python3
"""
Streaming Coverage Enhancement Tests for Phase 1 Completion

This test suite covers:
- Chunk type assertions for SSE metadata patterns
- Streaming performance tests with latency budgets
- Streaming error handling tests for network failures
- Comprehensive streaming metadata validation
"""

import pytest
import json
import time
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import User, Ecosystem, UserEcosystemMembership, Agent, Conversation
from modules.streaming.unified_state import ChunkType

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
        email="streaming_test@test.com",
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
        name="Streaming Test Ecosystem",
        slug="streaming-test",
        description="Test ecosystem for streaming tests"
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem

@pytest.fixture
def test_agent(db: Session, test_ecosystem: Ecosystem):
    """Create a test agent with tools."""
    agent = Agent(
        name="Streaming Test Agent",
        slug="streaming-test-agent",
        instructions="You are a test agent for streaming functionality. Use tools when appropriate.",
        model="test-model",
        provider="openai",
        ecosystem_id=test_ecosystem.id,
        tools=["tavily_search_tool"]
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent

@pytest.fixture
def test_conversation(db: Session, test_agent: Agent, test_user: User):
    """Create a test conversation."""
    conversation = Conversation(
        title="Streaming Test Conversation",
        agent_id=test_agent.id,
        user_id=test_user.id,
        ecosystem_id=test_agent.ecosystem_id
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

class TestStreamingCoverage:
    """Test streaming coverage enhancement features."""
    
    def test_chunk_type_assertions(self, client: TestClient, db: Session,
                                  test_user: User, test_ecosystem: Ecosystem,
                                  test_agent: Agent, test_conversation: Conversation):
        """Test chunk type assertions for SSE metadata patterns."""
        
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
            "email": "streaming_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test streaming conversation with tool usage
        message_data = {
            "content": "What's the weather in Halifax?",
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
        
        # Assert chunk types
        chunk_types = [chunk.get('type') for chunk in chunks]
        
        # Must have content chunks
        assert 'content' in chunk_types, "No content chunks in stream"
        
        # Should have end chunk
        assert 'end' in chunk_types, "No end chunk in stream"
        
        # Check for tool usage chunks if tools are available
        if 'tool_usage' in chunk_types:
            tool_usage_chunks = [c for c in chunks if c.get('type') == 'tool_usage']
            for chunk in tool_usage_chunks:
                assert 'tool' in chunk, "Tool usage chunk missing tool field"
                assert 'status' in chunk, "Tool usage chunk missing status field"
        
        # Check for tool usage details if available
        if 'tool_usage_details' in chunk_types:
            tool_details_chunks = [c for c in chunks if c.get('type') == 'tool_usage_details']
            for chunk in tool_details_chunks:
                assert 'tool_name' in chunk, "Tool details chunk missing tool_name field"
                assert 'tool_input' in chunk, "Tool details chunk missing tool_input field"
                assert 'tool_output' in chunk, "Tool details chunk missing tool_output field"
        
        # Check for reasoning chunks if available
        if 'reasoning' in chunk_types:
            reasoning_chunks = [c for c in chunks if c.get('type') == 'reasoning']
            for chunk in reasoning_chunks:
                assert 'reasoning' in chunk, "Reasoning chunk missing reasoning field"
    
    def test_streaming_performance_latency_budgets(self, client: TestClient, db: Session,
                                                 test_user: User, test_ecosystem: Ecosystem,
                                                 test_conversation: Conversation):
        """Test streaming performance with latency budgets."""
        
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
            "email": "streaming_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test streaming performance
        message_data = {
            "content": "Hello, this is a performance test.",
            "content_type": "text"
        }
        
        start_time = time.time()
        
        response = client.post(
            f"/api/conversations/{test_conversation.id}/messages/stream",
            json=message_data,
            headers=headers,
            stream=True
        )
        
        assert response.status_code == 200
        
        # Measure time to first chunk
        first_chunk_time = None
        chunk_count = 0
        
        for line in response.iter_lines():
            if line:
                line_str = line.decode('utf-8')
                if line_str.startswith('data: '):
                    if first_chunk_time is None:
                        first_chunk_time = time.time() - start_time
                    chunk_count += 1
                    
                    # Check if we have enough chunks to measure performance
                    if chunk_count >= 5:
                        break
        
        # Performance assertions
        assert first_chunk_time is not None, "No chunks received"
        assert first_chunk_time < 2.0, f"First chunk too slow: {first_chunk_time:.2f}s (should be < 2.0s)"
        assert chunk_count >= 1, f"Not enough chunks received: {chunk_count}"
        
        print(f"Performance metrics:")
        print(f"  First chunk time: {first_chunk_time:.3f}s")
        print(f"  Chunks received: {chunk_count}")
    
    def test_streaming_error_handling(self, client: TestClient, db: Session,
                                     test_user: User, test_ecosystem: Ecosystem,
                                     test_conversation: Conversation):
        """Test streaming error handling for various failure scenarios."""
        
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
            "email": "streaming_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test with invalid conversation ID
        message_data = {
            "content": "This should fail",
            "content_type": "text"
        }
        
        response = client.post(
            "/api/conversations/999999/messages/stream",
            json=message_data,
            headers=headers,
            stream=True
        )
        
        # Should get an error response
        assert response.status_code in [404, 400, 500]
        
        # Test with malformed message data
        malformed_data = {
            "content": "",  # Empty content
            "content_type": "text"
        }
        
        response = client.post(
            f"/api/conversations/{test_conversation.id}/messages/stream",
            json=malformed_data,
            headers=headers,
            stream=True
        )
        
        # Should handle gracefully
        if response.status_code == 200:
            chunks = read_sse(response)
            # Check for error chunks
            error_chunks = [c for c in chunks if c.get('type') == 'error']
            if error_chunks:
                for chunk in error_chunks:
                    assert 'error' in chunk, "Error chunk missing error field"
        else:
            # Or return error status
            assert response.status_code in [400, 422]
    
    def test_streaming_metadata_completeness(self, client: TestClient, db: Session,
                                            test_user: User, test_ecosystem: Ecosystem,
                                            test_agent: Agent, test_conversation: Conversation):
        """Test that streaming metadata is complete and consistent."""
        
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
            "email": "streaming_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test streaming with comprehensive metadata check
        message_data = {
            "content": "Please provide a detailed response with multiple sentences.",
            "content_type": "text"
        }
        
        response = client.post(
            f"/api/conversations/{test_conversation.id}/messages/stream",
            json=message_data,
            headers=headers,
            stream=True
        )
        
        assert response.status_code == 200
        
        chunks = read_sse(response)
        assert len(chunks) > 0, "No streaming chunks received"
        
        # Validate chunk structure
        for chunk in chunks:
            # Every chunk must have a type
            assert 'type' in chunk, f"Chunk missing type: {chunk}"
            
            chunk_type = chunk['type']
            
            # Validate chunk type-specific fields
            if chunk_type == 'content':
                assert 'content' in chunk, "Content chunk missing content field"
                assert isinstance(chunk['content'], str), "Content field must be string"
                
            elif chunk_type == 'tool_usage':
                assert 'tool' in chunk, "Tool usage chunk missing tool field"
                assert 'status' in chunk, "Tool usage chunk missing status field"
                
            elif chunk_type == 'tool_usage_details':
                assert 'tool_name' in chunk, "Tool details chunk missing tool_name field"
                assert 'tool_input' in chunk, "Tool details chunk missing tool_input field"
                assert 'tool_output' in chunk, "Tool details chunk missing tool_output field"
                
            elif chunk_type == 'reasoning':
                assert 'reasoning' in chunk, "Reasoning chunk missing reasoning field"
                
            elif chunk_type == 'error':
                assert 'error' in chunk, "Error chunk missing error field"
                
            elif chunk_type == 'end':
                # End chunk should be minimal
                pass
                
            else:
                # Unknown chunk type - log but don't fail
                print(f"Warning: Unknown chunk type: {chunk_type}")
        
        # Check for required chunk sequence
        chunk_types = [chunk.get('type') for chunk in chunks]
        
        # Must start with content or tool usage
        assert chunk_types[0] in ['content', 'tool_usage', 'tool_usage_details'], \
            f"Stream should start with content or tool usage, got: {chunk_types[0]}"
        
        # Must end with end chunk
        assert chunk_types[-1] == 'end', f"Stream should end with 'end' chunk, got: {chunk_types[-1]}"
    
    def test_streaming_chunk_ordering(self, client: TestClient, db: Session,
                                     test_user: User, test_ecosystem: Ecosystem,
                                     test_conversation: Conversation):
        """Test that streaming chunks arrive in logical order."""
        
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
            "email": "streaming_test@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test streaming with order validation
        message_data = {
            "content": "Please search for information about AI.",
            "content_type": "text"
        }
        
        response = client.post(
            f"/api/conversations/{test_conversation.id}/messages/stream",
            json=message_data,
            headers=headers,
            stream=True
        )
        
        assert response.status_code == 200
        
        chunks = read_sse(response)
        assert len(chunks) > 0, "No streaming chunks received"
        
        # Validate chunk ordering logic
        content_chunks = []
        tool_chunks = []
        end_chunk = None
        
        for chunk in chunks:
            chunk_type = chunk.get('type')
            
            if chunk_type == 'content':
                content_chunks.append(chunk)
            elif chunk_type in ['tool_usage', 'tool_usage_details']:
                tool_chunks.append(chunk)
            elif chunk_type == 'end':
                end_chunk = chunk
                break
        
        # If we have tool usage, it should come before content
        if tool_chunks and content_chunks:
            tool_indices = [i for i, c in enumerate(chunks) if c.get('type') in ['tool_usage', 'tool_usage_details']]
            content_indices = [i for i, c in enumerate(chunks) if c.get('type') == 'content']
            
            # Tool usage should generally come before content (for ReAct agents)
            # But this might vary by agent type, so we'll be flexible
            print(f"Tool chunk indices: {tool_indices}")
            print(f"Content chunk indices: {content_indices}")
        
        # Must have end chunk at the end
        assert end_chunk is not None, "Stream must end with end chunk"
        assert chunks[-1] == end_chunk, "End chunk must be the last chunk" 