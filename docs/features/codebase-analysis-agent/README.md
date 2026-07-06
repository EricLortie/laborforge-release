# Automated Codebase Analysis System

**Status**: 🚧 v1.0 Basic (Deprecated) → v2.0 Comprehensive (In Design)  
**Current Version**: v1.0.0 (Basic implementation)  
**Target Version**: v2.0.0 (Comprehensive rebuild)  
**Last Updated**: October 3, 2025

---

## ⚠️ Important Notice

**v1.0 is a basic implementation** that provides:
- Simple file counting and directory structure analysis
- Basic documentation scanning
- Generic code analysis tools

**v2.0 is being designed** to provide:
- ✅ .gitignore-aware scanning (no node_modules, __pycache__)
- ✅ Python AST analysis (deep code understanding)
- ✅ LaborForge architecture detection (agents, providers, tools, MCP)
- ✅ Sequential daily analysis (6 phases throughout the day)
- ✅ File storage integration → automatic vectorization
- ✅ Actionable, LaborForge-specific insights

**See**:
- [ARCHITECTURE.md](./ARCHITECTURE.md) - v2.0 architecture design
- [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md) - v2.0 implementation plan

---

## v1.0 Overview (Current - Basic)

The **v1.0 Automated Codebase Analysis System** enables the Admin Agent to automatically analyze the LaborForge codebase structure, documentation organization, and overall repository health. This system runs as a scheduled task and generates basic status reports.

### Limitations of v1.0

- ❌ **Does not respect .gitignore** - scans node_modules, generated files
- ❌ **Surface-level analysis** - counts files, doesn't understand code
- ❌ **Generic tools** - not LaborForge-aware (doesn't detect agents, providers, etc.)
- ❌ **Single execution** - runs once weekly, not distributed
- ❌ **No vectorization** - results not searchable by other agents

### What It Does

1. **Documentation Structure Analysis**
   - Scans `/docs` folder for organizational issues
   - Identifies misplaced files (outside `/docs`)
   - Finds folders without README files
   - Detects very large documentation files (>5000 lines)
   - Tracks duplicate or redundant documentation

2. **Codebase Structure Scanning**
   - Analyzes project directory layout
   - Counts files by type (Python, TypeScript, etc.)
   - Maps module organization
   - Identifies configuration files
   - Tracks frontend component structure

3. **Automated Reporting**
   - Generates markdown-formatted status reports
   - Highlights issues by severity (high/medium/low)
   - Provides actionable recommendations
   - Tracks repository health over time

---

## Architecture

### Tools Layer (`modules/tools/code_analysis_tools.py`)

Three LangChain tools using the `@tool` decorator:

1. **`analyze_documentation_structure(target_directory: str)`**
   - Recursively scans documentation directory
   - Identifies organizational issues
   - Returns structured analysis with issues categorized by severity

2. **`scan_codebase_structure(include_patterns: List[str])`**
   - Scans project root for code organization
   - Analyzes key directories (modules, frontend, tests, etc.)
   - Tracks file type distribution

3. **`generate_repository_status_report()`**
   - Combines both analyses above
   - Generates comprehensive markdown report
   - Includes executive summary and detailed findings

### MCP Server Layer (`modules/mcp_servers/code_analysis/`)

Exposes tools via Model Context Protocol:

```python
class CodeAnalysisMCPServer:
    - get_tools() → List available tools
    - call_tool(name, args) → Execute tool
    - get_server_info() → Server metadata
```

**Capabilities**:
- `documentation_analysis`
- `codebase_scanning`
- `status_reporting`

### Scheduled Task

**Configuration** (from `modules/seed_complete_database.py`):

```python
schedule="0 3 * * 0"  # Every Sunday at 3 AM UTC
priority="low"
task_type="system"
task_category="maintenance"
max_retries=2
execution_timeout=3600  # 1 hour
```

**Task Prompt** to Admin Agent:
```
Please analyze the LaborForge codebase and documentation structure.
Use the available code analysis tools to:
1. Analyze the documentation structure in /docs
2. Scan the codebase structure
3. Generate a comprehensive repository status report
Include findings about organization, potential issues, and recommendations.
```

---

## How It Works

### 1. Weekly Execution Flow

```
Sunday 3 AM UTC
    ↓
Scheduler triggers task → "execute_agent_task"
    ↓
Admin Agent receives message
    ↓
Agent calls MCP code analysis tools:
    - analyze_documentation_structure("docs")
    - scan_codebase_structure(include_patterns=[...])
    - generate_repository_status_report()
    ↓
Agent receives tool results
    ↓
Agent generates analysis and recommendations
    ↓
Results saved to conversation/task output
```

### 2. Tool Registration Flow

```
System Startup
    ↓
seed_tool_registry() called
    ↓
register_code_analysis_tools()
    ↓
Tools available to Admin Agent via:
    - LangChain tool binding
    - MCP protocol (code-analysis server)
```

### 3. Report Generation

The `generate_repository_status_report()` tool produces:

**Example Output**:
```markdown
# LaborForge Repository Status Report
**Generated**: 2025-10-03 15:30:00

## Executive Summary
### Documentation
- Total Documentation Files: 250 markdown files
- Documentation Directories: 45 folders
- Issues Found: 3

### Codebase
- Total Files Scanned: 1,850
- Python Modules: 85
- Frontend Components: 120
- Configuration Files: 15

## Documentation Analysis
### Issues Identified
🔴 **MISPLACED_FILES** (high)
- Found 4 markdown files in project root that should be in /docs
- Files: voice_chat_analysis.md, MODEL_FLOW_ANALYSIS.md, ...

🟡 **MISSING_README** (medium)
- Found 5 folders with content but no README.md
- Folders: future-projects/planned-features/mcp-integration, ...

## Codebase Structure
### modules/
- Purpose: Backend business logic
- Files: 450
- Subdirectories: api, services, providers, ...

### File Type Distribution
- .py: 350 files
- .tsx: 120 files
- .ts: 85 files
- .md: 250 files
```

---

## Files

### Core Implementation

1. **Tools**: `modules/tools/code_analysis_tools.py`
   - `analyze_documentation_structure()`
   - `scan_codebase_structure()`
   - `generate_repository_status_report()`
   - `register_code_analysis_tools()`

2. **MCP Server**: `modules/mcp_servers/code_analysis/server.py`
   - `CodeAnalysisMCPServer` class
   - Tool exposure via MCP protocol

3. **Task Seeding**: `modules/seed_complete_database.py`
   - `seed_scheduled_tasks()` - Creates weekly analysis task
   - `seed_tool_registry()` - Registers code analysis tools

---

## Benefits

### For Developers
- **Automatic Issue Detection**: Finds organizational problems without manual audits
- **Historical Tracking**: Weekly reports show codebase evolution
- **Early Warning System**: Catches documentation drift before it becomes problematic

### For Project Management
- **Visibility**: Clear overview of repository health
- **Metrics**: Track documentation coverage and code organization
- **Quality Assurance**: Ensures standards are maintained

### For the Admin Agent
- **Autonomous Monitoring**: Runs without human intervention
- **Tool Use Practice**: Exercises MCP tool capabilities
- **Context Building**: Maintains understanding of codebase structure

---

## Configuration

### Changing Schedule

Edit in `modules/seed_complete_database.py`:

```python
schedule="0 3 * * 0",  # Current: Sunday 3 AM UTC
```

**Common Schedules**:
- Daily: `"0 2 * * *"` (2 AM daily)
- Weekly: `"0 3 * * 0"` (Sunday 3 AM)
- Monthly: `"0 3 1 * *"` (1st of month, 3 AM)

### Changing Analysis Scope

Modify task `input_data` message to focus on specific areas:

```python
"message": (
    "Analyze only the /docs folder and check for: "
    "1. Files larger than 10,000 lines "
    "2. Folders created in the last 7 days "
    "3. Missing cross-references between documents"
)
```

### Adding Custom Analysis

1. Add new tool to `modules/tools/code_analysis_tools.py`:
   ```python
   @tool
   def analyze_test_coverage() -> Dict[str, Any]:
       """Analyze test coverage across the codebase."""
       # Implementation
   ```

2. Register in `modules/mcp_servers/code_analysis/server.py`:
   ```python
   def get_tools(self) -> List[Dict[str, Any]]:
       return [
           # ... existing tools ...
           {
               "name": "analyze_test_coverage",
               "description": "...",
               "inputSchema": {...}
           }
       ]
   ```

3. Update task prompt to use new tool

---

## Testing

### Manual Test

Run the analysis immediately via Admin Agent:

1. Open Admin Agent chat
2. Send message:
   ```
   Please run a codebase analysis using the code analysis tools.
   Generate a repository status report.
   ```

### Inspect Scheduled Task

```python
# In Python shell or script
from modules.database import SessionLocal
from modules.models import Task

db = SessionLocal()
task = db.query(Task).filter(
    Task.description.contains("codebase analysis")
).first()

print(f"Task ID: {task.task_id}")
print(f"Schedule: {task.schedule}")
print(f"Status: {task.status}")
print(f"Next run: {task.scheduled_for}")
```

### Check Tool Registration

```python
from modules.tools.code_analysis_tools import register_code_analysis_tools

tools = register_code_analysis_tools()
print(f"Registered {len(tools)} tools:")
for tool in tools:
    print(f"  - {tool.name}")
```

---

## Troubleshooting

### Issue: Task Not Running

**Check**:
1. Scheduler is running: `modules/scheduler.py` active
2. Task exists in database: Query `Task` table
3. Admin Agent exists and is enabled

**Solution**:
```bash
# Re-seed scheduled tasks
python installer/cli/main.py reset-optimized --test-data
```

### Issue: Tools Not Available to Agent

**Check**:
1. Tools registered: Look for "Registered code analysis tools" in logs
2. MCP server initialized
3. Admin Agent has tool access permissions

**Solution**:
Run `seed_tool_registry()` again or restart application

### Issue: Analysis Takes Too Long

**Check**:
1. `execution_timeout` setting (currently 1 hour)
2. Large documentation folders (>1000 files)

**Solution**:
- Increase timeout in task definition
- Limit analysis scope to specific directories
- Add file count limits to tools

---

## Future Enhancements

### Potential Additions

1. **Git Integration**
   - Track documentation changes over time
   - Identify files that haven't been updated in months
   - Correlate code changes with doc updates

2. **Link Validation**
   - Check all internal documentation links
   - Verify external references
   - Find broken cross-references

3. **Metrics Dashboard**
   - Track repository health score over time
   - Visualize documentation coverage
   - Show trends in code organization

4. **AI-Powered Recommendations**
   - Suggest documentation improvements
   - Identify missing docs for new features
   - Auto-generate README templates

5. **Integration with CI/CD**
   - Run analysis on pull requests
   - Block merges if documentation standards not met
   - Auto-comment with analysis results

---

## Related Documentation

- **MCP Admin System**: `/docs/features/mcp-admin-system/` - Model metadata management
- **Scheduled Tasks**: `/docs/architecture/` - Task scheduling architecture
- **Tool System**: `/docs/features/TOOL_STRATEGY.md` - Tool architecture
- **LangChain Integration**: `/docs/features/LANGCHAIN_INTEGRATION_GUIDE.md`

---

## Examples

### Example: Finding Misplaced Documentation

**Tool Call**:
```python
result = analyze_documentation_structure.invoke({"target_directory": "docs"})
```

**Result**:
```json
{
    "root_level_md_files": [
        {"name": "voice_chat_analysis.md", "lines": 14577},
        {"name": "MODEL_FLOW_ANALYSIS.md", "lines": 375}
    ],
    "issues": [
        {
            "type": "misplaced_files",
            "severity": "high",
            "description": "Found 2 markdown files in project root",
            "files": ["voice_chat_analysis.md", "MODEL_FLOW_ANALYSIS.md"]
        }
    ]
}
```

### Example: Scanning Codebase

**Tool Call**:
```python
result = scan_codebase_structure.invoke({"include_patterns": ["*.py", "*.ts"]})
```

**Result**:
```json
{
    "main_directories": {
        "modules": {
            "description": "Backend business logic",
            "exists": true,
            "file_count": 450,
            "subdirectories": ["api", "services", "providers", ...]
        },
        ...
    },
    "file_counts_by_type": {
        ".py": 350,
        ".ts": 85,
        ".tsx": 120
    }
}
```

---

**This system was inspired by the manual documentation reorganization performed on October 3, 2025, which identified and fixed numerous organizational issues. By automating this process, we ensure continuous monitoring and early detection of documentation drift.**

