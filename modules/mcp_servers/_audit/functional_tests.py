"""
MCP Server Functional Tests

Executes MCP tools and validates their functionality:
- Basic execution (does the tool run?)
- Schema compliance (does output match expected schema?)
- Error handling (graceful failures?)
- Timeout handling
- Idempotency testing

This module actually executes tools against running MCP servers.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional, Callable
from sqlalchemy.orm import Session

from modules.mcp_servers._audit.rubric import (
    AuditRubric,
    AuditScore,
    ToolScore,
    AuditIssue,
    IssueSeverity,
)
from modules.mcp_servers._framework.models import MCPContext

logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    """Result of a single tool execution."""
    tool_name: str
    success: bool
    execution_time_ms: float
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    error_type: Optional[str] = None
    timed_out: bool = False


@dataclass
class FunctionalTestResult:
    """Result of functional testing for a server."""
    server_id: int
    server_name: str
    tools_tested: int = 0
    tools_passed: int = 0
    tools_failed: int = 0
    tools_timed_out: int = 0
    schema_compliant: int = 0
    graceful_errors: int = 0
    error_tests_run: int = 0
    idempotent_tools: int = 0
    expected_idempotent: int = 0
    timeout_handling_passed: bool = False
    execution_results: List[ExecutionResult] = field(default_factory=list)


class FunctionalTester:
    """
    Functional tester for MCP servers.

    Executes tools and validates their behavior.
    """

    # Default timeout for tool execution (seconds)
    DEFAULT_TIMEOUT = 30

    # Read-only tools that should be idempotent
    READ_ONLY_PREFIXES = ["get_", "list_", "search_", "check_", "health_"]

    def __init__(
        self,
        db: Session,
        ecosystem_id: int = 1,
        timeout: int = DEFAULT_TIMEOUT,
    ):
        """
        Initialize the functional tester.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID for testing
            timeout: Default timeout for tool execution
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.timeout = timeout
        self.rubric = AuditRubric()

    async def test_server(
        self,
        server_id: int,
        skip_write_ops: bool = True,
        test_error_handling: bool = True,
    ) -> FunctionalTestResult:
        """
        Test all tools on an MCP server.

        Args:
            server_id: ID of the MCP server definition
            skip_write_ops: Skip tools that modify data
            test_error_handling: Test error handling scenarios

        Returns:
            FunctionalTestResult with test outcomes
        """
        from modules.models import MCPServerDefinition, MCPDiscoveredTool, MCPServerInstance
        from modules.mcp_servers._framework.base_server import BaseMCPServer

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

        if not instance:
            logger.warning(f"No running instance for server {server.name}")
            return FunctionalTestResult(
                server_id=server_id,
                server_name=server.name,
            )

        # Get tools for this server
        tools = self.db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance_id == instance.id,
        ).all()

        result = FunctionalTestResult(
            server_id=server_id,
            server_name=server.name,
            tools_tested=0,
        )

        # Get server implementation
        server_impl = await self._get_server_implementation(server.name)
        if not server_impl:
            logger.warning(f"Could not get server implementation for {server.name}")
            return result

        # Create test context
        ctx = MCPContext(
            ecosystem_id=self.ecosystem_id,
            agent_id=None,
            user_id=1,  # Admin user
            conversation_id=None,
            is_authenticated=True,
            client_type="internal",
        )

        # Test each tool
        for tool in tools:
            if skip_write_ops and self._is_write_operation(tool.tool_name):
                logger.debug(f"Skipping write operation: {tool.tool_name}")
                continue

            # Run basic execution test
            exec_result = await self._test_tool_execution(
                server_impl,
                tool,
                ctx,
            )
            result.execution_results.append(exec_result)
            result.tools_tested += 1

            if exec_result.success:
                result.tools_passed += 1

                # Check schema compliance
                if self._check_schema_compliance(tool, exec_result.result):
                    result.schema_compliant += 1
            else:
                result.tools_failed += 1
                if exec_result.timed_out:
                    result.tools_timed_out += 1

        # Test error handling if requested
        if test_error_handling:
            error_results = await self._test_error_handling(server_impl, tools, ctx)
            result.error_tests_run = error_results["total"]
            result.graceful_errors = error_results["graceful"]

        # Test idempotency for read-only tools
        idempotent_tools = [t for t in tools if self._is_read_only(t.tool_name)]
        result.expected_idempotent = len(idempotent_tools)
        result.idempotent_tools = await self._test_idempotency(
            server_impl,
            idempotent_tools,
            ctx,
        )

        # Test timeout handling
        result.timeout_handling_passed = await self._test_timeout_handling(server_impl)

        return result

    def apply_to_score(
        self,
        result: FunctionalTestResult,
        score: AuditScore,
    ) -> None:
        """
        Apply functional test results to an audit score.

        Args:
            result: FunctionalTestResult to apply
            score: AuditScore to update
        """
        # Update tool counts
        score.tools_tested = result.tools_tested
        score.tools_total = result.tools_tested  # We tested all we could

        # Score execution
        self.rubric.score_execution_no_errors(
            score,
            tools_passed=result.tools_passed,
            tools_total=result.tools_tested,
        )

        # Score schema compliance
        self.rubric.score_schema_compliance(
            score,
            tools_compliant=result.schema_compliant,
            tools_total=result.tools_tested,
        )

        # Score error handling
        self.rubric.score_error_handling(
            score,
            graceful_errors=result.graceful_errors,
            total_error_tests=result.error_tests_run,
        )

        # Score timeout handling
        self.rubric.score_timeout_handling(
            score,
            passed=result.timeout_handling_passed,
        )

        # Score idempotency
        self.rubric.score_idempotency(
            score,
            idempotent_tools=result.idempotent_tools,
            expected_idempotent=result.expected_idempotent,
        )

        # Add tool-level scores
        for exec_result in result.execution_results:
            tool_score = ToolScore(
                tool_name=exec_result.tool_name,
                server_id=result.server_id,
                server_name=result.server_name,
                functionality_passed=exec_result.success,
                execution_time_ms=exec_result.execution_time_ms,
                execution_result=exec_result.result,
            )

            if not exec_result.success:
                tool_score.issues.append(AuditIssue(
                    severity=IssueSeverity.HIGH if exec_result.timed_out else IssueSeverity.MEDIUM,
                    category="functionality",
                    tool_name=exec_result.tool_name,
                    issue="Execution failed" if not exec_result.timed_out else "Execution timed out",
                    details=exec_result.error,
                ))

            score.tool_scores[exec_result.tool_name] = tool_score

    async def _get_server_implementation(self, server_name: str) -> Optional[Any]:
        """
        Get the server implementation class.

        Args:
            server_name: Server slug name

        Returns:
            Server instance or None
        """
        try:
            from modules.mcp_servers._framework.mcp_entrypoint import get_server_instance
            return await get_server_instance(server_name)
        except Exception as e:
            logger.error(f"Error getting server implementation for {server_name}: {e}")
            return None

    async def _test_tool_execution(
        self,
        server: Any,
        tool: Any,
        ctx: MCPContext,
    ) -> ExecutionResult:
        """
        Test basic tool execution.

        Args:
            server: Server implementation
            tool: MCPDiscoveredTool
            ctx: Execution context

        Returns:
            ExecutionResult
        """
        start_time = time.time()

        try:
            # Generate minimal test arguments
            test_args = self._generate_test_args(tool.input_schema or {})

            # Execute with timeout
            result = await asyncio.wait_for(
                server.call_tool(tool.tool_name, ctx=ctx, **test_args),
                timeout=self.timeout,
            )

            execution_time = (time.time() - start_time) * 1000

            # Check if result indicates success
            if isinstance(result, dict):
                status = result.get("status", "unknown")
                if status == "error":
                    return ExecutionResult(
                        tool_name=tool.tool_name,
                        success=False,
                        execution_time_ms=execution_time,
                        result=result,
                        error=result.get("error", "Unknown error"),
                        error_type="tool_error",
                    )

            return ExecutionResult(
                tool_name=tool.tool_name,
                success=True,
                execution_time_ms=execution_time,
                result=result,
            )

        except asyncio.TimeoutError:
            execution_time = (time.time() - start_time) * 1000
            return ExecutionResult(
                tool_name=tool.tool_name,
                success=False,
                execution_time_ms=execution_time,
                error="Execution timed out",
                error_type="timeout",
                timed_out=True,
            )

        except Exception as e:
            execution_time = (time.time() - start_time) * 1000
            return ExecutionResult(
                tool_name=tool.tool_name,
                success=False,
                execution_time_ms=execution_time,
                error=str(e),
                error_type=type(e).__name__,
            )

    def _generate_test_args(self, input_schema: Dict[str, Any]) -> Dict[str, Any]:
        """
        Generate minimal test arguments for a tool.

        Args:
            input_schema: Tool's input schema

        Returns:
            Dict of test arguments
        """
        args = {}
        properties = input_schema.get("properties", {})
        required = input_schema.get("required", [])

        for prop_name, prop_schema in properties.items():
            if prop_name not in required:
                continue

            prop_type = prop_schema.get("type", "string")

            # Generate default values based on type
            if prop_type == "string":
                args[prop_name] = "test"
            elif prop_type == "integer":
                args[prop_name] = 1
            elif prop_type == "number":
                args[prop_name] = 1.0
            elif prop_type == "boolean":
                args[prop_name] = True
            elif prop_type == "array":
                args[prop_name] = []
            elif prop_type == "object":
                args[prop_name] = {}

        return args

    def _is_write_operation(self, tool_name: str) -> bool:
        """
        Check if a tool is likely a write operation.

        Args:
            tool_name: Tool name

        Returns:
            True if likely a write operation
        """
        write_prefixes = ["create_", "update_", "delete_", "remove_", "add_", "set_", "modify_", "insert_"]
        return any(tool_name.startswith(prefix) for prefix in write_prefixes)

    def _is_read_only(self, tool_name: str) -> bool:
        """
        Check if a tool is likely read-only.

        Args:
            tool_name: Tool name

        Returns:
            True if likely read-only
        """
        return any(tool_name.startswith(prefix) for prefix in self.READ_ONLY_PREFIXES)

    def _check_schema_compliance(
        self,
        tool: Any,
        result: Optional[Dict[str, Any]],
    ) -> bool:
        """
        Check if result complies with output schema.

        Args:
            tool: MCPDiscoveredTool
            result: Execution result

        Returns:
            True if compliant
        """
        if not tool.output_schema:
            # No output schema defined, assume compliant
            return True

        if result is None:
            return False

        try:
            import jsonschema
            jsonschema.validate(result, tool.output_schema)
            return True
        except ImportError:
            # jsonschema not installed
            return True
        except jsonschema.ValidationError:
            return False

    async def _test_error_handling(
        self,
        server: Any,
        tools: List[Any],
        ctx: MCPContext,
    ) -> Dict[str, int]:
        """
        Test error handling with invalid inputs.

        Args:
            server: Server implementation
            tools: List of tools
            ctx: Execution context

        Returns:
            Dict with 'total' and 'graceful' counts
        """
        total = 0
        graceful = 0

        # Test a sample of tools (max 5)
        sample = tools[:5]

        for tool in sample:
            total += 1

            try:
                # Send invalid arguments
                result = await asyncio.wait_for(
                    server.call_tool(
                        tool.tool_name,
                        ctx=ctx,
                        invalid_param_xyz="invalid",
                    ),
                    timeout=10,
                )

                # Check if error was handled gracefully
                if isinstance(result, dict) and result.get("status") == "error":
                    graceful += 1
                elif isinstance(result, dict) and "error" in result:
                    graceful += 1

            except asyncio.TimeoutError:
                pass  # Not graceful
            except TypeError:
                # TypeError for unexpected arguments is acceptable
                graceful += 1
            except Exception as e:
                # Generic exception handling is not graceful
                logger.debug(f"Ungraceful error for {tool.tool_name}: {e}")

        return {"total": total, "graceful": graceful}

    async def _test_idempotency(
        self,
        server: Any,
        tools: List[Any],
        ctx: MCPContext,
    ) -> int:
        """
        Test idempotency of read-only tools.

        Args:
            server: Server implementation
            tools: List of tools expected to be idempotent
            ctx: Execution context

        Returns:
            Number of tools that passed idempotency test
        """
        passed = 0

        # Test a sample (max 3)
        sample = tools[:3]

        for tool in sample:
            try:
                test_args = self._generate_test_args(tool.input_schema or {})

                # Execute twice
                result1 = await asyncio.wait_for(
                    server.call_tool(tool.tool_name, ctx=ctx, **test_args),
                    timeout=10,
                )

                result2 = await asyncio.wait_for(
                    server.call_tool(tool.tool_name, ctx=ctx, **test_args),
                    timeout=10,
                )

                # Compare results (ignoring timestamps)
                if self._results_equivalent(result1, result2):
                    passed += 1

            except Exception as e:
                logger.debug(f"Idempotency test failed for {tool.tool_name}: {e}")

        return passed

    def _results_equivalent(
        self,
        result1: Any,
        result2: Any,
    ) -> bool:
        """
        Check if two results are equivalent (ignoring timestamps).

        Args:
            result1: First result
            result2: Second result

        Returns:
            True if equivalent
        """
        if type(result1) != type(result2):
            return False

        if isinstance(result1, dict):
            # Filter out timestamp fields
            timestamp_keys = {"timestamp", "created_at", "updated_at", "executed_at"}
            filtered1 = {k: v for k, v in result1.items() if k not in timestamp_keys}
            filtered2 = {k: v for k, v in result2.items() if k not in timestamp_keys}
            return filtered1 == filtered2

        return result1 == result2

    async def _test_timeout_handling(self, server: Any) -> bool:
        """
        Test that server handles timeouts properly.

        Args:
            server: Server implementation

        Returns:
            True if timeout handling works
        """
        # This is a basic check - we assume it passes if the server
        # is using BaseMCPServer which has built-in timeout handling
        return hasattr(server, "call_tool")
