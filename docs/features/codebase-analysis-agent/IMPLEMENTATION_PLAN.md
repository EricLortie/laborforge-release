# Codebase Analysis System v2.0 - Implementation Plan

**Status**: 📋 Planning  
**Target Version**: v2.0.0  
**Estimated Effort**: 16-20 hours  
**Start Date**: TBD  
**Target Completion**: TBD

---

## Overview

Complete rebuild of the codebase analysis system with proper architecture understanding, .gitignore compliance, AST-based analysis, and sequential daily execution.

**Replaces**: Basic v1.0 implementation (`modules/tools/code_analysis_tools.py`)

---

## Implementation Phases

### Phase 1: Core Analysis Engines (6-8 hours)

#### 1.1 Gitignore-Aware File Scanner
**File**: `modules/analysis/file_scanner.py`

**Dependencies**:
```bash
pip install pathspec
```

**Implementation**:
```python
import pathspec
from pathlib import Path
from typing import Iterator, List

class GitignoreAwareFileScanner:
    """Scan files while respecting .gitignore"""
    
    def __init__(self, root_path: Path):
        self.root = root_path
        self.spec = self._load_gitignore()
    
    def _load_gitignore(self) -> pathspec.PathSpec:
        """Load and parse .gitignore"""
        gitignore_path = self.root / '.gitignore'
        if gitignore_path.exists():
            patterns = gitignore_path.read_text().splitlines()
            return pathspec.PathSpec.from_lines('gitwildmatch', patterns)
        return pathspec.PathSpec.from_lines('gitwildmatch', [])
    
    def scan(self, include_patterns: List[str] = None) -> Iterator[Path]:
        """
        Yield files matching patterns, excluding gitignored.
        
        Args:
            include_patterns: e.g., ['*.py', '*.ts', '*.tsx']
        """
        if not include_patterns:
            include_patterns = ['*']
        
        for path in self.root.rglob('*'):
            if path.is_file():
                rel_path = path.relative_to(self.root)
                
                # Skip if gitignored
                if self.spec.match_file(str(rel_path)):
                    continue
                
                # Check if matches include patterns
                if any(path.match(pattern) for pattern in include_patterns):
                    yield path
```

**Tests**:
- Verify `node_modules/` excluded
- Verify `__pycache__/` excluded
- Verify `*.log` excluded
- Verify included patterns work correctly

---

#### 1.2 Python AST Analyzer
**File**: `modules/analysis/python_analyzer.py`

**Dependencies**:
```bash
pip install radon vulture
```

**Implementation**:
```python
import ast
from typing import Dict, Any, List
from pathlib import Path
from radon.complexity import cc_visit
from radon.metrics import mi_visit

class PythonASTAnalyzer:
    """Deep Python code analysis via AST"""
    
    def analyze_file(self, file_path: Path) -> Dict[str, Any]:
        """Analyze a single Python file"""
        try:
            content = file_path.read_text(encoding='utf-8')
            tree = ast.parse(content, filename=str(file_path))
            
            return {
                "file_path": str(file_path),
                "lines_of_code": len(content.splitlines()),
                "imports": self._extract_imports(tree),
                "functions": self._analyze_functions(tree),
                "classes": self._analyze_classes(tree),
                "decorators": self._find_decorators(tree),
                "complexity": self._calculate_complexity(content),
                "maintainability": self._calculate_maintainability(content),
                "type_hints_coverage": self._check_type_hints(tree),
                "docstring_coverage": self._check_docstrings(tree)
            }
        except Exception as e:
            return {"error": str(e), "file_path": str(file_path)}
    
    def _extract_imports(self, tree: ast.AST) -> List[Dict[str, str]]:
        """Extract all import statements"""
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append({
                        "type": "import",
                        "module": alias.name,
                        "alias": alias.asname
                    })
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    imports.append({
                        "type": "from_import",
                        "module": node.module,
                        "name": alias.name,
                        "alias": alias.asname
                    })
        return imports
    
    def _analyze_functions(self, tree: ast.AST) -> List[Dict[str, Any]]:
        """Analyze all function definitions"""
        functions = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                functions.append({
                    "name": node.name,
                    "is_async": isinstance(node, ast.AsyncFunctionDef),
                    "args_count": len(node.args.args),
                    "decorators": [self._get_decorator_name(d) for d in node.decorator_list],
                    "has_docstring": ast.get_docstring(node) is not None,
                    "has_type_hints": self._has_type_hints(node),
                    "returns_type": self._get_return_type(node)
                })
        return functions
    
    def _analyze_classes(self, tree: ast.AST) -> List[Dict[str, Any]]:
        """Analyze all class definitions"""
        classes = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = [self._get_base_name(base) for base in node.bases]
                methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                
                classes.append({
                    "name": node.name,
                    "bases": bases,
                    "methods_count": len(methods),
                    "decorators": [self._get_decorator_name(d) for d in node.decorator_list],
                    "has_docstring": ast.get_docstring(node) is not None
                })
        return classes
    
    def _find_decorators(self, tree: ast.AST) -> Dict[str, int]:
        """Count decorator usage"""
        decorators = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for decorator in node.decorator_list:
                    name = self._get_decorator_name(decorator)
                    decorators[name] = decorators.get(name, 0) + 1
        return decorators
    
    def _calculate_complexity(self, content: str) -> Dict[str, Any]:
        """Calculate cyclomatic complexity using radon"""
        try:
            complexity_results = cc_visit(content)
            return {
                "average": sum(c.complexity for c in complexity_results) / len(complexity_results) if complexity_results else 0,
                "max": max((c.complexity for c in complexity_results), default=0),
                "high_complexity_functions": [
                    {"name": c.name, "complexity": c.complexity}
                    for c in complexity_results if c.complexity > 10
                ]
            }
        except:
            return {"error": "Could not calculate complexity"}
    
    def _calculate_maintainability(self, content: str) -> float:
        """Calculate maintainability index using radon"""
        try:
            mi_result = mi_visit(content, multi=True)
            return mi_result if mi_result else 0.0
        except:
            return 0.0
    
    # Helper methods
    def _get_decorator_name(self, decorator: ast.expr) -> str:
        if isinstance(decorator, ast.Name):
            return decorator.id
        elif isinstance(decorator, ast.Call):
            return self._get_decorator_name(decorator.func)
        elif isinstance(decorator, ast.Attribute):
            return decorator.attr
        return "unknown"
    
    def _get_base_name(self, base: ast.expr) -> str:
        if isinstance(base, ast.Name):
            return base.id
        elif isinstance(base, ast.Attribute):
            return base.attr
        return "unknown"
    
    def _has_type_hints(self, node: ast.FunctionDef) -> bool:
        has_args_hints = any(arg.annotation for arg in node.args.args)
        has_return_hint = node.returns is not None
        return has_args_hints or has_return_hint
    
    def _get_return_type(self, node: ast.FunctionDef) -> str:
        if node.returns:
            return ast.unparse(node.returns)
        return None
    
    def _check_type_hints(self, tree: ast.AST) -> Dict[str, Any]:
        """Check type hint coverage"""
        functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        if not functions:
            return {"coverage": 0, "total": 0, "with_hints": 0}
        
        with_hints = sum(1 for f in functions if self._has_type_hints(f))
        return {
            "coverage": (with_hints / len(functions)) * 100,
            "total": len(functions),
            "with_hints": with_hints
        }
    
    def _check_docstrings(self, tree: ast.AST) -> Dict[str, Any]:
        """Check docstring coverage"""
        definitions = [
            n for n in ast.walk(tree) 
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        ]
        if not definitions:
            return {"coverage": 0, "total": 0, "with_docstrings": 0}
        
        with_docstrings = sum(1 for d in definitions if ast.get_docstring(d))
        return {
            "coverage": (with_docstrings / len(definitions)) * 100,
            "total": len(definitions),
            "with_docstrings": with_docstrings
        }
```

**Tests**:
- Parse sample Python file with all features
- Verify decorator detection (@tool, @router, etc.)
- Verify complexity calculation
- Verify import extraction

---

#### 1.3 LaborForge Architecture Detector
**File**: `modules/analysis/laborforge_detector.py`

**Implementation**:
```python
from pathlib import Path
from typing import Dict, Any, List
import yaml
from sqlalchemy.orm import Session
from modules.models import Agent, ToolRegistry, FileStorageProvider
from modules.analysis.python_analyzer import PythonASTAnalyzer

class LaborForgeArchitectureDetector:
    """Detect LaborForge-specific architectural components"""
    
    def __init__(self, db: Session, root_path: Path):
        self.db = db
        self.root = root_path
        self.python_analyzer = PythonASTAnalyzer()
    
    def detect_all(self) -> Dict[str, Any]:
        """Run all detectors"""
        return {
            "agents": self.detect_agents(),
            "providers": self.detect_providers(),
            "tools": self.detect_tools(),
            "mcp_servers": self.detect_mcp_servers(),
            "ecosystems": self.detect_ecosystems(),
            "api_endpoints": self.detect_api_endpoints(),
            "database_models": self.detect_database_models()
        }
    
    def detect_agents(self) -> Dict[str, Any]:
        """Detect agent configurations from DB and YAML"""
        agents_from_db = self.db.query(Agent).all()
        
        # Group by ecosystem
        by_ecosystem = {}
        for agent in agents_from_db:
            eco_slug = agent.ecosystem.slug if agent.ecosystem else "unknown"
            if eco_slug not in by_ecosystem:
                by_ecosystem[eco_slug] = []
            by_ecosystem[eco_slug].append({
                "id": agent.id,
                "name": agent.name,
                "slug": agent.slug,
                "provider": agent.provider,
                "tools_count": len(agent.enabled_tools) if hasattr(agent, 'enabled_tools') else 0
            })
        
        # Detect issues
        issues = []
        for agent in agents_from_db:
            if not agent.enabled_tools or len(agent.enabled_tools) == 0:
                issues.append(f"Agent '{agent.name}' (ID: {agent.id}) has no tools configured")
        
        return {
            "total": len(agents_from_db),
            "by_ecosystem": by_ecosystem,
            "issues": issues
        }
    
    def detect_providers(self) -> Dict[str, Any]:
        """Detect provider implementations"""
        providers_path = self.root / "modules" / "providers"
        provider_files = list(providers_path.glob("*.py"))
        
        providers = []
        for file in provider_files:
            if file.name.startswith('_'):
                continue
            
            analysis = self.python_analyzer.analyze_file(file)
            
            # Check if inherits from BaseProvider
            for cls in analysis.get('classes', []):
                if 'BaseProvider' in cls.get('bases', []):
                    providers.append({
                        "name": file.stem,
                        "class": cls['name'],
                        "file": str(file.relative_to(self.root))
                    })
        
        # Check usage from DB
        agent_providers = {}
        for agent in self.db.query(Agent).all():
            provider = agent.provider
            agent_providers[provider] = agent_providers.get(provider, 0) + 1
        
        return {
            "total": len(providers),
            "implementations": providers,
            "usage_count": agent_providers,
            "underutilized": [
                p for p, count in agent_providers.items() if count < 2
            ]
        }
    
    def detect_tools(self) -> Dict[str, Any]:
        """Detect tool definitions vs implementations"""
        # Get registered tools from DB
        registered = self.db.query(ToolRegistry).all()
        
        # Find @tool decorators in code
        tools_path = self.root / "modules" / "tools"
        implemented = []
        
        for file in tools_path.glob("*.py"):
            analysis = self.python_analyzer.analyze_file(file)
            for func in analysis.get('functions', []):
                if 'tool' in func.get('decorators', []):
                    implemented.append({
                        "name": func['name'],
                        "file": str(file.relative_to(self.root))
                    })
        
        implemented_names = {t['name'] for t in implemented}
        registered_ids = {t.tool_id for t in registered}
        
        return {
            "registered": len(registered),
            "implemented": len(implemented),
            "missing_implementations": [
                t.tool_id for t in registered 
                if t.tool_id not in implemented_names
            ],
            "unregistered_implementations": [
                t['name'] for t in implemented
                if t['name'] not in registered_ids
            ]
        }
    
    def detect_mcp_servers(self) -> Dict[str, Any]:
        """Detect MCP server definitions and instances"""
        from modules.models import MCPServerDefinition, MCPServerInstance
        
        definitions = self.db.query(MCPServerDefinition).all()
        instances = self.db.query(MCPServerInstance).all()
        
        return {
            "definitions": [{
                "name": d.name,
                "scope": d.scope,
                "is_internal": d.is_internal
            } for d in definitions],
            "instances": [{
                "name": i.instance_name,
                "status": i.status,
                "definition": i.definition.name
            } for i in instances],
            "total_definitions": len(definitions),
            "total_instances": len(instances)
        }
    
    def detect_ecosystems(self) -> Dict[str, Any]:
        """Detect ecosystem configurations"""
        from modules.models import Ecosystem
        
        ecosystems = self.db.query(Ecosystem).all()
        
        return {
            "total": len(ecosystems),
            "ecosystems": [{
                "id": e.id,
                "name": e.name,
                "slug": e.slug,
                "is_active": e.is_active
            } for e in ecosystems]
        }
    
    def detect_api_endpoints(self) -> Dict[str, Any]:
        """Detect FastAPI endpoints"""
        api_path = self.root / "modules" / "api"
        endpoints = []
        
        for file in api_path.glob("*.py"):
            analysis = self.python_analyzer.analyze_file(file)
            
            # Find @router decorators
            for func in analysis.get('functions', []):
                decorators = func.get('decorators', [])
                for dec in decorators:
                    if 'get' in dec or 'post' in dec or 'put' in dec or 'delete' in dec:
                        endpoints.append({
                            "function": func['name'],
                            "method": dec.split('.')[1] if '.' in dec else dec,
                            "file": file.stem
                        })
        
        return {
            "total": len(endpoints),
            "by_method": self._count_by_method(endpoints),
            "endpoints": endpoints[:20]  # Limit output
        }
    
    def detect_database_models(self) -> Dict[str, Any]:
        """Detect SQLAlchemy models"""
        models_file = self.root / "modules" / "models.py"
        analysis = self.python_analyzer.analyze_file(models_file)
        
        models = [
            cls for cls in analysis.get('classes', [])
            if 'Base' in cls.get('bases', [])
        ]
        
        return {
            "total": len(models),
            "models": [m['name'] for m in models]
        }
    
    def _count_by_method(self, endpoints: List[Dict]) -> Dict[str, int]:
        counts = {}
        for ep in endpoints:
            method = ep['method']
            counts[method] = counts.get(method, 0) + 1
        return counts
```

**Tests**:
- Verify agent detection from DB
- Verify provider inheritance detection
- Verify tool @decorator detection
- Verify MCP server detection

---

### Phase 2: Sequential Orchestration (4-6 hours)

#### 2.1 Analysis Sequence Coordinator
**File**: `modules/analysis/sequence_coordinator.py`

```python
import asyncio
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional
import uuid
from sqlalchemy.orm import Session

class AnalysisSequenceCoordinator:
    """Coordinate multi-phase analysis sequence"""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.sequence_id = str(uuid.uuid4())
        self.analysis_file = None
        self.root_path = Path.cwd()
    
    async def start_sequence(self) -> Dict[str, Any]:
        """Phase 1: Initialize and structure analysis"""
        self.analysis_file = Path(f"/tmp/analysis_{self.sequence_id}.md")
        
        await self._write_header()
        
        # Phase 1: Structure analysis
        from modules.analysis.file_scanner import GitignoreAwareFileScanner
        
        scanner = GitignoreAwareFileScanner(self.root_path)
        python_files = list(scanner.scan(['*.py']))
        ts_files = list(scanner.scan(['*.ts', '*.tsx']))
        md_files = list(scanner.scan(['*.md']))
        
        results = {
            "phase": "Structure Analysis",
            "total_python": len(python_files),
            "total_typescript": len(ts_files),
            "total_markdown": len(md_files)
        }
        
        await self._append_section("Phase 1: Structure Analysis", results)
        
        return {
            "sequence_id": self.sequence_id,
            "file_path": str(self.analysis_file),
            "phase": 1,
            "status": "completed"
        }
    
    async def run_python_analysis(self) -> Dict[str, Any]:
        """Phase 2: Python AST analysis"""
        from modules.analysis.python_analyzer import PythonASTAnalyzer
        from modules.analysis.file_scanner import GitignoreAwareFileScanner
        
        scanner = GitignoreAwareFileScanner(self.root_path)
        analyzer = PythonASTAnalyzer()
        
        python_files = list(scanner.scan(['*.py']))
        
        all_imports = []
        all_functions = []
        all_decorators = {}
        complexity_sum = 0
        
        for file in python_files:
            analysis = analyzer.analyze_file(file)
            if 'error' in analysis:
                continue
            
            all_imports.extend(analysis.get('imports', []))
            all_functions.extend(analysis.get('functions', []))
            
            for dec, count in analysis.get('decorators', {}).items():
                all_decorators[dec] = all_decorators.get(dec, 0) + count
            
            complexity_sum += analysis.get('complexity', {}).get('average', 0)
        
        results = {
            "phase": "Python Code Analysis",
            "total_functions": len(all_functions),
            "total_imports": len(all_imports),
            "decorators": all_decorators,
            "avg_complexity": complexity_sum / len(python_files) if python_files else 0
        }
        
        await self._append_section("Phase 2: Python Analysis", results)
        
        return {"phase": 2, "status": "completed"}
    
    async def run_laborforge_detection(self) -> Dict[str, Any]:
        """Phase 4: LaborForge architecture detection"""
        from modules.analysis.laborforge_detector import LaborForgeArchitectureDetector
        
        detector = LaborForgeArchitectureDetector(self.db, self.root_path)
        results = detector.detect_all()
        
        await self._append_section("Phase 4: LaborForge Architecture", results)
        
        return {"phase": 4, "status": "completed"}
    
    async def finalize_and_upload(self) -> Dict[str, Any]:
        """Phase 6: Synthesis and upload to storage"""
        from modules.services.file_storage_service import FileStorageService
        
        # Add synthesis section
        await self._append_section("Phase 6: Synthesis", {
            "status": "Analysis complete",
            "sequence_id": self.sequence_id,
            "timestamp": datetime.utcnow().isoformat()
        })
        
        # Upload to file storage
        storage_service = FileStorageService(self.db, self.ecosystem_id)
        
        with open(self.analysis_file, 'rb') as f:
            result = await storage_service.upload_file(
                file_data=f,
                filename=f"codebase_analysis_{datetime.now().strftime('%Y%m%d')}.md",
                content_type="text/markdown",
                metadata={
                    "type": "codebase_analysis",
                    "sequence_id": self.sequence_id
                },
                agent_id=1,  # Admin Agent
                user_id=1
            )
        
        # Cleanup temp file
        self.analysis_file.unlink()
        
        return {
            "phase": 6,
            "status": "completed",
            "upload_result": result
        }
    
    async def _write_header(self):
        """Write markdown header"""
        header = f"""# LaborForge Codebase Analysis
**Date**: {datetime.now().strftime('%Y-%m-%d')}  
**Sequence ID**: {self.sequence_id}  
**Analyst**: Admin Agent

---

"""
        async with aiofiles.open(self.analysis_file, 'w') as f:
            await f.write(header)
    
    async def _append_section(self, title: str, content: Dict[str, Any]):
        """Append section to analysis file"""
        import json
        
        section = f"\n## {title}\n\n```json\n{json.dumps(content, indent=2)}\n```\n\n"
        
        async with aiofiles.open(self.analysis_file, 'a') as f:
            await f.write(section)
```

---

### Phase 3: Task Scheduling (2-3 hours)

**File**: `modules/seed_complete_database.py` (modifications)

Add 6 scheduled tasks:

```python
def seed_analysis_sequence_tasks(db: Session):
    """Seed the 6-phase analysis sequence"""
    from modules.models import Task
    from datetime import datetime, timezone
    import uuid
    
    admin_agent = db.query(Agent).filter(Agent.slug == "admin-agent").first()
    if not admin_agent:
        logger.error("Admin Agent not found")
        return
    
    tasks_config = [
        {
            "hour": 6,
            "phase": 1,
            "description": "Codebase Analysis Phase 1: Structure",
            "message": "Initialize today's codebase analysis sequence. Perform Phase 1: Structure Analysis using GitignoreAwareFileScanner."
        },
        {
            "hour": 9,
            "phase": 2,
            "description": "Codebase Analysis Phase 2: Python AST",
            "message": "Perform Phase 2: Python Code Analysis using AST parsing. Analyze all Python files for imports, functions, complexity."
        },
        {
            "hour": 12,
            "phase": 3,
            "description": "Codebase Analysis Phase 3: Frontend",
            "message": "Perform Phase 3: TypeScript/React Analysis. Analyze frontend code structure and component organization."
        },
        {
            "hour": 15,
            "phase": 4,
            "description": "Codebase Analysis Phase 4: LaborForge Architecture",
            "message": "Perform Phase 4: LaborForge Architecture Detection. Identify agents, providers, tools, MCP servers."
        },
        {
            "hour": 18,
            "phase": 5,
            "description": "Codebase Analysis Phase 5: Quality Metrics",
            "message": "Perform Phase 5: Quality and Health Metrics. Calculate complexity, maintainability, test coverage."
        },
        {
            "hour": 21,
            "phase": 6,
            "description": "Codebase Analysis Phase 6: Synthesis & Upload",
            "message": "Perform Phase 6: Synthesis and Recommendations. Finalize analysis, upload to file storage for vectorization."
        }
    ]
    
    for task_config in tasks_config:
        task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=admin_agent.ecosystem_id,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description=task_config["description"],
            input_data={
                "agent_id": admin_agent.id,
                "message": task_config["message"]
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            schedule=f"0 {task_config['hour']} * * *",
            priority="low",
            task_type="system",
            task_category="analysis",
            target_agent_id=admin_agent.id,
            function_name="execute_agent_task",
            function_params={
                "agent_id": admin_agent.id,
                "task_type": f"analysis_phase_{task_config['phase']}"
            },
            cron_expression=f"0 {task_config['hour']} * * *",
            timezone="UTC",
            max_retries=2,
            execution_timeout=3600
        )
        
        db.add(task)
    
    db.commit()
    logger.info("✅ Created 6-phase analysis sequence tasks")
```

---

### Phase 4: Agent Integration (3-4 hours)

**File**: `modules/tools/codebase_analysis_tools_v2.py`

Replace existing tools with proper implementations that use the new analyzers.

```python
from langchain.tools import tool
from modules.analysis.sequence_coordinator import AnalysisSequenceCoordinator
from modules.database import SessionLocal

@tool
async def start_codebase_analysis_sequence(ecosystem_id: int = 1) -> Dict[str, Any]:
    """
    Start a new codebase analysis sequence.
    This initializes the analysis and performs Phase 1 (Structure Analysis).
    
    Returns:
        Sequence ID and file path for the analysis
    """
    db = SessionLocal()
    try:
        coordinator = AnalysisSequenceCoordinator(db, ecosystem_id)
        result = await coordinator.start_sequence()
        return result
    finally:
        db.close()

@tool
async def run_python_analysis_phase(sequence_id: str, ecosystem_id: int = 1) -> Dict[str, Any]:
    """
    Run Phase 2: Python AST Analysis.
    Appends results to the sequence's analysis file.
    """
    db = SessionLocal()
    try:
        coordinator = AnalysisSequenceCoordinator(db, ecosystem_id)
        coordinator.sequence_id = sequence_id
        result = await coordinator.run_python_analysis()
        return result
    finally:
        db.close()

# ... similar tools for phases 3-6
```

---

## Testing Strategy

### Unit Tests
- Test each analyzer independently
- Test .gitignore parsing
- Test AST extraction
- Test LaborForge detector

### Integration Tests
- Test full sequence execution
- Test file storage upload
- Test vectorization trigger
- Test agent can read results

### Validation Tests
- Verify .gitignore exclusions work
- Verify no false positives in architecture detection
- Verify analysis file is valid markdown
- Verify searchability after vectorization

---

## Dependencies

```bash
# Add to requirements.txt
pathspec==0.11.2         # .gitignore parsing
radon==6.0.1            # Code complexity metrics
vulture==2.10           # Dead code detection
aiofiles==23.2.1        # Async file operations
```

---

## Rollout Plan

1. **Development**: Implement in feature branch
2. **Testing**: Comprehensive test suite
3. **Documentation**: Update all docs
4. **Staging**: Test on copy of production data
5. **Production**: Deploy with monitoring
6. **Validation**: Verify first analysis completes successfully

---

## Success Criteria

- [ ] .gitignore respected (no node_modules, __pycache__ scanned)
- [ ] Python AST analysis accurate
- [ ] LaborForge components correctly detected
- [ ] Sequential tasks execute on schedule
- [ ] Analysis file uploads to storage
- [ ] Vectorization triggered automatically
- [ ] Admin Agent can search past analyses
- [ ] Reports are actionable and accurate

---

**Next Steps**: Begin Phase 1 implementation after documentation review and approval.



