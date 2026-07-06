#!/usr/bin/env python3
"""
Audit: Python workflow compiler node registry vs frontend NODE_TYPES + aliases.

Usage (from repo root):
  python scripts/audit_workflow_node_types.py

Reads files only (no imports, no Docker).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def parse_compiler_registry_keys(compiler_path: Path) -> list[str]:
    text = compiler_path.read_text(encoding="utf-8")
    m = re.search(
        r"_NODE_REGISTRY_CACHE\s*=\s*\{(.+?)\n    \}\s*\n\s*logger\.info",
        text,
        re.DOTALL,
    )
    if not m:
        raise SystemExit("Could not parse _NODE_REGISTRY_CACHE dict")
    block = m.group(1)
    keys = re.findall(
        r'^\s+"([a-zA-Z_][a-zA-Z0-9_]*)":\s*[A-Z]\w*', block, re.MULTILINE
    )
    return sorted(set(keys))


def parse_node_types_keys(node_types_path: Path) -> list[str]:
    text = node_types_path.read_text(encoding="utf-8")
    m = re.search(r"export const NODE_TYPES:\s*Record<[^>]+>\s*=\s*\{", text)
    if not m:
        raise SystemExit("NODE_TYPES export not found")
    start = m.end()
    end_m = re.search(r"\n\};\n\n// ─── Helper Functions", text[start:])
    if not end_m:
        raise SystemExit("NODE_TYPES closing marker not found")
    body = text[start : start + end_m.start()]
    keys: list[str] = []
    for line in body.splitlines():
        m2 = re.match(r"^  ([a-zA-Z_][a-zA-Z0-9_]*):\s*\{", line)
        if m2:
            keys.append(m2.group(1))
    return sorted(set(keys))


def parse_workflow_aliases(node_types_path: Path) -> dict[str, str]:
    text = node_types_path.read_text(encoding="utf-8")
    m = re.search(r"const WORKFLOW_NODE_TYPE_ALIASES:\s*Record<string,\s*string>\s*=\s*\{", text)
    if not m:
        raise SystemExit("WORKFLOW_NODE_TYPE_ALIASES not found")
    body = text[m.end() :]
    end_m = re.search(r"\n\}\n\nfunction humanizeUnknownNodeType", body)
    if not end_m:
        raise SystemExit("WORKFLOW_NODE_TYPE_ALIASES closing not found")
    block = body[: end_m.start()]
    aliases: dict[str, str] = {}
    for line in block.splitlines():
        m2 = re.match(r"^\s+([a-zA-Z_][a-zA-Z0-9_]*):\s*['\"]([^'\"]+)['\"]", line)
        if m2:
            aliases[m2.group(1)] = m2.group(2)
    return aliases


def main() -> int:
    root = repo_root()
    compiler = root / "modules" / "workflows" / "compiler.py"
    node_types = root / "frontend" / "src" / "constants" / "nodeTypes.ts"

    registry = set(parse_compiler_registry_keys(compiler))
    palette = set(parse_node_types_keys(node_types))
    aliases = parse_workflow_aliases(node_types)

    invalid_alias_targets = {
        k: v for k, v in aliases.items() if v not in palette
    }

    alias_only_backend: list[str] = []
    direct_backend: list[str] = []

    for k in sorted(registry):
        if k in palette:
            direct_backend.append(k)
        elif k in aliases:
            tgt = aliases[k]
            if tgt in palette:
                alias_only_backend.append(k)

    palette_only = sorted(palette - registry)

    print("=== LaborForge workflow node type audit ===\n")
    print(f"Compiler registry keys: {len(registry)}")
    print(f"Frontend NODE_TYPES keys: {len(palette)}")
    print(f"WORKFLOW_NODE_TYPE_ALIASES entries: {len(aliases)}\n")

    if invalid_alias_targets:
        print("--- ERROR: alias targets not in NODE_TYPES ---")
        for k, v in sorted(invalid_alias_targets.items()):
            print(f"  {k} -> {v}")
        print()

    print("--- GAP 1: Backend registry types with no NODE_TYPES entry and no alias ---")
    gap1 = [k for k in sorted(registry) if k not in palette and k not in aliases]
    if not gap1:
        print("  (none)")
    else:
        for k in gap1:
            print(f"  {k}")
    print(f"  Count: {len(gap1)}\n")

    broken_alias_backend = sorted(
        k for k in registry if k in aliases and aliases[k] not in palette
    )
    print("--- GAP 1b: Backend types whose alias target is missing from NODE_TYPES ---")
    if not broken_alias_backend:
        print("  (none)")
    else:
        for k in broken_alias_backend:
            print(f"  {k} -> {aliases[k]} (missing target)")
    print(f"  Count: {len(broken_alias_backend)}\n")

    print("--- GAP 2: Backend types resolved only via alias (approximate palette mapping) ---")
    if not alias_only_backend:
        print("  (none)")
    else:
        for k in sorted(alias_only_backend):
            print(f"  {k} -> {aliases[k]}")
    print(f"  Count: {len(alias_only_backend)}\n")

    print("--- GAP 3: NODE_TYPES palette entries not present in compiler registry ---")
    if not palette_only:
        print("  (none)")
    else:
        for k in palette_only:
            print(f"  {k}")
    print(f"  Count: {len(palette_only)}\n")

    print("--- SUMMARY ---")
    print(
        f"  Backend with direct palette match: {len(direct_backend)} / {len(registry)}"
    )
    print(
        f"  Backend alias-only (semantic may differ): {len(alias_only_backend)} / {len(registry)}"
    )
    print(f"  Backend completely unmapped (no alias): {len(gap1)} / {len(registry)}")
    print(f"  Palette-only (not in runtime registry): {len(palette_only)} / {len(palette)}")
    return 1 if (gap1 or invalid_alias_targets or broken_alias_backend) else 0


if __name__ == "__main__":
    sys.exit(main())
