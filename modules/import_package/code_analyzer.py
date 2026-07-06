"""AST-based static analysis for tenant plugin code — the analyzer's code layer.

This is a **filter, not the security boundary**. A static scan tells you what code
*looks like* it does, not what it does at runtime (dynamic imports, obfuscation,
data-dependent branches, time bombs). The load-bearing containment is the
sandbox (Firecracker + no ambient credentials + egress deny) that runs the plugin
in Phase 2 — see docs/plans/TENANT_PLUGIN_SYSTEM.md principle 1. What this module
does is raise *review friction*: it flags dangerous constructs in plugin source
and produces a risk score that feeds the existing package-verdict thresholds in
``security.py`` (auto-approve < 20, mandatory review 20–64, auto-reject ≥ 65).

Deterministic, pure-compute plugins (the safe common case — e.g. the hipster
formulas) touch none of these constructs and score 0, so they auto-approve.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Top-level modules whose import implies the plugin is reaching outside a
# pure-compute box. Weighted by how strongly they imply escape from the sandbox
# contract (subprocess/socket/ctypes ~ "reject-ish"; os/threading ~ "review").
_DANGEROUS_IMPORTS: Dict[str, int] = {
    "subprocess": 40, "socket": 30, "ctypes": 40, "pty": 30, "ftplib": 25,
    "importlib": 25, "pickle": 20, "marshal": 20, "multiprocessing": 20,
    "mmap": 20, "fcntl": 20, "os": 10, "shutil": 15, "signal": 10,
    "resource": 10, "sys": 8, "threading": 8,
    # Network libraries — softened when the manifest declares an egress allowlist.
    "requests": 20, "urllib": 20, "httpx": 20, "http": 15,
}
_NETWORK_IMPORTS = {"requests", "urllib", "httpx", "http", "ftplib"}

# Built-in calls that enable dynamic code execution or filesystem/reflection escape.
_DANGEROUS_CALLS: Dict[str, int] = {
    "eval": 40, "exec": 40, "__import__": 30, "compile": 25,
    "open": 12, "breakpoint": 10, "globals": 8, "locals": 8,
    "delattr": 5, "input": 5, "getattr": 3, "setattr": 3,
}

# Dunder attribute access used for sandbox-escape / introspection gadgets.
_DANGEROUS_ATTRS: Dict[str, int] = {
    "__import__": 30, "__builtins__": 25, "__subclasses__": 25, "__globals__": 20,
    "__bases__": 15, "__mro__": 15, "__code__": 15, "__dict__": 5, "__class__": 3,
}


@dataclass
class CodeIssue:
    level: str          # "error" | "warning" | "info"
    code: str
    message: str
    line: int = 0
    weight: int = 0


@dataclass
class CodeAnalysisResult:
    risk_score: int = 0
    issues: List[CodeIssue] = field(default_factory=list)
    parse_error: Optional[str] = None


class _Scanner(ast.NodeVisitor):
    def __init__(self, egress_allowed: bool) -> None:
        self.egress_allowed = egress_allowed
        self.issues: List[CodeIssue] = []
        self.risk = 0

    def _flag(self, level: str, code: str, message: str, node: ast.AST, weight: int) -> None:
        self.issues.append(
            CodeIssue(level, code, message, getattr(node, "lineno", 0) or 0, weight)
        )
        self.risk += weight

    def _import_weight(self, top: str) -> Optional[int]:
        weight = _DANGEROUS_IMPORTS.get(top)
        if weight is None:
            return None
        # A declared egress allowlist makes network imports expected, not alarming.
        if top in _NETWORK_IMPORTS and self.egress_allowed:
            return max(3, weight // 2)
        return weight

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            top = alias.name.split(".")[0]
            weight = self._import_weight(top)
            if weight:
                self._flag("warning", "DANGEROUS_IMPORT", f"imports '{top}'", node, weight)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        top = (node.module or "").split(".")[0]
        weight = self._import_weight(top)
        if weight:
            self._flag("warning", "DANGEROUS_IMPORT", f"imports from '{top}'", node, weight)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = None
        if isinstance(node.func, ast.Name):
            name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            name = node.func.attr
        if name and name in _DANGEROUS_CALLS:
            self._flag("warning", "DANGEROUS_CALL", f"calls '{name}(...)'", node, _DANGEROUS_CALLS[name])
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in _DANGEROUS_ATTRS:
            self._flag("warning", "DANGEROUS_ATTR", f"accesses '{node.attr}'", node, _DANGEROUS_ATTRS[node.attr])
        self.generic_visit(node)


def analyze_source(
    source: str, *, filename: str = "plugin.py", egress_allowed: bool = False
) -> CodeAnalysisResult:
    """AST-scan one source file and return its findings + risk score."""
    result = CodeAnalysisResult()
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError as exc:
        result.parse_error = f"{filename}: {exc}"
        result.issues.append(
            CodeIssue("error", "PLUGIN_SYNTAX_ERROR", str(exc), getattr(exc, "lineno", 0) or 0, 30)
        )
        result.risk_score = 30
        return result
    scanner = _Scanner(egress_allowed=egress_allowed)
    scanner.visit(tree)
    result.issues = scanner.issues
    result.risk_score = min(100, scanner.risk)
    return result


def analyze_plugin_code(reader, *, egress_allowed: Optional[bool] = None) -> CodeAnalysisResult:
    """AST-scan every declared source file of a plugin package (via its reader).

    ``reader`` is a ``PluginPackageReader``. Findings and risk aggregate across
    files (risk capped at 100). ``egress_allowed`` defaults to whether the
    manifest declares a non-empty egress allowlist.
    """
    if egress_allowed is None:
        try:
            egress_allowed = bool(reader.manifest.egress_allowlist)
        except Exception:
            egress_allowed = False

    combined = CodeAnalysisResult()
    for rel, src in reader.read_source().items():
        one = analyze_source(src, filename=rel, egress_allowed=egress_allowed)
        combined.issues.extend(one.issues)
        combined.risk_score = min(100, combined.risk_score + one.risk_score)
        if one.parse_error and not combined.parse_error:
            combined.parse_error = one.parse_error
    return combined
