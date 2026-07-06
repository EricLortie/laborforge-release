# Codebase Analysis System v2.0 - CORRECTED Architecture

**Date**: October 3, 2025  
**Status**: 🚧 Corrected Design - Aligned with LaborForge Patterns  
**Version**: v2.0.1 (Corrected)

---

## ⚠️ CRITICAL CORRECTION

The initial v2.0 architecture documentation had a fundamental misunderstanding of how LaborForge agents work. This document provides the **CORRECTED** architecture that aligns with the actual UnifiedAgent + LangGraph pattern.

---

## How LaborForge Agents Actually Work

### Current Pattern (from `unified_agent.py`)

```python
class UnifiedAgent:
    def create_graph(self) -> StateGraph:
        graph = StateGraph(AgentState)
        
        # Nodes
        graph.add_node("agent", self._agent_node)  # LLM call
        graph.add_node("tools", tools_node)        # Tool execution
        
        # Conditional edges
        graph.add_conditional_edges(
            "agent",
            self._should_continue,
            {"continue": "tools", "end": END}
        )
        graph.add_edge("tools", "agent")
        
        return graph
    
    def run(self, message: str):
        # Agent receives message, decides what tools to call
        # Tools execute, results return to agent
        # Agent synthesizes and responds
```

**Key Insight**: **The agent DECIDES what tools to call and when**. You don't pre-program a sequence of tool calls.

---

## WRONG Approach (What I Initially Documented)

❌ **6 Scheduled Tasks** each calling different phases:
- 06:00 - Task calls `Phase 1` tool
- 09:00 - Task calls `Phase 2` tool
- 12:00 - Task calls `Phase 3` tool
- etc.

**Problem**: This is **deterministic sequencing**, not agent-driven. The agent has no autonomy or decision-making.

---

## CORRECT Approach (Aligned with LaborForge)

### Option A: **Single Task + Agent-Driven Tools** (RECOMMENDED) ✅

**How It Works**:

1. **One Scheduled Task** (weekly or daily)
2. Task sends comprehensive message to Admin Agent
3. Agent has access to **granular analysis tools**
4. Agent **decides** what to analyze, in what order, based on the message

**Message Example**:
```
"Please perform a comprehensive codebase analysis for this week. 
Use the available code analysis tools to:
1. Scan the file structure (respecting .gitignore)
2. Analyze Python code for complexity and architecture
3. Detect LaborForge components (agents, providers, tools, MCP servers)
4. Generate quality metrics
5. Create a comprehensive markdown report
6. Upload the final report to file storage for vectorization

Focus on actionable insights specific to LaborForge's architecture."
```

**Agent Flow** (LangGraph automatically manages this):
```
Admin Agent receives message
    ↓
Agent: "I need to analyze the codebase. Let me start with structure."
    ↓ [calls scan_file_structure tool]
Tools Node: Executes scan_file_structure()
    ↓ [returns result]
Agent: "Good. Now let me analyze Python code."
    ↓ [calls analyze_python_code tool]
Tools Node: Executes analyze_python_code()
    ↓ [returns result]
Agent: "Now I'll detect LaborForge components."
    ↓ [calls detect_laborforge_architecture tool]
Tools Node: Executes detect_laborforge_architecture()
    ↓ [returns result]
Agent: "Let me compile this into a report."
    ↓ [calls generate_analysis_report tool]
Tools Node: Executes generate_analysis_report()
    ↓ [returns report markdown]
Agent: "Now I'll upload it to file storage."
    ↓ [calls upload_to_file_storage tool]
Tools Node: Uploads file, triggers vectorization
    ↓ [returns upload confirmation]
Agent: "Analysis complete. Here's the summary: [...]"
    ↓ [END]
```

**The agent decides**:
- What tools to call
- In what order
- What arguments to pass
- Whether to retry on failure
- How to synthesize results

---

### Option B: **LangGraph Custom Workflow** (ADVANCED)

**Only if** you want **guaranteed** deterministic sequencing independent of the LLM's decisions.

**How It Works**:

Create a **custom LangGraph workflow** separate from `UnifiedAgent`:

```python
from langgraph.graph import StateGraph, END
from typing import TypedDict

class AnalysisState(TypedDict):
    sequence_id: str
    analysis_file: str
    phase: int
    results: Dict[str, Any]
    errors: List[str]

def create_analysis_workflow():
    workflow = StateGraph(AnalysisState)
    
    # Define nodes (each is a deterministic function)
    workflow.add_node("scan_structure", scan_structure_node)
    workflow.add_node("analyze_python", analyze_python_node)
    workflow.add_node("analyze_frontend", analyze_frontend_node)
    workflow.add_node("detect_architecture", detect_architecture_node)
    workflow.add_node("calculate_metrics", calculate_metrics_node)
    workflow.add_node("synthesize_report", synthesize_report_node)
    workflow.add_node("upload_to_storage", upload_to_storage_node)
    
    # Define edges (deterministic sequence)
    workflow.set_entry_point("scan_structure")
    workflow.add_edge("scan_structure", "analyze_python")
    workflow.add_edge("analyze_python", "analyze_frontend")
    workflow.add_edge("analyze_frontend", "detect_architecture")
    workflow.add_edge("detect_architecture", "calculate_metrics")
    workflow.add_edge("calculate_metrics", "synthesize_report")
    workflow.add_edge("synthesize_report", "upload_to_storage")
    workflow.add_edge("upload_to_storage", END)
    
    return workflow.compile()

def scan_structure_node(state: AnalysisState) -> AnalysisState:
    """Phase 1: Scan file structure"""
    from modules.analysis.file_scanner import GitignoreAwareFileScanner
    
    scanner = GitignoreAwareFileScanner(Path.cwd())
    results = {
        "python_files": len(list(scanner.scan(['*.py']))),
        "typescript_files": len(list(scanner.scan(['*.ts', '*.tsx']))),
        # ... more analysis
    }
    
    # Write to shared file
    _append_to_analysis_file(state["analysis_file"], "Phase 1", results)
    
    state["results"]["phase_1"] = results
    state["phase"] = 2
    return state

# ... similar for other nodes
```

**Pros**:
- Deterministic execution order
- Clear failure points
- Easy to track progress

**Cons**:
- No agent decision-making
- Fixed sequence (can't adapt)
- More code to maintain

---

## Recommended Implementation: Option A

### Why Agent-Driven is Better

1. **Aligns with LaborForge philosophy** - Agents make decisions
2. **Adaptive** - Agent can skip phases if needed, retry on errors
3. **Simpler** - Fewer moving parts, uses existing UnifiedAgent
4. **Contextual** - Agent can explain what it's doing and why
5. **Extensible** - Easy to add new analysis types (agent just calls new tools)

### Tools to Implement (Option A)

```python
@tool
def scan_file_structure(
    include_patterns: List[str] = ["*.py", "*.ts", "*.tsx", "*.md"],
    ecosystem_id: int = 1
) -> Dict[str, Any]:
    """
    Scan repository file structure while respecting .gitignore.
    
    Returns:
        File counts by type, directory structure, gitignore compliance
    """
    from modules.analysis.file_scanner import GitignoreAwareFileScanner
    
    scanner = GitignoreAwareFileScanner(Path.cwd())
    
    results = {
        "total_files": 0,
        "by_extension": {},
        "by_directory": {},
        "gitignore_compliant": True
    }
    
    for pattern in include_patterns:
        files = list(scanner.scan([pattern]))
        results["total_files"] += len(files)
        
        for file in files:
            ext = file.suffix or "no_extension"
            results["by_extension"][ext] = results["by_extension"].get(ext, 0) + 1
            
            top_dir = file.parts[0] if len(file.parts) > 0 else "root"
            results["by_directory"][top_dir] = results["by_directory"].get(top_dir, 0) + 1
    
    return results

@tool
def analyze_python_code(
    ecosystem_id: int = 1
) -> Dict[str, Any]:
    """
    Analyze Python codebase using AST for deep understanding.
    
    Returns:
        Imports, functions, classes, decorators, complexity metrics
    """
    from modules.analysis.python_analyzer import PythonASTAnalyzer
    from modules.analysis.file_scanner import GitignoreAwareFileScanner
    
    scanner = GitignoreAwareFileScanner(Path.cwd())
    analyzer = PythonASTAnalyzer()
    
    python_files = list(scanner.scan(['*.py']))
    
    all_results = {
        "total_files": len(python_files),
        "total_functions": 0,
        "decorators": {},
        "avg_complexity": 0,
        "high_complexity_files": []
    }
    
    for file in python_files:
        analysis = analyzer.analyze_file(file)
        if 'error' in analysis:
            continue
        
        all_results["total_functions"] += len(analysis.get('functions', []))
        
        for dec, count in analysis.get('decorators', {}).items():
            all_results["decorators"][dec] = all_results["decorators"].get(dec, 0) + count
        
        complexity = analysis.get('complexity', {})
        if complexity.get('average', 0) > 10:
            all_results["high_complexity_files"].append({
                "file": str(file),
                "complexity": complexity['average']
            })
    
    return all_results

@tool
def detect_laborforge_architecture(
    db_session: Session = None,  # Injected by tool adapter
    ecosystem_id: int = 1
) -> Dict[str, Any]:
    """
    Detect LaborForge-specific components: agents, providers, tools, MCP servers.
    
    Returns:
        Component inventory, usage statistics, detected issues
    """
    from modules.analysis.laborforge_detector import LaborForgeArchitectureDetector
    
    if not db_session:
        from modules.database import SessionLocal
        db_session = SessionLocal()
        close_after = True
    else:
        close_after = False
    
    try:
        detector = LaborForgeArchitectureDetector(db_session, Path.cwd())
        results = detector.detect_all()
        return results
    finally:
        if close_after:
            db_session.close()

@tool
def generate_analysis_report(
    structure_data: Dict[str, Any],
    python_data: Dict[str, Any],
    architecture_data: Dict[str, Any],
    ecosystem_id: int = 1
) -> str:
    """
    Generate comprehensive markdown analysis report from collected data.
    
    Args:
        structure_data: From scan_file_structure
        python_data: From analyze_python_code
        architecture_data: From detect_laborforge_architecture
    
    Returns:
        Markdown formatted report
    """
    from datetime import datetime
    
    report_lines = []
    report_lines.append(f"# LaborForge Codebase Analysis")
    report_lines.append(f"**Date**: {datetime.now().strftime('%Y-%m-%d %H:%M UTC')}")
    report_lines.append(f"**Analyzer**: Admin Agent")
    report_lines.append("\n---\n")
    
    # Structure section
    report_lines.append("## File Structure Overview")
    report_lines.append(f"- Total Files Scanned: {structure_data['total_files']}")
    report_lines.append("\n### By File Type")
    for ext, count in structure_data['by_extension'].items():
        report_lines.append(f"- `{ext}`: {count} files")
    
    # Python analysis section
    report_lines.append("\n## Python Code Analysis")
    report_lines.append(f"- Total Functions: {python_data['total_functions']}")
    report_lines.append("\n### Decorator Usage")
    for dec, count in python_data['decorators'].items():
        report_lines.append(f"- `@{dec}`: {count} occurrences")
    
    if python_data['high_complexity_files']:
        report_lines.append("\n### High Complexity Files (>10)")
        for item in python_data['high_complexity_files']:
            report_lines.append(f"- `{item['file']}`: complexity {item['complexity']}")
    
    # LaborForge architecture section
    report_lines.append("\n## LaborForge Architecture")
    
    agents_data = architecture_data.get('agents', {})
    report_lines.append(f"- Total Agents: {agents_data.get('total', 0)}")
    
    if agents_data.get('issues'):
        report_lines.append("\n### Agent Issues")
        for issue in agents_data['issues']:
            report_lines.append(f"- {issue}")
    
    providers_data = architecture_data.get('providers', {})
    report_lines.append(f"\n- Total Providers: {providers_data.get('total', 0)}")
    
    if providers_data.get('usage_count'):
        report_lines.append("\n### Provider Usage")
        for provider, count in sorted(providers_data['usage_count'].items(), 
                                     key=lambda x: x[1], reverse=True):
            report_lines.append(f"- {provider}: {count} agents")
    
    # Recommendations
    report_lines.append("\n## Recommendations")
    
    if agents_data.get('issues'):
        report_lines.append("- **HIGH PRIORITY**: Fix agents without tool configuration")
    
    if python_data['high_complexity_files']:
        report_lines.append("- **MEDIUM PRIORITY**: Refactor high-complexity files")
    
    if providers_data.get('underutilized'):
        report_lines.append(f"- **LOW PRIORITY**: Consider promoting underutilized providers: {', '.join(providers_data['underutilized'])}")
    
    return "\n".join(report_lines)

@tool
async def upload_analysis_to_storage(
    report_markdown: str,
    filename: str = None,
    ecosystem_id: int = 1
) -> Dict[str, Any]:
    """
    Upload analysis report to file storage, triggering automatic vectorization.
    
    Args:
        report_markdown: The markdown report content
        filename: Optional custom filename (defaults to codebase_analysis_YYYYMMDD.md)
    
    Returns:
        Upload confirmation with file ID and vectorization status
    """
    from modules.services.file_storage_service import FileStorageService
    from modules.database import SessionLocal
    from datetime import datetime
    from io import BytesIO
    
    if not filename:
        filename = f"codebase_analysis_{datetime.now().strftime('%Y%m%d')}.md"
    
    db = SessionLocal()
    try:
        storage_service = FileStorageService(db, ecosystem_id)
        
        # Convert string to file-like object
        file_data = BytesIO(report_markdown.encode('utf-8'))
        
        result = await storage_service.upload_file(
            file_data=file_data,
            filename=filename,
            content_type="text/markdown",
            metadata={
                "type": "codebase_analysis",
                "generated_by": "admin_agent",
                "automated": True
            },
            agent_id=1,  # Admin Agent
            user_id=1    # System user
        )
        
        return {
            "success": True,
            "file_id": result.get('file_id'),
            "filename": filename,
            "vectorization_status": "queued",
            "message": "Analysis report uploaded successfully. Vectorization will complete within 10 minutes."
        }
    
    finally:
        db.close()
```

### Scheduled Task Configuration

**Single weekly task**:

```python
def seed_codebase_analysis_task(db: Session):
    """Create weekly codebase analysis task for Admin Agent"""
    from modules.models import Task, Agent
    import uuid
    from datetime import datetime, timezone
    
    admin_agent = db.query(Agent).filter(Agent.slug == "admin-agent").first()
    if not admin_agent:
        return
    
    task = Task(
        task_id=str(uuid.uuid4()),
        ecosystem_id=admin_agent.ecosystem_id,
        created_by="system",
        provider="system",
        action_type="agent_conversation",
        description="Weekly comprehensive codebase analysis",
        input_data={
            "agent_id": admin_agent.id,
            "message": """Please perform a comprehensive codebase analysis for this week.

Use the available code analysis tools to:
1. Scan the file structure (respecting .gitignore) - use scan_file_structure
2. Analyze Python code for complexity and architecture - use analyze_python_code
3. Detect LaborForge components (agents, providers, tools, MCP servers) - use detect_laborforge_architecture
4. Generate a comprehensive markdown report - use generate_analysis_report with the data from steps 1-3
5. Upload the final report to file storage for vectorization - use upload_analysis_to_storage

Focus on actionable insights specific to LaborForge's architecture. Include:
- Agents without tool configuration
- Underutilized providers
- High-complexity code files
- Missing tool implementations
- Circular dependencies if detected

After uploading, summarize the key findings in your response."""
        },
        scheduled_for=datetime.now(timezone.utc),
        status="scheduled",
        requires_approval=False,
        schedule="0 3 * * 0",  # Every Sunday at 3 AM UTC
        priority="low",
        task_type="system",
        task_category="analysis",
        target_agent_id=admin_agent.id,
        function_name="execute_agent_task",
        function_params={
            "agent_id": admin_agent.id,
            "task_type": "codebase_analysis"
        },
        cron_expression="0 3 * * 0",
        timezone="UTC",
        max_retries=2,
        retry_delay=3600,
        execution_timeout=7200  # 2 hours
    )
    
    db.add(task)
    db.commit()
    
    logger.info("✅ Created weekly codebase analysis task for Admin Agent")
```

---

## Progressive File Writing

### How It Works in Agent-Driven Approach

The agent doesn't write to a shared file between phases. Instead:

1. **Tools return data** (JSON/dict)
2. **Agent accumulates results** in conversation context
3. **Final tool** (`generate_analysis_report`) receives ALL data
4. **Report tool** creates complete markdown in memory
5. **Upload tool** sends to file storage

**No intermediate file needed** - The LangGraph state + conversation history IS the progressive storage.

---

## File Storage & Vectorization Flow

```
1. Agent calls upload_analysis_to_storage(report_markdown=report)
    ↓
2. Tool creates BytesIO from markdown string
    ↓
3. FileStorageService.upload_file(...)
    ↓
4. Creates FileRecord in database
    ↓
5. FileProcessingJob automatically created (by FileStorageService)
    ↓
6. Background worker picks up job
    ↓
7. ContentExtractionService extracts text
    ↓
8. TextChunker creates semantic chunks
    ↓
9. VectorEmbeddingService generates embeddings
    ↓
10. Chunks stored in ChromaDB
    ↓
11. Analysis now searchable by ALL agents
```

**This is AUTOMATIC** - No extra code needed. File storage already triggers vectorization.

---

## Answer to Your Specific Questions

### Q: "Does your code include writing to and updating that file in progress?"

**A**: In Option A (recommended), there is **NO intermediate file**. The agent accumulates results in conversation context, then generates the final report in one go.

### Q: "Are you doing this all deterministically or are you using langgraph nodes?"

**A**: 
- **Option A (Recommended)**: Uses **existing UnifiedAgent LangGraph** (agent + tools nodes). Agent decides tool sequence.
- **Option B (Advanced)**: Would use **custom LangGraph workflow** with deterministic node sequence.

### Q: "So this will result in a document in the file storage for the admin ecosystem, and an appropriate vector entry?"

**A**: **YES**, via the `upload_analysis_to_storage` tool which:
1. Receives final markdown report
2. Uploads to `FileStorageService` for admin ecosystem
3. Triggers automatic vectorization (existing behavior)
4. Result: Document in file storage + vector embeddings in ChromaDB

---

## What Needs to Change in Documentation

1. **Remove** the 6-phase scheduled task approach
2. **Replace** with single task + agent-driven tools
3. **Clarify** that no intermediate file is needed
4. **Document** the actual LangGraph flow (agent node → tools node loop)
5. **Add** proper tool implementations with correct signatures

---

## Implementation Checklist (Corrected)

### Phase 1: Core Analysis Engines (Same)
- [x] GitignoreAwareFileScanner
- [x] PythonASTAnalyzer
- [x] LaborForgeArchitectureDetector

### Phase 2: Agent Tools (NEW - Replaces "Orchestration")
- [ ] Implement `scan_file_structure` tool
- [ ] Implement `analyze_python_code` tool
- [ ] Implement `detect_laborforge_architecture` tool
- [ ] Implement `generate_analysis_report` tool
- [ ] Implement `upload_analysis_to_storage` tool
- [ ] Register tools with Admin Agent

### Phase 3: Task Scheduling (SIMPLIFIED)
- [ ] Create SINGLE weekly task
- [ ] Configure with comprehensive prompt
- [ ] Test agent can call all tools in sequence

### Phase 4: Testing
- [ ] Test each tool independently
- [ ] Test full agent workflow
- [ ] Verify file storage upload
- [ ] Verify vectorization triggered
- [ ] Test searchability after completion

---

**This corrected architecture aligns with LaborForge's agent-driven philosophy and uses the existing UnifiedAgent + LangGraph infrastructure properly.**



