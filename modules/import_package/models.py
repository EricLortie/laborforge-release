"""
Pydantic models for the Import Package format.

These models define the structure of package manifests, document indexes, agent indexes,
and other package components that enable self-describing, portable import packages.
"""

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator


# Package type constants (using Literal instead of Enum for Pydantic compatibility)
PACKAGE_TYPES = Literal[
    "platform",
    "ecosystem",
    "agent",
    "job",
    "skill",
    "workflow",
    "tool",
    "content",
    "newsletter",
    "extension",
    # Tenant-authored runnable code ("mods"). Ingested + audited in Phase 1;
    # sandbox-executed in Phase 2. See docs/plans/TENANT_PLUGIN_SYSTEM.md.
    "plugin",
    # Operational snapshot of a single tenant's state. NOT shippable as
    # a reusable package — these live in imports/snapshots/ and are
    # imported explicitly by CLI/API, never by the seed sweep. See
    # TenantStatePackageManifest for schema and docs/architecture/
    # TENANT_STATE_EXPORT.md for the restore-vs-migrate semantics.
    "tenant-state",
]


class PackageManifest(BaseModel):
    """
    Package manifest describing the package contents and metadata.

    This is the root configuration file (manifest.json) at the package root.
    """
    # Required fields
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the package (e.g., 'platform', 'my-newsletter')"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version (semantic versioning recommended)"
    )

    # Package metadata
    package_type: PACKAGE_TYPES = Field(
        default="ecosystem",
        description="Type of package (platform, ecosystem, newsletter, extension)"
    )
    author: Optional[str] = Field(
        default=None,
        description="Package author or organization"
    )
    author_url: Optional[str] = Field(
        default=None,
        description="Author website or URL"
    )
    license: Optional[str] = Field(
        default=None,
        description="Package license (e.g., 'MIT', 'CC-BY-4.0')"
    )
    created_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Package creation date"
    )
    updated_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Last update date"
    )

    # Dependencies
    requires: List[str] = Field(
        default_factory=list,
        description="List of required package IDs that must be installed first"
    )

    # Content declarations
    ecosystems: List[str] = Field(
        default_factory=list,
        description="List of ecosystem slugs included in this package"
    )

    # Content summary (for quick display without scanning)
    components: Dict[str, int] = Field(
        default_factory=dict,
        description="Summary counts of package contents (ecosystems, agents, documents, etc.)"
    )

    # Optional metadata
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and discovery"
    )
    homepage: Optional[str] = Field(
        default=None,
        description="Package homepage URL"
    )
    repository: Optional[str] = Field(
        default=None,
        description="Source repository URL"
    )

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def parse_date(cls, v):
        """Parse date strings to date objects."""
        if v is None:
            return None
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            # Handle ISO format dates
            try:
                return date.fromisoformat(v.split("T")[0])
            except ValueError:
                return v
        return v


class DocumentEntry(BaseModel):
    """
    Single document entry in a document index.

    Provides explicit metadata for each document instead of inferring from filesystem.
    """
    # Required fields
    filename: str = Field(
        description="Filename relative to the category directory (e.g., 'CORE_SYSTEMS_GUIDE.md')"
    )
    title: str = Field(
        description="Document title for display and RAG"
    )

    # Optional metadata
    subtitle: Optional[str] = Field(
        default=None,
        description="Document subtitle or tagline"
    )
    category: Optional[str] = Field(
        default=None,
        description="Document category (overrides default_category)"
    )
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and search"
    )
    agent_slug: Optional[str] = Field(
        default=None,
        description="Agent this document is associated with (for agent-specific docs)"
    )

    # Publishing metadata
    post_date: Optional[Union[date, str]] = Field(
        default=None,
        description="Publication date (for blog posts, newsletters)"
    )
    author: Optional[str] = Field(
        default=None,
        description="Document author"
    )

    # Content hints
    summary: Optional[str] = Field(
        default=None,
        description="Brief summary of the document"
    )
    word_count: Optional[int] = Field(
        default=None,
        description="Approximate word count"
    )

    # RAG configuration
    rag_enabled: Optional[bool] = Field(
        default=None,
        description="Whether to vectorize for RAG (overrides default_rag_enabled)"
    )

    # Display configuration
    featured: bool = Field(
        default=False,
        description="Whether this document is featured/highlighted"
    )
    sort_order: Optional[int] = Field(
        default=None,
        description="Manual sort order within category"
    )

    @field_validator("post_date", mode="before")
    @classmethod
    def parse_post_date(cls, v):
        """Parse date strings to date objects."""
        if v is None:
            return None
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            try:
                return date.fromisoformat(v.split("T")[0])
            except ValueError:
                return v
        return v


class DocumentIndex(BaseModel):
    """
    Document index for an ecosystem.

    Located at ecosystems/{slug}/documents/index.json

    Content packages map to vector collections. The collection configuration
    determines how documents are indexed and searched.
    """
    # Defaults for all documents in this ecosystem
    default_category: str = Field(
        default="documentation",
        description="Default category for documents without explicit category"
    )
    default_rag_enabled: bool = Field(
        default=True,
        description="Whether documents are RAG-enabled by default"
    )

    # Vector collection configuration
    collection_name: Optional[str] = Field(
        default=None,
        description="Vector collection name. If not specified, uses ecosystem slug as collection name."
    )
    collection_description: Optional[str] = Field(
        default=None,
        description="Description of the vector collection for display"
    )
    embedding_model: Optional[str] = Field(
        default=None,
        description="Embedding model to use (e.g., 'openai:text-embedding-3-small'). Uses ecosystem default if not specified."
    )
    chunk_size: Optional[int] = Field(
        default=None,
        description="Chunk size for document splitting. Uses system default if not specified."
    )
    chunk_overlap: Optional[int] = Field(
        default=None,
        description="Overlap between chunks. Uses system default if not specified."
    )

    # Document entries
    documents: List[DocumentEntry] = Field(
        default_factory=list,
        description="List of document entries with metadata"
    )

    # Index metadata
    last_updated: Optional[Union[datetime, str]] = Field(
        default=None,
        description="When this index was last updated"
    )


class AgentEntry(BaseModel):
    """
    Agent entry in an agent index.

    References an agent YAML config file rather than embedding the full config.
    """
    slug: str = Field(
        description="Agent slug (unique within ecosystem)"
    )
    config_file: str = Field(
        description="Path to agent YAML config relative to agents/ directory"
    )
    enabled: bool = Field(
        default=True,
        description="Whether this agent is enabled"
    )
    sort_order: Optional[int] = Field(
        default=None,
        description="Display sort order"
    )


class AgentIndex(BaseModel):
    """
    Agent index for an ecosystem.

    Located at ecosystems/{slug}/agents/index.json
    Optional - if not present, the ecosystem has no embedded agent index.
    """
    agents: List[AgentEntry] = Field(
        default_factory=list,
        description="List of agent entries"
    )


class JobEntry(BaseModel):
    """
    Job entry in a job index.
    """
    slug: str = Field(
        description="Job slug (unique within ecosystem)"
    )
    display_name: str = Field(
        description="Human-readable job name"
    )
    description: Optional[str] = Field(
        default=None,
        description="Job description"
    )
    config_file: Optional[str] = Field(
        default=None,
        description="Path to job YAML config if separate from index"
    )
    enabled: bool = Field(
        default=True,
        description="Whether this job is enabled"
    )


class JobIndex(BaseModel):
    """
    Job index for an ecosystem.

    Located at ecosystems/{slug}/jobs/index.json
    Optional - if not present, the ecosystem has no embedded job index.
    """
    jobs: List[JobEntry] = Field(
        default_factory=list,
        description="List of job entries"
    )


class EcosystemConfig(BaseModel):
    """
    Ecosystem configuration within a package.

    This is a lightweight reference to the ecosystem config file,
    not a full copy of the ecosystem.yaml schema.
    """
    slug: str = Field(
        description="Ecosystem slug"
    )
    config_file: str = Field(
        default="ecosystem.yaml",
        description="Path to ecosystem config file relative to ecosystem directory"
    )

    # Quick reference fields (duplicated from config for fast access)
    name: Optional[str] = Field(
        default=None,
        description="Ecosystem display name"
    )
    description: Optional[str] = Field(
        default=None,
        description="Ecosystem description"
    )

    # Package-level overrides
    enabled: bool = Field(
        default=True,
        description="Whether this ecosystem should be installed"
    )


# =============================================================================
# SKILL PACKAGE MODELS
# =============================================================================


class SkillEntry(BaseModel):
    """
    Skill entry in a skill index.

    Skills are reusable prompt templates with parameterized inputs that agents
    can invoke. They sit between atomic tools and full workflows.
    """
    slug: str = Field(
        description="Skill slug (unique within package)"
    )
    name: str = Field(
        description="Human-readable skill name"
    )
    description: Optional[str] = Field(
        default=None,
        description="Brief description of what the skill does"
    )
    category: str = Field(
        default="general",
        description="Skill category (coding, research, writing, etc.)"
    )
    visibility: Literal["system", "ecosystem", "public"] = Field(
        default="system",
        description="Visibility level for the skill"
    )
    config_file: Optional[str] = Field(
        default=None,
        description="Path to skill YAML config if separate from index"
    )
    enabled: bool = Field(
        default=True,
        description="Whether this skill is enabled"
    )
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and discovery"
    )


class SkillIndex(BaseModel):
    """
    Skill index for a skill package or system skills.

    Located at:
    - packages/skills/{package_id}/index.json (standalone skill packages)
    - packages/platform/system/skills/index.json (platform skills)
    """
    description: Optional[str] = Field(
        default=None,
        description="Description of this skill collection"
    )
    default_visibility: Literal["system", "ecosystem", "public"] = Field(
        default="system",
        description="Default visibility for skills without explicit visibility"
    )
    skills: List[SkillEntry] = Field(
        default_factory=list,
        description="List of skill entries"
    )


class SkillPackageManifest(BaseModel):
    """
    Manifest for standalone skill packages.

    Skill packages bundle reusable skills that can be installed and made
    available to agents across ecosystems.

    Located at packages/skills/{package_id}/manifest.json
    """
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the skill package"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version"
    )

    package_type: Literal["skill"] = Field(
        default="skill",
        description="Package type (always 'skill' for skill packages)"
    )

    author: Optional[str] = Field(
        default=None,
        description="Package author"
    )
    license: Optional[str] = Field(
        default=None,
        description="Package license"
    )

    # Dependencies
    requires: List[str] = Field(
        default_factory=list,
        description="Required package IDs"
    )
    required_capabilities: List[str] = Field(
        default_factory=list,
        description="Required agent capabilities to use these skills"
    )

    # Content summary
    components: Dict[str, int] = Field(
        default_factory=dict,
        description="Summary counts (skills, categories, etc.)"
    )
    categories: List[str] = Field(
        default_factory=list,
        description="Skill categories included in this package"
    )

    tags: List[str] = Field(
        default_factory=list,
        description="Tags for discovery"
    )
    created_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Package creation date"
    )


# =============================================================================
# WORKFLOW PACKAGE MODELS
# =============================================================================


class WorkflowEntry(BaseModel):
    """
    Workflow entry in a workflow index.

    Workflows are multi-step DAG orchestrations that chain together agents,
    tools, and other operations.
    """
    slug: str = Field(
        description="Workflow slug (unique within package)"
    )
    name: str = Field(
        description="Human-readable workflow name"
    )
    description: Optional[str] = Field(
        default=None,
        description="Brief description of what the workflow does"
    )
    config_file: Optional[str] = Field(
        default=None,
        description="Path to workflow YAML config if separate from index"
    )
    is_active: bool = Field(
        default=True,
        description="Whether this workflow is active"
    )
    is_public: bool = Field(
        default=False,
        description="Whether this workflow is publicly accessible"
    )
    schedule_cron: Optional[str] = Field(
        default=None,
        description="Cron schedule if this workflow runs on a schedule"
    )
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization"
    )


class WorkflowIndex(BaseModel):
    """
    Workflow index for a workflow package or system workflows.

    Located at:
    - packages/workflows/{package_id}/index.json (standalone workflow packages)
    - packages/platform/system/workflows/index.json (platform workflows)
    """
    description: Optional[str] = Field(
        default=None,
        description="Description of this workflow collection"
    )
    workflows: List[WorkflowEntry] = Field(
        default_factory=list,
        description="List of workflow entries"
    )


class WorkflowPackageManifest(BaseModel):
    """
    Manifest for standalone workflow packages.

    Workflow packages bundle reusable workflows that can be installed
    and executed across ecosystems.

    Located at packages/workflows/{package_id}/manifest.json
    """
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the workflow package"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version"
    )

    package_type: Literal["workflow"] = Field(
        default="workflow",
        description="Package type (always 'workflow' for workflow packages)"
    )

    author: Optional[str] = Field(
        default=None,
        description="Package author"
    )
    license: Optional[str] = Field(
        default=None,
        description="Package license"
    )

    # Dependencies
    requires: List[str] = Field(
        default_factory=list,
        description="Required package IDs"
    )
    required_agents: List[str] = Field(
        default_factory=list,
        description="Required agent slugs to run these workflows"
    )

    # Content summary
    components: Dict[str, int] = Field(
        default_factory=dict,
        description="Summary counts (workflows, scheduled, etc.)"
    )

    tags: List[str] = Field(
        default_factory=list,
        description="Tags for discovery"
    )
    created_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Package creation date"
    )


# =============================================================================
# TOOL/MCP SERVER PACKAGE MODELS
# =============================================================================


class ToolEntry(BaseModel):
    """
    Individual tool within an MCP server entry.

    Documents a specific tool provided by an MCP server.
    """
    name: str = Field(
        description="Tool name as exposed by the MCP server"
    )
    description: Optional[str] = Field(
        default=None,
        description="What the tool does"
    )
    required_params: List[str] = Field(
        default_factory=list,
        description="Required parameter names"
    )
    optional_params: List[str] = Field(
        default_factory=list,
        description="Optional parameter names"
    )
    returns: Optional[str] = Field(
        default=None,
        description="Description of what the tool returns"
    )


class MCPServerEntry(BaseModel):
    """
    MCP server entry in a tool index.

    MCP servers provide tools that agents can call. Each server may expose
    multiple tools.
    """
    slug: str = Field(
        description="Server slug (unique identifier)"
    )
    display_name: str = Field(
        description="Human-readable server name"
    )
    description: Optional[str] = Field(
        default=None,
        description="Brief description of what this server provides"
    )
    transport_type: Literal["sse", "stdio", "websocket"] = Field(
        default="sse",
        description="MCP transport type"
    )
    scope: Literal["platform", "ecosystem", "agent"] = Field(
        default="platform",
        description="Scope of the server's availability"
    )
    is_official: bool = Field(
        default=False,
        description="Whether this is an official third-party server"
    )
    is_internal: bool = Field(
        default=False,
        description="Whether this is an internal infrastructure server"
    )
    config_file: Optional[str] = Field(
        default=None,
        description="Path to server YAML config if separate from index"
    )
    enabled: bool = Field(
        default=True,
        description="Whether this server is enabled"
    )
    required_secrets: List[str] = Field(
        default_factory=list,
        description="Secret keys required for this server"
    )
    default_capability_tags: List[str] = Field(
        default_factory=list,
        description="Default capability tags for tools from this server"
    )
    tools: List[ToolEntry] = Field(
        default_factory=list,
        description="Tools provided by this server"
    )


class ToolIndex(BaseModel):
    """
    Tool/MCP server index for a tool package or system tools.

    Located at:
    - packages/tools/{package_id}/index.json (standalone tool packages)
    - packages/platform/system/tools/index.json (platform tools)
    """
    description: Optional[str] = Field(
        default=None,
        description="Description of this tool collection"
    )
    servers: List[MCPServerEntry] = Field(
        default_factory=list,
        description="List of MCP server entries"
    )


class ToolPackageManifest(BaseModel):
    """
    Manifest for standalone tool/MCP server packages.

    Tool packages bundle MCP server definitions that can be installed
    and made available to agents.

    Located at packages/tools/{package_id}/manifest.json
    """
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the tool package"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version"
    )

    package_type: Literal["tool"] = Field(
        default="tool",
        description="Package type (always 'tool' for tool packages)"
    )

    author: Optional[str] = Field(
        default=None,
        description="Package author"
    )
    license: Optional[str] = Field(
        default=None,
        description="Package license"
    )

    # Dependencies
    requires: List[str] = Field(
        default_factory=list,
        description="Required package IDs"
    )

    # Content summary
    components: Dict[str, int] = Field(
        default_factory=dict,
        description="Summary counts (servers, tools, etc.)"
    )

    # Installation requirements
    required_secrets: List[str] = Field(
        default_factory=list,
        description="API keys or secrets required by servers in this package"
    )

    tags: List[str] = Field(
        default_factory=list,
        description="Tags for discovery"
    )
    created_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Package creation date"
    )


# =============================================================================
# CONTENT PACKAGE MODELS
# =============================================================================


class ContentPackageManifest(BaseModel):
    """
    Manifest for standalone content packages (newsletter archives, document collections).

    Content packages are self-contained document collections that:
    - Create their own vector collection
    - Can be installed into any ecosystem
    - Are searchable via RAG
    - May include an optional author agent persona

    Located at packages/content/{package_id}/manifest.json
    """
    # Required fields
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the content package"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version"
    )

    # Content package type
    package_type: Literal["content"] = Field(
        default="content",
        description="Package type (always 'content' for content packages)"
    )
    content_type: Literal["newsletter", "documentation", "knowledge_base", "archive"] = Field(
        default="documentation",
        description="Type of content in this package"
    )

    # Author/source metadata
    author: Optional[str] = Field(
        default=None,
        description="Content author or publication name"
    )
    author_url: Optional[str] = Field(
        default=None,
        description="Author website or URL"
    )
    license: Optional[str] = Field(
        default=None,
        description="Content license"
    )

    # Vector collection configuration
    collection_name: Optional[str] = Field(
        default=None,
        description="Vector collection name. Defaults to package_id if not specified."
    )
    collection_description: Optional[str] = Field(
        default=None,
        description="Description of the vector collection"
    )
    embedding_model: Optional[str] = Field(
        default=None,
        description="Embedding model to use. Uses system default if not specified."
    )

    # Installation configuration
    target_ecosystem: Optional[str] = Field(
        default=None,
        description="Default ecosystem to install into (e.g., 'admin'). Can be overridden during install."
    )
    requires: List[str] = Field(
        default_factory=list,
        description="Required package IDs (e.g., ['platform'] for platform package)"
    )

    # Content summary
    components: Dict[str, int] = Field(
        default_factory=dict,
        description="Summary counts (documents, categories, total_words, etc.)"
    )

    # Optional agent persona
    author_agent: Optional[str] = Field(
        default=None,
        description="Path to author agent YAML config (e.g., 'agent/sonder.yaml')"
    )

    # Metadata
    created_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Package creation date"
    )
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and discovery"
    )


# =============================================================================
# AGENT PACKAGE MODELS
# =============================================================================


class UIComponentToolMatch(BaseModel):
    """
    Match a tool call's source server + name so the platform's
    tool-result middleware can attach a UI hint to that tool's result.

    Both fields are optional; at least one must be set. A field left
    unset acts as a wildcard for that dimension (e.g. mcp_server set
    with no tool_name matches every tool from that server). This keeps
    declarations terse — declare once for an MCP server with a
    consistent visualization, refine per-tool when the renderer
    diverges.
    """

    mcp_server: Optional[str] = Field(
        default=None,
        description="MCP server slug whose tool calls trigger this component"
    )
    tool_name: Optional[str] = Field(
        default=None,
        description="Tool name to match. Omit to match all tools from mcp_server"
    )

    def __init__(self, **data: Any):
        super().__init__(**data)
        if not self.mcp_server and not self.tool_name:
            raise ValueError(
                "triggers.tool_results_matching requires at least one of "
                "mcp_server, tool_name"
            )


class UIComponentTriggers(BaseModel):
    """
    Declarative wiring from data → UI render. One trigger kind today
    (tool result match); wrapper leaves room for future kinds without
    breaking the schema.
    """

    tool_results_matching: Optional[UIComponentToolMatch] = Field(
        default=None,
        description=(
            "When a tool result with matching server/name reaches chat, "
            "the platform attaches this component's resource_uri as the "
            "result's _meta.ui hint. A tool that already emitted its own "
            "_meta.ui wins — triggers only fill in when missing."
        )
    )


class UIComponentDeclaration(BaseModel):
    """
    Declares a UI component an agent uses to render inline in chat.

    The component's actual HTML or Remote-DOM lives as an ecosystem
    asset under ``imports/packages/platform/ecosystems/<slug>/ui-assets/``
    (seeded from the tenant package) or written at runtime via the
    platform ``ecosystem-ui`` MCP server. The platform serves the
    rendered bytes; tenants ship and author the markup.

    Resolution flow:
      1. Tool call returns a result.
      2. Platform tool-result middleware reads the agent's
         ``ui_components`` from settings; if a component's
         ``triggers.tool_results_matching`` matches the call, the
         middleware attaches the component's ``resource_uri`` as
         ``_meta.ui.resourceUri`` on the result.
      3. Chat frontend's UIResourceRenderer fetches the resource via
         the persistent MCP client session.
      4. Resource gate (built from ``ui_components``) confirms the URI
         is declared by this agent.
      5. Sandbox iframe renders the asset inline.

    Manifests stay backward-compatible: agents with no UI surface omit
    ``ui_components`` entirely. ``triggers`` is itself optional —
    components without a trigger can still be invoked manually by a
    skill or by a tool that emits its own ``_meta.ui``.
    """

    name: str = Field(
        description="Stable component identifier within the agent package"
    )
    description: Optional[str] = Field(
        default=None,
        description="What the component shows / what it's for"
    )
    mcp_server: str = Field(
        description=(
            "Slug of the MCP server that hosts the component bundle. "
            "For platform-served tenant assets, use 'ecosystem-ui'."
        )
    )
    resource_uri: str = Field(
        description=(
            "Full ui:// URI the component is served from "
            "(e.g. 'ui://ecosystem-ui/polygone/simulation-surface')"
        )
    )
    mime_type: Optional[str] = Field(
        default=None,
        description=(
            "Optional content-type hint. Defaults are inferred by the "
            "MCP client: 'text/html' for static markup or "
            "'application/vnd.mcp-ui.remote-dom+javascript' for Remote-DOM."
        )
    )
    surfaces: List[Literal["chat", "panel", "modal", "discover"]] = Field(
        default_factory=lambda: ["chat"],
        description=(
            "Where the host is allowed to render the component. 'chat' = "
            "inline message body; 'panel' = curator sidebar; 'modal' = "
            "dialog; 'discover' = public discovery surface."
        )
    )
    triggers: Optional[UIComponentTriggers] = Field(
        default=None,
        description=(
            "Optional declarative wiring from data to render. Read by "
            "the platform tool-result middleware to auto-attach _meta.ui "
            "hints — no tenant code required."
        )
    )

    @field_validator("resource_uri")
    @classmethod
    def _validate_resource_uri(cls, v: str) -> str:
        """Reject anything that isn't a ui:// URI to keep the auth surface flat."""
        if not isinstance(v, str) or not v.startswith("ui://"):
            raise ValueError(
                f"ui_components.resource_uri must start with 'ui://'; got: {v!r}"
            )
        # Must have a server segment after the scheme.
        without_scheme = v[len("ui://"):]
        if "/" not in without_scheme or not without_scheme.split("/")[0]:
            raise ValueError(
                f"ui_components.resource_uri must be 'ui://<server>/<path>'; got: {v!r}"
            )
        return v


class UIActionPolicy(BaseModel):
    """
    Authorization rules for actions emitted by an agent's UI components.

    When a Remote-DOM button or form inside an inline UI artifact emits
    an action (``tool``, ``prompt``, ``synthetic_turn``, etc.), the host
    consults this policy at dispatch time. Policy semantics:

      - ``allow_tool_calls``: tool slugs (or single ``"*"``) the embedded
        UI is allowed to request via the chat. Anything else is blocked.
        Default is empty — the safe stance is to require explicit opt-in.
      - ``allow_prompts``: whether ``prompt`` actions are permitted at
        all. False by default — agents that want clickable prompt
        starters must opt in.
      - ``require_confirmation``: tool slugs that need an explicit user
        click to confirm before the call reaches the chat. Intended for
        actions with side effects (delete, send, publish).
      - ``allow_synthetic_turns``: whether form-modal submissions can be
        injected as synthetic conversation turns. True by default — the
        modal lives on host-controlled surface anyway.

    Like ``ui_components``, this field is optional. When absent the host
    falls back to the platform default — currently DEFAULT-ALLOW for
    tool dispatch so existing agents keep working. Agents that want a
    tighter posture should declare the policy explicitly.
    """

    allow_tool_calls: List[str] = Field(
        default_factory=list,
        description=(
            "Tool slugs the embedded UI can request. Use ['*'] to allow "
            "any tool the agent already has access to."
        )
    )
    allow_prompts: bool = Field(
        default=True,
        description=(
            "Whether 'prompt' actions (clickable starters) are permitted."
        )
    )
    require_confirmation: List[str] = Field(
        default_factory=list,
        description=(
            "Tool slugs that need explicit user confirmation before "
            "dispatching the call into the chat."
        )
    )
    allow_synthetic_turns: bool = Field(
        default=True,
        description=(
            "Whether host-side form submissions may inject a synthetic "
            "turn into the conversation. False blocks the form->chat "
            "loop and keeps form values entity-side only."
        )
    )


class AgentPackageManifest(BaseModel):
    """
    Manifest for standalone agent packages.

    Agent packages bundle a single agent definition that can be installed
    into any ecosystem. This enables:
    - Granular agent installation (don't need full ecosystem)
    - Agent sharing and reuse across ecosystems
    - Agent marketplaces and registries
    - Independent versioning of agents

    Located at packages/agents/{package_id}/manifest.json
    """
    # Required fields
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the agent package (typically agent slug)"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version"
    )

    # Agent package type
    package_type: Literal["agent"] = Field(
        default="agent",
        description="Package type (always 'agent' for agent packages)"
    )

    # Agent metadata
    agent_slug: str = Field(
        description="The agent's slug (unique identifier within ecosystem)"
    )
    agent_name: str = Field(
        description="Human-readable agent name"
    )
    agent_email: Optional[str] = Field(
        default=None,
        description="Agent email (auto-generated if not specified)"
    )

    # Author/source metadata
    author: Optional[str] = Field(
        default=None,
        description="Package author"
    )
    author_url: Optional[str] = Field(
        default=None,
        description="Author website or URL"
    )
    license: Optional[str] = Field(
        default=None,
        description="Package license"
    )

    # Installation configuration
    target_ecosystem: Optional[str] = Field(
        default=None,
        description="Default ecosystem to install into. Can be overridden during install."
    )
    is_platform_agent: bool = Field(
        default=False,
        description="Whether this agent should be a system agent (cascades to all ecosystems)"
    )

    # Dependencies
    requires: List[str] = Field(
        default_factory=list,
        description="Required package IDs that must be installed first"
    )
    required_capabilities: List[str] = Field(
        default_factory=list,
        description="Platform capabilities required (e.g., 'mcp:content', 'mcp:memory')"
    )
    required_mcp_servers: List[str] = Field(
        default_factory=list,
        description="MCP servers this agent needs access to"
    )

    # Model configuration
    default_provider: Optional[str] = Field(
        default=None,
        description="Default LLM provider (e.g., 'openrouter', 'anthropic'). Inherits from ecosystem if not set."
    )
    default_model: Optional[str] = Field(
        default=None,
        description="Default model ID. Inherits from ecosystem if not set."
    )
    compatible_providers: List[str] = Field(
        default_factory=list,
        description="List of compatible LLM providers this agent works with"
    )

    # Content summary
    components: Dict[str, int] = Field(
        default_factory=dict,
        description="Summary counts (capabilities, tools, documents, etc.)"
    )

    # Agent capabilities declared in package
    capabilities: List[str] = Field(
        default_factory=list,
        description="Capability tags the agent has (from capability taxonomy)"
    )

    # Optional bundled content
    includes_documents: bool = Field(
        default=False,
        description="Whether this package includes agent-specific documents"
    )
    includes_skills: bool = Field(
        default=False,
        description="Whether this package includes agent-specific skills"
    )
    includes_files: bool = Field(
        default=False,
        description="Whether this package includes package-local assets (e.g., files/avatar.png)"
    )

    # Inline UI surface
    # Optional. Agents that ship UI components (forms, cards, dashboards)
    # declare them here so the host can list them up front and apply the
    # dispatch policy uniformly. See UIComponentDeclaration / UIActionPolicy.
    ui_components: Optional[List[UIComponentDeclaration]] = Field(
        default=None,
        description=(
            "UI components this agent renders inline. Resolved through the "
            "agent's MCP servers via the ui:// resource scheme. Absent = "
            "agent has no inline UI surface."
        )
    )
    ui_action_policy: Optional[UIActionPolicy] = Field(
        default=None,
        description=(
            "Authorization for actions emitted by this agent's UI. Absent "
            "= platform DEFAULT-ALLOW (current behavior). Provide explicitly "
            "to tighten or restrict the dispatch surface."
        )
    )

    # Metadata
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and discovery"
    )
    created_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Package creation date"
    )
    homepage: Optional[str] = Field(
        default=None,
        description="Package homepage URL"
    )
    repository: Optional[str] = Field(
        default=None,
        description="Source repository URL"
    )

    @field_validator("created_at", mode="before")
    @classmethod
    def parse_created_at(cls, v):
        """Parse date strings to date objects."""
        if v is None:
            return None
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            try:
                return date.fromisoformat(v.split("T")[0])
            except ValueError:
                return v
        return v


# =============================================================================
# JOB PACKAGE MODELS
# =============================================================================


class OperatingModePackageManifest(BaseModel):
    """
    Manifest for standalone operating-mode packages.

    Operating-mode packages bundle a single OperatingMode definition (an agent
    posture — plan / investigate / audit / content-creation) that can be installed
    into any ecosystem. Mirrors JobPackageManifest.

    Located at packages/operating_modes/{package_id}/manifest.json
    """
    # Required fields
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the package (typically the mode slug)"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version"
    )

    # Operating-mode package type
    package_type: Literal["operating_mode"] = Field(
        default="operating_mode",
        description="Package type (always 'operating_mode')"
    )

    # Mode metadata
    mode_slug: str = Field(
        description="The operating mode's slug (unique identifier)"
    )
    mode_display_name: str = Field(
        description="Human-readable mode name"
    )
    mode_category: str = Field(
        default="general",
        description="Mode category (plan, investigate, audit, content, etc.)"
    )

    # Author/source metadata
    author: Optional[str] = Field(default=None, description="Package author")
    author_url: Optional[str] = Field(default=None, description="Author website or URL")
    license: Optional[str] = Field(default=None, description="Package license")

    # Scope and visibility
    owner_scope: Literal["ecosystem", "system"] = Field(
        default="system",
        description="Whether the mode is ecosystem-specific or system-wide"
    )
    visibility: Literal["ecosystem_only", "system", "public", "superuser_only"] = Field(
        default="system",
        description="Mode visibility level"
    )
    assignability: Literal["any_agent", "platform_agents_only", "non_platform_only", "system_agents_only", "non_system_only"] = Field(
        default="any_agent",
        description="Which agents can use this mode"
    )

    # Dependencies / metadata
    requires: List[str] = Field(
        default_factory=list,
        description="Required package IDs that must be installed first"
    )
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and discovery"
    )


class PluginEntryPoint(BaseModel):
    """One callable entry point a plugin exposes, with its I/O contract.

    The ``output_schema`` is the runtime contract the sandbox result envelope's
    ``output`` is validated against (like an Instinct's Pydantic contract).
    ``deterministic: true`` means the entry point is pure — no host callback and
    no egress — the cheapest and safest execution class.
    """
    name: str = Field(description="Function name the plugin exports (e.g. 'biif')")
    hook: Literal[
        "callable", "skill_backend", "instinct_scorer", "computed_field", "event"
    ] = Field(
        default="callable",
        description="Where this entry point binds (see docs/plans/TENANT_PLUGIN_SYSTEM.md §3 hooks)",
    )
    input_schema: Dict[str, Any] = Field(
        default_factory=dict, description="JSON Schema for the typed input"
    )
    output_schema: Dict[str, Any] = Field(
        default_factory=dict,
        description="JSON Schema the result envelope's output must satisfy",
    )
    deterministic: bool = Field(
        default=True,
        description="True = pure (no host callback, no egress) — the cheapest, safest class",
    )


class PluginResourceLimits(BaseModel):
    """Per-execution resource ceilings. Clamped to platform maximums at runtime."""
    timeout_seconds: int = Field(default=10, ge=1, le=300)
    memory_mb: int = Field(default=256, ge=32, le=4096)
    cpu: int = Field(default=1, ge=1, le=8)


class PluginPackageManifest(BaseModel):
    """
    Manifest for standalone tenant plugin packages (tenant-authored runnable code).

    A plugin bundles well-scoped runnable files plus this manifest declaring the
    entry points, requested capabilities, egress allowlist, and resource limits.
    It flows through the package audit/approval pipeline (Phase 1) and later
    executes in the E2B/Firecracker sandbox with zero ambient authority, bound to
    declared hooks (Phase 2+). Every field is auditable config — the code is the
    only thing that actually crosses the trust boundary. Mirrors
    OperatingModePackageManifest.

    Located at imports/packages/plugins/{package_id}/manifest.json.
    See docs/plans/TENANT_PLUGIN_SYSTEM.md.
    """
    # Required fields
    format_version: str = Field(description="Package format version (e.g. '1.0')")
    package_id: str = Field(
        description="Unique package id (typically the plugin slug)"
    )
    display_name: str = Field(description="Human-readable package name")
    description: str = Field(description="Package description")
    version: str = Field(description="Package version")

    # Plugin package type
    package_type: Literal["plugin"] = Field(
        default="plugin", description="Package type (always 'plugin')"
    )

    # Plugin identity + runtime
    plugin_slug: str = Field(description="The plugin's slug (unique identifier)")
    runtime: str = Field(
        default="python3.11",
        description="Execution runtime (python3.11 | node20 | ...). Dispatch is runtime-agnostic.",
    )
    target_ecosystem: Optional[str] = Field(
        default=None,
        description="Ecosystem slug this plugin is scoped to; None = platform-shipped",
    )
    is_platform_agent: bool = Field(
        default=False,
        description="Platform-shipped (signed) vs tenant-authored plugin",
    )

    # The auditable contract
    entry_points: List[PluginEntryPoint] = Field(
        default_factory=list,
        description="Named callable entry points + their I/O contracts",
    )
    requested_capabilities: List[str] = Field(
        default_factory=list,
        description="Scoped, risk-weighted capabilities the plugin may use via the host callback",
    )
    egress_allowlist: List[str] = Field(
        default_factory=list,
        description="Hosts the sandbox may reach; empty = no network (default-deny)",
    )
    limits: PluginResourceLimits = Field(
        default_factory=PluginResourceLimits,
        description="Per-execution resource ceilings",
    )
    source_files: List[str] = Field(
        default_factory=list,
        description="Code files that make up the plugin (relative to the package root)",
    )

    # Author/source metadata
    author: Optional[str] = Field(default=None, description="Package author")
    author_url: Optional[str] = Field(default=None, description="Author website or URL")
    license: Optional[str] = Field(default=None, description="Package license")
    requires: List[str] = Field(
        default_factory=list, description="Required package IDs installed first"
    )
    tags: List[str] = Field(
        default_factory=list, description="Tags for categorization and discovery"
    )


class JobPackageManifest(BaseModel):
    """
    Manifest for standalone job packages.

    Job packages bundle a single job definition that can be installed
    into any ecosystem and assigned to agents. This enables:
    - Granular job installation (don't need full ecosystem)
    - Job sharing and reuse across ecosystems
    - Job marketplaces and registries
    - Independent versioning of jobs

    Located at packages/jobs/{package_id}/manifest.json
    """
    # Required fields
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the job package (typically job slug)"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version"
    )

    # Job package type
    package_type: Literal["job"] = Field(
        default="job",
        description="Package type (always 'job' for job packages)"
    )

    # Job metadata
    job_slug: str = Field(
        description="The job's slug (unique identifier)"
    )
    job_display_name: str = Field(
        description="Human-readable job name"
    )
    job_category: str = Field(
        default="general",
        description="Job category (knowledge, creation, communication, etc.)"
    )

    # Author/source metadata
    author: Optional[str] = Field(
        default=None,
        description="Package author"
    )
    author_url: Optional[str] = Field(
        default=None,
        description="Author website or URL"
    )
    license: Optional[str] = Field(
        default=None,
        description="Package license"
    )

    # Job scope and visibility
    owner_scope: Literal["ecosystem", "system"] = Field(
        default="system",
        description="Whether job is ecosystem-specific or system-wide"
    )
    visibility: Literal["ecosystem_only", "system", "public", "superuser_only"] = Field(
        default="system",
        description="Job visibility level"
    )
    assignability: Literal["any_agent", "platform_agents_only", "non_platform_only", "system_agents_only", "non_system_only"] = Field(
        default="any_agent",
        description="Which agents can be assigned this job"
    )

    # Dependencies
    requires: List[str] = Field(
        default_factory=list,
        description="Required package IDs that must be installed first"
    )
    required_mcp_servers: List[str] = Field(
        default_factory=list,
        description="MCP servers this job needs access to"
    )
    required_capabilities: List[str] = Field(
        default_factory=list,
        description="Platform capabilities required"
    )

    # Content summary
    components: Dict[str, int] = Field(
        default_factory=dict,
        description="Summary counts (tools, mcp_requirements, scheduled_tasks)"
    )
    has_scheduled_tasks: bool = Field(
        default=False,
        description="Whether this job includes scheduled tasks"
    )
    has_workflow_policy: bool = Field(
        default=False,
        description="Whether this job has workflow access policy"
    )

    # Metadata
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and discovery"
    )
    created_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Package creation date"
    )
    homepage: Optional[str] = Field(
        default=None,
        description="Package homepage URL"
    )
    repository: Optional[str] = Field(
        default=None,
        description="Source repository URL"
    )

    @field_validator("created_at", mode="before")
    @classmethod
    def parse_job_created_at(cls, v):
        """Parse date strings to date objects."""
        if v is None:
            return None
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            try:
                return date.fromisoformat(v.split("T")[0])
            except ValueError:
                return v
        return v


class MCPServerPackageManifest(BaseModel):
    """
    Manifest for standalone MCP server packages.

    MCP server packages bundle a single server definition that can be installed
    and configured per ecosystem. This enables:
    - Modular server installation
    - Independent versioning of servers
    - Tool capability mapping separation
    - Third-party MCP server packages

    Located at packages/mcp_servers/{package_id}/manifest.json
    """
    # Required fields
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique identifier for the MCP server package"
    )
    display_name: str = Field(
        description="Human-readable package name"
    )
    description: str = Field(
        description="Package description"
    )
    version: str = Field(
        description="Package version"
    )

    # MCP server package type
    package_type: Literal["mcp_server"] = Field(
        default="mcp_server",
        description="Package type (always 'mcp_server' for MCP server packages)"
    )

    # MCP server metadata
    server_name: str = Field(
        description="The server's unique name/slug"
    )
    server_display_name: str = Field(
        description="Human-readable server name"
    )
    transport_type: str = Field(
        default="sse",
        description="MCP transport type (sse, stdio)"
    )
    scope: Literal["platform", "ecosystem"] = Field(
        default="ecosystem",
        description="Server scope - platform-wide or per-ecosystem"
    )

    # Server classification
    is_internal: bool = Field(
        default=True,
        description="True for LaborForge internal servers"
    )
    is_official: bool = Field(
        default=False,
        description="True for third-party official MCP servers"
    )

    # Installation configuration
    install_type: Literal["docker", "local", "cloud", "runtime"] = Field(
        default="docker",
        description="How the server is installed: docker (container), local (host machine), cloud (SaaS), runtime (MCP runtime gateway)"
    )
    docker_image: Optional[str] = Field(
        default=None,
        description="Docker image for docker install type"
    )

    # Prerequisites for local servers
    prerequisites: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Software prerequisites for local install type. Each: {name, check_command, build_command, docs_url}"
    )

    # Health check configuration
    health_check: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Health check config: {endpoint, expected_status, timeout_ms}"
    )

    # Authentication
    #
    # Allowed values track the auth-minter registry in
    # modules/mcp/auth_minters.py. Adding a new auth shape requires:
    #   1. Implement an AuthMinter and register it in _MINTERS
    #   2. Add the string here so manifest validation accepts it
    #   3. Document the manifest contract in MCP_AUTH_TYPES.md
    # Skipping step 2 makes the seeder silently drop the package with
    # "Failed to parse MCP server manifest" (Pydantic Literal mismatch).
    # That's how liminal-game's `shared_secret_jwt` declaration from PR
    # #220 went unseeded — the auth minter accepted it but the manifest
    # validator didn't, so the package was rejected before reaching the
    # seeder. Keep this list and the registry in lockstep.
    auth_type: Literal["none", "static", "oauth", "api_key", "shared_secret_jwt"] = Field(
        default="none",
        description="Authentication type required by this server"
    )

    # Action point cost
    action_cost: int = Field(
        default=3,
        description="Action points consumed per tool call (default 3 for internal, 5 for external)"
    )

    # Target ecosystems (null = platform-wide)
    target_ecosystems: Optional[List[str]] = Field(
        default=None,
        description="Ecosystem slugs to install into. Null = platform-wide or inherit from api_keys.yaml"
    )

    # Notes for local-only servers
    notes: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Additional notes: {local_only, requires_local_software, description}"
    )

    # Author/source metadata
    author: Optional[str] = Field(
        default=None,
        description="Package author"
    )
    author_url: Optional[str] = Field(
        default=None,
        description="Author website or URL"
    )
    license: Optional[str] = Field(
        default=None,
        description="Package license"
    )

    # Capabilities provided
    provides_capabilities: List[str] = Field(
        default_factory=list,
        description="Capabilities provided by this server's tools"
    )

    # Secret requirements
    # Can be list of strings (e.g., ["API_KEY"]) or structured dicts
    # (e.g., [{"key": "API_KEY", "description": "...", "required": true}])
    required_secrets: List[Union[str, Dict[str, Any]]] = Field(
        default_factory=list,
        description="Secrets required for this server to function"
    )
    optional_secrets: List[Union[str, Dict[str, Any]]] = Field(
        default_factory=list,
        description="Optional secrets that enable additional features"
    )

    # Dependencies
    requires: List[str] = Field(
        default_factory=list,
        description="Required package IDs that must be installed first"
    )

    # Content summary
    tool_count: int = Field(
        default=0,
        description="Number of tools provided by this server"
    )

    # Metadata
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and discovery"
    )
    created_at: Optional[Union[date, str]] = Field(
        default=None,
        description="Package creation date"
    )
    homepage: Optional[str] = Field(
        default=None,
        description="Package homepage URL"
    )
    repository: Optional[str] = Field(
        default=None,
        description="Source repository URL"
    )

    # External repository for local MCP servers that need cloning
    external_repo: Optional[Dict[str, Any]] = Field(
        default=None,
        description="External repo to clone for local install_type servers. Fields: url, branch, target_dir, post_clone_commands"
    )

    # === Deployment runtime metadata ===
    #
    # The `runtime` block carries the data the CLI + reset path need to bring
    # this server up as part of the live stack: the compose service name,
    # localhost port, category (drives Skip* flag gating), and the env-profile
    # set membership (which LABORFORGE_ENV environments seed it).
    #
    # Historical motivation: Go's cli/internal/tools/lifecycle/mcp_profiles.go
    # carried a hand-maintained `AllMCPServers()` registry that duplicated the
    # data already on disk in each package, while the Python
    # `modules.mcp_environment_profiles` carried a parallel CORE_SERVERS /
    # DEV_SERVERS / LOCAL_SERVERS / PROD_SERVERS truth. The two drifted
    # repeatedly (mcp-scratchpad, mcp-ecosystem-ui, mcp-import-security,
    # mcp-campaigns, mcp-ui-compose — every one of those was a silent
    # "compose has it, registry doesn't, instance points at unresolved
    # hostname" bug).
    #
    # Making `runtime` part of the manifest closes that drift class: when a
    # new package is added the Go loader picks it up on next reset and the
    # Python seeder reads the same block. When this block is absent the
    # package is considered "not part of the platform startup set" — those
    # are user-scoped (obs-studio, davinci-resolve, unity-mcp), credential-
    # gated (browserbase, firecrawl), or template-only entries.
    #
    # Fields:
    #   compose_service_name: docker service name (defaults to f"mcp-{package_id}")
    #   port: localhost host port mapped from the container
    #   category: one of core | vision | browser | social | federation |
    #             claude-code | external | infrastructure | gaming
    #   compose_profile: docker compose profile gate (e.g. "gaming")
    #   overlay_file: opt-in overlay compose file path (skipped from default reset)
    #   requires_sibling_dir: path relative to repo root that must exist
    #                         (sibling-repo build context, e.g. "../hovergame")
    #   skip_flag: name of the CLI reset Skip* toggle that deselects this
    #              server (e.g. "SkipBrowser"). Used by docs/menu rendering.
    #   env_profiles: list of env-profile names that include this server.
    #                 Valid values: "core", "dev", "local", "prod", "minimal".
    #                 "core" implies all four.
    runtime: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Deployment runtime metadata: compose service name, port, category, "
            "env-profile membership, skip-flag binding. See class docstring above. "
            "Absent for user-scoped, credential-gated, or template-only packages."
        ),
    )

    @field_validator("created_at", mode="before")
    @classmethod
    def parse_mcp_created_at(cls, v):
        """Parse date strings to date objects."""
        if v is None:
            return None
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            try:
                return date.fromisoformat(v.split("T")[0])
            except ValueError:
                return v
        return v


class TenantStatePackageManifest(BaseModel):
    """
    Manifest for a tenant-state snapshot package.

    A tenant-state package captures the FULL operational state of one
    ecosystem at a point in time — not just definitions (agents, skills,
    jobs; those live in their own packages), but the learned/derived
    state: memories, conversations, eval runs and their baselines,
    degradation history, timeline events, LangGraph checkpoints.

    Why this is a distinct package type:

    - It is NOT shippable as a reusable bundle. It pins to one tenant,
      one instance, one point in time. You don't "install" a tenant-
      state package into multiple ecosystems — you restore or migrate
      it into exactly one.
    - It must NEVER be picked up by the seed sweep. The analyzer scans
      imports/packages/** for manifest.json; tenant-state snapshots
      live in imports/snapshots/ to stay out of that sweep. Explicit
      import only.
    - It carries large opaque payloads (embeddings, message bodies)
      that the analyzer treats as blobs, not as inspectable YAML.
    - It is schema-version-sensitive in a way shippable packages
      aren't: restoring a snapshot into a DB at a different Alembic
      revision requires explicit migration acknowledgement.

    Two restore modes are supported at import time:
      - restore: match by source_ecosystem_id, fail if that ID is
        occupied by an unrelated ecosystem. Preserves integer IDs
        throughout the FK graph. Used for disaster recovery and
        reset-with-preservation.
      - migrate: create a new ecosystem with a new ID, remap every
        FK reference via a slug-keyed translation table. Used for
        cross-instance transport (enterprise customer migration,
        dev→staging promotion).

    See docs/architecture/TENANT_STATE_EXPORT.md for the end-to-end
    lifecycle, restore semantics, redaction rules, and the gap-entity
    list (which DB tables participate and in what order).
    """

    # --- Base package fields (match PackageManifest shape) ---
    format_version: str = Field(
        description="Package format version (e.g., '1.0')"
    )
    package_id: str = Field(
        description="Unique id for this snapshot, typically {ecosystem_slug}-{snapshot_at}"
    )
    display_name: str = Field(
        description="Human-readable snapshot label"
    )
    description: str = Field(
        description="Snapshot description (what/when/why)"
    )
    version: str = Field(
        description="Snapshot version — use '{schema_version}+{epoch}' or similar"
    )
    package_type: Literal["tenant-state"] = Field(
        default="tenant-state",
        description="Always 'tenant-state' for snapshot packages"
    )
    author: Optional[str] = Field(default=None)
    author_url: Optional[str] = Field(default=None)
    license: Optional[str] = Field(
        default=None,
        description="Snapshot license/use-policy. Defaults to private."
    )
    created_at: Optional[Union[date, str]] = Field(default=None)
    requires: List[str] = Field(
        default_factory=list,
        description="Agent/skill/workflow packages this snapshot references by id"
    )
    tags: List[str] = Field(default_factory=list)

    # --- Tenant-state specific fields ---
    source_ecosystem_slug: str = Field(
        description="Slug of the ecosystem this snapshot was taken from"
    )
    source_ecosystem_id: int = Field(
        description=(
            "Original numeric id of the source ecosystem. Used by "
            "restore mode to match into a receiver DB; ignored by "
            "migrate mode."
        )
    )
    source_instance_id: str = Field(
        description=(
            "Identifier of the source LaborForge instance "
            "(from imports/packages/platform/system/instance_config.yaml). "
            "Used to refuse same-instance round-trip import when "
            "receiver expects a foreign snapshot."
        )
    )
    snapshot_at: str = Field(
        description="ISO-8601 timestamp (UTC) when the snapshot was taken"
    )
    schema_version: str = Field(
        description=(
            "Alembic migration head at snapshot time, e.g., "
            "'7bd9d642ef00'. Import fails by default if the receiver "
            "is at a different revision; --force-schema-mismatch "
            "bypasses with explicit acknowledgement."
        )
    )

    # --- Section inventory ---
    # Every supported section lists its row count (0 = section present
    # but empty; null/missing = section intentionally excluded from
    # this snapshot). Importer validates all non-null sections have
    # their files on disk.
    sections: Dict[str, Optional[int]] = Field(
        default_factory=dict,
        description=(
            "Per-section row counts. Supported keys: ecosystem, agents, "
            "memberships, conversations, messages, memories, eval_runs, "
            "eval_results, eval_baselines, degradation_states, "
            "degradation_events, timeline_events, checkpoints, content_posts, "
            "versioning, cost_records."
        )
    )

    # --- Redaction / security flags ---
    redacted: bool = Field(
        default=False,
        description=(
            "True if PII-bearing fields were stripped/hashed on export. "
            "Cross-instance federation transports typically set this."
        )
    )
    redaction_policy: Optional[str] = Field(
        default=None,
        description=(
            "Name of the policy applied (e.g., 'federation-tier-3', "
            "'enterprise-migration'). Null when redacted=false."
        )
    )

    # --- Signature metadata (matches other package types) ---
    signature: Optional[str] = Field(
        default=None,
        description="Ed25519 signature hex over canonical manifest JSON"
    )
    signature_metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Signer identity, algorithm, key_fingerprint, signed_at"
    )

    # --- Optional metadata ---
    homepage: Optional[str] = Field(default=None)
    repository: Optional[str] = Field(default=None)

    @field_validator("created_at", mode="before")
    @classmethod
    def parse_tenant_state_created_at(cls, v):
        """Parse date strings to date objects."""
        if v is None:
            return None
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            try:
                return date.fromisoformat(v.split("T")[0])
            except ValueError:
                return v
        return v
