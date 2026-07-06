# modules/models/testing.py
"""
Testing Framework Models

This module contains models for the LaborForge testing framework:
- TestSuite: Test suite definitions and configuration
- TestExecution: Individual test run records
- BatchExecution: Batch test execution groupings
- TestPrompt: Prompt testing scenarios
- TestVariable: Variable definitions for test parameterization
- PromptGraph: Visual prompt flow definitions
- PromptGraphExecution: Prompt graph execution records
"""

from modules.models.base import (
    Base,
    Column,
    Integer,
    String,
    Float,
    Boolean,
    JSONB,
    Text,
    ForeignKey,
    TIMESTAMP,
    DECIMAL,
    func,
    ARRAY,
    relationship,
)


class TestSuite(Base):
    """Configurable test suite definitions."""
    __tablename__ = "test_suites"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, unique=True)
    slug = Column(String(255), nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)

    # Test categorization
    category = Column(String(100), nullable=False, default="system")  # system, ecosystem, agent, integration
    test_type = Column(String(100), nullable=False, default="functional")  # functional, performance, security, integration

    # Execution configuration
    execution_mode = Column(String(50), nullable=False, default="manual")  # manual, system_start, system_restart, scheduled
    schedule_cron = Column(String(100), nullable=True)  # Cron expression for scheduled execution
    is_active = Column(Boolean, default=True, nullable=False)

    # Test orchestration
    requires_agents = Column(Boolean, default=False, nullable=False)
    agent_ids = Column(JSONB, default=[], nullable=True)  # List of agent IDs to use
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Test configuration
    test_config = Column(JSONB, default={}, nullable=True)  # Test-specific configuration
    variables = Column(JSONB, default={}, nullable=True)  # Test variables and parameters
    prompts = Column(JSONB, default={}, nullable=True)  # Test prompts and instructions

    # Execution settings
    timeout_seconds = Column(Integer, default=300, nullable=False)  # 5 minutes default
    max_retries = Column(Integer, default=0, nullable=False)
    parallel_execution = Column(Boolean, default=False, nullable=False)

    # Metadata
    tags = Column(JSONB, default=[], nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    test_executions = relationship("TestExecution", back_populates="test_suite")

    def to_summary_text(self) -> str:
        """Serialize test suite for summarization."""
        # Get recent execution stats
        recent_executions = (self.test_executions or [])[-20:]
        pass_count = sum(1 for e in recent_executions if e.status == "completed" and e.failure_count == 0)
        fail_count = sum(1 for e in recent_executions if e.status == "completed" and e.failure_count > 0)
        error_count = sum(1 for e in recent_executions if e.status == "failed")

        schedule_info = f"Schedule: {self.schedule_cron}" if self.schedule_cron else "No schedule (manual only)"
        ecosystem_info = f"Ecosystem: {self.ecosystem.name}" if self.ecosystem else "Platform-wide"

        return f"""
Test Suite: {self.name}
Slug: {self.slug}
Description: {self.description or 'No description provided'}

Configuration:
- Category: {self.category}
- Type: {self.test_type}
- Execution Mode: {self.execution_mode}
- {schedule_info}
- Active: {'Yes' if self.is_active else 'No'}
- {ecosystem_info}

Execution Settings:
- Timeout: {self.timeout_seconds}s
- Max Retries: {self.max_retries}
- Parallel Execution: {'Yes' if self.parallel_execution else 'No'}
- Requires Agents: {'Yes' if self.requires_agents else 'No'}

Recent Results (last {len(recent_executions)} runs):
- Passed: {pass_count}
- Failed: {fail_count}
- Errored: {error_count}

Tags: {', '.join(self.tags or []) or 'None'}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "test_suite"

    class Config:
        from_attributes = True


class TestExecution(Base):
    """Test execution records and results."""
    __tablename__ = "test_executions"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    test_suite_id = Column(Integer, ForeignKey("test_suites.id"), nullable=False)
    execution_id = Column(String(255), nullable=False, unique=True, index=True)
    batch_execution_id = Column(String(255), ForeignKey("batch_executions.id"), nullable=True)  # If part of a batch

    # Execution context
    execution_mode = Column(String(50), nullable=False)  # manual, system_start, system_restart, scheduled
    triggered_by = Column(String(100), nullable=False)  # user, system, agent, scheduler
    triggered_by_id = Column(Integer, nullable=True)  # ID of user/agent that triggered

    # Execution status
    status = Column(String(50), nullable=False, default="pending")  # pending, running, completed, failed, cancelled
    start_time = Column(TIMESTAMP(timezone=True), nullable=True)
    end_time = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_seconds = Column(Float, nullable=True)

    # Results
    result_summary = Column(Text, nullable=True)
    success_count = Column(Integer, default=0, nullable=False)
    failure_count = Column(Integer, default=0, nullable=False)
    total_count = Column(Integer, default=0, nullable=False)

    # Detailed results
    test_results = Column(JSONB, default=[], nullable=True)  # Detailed results for each test
    logs = Column(JSONB, default=[], nullable=True)  # Execution logs
    errors = Column(JSONB, default=[], nullable=True)  # Error details

    # Performance metrics
    memory_usage_mb = Column(Float, nullable=True)
    cpu_usage_percent = Column(Float, nullable=True)
    tokens_used = Column(Integer, nullable=True)
    cost = Column(DECIMAL(10, 6), nullable=True)

    # Context
    system_state = Column(JSONB, nullable=True)  # System state at execution time
    environment_vars = Column(JSONB, nullable=True)  # Environment variables

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    test_suite = relationship("TestSuite", back_populates="test_executions")
    batch_execution = relationship("BatchExecution", back_populates="executions", foreign_keys="TestExecution.batch_execution_id")

    def to_summary_text(self) -> str:
        """Serialize test execution for summarization."""
        suite_name = self.test_suite.name if self.test_suite else "Unknown Suite"

        # Summarize errors if any
        error_summary = ""
        if self.errors:
            error_msgs = [str(e.get("message", e))[:100] for e in self.errors[:5]]
            error_summary = f"\nErrors:\n" + chr(10).join(f"- {msg}" for msg in error_msgs)

        # Performance info
        perf_info = []
        if self.duration_seconds:
            perf_info.append(f"Duration: {self.duration_seconds:.2f}s")
        if self.tokens_used:
            perf_info.append(f"Tokens: {self.tokens_used}")
        if self.cost:
            perf_info.append(f"Cost: ${float(self.cost):.4f}")
        if self.memory_usage_mb:
            perf_info.append(f"Memory: {self.memory_usage_mb:.1f}MB")

        return f"""
Test Execution: {self.execution_id}
Suite: {suite_name}
Status: {self.status}

Trigger:
- Mode: {self.execution_mode}
- Triggered By: {self.triggered_by}
- Started: {self.start_time or 'Not started'}
- Ended: {self.end_time or 'Not completed'}

Results:
- Total Tests: {self.total_count}
- Passed: {self.success_count}
- Failed: {self.failure_count}
- Pass Rate: {(self.success_count / self.total_count * 100) if self.total_count > 0 else 0:.1f}%

Performance:
{chr(10).join(f'- {p}' for p in perf_info) if perf_info else '- No performance data'}

Summary: {self.result_summary or 'No summary available'}
{error_summary}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "test_execution"

    class Config:
        from_attributes = True


class BatchExecution(Base):
    """Batch test execution tracking for running multiple test suites together."""
    __tablename__ = "batch_executions"
    __table_args__ = {"extend_existing": True}

    id = Column(String(255), primary_key=True)  # UUID
    name = Column(String(255), nullable=True)  # Optional name for the batch
    description = Column(Text, nullable=True)

    # Execution context
    suite_ids = Column(ARRAY(Integer), nullable=False)  # Test suite IDs to execute
    execution_mode = Column(String(50), default="manual", nullable=False)
    triggered_by = Column(String(100), nullable=False)
    triggered_by_id = Column(Integer, nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Execution configuration
    parallel = Column(Boolean, default=False, nullable=False)  # Run tests in parallel
    stop_on_failure = Column(Boolean, default=False, nullable=False)  # Stop if a test fails
    max_parallel_workers = Column(Integer, default=3, nullable=False)

    # Status tracking
    status = Column(String(50), default="pending", nullable=False)  # pending, running, completed, failed, cancelled
    total_suites = Column(Integer, nullable=False)
    completed_suites = Column(Integer, default=0, nullable=False)
    passed_suites = Column(Integer, default=0, nullable=False)
    failed_suites = Column(Integer, default=0, nullable=False)
    skipped_suites = Column(Integer, default=0, nullable=False)

    # Timing
    start_time = Column(TIMESTAMP(timezone=True), nullable=True)
    end_time = Column(TIMESTAMP(timezone=True), nullable=True)
    duration_seconds = Column(Float, nullable=True)
    estimated_duration_seconds = Column(Float, nullable=True)

    # Results
    execution_ids = Column(ARRAY(String), default=[], nullable=True)  # Individual execution IDs
    result_summary = Column(Text, nullable=True)
    errors = Column(JSONB, default=[], nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    executions = relationship("TestExecution", back_populates="batch_execution", foreign_keys="TestExecution.batch_execution_id")
    ecosystem = relationship("Ecosystem")

    def to_summary_text(self) -> str:
        """Serialize batch execution for summarization."""
        ecosystem_info = f"Ecosystem: {self.ecosystem.name}" if self.ecosystem else "Platform-wide"

        # Error summary
        error_summary = ""
        if self.errors:
            error_msgs = [str(e.get("message", e))[:80] for e in self.errors[:3]]
            error_summary = f"\nErrors:\n" + chr(10).join(f"- {msg}" for msg in error_msgs)

        return f"""
Batch Execution: {self.name or self.id}
Description: {self.description or 'No description'}
Status: {self.status}

Configuration:
- Total Suites: {self.total_suites}
- Parallel: {'Yes' if self.parallel else 'No'}
- Stop on Failure: {'Yes' if self.stop_on_failure else 'No'}
- Max Workers: {self.max_parallel_workers}
- {ecosystem_info}

Progress:
- Completed: {self.completed_suites}/{self.total_suites}
- Passed: {self.passed_suites}
- Failed: {self.failed_suites}
- Skipped: {self.skipped_suites}

Timing:
- Started: {self.start_time or 'Not started'}
- Ended: {self.end_time or 'Not completed'}
- Duration: {f'{self.duration_seconds:.2f}s' if self.duration_seconds else 'N/A'}
- Estimated: {f'{self.estimated_duration_seconds:.2f}s' if self.estimated_duration_seconds else 'N/A'}

Summary: {self.result_summary or 'No summary available'}
{error_summary}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "batch_execution"

    class Config:
        from_attributes = True


class TestPrompt(Base):
    """Configurable test prompts and instructions."""
    __tablename__ = "test_prompts"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, unique=True)
    description = Column(Text, nullable=True)

    # Prompt content
    prompt_type = Column(String(100), nullable=False)  # instruction, question, scenario, validation
    content = Column(Text, nullable=False)
    variables = Column(JSONB, default={}, nullable=True)  # Template variables

    # Usage context
    test_suite_id = Column(Integer, ForeignKey("test_suites.id"), nullable=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Prompt configuration
    is_system_prompt = Column(Boolean, default=False, nullable=False)
    priority = Column(Integer, default=0, nullable=False)  # Higher number = higher priority
    is_active = Column(Boolean, default=True, nullable=False)

    # Metadata
    tags = Column(JSONB, default=[], nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    test_suite = relationship("TestSuite", foreign_keys=[test_suite_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])

    class Config:
        from_attributes = True


class TestVariable(Base):
    """Test variables and parameters."""
    __tablename__ = "test_variables"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    value = Column(Text, nullable=True)
    value_type = Column(String(50), nullable=False, default="string")  # string, number, boolean, json, file

    # Scope
    test_suite_id = Column(Integer, ForeignKey("test_suites.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    is_global = Column(Boolean, default=False, nullable=False)

    # Configuration
    is_encrypted = Column(Boolean, default=False, nullable=False)
    is_required = Column(Boolean, default=False, nullable=False)
    default_value = Column(Text, nullable=True)
    validation_rules = Column(JSONB, nullable=True)  # JSON schema validation

    # Metadata
    description = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    test_suite = relationship("TestSuite", foreign_keys=[test_suite_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])

    class Config:
        from_attributes = True


class PromptGraph(Base):
    """Stores visual prompt-builder graph configurations."""
    __tablename__ = "prompt_graphs"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    # Graph configuration
    graph_data = Column(JSONB, nullable=False)  # ReactFlow nodes and edges
    graph_schema = Column(JSONB, nullable=True)  # Graph validation schema
    version = Column(String(50), default="1.0", nullable=False)

    # Execution configuration
    execution_config = Column(JSONB, nullable=True)  # LangGraph execution settings
    tool_mappings = Column(JSONB, nullable=True)  # Tool ID to function mappings
    variable_definitions = Column(JSONB, nullable=True)  # Graph variables and types

    # Context and scope
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    is_template = Column(Boolean, default=False, nullable=False)  # Can be reused by others
    is_public = Column(Boolean, default=False, nullable=False)  # Visible to all users in ecosystem

    # Metadata
    tags = Column(JSONB, default=[], nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])

    class Config:
        from_attributes = True


class PromptGraphExecution(Base):
    """Tracks execution of prompt graphs for analytics and debugging."""
    __tablename__ = "prompt_graph_executions"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    graph_id = Column(Integer, ForeignKey("prompt_graphs.id"), nullable=False)

    # Execution details
    execution_id = Column(String(255), nullable=False, unique=True)  # UUID for tracking
    status = Column(String(50), nullable=False, default="running")  # running, completed, failed, cancelled
    input_data = Column(JSONB, nullable=True)  # Input provided to the graph
    output_data = Column(JSONB, nullable=True)  # Output from graph execution

    # Performance metrics
    start_time = Column(TIMESTAMP(timezone=True), nullable=False)
    end_time = Column(TIMESTAMP(timezone=True), nullable=True)
    execution_time_ms = Column(Integer, nullable=True)
    tokens_used = Column(Integer, nullable=True)
    cost = Column(DECIMAL(10, 6), nullable=True)

    # Execution context
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Error handling
    error_message = Column(Text, nullable=True)
    error_details = Column(JSONB, nullable=True)
    stack_trace = Column(Text, nullable=True)

    # Execution logs
    execution_logs = Column(JSONB, default=[], nullable=True)  # Step-by-step execution log
    node_executions = Column(JSONB, default=[], nullable=True)  # Individual node execution results

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    graph = relationship("PromptGraph", foreign_keys=[graph_id])
    user = relationship("User", foreign_keys=[user_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True


# Export all models
__all__ = [
    "TestSuite",
    "TestExecution",
    "BatchExecution",
    "TestPrompt",
    "TestVariable",
    "PromptGraph",
    "PromptGraphExecution",
]
