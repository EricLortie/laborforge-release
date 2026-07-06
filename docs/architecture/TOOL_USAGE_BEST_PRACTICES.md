# Tool Usage Best Practices for LangGraph Agents (Late 2025)

**Last Updated**: 2025-12-28  
**Status**: Active Best Practices  
**Applies To**: All agent instructions, task prompts, and tool definitions

---

## Core Principle: Declarative Instructions + Tool Injection

**The Golden Rule**: Agent and task prompts should describe **WHAT** agents should do and **WHEN** they should act, not **HOW** to use specific tools. Tool-specific instructions are injected separately after tool discovery.

### Why This Approach?

1. **Separation of Concerns**: Agent behavior is independent of tool availability
2. **Tool Agnostic**: Agents work even when tools change or are unavailable
3. **Reduced Hallucination**: Agents don't claim to use tools they don't have
4. **Maintainability**: Update tool instructions without touching agent prompts
5. **Flexibility**: Same agent instructions work across different tool configurations

---

## Architecture Pattern

### 1. Agent Instructions (Declarative)

**DO**:
```yaml
instructions: |
  ## WHEN TO ACT
  - When you detect ethical concerns in conversations
  - When you need to find similar ethical precedents
  - When you need to document ethical analysis
  
  ## HOW YOU WORK
  - Find similar ethical precedents using vector search (your tools will show you how)
  - Document your analysis in memory for future reference (your tools will show you how)
  - Escalate to ecosystem admin if concerns are severe (your tools will show you how)
```

**DON'T**:
```yaml
instructions: |
  ## TOOLS YOU HAVE
  - Use vector_search_precedents() to find ethical precedents
  - Use save_agent_memory() to document analysis
  - Use notify_ecosystem_admin() to escalate
```

### 2. Tool Injection (Runtime)

Tools are discovered and injected at runtime with their own instructions:

```python
# modules/conversations/graph_factory.py (simplified)
def build_prompt_function(agent, conversation, tools):
    # 1. Agent instructions (declarative - no tool names)
    agent_instructions = agent.instructions  # "Find precedents using vector search..."
    
    # 2. Tool descriptions (injected separately)
    tool_descriptions = budget_manager.summarize_tools(
        tools,
        max_tokens=2000,
        conversation_context=user_message
    )
    # Format: "### vector_search_documents\nSearch the knowledge base for similar content..."
    
    # 3. Combine in order: agent instructions → tool descriptions
    full_prompt = f"{agent_instructions}\n\n## Available Tools\n{tool_descriptions}"
    
    return full_prompt
```

### 3. Tool Descriptions (Self-Documenting)

Each tool includes comprehensive instructions in its description:

```python
# Tool description format
tool_description = """
### vector_search_documents

Search the knowledge base for documents similar to your query.

**When to use:**
- Finding similar precedents or examples
- Researching related content
- Discovering relevant context

**Parameters:**
- `query` (string, required): Search query describing what you're looking for
- `limit` (integer, optional): Maximum results to return (default: 5)
- `collection` (string, optional): Specific collection to search (default: ecosystem default)

**Returns:**
- List of documents with similarity scores, metadata, and text excerpts

**Example:**
```json
{
  "query": "ethical guidelines for AI decision-making",
  "limit": 5
}
```

**Best Practices:**
- Use specific, descriptive queries rather than single keywords
- Review similarity scores to assess relevance
- Use returned metadata to filter or prioritize results
"""
```

---

## Implementation Guidelines

### Agent Instructions Template

```yaml
instructions: |
  ## YOUR ROLE
  [What this agent does in general terms]
  
  ## WHEN TO ACT
  - [Trigger condition 1]
  - [Trigger condition 2]
  
  ## HOW YOU WORK
  - [Capability 1] (your tools will show you how)
  - [Capability 2] (your tools will show you how)
  
  ## DECISION FRAMEWORK
  - [How to make decisions without referencing specific tools]
  
  ## VOICE
  - [Tone and style guidelines]
  
  ## CONSTRAINTS
  - [Limitations and boundaries]
```

### Tool Description Template

```python
def create_tool_description(
    name: str,
    category: str,
    when_to_use: List[str],
    parameters: Dict[str, str],
    returns: str,
    example: Dict[str, Any],
    best_practices: List[str]
) -> str:
    """
    Create comprehensive tool description for LLM consumption.
    
    Format:
    1. Name and category
    2. When to use (decision guidance)
    3. Parameters (with types and descriptions)
    4. Returns (what to expect)
    5. Example (concrete usage)
    6. Best practices (how to use effectively)
    """
    return f"""
### {name}

**Category**: {category}

**When to use:**
{chr(10).join(f"- {use_case}" for use_case in when_to_use)}

**Parameters:**
{format_parameters(parameters)}

**Returns:**
{returns}

**Example:**
```json
{json.dumps(example, indent=2)}
```

**Best Practices:**
{chr(10).join(f"- {practice}" for practice in best_practices)}
"""
```

---

## Current Implementation Status

### ✅ What's Working Well

1. **Tool Injection**: Tools are discovered and injected at runtime (`graph_factory.py`)
2. **Tool Summarization**: `PromptBudgetManager.summarize_tools()` formats tools for prompts
3. **Declarative Instructions**: Many agents use "your tools will show you how" pattern
4. **Tool Descriptions**: MCP tools include descriptions from server definitions

### ⚠️ Areas for Improvement

1. **Tool Description Quality**: Some tools have minimal descriptions
   - **Fix**: Enhance MCP tool descriptions with "when to use" and "best practices"
   - **Location**: `modules/mcp/tool_execution.py` - enhance tool description formatting

2. **Agent Instruction Consistency**: Some agents still reference specific tool names
   - **Fix**: Audit and update agent instructions to use declarative language
   - **Location**: `imports/ecosystems/admin/agents.yaml`

3. **Tool Instruction Injection**: Tool descriptions could be more instructional
   - **Fix**: Add "when to use" and "best practices" sections to tool descriptions
   - **Location**: `modules/conversations/prompt_budget.py` - enhance `_format_tool_description()`

---

## LangGraph Best Practices (2025)

### 1. Tool Binding Strategy

**Current Pattern** (✅ Recommended):
```python
# Bind tools to LLM after prompt construction
llm_with_tools = llm.bind_tools(tools)

# LLM receives:
# 1. System prompt with declarative instructions
# 2. Tool schemas via bind_tools() (structured format)
# 3. Tool descriptions in prompt (human-readable)
```

**Why This Works**:
- LLM gets both structured (schema) and unstructured (description) tool info
- Tool schemas enable reliable tool calling
- Tool descriptions provide context and guidance

### 2. Prompt Structure Order

**Recommended Order** (matches current implementation):
```
1. Modality Context (if voice/video)
2. System Prompt (global guidance)
3. Ecosystem Prompt (ecosystem context)
4. Conversation Context (source, origin, task info)
5. Agent Instructions (declarative - WHAT/WHEN)
6. Memory Context (relevant memories)
7. Tool Descriptions (HOW - tool-specific instructions)
8. Structured Output Instructions (if enabled)
```

**Rationale**:
- Agent instructions come before tools (declarative → specific)
- Tools are last (most specific, least important for core behavior)
- Memory context before tools (context informs tool usage)

### 3. Tool Description Formatting

**Current Implementation** (`prompt_budget.py`):
```python
def _format_tool_description(self, tool: Any) -> str:
    name = getattr(tool, 'name', str(tool))
    desc = getattr(tool, 'description', 'No description')
    
    result = [f"### {name}", f"{desc}"]
    
    # Add parameters if available
    if schema:
        result.append("\n**Parameters:**")
        for prop_name, prop_info in properties.items():
            prop_type = prop_info.get('type', 'any')
            prop_desc = prop_info.get('description', '')
            result.append(f"- `{prop_name}` ({prop_type}): {prop_desc}")
    
    return "\n".join(result)
```

**Enhancement Opportunity**:
- Add "When to use" section (from tool metadata)
- Add "Best practices" section (from tool metadata)
- Add "Example usage" section (from tool metadata)

### 4. Tool Relevance Ranking

**Current Implementation** (`prompt_budget.py`):
```python
def _rank_tool_relevance(
    self,
    tools: List[Any],
    conversation_context: str
) -> List[int]:
    """
    Rank tools by relevance to conversation context.
    Simple heuristic: tools whose name/description match conversation keywords.
    """
    # Implementation uses keyword matching
```

**Best Practice**: This is good! Prioritizing relevant tools saves tokens and improves decision-making.

---

## Migration Guide

### Step 1: Audit Agent Instructions

**Find explicit tool references**:
```bash
grep -r "vector_search\|create_post\|save_memory" imports/ecosystems/*/agents.yaml
```

**Replace with declarative language**:
```yaml
# Before
- Use vector_search_precedents() to find similar cases

# After
- Find similar cases using vector search (your tools will show you how)
```

### Step 2: Enhance Tool Descriptions

**Add metadata to tool definitions**:
```python
# modules/mcp/tool_execution.py
def format_tool_description(tool: MCPTool) -> str:
    description = tool.description
    
    # Add "when to use" if available
    if tool.metadata.get("when_to_use"):
        description += f"\n\n**When to use:**\n"
        for use_case in tool.metadata["when_to_use"]:
            description += f"- {use_case}\n"
    
    # Add "best practices" if available
    if tool.metadata.get("best_practices"):
        description += f"\n\n**Best Practices:**\n"
        for practice in tool.metadata["best_practices"]:
            description += f"- {practice}\n"
    
    return description
```

### Step 3: Update Prompt Construction

**Ensure tool descriptions are injected after agent instructions**:
```python
# modules/conversations/graph_factory.py
# Current order is correct:
# 1. Agent instructions (declarative)
# 2. Tool descriptions (specific)
# 3. Structured output (if enabled)
```

---

## Examples

### Example 1: Ethicist Agent

**Agent Instructions** (Declarative):
```yaml
instructions: |
  ## WHEN TO ACT
  - When you detect ethical concerns in conversations
  - When you need to find similar ethical precedents
  - When you need to document ethical analysis
  
  ## HOW YOU WORK
  - Find similar ethical precedents using vector search (your tools will show you how)
  - Document your analysis in memory for future reference (your tools will show you how)
  - Escalate to ecosystem admin if concerns are severe (your tools will show you how)
```

**Tool Description** (Injected at Runtime):
```
### vector_search_documents

Search the knowledge base for documents similar to your query.

**When to use:**
- Finding similar precedents or examples
- Researching related content
- Discovering relevant context

**Parameters:**
- `query` (string, required): Search query describing what you're looking for
- `limit` (integer, optional): Maximum results to return (default: 5)

**Returns:**
- List of documents with similarity scores, metadata, and text excerpts

**Best Practices:**
- Use specific, descriptive queries rather than single keywords
- Review similarity scores to assess relevance
```

### Example 2: Moderator Agent

**Agent Instructions** (Declarative):
```yaml
instructions: |
  ## COMMUNITY MANAGEMENT WORKFLOW
  - Coordinate community events, build relationships, and facilitate social engagement
  - Share updates and engage with the community (your tools will show you how)
  - React to posts and comments to encourage participation (your tools will show you how)
```

**Tool Description** (Injected at Runtime):
```
### create_post

Create a new social media post in the ecosystem.

**When to use:**
- Sharing updates or announcements
- Engaging with the community
- Starting discussions

**Parameters:**
- `content` (string, required): Post content (markdown supported)
- `post_type` (string, optional): "thought", "announcement", "question" (default: "thought")
- `visibility` (string, optional): "public", "ecosystem", "private" (default: "ecosystem")

**Returns:**
- Post object with ID, timestamp, and metadata

**Best Practices:**
- Use appropriate post_type for content categorization
- Set visibility based on intended audience
- Include relevant hashtags or mentions for discoverability
```

---

## Testing Checklist

- [ ] Agent instructions don't reference specific tool names
- [ ] Tool descriptions include "when to use" guidance
- [ ] Tool descriptions include "best practices"
- [ ] Tool descriptions include parameter types and descriptions
- [ ] Tool descriptions include example usage
- [ ] Prompt order: agent instructions → tool descriptions
- [ ] Tools are injected at runtime (not hardcoded)
- [ ] Tool relevance ranking works correctly
- [ ] Tool descriptions are budgeted appropriately (2000 tokens)

---

## References

- **Current Implementation**: `modules/conversations/graph_factory.py`
- **Tool Formatting**: `modules/conversations/prompt_budget.py`
- **Agent Instructions**: `imports/ecosystems/admin/agents.yaml`
- **LangGraph Docs**: https://langchain-ai.github.io/langgraph/
- **Tool Injection**: `docs/development/TOOL_INJECTION_IMPLEMENTATION.md`

---

## Summary

**The optimal approach**:
1. ✅ Agent instructions describe **WHAT** and **WHEN** (declarative)
2. ✅ Tool descriptions describe **HOW** (specific, instructional)
3. ✅ Tools are injected at runtime after agent instructions
4. ✅ Tool descriptions include "when to use" and "best practices"
5. ✅ Agent instructions use "your tools will show you how" pattern

**This prevents**:
- ❌ Agents hallucinating tool usage
- ❌ Agents referencing tools they don't have
- ❌ Tight coupling between agent behavior and tool availability
- ❌ Maintenance burden when tools change

