"""
Gitignore-Aware File Scanner

Scans the codebase while respecting .gitignore patterns to avoid
analyzing generated files, dependencies, and other noise.

Uses pathspec library for accurate gitignore pattern matching.
"""

import logging
from pathlib import Path
from typing import Iterator, List, Optional, Set, Dict, Any
from dataclasses import dataclass, field
from datetime import datetime

logger = logging.getLogger(__name__)

# Try to import pathspec, fall back to basic pattern matching if unavailable
try:
    import pathspec
    HAS_PATHSPEC = True
except ImportError:
    HAS_PATHSPEC = False
    logger.warning("pathspec not installed. Using basic pattern matching.")


@dataclass
class ScanResult:
    """Result of a file scan operation."""
    total_files: int = 0
    python_files: int = 0
    typescript_files: int = 0
    javascript_files: int = 0
    markdown_files: int = 0
    yaml_files: int = 0
    other_files: int = 0
    ignored_files: int = 0
    scan_time_seconds: float = 0.0
    files_by_extension: Dict[str, int] = field(default_factory=dict)
    directories_scanned: int = 0


class GitignoreAwareFileScanner:
    """
    Scan files while respecting .gitignore patterns.
    
    This scanner loads .gitignore from the project root and filters
    out any files that would be ignored by git. It also excludes
    common non-source directories like node_modules, __pycache__, etc.
    """
    
    # Always exclude these directories regardless of .gitignore
    ALWAYS_EXCLUDE_DIRS = {
        '__pycache__',
        '.git',
        '.github',
        'node_modules',
        '.venv',
        'venv',
        '.env',
        'dist',
        'build',
        '.next',
        '.nuxt',
        'coverage',
        '.pytest_cache',
        '.mypy_cache',
        '.ruff_cache',
        '.tox',
        'htmlcov',
        '.eggs',
        '*.egg-info',
        '.idea',
        '.vscode',
    }
    
    # Always exclude these file patterns
    ALWAYS_EXCLUDE_FILES = {
        '*.pyc',
        '*.pyo',
        '*.so',
        '*.dylib',
        '*.dll',
        '*.exe',
        '*.log',
        '*.lock',
        'package-lock.json',
        'yarn.lock',
        'pnpm-lock.yaml',
        '*.min.js',
        '*.min.css',
        '*.map',
        '.DS_Store',
        'Thumbs.db',
    }

    def __init__(self, root_path: Path, additional_excludes: Optional[List[str]] = None):
        """
        Initialize the file scanner.
        
        Args:
            root_path: Root directory to scan
            additional_excludes: Additional patterns to exclude
        """
        self.root = Path(root_path).resolve()
        self.additional_excludes = additional_excludes or []
        self.spec = self._load_gitignore()
        
    def _load_gitignore(self) -> Optional[Any]:
        """Load and parse .gitignore file."""
        if not HAS_PATHSPEC:
            return None
            
        patterns = []
        
        # Add always-excluded patterns
        patterns.extend(self.ALWAYS_EXCLUDE_DIRS)
        patterns.extend(self.ALWAYS_EXCLUDE_FILES)
        patterns.extend(self.additional_excludes)
        
        # Load .gitignore if it exists
        gitignore_path = self.root / '.gitignore'
        if gitignore_path.exists():
            try:
                content = gitignore_path.read_text(encoding='utf-8')
                for line in content.splitlines():
                    line = line.strip()
                    # Skip empty lines and comments
                    if line and not line.startswith('#'):
                        patterns.append(line)
            except Exception as e:
                logger.warning(f"Failed to read .gitignore: {e}")
        
        return pathspec.PathSpec.from_lines('gitwildmatch', patterns)
    
    def _should_exclude_basic(self, rel_path: str) -> bool:
        """Basic exclusion check when pathspec is not available."""
        path_parts = Path(rel_path).parts
        
        # Check directory exclusions
        for part in path_parts:
            if part in self.ALWAYS_EXCLUDE_DIRS:
                return True
            # Check wildcard patterns
            for pattern in self.ALWAYS_EXCLUDE_DIRS:
                if '*' in pattern and Path(part).match(pattern):
                    return True
        
        # Check file exclusions
        filename = Path(rel_path).name
        for pattern in self.ALWAYS_EXCLUDE_FILES:
            if '*' in pattern:
                if Path(filename).match(pattern):
                    return True
            elif filename == pattern:
                return True
                
        return False
    
    def is_excluded(self, path: Path) -> bool:
        """Check if a path should be excluded."""
        try:
            rel_path = path.relative_to(self.root)
        except ValueError:
            return True  # Path is outside root
            
        rel_path_str = str(rel_path)
        
        if HAS_PATHSPEC and self.spec:
            return self.spec.match_file(rel_path_str)
        else:
            return self._should_exclude_basic(rel_path_str)
    
    def scan(self, include_patterns: Optional[List[str]] = None, 
             start_path: Optional[Path] = None) -> Iterator[Path]:
        """
        Yield files matching patterns, excluding gitignored files.
        
        Args:
            include_patterns: Glob patterns to include (e.g., ['*.py', '*.ts'])
                            If None, includes all files.
            start_path: Starting directory for scan (default: root).
                       Use this for targeted scanning of subdirectories.
        
        Yields:
            Path objects for matching files
        """
        if not include_patterns:
            include_patterns = ['*']
        
        # Use start_path if provided, otherwise scan from root
        scan_root = Path(start_path) if start_path else self.root
        
        # Ensure start_path is within root
        if start_path:
            try:
                scan_root.relative_to(self.root)
            except ValueError:
                # start_path might be relative, try resolving it
                if not scan_root.is_absolute():
                    scan_root = self.root / scan_root
        
        if not scan_root.exists():
            return  # Nothing to scan
        
        for path in scan_root.rglob('*'):
            if not path.is_file():
                continue
                
            # Check exclusion first
            if self.is_excluded(path):
                continue
            
            # Check if matches any include pattern
            matches = False
            for pattern in include_patterns:
                if path.match(pattern):
                    matches = True
                    break
            
            if matches:
                yield path
    
    def scan_python(self, start_path: Optional[Path] = None) -> Iterator[Path]:
        """Scan for Python files only."""
        return self.scan(['*.py'], start_path=start_path)
    
    def scan_typescript(self, start_path: Optional[Path] = None) -> Iterator[Path]:
        """Scan for TypeScript files only."""
        return self.scan(['*.ts', '*.tsx'], start_path=start_path)
    
    def scan_javascript(self) -> Iterator[Path]:
        """Scan for JavaScript files only."""
        return self.scan(['*.js', '*.jsx'])
    
    def scan_frontend(self) -> Iterator[Path]:
        """Scan for all frontend files (TS, TSX, JS, JSX)."""
        return self.scan(['*.ts', '*.tsx', '*.js', '*.jsx'])
    
    def scan_markdown(self) -> Iterator[Path]:
        """Scan for Markdown files only."""
        return self.scan(['*.md'])
    
    def scan_yaml(self) -> Iterator[Path]:
        """Scan for YAML files only."""
        return self.scan(['*.yaml', '*.yml'])
    
    def get_scan_summary(self, progress_callback: Optional[callable] = None) -> ScanResult:
        """
        Get a summary of the scan results.
        
        Args:
            progress_callback: Optional callback function(files_found: int) for progress updates
        """
        import time
        start_time = time.time()
        
        result = ScanResult()
        files_by_ext: Dict[str, int] = {}
        dirs_seen: Set[str] = set()
        
        for path in self.scan():
            result.total_files += 1
            
            ext = path.suffix.lower()
            files_by_ext[ext] = files_by_ext.get(ext, 0) + 1
            
            # Track parent directory
            dirs_seen.add(str(path.parent))
            
            # Categorize by type
            if ext == '.py':
                result.python_files += 1
            elif ext in ('.ts', '.tsx'):
                result.typescript_files += 1
            elif ext in ('.js', '.jsx'):
                result.javascript_files += 1
            elif ext == '.md':
                result.markdown_files += 1
            elif ext in ('.yaml', '.yml'):
                result.yaml_files += 1
            else:
                result.other_files += 1
            
            # Progress callback for streaming updates
            if progress_callback and result.total_files % 100 == 0:
                progress_callback(result.total_files)
        
        result.files_by_extension = files_by_ext
        result.directories_scanned = len(dirs_seen)
        result.scan_time_seconds = time.time() - start_time
        
        return result
    
    def get_module_structure(self) -> Dict[str, Any]:
        """
        Get the module structure of the codebase.
        
        Returns a tree-like structure of directories and their contents.
        """
        structure: Dict[str, Any] = {
            'name': self.root.name,
            'path': str(self.root),
            'type': 'directory',
            'children': {}
        }
        
        for path in self.scan():
            rel_path = path.relative_to(self.root)
            parts = rel_path.parts
            
            current = structure['children']
            for i, part in enumerate(parts[:-1]):  # Directories
                if part not in current:
                    current[part] = {
                        'name': part,
                        'type': 'directory',
                        'children': {}
                    }
                current = current[part]['children']
            
            # File entry
            filename = parts[-1]
            current[filename] = {
                'name': filename,
                'type': 'file',
                'extension': path.suffix,
                'size': path.stat().st_size if path.exists() else 0
            }
        
        return structure
