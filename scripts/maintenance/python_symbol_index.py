"""
Python Symbol Index Export with Diagnostics (no source code).

Produces an LLM-friendly index of classes/functions/methods and common "properties"
in Python files under the repo (modules/, runtime/, mcp_server/, scripts/, installer/).

Enhanced with diagnostics:
- File metrics (line count, complexity)
- Docstring coverage
- Type hint coverage
- Import analysis
- SQLAlchemy pattern detection
- FastAPI route detection
- Pydantic model detection
- Issue detection with severity levels

Design goals:
- Do NOT import project modules (avoid side effects) -> use `ast` only.
- Do NOT include code contents -> names/signatures only.
- Be stable: same repo state => same output ordering.

Run inside API container (recommended) or on host:
  python scripts/maintenance/python_symbol_index.py --root /app --out /app/exports/symbol_index/python.json
  python scripts/maintenance/python_symbol_index.py --root /app --out python.json --include-tests --include-alembic
"""

from __future__ import annotations

import argparse
import ast
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


# =============================================================================
# Configuration: Thresholds for issue detection
# =============================================================================

THRESHOLDS = {
    "file_lines_warning": 500,
    "file_lines_high": 1000,
    "file_lines_critical": 2000,
    "function_lines_warning": 50,
    "function_lines_high": 100,
    "function_lines_critical": 200,
    "class_methods_warning": 20,
    "class_methods_high": 40,
    "function_args_warning": 7,
    "function_args_high": 10,
    "nesting_depth_warning": 4,
    "nesting_depth_high": 6,
}


# =============================================================================
# Data Classes
# =============================================================================


@dataclass
class FunctionSig:
    name: str
    args: List[str]
    returns: Optional[str]
    decorators: List[str]
    is_async: bool
    # Enhanced metrics
    line_start: int = 0
    line_end: int = 0
    line_count: int = 0
    has_docstring: bool = False
    typed_args_count: int = 0
    total_args_count: int = 0
    has_return_type: bool = False
    max_nesting_depth: int = 0
    is_public: bool = True


@dataclass
class ClassInfo:
    name: str
    bases: List[str]
    decorators: List[str]
    methods: List[FunctionSig]
    attributes: List[str]
    sqlalchemy_columns: List[str]
    sqlalchemy_relationships: List[str]
    # Enhanced metrics
    line_start: int = 0
    line_end: int = 0
    line_count: int = 0
    has_docstring: bool = False
    is_sqlalchemy_model: bool = False
    is_pydantic_model: bool = False
    is_dataclass: bool = False
    sqlalchemy_json_columns: List[str] = field(default_factory=list)
    sqlalchemy_potential_missing_indexes: List[str] = field(default_factory=list)


@dataclass
class ImportInfo:
    module: str
    names: List[str]  # Empty for "import x", populated for "from x import a, b"
    is_relative: bool
    line: int


@dataclass
class RouteInfo:
    method: str  # GET, POST, PUT, DELETE, etc.
    path: Optional[str]
    function_name: str
    line: int
    has_auth_decorator: bool = False


@dataclass
class Issue:
    severity: str  # "critical", "high", "medium", "low", "info"
    category: str  # "complexity", "documentation", "typing", "sqlalchemy", "pattern"
    message: str
    file: str
    line: Optional[int] = None
    symbol: Optional[str] = None


@dataclass
class FileMetrics:
    line_count: int
    function_count: int
    class_count: int
    public_function_count: int
    public_class_count: int
    docstring_coverage_functions: float  # 0.0 - 1.0
    docstring_coverage_classes: float
    type_hint_coverage: float
    avg_function_length: float
    max_function_length: int
    imports: List[ImportInfo] = field(default_factory=list)
    routes: List[RouteInfo] = field(default_factory=list)


# =============================================================================
# Utility Functions
# =============================================================================


def _safe_read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _unparse(node: Optional[ast.AST]) -> Optional[str]:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:
        return None


def _decorator_names(decorators: List[ast.expr]) -> List[str]:
    out: List[str] = []
    for d in decorators:
        name = _unparse(d)
        if name:
            out.append(name)
    return out


def _get_decorator_base_name(decorator: str) -> str:
    """Extract base name from decorator string (e.g., 'router.get("/path")' -> 'get')."""
    # Handle attribute access like router.get
    if "." in decorator:
        parts = decorator.split(".")
        last_part = parts[-1]
        # Remove call parentheses
        if "(" in last_part:
            last_part = last_part.split("(")[0]
        return last_part
    # Handle direct decorator
    if "(" in decorator:
        return decorator.split("(")[0]
    return decorator


def _extract_route_path(decorator: str) -> Optional[str]:
    """Extract path from route decorator like @router.get("/users/{id}")."""
    match = re.search(r'["\']([^"\']+)["\']', decorator)
    return match.group(1) if match else None


def _arg_names(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> List[str]:
    args = []
    for a in list(fn.args.posonlyargs) + list(fn.args.args):
        args.append(a.arg)
    if fn.args.vararg is not None:
        args.append(f"*{fn.args.vararg.arg}")
    for a in fn.args.kwonlyargs:
        args.append(a.arg)
    if fn.args.kwarg is not None:
        args.append(f"**{fn.args.kwarg.arg}")
    return args


def _count_typed_args(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> Tuple[int, int]:
    """Return (typed_count, total_count) for function arguments."""
    typed = 0
    total = 0
    for a in list(fn.args.posonlyargs) + list(fn.args.args):
        if a.arg not in ("self", "cls"):
            total += 1
            if a.annotation is not None:
                typed += 1
    for a in fn.args.kwonlyargs:
        total += 1
        if a.annotation is not None:
            typed += 1
    return typed, total


def _has_docstring(node: ast.AST) -> bool:
    """Check if a function or class has a docstring."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        if node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                if isinstance(first.value.value, str):
                    return True
    return False


def _calculate_nesting_depth(node: ast.AST, current_depth: int = 0) -> int:
    """Calculate maximum nesting depth of control structures."""
    max_depth = current_depth
    nesting_nodes = (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.ExceptHandler)

    for child in ast.iter_child_nodes(node):
        if isinstance(child, nesting_nodes):
            child_depth = _calculate_nesting_depth(child, current_depth + 1)
            max_depth = max(max_depth, child_depth)
        else:
            child_depth = _calculate_nesting_depth(child, current_depth)
            max_depth = max(max_depth, child_depth)

    return max_depth


def _is_call_name(expr: ast.AST, names: Tuple[str, ...]) -> bool:
    if not isinstance(expr, ast.Call):
        return False
    f = expr.func
    if isinstance(f, ast.Name):
        return f.id in names
    if isinstance(f, ast.Attribute):
        return f.attr in names
    return False


def _get_call_name(expr: ast.AST) -> Optional[str]:
    """Get the name of a function call."""
    if not isinstance(expr, ast.Call):
        return None
    f = expr.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def _extract_column_type(value: ast.AST) -> Optional[str]:
    """Extract the type argument from Column(Type, ...)."""
    if not isinstance(value, ast.Call):
        return None
    if value.args:
        first_arg = value.args[0]
        return _unparse(first_arg)
    return None


def _is_foreign_key_column(value: ast.AST) -> bool:
    """Check if a Column definition includes ForeignKey."""
    if not isinstance(value, ast.Call):
        return False
    for arg in value.args:
        if _is_call_name(arg, ("ForeignKey",)):
            return True
    for kw in value.keywords:
        if _is_call_name(kw.value, ("ForeignKey",)):
            return True
    return False


# =============================================================================
# Enhanced Extraction Functions
# =============================================================================


def _extract_function_sig(node: ast.AST, source_lines: Optional[List[str]] = None) -> Optional[FunctionSig]:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None

    typed_args, total_args = _count_typed_args(node)
    line_count = (node.end_lineno or node.lineno) - node.lineno + 1

    return FunctionSig(
        name=node.name,
        args=_arg_names(node),
        returns=_unparse(node.returns),
        decorators=_decorator_names(node.decorator_list),
        is_async=isinstance(node, ast.AsyncFunctionDef),
        line_start=node.lineno,
        line_end=node.end_lineno or node.lineno,
        line_count=line_count,
        has_docstring=_has_docstring(node),
        typed_args_count=typed_args,
        total_args_count=total_args,
        has_return_type=node.returns is not None,
        max_nesting_depth=_calculate_nesting_depth(node),
        is_public=not node.name.startswith("_"),
    )


def _extract_class_info(cls: ast.ClassDef) -> ClassInfo:
    bases = [b for b in (_unparse(x) for x in cls.bases) if b]
    decorators = _decorator_names(cls.decorator_list)
    methods: List[FunctionSig] = []
    attrs: List[str] = []
    sa_cols: List[str] = []
    sa_rels: List[str] = []
    sa_json_cols: List[str] = []
    sa_potential_missing_idx: List[str] = []

    # Check if SQLAlchemy model
    is_sa_model = any(
        b in ("Base", "Model", "DeclarativeBase") or "Base" in b or "Model" in b
        for b in bases
    )

    # Check if Pydantic model
    is_pydantic = any(
        b in ("BaseModel", "BaseSettings") or "BaseModel" in b
        for b in bases
    )

    # Check if dataclass
    is_dataclass = any("dataclass" in d for d in decorators)

    for n in cls.body:
        sig = _extract_function_sig(n)
        if sig:
            methods.append(sig)
            continue

        # Class attributes (Assign / AnnAssign)
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    attrs.append(t.id)
                    if _is_call_name(n.value, ("Column", "mapped_column")):
                        sa_cols.append(t.id)
                        # Check for JSON columns that might be better as native types
                        col_type = _extract_column_type(n.value)
                        if col_type and "JSON" in col_type:
                            sa_json_cols.append(t.id)
                        # Check for FK columns without explicit index
                        if _is_foreign_key_column(n.value) and "index" not in _unparse(n.value).lower():
                            sa_potential_missing_idx.append(t.id)
                    if _is_call_name(n.value, ("relationship",)):
                        sa_rels.append(t.id)
        elif isinstance(n, ast.AnnAssign):
            if isinstance(n.target, ast.Name):
                attrs.append(n.target.id)
                if n.value is not None and _is_call_name(n.value, ("Column", "mapped_column")):
                    sa_cols.append(n.target.id)
                    col_type = _extract_column_type(n.value)
                    if col_type and "JSON" in col_type:
                        sa_json_cols.append(n.target.id)
                    if _is_foreign_key_column(n.value) and "index" not in _unparse(n.value).lower():
                        sa_potential_missing_idx.append(n.target.id)
                if n.value is not None and _is_call_name(n.value, ("relationship",)):
                    sa_rels.append(n.target.id)

    # Normalize ordering
    methods.sort(key=lambda m: m.name)
    attrs = sorted(set(attrs))
    sa_cols = sorted(set(sa_cols))
    sa_rels = sorted(set(sa_rels))

    line_count = (cls.end_lineno or cls.lineno) - cls.lineno + 1

    return ClassInfo(
        name=cls.name,
        bases=bases,
        decorators=decorators,
        methods=methods,
        attributes=attrs,
        sqlalchemy_columns=sa_cols,
        sqlalchemy_relationships=sa_rels,
        line_start=cls.lineno,
        line_end=cls.end_lineno or cls.lineno,
        line_count=line_count,
        has_docstring=_has_docstring(cls),
        is_sqlalchemy_model=is_sa_model,
        is_pydantic_model=is_pydantic,
        is_dataclass=is_dataclass,
        sqlalchemy_json_columns=sa_json_cols,
        sqlalchemy_potential_missing_indexes=sa_potential_missing_idx,
    )


def _extract_imports(tree: ast.AST) -> List[ImportInfo]:
    """Extract all imports from a module."""
    imports: List[ImportInfo] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(ImportInfo(
                    module=alias.name,
                    names=[],
                    is_relative=False,
                    line=node.lineno,
                ))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names = [alias.name for alias in node.names]
            imports.append(ImportInfo(
                module=module,
                names=names,
                is_relative=node.level > 0,
                line=node.lineno,
            ))

    return imports


def _extract_routes(functions: List[FunctionSig]) -> List[RouteInfo]:
    """Extract FastAPI/Flask route information from function decorators."""
    routes: List[RouteInfo] = []
    http_methods = {"get", "post", "put", "delete", "patch", "options", "head"}
    auth_decorators = {"require_auth", "login_required", "authenticated", "authorize", "Depends"}

    for fn in functions:
        for dec in fn.decorators:
            base_name = _get_decorator_base_name(dec).lower()
            if base_name in http_methods:
                has_auth = any(
                    auth in d for d in fn.decorators for auth in auth_decorators
                )
                routes.append(RouteInfo(
                    method=base_name.upper(),
                    path=_extract_route_path(dec),
                    function_name=fn.name,
                    line=fn.line_start,
                    has_auth_decorator=has_auth,
                ))

    return routes


def _calculate_file_metrics(
    line_count: int,
    classes: List[ClassInfo],
    functions: List[FunctionSig],
    imports: List[ImportInfo],
) -> FileMetrics:
    """Calculate aggregate metrics for a file."""
    all_methods = [m for c in classes for m in c.methods]
    all_functions = functions + all_methods

    public_functions = [f for f in all_functions if f.is_public]
    public_classes = [c for c in classes if not c.name.startswith("_")]

    # Docstring coverage
    funcs_with_docs = sum(1 for f in public_functions if f.has_docstring)
    classes_with_docs = sum(1 for c in public_classes if c.has_docstring)

    doc_coverage_funcs = funcs_with_docs / len(public_functions) if public_functions else 1.0
    doc_coverage_classes = classes_with_docs / len(public_classes) if public_classes else 1.0

    # Type hint coverage
    total_typed = sum(f.typed_args_count for f in all_functions)
    total_args = sum(f.total_args_count for f in all_functions)
    return_typed = sum(1 for f in all_functions if f.has_return_type)

    type_coverage = 0.0
    if total_args + len(all_functions) > 0:
        type_coverage = (total_typed + return_typed) / (total_args + len(all_functions))

    # Function length stats
    fn_lengths = [f.line_count for f in all_functions]
    avg_fn_length = sum(fn_lengths) / len(fn_lengths) if fn_lengths else 0
    max_fn_length = max(fn_lengths) if fn_lengths else 0

    routes = _extract_routes(functions)

    return FileMetrics(
        line_count=line_count,
        function_count=len(functions),
        class_count=len(classes),
        public_function_count=len([f for f in functions if f.is_public]),
        public_class_count=len(public_classes),
        docstring_coverage_functions=round(doc_coverage_funcs, 3),
        docstring_coverage_classes=round(doc_coverage_classes, 3),
        type_hint_coverage=round(type_coverage, 3),
        avg_function_length=round(avg_fn_length, 1),
        max_function_length=max_fn_length,
        imports=imports,
        routes=routes,
    )


def _detect_issues(
    rel_path: str,
    line_count: int,
    classes: List[ClassInfo],
    functions: List[FunctionSig],
    metrics: FileMetrics,
) -> List[Issue]:
    """Detect potential issues in a file."""
    issues: List[Issue] = []

    # File size issues
    if line_count >= THRESHOLDS["file_lines_critical"]:
        issues.append(Issue(
            severity="critical",
            category="complexity",
            message=f"File has {line_count} lines (>{THRESHOLDS['file_lines_critical']}). Consider splitting into smaller modules.",
            file=rel_path,
            line=1,
        ))
    elif line_count >= THRESHOLDS["file_lines_high"]:
        issues.append(Issue(
            severity="high",
            category="complexity",
            message=f"File has {line_count} lines (>{THRESHOLDS['file_lines_high']}). Consider refactoring.",
            file=rel_path,
            line=1,
        ))
    elif line_count >= THRESHOLDS["file_lines_warning"]:
        issues.append(Issue(
            severity="medium",
            category="complexity",
            message=f"File has {line_count} lines (>{THRESHOLDS['file_lines_warning']}).",
            file=rel_path,
            line=1,
        ))

    # Function complexity issues
    all_functions = functions + [m for c in classes for m in c.methods]
    for fn in all_functions:
        if fn.line_count >= THRESHOLDS["function_lines_critical"]:
            issues.append(Issue(
                severity="critical",
                category="complexity",
                message=f"Function '{fn.name}' has {fn.line_count} lines. Should be broken down.",
                file=rel_path,
                line=fn.line_start,
                symbol=fn.name,
            ))
        elif fn.line_count >= THRESHOLDS["function_lines_high"]:
            issues.append(Issue(
                severity="high",
                category="complexity",
                message=f"Function '{fn.name}' has {fn.line_count} lines.",
                file=rel_path,
                line=fn.line_start,
                symbol=fn.name,
            ))

        # Nesting depth
        if fn.max_nesting_depth >= THRESHOLDS["nesting_depth_high"]:
            issues.append(Issue(
                severity="high",
                category="complexity",
                message=f"Function '{fn.name}' has nesting depth of {fn.max_nesting_depth}.",
                file=rel_path,
                line=fn.line_start,
                symbol=fn.name,
            ))

        # Too many arguments
        if fn.total_args_count >= THRESHOLDS["function_args_high"]:
            issues.append(Issue(
                severity="medium",
                category="complexity",
                message=f"Function '{fn.name}' has {fn.total_args_count} parameters. Consider using a config object.",
                file=rel_path,
                line=fn.line_start,
                symbol=fn.name,
            ))

        # Missing docstring on public function
        if fn.is_public and not fn.has_docstring and fn.name != "__init__":
            issues.append(Issue(
                severity="low",
                category="documentation",
                message=f"Public function '{fn.name}' lacks a docstring.",
                file=rel_path,
                line=fn.line_start,
                symbol=fn.name,
            ))

        # Missing return type on public function
        if fn.is_public and not fn.has_return_type and fn.name not in ("__init__", "__str__", "__repr__"):
            issues.append(Issue(
                severity="low",
                category="typing",
                message=f"Public function '{fn.name}' lacks return type annotation.",
                file=rel_path,
                line=fn.line_start,
                symbol=fn.name,
            ))

    # Class issues
    for cls in classes:
        if len(cls.methods) >= THRESHOLDS["class_methods_high"]:
            issues.append(Issue(
                severity="high",
                category="complexity",
                message=f"Class '{cls.name}' has {len(cls.methods)} methods. Consider splitting.",
                file=rel_path,
                line=cls.line_start,
                symbol=cls.name,
            ))

        if not cls.name.startswith("_") and not cls.has_docstring:
            issues.append(Issue(
                severity="low",
                category="documentation",
                message=f"Public class '{cls.name}' lacks a docstring.",
                file=rel_path,
                line=cls.line_start,
                symbol=cls.name,
            ))

        # SQLAlchemy specific issues
        if cls.is_sqlalchemy_model:
            for col in cls.sqlalchemy_json_columns:
                issues.append(Issue(
                    severity="info",
                    category="sqlalchemy",
                    message=f"Column '{col}' uses JSON type. Consider if a native type (ARRAY, JSONB) would be better.",
                    file=rel_path,
                    line=cls.line_start,
                    symbol=f"{cls.name}.{col}",
                ))

            for col in cls.sqlalchemy_potential_missing_indexes:
                issues.append(Issue(
                    severity="medium",
                    category="sqlalchemy",
                    message=f"FK column '{col}' may need an explicit index for query performance.",
                    file=rel_path,
                    line=cls.line_start,
                    symbol=f"{cls.name}.{col}",
                ))

    return issues


# =============================================================================
# File Iteration
# =============================================================================


def _skip_alembic_versions(p: Path) -> bool:
    parts = p.parts
    return "alembic" in parts and "versions" in parts


def _iter_python_files(
    root: Path,
    *,
    include_tests: bool = False,
    include_alembic: bool = False,
) -> Iterable[Path]:
    include_roots = [
        root / "modules",
        root / "runtime",
        root / "mcp_server",
        root / "scripts",
        root / "installer",
    ]
    if include_tests:
        include_roots.append(root / "tests")
    if include_alembic:
        alembic_root = root / "alembic"
        if alembic_root.exists():
            include_roots.append(alembic_root)

    for base in include_roots:
        if not base.exists():
            continue
        for p in base.rglob("*.py"):
            parts = set(p.parts)
            if "__pycache__" in parts:
                continue
            if ".pytest_cache" in parts:
                continue
            if _skip_alembic_versions(p):
                continue
            yield p


def _relpath(root: Path, p: Path) -> str:
    try:
        return str(p.relative_to(root)).replace("\\", "/")
    except Exception:
        return str(p).replace("\\", "/")


# =============================================================================
# Main Index Builder
# =============================================================================


def build_index(
    root: Path,
    include_diagnostics: bool = True,
    *,
    include_tests: bool = False,
    include_alembic: bool = False,
) -> Dict[str, Any]:
    files: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    all_issues: List[Dict[str, Any]] = []

    # Aggregate stats
    total_lines = 0
    total_functions = 0
    total_classes = 0
    total_routes = 0
    files_with_issues = 0

    for path in sorted(
        _iter_python_files(
            root,
            include_tests=include_tests,
            include_alembic=include_alembic,
        ),
        key=lambda x: str(x).lower(),
    ):
        rel = _relpath(root, path)
        txt = _safe_read_text(path)
        line_count = len(txt.splitlines())
        total_lines += line_count

        try:
            tree = ast.parse(txt, filename=rel)
        except SyntaxError as e:
            errors.append(
                {
                    "file": rel,
                    "error": "SyntaxError",
                    "message": str(e),
                    "line": e.lineno,
                    "col": e.offset,
                }
            )
            continue

        classes: List[ClassInfo] = []
        functions: List[FunctionSig] = []

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                classes.append(_extract_class_info(node))
            else:
                sig = _extract_function_sig(node)
                if sig:
                    functions.append(sig)

        classes.sort(key=lambda c: c.name)
        functions.sort(key=lambda f: f.name)

        total_functions += len(functions) + sum(len(c.methods) for c in classes)
        total_classes += len(classes)

        # Extract imports and calculate metrics
        imports = _extract_imports(tree)
        metrics = _calculate_file_metrics(line_count, classes, functions, imports)
        total_routes += len(metrics.routes)

        # Detect issues
        file_issues: List[Issue] = []
        if include_diagnostics:
            file_issues = _detect_issues(rel, line_count, classes, functions, metrics)
            if file_issues:
                files_with_issues += 1
            for issue in file_issues:
                all_issues.append({
                    "severity": issue.severity,
                    "category": issue.category,
                    "message": issue.message,
                    "file": issue.file,
                    "line": issue.line,
                    "symbol": issue.symbol,
                })

        file_entry = {
            "file": rel,
            "metrics": {
                "line_count": metrics.line_count,
                "function_count": metrics.function_count,
                "class_count": metrics.class_count,
                "public_function_count": metrics.public_function_count,
                "public_class_count": metrics.public_class_count,
                "docstring_coverage_functions": metrics.docstring_coverage_functions,
                "docstring_coverage_classes": metrics.docstring_coverage_classes,
                "type_hint_coverage": metrics.type_hint_coverage,
                "avg_function_length": metrics.avg_function_length,
                "max_function_length": metrics.max_function_length,
            },
            "imports": [
                {
                    "module": i.module,
                    "names": i.names,
                    "is_relative": i.is_relative,
                    "line": i.line,
                }
                for i in imports
            ],
            "routes": [
                {
                    "method": r.method,
                    "path": r.path,
                    "function": r.function_name,
                    "line": r.line,
                    "has_auth": r.has_auth_decorator,
                }
                for r in metrics.routes
            ],
            "classes": [
                {
                    "name": c.name,
                    "bases": c.bases,
                    "decorators": c.decorators,
                    "attributes": c.attributes,
                    "sqlalchemy_columns": c.sqlalchemy_columns,
                    "sqlalchemy_relationships": c.sqlalchemy_relationships,
                    "line_start": c.line_start,
                    "line_count": c.line_count,
                    "has_docstring": c.has_docstring,
                    "is_sqlalchemy_model": c.is_sqlalchemy_model,
                    "is_pydantic_model": c.is_pydantic_model,
                    "is_dataclass": c.is_dataclass,
                    "sqlalchemy_json_columns": c.sqlalchemy_json_columns,
                    "methods": [
                        {
                            "name": m.name,
                            "args": m.args,
                            "returns": m.returns,
                            "decorators": m.decorators,
                            "async": m.is_async,
                            "line_start": m.line_start,
                            "line_count": m.line_count,
                            "has_docstring": m.has_docstring,
                            "has_return_type": m.has_return_type,
                            "typed_args_ratio": f"{m.typed_args_count}/{m.total_args_count}" if m.total_args_count else "n/a",
                        }
                        for m in c.methods
                    ],
                }
                for c in classes
            ],
            "functions": [
                {
                    "name": f.name,
                    "args": f.args,
                    "returns": f.returns,
                    "decorators": f.decorators,
                    "async": f.is_async,
                    "line_start": f.line_start,
                    "line_count": f.line_count,
                    "has_docstring": f.has_docstring,
                    "has_return_type": f.has_return_type,
                    "typed_args_ratio": f"{f.typed_args_count}/{f.total_args_count}" if f.total_args_count else "n/a",
                    "max_nesting_depth": f.max_nesting_depth,
                }
                for f in functions
            ],
            "issue_count": len(file_issues),
        }

        files.append(file_entry)

    # Sort issues by severity
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    all_issues.sort(key=lambda x: (severity_order.get(x["severity"], 5), x["file"]))

    # Calculate summary statistics
    issue_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
    for issue in all_issues:
        issue_counts[issue["severity"]] = issue_counts.get(issue["severity"], 0) + 1

    return {
        "kind": "python_symbol_index",
        "version": "2.1",
        "root": str(root),
        "options": {
            "include_tests": include_tests,
            "include_alembic": include_alembic,
            "include_diagnostics": include_diagnostics,
        },
        "summary": {
            "files_indexed": len(files),
            "total_lines": total_lines,
            "total_functions": total_functions,
            "total_classes": total_classes,
            "total_routes": total_routes,
            "parse_errors": len(errors),
            "files_with_issues": files_with_issues,
            "issue_counts": issue_counts,
        },
        "files": files,
        "errors": errors,
        "diagnostics": {
            "issues": all_issues,
            "thresholds": THRESHOLDS,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path.cwd()), help="Repo root (inside container: /app)")
    ap.add_argument("--out", required=True, help="Output JSON file path")
    ap.add_argument("--no-diagnostics", action="store_true", help="Skip diagnostic checks")
    ap.add_argument(
        "--include-tests",
        action="store_true",
        help="Include tests/ tree (unit, integration, e2e Python files)",
    )
    ap.add_argument(
        "--include-alembic",
        action="store_true",
        help="Include alembic/*.py (excludes alembic/versions/*.py migration files)",
    )
    args = ap.parse_args()

    root = Path(args.root).resolve()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    data = build_index(
        root,
        include_diagnostics=not args.no_diagnostics,
        include_tests=args.include_tests,
        include_alembic=args.include_alembic,
    )
    out_path.write_text(json.dumps(data, indent=2, sort_keys=False), encoding="utf-8")

    # Print summary
    summary = data.get("summary", {})
    print(f"[OK] Indexed {summary.get('files_indexed', 0)} files, {summary.get('total_lines', 0)} lines")
    print(f"[OK] Found {summary.get('total_functions', 0)} functions, {summary.get('total_classes', 0)} classes")
    print(f"[OK] Detected {summary.get('total_routes', 0)} API routes")

    issues = summary.get("issue_counts", {})
    if any(issues.values()):
        print(f"[OK] Issues: {issues.get('critical', 0)} critical, {issues.get('high', 0)} high, "
              f"{issues.get('medium', 0)} medium, {issues.get('low', 0)} low, {issues.get('info', 0)} info")

    if data.get("errors"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
