# Prompt System Architecture

## How Agent Prompts Are Constructed

**Version**: 2.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

The platform assembles agent prompts from multiple layers: system, ecosystem, agent, tools, and memory. This document explains how prompts are prioritized, assembled, and budgeted.

---

## Prompt Components

| Component | Source | Scope | Token Budget |
|-----------|--------|-------|--------------|
| System prompt | `ecosystems.system_prompt` | Platform-wide | ~800 |
| Ecosystem prompt | `ecosystems.ecosystem_prompt` | Per-ecosystem | ~600 |
| Agent instructions | `agents.instructions` | Per-agent | ~3000 |
| Tool descriptions | MCP + tool registry | Per-agent | ~2000 |
| Memory context | Memory store | Per-conversation | ~500 |
| Structured output | Settings | Per-agent | ~400 |

---

## Cascading Order

Prompts cascade from specific to general:

```
Agent instructions (highest priority)
    ↓
Ecosystem prompt
    ↓
System prompt (admin ecosystem fallback)
```

If a level is not set, it falls back to the next level. System prompt ultimately falls back to admin ecosystem (ID 1).

---

## Assembly Process

### Step 1: Load Components

```python
system_prompt = cascading_config.get_system_prompt(ecosystem_id)
ecosystem_prompt = cascading_config.get_ecosystem_prompt(ecosystem_id)
agent_instructions = agent.instructions
```

### Step 2: Assemble Tool Prompts

```python
tool_prompts = ToolPromptManager.assemble_tool_prompts_for_system_prompt(
    agent_id, db_session
)
```

**Tool Prompt Structure**:
```
--- Tool Name ---
When to use: [when_to_use_prompt]
How to use: [how_to_use_prompt]
System Note: [system_prompt_addition]
Capabilities: [capability1, capability2]
```

### Step 3: Apply Modality Augmentation

For voice/avatar modes:
```python
augmented = ModalityPromptAugmentor.augment_system_prompt(
    base_prompt, ModalityType.VOICE
)
```

### Step 4: Enforce Token Budget

```python
budgeted = budget_manager.enforce_budget(
    system_prompt=system_prompt,
    ecosystem_prompt=ecosystem_prompt,
    agent_instructions=agent_instructions,
    tool_descriptions=tool_prompts,
    memory_context=memory_context
)
```

### Step 5: Build Final Prompt

```
# SYSTEM CONTEXT
[system_prompt]

# ECOSYSTEM CONTEXT
[ecosystem_prompt]

# AGENT INSTRUCTIONS
[agent_instructions]

# MEMORY CONTEXT
[relevant memories]

# TOOL-SPECIFIC INSTRUCTIONS
[tool prompts]

# RESPONSE FORMAT
[structured output if enabled]
```

---

## Token Budget Scaling

Budget scales with model context window:

| Context Window | Prompt Budget | Response Buffer |
|----------------|---------------|-----------------|
| 8k | 7,500 | 500 |
| 32k | 30,000 | 2,000 |
| 128k | 120,000 | 8,000 |

**Truncation Strategy** (when over budget):
1. Oldest memories removed first
2. Tool descriptions summarized
3. Agent instructions truncated
4. System/ecosystem prompts rarely truncated

---

## Token Counting

| Provider | Method | Speed |
|----------|--------|-------|
| OpenAI/OpenRouter | tiktoken `cl100k_base` | ~1ms/1000 tokens |
| Other | ~4 chars per token | ~0.1ms/1000 tokens |

---

## Tool Prompt Integration

Tool prompts cascade:

1. `agent_tool_configs` (per-agent, per-tool)
2. `ecosystem_tool_configs` (ecosystem defaults)
3. `system_tools` (system defaults)

**Fields**:
- `when_to_use_prompt`: When to invoke
- `how_to_use_prompt`: How to call
- `system_prompt_addition`: Extra context

---

## Memory Integration

**Process**:
1. Load memories by `memory_scope` (all, conversation, agent, user)
2. Filter by scope
3. Rank by semantic similarity
4. Inject into prompt

**Budget**: ~500 tokens

---

## Modality Augmentation

| Mode | Augmentation |
|------|--------------|
| Voice | Pacing, tone, audio constraints |
| Avatar | Live2D interaction, visual feedback |
| Text | None (default) |

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/conversations/graph_factory.py` | Prompt assembly |
| `modules/conversations/prompt_budget.py` | Token budgeting |
| `modules/conversations/prompt_templates.py` | Final structure |
| `modules/tool_prompt_manager.py` | Tool prompt assembly |
| `modules/cascading_config.py` | Cascading logic |
| `modules/conversations/modality_prompts.py` | Voice/avatar |

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Prompt too long | Reduce instructions, summarize tools, larger model |
| Missing context | Check cascading, verify tools loaded |
| Conflicting behavior | Review priority hierarchy, avoid contradictions |
| Memory not injected | Check memory_scope setting |

---

## Best Practices

**System Prompt**: Concise, platform-wide capabilities only.

**Ecosystem Prompt**: Domain-specific use case, tone guidelines.

**Agent Instructions**: Specific role, capabilities, response style.

**Tool Prompts**: Clear usage guidance, examples.

**Memory**: Keep concise, avoid redundancy.
