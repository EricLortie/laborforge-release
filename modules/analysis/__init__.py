"""
Codebase Analysis Module

Provides comprehensive static analysis of the LaborForge codebase including:
- File scanning with .gitignore compliance
- Python AST analysis (imports, functions, classes, complexity)
- TypeScript/React component analysis
- Code quality metrics (complexity, maintainability)
- Architecture detection (providers, tools, agents)
- Documentation generation

Usage:
    from modules.analysis import CodebaseAnalyzer
    
    analyzer = CodebaseAnalyzer(root_path="/path/to/codebase")
    results = analyzer.analyze_all()
    analyzer.generate_documentation(output_dir="/path/to/docs/generated")
"""

from .file_scanner import GitignoreAwareFileScanner
from .python_analyzer import PythonASTAnalyzer
from .typescript_analyzer import TypeScriptAnalyzer
from .codebase_analyzer import CodebaseAnalyzer
from .documentation_generator import DocumentationGenerator

__all__ = [
    'GitignoreAwareFileScanner',
    'PythonASTAnalyzer',
    'TypeScriptAnalyzer',
    'CodebaseAnalyzer',
    'DocumentationGenerator',
]
