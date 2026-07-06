"""
Execution hook registry for conversation runtime lifecycle events.

The goal is to expose extension points for the existing executor flow, not to
introduce a parallel execution framework.

Two emission modes are supported:

- ``emit_hook`` — fire-and-collect-status. Hook return values are discarded.
  Use for telemetry/audit/metrics side effects.
- ``collect_contributions`` — gather ``ContextContribution`` return values from
  hooks at a stage so the caller can fold them into the next operation (e.g.,
  prepend ambient context to the system prompt before an LLM call). Hooks that
  do not return a contribution are still invoked normally — the two modes share
  the same registered hooks; they just differ in what the caller does with the
  returned values.
"""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Union

logger = logging.getLogger(__name__)


class HookStage:
    BEFORE_GRAPH_STREAM = "before_graph_stream"
    BEFORE_TOOL_CALL = "before_tool_call"
    AFTER_TOOL_CALL = "after_tool_call"
    AFTER_GRAPH_STREAM = "after_graph_stream"
    # Fires before each LLM invocation inside a turn, including subsequent
    # invocations after tool calls. Hooks registered here may return a
    # ``ContextContribution`` (or list of them) to inject ambient context into
    # the prompt for that specific call.
    BEFORE_LLM_CALL = "before_llm_call"
    AFTER_LLM_CALL = "after_llm_call"


HookFn = Callable[["ExecutionHookContext"], Any]


@dataclass
class ExecutionHookContext:
    """
    Structured context passed to execution hooks.
    """

    stage: str
    ecosystem_id: Optional[int] = None
    conversation_id: Optional[int] = None
    agent_id: Optional[int] = None
    payload: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


@dataclass
class HookResult:
    hook_name: str
    ok: bool
    duration_ms: float
    error: Optional[str] = None


@dataclass
class ContextContribution:
    """
    A block of ambient context contributed by a background agent for an
    upcoming LLM call.

    Contributions are surfaced as additional system-prompt material attached
    to a single LLM invocation. They are NOT persisted to conversation
    history — they live for the duration of one call and are re-collected at
    the next call.

    Fields:
        source: short stable identifier for the contributing agent/system
            (e.g., ``"curator"``, ``"supervisor"``, ``"integrity_watch"``).
            Used as the attribution heading in the rendered block.
        content: the contribution body. Plain text; markdown is fine.
        priority: higher values render earlier and are evicted later under
            budget pressure. Default 100. Curator-style ambient context that
            should influence reasoning is typically 150–200.
        metadata: arbitrary attribution data the source wants to round-trip
            (e.g., source message IDs for back-references). Not rendered.
    """

    source: str
    content: str
    priority: int = 100
    metadata: Dict[str, Any] = field(default_factory=dict)


HookReturn = Union[None, ContextContribution, List[ContextContribution]]


class ExecutionHookRegistry:
    """
    In-process execution hook registry.

    Hooks are best-effort by default: failures are logged and do not interrupt
    core conversation execution.
    """

    def __init__(self) -> None:
        self._hooks: Dict[str, List[HookFn]] = {}

    def register(self, stage: str, hook: HookFn) -> None:
        stage_hooks = self._hooks.setdefault(stage, [])
        if hook in stage_hooks:
            return
        stage_hooks.append(hook)

    def unregister(self, stage: str, hook: HookFn) -> None:
        hooks = self._hooks.get(stage, [])
        self._hooks[stage] = [h for h in hooks if h != hook]

    async def _invoke_stage(
        self, context: ExecutionHookContext
    ) -> "_StageInvocation":
        import time

        results: List[HookResult] = []
        contributions: List[ContextContribution] = []
        hooks = list(self._hooks.get(context.stage, []))
        for hook in hooks:
            start = time.perf_counter()
            hook_name = getattr(hook, "__name__", repr(hook))
            try:
                value = hook(context)
                if inspect.isawaitable(value):
                    value = await value
                duration_ms = (time.perf_counter() - start) * 1000.0
                results.append(
                    HookResult(
                        hook_name=hook_name,
                        ok=True,
                        duration_ms=round(duration_ms, 2),
                    )
                )
                if isinstance(value, ContextContribution):
                    contributions.append(value)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, ContextContribution):
                            contributions.append(item)
                        elif item is not None:
                            logger.debug(
                                "[EXEC_HOOK] Discarding non-contribution return "
                                "from hook=%s value_type=%s",
                                hook_name,
                                type(item).__name__,
                            )
            except Exception as exc:  # pragma: no cover - defensive path
                duration_ms = (time.perf_counter() - start) * 1000.0
                logger.warning(
                    "[EXEC_HOOK] Hook failed stage=%s hook=%s error=%s",
                    context.stage,
                    hook_name,
                    exc,
                )
                results.append(
                    HookResult(
                        hook_name=hook_name,
                        ok=False,
                        duration_ms=round(duration_ms, 2),
                        error=str(exc),
                    )
                )
        return _StageInvocation(results=results, contributions=contributions)

    async def emit_hook(self, context: ExecutionHookContext) -> List[HookResult]:
        invocation = await self._invoke_stage(context)
        return invocation.results

    async def collect_contributions(
        self, context: ExecutionHookContext
    ) -> List[ContextContribution]:
        invocation = await self._invoke_stage(context)
        return invocation.contributions

    def list_hooks(self) -> Dict[str, List[str]]:
        return {
            stage: [getattr(h, "__name__", repr(h)) for h in hooks]
            for stage, hooks in self._hooks.items()
        }


@dataclass
class _StageInvocation:
    results: List[HookResult]
    contributions: List[ContextContribution]


_global_execution_hook_registry = ExecutionHookRegistry()


def get_execution_hook_registry() -> ExecutionHookRegistry:
    return _global_execution_hook_registry


def register_execution_hook(stage: str, hook: HookFn) -> None:
    _global_execution_hook_registry.register(stage, hook)
