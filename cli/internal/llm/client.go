package llm

import (
	"github.com/laborforge/cli/internal/config"
)

// Message represents a chat message
type Message struct {
	Role       string     `json:"role"`
	Content    string     `json:"content"`
	ToolCalls  []ToolCall `json:"tool_calls,omitempty"`   // For assistant messages with tool invocations
	ToolCallID string     `json:"tool_call_id,omitempty"` // For tool result messages
}

// ToolCall represents a tool invocation request from the LLM
type ToolCall struct {
	ID        string         `json:"id"`
	Name      string         `json:"name"`
	Arguments map[string]any `json:"arguments"`
}

// ToolDefinition describes a tool available to the LLM
type ToolDefinition struct {
	Name        string         `json:"name"`
	Description string         `json:"description"`
	Parameters  map[string]any `json:"parameters"`
}

// Response represents an LLM response
type Response struct {
	Content   string     `json:"content"`
	ToolCalls []ToolCall `json:"tool_calls,omitempty"`
}

// StreamChunk represents a chunk of streaming response
type StreamChunk struct {
	Content   string     // Text content delta
	ToolCalls []ToolCall // Tool calls (usually in final chunk)
	Done      bool       // True if this is the final chunk
	Error     error      // Error if streaming failed
}

// Client defines the interface for LLM providers
type Client interface {
	// Chat sends messages and returns a response
	Chat(messages []Message, tools []ToolDefinition) (*Response, error)
}

// StreamingClient is an optional interface for clients that support streaming
type StreamingClient interface {
	Client
	// ChatStream sends messages and streams the response
	ChatStream(messages []Message, tools []ToolDefinition) (<-chan StreamChunk, error)
	// SupportsStreaming returns true if streaming is available
	SupportsStreaming() bool
}

// NewClient creates a new LLM client based on configuration
func NewClient(cfg config.LLMConfig) (Client, error) {
	switch cfg.Provider {
	case "openrouter":
		return NewOpenRouterClient(cfg)
	case "anthropic":
		return NewAnthropicClient(cfg)
	case "openai":
		return NewOpenAIClient(cfg)
	case "ollama":
		return NewOllamaClient(cfg)
	case "laborforge":
		// Connect to LaborForge API to chat with platform agents
		return NewLaborForgeClient(cfg)
	default:
		// Default to OpenRouter
		return NewOpenRouterClient(cfg)
	}
}
