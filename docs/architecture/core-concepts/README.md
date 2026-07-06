# Core Concepts

**Critical System Fundamentals**

This directory contains documentation for **foundational systems** that are essential to understanding how LaborForge works. These are not optional features or implementation details - they are **core architectural concepts** that every developer working with LaborForge should understand.

---

## 📚 **Core Concept Documents**

### **🎯 [Dynamic Prompt Construction](DYNAMIC_PROMPT_CONSTRUCTION.md)** ⭐ **CRITICAL**

**What**: The foundational mechanism for assembling contextual prompts for AI agents.

**Why It Matters**: Every single agent interaction passes through this system. Understanding it is essential for:
- Debugging agent behavior
- Customizing agent capabilities
- Optimizing token usage and costs
- Extending system functionality
- Implementing new modalities (voice, video, AR, VR)

**Topics Covered**:
- 7-layer prompt assembly pipeline
- Cascading configuration (System → Ecosystem → Agent)
- Modality detection and augmentation (text, voice, video)
- Token budget management and dynamic scaling
- Memory search and context injection
- Tool description generation and deduplication
- Structured output instructions
- Debugging and optimization strategies

**Key Files**:
- `modules/conversations/graph_factory.py`
- `modules/conversations/modality_prompts.py`
- `modules/conversations/prompt_budget.py`
- `modules/cascading_config.py`

---

## 🎓 **Learning Path**

For new developers, we recommend understanding core concepts in this order:

### **1. Start Here** (Required)
1. **Dynamic Prompt Construction** (this directory)
   - How prompts are assembled
   - Configuration hierarchy
   - Modality awareness

### **2. Agent Architecture** (Required)
2. [`docs/architecture/modules/api/agents.md`](../modules/api/agents.md)
   - Agent CRUD operations
   - Agent capabilities and settings
   - Ecosystem integration

3. [`docs/features/LANGGRAPH_IMPLEMENTATION.md`](../../features/LANGGRAPH_IMPLEMENTATION.md)
   - LangGraph workflow execution
   - State management
   - Tool calling and memory

### **3. Supporting Systems** (Important)
4. [`docs/features/MEMORY_SYSTEM.md`](../../features/MEMORY_SYSTEM.md)
   - Long-term memory storage
   - Vector search and RAG

5. [`docs/architecture/DYNAMIC_TOOL_LOADING.md`](../DYNAMIC_TOOL_LOADING.md)
   - Tool registration and management
   - Dynamic tool loading

6. [`docs/architecture/MULTI_TENANCY_AND_DYNAMIC_CONFIG.md`](../MULTI_TENANCY_AND_DYNAMIC_CONFIG.md)
   - Ecosystem isolation
   - Configuration cascading

### **4. Advanced Topics** (Optional)
7. Provider system, scheduling, analytics, etc.

---

## 🎯 **What Makes a "Core Concept"?**

A system or mechanism qualifies as a **core concept** if it meets these criteria:

### **Criteria**:
1. **Foundational**: Used by multiple other systems, not an isolated feature
2. **Universal**: Applies to all or most agent interactions
3. **Non-optional**: System cannot function without it
4. **Complex**: Requires deep understanding to work with effectively
5. **High-impact**: Misunderstanding it leads to significant bugs or issues

### **Examples of Core Concepts**:
- ✅ Dynamic Prompt Construction (foundational, universal, complex)
- ✅ Cascading Configuration (foundational, universal, non-optional)
- ✅ LangGraph Execution Flow (foundational, universal, non-optional)
- ✅ Multi-Tenancy and Isolation (foundational, universal, non-optional)

### **Not Core Concepts** (still important, but not foundational):
- ❌ Video Provider Integration (isolated feature)
- ❌ Email Polling (isolated feature)
- ❌ Specific Tool Implementations (isolated features)
- ❌ Deployment Configurations (operational, not architectural)

---

## 📖 **Contributing to Core Concepts**

### **When to Add a New Core Concept Document**:

Add a new document to this directory if:
1. You've implemented or discovered a **foundational system** that isn't documented
2. The system is **used across multiple modules** and is **critical to understand**
3. Existing documentation is scattered or incomplete
4. The system is **complex enough** to warrant dedicated, comprehensive documentation

### **Documentation Standards**:

Core concept documents should:
- ✅ Be **comprehensive** (cover all aspects of the system)
- ✅ Include **architecture diagrams** (visual representation)
- ✅ Provide **code references** (file paths, line numbers, function names)
- ✅ Explain **"why"** not just "what" and "how"
- ✅ Include **debugging guidance** (common issues, solutions)
- ✅ Provide **extension examples** (how to extend the system)
- ✅ Have a **clear learning path** (prerequisites, related docs)

### **Template Structure**:

```markdown
# [System Name]

**Status**: ✅ Production Active | **Core Functionality**
**Last Updated**: [Date]
**Category**: Core System Architecture

## 🎯 OVERVIEW
[What is this system? Why is it critical?]

## 📐 ARCHITECTURE
[Visual diagram + explanation]

## 🔧 CORE COMPONENTS
[Key classes, modules, functions]

## 🔄 [SYSTEM] FLOW
[Step-by-step process]

## 🎛️ CONFIGURATION INFLUENCE POINTS
[What affects behavior?]

## 🔍 DEBUGGING [SYSTEM]
[Common issues, logs, tools]

## 🚀 EXTENDING THE SYSTEM
[How to add features]

## 📊 PERFORMANCE CONSIDERATIONS
[Optimization, costs, trade-offs]

## 🧪 TESTING
[Test suites, examples]

## 📖 RELATED DOCUMENTATION
[Links to related docs]

## ✅ CHECKLIST: Understanding [System]
[Self-assessment checklist]

## 🎯 KEY TAKEAWAYS
[Essential points to remember]
```

---

## 🔗 **Related Documentation Directories**

### **Architecture** (`docs/architecture/`)
High-level system architecture, module documentation, design decisions.

### **Features** (`docs/features/`)
Specific feature implementations (RAG, memory, tools, etc.).

### **Tutorials** (`docs/tutorials/`)
Step-by-step guides for common tasks.

### **Troubleshooting** (`docs/troubleshooting/`)
Bug fixes, diagnostics, workarounds.

---

## 📢 **Documentation Philosophy**

> **"Core concepts should be understandable by any developer, regardless of their familiarity with the specific codebase."**

Good core concept documentation:
- Assumes the reader is intelligent but unfamiliar
- Explains **why** decisions were made, not just **what** they are
- Provides **concrete examples** and **code references**
- Includes **visual diagrams** where helpful
- Has a **clear narrative flow** (not just a reference dump)
- Is **comprehensive but not overwhelming** (progressive disclosure)

---

## ✅ **Quick Reference**

**Current Core Concepts**:
1. **Dynamic Prompt Construction** - How agent prompts are assembled

**Coming Soon**:
- LangGraph Execution Flow
- Cascading Configuration System
- Multi-Tenancy and Isolation
- Provider Factory Pattern
- Tool Registry and Loading

---

**For questions or to propose new core concept documentation, open an issue or PR.**

