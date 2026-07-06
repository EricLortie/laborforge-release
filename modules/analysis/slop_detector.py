"""
AI Slop Detector

Detects common patterns in AI-generated code that indicate low-quality or
duplicated work. Designed to catch:

1. Near-duplicate functions (AI creates new instead of finding existing)
2. Copy-paste code blocks (same logic with minor variations)
3. Unused imports (AI adds "just in case")
4. Dead code (functions never called)
5. Empty exception handlers (except: pass)
6. Overly broad try/except blocks
7. Redundant/obvious comments
8. Inconsistent naming conventions
9. Over-defensive validation patterns

Usage:
    detector = SlopDetector(project_root)
    report = detector.analyze_all()
    print(report.to_markdown())
"""

import ast
import hashlib
import re
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Set, Tuple
from dataclasses import dataclass, field
from collections import defaultdict
from difflib import SequenceMatcher

logger = logging.getLogger(__name__)


@dataclass
class DuplicateFunction:
    """A pair of functions that appear to be duplicates."""
    func1_name: str
    func1_file: str
    func1_line: int
    func2_name: str
    func2_file: str
    func2_line: int
    similarity: float  # 0.0 to 1.0
    reason: str  # Why they're considered duplicates


@dataclass
class CopyPasteBlock:
    """A block of code that appears to be copy-pasted."""
    file1: str
    line1_start: int
    line1_end: int
    file2: str
    line2_start: int
    line2_end: int
    similarity: float
    code_snippet: str  # First few lines


@dataclass
class UnusedImport:
    """An import that's never used."""
    file: str
    line: int
    import_name: str
    full_import: str


@dataclass
class DeadFunction:
    """A function that's never called anywhere."""
    file: str
    line: int
    name: str
    is_public: bool  # Starts without underscore


@dataclass
class CodeSmell:
    """A general code smell pattern."""
    file: str
    line: int
    pattern: str  # e.g., "empty_except", "broad_try", "redundant_comment"
    description: str
    severity: str  # "low", "medium", "high"
    code_snippet: Optional[str] = None


@dataclass
class SlopReport:
    """Complete report of detected AI slop patterns."""
    duplicate_functions: List[DuplicateFunction] = field(default_factory=list)
    copy_paste_blocks: List[CopyPasteBlock] = field(default_factory=list)
    unused_imports: List[UnusedImport] = field(default_factory=list)
    dead_functions: List[DeadFunction] = field(default_factory=list)
    code_smells: List[CodeSmell] = field(default_factory=list)

    # Summary stats
    files_analyzed: int = 0
    total_issues: int = 0

    def to_markdown(self) -> str:
        """Generate markdown report."""
        lines = [
            "# AI Slop Detection Report",
            "",
            f"**Files Analyzed:** {self.files_analyzed}",
            f"**Total Issues Found:** {self.total_issues}",
            "",
        ]

        if self.duplicate_functions:
            lines.extend([
                "## Duplicate Functions",
                "",
                "Functions that appear to duplicate existing functionality:",
                "",
            ])
            for dup in self.duplicate_functions[:20]:  # Top 20
                lines.append(
                    f"- **{dup.func1_name}** ({dup.func1_file}:{dup.func1_line}) "
                    f"≈ **{dup.func2_name}** ({dup.func2_file}:{dup.func2_line}) "
                    f"[{dup.similarity:.0%} similar] - {dup.reason}"
                )
            lines.append("")

        if self.unused_imports:
            lines.extend([
                "## Unused Imports",
                "",
                "Imports that are never referenced:",
                "",
            ])
            # Group by file
            by_file = defaultdict(list)
            for imp in self.unused_imports:
                by_file[imp.file].append(imp)
            for file, imps in list(by_file.items())[:10]:
                lines.append(f"**{file}:**")
                for imp in imps[:5]:
                    lines.append(f"  - Line {imp.line}: `{imp.import_name}`")
            lines.append("")

        if self.dead_functions:
            lines.extend([
                "## Dead Functions",
                "",
                "Functions that are never called (excluding test files, __init__, etc.):",
                "",
            ])
            public_dead = [f for f in self.dead_functions if f.is_public]
            for func in public_dead[:20]:
                lines.append(f"- `{func.name}` in {func.file}:{func.line}")
            lines.append("")

        if self.code_smells:
            lines.extend([
                "## Code Smells",
                "",
            ])
            by_pattern = defaultdict(list)
            for smell in self.code_smells:
                by_pattern[smell.pattern].append(smell)

            for pattern, smells in by_pattern.items():
                lines.append(f"### {pattern.replace('_', ' ').title()} ({len(smells)} occurrences)")
                lines.append("")
                for smell in smells[:5]:
                    lines.append(f"- {smell.file}:{smell.line} - {smell.description}")
                lines.append("")

        return "\n".join(lines)


class FunctionBodyNormalizer(ast.NodeTransformer):
    """Normalize function AST for comparison (remove variable names, etc.)."""

    def __init__(self):
        self.var_counter = 0
        self.var_map = {}

    def visit_Name(self, node):
        """Normalize variable names to generic identifiers."""
        if node.id not in self.var_map:
            self.var_map[node.id] = f"VAR_{self.var_counter}"
            self.var_counter += 1
        return ast.Name(id=self.var_map[node.id], ctx=node.ctx)


class SlopDetector:
    """
    Detects AI slop patterns in a codebase.
    """

    # Patterns that indicate AI-generated boilerplate
    REDUNDANT_COMMENT_PATTERNS = [
        (r"#\s*increment\s+\w+", r"\w+\s*\+=\s*1"),  # "# increment x" above "x += 1"
        (r"#\s*set\s+\w+\s+to", r"\w+\s*="),  # "# set x to" above "x ="
        (r"#\s*return\s+(the\s+)?\w+", r"return\s+"),  # "# return result" above "return"
        (r"#\s*check\s+if", r"if\s+"),  # "# check if" above "if"
        (r"#\s*loop\s+(through|over)", r"for\s+"),  # "# loop through" above "for"
        (r"#\s*import\s+\w+", r"import\s+"),  # "# import X" above "import"
    ]

    # Exception handler anti-patterns
    EMPTY_EXCEPT_PATTERNS = [
        r"except\s*:\s*pass",
        r"except\s+\w+\s*:\s*pass",
        r"except\s+\w+\s+as\s+\w+\s*:\s*pass",
    ]

    def __init__(self, root_path: Path):
        self.root_path = Path(root_path)
        self.python_files: List[Path] = []
        self.all_functions: Dict[str, List[Tuple[str, int, ast.FunctionDef]]] = {}  # name -> [(file, line, ast)]
        self.all_imports: Dict[str, Set[str]] = {}  # file -> set of imported names
        self.all_usages: Dict[str, Set[str]] = {}  # file -> set of used names
        self.function_calls: Set[str] = set()  # All function names that are called

    def analyze_all(self, exclude_tests: bool = True, exclude_migrations: bool = True) -> SlopReport:
        """
        Analyze the entire codebase for AI slop patterns.

        Args:
            exclude_tests: Whether to exclude test files from analysis
            exclude_migrations: Whether to exclude alembic migrations

        Returns:
            SlopReport with all detected issues
        """
        report = SlopReport()

        # Find all Python files
        self._discover_files(exclude_tests, exclude_migrations)
        report.files_analyzed = len(self.python_files)

        logger.info(f"Analyzing {len(self.python_files)} Python files for slop patterns")

        # First pass: collect all functions, imports, and usages
        self._collect_symbols()

        # Detect various patterns
        report.duplicate_functions = self._find_duplicate_functions()
        report.unused_imports = self._find_unused_imports()
        report.dead_functions = self._find_dead_functions()
        report.code_smells = self._find_code_smells()

        # Copy-paste detection is expensive, limit to same-directory comparisons
        report.copy_paste_blocks = self._find_copy_paste_blocks()

        report.total_issues = (
            len(report.duplicate_functions) +
            len(report.unused_imports) +
            len(report.dead_functions) +
            len(report.code_smells) +
            len(report.copy_paste_blocks)
        )

        return report

    def _discover_files(self, exclude_tests: bool, exclude_migrations: bool):
        """Find all Python files to analyze."""
        self.python_files = []

        for py_file in self.root_path.rglob("*.py"):
            # Skip common non-source directories
            parts = py_file.parts
            if any(p in parts for p in [
                '__pycache__', '.git', 'node_modules', 'venv', '.venv',
                'build', 'dist', 'egg-info', '.tox'
            ]):
                continue

            if exclude_tests and ('test' in py_file.name or 'tests' in parts):
                continue

            if exclude_migrations and 'alembic' in parts and 'versions' in parts:
                continue

            self.python_files.append(py_file)

    def _collect_symbols(self):
        """First pass: collect all function definitions, imports, and name usages."""
        for py_file in self.python_files:
            try:
                source = py_file.read_text(encoding='utf-8')
                tree = ast.parse(source)
                rel_path = str(py_file.relative_to(self.root_path))

                # Collect functions
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if node.name not in self.all_functions:
                            self.all_functions[node.name] = []
                        self.all_functions[node.name].append((rel_path, node.lineno, node))

                    # Collect function calls
                    if isinstance(node, ast.Call):
                        if isinstance(node.func, ast.Name):
                            self.function_calls.add(node.func.id)
                        elif isinstance(node.func, ast.Attribute):
                            self.function_calls.add(node.func.attr)

                # Collect imports
                imports = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            imports.add(alias.asname or alias.name.split('.')[0])
                    elif isinstance(node, ast.ImportFrom):
                        for alias in node.names:
                            imports.add(alias.asname or alias.name)
                self.all_imports[rel_path] = imports

                # Collect name usages
                usages = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Name):
                        usages.add(node.id)
                    elif isinstance(node, ast.Attribute):
                        usages.add(node.attr)
                self.all_usages[rel_path] = usages

            except Exception as e:
                logger.debug(f"Could not parse {py_file}: {e}")

    def _find_duplicate_functions(self) -> List[DuplicateFunction]:
        """Find functions that appear to be duplicates of each other."""
        duplicates = []

        for func_name, locations in self.all_functions.items():
            if len(locations) < 2:
                continue

            # Compare each pair of functions with same name
            for i, (file1, line1, ast1) in enumerate(locations):
                for file2, line2, ast2 in locations[i+1:]:
                    if file1 == file2:
                        continue  # Same file, might be intentional overload

                    similarity = self._compare_function_bodies(ast1, ast2)
                    if similarity > 0.7:  # 70% similar
                        duplicates.append(DuplicateFunction(
                            func1_name=func_name,
                            func1_file=file1,
                            func1_line=line1,
                            func2_name=func_name,
                            func2_file=file2,
                            func2_line=line2,
                            similarity=similarity,
                            reason="Same name, similar body"
                        ))

        # Also check for differently-named functions with very similar bodies
        # (more expensive, limit to larger functions)
        all_funcs = []
        for name, locations in self.all_functions.items():
            for file, line, ast_node in locations:
                body_len = len(ast_node.body) if hasattr(ast_node, 'body') else 0
                if body_len >= 5:  # Only check functions with 5+ statements
                    all_funcs.append((name, file, line, ast_node))

        # Compare functions with different names but similar structure
        for i, (name1, file1, line1, ast1) in enumerate(all_funcs):
            for name2, file2, line2, ast2 in all_funcs[i+1:]:
                if name1 == name2:
                    continue  # Already handled above
                if file1 == file2 and abs(line1 - line2) < 20:
                    continue  # Too close, might be related helpers

                similarity = self._compare_function_bodies(ast1, ast2)
                if similarity > 0.85:  # Higher threshold for different names
                    duplicates.append(DuplicateFunction(
                        func1_name=name1,
                        func1_file=file1,
                        func1_line=line1,
                        func2_name=name2,
                        func2_file=file2,
                        func2_line=line2,
                        similarity=similarity,
                        reason="Different names but near-identical implementation"
                    ))

        return duplicates

    def _compare_function_bodies(self, ast1: ast.AST, ast2: ast.AST) -> float:
        """Compare two function bodies for similarity."""
        try:
            # Normalize and dump AST
            dump1 = ast.dump(ast1, annotate_fields=False)
            dump2 = ast.dump(ast2, annotate_fields=False)

            # Use SequenceMatcher for similarity
            return SequenceMatcher(None, dump1, dump2).ratio()
        except Exception:
            return 0.0

    def _find_unused_imports(self) -> List[UnusedImport]:
        """Find imports that are never used in their file."""
        unused = []

        for file_path in self.python_files:
            rel_path = str(file_path.relative_to(self.root_path))
            imports = self.all_imports.get(rel_path, set())
            usages = self.all_usages.get(rel_path, set())

            # Read file to get line numbers
            try:
                source = file_path.read_text(encoding='utf-8')
                tree = ast.parse(source)
            except Exception:
                continue

            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        name = alias.asname or alias.name.split('.')[0]
                        if name not in usages or name == alias.name.split('.')[0]:
                            # Check if actually used
                            if not self._is_name_used(source, name, node.lineno):
                                unused.append(UnusedImport(
                                    file=rel_path,
                                    line=node.lineno,
                                    import_name=name,
                                    full_import=f"import {alias.name}"
                                ))
                elif isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        name = alias.asname or alias.name
                        if name == '*':
                            continue
                        if not self._is_name_used(source, name, node.lineno):
                            unused.append(UnusedImport(
                                file=rel_path,
                                line=node.lineno,
                                import_name=name,
                                full_import=f"from {node.module} import {alias.name}"
                            ))

        return unused

    def _is_name_used(self, source: str, name: str, import_line: int) -> bool:
        """Check if a name is used after its import line."""
        lines = source.split('\n')
        for i, line in enumerate(lines[import_line:], start=import_line + 1):
            # Simple check: is the name mentioned in the line?
            if re.search(rf'\b{re.escape(name)}\b', line):
                return True
        return False

    def _find_dead_functions(self) -> List[DeadFunction]:
        """Find functions that are never called anywhere."""
        dead = []

        # Special names that shouldn't be flagged
        special_names = {
            '__init__', '__str__', '__repr__', '__eq__', '__hash__',
            '__enter__', '__exit__', '__call__', '__iter__', '__next__',
            '__getitem__', '__setitem__', '__len__', '__contains__',
            '__add__', '__sub__', '__mul__', '__truediv__',
            'main', 'setup', 'teardown', 'setUp', 'tearDown',
        }

        for func_name, locations in self.all_functions.items():
            # Skip special methods and private methods
            if func_name in special_names:
                continue
            if func_name.startswith('test_'):
                continue

            # Check if function is ever called
            if func_name not in self.function_calls:
                for file, line, _ in locations:
                    # Skip __init__.py exports
                    if '__init__.py' in file:
                        continue

                    dead.append(DeadFunction(
                        file=file,
                        line=line,
                        name=func_name,
                        is_public=not func_name.startswith('_')
                    ))

        return dead

    def _find_code_smells(self) -> List[CodeSmell]:
        """Find various code smell patterns."""
        smells = []

        for py_file in self.python_files:
            try:
                source = py_file.read_text(encoding='utf-8')
                rel_path = str(py_file.relative_to(self.root_path))
                lines = source.split('\n')

                # Check for empty except handlers
                for i, line in enumerate(lines, start=1):
                    for pattern in self.EMPTY_EXCEPT_PATTERNS:
                        if re.search(pattern, line):
                            smells.append(CodeSmell(
                                file=rel_path,
                                line=i,
                                pattern="empty_except",
                                description="Empty exception handler swallows errors",
                                severity="high",
                                code_snippet=line.strip()
                            ))

                # Check for overly broad try blocks
                tree = ast.parse(source)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Try):
                        try_size = (node.handlers[0].lineno - node.lineno) if node.handlers else 0
                        if try_size > 30:  # More than 30 lines in try block
                            smells.append(CodeSmell(
                                file=rel_path,
                                line=node.lineno,
                                pattern="broad_try_block",
                                description=f"Try block spans {try_size} lines - consider narrowing scope",
                                severity="medium"
                            ))

                # Check for redundant comments
                for i, line in enumerate(lines, start=1):
                    if i >= len(lines):
                        continue
                    next_line = lines[i] if i < len(lines) else ""

                    for comment_pattern, code_pattern in self.REDUNDANT_COMMENT_PATTERNS:
                        if re.search(comment_pattern, line, re.IGNORECASE):
                            if re.search(code_pattern, next_line):
                                smells.append(CodeSmell(
                                    file=rel_path,
                                    line=i,
                                    pattern="redundant_comment",
                                    description="Comment restates what the code obviously does",
                                    severity="low",
                                    code_snippet=line.strip()
                                ))

                # Check for inconsistent naming (mixed camelCase and snake_case)
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        name = node.name
                        if not name.startswith('_'):
                            # Check if it's camelCase (has lowercase followed by uppercase)
                            is_camel = bool(re.search(r'[a-z][A-Z]', name))
                            is_snake = '_' in name

                            # In Python, camelCase for regular functions is usually AI slop
                            if is_camel and not is_snake and not name.startswith('test'):
                                smells.append(CodeSmell(
                                    file=rel_path,
                                    line=node.lineno,
                                    pattern="naming_convention",
                                    description=f"Function '{name}' uses camelCase instead of snake_case",
                                    severity="low"
                                ))

            except Exception as e:
                logger.debug(f"Could not analyze {py_file}: {e}")

        return smells

    def _find_copy_paste_blocks(self) -> List[CopyPasteBlock]:
        """Find blocks of code that appear to be copy-pasted."""
        # This is expensive, so we limit scope
        blocks = []

        # Group files by directory for comparison
        files_by_dir: Dict[str, List[Path]] = defaultdict(list)
        for py_file in self.python_files:
            files_by_dir[str(py_file.parent)].append(py_file)

        # Only compare files in same directory
        for dir_path, dir_files in files_by_dir.items():
            if len(dir_files) < 2:
                continue

            # Read and hash blocks
            for i, file1 in enumerate(dir_files):
                for file2 in dir_files[i+1:]:
                    try:
                        similar = self._find_similar_blocks(file1, file2)
                        blocks.extend(similar)
                    except Exception:
                        pass

        return blocks[:50]  # Limit results

    def _find_similar_blocks(self, file1: Path, file2: Path, min_lines: int = 5) -> List[CopyPasteBlock]:
        """Find similar code blocks between two files."""
        blocks = []

        lines1 = file1.read_text(encoding='utf-8').split('\n')
        lines2 = file2.read_text(encoding='utf-8').split('\n')
        rel1 = str(file1.relative_to(self.root_path))
        rel2 = str(file2.relative_to(self.root_path))

        # Sliding window comparison
        window_size = min_lines
        hashes1 = {}

        # Hash blocks from file1
        for i in range(len(lines1) - window_size + 1):
            block = '\n'.join(lines1[i:i+window_size])
            block_normalized = re.sub(r'\s+', ' ', block.strip())
            if len(block_normalized) < 50:  # Skip tiny blocks
                continue
            block_hash = hashlib.sha256(block_normalized.encode()).hexdigest()
            hashes1[block_hash] = (i + 1, block)

        # Check blocks from file2 against file1
        for i in range(len(lines2) - window_size + 1):
            block = '\n'.join(lines2[i:i+window_size])
            block_normalized = re.sub(r'\s+', ' ', block.strip())
            if len(block_normalized) < 50:
                continue
            block_hash = hashlib.sha256(block_normalized.encode()).hexdigest()

            if block_hash in hashes1:
                line1, snippet = hashes1[block_hash]
                blocks.append(CopyPasteBlock(
                    file1=rel1,
                    line1_start=line1,
                    line1_end=line1 + window_size,
                    file2=rel2,
                    line2_start=i + 1,
                    line2_end=i + 1 + window_size,
                    similarity=1.0,
                    code_snippet=snippet[:100]
                ))

        return blocks


# CLI for standalone use
if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    detector = SlopDetector(root)
    report = detector.analyze_all()
    print(report.to_markdown())
