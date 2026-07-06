package lifecycle

import (
	"fmt"
	"strings"
)

// ResetPreview is a heuristic impact summary for the desktop Setup confirm step.
// Grades and inventory are estimates from profile + toggle state — not guarantees.
type ResetPreview struct {
	DurationMinutesEst int            `json:"duration_minutes_est"`
	DurationLabel      string         `json:"duration_label"`
	ProviderSummary    string         `json:"provider_summary"`
	AutonomySummary    string         `json:"autonomy_summary"`
	ConcurrencySummary string         `json:"concurrency_summary"`
	Grades             []PreviewGrade `json:"grades"`
	Inventory          []PreviewCount `json:"inventory"`
	Notes              []string       `json:"notes"`
}

// PreviewGrade is one scored dimension (1=worst, 5=best for local-laptop goals).
type PreviewGrade struct {
	Key    string `json:"key"`
	Label  string `json:"label"`
	Score  int    `json:"score"`
	Letter string `json:"letter"`
	Detail string `json:"detail"`
}

// PreviewCount is an estimated post-seed inventory row.
type PreviewCount struct {
	Key   string `json:"key"`
	Label string `json:"label"`
	Est   int    `json:"est"`
	Hint  string `json:"hint,omitempty"`
}

// ComputeResetPreview derives grades + inventory from the resolved reset options.
func ComputeResetPreview(opts *ResetOptions) ResetPreview {
	if opts == nil {
		opts = MinimalProfile()
	}
	dur := estimateResetDurationMinutes(opts)
	inv := estimateResetInventory(opts)
	notes := previewNotes(opts)

	return ResetPreview{
		DurationMinutesEst: dur,
		DurationLabel:      formatDurationEst(dur),
		ProviderSummary:    previewProviderSummary(opts),
		AutonomySummary:    previewAutonomySummary(opts),
		ConcurrencySummary: previewConcurrencySummary(opts),
		Grades:             previewGrades(opts),
		Inventory:          inv,
		Notes:              notes,
	}
}

func previewGrades(opts *ResetOptions) []PreviewGrade {
	return []PreviewGrade{
		previewGrade("cost", "Cost", scoreCost(opts),
			costDetail(opts)),
		previewGrade("latency", "Latency", scoreLatency(opts),
			latencyDetail(opts)),
		previewGrade("performance", "GPU load", scorePerformance(opts),
			performanceDetail(opts)),
		previewGrade("concurrency", "Background work", scoreConcurrency(opts),
			concurrencyDetail(opts)),
		previewGrade("autonomy", "Autonomy", scoreAutonomy(opts),
			autonomyGradeDetail(opts)),
		previewGrade("richness", "Seed richness", scoreRichness(opts),
			richnessDetail(opts)),
	}
}

func previewGrade(key, label string, score int, detail string) PreviewGrade {
	if score < 1 {
		score = 1
	}
	if score > 5 {
		score = 5
	}
	letters := []string{"F", "D", "C", "B", "A"}
	return PreviewGrade{
		Key: key, Label: label, Score: score,
		Letter: letters[score-1], Detail: detail,
	}
}

// cloudImageSpend is true when the seed generates branding/avatar/thumbnail
// images but has no local image engine — the one way a local-models config
// still incurs cloud spend (text/embed/reasoning are all on host Ollama).
func cloudImageSpend(opts *ResetOptions) bool {
	return (!opts.SkipBranding || !opts.SkipAvatars || !opts.SkipThumbnails) && !opts.UseLocalImageEngine
}

func scoreCost(opts *ResetOptions) int {
	if opts.UseLocalModels {
		// Local text/embed/reasoning all run on host Ollama → ~$0. The only
		// seed-time cloud cost is image generation for branding/avatars when no
		// local image engine is enabled. Onboarding/audit LLM passes run on the
		// local models too, so they cost nothing here (they hit Latency instead).
		if cloudImageSpend(opts) {
			return 3 // cloud image gen only
		}
		return 5 // fully local, $0
	}
	// Cloud models: every LLM call is billed, so heavier seed work = more spend.
	score := 2
	if opts.RunAgentExerciseAudit {
		score -= 1
	}
	if !opts.SkipAgentOnboarding {
		score -= 1
	}
	if opts.SkipScheduledTasks {
		score += 1 // no ambient runtime spend after seed
	}
	return score
}

func costDetail(opts *ResetOptions) string {
	if opts.UseLocalModels {
		if cloudImageSpend(opts) {
			return "Text/embed/reasoning $0 on host Ollama; branding/avatar images route to cloud — enable local images or skip them for full $0"
		}
		return "$0 cloud credits at seed — host Ollama + optional local image gen"
	}
	if opts.RunAgentExerciseAudit {
		return "Cloud API spend — every LLM call billed; the exercise audit adds seed-time calls"
	}
	return "Cloud API spend — needs provider keys; each call is billed"
}

func scoreLatency(opts *ResetOptions) int {
	// Per-turn response time during USE — a RUNTIME property, not seed wall-clock.
	// Seed-only work (agent-exercise audit, onboarding pass, post-seed tests)
	// used to be penalized here, which bottomed local configs out at F even
	// though none of it affects how fast a chat turn responds afterward. Those
	// belong to Cost / the time estimate, not runtime latency.
	if !opts.UseLocalModels {
		score := 4 // cloud GPUs are fast; only a small network round-trip
		if opts.SkipScheduledTasks {
			score++ // less background queue contention during chat
		}
		return score
	}
	score := 3 // no network hop, but laptop tok/s is usually below cloud APIs
	if opts.UseLocalImageEngine {
		score-- // image gen contends for the same GPU/VRAM as text/embed
	}
	if opts.SkipScheduledTasks {
		score++ // idle background queue → the GPU is free for interactive turns
	}
	return score
}

func latencyDetail(opts *ResetOptions) string {
	if opts.UseLocalModels {
		if opts.UseLocalImageEngine {
			return "No network hop; laptop GPU tok/s is below cloud, and local image gen shares the GPU"
		}
		return "No network hop, but laptop GPU tok/s is usually slower than cloud APIs"
	}
	return "Cloud inference is fast; each call adds a network round-trip"
}

func scorePerformance(opts *ResetOptions) int {
	score := 3
	if opts.UseLocalModels {
		score = 3 // VRAM-bound on laptop
	}
	if opts.UseLocalImageEngine {
		score -= 1
	}
	if !opts.SkipVideo {
		score -= 1
	}
	if opts.LeanMCP {
		score += 1
	}
	return score
}

func performanceDetail(opts *ResetOptions) string {
	if opts.UseLocalImageEngine {
		return "LocalAI image gen uses GPU; text/embed on Ollama share VRAM"
	}
	if opts.UseLocalModels {
		return "Single-GPU Ollama stack; conservative LLM concurrency"
	}
	return "Cloud offload; local CPU for workers/MCP only"
}

func scoreConcurrency(opts *ResetOptions) int {
	if opts.SkipScheduledTasks {
		return 1
	}
	score := 3
	if opts.SeedingStrategy == "full" || opts.SeedingStrategy == "standard" {
		score = 4
	}
	if opts.Profile == ProfileTriad {
		score = 3
	}
	return score
}

func concurrencyDetail(opts *ResetOptions) string {
	if opts.SkipScheduledTasks {
		return "No seeded cadence — stack idles until you engage"
	}
	return "Celery beat + job installs drive recurring agent work"
}

func scoreAutonomy(opts *ResetOptions) int {
	if opts.SkipScheduledTasks {
		return 2
	}
	if opts.SkipAgentOnboarding {
		return 3
	}
	return 4
}

func autonomyGradeDetail(opts *ResetOptions) string {
	if opts.SkipScheduledTasks {
		return "Operator-paused posture after seed (SKIP_SCHEDULED_TASKS)"
	}
	if opts.SkipAgentOnboarding {
		return "Agents consent-exempt; no onboarding LLM pass"
	}
	return "Onboarding + scheduled autonomy moments enabled"
}

func scoreRichness(opts *ResetOptions) int {
	score := 2
	if !opts.SkipDocuments {
		score++
	}
	if !opts.SkipSocial {
		score++
	}
	if !opts.SkipRAG {
		score++
	}
	if opts.SeedingStrategy == "standard" || opts.SeedingStrategy == "full" {
		score++
	}
	if opts.Profile == ProfileMinimal || opts.Profile == ArchetypeLocalOllama {
		score = 2
		if !opts.SkipBranding && opts.UseLocalImageEngine {
			score = 3
		}
	}
	return score
}

func richnessDetail(opts *ResetOptions) string {
	parts := []string{}
	if !opts.SkipDocuments {
		if opts.LimitDocuments {
			parts = append(parts, "limited docs")
		} else {
			parts = append(parts, "full documents")
		}
	}
	if !opts.SkipSocial {
		parts = append(parts, "social rooms")
	}
	if !opts.SkipRAG {
		parts = append(parts, "RAG queue")
	}
	if len(parts) == 0 {
		return "Lean substrate — chat + agents, minimal content"
	}
	return strings.Join(parts, ", ")
}

func previewProviderSummary(opts *ResetOptions) string {
	if opts.UseLocalModels {
		return "Local-only (Ollama text/embed, optional LocalAI images)"
	}
	return "Cloud providers (OpenRouter/Gemini/etc. — API keys required)"
}

func previewAutonomySummary(opts *ResetOptions) string {
	if opts.SkipScheduledTasks {
		return "Paused after seed — resume in Lifecycle when ready"
	}
	if opts.SkipAgentOnboarding {
		return "Scheduled work enabled; agents skip onboarding LLM"
	}
	return "Scheduled work + agent onboarding at seed"
}

func previewConcurrencySummary(opts *ResetOptions) string {
	if opts.SkipScheduledTasks {
		return "conservative — no ambient task cadence"
	}
	switch opts.SeedingStrategy {
	case "minimal":
		return "conservative — lean job fleet"
	case "triad-dev":
		return "balanced — triad cadence multiplier"
	case "full", "standard":
		return "balanced — full scheduled-task surface"
	default:
		return "balanced"
	}
}

func estimateResetDurationMinutes(opts *ResetOptions) int {
	base := 12
	switch opts.Profile {
	case ProfileMinimal, ArchetypeLocalOllama:
		base = 10
	case ArchetypeSoloAgent:
		base = 5
	case ProfileQuiet:
		base = 12
	case ProfileDev:
		base = 6
	case ProfileTriad, ArchetypeResearchNode, ArchetypeCreativeWorkstation:
		base = 12
	case ProfileStandard:
		base = 16
	case ProfileFull:
		base = 28
	}
	if opts.RunPostSeedTests {
		base += 5
	}
	if opts.RunPostSeedSimulations {
		base += 8
	}
	if opts.RunAgentExerciseAudit {
		base += 4
	}
	if !opts.SkipBranding && !opts.UseLocalImageEngine {
		base += 2
	}
	if !opts.SkipAvatars && !opts.UseLocalImageEngine {
		base += 2
	}
	if len(opts.ComposeProfiles) > 2 {
		base += 2
	}
	if base < 3 {
		base = 3
	}
	return base
}

func formatDurationEst(min int) string {
	if min < 90 {
		return fmt.Sprintf("~%d min", min)
	}
	return fmt.Sprintf("~%.1f hr", float64(min)/60.0)
}

func estimateResetInventory(opts *ResetOptions) []PreviewCount {
	if inv := ComputeSeedInventory(opts); inv.Reachable && inv.Summary.EcosystemsIncluded > 0 {
		return inventoryFromSeedScope(inv, opts)
	}
	return estimateResetInventoryHeuristic(opts)
}

func inventoryFromSeedScope(inv SeedInventory, opts *ResetOptions) []PreviewCount {
	scheduled := 0
	content := 0
	documents := 0
	rooms := 0
	mcp := 40

	if opts != nil && opts.LeanMCP {
		mcp = 32
	}
	if opts != nil && !opts.SkipScheduledTasks {
		scheduled = 38
		if opts.SeedingStrategy == "standard" || opts.SeedingStrategy == "full" {
			scheduled = 65
		}
		if opts.Profile == ProfileTriad {
			scheduled = 48
		}
	}
	if opts != nil && !opts.SkipDocuments {
		if opts.LimitDocuments {
			documents = 5
			content = 2
		} else {
			documents = 25
			content = 12
		}
	}
	if opts != nil && !opts.SkipSocial {
		rooms = 2
		if opts.Profile == ProfileTriad {
			rooms = 4
		}
	}

	workflows := 55
	jobs := 113

	return []PreviewCount{
		{Key: "ecosystems", Label: "Ecosystems", Est: inv.Summary.EcosystemsIncluded},
		{Key: "agents", Label: "Agents", Est: inv.Summary.AgentsIncluded},
		{Key: "instincts", Label: "Instincts", Est: inv.Summary.InstinctsIncluded},
		{Key: "mcp_servers", Label: "MCP servers", Est: mcp},
		{Key: "workflows", Label: "Workflows", Est: workflows},
		{Key: "jobs", Label: "Jobs", Est: jobs},
		{Key: "scheduled_tasks", Label: "Scheduled tasks", Est: scheduled,
			Hint: scheduledHint(opts)},
		{Key: "content", Label: "Content items", Est: content},
		{Key: "documents", Label: "Documents", Est: documents},
		{Key: "social_rooms", Label: "Social rooms", Est: rooms},
	}
}

func estimateResetInventoryHeuristic(opts *ResetOptions) []PreviewCount {
	agents := 26
	instincts := 0
	ecosystems := 1
	scheduled := 0
	content := 0
	documents := 0
	rooms := 0
	mcp := 40

	if opts.Profile == ArchetypeSoloAgent || opts.Archetype == "solo_agent" {
		agents = 1
		instincts = 10
	}
	switch opts.Profile {
	case ProfileTriad:
		ecosystems = 3
		agents = 30
		mcp = 42
	case ProfileStandard, ProfileFull:
		agents = 28
		mcp = 45
	}

	if opts.LeanMCP {
		mcp = 32
	}
	if !opts.SkipScheduledTasks {
		scheduled = 38
		if opts.SeedingStrategy == "standard" || opts.SeedingStrategy == "full" {
			scheduled = 65
		}
		if opts.Profile == ProfileTriad {
			scheduled = 48
		}
	}
	if !opts.SkipDocuments {
		if opts.LimitDocuments {
			documents = 5
			content = 2
		} else {
			documents = 25
			content = 12
		}
	}
	if !opts.SkipSocial {
		rooms = 2
		if opts.Profile == ProfileTriad {
			rooms = 4
		}
	}

	workflows := 55
	jobs := 113
	if opts.SeedingStrategy == "minimal" {
		workflows = 55
		jobs = 113
	}

	return []PreviewCount{
		{Key: "ecosystems", Label: "Ecosystems", Est: ecosystems},
		{Key: "agents", Label: "Agents", Est: agents},
		{Key: "instincts", Label: "Instincts", Est: instincts},
		{Key: "mcp_servers", Label: "MCP servers", Est: mcp},
		{Key: "workflows", Label: "Workflows", Est: workflows},
		{Key: "jobs", Label: "Jobs", Est: jobs},
		{Key: "scheduled_tasks", Label: "Scheduled tasks", Est: scheduled,
			Hint: scheduledHint(opts)},
		{Key: "content", Label: "Content items", Est: content},
		{Key: "documents", Label: "Documents", Est: documents},
		{Key: "social_rooms", Label: "Social rooms", Est: rooms},
	}
}

func scheduledHint(opts *ResetOptions) string {
	if opts.SkipScheduledTasks {
		return "none — autonomy paused at seed"
	}
	return "recurring + one-shot pipeline"
}

func previewNotes(opts *ResetOptions) []string {
	var notes []string
	if !opts.UseLocalModels {
		notes = append(notes, "Cloud provider routes need funded API keys for embeddings and chat.")
	}
	if opts.UseLocalModels {
		notes = append(notes, OllamaConcurrencyWarning())
	}
	if opts.SkipScheduledTasks {
		notes = append(notes, "Resume autonomy in Lifecycle → Resume when you want background agent work.")
	}
	if opts.RunAgentExerciseAudit {
		notes = append(notes, "Agent exercise audit runs one LLM turn per agent after seed.")
	}
	return notes
}

// HydrateResetOptions builds resolved ResetOptions from a profile + UI toggle state.
func HydrateResetOptions(profile string, features map[string]bool, services []string, seeding string) (*ResetOptions, error) {
	p, err := ParseProfile(profile)
	if err != nil {
		return nil, err
	}
	opts := GetProfileOptions(p)
	if features != nil {
		for k, v := range features {
			opts.ApplyToggle(k, v)
		}
	}
	if seeding != "" {
		opts.SeedingStrategy = seeding
	}
	if len(services) > 0 {
		opts.ComposeProfiles = append([]string(nil), services...)
	}
	return opts, nil
}
