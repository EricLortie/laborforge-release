"""
Codebase Cross-Reference and Dependency Analysis.

Builds on the symbol index to provide:
- Cross-reference index (where symbols are defined vs used)
- First-party module dependency graph (edges only to modules present in the index)
- Circular import detection
- Architectural pattern detection

Run inside API container:
  python scripts/maintenance/codebase_analysis.py --root /app --symbol-index /path/to/python.json --out /path/to/analysis.json
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


# =============================================================================
# Data Classes
# =============================================================================


@dataclass
class SymbolDefinition:
    """Where a symbol is defined."""
    name: str
    kind: str  # "class", "function", "method", "constant"
    file: str
    line: int
    module: str  # Python module path (e.g., "modules.models")


@dataclass
class SymbolReference:
    """Where a symbol is imported/used."""
    file: str
    line: int
    import_statement: str  # The import line


@dataclass
class CrossReference:
    """Full cross-reference for a symbol."""
    definition: SymbolDefinition
    references: List[SymbolReference] = field(default_factory=list)


@dataclass
class ModuleDependency:
    """Dependency between modules."""
    source: str  # Module that imports
    target: str  # Module being imported
    import_names: List[str]  # What's imported
    line: int


@dataclass
class CircularImport:
    """Detected circular import chain."""
    chain: List[str]  # List of modules in the cycle
    severity: str  # "definite", "potential", "indirect"


@dataclass
class ArchitecturalPattern:
    """Detected architectural pattern."""
    pattern_name: str
    description: str
    evidence: List[Dict[str, Any]]
    confidence: float  # 0.0 - 1.0


# =============================================================================
# Analysis Functions
# =============================================================================


def _file_to_module(file_path: str) -> str:
    """Convert file path to Python module path."""
    # Remove .py extension
    module = file_path.replace(".py", "")
    # Convert path separators to dots
    module = module.replace("/", ".").replace("\\", ".")
    # Remove __init__ suffix
    if module.endswith(".__init__"):
        module = module[:-9]
    return module


def _indexed_modules(symbol_index: Dict[str, Any]) -> Set[str]:
    """Set of dotted module names for every file in the symbol index."""
    out: Set[str] = set()
    for fe in symbol_index.get("files", []):
        fp = fe.get("file", "")
        if not fp.endswith(".py"):
            continue
        out.add(_file_to_module(fp))
    return out


def _is_first_party_module(target_module: str, indexed: Set[str]) -> bool:
    """
    True if target_module is this repo's code according to the index.

    Matches exact module, or any indexed module under that package prefix.
    """
    if not target_module:
        return False
    if target_module in indexed:
        return True
    prefix = target_module + "."
    return any(m.startswith(prefix) for m in indexed)


def _extract_definitions(symbol_index: Dict[str, Any]) -> Dict[str, SymbolDefinition]:
    """Extract all symbol definitions from the index."""
    definitions: Dict[str, SymbolDefinition] = {}

    for file_entry in symbol_index.get("files", []):
        file_path = file_entry.get("file", "")
        module = _file_to_module(file_path)

        # Extract class definitions
        for cls in file_entry.get("classes", []):
            name = cls.get("name", "")
            full_name = f"{module}.{name}"
            definitions[full_name] = SymbolDefinition(
                name=name,
                kind="class",
                file=file_path,
                line=cls.get("line_start", 0),
                module=module,
            )

            # Extract method definitions
            for method in cls.get("methods", []):
                method_name = method.get("name", "")
                method_full_name = f"{module}.{name}.{method_name}"
                definitions[method_full_name] = SymbolDefinition(
                    name=method_name,
                    kind="method",
                    file=file_path,
                    line=method.get("line_start", 0),
                    module=module,
                )

        # Extract function definitions
        for func in file_entry.get("functions", []):
            name = func.get("name", "")
            full_name = f"{module}.{name}"
            definitions[full_name] = SymbolDefinition(
                name=name,
                kind="function",
                file=file_path,
                line=func.get("line_start", 0),
                module=module,
            )

    return definitions


def _build_import_graph(symbol_index: Dict[str, Any]) -> Tuple[Dict[str, List[ModuleDependency]], Dict[str, Set[str]]]:
    """Build first-party module dependency graph from imports (indexed modules only)."""
    dependencies: Dict[str, List[ModuleDependency]] = defaultdict(list)
    reverse_deps: Dict[str, Set[str]] = defaultdict(set)  # target -> sources
    indexed = _indexed_modules(symbol_index)

    for file_entry in symbol_index.get("files", []):
        file_path = file_entry.get("file", "")
        source_module = _file_to_module(file_path)

        for imp in file_entry.get("imports", []):
            target_module = imp.get("module", "")
            names = imp.get("names", [])
            line = imp.get("line", 0)
            is_relative = imp.get("is_relative", False)

            if not target_module:
                continue

            # Handle relative imports
            if is_relative:
                # Approximate: assume relative to current module's package
                parts = source_module.split(".")
                if len(parts) > 1:
                    target_module = ".".join(parts[:-1]) + "." + target_module

            if not _is_first_party_module(target_module, indexed):
                continue

            dep = ModuleDependency(
                source=source_module,
                target=target_module,
                import_names=names,
                line=line,
            )
            dependencies[source_module].append(dep)
            reverse_deps[target_module].add(source_module)

    return dict(dependencies), dict(reverse_deps)


def _detect_circular_imports(dependencies: Dict[str, List[ModuleDependency]]) -> List[CircularImport]:
    """Detect circular import chains using DFS."""
    circular: List[CircularImport] = []
    visited: Set[str] = set()
    rec_stack: Set[str] = set()
    path: List[str] = []

    def dfs(module: str) -> None:
        if module in rec_stack:
            # Found a cycle
            cycle_start = path.index(module)
            cycle = path[cycle_start:] + [module]
            circular.append(CircularImport(
                chain=cycle,
                severity="definite" if len(cycle) == 2 else "potential",
            ))
            return

        if module in visited:
            return

        visited.add(module)
        rec_stack.add(module)
        path.append(module)

        for dep in dependencies.get(module, []):
            dfs(dep.target)

        path.pop()
        rec_stack.remove(module)

    for module in dependencies:
        if module not in visited:
            dfs(module)

    # Deduplicate cycles (same cycle can be found from different starting points)
    seen_cycles: Set[frozenset] = set()
    unique_circular: List[CircularImport] = []
    for c in circular:
        cycle_set = frozenset(c.chain[:-1])  # Exclude duplicate end
        if cycle_set not in seen_cycles:
            seen_cycles.add(cycle_set)
            unique_circular.append(c)

    return unique_circular


def _build_cross_references(
    symbol_index: Dict[str, Any],
    definitions: Dict[str, SymbolDefinition],
) -> Dict[str, CrossReference]:
    """Build cross-reference index showing where symbols are used."""
    cross_refs: Dict[str, CrossReference] = {}

    # Initialize cross-refs for all definitions
    for full_name, defn in definitions.items():
        cross_refs[full_name] = CrossReference(definition=defn)

    # Scan imports to find references
    for file_entry in symbol_index.get("files", []):
        file_path = file_entry.get("file", "")

        for imp in file_entry.get("imports", []):
            target_module = imp.get("module", "")
            names = imp.get("names", [])
            line = imp.get("line", 0)

            # Check if any imported names match our definitions
            for name in names:
                # Try to find matching definition
                candidates = [
                    f"{target_module}.{name}",
                    f"modules.{target_module}.{name}",
                    f"modules.{name}",
                ]

                for candidate in candidates:
                    if candidate in cross_refs:
                        import_stmt = f"from {target_module} import {', '.join(names)}"
                        cross_refs[candidate].references.append(SymbolReference(
                            file=file_path,
                            line=line,
                            import_statement=import_stmt,
                        ))
                        break

    return cross_refs


def _detect_architectural_patterns(
    symbol_index: Dict[str, Any],
    dependencies: Dict[str, List[ModuleDependency]],
) -> List[ArchitecturalPattern]:
    """Detect architectural patterns in the codebase."""
    patterns: List[ArchitecturalPattern] = []

    files = symbol_index.get("files", [])

    # Pattern 1: Multi-tenancy via Ecosystem
    ecosystem_evidence = []
    for f in files:
        for cls in f.get("classes", []):
            if "ecosystem_id" in cls.get("sqlalchemy_columns", []):
                ecosystem_evidence.append({
                    "file": f.get("file"),
                    "class": cls.get("name"),
                    "type": "ecosystem_id_column",
                })

    if ecosystem_evidence:
        patterns.append(ArchitecturalPattern(
            pattern_name="Multi-Tenancy via Ecosystem",
            description="Resources are scoped to ecosystems via ecosystem_id foreign key",
            evidence=ecosystem_evidence[:10],  # Limit to 10 examples
            confidence=min(1.0, len(ecosystem_evidence) / 10),
        ))

    # Pattern 2: Provider Factory Pattern
    provider_evidence = []
    for f in files:
        file_path = f.get("file", "")
        if "provider" in file_path.lower() or "factory" in file_path.lower():
            for func in f.get("functions", []):
                if "get_" in func.get("name", "") or "create_" in func.get("name", ""):
                    provider_evidence.append({
                        "file": file_path,
                        "function": func.get("name"),
                        "type": "factory_function",
                    })

    if provider_evidence:
        patterns.append(ArchitecturalPattern(
            pattern_name="Provider Factory Pattern",
            description="Providers are instantiated via factory functions for flexibility",
            evidence=provider_evidence[:10],
            confidence=min(1.0, len(provider_evidence) / 5),
        ))

    # Pattern 3: MCP Tool Integration
    mcp_evidence = []
    for f in files:
        file_path = f.get("file", "")
        if "mcp" in file_path.lower():
            mcp_evidence.append({
                "file": file_path,
                "type": "mcp_module",
            })

    if mcp_evidence:
        patterns.append(ArchitecturalPattern(
            pattern_name="MCP (Model Context Protocol) Integration",
            description="External tools integrated via MCP servers and clients",
            evidence=mcp_evidence[:10],
            confidence=min(1.0, len(mcp_evidence) / 5),
        ))

    # Pattern 4: LangGraph Agent Execution
    langgraph_evidence = []
    for f in files:
        for func in f.get("functions", []):
            if "graph" in func.get("name", "").lower():
                langgraph_evidence.append({
                    "file": f.get("file"),
                    "function": func.get("name"),
                    "type": "graph_function",
                })
        for cls in f.get("classes", []):
            if "state" in cls.get("name", "").lower() or "graph" in cls.get("name", "").lower():
                langgraph_evidence.append({
                    "file": f.get("file"),
                    "class": cls.get("name"),
                    "type": "graph_class",
                })

    if langgraph_evidence:
        patterns.append(ArchitecturalPattern(
            pattern_name="LangGraph Agent Execution",
            description="Agent conversations executed as LangGraph state machines",
            evidence=langgraph_evidence[:10],
            confidence=min(1.0, len(langgraph_evidence) / 5),
        ))

    # Pattern 5: YAML-based Configuration
    yaml_evidence = []
    for f in files:
        file_path = f.get("file", "")
        if "yaml" in file_path.lower() or "seeder" in file_path.lower():
            yaml_evidence.append({
                "file": file_path,
                "type": "yaml_config_module",
            })

    if yaml_evidence:
        patterns.append(ArchitecturalPattern(
            pattern_name="YAML-based Configuration & Seeding",
            description="System configuration and initial data defined in YAML files",
            evidence=yaml_evidence[:10],
            confidence=min(1.0, len(yaml_evidence) / 3),
        ))

    # Pattern 6: Cascading Configuration
    cascade_evidence = []
    for f in files:
        for cls in f.get("classes", []):
            if "cascad" in cls.get("name", "").lower() or "config" in cls.get("name", "").lower():
                cascade_evidence.append({
                    "file": f.get("file"),
                    "class": cls.get("name"),
                    "type": "config_class",
                })

    if cascade_evidence:
        patterns.append(ArchitecturalPattern(
            pattern_name="Cascading Configuration",
            description="Configuration cascades from admin ecosystem to child ecosystems",
            evidence=cascade_evidence[:10],
            confidence=min(1.0, len(cascade_evidence) / 3),
        ))

    return patterns


def _calculate_module_metrics(
    dependencies: Dict[str, List[ModuleDependency]],
    reverse_deps: Dict[str, Set[str]],
) -> Dict[str, Dict[str, Any]]:
    """Calculate metrics for each module."""
    metrics: Dict[str, Dict[str, Any]] = {}

    all_modules = set(dependencies.keys()) | set(reverse_deps.keys())

    for module in all_modules:
        outgoing = len(dependencies.get(module, []))
        incoming = len(reverse_deps.get(module, set()))

        # Instability = outgoing / (incoming + outgoing)
        # 0 = maximally stable (only depended on), 1 = maximally unstable (only depends)
        instability = outgoing / (incoming + outgoing) if (incoming + outgoing) > 0 else 0.5

        metrics[module] = {
            "outgoing_dependencies": outgoing,
            "incoming_dependencies": incoming,
            "instability": round(instability, 3),
            "is_hub": incoming > 10,  # Many modules depend on it
            "is_isolated": incoming == 0 and outgoing == 0,
        }

    return metrics


def build_analysis(symbol_index: Dict[str, Any]) -> Dict[str, Any]:
    """Build comprehensive codebase analysis."""

    # Extract definitions
    definitions = _extract_definitions(symbol_index)

    # Build dependency graph
    dependencies, reverse_deps = _build_import_graph(symbol_index)

    # Detect circular imports
    circular_imports = _detect_circular_imports(dependencies)

    # Build cross-references
    cross_refs = _build_cross_references(symbol_index, definitions)

    # Detect architectural patterns
    patterns = _detect_architectural_patterns(symbol_index, dependencies)

    # Calculate module metrics
    module_metrics = _calculate_module_metrics(dependencies, reverse_deps)

    # Find most-referenced symbols
    most_referenced = sorted(
        [(name, len(ref.references)) for name, ref in cross_refs.items() if ref.references],
        key=lambda x: -x[1]
    )[:50]

    # Find hub modules (many incoming dependencies)
    hub_modules = [
        (module, metrics["incoming_dependencies"])
        for module, metrics in module_metrics.items()
        if metrics["is_hub"]
    ]
    hub_modules.sort(key=lambda x: -x[1])

    return {
        "kind": "codebase_analysis",
        "version": "1.1",
        "summary": {
            "total_definitions": len(definitions),
            "total_modules": len(set(d.module for d in definitions.values())),
            "total_dependencies": sum(len(deps) for deps in dependencies.values()),
            "circular_imports_detected": len(circular_imports),
            "architectural_patterns_detected": len(patterns),
            "import_graph_scope": "first_party_indexed_modules_only",
        },
        "cross_references": {
            "most_referenced": [
                {"symbol": name, "reference_count": count}
                for name, count in most_referenced
            ],
        },
        "dependencies": {
            "module_graph": {
                module: [
                    {"target": dep.target, "names": dep.import_names, "line": dep.line}
                    for dep in deps
                ]
                for module, deps in dependencies.items()
            },
            "hub_modules": [
                {"module": module, "incoming_count": count}
                for module, count in hub_modules
            ],
            "module_metrics": module_metrics,
        },
        "circular_imports": [
            {"chain": c.chain, "severity": c.severity}
            for c in circular_imports
        ],
        "architectural_patterns": [
            {
                "pattern": p.pattern_name,
                "description": p.description,
                "confidence": p.confidence,
                "evidence_count": len(p.evidence),
                "evidence_sample": p.evidence[:5],
            }
            for p in patterns
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path.cwd()), help="Repo root")
    ap.add_argument("--symbol-index", required=True, help="Path to python.json symbol index")
    ap.add_argument("--out", required=True, help="Output JSON file path")
    args = ap.parse_args()

    symbol_index_path = Path(args.symbol_index)
    if not symbol_index_path.exists():
        print(f"[ERROR] Symbol index not found: {symbol_index_path}")
        return 2

    symbol_index = json.loads(symbol_index_path.read_text(encoding="utf-8"))

    analysis = build_analysis(symbol_index)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(analysis, indent=2), encoding="utf-8")

    # Print summary
    summary = analysis.get("summary", {})
    print(f"[OK] Analyzed {summary.get('total_definitions', 0)} definitions across {summary.get('total_modules', 0)} modules")
    print(f"[OK] Found {summary.get('total_dependencies', 0)} dependencies")
    print(f"[OK] Detected {summary.get('circular_imports_detected', 0)} potential circular imports")
    print(f"[OK] Identified {summary.get('architectural_patterns_detected', 0)} architectural patterns")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
