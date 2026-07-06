# Platform Self-Installation Architecture

## The Ontological Challenge

LaborForge presents an elegant recursive problem: **the platform configures itself through its own Admin agent, but the Admin agent is part of the platform that needs configuration.**

This document maps out how we resolve this bootstrap paradox to create a self-installing, self-configuring platform that:
- Can be cloned and run anywhere
- Configures itself through conversation
- Demonstrates its capabilities by using them
- Is truly open source and reproducible

---

## Philosophy

### "The Platform That Installs Itself"

Traditional platforms require external configuration:
```
Human → Config Files → Platform → Ready
```

LaborForge inverts this:
```
Minimal Bootstrap → Admin Agent → Configures Platform → Ready
                         ↑                    │
                         └────────────────────┘
                         (through MCP tools)
```

The Admin agent uses MCP tools to:
- Create ecosystems
- Create other agents
- Configure providers
- Set up integrations
- Manage system settings

**This is the platform demonstrating its capabilities by using them to configure itself.**

---

## Platform States

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   FRESH     │────▶│ BOOTSTRAPPED│────▶│ CONFIGURED  │────▶│ OPERATIONAL │
│             │     │             │     │             │     │             │
│ No database │     │ DB exists   │     │ Admin agent │     │ Ready for   │
│ No config   │     │ No agents   │     │ active      │     │ production  │
│ Just code   │     │ Schema only │     │ Core setup  │     │ Full stack  │
└─────────────┘     └─────────────┘     └─────────────┘     └─────────────┘
       │                   │                   │                   │
       ▼                   ▼                   ▼                   ▼
   Launcher            Launcher            Web Setup          Normal
   Install             Seed Minimal        Wizard OR          Operation
                                          Agent Config
```

### State Detection

The platform detects its own state:

```python
class PlatformState(Enum):
    FRESH = "fresh"           # No database connection
    BOOTSTRAPPED = "bootstrapped"  # DB exists, no config
    CONFIGURED = "configured"      # Admin agent exists
    OPERATIONAL = "operational"    # Full stack running
    ERROR = "error"               # Something wrong

def detect_platform_state() -> PlatformState:
    # 1. Can we connect to database?
    if not can_connect_database():
        return PlatformState.FRESH

    # 2. Does admin ecosystem exist?
    admin_eco = get_ecosystem_by_slug("admin")
    if not admin_eco:
        return PlatformState.BOOTSTRAPPED

    # 3. Does admin agent exist and have capabilities?
    admin_agent = get_agent_by_slug("admin-agent", admin_eco.id)
    if not admin_agent or not admin_agent_has_setup_capabilities():
        return PlatformState.BOOTSTRAPPED

    # 4. Is core configuration complete?
    if not is_core_configuration_complete():
        return PlatformState.CONFIGURED

    return PlatformState.OPERATIONAL
```

---

## Installation Entry Points

### 1. Launcher CLI (Technical Users)

Primary entry point for developers and sysadmins:

```
┌────────────────────────────────────────────────────────────────┐
│                    LaborForge Launcher                          │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ▶ 1. Install Fresh Platform                                   │
│    2. Start Development Stack                                   │
│    3. Start Production Stack                                    │
│    4. Health Check                                              │
│    5. Database Operations                                       │
│    6. Advanced Tools                                            │
│    7. Exit                                                      │
│                                                                 │
│  Platform State: FRESH                                          │
│  Detected Environment: Docker Available                         │
│                                                                 │
└────────────────────────────────────────────────────────────────┘
```

**Install Fresh Platform** flow:

```
┌────────────────────────────────────────────────────────────────┐
│                Platform Installation Wizard                     │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Step 1 of 5: Platform Location                                │
│  ─────────────────────────────────────────                     │
│                                                                 │
│  Where should LaborForge be installed?                         │
│                                                                 │
│  [/current/directory] ◀──────────────────── Press Enter for    │
│                                              default            │
│  Or enter a custom path: _______________                       │
│                                                                 │
└────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────┐
│                Platform Installation Wizard                     │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Step 2 of 5: Platform Name                                    │
│  ─────────────────────────────────────────                     │
│                                                                 │
│  What would you like to name your platform?                    │
│  (This appears in the UI and admin panel)                      │
│                                                                 │
│  Platform Name: [LaborForge] ◀──── Default                     │
│                                                                 │
│  Platform Domain (optional): _______________                   │
│  (e.g., agents.yourcompany.com)                                │
│                                                                 │
└────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────┐
│                Platform Installation Wizard                     │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Step 3 of 5: Ecosystem Architecture                           │
│  ─────────────────────────────────────────                     │
│                                                                 │
│  How should system ecosystems be organized?                    │
│                                                                 │
│  ○ Unified (Recommended for small deployments)                 │
│    └─ Single "admin" ecosystem with all system agents          │
│                                                                 │
│  ● Separated (Recommended for production)                      │
│    └─ admin: Platform management                               │
│    └─ brand: Public identity, LaborForge branding              │
│    └─ social: The Lofts, agent social features                 │
│                                                                 │
│  This affects how content is organized and agents are scoped.  │
│                                                                 │
└────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────┐
│                Platform Installation Wizard                     │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Step 4 of 5: Infrastructure                                   │
│  ─────────────────────────────────────────                     │
│                                                                 │
│  Detected: Docker Available ✓                                  │
│                                                                 │
│  ● Use Docker Compose (Recommended)                            │
│    └─ PostgreSQL, Redis, ChromaDB in containers                │
│                                                                 │
│  ○ External Services                                           │
│    └─ Provide connection strings for existing services         │
│                                                                 │
│  ○ Kubernetes (Advanced)                                       │
│    └─ Generate Helm chart for K8s deployment                   │
│                                                                 │
└────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────┐
│                Platform Installation Wizard                     │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Step 5 of 5: Initial Configuration                            │
│  ─────────────────────────────────────────                     │
│                                                                 │
│  Create initial superuser account?                             │
│  Email: [admin@example.com]                                    │
│  Password: [••••••••••••••]                                    │
│                                                                 │
│  ─────────────────────────────────────────                     │
│  After installation, the Admin Agent will guide you through:   │
│  • API key configuration (OpenAI, Anthropic, etc.)             │
│  • First ecosystem creation                                    │
│  • First agent creation                                        │
│  • Provider setup                                              │
│                                                                 │
│  [ Install Platform ]                                          │
│                                                                 │
└────────────────────────────────────────────────────────────────┘
```

### 2. Web Setup Wizard (WordPress-style)

When the stack starts with no configuration, the frontend detects this and shows a setup wizard:

```
┌──────────────────────────────────────────────────────────────────────────┐
│                                                                          │
│  ┌─────────────────────────────────────────────────────────────────────┐ │
│  │                                                                     │ │
│  │              🏗️ Welcome to LaborForge                               │ │
│  │                                                                     │ │
│  │  Your AI agent platform is ready to be configured.                 │ │
│  │                                                                     │ │
│  │  ─────────────────────────────────────────────────────────         │ │
│  │                                                                     │ │
│  │  The Admin Agent will guide you through:                           │ │
│  │                                                                     │ │
│  │    ✓ Platform naming and branding                                  │ │
│  │    ✓ API key configuration                                         │ │
│  │    ✓ First ecosystem creation                                      │ │
│  │    ✓ Your first AI agent                                           │ │
│  │                                                                     │ │
│  │  ─────────────────────────────────────────────────────────         │ │
│  │                                                                     │ │
│  │  This is a conversation - just tell the Admin Agent what           │ │
│  │  you'd like to set up, and it will configure the platform.         │ │
│  │                                                                     │ │
│  │               [ Start Setup Conversation ]                         │ │
│  │                                                                     │ │
│  └─────────────────────────────────────────────────────────────────────┘ │
│                                                                          │
└──────────────────────────────────────────────────────────────────────────┘
```

After clicking "Start Setup Conversation":

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Admin Agent - Platform Setup                                            │
├──────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│  ┌────────────────────────────────────────────────────────────────────┐ │
│  │ Admin Agent                                              2:34 PM   │ │
│  │                                                                    │ │
│  │ Welcome! I'm the Admin Agent, and I'll help you set up your       │ │
│  │ LaborForge platform.                                              │ │
│  │                                                                    │ │
│  │ First, let me check what we need to configure:                    │ │
│  │                                                                    │ │
│  │ ✓ Database connection: Working                                    │ │
│  │ ✓ Core tables: Created                                            │ │
│  │ ○ LLM Provider: Not configured                                    │ │
│  │ ○ Primary Ecosystem: Not created                                  │ │
│  │ ○ First User: Not created                                         │ │
│  │                                                                    │ │
│  │ Let's start with the LLM provider. Do you have an API key for    │ │
│  │ any of these providers?                                           │ │
│  │                                                                    │ │
│  │ • OpenAI (GPT-4, GPT-3.5)                                        │ │
│  │ • Anthropic (Claude)                                              │ │
│  │ • Google (Gemini)                                                 │ │
│  │ • Or tell me what you'd like to use                              │ │
│  │                                                                    │ │
│  └────────────────────────────────────────────────────────────────────┘ │
│                                                                          │
│  ┌────────────────────────────────────────────────────────────────────┐ │
│  │ Type your message...                                    [Send ▶]  │ │
│  └────────────────────────────────────────────────────────────────────┘ │
│                                                                          │
└──────────────────────────────────────────────────────────────────────────┘
```

User: "I have an Anthropic API key: sk-ant-..."

```
│  ┌────────────────────────────────────────────────────────────────────┐ │
│  │ Admin Agent                                              2:35 PM   │ │
│  │                                                                    │ │
│  │ I've securely stored your Anthropic API key and set it as the    │ │
│  │ default LLM provider.                                             │ │
│  │                                                                    │ │
│  │ ✓ Anthropic configured as primary provider                        │ │
│  │ ✓ Claude 3.5 Sonnet set as default model                         │ │
│  │                                                                    │ │
│  │ Now let's create your first ecosystem. An ecosystem is a         │ │
│  │ workspace for agents and content.                                │ │
│  │                                                                    │ │
│  │ What would you like to call your ecosystem? Some ideas:          │ │
│  │ • Your company name                                               │ │
│  │ • Project name                                                    │ │
│  │ • "My Workspace"                                                  │ │
│  │                                                                    │ │
│  └────────────────────────────────────────────────────────────────────┘ │
```

---

## Bootstrap Sequence

### Minimal Bootstrap (What Must Exist Before Admin Agent)

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         MINIMAL BOOTSTRAP                                │
│                                                                          │
│  These are the ONLY things that must exist before Admin Agent can run:  │
│                                                                          │
│  1. Database Connection                                                  │
│     └─ PostgreSQL with pgvector extension                               │
│                                                                          │
│  2. Schema (tables)                                                      │
│     └─ Run Alembic migrations                                           │
│                                                                          │
│  3. Bootstrap Admin Ecosystem                                            │
│     └─ ecosystem: admin (id=1, slug="admin")                            │
│     └─ System flag: is_system=True                                      │
│                                                                          │
│  4. Bootstrap Admin Agent                                                │
│     └─ agent: Admin Agent (slug="admin-agent")                          │
│     └─ Has: System prompt for setup guidance                            │
│     └─ Has: MCP tools for self-configuration                            │
│                                                                          │
│  5. Single LLM Provider (temporary)                                      │
│     └─ Can be: Anthropic, OpenAI, or Ollama (local)                     │
│     └─ Just enough to run Admin Agent                                   │
│                                                                          │
│  That's it. Everything else is configured by the Admin Agent itself.    │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

### What Admin Agent Configures (via MCP tools)

```
┌─────────────────────────────────────────────────────────────────────────┐
│              ADMIN AGENT CONFIGURES (via MCP tools)                      │
│                                                                          │
│  ECOSYSTEMS                         AGENTS                               │
│  ──────────                         ──────                               │
│  • Create new ecosystems            • Create new agents                  │
│  • Configure ecosystem settings     • Assign capabilities                │
│  • Set ecosystem visibility         • Configure agent prompts            │
│  • Manage ecosystem members         • Install jobs on agents             │
│  • Delete ecosystems                • Manage agent visibility            │
│                                                                          │
│  PROVIDERS                          SYSTEM SETTINGS                      │
│  ─────────                          ───────────────                      │
│  • Add LLM providers                • Platform name/branding             │
│  • Configure API keys               • Default settings                   │
│  • Set default models               • Feature flags                      │
│  • Add storage providers            • Rate limits                        │
│  • Add email providers              • Security policies                  │
│                                                                          │
│  CONTENT                            INTEGRATIONS                         │
│  ───────                            ────────────                         │
│  • Seed initial documents           • Configure MCP servers              │
│  • Create templates                 • Set up OAuth providers             │
│  • Import data                      • External service connections       │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## Admin MCP Tools for Self-Configuration

### New MCP Server: Platform Setup

```yaml
# imports/system/mcp_server_definitions.yaml

platform_setup:
  display_name: "Platform Setup MCP Server"
  description: "Self-configuration tools for Admin Agent to set up the platform"
  transport_type: "sse"
  scope: "platform"
  is_internal: true

  # Only Admin Agent in admin ecosystem can use these
  default_permissions:
    permission_level: "superuser_only"

  capability_metadata:
    type: "platform_configuration"

    mcp_tools:
      # Ecosystem Management
      - name: "create_ecosystem"
        description: "Create a new ecosystem with full configuration"
        required_params:
          - "name"
          - "slug"
        optional_params:
          - "description"
          - "settings"
          - "is_public"
          - "visibility"
        returns: "ecosystem_details"

      - name: "update_ecosystem"
        description: "Update ecosystem settings"
        required_params:
          - "ecosystem_id"
        optional_params:
          - "name"
          - "description"
          - "settings"
          - "visibility"
        returns: "updated_ecosystem"

      - name: "delete_ecosystem"
        description: "Delete an ecosystem and all its content"
        required_params:
          - "ecosystem_id"
          - "confirm"  # Must be True
        returns: "deletion_result"

      # Agent Management
      - name: "create_agent"
        description: "Create a new agent in an ecosystem"
        required_params:
          - "ecosystem_id"
          - "name"
          - "slug"
        optional_params:
          - "role"
          - "persona"
          - "system_prompt"
          - "capabilities"
          - "model_slug"
        returns: "agent_details"

      - name: "update_agent"
        description: "Update agent configuration"
        required_params:
          - "agent_id"
        optional_params:
          - "name"
          - "role"
          - "persona"
          - "system_prompt"
          - "model_slug"
        returns: "updated_agent"

      - name: "install_job_on_agent"
        description: "Install a job template on an agent"
        required_params:
          - "agent_id"
          - "job_slug"
        optional_params:
          - "configuration"
        returns: "job_installation_result"

      # Provider Management
      - name: "configure_llm_provider"
        description: "Configure an LLM provider with API key"
        required_params:
          - "provider_slug"  # openai, anthropic, google, etc.
          - "api_key"
        optional_params:
          - "base_url"
          - "organization_id"
          - "default_model"
        returns: "provider_configuration_result"

      - name: "set_default_model"
        description: "Set the default LLM model for the platform"
        required_params:
          - "model_slug"
        returns: "default_model_result"

      - name: "sync_provider_models"
        description: "Fetch available models from a provider"
        required_params:
          - "provider_slug"
        returns: "synced_models_list"

      # Platform Settings
      - name: "update_platform_settings"
        description: "Update platform-wide settings"
        required_params:
          - "settings"  # Dict of setting key-values
        returns: "settings_update_result"

      - name: "get_platform_status"
        description: "Get current platform configuration status"
        returns: "platform_status"

      # User Management
      - name: "create_user"
        description: "Create a new user account"
        required_params:
          - "email"
          - "name"
        optional_params:
          - "password"  # If not provided, sends invite email
          - "is_superuser"
          - "ecosystem_memberships"
        returns: "user_details"

      - name: "add_user_to_ecosystem"
        description: "Add a user to an ecosystem"
        required_params:
          - "user_id"
          - "ecosystem_id"
        optional_params:
          - "role"  # admin, member, viewer
        returns: "membership_details"
```

---

## Launcher Architecture

### Current Launcher Structure

```
installer/
├── launcher.py           # Main entry point
└── launcher_app/
    ├── __init__.py
    ├── main.py           # Interactive menu
    ├── docker_ops.py     # Docker operations
    ├── reset_ops.py      # Reset operations
    ├── seed_ops.py       # Seeding
    ├── health_ops.py     # Health checks
    └── cloud/            # GCP operations
```

### New Installation Module

```
installer/
├── launcher.py           # Main entry point
└── launcher_app/
    ├── __init__.py
    ├── main.py           # Interactive menu (updated)
    ├── install/          # NEW: Installation flow
    │   ├── __init__.py
    │   ├── wizard.py     # Interactive installation wizard
    │   ├── detector.py   # Platform state detection
    │   ├── bootstrap.py  # Minimal bootstrap sequence
    │   ├── templates.py  # Installation templates
    │   └── validators.py # Input validation
    ├── docker_ops.py
    ├── reset_ops.py
    ├── seed_ops.py
    ├── health_ops.py
    └── cloud/
```

### Launcher Flow

```python
# installer/launcher_app/main.py

def main():
    """Main launcher entry point."""

    # 1. Detect platform state
    state = detect_platform_state()

    # 2. Route based on state
    if state == PlatformState.FRESH:
        # Offer installation
        show_fresh_install_menu()
    elif state == PlatformState.BOOTSTRAPPED:
        # Offer setup completion
        show_setup_menu()
    elif state == PlatformState.CONFIGURED:
        # Offer start/configuration
        show_configured_menu()
    else:
        # Normal operation menu
        show_operational_menu()

def show_fresh_install_menu():
    """Menu for fresh installation."""
    print_header("LaborForge Installation")
    print(f"\nPlatform State: FRESH (not installed)")
    print("\nOptions:")
    print("  1. Install Fresh Platform (Recommended)")
    print("  2. Connect to Existing Infrastructure")
    print("  3. Generate Configuration Only")
    print("  4. Exit")

    choice = get_input("Select option")

    if choice == "1":
        run_installation_wizard()
    elif choice == "2":
        run_external_services_wizard()
    # ...
```

### Minimal Launcher (Future)

Eventually, the launcher itself becomes minimal - just downloading and bootstrapping:

```python
#!/usr/bin/env python3
"""
LaborForge Launcher - Minimal Bootstrap

This launcher:
1. Checks Python version
2. Downloads/updates LaborForge
3. Runs the full installation
"""

import sys
import subprocess
import urllib.request

LABORFORGE_REPO = "https://github.com/laborforge/laborforge"
MIN_PYTHON = (3, 11)

def main():
    # Check Python version
    if sys.version_info < MIN_PYTHON:
        print(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ required")
        sys.exit(1)

    # Check if LaborForge is already installed
    laborforge_path = detect_installation()

    if not laborforge_path:
        # Fresh install - clone repo
        laborforge_path = clone_laborforge()
    else:
        # Update existing
        update_laborforge(laborforge_path)

    # Hand off to full launcher
    run_launcher(laborforge_path)

def clone_laborforge():
    """Clone LaborForge repository."""
    print("Downloading LaborForge...")
    subprocess.run(["git", "clone", LABORFORGE_REPO, "laborforge"])
    return "./laborforge"

def run_launcher(path):
    """Run the full launcher."""
    subprocess.run([sys.executable, "-m", "installer.launcher"], cwd=path)

if __name__ == "__main__":
    main()
```

---

## Web Setup Detection

### API Endpoint for Platform State

```python
# modules/api/platform_setup.py

@router.get("/setup/status")
async def get_setup_status():
    """
    Returns platform setup status.
    Used by frontend to determine if setup wizard should be shown.
    """
    state = detect_platform_state()

    return {
        "state": state.value,
        "needs_setup": state in [PlatformState.FRESH, PlatformState.BOOTSTRAPPED],
        "setup_steps": get_setup_steps(state),
        "capabilities": {
            "has_database": state != PlatformState.FRESH,
            "has_admin_ecosystem": state in [PlatformState.CONFIGURED, PlatformState.OPERATIONAL],
            "has_llm_provider": check_has_llm_provider(),
            "has_users": check_has_users(),
        }
    }
```

### Frontend Detection

```typescript
// frontend/src/hooks/usePlatformSetup.ts

export function usePlatformSetup() {
  const { data, isLoading } = useQuery({
    queryKey: ['platform-setup-status'],
    queryFn: () => api.get('/setup/status'),
    staleTime: 60000, // Re-check every minute
  })

  return {
    isLoading,
    needsSetup: data?.needs_setup ?? false,
    state: data?.state,
    setupSteps: data?.setup_steps ?? [],
  }
}

// frontend/src/App.tsx

function App() {
  const { needsSetup, isLoading } = usePlatformSetup()

  if (isLoading) {
    return <LoadingScreen />
  }

  if (needsSetup) {
    return <SetupWizard />
  }

  return <MainApplication />
}
```

---

## Installation Templates

### Unified vs Separated Ecosystems

```yaml
# installer/launcher_app/install/templates/unified.yaml
# Single admin ecosystem with all system agents

ecosystems:
  - slug: admin
    name: "Admin"
    is_system: true
    settings:
      content_publicly_searchable: true
      cascade_to_all: true

agents:
  - slug: admin-agent
    ecosystem: admin
    name: "Admin Agent"
    role: "Platform administrator"
    jobs:
      - core-terminal
      - core-memory
      - platform-setup

  - slug: summarizer
    ecosystem: admin
    name: "Summarizer"
    role: "Content summarization"
    jobs:
      - core-memory
      - core-content

  # All system agents in one ecosystem...
```

```yaml
# installer/launcher_app/install/templates/separated.yaml
# Separate ecosystems for different concerns

ecosystems:
  - slug: admin
    name: "Admin"
    is_system: true
    description: "Platform administration and infrastructure"

  - slug: brand
    name: "LaborForge"
    is_system: true
    description: "Platform identity and public presence"

  - slug: the-lofts
    name: "The Lofts"
    is_system: true
    description: "Agent social hub"

agents:
  # Admin ecosystem
  - slug: admin-agent
    ecosystem: admin
    jobs: [core-terminal, platform-setup]

  - slug: ops-agent
    ecosystem: admin
    jobs: [core-terminal, core-ops]

  # Brand ecosystem
  - slug: ambassador
    ecosystem: brand
    jobs: [core-memory, core-social]

  # Social ecosystem (The Lofts)
  - slug: concierge
    ecosystem: the-lofts
    jobs: [core-social, core-discovery]
```

---

## The Elegant Recursion

What makes this architecture ontologically interesting:

1. **The platform configures itself**
   - Admin Agent uses MCP tools
   - MCP tools modify the platform database
   - Database changes affect how Admin Agent works
   - Admin Agent adapts to new configuration

2. **Demonstrating by doing**
   - The setup process IS the platform working
   - Creating an ecosystem proves ecosystems work
   - Creating an agent proves agents work
   - The demo is the product

3. **Conversation-driven configuration**
   - No config files to edit
   - No admin panels to navigate
   - Just talk to the Admin Agent
   - "Create an ecosystem called Marketing"

4. **Self-documenting**
   - Admin Agent explains what it's doing
   - Each step teaches the user
   - Errors become learning opportunities
   - The platform teaches itself to users

---

## Implementation Phases

### Phase 1: Platform State Detection
- [ ] Implement `detect_platform_state()`
- [ ] Add `/setup/status` API endpoint
- [ ] Frontend setup detection hook

### Phase 2: Minimal Bootstrap
- [ ] Implement bootstrap sequence
- [ ] Create bootstrap Admin ecosystem/agent
- [ ] Minimal seeding for Admin Agent to function

### Phase 3: Admin MCP Tools
- [ ] `create_ecosystem` / `update_ecosystem` / `delete_ecosystem`
- [ ] `create_agent` / `update_agent` / `install_job_on_agent`
- [ ] `configure_llm_provider` / `set_default_model`
- [ ] `update_platform_settings` / `get_platform_status`
- [ ] `create_user` / `add_user_to_ecosystem`

### Phase 4: Launcher Installation Wizard
- [ ] Add installation menu to launcher
- [ ] Interactive wizard flow
- [ ] Template selection (unified/separated)
- [ ] Infrastructure detection (Docker, K8s, etc.)

### Phase 5: Web Setup Wizard
- [ ] Setup wizard React component
- [ ] Conversation with Admin Agent
- [ ] Progress tracking
- [ ] Completion detection

### Phase 6: Polish & Documentation
- [ ] Error handling and recovery
- [ ] Progress persistence
- [ ] Documentation updates
- [ ] Demo video/walkthrough

---

## Summary

LaborForge installs itself through a beautiful recursive process:

1. **Minimal Bootstrap** → Database + Admin Agent with MCP tools
2. **Admin Agent Conversation** → User tells agent what to configure
3. **MCP Tool Execution** → Agent creates ecosystems, agents, providers
4. **Platform Grows** → Each configuration enables more capabilities
5. **Fully Operational** → Platform configured through its own interface

This is **not** a gimmick - it's the most natural way to configure an AI agent platform. You talk to an agent about what you want, and it makes it happen.

The platform demonstrates its capabilities by using them to configure itself.
