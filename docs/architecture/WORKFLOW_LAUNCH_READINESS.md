# Workflow Launch Readiness

This document captures the current execution contract for LaborForge workflows after the workflow architecture hardening pass.

## Execution Contract

- All workflow executions should be owned by `modules/workflows/executor.py`.
- Entry points may create a `pending` `WorkflowExecution` record for polling, but the executor must adopt that same record when work starts.
- Async trigger paths should enqueue real background work instead of returning orphaned `pending` executions.
- Expected execution lifecycle:
  - `pending`: accepted and queued, not yet running
  - `running`: executor owns the run
  - `paused`: execution stopped on a durable checkpoint and is resumable
  - `completed`: successful terminal state
  - `failed`: terminal error state
  - `cancelled`: intentionally stopped terminal state

## Durability

- Compiled workflows should run with the LangGraph PostgreSQL checkpointer attached at compile time.
- Resume paths should use the same durable thread id as the original execution.
- Paused executions are expected to preserve checkpoint data and last known output state for inspection and restart.

## HITL And Approval

- Approval gates should emit explicit pause signals, not only `should_stop`.
- Approval-driven pauses should produce `paused` executions rather than generic failures.
- Resume should continue from the durable checkpoint after the approval request changes state.

## Canonical Patterns

The platform now treats these seeded workflows as the baseline reference set for complex orchestration:

- `orchestrator-workers`
- `planner-generator-evaluator`
- `evaluator-optimizer-loop`
- `parallel-research-fanout`
- `approval-handoff-loop`

These patterns are intended to be the first templates used for agent-facing workflow discovery, testing, and future builder guidance.

## Agent Surface

- The workflow API now exposes runtime limits and restricted-node summaries on workflow detail/list responses.
- Discovery responses should expose the same execution-relevant metadata so agents and users can reason about workflow fit before entering the builder.
- The builder should prevalidate execution before starting a run and surface restricted or unavailable node types in the palette.

## Degraded Mode Expectations

- No-LLM conditions should still allow queueing, polling, validation, and approval semantics to behave predictably.
- Content authoring fallbacks should remain valid even when the highest-complexity workflow path is unavailable.
