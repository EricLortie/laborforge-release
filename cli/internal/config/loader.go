package config

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"gopkg.in/yaml.v3"
)

// ConfigSource represents where configuration came from
type ConfigSource string

const (
	SourceDefault ConfigSource = "default"
	SourceFile    ConfigSource = "file"
	SourceEnv     ConfigSource = "env"
	SourceFlag    ConfigSource = "flag"
)

// LoadResult contains the loaded configuration with metadata
type LoadResult struct {
	Config  *Config
	Sources map[string]ConfigSource
	Path    string
	Errors  []error
}

// Loader provides configuration loading with validation
type Loader struct {
	defaults   *Config
	validators []Validator
	paths      []string
	envPrefix  string
}

// Validator is a function that validates configuration
type Validator func(*Config) error

// NewLoader creates a new configuration loader
func NewLoader() *Loader {
	return &Loader{
		defaults: &Config{
			LLM: LLMConfig{
				Provider: "openrouter",
				Model:    "anthropic/claude-sonnet-4",
			},
			Target: TargetConfig{
				Type: "docker",
			},
			Docker: DockerConfig{
				ComposeFile: "docker-compose.yml",
				ProjectName: "laborforge",
			},
		},
		envPrefix: "LABORFORGE",
	}
}

// Defaults sets default configuration values
func (l *Loader) Defaults(cfg *Config) *Loader {
	l.defaults = cfg
	return l
}

// AddPath adds a configuration file path to search
func (l *Loader) AddPath(path string) *Loader {
	l.paths = append(l.paths, path)
	return l
}

// AddValidator adds a validation function
func (l *Loader) AddValidator(v Validator) *Loader {
	l.validators = append(l.validators, v)
	return l
}

// EnvPrefix sets the environment variable prefix
func (l *Loader) EnvPrefix(prefix string) *Loader {
	l.envPrefix = prefix
	return l
}

// Load loads and validates the configuration
func (l *Loader) Load() (*LoadResult, error) {
	result := &LoadResult{
		Sources: make(map[string]ConfigSource),
	}

	// Start with defaults
	cfg := l.cloneConfig(l.defaults)
	for k := range l.configFields(cfg) {
		result.Sources[k] = SourceDefault
	}

	// Load from file
	if path, fileCfg, err := l.loadFromFile(); err == nil {
		result.Path = path
		l.mergeConfig(cfg, fileCfg, result.Sources, SourceFile)
	} else if !os.IsNotExist(err) {
		result.Errors = append(result.Errors, err)
	}

	// Load from environment
	l.loadFromEnv(cfg, result.Sources)

	// Validate
	for _, validator := range l.validators {
		if err := validator(cfg); err != nil {
			result.Errors = append(result.Errors, err)
		}
	}

	result.Config = cfg

	if len(result.Errors) > 0 {
		return result, result.Errors[0]
	}

	return result, nil
}

// loadFromFile attempts to load configuration from a file
func (l *Loader) loadFromFile() (string, *Config, error) {
	// Build search paths
	searchPaths := l.paths

	// Add default paths if none specified
	if len(searchPaths) == 0 {
		searchPaths = append(searchPaths, "laborforge.yaml", "laborforge.yml")

		if home, err := os.UserHomeDir(); err == nil {
			searchPaths = append(searchPaths,
				filepath.Join(home, ".laborforge", "config.yaml"),
				filepath.Join(home, ".laborforge", "laborforge.yaml"),
				filepath.Join(home, ".config", "laborforge", "config.yaml"),
			)
		}
	}

	// Try each path
	for _, path := range searchPaths {
		if _, err := os.Stat(path); err == nil {
			cfg, err := l.loadFile(path)
			if err != nil {
				return path, nil, err
			}
			return path, cfg, nil
		}
	}

	return "", nil, os.ErrNotExist
}

// loadFile loads configuration from a specific file
func (l *Loader) loadFile(path string) (*Config, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}

	var cfg Config

	ext := strings.ToLower(filepath.Ext(path))
	switch ext {
	case ".yaml", ".yml":
		if err := yaml.Unmarshal(data, &cfg); err != nil {
			return nil, fmt.Errorf("invalid YAML in %s: %w", path, err)
		}
	case ".json":
		if err := json.Unmarshal(data, &cfg); err != nil {
			return nil, fmt.Errorf("invalid JSON in %s: %w", path, err)
		}
	default:
		return nil, fmt.Errorf("unsupported config format: %s", ext)
	}

	return &cfg, nil
}

// loadFromEnv loads configuration from environment variables
func (l *Loader) loadFromEnv(cfg *Config, sources map[string]ConfigSource) {
	envMappings := map[string]*string{
		"LLM_PROVIDER": &cfg.LLM.Provider,
		"LLM_MODEL":    &cfg.LLM.Model,
		"LLM_API_KEY":  &cfg.LLM.APIKey,
		"LLM_BASE_URL": &cfg.LLM.BaseURL,
		"TARGET_TYPE":  &cfg.Target.Type,
	}

	for envKey, target := range envMappings {
		fullKey := l.envPrefix + "_" + envKey
		if val := os.Getenv(fullKey); val != "" {
			*target = val
			sources[strings.ToLower(strings.ReplaceAll(envKey, "_", "."))] = SourceEnv
		}
	}

	// Also check provider-specific API keys
	if cfg.LLM.APIKey == "" {
		switch cfg.LLM.Provider {
		case "openrouter":
			if key := os.Getenv("OPENROUTER_API_KEY"); key != "" {
				cfg.LLM.APIKey = key
				sources["llm.api_key"] = SourceEnv
			}
		case "anthropic":
			if key := os.Getenv("ANTHROPIC_API_KEY"); key != "" {
				cfg.LLM.APIKey = key
				sources["llm.api_key"] = SourceEnv
			}
		case "openai":
			if key := os.Getenv("OPENAI_API_KEY"); key != "" {
				cfg.LLM.APIKey = key
				sources["llm.api_key"] = SourceEnv
			}
		case "google":
			if key := os.Getenv("GOOGLE_API_KEY"); key != "" {
				cfg.LLM.APIKey = key
				sources["llm.api_key"] = SourceEnv
			}
		}
	}

	// If still no API key, try to load from backend's api_keys.yaml
	if cfg.LLM.APIKey == "" {
		if key := l.loadAPIKeyFromBackendConfig(cfg.LLM.Provider); key != "" {
			cfg.LLM.APIKey = key
			sources["llm.api_key"] = SourceFile
		}
	}
}

// loadAPIKeyFromBackendConfig reads API key from the backend's config/api_keys.yaml
func (l *Loader) loadAPIKeyFromBackendConfig(provider string) string {
	// Search paths for api_keys.yaml (relative to where CLI is run)
	searchPaths := []string{
		"config/api_keys.yaml",
		"../config/api_keys.yaml",
		"../../config/api_keys.yaml",
	}

	for _, path := range searchPaths {
		data, err := os.ReadFile(path)
		if err != nil {
			continue
		}

		// Parse the YAML structure
		var apiKeys map[string]interface{}
		if err := yaml.Unmarshal(data, &apiKeys); err != nil {
			continue
		}

		// Look for the provider's api_key
		if providerConfig, ok := apiKeys[provider].(map[string]interface{}); ok {
			if apiKey, ok := providerConfig["api_key"].(string); ok {
				// Skip placeholder values
				if apiKey != "" && apiKey != "placeholder" && !strings.HasPrefix(apiKey, "your-") {
					return apiKey
				}
			}
		}
	}

	return ""
}

// mergeConfig merges source config into target
func (l *Loader) mergeConfig(target, source *Config, sources map[string]ConfigSource, src ConfigSource) {
	if source.LLM.Provider != "" {
		target.LLM.Provider = source.LLM.Provider
		sources["llm.provider"] = src
	}
	if source.LLM.Model != "" {
		target.LLM.Model = source.LLM.Model
		sources["llm.model"] = src
	}
	if source.LLM.APIKey != "" {
		target.LLM.APIKey = source.LLM.APIKey
		sources["llm.api_key"] = src
	}
	if source.LLM.BaseURL != "" {
		target.LLM.BaseURL = source.LLM.BaseURL
		sources["llm.base_url"] = src
	}
	if source.Target.Type != "" {
		target.Target.Type = source.Target.Type
		sources["target.type"] = src
	}
	if source.Docker.ComposeFile != "" {
		target.Docker.ComposeFile = source.Docker.ComposeFile
		sources["docker.compose_file"] = src
	}
	if source.Docker.ProjectName != "" {
		target.Docker.ProjectName = source.Docker.ProjectName
		sources["docker.project_name"] = src
	}
}

// cloneConfig creates a deep copy of a configuration
func (l *Loader) cloneConfig(cfg *Config) *Config {
	return &Config{
		LLM: LLMConfig{
			Provider: cfg.LLM.Provider,
			Model:    cfg.LLM.Model,
			APIKey:   cfg.LLM.APIKey,
			BaseURL:  cfg.LLM.BaseURL,
		},
		Target: TargetConfig{
			Type:      cfg.Target.Type,
			Namespace: cfg.Target.Namespace,
			Project:   cfg.Target.Project,
			Region:    cfg.Target.Region,
		},
		Docker: DockerConfig{
			ComposeFile: cfg.Docker.ComposeFile,
			ProjectName: cfg.Docker.ProjectName,
		},
	}
}

// configFields returns a map of config field paths
func (l *Loader) configFields(cfg *Config) map[string]bool {
	return map[string]bool{
		"llm.provider":        true,
		"llm.model":           true,
		"llm.api_key":         true,
		"llm.base_url":        true,
		"target.type":         true,
		"docker.compose_file": true,
		"docker.project_name": true,
	}
}

// Common validators

// ValidateLLMProvider validates the LLM provider configuration
func ValidateLLMProvider(cfg *Config) error {
	validProviders := map[string]bool{
		"openrouter": true,
		"anthropic":  true,
		"openai":     true,
		"google":     true,
		"ollama":     true,
	}

	if !validProviders[cfg.LLM.Provider] {
		return fmt.Errorf("invalid LLM provider: %s", cfg.LLM.Provider)
	}

	return nil
}

// ValidateAPIKey validates that an API key is present when required
func ValidateAPIKey(cfg *Config) error {
	// Ollama doesn't require an API key
	if cfg.LLM.Provider == "ollama" {
		return nil
	}

	if cfg.LLM.APIKey == "" {
		return errors.New("API key required for " + cfg.LLM.Provider)
	}

	return nil
}

// ValidateTarget validates the deployment target
func ValidateTarget(cfg *Config) error {
	validTargets := map[string]bool{
		"docker":     true,
		"kubernetes": true,
		"gcp":        true,
		"aws":        true,
		"azure":      true,
	}

	if !validTargets[cfg.Target.Type] {
		return fmt.Errorf("invalid target type: %s", cfg.Target.Type)
	}

	return nil
}

// DefaultLoader returns a loader with default configuration
func DefaultLoader() *Loader {
	return NewLoader().
		AddValidator(ValidateLLMProvider).
		AddValidator(ValidateTarget)
}

// QuickLoad loads configuration with defaults and basic validation
func QuickLoad() (*Config, error) {
	result, err := DefaultLoader().Load()
	if err != nil {
		return nil, err
	}
	return result.Config, nil
}
