# Agent Tests

## 📚 **Purpose**

This directory contains tests related to agent functionality, including agent creation, agent-to-agent communication, and prompt validation.

## 📋 **Test Files**

### **Status**
- The original “agent integration” files in this folder were **script-style manual smoke checks** (required a running API server, seeded users, and real provider/model IDs).
- To keep the automated pytest suite deterministic (and avoid hardcoded models), those scripts were **moved out of `tests/`** into `scripts/manual_smoke/` and related folders.

### **Where to find the manual smoke scripts**
- `scripts/manual_smoke/agent_to_agent_conversation_api_smoke.py`

## 🎯 **Test Categories**

### **Agent Creation Tests**
- Agent factory functionality
- Agent configuration validation
- Tool integration with agents
- Provider and model selection

### **Agent Communication Tests**
- Inter-agent messaging
- Conversation flow between agents
- Agent collaboration patterns
- Multi-agent system orchestration

### **Prompt Validation Tests**
- Prompt assembly and validation
- Hardcoded prompt handling
- Prompt customization and inheritance

## 🔗 **Related Tests**

- **[../tools/](../tools/)** - Tool usage and integration tests
- **[../conversations/](../conversations/)** - Conversation flow tests
- **[../integrations/](../integrations/)** - LangChain integration tests

## 📝 **Running Tests**

```bash
# Automated integration tests for agents are now covered primarily via:
# - tests/integration/conversations/
# - tests/integration/tools/
pytest tests/integration/

# Manual smoke scripts (run explicitly, requires a running backend)
python scripts/manual_smoke/agent_to_agent_conversation_api_smoke.py
``` 