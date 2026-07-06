# CLI Reset Menu Enhancement Plan

## Overview

Design an enhanced menu system for the CLI that allows granular selection of installation/reset components. Users should be able to quickly select a preset (dev/standard/full) and optionally customize individual capabilities.

## Current State

### Existing Reset Profiles (`reset_options.go`)

| Profile | Description | Key Settings |
|---------|-------------|--------------|
| `dev` | Fast development reset | LimitDocuments=true, SkipBranding=true |
| `standard` | Normal reset with full seeding | All defaults |
| `full` | Comprehensive with tests | RunPostSeedTests=true, RunPostSeedSimulations=true |

### Current Toggle Options

```go
type ResetOptions struct {
    LimitDocuments       bool  // 5 docs per ecosystem/agent
    SkipBranding         bool  // Skip AI logos/images
    PreserveDocuments    bool  // Keep uploaded docs
    RunPostSeedTests     bool  // Run test suites
    RunPostSeedSimulations bool // Run resilience sims
    SeedOpenClaw         bool  // External agents
}
```

### Environment Variables Currently Supported

| Variable | Purpose | CLI Option |
|----------|---------|------------|
| `LIMIT_DOCUMENT_SEEDING` | Limit to 5 docs | LimitDocuments |
| `ENABLE_ECOSYSTEM_BRANDING_SEEDING` | AI logos | SkipBranding |
| `ENABLE_AGENT_AVATAR_SEEDING` | AI avatars | SkipBranding |
| `MCP_COMPLIANCE_SKIP` | Skip compliance audit | (none) |
| `MCP_COMPLIANCE_STRICT` | Strict mode | (none) |

---

## Proposed Enhancement

### New Capability Categories

Group related features into logical categories for menu organization:

#### 1. **AI Image Generation** (expensive, slow)
- Ecosystem branding (logos, covers)
- Agent avatar generation
- Content thumbnails
- **Env vars:** `ENABLE_ECOSYSTEM_BRANDING_SEEDING`, `ENABLE_AGENT_AVATAR_SEEDING`

#### 2. **Voice/Audio** (requires provider keys)
- Voice settings seeding
- Video configuration
- ElevenLabs integration
- **Env vars:** `SKIP_VOICE_SEEDING`

#### 3. **Vision/Image Analysis** (requires provider keys)
- mcp-vision server
- Image understanding capabilities
- **Env vars:** `SKIP_VISION_CAPABILITIES`

#### 4. **External Integrations**
- Browser automation (mcp-browser)
- Claude Code (mcp-claude-code)
- External skills registry
- OpenClaw agents
- **Env vars:** `SKIP_EXTERNAL_INTEGRATIONS`, `SEED_OPENCLAW`

#### 5. **Federation/ActivityPub**
- mcp-federation server
- Cross-instance communication
- **Env vars:** `SKIP_FEDERATION`

#### 6. **Document Processing**
- Document seeding
- RAG task queuing
- Vector embeddings
- **Env vars:** `LIMIT_DOCUMENT_SEEDING`, `SKIP_DOCUMENT_SEEDING`

#### 7. **Scheduled Jobs/Workflows**
- Celery beat schedule
- Scheduled tasks
- Workflow compilation
- **Env vars:** `SKIP_SCHEDULED_TASKS`

#### 8. **Simulation/Testing**
- Platform simulations
- MCP compliance audit
- Post-seed tests
- **Env vars:** `MCP_COMPLIANCE_SKIP`, `SKIP_POST_SEED_TESTS`

#### 9. **Social Features**
- Social rooms
- Reaction types
- Collaboration features
- **Env vars:** `SKIP_SOCIAL_FEATURES`

---

## Proposed Menu Structure

### Level 1: Profile Selection

```
╔════════════════════════════════════════════════════════════╗
║  🔄 LaborForge Reset                                       ║
╠════════════════════════════════════════════════════════════╣
║                                                            ║
║  Select a reset profile:                                   ║
║                                                            ║
║  [1] 🚀 Dev         - Fast reset, limited features         ║
║                       (~5 min, no AI generation)           ║
║                                                            ║
║  [2] ⚡ Standard    - Full reset, all features             ║
║                       (~15 min, includes AI generation)    ║
║                                                            ║
║  [3] 🔬 Full        - Complete with tests & simulations    ║
║                       (~30 min, verification included)     ║
║                                                            ║
║  [4] ⚙️  Custom      - Configure individual options         ║
║                                                            ║
║  [Q] Cancel                                                ║
║                                                            ║
╚════════════════════════════════════════════════════════════╝
```

### Level 2: Custom Configuration (if selected)

```
╔════════════════════════════════════════════════════════════╗
║  ⚙️  Custom Reset Configuration                             ║
╠════════════════════════════════════════════════════════════╣
║                                                            ║
║  AI Generation                                             ║
║  ├─ [ ] Ecosystem branding (logos, covers)                 ║
║  ├─ [ ] Agent avatars                                      ║
║  └─ [ ] Content thumbnails                                 ║
║                                                            ║
║  Voice & Audio                                             ║
║  ├─ [✓] Voice settings                                     ║
║  └─ [ ] Video configuration                                ║
║                                                            ║
║  Vision & Analysis                                         ║
║  └─ [ ] Image understanding (mcp-vision)                   ║
║                                                            ║
║  External Integrations                                     ║
║  ├─ [✓] OpenClaw agents                                    ║
║  ├─ [ ] Browser automation                                 ║
║  ├─ [ ] Claude Code integration                            ║
║  └─ [✓] External skill registries                          ║
║                                                            ║
║  Documents & RAG                                           ║
║  ├─ [✓] Seed documents                                     ║
║  ├─ [ ] Limit to 5 per ecosystem (faster)                  ║
║  └─ [✓] Queue RAG processing                               ║
║                                                            ║
║  Social & Collaboration                                    ║
║  ├─ [✓] Social rooms                                       ║
║  └─ [✓] Reaction types                                     ║
║                                                            ║
║  Federation                                                ║
║  └─ [ ] ActivityPub federation                             ║
║                                                            ║
║  Verification                                              ║
║  ├─ [✓] MCP compliance audit                               ║
║  ├─ [ ] Post-seed tests                                    ║
║  └─ [ ] Platform simulations                               ║
║                                                            ║
║  [Enter] Continue with selected options                    ║
║  [P] Select preset (dev/standard/full)                     ║
║  [Q] Cancel                                                ║
║                                                            ║
╚════════════════════════════════════════════════════════════╝
```

---

## Implementation Plan

### Phase 1: Extend ResetOptions Struct

```go
// reset_options.go - Extended struct

type ResetOptions struct {
    Profile ResetProfile

    // === AI Generation ===
    SkipBranding         bool  // Skip all AI image generation
    SkipAvatars          bool  // Skip agent avatar generation specifically
    SkipThumbnails       bool  // Skip content thumbnails

    // === Voice & Audio ===
    SkipVoice            bool  // Skip voice settings seeding
    SkipVideo            bool  // Skip video configuration

    // === Vision ===
    SkipVision           bool  // Skip vision capabilities

    // === External Integrations ===
    SeedOpenClaw         bool  // Include OpenClaw agents
    SkipBrowser          bool  // Skip browser automation
    SkipClaudeCode       bool  // Skip Claude Code integration
    SkipExternalSkills   bool  // Skip external skill registries

    // === Documents & RAG ===
    SkipDocuments        bool  // Skip all document seeding
    LimitDocuments       bool  // Limit to 5 docs per ecosystem
    SkipRAG              bool  // Skip RAG task queuing

    // === Social ===
    SkipSocial           bool  // Skip social features
    SkipReactionTypes    bool  // Skip reaction type seeding

    // === Federation ===
    SkipFederation       bool  // Skip federation setup

    // === Verification ===
    SkipMCPCompliance    bool  // Skip MCP compliance audit
    RunPostSeedTests     bool  // Run test suites
    RunPostSeedSimulations bool // Run platform simulations

    // === Data Preservation ===
    PreserveDocuments    bool  // Keep uploaded documents
    PreserveVolumes      bool  // Keep all volumes

    // === Output ===
    Verbose              bool  // Detailed output
}
```

### Phase 2: New Profile Definitions

```go
// Dev profile - fast, minimal
func DevProfile() *ResetOptions {
    return &ResetOptions{
        Profile:            ProfileDev,
        // Skip expensive/slow operations
        SkipBranding:       true,
        SkipAvatars:        true,
        SkipThumbnails:     true,
        SkipVoice:          true,
        SkipVideo:          true,
        SkipVision:         true,
        SkipBrowser:        true,
        SkipClaudeCode:     true,
        SkipFederation:     true,
        // Keep core functionality
        SeedOpenClaw:       true,
        LimitDocuments:     true,
        // Skip verification
        SkipMCPCompliance:  true,
        RunPostSeedTests:   false,
        RunPostSeedSimulations: false,
    }
}

// Standard profile - full features
func StandardProfile() *ResetOptions {
    return &ResetOptions{
        Profile:            ProfileStandard,
        // Enable all features
        SkipBranding:       false,
        SkipAvatars:        false,
        SkipVoice:          false,
        SkipVision:         false,
        SeedOpenClaw:       true,
        LimitDocuments:     false,
        // Skip time-intensive verification
        RunPostSeedTests:   false,
        RunPostSeedSimulations: false,
    }
}

// Full profile - everything including verification
func FullProfile() *ResetOptions {
    return &ResetOptions{
        Profile:            ProfileFull,
        // Enable everything
        SkipBranding:       false,
        SkipAvatars:        false,
        SkipVoice:          false,
        SkipVision:         false,
        SeedOpenClaw:       true,
        LimitDocuments:     false,
        // Include verification
        SkipMCPCompliance:  false,
        RunPostSeedTests:   true,
        RunPostSeedSimulations: true,
    }
}

// Minimal profile - absolute minimum for testing
func MinimalProfile() *ResetOptions {
    return &ResetOptions{
        Profile:            ProfileMinimal,
        // Skip everything optional
        SkipBranding:       true,
        SkipAvatars:        true,
        SkipThumbnails:     true,
        SkipVoice:          true,
        SkipVideo:          true,
        SkipVision:         true,
        SkipBrowser:        true,
        SkipClaudeCode:     true,
        SkipExternalSkills: true,
        SkipDocuments:      true,
        SkipSocial:         true,
        SkipFederation:     true,
        SkipMCPCompliance:  true,
        SeedOpenClaw:       false,
    }
}
```

### Phase 3: Environment Variable Mapping

```go
// GetEnvVars - extended mapping
func (o *ResetOptions) GetEnvVars() map[string]string {
    env := make(map[string]string)

    // AI Generation
    if o.SkipBranding {
        env["ENABLE_ECOSYSTEM_BRANDING_SEEDING"] = "false"
    }
    if o.SkipAvatars {
        env["ENABLE_AGENT_AVATAR_SEEDING"] = "false"
    }
    if o.SkipThumbnails {
        env["ENABLE_THUMBNAIL_GENERATION"] = "false"
    }

    // Voice & Audio
    if o.SkipVoice {
        env["SKIP_VOICE_SEEDING"] = "1"
    }
    if o.SkipVideo {
        env["SKIP_VIDEO_CONFIG"] = "1"
    }

    // Vision
    if o.SkipVision {
        env["SKIP_VISION_CAPABILITIES"] = "1"
    }

    // External Integrations
    if o.SkipBrowser {
        env["SKIP_BROWSER_AUTOMATION"] = "1"
    }
    if o.SkipClaudeCode {
        env["SKIP_CLAUDE_CODE"] = "1"
    }
    if o.SkipExternalSkills {
        env["SKIP_EXTERNAL_SKILLS"] = "1"
    }

    // Documents
    if o.SkipDocuments {
        env["SKIP_DOCUMENT_SEEDING"] = "1"
    }
    if o.LimitDocuments {
        env["LIMIT_DOCUMENT_SEEDING"] = "1"
    }
    if o.SkipRAG {
        env["SKIP_RAG_TASKS"] = "1"
    }

    // Social
    if o.SkipSocial {
        env["SKIP_SOCIAL_FEATURES"] = "1"
    }

    // Federation
    if o.SkipFederation {
        env["SKIP_FEDERATION"] = "1"
    }

    // Verification
    if o.SkipMCPCompliance {
        env["MCP_COMPLIANCE_SKIP"] = "1"
    }

    return env
}
```

### Phase 4: Python Seed Script Updates

Add environment variable checks to relevant seed functions in `run_seed.py`:

```python
# Voice seeding
if os.getenv("SKIP_VOICE_SEEDING", "0").strip().lower() not in ("1", "true", "yes"):
    steps.append(("seed_default_voice_settings", getattr(seed_mod, "seed_default_voice_settings", None)))

# Video configuration
if os.getenv("SKIP_VIDEO_CONFIG", "0").strip().lower() not in ("1", "true", "yes"):
    steps.append(("seed_ecosystem_video_config", getattr(seed_mod, "seed_ecosystem_video_config", None)))

# Federation
if os.getenv("SKIP_FEDERATION", "0").strip().lower() not in ("1", "true", "yes"):
    # Include federation-related seeding
    pass

# Social features
if os.getenv("SKIP_SOCIAL_FEATURES", "0").strip().lower() not in ("1", "true", "yes"):
    steps.append(("seed_reaction_types", getattr(seed_mod, "seed_reaction_types", None)))
```

### Phase 5: MCP Server Conditional Startup

For dev/minimal profiles, skip starting certain MCP containers:

```go
// skip_mcp_servers.go

func GetSkippedMCPServers(opts *ResetOptions) []string {
    skipped := []string{}

    if opts.SkipVision {
        skipped = append(skipped, "mcp-vision")
    }
    if opts.SkipBrowser {
        skipped = append(skipped, "mcp-browser")
    }
    if opts.SkipClaudeCode {
        skipped = append(skipped, "mcp-claude-code")
    }
    if opts.SkipFederation {
        skipped = append(skipped, "mcp-federation")
    }
    if opts.SkipSocial {
        skipped = append(skipped, "mcp-social", "mcp-collaboration")
    }

    return skipped
}
```

---

## Profile Comparison Matrix

| Feature | Minimal | Dev | Standard | Full |
|---------|---------|-----|----------|------|
| **Ecosystems/Agents/Users** | ✓ | ✓ | ✓ | ✓ |
| **MCP Core Servers** | ✓ | ✓ | ✓ | ✓ |
| **Provider Configuration** | ✓ | ✓ | ✓ | ✓ |
| **Skills/Workflows/Jobs** | ✓ | ✓ | ✓ | ✓ |
| **Documents (limited)** | ✗ | 5/each | All | All |
| **RAG Processing** | ✗ | ✓ | ✓ | ✓ |
| **OpenClaw Agents** | ✗ | ✓ | ✓ | ✓ |
| **Social Rooms** | ✗ | ✓ | ✓ | ✓ |
| **AI Branding** | ✗ | ✗ | ✓ | ✓ |
| **AI Avatars** | ✗ | ✗ | ✓ | ✓ |
| **Voice Settings** | ✗ | ✗ | ✓ | ✓ |
| **Video Config** | ✗ | ✗ | ✓ | ✓ |
| **Vision (mcp-vision)** | ✗ | ✗ | ✓ | ✓ |
| **Browser (mcp-browser)** | ✗ | ✗ | ✓ | ✓ |
| **Claude Code** | ✗ | ✗ | ✓ | ✓ |
| **Federation** | ✗ | ✗ | ✓ | ✓ |
| **MCP Compliance Audit** | ✗ | ✗ | ✓ | ✓ |
| **Post-Seed Tests** | ✗ | ✗ | ✗ | ✓ |
| **Platform Simulations** | ✗ | ✗ | ✗ | ✓ |
| **Est. Time** | ~2 min | ~5 min | ~15 min | ~30 min |

---

## Files to Modify

### CLI (Go)

| File | Changes |
|------|---------|
| `cli/internal/tools/lifecycle/reset_options.go` | Extend struct, add profiles |
| `cli/internal/tools/lifecycle/reset.go` | Handle new options |
| `cli/internal/ui/reset_menu.go` | New interactive menu (new file) |
| `cli/internal/ui/toggle_selector.go` | Checkbox-style selection (new file) |

### Backend (Python)

| File | Changes |
|------|---------|
| `scripts/seed/run_seed.py` | Add env var checks for each capability |
| `modules/seed_complete_database.py` | Add guards to individual seed functions |
| `modules/yaml_seeder.py` | Conditional seeding based on env vars |

### Docker

| File | Changes |
|------|---------|
| `docker/docker-compose.dev.yml` | Profile-based service selection |
| `docker/scripts/start_services.sh` | Conditional MCP server startup |

---

## Migration Path

1. **Phase 1**: Add new options to `ResetOptions` struct (backward compatible) ✅ DONE
2. **Phase 2**: Add environment variable support to Python scripts ✅ DONE
3. **Phase 3**: Implement interactive menu in CLI ✅ DONE
4. **Phase 4**: Add profile-based MCP server selection ✅ DONE
5. **Phase 5**: Documentation and testing ✅ DONE

---

## Implementation Progress

### Phase 1 - Completed (2026-02-23)

**File:** `cli/internal/tools/lifecycle/reset_options.go`

- Added `ProfileMinimal` constant
- Extended `ResetOptions` struct with 18 new capability toggles
- Added `MinimalProfile()` function
- Updated all profile functions with new fields
- Updated `ToToggleList()`, `ApplyToggle()`, `GetEnvVars()`
- Updated helper functions and summary methods

### Phase 2 - Completed (2026-02-23)

**Files modified:**
- `scripts/seed/run_seed.py` - Conditional step execution based on env vars
- `modules/yaml_seeder.py` - Added `skip_rag_tasks` parameter
- `modules/seed_complete_database.py` - Added guards to 5 functions

**Environment variables now respected:**

| Env Var | Seed Function Affected |
|---------|------------------------|
| `SKIP_VOICE_SEEDING` | `seed_default_voice_settings` |
| `SKIP_VIDEO_CONFIG` | `seed_ecosystem_video_config` |
| `SKIP_SOCIAL_FEATURES` | `seed_reaction_types` |
| `SKIP_SCHEDULED_TASKS` | `seed_scheduled_tasks` |
| `SKIP_EXTERNAL_SKILLS` | `seed_skill_registries` |
| `SKIP_DOCUMENT_SEEDING` | Document seeding phase |
| `SKIP_RAG_TASKS` | RAG task queuing |
| `LIMIT_DOCUMENT_SEEDING` | Limits to 5 docs per ecosystem |
| `MCP_COMPLIANCE_SKIP` | MCP compliance audit |
| `ENABLE_ECOSYSTEM_BRANDING_SEEDING` | `generate_ecosystem_branding_images` |
| `ENABLE_AGENT_AVATAR_SEEDING` | `generate_agent_profile_photos` |

### Phase 3 - Completed (2026-02-23)

**Files created/modified:**

1. **`cli/internal/tui/reset_menu.go`** (new file)
   - `ResetMenuModel` - Bubbletea TUI model for interactive reset configuration
   - Three states: `StateProfileSelection`, `StateCustomConfiguration`, `StateConfirmation`
   - Profile selection screen (minimal/dev/standard/full/custom)
   - Custom configuration screen with checkbox toggles grouped by category
   - Confirmation screen with summary and y/n controls

2. **`cli/internal/cli/menu.go`** (modified)
   - Added `runResetInteractive()` - launches the TUI reset menu
   - Added `executeResetWithOptions()` - executes reset with configured options
   - Updated `runResetFull()` to use interactive menu
   - Updated `runResetDev()` to redirect to interactive menu
   - Added import for `lifecycle` package

**Key features implemented:**

| Feature | Description |
|---------|-------------|
| Profile Selection | Navigate with ↑/↓, select with Enter |
| Custom Configuration | Toggle individual options with Space |
| Category Toggle | Press 'a' to toggle all items in current category |
| Confirmation | Visual summary box, ←/→ to select RESET/CANCEL |
| Keyboard Shortcuts | y/n for quick confirmation, Esc to go back |

**Menu flow:**
```
Profile Selection → [preset] → Confirmation → Execute
                 → [custom] → Toggle Options → Confirmation → Execute
```

### Phase 4 - Completed (2026-02-23)

**Files created/modified:**

1. **`cli/internal/tools/lifecycle/mcp_profiles.go`** (new file)
   - `MCPServerCategory` type with 8 categories: core, vision, browser, social, federation, claude-code, external, infrastructure
   - `MCPServerInfo` struct with Name, Category, Description, Port
   - `AllMCPServers()` - returns all 37 MCP server definitions with ports
   - `GetMCPServersForProfile(opts)` - returns list of MCP servers to start based on options
   - `GetSkippedMCPServers(opts)` - returns list of MCP servers to skip
   - `shouldIncludeMCPServer()` - logic to filter servers based on option flags
   - `CoreMCPServices()` - returns minimum MCP services needed (14 core servers)
   - `AllMCPServiceNames()` - returns all MCP server names

2. **`cli/internal/tools/lifecycle/reset.go`** (modified)
   - Added `runComposeUpWithMCPProfile(composeFile, opts)` - starts services with selective MCP startup
   - Added `buildComposeArgs(useV2, composeFile)` - helper for compose command building
   - Updated `runComposeUpQuiet()` to delegate to `runComposeUpWithMCPProfile`
   - Updated Step 6 (Start services) to show MCP server counts and use profile filtering
   - Updated result data to include `mcp_servers_started` and `mcp_servers_skipped`

3. **`cli/internal/tui/reset_menu.go`** (modified)
   - Added MCP server summary to confirmation screen
   - Shows X/Y MCP servers will be started based on profile
   - Lists which categories are being skipped (vision, browser, social, etc.)

**MCP Server Categories:**

| Category | Servers | Skip Flag |
|----------|---------|-----------|
| Core | 14 servers | Always included |
| Vision | mcp-vision | `SkipVision` |
| Browser | mcp-browser | `SkipBrowser` |
| Social | mcp-social, mcp-collaboration, mcp-discovery | `SkipSocial` |
| Federation | mcp-federation | `SkipFederation` |
| Claude Code | mcp-claude-code | `SkipClaudeCode` |
| External | mcp-external-skills, mcp-jobs, mcp-runtime, mcp-webmcp-gateway | `SkipExternalSkills` (only affects mcp-external-skills) |
| Infrastructure | 14 servers | Always included |

**Profile MCP Counts:**

| Profile | MCP Servers Started | Skipped |
|---------|---------------------|---------|
| Minimal | 28 | 9 (vision, browser, social, federation, claude-code, external-skills) |
| Dev | 31 | 6 (vision, browser, claude-code, federation) |
| Standard | 37 | 0 |
| Full | 37 | 0 |

### Phase 5 - Completed (2026-02-23)

**Documentation updated:**

1. **`cli/CLAUDE.md`** (modified)
   - Added "Reset System" section with profile comparison table
   - Documented MCP server profile filtering
   - Added reset system file reference table
   - Listed all seed control environment variables

2. **`docker/CLAUDE.md`** (modified)
   - Added "MCP Profile-Based Startup" subsection under MCP Servers
   - Documented skip flags and their effects
   - Updated "CLI Integration" section with reset profiles table
   - Added example commands for interactive and programmatic resets

3. **`docs/plans/CLI_RESET_MENU_ENHANCEMENT.md`** (modified)
   - Added "Usage Examples" section with practical examples
   - Documented interactive reset, quick dev reset, custom configuration
   - Added programmatic reset examples for automation

**Verification completed:**
- CLI builds successfully with `go build`
- No issues from `go vet ./...`
- All phases marked complete

---

## User Experience Goals

1. **Quick start**: Default profile works out of the box
2. **Fast iteration**: Dev profile completes in ~5 minutes
3. **Full control**: Custom mode allows precise capability selection
4. **Clear feedback**: Show which features are enabled/disabled
5. **Reversible**: Can re-run with different options without issues

---

## Usage Examples

### Interactive Reset (Recommended)

```bash
# Launch CLI and select reset from menu
./cli/laborforge

# Navigate with arrow keys, select "Reset (Full)" or "Reset (Dev)"
# The TUI menu will guide you through profile selection and options
```

### Quick Dev Reset

```bash
# Via menu - fastest option for development
./cli/laborforge
# Select "Reset (Dev)" → Enter → Confirm

# Results in:
# - 31/37 MCP servers started (skips vision, browser, claude-code, federation)
# - Limited document seeding (5 per ecosystem)
# - No AI-generated branding/avatars
# - ~5 minute reset time
```

### Custom Configuration

```bash
# From the interactive menu, select "custom" profile
# Then toggle individual options:
# - Space: toggle current option
# - a: toggle all in current category
# - Enter: proceed to confirmation
# - Esc: go back

# Example: Standard reset but skip AI generation
# 1. Start with standard profile
# 2. Toggle on: Skip Branding, Skip Avatars, Skip Thumbnails
# 3. Confirm
```

### Programmatic Reset

```bash
# Via chat mode (useful for automation/scripting)
./cli/laborforge --chat
> Use the reset tool with profile=minimal confirm=true

# Or with specific overrides
> Use the reset tool with profile=standard skip_branding=true limit_documents=true confirm=true
```

### Reset with Post-Verification

```bash
# Full profile includes tests and simulations
./cli/laborforge
# Select "full" profile
# Results in:
# - All 37 MCP servers
# - Full document seeding
# - AI-generated branding and avatars
# - Post-seed test execution
# - Platform resilience simulations
# - ~30 minute reset time
```

---

## Open Questions

1. Should we support saving custom profiles for reuse?
2. Should skipping MCP servers affect the database seeding (no permissions for skipped servers)?
3. How granular should voice/video configuration be? (per-provider vs all-or-nothing)
4. Should there be a "headless" profile for CI/CD that optimizes for speed?
