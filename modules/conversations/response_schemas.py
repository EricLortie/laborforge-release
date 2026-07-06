"""
Structured Output Response Schemas for LaborForge Agents

This module defines Pydantic models for typed, validated agent responses that work
across all LLM providers in the LaborForge ecosystem. These schemas enable agents to
return structured data alongside natural language, providing rich, interactive UIs.

Architecture Integration:
- Works with all providers via modules/providers/structured_output.py
- Respects cascading config (ecosystem -> agent -> runtime)
- Compatible with LangGraph graph executor
- Backward compatible (agents can opt-in via settings)

Usage:
    from modules.conversations.response_schemas import AgentResponse
    
    structured_llm = llm.with_structured_output(AgentResponse)
    response = structured_llm.invoke("Show me all tools")
    
    print(response.message)  # Natural language
    for artifact in response.artifacts:
        print(artifact.display_type, artifact.title)
"""

from typing import List, Optional, Dict, Any, Literal, Type, Union
from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import datetime
from enum import Enum


# ============================================================================
# DISPLAY TYPE ENUMS
# ============================================================================

class DisplayType(str, Enum):
    """
    Supported display types for artifacts.
    
    Each type maps to a specific frontend component in:
    frontend/src/components/artifacts/
    """
    TABLE = "table"  # Interactive data table
    CARD_LIST = "card_list"  # Grid of cards
    CHART = "chart"  # Data visualization (bar, line, pie)
    TOOL_OUTPUT = "tool_output"  # Tool execution result
    SYSTEM_STATUS = "system_status"  # Health/metrics dashboard
    CODE = "code"  # Syntax-highlighted code block
    VIDEO = "video"  # Video player with metadata
    AUDIO = "audio"  # Audio player with waveform
    IMAGE = "image"  # Image with caption
    DOCUMENT = "document"  # Document preview
    TIMELINE = "timeline"  # Chronological events
    METRICS = "metrics"  # KPI cards/gauges
    FORM = "form"  # Interactive form
    MAP = "map"  # Geographic visualization

    # Contextual artifact types (Curator)
    DEFINITION = "definition"
    CONTENT_LINK = "content_link"
    REFERENCE = "reference"
    KEYWORD_MATCH = "keyword_match"
    RELATED_TOPIC = "related_topic"

    # Conversation summarization update/status artifact
    SUMMARY_UPDATE = "summary_update"
    STATUS_BRIEF = "status_brief"

    # Live agent view — a watchable viewport (browser/computer) rendered as a
    # chat artifact. Frames arrive separately as VIEWPORT_FRAME stream events
    # keyed by the artifact's session_id. See
    # docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md.
    LIVE_VIEWPORT = "live_viewport"


class ChartType(str, Enum):
    """Chart visualization types"""
    BAR = "bar"
    LINE = "line"
    PIE = "pie"
    SCATTER = "scatter"
    AREA = "area"
    RADAR = "radar"


# ============================================================================
# ARTIFACT BASE MODEL
# ============================================================================

class AgentResponseArtifact(BaseModel):
    """
    Base model for all structured artifacts.
    
    An artifact represents a piece of structured data that should be displayed
    alongside the agent's natural language response. Each artifact has a unique
    ID, display type, and type-specific data payload.
    
    Attributes:
        artifact_id: Unique identifier for this artifact (for React keys)
        display_type: How the frontend should render this artifact
        version: Schema version for this artifact (enables evolution)
        title: Human-readable title for the artifact
        description: Optional longer description
        data: Type-specific payload (validated by display_type)
        metadata: Additional rendering hints, timestamps, source info
        priority: Display order (higher = shown first)
    """
    artifact_id: str = Field(
        ...,
        description="Unique identifier for this artifact (e.g., 'tools-table-1')"
    )
    display_type: DisplayType = Field(
        ...,
        description="How to render this artifact in the UI"
    )
    version: str = Field(
        "1.0",
        description="Schema version for this artifact (enables evolution without breaking old messages)"
    )
    title: str = Field(
        ...,
        description="Title shown above the artifact"
    )
    description: Optional[str] = Field(
        None,
        description="Optional subtitle or longer description"
    )
    data: Dict[str, Any] = Field(
        ...,
        description="Type-specific data payload (structure depends on display_type)"
    )
    metadata: Optional[Dict[str, Any]] = Field(
        None,
        description="Additional metadata (timestamps, sources, rendering hints)"
    )
    priority: int = Field(
        0,
        description="Display order (higher = shown first)"
    )
    
    @field_validator('artifact_id')
    @classmethod
    def validate_artifact_id(cls, v: str) -> str:
        """Ensure artifact ID is suitable for use as React key"""
        if not v or len(v) < 3:
            raise ValueError("artifact_id must be at least 3 characters")
        # Remove spaces and special chars that could cause issues
        if any(c in v for c in [' ', '\n', '\t']):
            raise ValueError("artifact_id cannot contain whitespace")
        return v
    
    @model_validator(mode='after')
    def validate_data_for_display_type(self) -> 'AgentResponseArtifact':
        """Validate that data structure matches display_type requirements"""
        data = self.data
        display_type = self.display_type
        
        # TABLE validation
        if display_type == DisplayType.TABLE:
            if 'headers' not in data or 'rows' not in data:
                raise ValueError("table display_type requires 'headers' and 'rows' in data")
            if not isinstance(data['headers'], list):
                raise ValueError("table 'headers' must be a list")
            if not isinstance(data['rows'], list):
                raise ValueError("table 'rows' must be a list")
        
        # CHART validation
        elif display_type == DisplayType.CHART:
            if 'chart_type' not in data:
                raise ValueError("chart display_type requires 'chart_type' in data")
            if 'datasets' not in data:
                raise ValueError("chart display_type requires 'datasets' in data")
        
        # CARD_LIST validation
        elif display_type == DisplayType.CARD_LIST:
            if 'cards' not in data:
                raise ValueError("card_list display_type requires 'cards' in data")
            if not isinstance(data['cards'], list):
                raise ValueError("'cards' must be a list")
        
        # CODE validation
        elif display_type == DisplayType.CODE:
            if 'code' not in data:
                raise ValueError("code display_type requires 'code' in data")
            # Language is optional but recommended
            if 'language' not in data:
                data['language'] = 'plaintext'
        
        # TOOL_OUTPUT validation
        elif display_type == DisplayType.TOOL_OUTPUT:
            if 'tool_name' not in data:
                raise ValueError("tool_output display_type requires 'tool_name' in data")
            if 'result' not in data:
                raise ValueError("tool_output display_type requires 'result' in data")
        
        # SYSTEM_STATUS validation
        elif display_type == DisplayType.SYSTEM_STATUS:
            if 'metrics' not in data:
                raise ValueError("system_status display_type requires 'metrics' in data")
        
        return self


# ============================================================================
# SPECIALIZED ARTIFACT SCHEMAS (Optional - for type safety)
# ============================================================================

class TableArtifact(AgentResponseArtifact):
    """Strongly-typed table artifact"""
    display_type: Literal[DisplayType.TABLE] = DisplayType.TABLE
    
    class TableData(BaseModel):
        headers: List[str]
        rows: List[List[Any]]
        sortable: bool = True
        filterable: bool = True
        row_actions: Optional[List[Dict[str, str]]] = None
    
    data: TableData


class ChartArtifact(AgentResponseArtifact):
    """Strongly-typed chart artifact"""
    display_type: Literal[DisplayType.CHART] = DisplayType.CHART
    
    class ChartData(BaseModel):
        chart_type: ChartType
        labels: List[str]
        datasets: List[Dict[str, Any]]
        options: Optional[Dict[str, Any]] = None
    
    data: ChartData


class CardListArtifact(AgentResponseArtifact):
    """Strongly-typed card list artifact"""
    display_type: Literal[DisplayType.CARD_LIST] = DisplayType.CARD_LIST
    
    class CardData(BaseModel):
        title: str
        subtitle: Optional[str] = None
        content: str
        image: Optional[str] = None
        actions: Optional[List[Dict[str, str]]] = None
        metadata: Optional[Dict[str, Any]] = None
    
    class CardListData(BaseModel):
        cards: List['CardListArtifact.CardData']
        layout: Literal["grid", "list"] = "grid"
        columns: int = 3
    
    data: CardListData


class CodeArtifact(AgentResponseArtifact):
    """Strongly-typed code artifact"""
    display_type: Literal[DisplayType.CODE] = DisplayType.CODE
    
    class CodeData(BaseModel):
        code: str
        language: str = "python"
        filename: Optional[str] = None
        line_numbers: bool = True
        highlight_lines: Optional[List[int]] = None
    
    data: CodeData


class ToolOutputArtifact(AgentResponseArtifact):
    """Strongly-typed tool output artifact"""
    display_type: Literal[DisplayType.TOOL_OUTPUT] = DisplayType.TOOL_OUTPUT
    
    class ToolOutputData(BaseModel):
        tool_name: str
        result: Any
        execution_time_ms: Optional[float] = None
        success: bool = True
        error_message: Optional[str] = None
    
    data: ToolOutputData


class SystemStatusArtifact(AgentResponseArtifact):
    """Strongly-typed system status artifact"""
    display_type: Literal[DisplayType.SYSTEM_STATUS] = DisplayType.SYSTEM_STATUS
    
    class MetricValue(BaseModel):
        status: Literal["healthy", "warning", "error", "unknown"]
        value: Union[int, float, str]
        unit: Optional[str] = None
        threshold: Optional[float] = None
    
    class SystemStatusData(BaseModel):
        metrics: Dict[str, 'SystemStatusArtifact.MetricValue']
        timestamp: Optional[str] = None
        refresh_interval_sec: Optional[int] = None
    
    data: SystemStatusData


class SummaryUpdateArtifact(AgentResponseArtifact):
    """Conversation summary update/status artifact."""
    display_type: Literal[DisplayType.SUMMARY_UPDATE] = DisplayType.SUMMARY_UPDATE

    class SummaryUpdateData(BaseModel):
        conversation_id: int
        summary_id: int
        summary_title: str
        summary_version: int
        summary_updated_at: Optional[str] = None
        revision_suggested: bool = False
        revision_instructions: Optional[str] = None

    data: SummaryUpdateData


# ============================================================================
# MAIN AGENT RESPONSE SCHEMA
# ============================================================================

class AgentResponse(BaseModel):
    """
    Main structured output schema for LaborForge agents.
    
    This is the top-level schema that agents return when configured with
    use_structured_output=True. It combines natural language (message) with
    structured data (artifacts) for rich, interactive UIs.
    
    Architecture:
    - Compatible with all LLM providers via with_structured_output()
    - Works with LaborForge's cascading config system
    - Respects ecosystem and agent-specific settings
    - Backward compatible (message field always present)
    
    Example:
        {
            "schema_version": "1.0",
            "message": "I found 5 tools available:",
            "artifacts": [
                {
                    "artifact_id": "tools-table-1",
                    "display_type": "table",
                    "version": "1.0",
                    "title": "Available Tools",
                    "data": {
                        "headers": ["Tool", "Description"],
                        "rows": [["get_weather", "Get weather data"]]
                    }
                }
            ],
            "tools_used": [],
            "confidence": 0.95
        }
    
    Attributes:
        schema_version: Version of this response schema (for evolution)
        message: Natural language response (always present, markdown supported)
        artifacts: List of structured data objects to display
        tools_used: Names of tools called during this turn
        confidence: Agent's confidence in the response (0.0-1.0)
        needs_followup: Whether the agent expects/needs a followup question
        suggested_actions: Optional list of buttons/actions for the user
        metadata: Provider, model, timing, cost, etc.
    """
    schema_version: str = Field(
        "1.0",
        description="Schema version for this response (enables evolution without breaking compatibility)"
    )
    message: str = Field(
        ...,
        description="Natural language response (markdown supported). Always provide this field."
    )
    artifacts: List[AgentResponseArtifact] = Field(
        default_factory=list,
        description="Structured data objects to display alongside the message"
    )
    tools_used: List[str] = Field(
        default_factory=list,
        description="Names of tools that were called to generate this response"
    )
    confidence: Optional[float] = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Agent's confidence in the response (0.0 to 1.0)"
    )
    needs_followup: bool = Field(
        False,
        description="Whether the agent needs a followup question to continue"
    )
    suggested_actions: Optional[List[Dict[str, str]]] = Field(
        None,
        description="Optional suggested user actions (buttons/quick replies)"
    )
    metadata: Optional[Dict[str, Any]] = Field(
        None,
        description="Additional metadata: provider, model, timing, cost, tokens, etc."
    )
    
    @field_validator('message')
    @classmethod
    def validate_message_not_empty(cls, v: str) -> str:
        """Ensure message is not empty"""
        if not v or not v.strip():
            raise ValueError("message cannot be empty")
        return v
    
    @field_validator('artifacts')
    @classmethod
    def validate_artifact_ids_unique(cls, v: List[AgentResponseArtifact]) -> List[AgentResponseArtifact]:
        """Ensure all artifact IDs are unique"""
        ids = [artifact.artifact_id for artifact in v]
        if len(ids) != len(set(ids)):
            raise ValueError("All artifact IDs must be unique")
        return v
    
    @model_validator(mode='after')
    def validate_tools_used_with_artifacts(self) -> 'AgentResponse':
        """
        If tool_output artifacts exist, ensure tool_name is in tools_used.
        This helps maintain consistency between tool execution and reporting.
        """
        tool_output_artifacts = [
            a for a in self.artifacts 
            if a.display_type == DisplayType.TOOL_OUTPUT
        ]
        
        for artifact in tool_output_artifacts:
            tool_name = artifact.data.get('tool_name')
            if tool_name and tool_name not in self.tools_used:
                # Auto-add to tools_used for consistency
                self.tools_used.append(tool_name)
        
        return self


# ============================================================================
# SPECIALIZED RESPONSE SCHEMAS (Optional)
# ============================================================================

class ToolListResponse(AgentResponse):
    """Specialized response for tool listing queries"""
    class ToolInfo(BaseModel):
        name: str
        description: str
        category: str
        parameters: Dict[str, Any]
    
    tools: List[ToolInfo] = Field(
        default_factory=list,
        description="List of available tools"
    )


class SystemHealthResponse(AgentResponse):
    """Specialized response for system health checks"""
    overall_status: Literal["healthy", "degraded", "error"] = Field(
        ...,
        description="Overall system health"
    )
    components: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description="Individual component statuses"
    )


class SearchResultsResponse(AgentResponse):
    """Specialized response for search queries"""
    class SearchResult(BaseModel):
        title: str
        snippet: str
        url: Optional[str] = None
        score: float
        source: str

    results: List[SearchResult] = Field(
        default_factory=list,
        description="Search results"
    )
    total_results: int = Field(
        0,
        description="Total number of results found"
    )


# ============================================================================
# CURATOR RESPONSE SCHEMA
# ============================================================================
# Curator is a silent contextual observer — not a conversational agent.
# Its output shape is different from AgentResponse (no natural-language
# `message`, no `confidence`/`needs_followup`, artifacts have their own
# richer metadata). This schema lives separately so Curator can use native
# structured output without muddying AgentResponse.
#
# Previously Curator's output format was described inline in its agent
# instructions (~60 lines of JSON spec). Native schema enforcement + this
# Pydantic source of truth replaces that prose.


class CuratorArtifact(BaseModel):
    """One contextual artifact surfaced by Curator during observation.

    Curator emits these alongside keywords so the chat UI can render
    inline definitions, glossary matches, content links, related
    conversations, etc. See `DisplayType` for the full set of valid
    `display_type` values — Curator uses the contextual-artifact subset
    (`glossary_definition`, `definition`, `content_link`, `reference`,
    `keyword_match`, `related_topic`) plus app-entity references
    (agent, ecosystem, conversation, document_ref, summary, memory, task,
    workflow, social_post, analytics, quick_action, custom_field_form).
    """

    artifact_id: str = Field(
        ...,
        description="Unique identifier for this artifact (used as a React key)"
    )
    display_type: str = Field(
        ...,
        description=(
            "How the frontend should render this artifact. Contextual types: "
            "glossary_definition, definition, content_link, reference, "
            "keyword_match, related_topic. App-entity types: agent, ecosystem, "
            "conversation, document_ref, summary, memory, task, workflow, "
            "social_post, analytics, quick_action, custom_field_form."
        ),
    )
    title: str = Field(
        ...,
        description="Brief, scannable title"
    )
    description: Optional[str] = Field(
        None,
        description="Optional subtitle or brief description"
    )
    content: Optional[str] = Field(
        None,
        description="Main artifact content (max 400 chars for knowledge-type artifacts)"
    )
    source: Optional[str] = Field(
        None,
        description="Where this came from (e.g. glossary name, content collection)"
    )
    source_url: Optional[str] = Field(
        None,
        description="Optional link or path"
    )
    source_type: Optional[str] = Field(
        None,
        description=(
            "Source kind: agent | ecosystem | content | conversation | document "
            "| summary | memory | task | workflow | external"
        ),
    )
    source_id: Optional[int] = Field(
        None,
        description="Optional numeric ID of the source entity"
    )
    access_level: Optional[str] = Field(
        None,
        description="Visibility: public | authenticated | ecosystem | private"
    )
    relevance_score: float = Field(
        0.5,
        ge=0.0,
        le=1.0,
        description="How relevant this artifact is to the current conversation (0-1)"
    )
    data: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Type-specific fields. Shape depends on display_type; see "
            "docs/architecture/PROMPT_COMPOSITION.md for the field catalog."
        ),
    )
    metadata: Optional[Dict[str, Any]] = Field(
        None,
        description="Rendering hints, timestamps, cache keys"
    )


class CuratorResponse(BaseModel):
    """Structured output for the Curator agent.

    Curator observes conversations silently and emits keyword + artifact
    sets for the chat UI to render inline. This schema replaces the ~60
    lines of prose JSON spec that used to live in Curator's agent
    instructions.

    Shape is stable and versioned so the frontend can render older
    Curator outputs without breaking on schema evolution.
    """

    schema_version: str = Field(
        "1.0",
        description="Schema version for this response"
    )
    keywords: List[str] = Field(
        default_factory=list,
        description="Technical terms, jargon, names, or concepts extracted from the current conversation"
    )
    artifacts: List[CuratorArtifact] = Field(
        default_factory=list,
        description="Contextual artifacts to render inline. Limit to 3-5 per turn."
    )


# ============================================================================
# AGENT → RESPONSE-SCHEMA REGISTRY
# ============================================================================
# Maps an agent slug to the Pydantic response schema that agent should
# enforce when native structured output is active. Agents not in the
# registry fall back to `AgentResponse`.

class EvaluatorResponse(BaseModel):
    """Structured output for the Evaluator agent.

    The Evaluator is LaborForge's LLM-as-judge — invoked by Auditor or
    Summarizer to re-score eval results when the heuristic scorer's
    reasoning looks noisy. Returns per-criterion scores plus an overall
    judgment. The consumer merges these with the heuristic tool-call
    coverage to produce a final score.

    Score ranges are 0.0 to 1.0. `passed` must equal
    `overall_score >= 0.6` — the Evaluator's persona enforces this
    invariant in prose, and the consumer double-checks it.
    """

    scores: Dict[str, float] = Field(
        default_factory=dict,
        description="Per-criterion scores (0.0-1.0). Keys match the rubric's criteria."
    )
    overall_score: float = Field(
        0.0,
        ge=0.0,
        le=1.0,
        description="Weighted overall score (0.0-1.0)."
    )
    reasoning: str = Field(
        "",
        description="2-4 sentence justification of the scores. Calibrated, not generous."
    )
    passed: bool = Field(
        False,
        description="Whether the response passed (overall_score >= 0.6)."
    )


AGENT_RESPONSE_SCHEMAS: Dict[str, Type[BaseModel]] = {
    "curator": CuratorResponse,
    "evaluator": EvaluatorResponse,
}


def get_agent_response_schema(agent_slug: Optional[str]) -> Type[BaseModel]:
    """Look up the response schema for a given agent slug.

    Returns AgentResponse if the agent has no specific schema registered.
    """
    if agent_slug and agent_slug in AGENT_RESPONSE_SCHEMAS:
        return AGENT_RESPONSE_SCHEMAS[agent_slug]
    return AgentResponse


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def create_table_artifact(
    artifact_id: str,
    title: str,
    headers: List[str],
    rows: List[List[Any]],
    sortable: bool = True,
    filterable: bool = True,
    description: Optional[str] = None
) -> AgentResponseArtifact:
    """
    Helper function to create a table artifact.
    
    Args:
        artifact_id: Unique ID for the artifact
        title: Table title
        headers: Column headers
        rows: Data rows
        sortable: Whether table is sortable
        filterable: Whether table is filterable
        description: Optional description
    
    Returns:
        AgentResponseArtifact configured as a table
    """
    return AgentResponseArtifact(
        artifact_id=artifact_id,
        display_type=DisplayType.TABLE,
        title=title,
        description=description,
        data={
            "headers": headers,
            "rows": rows,
            "sortable": sortable,
            "filterable": filterable
        }
    )


def create_chart_artifact(
    artifact_id: str,
    title: str,
    chart_type: ChartType,
    labels: List[str],
    datasets: List[Dict[str, Any]],
    description: Optional[str] = None
) -> AgentResponseArtifact:
    """
    Helper function to create a chart artifact.
    
    Args:
        artifact_id: Unique ID for the artifact
        title: Chart title
        chart_type: Type of chart (bar, line, pie, etc.)
        labels: X-axis labels
        datasets: Chart datasets (value arrays with styling)
        description: Optional description
    
    Returns:
        AgentResponseArtifact configured as a chart
    """
    return AgentResponseArtifact(
        artifact_id=artifact_id,
        display_type=DisplayType.CHART,
        title=title,
        description=description,
        data={
            "chart_type": chart_type.value,
            "labels": labels,
            "datasets": datasets
        }
    )


def create_code_artifact(
    artifact_id: str,
    title: str,
    code: str,
    language: str = "python",
    filename: Optional[str] = None,
    description: Optional[str] = None
) -> AgentResponseArtifact:
    """
    Helper function to create a code artifact.
    
    Args:
        artifact_id: Unique ID for the artifact
        title: Code block title
        code: Source code content
        language: Programming language for syntax highlighting
        filename: Optional filename to display
        description: Optional description
    
    Returns:
        AgentResponseArtifact configured as a code block
    """
    return AgentResponseArtifact(
        artifact_id=artifact_id,
        display_type=DisplayType.CODE,
        title=title,
        description=description,
        data={
            "code": code,
            "language": language,
            "filename": filename,
            "line_numbers": True
        }
    )


def create_tool_output_artifact(
    artifact_id: str,
    tool_name: str,
    result: Any,
    execution_time_ms: Optional[float] = None,
    success: bool = True,
    error_message: Optional[str] = None
) -> AgentResponseArtifact:
    """
    Helper function to create a tool output artifact.
    
    Args:
        artifact_id: Unique ID for the artifact
        tool_name: Name of the tool that was executed
        result: Tool execution result (any type)
        execution_time_ms: How long the tool took to execute
        success: Whether the tool executed successfully
        error_message: Error message if success=False
    
    Returns:
        AgentResponseArtifact configured as tool output
    """
    return AgentResponseArtifact(
        artifact_id=artifact_id,
        display_type=DisplayType.TOOL_OUTPUT,
        title=f"Tool: {tool_name}",
        description=f"Execution time: {execution_time_ms}ms" if execution_time_ms else None,
        data={
            "tool_name": tool_name,
            "result": result,
            "execution_time_ms": execution_time_ms,
            "success": success,
            "error_message": error_message
        }
    )

