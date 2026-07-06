package config

// APIKeysConfig represents the structure of config/api_keys.yaml
// The actual structure has providers at the top level, not nested under "global"
type APIKeysConfig struct {
	// Top-level provider configs (openai, anthropic, etc.)
	Providers map[string]ProviderConfig `yaml:",inline"`

	// Ecosystem-specific overrides
	Ecosystems map[string]EcosystemAPIConfig `yaml:"ecosystems"`

	// Seed policy
	SeedPolicy SeedPolicy `yaml:"seed_policy"`
}

// ProviderConfig represents a single provider's configuration
type ProviderConfig struct {
	APIKey       string             `yaml:"api_key,omitempty"`
	BaseURL      string             `yaml:"base_url,omitempty"`
	Model        string             `yaml:"model,omitempty"`
	Organization string             `yaml:"organization,omitempty"`
	ProjectID    string             `yaml:"project_id,omitempty"`
	ServerURL    string             `yaml:"server_url,omitempty"`
	ExternalURL  string             `yaml:"external_url,omitempty"`
	APISecret    string             `yaml:"api_secret,omitempty"`
	WebhookToken string             `yaml:"webhook_token,omitempty"`
	Defaults     map[string]any     `yaml:"defaults,omitempty"`
	Development  *ProviderEnvConfig `yaml:"development,omitempty"`
	Production   *ProviderEnvConfig `yaml:"production,omitempty"`
}

// ProviderEnvConfig represents environment-specific provider config
type ProviderEnvConfig struct {
	BaseURL string `yaml:"base_url,omitempty"`
}

// EcosystemAPIConfig represents ecosystem-specific API configuration
type EcosystemAPIConfig struct {
	Providers   map[string]ProviderConfig `yaml:"providers,omitempty"`
	FileStorage *FileStorageConfig        `yaml:"file_storage,omitempty"`
	OpenClaw    *OpenClawConfig           `yaml:"openclaw,omitempty"`
}

// FileStorageConfig represents file storage configuration
type FileStorageConfig struct {
	Provider        string `yaml:"provider"`
	Bucket          string `yaml:"bucket,omitempty"`
	Region          string `yaml:"region,omitempty"`
	AccessKeyID     string `yaml:"access_key_id,omitempty"`
	SecretAccessKey string `yaml:"secret_access_key,omitempty"`
	ProjectID       string `yaml:"project_id,omitempty"`
	Credentials     string `yaml:"credentials,omitempty"`
}

// OpenClawConfig represents OpenClaw integration configuration
type OpenClawConfig struct {
	Enabled     bool   `yaml:"enabled"`
	AgentSlug   string `yaml:"agent_slug,omitempty"`
	AutoDisable bool   `yaml:"auto_disable,omitempty"`
}

// SeedPolicy controls how keys are replicated
type SeedPolicy struct {
	ReplicateAdminKeysToAllEcosystems bool `yaml:"replicate_admin_keys_to_all_ecosystems"`
}

// ProviderStatus represents the status of a provider's API key
type ProviderStatus struct {
	Name          string `json:"name"`
	HasKey        bool   `json:"has_key"`
	IsPlaceholder bool   `json:"is_placeholder"`
	KeyPrefix     string `json:"key_prefix,omitempty"` // First few chars for identification
}

// KnownProviders lists all supported LLM and service providers
var KnownProviders = []string{
	// LLM Providers
	"openai",
	"anthropic",
	"google",
	"gemini",
	"openrouter",
	"groq",
	"together",
	"cohere",
	"mistral",
	"perplexity",
	"deepseek",
	"fireworks",
	"replicate",
	"ollama",
	"huggingface",
	// Voice/Audio Providers
	"elevenlabs",
	"deepgram",
	"livekit",
	"heygen",
	// Other Services
	"tavily",
	"brave",
	"serper",
	"firecrawl",
	"exa",
}
