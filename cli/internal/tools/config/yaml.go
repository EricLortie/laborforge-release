package config

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"gopkg.in/yaml.v3"
)

const (
	defaultConfigPath = "config/api_keys.yaml"
	placeholderValue  = "placeholder"
)

// RawConfig is used for flexible YAML parsing since the file has
// providers at the top level mixed with special keys
type RawConfig map[string]any

// toMap converts various map types to map[string]any
func toMap(v any) map[string]any {
	switch m := v.(type) {
	case map[string]any:
		return m
	case RawConfig:
		return map[string]any(m)
	default:
		return nil
	}
}

// FindConfigPath locates the api_keys.yaml file
func FindConfigPath() (string, error) {
	// Try current directory first
	if _, err := os.Stat(defaultConfigPath); err == nil {
		return defaultConfigPath, nil
	}

	// Try parent directories (up to 5 levels to handle nested cli directories)
	cwd, err := os.Getwd()
	if err != nil {
		return "", fmt.Errorf("failed to get working directory: %w", err)
	}

	// Start from current working directory and go up
	dir := cwd
	for i := 0; i < 5; i++ {
		testPath := filepath.Join(dir, defaultConfigPath)
		if _, err := os.Stat(testPath); err == nil {
			return testPath, nil
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break // Reached root
		}
		dir = parent
	}

	return "", fmt.Errorf("api_keys.yaml not found (searched from %s)", cwd)
}

// LoadAPIKeysConfig loads and parses the api_keys.yaml file
func LoadAPIKeysConfig(path string) (*APIKeysConfig, error) {
	if path == "" {
		var err error
		path, err = FindConfigPath()
		if err != nil {
			return nil, err
		}
	}

	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("failed to read config file: %w", err)
	}

	// First parse as raw map to handle mixed top-level keys
	var raw RawConfig
	if err := yaml.Unmarshal(data, &raw); err != nil {
		return nil, fmt.Errorf("failed to parse config file: %w", err)
	}

	config := &APIKeysConfig{
		Providers:  make(map[string]ProviderConfig),
		Ecosystems: make(map[string]EcosystemAPIConfig),
	}

	// Extract special keys
	if sp := toMap(raw["seed_policy"]); sp != nil {
		if replicate, ok := sp["replicate_admin_keys_to_all_ecosystems"].(bool); ok {
			config.SeedPolicy.ReplicateAdminKeysToAllEcosystems = replicate
		}
	}

	if eco := toMap(raw["ecosystems"]); eco != nil {
		for ecoName, ecoData := range eco {
			if ecoMap := toMap(ecoData); ecoMap != nil {
				ecoConfig := EcosystemAPIConfig{
					Providers: make(map[string]ProviderConfig),
				}
				if providers := toMap(ecoMap["providers"]); providers != nil {
					for provName, provData := range providers {
						if provMap := toMap(provData); provMap != nil {
							ecoConfig.Providers[provName] = parseProviderConfig(provMap)
						}
					}
				}
				config.Ecosystems[ecoName] = ecoConfig
			}
		}
	}

	// Everything else is a provider config
	for key, value := range raw {
		if key == "seed_policy" || key == "ecosystems" {
			continue
		}

		// Handle both map[string]any and RawConfig (which is a named type alias)
		var provMap map[string]any
		switch v := value.(type) {
		case map[string]any:
			provMap = v
		case RawConfig:
			provMap = map[string]any(v)
		default:
			continue
		}

		if provMap != nil {
			config.Providers[key] = parseProviderConfig(provMap)
		}
	}

	return config, nil
}

// parseProviderConfig converts a raw map to ProviderConfig
func parseProviderConfig(m map[string]any) ProviderConfig {
	pc := ProviderConfig{}

	if v, ok := m["api_key"].(string); ok {
		pc.APIKey = v
	}
	if v, ok := m["base_url"].(string); ok {
		pc.BaseURL = v
	}
	if v, ok := m["model"].(string); ok {
		pc.Model = v
	}
	if v, ok := m["organization"].(string); ok {
		pc.Organization = v
	}
	if v, ok := m["project_id"].(string); ok {
		pc.ProjectID = v
	}
	if v, ok := m["server_url"].(string); ok {
		pc.ServerURL = v
	}
	if v, ok := m["external_url"].(string); ok {
		pc.ExternalURL = v
	}
	if v, ok := m["api_secret"].(string); ok {
		pc.APISecret = v
	}
	if v, ok := m["webhook_token"].(string); ok {
		pc.WebhookToken = v
	}
	if v, ok := m["defaults"].(map[string]any); ok {
		pc.Defaults = v
	}

	return pc
}

// SaveAPIKeysConfig saves the configuration back to the YAML file
func SaveAPIKeysConfig(config *APIKeysConfig, path string) error {
	if path == "" {
		var err error
		path, err = FindConfigPath()
		if err != nil {
			return err
		}
	}

	// Build raw map for proper output format
	raw := make(map[string]any)

	// Add seed policy
	raw["seed_policy"] = map[string]any{
		"replicate_admin_keys_to_all_ecosystems": config.SeedPolicy.ReplicateAdminKeysToAllEcosystems,
	}

	// Add providers at top level
	for name, prov := range config.Providers {
		provMap := make(map[string]any)
		if prov.APIKey != "" {
			provMap["api_key"] = prov.APIKey
		}
		if prov.BaseURL != "" {
			provMap["base_url"] = prov.BaseURL
		}
		if prov.Organization != "" {
			provMap["organization"] = prov.Organization
		}
		if prov.ProjectID != "" {
			provMap["project_id"] = prov.ProjectID
		}
		if len(provMap) > 0 {
			raw[name] = provMap
		}
	}

	// Add ecosystems
	if len(config.Ecosystems) > 0 {
		ecoMap := make(map[string]any)
		for ecoName, eco := range config.Ecosystems {
			if len(eco.Providers) > 0 {
				provMap := make(map[string]any)
				for provName, prov := range eco.Providers {
					pm := make(map[string]any)
					if prov.APIKey != "" {
						pm["api_key"] = prov.APIKey
					}
					provMap[provName] = pm
				}
				ecoMap[ecoName] = map[string]any{
					"providers": provMap,
				}
			}
		}
		if len(ecoMap) > 0 {
			raw["ecosystems"] = ecoMap
		}
	}

	data, err := yaml.Marshal(raw)
	if err != nil {
		return fmt.Errorf("failed to marshal config: %w", err)
	}

	// Add header comment
	header := "# LaborForge API Keys Configuration\n# This file is managed by the LaborForge CLI\n# Keys marked as 'placeholder' will be skipped during import\n\n"
	data = append([]byte(header), data...)

	if err := os.WriteFile(path, data, 0600); err != nil {
		return fmt.Errorf("failed to write config file: %w", err)
	}

	return nil
}

// IsPlaceholder checks if a value is a placeholder
func IsPlaceholder(value string) bool {
	return value == "" || strings.ToLower(value) == placeholderValue
}

// GetProviderStatus returns the status of all configured providers
func GetProviderStatus(config *APIKeysConfig) []ProviderStatus {
	statuses := make([]ProviderStatus, 0, len(KnownProviders))

	for _, name := range KnownProviders {
		status := ProviderStatus{
			Name:          name,
			HasKey:        false,
			IsPlaceholder: true,
		}

		if provider, ok := config.Providers[name]; ok {
			if !IsPlaceholder(provider.APIKey) {
				status.HasKey = true
				status.IsPlaceholder = false
				// Show first 4 chars + masked for identification
				if len(provider.APIKey) > 4 {
					status.KeyPrefix = provider.APIKey[:4] + "..."
				}
			}
		}

		statuses = append(statuses, status)
	}

	return statuses
}

// SetGlobalAPIKey sets or updates a global provider API key
func SetGlobalAPIKey(config *APIKeysConfig, provider, apiKey string) error {
	if config.Providers == nil {
		config.Providers = make(map[string]ProviderConfig)
	}

	existing, ok := config.Providers[provider]
	if !ok {
		existing = ProviderConfig{}
	}
	existing.APIKey = apiKey
	config.Providers[provider] = existing

	return nil
}

// SetEcosystemAPIKey sets or updates an ecosystem-specific provider API key
func SetEcosystemAPIKey(config *APIKeysConfig, ecosystem, provider, apiKey string) error {
	if config.Ecosystems == nil {
		config.Ecosystems = make(map[string]EcosystemAPIConfig)
	}

	ecoConfig, ok := config.Ecosystems[ecosystem]
	if !ok {
		ecoConfig = EcosystemAPIConfig{
			Providers: make(map[string]ProviderConfig),
		}
	}

	if ecoConfig.Providers == nil {
		ecoConfig.Providers = make(map[string]ProviderConfig)
	}

	existing, ok := ecoConfig.Providers[provider]
	if !ok {
		existing = ProviderConfig{}
	}
	existing.APIKey = apiKey
	ecoConfig.Providers[provider] = existing
	config.Ecosystems[ecosystem] = ecoConfig

	return nil
}

// GetAPIKey retrieves an API key with ecosystem fallback to global
func GetAPIKey(config *APIKeysConfig, ecosystem, provider string) string {
	// Check ecosystem-specific first
	if ecosystem != "" {
		if ecoConfig, ok := config.Ecosystems[ecosystem]; ok {
			if provConfig, ok := ecoConfig.Providers[provider]; ok {
				if !IsPlaceholder(provConfig.APIKey) {
					return provConfig.APIKey
				}
			}
		}
	}

	// Fall back to global/top-level
	if provConfig, ok := config.Providers[provider]; ok {
		return provConfig.APIKey
	}

	return ""
}
