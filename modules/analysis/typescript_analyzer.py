"""
TypeScript/React Analyzer

Static analysis of TypeScript and React files using pattern matching.
Extracts:
- Imports (React, third-party, local)
- Components (functional, class-based)
- Hooks usage
- Props interfaces
- Exports
- JSDoc comments

Since we can't run the TypeScript compiler from Python, this uses
regex-based pattern matching for extraction. It's designed to be
accurate for common patterns rather than handling every edge case.
"""

import re
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Set, Tuple
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class TSImportInfo:
    """Information about a TypeScript import."""
    module: str
    imports: List[str] = field(default_factory=list)
    default_import: Optional[str] = None
    namespace_import: Optional[str] = None
    is_type_import: bool = False
    lineno: int = 0


@dataclass
class TSComponentInfo:
    """Information about a React component."""
    name: str
    lineno: int
    end_lineno: int
    is_functional: bool = True
    is_arrow_function: bool = False
    props_type: Optional[str] = None
    uses_hooks: List[str] = field(default_factory=list)
    jsdoc: Optional[str] = None


@dataclass
class TSInterfaceInfo:
    """Information about a TypeScript interface."""
    name: str
    lineno: int
    extends: List[str] = field(default_factory=list)
    properties: Dict[str, str] = field(default_factory=dict)
    is_exported: bool = False


@dataclass
class TSTypeInfo:
    """Information about a TypeScript type alias."""
    name: str
    lineno: int
    definition: str = ""
    is_exported: bool = False


@dataclass
class TSFunctionInfo:
    """Information about a TypeScript function."""
    name: str
    lineno: int
    is_async: bool = False
    is_arrow: bool = False
    is_exported: bool = False
    parameters: List[str] = field(default_factory=list)
    return_type: Optional[str] = None
    jsdoc: Optional[str] = None


@dataclass
class TSModuleInfo:
    """Information about a TypeScript/React module."""
    path: str
    name: str
    lines_of_code: int = 0
    is_tsx: bool = False
    is_jsx: bool = False
    imports: List[TSImportInfo] = field(default_factory=list)
    components: List[TSComponentInfo] = field(default_factory=list)
    interfaces: List[TSInterfaceInfo] = field(default_factory=list)
    types: List[TSTypeInfo] = field(default_factory=list)
    functions: List[TSFunctionInfo] = field(default_factory=list)
    exports: List[str] = field(default_factory=list)
    hooks_used: Set[str] = field(default_factory=set)


class TypeScriptAnalyzer:
    """
    Static analysis of TypeScript and React files.
    
    Uses regex-based pattern matching to extract structure information
    from TypeScript/React code without requiring the TypeScript compiler.
    """
    
    # Common React hooks
    REACT_HOOKS = {
        'useState', 'useEffect', 'useContext', 'useReducer', 'useCallback',
        'useMemo', 'useRef', 'useImperativeHandle', 'useLayoutEffect',
        'useDebugValue', 'useDeferredValue', 'useTransition', 'useId',
        'useSyncExternalStore', 'useInsertionEffect',
    }
    
    # Import patterns
    IMPORT_PATTERN = re.compile(
        r'^import\s+(?:type\s+)?'
        r'(?:'
        r'(?P<default>\w+)|'
        r'\*\s+as\s+(?P<namespace>\w+)|'
        r'(?:\{(?P<named>[^}]+)\})'
        r')'
        r'(?:\s*,\s*(?:'
        r'\*\s+as\s+(?P<namespace2>\w+)|'
        r'(?:\{(?P<named2>[^}]+)\})'
        r'))?'
        r'\s+from\s+[\'"](?P<module>[^\'"]+)[\'"]',
        re.MULTILINE
    )
    
    # Alternative simpler import pattern
    SIMPLE_IMPORT_PATTERN = re.compile(
        r'^import\s+(.+?)\s+from\s+[\'"]([^\'"]+)[\'"]',
        re.MULTILINE
    )
    
    # Interface pattern
    INTERFACE_PATTERN = re.compile(
        r'^(?P<export>export\s+)?interface\s+(?P<name>\w+)'
        r'(?:\s+extends\s+(?P<extends>[^{]+))?'
        r'\s*\{',
        re.MULTILINE
    )
    
    # Type alias pattern
    TYPE_PATTERN = re.compile(
        r'^(?P<export>export\s+)?type\s+(?P<name>\w+)(?:<[^>]+>)?\s*=\s*(?P<def>.+?)(?:;|$)',
        re.MULTILINE
    )
    
    # Functional component pattern (React.FC, FC, or regular function returning JSX)
    FUNCTIONAL_COMPONENT_PATTERN = re.compile(
        r'(?:^|\n)(?:export\s+)?(?:const|function)\s+(?P<name>[A-Z]\w*)'
        r'(?:\s*:\s*(?:React\.)?(?:FC|FunctionComponent)(?:<(?P<props>\w+)>)?)?'
        r'(?:\s*=\s*(?:\([^)]*\)|(?P<arrow_props>\w+))\s*(?::\s*\w+(?:\s*\|\s*\w+)*)?\s*=>)?',
        re.MULTILINE
    )
    
    # Arrow function component pattern
    ARROW_COMPONENT_PATTERN = re.compile(
        r'^(?:export\s+)?const\s+(?P<name>[A-Z]\w*)\s*(?::\s*[^=]+)?\s*=\s*'
        r'(?:React\.)?(?:memo|forwardRef)?\(?\s*'
        r'(?:\([^)]*\)|\w+)\s*(?::\s*[^=]+)?\s*=>\s*(?:\{|[\(<])',
        re.MULTILINE
    )
    
    # Function pattern
    FUNCTION_PATTERN = re.compile(
        r'^(?P<export>export\s+)?(?P<async>async\s+)?function\s+(?P<name>\w+)\s*'
        r'(?:<[^>]+>)?\s*\((?P<params>[^)]*)\)(?:\s*:\s*(?P<return>[^{]+))?\s*\{',
        re.MULTILINE
    )
    
    # Arrow function pattern
    ARROW_FUNCTION_PATTERN = re.compile(
        r'^(?P<export>export\s+)?const\s+(?P<name>\w+)\s*'
        r'(?::\s*[^=]+)?\s*=\s*(?P<async>async\s+)?'
        r'\((?P<params>[^)]*)\)(?:\s*:\s*(?P<return>[^=]+))?\s*=>\s*(?:\{|[^{])',
        re.MULTILINE
    )
    
    # Hook usage pattern
    HOOK_PATTERN = re.compile(
        r'\b(use[A-Z]\w*)\s*[<(]',
        re.MULTILINE
    )
    
    # Export pattern
    EXPORT_PATTERN = re.compile(
        r'^export\s+(?:default\s+)?(?:const|function|class|interface|type|enum)\s+(\w+)',
        re.MULTILINE
    )
    
    # Named export pattern
    NAMED_EXPORT_PATTERN = re.compile(
        r'^export\s*\{([^}]+)\}',
        re.MULTILINE
    )
    
    # JSDoc pattern
    JSDOC_PATTERN = re.compile(
        r'/\*\*\s*([\s\S]*?)\s*\*/',
        re.MULTILINE
    )
    
    def __init__(self, project_root: Optional[Path] = None):
        """
        Initialize the analyzer.
        
        Args:
            project_root: Root directory for local import detection
        """
        self.project_root = Path(project_root) if project_root else Path.cwd()
    
    def analyze_file(self, file_path: Path) -> TSModuleInfo:
        """
        Analyze a single TypeScript/React file.
        
        Args:
            file_path: Path to the file
            
        Returns:
            TSModuleInfo containing analysis results
        """
        file_path = Path(file_path)
        
        try:
            content = file_path.read_text(encoding='utf-8')
        except Exception as e:
            logger.error(f"Failed to read {file_path}: {e}")
            return TSModuleInfo(path=str(file_path), name=file_path.stem)
        
        lines = content.splitlines()
        suffix = file_path.suffix.lower()
        
        module_info = TSModuleInfo(
            path=str(file_path),
            name=file_path.stem,
            lines_of_code=len(lines),
            is_tsx=suffix == '.tsx',
            is_jsx=suffix == '.jsx',
        )
        
        # Extract components
        module_info.imports = self._extract_imports(content)
        module_info.interfaces = self._extract_interfaces(content)
        module_info.types = self._extract_types(content)
        module_info.functions = self._extract_functions(content)
        module_info.components = self._extract_components(content)
        module_info.exports = self._extract_exports(content)
        module_info.hooks_used = self._extract_hooks(content)
        
        return module_info
    
    def _extract_imports(self, content: str) -> List[TSImportInfo]:
        """Extract import statements."""
        imports = []
        
        for match in self.SIMPLE_IMPORT_PATTERN.finditer(content):
            import_clause = match.group(1).strip()
            module = match.group(2)
            lineno = content[:match.start()].count('\n') + 1
            
            import_info = TSImportInfo(
                module=module,
                lineno=lineno,
            )
            
            # Check if type import
            if import_clause.startswith('type '):
                import_info.is_type_import = True
                import_clause = import_clause[5:].strip()
            
            # Parse import clause
            if import_clause.startswith('* as '):
                import_info.namespace_import = import_clause[5:].strip()
            elif import_clause.startswith('{'):
                # Named imports
                named = import_clause.strip('{}').strip()
                import_info.imports = [n.strip().split(' as ')[0].strip() 
                                       for n in named.split(',') if n.strip()]
            elif ',' in import_clause and '{' in import_clause:
                # Default + named imports
                parts = import_clause.split(',', 1)
                import_info.default_import = parts[0].strip()
                if len(parts) > 1 and '{' in parts[1]:
                    named = parts[1].strip().strip('{}')
                    import_info.imports = [n.strip().split(' as ')[0].strip() 
                                          for n in named.split(',') if n.strip()]
            else:
                # Default import
                import_info.default_import = import_clause.strip()
            
            imports.append(import_info)
        
        return imports
    
    def _extract_interfaces(self, content: str) -> List[TSInterfaceInfo]:
        """Extract interface definitions."""
        interfaces = []
        
        for match in self.INTERFACE_PATTERN.finditer(content):
            lineno = content[:match.start()].count('\n') + 1
            
            extends = []
            if match.group('extends'):
                extends = [e.strip() for e in match.group('extends').split(',')]
            
            interface_info = TSInterfaceInfo(
                name=match.group('name'),
                lineno=lineno,
                extends=extends,
                is_exported=match.group('export') is not None,
            )
            
            interfaces.append(interface_info)
        
        return interfaces
    
    def _extract_types(self, content: str) -> List[TSTypeInfo]:
        """Extract type alias definitions."""
        types = []
        
        for match in self.TYPE_PATTERN.finditer(content):
            lineno = content[:match.start()].count('\n') + 1
            
            type_info = TSTypeInfo(
                name=match.group('name'),
                lineno=lineno,
                definition=match.group('def').strip()[:100],  # Truncate long defs
                is_exported=match.group('export') is not None,
            )
            
            types.append(type_info)
        
        return types
    
    def _extract_functions(self, content: str) -> List[TSFunctionInfo]:
        """Extract function definitions (non-component)."""
        functions = []
        
        # Regular functions
        for match in self.FUNCTION_PATTERN.finditer(content):
            name = match.group('name')
            # Skip component-like names (PascalCase starting with capital)
            if name[0].isupper():
                continue
                
            lineno = content[:match.start()].count('\n') + 1
            
            func_info = TSFunctionInfo(
                name=name,
                lineno=lineno,
                is_async=match.group('async') is not None,
                is_exported=match.group('export') is not None,
                return_type=match.group('return').strip() if match.group('return') else None,
            )
            
            if match.group('params'):
                func_info.parameters = [p.strip() for p in match.group('params').split(',') if p.strip()]
            
            functions.append(func_info)
        
        # Arrow functions
        for match in self.ARROW_FUNCTION_PATTERN.finditer(content):
            name = match.group('name')
            # Skip component-like names
            if name[0].isupper():
                continue
                
            lineno = content[:match.start()].count('\n') + 1
            
            func_info = TSFunctionInfo(
                name=name,
                lineno=lineno,
                is_async=match.group('async') is not None,
                is_arrow=True,
                is_exported=match.group('export') is not None,
                return_type=match.group('return').strip() if match.group('return') else None,
            )
            
            if match.group('params'):
                func_info.parameters = [p.strip() for p in match.group('params').split(',') if p.strip()]
            
            functions.append(func_info)
        
        return functions
    
    def _extract_components(self, content: str) -> List[TSComponentInfo]:
        """Extract React component definitions."""
        components = []
        seen_names: Set[str] = set()
        
        # Pattern for functional components
        component_patterns = [
            # const Name: React.FC = ...
            (r'^(?:export\s+)?const\s+([A-Z]\w*)\s*:\s*(?:React\.)?(?:FC|FunctionComponent)', True),
            # const Name = ({ props }) => ...
            (r'^(?:export\s+)?const\s+([A-Z]\w*)\s*=\s*(?:\([^)]*\)|[\w]+)\s*(?::\s*[^=]+)?\s*=>\s*[\({<]', True),
            # function Name(...) { return <
            (r'^(?:export\s+)?function\s+([A-Z]\w*)\s*\([^)]*\)', False),
            # const Name = memo(() => ...)
            (r'^(?:export\s+)?const\s+([A-Z]\w*)\s*=\s*(?:React\.)?memo\(', True),
            # const Name = forwardRef(...)
            (r'^(?:export\s+)?const\s+([A-Z]\w*)\s*=\s*(?:React\.)?forwardRef', True),
        ]
        
        for pattern, is_arrow in component_patterns:
            for match in re.finditer(pattern, content, re.MULTILINE):
                name = match.group(1)
                if name in seen_names:
                    continue
                seen_names.add(name)
                
                lineno = content[:match.start()].count('\n') + 1
                
                # Find hooks used in this component
                component_start = match.start()
                # Try to find the end (rough approximation)
                component_end = min(component_start + 5000, len(content))
                component_content = content[component_start:component_end]
                hooks = self._find_hooks_in_content(component_content)
                
                component_info = TSComponentInfo(
                    name=name,
                    lineno=lineno,
                    end_lineno=lineno + component_content.count('\n'),
                    is_functional=True,
                    is_arrow_function=is_arrow,
                    uses_hooks=hooks,
                )
                
                components.append(component_info)
        
        return components
    
    def _extract_hooks(self, content: str) -> Set[str]:
        """Extract all hooks used in the file."""
        return self._find_hooks_in_content(content)
    
    def _find_hooks_in_content(self, content: str) -> List[str]:
        """Find hook usage in content."""
        hooks = set()
        
        for match in self.HOOK_PATTERN.finditer(content):
            hook_name = match.group(1)
            if hook_name in self.REACT_HOOKS or hook_name.startswith('use'):
                hooks.add(hook_name)
        
        return list(hooks)
    
    def _extract_exports(self, content: str) -> List[str]:
        """Extract exported names."""
        exports = []
        
        # Direct exports
        for match in self.EXPORT_PATTERN.finditer(content):
            exports.append(match.group(1))
        
        # Named exports
        for match in self.NAMED_EXPORT_PATTERN.finditer(content):
            names = match.group(1)
            for name in names.split(','):
                name = name.strip().split(' as ')[0].strip()
                if name:
                    exports.append(name)
        
        return exports
    
    def categorize_imports(self, imports: List[TSImportInfo]) -> Dict[str, List[TSImportInfo]]:
        """
        Categorize imports into react, third-party, and local.
        
        Args:
            imports: List of TSImportInfo objects
            
        Returns:
            Dict with 'react', 'third_party', and 'local' keys
        """
        categorized = {
            'react': [],
            'third_party': [],
            'local': [],
        }
        
        for imp in imports:
            module = imp.module
            
            if module.startswith('react') or module == 'react':
                categorized['react'].append(imp)
            elif module.startswith('.') or module.startswith('@/') or module.startswith('~/'):
                categorized['local'].append(imp)
            elif module.startswith('@'):
                # Scoped packages
                categorized['third_party'].append(imp)
            else:
                categorized['third_party'].append(imp)
        
        return categorized
    
    def get_summary(self, module_info: TSModuleInfo) -> Dict[str, Any]:
        """
        Get a summary of the module analysis.
        
        Returns a dictionary suitable for JSON serialization.
        """
        import_categories = self.categorize_imports(module_info.imports)
        
        return {
            'path': module_info.path,
            'name': module_info.name,
            'lines_of_code': module_info.lines_of_code,
            'is_tsx': module_info.is_tsx,
            'is_jsx': module_info.is_jsx,
            'imports': {
                'total': len(module_info.imports),
                'react': len(import_categories['react']),
                'third_party': len(import_categories['third_party']),
                'local': len(import_categories['local']),
            },
            'components': {
                'total': len(module_info.components),
                'names': [c.name for c in module_info.components],
            },
            'interfaces': {
                'total': len(module_info.interfaces),
                'names': [i.name for i in module_info.interfaces],
            },
            'types': {
                'total': len(module_info.types),
                'names': [t.name for t in module_info.types],
            },
            'functions': {
                'total': len(module_info.functions),
                'async': sum(1 for f in module_info.functions if f.is_async),
            },
            'exports': module_info.exports,
            'hooks_used': list(module_info.hooks_used),
        }
