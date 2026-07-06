"""
LangGraph Workflow Nodes

This package contains all node implementations for the visual workflow system.
Each node type corresponds to a specific operation that can be performed in a workflow.
"""

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError
from modules.workflows.nodes.triggers import (
    ScheduleTriggerNode,
    ManualTriggerNode,
    WebhookTriggerNode,
    EventTriggerNode,
)
from modules.workflows.nodes.agents import (
    AgentCallNode,
    AgentStreamNode,
    MultiAgentDebateNode,
)
from modules.workflows.nodes.multi_agent import (
    OrchestratorNode,
    ParticipantNode,
    JudgeNode,
)
from modules.workflows.nodes.mention_orchestrator import (
    MentionBasedOrchestratorNode,
)
from modules.workflows.nodes.agent_discovery_node import (
    AgentDiscoveryNode,
)
from modules.workflows.nodes.task_spawner_node import (
    TaskSpawnerNode,
)
from modules.workflows.nodes.data_sources import (
    HTTPRequestNode,
    DatabaseQueryNode,
    FileReadNode,
    VectorSearchNode,
    VectorUpsertNode,
    DocumentProcessNode,
    MCPToolCallNode,
)
from modules.workflows.nodes.transformations import (
    JSONTransformNode,
    TextProcessNode,
    DataMergeNode,
    TemplateRenderNode,
)
from modules.workflows.nodes.io import (
    FileWriteNode,
    HTTPResponseNode,
    EmailSendNode,
    NotificationNode,
)
from modules.workflows.nodes.control_flow import (
    ConditionalNode,
    LoopNode,
    ParallelNode,
    WaitNode,
    # Advanced Control Flow (Phase 6)
    SwitchNode,
    TryCatchNode,
    RetryNode,
    ErrorHandlerNode,
)
from modules.workflows.nodes.system import (
    TaskCreateNode,
    LogNode,
    MetricsNode,
    UpdateDatabaseFieldNode,
    ReflectionNode,
)
from modules.workflows.nodes.ai_services import (
    WebSearchNode,
    TextToSpeechNode,
    SpeechToTextNode,
    SlackNotificationNode,
    CodeExecutionNode,
    ImageGenerationNode,
)
from modules.workflows.nodes.avatar_nodes import (
    GenerateAvatarNode,
    ApplyAvatarToAgentNode,
    UpdateAvatarConfigNode,
    AgentSelfDesignNode,
)
from modules.workflows.nodes.function_call import (
    FunctionCallNode,
)
from modules.workflows.nodes.skill_call import (
    SkillCallNode,
)
from modules.workflows.nodes.parallel import (
    ParallelMapNode,
    ParallelAgentsNode,
    ParallelAgentWorkerNode,
    SubworkflowNode,
    FanInNode,
)
from modules.workflows.nodes.memory import (
    MemoryRecallNode,
    MemorySaveNode,
    MemoryContextNode,
)
from modules.workflows.nodes.cache import (
    CacheGetNode,
    CacheSetNode,
    CacheInvalidateNode,
)
from modules.workflows.nodes.validation import (
    ValidateSchemaNode,
)
from modules.workflows.nodes.evaluation import (
    LLMEvaluateNode,
)
from modules.workflows.nodes.approval import (
    ApprovalGateNode,
)
from modules.workflows.nodes.batch import (
    BatchProcessNode,
)
from modules.workflows.nodes.checkpoint import (
    CheckpointNode,
    RestoreNode,
)
from modules.workflows.nodes.events import (
    EventEmitNode,
    QueuePublishNode,
)

__all__ = [
    # Base
    "WorkflowNode",
    "NodeExecutionError",
    # Triggers
    "ScheduleTriggerNode",
    "ManualTriggerNode",
    "WebhookTriggerNode",
    "EventTriggerNode",
    # Agents
    "AgentCallNode",
    "AgentStreamNode",
    "MultiAgentDebateNode",
    # Multi-Agent
    "OrchestratorNode",
    "ParticipantNode",
    "JudgeNode",
    "MentionBasedOrchestratorNode",
    # Agent Discovery & Collaboration
    "AgentDiscoveryNode",
    "TaskSpawnerNode",
    # Data Sources
    "HTTPRequestNode",
    "DatabaseQueryNode",
    "FileReadNode",
    "VectorSearchNode",
    "VectorUpsertNode",
    "DocumentProcessNode",
    "MCPToolCallNode",
    # Transformations
    "JSONTransformNode",
    "TextProcessNode",
    "DataMergeNode",
    "TemplateRenderNode",
    # I/O
    "FileWriteNode",
    "HTTPResponseNode",
    "EmailSendNode",
    "NotificationNode",
    # Control Flow
    "ConditionalNode",
    "LoopNode",
    "ParallelNode",
    "WaitNode",
    # Advanced Control Flow (Phase 6)
    "SwitchNode",
    "TryCatchNode",
    "RetryNode",
    "ErrorHandlerNode",
    # System
    "TaskCreateNode",
    "LogNode",
    "MetricsNode",
    "UpdateDatabaseFieldNode",
    "ReflectionNode",
    # AI Services
    "WebSearchNode",
    "TextToSpeechNode",
    "SpeechToTextNode",
    "SlackNotificationNode",
    "CodeExecutionNode",
    "ImageGenerationNode",
    # Avatars
    "GenerateAvatarNode",
    "ApplyAvatarToAgentNode",
    "UpdateAvatarConfigNode",
    "AgentSelfDesignNode",
    # Function Call
    "FunctionCallNode",
    # Skill Call
    "SkillCallNode",
    # Parallel Execution (Send API)
    "ParallelMapNode",
    "ParallelAgentsNode",
    "ParallelAgentWorkerNode",
    "SubworkflowNode",
    "FanInNode",
    # Memory
    "MemoryRecallNode",
    "MemorySaveNode",
    "MemoryContextNode",
    # Cache Operations
    "CacheGetNode",
    "CacheSetNode",
    "CacheInvalidateNode",
    # Validation
    "ValidateSchemaNode",
    # Evaluation
    "LLMEvaluateNode",
    # Approval Gates
    "ApprovalGateNode",
    # Batch Processing
    "BatchProcessNode",
    # Checkpoints
    "CheckpointNode",
    "RestoreNode",
    # Events & Queues
    "EventEmitNode",
    "QueuePublishNode",
]
