"""
MCP Server Static Analysis

Performs static analysis of MCP servers including:
- Schema quality analysis (types, required fields, descriptions)
- Code pattern analysis (framework adherence, async usage)
- Duplicate detection
- Complexity metrics

This module does not execute any tools - it only analyzes schemas and code.
"""

import ast
import inspect
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Any, Optional, Type, Set
from sqlalchemy.orm import Session

from modules.mcp_servers._audit.rubric import (
    AuditRubric,
    AuditScore,
    AuditIssue,
    IssueSeverity,
)

logger = logging.getLogger(__name__)


@dataclass
class SchemaIssue:
    """Issue found during schema analysis."""
    tool_name: str
    issue_type: str  # 'empty_schema', 'no_required', 'no_description', 'complex_params', etc.
    description: str
    severity: IssueSeverity = IssueSeverity.MEDIUM


@dataclass
class CodeIssue:
    """Issue found during code analysis."""
    file_path: str
    line_number: Optional[int]
    issue_type: str
    description: str
    severity: IssueSeverity = IssueSeverity.LOW


@dataclass
class StaticAnalysisResult:
    """Result of static analysis for a server."""
    server_id: int
    server_name: str
    tools_analyzed: int
    schema_issues: List[SchemaIssue] = field(default_factory=list)
    code_issues: List[CodeIssue] = field(default_factory=list)

    # Schema metrics
    tools_with_empty_schema: int = 0
    tools_without_required: int = 0
    tools_without_description: int = 0
    tools_with_output_schema: int = 0
    tools_with_complex_params: int = 0  # >15 parameters
    total_properties: int = 0
    typed_properties: int = 0

    # Code metrics
    follows_framework: bool = True
    uses_proper_async: bool = True
    code_smells: List[str] = field(default_factory=list)

    # Duplicates
    duplicate_tool_names: List[str] = field(default_factory=list)


class StaticAnalyzer:
    """
    Static analyzer for MCP servers.

    Analyzes schemas and code without executing tools.
    """

    # Parameters that indicate complexity
    COMPLEX_PARAM_THRESHOLD = 15

    # Known code smells patterns
    CODE_SMELL_PATTERNS = [
        (r'except:\s*$', "Bare except clause"),
        (r'except Exception:\s*pass', "Silent exception swallowing"),
        (r'time\.sleep\(', "Blocking sleep in async context"),
        (r'\.execute\([^)]*\+', "Potential SQL injection (string concatenation)"),
        (r'eval\(', "Use of eval()"),
        (r'exec\(', "Use of exec()"),
        (r'__import__\(', "Dynamic import"),
        (r'os\.system\(', "Shell command execution"),
        (r'subprocess\.call\(.*shell=True', "Shell=True in subprocess"),
    ]

    def __init__(self, db: Session):
        """
        Initialize the static analyzer.

        Args:
            db: Database session
        """
        self.db = db
        self.rubric = AuditRubric()

    def analyze_server(
        self,
        server_id: int,
        include_code: bool = True,
    ) -> StaticAnalysisResult:
        """
        Perform static analysis on an MCP server.

        Args:
            server_id: ID of the MCP server definition
            include_code: Whether to analyze code (requires file access)

        Returns:
            StaticAnalysisResult with findings
        """
        from modules.models import MCPServerDefinition, MCPDiscoveredTool

        # Get server definition
        server = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.id == server_id
        ).first()

        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        # Get discovered tools for this server
        tools = self.db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance.has(definition_id=server_id)
        ).all()

        result = StaticAnalysisResult(
            server_id=server_id,
            server_name=server.name,
            tools_analyzed=len(tools),
        )

        # Analyze each tool's schema
        for tool in tools:
            self._analyze_tool_schema(tool, result)

        # Analyze code if requested
        if include_code:
            self._analyze_server_code(server, result)

        # Check for duplicate tool names across all servers
        self._check_duplicates(tools, result)

        return result

    def analyze_all_servers(
        self,
        include_code: bool = True,
    ) -> List[StaticAnalysisResult]:
        """
        Analyze all MCP servers.

        Args:
            include_code: Whether to analyze code

        Returns:
            List of StaticAnalysisResult for each server
        """
        from modules.models import MCPServerDefinition

        servers = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.is_internal == True
        ).all()

        results = []
        for server in servers:
            try:
                result = self.analyze_server(server.id, include_code)
                results.append(result)
            except Exception as e:
                logger.error(f"Error analyzing server {server.name}: {e}")

        return results

    def apply_to_score(
        self,
        result: StaticAnalysisResult,
        score: AuditScore,
    ) -> None:
        """
        Apply static analysis results to an audit score.

        Args:
            result: StaticAnalysisResult to apply
            score: AuditScore to update
        """
        # Schema quality scoring
        total_tools = result.tools_analyzed
        if total_tools > 0:
            # Score types defined
            if result.total_properties > 0:
                self.rubric.score_schema_types(
                    score,
                    typed=result.typed_properties,
                    total=result.total_properties,
                )
            else:
                # No properties to analyze, give partial credit
                self.rubric.score_schema_types(score, typed=0, total=0)

            # Score required fields
            with_required = total_tools - result.tools_without_required
            self.rubric.score_required_fields(
                score,
                with_required=with_required,
                total=total_tools,
            )

            # Score descriptions
            with_desc = total_tools - result.tools_without_description
            self.rubric.score_descriptions(
                score,
                described=with_desc,
                total=total_tools,
            )

            # Score output schemas
            self.rubric.score_output_schema(
                score,
                with_output=result.tools_with_output_schema,
                total=total_tools,
            )

        # Code quality scoring
        self.rubric.score_framework_patterns(
            score,
            follows_patterns=result.follows_framework,
            issues_found=[ci.description for ci in result.code_issues if ci.issue_type == "pattern"],
        )

        self.rubric.score_code_smells(
            score,
            smells_found=result.code_smells,
        )

        self.rubric.score_async_usage(
            score,
            proper_async=result.uses_proper_async,
            issues_found=[ci.description for ci in result.code_issues if ci.issue_type == "async"],
        )

        # Add schema issues to score
        for issue in result.schema_issues:
            score.schema_quality.issues.append(AuditIssue(
                severity=issue.severity,
                category="schema",
                tool_name=issue.tool_name,
                issue=issue.description,
            ))

        # Add code issues to score
        for issue in result.code_issues:
            score.code_quality.issues.append(AuditIssue(
                severity=issue.severity,
                category="code",
                tool_name=None,
                issue=issue.description,
                details=f"File: {issue.file_path}, Line: {issue.line_number}",
            ))

    def _analyze_tool_schema(
        self,
        tool,
        result: StaticAnalysisResult,
    ) -> None:
        """
        Analyze a single tool's schema.

        Args:
            tool: MCPDiscoveredTool instance
            result: StaticAnalysisResult to update
        """
        input_schema = tool.input_schema or {}
        properties = input_schema.get("properties", {})
        required = input_schema.get("required", [])

        # Check for empty schema
        if not properties and input_schema.get("type") == "object":
            result.tools_with_empty_schema += 1
            result.schema_issues.append(SchemaIssue(
                tool_name=tool.tool_name,
                issue_type="empty_schema",
                description="Tool has empty input schema",
                severity=IssueSeverity.INFO,  # May be intentional
            ))

        # Check for missing required fields
        if properties and not required:
            result.tools_without_required += 1
            result.schema_issues.append(SchemaIssue(
                tool_name=tool.tool_name,
                issue_type="no_required",
                description="Tool has properties but no required fields defined",
                severity=IssueSeverity.MEDIUM,
            ))

        # Check for missing description
        if not tool.description or len(tool.description.strip()) < 10:
            result.tools_without_description += 1
            result.schema_issues.append(SchemaIssue(
                tool_name=tool.tool_name,
                issue_type="no_description",
                description="Tool missing meaningful description",
                severity=IssueSeverity.MEDIUM,
            ))

        # Check for output schema
        if tool.output_schema:
            result.tools_with_output_schema += 1

        # Check for complex parameters
        if len(properties) > self.COMPLEX_PARAM_THRESHOLD:
            result.tools_with_complex_params += 1
            result.schema_issues.append(SchemaIssue(
                tool_name=tool.tool_name,
                issue_type="complex_params",
                description=f"Tool has {len(properties)} parameters (>{self.COMPLEX_PARAM_THRESHOLD})",
                severity=IssueSeverity.MEDIUM,
            ))

        # Count typed properties
        for prop_name, prop_schema in properties.items():
            result.total_properties += 1
            if "type" in prop_schema or "$ref" in prop_schema:
                result.typed_properties += 1
            else:
                result.schema_issues.append(SchemaIssue(
                    tool_name=tool.tool_name,
                    issue_type="untyped_property",
                    description=f"Property '{prop_name}' missing type definition",
                    severity=IssueSeverity.LOW,
                ))

    def _analyze_server_code(
        self,
        server,
        result: StaticAnalysisResult,
    ) -> None:
        """
        Analyze server implementation code.

        Args:
            server: MCPServerDefinition instance
            result: StaticAnalysisResult to update
        """
        # Find server implementation file
        server_path = self._find_server_file(server.name)
        if not server_path:
            logger.warning(f"Could not find server file for {server.name}")
            return

        try:
            with open(server_path, 'r', encoding='utf-8') as f:
                code = f.read()

            # Parse AST
            tree = ast.parse(code)

            # Check framework patterns
            self._check_framework_patterns(tree, server_path, result)

            # Check async usage
            self._check_async_usage(tree, server_path, result)

            # Check for code smells
            self._check_code_smells(code, server_path, result)

        except Exception as e:
            logger.error(f"Error analyzing code for {server.name}: {e}")
            result.code_issues.append(CodeIssue(
                file_path=str(server_path),
                line_number=None,
                issue_type="parse_error",
                description=f"Could not parse server code: {str(e)}",
                severity=IssueSeverity.HIGH,
            ))

    def _find_server_file(self, server_name: str) -> Optional[Path]:
        """
        Find the server implementation file.

        Args:
            server_name: Server slug name

        Returns:
            Path to server file or None
        """
        # Map server names to directories
        base_path = Path(__file__).parent.parent

        # Try common patterns
        patterns = [
            base_path / server_name / "server.py",
            base_path / server_name / "mcp_server.py",
            base_path / server_name.replace("-", "_") / "server.py",
            base_path / server_name.replace("-", "_") / "mcp_server.py",
        ]

        for pattern in patterns:
            if pattern.exists():
                return pattern

        return None

    def _check_framework_patterns(
        self,
        tree: ast.AST,
        file_path: Path,
        result: StaticAnalysisResult,
    ) -> None:
        """
        Check if code follows BaseMCPServer patterns.

        Args:
            tree: AST tree
            file_path: Path to file
            result: StaticAnalysisResult to update
        """
        # Look for class that inherits from BaseMCPServer
        has_base_server = False
        has_mcp_tool_decorator = False

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    if isinstance(base, ast.Name) and base.id == "BaseMCPServer":
                        has_base_server = True
                    elif isinstance(base, ast.Attribute) and base.attr == "BaseMCPServer":
                        has_base_server = True

            if isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                for decorator in node.decorator_list:
                    if isinstance(decorator, ast.Name) and decorator.id == "mcp_tool":
                        has_mcp_tool_decorator = True
                    elif isinstance(decorator, ast.Call):
                        if isinstance(decorator.func, ast.Name) and decorator.func.id == "mcp_tool":
                            has_mcp_tool_decorator = True

        if not has_base_server:
            result.follows_framework = False
            result.code_issues.append(CodeIssue(
                file_path=str(file_path),
                line_number=None,
                issue_type="pattern",
                description="Server does not inherit from BaseMCPServer",
                severity=IssueSeverity.MEDIUM,
            ))

        if has_base_server and not has_mcp_tool_decorator:
            result.code_issues.append(CodeIssue(
                file_path=str(file_path),
                line_number=None,
                issue_type="pattern",
                description="Server has no @mcp_tool decorated methods",
                severity=IssueSeverity.MEDIUM,
            ))

    def _check_async_usage(
        self,
        tree: ast.AST,
        file_path: Path,
        result: StaticAnalysisResult,
    ) -> None:
        """
        Check for proper async/await usage.

        Args:
            tree: AST tree
            file_path: Path to file
            result: StaticAnalysisResult to update
        """
        async_methods = 0
        sync_methods = 0

        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                # Check if it's a tool method (has mcp_tool decorator)
                is_tool = any(
                    (isinstance(d, ast.Name) and d.id == "mcp_tool") or
                    (isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id == "mcp_tool")
                    for d in node.decorator_list
                )
                if is_tool:
                    sync_methods += 1

            elif isinstance(node, ast.AsyncFunctionDef):
                async_methods += 1

        # MCP tools should be async
        if sync_methods > 0:
            result.uses_proper_async = False
            result.code_issues.append(CodeIssue(
                file_path=str(file_path),
                line_number=None,
                issue_type="async",
                description=f"{sync_methods} tool methods are not async",
                severity=IssueSeverity.MEDIUM,
            ))

    def _check_code_smells(
        self,
        code: str,
        file_path: Path,
        result: StaticAnalysisResult,
    ) -> None:
        """
        Check for common code smells.

        Args:
            code: Source code
            file_path: Path to file
            result: StaticAnalysisResult to update
        """
        lines = code.split('\n')

        for pattern, description in self.CODE_SMELL_PATTERNS:
            for i, line in enumerate(lines, 1):
                if re.search(pattern, line):
                    smell = f"{description} at line {i}"
                    if smell not in result.code_smells:
                        result.code_smells.append(smell)
                        result.code_issues.append(CodeIssue(
                            file_path=str(file_path),
                            line_number=i,
                            issue_type="smell",
                            description=description,
                            severity=IssueSeverity.MEDIUM if "injection" in description.lower() or "eval" in description.lower() else IssueSeverity.LOW,
                        ))

    def _check_duplicates(
        self,
        tools: List[Any],
        result: StaticAnalysisResult,
    ) -> None:
        """
        Check for duplicate tool names.

        Args:
            tools: List of MCPDiscoveredTool instances
            result: StaticAnalysisResult to update
        """
        from modules.models import MCPDiscoveredTool

        # Get all tool names across all servers
        all_tools = self.db.query(MCPDiscoveredTool.tool_name).all()
        tool_names = [t[0] for t in all_tools]

        # Find duplicates
        seen: Set[str] = set()
        duplicates: Set[str] = set()

        for name in tool_names:
            if name in seen:
                duplicates.add(name)
            seen.add(name)

        # Check if any of this server's tools are duplicates
        server_tool_names = {t.tool_name for t in tools}
        result.duplicate_tool_names = list(duplicates & server_tool_names)

        if result.duplicate_tool_names:
            for name in result.duplicate_tool_names:
                result.schema_issues.append(SchemaIssue(
                    tool_name=name,
                    issue_type="duplicate",
                    description=f"Tool name '{name}' exists in multiple servers",
                    severity=IssueSeverity.LOW,
                ))

    def get_platform_summary(self) -> Dict[str, Any]:
        """
        Get a summary of schema issues across all servers.

        Returns:
            Summary dictionary
        """
        from modules.models import MCPServerDefinition, MCPDiscoveredTool

        # Count totals
        total_servers = self.db.query(MCPServerDefinition).filter(
            MCPServerDefinition.is_internal == True
        ).count()

        total_tools = self.db.query(MCPDiscoveredTool).count()

        # Count schema issues
        tools = self.db.query(MCPDiscoveredTool).all()

        empty_schemas = 0
        no_required = 0
        no_description = 0
        complex_params = 0
        with_output_schema = 0

        for tool in tools:
            input_schema = tool.input_schema or {}
            properties = input_schema.get("properties", {})
            required = input_schema.get("required", [])

            if not properties and input_schema.get("type") == "object":
                empty_schemas += 1

            if properties and not required:
                no_required += 1

            if not tool.description or len(tool.description.strip()) < 10:
                no_description += 1

            if len(properties) > self.COMPLEX_PARAM_THRESHOLD:
                complex_params += 1

            if tool.output_schema:
                with_output_schema += 1

        # Find duplicates
        tool_names = [t.tool_name for t in tools]
        seen: Set[str] = set()
        duplicates: Set[str] = set()
        for name in tool_names:
            if name in seen:
                duplicates.add(name)
            seen.add(name)

        return {
            "total_servers": total_servers,
            "total_tools": total_tools,
            "schema_issues": {
                "empty_schemas": empty_schemas,
                "empty_schemas_pct": round(empty_schemas / total_tools * 100, 1) if total_tools else 0,
                "no_required_fields": no_required,
                "no_required_fields_pct": round(no_required / total_tools * 100, 1) if total_tools else 0,
                "no_description": no_description,
                "complex_params": complex_params,
                "with_output_schema": with_output_schema,
                "without_output_schema": total_tools - with_output_schema,
            },
            "duplicate_tool_names": list(duplicates),
            "duplicate_count": len(duplicates),
        }
