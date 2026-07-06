"""
Startup Configuration for LaborForge

Centralized configuration for startup behavior including:
- Warmup period after seeding
- Task execution policies during startup
- MCP readiness timeouts
- Retry configurations
"""

import os
from datetime import timedelta
from typing import Set


class StartupConfig:
    """Configuration for startup and warmup behavior."""

    # =========================================================================
    # WARMUP PERIOD
    # =========================================================================

    # How long after seeding completes before full task execution begins
    # During warmup, only essential system tasks run
    WARMUP_WINDOW_SECONDS: int = int(os.getenv("STARTUP_WARMUP_SECONDS", "300"))  # 5 minutes

    # Task types allowed to run during warmup period
    # These are essential for system initialization
    WARMUP_ALLOWED_TASK_TYPES: Set[str] = {
        # System health and monitoring
        "system_readiness_check",
        "health_monitor",
        "integrity_check",
        "diagnostics",

        # Infrastructure initialization
        "mcp_tool_discovery",
        "provider_sync",
        "model_sync",

        # Essential background processes
        "cleanup",
        "maintenance",
        "task_recovery",
        "initial_behavioral_interview",

        # Memory and summarization (low priority but non-disruptive)
        "memory_consolidation",
        "conversation_summarization",
        "required_summarization",

        # Job fan-out dispatcher (no LLM) — must tick during post-seed warmup so
        # ecosystems are not idle until summarize convergence reaches active.
        "job_schedule_runner",
    }

    # =========================================================================
    # MCP READINESS
    # =========================================================================

    # How long to wait for MCP servers to become ready during startup
    MCP_READINESS_TIMEOUT_SECONDS: int = int(os.getenv("MCP_READINESS_TIMEOUT", "180"))  # 3 minutes

    # How many times to retry MCP tool discovery during startup
    MCP_DISCOVERY_MAX_RETRIES: int = int(os.getenv("MCP_DISCOVERY_RETRIES", "3"))

    # Initial delay between MCP discovery retries (doubles each attempt)
    MCP_DISCOVERY_INITIAL_DELAY_SECONDS: float = float(os.getenv("MCP_DISCOVERY_DELAY", "10.0"))

    # MCP servers that are critical - ecosystem activation blocked if these fail
    CRITICAL_MCP_SERVERS: Set[str] = {
        "content",
        "memory",
        "workflow",
    }

    # MCP servers that are optional - log warning but don't block activation
    OPTIONAL_MCP_SERVERS: Set[str] = {
        "social",
        "ontology",
        "simulation",
        "browser",
        "vision",
        "federation",
    }

    # =========================================================================
    # LLM PROVIDER READINESS
    # =========================================================================

    # How long to wait for LLM provider health check
    LLM_READINESS_TIMEOUT_SECONDS: int = int(os.getenv("LLM_READINESS_TIMEOUT", "30"))

    # Whether to require at least one LLM provider to be reachable
    REQUIRE_LLM_PROVIDER: bool = os.getenv("REQUIRE_LLM_PROVIDER", "true").lower() == "true"

    # =========================================================================
    # SEEDING GATE
    # =========================================================================

    # Maximum time seeding can run before gate auto-clears (safety valve)
    SEEDING_MAX_DURATION_SECONDS: int = int(os.getenv("SEEDING_MAX_DURATION", "1800"))  # 30 minutes

    # How often to poll seeding gate status when waiting
    SEEDING_POLL_INTERVAL_SECONDS: float = float(os.getenv("SEEDING_POLL_INTERVAL", "2.0"))

    # =========================================================================
    # ECOSYSTEM ACTIVATION
    # =========================================================================

    # Whether to use strict mode for ecosystem readiness (all checks must pass)
    ECOSYSTEM_READINESS_STRICT: bool = os.getenv("ECOSYSTEM_READINESS_STRICT", "true").lower() == "true"

    # Whether to create degradation states for ecosystems that fail readiness
    CREATE_DEGRADATION_ON_FAILURE: bool = True

    # =========================================================================
    # STARTUP ORCHESTRATION
    # =========================================================================

    # Whether to run the full startup orchestration sequence
    ENABLE_STARTUP_ORCHESTRATION: bool = os.getenv("ENABLE_STARTUP_ORCHESTRATION", "true").lower() == "true"

    # Whether to run functional test after startup
    RUN_POST_STARTUP_FUNCTIONAL_TEST: bool = os.getenv("RUN_FUNCTIONAL_TEST", "true").lower() == "true"

    # Delay before running functional test (let things settle)
    FUNCTIONAL_TEST_DELAY_SECONDS: int = int(os.getenv("FUNCTIONAL_TEST_DELAY", "60"))

    @classmethod
    def get_warmup_window(cls) -> timedelta:
        """Get warmup window as timedelta."""
        return timedelta(seconds=cls.WARMUP_WINDOW_SECONDS)

    @classmethod
    def get_mcp_readiness_timeout(cls) -> timedelta:
        """Get MCP readiness timeout as timedelta."""
        return timedelta(seconds=cls.MCP_READINESS_TIMEOUT_SECONDS)

    @classmethod
    def is_task_allowed_during_warmup(cls, task_type: str) -> bool:
        """Check if a task type is allowed to run during warmup."""
        if not task_type:
            return False

        # Exact match
        if task_type in cls.WARMUP_ALLOWED_TASK_TYPES:
            return True

        # Partial match (e.g., "mcp_tool_discovery_batch" matches "mcp_tool_discovery")
        for allowed in cls.WARMUP_ALLOWED_TASK_TYPES:
            if task_type.startswith(allowed):
                return True

        return False

    @classmethod
    def is_mcp_server_critical(cls, server_name: str) -> bool:
        """Check if an MCP server is critical for activation."""
        return server_name in cls.CRITICAL_MCP_SERVERS

    @classmethod
    def is_mcp_server_optional(cls, server_name: str) -> bool:
        """Check if an MCP server is optional (warn but don't block)."""
        return server_name in cls.OPTIONAL_MCP_SERVERS
