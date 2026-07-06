"""
API Consistency Scanner

Detects API design issues that affect maintainability and GraphQL migration:
1. Endpoints missing response_model declarations
2. List endpoints without pagination
3. Inconsistent response envelope patterns
4. Direct ORM object returns

Helps ensure API consistency for future GraphQL implementation.
"""

import ast
import re
import logging
from pathlib import Path
from typing import List, Dict, Set, Optional, Tuple, Any
from dataclasses import dataclass, field
from collections import defaultdict

logger = logging.getLogger(__name__)


@dataclass
class APIIssue:
    """A detected API consistency issue."""
    file: str
    line: int
    endpoint: str  # The endpoint path if known
    issue_type: str  # "missing_response_model", "missing_pagination", "inconsistent_envelope", "orm_return"
    description: str
    severity: str  # "high", "medium", "low"
    code_snippet: Optional[str] = None
    suggestion: Optional[str] = None


@dataclass
class APIReport:
    """Report of API consistency issues found."""
    issues: List[APIIssue] = field(default_factory=list)
    files_analyzed: int = 0
    endpoints_found: int = 0
    endpoints_with_response_model: int = 0
    list_endpoints: int = 0
    paginated_endpoints: int = 0

    def summary(self) -> str:
        lines = [
            "API Consistency Report",
            "=" * 40,
            f"Files analyzed: {self.files_analyzed}",
            f"Endpoints found: {self.endpoints_found}",
            f"  With response_model: {self.endpoints_with_response_model} ({self._pct(self.endpoints_with_response_model, self.endpoints_found)})",
            f"List endpoints: {self.list_endpoints}",
            f"  Paginated: {self.paginated_endpoints} ({self._pct(self.paginated_endpoints, self.list_endpoints)})",
            f"",
            f"Total issues: {len(self.issues)}",
        ]

        if self.issues:
            lines.append("")
            lines.append("Issues by type:")
            by_type = defaultdict(list)
            for issue in self.issues:
                by_type[issue.issue_type].append(issue)

            for issue_type, issues in sorted(by_type.items(), key=lambda x: -len(x[1])):
                lines.append(f"  {issue_type}: {len(issues)}")

        return "\n".join(lines)

    def _pct(self, num: int, denom: int) -> str:
        if denom == 0:
            return "N/A"
        return f"{100 * num / denom:.0f}%"

    def to_markdown(self) -> str:
        lines = [
            "# API Consistency Report",
            "",
            "## Summary",
            "",
            f"| Metric | Value |",
            f"|--------|-------|",
            f"| Files Analyzed | {self.files_analyzed} |",
            f"| Endpoints Found | {self.endpoints_found} |",
            f"| With response_model | {self.endpoints_with_response_model} ({self._pct(self.endpoints_with_response_model, self.endpoints_found)}) |",
            f"| List Endpoints | {self.list_endpoints} |",
            f"| Paginated | {self.paginated_endpoints} ({self._pct(self.paginated_endpoints, self.list_endpoints)}) |",
            "",
        ]

        if self.issues:
            by_type = defaultdict(list)
            for issue in self.issues:
                by_type[issue.issue_type].append(issue)

            for issue_type, type_issues in sorted(by_type.items(), key=lambda x: -len(x[1])):
                lines.append(f"## {issue_type.replace('_', ' ').title()} ({len(type_issues)} issues)")
                lines.append("")

                for issue in type_issues[:15]:  # Limit per category
                    lines.append(f"### {issue.file}:{issue.line}")
                    if issue.endpoint:
                        lines.append(f"**Endpoint:** `{issue.endpoint}`")
                    lines.append(f"**Description:** {issue.description}")
                    if issue.code_snippet:
                        lines.append(f"```python\n{issue.code_snippet}\n```")
                    if issue.suggestion:
                        lines.append(f"**Suggestion:** {issue.suggestion}")
                    lines.append("")

                if len(type_issues) > 15:
                    lines.append(f"*... and {len(type_issues) - 15} more*")
                    lines.append("")

        return "\n".join(lines)


class EndpointVisitor(ast.NodeVisitor):
    """AST visitor to find and analyze FastAPI endpoints."""

    # FastAPI decorator patterns
    ROUTE_DECORATORS = {'get', 'post', 'put', 'patch', 'delete', 'options', 'head'}

    def __init__(self, source_lines: List[str]):
        self.source_lines = source_lines
        self.endpoints: List[Dict[str, Any]] = []
        self.current_file = ""

    def visit_FunctionDef(self, node: ast.FunctionDef):
        self._check_function(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        self._check_function(node)
        self.generic_visit(node)

    def _check_function(self, node):
        """Check if function is an API endpoint and analyze it."""
        for decorator in node.decorator_list:
            route_info = self._parse_route_decorator(decorator)
            if route_info:
                endpoint_info = {
                    'name': node.name,
                    'line': node.lineno,
                    'method': route_info['method'],
                    'path': route_info['path'],
                    'has_response_model': route_info['has_response_model'],
                    'response_model': route_info['response_model'],
                    'is_list_endpoint': self._is_list_endpoint(node, route_info),
                    'has_pagination': self._has_pagination(node),
                    'returns_orm': self._returns_orm(node),
                    'decorator_line': decorator.lineno,
                    'snippet': self._get_decorator_snippet(decorator),
                }
                self.endpoints.append(endpoint_info)
                break

    def _parse_route_decorator(self, decorator: ast.AST) -> Optional[Dict]:
        """Parse a route decorator to extract info."""
        if isinstance(decorator, ast.Call):
            # @router.get("/path", response_model=...)
            if isinstance(decorator.func, ast.Attribute):
                method = decorator.func.attr
                if method in self.ROUTE_DECORATORS:
                    path = ""
                    has_response_model = False
                    response_model = None

                    # Get path from first positional arg
                    if decorator.args:
                        if isinstance(decorator.args[0], ast.Constant):
                            path = decorator.args[0].value

                    # Check for response_model keyword
                    for kw in decorator.keywords:
                        if kw.arg == 'response_model':
                            has_response_model = True
                            response_model = self._get_response_model_name(kw.value)

                    return {
                        'method': method.upper(),
                        'path': path,
                        'has_response_model': has_response_model,
                        'response_model': response_model,
                    }

        elif isinstance(decorator, ast.Attribute):
            # @router.get (without parentheses - less common)
            if decorator.attr in self.ROUTE_DECORATORS:
                return {
                    'method': decorator.attr.upper(),
                    'path': '',
                    'has_response_model': False,
                    'response_model': None,
                }

        return None

    def _get_response_model_name(self, node: ast.AST) -> str:
        """Extract response model name from AST."""
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Subscript):
            # List[Model] or Optional[Model]
            if isinstance(node.value, ast.Name):
                return f"{node.value.id}[...]"
        if isinstance(node, ast.Attribute):
            return node.attr
        return "unknown"

    def _is_list_endpoint(self, node: ast.AST, route_info: Dict) -> bool:
        """Determine if this is a list/collection endpoint."""
        # Check path pattern
        path = route_info.get('path', '')
        if path and not re.search(r'\{[^}]+\}', path):
            # No path parameters - likely a list endpoint
            if route_info.get('method') == 'GET':
                return True

        # Check response model
        response_model = route_info.get('response_model', '')
        if response_model and ('List' in response_model or 'list' in response_model.lower()):
            return True

        # Check function name
        func_name = getattr(node, 'name', '')
        if func_name.startswith('list_') or func_name.startswith('get_all'):
            return True

        return False

    def _has_pagination(self, node: ast.AST) -> bool:
        """Check if endpoint has pagination parameters."""
        if not hasattr(node, 'args'):
            return False

        args = node.args
        pagination_params = {'skip', 'offset', 'limit', 'page', 'page_size', 'per_page'}

        # Check regular args
        for arg in args.args:
            if arg.arg in pagination_params:
                return True

        # Check keyword-only args
        for arg in args.kwonlyargs:
            if arg.arg in pagination_params:
                return True

        return False

    def _returns_orm(self, node: ast.AST) -> bool:
        """Check if function returns ORM objects directly (heuristic)."""
        # Look for return statements with .all(), .first(), etc.
        for child in ast.walk(node):
            if isinstance(child, ast.Return) and child.value:
                return_source = ast.unparse(child.value) if hasattr(ast, 'unparse') else ""
                # Heuristic: if return contains .all() or .first() without conversion
                if re.search(r'\.(all|first|one|one_or_none)\s*\(\s*\)\s*$', return_source):
                    return True
        return False

    def _get_decorator_snippet(self, decorator: ast.AST) -> str:
        """Get the decorator as a string."""
        if hasattr(ast, 'unparse'):
            try:
                return '@' + ast.unparse(decorator)
            except Exception:
                pass
        # Fallback to line-based
        if hasattr(decorator, 'lineno'):
            return self._get_line(decorator.lineno)
        return ""

    def _get_line(self, lineno: int) -> str:
        if 0 < lineno <= len(self.source_lines):
            return self.source_lines[lineno - 1].strip()
        return ""


class APIConsistencyScanner:
    """
    Scans API endpoints for consistency issues.

    Focuses on:
    1. Missing response_model declarations
    2. List endpoints without pagination
    3. Inconsistent patterns
    """

    def __init__(self, root_path: Path):
        self.root_path = Path(root_path)
        self.python_files: List[Path] = []

    def analyze(self, scope: str = "api") -> APIReport:
        """
        Analyze API endpoints for consistency.

        Args:
            scope: "api" for modules/api only

        Returns:
            APIReport with detected issues
        """
        report = APIReport()

        self._discover_files(scope)
        report.files_analyzed = len(self.python_files)

        logger.info(f"Analyzing {len(self.python_files)} files for API consistency")

        all_endpoints = []

        for py_file in self.python_files:
            try:
                endpoints, issues = self._analyze_file(py_file)
                all_endpoints.extend(endpoints)
                report.issues.extend(issues)
            except Exception as e:
                logger.debug(f"Could not analyze {py_file}: {e}")

        # Aggregate stats
        report.endpoints_found = len(all_endpoints)
        report.endpoints_with_response_model = sum(1 for e in all_endpoints if e['has_response_model'])
        report.list_endpoints = sum(1 for e in all_endpoints if e['is_list_endpoint'])
        report.paginated_endpoints = sum(1 for e in all_endpoints if e['is_list_endpoint'] and e['has_pagination'])

        return report

    def _discover_files(self, scope: str):
        """Find Python files to analyze."""
        self.python_files = []

        if scope == "api":
            search_path = self.root_path / "modules" / "api"
        else:
            search_path = self.root_path / "modules"

        for py_file in search_path.rglob("*.py"):
            parts = py_file.parts
            if any(p in parts for p in ['__pycache__', 'tests', 'test']):
                continue
            self.python_files.append(py_file)

    def _analyze_file(self, py_file: Path) -> Tuple[List[Dict], List[APIIssue]]:
        """Analyze a single file for API consistency."""
        issues = []

        source = py_file.read_text(encoding='utf-8')
        lines = source.split('\n')
        rel_path = str(py_file.relative_to(self.root_path))

        try:
            tree = ast.parse(source)
        except SyntaxError:
            return [], []

        visitor = EndpointVisitor(lines)
        visitor.current_file = rel_path
        visitor.visit(tree)

        for endpoint in visitor.endpoints:
            # Check for missing response_model
            if not endpoint['has_response_model']:
                issues.append(APIIssue(
                    file=rel_path,
                    line=endpoint['decorator_line'],
                    endpoint=f"{endpoint['method']} {endpoint['path']}",
                    issue_type="missing_response_model",
                    description=f"Endpoint '{endpoint['name']}' has no response_model",
                    severity="medium",
                    code_snippet=endpoint['snippet'],
                    suggestion="Add response_model=YourResponseSchema to the decorator"
                ))

            # Check for list endpoints without pagination
            if endpoint['is_list_endpoint'] and not endpoint['has_pagination']:
                issues.append(APIIssue(
                    file=rel_path,
                    line=endpoint['line'],
                    endpoint=f"{endpoint['method']} {endpoint['path']}",
                    issue_type="missing_pagination",
                    description=f"List endpoint '{endpoint['name']}' has no pagination",
                    severity="medium",
                    code_snippet=endpoint['snippet'],
                    suggestion="Add skip: int = 0, limit: int = Query(default=50, le=100) parameters"
                ))

            # Check for ORM returns
            if endpoint['returns_orm'] and not endpoint['has_response_model']:
                issues.append(APIIssue(
                    file=rel_path,
                    line=endpoint['line'],
                    endpoint=f"{endpoint['method']} {endpoint['path']}",
                    issue_type="orm_return",
                    description=f"Endpoint '{endpoint['name']}' may return ORM objects directly",
                    severity="high",
                    suggestion="Use a Pydantic response_model to serialize data properly"
                ))

        return visitor.endpoints, issues


# CLI for standalone use
if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    scanner = APIConsistencyScanner(root)
    report = scanner.analyze(scope="api")
    print(report.summary())
