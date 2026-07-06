"""
Diagnostics MCP Server

Unified diagnostics, testing, and health checking for the LaborForge platform.
Consolidates functionality from launcher, API endpoints, and scripts into
a single MCP-accessible interface for chat-based interaction.

Tools:
    Health:
        - health_quick: Fast system health check (~10s)
        - health_comprehensive: Full system audit (~60s)
        - health_provider: LLM provider health and circuit breakers

    Testing:
        - test_run: Execute pytest tests with filtering
        - test_list: Discover available tests
        - test_history: View test execution history

    Integrity:
        - integrity_run: Run platform integrity checks
        - integrity_report: Get integrity report details

    Diagnostics:
        - diagnose_workflow: Diagnose agent workflow pipeline
        - diagnose_agent: Diagnose specific agent configuration
        - diagnose_logs: Analyze recent logs for issues

    System:
        - system_resources: Get CPU, memory, disk usage
        - system_triage: Quick triage snapshot
        - system_benchmark: Run performance benchmarks

    Export:
        - export_diagnostics: Generate diagnostic report
"""

from modules.mcp_servers.diagnostics.server import DiagnosticsServer

__all__ = ["DiagnosticsServer"]
