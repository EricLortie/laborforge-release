"""
External Agent Provider Types

Type definitions and base interfaces for external agent providers.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, AsyncIterator, Dict, List, Optional


class ExternalAgentProviderType(str, Enum):
    """Types of external agent providers based on integration pattern."""

    # Native A2A - direct protocol communication, no adapter needed
    # Examples: Vertex AI Agent Engine, Bedrock AgentCore, Azure AI Foundry,
    #           other LaborForge instances (federation)
    A2A_NATIVE = "a2a_native"

    # Local Runtime - container running alongside LaborForge
    # Examples: OpenClaw, AutoGPT (self-hosted), CrewAI
    LOCAL_RUNTIME = "local_runtime"

    # Managed Service - cloud API with adapter
    # Examples: ElevenLabs Conversational AI, Wordware
    MANAGED_SERVICE = "managed_service"

    # Framework - SDK that LaborForge hosts
    # Examples: Claude Agent SDK, LangGraph
    FRAMEWORK = "framework"


class InteractionMode(str, Enum):
    """
    How an external agent interacts with LaborForge.

    Different modes have different capabilities and communication patterns.
    """

    # Agent has direct MCP access - can call tools synchronously
    # Example: Claude Code CLI session with registered access token
    # Capabilities: Full MCP tool access, memory, RAG, workflows
    # Communication: Agent initiates, calls MCP tools directly
    MCP_DIRECT = "mcp_direct"

    # Agent runs as HTTP service (container-based)
    # Example: OpenClaw container, Claude Code HTTP server
    # Capabilities: Receive tasks, callback for tools, streaming responses
    # Communication: Platform POSTs task, agent POSTs back results
    HTTP_SERVICE = "http_service"

    # Agent polls/subscribes to task queue
    # Example: Batch processing agents, long-running task handlers
    # Capabilities: Async tasks, batch processing, long-running execution
    # Communication: Tasks queued, agent pulls when ready
    TASK_QUEUE = "task_queue"

    # Combination - agent has both HTTP API AND MCP access
    # Example: OpenClaw with full tool access, federated LaborForge instances
    # Capabilities: All of the above
    # Communication: Bidirectional, full integration
    HYBRID = "hybrid"


class AgentCapability(str, Enum):
    """
    Capabilities that external agents can declare and use.

    Capabilities are validated against what the interaction mode supports.
    """

    # Core capabilities
    MCP_TOOLS = "mcp_tools"              # Can call MCP tools
    MEMORY_ACCESS = "memory_access"       # Can read/write agent memories
    RAG_SEARCH = "rag_search"            # Can search documents
    WORKFLOW_EXECUTE = "workflow_execute" # Can trigger workflows

    # Communication capabilities
    RECEIVE_TASKS = "receive_tasks"       # Can receive scheduled tasks
    CALLBACK_TOOLS = "callback_tools"     # Can call back for tool execution
    STREAMING = "streaming"               # Can stream responses
    INITIATE_CONVERSATIONS = "initiate_conversations"  # Can start new conversations

    # Execution capabilities
    CODE_EXECUTION = "code_execution"     # Can execute code
    FILE_SYSTEM = "file_system"          # Can access file system
    BROWSER = "browser"                   # Can automate browser
    GIT_OPERATIONS = "git_operations"    # Can perform git operations
    SHELL_ACCESS = "shell_access"        # Can run shell commands

    # Advanced capabilities
    LONG_RUNNING = "long_running"        # Can handle long-running tasks
    BATCH_PROCESSING = "batch_processing" # Can process batches
    MULTI_TURN = "multi_turn"            # Supports multi-turn conversations
    AGENT_COLLABORATION = "agent_collaboration"  # Can collaborate with other agents

    # Voice capabilities (for conversational AI agents)
    VOICE_INPUT = "voice_input"          # Can receive voice/audio input
    VOICE_OUTPUT = "voice_output"        # Can produce voice/audio output
    REAL_TIME_AUDIO = "real_time_audio"  # Supports real-time audio streaming
    TEXT_FALLBACK = "text_fallback"      # Can fall back to text mode


# Capability matrix: which capabilities are supported by each interaction mode
INTERACTION_MODE_CAPABILITIES: Dict[str, List[str]] = {
    InteractionMode.MCP_DIRECT.value: [
        AgentCapability.MCP_TOOLS.value,
        AgentCapability.MEMORY_ACCESS.value,
        AgentCapability.RAG_SEARCH.value,
        AgentCapability.WORKFLOW_EXECUTE.value,
        AgentCapability.INITIATE_CONVERSATIONS.value,
        AgentCapability.CODE_EXECUTION.value,
        AgentCapability.FILE_SYSTEM.value,
        AgentCapability.GIT_OPERATIONS.value,
        AgentCapability.SHELL_ACCESS.value,
        AgentCapability.LONG_RUNNING.value,
        AgentCapability.MULTI_TURN.value,
        AgentCapability.AGENT_COLLABORATION.value,
    ],
    InteractionMode.HTTP_SERVICE.value: [
        AgentCapability.RECEIVE_TASKS.value,
        AgentCapability.CALLBACK_TOOLS.value,
        AgentCapability.STREAMING.value,
        AgentCapability.MULTI_TURN.value,
        AgentCapability.CODE_EXECUTION.value,
        AgentCapability.FILE_SYSTEM.value,
        AgentCapability.BROWSER.value,
        # Voice capabilities (for managed voice services like ElevenLabs ConvAI)
        AgentCapability.VOICE_INPUT.value,
        AgentCapability.VOICE_OUTPUT.value,
        AgentCapability.REAL_TIME_AUDIO.value,
        AgentCapability.TEXT_FALLBACK.value,
    ],
    InteractionMode.TASK_QUEUE.value: [
        AgentCapability.RECEIVE_TASKS.value,
        AgentCapability.CALLBACK_TOOLS.value,
        AgentCapability.LONG_RUNNING.value,
        AgentCapability.BATCH_PROCESSING.value,
        AgentCapability.CODE_EXECUTION.value,
        AgentCapability.FILE_SYSTEM.value,
    ],
    InteractionMode.HYBRID.value: [
        # Hybrid mode supports all capabilities
        AgentCapability.MCP_TOOLS.value,
        AgentCapability.MEMORY_ACCESS.value,
        AgentCapability.RAG_SEARCH.value,
        AgentCapability.WORKFLOW_EXECUTE.value,
        AgentCapability.RECEIVE_TASKS.value,
        AgentCapability.CALLBACK_TOOLS.value,
        AgentCapability.STREAMING.value,
        AgentCapability.INITIATE_CONVERSATIONS.value,
        AgentCapability.CODE_EXECUTION.value,
        AgentCapability.FILE_SYSTEM.value,
        AgentCapability.BROWSER.value,
        AgentCapability.GIT_OPERATIONS.value,
        AgentCapability.SHELL_ACCESS.value,
        AgentCapability.LONG_RUNNING.value,
        AgentCapability.BATCH_PROCESSING.value,
        AgentCapability.MULTI_TURN.value,
        AgentCapability.AGENT_COLLABORATION.value,
        # Voice capabilities
        AgentCapability.VOICE_INPUT.value,
        AgentCapability.VOICE_OUTPUT.value,
        AgentCapability.REAL_TIME_AUDIO.value,
        AgentCapability.TEXT_FALLBACK.value,
    ],
}


def get_supported_capabilities(mode: str) -> List[str]:
    """Get list of capabilities supported by an interaction mode."""
    return INTERACTION_MODE_CAPABILITIES.get(mode, [])


def validate_capabilities(mode: str, capabilities: List[str]) -> tuple[List[str], List[str]]:
    """
    Validate capabilities against what the interaction mode supports.

    Returns:
        Tuple of (valid_capabilities, invalid_capabilities)
    """
    supported = set(get_supported_capabilities(mode))
    valid = [c for c in capabilities if c in supported]
    invalid = [c for c in capabilities if c not in supported]
    return valid, invalid


def can_use_capability(mode: str, capability: str) -> bool:
    """Check if a capability is supported by an interaction mode."""
    return capability in get_supported_capabilities(mode)


class A2ATaskState(str, Enum):
    """A2A protocol task states."""
    SUBMITTED = "submitted"
    WORKING = "working"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    INPUT_REQUIRED = "input_required"
    AUTH_REQUIRED = "auth_required"


@dataclass
class A2AMessagePart:
    """A2A message part (text, file, or data)."""
    type: str  # "text", "file", "data"
    text: Optional[str] = None
    file: Optional[Dict[str, Any]] = None
    data: Optional[Dict[str, Any]] = None


@dataclass
class A2AMessage:
    """A2A protocol message."""
    role: str  # "user" or "agent"
    parts: List[A2AMessagePart] = field(default_factory=list)
    message_id: Optional[str] = None
    context_id: Optional[str] = None
    task_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to A2A-compliant dict."""
        result = {
            "role": self.role,
            "parts": [
                {k: v for k, v in {
                    "type": p.type,
                    "text": p.text,
                    "file": p.file,
                    "data": p.data,
                }.items() if v is not None}
                for p in self.parts
            ],
        }
        if self.message_id:
            result["messageId"] = self.message_id
        if self.context_id:
            result["contextId"] = self.context_id
        if self.task_id:
            result["taskId"] = self.task_id
        return result


@dataclass
class A2AArtifact:
    """A2A task artifact (output)."""
    name: str
    parts: List[A2AMessagePart] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class A2ATask:
    """A2A protocol task."""
    id: str
    state: A2ATaskState
    context_id: Optional[str] = None
    messages: List[A2AMessage] = field(default_factory=list)
    artifacts: List[A2AArtifact] = field(default_factory=list)
    status_message: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to A2A-compliant dict."""
        return {
            "id": self.id,
            "contextId": self.context_id,
            "state": self.state.value,
            "statusMessage": self.status_message,
            "messages": [m.to_dict() for m in self.messages],
            "artifacts": [
                {
                    "name": a.name,
                    "parts": [
                        {k: v for k, v in {
                            "type": p.type,
                            "text": p.text,
                            "file": p.file,
                            "data": p.data,
                        }.items() if v is not None}
                        for p in a.parts
                    ],
                    "metadata": a.metadata,
                }
                for a in self.artifacts
            ],
            "metadata": self.metadata,
        }


@dataclass
class A2AStreamEvent:
    """A2A streaming event."""
    type: str  # "status_update", "artifact_update", "message"
    task_id: str
    data: Dict[str, Any]


class ExternalAgentClient(ABC):
    """
    Base class for external agent clients.

    All external agent communication uses A2A semantics.
    Providers that don't natively support A2A use adapters.
    """

    @property
    @abstractmethod
    def provider_type(self) -> ExternalAgentProviderType:
        """Provider type for this client."""
        pass

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable provider name."""
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Check if the provider is healthy and reachable."""
        pass

    @abstractmethod
    async def send_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> A2ATask:
        """
        Send message to agent, returns task.

        Args:
            message: A2A message to send
            context_id: Optional context for grouping related tasks
            configuration: Provider-specific configuration

        Returns:
            A2ATask with current state and any initial response
        """
        pass

    @abstractmethod
    async def send_streaming_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[A2AStreamEvent]:
        """
        Send message with streaming response.

        Args:
            message: A2A message to send
            context_id: Optional context for grouping related tasks
            configuration: Provider-specific configuration

        Yields:
            A2AStreamEvent for status updates and artifacts
        """
        pass

    @abstractmethod
    async def get_task(self, task_id: str) -> Optional[A2ATask]:
        """Get task status and artifacts."""
        pass

    @abstractmethod
    async def cancel_task(self, task_id: str) -> bool:
        """Request task cancellation. Returns True if successful."""
        pass

    async def list_agents(self) -> List[Dict[str, Any]]:
        """
        List available agents from this provider.

        Returns list of agent descriptors (provider-specific format).
        Override in subclasses that support agent discovery.
        """
        return []


@dataclass
class ExternalAgentConfig:
    """Configuration for an external agent provider."""
    provider_type: ExternalAgentProviderType
    provider_name: str
    enabled: bool = True

    # Connection settings
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    timeout_seconds: int = 120  # Increased for complex agent operations

    # Interaction mode - how this provider communicates with LaborForge
    interaction_mode: str = "http_service"

    # Capabilities
    declared_capabilities: List[str] = field(default_factory=list)
    elevated_capabilities: List[str] = field(default_factory=list)
    allowed_mcp_servers: List[str] = field(default_factory=list)

    # Rate limiting
    requests_per_minute: int = 60
    tool_calls_per_minute: int = 120
    concurrent_tasks: int = 10

    # Provider-specific settings
    settings: Dict[str, Any] = field(default_factory=dict)

    # LaborForge access settings (SaaS for agents)
    laborforge_access: Dict[str, Any] = field(default_factory=lambda: {
        "mcp_tools": True,
        "memory": True,
        "rag": True,
    })

    def get_effective_capabilities(self) -> List[str]:
        """Get capabilities that this provider can actually use based on mode."""
        mode_supported = set(get_supported_capabilities(self.interaction_mode))
        return [c for c in self.declared_capabilities if c in mode_supported]

    def has_capability(self, capability: str) -> bool:
        """Check if this provider has a specific capability."""
        return capability in self.get_effective_capabilities()

    def can_access_mcp_server(self, server_name: str) -> bool:
        """Check if this provider can access a specific MCP server."""
        if "*" in self.allowed_mcp_servers:
            return True
        return server_name in self.allowed_mcp_servers
