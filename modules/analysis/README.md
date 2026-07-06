# Codebase Analysis Module

Static analysis tools for the LaborForge codebase.

## Overview

This module provides comprehensive codebase analysis without requiring any external services or AI. It uses static analysis techniques to extract factual, grounded information about the codebase structure.

## Features

- **File Scanning**: .gitignore-aware file discovery
- **Python Analysis**: AST-based extraction of classes, functions, imports
- **TypeScript Analysis**: Pattern-based extraction of components, hooks, types
- **Complexity Metrics**: Cyclomatic complexity and maintainability (with radon)
- **Documentation Generation**: Per-module markdown documentation
- **JSON Export**: Machine-readable summary for programmatic use

## Usage

### From Command Line

```bash
# Full analysis (Python + TypeScript)
python scripts/analyze_codebase.py

# Python only (faster)
python scripts/analyze_codebase.py --skip-frontend

# JSON summary only
python scripts/analyze_codebase.py --json-only
```

### From Docker

```bash
docker exec laborforge-dev-api-1 python scripts/analyze_codebase.py
```

### From Launcher

Run the installer launcher and select option 15:

```bash
python installer/launcher.py
# Select: 15. Codebase Analysis & Documentation
```

### Programmatic Usage

```python
from modules.analysis import CodebaseAnalyzer, DocumentationGenerator

# Analyze codebase
analyzer = CodebaseAnalyzer(root_path="/path/to/codebase")
analysis = analyzer.analyze_all()

# Generate documentation
generator = DocumentationGenerator(output_dir="docs/generated")
generator.generate_all(analysis)

# Get summary
summary = analyzer.get_summary(analysis)
print(summary)
```

## Output

Generated documentation is placed in `docs/generated/`:

```
docs/generated/
├── INDEX.md                 # Documentation index
├── CODEBASE_OVERVIEW.md     # High-level statistics
├── ARCHITECTURE.md          # System architecture
├── QUALITY_REPORT.md        # Code quality issues
├── summary.json             # Machine-readable summary
└── modules/                 # Per-module documentation
    ├── modules_api.md
    ├── modules_providers.md
    └── ...
```

## Optional Dependencies

Install these for enhanced metrics:

```bash
pip install pathspec radon
```

- **pathspec**: Accurate .gitignore pattern matching
- **radon**: Code complexity metrics (cyclomatic complexity, maintainability index)

The analyzer works without these, but with reduced functionality.

## Architecture

```
modules/analysis/
├── __init__.py              # Module exports
├── file_scanner.py          # GitignoreAwareFileScanner
├── python_analyzer.py       # PythonASTAnalyzer
├── typescript_analyzer.py   # TypeScriptAnalyzer
├── codebase_analyzer.py     # Main orchestrator
├── documentation_generator.py # Markdown generation
└── README.md                # This file
```

## Key Classes

### GitignoreAwareFileScanner

Scans the codebase while respecting .gitignore patterns.

```python
scanner = GitignoreAwareFileScanner(root_path)
for file in scanner.scan_python():
    print(file)
```

### PythonASTAnalyzer

Deep analysis of Python files using AST.

```python
analyzer = PythonASTAnalyzer(project_root)
module_info = analyzer.analyze_file(Path("modules/api/agents.py"))
print(module_info.classes)  # List of ClassInfo
print(module_info.functions)  # List of FunctionInfo
```

### TypeScriptAnalyzer

Pattern-based analysis of TypeScript/React files.

```python
analyzer = TypeScriptAnalyzer(project_root)
ts_info = analyzer.analyze_file(Path("frontend/src/App.tsx"))
print(ts_info.components)  # List of TSComponentInfo
print(ts_info.hooks_used)  # Set of hook names
```

### CodebaseAnalyzer

Orchestrates all analyzers and produces comprehensive results.

```python
analyzer = CodebaseAnalyzer(root_path)
analysis = analyzer.analyze_all()
print(analysis.total_python_files)
print(analysis.providers)
print(analysis.api_endpoints)
```

### DocumentationGenerator

Generates markdown documentation from analysis results.

```python
generator = DocumentationGenerator(output_dir)
files = generator.generate_all(analysis)
print(files)  # Dict of generated file paths
```

## Integration with Agents

The generated documentation can be:

1. **Uploaded to file storage** for RAG/vectorization
2. **Read directly by agents** via file tools
3. **Used for scheduled context updates** via tasks

Example scheduled task for daily analysis:

```python
# In seed_complete_database.py or scheduled_tasks.py
Task(
    description="Daily codebase analysis",
    function_name="run_codebase_analysis",
    cron_expression="0 6 * * *",  # 6 AM daily
    function_params={"upload_to_storage": True}
)
```

## Notes

- Analysis is purely static - no code execution
- Handles syntax errors gracefully (logs warning, continues)
- Parallel processing for large codebases
- Output is factual and grounded (no hallucination)
