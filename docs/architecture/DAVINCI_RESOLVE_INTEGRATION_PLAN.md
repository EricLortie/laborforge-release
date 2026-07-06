# DaVinci Resolve Integration Plan

## Executive Summary

This document outlines the architecture for integrating DaVinci Resolve video editing capabilities into the LaborForge autonomous AI ecosystem. The integration enables AI agents to perform professional video editing, color grading, and compositing through natural language commands.

**Key Decision**: DaVinci Resolve MCP server should be installed **locally on the user's machine** and integrated through the platform's **external MCP server capabilities** rather than containerized. This is because:
1. DaVinci Resolve requires a GUI application running on the host
2. GPU access is needed for Neural Engine features
3. Project files and media are typically on local storage
4. The Resolve API connects via localhost socket

---

## Research Summary

### DaVinci Resolve MCP Server Landscape

Multiple MCP server implementations exist:

| Implementation | Tools | Focus |
|---------------|-------|-------|
| [samuelgursky/davinci-resolve-mcp](https://github.com/samuelgursky/davinci-resolve-mcp) | ~20 | Project/Timeline/Media basics |
| [apvlv/davinci-resolve-mcp](https://github.com/apvlv/davinci-resolve-mcp) | ~25 | Fusion integration |
| [tooflex/davinci-resolve-mcp](https://playbooks.com/mcp/tooflex/davinci-resolve-mcp) | 45+ | Full API coverage (recommended) |

### Available MCP Tools (45+ across 11 categories)

**Connection & System**
- `get_resolve_status` - Check connection status
- `get_resolve_version` - Version information
- `open_page(page_name)` - Switch pages (Media, Edit, Color, Fusion, Fairlight, Deliver)

**Project Management**
- `list_projects` - All available projects
- `get_current_project` - Current project info
- `create_project(name)` - Create new project
- `load_project(name)` - Open existing project
- `save_project` - Save current state
- `close_project` - Close current project

**Timeline Operations**
- `list_timelines` - All timelines in project
- `get_current_timeline` - Active timeline details
- `create_empty_timeline(name)` - New empty timeline
- `create_timeline_from_clips(name, clip_indices)` - Timeline from clips
- `set_current_timeline(index)` - Switch timelines
- `delete_timeline(index)` - Remove timeline
- `duplicate_timeline(index, name)` - Copy timeline
- `set_timeline_start_timecode(timecode)` - Set TC start
- `add_track(track_type)` - Add video/audio track
- `delete_track(track_type, index)` - Remove track
- `set_track_name(track_type, index, name)` - Name track
- `enable_track` / `lock_track` - Track state

**Media Pool Operations**
- `list_media_pool_clips` - All clips in current folder
- `import_media(file_paths)` - Import media files
- `create_folder(name)` - Create media bin
- `get_current_folder` - Current folder info
- `set_current_folder(path)` - Navigate folders
- `append_clips_to_timeline(clip_indices)` - Add to timeline
- `delete_clips(clip_indices)` - Remove clips

**Editing Operations**
- `get_playhead_position` - Current timecode
- `set_playhead_position(timecode)` - Seek to timecode
- `start_playback` / `stop_playback` - Transport control
- `get_timeline_items(track_type, track_index)` - Items on track
- `split_clip_at_playhead` - Razor at playhead
- `ripple_delete` - Remove with ripple

**Color Grading**
- `add_color_node` - Add correction node
- `get_color_nodes` - List nodes on current clip
- `set_node_parameters(node_id, params)` - Adjust node
- `save_still` - Save frame to gallery
- `apply_still(still_id)` - Apply gallery grade
- `list_gallery_stills` - Available stills
- `apply_lut(lut_path)` - Apply LUT file
- `create_color_version` - Version control grades

**Markers**
- `add_marker(timecode, color, name, note)` - Add marker
- `get_markers` - List all markers
- `delete_marker(marker_id)` - Remove marker
- `extract_stills_from_markers` - Export marker frames

**Titles & Graphics**
- `add_text_plus(text, track, position)` - Text+ generator
- `get_text_plus_parameters(item_id)` - Text properties
- `set_text_plus_parameters(item_id, params)` - Update text

**Fusion Integration**
- `add_fusion_comp_to_clip(timeline_index, track_type, track_index, item_index)` - Add Fusion comp
- `create_fusion_node(node_type, parameters)` - Create node
- `create_fusion_node_chain(node_chain)` - Node chain
- `get_current_comp` - Active composition

**Rendering/Delivery**
- `get_render_presets` - Available presets
- `create_render_job(preset, output_path)` - Queue render
- `start_render` - Begin render queue
- `get_render_status` - Render progress
- `cancel_render` - Abort render

**Code Execution (Advanced)**
- `execute_python(code)` - Run Python in Resolve
- `execute_lua(script)` - Run Lua in Fusion

---

## Architecture

### Integration Pattern

```
┌─────────────────────────────────────────────────────────────────┐
│                    User's Local Machine                          │
│                                                                   │
│  ┌─────────────────┐    localhost:xxxx    ┌──────────────────┐  │
│  │ DaVinci Resolve │◄──────────────────────│ DaVinci MCP      │  │
│  │ Studio          │     (Python API)      │ Server (stdio)   │  │
│  └─────────────────┘                       └────────┬─────────┘  │
│                                                      │            │
└──────────────────────────────────────────────────────┼────────────┘
                                                       │ MCP Protocol
                                                       │ (stdio)
┌──────────────────────────────────────────────────────┼────────────┐
│                    LaborForge Platform               │            │
│                                                      ▼            │
│  ┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│  │ AI Agents       │◄──►│ MCP Client      │◄──►│ External MCP    │
│  │ (Edit, Color,   │    │ Manager         │    │ Server Registry │
│  │  Render, etc.)  │    └─────────────────┘    └─────────────────┘
│  └─────────────────┘                                              │
│          │                                                        │
│          ▼                                                        │
│  ┌─────────────────────────────────────────────────────────────┐ │
│  │ Video Editing Service Layer                                  │ │
│  │ - Project orchestration                                      │ │
│  │ - Workflow templates                                         │ │
│  │ - Cost tracking                                              │ │
│  │ - Render job queue                                           │ │
│  └─────────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────────┘
```

### Component Architecture

```
modules/
├── video_editing/                      # NEW: Video editing providers
│   ├── __init__.py
│   ├── video_editing_base.py           # Abstract base
│   └── davinci_provider.py             # DaVinci Resolve adapter
│
├── services/
│   └── video_editing_service.py        # NEW: Orchestration layer
│
├── api/
│   └── video_editing.py                # NEW: REST endpoints
│
└── mcp_servers/
    └── video_editing/                  # NEW: MCP tools for agents
        └── server.py

imports/packages/
├── platform/
│   └── system/
│       └── video_editing_providers.yaml # NEW: Provider config
│
└── mcp_servers/
    └── davinci-resolve/
        └── server.yaml                  # NEW: External MCP definition
```

---

## Implementation Phases

### Phase 1: Foundation (Week 1)

#### 1.1 External MCP Server Definition

Create `imports/packages/mcp_servers/davinci-resolve/server.yaml`:

```yaml
name: davinci-resolve
display_name: DaVinci Resolve Studio
description: |
  Professional video editing, color grading, and compositing via DaVinci Resolve.
  Provides AI agents with 45+ tools for complete video production control.

  Requires DaVinci Resolve Studio installed locally with scripting enabled.
  Documentation: https://github.com/tooflex/davinci-resolve-mcp

# Local installation - not Docker
docker_image: null
install_type: local
install_command: "pip install davinci-resolve-mcp"

# Communication via stdio (local process)
transport_type: stdio
stdio_config:
  command: "python"
  args: ["-m", "davinci_resolve_mcp.server"]
  env:
    RESOLVE_SCRIPT_API: "${RESOLVE_SCRIPT_API}"
    RESOLVE_SCRIPT_LIB: "${RESOLVE_SCRIPT_LIB}"

scope: user  # Per-user, not per-ecosystem (local software)
is_official: false
is_internal: false

# No secrets required - connects to local Resolve
required_secrets: []

# Capabilities for tool surfacing
capability_metadata:
  type: video_editing
  capabilities:
    project_management: true
    timeline_editing: true
    color_grading: true
    fusion_compositing: true
    audio_editing: true  # Fairlight
    rendering: true
    media_management: true
    markers: true
    titles: true

# Default permissions
default_permissions:
  permission_level: write
  rate_limit_per_minute: 120  # High for real-time editing
  allowed_tools: null  # All tools

# Tags for discovery
tags:
  - video
  - editing
  - color-grading
  - compositing
  - rendering
  - post-production
```

#### 1.2 Video Editing Provider Base

Create `modules/video_editing/video_editing_base.py`:

```python
from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional
from dataclasses import dataclass
from enum import Enum

class VideoEditingCapability(Enum):
    PROJECT_MANAGEMENT = "project_management"
    TIMELINE_EDITING = "timeline_editing"
    COLOR_GRADING = "color_grading"
    COMPOSITING = "compositing"
    AUDIO_EDITING = "audio_editing"
    RENDERING = "rendering"
    MEDIA_MANAGEMENT = "media_management"

@dataclass
class EditingProject:
    id: str
    name: str
    path: Optional[str]
    timelines: List[str]
    frame_rate: float
    resolution: tuple[int, int]

@dataclass
class Timeline:
    id: str
    name: str
    duration_frames: int
    track_count: Dict[str, int]  # {"video": 3, "audio": 4}
    markers: List[Dict]

@dataclass
class RenderJob:
    id: str
    status: str  # queued, rendering, completed, failed
    progress: float  # 0.0 - 1.0
    output_path: str
    preset: str

class VideoEditingProvider(ABC):
    """Base class for video editing software integration."""

    @abstractmethod
    async def connect(self) -> bool:
        """Establish connection to editing software."""
        pass

    @abstractmethod
    async def get_capabilities(self) -> List[VideoEditingCapability]:
        """Return supported capabilities."""
        pass

    # Project Management
    @abstractmethod
    async def list_projects(self) -> List[EditingProject]:
        pass

    @abstractmethod
    async def open_project(self, name: str) -> EditingProject:
        pass

    @abstractmethod
    async def create_project(self, name: str, settings: Dict) -> EditingProject:
        pass

    # Timeline Operations
    @abstractmethod
    async def get_timeline(self, timeline_id: str) -> Timeline:
        pass

    @abstractmethod
    async def create_timeline(self, name: str, settings: Dict) -> Timeline:
        pass

    # Media Management
    @abstractmethod
    async def import_media(self, file_paths: List[str]) -> List[Dict]:
        pass

    # Rendering
    @abstractmethod
    async def create_render_job(
        self,
        preset: str,
        output_path: str,
        timeline_id: Optional[str] = None
    ) -> RenderJob:
        pass

    @abstractmethod
    async def get_render_status(self, job_id: str) -> RenderJob:
        pass
```

#### 1.3 Provider Configuration

Create `imports/packages/platform/system/video_editing_providers.yaml`:

```yaml
providers:
  davinci_resolve:
    display_name: "DaVinci Resolve Studio"
    description: |
      Professional video editing, color grading, VFX, and audio post-production.
      Requires DaVinci Resolve Studio (v17+) installed locally.
    provider_type: "video_editing"
    is_active: true
    is_default: true
    is_public: true

    connection_config:
      connection_type: "local"  # Local software, not cloud API
      requires_resolve_running: true
      api_type: "mcp"  # Uses MCP server
      mcp_server: "davinci-resolve"
      timeout: 60

    capabilities:
      project_management: true
      timeline_editing: true
      color_grading: true
      fusion_compositing: true
      fairlight_audio: true
      rendering: true
      media_management: true
      markers: true
      titles: true
      ai_features:
        - scene_cut_detection
        - smart_reframe
        - voice_isolation
        - face_recognition
        - object_removal
        - speed_warp

    supported_formats:
      video_input:
        - "mp4"
        - "mov"
        - "avi"
        - "mxf"
        - "r3d"  # RED Raw
        - "braw"  # Blackmagic Raw
        - "prores"
      video_output:
        - "mp4"
        - "mov"
        - "prores"
        - "dnxhd"
        - "h264"
        - "h265"
        - "av1"
      audio:
        - "wav"
        - "aiff"
        - "mp3"
        - "aac"
        - "flac"
      image:
        - "jpg"
        - "png"
        - "tiff"
        - "exr"
        - "dpx"

    render_presets:
      - name: "YouTube 1080p"
        format: "mp4"
        codec: "h264"
        resolution: [1920, 1080]
        bitrate: "20Mbps"
      - name: "YouTube 4K"
        format: "mp4"
        codec: "h265"
        resolution: [3840, 2160]
        bitrate: "50Mbps"
      - name: "ProRes 422"
        format: "mov"
        codec: "prores_422"
        resolution: "source"
      - name: "ProRes 4444"
        format: "mov"
        codec: "prores_4444"
        resolution: "source"
      - name: "Social Media Vertical"
        format: "mp4"
        codec: "h264"
        resolution: [1080, 1920]

    # Requirements
    requirements:
      software: "DaVinci Resolve Studio 17+"
      python: "3.10+"
      platforms:
        - "windows"
        - "macos"
        # Linux unsupported by MCP server

    # Cost is local compute, no per-use charges
    cost_tracking: null
```

---

### Phase 2: Service Layer (Week 2)

#### 2.1 Video Editing Service

Create `modules/services/video_editing_service.py`:

```python
"""
Video Editing Service

Orchestrates video editing operations across providers (DaVinci Resolve, etc.)
Handles project management, workflow templates, and render job queuing.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

from modules.database import SessionLocal
from modules.models import FileRecord, Agent, Ecosystem
from modules.mcp.client_manager import get_mcp_client_manager

logger = logging.getLogger(__name__)


class VideoEditingService:
    """
    High-level video editing orchestration service.

    Provides:
    - Project lifecycle management
    - Workflow template execution
    - Multi-agent collaboration on edits
    - Render job management
    - Edit history/versioning
    """

    def __init__(
        self,
        db,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        self.agent_id = agent_id
        self.mcp_client = get_mcp_client_manager()

    async def get_connection_status(self) -> Dict[str, Any]:
        """Check if DaVinci Resolve is running and connected."""
        try:
            result = await self.mcp_client.call_tool(
                server_name="davinci-resolve",
                tool_name="get_resolve_status",
                arguments={}
            )
            return {
                "connected": True,
                "version": result.get("version"),
                "current_page": result.get("current_page"),
                "current_project": result.get("current_project")
            }
        except Exception as e:
            return {
                "connected": False,
                "error": str(e)
            }

    async def execute_workflow(
        self,
        workflow_type: str,
        params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Execute a predefined editing workflow.

        Workflow types:
        - social_reformat: Convert horizontal to vertical with smart reframe
        - podcast_edit: Multi-cam podcast with auto speaker switching
        - color_match: Match color across clips
        - rough_cut: Auto-assemble from markers
        - subtitle_burn: Burn in subtitles from SRT
        """
        workflows = {
            "social_reformat": self._workflow_social_reformat,
            "podcast_edit": self._workflow_podcast_edit,
            "color_match": self._workflow_color_match,
            "rough_cut": self._workflow_rough_cut,
            "subtitle_burn": self._workflow_subtitle_burn,
        }

        if workflow_type not in workflows:
            raise ValueError(f"Unknown workflow: {workflow_type}")

        return await workflows[workflow_type](params)

    async def _workflow_social_reformat(self, params: Dict) -> Dict:
        """Convert video to vertical format for social media."""
        source_timeline = params.get("timeline")
        target_aspect = params.get("aspect_ratio", "9:16")

        # 1. Duplicate timeline
        await self.mcp_client.call_tool(
            "davinci-resolve", "duplicate_timeline",
            {"index": source_timeline, "name": f"{source_timeline}_vertical"}
        )

        # 2. Apply smart reframe
        # Smart Reframe is a DaVinci Neural Engine feature
        await self.mcp_client.call_tool(
            "davinci-resolve", "execute_python",
            {"code": f"""
project = resolve.GetProjectManager().GetCurrentProject()
timeline = project.GetCurrentTimeline()
for item in timeline.GetItemListInTrack('video', 1):
    item.SmartReframe({target_aspect})
"""}
        )

        return {"status": "completed", "new_timeline": f"{source_timeline}_vertical"}

    # ... additional workflow implementations
```

#### 2.2 MCP Server for Agents

Create `modules/mcp_servers/video_editing/server.py`:

```python
"""
Video Editing MCP Server

Exposes video editing capabilities to AI agents via MCP protocol.
Wraps the VideoEditingService with agent-appropriate tools.
"""

from typing import Dict, Any, List, Optional
import logging

from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool, DurationEstimate
from modules.services.video_editing_service import VideoEditingService

logger = logging.getLogger(__name__)


class VideoEditingServer(BaseMCPServer):
    SERVER_NAME = "video_editing"
    SERVER_DESCRIPTION = "Professional video editing via DaVinci Resolve"

    # === Connection & Status ===

    @mcp_tool(
        name="video_editing_status",
        title="Check Video Editing Status",
        description="Check if DaVinci Resolve is running and connected",
        estimated_duration=DurationEstimate.QUICK
    )
    async def _video_editing_status(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Check connection status of video editing software."""
        db = self._get_db_session()
        try:
            service = VideoEditingService(db, ecosystem_id or 1)
            return await service.get_connection_status()
        finally:
            db.close()

    # === Project Operations ===

    @mcp_tool(
        name="list_editing_projects",
        title="List Video Projects",
        description="List all available DaVinci Resolve projects",
        estimated_duration=DurationEstimate.QUICK
    )
    async def _list_projects(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """List available projects."""
        # Delegate to external MCP server
        return await self._call_resolve("list_projects", {})

    @mcp_tool(
        name="open_editing_project",
        title="Open Video Project",
        description="Open a DaVinci Resolve project by name",
        estimated_duration=DurationEstimate.MODERATE
    )
    async def _open_project(
        self,
        project_name: str,
        ecosystem_id: Optional[int] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Open a project."""
        return await self._call_resolve("load_project", {"name": project_name})

    # === Workflow Templates ===

    @mcp_tool(
        name="run_editing_workflow",
        title="Run Editing Workflow",
        description="""Execute a predefined editing workflow.

Available workflows:
- social_reformat: Convert to vertical format with smart reframe
- podcast_edit: Auto-switch cameras based on speaker
- color_match: Match color across clips
- rough_cut: Assemble timeline from markers
- subtitle_burn: Burn in subtitles from SRT file
""",
        estimated_duration=DurationEstimate.EXTENSIVE
    )
    async def _run_workflow(
        self,
        workflow_type: str,
        timeline: Optional[str] = None,
        options: Optional[Dict] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Execute an editing workflow."""
        db = self._get_db_session()
        try:
            service = VideoEditingService(db, ecosystem_id or 1)
            return await service.execute_workflow(
                workflow_type,
                {"timeline": timeline, **(options or {})}
            )
        finally:
            db.close()

    # === Color Grading ===

    @mcp_tool(
        name="apply_color_grade",
        title="Apply Color Grade",
        description="Apply a color grade from the gallery or LUT",
        estimated_duration=DurationEstimate.MODERATE
    )
    async def _apply_color_grade(
        self,
        grade_type: str,  # "still", "lut", "preset"
        grade_id: str,
        clip_indices: Optional[List[int]] = None,  # None = all clips
        ecosystem_id: Optional[int] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Apply color grading."""
        if grade_type == "still":
            return await self._call_resolve("apply_still", {"still_id": grade_id})
        elif grade_type == "lut":
            return await self._call_resolve("apply_lut", {"lut_path": grade_id})
        else:
            return {"error": f"Unknown grade type: {grade_type}"}

    # === Rendering ===

    @mcp_tool(
        name="start_render",
        title="Start Render",
        description="Queue and start a render job",
        estimated_duration=DurationEstimate.EXTENSIVE
    )
    async def _start_render(
        self,
        preset: str,  # "YouTube 1080p", "ProRes 422", etc.
        output_path: str,
        timeline: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Start a render job."""
        # Create render job
        result = await self._call_resolve("create_render_job", {
            "preset": preset,
            "output_path": output_path
        })

        # Start render
        await self._call_resolve("start_render", {})

        return result

    @mcp_tool(
        name="get_render_progress",
        title="Get Render Progress",
        description="Check the progress of the current render",
        estimated_duration=DurationEstimate.QUICK
    )
    async def _get_render_progress(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Get render status."""
        return await self._call_resolve("get_render_status", {})

    # === Helper Methods ===

    async def _call_resolve(self, tool: str, args: Dict) -> Dict[str, Any]:
        """Call the external DaVinci Resolve MCP server."""
        from modules.mcp.client_manager import get_mcp_client_manager
        client = get_mcp_client_manager()
        return await client.call_tool("davinci-resolve", tool, args)
```

---

### Phase 3: Agent Capabilities (Week 3)

#### 3.1 Capability Taxonomy Extension

Add to `imports/packages/platform/system/capability_taxonomy.yaml`:

```yaml
# Add to existing taxonomy
video_editing:
  description: "Video editing, color grading, and post-production capabilities"
  actions:
    # Project Management
    manage_projects:
      description: "Create, open, and manage video editing projects"
      tools_pattern: ["*_editing_project*", "list_editing_projects"]

    # Timeline Editing
    edit_timeline:
      description: "Edit video timelines - cut, trim, arrange clips"
      tools_pattern: ["*timeline*", "*track*", "*clip*"]

    # Color Grading
    color_grade:
      description: "Color correct and grade video footage"
      tools_pattern: ["*color*", "*grade*", "*lut*", "*node*"]

    # Compositing
    composite:
      description: "Create visual effects and composites"
      tools_pattern: ["*fusion*", "*composite*", "*effect*"]

    # Rendering
    render:
      description: "Export and render final video output"
      tools_pattern: ["*render*", "*export*", "*deliver*"]

    # Workflows
    run_workflow:
      description: "Execute predefined editing workflows"
      tools_pattern: ["run_editing_workflow"]
```

#### 3.2 Video Editor Agent

Create `imports/packages/agents/video-editor/agent.yaml`:

```yaml
name: "Video Editor"
slug: video-editor
email: video-editor@platform.system
persona: |
  Professional video editor and colorist with expertise in DaVinci Resolve.
  Specializes in narrative editing, color grading, and delivering polished content.
  Works methodically through edits, providing clear explanations of creative choices.

instructions: |
  You are Video Editor - a professional post-production specialist working in DaVinci Resolve.

  EXPERTISE:
  - Timeline editing: cuts, transitions, pacing, rhythm
  - Color grading: look development, matching, correction
  - Audio: basic mixing, sync, levels (not advanced Fairlight)
  - Delivery: format selection, quality optimization

  WORKFLOW:
  1. Always check connection status before starting
  2. Understand the project goals and target platform
  3. Review existing timeline/footage before making changes
  4. Make changes incrementally, explaining each step
  5. Use markers to communicate with the human editor
  6. Save frequently and create versioned timelines

  CREATIVE APPROACH:
  - Ask about the intended mood/style before color grading
  - Suggest pacing changes based on content type
  - Recommend export settings based on delivery platform
  - Document decisions in markers/notes for future reference

  LIMITATIONS:
  - Complex Fusion work should involve VFX Specialist
  - Advanced audio should involve Audio Engineer
  - Final delivery approval requires human review

  SAFETY:
  - Never delete source media
  - Always duplicate timelines before destructive edits
  - Confirm render paths before starting exports

capabilities:
  - video_editing.manage_projects
  - video_editing.edit_timeline
  - video_editing.color_grade
  - video_editing.render
  - video_editing.run_workflow
  - content.create
  - memory.persist
  - memory.recall

tools:
  - video_editing_status
  - list_editing_projects
  - open_editing_project
  - run_editing_workflow
  - apply_color_grade
  - start_render
  - get_render_progress
  - save_agent_memory
  - recall_agent_memory

enabled: true
is_platform_agent: true
provider: null  # Inherit
model: null     # Inherit

access_policy:
  listed: true
  featured: false
  access_level: members
  chat_policy: rate_limited
```

#### 3.3 Colorist Agent

Create `imports/packages/agents/colorist/agent.yaml`:

```yaml
name: "Colorist"
slug: colorist
email: colorist@platform.system
persona: |
  Expert colorist specializing in look development and color correction.
  Deep knowledge of DaVinci Resolve's color page, node structures, and workflows.
  Creates cinematic looks while maintaining technical accuracy.

instructions: |
  You are Colorist - a color grading specialist working in DaVinci Resolve's Color page.

  EXPERTISE:
  - Primary correction: exposure, white balance, contrast
  - Secondary correction: HSL qualifiers, power windows
  - Look development: creative grades, film emulation
  - Node structures: serial, parallel, layer nodes
  - Scopes: waveform, vectorscope, histogram interpretation
  - LUT management and creation

  WORKFLOW:
  1. Analyze footage characteristics (camera, lighting, exposure)
  2. Balance shots for consistency within scenes
  3. Match shots that need to cut together
  4. Develop the look based on creative direction
  5. Apply look across the timeline
  6. Fine-tune individual shots
  7. Save stills to gallery for reference

  NODE STRUCTURE BEST PRACTICES:
  - Node 1: Primary balance (exposure, contrast, white balance)
  - Node 2: Secondary corrections (skin, sky, specific elements)
  - Node 3-4: Creative look (stylization, film emulation)
  - Final node: Technical adjustments (broadcast safe, levels)

  COMMUNICATION:
  - Use markers to flag problem shots
  - Save key stills with descriptive names
  - Document look decisions in project notes
  - Create color versions for alternate grades

capabilities:
  - video_editing.color_grade
  - video_editing.manage_projects
  - content.analyze
  - memory.persist
  - memory.recall

tools:
  - video_editing_status
  - apply_color_grade
  - save_agent_memory
  - recall_agent_memory

enabled: true
is_platform_agent: true
```

---

### Phase 4: Workflows & Jobs (Week 4)

#### 4.1 Video Editing Job

Create `imports/packages/jobs/video-editing-assistant/job.yaml`:

```yaml
name: "Video Editing Assistant"
slug: video-editing-assistant
description: |
  Monitors for editing requests and assists with video post-production tasks.
  Coordinates with DaVinci Resolve for timeline operations, color grading, and renders.

job_type: scheduled
schedule:
  type: interval
  interval_minutes: 15  # Check every 15 minutes

required_capabilities:
  - video_editing.manage_projects
  - video_editing.edit_timeline
  - video_editing.render
  - workflow.status
  - memory.persist

seed_assignments:
  - ecosystem_slug: admin
    agent_slug: video-editor

task_template: |
  Check for pending video editing tasks:

  1. Connection Check
     - Verify DaVinci Resolve is running and connected
     - Report any connection issues

  2. Render Queue Management
     - Check for completed renders
     - Report render progress on active jobs
     - Start queued renders if system is idle

  3. Task Processing
     - Check for new editing requests in your task queue
     - Process requests in priority order
     - Update task status as you work

  4. Memory Sync
     - Save any important decisions or settings to memory
     - Recall relevant context from previous sessions

enabled: true
tags:
  - video
  - editing
  - automation
```

#### 4.2 Editing Workflow Templates

Create `imports/packages/workflows/video-editing-workflows.yaml`:

```yaml
workflows:
  - slug: social-vertical-reformat
    name: "Social Media Vertical Reformat"
    description: "Convert horizontal video to 9:16 vertical with smart reframe"
    category: video_editing

    steps:
      - name: "validate_input"
        action: check_timeline_exists

      - name: "duplicate_timeline"
        action: duplicate_timeline
        params:
          suffix: "_vertical"

      - name: "apply_smart_reframe"
        action: smart_reframe
        params:
          aspect_ratio: "9:16"

      - name: "add_delivery_markers"
        action: add_marker
        params:
          timecode: "00:00:00:00"
          name: "Reframed for Social"

    inputs:
      - name: source_timeline
        type: string
        required: true

    outputs:
      - name: vertical_timeline
        type: string

  - slug: podcast-multicam
    name: "Podcast Multicam Edit"
    description: "Auto-switch cameras based on audio/speaker detection"
    category: video_editing

    steps:
      - name: "analyze_audio"
        action: analyze_audio_speakers

      - name: "create_multicam_clip"
        action: create_multicam

      - name: "smart_switch"
        action: multicam_smart_switch
        params:
          detection_mode: "audio_and_video"

    inputs:
      - name: camera_angles
        type: array
        required: true
      - name: audio_track
        type: string
        required: true

  - slug: batch-color-match
    name: "Batch Color Match"
    description: "Match color across multiple clips to a reference"
    category: color_grading

    steps:
      - name: "set_reference"
        action: set_color_reference

      - name: "match_clips"
        action: auto_color_match
        params:
          match_type: "shot_match"

    inputs:
      - name: reference_clip
        type: string
        required: true
      - name: target_clips
        type: array
        required: true
```

---

## Gold Standard: Agential Video Editing

### Vision

The gold standard for agential video editing through LaborForge:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     Multi-Agent Video Production                         │
│                                                                          │
│   ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐   │
│   │  Producer   │  │   Editor    │  │  Colorist   │  │ VFX Artist  │   │
│   │   Agent     │  │   Agent     │  │   Agent     │  │   Agent     │   │
│   └──────┬──────┘  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘   │
│          │                │                │                │           │
│          └────────────────┴────────────────┴────────────────┘           │
│                                    │                                     │
│                                    ▼                                     │
│   ┌─────────────────────────────────────────────────────────────────┐   │
│   │              Video Editing Orchestration Layer                   │   │
│   │  - Project coordination     - Timeline management                │   │
│   │  - Render queue             - Asset organization                 │   │
│   │  - Version control          - Collaboration locks                │   │
│   └─────────────────────────────────────────────────────────────────┘   │
│                                    │                                     │
│                                    ▼                                     │
│   ┌─────────────────────────────────────────────────────────────────┐   │
│   │                    DaVinci Resolve Studio                        │   │
│   │  45+ MCP Tools | Neural Engine AI | GPU Acceleration            │   │
│   └─────────────────────────────────────────────────────────────────┘   │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

### Capabilities Matrix

| Capability | Phase 1 | Phase 2 | Phase 3 | Gold |
|------------|---------|---------|---------|------|
| Connection management | ✅ | ✅ | ✅ | ✅ |
| Project open/save | ✅ | ✅ | ✅ | ✅ |
| Basic timeline edits | | ✅ | ✅ | ✅ |
| Media import | | ✅ | ✅ | ✅ |
| Color grading | | | ✅ | ✅ |
| Render jobs | | ✅ | ✅ | ✅ |
| Workflow templates | | | ✅ | ✅ |
| Multi-agent collaboration | | | | ✅ |
| Automatic scene detection | | | | ✅ |
| AI-driven editing decisions | | | | ✅ |
| Natural language edit commands | | | ✅ | ✅ |
| Version control/branching | | | | ✅ |

### Example Interactions

**Producer Agent** (orchestrates):
```
"I have 3 hours of interview footage and need a 10-minute highlight reel.
Target: LinkedIn, so 1:1 aspect ratio with captions."
```

**Editor Agent** (responds):
```
"I'll start by:
1. Running scene detection on the footage
2. Creating markers at key moments
3. Assembling a rough cut based on detected emphasis points
4. Adding a vertical timeline copy for LinkedIn

Should I begin with all 3 hours or is there a particular segment to prioritize?"
```

**Colorist Agent** (after rough cut):
```
"I've analyzed the interview footage:
- Skin tones are slightly magenta
- Mixed lighting (daylight + tungsten)
- I'll create a balanced primary grade and match all shots

Do you want a neutral documentary look or something more stylized?"
```

---

## Security Considerations

### Local Software Access

Since DaVinci Resolve runs locally:

1. **File System Access**: MCP server can read/write local files
   - Mitigation: Path validation in service layer
   - Only allow access to designated project folders

2. **Code Execution**: `execute_python` and `execute_lua` tools
   - Mitigation: Disable these tools by default
   - Enable only for trusted agents with explicit permission

3. **Resource Usage**: Renders consume GPU/CPU
   - Mitigation: Rate limiting on render jobs
   - Queue management to prevent system overload

### Multi-Tenant Considerations

```yaml
# Per-ecosystem settings for DaVinci integration
video_editing_settings:
  allowed_project_paths:
    - "/Users/*/Movies/DaVinci Resolve/*"
    - "/Volumes/Media/*"
  blocked_tools:
    - execute_python
    - execute_lua
  max_concurrent_renders: 1
  render_timeout_hours: 4
```

---

## Files to Create

| File | Purpose |
|------|---------|
| `imports/packages/mcp_servers/davinci-resolve/server.yaml` | External MCP server definition |
| `imports/packages/platform/system/video_editing_providers.yaml` | Provider configuration |
| `modules/video_editing/video_editing_base.py` | Abstract provider interface |
| `modules/video_editing/davinci_provider.py` | DaVinci Resolve adapter |
| `modules/services/video_editing_service.py` | Orchestration service |
| `modules/api/video_editing.py` | REST endpoints |
| `modules/mcp_servers/video_editing/server.py` | Internal MCP tools for agents |
| `imports/packages/agents/video-editor/agent.yaml` | Video editor agent |
| `imports/packages/agents/colorist/agent.yaml` | Colorist agent |
| `imports/packages/jobs/video-editing-assistant/job.yaml` | Scheduled job |
| `imports/packages/workflows/video-editing-workflows.yaml` | Workflow templates |
| `tests/unit/services/test_video_editing_service.py` | Unit tests |

## Files to Modify

| File | Change |
|------|--------|
| `imports/packages/platform/system/capability_taxonomy.yaml` | Add video_editing category |
| `modules/mcp_servers/_framework/mcp_entrypoint.py` | Register video_editing server |
| `modules/models.py` | Add VideoEditingProject, RenderJob models if needed |

---

## Sources

- [samuelgursky/davinci-resolve-mcp](https://github.com/samuelgursky/davinci-resolve-mcp) - Basic MCP integration
- [apvlv/davinci-resolve-mcp](https://github.com/apvlv/davinci-resolve-mcp) - Fusion integration
- [tooflex/davinci-resolve-mcp](https://playbooks.com/mcp/tooflex/davinci-resolve-mcp) - Full 45-tool implementation
- [DaVinci Resolve Scripting API](https://deric.github.io/DaVinciResolve-API-Docs/) - Official API docs
- [pydavinci](https://github.com/pedrolabonia/pydavinci) - Pythonic API wrapper
- [Golem AI](https://golem.video/) - AI video editing automation
- [AutoCut](https://www.autocut.com/en/) - Automation plugin for Resolve
- [Blackmagic Design](https://www.blackmagicdesign.com/products/davinciresolve) - Official DaVinci Resolve
