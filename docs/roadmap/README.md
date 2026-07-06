# LaborForge Development Roadmap

This directory contains strategic roadmaps for LaborForge development, focusing on agent-driven automation capabilities.

## Documents

| Document | Description |
|----------|-------------|
| [AGENT_DRIVEN_AUTOMATION.md](./AGENT_DRIVEN_AUTOMATION.md) | **Master Roadmap** - Complete vision and all 6 phases |
| [PHASE1_TERMINAL_MCP.md](./PHASE1_TERMINAL_MCP.md) | **Phase 1 Spec** - Terminal command execution server |
| [PHASE2_CLAUDE_CODE_INTEGRATION.md](./PHASE2_CLAUDE_CODE_INTEGRATION.md) | **Phase 2 Spec** - Claude Code interaction layer |
| [COMPUTER_USE_INTEGRATION.md](./COMPUTER_USE_INTEGRATION.md) | **Phase 3 Spec** - Visual automation with Claude's vision |
| [PHASE4_REMOTE_EXECUTION.md](./PHASE4_REMOTE_EXECUTION.md) | **Phase 4 Spec** - SSH, GCP, Kubernetes execution |
| [SELF_HEALING_SYSTEMS.md](./SELF_HEALING_SYSTEMS.md) | **Phase 5 Spec** - Autonomous health monitoring and remediation |
| [PHASE6_DEVELOPMENT_AUTOMATION.md](./PHASE6_DEVELOPMENT_AUTOMATION.md) | **Phase 6 Spec** - Full SDLC automation |
| [QUICK_REFERENCE.md](./QUICK_REFERENCE.md) | **Developer Guide** - Quick reference for implementation |

## Vision Summary

The long-term vision is to create a system where agents can orchestrate development:

```
Developer: "Fix the type errors in the API"
    ↓
DevOps Agent analyzes task
    ↓
Opens Claude Code session
    ↓
Claude Code makes changes
    ↓
Agent runs tests
    ↓
Agent creates PR
    ↓
Code Review Agent reviews
    ↓
Agent merges and deploys
```

**Key Insight:** Agents don't write code—they **command the tools** that write code. They operate autonomously by default, with safety rails to prevent catastrophic mistakes, not permission gates waiting for humans.

## Implementation Phases

| Phase | Description | Priority | Status |
|-------|-------------|----------|--------|
| 1 | Terminal MCP Server | **HIGH** | Spec Complete |
| 2 | Claude Code Integration | HIGH | Spec Complete |
| 3 | Computer Use | MEDIUM | Spec Complete |
| 4 | Remote Execution | MEDIUM | Spec Complete |
| 5 | Self-Healing Systems | MEDIUM | Spec Complete |
| 6 | Development Automation | LOW | Spec Complete |

## Current Foundation

LaborForge already has key building blocks:

| Component | Location | Purpose |
|-----------|----------|---------|
| `ops_cli.py` | `installer/ops_cli.py` | Programmatic CLI for AI-assisted ops |
| MCP System | `modules/mcp/` | 100+ tools across 18 servers |
| Workflows | `modules/workflows/` | Multi-agent orchestration |
| Autonomy | `modules/scheduler/` | Agent check-ins and autonomy moments |
| Cloud Ops | `installer/launcher_app/cloud/` | Remote HTTPS API operations |

## Quick Start

1. **Understand the vision** → [AGENT_DRIVEN_AUTOMATION.md](./AGENT_DRIVEN_AUTOMATION.md)
2. **Start implementing** → [PHASE1_TERMINAL_MCP.md](./PHASE1_TERMINAL_MCP.md)
3. **Quick reference** → [QUICK_REFERENCE.md](./QUICK_REFERENCE.md)

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     AGENT AUTOMATION STACK                               │
├─────────────────────────────────────────────────────────────────────────┤
│  Orchestration Layer                                                     │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐    │
│  │  DevOps     │  │  Health     │  │  Code       │  │  Test       │    │
│  │  Agent      │  │  Monitor    │  │  Reviewer   │  │  Runner     │    │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘    │
├─────────────────────────────────────────────────────────────────────────┤
│  MCP Tool Layer                                                          │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐    │
│  │  Terminal   │  │  Computer   │  │  Git/CI     │  │  Remote     │    │
│  │  Server     │  │  Use        │  │  Server     │  │  Exec       │    │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘    │
├─────────────────────────────────────────────────────────────────────────┤
│  Execution Layer                                                         │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐    │
│  │  ops_cli    │  │  Docker     │  │  SSH/GCP    │  │  Claude     │    │
│  │  Wrapper    │  │  Exec       │  │  Targets    │  │  Code       │    │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘    │
├─────────────────────────────────────────────────────────────────────────┤
│  Safety Layer                                                            │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  Policy Engine │ Audit Logger │ Quotas │ Rollback │ Kill Switch  │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
```

## Contributing

1. Review the relevant specification document
2. Create a feature branch
3. Implement with tests
4. Submit PR with reference to roadmap phase

## Autonomy Principles

1. **Autonomous by Default** - Agents operate without waiting for human approval
2. **Guardrails, Not Gates** - Prevent catastrophic mistakes, don't require permission for normal ops
3. **Audit Everything** - Full logging enables review after the fact, not blocking before
4. **Rollback Over Prevention** - Let agents try things; make rollback easy if they fail
5. **Learn and Adapt** - Agents remember what worked and improve over time
