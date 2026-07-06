# Symbol index & codebase analysis (Python, TypeScript, Go)

Static inventories for LLMs and audits — **no execution** of app modules for Python (pure `ast`). See also **[scripts/maintenance/README.md](../../scripts/maintenance/README.md)**.

## Primary entry point

**Docker (full bundle):** generates `python.json`, `typescript.json`, `analysis.json`, `ts_analysis.json`, `go.json`, `manifest.json`, `index.md`.

```bash
python scripts/maintenance/export_symbol_index.py
```

- **`--fast`** — Omit `tests/` + `alembic` from Python index; skip Go + TS dependency analysis.
- **`--out-dir DIR`** — Write into a fixed directory (default: timestamped under `exports/`).

**CI (no Docker):** `.github/workflows/symbol-index.yml` — Python parse check (with `tests/` + `alembic`), Go index, TS index + `ts_codebase_analysis`.

## Scripts

| Script | Purpose |
|--------|---------|
| [`export_symbol_index.py`](../../scripts/maintenance/export_symbol_index.py) | Orchestrates Docker indexers + host `go_symbol_index.py` + `manifest.json` / `index.md`. |
| [`python_symbol_index.py`](../../scripts/maintenance/python_symbol_index.py) | `python.json`: classes, functions, methods, imports, routes, diagnostics. Flags: **`--include-tests`**, **`--include-alembic`**, **`--no-diagnostics`**. Schema version **2.1** includes `options`. |
| [`codebase_analysis.py`](../../scripts/maintenance/codebase_analysis.py) | From `python.json` → `analysis.json`: **first-party-only** import graph (targets must match indexed modules), circular imports, cross-refs. Schema **1.1** adds `summary.import_graph_scope`. |
| [`ts_symbol_index.mjs`](../../scripts/maintenance/ts_symbol_index.mjs) | **`typescript.json` v2**: per-file **imports**, **exports**, **internal_symbols** (PascalCase top-level function/class in `.tsx` not exported). Resolves `typescript` from `frontend/node_modules` so it runs from **repo root** or container. |
| [`ts_codebase_analysis.mjs`](../../scripts/maintenance/ts_codebase_analysis.mjs) | Resolved **`./`** / **`@/`** graph + Tarjan SCCs. Optional **`--top-externals`** adds npm import histogram; default output is first-party-focused (no `top_external_modules` key). |
| [`go_symbol_index.py`](../../scripts/maintenance/go_symbol_index.py) | **`cli/**/*.go`**: package + top-level func/type/const/var (regex; **no `go` binary**). |
| [`compare_symbol_index.py`](../../scripts/maintenance/compare_symbol_index.py) | Diff two **`python.json`** file lists. |

### Related (different outputs)

- `modules/analysis/*`, `slop_detector.py`, `mcp_servers/_audit/` — other audits.

## Python scope (`python_symbol_index.py`)

**Default trees:** `modules/`, `runtime/`, `mcp_server/`, `scripts/`, `installer/`.

**With `--include-tests`:** `tests/` (skips `__pycache__`, `.pytest_cache`).

**With `--include-alembic`:** `alembic/**/*.py` except **`alembic/versions/`** (migration files still skipped).

**Always skipped:** `__pycache__`, `**/alembic/**/versions/**` under any included tree, `frontend/`.

## TypeScript scope (`ts_symbol_index.mjs`)

- Roots: `frontend/src` and/or `src` (container frontend layout).
- Skips: `node_modules`, `dist`, `.vite`.
- **Internal TSX:** optional PascalCase top-level declarations; disable with **`--no-internal`**.

## Go scope (`go_symbol_index.py`)

- Only **`cli/`** tree.

## Host quickstart (no Docker export)

```powershell
# Python (+ tests + alembic, no diagnostic rules — faster)
python scripts/maintenance/python_symbol_index.py --root . --out exports/symbol_index/python.json --include-tests --include-alembic --no-diagnostics
python scripts/maintenance/codebase_analysis.py --root . --symbol-index exports/symbol_index/python.json --out exports/symbol_index/analysis.json

# Go
python scripts/maintenance/go_symbol_index.py --root . --out exports/symbol_index/go.json

# TypeScript (requires: npm install in frontend)
node scripts/maintenance/ts_symbol_index.mjs --root . --out exports/symbol_index/typescript.json
node scripts/maintenance/ts_codebase_analysis.mjs --in exports/symbol_index/typescript.json --out exports/symbol_index/ts_analysis.json
# Optional: append --top-externals for top_external_modules histogram
```

### Docker (API container only)

```bash
docker exec laborforge-dev-api-1 python scripts/maintenance/python_symbol_index.py --root /app --out /app/exports/symbol_index/python.json --include-tests --include-alembic
```

## Using the JSON

| Artifact | Use |
|----------|-----|
| `python.json` | Where symbols live; `diagnostics.issues` backlog |
| `analysis.json` | Python circular imports, hub modules, most-referenced |
| `typescript.json` | Exports + imports for TS |
| `ts_analysis.json` | TS circular groups, external import histogram |
| `go.json` | CLI surface area |
| `manifest.json` | Sizes + list of generated files |

`exports/` is **gitignored** — copy artifacts if you need to attach them to tickets.

## Reference metrics (approximate; re-run to refresh)

With **`--include-tests --include-alembic`**, Python file counts are **~2k+** (vs ~1.7k core-only). TS index is **~900+** files under `frontend/src`. Exact numbers depend on branch state.
