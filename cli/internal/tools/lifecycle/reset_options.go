package lifecycle

import (
	"fmt"
	"os"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/output"
	"github.com/laborforge/cli/internal/tools/mcp"
)

// externalDepsDescription builds the menu description for the
// "Install External Deps" toggle by scanning MCP server packages for
// declared `external_repo` blocks. Keeps the menu text honest as
// packages are added or removed without touching the CLI — tenant
// integrations that need a sibling-repo clone show up here just by
// adding the manifest field.
func externalDepsDescription() string {
	names := mcp.ListAutoInstallExternalRepos()
	if len(names) == 0 {
		// Fall back to a generic description rather than dropping the
		// menu entry — the underlying tool is still available; we just
		// can't see the package tree from here (e.g., binary invoked
		// outside the repo).
		return "Clone external MCP server repos declared via external_repo.auto_install in package manifests"
	}
	return fmt.Sprintf("Clone external MCP repos declared in package manifests: %s", strings.Join(names, ", "))
}

// externalDepsParamDescription builds the `tools info reset` parameter
// description for `install_external_deps`. Same data source as the
// menu, slightly shorter phrasing for the param help view. Both this
// function and externalDepsDescription should stay in sync — they're
// the two user-facing surfaces that name the discovered external repos.
func externalDepsParamDescription() string {
	names := mcp.ListAutoInstallExternalRepos()
	if len(names) == 0 {
		return "Install external MCP server dependencies declared via external_repo.auto_install in package manifests"
	}
	return fmt.Sprintf("Install external MCP server dependencies declared in package manifests: %s", strings.Join(names, ", "))
}

// ResetProfile represents a preset configuration for reset operations
type ResetProfile string

const (
	ProfileMinimal  ResetProfile = "minimal"  // Absolute minimum for quick testing
	ProfileQuiet    ResetProfile = "quiet"    // Populated + persistent, but no paid media or ongoing activity
	ProfileDev      ResetProfile = "dev"      // Fast reset with limited seeding
	ProfileTriad    ResetProfile = "triad"    // Admin+brand+social launch slice with reduced cadence
	ProfileStandard ResetProfile = "standard" // Normal reset with full seeding
	ProfileFull     ResetProfile = "full"     // Full reset with tests and verification
	ProfileCustom   ResetProfile = "custom"   // User-configured options

	// === Deployment Archetypes ===
	ArchetypeCreativeWorkstation ResetProfile = "creative_workstation" // Media production
	ArchetypeResearchNode        ResetProfile = "research_node"        // Deep research with RAG
	ArchetypeLocalOllama         ResetProfile = "local_ollama"         // Minimal stack, every agent on host Ollama (no cloud, no credits)
	ArchetypeSoloAgent           ResetProfile = "solo_agent"           // Admin ecosystem + a single admin agent (plus instinct reflexes); roles fall back to it
)

// ResetOption represents a single toggleable reset option
type ResetOption struct {
	Key         string // Unique identifier
	Name        string // Display name
	Description string // Short description
	Enabled     bool   // Current state
	Category    string // Grouping category
}

// ResetOptions holds all configurable options for a reset operation
type ResetOptions struct {
	Profile ResetProfile

	// === AI Generation (expensive, slow) ===
	SkipBranding   bool // Skip ecosystem branding (logos, covers)
	SkipAvatars    bool // Skip agent avatar generation
	SkipThumbnails bool // Skip content thumbnail generation

	// === Voice & Audio (requires provider keys) ===
	SkipVoice bool // Skip voice settings seeding
	SkipVideo bool // Skip video configuration

	// === Vision (requires provider keys) ===
	SkipVision bool // Skip vision/image analysis capabilities

	// === Local Models (Ollama) ===
	// When true, all agents are seeded against a host-side Ollama instance:
	// text=qwen3:8b, vision=gemma3:4b (embeddings stay cloud — see
	// modules/local_models_overlay.py for why). The CLI runs an Ollama
	// health + models-pulled pre-flight before allowing this through.
	// Off by default. The next non-local reset reverts to cloud models.
	UseLocalModels bool

	// Local model tag selection (only meaningful with UseLocalModels). Empty =
	// the overlay/preflight built-in defaults (text qwen3:8b, vision
	// gemma3:4b, embed bge-m3). Set to point local mode at a different pulled
	// Ollama tag — these flow to the seeder as LF_LOCAL_MODELS_*_MODEL, and the
	// host pre-flight checks them before any destructive action. The CLI never
	// hardcodes a model beyond these proven defaults; the operator picks.
	LocalTextModel   string
	LocalVisionModel string
	LocalEmbedModel  string

	// === Local Image Generation (dev/local only) ===
	// When true, the reset brings up the dev-only LocalAI engine (the
	// docker-compose.localai.yml overlay) and the seed-time overlay routes the
	// image_generation capability to it (openai_compatible:<LocalImageModel>),
	// so ecosystem logos + agent avatars are generated locally with zero cloud
	// spend. NEVER set on a prod reset: the overlay isn't in the prod compose
	// and the seed overlay only fires under LF_LOCAL_MODELS_ENABLED, which the
	// backend forces off when LABORFORGE_ENV=prod.
	UseLocalImageEngine bool
	// Local image model tag (empty = overlay default "sdxl"). Flows to the
	// seeder as LF_LOCAL_MODELS_IMAGE_MODEL and is the model the engine serves.
	LocalImageModel string

	// === External Integrations ===
	SeedOpenClaw        bool // Start OpenClaw container and seed external agents
	InstallExternalDeps bool // Install external MCP server dependencies (clone repos)
	SkipBrowser         bool // Skip browser automation (mcp-browser)
	SkipClaudeCode      bool // Skip Claude Code integration (mcp-claude-code)
	SkipExternalSkills  bool // Skip external skill registries

	// === Documents & RAG ===
	SkipDocuments  bool // Skip all document seeding
	LimitDocuments bool // Limit to 5 docs per ecosystem/agent
	SkipRAG        bool // Skip RAG task queuing

	// === Social & Collaboration ===
	SkipSocial        bool // Skip social features (rooms, collaboration)
	SkipReactionTypes bool // Skip reaction type seeding

	// === Federation ===
	SkipFederation bool // Skip federation/ActivityPub setup

	// === Scheduled Jobs ===
	SkipScheduledTasks bool // Skip scheduled task seeding

	// === Agent Onboarding ===
	SkipAgentOnboarding bool // Skip consent workflow (enables agents directly)

	// === Platform creation gates (launch lockdown) ===
	// Admin ecosystem YAML seeds creation_enabled=false for agents and
	// ecosystems. These toggles export ENABLE_*_CREATION env vars so the
	// post-seed overlay (modules/seeding/creation_gates_overlay.py) re-opens
	// REST/UI creation paths when the operator wants a dev-open posture.
	EnableAgentCreation     bool
	EnableEcosystemCreation bool

	// === MCP Compliance ===
	SkipMCPCompliance bool // Skip MCP compliance audit

	// LeanMCP restricts the live MCP container set to AdminOnlyMCPServices (~21
	// servers). Replaces the removed admin_only profile; enable via lean_mcp toggle.
	LeanMCP bool

	// === Container options ===
	PreserveDocuments bool   // Keep uploaded documents
	PreserveVolumes   bool   // Keep all volumes (implies PreserveDocuments)
	SeedingStrategy   string // minimal, development, standard, full

	// InstallPosture — "who is this install for?" (solo | team | community),
	// orthogonal to profile (how much) and local/cloud (where inference runs).
	// Emitted as LF_INSTALL_POSTURE; the seeder persists it on the admin
	// ecosystem, applies posture registration/creation defaults, and
	// team/community skip seeding non-admin human users (PII). Empty = solo.
	InstallPosture string

	// SeedAllProviders — "kick the tires": write credential rows for EVERY
	// provider block in config/api_keys.yaml, including placeholder-keyed ones,
	// so the full provider surface is visible/manageable in the Console. Emitted
	// as SEED_ALL_PROVIDERS. Placeholder-seeded providers are mirrored inert
	// (is_active=False) and are never a routing target — the model resolver only
	// picks providers named in capability_models, never "everything with a secret".
	SeedAllProviders bool

	// === Tenant-state preservation across reset ===
	// When true: snapshot every active ecosystem to imports/snapshots/<ts>/
	// BEFORE the destructive steps (Step 1 stops containers), then restore
	// after seed completes. Preserves eval baselines, memories, degradation
	// history, and timeline events across the reset cycle. Orthogonal to
	// PreserveVolumes — volumes still get wiped, but the tenant-state
	// package format round-trips the rows we care about.
	// Default false so existing reset behavior is unchanged.
	SnapshotFirst bool

	// === Post-reset verification ===
	RunPostSeedTests       bool     // Run test suites after seeding
	PostTestsBlocking      bool     // Fail reset if tests fail
	IncludePerfTests       bool     // Include performance tests
	IncludeExternalTests   bool     // Include tests that hit external APIs
	RunPostSeedSimulations bool     // Run platform simulations after seeding
	SimulationsBlocking    bool     // Fail reset if critical simulations fail
	SimulationCategories   []string // Specific categories to run (empty = all)
	RunAgentExerciseAudit  bool     // Run reset-time seeded agent/tool audit
	AgentExerciseBlocking  bool     // Fail reset on deterministic agent exercise failures

	// === Review options ===
	ReviewWithAgent bool // Open chat with agent to discuss results before proceeding

	// === Output options ===
	Verbose bool // Show detailed output

	// === Deployment Archetype options ===
	Archetype    string   // Archetype name (personal_assistant, creative_workstation, etc.)
	AgentSlugs   []string // Only seed agents with these slugs
	AgentTags    []string // Only seed agents with these tags (deployment_tags in YAML)
	Capabilities []string // Only seed agents with these capabilities

	// IncludeOnlyMCP, when non-empty, restricts the live MCP container set to
	// exactly these compose service names. Bypasses the category/Skip* gates
	// entirely — useful for profiles like admin_only where the default
	// SkipSocial/SkipVision/etc. flags aren't selective enough (e.g. you want
	// most Core MCPs but explicitly NOT social/discovery/collaboration even
	// though they're in MCPCategoryCore/Social).
	//
	// When empty (default for most profiles), the category-based gating in
	// shouldIncludeMCPServer applies. The Python env-profile selection
	// (modules/mcp_environment_profiles.py via LABORFORGE_ENV) still drives
	// which MCPServerInstance rows are seeded — for admin-only profiles set
	// LABORFORGE_ENV=minimal to match.
	IncludeOnlyMCP []string

	// EcosystemSlugs, when non-empty, restricts the seed to exactly these
	// ecosystem slugs (emitted as SEED_ECOSYSTEM_SLUGS). The Python seeder
	// honors it as the top-priority ecosystem filter AND scopes the launch
	// integrity gates to it (modules/seeding/seed_contracts.py), so a subset
	// seed doesn't fail the proof-matrix gate. Empty means "use the active
	// seed profile's declared ecosystems" — unchanged behavior. Populated by
	// the launcher's ecosystem picker; also settable via the reset tool's
	// `ecosystems` arg.
	EcosystemSlugs []string

	// ComposeProfiles, when non-empty, is the operator-selected set of optional
	// Docker Compose profile names to bring up (e.g. "voice", "ops_ui",
	// "storage", "video-production", "openclaw"; see DeployableServices). It is
	// consumed by runComposeUpWithMCPProfile, NOT by the seeder. Empty means
	// "legacy bring-up": voice/livekit always on and no extra optional services
	// — byte-identical to the historical reset. When non-empty, the launcher
	// has explicitly chosen the optional service set, so voice/livekit start
	// only if "voice" is among the selections.
	ComposeProfiles []string
}

// DefaultOptions returns options with sensible defaults (standard profile)
func DefaultOptions() *ResetOptions {
	return &ResetOptions{
		Profile: ProfileStandard,

		// AI Generation - ecosystem branding on; agent AI avatars off by default
		SkipBranding:   false,
		SkipAvatars:    true,
		SkipThumbnails: false,

		// Voice & Audio - enabled
		SkipVoice: false,
		SkipVideo: false,

		// Vision - enabled
		SkipVision: false,

		// External Integrations - OpenClaw disabled by default for local dev cost safety
		SeedOpenClaw:        false,
		InstallExternalDeps: true,
		SkipBrowser:         false,
		SkipClaudeCode:      true,
		SkipExternalSkills:  false,

		// Documents & RAG - full
		SkipDocuments:  false,
		LimitDocuments: false,
		SkipRAG:        false,

		// Social & Collaboration - enabled
		SkipSocial:        false,
		SkipReactionTypes: false,

		// Federation - enabled
		SkipFederation: false,

		// Scheduled Jobs - enabled
		SkipScheduledTasks: false,

		// MCP Compliance - enabled
		SkipMCPCompliance: false,

		// Container options
		PreserveDocuments: false,
		PreserveVolumes:   false,
		SeedingStrategy:   "standard",

		// Verification - skip by default for standard
		RunPostSeedTests:       false,
		PostTestsBlocking:      false,
		IncludePerfTests:       false,
		IncludeExternalTests:   false,
		RunPostSeedSimulations: false,
		SimulationsBlocking:    false,
		SimulationCategories:   nil,
		RunAgentExerciseAudit:  true,
		AgentExerciseBlocking:  false,

		// Output
		Verbose: false,
	}
}

// DevProfile returns options optimized for fast development resets (~5 min).
//
// Dev is now a minimal local instance FEDERATED TO PRODUCTION: it seeds the
// local_dev_federated contract (admin ecosystem only — no tenant population, no
// onboarding, no ambient job fleets, ~$0 idle LLM) and registers prod as a
// discovery peer post-seed, so dev sees + invokes prod's agents over federation
// instead of hosting them. The old full-population local seed is now `standard`.
// (Refinement to follow: lean the MCP container footprint + retire the
// now-redundant standalone dev_federated archetype.)
func DevProfile() *ResetOptions {
	return &ResetOptions{
		Profile: ProfileDev,

		// AI Generation - skip expensive operations
		SkipBranding:   true,
		SkipAvatars:    true,
		SkipThumbnails: true,

		// Voice & Audio - enable voice (livekit-agents), skip video
		SkipVoice: false,
		SkipVideo: true,

		// Vision - skip (no image analysis)
		SkipVision: true,

		// External Integrations - keep OpenClaw disabled by default in local dev
		SeedOpenClaw:        false,
		InstallExternalDeps: true, // Install external deps for video editing
		SkipBrowser:         false,
		SkipClaudeCode:      true,
		SkipExternalSkills:  false, // Keep skill registries

		// Documents & RAG - limited
		SkipDocuments:  false,
		LimitDocuments: true, // Only 5 docs per ecosystem/agent
		SkipRAG:        false,

		// Social & Collaboration - enabled (core feature)
		SkipSocial:        false,
		SkipReactionTypes: false,

		// Federation - ENABLED: dev federates to prod (discovery peer post-seed)
		SkipFederation: false,

		// Scheduled Jobs - enabled
		SkipScheduledTasks: false,

		// Agent Onboarding - no-op for the admin-only federated body (system
		// agents are consent-exempt); prod owns the real agent population.
		SkipAgentOnboarding: false,

		// Creation gates - dev body should allow operator-driven creation
		EnableAgentCreation:     true,
		EnableEcosystemCreation: true,

		// MCP Compliance - skip for speed
		SkipMCPCompliance: true,

		// Container options
		PreserveDocuments: false,
		PreserveVolumes:   false,
		SeedingStrategy:   "dev-federated", // local_dev_federated: admin-only seed + prod discovery peer

		// Verification - skip for speed
		RunPostSeedTests:       false,
		PostTestsBlocking:      false,
		IncludePerfTests:       false,
		IncludeExternalTests:   false,
		RunPostSeedSimulations: false,
		SimulationsBlocking:    false,
		SimulationCategories:   nil,
		RunAgentExerciseAudit:  true,
		AgentExerciseBlocking:  false,

		// Output
		Verbose: false,
	}
}

// TriadProfile seeds admin + brand + social under the local_triad_dev contract:
// full launch integrity gates, limited docs, and slower platform/job cadences
// declared in seed_contracts.yaml (not zero scheduled activity).
func TriadProfile() *ResetOptions {
	return &ResetOptions{
		Profile: ProfileTriad,

		SkipBranding:   true,
		SkipAvatars:    true,
		SkipThumbnails: true,

		SkipVoice: false,
		SkipVideo: true,

		SkipVision: true,

		SeedOpenClaw:        false,
		InstallExternalDeps: true,
		SkipBrowser:         false,
		SkipClaudeCode:      true,
		SkipExternalSkills:  false,

		SkipDocuments:  false,
		LimitDocuments: true,
		SkipRAG:        false,

		SkipSocial:        false,
		SkipReactionTypes: false,

		SkipFederation: true,

		SkipScheduledTasks: false,

		SkipAgentOnboarding: false,

		SkipMCPCompliance: true,

		PreserveDocuments: false,
		PreserveVolumes:   false,
		SeedingStrategy:   "triad-dev",

		RunPostSeedTests:       false,
		PostTestsBlocking:      false,
		IncludePerfTests:       false,
		IncludeExternalTests:   false,
		RunPostSeedSimulations: false,
		SimulationsBlocking:    false,
		SimulationCategories:   nil,
		RunAgentExerciseAudit:  true,
		AgentExerciseBlocking:  false,

		Verbose: false,
	}
}

// FullProfile returns options for comprehensive reset with verification (~30 min)
func FullProfile() *ResetOptions {
	return &ResetOptions{
		Profile: ProfileFull,

		// AI Generation - branding on; agent AI avatars opt-in via toggle/env
		SkipBranding:   false,
		SkipAvatars:    true,
		SkipThumbnails: false,

		// Voice & Audio - enabled
		SkipVoice: false,
		SkipVideo: false,

		// Vision - enabled
		SkipVision: false,

		// External Integrations - keep OpenClaw disabled by default in local dev
		SeedOpenClaw:        false,
		InstallExternalDeps: true,
		SkipBrowser:         false,
		SkipClaudeCode:      true,
		SkipExternalSkills:  false,

		// Documents & RAG - full
		SkipDocuments:  false,
		LimitDocuments: false,
		SkipRAG:        false,

		// Social & Collaboration - enabled
		SkipSocial:        false,
		SkipReactionTypes: false,

		// Federation - enabled
		SkipFederation: false,

		// Scheduled Jobs - enabled
		SkipScheduledTasks: false,

		// MCP Compliance - enabled
		SkipMCPCompliance: false,

		// Container options
		PreserveDocuments: false,
		PreserveVolumes:   false,
		SeedingStrategy:   "full",

		// Verification - all enabled
		RunPostSeedTests:       true,
		PostTestsBlocking:      false, // Don't fail on test failures
		IncludePerfTests:       false, // Skip slow perf tests
		IncludeExternalTests:   false, // Skip external API tests
		RunPostSeedSimulations: true,
		SimulationsBlocking:    false,
		SimulationCategories:   nil, // Run all categories
		RunAgentExerciseAudit:  true,
		AgentExerciseBlocking:  false,

		// Output
		Verbose: false,
	}
}

// MinimalProfile returns options for absolute minimum seeding (~2 min)
// Use for quick testing when you just need the platform running
func MinimalProfile() *ResetOptions {
	return &ResetOptions{
		Profile: ProfileMinimal,

		// AI Generation - skip all
		SkipBranding:   true,
		SkipAvatars:    true,
		SkipThumbnails: true,

		// Voice & Audio - skip
		SkipVoice: true,
		SkipVideo: true,

		// Vision - skip
		SkipVision: true,

		// External Integrations - skip all
		SeedOpenClaw:        false,
		InstallExternalDeps: false,
		SkipBrowser:         true,
		SkipClaudeCode:      true,
		SkipExternalSkills:  true,

		// Documents & RAG - skip all
		SkipDocuments:  true,
		LimitDocuments: true,
		SkipRAG:        true,

		// Social & Collaboration - skip
		SkipSocial:        true,
		SkipReactionTypes: true,

		// Federation - skip
		SkipFederation: true,

		// Scheduled Jobs - skip
		SkipScheduledTasks: true,

		// Agent Onboarding - required even in minimal profile
		SkipAgentOnboarding: false,

		// Creation gates - open for local/dev minimal resets
		EnableAgentCreation:     true,
		EnableEcosystemCreation: true,

		// MCP Compliance - skip
		SkipMCPCompliance: true,

		// Container options
		PreserveDocuments: false,
		PreserveVolumes:   false,
		SeedingStrategy:   "minimal",

		// Verification - skip all
		RunPostSeedTests:       false,
		PostTestsBlocking:      false,
		IncludePerfTests:       false,
		IncludeExternalTests:   false,
		RunPostSeedSimulations: false,
		SimulationsBlocking:    false,
		SimulationCategories:   nil,
		RunAgentExerciseAudit:  false,
		AgentExerciseBlocking:  false,

		// Output
		Verbose: false,
	}
}

// QuietProfile seeds a fully-populated, PERSISTENT local ecosystem with no paid
// media generation and no ongoing autonomous activity. Use for a stable local
// dev environment you keep around and interact with on demand.
//
// Versus the neighbors: `minimal` strips documents/social/RAG (not an
// inhabitable ecosystem), and `dev` is admin-only-federated AND keeps the
// scheduled-task cadence. `quiet` keeps the substrate that makes an ecosystem
// real (agents, limited documents, social, RAG) but turns off everything that
// spends LLM at or after seed:
//   - all paid image generation (branding/avatars/thumbnails) — this is what
//     put 14 paid gemini avatars (~$1) on a "minimal" reset;
//   - scheduled-task seeding — no check-ins, autonomy moments, or recurring
//     job_scheduled_work, so the stack sits idle until you engage it;
//   - the post-seed agent-exercise audit (one LLM turn per agent).
//
// Agent onboarding is KEPT (the same invariant the other profiles hold), so
// agents are properly ready and the activity-readiness gate governs ambient
// work — that onboarding is a one-time seed cost. Flip skip_onboarding for a
// ~$0 no-credit seed if you don't need onboarded agents.
func QuietProfile() *ResetOptions {
	return &ResetOptions{
		Profile: ProfileQuiet,

		// AI Generation - skip ALL paid image generation.
		SkipBranding:   true,
		SkipAvatars:    true,
		SkipThumbnails: true,

		// Voice & Audio - skip (not needed for a quiet local ecosystem).
		SkipVoice: true,
		SkipVideo: true,

		// Vision - skip image-analysis capability.
		SkipVision: true,

		// External Integrations - lean footprint, no external agents.
		SeedOpenClaw:        false,
		InstallExternalDeps: false,
		SkipBrowser:         false, // keep browser MCP (useful, no recurring cost)
		SkipClaudeCode:      true,
		SkipExternalSkills:  false, // keep skill registries (no idle cost)

		// Documents & RAG - KEEP so the ecosystem is real and searchable, but
		// cap volume (5 docs/eco) to keep embedding cheap.
		SkipDocuments:  false,
		LimitDocuments: true,
		SkipRAG:        false,

		// Social & Collaboration - KEEP: rooms make it an inhabitable ecosystem.
		SkipSocial:        false,
		SkipReactionTypes: false,

		// Federation - skip (local-only, no peer to federate with).
		SkipFederation: true,

		// Scheduled Jobs - SKIP. The key lever for "minimal ongoing activity":
		// no seeded cadence, so the ecosystem stays idle until you interact.
		SkipScheduledTasks: true,

		// Agent Onboarding - KEEP (same invariant as the other profiles): agents
		// are properly onboarded/ready, not consent-exempt. This is a one-time
		// seed cost; flip skip_onboarding for a ~$0 no-credit seed.
		SkipAgentOnboarding: false,

		// Creation gates - quiet local dev should allow creating agents/ecosystems
		EnableAgentCreation:     true,
		EnableEcosystemCreation: true,

		// MCP Compliance - skip for speed.
		SkipMCPCompliance: true,

		// Container options - fresh, full-population seed (NOT admin-only).
		PreserveDocuments: false,
		PreserveVolumes:   false,
		SeedingStrategy:   "standard",

		// Verification - skip the post-seed agent exercise (LLM cost + activity).
		RunPostSeedTests:       false,
		PostTestsBlocking:      false,
		IncludePerfTests:       false,
		IncludeExternalTests:   false,
		RunPostSeedSimulations: false,
		SimulationsBlocking:    false,
		SimulationCategories:   nil,
		RunAgentExerciseAudit:  false,
		AgentExerciseBlocking:  false,

		// Output
		Verbose: false,
	}
}

// =============================================================================
// DEPLOYMENT ARCHETYPE PROFILES
// =============================================================================

// CreativeWorkstationProfile returns options for media production
// Use case: Video editing, image generation, audio processing
func CreativeWorkstationProfile() *ResetOptions {
	opts := DevProfile()
	opts.Profile = ArchetypeCreativeWorkstation
	opts.Archetype = "creative_workstation"
	opts.AgentTags = []string{"creative", "media", "video", "image", "audio"}

	// Enable video and media capabilities
	opts.SkipVideo = false
	opts.InstallExternalDeps = true // Clone davinci-resolve, obs-studio

	// Keep vision for image analysis
	opts.SkipVision = false

	// Skip social/federation (workstation mode)
	opts.SkipSocial = true
	opts.SkipFederation = true

	// Keep documents for scripts, storyboards
	opts.SkipDocuments = false
	opts.LimitDocuments = false

	opts.SeedingStrategy = "development"

	return opts
}

// ResearchNodeProfile returns options for deep research with RAG
// Use case: Research with web search, document analysis, RAG
func ResearchNodeProfile() *ResetOptions {
	opts := DevProfile()
	opts.Profile = ArchetypeResearchNode
	opts.Archetype = "research_node"
	opts.AgentTags = []string{"research", "analyst", "librarian"}
	opts.Capabilities = []string{"research.*", "documents.*", "search.*"}

	// Enable browser for web research
	opts.SkipBrowser = false

	// Full document and RAG support
	opts.SkipDocuments = false
	opts.LimitDocuments = false
	opts.SkipRAG = false

	// Skip video/voice (not needed for research)
	opts.SkipVideo = true
	opts.SkipVoice = true

	// Skip social/federation
	opts.SkipSocial = true
	opts.SkipFederation = true

	opts.SeedingStrategy = "development"

	return opts
}

// LocalOllamaProfile returns the leanest fully-local stack: the minimal profile
// with every agent pointed at a host-side Ollama instance, so a laptop runs the
// platform end-to-end with zero cloud credits.
//
// Pull the text/tool-calling model first, then reset, e.g.:
//
//	ollama pull qwen3:8b         # the default text model; VRAM-resident on an 8 GB GPU
//	lf reset --profile local_ollama
//
// The default text model is the proven qwen3:8b; override with the reset
// `text_model` arg or LF_LOCAL_MODELS_TEXT_MODEL. Embeddings/RAG are skipped
// (minimal), so only the text model must be pulled unless vision is enabled.
//
// Unlike airgapped/personal_assistant this actually flips UseLocalModels on
// (those don't) and marks agents consent-exempt so the seed completes without
// running the LLM onboarding flow against a slow local model. LABORFORGE_ENV=
// minimal is applied by envOverridesForProfile so the Python MCP env profile
// matches the lean container set.
func LocalOllamaProfile() *ResetOptions {
	opts := MinimalProfile()
	opts.Profile = ArchetypeLocalOllama
	opts.Archetype = "local_ollama"

	// The whole point: every agent runs on the host Ollama instead of a cloud
	// provider. The reset runs an Ollama reachability + models-pulled pre-flight
	// (CheckLocalModelsPreflight) before any destructive action.
	opts.UseLocalModels = true

	// Mark seeded agents consent-exempt (non-prod only; the backend ignores this
	// under LABORFORGE_ENV=prod) instead of running the LLM onboarding workflow —
	// that flow would otherwise drive the slow local model for the whole
	// onboarding budget and risk a seed timeout. MinimalProfile leaves
	// onboarding on; a fully-local seed wants it off.
	opts.SkipAgentOnboarding = true

	// Local image generation: bring up the dev-only LocalAI engine and seed
	// ecosystem logos + agent avatars through it, so the lean local stack has
	// real imagery with zero cloud spend. image_generation is the one cloud
	// capability MinimalProfile drops; this turns it back on against the local
	// engine. Re-enable the two generation steps MinimalProfile disabled (they
	// now route to LocalAI, not a cloud provider). Prod-safe: the overlay is
	// dev-only and the seed overlay only fires under LF_LOCAL_MODELS_ENABLED.
	opts.UseLocalImageEngine = true
	opts.SkipBranding = false
	opts.SkipAvatars = false

	// Everything else (no federation/social/vision/browser/voice/video/docs/RAG,
	// minimal MCP set + seed strategy) is inherited from MinimalProfile.
	return opts
}

// AdminOnlyMCPServices returns the curated compose service set for the
// lean MCP footprint (lean_mcp toggle). Kept as a separate function so tests
// can reference it directly.
func AdminOnlyMCPServices() []string {
	return []string{
		// Platform admin
		"mcp-admin",
		"mcp-platform-debug",
		"mcp-diagnostics",
		"mcp-agent-control",
		// Pooled platform utilities (versioning + ui-compose + seo +
		// donations + simulation) — the pool is the atomic startable unit.
		"mcp-pool-platform",
		"mcp-management",
		"mcp-entity-management",
		"mcp-registration",

		// Federation (the point of admin-only)
		"mcp-federation",
		"mcp-platform-gateway",

		// Core memory + content surfaces
		"mcp-memory",
		"mcp-content",
		"mcp-workflow",
		"mcp-vector",
		"mcp-search",
		"mcp-skills",
		"mcp-scratchpad",
		"mcp-jobs",

		// Human-loop + comms
		"mcp-human-interaction",
		"mcp-communication",

		// Tenant UI bridges (lightweight, no tenant data)
		"mcp-ecosystem-ui",
	}
}

// SoloAgentProfile returns the single-agent archetype: the admin ecosystem with
// exactly one conversational agent (admin) plus the instinct reflex layer, and
// every other platform specialist dropped at seed time. Their roles fall back to
// the admin agent at runtime via AgentService.resolve_role_agent.
//
// The agent allowlist itself is declared by the `solo_agent` seed contract
// (imports/packages/platform/system/seed_contracts.yaml -> agents.allow_slugs),
// which run_seed applies. This Go body deliberately does NOT set AgentSlugs /
// AgentTags — that would duplicate the source of truth and the emitted
// SEED_AGENT_SLUGS would override the contract. It only inherits MinimalProfile's
// lean, no-LLM-tolerant, admin-only body; the SEED_PROFILE=solo_agent pin is
// applied in the env emission below (keyed on the profile).
func SoloAgentProfile() *ResetOptions {
	opts := MinimalProfile()
	opts.Profile = ArchetypeSoloAgent
	opts.Archetype = "solo_agent"
	return opts
}

// GetProfileOptions returns options for a given profile
func GetProfileOptions(profile ResetProfile) *ResetOptions {
	switch profile {
	case ProfileMinimal:
		return MinimalProfile()
	case ArchetypeSoloAgent:
		return SoloAgentProfile()
	case ProfileQuiet:
		return QuietProfile()
	case ProfileDev:
		return DevProfile()
	case ProfileTriad:
		return TriadProfile()
	case ProfileFull:
		return FullProfile()
	case ProfileStandard:
		return DefaultOptions()
	// Deployment archetypes: build from the declarative manifest
	// (deployment_profiles.yaml) when available, falling back to the Go archetype
	// if the manifest is unreachable. The equivalence test
	// (deployment_profiles_test.go) guarantees the two agree.
	case ArchetypeCreativeWorkstation, ArchetypeResearchNode, ArchetypeLocalOllama:
		return archetypeOptions(profile)
	default:
		return DefaultOptions()
	}
}

// archetypeFallbacks maps each deployment archetype to its Go constructor — used
// only when the declarative manifest can't be read (binary outside a checkout).
var archetypeFallbacks = map[ResetProfile]func() *ResetOptions{
	ArchetypeCreativeWorkstation: CreativeWorkstationProfile,
	ArchetypeResearchNode:        ResearchNodeProfile,
	ArchetypeLocalOllama:         LocalOllamaProfile,
}

// archetypeOptions builds ResetOptions for a deployment archetype from the
// declarative manifest, preferring it over the hardcoded Go body. Identity
// fields (Profile/Archetype) — which the loader does not set — are stamped here.
func archetypeOptions(profile ResetProfile) *ResetOptions {
	if opts, err := LoadDeploymentProfile(string(profile)); err == nil && opts != nil {
		opts.Profile = profile
		opts.Archetype = string(profile)
		return opts
	}
	if fn := archetypeFallbacks[profile]; fn != nil {
		return fn()
	}
	return DefaultOptions()
}

// ToToggleList converts options to a list of toggleable items for UI
func (o *ResetOptions) ToToggleList() []ResetOption {
	return []ResetOption{
		// === AI Generation ===
		{
			Key:         "skip_branding",
			Name:        "Skip Branding",
			Description: "Skip AI-generated ecosystem logos and covers",
			Enabled:     o.SkipBranding,
			Category:    "AI Generation",
		},
		{
			Key:         "skip_avatars",
			Name:        "Skip Avatars",
			Description: "Skip AI-generated agent profile photos",
			Enabled:     o.SkipAvatars,
			Category:    "AI Generation",
		},
		{
			Key:         "skip_thumbnails",
			Name:        "Skip Thumbnails",
			Description: "Skip content thumbnail generation",
			Enabled:     o.SkipThumbnails,
			Category:    "AI Generation",
		},
		{
			Key:         "skip_onboarding",
			Name:        "Skip Agent Onboarding (dev/test)",
			Description: "Mark seeded agents consent-exempt instead of running the LLM onboarding workflow. Non-prod only; lets a no-credit seed finish and agents start activities immediately.",
			Enabled:     o.SkipAgentOnboarding,
			Category:    "Agent Onboarding",
		},
		{
			Key:         "enable_agent_creation",
			Name:        "Enable Agent Creation",
			Description: "Allow REST/UI agent creation after seed (overrides admin launch lockdown)",
			Enabled:     o.EnableAgentCreation,
			Category:    "Platform Access",
		},
		{
			Key:         "enable_ecosystem_creation",
			Name:        "Enable Ecosystem Creation",
			Description: "Allow superuser ecosystem creation after seed (overrides admin launch lockdown)",
			Enabled:     o.EnableEcosystemCreation,
			Category:    "Platform Access",
		},

		// === Voice & Audio ===
		{
			Key:         "skip_voice",
			Name:        "Skip Voice",
			Description: "Skip voice settings seeding (ElevenLabs)",
			Enabled:     o.SkipVoice,
			Category:    "Voice & Audio",
		},
		{
			Key:         "skip_video",
			Name:        "Skip Video",
			Description: "Skip video configuration",
			Enabled:     o.SkipVideo,
			Category:    "Voice & Audio",
		},

		// === Vision ===
		{
			Key:         "skip_vision",
			Name:        "Skip Vision",
			Description: "Skip vision/image analysis capabilities",
			Enabled:     o.SkipVision,
			Category:    "Vision",
		},

		// === Local Models ===
		{
			Key:         "use_local_models",
			Name:        "Use Local Ollama Models",
			Description: "Seed ALL agents against host Ollama (qwen3:8b text + gemma3:4b vision)",
			Enabled:     o.UseLocalModels,
			Category:    "Local Models",
		},
		{
			Key:         "use_local_image_engine",
			Name:        "Use Local Image Engine",
			Description: "Route image generation (logos, avatars) to the dev-only LocalAI engine instead of a cloud provider (default model sdxl)",
			Enabled:     o.UseLocalImageEngine,
			Category:    "Local Models",
		},

		// === External Integrations ===
		{
			Key:         "seed_openclaw",
			Name:        "Seed OpenClaw",
			Description: "Start OpenClaw and seed external agents",
			Enabled:     o.SeedOpenClaw,
			Category:    "External Integrations",
		},
		{
			Key:         "install_external_deps",
			Name:        "Install External Deps",
			Description: externalDepsDescription(),
			Enabled:     o.InstallExternalDeps,
			Category:    "External Integrations",
		},
		{
			Key:         "skip_browser",
			Name:        "Skip Browser",
			Description: "Skip browser automation (mcp-browser)",
			Enabled:     o.SkipBrowser,
			Category:    "External Integrations",
		},
		{
			Key:         "skip_claude_code",
			Name:        "Skip Claude Code",
			Description: "Skip Claude Code integration",
			Enabled:     o.SkipClaudeCode,
			Category:    "External Integrations",
		},
		{
			Key:         "skip_external_skills",
			Name:        "Skip External Skills",
			Description: "Skip external skill registries",
			Enabled:     o.SkipExternalSkills,
			Category:    "External Integrations",
		},

		// === Documents & RAG ===
		{
			Key:         "skip_documents",
			Name:        "Skip Documents",
			Description: "Skip all document seeding",
			Enabled:     o.SkipDocuments,
			Category:    "Documents & RAG",
		},
		{
			Key:         "limit_documents",
			Name:        "Limit Documents",
			Description: "Seed only 5 documents per ecosystem/agent",
			Enabled:     o.LimitDocuments,
			Category:    "Documents & RAG",
		},
		{
			Key:         "skip_rag",
			Name:        "Skip RAG",
			Description: "Skip RAG task queuing",
			Enabled:     o.SkipRAG,
			Category:    "Documents & RAG",
		},

		// === Social & Collaboration ===
		{
			Key:         "skip_social",
			Name:        "Skip Social",
			Description: "Skip social rooms and collaboration features",
			Enabled:     o.SkipSocial,
			Category:    "Social",
		},
		{
			Key:         "skip_reaction_types",
			Name:        "Skip Reactions",
			Description: "Skip reaction type seeding",
			Enabled:     o.SkipReactionTypes,
			Category:    "Social",
		},

		// === Federation ===
		{
			Key:         "skip_federation",
			Name:        "Skip Federation",
			Description: "Skip ActivityPub federation setup",
			Enabled:     o.SkipFederation,
			Category:    "Federation",
		},

		// === Scheduled Jobs ===
		{
			Key:         "skip_scheduled_tasks",
			Name:        "Skip Scheduled Tasks",
			Description: "Skip scheduled task seeding",
			Enabled:     o.SkipScheduledTasks,
			Category:    "Jobs",
		},

		{
			Key:         "lean_mcp",
			Name:        "Lean MCP Footprint",
			Description: "Start only ~21 admin-tier MCP containers (federation-test footprint; sets LABORFORGE_ENV=admin_only)",
			Enabled:     o.LeanMCP,
			Category:    "External Integrations",
		},

		// === MCP Compliance ===
		{
			Key:         "skip_mcp_compliance",
			Name:        "Skip MCP Compliance",
			Description: "Skip MCP compliance audit during seed",
			Enabled:     o.SkipMCPCompliance,
			Category:    "Compliance",
		},

		// === Data Preservation ===
		{
			Key:         "preserve_documents",
			Name:        "Preserve Documents",
			Description: "Keep uploaded documents from previous install",
			Enabled:     o.PreserveDocuments,
			Category:    "Data",
		},
		{
			Key:         "preserve_volumes",
			Name:        "Preserve Volumes",
			Description: "Keep all Docker volumes",
			Enabled:     o.PreserveVolumes,
			Category:    "Data",
		},

		// === Verification ===
		{
			Key:         "run_tests",
			Name:        "Run Post-Seed Tests",
			Description: "Execute test suites after seeding",
			Enabled:     o.RunPostSeedTests,
			Category:    "Verification",
		},
		{
			Key:         "tests_blocking",
			Name:        "Tests Blocking",
			Description: "Fail reset if any tests fail",
			Enabled:     o.PostTestsBlocking,
			Category:    "Verification",
		},
		{
			Key:         "run_simulations",
			Name:        "Run Simulations",
			Description: "Execute platform resilience simulations",
			Enabled:     o.RunPostSeedSimulations,
			Category:    "Verification",
		},
		{
			Key:         "simulations_blocking",
			Name:        "Simulations Blocking",
			Description: "Fail reset if critical simulations fail",
			Enabled:     o.SimulationsBlocking,
			Category:    "Verification",
		},
		{
			Key:         "run_agent_exercise_audit",
			Name:        "Run Agent Tool Audit",
			Description: "Exercise seeded agents and audit tool behavior after seed",
			Enabled:     o.RunAgentExerciseAudit,
			Category:    "Verification",
		},
		{
			Key:         "agent_exercise_blocking",
			Name:        "Agent Audit Blocking",
			Description: "Fail reset on deterministic agent audit failures",
			Enabled:     o.AgentExerciseBlocking,
			Category:    "Verification",
		},

		// === Output ===
		{
			Key:         "verbose",
			Name:        "Verbose Output",
			Description: "Show detailed command output",
			Enabled:     o.Verbose,
			Category:    "Output",
		},
	}
}

// ApplyToggle applies a toggle change by key
func (o *ResetOptions) ApplyToggle(key string, enabled bool) {
	switch key {
	// AI Generation
	case "skip_branding":
		o.SkipBranding = enabled
	case "skip_avatars":
		o.SkipAvatars = enabled
	case "skip_thumbnails":
		o.SkipThumbnails = enabled
	case "skip_onboarding":
		o.SkipAgentOnboarding = enabled
	case "enable_agent_creation":
		o.EnableAgentCreation = enabled
	case "enable_ecosystem_creation":
		o.EnableEcosystemCreation = enabled

	// Voice & Audio
	case "skip_voice":
		o.SkipVoice = enabled
	case "skip_video":
		o.SkipVideo = enabled

	// Vision
	case "skip_vision":
		o.SkipVision = enabled

	// Local Models
	case "use_local_models":
		o.UseLocalModels = enabled
	case "use_local_image_engine":
		o.UseLocalImageEngine = enabled

	// External Integrations
	case "seed_openclaw":
		o.SeedOpenClaw = enabled
	case "install_external_deps":
		o.InstallExternalDeps = enabled
	case "skip_browser":
		o.SkipBrowser = enabled
	case "skip_claude_code":
		o.SkipClaudeCode = enabled
	case "skip_external_skills":
		o.SkipExternalSkills = enabled

	// Documents & RAG
	case "skip_documents":
		o.SkipDocuments = enabled
	case "limit_documents":
		o.LimitDocuments = enabled
	case "skip_rag":
		o.SkipRAG = enabled

	// Social & Collaboration
	case "skip_social":
		o.SkipSocial = enabled
	case "skip_reaction_types":
		o.SkipReactionTypes = enabled

	// Federation
	case "skip_federation":
		o.SkipFederation = enabled

	// Scheduled Jobs
	case "skip_scheduled_tasks":
		o.SkipScheduledTasks = enabled

	// MCP Compliance
	case "skip_mcp_compliance":
		o.SkipMCPCompliance = enabled
	case "lean_mcp":
		o.LeanMCP = enabled
		if enabled {
			o.IncludeOnlyMCP = AdminOnlyMCPServices()
		} else {
			o.IncludeOnlyMCP = nil
		}

	// Data Preservation
	case "preserve_documents":
		o.PreserveDocuments = enabled
	case "preserve_volumes":
		o.PreserveVolumes = enabled

	// Verification
	case "run_tests":
		o.RunPostSeedTests = enabled
	case "tests_blocking":
		o.PostTestsBlocking = enabled
	case "run_simulations":
		o.RunPostSeedSimulations = enabled
	case "simulations_blocking":
		o.SimulationsBlocking = enabled
	case "run_agent_exercise_audit":
		o.RunAgentExerciseAudit = enabled
	case "agent_exercise_blocking":
		o.AgentExerciseBlocking = enabled

	// Output
	case "verbose":
		o.Verbose = enabled
	}
	// Mark as custom if any toggle changed from profile defaults
	o.Profile = ProfileCustom
}

// Default Ollama tags the local-models overlay targets when the operator does
// not override them. Keep in lockstep with the DEFAULT_LOCAL_* constants in
// modules/local_models_overlay.py.
const (
	defaultLocalTextModel       = "qwen3:8b" // text_generation (standard tier)
	defaultLocalBackgroundModel = "qwen3:4b" // background_text_generation (economy tier)
	// reasoning (heavy tier) defaults to the STANDARD model: admin's empty-reply
	// bug was a context-budget collapse, not a capability gap, so the heavy tier
	// just needs the bigger num_ctx — which the overlay grants to whatever the
	// reasoning tag resolves to. Defaulting it to qwen3:8b fixes admin on an 8 GB
	// box without the 18 GB qwen3:30b-a3b download/slowness. ≥16 GB operators set
	// LF_LOCAL_MODELS_REASONING_MODEL=qwen3:30b-a3b. Keep in lockstep with
	// DEFAULT_LOCAL_REASONING_MODEL in modules/local_models_overlay.py.
	defaultLocalReasoningModel = "qwen3:8b"
	defaultLocalVisionModel    = "gemma3:4b"
)

// localModelTag resolves a local-model selection: an explicit opts field wins,
// then the matching LF_LOCAL_MODELS_*_MODEL host env var, then `def` ("" means
// "leave unset so the seed-time overlay applies its own default").
func localModelTag(field, envKey, def string) string {
	if m := strings.TrimSpace(field); m != "" {
		return m
	}
	if m := strings.TrimSpace(os.Getenv(envKey)); m != "" {
		return m
	}
	return def
}

// LocalRequiredModels returns the Ollama tags the host pre-flight must find
// before a local-models reset proceeds: always the text model, plus the vision
// model when vision is enabled. Empty selections resolve to the proven
// defaults. Embeddings are intentionally NOT pre-flight-required — minimal
// local stacks skip RAG, and a missing embed model degrades memory rather than
// breaking the seed.
func (o *ResetOptions) LocalRequiredModels() []string {
	text := localModelTag(o.LocalTextModel, "LF_LOCAL_MODELS_TEXT_MODEL", defaultLocalTextModel)
	models := []string{text}
	// Economy/utility tier model (background_text_generation). Required — every
	// local agent uses it for summaries/classification/tool-selection.
	background := localModelTag("", "LF_LOCAL_MODELS_BACKGROUND_MODEL", defaultLocalBackgroundModel)
	if background != text {
		models = append(models, background)
	}
	if !o.SkipVision {
		vision := localModelTag(o.LocalVisionModel, "LF_LOCAL_MODELS_VISION_MODEL", defaultLocalVisionModel)
		if vision != text && vision != background {
			models = append(models, vision)
		}
	}
	// The reasoning tier is intentionally NOT separately required: by default it
	// IS the standard model (already required above), so admin runs out of the
	// box. An operator who overrides it to qwen3:30b-a3b (≥16 GB) pulls that tag
	// explicitly; if they don't, heavy agents fall back to the standard model
	// (assign_agent_local_models) — never a broken seed.
	return models
}

// EnsureLeanMCP applies the MCP allowlist when lean_mcp is enabled.
func (o *ResetOptions) EnsureLeanMCP() {
	if o != nil && o.LeanMCP {
		o.IncludeOnlyMCP = AdminOnlyMCPServices()
	}
}

// GetEnvVars returns environment variables to pass to the seed script
func (o *ResetOptions) GetEnvVars() map[string]string {
	o.EnsureLeanMCP()
	env := make(map[string]string)

	// === AI Generation ===
	if o.SkipBranding {
		env["ENABLE_ECOSYSTEM_BRANDING_SEEDING"] = "false"
	}
	if !o.SkipAvatars {
		env["ENABLE_AGENT_AVATAR_SEEDING"] = "true"
	}
	if o.SkipThumbnails {
		env["SKIP_THUMBNAIL_GENERATION"] = "1"
	}

	// === Voice & Audio ===
	if o.SkipVoice {
		env["SKIP_VOICE_SEEDING"] = "1"
	}
	if o.SkipVideo {
		env["SKIP_VIDEO_CONFIG"] = "1"
	}

	// === Vision ===
	if o.SkipVision {
		env["SKIP_VISION_CAPABILITIES"] = "1"
	}

	// === Local Models (Ollama) ===
	// Seed-time overlay in modules/local_models_overlay.py reads this and
	// rewrites admin's model_config + clears agent-explicit provider/model
	// so the cascade points every agent at the local trio.
	//
	// Also forces SKIP_RAG_TASKS=1: the local overlay drops `embedding`
	// from model_config (no Ollama embedding model produces the required
	// 1536 dims). Without skipping RAG, workers churn on doc-vectorize
	// tasks that have no provider configured and emit error noise.
	if o.UseLocalModels {
		env["LF_LOCAL_MODELS_ENABLED"] = "1"
		env["SKIP_RAG_TASKS"] = "1"
		// Operator-selected Ollama tags (empty = overlay defaults). The
		// seed-time overlay (modules/local_models_overlay.get_local_model_overrides)
		// reads these to point each capability at the chosen tag — no model name
		// is hardcoded in the CLI beyond the proven defaults.
		if m := localModelTag(o.LocalTextModel, "LF_LOCAL_MODELS_TEXT_MODEL", ""); m != "" {
			env["LF_LOCAL_MODELS_TEXT_MODEL"] = m
		}
		if m := localModelTag(o.LocalVisionModel, "LF_LOCAL_MODELS_VISION_MODEL", ""); m != "" {
			env["LF_LOCAL_MODELS_VISION_MODEL"] = m
		}
		if m := localModelTag(o.LocalEmbedModel, "LF_LOCAL_MODELS_EMBED_MODEL", ""); m != "" {
			env["LF_LOCAL_MODELS_EMBED_MODEL"] = m
		}
		// Heavy/reasoning + economy/background tiers. These have no dedicated
		// reset-arg field (the overlay default is the right pick for most boxes),
		// but an operator on ≥16 GB VRAM sets LF_LOCAL_MODELS_REASONING_MODEL
		// (e.g. qwen3:30b-a3b) on the host, and it MUST reach the seed subprocess
		// or the override is silently dropped. Forward the host env when present.
		if m := localModelTag("", "LF_LOCAL_MODELS_REASONING_MODEL", ""); m != "" {
			env["LF_LOCAL_MODELS_REASONING_MODEL"] = m
		}
		if m := localModelTag("", "LF_LOCAL_MODELS_BACKGROUND_MODEL", ""); m != "" {
			env["LF_LOCAL_MODELS_BACKGROUND_MODEL"] = m
		}
	}

	// === Local Image Generation (dev/local only) ===
	// GPU-GATED: the seed overlay routes image_generation to the local
	// OpenAI-compatible engine ONLY when a GPU is present (LF_LOCAL_IMAGE_GPU=1).
	// CPU diffusion can't perform (~4-5 min/image, overruns the engine timeout →
	// generations hang), so on a no-GPU box the capability is dropped rather than
	// pointed at an engine that can't serve it. Forward an explicit model tag only
	// when the operator/profile overrides the default.
	if o.UseLocalImageEngine {
		if localImageGPUAvailable() {
			env["LF_LOCAL_IMAGE_GPU"] = "1"
		}
		if m := localModelTag(o.LocalImageModel, "LF_LOCAL_MODELS_IMAGE_MODEL", ""); m != "" {
			env["LF_LOCAL_MODELS_IMAGE_MODEL"] = m
		}
	}

	// === External Integrations ===
	if !o.SeedOpenClaw {
		env["DISABLE_OPENCLAW_SEEDING"] = "1"
	}
	if o.SkipBrowser {
		env["SKIP_BROWSER_AUTOMATION"] = "1"
	}
	if o.SkipClaudeCode {
		env["SKIP_CLAUDE_CODE"] = "1"
	}
	if o.SkipExternalSkills {
		env["SKIP_EXTERNAL_SKILLS"] = "1"
	}

	// === Documents & RAG ===
	if o.SkipDocuments {
		env["SKIP_DOCUMENT_SEEDING"] = "1"
	}
	if o.LimitDocuments {
		env["LIMIT_DOCUMENT_SEEDING"] = "1"
	}
	if o.SkipRAG {
		env["SKIP_RAG_TASKS"] = "1"
	}

	// === Social & Collaboration ===
	if o.SkipSocial {
		env["SKIP_SOCIAL_FEATURES"] = "1"
	}
	if o.SkipReactionTypes {
		env["SKIP_REACTION_TYPES"] = "1"
	}

	// === Federation ===
	if o.SkipFederation {
		env["SKIP_FEDERATION"] = "1"
	}

	// === Scheduled Jobs ===
	if o.SkipScheduledTasks {
		env["SKIP_SCHEDULED_TASKS"] = "1"
	}

	// === Kick the tires: seed every provider block (incl. placeholders) ===
	// The credential importer (modules/import_api_keys.py::_seed_ok) reads this
	// and writes rows for placeholder-keyed providers too, mirrored inert.
	if o.SeedAllProviders {
		env["SEED_ALL_PROVIDERS"] = "1"
	}

	// === Agent Onboarding ===
	// Consent/onboarding is launch-critical and ALWAYS runs in production. The
	// backend (agent_lifecycle_service._skip_agent_onboarding_for_seed) HARD-gates
	// this to non-prod and IGNORES SKIP_AGENT_ONBOARDING when LABORFORGE_ENV=prod,
	// so exporting it here can never weaken a real production reset. In dev/test it
	// marks seeded agents consent-EXEMPT (+ active) instead of running the
	// LLM-driven onboarding workflow, so a deterministic / no-credit seed completes
	// without the onboarding gate timing out (run_seed.py exit 16).
	if o.SkipAgentOnboarding {
		env["SKIP_AGENT_ONBOARDING"] = "1"
	}

	// === Platform creation gates ===
	if o.EnableAgentCreation {
		env["ENABLE_AGENT_CREATION"] = "1"
	} else {
		env["ENABLE_AGENT_CREATION"] = "0"
	}
	if o.EnableEcosystemCreation {
		env["ENABLE_ECOSYSTEM_CREATION"] = "1"
	} else {
		env["ENABLE_ECOSYSTEM_CREATION"] = "0"
	}

	// === MCP Compliance ===
	if o.SkipMCPCompliance {
		env["MCP_COMPLIANCE_SKIP"] = "1"
	}

	// === Reset-Time Agent/Tool Exercise Audit ===
	if o.RunAgentExerciseAudit {
		env["RESET_AGENT_EXERCISE_ENABLED"] = "1"
	} else {
		env["RESET_AGENT_EXERCISE_ENABLED"] = "0"
	}
	if o.AgentExerciseBlocking {
		env["RESET_AGENT_EXERCISE_STRICT"] = "1"
	} else {
		env["RESET_AGENT_EXERCISE_STRICT"] = "0"
	}

	// === Seeding Strategy ===
	switch o.SeedingStrategy {
	case "minimal":
		env["SEEDING_STRATEGY"] = "minimal"
		env["SEED_PROFILE"] = "oss_minimal"
	case "dev-federated", "dev_federated", "federated":
		// Cheap no-LLM dev body (admin only) + a federated link to prod.
		env["SEEDING_STRATEGY"] = "dev-federated"
		env["SEED_PROFILE"] = "local_dev_federated"
	case "triad-dev", "triad_dev", "triad":
		env["SEEDING_STRATEGY"] = "triad-dev"
		env["SEED_PROFILE"] = "local_triad_dev"
	case "full":
		env["SEEDING_STRATEGY"] = "full"
		env["SEED_PROFILE"] = "local_launch_dev"
	case "development":
		env["SEEDING_STRATEGY"] = "development"
		env["SEED_PROFILE"] = "local_launch_dev"
	default:
		env["SEEDING_STRATEGY"] = "standard"
		env["SEED_PROFILE"] = "local_launch_dev"
	}

	// local_ollama shares the "minimal" strategy (lean container set, no AI-gen,
	// minimal everything-else) but seeds the ACTIVE local contract — oss_minimal's
	// body PLUS recurring self-work jobs + a slowed cadence — so a fully-local
	// stack actually chugs along autonomously instead of idling. SEED_PROFILE is
	// the explicit pin that wins over SEEDING_STRATEGY on both the Python seeder
	// (resolve_active_seed_profile) and the Go contract proof (resolveSeedProfileRaw).
	// Honor o.Archetype as well as o.Profile: ApplyToggle clobbers o.Profile to
	// ProfileCustom on ANY modifier, but leaves the immutable o.Archetype intact
	// (it's the orthogonal identity axis). Keying only on o.Profile meant that
	// picking local_ollama and toggling anything (e.g. the DEFAULT local_inference
	// modifier) silently dropped this pin and downgraded the seed to oss_minimal.
	// The preview paths (seed_inventory.go, reset_preview.go) already match on
	// Archetype — align the execution env so preview and reality agree.
	if o.Profile == ArchetypeLocalOllama || o.Archetype == string(ArchetypeLocalOllama) {
		env["SEED_PROFILE"] = "local_active"
	}

	// solo_agent shares the "minimal" strategy (lean container set, no AI-gen)
	// but seeds the solo_agent contract — the admin ecosystem with a single
	// admin agent plus the instinct reflex layer (agents.allow_slugs in the
	// contract drives agent selection). Pin it explicitly over the "minimal"
	// strategy's oss_minimal default. Match on Archetype too so "solo + any
	// modifier" (the single most common one-click for this persona) still seeds
	// ONE agent instead of the full ~25-agent roster — see the local_ollama note.
	if o.Profile == ArchetypeSoloAgent || o.Archetype == string(ArchetypeSoloAgent) {
		env["SEED_PROFILE"] = "solo_agent"
	}

	// === Install posture (who the install is for) ===
	// Emit for any explicit choice so the seeded marker is explicit in the
	// audit (solo/team/community). solo is behaviorally the baseline (seeds
	// everything incl. maintainer content, humans included); team/community
	// additionally skip non-admin human seeding and open registration/creation.
	// Unset (e.g. the plain `lf reset` CLI path) stays the implicit solo
	// baseline with no marker.
	if p := strings.TrimSpace(strings.ToLower(o.InstallPosture)); p == "solo" || p == "team" || p == "community" || p == "autonomous" {
		env["LF_INSTALL_POSTURE"] = p
	}

	// === Deployment Archetype Agent Filtering ===
	if len(o.AgentSlugs) > 0 {
		env["SEED_AGENT_SLUGS"] = strings.Join(o.AgentSlugs, ",")
	}
	if len(o.AgentTags) > 0 {
		env["SEED_AGENT_TAGS"] = strings.Join(o.AgentTags, ",")
	}
	if len(o.Capabilities) > 0 {
		env["SEED_CAPABILITIES"] = strings.Join(o.Capabilities, ",")
	}

	// === Operator-Selected Ecosystem Subset ===
	// When the launcher (or the reset `ecosystems` arg) selects a subset of
	// ecosystems, pass it to the seeder. The Python side uses this as the
	// top-priority ecosystem filter (get_seed_ecosystem_filter) AND scopes the
	// launch integrity gates to it (_effective_ecosystem_scope), so a subset
	// seed doesn't fail the proof-matrix gate with exit 15. Empty = the active
	// profile's declared ecosystems (unchanged full-seed behavior). Emitted
	// BEFORE the liminal gate below so the resolved set is consistent.
	if len(o.EcosystemSlugs) > 0 {
		env["SEED_ECOSYSTEM_SLUGS"] = strings.Join(o.EcosystemSlugs, ",")
	}

	// === Tenant-Gated External Integrations ===
	// `liminal-game` (the MCP server backing the `liminal-mcp` container) is
	// owned by the `polygone` tenant ecosystem — see
	// imports/packages/mcp_servers/liminal-game/manifest.json
	// (target_ecosystems = ["polygone", "admin"]). When polygone is not in
	// the active seed profile we both (a) skip starting the container
	// (shouldIncludeMCPServer in mcp_profiles.go) AND (b) skip seeding the
	// MCPServerInstance row, so the operator doesn't see a permanently-
	// degraded entry pointing at a container that will never start.
	//
	// The Python side reads SKIP_LIMINAL_GAMING via _SKIP_ENV_VAR_TO_SERVERS
	// in modules/mcp_environment_profiles.py.
	//
	// We set SEED_PROFILE above this block, so the call sees the right
	// resolved profile via env. Pass nil opts so the resolver uses the
	// already-emitted SEED_PROFILE — keeps this resilient to future
	// strategy strings without re-deriving the mapping.
	if !IsEcosystemSeeded(o, "polygone", true) {
		env["SKIP_LIMINAL_GAMING"] = "1"
	}

	return env
}

// PrintSummary displays the current options configuration
func (o *ResetOptions) PrintSummary() {
	fmt.Printf("\n%s%sReset Configuration:%s\n", output.Bold, output.White, output.Reset)
	fmt.Printf("  %sProfile:%s %s (%s)\n", output.Dim, output.Reset, o.Profile, o.Profile.Describe())

	toggles := o.ToToggleList()

	// Group by category
	categories := make(map[string][]ResetOption)
	for _, t := range toggles {
		categories[t.Category] = append(categories[t.Category], t)
	}

	// Category display order
	categoryOrder := []string{
		"AI Generation",
		"Voice & Audio",
		"Vision",
		"Local Models",
		"External Integrations",
		"Documents & RAG",
		"Social",
		"Federation",
		"Jobs",
		"Compliance",
		"Data",
		"Verification",
		"Output",
	}

	for _, cat := range categoryOrder {
		opts, ok := categories[cat]
		if !ok {
			continue
		}

		fmt.Printf("\n  %s%s:%s\n", output.Cyan, cat, output.Reset)
		for _, opt := range opts {
			icon := output.IconPending
			color := output.Dim
			if opt.Enabled {
				icon = output.IconSuccess
				color = output.Green
			}
			fmt.Printf("    %s%s%s %s\n", color, icon, output.Reset, opt.Name)
		}
	}
	fmt.Println()
}

// Describe returns a short description of the profile
func (p ResetProfile) Describe() string {
	switch p {
	case ProfileMinimal:
		return "Minimal reset (~2 min, core features only)"
	case ProfileQuiet:
		return "Quiet reset (populated + persistent ecosystem; no paid media, onboarding, or scheduled activity)"
	case ProfileDev:
		return "Development reset (~3 min, minimal local + federated to prod)"
	case ProfileTriad:
		return "Triad reset (~10 min, admin+brand+social with reduced launch cadence)"
	case ProfileStandard:
		return "Standard reset (~15 min, full seeding)"
	case ProfileFull:
		return "Full reset (~30 min, with tests & simulations)"
	case ProfileCustom:
		return "Custom configuration"
	case ArchetypeCreativeWorkstation:
		return "Creative Workstation (~10 min, media production)"
	case ArchetypeResearchNode:
		return "Research Node (~8 min, RAG + web search)"
	case ArchetypeLocalOllama:
		return "Local Ollama (~3 min, minimal stack on host Ollama, no cloud credits)"
	case ArchetypeSoloAgent:
		return "Solo Agent (~3 min, admin ecosystem + single admin agent + instinct reflexes)"
	default:
		return "Unknown profile"
	}
}

// ValidProfiles returns all valid profile names (base profiles only)
func ValidProfiles() []ResetProfile {
	return []ResetProfile{ProfileMinimal, ProfileQuiet, ProfileDev, ProfileTriad, ProfileStandard, ProfileFull}
}

// ValidArchetypes returns all valid archetype profile names
func ValidArchetypes() []ResetProfile {
	return []ResetProfile{
		ArchetypeCreativeWorkstation,
		ArchetypeResearchNode,
		ArchetypeLocalOllama,
		ArchetypeSoloAgent,
	}
}

// AllProfiles returns all valid profiles including archetypes
func AllProfiles() []ResetProfile {
	return append(ValidProfiles(), ValidArchetypes()...)
}

// ParseProfile converts a string to a ResetProfile
func ParseProfile(s string) (ResetProfile, error) {
	switch strings.ToLower(s) {
	// Base profiles
	case "minimal", "min":
		return ProfileMinimal, nil
	case "quiet", "stable":
		return ProfileQuiet, nil
	case "dev", "development":
		return ProfileDev, nil
	case "triad", "triad_dev", "triad-dev", "convergence":
		return ProfileTriad, nil
	case "standard", "default", "":
		return ProfileStandard, nil
	case "full", "complete":
		return ProfileFull, nil
	case "custom":
		return ProfileCustom, nil
	case "creative_workstation", "creative", "workstation":
		return ArchetypeCreativeWorkstation, nil
	case "research_node", "research", "researcher":
		return ArchetypeResearchNode, nil
	case "local_ollama", "local-ollama", "ollama":
		return ArchetypeLocalOllama, nil
	case "solo_agent", "solo-agent", "solo", "single_agent":
		return ArchetypeSoloAgent, nil
	default:
		return ProfileStandard, fmt.Errorf("unknown profile: %s (valid: minimal, quiet, dev, triad, standard, full, creative_workstation, research_node, local_ollama, solo_agent)", s)
	}
}

// ResetResult captures all results from a reset operation for review
type ResetResult struct {
	// Run identifier (YYYYMMDD_HHMMSS format)
	RunID string

	// Timing
	StartTime     time.Time
	EndTime       time.Time
	TotalDuration time.Duration

	// Configuration used
	Options *ResetOptions

	// Status
	Success       bool
	TotalWarnings int
	TotalErrors   int
	HealthCheckOK bool

	// Seeded metrics
	Metrics *output.SeedMetrics

	// Post-seed consent convergence outcome. See runConsentConvergence
	// in reset.go and modules/services/consent_convergence_service.py.
	ConsentConvergence *ConsentConvergenceResult

	// Test results (if run)
	TestsRun    int
	TestsPassed int
	TestsFailed int

	// Simulation results (if run)
	SimulationsRun       bool
	SimulationStatus     string // healthy, degraded, critical
	SimulationPassRate   float64
	SimulationCategories map[string]SimulationCategoryResult

	// Step summaries
	Steps []StepResult
}

// SimulationCategoryResult holds results for a single simulation category
type SimulationCategoryResult struct {
	Status    string  // passed, failed, partial
	PassRate  float64 // 0-100
	Scenarios int     // Total scenarios run
	Passed    int     // Scenarios passed
	Failed    int     // Scenarios failed
}

// StepResult captures the result of a single reset step
type StepResult struct {
	Name     string
	Status   string // success, warning, error, skipped
	Message  string
	Duration time.Duration
}

// FormatAsContext formats the reset results as context for an LLM conversation
func (r *ResetResult) FormatAsContext() string {
	var sb strings.Builder

	sb.WriteString("# LaborForge Platform Reset Results\n\n")

	// Overview
	sb.WriteString("## Overview\n")
	if r.Success {
		sb.WriteString("**Status:** ✓ Reset completed successfully\n")
	} else {
		sb.WriteString("**Status:** ✗ Reset completed with errors\n")
	}
	sb.WriteString(fmt.Sprintf("**Duration:** %s\n", r.TotalDuration.Round(time.Second)))
	sb.WriteString(fmt.Sprintf("**Profile:** %s (%s)\n", r.Options.Profile, r.Options.Profile.Describe()))
	sb.WriteString(fmt.Sprintf("**Health Check:** %v\n", r.HealthCheckOK))
	if r.TotalWarnings > 0 {
		sb.WriteString(fmt.Sprintf("**Warnings:** %d\n", r.TotalWarnings))
	}
	if r.TotalErrors > 0 {
		sb.WriteString(fmt.Sprintf("**Errors:** %d\n", r.TotalErrors))
	}
	sb.WriteString("\n")

	// Configuration
	sb.WriteString("## Configuration\n")
	sb.WriteString("\n### AI Generation\n")
	sb.WriteString(fmt.Sprintf("- Skip branding (logos, covers): %v\n", r.Options.SkipBranding))
	sb.WriteString(fmt.Sprintf("- Skip avatars: %v\n", r.Options.SkipAvatars))
	sb.WriteString(fmt.Sprintf("- Skip thumbnails: %v\n", r.Options.SkipThumbnails))

	sb.WriteString("\n### Voice & Vision\n")
	sb.WriteString(fmt.Sprintf("- Skip voice settings: %v\n", r.Options.SkipVoice))
	sb.WriteString(fmt.Sprintf("- Skip video config: %v\n", r.Options.SkipVideo))
	sb.WriteString(fmt.Sprintf("- Skip vision capabilities: %v\n", r.Options.SkipVision))

	sb.WriteString("\n### External Integrations\n")
	sb.WriteString(fmt.Sprintf("- Seed OpenClaw agents: %v\n", r.Options.SeedOpenClaw))
	sb.WriteString(fmt.Sprintf("- Skip browser automation: %v\n", r.Options.SkipBrowser))
	sb.WriteString(fmt.Sprintf("- Skip Claude Code: %v\n", r.Options.SkipClaudeCode))
	sb.WriteString(fmt.Sprintf("- Skip external skills: %v\n", r.Options.SkipExternalSkills))

	sb.WriteString("\n### Documents & Features\n")
	sb.WriteString(fmt.Sprintf("- Skip documents: %v\n", r.Options.SkipDocuments))
	sb.WriteString(fmt.Sprintf("- Limit documents (5 per ecosystem/agent): %v\n", r.Options.LimitDocuments))
	sb.WriteString(fmt.Sprintf("- Skip RAG tasks: %v\n", r.Options.SkipRAG))
	sb.WriteString(fmt.Sprintf("- Skip social features: %v\n", r.Options.SkipSocial))
	sb.WriteString(fmt.Sprintf("- Skip federation: %v\n", r.Options.SkipFederation))

	sb.WriteString("\n### Data & Verification\n")
	sb.WriteString(fmt.Sprintf("- Preserve documents: %v\n", r.Options.PreserveDocuments))
	sb.WriteString(fmt.Sprintf("- Skip MCP compliance audit: %v\n", r.Options.SkipMCPCompliance))
	sb.WriteString(fmt.Sprintf("- Run post-seed tests: %v\n", r.Options.RunPostSeedTests))
	sb.WriteString(fmt.Sprintf("- Run post-seed simulations: %v\n", r.Options.RunPostSeedSimulations))
	sb.WriteString(fmt.Sprintf("- Run reset agent tool audit: %v\n", r.Options.RunAgentExerciseAudit))
	sb.WriteString(fmt.Sprintf("- Reset agent tool audit blocking: %v\n", r.Options.AgentExerciseBlocking))
	sb.WriteString("\n")

	// Seeded data
	if r.Metrics != nil {
		sb.WriteString("## Seeded Data\n")
		sb.WriteString(fmt.Sprintf("- Ecosystems: %d\n", r.Metrics.Ecosystems))
		sb.WriteString(fmt.Sprintf("- Users: %d\n", r.Metrics.Users))
		sb.WriteString(fmt.Sprintf("- Agents: %d\n", r.Metrics.Agents))
		sb.WriteString(fmt.Sprintf("- Content items: %d\n", r.Metrics.Content))
		sb.WriteString(fmt.Sprintf("- Conversations: %d\n", r.Metrics.Conversations))
		sb.WriteString(fmt.Sprintf("- Messages: %d\n", r.Metrics.Messages))
		sb.WriteString(fmt.Sprintf("- Memories: %d\n", r.Metrics.Memories))
		sb.WriteString(fmt.Sprintf("- Tasks: %d\n", r.Metrics.Tasks))
		sb.WriteString(fmt.Sprintf("- MCP Servers: %d\n", r.Metrics.MCPServers))
		sb.WriteString(fmt.Sprintf("- MCP Tools: %d\n", r.Metrics.MCPTools))
		sb.WriteString(fmt.Sprintf("- Workflows: %d\n", r.Metrics.Workflows))
		sb.WriteString(fmt.Sprintf("- Jobs: %d\n", r.Metrics.Jobs))
		sb.WriteString(fmt.Sprintf("- Social Rooms: %d\n", r.Metrics.SocialRooms))
		if r.Metrics.Documents > 0 {
			sb.WriteString(fmt.Sprintf("- Documents: %d\n", r.Metrics.Documents))
		}
		if r.Metrics.RAGTasks > 0 {
			sb.WriteString(fmt.Sprintf("- RAG Tasks Queued: %d\n", r.Metrics.RAGTasks))
		}
		sb.WriteString("\n")
	}

	// Test results
	if r.TestsRun > 0 {
		sb.WriteString("## Test Results\n")
		sb.WriteString(fmt.Sprintf("- Suites run: %d\n", r.TestsRun))
		sb.WriteString(fmt.Sprintf("- Passed: %d\n", r.TestsPassed))
		sb.WriteString(fmt.Sprintf("- Failed: %d\n", r.TestsFailed))
		sb.WriteString("\n")
	}

	// Simulation results
	if r.SimulationsRun {
		sb.WriteString("## Simulation Results\n")
		sb.WriteString(fmt.Sprintf("- Overall Status: %s\n", r.SimulationStatus))
		sb.WriteString(fmt.Sprintf("- Pass Rate: %.1f%%\n", r.SimulationPassRate))
		if len(r.SimulationCategories) > 0 {
			sb.WriteString("- Categories:\n")
			for cat, result := range r.SimulationCategories {
				sb.WriteString(fmt.Sprintf("  - %s: %s (%.1f%%, %d/%d scenarios)\n",
					cat, result.Status, result.PassRate, result.Passed, result.Scenarios))
			}
		}
		sb.WriteString("\n")
	}

	// Step breakdown
	if len(r.Steps) > 0 {
		sb.WriteString("## Step Breakdown\n")
		for _, step := range r.Steps {
			icon := "✓"
			switch step.Status {
			case "warning":
				icon = "⚠"
			case "error":
				icon = "✗"
			case "skipped":
				icon = "○"
			}
			sb.WriteString(fmt.Sprintf("%s %s (%s): %s\n", icon, step.Name, step.Duration.Round(time.Millisecond), step.Message))
		}
		sb.WriteString("\n")
	}

	// Instructions for the assistant
	sb.WriteString("## Instructions\n")
	sb.WriteString("You are reviewing these reset results with the user. Help them understand:\n")
	sb.WriteString("1. Whether the reset was successful and the platform is ready to use\n")
	sb.WriteString("2. Any warnings or errors that may need attention\n")
	sb.WriteString("3. What data was seeded and what to expect\n")
	sb.WriteString("4. Next steps they can take\n")
	sb.WriteString("\nBe concise and helpful. If there are issues, suggest specific actions.\n")

	return sb.String()
}
