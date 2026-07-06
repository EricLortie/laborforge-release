# Dynamic Prompt Construction System

**Status**: ✅ **Production Active** | **Core Functionality**  
**Last Updated**: October 26, 2025  
**Category**: Core System Architecture

---

## 🎯 **OVERVIEW**

The **Dynamic Prompt Construction System** is the foundational mechanism by which LaborForge assembles contextual prompts for AI agents. Every agent interaction passes through this system, which intelligently combines multiple configuration layers, modality-specific guidance, memory context, tool descriptions, and structured output instructions into a cohesive prompt that stays within the model's context window budget.

This is **critical core functionality** - understanding this system is essential for:
- Debugging agent behavior
- Customizing agent capabilities
- Optimizing token usage
- Extending system functionality
- Implementing new modalities (voice, video, AR, VR, etc.)

---

## 📐 **ARCHITECTURE**

### **Prompt Assembly Pipeline**

```
┌─────────────────────────────────────────────────────────────────────┐
│                    DYNAMIC PROMPT CONSTRUCTION                      │
├─────────────────────────────────────────────────────────────────────┤
│                                                                     │
│  1. System Prompt          [Ecosystem 1, global, ~500-2000 tokens] │
│     ↓                      Cascading from admin ecosystem          │
│                                                                     │
│  2. Ecosystem Prompt       [Ecosystem-specific, ~500-1500 tokens]  │
│     ↓                      Tenant context, policies, branding      │
│                                                                     │
│  3. Modality Context       [DYNAMIC, ~200-500 tokens]              │
│     ↓                      ⚡ NEW: Text/Voice/Video awareness       │
│                                                                     │
│  4. Agent Instructions     [Agent-specific, ~1000-5000 tokens]     │
│     ↓                      Core persona, responsibilities, goals   │
│                                                                     │
│  5. Memory Context         [Retrieved, ~200-1000 tokens]           │
│     ↓                      RAG-style memory search results         │
│                                                                     │
│  6. Tool Descriptions      [Available tools, ~500-3000 tokens]     │
│     ↓                      Deduplicated, categorized tools         │
│                                                                     │
│  7. Structured Output      [Optional, ~400-1500 tokens]            │
│     ↓                      JSON schema, examples, formatting       │
│                                                                     │
│  ═══════════════════════════════════════════════════════════════   │
│                                                                     │
│  ⚙️  Budget Enforcement    [Dynamic scaling, truncation, logging]  │
│     ↓                      Respects model context window           │
│                                                                     │
│  📤 Final Assembled Prompt [Optimized, budgeted, ready for LLM]    │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 🔧 **CORE COMPONENTS**

### **1. Graph Factory** (`modules/conversations/graph_factory.py`)

**Primary Role**: Orchestrates the entire prompt construction pipeline.

**Key Method**: `prepare_prompt_with_memory()`

**Location**: Lines 257-420

**Responsibilities**:
1. Load cascading configuration (System → Ecosystem → Agent)
2. Detect conversation modality (text, voice, video)
3. Augment agent instructions with modality context
4. Search and inject relevant memories
5. Collect tool descriptions
6. Add structured output instructions (if enabled)
7. Enforce token budget across all sections
8. Assemble final prompt in correct order

**Code Reference**:
```python
# modules/conversations/graph_factory.py (line 257)
def prepare_prompt_with_memory(state, *, store: BaseStore):
    """
    Prepare agent prompt with memory context and budget management.
    
    This is the CORE prompt construction function that:
    1. Loads System/Ecosystem/Agent prompts (cascading config)
    2. Detects modality and augments instructions
    3. Searches memories and injects context
    4. Enforces token budget across all sections
    5. Assembles final prompt in cascading order
    """
```

---

### **2. Modality Prompt Augmentor** (`modules/conversations/modality_prompts.py`)

**Primary Role**: Adds modality-specific context and output guidance.

**Key Class**: `ModalityPromptAugmentor`

**Modalities Supported**:
- **Text**: Detailed, formatted, Markdown-friendly
- **Voice**: Conversational, concise, natural speech units
- **Video**: Face-to-face, visual context, natural gestures

**Key Features**:
- **Non-invasive**: Prepends context, doesn't overwrite agent instructions
- **Dynamic**: Auto-detects modality from `message.content_type`
- **Extensible**: Easy to add new modalities (AR, VR, haptic, etc.)

**Code Reference**:
```python
# modules/conversations/modality_prompts.py (line 96)
@staticmethod
def augment_system_prompt(
    base_prompt: str,
    modality: ModalityType,
    include_output_guidance: bool = True
) -> str:
    """
    Augment system prompt with modality-specific context.
    
    This prepends modality context to the base prompt WITHOUT overwriting it.
    
    Returns:
        [MODALITY CONTEXT]
        
        **Output Formatting**:
        - Guidance specific to modality
        
        ---
        
        [ORIGINAL BASE PROMPT - UNCHANGED]
    """
```

**Voice Mode Example**:
```
[VOICE MODE] You are in a real-time voice conversation. The user is speaking 
to you and expects a natural, conversational spoken response.

**Output Formatting (Voice Mode)**:
- Keep responses concise and conversational
- Speak naturally, as you would in a phone call
- Say "9 degrees Celsius" NOT "9°C"
- Say "about 10 kilometers per hour" NOT "10 kph"

---

[Agent's original instructions remain completely intact]
```

---

### **3. Prompt Budget Manager** (`modules/conversations/prompt_budget.py`)

**Primary Role**: Ensures prompts fit within model context windows.

**Key Classes**:
- `PromptBudgetConfig`: Defines token limits per section
- `PromptBudgetManager`: Enforces limits, scales dynamically, truncates intelligently

**Dynamic Scaling**:
```python
# modules/conversations/prompt_budget.py (line 120)
def _scale_config_for_context_window(self, context_window: int) -> PromptBudgetConfig:
    """
    Scale budget based on model's context window.
    
    - Small models (< 8K):   1.0x scale (conservative)
    - Medium models (< 32K): 1.5x scale
    - Large models (< 128K): 2.5x scale
    - XL models (128K+):     4.0x scale (use full capacity)
    """
```

**Budget Allocation** (Base):
- `system_prompt`: 2000 tokens
- `ecosystem_prompt`: 1500 tokens
- `agent_instructions`: 3000 tokens (increased for complex agents)
- `memory_context`: 500 tokens
- `tool_descriptions`: 2000 tokens (increased for tool-heavy agents)
- `structured_output_instructions`: 1500 tokens

**Total Base Budget**: ~10,500 tokens (scales up to 4x for large models)

**Code Reference**:
```python
# modules/conversations/prompt_budget.py (line 200)
def enforce_budget(
    self,
    system_prompt: str = "",
    ecosystem_prompt: str = "",
    agent_instructions: str = "",
    memory_context: str = "",
    tool_descriptions: str = "",
    structured_output_instructions: str = ""
) -> Dict[str, Any]:
    """
    Enforce token budget across all prompt sections.
    
    Priority order (highest to lowest):
    1. Agent Instructions (core identity)
    2. System Prompt (global policies)
    3. Ecosystem Prompt (tenant context)
    4. Tool Descriptions (capabilities)
    5. Memory Context (nice-to-have)
    6. Structured Output (optional)
    
    Returns:
        Dict with budgeted sections and metadata
    """
```

---

### **4. Cascading Configuration** (`modules/cascading_config.py`)

**Primary Role**: Hierarchical configuration inheritance.

**Configuration Hierarchy**:
```
System (Ecosystem 1, Admin)
    ↓ Inherits
Ecosystem (Tenant-specific)
    ↓ Overrides
Agent (Instance-specific)
```

**Key Prompts**:
1. **System Prompt** (`ecosystem.system_prompt`):
   - Global policies, ethical guidelines
   - Applies to ALL agents in ALL ecosystems
   - Defined in Ecosystem 1 (admin)
   - Example: "Always prioritize user privacy. Never disclose API keys."

2. **Ecosystem Prompt** (`ecosystem.ecosystem_prompt`):
   - Tenant-specific context, branding, policies
   - Applies to ALL agents in THIS ecosystem
   - Example: "You work for Acme Corp. Our brand voice is friendly and professional."

3. **Agent Instructions** (`agent.instructions` or `agent.persona`):
   - Agent-specific role, responsibilities, behavior
   - Most specific, highest priority
   - Example: "You are Admin Agent. Handle escalations and generate reports."

**Code Reference**:
```python
# modules/cascading_config.py (line 50)
def get_all_settings_for_ecosystem(self, ecosystem_id: int) -> Dict[str, Any]:
    """
    Get complete cascaded settings for an ecosystem.
    
    Merges:
    1. System defaults (from admin ecosystem)
    2. Ecosystem overrides
    
    Returns unified configuration dictionary.
    """
```

---

### **5. Memory Store** (`modules/conversations/memory_store.py`)

**Primary Role**: Retrieve relevant memories for context injection.

**Memory Search Flow**:
1. User message arrives
2. Extract query (user input + recent context)
3. Generate embedding of query
4. Search vector DB for similar memories
5. Rank by relevance and recency
6. Inject top N memories into prompt

**Memory Scopes**:
- `session`: Current conversation only
- `user`: All conversations with this user
- `all`: All conversations in ecosystem (for agents)

**Code Reference**:
```python
# modules/conversations/memory_store.py (line 150)
async def search_memories(
    self,
    query: str,
    user_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    limit: int = 5,
    min_relevance: float = 0.7
) -> List[Dict[str, Any]]:
    """
    Search for relevant memories using vector similarity.
    
    Returns memories sorted by:
    1. Relevance score (cosine similarity)
    2. Recency (newer memories ranked higher)
    3. Importance (user-defined weight)
    """
```

**Memory Injection Format**:
```
## What I Remember About You

Based on our past conversations, here's what I know:

**Memory 1** (Relevance: 0.92, 2 days ago)
You prefer Python over JavaScript for backend development.

**Memory 2** (Relevance: 0.88, 1 week ago)
Your main project is a real-time chat application using WebSockets.

**Memory 3** (Relevance: 0.85, 3 days ago)
You're working on implementing Redis caching for performance optimization.
```

---

### **6. Tool Registry** (`modules/tools/tool_registry.py`)

**Primary Role**: Manage available tools and generate descriptions.

**Tool Description Format**:
```yaml
Tool: tavily_search_tool
Description: Search the web for current information using Tavily
Input Schema:
  - query (string, required): Search query
  - search_depth (string, optional): "basic" or "advanced"
Returns: Search results with titles, URLs, and snippets
```

**Tool Deduplication**:
- Removes duplicate tools by name
- Preserves most recent version
- Logs when duplicates are removed

**Code Reference**:
```python
# modules/conversations/graph_factory.py (line 31)
def deduplicate_tools(tools: List[BaseTool]) -> List[BaseTool]:
    """
    Deduplicate tools by name, keeping the most recent version.
    
    This prevents token waste from duplicate tool descriptions
    and ensures agents have access to the latest tool implementations.
    """
```

---

### **7. Structured Output Instructions** (`modules/conversations/prompt_templates.py`)

**Primary Role**: Guide models to produce structured JSON output.

**When Used**:
- `agent.response_format == "json"`: Always enabled
- `agent.response_format == "auto"`: Check `agent.settings.use_structured_output`
- `agent.response_format == "text"`: Never enabled

**Output Schema** (`AgentResponse`):
```json
{
  "message": "Human-readable response text",
  "artifacts": [
    {
      "artifact_id": "unique-id",
      "display_type": "code|table|chart|image|file",
      "title": "Artifact Title",
      "data": {...}
    }
  ],
  "tools_used": ["tool_name_1", "tool_name_2"],
  "confidence": 0.95,
  "reasoning": "Optional chain of thought"
}
```

**Concise vs Full Instructions**:
- **Concise** (~400 tokens): Used by default, saves tokens
- **Full** (~1500 tokens): Detailed examples, use for complex scenarios

**Code Reference**:
```python
# modules/conversations/prompt_templates.py (line 469)
CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS = """
You can optionally return structured output...
[Compact format with minimal examples]
"""
```

---

## 🔄 **PROMPT CONSTRUCTION FLOW**

### **Step-by-Step Process**

#### **Step 1: Initialize Context**
```python
# Entry point: graph_executor.py (line 41)
async def execute_turn(
    self,
    conversation: Conversation,
    user_message: str,
    user: User,
    metadata: Optional[Dict[str, Any]] = None
):
    # Build or retrieve LangGraph
    # Invoke with user message
    # Stream responses back to frontend
```

#### **Step 2: Prepare Prompt** (`prepare_prompt_with_memory`)
```python
# graph_factory.py (line 257)

# 2a. Load agent and ecosystem
agent = self.db.query(Agent).filter(Agent.id == state["agent_id"]).first()
ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()

# 2b. Extract cascading prompts
system_prompt = ecosystem.system_prompt or ""
ecosystem_prompt = ecosystem.ecosystem_prompt or ""
base_prompt = agent.instructions or agent.persona or "You are a helpful AI assistant."
```

#### **Step 3: Detect Modality** (NEW)
```python
# graph_factory.py (line 307-334)

# Check last user message for content_type
messages = state.get("messages", [])
for msg in reversed(messages):
    if hasattr(msg, 'role') and msg.role == "user":
        content_type = getattr(msg, 'content_type', None)
        if content_type:
            modality_type = ModalityPromptAugmentor.get_modality_from_content_type(content_type)
            break

# Augment base prompt if non-text modality
if modality_type and modality_type != ModalityType.TEXT:
    base_prompt = ModalityPromptAugmentor.augment_system_prompt(
        base_prompt=base_prompt,
        modality=modality_type,
        include_output_guidance=True
    )
```

#### **Step 4: Search Memories**
```python
# graph_factory.py (line 336-380)

if state.get("memory_scope") != "none":
    # Extract search query from recent messages
    search_query = _extract_memory_search_query(state)
    
    # Search vector DB for relevant memories
    memories = await memory_store.search_memories(
        query=search_query,
        user_id=user_id,
        agent_id=agent_id,
        limit=5
    )
    
    # Format memories for injection
    memory_context = format_memories_for_prompt(memories)
```

#### **Step 5: Collect Tool Descriptions**
```python
# graph_factory.py (line 226-240)

# Get all available tools for this agent
all_tools = self.tool_adapter.get_tools_for_agent(
    agent_id=agent.id,
    ecosystem_id=agent.ecosystem_id
)

# Deduplicate tools by name
all_tools = deduplicate_tools(all_tools)

# Generate tool descriptions
tool_descriptions = "\n\n".join([
    f"Tool: {tool.name}\nDescription: {tool.description}\n"
    for tool in all_tools
])
```

#### **Step 6: Add Structured Output Instructions** (if enabled)
```python
# graph_factory.py (line 340-348)

structured_output_instructions = ""
use_structured_output = self._should_use_structured_output(agent)

if use_structured_output:
    from modules.conversations.prompt_templates import CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS
    structured_output_instructions = CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS
```

#### **Step 7: Enforce Budget**
```python
# graph_factory.py (line 350-402)

# Initialize budget manager with model's context window
budget_manager = PromptBudgetManager(
    provider=agent.provider,
    model=agent.model,
    total_budget=model_context_window
)

# Enforce budget across all sections
budgeted = budget_manager.enforce_budget(
    system_prompt=system_prompt,
    ecosystem_prompt=ecosystem_prompt,
    agent_instructions=base_prompt,  # Includes modality augmentation
    memory_context=memory_context,
    tool_descriptions=tool_descriptions,
    structured_output_instructions=structured_output_instructions
)

# Log budget breakdown
logger.info(
    f"Prompt assembled: {budgeted['total_tokens']} tokens "
    f"({budgeted['budget_used_pct']:.1f}% of budget)"
)
```

#### **Step 8: Assemble Final Prompt**
```python
# graph_factory.py (line 361-382)

# Combine sections in cascading order
full_prompt_parts = []

if budgeted.get("system_prompt"):
    full_prompt_parts.append(budgeted["system_prompt"])

if budgeted.get("ecosystem_prompt"):
    full_prompt_parts.append(budgeted["ecosystem_prompt"])

if budgeted.get("agent_instructions"):
    full_prompt_parts.append(budgeted["agent_instructions"])

if budgeted.get("memory_context"):
    full_prompt_parts.append(budgeted["memory_context"])

if budgeted.get("tool_descriptions"):
    full_prompt_parts.append(budgeted["tool_descriptions"])

if budgeted.get("structured_output_instructions"):
    full_prompt_parts.append(budgeted["structured_output_instructions"])

full_prompt = "\n\n".join(full_prompt_parts)
```

#### **Step 9: Send to LLM**
```python
# The assembled prompt is passed to the LLM provider
# via LangGraph's workflow execution
```

---

## 🎛️ **CONFIGURATION INFLUENCE POINTS**

### **What Influences Prompt Construction?**

| **Configuration** | **Location** | **Influences** | **Priority** |
|-------------------|--------------|----------------|--------------|
| `ecosystem.system_prompt` | Database (Ecosystem 1) | Global policies, ethics | High |
| `ecosystem.ecosystem_prompt` | Database (per ecosystem) | Tenant context, branding | High |
| `agent.instructions` | Database (per agent) | Agent role, behavior | **Highest** |
| `agent.response_format` | Database (per agent) | Structured output enabled | Medium |
| `agent.settings.use_structured_output` | Database (per agent) | Structured output (auto mode) | Medium |
| `agent.provider` | Database (per agent) | Context window detection | High |
| `agent.model` | Database (per agent) | Context window detection | High |
| `message.content_type` | Runtime (per message) | Modality detection | **Critical** |
| `state.memory_scope` | Runtime (per conversation) | Memory search scope | Medium |
| `conversation.langgraph_thread_id` | Database (per conversation) | History loading | High |
| `PromptBudgetConfig` | Code (configurable) | Token limits per section | High |
| `MODALITY_CONTEXTS` | Code (`modality_prompts.py`) | Voice/video guidance | Medium |
| `MODALITY_OUTPUT_GUIDANCE` | Code (`modality_prompts.py`) | Output formatting rules | Medium |

---

## 🔍 **DEBUGGING PROMPT CONSTRUCTION**

### **Enable Debug Logging**

Set log level to `DEBUG` to see full prompt preview:

```python
# In your environment or config
LOGGING_LEVEL=DEBUG
```

**Debug Output**:
```
╔══════════════════════════════════════════════════════════════════════
║ PROMPT PREVIEW (Agent: Admin Agent)
║ Total: 8,543 tokens | Budget: 32,000
╠══════════════════════════════════════════════════════════════════════
║ BEGINNING (first 500 chars):
║ [System Prompt from Ecosystem 1]
║ You are part of the LaborForge AI ecosystem...
║ ...
║ END (last 200 chars):
║ ...Remember to use tools when needed to get accurate information.
╚══════════════════════════════════════════════════════════════════════
```

### **Check Budget Breakdown**

**Logs include**:
```
INFO: Prompt assembled: 8543 tokens (26.7% of budget)
INFO: Token breakdown: system_prompt: 450 tokens | ecosystem_prompt: 320 tokens | 
      agent_instructions: 5200 tokens | memory_context: 280 tokens | 
      tool_descriptions: 1800 tokens | structured_output_instructions: 493 tokens
```

### **Common Issues**

#### **Issue: Agent instructions truncated**
**Symptom**: Agent doesn't follow complex instructions
**Cause**: `agent.instructions` exceeds budget (default 3000 tokens)
**Solution**: 
- Increase `PromptBudgetConfig.agent_instructions`
- Or use a larger model (auto-scales budget)
- Or simplify agent instructions

#### **Issue: Tool descriptions missing**
**Symptom**: Agent doesn't use available tools
**Cause**: Budget exhausted before tool descriptions
**Solution**:
- Reduce other sections (memory, structured output)
- Increase `PromptBudgetConfig.tool_descriptions`
- Use tool deduplication (automatic)

#### **Issue: Modality context not applied**
**Symptom**: Voice agent outputs "9°C" instead of "9 degrees Celsius"
**Cause**: `message.content_type` not set to "voice"
**Solution**:
- Ensure voice messages have `content_type="voice"`
- Check modality detection logs: `Detected modality: VOICE`

#### **Issue: Memory context empty**
**Symptom**: Agent doesn't remember past conversations
**Cause**: Memory scope set to "none" or no memories exist
**Solution**:
- Check `conversation.memory_scope` (should be "session", "user", or "all")
- Verify memories are being saved (check `agent_memories` table)
- Check embedding generation (requires embedding model configured)

---

## 🚀 **EXTENDING THE SYSTEM**

### **Adding a New Modality**

**Example: Adding AR (Augmented Reality) Mode**

1. **Define Modality Type**:
```python
# modules/conversations/modality_prompts.py
class ModalityType(str, Enum):
    TEXT = "text"
    VOICE = "voice"
    VIDEO = "video"
    AR = "ar"  # NEW
```

2. **Add Context and Guidance**:
```python
MODALITY_CONTEXTS = {
    # ... existing ...
    ModalityType.AR: """
[AR MODE] You are in an augmented reality environment. The user can see 
virtual objects overlaid on their physical world and expects spatial awareness.
""".strip()
}

MODALITY_OUTPUT_GUIDANCE = {
    # ... existing ...
    ModalityType.AR: """
**Output Formatting**:
- Reference spatial positions (left, right, above, below)
- Use distance measurements naturally ("about 2 meters away")
- Guide user attention to virtual objects
- Be aware of physical space constraints
""".strip()
}
```

3. **Update Content Type Detection**:
```python
# modules/conversations/modality_prompts.py
@staticmethod
def get_modality_from_content_type(content_type: Optional[str]) -> ModalityType:
    # ... existing ...
    elif content_type_lower in ["ar", "augmented_reality", "mixed_reality"]:
        return ModalityType.AR
```

4. **Done!** The system will automatically:
   - Detect AR messages
   - Augment prompts with AR context
   - Apply AR output guidance

### **Adding a New Prompt Section**

**Example: Adding "Project Context"**

1. **Extend Budget Config**:
```python
# modules/conversations/prompt_budget.py
@dataclass
class PromptBudgetConfig:
    # ... existing ...
    project_context: int = 1000  # NEW
```

2. **Add to Budget Enforcement**:
```python
# modules/conversations/prompt_budget.py
def enforce_budget(
    self,
    # ... existing params ...
    project_context: str = ""  # NEW
) -> Dict[str, Any]:
    sections.append(("project_context", project_context, self.config.project_context))
```

3. **Inject in Graph Factory**:
```python
# modules/conversations/graph_factory.py
# In prepare_prompt_with_memory():

# Load project context
project_context = ""
if agent.settings and agent.settings.get("project_id"):
    project = load_project(agent.settings["project_id"])
    project_context = f"## Current Project\n\n{project.description}"

# Add to budget enforcement
budgeted = budget_manager.enforce_budget(
    # ... existing params ...
    project_context=project_context  # NEW
)

# Add to final prompt
if budgeted.get("project_context"):
    full_prompt_parts.append(budgeted["project_context"])
```

---

## 📊 **PERFORMANCE CONSIDERATIONS**

### **Token Usage**

**Typical Prompt Sizes**:
- **Simple agent** (no tools, no memory): ~2,000-3,000 tokens
- **Standard agent** (few tools, session memory): ~5,000-8,000 tokens
- **Complex agent** (many tools, full memory, structured output): ~10,000-15,000 tokens
- **Admin Agent** (all features): ~15,000-20,000 tokens

**Cost Impact**:
- Every token in the prompt costs money (input tokens)
- Larger prompts = higher cost per message
- Budget management prevents runaway costs

### **Optimization Strategies**

1. **Use Concise Structured Output** (default): Saves ~1,100 tokens
2. **Deduplicate Tools** (automatic): Saves ~500-2,000 tokens
3. **Limit Memory Context**: Use `memory_scope="session"` instead of "all"
4. **Simplify Agent Instructions**: Remove unnecessary details
5. **Use Appropriate Models**: Small models for simple tasks, large for complex

### **Caching Opportunities**

**What's Cached**:
- Provider instances (by ecosystem, provider, model)
- LangGraph instances (by conversation thread ID)
- Model context window detection results

**What's NOT Cached**:
- Memory search results (always fresh)
- Tool descriptions (may change as tools are registered)
- Modality detection (depends on current message)

---

## 🧪 **TESTING**

### **Test Modality Prompts**

```bash
# Run modality prompt test suite
docker exec -it laborforge-dev-api-1 python tests/test_modality_prompts.py
```

**Tests**:
- ✅ Voice mode augmentation (base prompt preserved)
- ✅ Video mode augmentation (base prompt preserved)
- ✅ Text mode (minimal augmentation)
- ✅ Content type detection (voice, audio, video, webcam, text, null)
- ✅ User message augmentation (optional)

### **Test Prompt Budget**

```python
# Example test
from modules.conversations.prompt_budget import PromptBudgetManager, PromptBudgetConfig

# Initialize with small context window
budget_manager = PromptBudgetManager(
    provider="ollama",
    model="llama3.2",
    total_budget=8000  # Small model
)

# Test budget enforcement
result = budget_manager.enforce_budget(
    system_prompt="..." * 500,  # ~500 tokens
    agent_instructions="..." * 5000,  # ~5000 tokens (EXCEEDS BUDGET)
    tool_descriptions="..." * 2000  # ~2000 tokens
)

# Check truncation
assert result["truncated_sections"] == ["agent_instructions"]
assert result["total_tokens"] <= 8000
```

---

## 📖 **RELATED DOCUMENTATION**

### **Core Architecture**
- [`docs/architecture/ARCHITECTURE.md`](ARCHITECTURE.md) - Overall system architecture
- [`docs/architecture/CONVERSATION_FLOW_ANALYSIS.md`](CONVERSATION_FLOW_ANALYSIS.md) - Message flow
- [`docs/features/LANGGRAPH_IMPLEMENTATION.md`](../features/LANGGRAPH_IMPLEMENTATION.md) - LangGraph execution

### **Prompt Components**
- [`docs/features/MODALITY_PROMPT_SYSTEM.md`](../features/MODALITY_PROMPT_SYSTEM.md) - Modality awareness (NEW)
- [`docs/architecture/modules/api/agents.md`](modules/api/agents.md) - Agent configuration
- [`docs/architecture/cascading_config.md`](modules/cascading_config.md) - Configuration hierarchy

### **Memory & Context**
- [`docs/features/MEMORY_SYSTEM.md`](../features/MEMORY_SYSTEM.md) - Long-term memory
- [`docs/features/RAG_CHUNKING_REPAIR_SUMMARY.md`](../features/RAG_CHUNKING_REPAIR_SUMMARY.md) - RAG pipeline

### **Tools & Capabilities**
- [`docs/architecture/DYNAMIC_TOOL_LOADING.md`](DYNAMIC_TOOL_LOADING.md) - Tool system
- [`docs/architecture/SEMANTIC_TOOL_SELECTION.md`](SEMANTIC_TOOL_SELECTION.md) - Intelligent tool selection

---

## ✅ **CHECKLIST: Understanding Dynamic Prompt Construction**

- [ ] I understand the 7-layer prompt assembly pipeline
- [ ] I know how cascading configuration works (System → Ecosystem → Agent)
- [ ] I understand modality detection and augmentation
- [ ] I can explain token budget enforcement and priorities
- [ ] I know how memory search and injection works
- [ ] I understand tool description generation and deduplication
- [ ] I can debug prompt construction using logs
- [ ] I know how to extend the system (new modalities, new sections)
- [ ] I understand performance implications and optimization strategies

---

## 🎯 **KEY TAKEAWAYS**

1. **Every agent interaction uses dynamic prompt construction** - it's foundational
2. **Prompts are assembled from 7 layers** in a specific cascading order
3. **Modality awareness is automatic** - detects from `message.content_type`
4. **Budget management prevents token overflow** - scales with model size
5. **Agent instructions have highest priority** - won't be truncated first
6. **System is extensible** - easy to add new modalities or sections
7. **Debug logging is comprehensive** - use `DEBUG` level to inspect prompts
8. **Testing infrastructure exists** - use it to validate changes

---

**This is core functionality. Understanding this system is essential for working with LaborForge AI agents.**

For questions or clarifications, refer to the code references throughout this document or consult:
- `modules/conversations/graph_factory.py` (primary orchestration)
- `modules/conversations/modality_prompts.py` (modality system)
- `modules/conversations/prompt_budget.py` (budget management)
- `modules/cascading_config.py` (configuration hierarchy)

