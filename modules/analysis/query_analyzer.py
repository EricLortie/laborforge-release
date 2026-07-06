"""
N+1 Query Detector

Detects database query patterns that cause performance issues:
1. Queries inside loops (N+1 pattern)
2. Missing eager loading for relationships
3. Sequential queries that could be batched

Critical for GraphQL readiness where nested resolvers amplify these issues.
"""

import ast
import re
import logging
from pathlib import Path
from typing import List, Dict, Set, Optional, Tuple
from dataclasses import dataclass, field
from collections import defaultdict

logger = logging.getLogger(__name__)


@dataclass
class N1QueryIssue:
    """A detected N+1 or query performance issue."""
    file: str
    line: int
    issue_type: str  # "loop_query", "missing_eager_load", "sequential_queries"
    description: str
    severity: str  # "critical", "high", "medium"
    code_snippet: Optional[str] = None
    suggestion: Optional[str] = None


@dataclass
class N1QueryReport:
    """Report of N+1 query issues found."""
    issues: List[N1QueryIssue] = field(default_factory=list)
    files_analyzed: int = 0

    @property
    def critical_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "critical")

    @property
    def high_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "high")

    def summary(self) -> str:
        lines = [
            "N+1 Query Detection Report",
            "=" * 40,
            f"Files analyzed: {self.files_analyzed}",
            f"Total issues: {len(self.issues)}",
            f"  Critical: {self.critical_count}",
            f"  High: {self.high_count}",
            f"  Medium: {len(self.issues) - self.critical_count - self.high_count}",
        ]

        if self.issues:
            lines.append("")
            lines.append("Issues by type:")
            by_type = defaultdict(list)
            for issue in self.issues:
                by_type[issue.issue_type].append(issue)

            for issue_type, issues in sorted(by_type.items()):
                lines.append(f"  {issue_type}: {len(issues)}")

        return "\n".join(lines)

    def to_markdown(self) -> str:
        lines = [
            "# N+1 Query Detection Report",
            "",
            f"**Files Analyzed:** {self.files_analyzed}",
            f"**Total Issues:** {len(self.issues)}",
            "",
            "| Severity | Count |",
            "|----------|-------|",
            f"| Critical | {self.critical_count} |",
            f"| High | {self.high_count} |",
            f"| Medium | {len(self.issues) - self.critical_count - self.high_count} |",
            "",
        ]

        if self.issues:
            # Group by severity
            for severity in ["critical", "high", "medium"]:
                severity_issues = [i for i in self.issues if i.severity == severity]
                if severity_issues:
                    lines.append(f"## {severity.title()} Issues")
                    lines.append("")
                    for issue in severity_issues[:20]:  # Limit per category
                        lines.append(f"### {issue.file}:{issue.line}")
                        lines.append(f"**Type:** {issue.issue_type}")
                        lines.append(f"**Description:** {issue.description}")
                        if issue.code_snippet:
                            lines.append(f"```python\n{issue.code_snippet}\n```")
                        if issue.suggestion:
                            lines.append(f"**Suggestion:** {issue.suggestion}")
                        lines.append("")

        return "\n".join(lines)


class QueryVisitor(ast.NodeVisitor):
    """AST visitor to find query patterns."""

    # SQLAlchemy query method names
    QUERY_METHODS = {
        'query', 'filter', 'filter_by', 'all', 'first', 'one',
        'one_or_none', 'scalar', 'count', 'exists', 'get',
        'execute', 'scalar_one', 'scalars'
    }

    # Methods that trigger lazy loading
    RELATIONSHIP_ACCESS_PATTERNS = {
        'append', 'extend', 'remove', '__iter__', '__getitem__'
    }

    def __init__(self, source_lines: List[str]):
        self.source_lines = source_lines
        self.issues: List[N1QueryIssue] = []
        self.current_file = ""
        self.loop_stack: List[Tuple[int, str]] = []  # (line, type)
        self.function_queries: Dict[str, List[int]] = defaultdict(list)  # func_name -> query lines
        self.current_function: Optional[str] = None

    def visit_FunctionDef(self, node: ast.FunctionDef):
        old_function = self.current_function
        self.current_function = node.name
        self.generic_visit(node)
        self.current_function = old_function

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        old_function = self.current_function
        self.current_function = node.name
        self.generic_visit(node)
        self.current_function = old_function

    def visit_For(self, node: ast.For):
        self.loop_stack.append((node.lineno, 'for'))
        self.generic_visit(node)
        self.loop_stack.pop()

    def visit_While(self, node: ast.While):
        self.loop_stack.append((node.lineno, 'while'))
        self.generic_visit(node)
        self.loop_stack.pop()

    def visit_ListComp(self, node: ast.ListComp):
        self.loop_stack.append((node.lineno, 'listcomp'))
        self.generic_visit(node)
        self.loop_stack.pop()

    def visit_Call(self, node: ast.Call):
        # Check if this is a database query
        if self._is_query_call(node):
            line = node.lineno
            snippet = self._get_line(line)

            # Track query for sequential detection
            if self.current_function:
                self.function_queries[self.current_function].append(line)

            # Check if inside a loop
            if self.loop_stack:
                loop_line, loop_type = self.loop_stack[-1]
                self.issues.append(N1QueryIssue(
                    file=self.current_file,
                    line=line,
                    issue_type="loop_query",
                    description=f"Database query inside {loop_type} loop (started at line {loop_line})",
                    severity="critical",
                    code_snippet=snippet,
                    suggestion="Use eager loading (joinedload/selectinload) or batch the queries before the loop"
                ))

        self.generic_visit(node)

    def _is_query_call(self, node: ast.Call) -> bool:
        """Check if a call is a database query."""
        # Check for db.query(...) pattern
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in self.QUERY_METHODS:
                return True
            # Check for chained calls like .filter().all()
            if isinstance(node.func.value, ast.Call):
                return self._is_query_call(node.func.value)

        # Check for session.execute() pattern
        if isinstance(node.func, ast.Attribute):
            if node.func.attr == 'execute':
                return True

        return False

    def _get_line(self, lineno: int) -> str:
        """Get source line by number."""
        if 0 < lineno <= len(self.source_lines):
            return self.source_lines[lineno - 1].strip()
        return ""


class EagerLoadVisitor(ast.NodeVisitor):
    """Detect missing eager loading patterns."""

    EAGER_LOAD_OPTIONS = {'joinedload', 'selectinload', 'subqueryload', 'lazyload'}

    def __init__(self, source_lines: List[str]):
        self.source_lines = source_lines
        self.issues: List[N1QueryIssue] = []
        self.current_file = ""
        self.queries_with_options: Set[int] = set()  # Lines with .options()
        self.relationship_accesses: List[Tuple[int, str]] = []  # (line, attribute)

    def visit_Call(self, node: ast.Call):
        # Track queries with .options()
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'options':
            self.queries_with_options.add(node.lineno)

        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute):
        # Look for relationship access patterns
        # This is heuristic - we look for common relationship names
        relationship_hints = {
            'ecosystem', 'agent', 'agents', 'user', 'users',
            'memories', 'conversations', 'messages', 'files',
            'permissions', 'memberships', 'tasks', 'children', 'parent'
        }

        if node.attr in relationship_hints:
            # Check if this might be accessing a relationship
            line = node.lineno
            snippet = self._get_line(line)

            # Skip if it's defining the relationship, not accessing
            if 'relationship(' not in snippet and '=' not in snippet[:snippet.find(node.attr)] if node.attr in snippet else True:
                self.relationship_accesses.append((line, node.attr))

        self.generic_visit(node)

    def _get_line(self, lineno: int) -> str:
        if 0 < lineno <= len(self.source_lines):
            return self.source_lines[lineno - 1].strip()
        return ""


class N1QueryDetector:
    """
    Detects N+1 query patterns in Python code.

    Focuses on:
    1. Database queries inside loops
    2. Missing eager loading for known relationships
    3. Sequential queries that could be combined
    """

    def __init__(self, root_path: Path):
        self.root_path = Path(root_path)
        self.python_files: List[Path] = []

    def analyze(self, scope: str = "api") -> N1QueryReport:
        """
        Analyze code for N+1 query patterns.

        Args:
            scope: "api" for modules/api, "backend" for all modules/, "full" for everything

        Returns:
            N1QueryReport with detected issues
        """
        report = N1QueryReport()

        # Discover files based on scope
        self._discover_files(scope)
        report.files_analyzed = len(self.python_files)

        logger.info(f"Analyzing {len(self.python_files)} files for N+1 query patterns")

        for py_file in self.python_files:
            try:
                issues = self._analyze_file(py_file)
                report.issues.extend(issues)
            except Exception as e:
                logger.debug(f"Could not analyze {py_file}: {e}")

        # Sort by severity
        severity_order = {"critical": 0, "high": 1, "medium": 2}
        report.issues.sort(key=lambda x: (severity_order.get(x.severity, 3), x.file, x.line))

        return report

    def _discover_files(self, scope: str):
        """Find Python files to analyze based on scope."""
        self.python_files = []

        if scope == "api":
            search_path = self.root_path / "modules" / "api"
        elif scope == "backend":
            search_path = self.root_path / "modules"
        else:
            search_path = self.root_path

        for py_file in search_path.rglob("*.py"):
            parts = py_file.parts
            if any(p in parts for p in [
                '__pycache__', '.git', 'node_modules', 'venv', '.venv',
                'alembic', 'tests', 'test'
            ]):
                continue
            self.python_files.append(py_file)

    def _analyze_file(self, py_file: Path) -> List[N1QueryIssue]:
        """Analyze a single file for N+1 patterns."""
        issues = []

        source = py_file.read_text(encoding='utf-8')
        lines = source.split('\n')
        rel_path = str(py_file.relative_to(self.root_path))

        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []

        # Check for loop queries
        visitor = QueryVisitor(lines)
        visitor.current_file = rel_path
        visitor.visit(tree)
        issues.extend(visitor.issues)

        # Check for sequential queries in same function
        for func_name, query_lines in visitor.function_queries.items():
            if len(query_lines) >= 3:
                # Multiple queries in same function might be N+1
                # Check if they're close together (within 10 lines)
                for i in range(len(query_lines) - 2):
                    if query_lines[i + 2] - query_lines[i] < 15:
                        issues.append(N1QueryIssue(
                            file=rel_path,
                            line=query_lines[i],
                            issue_type="sequential_queries",
                            description=f"Function '{func_name}' has {len(query_lines)} database queries - consider batching",
                            severity="medium",
                            suggestion="Consider combining queries with JOINs or using eager loading"
                        ))
                        break  # One warning per function

        # Check for relationship access patterns
        eager_visitor = EagerLoadVisitor(lines)
        eager_visitor.current_file = rel_path
        eager_visitor.visit(tree)

        # Heuristic: relationship access in a loop context
        # This is approximate - would need type info for accuracy
        for line, attr in eager_visitor.relationship_accesses:
            # Check if there's a for loop within 10 lines before this
            for check_line in range(max(1, line - 10), line):
                if check_line <= len(lines):
                    line_content = lines[check_line - 1]
                    if re.match(r'\s*for\s+\w+\s+in\s+', line_content):
                        issues.append(N1QueryIssue(
                            file=rel_path,
                            line=line,
                            issue_type="missing_eager_load",
                            description=f"Accessing '{attr}' relationship inside loop - may cause lazy loading",
                            severity="high",
                            code_snippet=lines[line - 1].strip() if line <= len(lines) else "",
                            suggestion=f"Add .options(selectinload(Model.{attr})) to the query"
                        ))
                        break

        return issues


# CLI for standalone use
if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    detector = N1QueryDetector(root)
    report = detector.analyze(scope="api")
    print(report.summary())
    print("\n" + "=" * 40 + "\n")
    print(report.to_markdown())
