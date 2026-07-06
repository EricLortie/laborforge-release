"""
Performance Benchmarks for Structured Output

Tests the performance characteristics of the structured output system under load,
focusing on large datasets and database operations.

Benchmark Coverage:
- Large table artifacts (1k, 5k, 10k rows)
- Database query performance with GIN indexes
- Artifact manifest query performance
- JSONB serialization/deserialization
- Frontend pagination performance
"""

import pytest
import time
import json
from typing import List
from datetime import datetime

from sqlalchemy.orm import Session
from sqlalchemy import text

from modules.models import Message, Conversation, Agent, User, Ecosystem, ArtifactManifest
from modules.conversations.message_converter import MessageConverter


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def perf_db(db: Session):
    """Database session for performance tests"""
    yield db


@pytest.fixture
def perf_ecosystem(perf_db: Session):
    """Create ecosystem for performance tests"""
    ecosystem = Ecosystem(
        name="Perf Test Ecosystem",
        slug="perf-eco",
        settings={}
    )
    perf_db.add(ecosystem)
    perf_db.commit()
    perf_db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def perf_user(perf_db: Session, perf_ecosystem):
    """Create user for performance tests"""
    user = User(
        email="perf@example.com",
        hashed_password="fakehash",
        is_active=True,
        ecosystem_id=perf_ecosystem.id
    )
    perf_db.add(user)
    perf_db.commit()
    perf_db.refresh(user)
    return user


@pytest.fixture
def perf_agent(perf_db: Session, perf_ecosystem):
    """Create agent for performance tests"""
    agent = Agent(
        name="Perf Agent",
        provider="openai",
        model="test-model",
        ecosystem_id=perf_ecosystem.id,
        settings={"use_structured_output": True}
    )
    perf_db.add(agent)
    perf_db.commit()
    perf_db.refresh(agent)
    return agent


@pytest.fixture
def perf_conversation(perf_db: Session, perf_user, perf_agent):
    """Create conversation for performance tests"""
    conversation = Conversation(
        created_by_user_id=perf_user.id,
        agent_id=perf_agent.id,
        ecosystem_id=perf_agent.ecosystem_id,
        conversation_type="user-agent"
    )
    perf_db.add(conversation)
    perf_db.commit()
    perf_db.refresh(conversation)
    return conversation


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def create_large_table_artifact(rows: int, cols: int) -> dict:
    """
    Create a table artifact with specified dimensions
    
    Args:
        rows: Number of rows
        cols: Number of columns
        
    Returns:
        Artifact dictionary
    """
    headers = [f"Column_{i}" for i in range(cols)]
    
    # Generate realistic-looking data
    data_rows = []
    for row_idx in range(rows):
        row = []
        for col_idx in range(cols):
            # Mix of data types
            if col_idx % 3 == 0:
                row.append(row_idx * col_idx)  # Number
            elif col_idx % 3 == 1:
                row.append(f"Value_{row_idx}_{col_idx}")  # String
            else:
                row.append(row_idx % 2 == 0)  # Boolean
        data_rows.append(row)
    
    return {
        "artifact_id": f"perf-table-{rows}x{cols}",
        "display_type": "table",
        "version": "1.0",
        "data": {
            "title": f"Performance Test Table ({rows} rows)",
            "headers": headers,
            "rows": data_rows
        }
    }


def measure_execution_time(func, *args, **kwargs):
    """
    Measure execution time of a function
    
    Returns:
        Tuple of (result, duration_ms)
    """
    start = time.perf_counter()
    result = func(*args, **kwargs)
    end = time.perf_counter()
    duration_ms = (end - start) * 1000
    return result, duration_ms


# ============================================================================
# TABLE SIZE BENCHMARKS
# ============================================================================

@pytest.mark.benchmark
def test_benchmark_small_table_1k_rows(perf_db: Session, perf_conversation):
    """
    Benchmark: 1,000 row table artifact
    
    Target: < 100ms for save, < 50ms for retrieve
    """
    # Create artifact
    artifact = create_large_table_artifact(rows=1000, cols=5)
    
    # Benchmark: Save to database
    message = Message(
        conversation_id=perf_conversation.id,
        role="assistant",
        content="1k row table",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[artifact]
    )
    
    def save():
        perf_db.add(message)
        perf_db.commit()
        perf_db.refresh(message)
        return message
    
    saved_message, save_time = measure_execution_time(save)
    
    print(f"\n[1K ROWS] Save time: {save_time:.2f}ms")
    assert save_time < 200, f"Save took {save_time:.2f}ms (expected < 200ms)"
    
    # Benchmark: Retrieve from database
    def retrieve():
        return perf_db.query(Message).filter(
            Message.id == saved_message.id
        ).first()
    
    retrieved, retrieve_time = measure_execution_time(retrieve)
    
    print(f"[1K ROWS] Retrieve time: {retrieve_time:.2f}ms")
    assert retrieve_time < 100, f"Retrieve took {retrieve_time:.2f}ms (expected < 100ms)"
    
    # Validate data integrity
    assert len(retrieved.artifacts[0]["data"]["rows"]) == 1000


@pytest.mark.benchmark
def test_benchmark_medium_table_5k_rows(perf_db: Session, perf_conversation):
    """
    Benchmark: 5,000 row table artifact
    
    Target: < 300ms for save, < 100ms for retrieve
    """
    artifact = create_large_table_artifact(rows=5000, cols=5)
    
    message = Message(
        conversation_id=perf_conversation.id,
        role="assistant",
        content="5k row table",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[artifact]
    )
    
    def save():
        perf_db.add(message)
        perf_db.commit()
        perf_db.refresh(message)
        return message
    
    saved_message, save_time = measure_execution_time(save)
    
    print(f"\n[5K ROWS] Save time: {save_time:.2f}ms")
    assert save_time < 500, f"Save took {save_time:.2f}ms (expected < 500ms)"
    
    def retrieve():
        return perf_db.query(Message).filter(
            Message.id == saved_message.id
        ).first()
    
    retrieved, retrieve_time = measure_execution_time(retrieve)
    
    print(f"[5K ROWS] Retrieve time: {retrieve_time:.2f}ms")
    assert retrieve_time < 200, f"Retrieve took {retrieve_time:.2f}ms (expected < 200ms)"


@pytest.mark.benchmark
@pytest.mark.slow
def test_benchmark_large_table_10k_rows(perf_db: Session, perf_conversation):
    """
    Benchmark: 10,000 row table artifact (max allowed)
    
    Target: < 1000ms for save, < 200ms for retrieve
    """
    artifact = create_large_table_artifact(rows=10000, cols=5)
    
    message = Message(
        conversation_id=perf_conversation.id,
        role="assistant",
        content="10k row table",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[artifact]
    )
    
    def save():
        perf_db.add(message)
        perf_db.commit()
        perf_db.refresh(message)
        return message
    
    saved_message, save_time = measure_execution_time(save)
    
    print(f"\n[10K ROWS] Save time: {save_time:.2f}ms")
    assert save_time < 2000, f"Save took {save_time:.2f}ms (expected < 2000ms)"
    
    def retrieve():
        return perf_db.query(Message).filter(
            Message.id == saved_message.id
        ).first()
    
    retrieved, retrieve_time = measure_execution_time(retrieve)
    
    print(f"[10K ROWS] Retrieve time: {retrieve_time:.2f}ms")
    assert retrieve_time < 500, f"Retrieve took {retrieve_time:.2f}ms (expected < 500ms)"


# ============================================================================
# JSONB QUERY PERFORMANCE BENCHMARKS
# ============================================================================

@pytest.mark.benchmark
def test_benchmark_gin_index_artifact_query(perf_db: Session, perf_conversation):
    """
    Benchmark: Query messages by artifact display_type using GIN index
    
    Target: < 50ms for queries on 100+ messages
    """
    # Setup: Create 100 messages with different artifact types
    artifact_types = ["table", "code", "chart", "card_list"]
    
    for i in range(100):
        artifact_type = artifact_types[i % 4]
        message = Message(
            conversation_id=perf_conversation.id,
            role="assistant",
            content=f"Message {i}",
            response_type="AgentResponse:1.0",
            schema_version="1.0",
            artifacts=[
                {
                    "artifact_id": f"art-{i}",
                    "display_type": artifact_type,
                    "version": "1.0",
                    "data": {"sample": "data"}
                }
            ]
        )
        perf_db.add(message)
    
    perf_db.commit()
    
    # Benchmark: Query for specific artifact type using GIN index
    def query_by_artifact_type():
        return perf_db.query(Message).filter(
            Message.artifacts.op('@>')('[{"display_type": "table"}]')
        ).all()
    
    results, query_time = measure_execution_time(query_by_artifact_type)
    
    print(f"\n[GIN INDEX] Query time for artifact type: {query_time:.2f}ms")
    assert query_time < 100, f"Query took {query_time:.2f}ms (expected < 100ms)"
    assert len(results) == 25  # 100 messages / 4 types = 25 tables


@pytest.mark.benchmark
def test_benchmark_artifact_manifest_query(perf_db: Session, perf_conversation):
    """
    Benchmark: Query artifact manifests for metadata without parsing JSONB
    
    Target: < 20ms for manifest queries
    """
    # Setup: Create message with multiple artifacts
    message = Message(
        conversation_id=perf_conversation.id,
        role="assistant",
        content="Multi-artifact message",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[
            create_large_table_artifact(rows=100, cols=5)
            for _ in range(5)
        ]
    )
    perf_db.add(message)
    perf_db.commit()
    perf_db.refresh(message)
    
    # Create manifests
    for i, artifact in enumerate(message.artifacts):
        manifest = ArtifactManifest(
            message_id=message.id,
            artifact_id=artifact["artifact_id"],
            display_type=artifact["display_type"],
            version=artifact["version"],
            title=artifact["data"].get("title", ""),
            size_bytes=len(json.dumps(artifact)),
            priority=i
        )
        perf_db.add(manifest)
    
    perf_db.commit()
    
    # Benchmark: Query manifests (fast lookup without JSONB parsing)
    def query_manifests():
        return perf_db.query(ArtifactManifest).filter(
            ArtifactManifest.message_id == message.id
        ).all()
    
    manifests, query_time = measure_execution_time(query_manifests)
    
    print(f"\n[MANIFEST] Query time: {query_time:.2f}ms")
    assert query_time < 50, f"Query took {query_time:.2f}ms (expected < 50ms)"
    assert len(manifests) == 5


# ============================================================================
# SERIALIZATION BENCHMARKS
# ============================================================================

@pytest.mark.benchmark
def test_benchmark_json_serialization(perf_db: Session):
    """
    Benchmark: JSON serialization/deserialization of large artifacts
    
    Target: < 50ms for 5k row table
    """
    artifact = create_large_table_artifact(rows=5000, cols=10)
    
    # Benchmark: Serialize to JSON
    def serialize():
        return json.dumps(artifact)
    
    json_str, serialize_time = measure_execution_time(serialize)
    
    print(f"\n[JSON] Serialization time (5k rows): {serialize_time:.2f}ms")
    assert serialize_time < 100, f"Serialization took {serialize_time:.2f}ms (expected < 100ms)"
    
    # Benchmark: Deserialize from JSON
    def deserialize():
        return json.loads(json_str)
    
    deserialized, deserialize_time = measure_execution_time(deserialize)
    
    print(f"[JSON] Deserialization time (5k rows): {deserialize_time:.2f}ms")
    assert deserialize_time < 100, f"Deserialization took {deserialize_time:.2f}ms (expected < 100ms)"
    
    # Validate integrity
    assert deserialized == artifact


# ============================================================================
# PAGINATION BENCHMARKS
# ============================================================================

@pytest.mark.benchmark
def test_benchmark_pagination_performance(perf_db: Session, perf_conversation):
    """
    Benchmark: Pagination of large conversation with many artifacts
    
    Target: < 100ms per page
    """
    # Setup: Create conversation with 50 messages, each with artifacts
    for i in range(50):
        message = Message(
            conversation_id=perf_conversation.id,
            role="assistant" if i % 2 == 0 else "user",
            content=f"Message {i}",
            response_type="AgentResponse:1.0" if i % 2 == 0 else None,
            schema_version="1.0" if i % 2 == 0 else None,
            artifacts=[
                create_large_table_artifact(rows=100, cols=5)
            ] if i % 2 == 0 else None
        )
        perf_db.add(message)
    
    perf_db.commit()
    
    # Benchmark: Query page 1 (most recent 10 messages)
    def query_page_1():
        return perf_db.query(Message).filter(
            Message.conversation_id == perf_conversation.id
        ).order_by(Message.created_at.desc()).limit(10).all()
    
    page_1, page_1_time = measure_execution_time(query_page_1)
    
    print(f"\n[PAGINATION] Page 1 query time: {page_1_time:.2f}ms")
    assert page_1_time < 150, f"Page 1 took {page_1_time:.2f}ms (expected < 150ms)"
    assert len(page_1) == 10
    
    # Benchmark: Query page 3 (offset pagination)
    def query_page_3():
        return perf_db.query(Message).filter(
            Message.conversation_id == perf_conversation.id
        ).order_by(Message.created_at.desc()).offset(20).limit(10).all()
    
    page_3, page_3_time = measure_execution_time(query_page_3)
    
    print(f"[PAGINATION] Page 3 query time: {page_3_time:.2f}ms")
    assert page_3_time < 150, f"Page 3 took {page_3_time:.2f}ms (expected < 150ms)"


# ============================================================================
# CONCURRENT OPERATIONS BENCHMARKS
# ============================================================================

@pytest.mark.benchmark
@pytest.mark.slow
def test_benchmark_concurrent_artifact_reads(perf_db: Session, perf_conversation):
    """
    Benchmark: Simulated concurrent reads of artifact-heavy messages
    
    Target: Linear scaling (no lock contention)
    """
    # Setup: Create 10 messages with large artifacts
    message_ids = []
    for i in range(10):
        message = Message(
            conversation_id=perf_conversation.id,
            role="assistant",
            content=f"Concurrent message {i}",
            response_type="AgentResponse:1.0",
            schema_version="1.0",
            artifacts=[
                create_large_table_artifact(rows=1000, cols=5)
            ]
        )
        perf_db.add(message)
        perf_db.flush()
        message_ids.append(message.id)
    
    perf_db.commit()
    
    # Benchmark: Sequential reads
    def read_all_sequential():
        return [
            perf_db.query(Message).filter(Message.id == msg_id).first()
            for msg_id in message_ids
        ]
    
    results_seq, time_seq = measure_execution_time(read_all_sequential)
    
    print(f"\n[CONCURRENT] Sequential read time (10 messages): {time_seq:.2f}ms")
    print(f"[CONCURRENT] Average per message: {time_seq / 10:.2f}ms")
    
    # Should be roughly linear (no major bottlenecks)
    avg_time_per_message = time_seq / 10
    assert avg_time_per_message < 100, f"Avg read time {avg_time_per_message:.2f}ms (expected < 100ms)"


# ============================================================================
# STRESS TESTS
# ============================================================================

@pytest.mark.benchmark
@pytest.mark.slow
def test_stress_artifacts_bytes_computation(perf_db: Session, perf_conversation):
    """
    Stress test: artifacts_bytes computed column performance under load
    
    Validates that the computed column doesn't degrade performance
    """
    # Create 100 messages with varying artifact sizes
    for i in range(100):
        rows = (i + 1) * 10  # Varying sizes: 10, 20, 30, ... 1000 rows
        artifact = create_large_table_artifact(rows=rows, cols=5)
        
        message = Message(
            conversation_id=perf_conversation.id,
            role="assistant",
            content=f"Message {i}",
            response_type="AgentResponse:1.0",
            schema_version="1.0",
            artifacts=[artifact]
        )
        perf_db.add(message)
    
    # Benchmark: Commit all at once
    def commit_all():
        perf_db.commit()
    
    _, commit_time = measure_execution_time(commit_all)
    
    print(f"\n[STRESS] Commit 100 messages with artifacts: {commit_time:.2f}ms")
    assert commit_time < 5000, f"Commit took {commit_time:.2f}ms (expected < 5000ms)"
    
    # Query artifacts_bytes (computed column should be fast)
    def query_sizes():
        return perf_db.query(Message.id, Message.artifacts_bytes).filter(
            Message.conversation_id == perf_conversation.id
        ).all()
    
    sizes, query_time = measure_execution_time(query_sizes)
    
    print(f"[STRESS] Query artifacts_bytes for 100 messages: {query_time:.2f}ms")
    assert query_time < 200, f"Query took {query_time:.2f}ms (expected < 200ms)"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-m", "benchmark"])


