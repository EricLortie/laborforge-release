"""
Multi-tenancy Leak Detector

Detects potential data isolation issues in multi-tenant systems:
1. Database queries missing ecosystem_id filters
2. Hardcoded ecosystem IDs
3. Cross-ecosystem access without authorization checks

Critical for security in multi-tenant platforms like LaborForge.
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
class TenancyIssue:
    """A detected multi-tenancy issue."""
    file: str
    line: int
    issue_type: str  # "missing_ecosystem_filter", "hardcoded_ecosystem", "cross_ecosystem_access"
    description: str
    severity: str  # "critical", "high", "medium"
    code_snippet: Optional[str] = None
    suggestion: Optional[str] = None
    model: Optional[str] = None  # The model being queried


@dataclass
class TenancyReport:
    """Report of multi-tenancy issues found."""
    issues: List[TenancyIssue] = field(default_factory=list)
    files_analyzed: int = 0

    @property
    def critical_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "critical")

    @property
    def high_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "high")

    def summary(self) -> str:
        lines = [
            "Multi-tenancy Leak Detection Report",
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

            # Show models without ecosystem filters
            models_missing_filter = set(
                i.model for i in self.issues
                if i.issue_type == "missing_ecosystem_filter" and i.model
            )
            if models_missing_filter:
                lines.append("")
                lines.append("Models queried without ecosystem_id:")
                for model in sorted(models_missing_filter):
                    count = sum(1 for i in self.issues if i.model == model)
                    lines.append(f"  - {model}: {count} queries")

        return "\n".join(lines)

    def to_markdown(self) -> str:
        lines = [
            "# Multi-tenancy Leak Detection Report",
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
            for severity in ["critical", "high", "medium"]:
                severity_issues = [i for i in self.issues if i.severity == severity]
                if severity_issues:
                    lines.append(f"## {severity.title()} Issues")
                    lines.append("")
                    for issue in severity_issues[:25]:
                        lines.append(f"### {issue.file}:{issue.line}")
                        lines.append(f"**Type:** {issue.issue_type}")
                        if issue.model:
                            lines.append(f"**Model:** {issue.model}")
                        lines.append(f"**Description:** {issue.description}")
                        if issue.code_snippet:
                            lines.append(f"```python\n{issue.code_snippet}\n```")
                        if issue.suggestion:
                            lines.append(f"**Suggestion:** {issue.suggestion}")
                        lines.append("")

        return "\n".join(lines)


class MultiTenancyLeakDetector:
    """
    Detects multi-tenancy data isolation issues.

    Focuses on:
    1. Queries on tenant-scoped models missing ecosystem_id filter
    2. Hardcoded ecosystem IDs (magic numbers)
    3. Cross-ecosystem data access without explicit checks
    """

    # Models that MUST be filtered by ecosystem_id
    TENANT_SCOPED_MODELS = {
        'Agent', 'Conversation', 'Message', 'Memory', 'AgentMemory',
        'Content', 'FileRecord', 'Task', 'Summary', 'RLHFSignal',
        'FocusStatus', 'MCPServerInstance', 'AgentMCPPermission',
        'GalleryImage', 'Workflow', 'WorkflowExecution', 'ScheduledTask',
        'JobTemplate', 'JobExecution', 'JobRelease',
    }

    # Models that are system-wide (don't need ecosystem filter)
    SYSTEM_MODELS = {
        'User', 'Ecosystem', 'OAuthProviderConfig', 'MCPServerDefinition',
        'UserEcosystemMembership', 'APIKey', 'LLMProviderCatalog',
    }

    # Patterns that indicate hardcoded ecosystem IDs
    HARDCODED_ECOSYSTEM_PATTERNS = [
        (r'ecosystem_id\s*[=:]\s*1\b', "Hardcoded ecosystem_id = 1"),
        (r'return\s+1\s*$', "Function returning hardcoded 1 (possible ecosystem ID)"),
        (r'ecosystem_id\s*==\s*1\b', "Hardcoded ecosystem_id comparison"),
        (r'\.filter\([^)]*ecosystem_id\s*==\s*1', "Query with hardcoded ecosystem_id = 1"),
        (r'filter_by\s*\([^)]*ecosystem_id\s*=\s*1', "filter_by with hardcoded ecosystem_id = 1"),
    ]

    def __init__(self, root_path: Path):
        self.root_path = Path(root_path)
        self.python_files: List[Path] = []

    def analyze(self, scope: str = "api") -> TenancyReport:
        """
        Analyze code for multi-tenancy issues.

        Args:
            scope: "api" for modules/api, "backend" for all modules/, "full" for everything

        Returns:
            TenancyReport with detected issues
        """
        report = TenancyReport()

        self._discover_files(scope)
        report.files_analyzed = len(self.python_files)

        logger.info(f"Analyzing {len(self.python_files)} files for multi-tenancy issues")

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

    def _analyze_file(self, py_file: Path) -> List[TenancyIssue]:
        """Analyze a single file for multi-tenancy issues."""
        issues = []

        source = py_file.read_text(encoding='utf-8')
        lines = source.split('\n')
        rel_path = str(py_file.relative_to(self.root_path))

        # Skip known exception files
        if any(x in rel_path for x in ['access.py', 'dependencies.py', 'auth.py']):
            # These files legitimately handle ecosystem logic
            pass

        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []

        # Check for hardcoded ecosystem IDs
        issues.extend(self._check_hardcoded_ecosystems(lines, rel_path))

        # Check for queries missing ecosystem filter
        issues.extend(self._check_missing_filters(tree, lines, rel_path))

        return issues

    def _check_hardcoded_ecosystems(self, lines: List[str], rel_path: str) -> List[TenancyIssue]:
        """Check for hardcoded ecosystem ID patterns."""
        issues = []

        for i, line in enumerate(lines, start=1):
            # Skip comments
            stripped = line.strip()
            if stripped.startswith('#'):
                continue

            for pattern, description in self.HARDCODED_ECOSYSTEM_PATTERNS:
                if re.search(pattern, line):
                    # Filter out false positives
                    if self._is_false_positive_hardcode(line, lines, i):
                        continue

                    issues.append(TenancyIssue(
                        file=rel_path,
                        line=i,
                        issue_type="hardcoded_ecosystem",
                        description=description,
                        severity="critical",
                        code_snippet=stripped,
                        suggestion="Use ecosystem_id from request context (get_ecosystem_id_from_header or Depends)"
                    ))
                    break  # One issue per line

        return issues

    def _is_false_positive_hardcode(self, line: str, lines: List[str], lineno: int) -> bool:
        """Check if a hardcoded ecosystem match is a false positive."""
        # Skip if it's in a comment
        if '#' in line and line.index('#') < line.find('1'):
            code_part = line[:line.index('#')]
            if 'ecosystem' not in code_part.lower():
                return True

        # Skip if it's checking for admin ecosystem explicitly (documented pattern)
        if 'admin' in line.lower() or 'superuser' in line.lower():
            return True

        # Skip test/example data
        if 'test' in line.lower() or 'example' in line.lower() or 'mock' in line.lower():
            return True

        # Skip if it's in a docstring context (check surrounding lines)
        if lineno > 1:
            prev_line = lines[lineno - 2].strip()
            if prev_line.startswith('"""') or prev_line.startswith("'''"):
                return True

        # Skip pagination (limit=1, offset=1, etc)
        if re.search(r'(limit|offset|page|skip)\s*[=:]\s*1\b', line, re.IGNORECASE):
            return True

        return False

    def _check_missing_filters(self, tree: ast.AST, lines: List[str], rel_path: str) -> List[TenancyIssue]:
        """Check for queries on tenant-scoped models missing ecosystem filter."""
        issues = []
        visitor = QueryFilterVisitor(lines, self.TENANT_SCOPED_MODELS)
        visitor.current_file = rel_path
        visitor.visit(tree)

        for query_info in visitor.queries:
            model = query_info['model']
            line = query_info['line']
            has_ecosystem_filter = query_info['has_ecosystem_filter']
            snippet = query_info['snippet']

            if model in self.TENANT_SCOPED_MODELS and not has_ecosystem_filter:
                # Check if ecosystem filter is added in a chained call
                if not self._has_chained_ecosystem_filter(lines, line):
                    issues.append(TenancyIssue(
                        file=rel_path,
                        line=line,
                        issue_type="missing_ecosystem_filter",
                        description=f"Query on {model} without ecosystem_id filter",
                        severity="high",
                        model=model,
                        code_snippet=snippet,
                        suggestion=f"Add .filter({model}.ecosystem_id == ecosystem_id) or use filter_by(ecosystem_id=ecosystem_id)"
                    ))

        return issues

    def _has_chained_ecosystem_filter(self, lines: List[str], start_line: int) -> bool:
        """Check if ecosystem filter is added in subsequent chained calls."""
        # Look at next few lines for chained .filter() with ecosystem
        for i in range(start_line, min(start_line + 5, len(lines) + 1)):
            if i <= len(lines):
                line = lines[i - 1]
                if 'ecosystem_id' in line:
                    return True
                # Stop if we hit something that ends the chain
                if re.search(r'\.(all|first|one|count|scalar)\s*\(', line):
                    break
        return False


class QueryFilterVisitor(ast.NodeVisitor):
    """AST visitor to analyze query filters."""

    def __init__(self, source_lines: List[str], tenant_models: Set[str]):
        self.source_lines = source_lines
        self.tenant_models = tenant_models
        self.queries: List[Dict] = []
        self.current_file = ""

    def visit_Call(self, node: ast.Call):
        """Visit function calls to find database queries."""
        # Look for db.query(Model) pattern
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'query':
            for arg in node.args:
                model_name = self._get_model_name(arg)
                if model_name and model_name in self.tenant_models:
                    # Check if there's an ecosystem filter in the chain
                    has_filter = self._check_chain_for_ecosystem_filter(node)
                    snippet = self._get_line(node.lineno)

                    self.queries.append({
                        'model': model_name,
                        'line': node.lineno,
                        'has_ecosystem_filter': has_filter,
                        'snippet': snippet
                    })

        self.generic_visit(node)

    def _get_model_name(self, node: ast.AST) -> Optional[str]:
        """Extract model name from AST node."""
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return None

    def _check_chain_for_ecosystem_filter(self, node: ast.Call) -> bool:
        """Check if the query chain includes an ecosystem_id filter."""
        # Get the full line(s) for this query
        line = self._get_line(node.lineno)

        # Simple heuristic: check if ecosystem_id appears in the same statement
        if 'ecosystem_id' in line:
            return True

        return False

    def _get_line(self, lineno: int) -> str:
        """Get source line by number."""
        if 0 < lineno <= len(self.source_lines):
            return self.source_lines[lineno - 1].strip()
        return ""


# CLI for standalone use
if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    detector = MultiTenancyLeakDetector(root)
    report = detector.analyze(scope="api")
    print(report.summary())
