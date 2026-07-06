# Phase 1: LangGraph Structured Output - Implementation Guide

## Overview

Phase 1 adds **backend foundation** for structured output in LaborForge agents. Agents can now return typed, validated responses with structured data artifacts alongside natural language.

**Status**: ✅ **COMPLETE** (v0.10.0)

---

## What Was Built

### 1. Response Schemas (`modules/conversations/response_schemas.py`)

Pydantic models that define the structure of agent responses.

**Main Schema: `AgentResponse`**
```python
from modules.conversations.response_schemas import AgentResponse

# Agents configured with structured output return this:
class AgentResponse:
    message: str  # Natural language (markdown supported)
    artifacts: List[AgentResponseArtifact]  # Structured data
    tools_used: List[str]  # Tools called
    confidence: float  # 0.0-1.0
    needs_followup: bool
    suggested_actions: List[Dict]
    metadata: Dict
```

**13 Display Types Available:**
- `table` - Data tables
- `chart` - Visualizations (bar, line, pie)
- `code` - Syntax-highlighted code
- `card_list` - Grid of cards
- `tool_output` - Tool execution results
- `system_status` - Health dashboards
- `video`, `audio`, `image`, `document` - Media
- `timeline`, `metrics`, `form`, `map` - Specialized

### 2. Provider Integration (`modules/providers/structured_output.py`)

Wraps LaborForge's provider factory to add structured output support.

**Key Function: `get_structured_llm()`**
```python
from modules.providers.structured_output import get_structured_llm
from modules.conversations.response_schemas import AgentResponse

structured_llm = get_structured_llm(
    provider="openrouter",
    cfg=ecosystem_settings,
    ecosystem_id=1,
    schema=AgentResponse
)

response = structured_llm.invoke("Show me all tools")
# response is a validated AgentResponse Pydantic object
```

**Provider Support:**
- **Native**: OpenAI, Anthropic, OpenRouter, Gemini, Mistral (uses `with_structured_output()`)
- **JSON Fallback**: Ollama, HuggingFace, Groq (parses JSON from response)
- **Plain Text**: Unsupported providers (wraps text in minimal AgentResponse)

### 3. System Prompts (`modules/conversations/prompt_templates.py`)

Teaches agents how to use structured output effectively.

**Key Function: `build_structured_system_prompt()`**
```python
from modules.conversations.prompt_templates import build_structured_system_prompt

prompt = build_structured_system_prompt(
    agent_base_instructions="You are a helpful assistant.",
    provider="openrouter",
    model="openai/gpt-4",
    ecosystem_id=1,
    available_tools=["get_weather", "search_docs"],
    tool_categories={"External API": ["get_weather"], "Search": ["search_docs"]}
)
```

### 4. Graph Factory Updates (`modules/conversations/graph_factory.py`)

Integrates structured output into LangGraph graph building.

**New Methods:**
- `_get_agent_llm_with_structured_output()` - Get structured LLM
- `_should_use_structured_output()` - Check agent settings
- Updated `_build_single_agent_graph()` - Conditional structured output

---

## How To Use

### Enable for an Agent

**Option 1: Database (Direct)**
```sql
UPDATE agents 
SET settings = jsonb_set(
    COALESCE(settings, '{}'::jsonb),
    '{use_structured_output}',
    'true'::jsonb
)
WHERE id = 1;
```

**Option 2: Python (ORM)**
```python
from modules.database import SessionLocal
from modules.models import Agent

db = SessionLocal()
agent = db.query(Agent).filter(Agent.id == 1).first()

# Update settings
if not agent.settings:
    agent.settings = {}
agent.settings['use_structured_output'] = True
agent.settings['preferred_artifact_types'] = ['table', 'chart']
agent.settings['max_artifacts_per_response'] = 3

db.commit()
```

**Option 3: API (Future - Phase 2)**
```typescript
// Will be available in agent settings UI
PATCH /api/agents/1
{
  "settings": {
    "use_structured_output": true
  }
}
```

### Test Structured Output

**1. Enable for Admin Agent:**
```sql
UPDATE agents 
SET settings = jsonb_set(
    COALESCE(settings, '{}'::jsonb),
    '{use_structured_output}',
    'true'::jsonb
)
WHERE name = 'Admin Agent';
```

**2. Start a conversation and ask:**
```
"Show me all available tools"
```

**3. Expected response (in logs):**
```json
{
  "message": "I have access to **12 tools** across 4 categories:",
  "artifacts": [{
    "artifact_id": "tools-table-1",
    "display_type": "table",
    "title": "Available Tools",
    "data": {
      "headers": ["Tool", "Category", "Description"],
      "rows": [
        ["get_weather", "External API", "Fetch weather data"],
        ["search_documents", "Search", "Search knowledge base"]
      ]
    }
  }],
  "tools_used": [],
  "confidence": 1.0
}
```

---

## Architecture

### Flow Diagram

```
User Message
    ↓
GraphFactory.build_graph(conversation)
    ↓
_should_use_structured_output(agent)? 
    ↓ YES
_get_agent_llm_with_structured_output(agent)
    ↓
get_structured_llm(provider, cfg, ecosystem_id, schema=AgentResponse)
    ↓
Provider supports structured output?
    ↓ YES (OpenAI, Anthropic, etc.)
    with_structured_output(AgentResponse)
    ↓ NO (Ollama, HuggingFace)
    JSONFallbackWrapper(schema=AgentResponse)
    ↓
build_structured_system_prompt(agent, provider, tools)
    ↓
create_react_agent(model=structured_llm, prompt=enhanced_prompt)
    ↓
Agent invoked with structured LLM
    ↓
Returns validated AgentResponse object
    ↓
Stored in database (Phase 2)
    ↓
Rendered in frontend (Phase 2)
```

### Key Integration Points

**1. Cascading Config System**
- Respects ecosystem settings for provider selection
- Agent overrides ecosystem defaults
- Runtime configuration supported

**2. Provider Factory**
- Uses existing `get_llm_client()` for provider creation
- Wraps with structured output capabilities
- Falls back gracefully for unsupported providers

**3. Memory System**
- Structured output works with memory tools
- Memory context preserved in structured prompts
- No conflicts between structured output and memory

**4. Tool System**
- Tool execution results can be artifacts
- Tool context included in structured prompts
- Tool categories help agent organize responses

---

## Examples

### Example 1: Tool Listing

**User:** "List all tools"

**Response:**
```python
AgentResponse(
    message="I have access to **5 tools** across 2 categories:",
    artifacts=[
        AgentResponseArtifact(
            artifact_id="tools-table-1",
            display_type="table",
            title="Available Tools",
            data={
                "headers": ["Tool", "Category", "Description"],
                "rows": [
                    ["get_weather", "External", "Fetch weather"],
                    ["search_docs", "Search", "Search knowledge base"]
                ]
            }
        )
    ],
    tools_used=[],
    confidence=1.0
)
```

### Example 2: System Health

**User:** "Check system health"

**Response:**
```python
AgentResponse(
    message="All systems operational. Queue has elevated load but within limits.",
    artifacts=[
        AgentResponseArtifact(
            artifact_id="health-1",
            display_type="system_status",
            title="System Health",
            data={
                "metrics": {
                    "database": {"status": "healthy", "value": "15ms"},
                    "api": {"status": "healthy", "value": "99.9%"},
                    "queue": {"status": "warning", "value": "85 pending"}
                }
            }
        )
    ],
    tools_used=["get_system_stats"],
    confidence=0.95
)
```

### Example 3: Code Generation

**User:** "Write a Python function to calculate factorial"

**Response:**
```python
AgentResponse(
    message="Here's an efficient recursive factorial function:",
    artifacts=[
        AgentResponseArtifact(
            artifact_id="factorial-1",
            display_type="code",
            title="Factorial Function",
            data={
                "code": "def factorial(n):\n    return 1 if n <= 1 else n * factorial(n-1)",
                "language": "python",
                "filename": "factorial.py"
            }
        )
    ],
    tools_used=[],
    confidence=1.0
)
```

---

## Provider Support Details

### OpenAI, Anthropic, OpenRouter, Gemini, Mistral

**Method:** Native `with_structured_output()`

**How it works:**
1. LangChain's `ChatModel.with_structured_output(schema)` is called
2. Provider uses function calling / JSON mode to enforce schema
3. Response is automatically parsed and validated
4. Returns Pydantic object

**Advantages:**
- Most reliable
- Fastest
- Best adherence to schema

### Ollama, HuggingFace, Groq, Together

**Method:** JSON Parsing Fallback

**How it works:**
1. JSON schema added to system prompt
2. LLM instructed to return JSON matching schema
3. `JSONFallbackWrapper` extracts JSON from response (handles markdown code blocks)
4. JSON parsed and validated against Pydantic schema
5. Returns Pydantic object

**Advantages:**
- Works with any LLM that can generate JSON
- Graceful degradation

**Limitations:**
- Less reliable (LLM might not follow JSON format)
- Requires extra prompt tokens
- May need retries

### Unsupported Providers

**Method:** Plain Text Wrapper

**How it works:**
1. Agent returns plain text as usual
2. Text wrapped in minimal `AgentResponse` object
3. `message` = full text, `artifacts` = []

**Use case:**
- Providers without LLM capability (e.g., Whisper STT-only)
- Fallback when structured output fails

---

## Backward Compatibility

**✅ Zero Breaking Changes**

- Structured output is **opt-in** via agent settings
- Agents without `use_structured_output=True` work as before
- Plain text mode is default
- All existing functionality preserved

**Migration Path:**

1. Phase 1 (current): Backend foundation, manual enable
2. Phase 2: Database schema, automatic storage
3. Phase 3: Frontend components, automatic rendering
4. Phase 4: Gradual agent migration (25% → 50% → 100%)

---

## Testing

**Manual Test (Phase 1):**

1. Enable for Admin Agent (see "How To Use" above)
2. Start Docker: `docker-compose -f docker-compose.dev.yml up`
3. Open chat at `/chat`
4. Send: "Show me all available tools"
5. Check logs for structured response JSON
6. Verify response has `message`, `artifacts`, `tools_used`

**Expected log output:**
```
INFO:modules.conversations.graph_factory:Agent Admin Agent using STRUCTURED OUTPUT mode
INFO:modules.providers.structured_output:Created native structured LLM with schema=AgentResponse
INFO:modules.providers.structured_output:Provider openrouter supports native structured output
```

**Automated Tests (Phase 1.5 - Future):**
- Unit tests for response schemas
- Integration tests for each provider
- End-to-end tests with graph executor

---

## Troubleshooting

### Issue: Agent returns plain text despite `use_structured_output=True`

**Check:**
1. Is agent settings JSONB correct?
   ```sql
   SELECT settings FROM agents WHERE id = 1;
   ```
2. Are logs showing "STRUCTURED OUTPUT mode"?
3. Is provider supported? Check `modules/providers/structured_output.py`

**Fix:**
- Verify settings JSON is valid
- Restart Docker if settings changed
- Check provider compatibility matrix

### Issue: Structured response fails validation

**Symptoms:**
```
pydantic.ValidationError: 1 validation error for AgentResponse
```

**Check:**
1. Is LLM generating valid JSON?
2. Is schema field present in response?
3. Are field types correct?

**Fix:**
- Enable `include_raw=True` in `get_structured_llm()` for debugging
- Check prompt template includes all required fields
- Add more examples to prompt for difficult fields

### Issue: JSON fallback not parsing correctly

**Symptoms:**
```
ERROR:modules.providers.structured_output:Failed to parse structured output: No valid JSON found
```

**Check:**
1. Is LLM wrapping JSON in markdown code blocks?
2. Is JSON malformed?

**Fix:**
- `JSONFallbackWrapper` handles `'''json` blocks, but may need enhancement
- Try native provider if available
- Increase prompt clarity for JSON format

---

## Next Steps

### Phase 2: Database & Frontend (Weeks 3-5)

**Goals:**
- Store artifacts in `Message` model
- Build frontend components for each display type
- Create agent settings UI toggle

**Impact:**
- Structured responses visible in UI
- Interactive tables, charts, code blocks
- Better UX for tool results

### Phase 3: Rollout (Week 6)

**Goals:**
- Gradual enablement (25% → 50% → 100%)
- Performance monitoring
- User feedback collection

**Impact:**
- Full production deployment
- All agents using structured output by default
- Rich, interactive chat experience

---

## Related Documentation

- **Full Roadmap**: `docs/implementation/STRUCTURED_OUTPUT_ROADMAP.md`
- **Changelog Entry**: `docs/project-management/version-control/CHANGELOG.md` (v0.10.0)
- **Response Schemas**: `modules/conversations/response_schemas.py`
- **Provider Integration**: `modules/providers/structured_output.py`
- **Prompt Templates**: `modules/conversations/prompt_templates.py`
- **Graph Factory**: `modules/conversations/graph_factory.py`

---

## References

- **LangGraph Structured Output Tutorial**: https://python.langchain.com/docs/langraph/how-tos/react-agent-structured-output/
- **LangChain `with_structured_output()` API**: https://python.langchain.com/api_reference/core/language_models/langchain_core.language_models.chat_models.BaseChatModel.html#langchain_core.language_models.chat_models.BaseChatModel.with_structured_output
- **Pydantic Documentation**: https://docs.pydantic.dev/latest/
- **LangGraph Documentation**: https://langchain-ai.github.io/langgraph/

---

**Phase 1 Status**: ✅ **COMPLETE**  
**Version**: 0.10.0  
**Date**: 2025-10-15


