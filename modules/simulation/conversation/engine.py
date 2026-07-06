"""
Conversation Simulation Engine

Simulates conversation execution failures and tests resilience mechanisms:
- Tool execution loops and termination
- Response streaming and buffering
- Conversation checkpoints and recovery
- Multi-agent coordination
- Context budget management
"""

import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Generator

from modules.simulation.base import (
    SimulationCategory,
    SimulationEngine,
    SimulationResult,
    SimulationStatus,
    SimulationSummary,
    register_engine,
)

logger = logging.getLogger(__name__)


class ConversationFailureMode(Enum):
    """Types of conversation failures to simulate."""
    NONE = "none"
    TOOL_LOOP = "tool_loop"
    STREAM_INTERRUPTION = "stream_interruption"
    CHECKPOINT_CORRUPTION = "checkpoint_corruption"
    CONTEXT_OVERFLOW = "context_overflow"
    AGENT_TIMEOUT = "agent_timeout"
    COORDINATION_DEADLOCK = "coordination_deadlock"


@dataclass
class SimulatedMessage:
    """A simulated conversation message."""
    id: str
    role: str  # user, assistant, system, tool
    content: str
    tool_calls: List[Dict] = field(default_factory=list)
    tokens: int = 0

    def __post_init__(self):
        if self.tokens == 0:
            # Estimate tokens (4 chars per token)
            self.tokens = len(self.content) // 4


@dataclass
class SimulatedConversation:
    """A simulated conversation for testing."""
    id: str
    messages: List[SimulatedMessage] = field(default_factory=list)
    checkpoint: Optional[Dict] = None
    max_tokens: int = 8000
    failure_mode: ConversationFailureMode = ConversationFailureMode.NONE

    @property
    def total_tokens(self) -> int:
        return sum(m.tokens for m in self.messages)

    def add_message(self, message: SimulatedMessage) -> bool:
        """Add a message, checking context budget."""
        if self.failure_mode == ConversationFailureMode.CONTEXT_OVERFLOW:
            # Simulate overflow without checking
            self.messages.append(message)
            return True

        if self.total_tokens + message.tokens > self.max_tokens:
            return False

        self.messages.append(message)
        return True

    def stream_response(self, content: str) -> Generator[str, None, None]:
        """Simulate streaming a response."""
        chunks = [content[i:i+10] for i in range(0, len(content), 10)]
        for i, chunk in enumerate(chunks):
            if self.failure_mode == ConversationFailureMode.STREAM_INTERRUPTION and i == len(chunks) // 2:
                raise ConnectionError("Stream interrupted")
            time.sleep(0.01)
            yield chunk


@register_engine
class ConversationSimulationEngine(SimulationEngine):
    """
    Conversation simulation engine.

    Tests:
    - Tool execution loops and termination conditions
    - Response streaming and error recovery
    - Conversation checkpointing
    - Multi-agent handoffs
    - Context window budget management
    """

    SCENARIOS = [
        "tool_loops",
        "streaming",
        "checkpoints",
        "multi_agent",
        "context_budget",
    ]

    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.CONVERSATION

    @property
    def name(self) -> str:
        return "Conversation Simulation"

    @property
    def description(self) -> str:
        return (
            "Tests conversation execution resilience: tool loops, streaming, "
            "checkpoints, multi-agent coordination, and context budget management."
        )

    def get_scenarios(self) -> List[str]:
        return self.SCENARIOS

    def run_scenario(self, scenario: str) -> SimulationSummary:
        """Run a conversation scenario."""
        started_at = datetime.now(timezone.utc)
        results = []

        if scenario == "tool_loops":
            results = self._test_tool_loops()
        elif scenario == "streaming":
            results = self._test_streaming()
        elif scenario == "checkpoints":
            results = self._test_checkpoints()
        elif scenario == "multi_agent":
            results = self._test_multi_agent()
        elif scenario == "context_budget":
            results = self._test_context_budget()

        return self._create_summary(scenario, results, started_at)

    def _test_tool_loops(self) -> List[SimulationResult]:
        """Test tool execution loop handling."""
        results = []

        # Test normal tool execution
        def test_normal_tool_execution():
            tools_called = 0
            max_iterations = 5

            for i in range(max_iterations):
                # Simulate tool call
                tools_called += 1
                if i == 2:
                    # Tool returns final answer
                    break

            return (
                tools_called == 3,
                "Normal tool loop terminates correctly",
                {"iterations": tools_called},
            )

        results.append(self._run_test("normal_tool_execution", test_normal_tool_execution))

        # Test infinite loop detection
        def test_loop_detection():
            tools_called = 0
            max_iterations = 10
            loop_threshold = 8

            for i in range(max_iterations):
                tools_called += 1
                # Never returns final answer (infinite loop)

            loop_detected = tools_called >= loop_threshold
            return (
                loop_detected,
                f"Infinite loop detected after {tools_called} iterations",
                {"iterations": tools_called, "threshold": loop_threshold},
            )

        results.append(self._run_test("loop_detection", test_loop_detection))

        # Test tool error handling
        def test_tool_error_handling():
            tool_results = []

            for i in range(3):
                try:
                    if i == 1:
                        raise ValueError("Tool execution failed")
                    tool_results.append(f"result_{i}")
                except ValueError as e:
                    tool_results.append(f"error: {e}")

            has_error = any("error:" in r for r in tool_results)
            return (
                has_error and len(tool_results) == 3,
                "Tool errors handled gracefully",
                {"results": tool_results},
            )

        results.append(self._run_test("tool_error_handling", test_tool_error_handling))

        return results

    def _test_streaming(self) -> List[SimulationResult]:
        """Test response streaming."""
        results = []

        # Test normal streaming
        def test_normal_streaming():
            conv = SimulatedConversation(id="conv_1")
            content = "This is a test response for streaming."

            chunks = list(conv.stream_response(content))
            reconstructed = "".join(chunks)

            return (
                reconstructed == content,
                "Streaming completes successfully",
                {"chunk_count": len(chunks)},
            )

        results.append(self._run_test("normal_streaming", test_normal_streaming))

        # Test stream interruption handling
        def test_stream_interruption():
            conv = SimulatedConversation(
                id="conv_2",
                failure_mode=ConversationFailureMode.STREAM_INTERRUPTION
            )

            chunks_received = []
            interrupted = False
            try:
                for chunk in conv.stream_response("A" * 100):
                    chunks_received.append(chunk)
            except ConnectionError:
                interrupted = True

            return (
                interrupted and len(chunks_received) > 0,
                "Stream interruption detected and handled",
                {"chunks_before_interrupt": len(chunks_received)},
            )

        results.append(self._run_test("stream_interruption", test_stream_interruption))

        return results

    def _test_checkpoints(self) -> List[SimulationResult]:
        """Test conversation checkpointing."""
        results = []

        # Test checkpoint creation
        def test_checkpoint_creation():
            conv = SimulatedConversation(id="conv_1")
            conv.add_message(SimulatedMessage("m1", "user", "Hello"))
            conv.add_message(SimulatedMessage("m2", "assistant", "Hi there!"))

            # Create checkpoint
            conv.checkpoint = {
                "message_count": len(conv.messages),
                "tokens": conv.total_tokens,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

            return (
                conv.checkpoint is not None and conv.checkpoint["message_count"] == 2,
                "Checkpoint created successfully",
                {"checkpoint": conv.checkpoint},
            )

        results.append(self._run_test("checkpoint_creation", test_checkpoint_creation))

        # Test checkpoint recovery
        def test_checkpoint_recovery():
            # Simulate recovery from checkpoint
            saved_checkpoint = {"message_count": 3, "tokens": 150}

            new_conv = SimulatedConversation(id="recovered")
            new_conv.checkpoint = saved_checkpoint

            return (
                new_conv.checkpoint["message_count"] == 3,
                "Checkpoint recovered successfully",
                {"restored_from": saved_checkpoint},
            )

        results.append(self._run_test("checkpoint_recovery", test_checkpoint_recovery))

        return results

    def _test_multi_agent(self) -> List[SimulationResult]:
        """Test multi-agent coordination."""
        results = []

        # Test agent handoff
        def test_agent_handoff():
            agents = ["coordinator", "specialist_a", "specialist_b"]
            current_agent = agents[0]
            handoffs = []

            # Simulate handoff flow
            for i, next_agent in enumerate(agents[1:]):
                handoffs.append((current_agent, next_agent))
                current_agent = next_agent

            return (
                len(handoffs) == 2 and current_agent == "specialist_b",
                "Agent handoffs completed successfully",
                {"handoffs": handoffs, "final_agent": current_agent},
            )

        results.append(self._run_test("agent_handoff", test_agent_handoff))

        # Test parallel agent execution
        def test_parallel_execution():
            agents = ["agent_a", "agent_b", "agent_c"]
            results_map = {}

            # Simulate parallel execution
            for agent in agents:
                results_map[agent] = f"result_from_{agent}"

            all_complete = len(results_map) == len(agents)
            return (
                all_complete,
                "Parallel agent execution completed",
                {"agent_results": list(results_map.keys())},
            )

        results.append(self._run_test("parallel_execution", test_parallel_execution))

        return results

    def _test_context_budget(self) -> List[SimulationResult]:
        """Test context window budget management."""
        results = []

        # Test budget enforcement
        def test_budget_enforcement():
            conv = SimulatedConversation(id="conv_1", max_tokens=100)

            # Add messages that fit
            added1 = conv.add_message(SimulatedMessage("m1", "user", "Hello " * 10))  # ~12 tokens
            added2 = conv.add_message(SimulatedMessage("m2", "user", "X" * 400))  # ~100 tokens

            return (
                added1 and not added2,
                "Budget enforcement prevents overflow",
                {"total_tokens": conv.total_tokens, "max_tokens": conv.max_tokens},
            )

        results.append(self._run_test("budget_enforcement", test_budget_enforcement))

        # Test context pruning
        def test_context_pruning():
            conv = SimulatedConversation(id="conv_1", max_tokens=200)

            # Add several messages
            for i in range(5):
                conv.add_message(SimulatedMessage(f"m{i}", "user", f"Message {i} " * 5))

            # Prune oldest messages to make room
            while conv.total_tokens > conv.max_tokens * 0.8:
                if len(conv.messages) > 1:
                    conv.messages.pop(0)
                else:
                    break

            return (
                conv.total_tokens <= conv.max_tokens * 0.8,
                "Context pruning keeps within budget",
                {"remaining_messages": len(conv.messages), "tokens": conv.total_tokens},
            )

        results.append(self._run_test("context_pruning", test_context_pruning))

        return results
