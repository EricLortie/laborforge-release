"""
Python AST Analyzer

Deep analysis of Python code using the Abstract Syntax Tree (AST).
Extracts:
- Imports (standard library, third-party, local)
- Functions (with signatures, decorators, docstrings)
- Classes (with methods, inheritance, decorators)
- Code complexity metrics (using radon if available)
- Type hint coverage
- Docstring coverage

This module provides factual, grounded analysis without speculation.
"""

import ast
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Set, Tuple
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Try to import radon for complexity metrics
try:
    from radon.complexity import cc_visit, cc_rank
    from radon.metrics import mi_visit, mi_rank
    from radon.raw import analyze as raw_analyze
    HAS_RADON = True
except ImportError:
    HAS_RADON = False
    logger.warning("radon not installed. Complexity metrics will be limited.")


@dataclass
class ImportInfo:
    """Information about an import statement."""
    module: str
    name: Optional[str] = None  # For 'from X import Y'
    alias: Optional[str] = None
    is_from_import: bool = False
    level: int = 0  # Relative import level
    
    @property
    def full_name(self) -> str:
        if self.name:
            return f"{self.module}.{self.name}" if self.module else self.name
        return self.module


@dataclass
class FunctionInfo:
    """Information about a function definition."""
    name: str
    lineno: int
    end_lineno: int
    is_async: bool = False
    is_method: bool = False
    is_property: bool = False
    is_classmethod: bool = False
    is_staticmethod: bool = False
    args: List[str] = field(default_factory=list)
    args_with_types: Dict[str, str] = field(default_factory=dict)
    return_type: Optional[str] = None
    decorators: List[str] = field(default_factory=list)
    docstring: Optional[str] = None
    complexity: int = 0


@dataclass
class ClassInfo:
    """Information about a class definition."""
    name: str
    lineno: int
    end_lineno: int
    bases: List[str] = field(default_factory=list)
    decorators: List[str] = field(default_factory=list)
    docstring: Optional[str] = None
    methods: List[FunctionInfo] = field(default_factory=list)
    class_variables: List[str] = field(default_factory=list)
    instance_variables: List[str] = field(default_factory=list)


@dataclass
class ModuleInfo:
    """Information about a Python module."""
    path: str
    name: str
    lines_of_code: int = 0
    lines_of_comments: int = 0
    blank_lines: int = 0
    docstring: Optional[str] = None
    imports: List[ImportInfo] = field(default_factory=list)
    functions: List[FunctionInfo] = field(default_factory=list)
    classes: List[ClassInfo] = field(default_factory=list)
    global_variables: List[str] = field(default_factory=list)
    # Metrics
    cyclomatic_complexity_avg: float = 0.0
    cyclomatic_complexity_max: int = 0
    maintainability_index: float = 0.0
    type_hint_coverage: float = 0.0
    docstring_coverage: float = 0.0
    # High complexity items
    high_complexity_functions: List[Dict[str, Any]] = field(default_factory=list)


class PythonASTAnalyzer:
    """
    Deep Python code analysis via AST.
    
    Provides factual, grounded analysis of Python code structure,
    complexity, and quality metrics.
    
    Attributes:
        quick_mode: When True, skips time-consuming radon complexity metrics
    """
    
    # Standard library modules (partial list for categorization)
    STDLIB_TOP_LEVEL = {
        'abc', 'aifc', 'argparse', 'array', 'ast', 'asyncio', 'atexit',
        'base64', 'bdb', 'binascii', 'binhex', 'bisect', 'builtins',
        'bz2', 'calendar', 'cgi', 'cgitb', 'chunk', 'cmath', 'cmd',
        'code', 'codecs', 'codeop', 'collections', 'colorsys', 'compileall',
        'concurrent', 'configparser', 'contextlib', 'contextvars', 'copy',
        'copyreg', 'cProfile', 'crypt', 'csv', 'ctypes', 'curses',
        'dataclasses', 'datetime', 'dbm', 'decimal', 'difflib', 'dis',
        'distutils', 'doctest', 'email', 'encodings', 'enum', 'errno',
        'faulthandler', 'fcntl', 'filecmp', 'fileinput', 'fnmatch',
        'fractions', 'ftplib', 'functools', 'gc', 'getopt', 'getpass',
        'gettext', 'glob', 'graphlib', 'grp', 'gzip', 'hashlib', 'heapq',
        'hmac', 'html', 'http', 'idlelib', 'imaplib', 'imghdr', 'imp',
        'importlib', 'inspect', 'io', 'ipaddress', 'itertools', 'json',
        'keyword', 'lib2to3', 'linecache', 'locale', 'logging', 'lzma',
        'mailbox', 'mailcap', 'marshal', 'math', 'mimetypes', 'mmap',
        'modulefinder', 'multiprocessing', 'netrc', 'nis', 'nntplib',
        'numbers', 'operator', 'optparse', 'os', 'ossaudiodev', 'pathlib',
        'pdb', 'pickle', 'pickletools', 'pipes', 'pkgutil', 'platform',
        'plistlib', 'poplib', 'posix', 'posixpath', 'pprint', 'profile',
        'pstats', 'pty', 'pwd', 'py_compile', 'pyclbr', 'pydoc', 'queue',
        'quopri', 'random', 're', 'readline', 'reprlib', 'resource',
        'rlcompleter', 'runpy', 'sched', 'secrets', 'select', 'selectors',
        'shelve', 'shlex', 'shutil', 'signal', 'site', 'smtpd', 'smtplib',
        'sndhdr', 'socket', 'socketserver', 'spwd', 'sqlite3', 'ssl',
        'stat', 'statistics', 'string', 'stringprep', 'struct', 'subprocess',
        'sunau', 'symtable', 'sys', 'sysconfig', 'syslog', 'tabnanny',
        'tarfile', 'telnetlib', 'tempfile', 'termios', 'test', 'textwrap',
        'threading', 'time', 'timeit', 'tkinter', 'token', 'tokenize',
        'trace', 'traceback', 'tracemalloc', 'tty', 'turtle', 'turtledemo',
        'types', 'typing', 'unicodedata', 'unittest', 'urllib', 'uu',
        'uuid', 'venv', 'warnings', 'wave', 'weakref', 'webbrowser',
        'winreg', 'winsound', 'wsgiref', 'xdrlib', 'xml', 'xmlrpc',
        'zipapp', 'zipfile', 'zipimport', 'zlib', 'zoneinfo',
    }
    
    def __init__(self, project_root: Optional[Path] = None, quick_mode: bool = False):
        """
        Initialize the analyzer.
        
        Args:
            project_root: Root directory for local import detection
            quick_mode: Skip time-consuming radon complexity metrics
        """
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.quick_mode = quick_mode
    
    def analyze_file(self, file_path: Path) -> ModuleInfo:
        """
        Analyze a single Python file.
        
        Args:
            file_path: Path to the Python file
            
        Returns:
            ModuleInfo containing analysis results
        """
        file_path = Path(file_path)
        
        try:
            content = file_path.read_text(encoding='utf-8')
        except Exception as e:
            logger.error(f"Failed to read {file_path}: {e}")
            return ModuleInfo(
                path=str(file_path),
                name=file_path.stem,
            )
        
        try:
            tree = ast.parse(content, filename=str(file_path))
        except SyntaxError as e:
            logger.warning(f"Syntax error in {file_path}: {e}")
            return ModuleInfo(
                path=str(file_path),
                name=file_path.stem,
                docstring=f"PARSE ERROR: {e}"
            )
        
        # Extract basic info
        module_info = ModuleInfo(
            path=str(file_path),
            name=file_path.stem,
            docstring=ast.get_docstring(tree),
        )
        
        # Line counts
        lines = content.splitlines()
        module_info.lines_of_code = len(lines)
        module_info.blank_lines = sum(1 for line in lines if not line.strip())
        module_info.lines_of_comments = sum(1 for line in lines if line.strip().startswith('#'))
        
        # Extract components
        module_info.imports = self._extract_imports(tree)
        module_info.functions = self._extract_functions(tree, is_module_level=True)
        module_info.classes = self._extract_classes(tree)
        module_info.global_variables = self._extract_global_variables(tree)
        
        # Calculate metrics (skip radon in quick_mode for speed)
        if self.quick_mode:
            # Basic metrics only - much faster
            module_info = self._calculate_basic_metrics(tree, module_info)
        elif HAS_RADON:
            # Full radon analysis - slower but more comprehensive
            module_info = self._calculate_radon_metrics(content, module_info)
        else:
            module_info = self._calculate_basic_metrics(tree, module_info)
        
        # Coverage metrics (these are fast, always calculate)
        module_info.type_hint_coverage = self._calculate_type_hint_coverage(module_info)
        module_info.docstring_coverage = self._calculate_docstring_coverage(module_info)
        
        return module_info
    
    def _extract_imports(self, tree: ast.AST) -> List[ImportInfo]:
        """Extract all import statements."""
        imports = []
        
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(ImportInfo(
                        module=alias.name,
                        alias=alias.asname,
                        is_from_import=False,
                    ))
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ''
                for alias in node.names:
                    imports.append(ImportInfo(
                        module=module,
                        name=alias.name,
                        alias=alias.asname,
                        is_from_import=True,
                        level=node.level,
                    ))
        
        return imports
    
    def _extract_functions(self, tree: ast.AST, is_module_level: bool = False, 
                          parent_class: Optional[str] = None) -> List[FunctionInfo]:
        """Extract function definitions."""
        functions = []
        
        # Only look at direct children for module-level functions
        nodes = tree.body if hasattr(tree, 'body') else []
        
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_info = self._parse_function_node(node, parent_class)
                functions.append(func_info)
        
        return functions
    
    def _parse_function_node(self, node: ast.FunctionDef, 
                            parent_class: Optional[str] = None) -> FunctionInfo:
        """Parse a function definition node."""
        decorators = [self._get_decorator_name(d) for d in node.decorator_list]
        
        func_info = FunctionInfo(
            name=node.name,
            lineno=node.lineno,
            end_lineno=getattr(node, 'end_lineno', node.lineno),
            is_async=isinstance(node, ast.AsyncFunctionDef),
            is_method=parent_class is not None,
            is_property='property' in decorators,
            is_classmethod='classmethod' in decorators,
            is_staticmethod='staticmethod' in decorators,
            decorators=decorators,
            docstring=ast.get_docstring(node),
        )
        
        # Extract arguments
        args = node.args
        for arg in args.args:
            func_info.args.append(arg.arg)
            if arg.annotation:
                try:
                    func_info.args_with_types[arg.arg] = ast.unparse(arg.annotation)
                except:
                    func_info.args_with_types[arg.arg] = str(arg.annotation)
        
        # Return type
        if node.returns:
            try:
                func_info.return_type = ast.unparse(node.returns)
            except:
                func_info.return_type = str(node.returns)
        
        return func_info
    
    def _extract_classes(self, tree: ast.AST) -> List[ClassInfo]:
        """Extract class definitions."""
        classes = []
        
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                class_info = ClassInfo(
                    name=node.name,
                    lineno=node.lineno,
                    end_lineno=getattr(node, 'end_lineno', node.lineno),
                    bases=[self._get_base_name(base) for base in node.bases],
                    decorators=[self._get_decorator_name(d) for d in node.decorator_list],
                    docstring=ast.get_docstring(node),
                )
                
                # Extract methods
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        method = self._parse_function_node(item, parent_class=node.name)
                        class_info.methods.append(method)
                    
                    # Class variables (assigned at class level)
                    elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                        class_info.class_variables.append(item.target.id)
                    elif isinstance(item, ast.Assign):
                        for target in item.targets:
                            if isinstance(target, ast.Name):
                                class_info.class_variables.append(target.id)
                
                classes.append(class_info)
        
        return classes
    
    def _extract_global_variables(self, tree: ast.AST) -> List[str]:
        """Extract module-level variable assignments."""
        variables = []
        
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        variables.append(target.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                variables.append(node.target.id)
        
        return variables
    
    def _get_decorator_name(self, decorator: ast.expr) -> str:
        """Get the name of a decorator."""
        if isinstance(decorator, ast.Name):
            return decorator.id
        elif isinstance(decorator, ast.Call):
            return self._get_decorator_name(decorator.func)
        elif isinstance(decorator, ast.Attribute):
            # Handle chained attributes like @router.get
            parts = []
            node = decorator
            while isinstance(node, ast.Attribute):
                parts.append(node.attr)
                node = node.value
            if isinstance(node, ast.Name):
                parts.append(node.id)
            return '.'.join(reversed(parts))
        return "unknown"
    
    def _get_base_name(self, base: ast.expr) -> str:
        """Get the name of a base class."""
        if isinstance(base, ast.Name):
            return base.id
        elif isinstance(base, ast.Attribute):
            parts = []
            node = base
            while isinstance(node, ast.Attribute):
                parts.append(node.attr)
                node = node.value
            if isinstance(node, ast.Name):
                parts.append(node.id)
            return '.'.join(reversed(parts))
        elif isinstance(base, ast.Subscript):
            # Handle Generic[T] style bases
            return self._get_base_name(base.value)
        return "unknown"
    
    def _calculate_radon_metrics(self, content: str, module_info: ModuleInfo) -> ModuleInfo:
        """Calculate complexity metrics using radon."""
        try:
            # Cyclomatic complexity
            complexity_results = cc_visit(content)
            
            if complexity_results:
                complexities = [c.complexity for c in complexity_results]
                module_info.cyclomatic_complexity_avg = sum(complexities) / len(complexities)
                module_info.cyclomatic_complexity_max = max(complexities)
                
                # High complexity functions (complexity > 10)
                for c in complexity_results:
                    if c.complexity > 10:
                        module_info.high_complexity_functions.append({
                            'name': c.name,
                            'complexity': c.complexity,
                            'rank': cc_rank(c.complexity),
                            'lineno': c.lineno,
                        })
            
            # Maintainability index
            mi_result = mi_visit(content, multi=False)
            if mi_result is not None:
                module_info.maintainability_index = mi_result
            
            # Raw metrics for line counts
            raw = raw_analyze(content)
            module_info.lines_of_code = raw.loc
            module_info.lines_of_comments = raw.comments
            module_info.blank_lines = raw.blank
            
        except Exception as e:
            logger.debug(f"Radon analysis failed: {e}")
        
        return module_info
    
    def _calculate_basic_metrics(self, tree: ast.AST, module_info: ModuleInfo) -> ModuleInfo:
        """Calculate basic complexity metrics without radon."""
        # Simple cyclomatic complexity approximation
        complexity_indicators = 0
        
        for node in ast.walk(tree):
            if isinstance(node, (ast.If, ast.For, ast.While, ast.ExceptHandler)):
                complexity_indicators += 1
            elif isinstance(node, (ast.And, ast.Or)):
                complexity_indicators += 1
            elif isinstance(node, ast.comprehension):
                complexity_indicators += 1
        
        # Distribute across functions
        func_count = len(module_info.functions)
        for cls in module_info.classes:
            func_count += len(cls.methods)
        
        if func_count > 0:
            module_info.cyclomatic_complexity_avg = complexity_indicators / func_count
        module_info.cyclomatic_complexity_max = complexity_indicators
        
        return module_info
    
    def _calculate_type_hint_coverage(self, module_info: ModuleInfo) -> float:
        """Calculate the percentage of functions with type hints."""
        all_functions = list(module_info.functions)
        for cls in module_info.classes:
            all_functions.extend(cls.methods)
        
        if not all_functions:
            return 0.0
        
        with_hints = sum(
            1 for f in all_functions 
            if f.args_with_types or f.return_type
        )
        
        return (with_hints / len(all_functions)) * 100
    
    def _calculate_docstring_coverage(self, module_info: ModuleInfo) -> float:
        """Calculate the percentage of functions/classes with docstrings."""
        items_with_docstrings = 0
        total_items = 0
        
        # Functions
        for func in module_info.functions:
            total_items += 1
            if func.docstring:
                items_with_docstrings += 1
        
        # Classes and methods
        for cls in module_info.classes:
            total_items += 1
            if cls.docstring:
                items_with_docstrings += 1
            
            for method in cls.methods:
                # Skip dunder methods
                if not method.name.startswith('_') or method.name.startswith('__'):
                    total_items += 1
                    if method.docstring:
                        items_with_docstrings += 1
        
        if total_items == 0:
            return 0.0
        
        return (items_with_docstrings / total_items) * 100
    
    def categorize_imports(self, imports: List[ImportInfo]) -> Dict[str, List[ImportInfo]]:
        """
        Categorize imports into stdlib, third-party, and local.
        
        Args:
            imports: List of ImportInfo objects
            
        Returns:
            Dict with 'stdlib', 'third_party', and 'local' keys
        """
        categorized = {
            'stdlib': [],
            'third_party': [],
            'local': [],
        }
        
        for imp in imports:
            top_level = imp.module.split('.')[0] if imp.module else imp.name
            
            if not top_level:
                continue
            
            # Relative imports are local
            if imp.level > 0:
                categorized['local'].append(imp)
            elif top_level in self.STDLIB_TOP_LEVEL:
                categorized['stdlib'].append(imp)
            # Check if it's a local module
            elif self._is_local_module(top_level):
                categorized['local'].append(imp)
            else:
                categorized['third_party'].append(imp)
        
        return categorized
    
    def _is_local_module(self, module_name: str) -> bool:
        """Check if a module is part of the local project."""
        # Check common local module patterns
        local_patterns = ['modules', 'scripts', 'tests', 'runtime', 'installer']
        if module_name in local_patterns:
            return True
        
        # Check if module exists as a directory
        if self.project_root:
            module_path = self.project_root / module_name
            if module_path.exists():
                return True
        
        return False
    
    def get_summary(self, module_info: ModuleInfo) -> Dict[str, Any]:
        """
        Get a summary of the module analysis.
        
        Returns a dictionary suitable for JSON serialization.
        """
        return {
            'path': module_info.path,
            'name': module_info.name,
            'lines_of_code': module_info.lines_of_code,
            'lines_of_comments': module_info.lines_of_comments,
            'blank_lines': module_info.blank_lines,
            'has_docstring': module_info.docstring is not None,
            'imports': {
                'total': len(module_info.imports),
                'categorized': {
                    k: len(v) for k, v in 
                    self.categorize_imports(module_info.imports).items()
                }
            },
            'functions': {
                'total': len(module_info.functions),
                'async': sum(1 for f in module_info.functions if f.is_async),
            },
            'classes': {
                'total': len(module_info.classes),
                'methods_total': sum(len(c.methods) for c in module_info.classes),
            },
            'metrics': {
                'cyclomatic_complexity_avg': round(module_info.cyclomatic_complexity_avg, 2),
                'cyclomatic_complexity_max': module_info.cyclomatic_complexity_max,
                'maintainability_index': round(module_info.maintainability_index, 2),
                'type_hint_coverage': round(module_info.type_hint_coverage, 1),
                'docstring_coverage': round(module_info.docstring_coverage, 1),
            },
            'high_complexity_functions': module_info.high_complexity_functions,
        }
