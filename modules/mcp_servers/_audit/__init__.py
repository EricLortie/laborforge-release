"""
MCP Server Audit Framework

Comprehensive audit system for evaluating MCP servers:
- Static analysis of schemas and code
- Functional testing of tool execution
- Security testing for vulnerabilities
- Report generation with grades

Usage:
    # Run full audit
    docker exec laborforge-dev-api-1 python -m modules.mcp_servers._audit.run_audit

    # Audit single server
    docker exec laborforge-dev-api-1 python -m modules.mcp_servers._audit.run_audit --server admin

    # Generate report
    docker exec laborforge-dev-api-1 python -m modules.mcp_servers._audit.report_generator
"""

from modules.mcp_servers._audit.rubric import (
    AuditRubric,
    AuditScore,
    Grade,
    GRADE_THRESHOLDS,
)
from modules.mcp_servers._audit.static_analysis import StaticAnalyzer
from modules.mcp_servers._audit.functional_tests import FunctionalTester
from modules.mcp_servers._audit.security_tests import SecurityTester
from modules.mcp_servers._audit.report_generator import ReportGenerator

__all__ = [
    "AuditRubric",
    "AuditScore",
    "Grade",
    "GRADE_THRESHOLDS",
    "StaticAnalyzer",
    "FunctionalTester",
    "SecurityTester",
    "ReportGenerator",
]
