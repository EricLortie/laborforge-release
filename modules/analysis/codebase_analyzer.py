"""
Codebase Analyzer - Main Orchestrator

Orchestrates the analysis of the entire codebase using:
- GitignoreAwareFileScanner for file discovery
- PythonASTAnalyzer for Python code analysis
- TypeScriptAnalyzer for TypeScript/React analysis

Generates comprehensive analysis results and module-level documentation.
"""

import json
import logging
import sys
from pathlib import Path
from typing import Dict, Any, List, Optional, Set, Callable
from dataclasses import dataclass, field
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

from .file_scanner import GitignoreAwareFileScanner, ScanResult
from .python_analyzer import PythonASTAnalyzer, ModuleInfo
from .typescript_analyzer import TypeScriptAnalyzer, TSModuleInfo

logger = logging.getLogger(__name__)


def _progress_print(msg: str, progress: bool = True):
    """Print progress message with flush for streaming output."""
    if progress:
        print(msg, flush=True)


@dataclass
class ModuleAnalysis:
    """Analysis of a logical module (directory)."""
    name: str
    path: str
    description: Optional[str] = None
    python_files: List[ModuleInfo] = field(default_factory=list)
    typescript_files: List[TSModuleInfo] = field(default_factory=list)
    
    # Aggregated metrics
    total_files: int = 0
    total_lines: int = 0
    avg_complexity: float = 0.0
    max_complexity: int = 0
    avg_maintainability: float = 0.0
    type_hint_coverage: float = 0.0
    docstring_coverage: float = 0.0
    
    # Dependencies
    internal_dependencies: Set[str] = field(default_factory=set)
    external_dependencies: Set[str] = field(default_factory=set)
    
    # Components (for frontend)
    components: List[str] = field(default_factory=list)
    hooks_used: Set[str] = field(default_factory=set)


@dataclass
class CodebaseAnalysis:
    """Complete codebase analysis results."""
    root_path: str
    analysis_timestamp: str
    scan_result: ScanResult = field(default_factory=ScanResult)
    modules: Dict[str, ModuleAnalysis] = field(default_factory=dict)
    
    # Aggregated metrics
    total_python_files: int = 0
    total_typescript_files: int = 0
    total_lines_of_code: int = 0
    avg_complexity: float = 0.0
    avg_maintainability: float = 0.0
    
    # Architecture insights
    providers: List[str] = field(default_factory=list)
    api_endpoints: List[str] = field(default_factory=list)
    database_models: List[str] = field(default_factory=list)
    react_components: List[str] = field(default_factory=list)
    
    # Quality indicators
    high_complexity_files: List[Dict[str, Any]] = field(default_factory=list)
    low_coverage_files: List[Dict[str, Any]] = field(default_factory=list)


class CodebaseAnalyzer:
    """
    Main orchestrator for codebase analysis.
    
    Coordinates file scanning and analysis to produce comprehensive
    documentation and insights about the codebase structure.
    """
    
    # Key module directories to analyze
    KEY_MODULES = {
        'modules/api': 'FastAPI route handlers and API endpoints',
        'modules/providers': 'Provider implementations (LLM, storage, vector, etc.)',
        'modules/conversations': 'Conversation handling and LangGraph execution',
        'modules/workflows': 'Workflow definitions and execution',
        'modules/scheduler': 'Task scheduling and background jobs',
        'modules/services': 'Business logic services',
        'modules/storage': 'File storage implementations',
        'modules/mcp': 'Model Context Protocol integration',
        'modules/tools': 'Agent tools and utilities',
        'frontend/src/components': 'React UI components',
        'frontend/src/pages': 'Page-level React components',
        'frontend/src/api': 'API client and data fetching',
        'frontend/src/contexts': 'React context providers',
        'scripts': 'Utility and maintenance scripts',
        'tests': 'Test suites',
    }
    
    def __init__(self, root_path: Optional[Path] = None, max_workers: int = 4):
        """
        Initialize the analyzer.
        
        Args:
            root_path: Root directory of the codebase
            max_workers: Maximum threads for parallel analysis
        """
        self.root_path = Path(root_path).resolve() if root_path else Path.cwd()
        self.max_workers = max_workers
        
        # Initialize sub-analyzers
        self.scanner = GitignoreAwareFileScanner(self.root_path)
        self.python_analyzer = PythonASTAnalyzer(self.root_path)
        self.typescript_analyzer = TypeScriptAnalyzer(self.root_path)
        
        # Progress state
        self._progress = False
        self._quick_mode = False
        
    def analyze_all(self, 
                   include_python: bool = True,
                   include_typescript: bool = True,
                   parallel: bool = True,
                   progress: bool = False,
                   quick_mode: bool = False,
                   single_module: Optional[str] = None) -> CodebaseAnalysis:
        """
        Perform complete codebase analysis.
        
        Args:
            include_python: Whether to analyze Python files
            include_typescript: Whether to analyze TypeScript files
            parallel: Whether to use parallel processing
            progress: Whether to print progress messages for streaming output
            quick_mode: Whether to skip time-consuming complexity metrics
            single_module: If specified, only analyze this module (e.g., "modules/api")
            
        Returns:
            CodebaseAnalysis with complete results
        """
        self._progress = progress
        self._quick_mode = quick_mode
        
        # Pass quick_mode to Python analyzer
        self.python_analyzer.quick_mode = quick_mode
        
        logger.info(f"Starting codebase analysis of {self.root_path}")
        start_time = datetime.now()
        
        # Initialize result
        analysis = CodebaseAnalysis(
            root_path=str(self.root_path),
            analysis_timestamp=start_time.isoformat(),
        )
        
        # Get scan summary with progress (skip for single module - faster)
        if not single_module:
            _progress_print("      Scanning directory structure...", progress)
            analysis.scan_result = self.scanner.get_scan_summary()
            _progress_print(f"      Found {analysis.scan_result.total_files} files " +
                           f"({analysis.scan_result.python_files} Python, " +
                           f"{analysis.scan_result.typescript_files} TypeScript)", progress)
            logger.info(f"Scan complete: {analysis.scan_result.total_files} files found")
        else:
            _progress_print(f"      Single module mode: {single_module}", progress)
        
        # Determine which modules to analyze
        if single_module:
            # Only analyze the specified module
            if single_module in self.KEY_MODULES:
                modules_to_analyze = [(single_module, self.KEY_MODULES[single_module])]
            else:
                # Allow arbitrary paths even if not in KEY_MODULES
                modules_to_analyze = [(single_module, f"Custom module: {single_module}")]
        else:
            # Analyze all key modules
            modules_to_analyze = [
                (path, desc) for path, desc in self.KEY_MODULES.items()
                if (self.root_path / path).exists()
            ]
        
        total_modules = len(modules_to_analyze)
        
        _progress_print(f"\n[3/5] Analyzing {total_modules} module(s)...", progress)
        
        # Analyze by module with progress
        for idx, (module_path, description) in enumerate(modules_to_analyze, 1):
            full_path = self.root_path / module_path
            _progress_print(f"      [{idx}/{total_modules}] {module_path}...", progress)
            
            module_analysis = self._analyze_module(
                full_path, 
                description,
                include_python,
                include_typescript,
                parallel
            )
            if module_analysis.total_files > 0:
                analysis.modules[module_path] = module_analysis
                _progress_print(f"               {module_analysis.total_files} files, " +
                              f"{module_analysis.total_lines:,} lines", progress)
            else:
                _progress_print(f"               (no files)", progress)
        
        # Aggregate metrics
        _progress_print(f"\n[4/5] Processing results...", progress)
        _progress_print(f"      Aggregating metrics...", progress)
        analysis = self._aggregate_metrics(analysis)
        
        # Extract architecture insights
        _progress_print(f"      Extracting architecture insights...", progress)
        analysis = self._extract_architecture_insights(analysis)
        
        # Identify quality issues
        _progress_print(f"      Identifying quality issues...", progress)
        analysis = self._identify_quality_issues(analysis)
        
        elapsed = (datetime.now() - start_time).total_seconds()
        _progress_print(f"      Analysis phase complete in {elapsed:.1f}s", progress)
        logger.info(f"Analysis complete in {elapsed:.2f}s")
        
        return analysis
    
    def _analyze_module(self, 
                       module_path: Path, 
                       description: str,
                       include_python: bool = True,
                       include_typescript: bool = True,
                       parallel: bool = True) -> ModuleAnalysis:
        """Analyze a single module directory."""
        module_name = str(module_path.relative_to(self.root_path))
        
        analysis = ModuleAnalysis(
            name=module_name,
            path=str(module_path),
            description=description,
        )
        
        # Collect files - use TARGETED scanning (only scan this module's directory)
        python_files = []
        ts_files = []
        
        _progress_print(f"               Scanning {module_name}...", self._progress)
        
        if include_python:
            # Scan only within this module's directory
            python_files = list(self.scanner.scan_python(start_path=module_path))
            _progress_print(f"               Found {len(python_files)} Python files", self._progress)
        
        if include_typescript:
            # Scan only within this module's directory
            ts_files = list(self.scanner.scan_typescript(start_path=module_path))
            _progress_print(f"               Found {len(ts_files)} TypeScript files", self._progress)
        
        analysis.total_files = len(python_files) + len(ts_files)
        
        if analysis.total_files == 0:
            return analysis
        
        # Analyze Python files
        if python_files:
            _progress_print(f"               Analyzing Python files...", self._progress)
            if parallel and len(python_files) > 10:
                analysis.python_files = self._analyze_python_parallel(python_files)
            else:
                # Sequential analysis with progress for large batches
                results = []
                for i, f in enumerate(python_files, 1):
                    if self._progress and len(python_files) > 20 and i % 10 == 0:
                        _progress_print(f"               Python: {i}/{len(python_files)} files...", True)
                    results.append(self.python_analyzer.analyze_file(f))
                analysis.python_files = results
        
        # Analyze TypeScript files
        if ts_files:
            _progress_print(f"               Analyzing TypeScript files...", self._progress)
            if parallel and len(ts_files) > 10:
                analysis.typescript_files = self._analyze_typescript_parallel(ts_files)
            else:
                # Sequential analysis with progress for large batches
                results = []
                for i, f in enumerate(ts_files, 1):
                    if self._progress and len(ts_files) > 20 and i % 10 == 0:
                        _progress_print(f"               TypeScript: {i}/{len(ts_files)} files...", True)
                    results.append(self.typescript_analyzer.analyze_file(f))
                analysis.typescript_files = results
        
        # Calculate module metrics
        analysis = self._calculate_module_metrics(analysis)
        
        return analysis
    
    def _analyze_python_parallel(self, files: List[Path]) -> List[ModuleInfo]:
        """Analyze Python files in parallel."""
        results = []
        total = len(files)
        completed = 0
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_file = {
                executor.submit(self.python_analyzer.analyze_file, f): f 
                for f in files
            }
            
            for future in as_completed(future_to_file):
                try:
                    result = future.result()
                    results.append(result)
                    completed += 1
                    
                    # Progress reporting for large batches
                    if self._progress and total > 30 and completed % 15 == 0:
                        _progress_print(f"               Python: {completed}/{total} files...", True)
                        
                except Exception as e:
                    file = future_to_file[future]
                    logger.warning(f"Failed to analyze {file}: {e}")
                    completed += 1
        
        return results
    
    def _analyze_typescript_parallel(self, files: List[Path]) -> List[TSModuleInfo]:
        """Analyze TypeScript files in parallel."""
        results = []
        total = len(files)
        completed = 0
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_file = {
                executor.submit(self.typescript_analyzer.analyze_file, f): f 
                for f in files
            }
            
            for future in as_completed(future_to_file):
                try:
                    result = future.result()
                    results.append(result)
                    completed += 1
                    
                    # Progress reporting for large batches
                    if self._progress and total > 30 and completed % 15 == 0:
                        _progress_print(f"               TypeScript: {completed}/{total} files...", True)
                        
                except Exception as e:
                    file = future_to_file[future]
                    logger.warning(f"Failed to analyze {file}: {e}")
                    completed += 1
        
        return results
    
    def _calculate_module_metrics(self, analysis: ModuleAnalysis) -> ModuleAnalysis:
        """Calculate aggregated metrics for a module."""
        total_lines = 0
        total_complexity = 0.0
        max_complexity = 0
        total_maintainability = 0.0
        total_type_hints = 0.0
        total_docstrings = 0.0
        python_count = 0
        
        # Python metrics
        for module in analysis.python_files:
            total_lines += module.lines_of_code
            total_complexity += module.cyclomatic_complexity_avg
            max_complexity = max(max_complexity, module.cyclomatic_complexity_max)
            total_maintainability += module.maintainability_index
            total_type_hints += module.type_hint_coverage
            total_docstrings += module.docstring_coverage
            python_count += 1
            
            # Extract dependencies
            for imp in module.imports:
                top_level = imp.module.split('.')[0] if imp.module else ''
                if top_level and top_level not in self.python_analyzer.STDLIB_TOP_LEVEL:
                    if self.python_analyzer._is_local_module(top_level):
                        analysis.internal_dependencies.add(top_level)
                    else:
                        analysis.external_dependencies.add(top_level)
        
        # TypeScript metrics
        for module in analysis.typescript_files:
            total_lines += module.lines_of_code
            
            # Collect components
            for comp in module.components:
                analysis.components.append(comp.name)
            
            # Collect hooks
            analysis.hooks_used.update(module.hooks_used)
        
        # Calculate averages
        analysis.total_lines = total_lines
        
        if python_count > 0:
            analysis.avg_complexity = total_complexity / python_count
            analysis.max_complexity = max_complexity
            analysis.avg_maintainability = total_maintainability / python_count
            analysis.type_hint_coverage = total_type_hints / python_count
            analysis.docstring_coverage = total_docstrings / python_count
        
        return analysis
    
    def _aggregate_metrics(self, analysis: CodebaseAnalysis) -> CodebaseAnalysis:
        """Aggregate metrics across all modules."""
        total_python = 0
        total_ts = 0
        total_lines = 0
        total_complexity = 0.0
        total_maintainability = 0.0
        module_count = 0
        
        for module in analysis.modules.values():
            total_python += len(module.python_files)
            total_ts += len(module.typescript_files)
            total_lines += module.total_lines
            
            if module.avg_complexity > 0:
                total_complexity += module.avg_complexity
                total_maintainability += module.avg_maintainability
                module_count += 1
        
        analysis.total_python_files = total_python
        analysis.total_typescript_files = total_ts
        analysis.total_lines_of_code = total_lines
        
        if module_count > 0:
            analysis.avg_complexity = total_complexity / module_count
            analysis.avg_maintainability = total_maintainability / module_count
        
        return analysis
    
    def _extract_architecture_insights(self, analysis: CodebaseAnalysis) -> CodebaseAnalysis:
        """Extract architecture-specific insights."""
        # Providers
        providers_module = analysis.modules.get('modules/providers')
        if providers_module:
            for py_file in providers_module.python_files:
                for cls in py_file.classes:
                    if any('Provider' in base or 'Base' in base for base in cls.bases):
                        analysis.providers.append(cls.name)
        
        # API endpoints
        api_module = analysis.modules.get('modules/api')
        if api_module:
            for py_file in api_module.python_files:
                for func in py_file.functions:
                    for dec in func.decorators:
                        if any(method in dec for method in ['get', 'post', 'put', 'delete', 'patch']):
                            analysis.api_endpoints.append(f"{py_file.name}.{func.name}")
                            break
        
        # Database models (from models.py)
        for module in analysis.modules.values():
            for py_file in module.python_files:
                if py_file.name == 'models':
                    for cls in py_file.classes:
                        if 'Base' in cls.bases:
                            analysis.database_models.append(cls.name)
        
        # React components
        for module in analysis.modules.values():
            analysis.react_components.extend(module.components)
        
        return analysis
    
    def _identify_quality_issues(self, analysis: CodebaseAnalysis) -> CodebaseAnalysis:
        """Identify quality issues in the codebase."""
        # High complexity files
        for module in analysis.modules.values():
            for py_file in module.python_files:
                if py_file.cyclomatic_complexity_max > 15:
                    analysis.high_complexity_files.append({
                        'path': py_file.path,
                        'max_complexity': py_file.cyclomatic_complexity_max,
                        'high_complexity_functions': py_file.high_complexity_functions,
                    })
        
        # Low coverage files (docstrings < 30% or type hints < 20%)
        for module in analysis.modules.values():
            for py_file in module.python_files:
                if py_file.docstring_coverage < 30 and len(py_file.functions) > 3:
                    analysis.low_coverage_files.append({
                        'path': py_file.path,
                        'docstring_coverage': py_file.docstring_coverage,
                        'type_hint_coverage': py_file.type_hint_coverage,
                    })
        
        return analysis
    
    def get_summary(self, analysis: CodebaseAnalysis) -> Dict[str, Any]:
        """
        Get a summary of the analysis suitable for JSON serialization.
        """
        return {
            'root_path': analysis.root_path,
            'analysis_timestamp': analysis.analysis_timestamp,
            'overview': {
                'total_files': analysis.scan_result.total_files,
                'python_files': analysis.total_python_files,
                'typescript_files': analysis.total_typescript_files,
                'total_lines_of_code': analysis.total_lines_of_code,
            },
            'metrics': {
                'avg_cyclomatic_complexity': round(analysis.avg_complexity, 2),
                'avg_maintainability_index': round(analysis.avg_maintainability, 2),
            },
            'architecture': {
                'providers': len(analysis.providers),
                'api_endpoints': len(analysis.api_endpoints),
                'database_models': len(analysis.database_models),
                'react_components': len(analysis.react_components),
            },
            'quality': {
                'high_complexity_files': len(analysis.high_complexity_files),
                'low_coverage_files': len(analysis.low_coverage_files),
            },
            'modules': {
                name: {
                    'description': mod.description,
                    'files': mod.total_files,
                    'lines': mod.total_lines,
                    'avg_complexity': round(mod.avg_complexity, 2),
                    'docstring_coverage': round(mod.docstring_coverage, 1),
                }
                for name, mod in analysis.modules.items()
            }
        }
    
    def to_json(self, analysis: CodebaseAnalysis, pretty: bool = True) -> str:
        """Convert analysis to JSON string."""
        summary = self.get_summary(analysis)
        if pretty:
            return json.dumps(summary, indent=2, default=str)
        return json.dumps(summary, default=str)
