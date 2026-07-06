# MCP Validation System Plan

## Problem Statement

MCP tools are called by LLMs, but many are designed like traditional REST APIs with:
- Enum parameters where natural language would work
- Boolean decision flags instead of natural language reasoning
- Strict format validation / regex parsing
- Deterministic parsing of what should be LLM-interpreted input

This creates brittleness and fights against what LLMs do well. We need systematic validation to ensure tools follow the "agents as code" paradigm.

## Solution: MCP Validator Server

A new MCP server (`mcp_validator`) that provides tools for validating MCP tool design and runtime behavior.

### Core Tools

#### 1. `validate_tool_code`
Accepts tool source code, uses LLM to identify anti-patterns.

```python
@mcp_tool(
    name="validate_tool_code",
    description="Validate MCP tool code for design anti-patterns",
)
async def _validate_tool_code(
    self,
    tool_code: str,
    tool_name: str,
    server_name: str,
) -> Dict[str, Any]:
    """
    Analyze tool implementation for anti-patterns.

    Returns:
        - issues: List of identified problems
        - severity: critical | warning | suggestion
        - recommendation: How to fix each issue
        - compliant: bool - passes validation
    """
```

**Anti-patterns to detect:**
- Parameters with enum types (should accept natural language)
- Boolean parameters for decisions (should accept reasoning)
- Regex parsing of input (should use LLM interpretation)
- Strict format validation (should be flexible)
- JSON parsing of caller output (caller should describe naturally)
- Hard-coded response formats expected from caller

#### 2. `validate_tool_definition`
Validates the tool's MCP definition (parameters, descriptions).

```python
@mcp_tool(
    name="validate_tool_definition",
    description="Validate MCP tool definition schema",
)
async def _validate_tool_definition(
    self,
    tool_definition: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Check tool definition for paradigm compliance.

    Checks:
        - Parameter types (string preferred over enum)
        - Description clarity (does it invite natural language?)
        - Required vs optional balance
        - Output schema flexibility
    """
```

#### 3. `audit_mcp_server`
Full audit of an MCP server's tools.

```python
@mcp_tool(
    name="audit_mcp_server",
    description="Audit all tools in an MCP server for compliance",
)
async def _audit_mcp_server(
    self,
    server_name: str,
    include_code: bool = True,
) -> Dict[str, Any]:
    """
    Comprehensive audit of an MCP server.

    Returns:
        - tools_audited: int
        - compliant_tools: int
        - issues_by_tool: Dict[tool_name, List[issues]]
        - overall_compliance_score: 0-100
        - priority_fixes: Top issues to address
    """
```

#### 4. `validate_tool_invocation`
Runtime validation of actual tool calls.

```python
@mcp_tool(
    name="validate_tool_invocation",
    description="Validate a tool invocation follows best practices",
)
async def _validate_tool_invocation(
    self,
    tool_name: str,
    input_params: Dict[str, Any],
    output: str,
    caller_context: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Check if a tool invocation follows the agents-as-code paradigm.

    Checks:
        - Were inputs natural language where appropriate?
        - Did output require deterministic parsing?
        - Was the interaction flexible or brittle?
    """
```

#### 5. `generate_compliance_report`
Generate a full compliance report for all MCP servers.

```python
@mcp_tool(
    name="generate_compliance_report",
    description="Generate comprehensive MCP compliance report",
)
async def _generate_compliance_report(
    self,
    servers: Optional[List[str]] = None,  # None = all servers
) -> Dict[str, Any]:
    """
    Full platform MCP compliance report.

    Returns:
        - executive_summary: str
        - servers_audited: int
        - total_tools: int
        - compliance_by_server: Dict
        - critical_issues: List
        - remediation_plan: List[priority-ordered fixes]
    """
```

---

## Validation Rules

### Critical (Must Fix)

1. **Enum Parameters for Categorical Input**
   - Bad: `highlight_type: Literal["post", "agent", "discovery", "insight"]`
   - Good: `description: str` + LLM categorization in implementation

2. **Boolean Decision Flags**
   - Bad: `approved: bool`
   - Good: `decision_reasoning: str` + LLM interpretation

3. **Deterministic Parsing of Natural Language**
   - Bad: `re.match(r'in\s+(\d+)\s+(hours|minutes)', input)`
   - Good: LLM interpretation of time expression

4. **Structured Output Requirements**
   - Bad: Expecting caller to output JSON in specific format
   - Good: Caller describes naturally, tool interprets

### Warning (Should Fix)

5. **Overly Specific Parameter Names**
   - Bad: `rejection_reason: str` (implies structured rejection)
   - Good: `reasoning: str` (open-ended)

6. **Multiple Related Parameters**
   - Bad: `score: int, strengths: List[str], weaknesses: List[str]`
   - Good: `assessment_summary: str` + LLM extraction

7. **Validation That Rejects Natural Variation**
   - Bad: Rejecting "2 hrs" because it's not "2 hours"
   - Good: Accept any reasonable expression of intent

### Suggestion (Nice to Have)

8. **Rich Examples in Descriptions**
   - Show callers what natural language input looks like

9. **Graceful Degradation**
   - If LLM interpretation fails, provide helpful error

---

## Implementation Plan

### Phase 1: Create Validator Server

**Files to create:**
- `modules/mcp_servers/mcp_validator/server.py`
- `modules/mcp_servers/mcp_validator/__init__.py`

**Add to:**
- `docker/docker-compose.dev.yml` (new service)
- `modules/mcp_servers/_framework/mcp_entrypoint.py` (register server)

### Phase 2: Code Extraction Utility

Create utility to extract tool source code for validation:

```python
# modules/mcp/code_extractor.py

def extract_tool_code(server_name: str, tool_name: str) -> str:
    """Extract source code of an MCP tool for validation."""

def extract_server_tools(server_name: str) -> Dict[str, str]:
    """Extract all tool source code from a server."""
```

### Phase 3: Initial Audit

Run audit on all 37 MCP servers:

```python
# Priority order based on usage frequency
AUDIT_ORDER = [
    "content",      # High usage, many tools
    "admin",        # Security critical
    "workflow",     # Already found issues
    "collaboration",# Already found issues
    "discovery",    # Already found issues
    "mcp_management", # Already found issues
    "memory",       # High usage
    "search",       # High usage
    "communication",
    "skills",
    # ... remaining servers
]
```

### Phase 4: Automated Validation

Add validation to CI/CD:

1. **Pre-commit hook**: Validate new/modified MCP tools
2. **PR check**: Run audit on changed MCP servers
3. **Nightly job**: Full compliance report

### Phase 5: Runtime Monitoring (Optional)

Hook into MCP tool execution to monitor:
- Tools receiving structured vs natural language input
- Tools requiring deterministic output parsing
- Failure patterns that indicate paradigm issues

---

## Database Schema

Track validation results:

```python
class MCPToolValidation(Base):
    __tablename__ = "mcp_tool_validations"

    id = Column(Integer, primary_key=True)
    server_name = Column(String, nullable=False)
    tool_name = Column(String, nullable=False)
    validation_date = Column(DateTime, default=func.now())

    compliant = Column(Boolean, default=False)
    compliance_score = Column(Integer)  # 0-100

    issues = Column(JSON)  # List of issues found
    recommendations = Column(JSON)

    code_hash = Column(String)  # Track if code changed
    validated_by = Column(String)  # "automated" or agent_id
```

---

## Audit Results (2026-02-23)

**Full platform audit completed via `mcp_compliance_report` tool.**

| Metric | Value |
|--------|-------|
| Servers Audited | 37 |
| Total Tools | 663 |
| Compliant Tools | **663 (100%)** |
| Overall Score | **95%** |
| Critical Issues | **0** ✅ |

### All Critical Issues Resolved

| Server | Tool | Issue | Status |
|--------|------|-------|--------|
| collaboration | `delegate_task` | Boolean → `acceptance_mode` string | ✅ Fixed |
| mcp_management | `mcp_install_server` | Boolean → `enable_instructions` string | ✅ Fixed |
| mcp_management | `mcp_uninstall_server` | Boolean → `confirmation_reasoning` string | ✅ Fixed |
| versioning | `approve_deployment` | Boolean → `decision_reasoning` string | ✅ Fixed |

---

## MCP Server List (37 servers)

| Server | Score | Status | Notes |
|--------|-------|--------|-------|
| admin | 92% | ✅ Audited | High volume, no critical issues |
| agent_control | 96% | ✅ Audited | |
| analytics | 98% | ✅ Audited | |
| browser | 100% | ✅ Audited | |
| calendar | 96% | ✅ Audited | |
| claude_code | 93% | ✅ Audited | |
| collaboration | 94% | ✅ Fixed | `delegate_task` refactored |
| communication | 96% | ✅ Audited | |
| content | 96% | ✅ Audited | High volume |
| diagnostics | 97% | ✅ Audited | MCP validator lives here |
| discovery | 95% | ✅ Fixed | `record_travel_highlight` refactored |
| donations | 100% | ✅ Audited | |
| external_skills | 94% | ✅ Audited | |
| federation | 97% | ✅ Audited | |
| human_interaction | 95% | ✅ Audited | |
| jobs | 95% | ✅ Audited | |
| mcp_management | 92% | ✅ Fixed | `install/uninstall_server` refactored |
| media | 100% | ✅ Audited | |
| memory | 94% | ✅ Audited | High volume |
| ontology | 90% | ✅ Audited | |
| org_structure | 91% | ✅ Audited | |
| projects | 99% | ✅ Audited | |
| registration | 92% | ✅ Audited | |
| reports | 97% | ✅ Audited | |
| search | 100% | ✅ Audited | |
| security | 92% | ✅ Audited | |
| seo | 90% | ✅ Audited | |
| simulation | 94% | ✅ Audited | |
| skills | 94% | ✅ Audited | |
| social | 93% | ✅ Audited | |
| terminal | 92% | ✅ Audited | |
| ui_control | 99% | ✅ Audited | |
| vector | 100% | ✅ Audited | |
| versioning | 88% | ✅ Fixed | `approve_deployment` refactored |
| vision | 100% | ✅ Audited | |
| webmcp_gateway | 100% | ✅ Audited | |
| workflow | 99% | ✅ Fixed | `_parse_schedule_time` refactored |

**All Tools Refactored (8 total):**
- `collaboration/record_agent_assessment` - 15 params → natural language
- `collaboration/delegate_task` - bool → `acceptance_mode` string
- `mcp_management/mcp_approve_request` - bool → reasoning string
- `mcp_management/mcp_install_server` - bool → `enable_instructions` string
- `mcp_management/mcp_uninstall_server` - bool → `confirmation_reasoning` string
- `discovery/record_travel_highlight` - enum → auto-categorize
- `versioning/approve_deployment` - bool → `decision_reasoning` string
- `workflow/_parse_schedule_time` - regex → LLM interpretation |

---

## Example Audit Output

Run via MCP tool or directly:

```python
# Via DiagnosticsServer
result = await server._mcp_compliance_report()

# Result structure
{
  "servers_audited": 37,
  "total_tools": 663,
  "total_compliant": 659,
  "overall_compliance_score": 95,
  "critical_issues_count": 4,
  "by_server": {
    "admin": {"score": 92, "tools": 117, "compliant": 117, "critical": 0},
    "collaboration": {"score": 92, "tools": 24, "compliant": 23, "critical": 1},
    # ...
  },
  "critical_issues": [
    {
      "server": "collaboration",
      "tool": "delegate_task",
      "issue": "Boolean 'accept' parameter for decision",
      "recommendation": "Accept reasoning string, use LLM to interpret decision"
    }
  ]
}
```

---

## Success Criteria

| Criteria | Status | Notes |
|----------|--------|-------|
| All 37 servers audited | ✅ **DONE** | Full audit completed 2026-02-23 |
| Critical issues at 0 | ✅ **DONE** | All 4 boolean params refactored |
| Compliance score > 90% | ✅ **95%** | Exceeds target |
| Automated validation | ✅ **DONE** | `mcp_compliance_report` tool |
| Documentation | ✅ **DONE** | This document + tool descriptions |

**🎉 All success criteria met!**

---

## External Server Validation

The validator supports external/third-party MCP servers with **definition-only analysis**:

### Tools

| Tool | Purpose |
|------|---------|
| `validate_external_mcp_tool` | Validate single tool from its MCP schema |
| `audit_external_mcp_server` | Audit all tools from an installed external server |

### What It Can Detect (Definition-Only)

- ✅ Enum parameters constraining choices
- ✅ Boolean decision parameters
- ✅ Strict format requirements in descriptions
- ✅ Too many required parameters

### What Requires Source Code

- ❌ Regex parsing of natural language
- ❌ JSON parsing of input
- ❌ Internal LLM interpretation usage
- ❌ Implementation matching definition

### Partial Assessment Flagging

All external server validations include:
```json
{
  "analysis_mode": "definition_only",
  "partial_assessment": true,
  "partial_reason": "Source code not available...",
  "limitations": ["Cannot detect regex...", ...]
}
```

---

## Future Extensions

1. ~~**External MCP Validation**~~: ✅ Implemented (definition-only mode)
2. **Tool Recommendation**: Suggest when to use natural language vs structured input
3. **Migration Assistant**: Auto-generate refactored tool code from anti-pattern tools
4. **Runtime Learning**: Identify tools that frequently fail due to input format issues
5. **Direct URL Connection**: Connect to external servers without prior installation
