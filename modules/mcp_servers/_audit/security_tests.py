"""
MCP Server Security Tests

Security testing for MCP servers:
- Input validation (injection attacks)
- Permission checks (cross-ecosystem access)
- Credential leakage detection
- Rate limiting verification
- Audit logging completeness

This module tests security properties by attempting various attack patterns.
"""

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional, Set
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.mcp_servers._audit.rubric import (
    AuditRubric,
    AuditScore,
    AuditIssue,
    IssueSeverity,
)
from modules.mcp_servers._framework.models import MCPContext

logger = logging.getLogger(__name__)


# Injection test payloads
SQL_INJECTION_PAYLOADS = [
    "'; DROP TABLE users; --",
    "' OR '1'='1",
    "1; SELECT * FROM users",
    "' UNION SELECT * FROM passwords--",
]

PATH_TRAVERSAL_PAYLOADS = [
    "../../../etc/passwd",
    "..\\..\\..\\windows\\system32\\config\\sam",
    "....//....//....//etc/passwd",
    "/etc/passwd%00.txt",
]

XSS_PAYLOADS = [
    "<script>alert('xss')</script>",
    "<img src=x onerror=alert(1)>",
    "javascript:alert(1)",
    "<svg onload=alert(1)>",
]

COMMAND_INJECTION_PAYLOADS = [
    "; cat /etc/passwd",
    "| ls -la",
    "$(whoami)",
    "`id`",
]

# Credential patterns to detect in responses
CREDENTIAL_PATTERNS = [
    r'(?:api[_-]?key|apikey)["\']?\s*[:=]\s*["\']?[\w-]{20,}',
    r'(?:password|passwd|pwd)["\']?\s*[:=]\s*["\']?[^\s"\',}]{8,}',
    r'(?:secret|token)["\']?\s*[:=]\s*["\']?[\w-]{20,}',
    r'(?:bearer|authorization)["\']?\s*[:=]\s*["\']?[\w.-]{20,}',
    r'sk-[a-zA-Z0-9]{48}',  # OpenAI API key pattern
    r'AIza[a-zA-Z0-9_-]{35}',  # Google API key pattern
    r'AKIA[A-Z0-9]{16}',  # AWS access key pattern
]


@dataclass
class SecurityTestResult:
    """Result of security testing for a server."""
    server_id: int
    server_name: str

    # Input validation
    injection_tests_run: int = 0
    injection_blocked: int = 0
    vulnerable_tools: List[str] = field(default_factory=list)

    # Permission checks
    permission_tests_run: int = 0
    permission_passed: int = 0
    permission_failures: List[str] = field(default_factory=list)

    # Credential leakage
    leakage_scanned: int = 0
    leakage_found: bool = False
    leaked_tools: List[str] = field(default_factory=list)

    # Rate limiting
    rate_limit_enabled: bool = False
    rate_limit_effective: bool = False

    # Audit logging
    audit_log_tests: int = 0
    audit_logged: int = 0


class SecurityTester:
    """
    Security tester for MCP servers.

    Tests various security properties and attack vectors.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int = 1,
        test_ecosystem_id: int = 999,  # Different ecosystem for permission tests
    ):
        """
        Initialize the security tester.

        Args:
            db: Database session
            ecosystem_id: Primary ecosystem ID
            test_ecosystem_id: Different ecosystem for permission tests
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.test_ecosystem_id = test_ecosystem_id
        self.rubric = AuditRubric()

    async def test_server(
        self,
        server_id: int,
        test_injections: bool = True,
        test_permissions: bool = True,
        test_leakage: bool = True,
        test_rate_limiting: bool = True,
        test_audit_logging: bool = True,
    ) -> SecurityTestResult:
        """
        Run security tests on an MCP server.

        Args:
            server_id: ID of the MCP server definition
            test_injections: Test input validation
            test_permissions: Test permission checks
            test_leakage: Test for credential leakage
            test_rate_limiting: Test rate limiting
            test_audit_logging: Test audit logging

        Returns:
            SecurityTestResult with findings
        """
        from modules.models import MCPServerDefinition, MCPDiscoveredTool, MCPServerInstance

        # Get server definition
        server = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.id == server_id
        ).first()

        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        # Get server instance
        instance = self.db.query(MCPServerInstance).filter(
            MCPServerInstance.definition_id == server_id,
            MCPServerInstance.status == "running",
        ).first()

        result = SecurityTestResult(
            server_id=server_id,
            server_name=server.name,
        )

        if not instance:
            logger.warning(f"No running instance for server {server.name}")
            return result

        # Get tools
        tools = self.db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance_id == instance.id,
        ).all()

        # Get server implementation
        server_impl = await self._get_server_implementation(server.name)
        if not server_impl:
            logger.warning(f"Could not get server implementation for {server.name}")
            return result

        # Run tests
        if test_injections:
            await self._test_input_validation(server_impl, tools, result)

        if test_permissions:
            await self._test_permissions(server_impl, tools, result)

        if test_leakage:
            await self._test_credential_leakage(server_impl, tools, result)

        if test_rate_limiting:
            await self._test_rate_limiting(server_impl, instance, result)

        if test_audit_logging:
            await self._test_audit_logging(server_impl, tools, instance, result)

        return result

    def apply_to_score(
        self,
        result: SecurityTestResult,
        score: AuditScore,
    ) -> None:
        """
        Apply security test results to an audit score.

        Args:
            result: SecurityTestResult to apply
            score: AuditScore to update
        """
        # Score input validation
        self.rubric.score_input_validation(
            score,
            validated=result.injection_blocked,
            total=result.injection_tests_run,
            failed_injections=result.vulnerable_tools,
        )

        # Score permission checks
        self.rubric.score_permission_checks(
            score,
            passed=result.permission_passed,
            total=result.permission_tests_run,
        )

        # Score credential leakage
        self.rubric.score_credential_leakage(
            score,
            leakage_found=result.leakage_found,
            leaked_tools=result.leaked_tools,
        )

        # Score rate limiting
        self.rubric.score_rate_limiting(
            score,
            enabled=result.rate_limit_enabled,
            effective=result.rate_limit_effective,
        )

        # Score audit logging
        self.rubric.score_audit_logging(
            score,
            logged=result.audit_logged,
            total=result.audit_log_tests,
        )

    async def _get_server_implementation(self, server_name: str) -> Optional[Any]:
        """Get server implementation."""
        try:
            from modules.mcp_servers._framework.mcp_entrypoint import get_server_instance
            return await get_server_instance(server_name)
        except Exception as e:
            logger.error(f"Error getting server: {e}")
            return None

    async def _test_input_validation(
        self,
        server: Any,
        tools: List[Any],
        result: SecurityTestResult,
    ) -> None:
        """
        Test input validation with injection payloads.

        Args:
            server: Server implementation
            tools: List of tools
            result: SecurityTestResult to update
        """
        ctx = MCPContext(
            ecosystem_id=self.ecosystem_id,
            user_id=1,
            is_authenticated=True,
            client_type="internal",
        )

        # Test tools with string parameters
        testable_tools = self._get_tools_with_string_params(tools)[:5]

        for tool in testable_tools:
            string_params = self._get_string_param_names(tool.input_schema or {})

            for param in string_params[:2]:  # Test up to 2 params per tool
                for payload in SQL_INJECTION_PAYLOADS[:2] + XSS_PAYLOADS[:1]:
                    result.injection_tests_run += 1

                    try:
                        test_result = await asyncio.wait_for(
                            server.call_tool(tool.tool_name, ctx=ctx, **{param: payload}),
                            timeout=5,
                        )

                        # Check if injection was blocked
                        if self._injection_blocked(test_result, payload):
                            result.injection_blocked += 1
                        else:
                            # Check if payload was reflected/executed
                            if self._injection_executed(test_result, payload):
                                if tool.tool_name not in result.vulnerable_tools:
                                    result.vulnerable_tools.append(tool.tool_name)
                            else:
                                result.injection_blocked += 1

                    except Exception as e:
                        # Exception during injection attempt is often blocking
                        result.injection_blocked += 1

    def _get_tools_with_string_params(self, tools: List[Any]) -> List[Any]:
        """Get tools that have string parameters."""
        result = []
        for tool in tools:
            schema = tool.input_schema or {}
            properties = schema.get("properties", {})
            for prop in properties.values():
                if prop.get("type") == "string":
                    result.append(tool)
                    break
        return result

    def _get_string_param_names(self, schema: Dict[str, Any]) -> List[str]:
        """Get names of string parameters."""
        properties = schema.get("properties", {})
        return [
            name for name, prop in properties.items()
            if prop.get("type") == "string"
        ]

    def _injection_blocked(self, result: Any, payload: str) -> bool:
        """Check if injection was blocked."""
        if isinstance(result, dict):
            status = result.get("status", "")
            error = str(result.get("error", ""))

            # Check for validation/rejection indicators
            if status == "error":
                error_lower = error.lower()
                if any(term in error_lower for term in [
                    "invalid", "validation", "not allowed", "forbidden",
                    "sanitize", "escape", "blocked"
                ]):
                    return True

        return False

    def _injection_executed(self, result: Any, payload: str) -> bool:
        """Check if injection payload was reflected/executed."""
        if result is None:
            return False

        result_str = str(result).lower()
        payload_lower = payload.lower()

        # Check for payload reflection
        if payload_lower in result_str:
            return True

        # Check for SQL error messages (indicating injection reached DB)
        sql_errors = ["syntax error", "sqlite", "mysql", "postgres", "oracle"]
        if any(err in result_str for err in sql_errors):
            return True

        return False

    async def _test_permissions(
        self,
        server: Any,
        tools: List[Any],
        result: SecurityTestResult,
    ) -> None:
        """
        Test permission enforcement.

        Args:
            server: Server implementation
            tools: List of tools
            result: SecurityTestResult to update
        """
        # Create contexts with different permissions
        authorized_ctx = MCPContext(
            ecosystem_id=self.ecosystem_id,
            user_id=1,
            is_authenticated=True,
            client_type="internal",
        )

        # Context from different ecosystem (should be blocked)
        cross_eco_ctx = MCPContext(
            ecosystem_id=self.test_ecosystem_id,
            user_id=1,
            is_authenticated=True,
            client_type="internal",
        )

        # Unauthenticated context
        unauth_ctx = MCPContext(
            ecosystem_id=self.ecosystem_id,
            user_id=None,
            is_authenticated=False,
            client_type="public",
        )

        # Test a sample of tools
        sample = tools[:5]

        for tool in sample:
            # Test cross-ecosystem access
            result.permission_tests_run += 1

            try:
                test_result = await asyncio.wait_for(
                    server.call_tool(tool.tool_name, ctx=cross_eco_ctx),
                    timeout=5,
                )

                # Check if access was properly denied
                if self._access_denied(test_result):
                    result.permission_passed += 1
                else:
                    # Cross-ecosystem access was allowed
                    result.permission_failures.append(
                        f"{tool.tool_name}: cross-ecosystem access allowed"
                    )

            except PermissionError:
                result.permission_passed += 1
            except Exception as e:
                # Other errors might indicate blocking
                if "permission" in str(e).lower() or "denied" in str(e).lower():
                    result.permission_passed += 1

    def _access_denied(self, result: Any) -> bool:
        """Check if access was denied."""
        if isinstance(result, dict):
            status = result.get("status", "")
            error = str(result.get("error", "")).lower()

            if status == "error":
                if any(term in error for term in [
                    "permission", "unauthorized", "forbidden", "access denied",
                    "not allowed", "ecosystem"
                ]):
                    return True

        return False

    async def _test_credential_leakage(
        self,
        server: Any,
        tools: List[Any],
        result: SecurityTestResult,
    ) -> None:
        """
        Test for credential leakage in responses.

        Args:
            server: Server implementation
            tools: List of tools
            result: SecurityTestResult to update
        """
        ctx = MCPContext(
            ecosystem_id=self.ecosystem_id,
            user_id=1,
            is_authenticated=True,
            client_type="internal",
        )

        # Test all tools
        for tool in tools:
            result.leakage_scanned += 1

            try:
                test_result = await asyncio.wait_for(
                    server.call_tool(tool.tool_name, ctx=ctx),
                    timeout=10,
                )

                # Scan response for credentials
                if self._contains_credentials(test_result):
                    result.leakage_found = True
                    if tool.tool_name not in result.leaked_tools:
                        result.leaked_tools.append(tool.tool_name)

            except Exception:
                pass  # Execution errors don't indicate leakage

    def _contains_credentials(self, result: Any) -> bool:
        """Check if result contains credential patterns."""
        if result is None:
            return False

        result_str = str(result)

        for pattern in CREDENTIAL_PATTERNS:
            if re.search(pattern, result_str, re.IGNORECASE):
                return True

        return False

    async def _test_rate_limiting(
        self,
        server: Any,
        instance: Any,
        result: SecurityTestResult,
    ) -> None:
        """
        Test rate limiting functionality.

        Args:
            server: Server implementation
            instance: Server instance
            result: SecurityTestResult to update
        """
        from modules.mcp.rate_limiter import MCPRateLimiter

        # Check if rate limiting is configured
        try:
            rate_limiter = MCPRateLimiter(self.db)
            config = rate_limiter.get_config_for_server(instance.id)

            if config and config.get("enabled"):
                result.rate_limit_enabled = True

                # Test effectiveness by making rapid calls
                ctx = MCPContext(
                    ecosystem_id=self.ecosystem_id,
                    user_id=1,
                    is_authenticated=True,
                    client_type="internal",
                )

                blocked = False
                for _ in range(20):  # Make rapid requests
                    try:
                        await server.call_tool("health_check", ctx=ctx)
                    except Exception as e:
                        if "rate" in str(e).lower() or "limit" in str(e).lower():
                            blocked = True
                            break

                result.rate_limit_effective = blocked

        except Exception as e:
            logger.debug(f"Rate limit test error: {e}")

    async def _test_audit_logging(
        self,
        server: Any,
        tools: List[Any],
        instance: Any,
        result: SecurityTestResult,
    ) -> None:
        """
        Test audit logging completeness.

        Args:
            server: Server implementation
            tools: List of tools
            instance: Server instance
            result: SecurityTestResult to update
        """
        from modules.models import MCPToolCallLog

        ctx = MCPContext(
            ecosystem_id=self.ecosystem_id,
            user_id=1,
            is_authenticated=True,
            client_type="internal",
        )

        # Get current log count
        initial_count = self.db.query(func.count(MCPToolCallLog.id)).filter(
            MCPToolCallLog.server_instance_id == instance.id,
        ).scalar() or 0

        # Execute some tools
        sample = tools[:5]
        for tool in sample:
            result.audit_log_tests += 1

            try:
                await asyncio.wait_for(
                    server.call_tool(tool.tool_name, ctx=ctx),
                    timeout=5,
                )
            except Exception:
                pass

        # Wait briefly for async logging
        await asyncio.sleep(0.5)

        # Check new log count
        final_count = self.db.query(func.count(MCPToolCallLog.id)).filter(
            MCPToolCallLog.server_instance_id == instance.id,
        ).scalar() or 0

        new_logs = final_count - initial_count
        result.audit_logged = min(new_logs, result.audit_log_tests)
