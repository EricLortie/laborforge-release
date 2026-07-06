# Maintenance scripts — symbol & codebase index

## Full export (recommended)

Runs Python + TypeScript indexers in Docker, Python dependency analysis, optional Go + TS graph analysis, writes `manifest.json` and `index.md`:

```bash
# From repo root (host). Requires: docker compose dev stack (api + frontend).
python scripts/maintenance/export_symbol_index.py
```

- **`--fast`** — Smaller Python scope (no `tests/` / `alembic`), skips Go + TS dependency analysis.
- **`--out-dir PATH`** — Fixed output folder instead of timestamped `exports/symbol_index_*`.

Artifacts (under chosen `exports/` directory, gitignored):

| File | Description |
|------|-------------|
| `python.json` | AST index + diagnostics (classes, functions, routes, issues) |
| `typescript.json` | Exports, imports, internal PascalCase TSX symbols |
| `analysis.json` | Python import graph, circular imports, cross-refs |
| `ts_analysis.json` | Resolved TS internal edges + SCC circular groups (no npm histogram unless you pass `--top-externals` to the analysis script) |
| `go.json` | `cli/**/*.go` symbols (regex, no Go binary) |
| `manifest.json` | Unified manifest with sizes |
| `index.md` | Human-readable summary |

## Individual tools

| Script | Purpose |
|--------|---------|
| `python_symbol_index.py` | Python only; `--include-tests`, `--include-alembic`, `--no-diagnostics` |
| `codebase_analysis.py` | Requires existing `python.json` |
| `ts_symbol_index.mjs` | TS/TSX; resolves `typescript` from `frontend/node_modules` |
| `ts_codebase_analysis.mjs` | Reads `typescript.json` v2; first-party graph + cycles. **`--top-externals`** opt-in for npm import counts |
| `go_symbol_index.py` | `cli/**/*.go` |
| `compare_symbol_index.py` | Diff two `python.json` file lists |

## CI

GitHub Actions workflow `.github/workflows/symbol-index.yml` runs Python (parse check), Go, and TS index + analysis on push/PR (no Docker).
