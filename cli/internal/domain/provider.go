package domain

import "context"

// ProviderType represents the type of provider
type ProviderType string

const (
	ProviderTypeLLM      ProviderType = "llm"
	ProviderTypePlatform ProviderType = "platform"
	ProviderTypeStorage  ProviderType = "storage"
)

// ProviderConfig holds provider configuration
type ProviderConfig struct {
	ID           string         `yaml:"id" json:"id"`
	APIKey       string         `yaml:"api_key,omitempty" json:"api_key,omitempty"`
	BaseURL      string         `yaml:"base_url,omitempty" json:"base_url,omitempty"`
	DefaultModel string         `yaml:"default_model,omitempty" json:"default_model,omitempty"`
	Enabled      bool           `yaml:"enabled" json:"enabled"`
	Options      map[string]any `yaml:"options,omitempty" json:"options,omitempty"`
}

// ProviderInfo contains provider metadata
type ProviderInfo struct {
	ID          string       `json:"id"`
	Name        string       `json:"name"`
	Type        ProviderType `json:"type"`
	Description string       `json:"description"`
	DocsURL     string       `json:"docs_url"`
	KeyRequired bool         `json:"key_required"`
	KeyPrefix   string       `json:"key_prefix,omitempty"`
	KeyHint     string       `json:"key_hint,omitempty"`
}

// Model represents an LLM model
type Model struct {
	ID          string `json:"id"`
	Name        string `json:"name"`
	Description string `json:"description"`
	ContextSize int    `json:"context_size,omitempty"`
	MaxTokens   int    `json:"max_tokens,omitempty"`
	Default     bool   `json:"default,omitempty"`
}

// ChatMessage represents a message in a conversation
type ChatMessage struct {
	Role    string `json:"role"` // "user", "assistant", "system", "tool"
	Content string `json:"content"`
}

// ToolCall represents a tool call from the LLM
type ToolCall struct {
	ID        string `json:"id"`
	Name      string `json:"name"`
	Arguments string `json:"arguments"`
}

// ChatRequest is a request to the LLM
type ChatRequest struct {
	Messages    []ChatMessage `json:"messages"`
	Model       string        `json:"model,omitempty"`
	MaxTokens   int           `json:"max_tokens,omitempty"`
	Temperature float64       `json:"temperature,omitempty"`
	Tools       []ToolDef     `json:"tools,omitempty"`
	Stream      bool          `json:"stream,omitempty"`
}

// ChatResponse is a response from the LLM
type ChatResponse struct {
	Content   string     `json:"content"`
	ToolCalls []ToolCall `json:"tool_calls,omitempty"`
	Model     string     `json:"model"`
	Usage     *Usage     `json:"usage,omitempty"`
}

// Usage contains token usage information
type Usage struct {
	PromptTokens     int `json:"prompt_tokens"`
	CompletionTokens int `json:"completion_tokens"`
	TotalTokens      int `json:"total_tokens"`
}

// ToolDef defines a tool for the LLM
type ToolDef struct {
	Name        string         `json:"name"`
	Description string         `json:"description"`
	Parameters  map[string]any `json:"parameters"`
}

// LLMProvider defines the interface for LLM providers
type LLMProvider interface {
	// Info returns provider metadata
	Info() ProviderInfo

	// Configure configures the provider
	Configure(cfg ProviderConfig) error

	// ValidateKey validates an API key
	ValidateKey(ctx context.Context, key string) error

	// ListModels returns available models
	ListModels(ctx context.Context) ([]Model, error)

	// Chat sends a chat request
	Chat(ctx context.Context, req ChatRequest) (*ChatResponse, error)
}

// ProviderRegistry manages provider instances
type ProviderRegistry interface {
	// Register adds a provider to the registry
	Register(provider LLMProvider)

	// Get retrieves a provider by ID
	Get(id string) (LLMProvider, bool)

	// List returns all registered providers
	List() []LLMProvider

	// ListInfo returns info for all providers
	ListInfo() []ProviderInfo

	// Default returns the default provider
	Default() LLMProvider

	// SetDefault sets the default provider
	SetDefault(id string) error
}
