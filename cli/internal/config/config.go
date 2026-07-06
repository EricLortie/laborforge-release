package config

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/spf13/viper"
	"gopkg.in/yaml.v3"
)

// Config holds all CLI configuration
type Config struct {
	LLM    LLMConfig    `mapstructure:"llm"`
	Target TargetConfig `mapstructure:"target"`
	Docker DockerConfig `mapstructure:"docker"`
	Server ServerConfig `mapstructure:"server"`
}

// ServerConfig holds LaborForge server connection settings
type ServerConfig struct {
	APIPort      int    `mapstructure:"api_port"`
	FrontendPort int    `mapstructure:"frontend_port"`
	Host         string `mapstructure:"host"`
}

// APIURL returns the full API URL
func (s ServerConfig) APIURL() string {
	host := s.Host
	if host == "" {
		host = "localhost"
	}
	return fmt.Sprintf("http://%s:%d", host, s.APIPort)
}

// FrontendURL returns the full frontend URL
func (s ServerConfig) FrontendURL() string {
	host := s.Host
	if host == "" {
		host = "localhost"
	}
	return fmt.Sprintf("http://%s:%d", host, s.FrontendPort)
}

// LLMConfig configures the LLM provider for chat
type LLMConfig struct {
	Provider string `mapstructure:"provider"` // openrouter, anthropic, openai, ollama
	Model    string `mapstructure:"model"`
	APIKey   string `mapstructure:"api_key"`
	BaseURL  string `mapstructure:"base_url"` // For Ollama or custom endpoints
}

// TargetConfig specifies the deployment target
type TargetConfig struct {
	Type      string `mapstructure:"type"` // docker, kubernetes, gcp, aws, azure
	Namespace string `mapstructure:"namespace"`
	Project   string `mapstructure:"project"`
	Region    string `mapstructure:"region"`
}

// DockerConfig holds Docker-specific settings
type DockerConfig struct {
	ComposeFile string `mapstructure:"compose_file"`
	ProjectName string `mapstructure:"project_name"`
}

// Load loads configuration from files and environment
func Load() (*Config, error) {
	v := viper.New()

	// Set defaults
	v.SetDefault("llm.provider", "openrouter")
	v.SetDefault("llm.model", "anthropic/claude-sonnet-4")
	v.SetDefault("target.type", "docker")
	v.SetDefault("docker.compose_file", "docker-compose.yml")
	v.SetDefault("docker.project_name", "laborforge")
	v.SetDefault("server.api_port", 17000)      // Default dev port
	v.SetDefault("server.frontend_port", 17003) // Default dev port
	v.SetDefault("server.host", "localhost")

	// Config file locations
	v.SetConfigName("laborforge")
	v.SetConfigType("yaml")

	// Look in current directory
	v.AddConfigPath(".")

	// Look in home directory
	if home, err := os.UserHomeDir(); err == nil {
		v.AddConfigPath(filepath.Join(home, ".laborforge"))
		v.AddConfigPath(filepath.Join(home, ".config", "laborforge"))
	}

	// Look in /etc for system-wide config
	v.AddConfigPath("/etc/laborforge")

	// Environment variables
	v.SetEnvPrefix("LABORFORGE")
	v.AutomaticEnv()

	// Map environment variables
	_ = v.BindEnv("llm.provider", "LABORFORGE_LLM_PROVIDER")
	_ = v.BindEnv("llm.model", "LABORFORGE_LLM_MODEL")
	_ = v.BindEnv("llm.api_key", "LABORFORGE_LLM_API_KEY")
	_ = v.BindEnv("llm.base_url", "LABORFORGE_LLM_BASE_URL")
	_ = v.BindEnv("target.type", "LABORFORGE_TARGET")
	_ = v.BindEnv("server.api_port", "LABORFORGE_API_PORT")
	_ = v.BindEnv("server.frontend_port", "LABORFORGE_FRONTEND_PORT")
	_ = v.BindEnv("server.host", "LABORFORGE_HOST")

	// Try to read config file (not required)
	if err := v.ReadInConfig(); err != nil {
		if _, ok := err.(viper.ConfigFileNotFoundError); !ok {
			return nil, fmt.Errorf("error reading config: %w", err)
		}
	}

	var cfg Config
	if err := v.Unmarshal(&cfg); err != nil {
		return nil, fmt.Errorf("error parsing config: %w", err)
	}

	// Validate LLM config
	if cfg.LLM.Provider != "ollama" && cfg.LLM.APIKey == "" {
		// Try to get API key from common environment variables
		if key := os.Getenv("OPENROUTER_API_KEY"); key != "" && cfg.LLM.Provider == "openrouter" {
			cfg.LLM.APIKey = key
		} else if key := os.Getenv("ANTHROPIC_API_KEY"); key != "" && cfg.LLM.Provider == "anthropic" {
			cfg.LLM.APIKey = key
		} else if key := os.Getenv("OPENAI_API_KEY"); key != "" && cfg.LLM.Provider == "openai" {
			cfg.LLM.APIKey = key
		}
	}

	// If still no API key, try to load from backend's config/api_keys.yaml
	if cfg.LLM.Provider != "ollama" && cfg.LLM.APIKey == "" {
		if key := loadAPIKeyFromBackendConfig(cfg.LLM.Provider); key != "" {
			cfg.LLM.APIKey = key
		}
	}

	return &cfg, nil
}

// loadAPIKeyFromBackendConfig reads API key from the backend's config/api_keys.yaml
func loadAPIKeyFromBackendConfig(provider string) string {
	// Search paths for api_keys.yaml (relative to where CLI is run)
	searchPaths := []string{
		"config/api_keys.yaml",
		"../config/api_keys.yaml",
		"../../config/api_keys.yaml",
		"../../../config/api_keys.yaml",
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

// Save saves the configuration to a file
func Save(cfg *Config, path string) error {
	v := viper.New()

	v.Set("llm.provider", cfg.LLM.Provider)
	v.Set("llm.model", cfg.LLM.Model)
	v.Set("target.type", cfg.Target.Type)
	v.Set("docker.compose_file", cfg.Docker.ComposeFile)
	v.Set("docker.project_name", cfg.Docker.ProjectName)

	// Don't save API keys to file
	// They should come from environment variables

	return v.WriteConfigAs(path)
}

// GetConfigDir returns the configuration directory path
func GetConfigDir() (string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}

	configDir := filepath.Join(home, ".laborforge")
	if err := os.MkdirAll(configDir, 0755); err != nil {
		return "", err
	}

	return configDir, nil
}
