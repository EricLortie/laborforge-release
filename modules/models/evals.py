# modules/models/evals.py
"""
Evaluation Pipeline Models

Manages curated eval datasets, test cases, eval runs, and per-case results
for regression detection across prompt changes, model swaps, and agent config
updates.

Architecture:
  EvalDataset (1) → (N) EvalTestCase     — the "what to test"
  EvalDataset (1) → (N) EvalRun          — the "when we tested"
  EvalRun     (1) → (N) EvalResult       — the "how it went per case"
  EvalDataset has optional baseline_run_id → EvalRun for comparison
"""

from modules.models.base import (
    Base,
    Column,
    Integer,
    Numeric,
    String,
    Float,
    Boolean,
    JSONB,
    Text,
    ForeignKey,
    TIMESTAMP,
    func,
    relationship,
)


class EvalDataset(Base):
    """A curated collection of test cases for evaluating agent behaviour.

    Datasets are the "what to test" — they persist across prompt changes
    and model swaps. A baseline_run_id pins a known-good run for
    regression comparison.
    """
    __tablename__ = "eval_datasets"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    slug = Column(String(255), nullable=False, unique=True, index=True)
    name = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)

    # Scope: which agent/ecosystem this dataset targets
    agent_slug = Column(String(255), nullable=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)

    # Rubric: weighted criteria for scoring (e.g. {"tool_usage": 0.3, "accuracy": 0.3})
    rubric = Column(JSONB, nullable=True)

    # Baseline: the known-good run for regression comparison
    baseline_run_id = Column(Integer, ForeignKey("eval_runs.id", ondelete="SET NULL", use_alter=True), nullable=True)

    # Metadata
    is_active = Column(Boolean, default=True)
    source = Column(String(100), nullable=True)  # "seed", "promoted", "manual"
    tags = Column(JSONB, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    test_cases = relationship("EvalTestCase", back_populates="dataset", cascade="all, delete-orphan")
    runs = relationship("EvalRun", back_populates="dataset", foreign_keys="EvalRun.dataset_id")


class EvalTestCase(Base):
    """A single test case within an eval dataset.

    Each case is: an input message + expected behaviour spec + optional
    setup/teardown (like disabling an agent to test degradation handling).
    """
    __tablename__ = "eval_test_cases"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("eval_datasets.id", ondelete="CASCADE"), nullable=False, index=True)

    name = Column(String(500), nullable=False)
    input_text = Column(Text, nullable=False)  # The message to send to the agent
    expected_behavior = Column(Text, nullable=False)  # Natural-language spec of what should happen

    # Optional setup: actions to take before running this case
    # e.g. {"disable_agent": "researcher"} or {"set_degradation": {...}}
    setup = Column(JSONB, nullable=True)
    teardown = Column(JSONB, nullable=True)

    # Optional exact-match fields for deterministic checks
    expected_tool_calls = Column(JSONB, nullable=True)  # ["health_comprehensive", "save_agent_memory"]
    expected_keywords = Column(JSONB, nullable=True)  # ["degraded", "investigating"]

    # Metadata
    difficulty = Column(String(50), nullable=True)  # "easy", "medium", "hard"
    tags = Column(JSONB, nullable=True)
    order_index = Column(Integer, default=0)  # For deterministic ordering
    is_active = Column(Boolean, default=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())

    # Relationships
    dataset = relationship("EvalDataset", back_populates="test_cases")
    results = relationship("EvalResult", back_populates="test_case", cascade="all, delete-orphan")


class EvalRun(Base):
    """A single execution of an eval dataset — one run = all test cases evaluated.

    Captures the exact agent config, model, prompt hash at execution time
    so regressions can be attributed to specific changes.
    """
    __tablename__ = "eval_runs"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("eval_datasets.id", ondelete="CASCADE"), nullable=False, index=True)

    # What was evaluated
    agent_slug = Column(String(255), nullable=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)
    provider = Column(String(100), nullable=True)
    model = Column(String(255), nullable=True)

    # Prompt snapshot at evaluation time
    prompt_stable_hash = Column(String(64), nullable=True)  # From PromptContract
    prompt_total_tokens = Column(Integer, nullable=True)

    # Aggregate results
    status = Column(String(50), default="pending")  # pending, running, completed, failed
    total_cases = Column(Integer, default=0)
    passed_cases = Column(Integer, default=0)
    failed_cases = Column(Integer, default=0)
    skipped_cases = Column(Integer, default=0)
    overall_score = Column(Float, nullable=True)  # Weighted average across rubric

    # Cost & performance
    total_tokens = Column(Integer, default=0)
    total_cost_usd = Column(Numeric(14, 6), default=0)
    duration_ms = Column(Integer, default=0)

    # Comparison to baseline
    baseline_delta = Column(Float, nullable=True)  # overall_score - baseline_score
    regression_severity = Column(String(50), nullable=True)  # none, low, medium, high, critical

    # Metadata
    triggered_by = Column(String(100), nullable=True)  # "cli", "mcp", "api", "scheduled"
    run_metadata = Column(JSONB, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    dataset = relationship("EvalDataset", back_populates="runs", foreign_keys=[dataset_id])
    results = relationship("EvalResult", back_populates="run", cascade="all, delete-orphan")


class EvalResult(Base):
    """Per-test-case result within an eval run.

    Records the agent's actual response, the judge's scores per criterion,
    and the judge's reasoning for each score.
    """
    __tablename__ = "eval_results"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("eval_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    test_case_id = Column(Integer, ForeignKey("eval_test_cases.id", ondelete="CASCADE"), nullable=False)

    # Agent's actual output
    response_text = Column(Text, nullable=True)
    tools_called = Column(JSONB, nullable=True)  # List of tool names actually invoked

    # Judge scores: {"tool_usage": 0.85, "accuracy": 0.72, ...}
    scores = Column(JSONB, nullable=True)
    overall_score = Column(Float, nullable=True)  # Weighted by rubric

    # Judge reasoning
    reasoning = Column(Text, nullable=True)  # LLM judge explanation
    passed = Column(Boolean, nullable=True)  # True if overall_score >= threshold

    # Deterministic checks
    keyword_hits = Column(JSONB, nullable=True)  # Which expected keywords appeared
    tool_call_hits = Column(JSONB, nullable=True)  # Which expected tools were called

    # Performance
    tokens_used = Column(Integer, default=0)
    cost_usd = Column(Numeric(14, 6), default=0)
    latency_ms = Column(Integer, default=0)
    error = Column(Text, nullable=True)

    # Setup/teardown diagnostics — populated by runner when a case declares
    # setup or teardown actions. Non-null list means the case executed
    # setup/teardown; empty list means setup ran cleanly. If a setup action
    # raised, the list contains the error details AND the case is skipped
    # (no LLM call, no score). Keeping this separate from `error` (which
    # captures LLM invocation failures) makes it clear whether a skip was
    # an infra problem or an upstream setup problem.
    setup_errors = Column(JSONB, nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())

    # Relationships
    run = relationship("EvalRun", back_populates="results")
    test_case = relationship("EvalTestCase", back_populates="results")
