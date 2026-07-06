package config

import (
	"encoding/json"
	"os"
	"path/filepath"
	"time"
)

const (
	stateFileName    = "state.json"
	profilesFileName = "profiles.json"
	stateVersion     = "1.0"
)

// LauncherState persists launcher preferences (no secrets)
type LauncherState struct {
	Version        string            `json:"version"`
	LastUpdated    time.Time         `json:"last_updated"`
	ActiveProfile  string            `json:"active_profile"`
	Preferences    map[string]string `json:"preferences"`
	RecentProjects []string          `json:"recent_projects"`
	LastBundle     string            `json:"last_bundle,omitempty"`
	LastTarget     string            `json:"last_target,omitempty"`
}

// DeploymentProfile stores per-deployment settings
type DeploymentProfile struct {
	ID          string    `json:"id"`
	Name        string    `json:"name"`
	Target      string    `json:"target"` // docker, kubernetes, gcp, aws, azure
	Bundle      string    `json:"bundle"`
	GCPProject  string    `json:"gcp_project,omitempty"`
	GCPZone     string    `json:"gcp_zone,omitempty"`
	GCPInstance string    `json:"gcp_instance,omitempty"`
	AWSRegion   string    `json:"aws_region,omitempty"`
	AWSProfile  string    `json:"aws_profile,omitempty"`
	K8sContext  string    `json:"k8s_context,omitempty"`
	K8sNS       string    `json:"k8s_namespace,omitempty"`
	CreatedAt   time.Time `json:"created_at"`
	LastUsed    time.Time `json:"last_used"`

	// === Launcher (`lf launch`) saved configuration ===
	// Populated when an assembled launcher config is saved for one-click replay.
	// All omitempty + additive, so existing profiles.json files load unchanged.
	Environment     string          `json:"environment,omitempty"`      // launcher target: local | gcp
	ResetProfile    string          `json:"reset_profile,omitempty"`    // base reset profile name (display)
	SeedingStrategy string          `json:"seeding_strategy,omitempty"` // resolved seed strategy
	Features        map[string]bool `json:"features,omitempty"`         // reset toggle key -> enabled (full ToToggleList state)
	Ecosystems      []string        `json:"ecosystems,omitempty"`       // selected ecosystem slugs
	ComposeProfiles []string        `json:"compose_profiles,omitempty"` // selected optional service profiles
	Options         map[string]any  `json:"options,omitempty"`          // ResetOptions field overlay (local model tags, etc.)

	// Declared install requirements — capability/provider NAMES the instance
	// needs working keys for, consumed by the key preflight. These carry NO
	// secrets; actual keys are resolved at apply time from env + the gitignored
	// config/api_keys.yaml. Safe to persist and to hand-author for
	// `lf launch --config`.
	Capabilities      []string `json:"capabilities,omitempty"`       // e.g. text, embedding, tts, stt, search
	RequiredProviders []string `json:"required_providers,omitempty"` // providers required by name
	// ProviderStrategy is the install posture: "local-only" (local engines serve
	// what they can; no cloud keys), "single" (one provider — RequiredProviders[0]
	// — serves every capability), or "mixed"/"" (any provider per capability). It
	// shapes what the key preflight checks. See installspec.ProviderStrategy.
	ProviderStrategy string `json:"provider_strategy,omitempty"`
}

// DeploymentProfiles holds all profiles
type DeploymentProfiles struct {
	Version     string                        `json:"version"`
	ActiveID    string                        `json:"active_id"`
	Profiles    map[string]*DeploymentProfile `json:"profiles"`
	LastUpdated time.Time                     `json:"last_updated"`
}

// StateManager handles state persistence
type StateManager struct {
	configDir string
}

// NewStateManager creates a new state manager
func NewStateManager() (*StateManager, error) {
	configDir, err := GetConfigDir()
	if err != nil {
		return nil, err
	}
	return &StateManager{configDir: configDir}, nil
}

// LoadState loads the launcher state
func (m *StateManager) LoadState() (*LauncherState, error) {
	path := filepath.Join(m.configDir, stateFileName)

	data, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			// Return default state
			return &LauncherState{
				Version:        stateVersion,
				LastUpdated:    time.Now(),
				Preferences:    make(map[string]string),
				RecentProjects: []string{},
			}, nil
		}
		return nil, err
	}

	var state LauncherState
	if err := json.Unmarshal(data, &state); err != nil {
		return nil, err
	}

	return &state, nil
}

// SaveState persists the launcher state
func (m *StateManager) SaveState(state *LauncherState) error {
	state.Version = stateVersion
	state.LastUpdated = time.Now()

	data, err := json.MarshalIndent(state, "", "  ")
	if err != nil {
		return err
	}

	path := filepath.Join(m.configDir, stateFileName)
	return os.WriteFile(path, data, 0644)
}

// GetPreference retrieves a preference value
func (m *StateManager) GetPreference(key string, defaultValue string) string {
	state, err := m.LoadState()
	if err != nil {
		return defaultValue
	}

	if val, ok := state.Preferences[key]; ok {
		return val
	}
	return defaultValue
}

// SetPreference sets a preference value
func (m *StateManager) SetPreference(key, value string) error {
	state, err := m.LoadState()
	if err != nil {
		state = &LauncherState{
			Preferences: make(map[string]string),
		}
	}

	if state.Preferences == nil {
		state.Preferences = make(map[string]string)
	}
	state.Preferences[key] = value

	return m.SaveState(state)
}

// AddRecentProject adds a project to recent projects list
func (m *StateManager) AddRecentProject(projectPath string) error {
	state, err := m.LoadState()
	if err != nil {
		state = &LauncherState{
			Preferences:    make(map[string]string),
			RecentProjects: []string{},
		}
	}

	// Remove if already exists
	filtered := []string{}
	for _, p := range state.RecentProjects {
		if p != projectPath {
			filtered = append(filtered, p)
		}
	}

	// Add to front
	state.RecentProjects = append([]string{projectPath}, filtered...)

	// Keep only last 10
	if len(state.RecentProjects) > 10 {
		state.RecentProjects = state.RecentProjects[:10]
	}

	return m.SaveState(state)
}

// LoadProfiles loads deployment profiles
func (m *StateManager) LoadProfiles() (*DeploymentProfiles, error) {
	path := filepath.Join(m.configDir, profilesFileName)

	data, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			// Return default profiles
			return &DeploymentProfiles{
				Version:     stateVersion,
				Profiles:    make(map[string]*DeploymentProfile),
				LastUpdated: time.Now(),
			}, nil
		}
		return nil, err
	}

	var profiles DeploymentProfiles
	if err := json.Unmarshal(data, &profiles); err != nil {
		return nil, err
	}

	return &profiles, nil
}

// SaveProfiles persists deployment profiles
func (m *StateManager) SaveProfiles(profiles *DeploymentProfiles) error {
	profiles.Version = stateVersion
	profiles.LastUpdated = time.Now()

	data, err := json.MarshalIndent(profiles, "", "  ")
	if err != nil {
		return err
	}

	path := filepath.Join(m.configDir, profilesFileName)
	return os.WriteFile(path, data, 0644)
}

// GetActiveProfile returns the active deployment profile
func (m *StateManager) GetActiveProfile() (*DeploymentProfile, error) {
	profiles, err := m.LoadProfiles()
	if err != nil {
		return nil, err
	}

	if profiles.ActiveID == "" {
		return nil, nil
	}

	profile, ok := profiles.Profiles[profiles.ActiveID]
	if !ok {
		return nil, nil
	}

	return profile, nil
}

// SetActiveProfile sets the active deployment profile
func (m *StateManager) SetActiveProfile(profileID string) error {
	profiles, err := m.LoadProfiles()
	if err != nil {
		return err
	}

	profiles.ActiveID = profileID
	return m.SaveProfiles(profiles)
}

// UpsertProfile creates or updates a deployment profile
func (m *StateManager) UpsertProfile(profile *DeploymentProfile, makeActive bool) error {
	profiles, err := m.LoadProfiles()
	if err != nil {
		profiles = &DeploymentProfiles{
			Profiles: make(map[string]*DeploymentProfile),
		}
	}

	if profiles.Profiles == nil {
		profiles.Profiles = make(map[string]*DeploymentProfile)
	}

	// Update timestamps
	if _, exists := profiles.Profiles[profile.ID]; !exists {
		profile.CreatedAt = time.Now()
	}
	profile.LastUsed = time.Now()

	profiles.Profiles[profile.ID] = profile

	if makeActive {
		profiles.ActiveID = profile.ID
	}

	return m.SaveProfiles(profiles)
}

// DeleteProfile removes a deployment profile
func (m *StateManager) DeleteProfile(profileID string) error {
	profiles, err := m.LoadProfiles()
	if err != nil {
		return err
	}

	delete(profiles.Profiles, profileID)

	if profiles.ActiveID == profileID {
		profiles.ActiveID = ""
	}

	return m.SaveProfiles(profiles)
}

// ListProfiles returns all deployment profiles
func (m *StateManager) ListProfiles() ([]*DeploymentProfile, error) {
	profiles, err := m.LoadProfiles()
	if err != nil {
		return nil, err
	}

	result := make([]*DeploymentProfile, 0, len(profiles.Profiles))
	for _, profile := range profiles.Profiles {
		result = append(result, profile)
	}

	return result, nil
}
