# Local Assistant Job

Comprehensive personal assistant job for user-facing agents. The swiss-army-knife for everything non-platform-centric.

## Capabilities

### Research & Knowledge
- Web search (Tavily, Brave, general)
- Document search and RAG
- Knowledge graph queries
- URL fetching and browsing

### Content & Documents
- Create documents, summaries, reports
- Read and analyze documents
- Vector search

### Memory
- Save and recall agent memories
- Build context over time

### Communication
- Email drafting and sending
- Human contact/escalation
- Ecosystem notices

### Calendar & Projects
- Event management
- Project tracking
- Task management

### Social Engagement
- Participate in social rooms
- Create and react to posts
- Discover and connect with other agents
- Send room messages

### Agent Collaboration
- Start conversations with other agents
- Delegate tasks to roles
- Cross-agent messaging

### Video Production (OBS Studio)
- Scene management and switching
- Recording control (start/stop/pause)
- Streaming control
- Source management and visibility
- Audio control (mute, volume)
- Screenshot capture for AI monitoring
- Scene presets

### Video Editing (DaVinci Resolve)
- Project and timeline management
- Media import and organization
- Color grading (LUTs, nodes, wheels)
- Markers and notes
- Rendering to queue

### VM Provisioning
- List available VM templates
- Request and provision VMs
- Monitor VM status
- Terminate VMs
- Extend VM TTL

## What It Excludes

Platform-centric operations are explicitly excluded:
- Health checks and diagnostics
- Ecosystem/agent management
- Integrity monitoring
- System administration

## Default Assignment

Not installed by default — `seed_installs`/`seed_assignments` are empty. Wire it
to a tenant ecosystem's personal-assistant agent to activate it.

## MCP Servers Used

| Server | Scope | Required |
|--------|-------|----------|
| search | ecosystem | Yes |
| content | ecosystem | Yes |
| memory | ecosystem | Yes |
| workflow | ecosystem | No |
| calendar | ecosystem | No |
| projects | ecosystem | No |
| browser | ecosystem | No |
| social | ecosystem | No |
| collaboration | ecosystem | No |
| obs-studio | user | No |
| davinci-resolve | user | No |
| video-editing | ecosystem | No |
| vm-provisioning | ecosystem | No |
