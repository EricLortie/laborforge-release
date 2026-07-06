package lifecycle

// Optional Docker Compose services the launcher can bring up. This is a curated
// mirror of the optional `profiles:` blocks in docker/docker-compose*.yml, kept
// in the CLI (like coreServices and AdminOnlyMCPServices) so the launcher's
// "Services" screen and the bring-up path share one source of truth.
//
// Deliberately NOT in this list:
//   - gaming / liminal-mcp: tenant-gated by selecting the `polygone` ecosystem
//     (MCPServersToStart + the SKIP_LIMINAL_GAMING gate already control it).
//     A manual toggle here would double-control the same container.
//   - vector-DB choice (vdb_chroma/qdrant/milvus): switching the active store
//     also needs the VECTOR_DB_DEFAULT_PROVIDER runtime coupling, so it's
//     deferred to a follow-up rather than shipping a container toggle that
//     doesn't actually repoint the provider.

// DeployableService describes one optional compose service group.
type DeployableService struct {
	Key            string   // stable key (== ComposeProfile) stored in ResetOptions.ComposeProfiles
	Name           string   // display name for the picker
	Description    string   // one-line picker description
	ComposeProfile string   // the compose `profiles:` value to activate
	Services       []string // compose service names to start when selected
	DefaultOn      bool     // pre-checked in the launcher
}

// voiceServices are started as part of the core bring-up (they have no compose
// profile in the dev file and are historically always-on), so the optional
// bring-up step skips them to avoid a redundant second `up`.
var voiceServices = []string{"voice", "livekit", "livekit-agents"}

// DeployableServices returns the curated optional-service catalog, in display
// order. Adding an entry here automatically surfaces it in the launcher.
func DeployableServices() []DeployableService {
	return []DeployableService{
		{
			Key:            "voice",
			Name:           "Voice (STT/TTS + LiveKit)",
			Description:    "Realtime voice sidecar plus the LiveKit media server and agents",
			ComposeProfile: "voice",
			Services:       voiceServices,
			DefaultOn:      false,
		},
		{
			Key:            "storage",
			Name:           "Object Storage (MinIO)",
			Description:    "S3-compatible object storage for uploads (local dev)",
			ComposeProfile: "storage",
			Services:       []string{"minio"},
		},
		{
			Key:            "ops_ui",
			Name:           "Ops UI (Flower)",
			Description:    "Celery task-queue monitoring dashboard",
			ComposeProfile: "ops_ui",
			Services:       []string{"flower"},
		},
		{
			Key:            "video-production",
			Name:           "Video Production (OBS proxy)",
			Description:    "OBS Studio bridge for video capture and streaming",
			ComposeProfile: "video-production",
			Services:       []string{"obs-proxy"},
		},
		{
			Key:            "openclaw",
			Name:           "OpenClaw (external agents)",
			Description:    "OpenClaw runtime and openseed gateway for external agents",
			ComposeProfile: "openclaw",
			Services:       []string{"openclaw", "openseed-gateway"},
		},
	}
}

// deployableServiceByProfile indexes the catalog by compose-profile name.
func deployableServiceByProfile() map[string]DeployableService {
	out := make(map[string]DeployableService)
	for _, svc := range DeployableServices() {
		out[svc.ComposeProfile] = svc
	}
	return out
}

// ServicesForProfiles returns the distinct compose service names to bring up for
// the given selected profile names, preserving first-seen order. Unknown
// profiles are ignored (they may be activated via COMPOSE_PROFILES alone).
func ServicesForProfiles(profiles []string) []string {
	byProfile := deployableServiceByProfile()
	seen := make(map[string]struct{})
	out := make([]string, 0)
	for _, p := range profiles {
		svc, ok := byProfile[p]
		if !ok {
			continue
		}
		for _, name := range svc.Services {
			if _, dup := seen[name]; dup {
				continue
			}
			seen[name] = struct{}{}
			out = append(out, name)
		}
	}
	return out
}

// composeProfilesConfigured reports whether the operator explicitly chose an
// optional-service set (non-empty ComposeProfiles). When false, the bring-up
// keeps its legacy behavior (voice/livekit always on, no extra profiles).
func composeProfilesConfigured(opts *ResetOptions) bool {
	return opts != nil && len(opts.ComposeProfiles) > 0
}

// wantsComposeProfile reports whether a specific profile is in the operator's
// selection. Only meaningful when composeProfilesConfigured(opts) is true.
func wantsComposeProfile(opts *ResetOptions, profile string) bool {
	if opts == nil {
		return false
	}
	for _, p := range opts.ComposeProfiles {
		if p == profile {
			return true
		}
	}
	return false
}

// voiceEnabled reports whether the voice/livekit core services should start.
// Legacy (unconfigured) resets keep them on; a configured launcher selection
// starts them only when "voice" was chosen.
func voiceEnabled(opts *ResetOptions) bool {
	if !composeProfilesConfigured(opts) {
		return true
	}
	return wantsComposeProfile(opts, "voice")
}

// optionalServicesToStart returns the non-core optional service names to bring
// up for the operator's selection (voice services are excluded because the core
// bring-up already starts them when voiceEnabled is true).
func optionalServicesToStart(opts *ResetOptions) []string {
	if !composeProfilesConfigured(opts) {
		return nil
	}
	voice := make(map[string]struct{}, len(voiceServices))
	for _, s := range voiceServices {
		voice[s] = struct{}{}
	}
	out := make([]string, 0)
	for _, name := range ServicesForProfiles(opts.ComposeProfiles) {
		if _, isVoice := voice[name]; isVoice {
			continue
		}
		out = append(out, name)
	}
	return out
}
