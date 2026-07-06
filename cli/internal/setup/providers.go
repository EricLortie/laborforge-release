package setup

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"
)

// Provider represents an LLM provider option
type Provider struct {
	ID          string
	Name        string
	Description string
	KeyPrefix   string // Expected prefix for API keys (e.g., "sk-")
	KeyHint     string // Hint for where to get the key
	DocsURL     string
	ValidateURL string // URL to validate the key
	Models      []ModelOption
}

// ModelOption represents a model choice
type ModelOption struct {
	ID          string
	Name        string
	Description string
	Default     bool
}

// AvailableProviders returns the list of supported providers
func AvailableProviders() []Provider {
	return []Provider{
		{
			ID:          "openrouter",
			Name:        "OpenRouter",
			Description: "Access 200+ models through one API (Recommended)",
			KeyPrefix:   "sk-or-",
			KeyHint:     "Get your key at openrouter.ai/keys",
			DocsURL:     "https://openrouter.ai/docs",
			ValidateURL: "https://openrouter.ai/api/v1/models",
			Models: []ModelOption{
				{ID: "anthropic/claude-sonnet-4", Name: "Claude Sonnet 4", Description: "Fast, intelligent, great for most tasks", Default: true},
				{ID: "anthropic/claude-opus-4", Name: "Claude Opus 4", Description: "Most capable, best for complex tasks"},
				{ID: "openai/gpt-4o", Name: "GPT-4o", Description: "OpenAI's flagship model"},
				{ID: "google/gemini-2.0-flash-001", Name: "Gemini 2.0 Flash", Description: "Google's fast model"},
				{ID: "meta-llama/llama-3.3-70b-instruct", Name: "Llama 3.3 70B", Description: "Open source, great performance"},
			},
		},
		{
			ID:          "anthropic",
			Name:        "Anthropic",
			Description: "Direct access to Claude models",
			KeyPrefix:   "sk-ant-",
			KeyHint:     "Get your key at console.anthropic.com",
			DocsURL:     "https://docs.anthropic.com",
			ValidateURL: "https://api.anthropic.com/v1/messages",
			Models: []ModelOption{
				{ID: "claude-sonnet-4-20250514", Name: "Claude Sonnet 4", Description: "Fast and intelligent", Default: true},
				{ID: "claude-opus-4-20250514", Name: "Claude Opus 4", Description: "Most capable"},
				{ID: "claude-3-5-haiku-20241022", Name: "Claude 3.5 Haiku", Description: "Fastest, most affordable"},
			},
		},
		{
			ID:          "openai",
			Name:        "OpenAI",
			Description: "Direct access to GPT models",
			KeyPrefix:   "sk-",
			KeyHint:     "Get your key at platform.openai.com/api-keys",
			DocsURL:     "https://platform.openai.com/docs",
			ValidateURL: "https://api.openai.com/v1/models",
			Models: []ModelOption{
				{ID: "gpt-4o", Name: "GPT-4o", Description: "Most capable GPT model", Default: true},
				{ID: "gpt-4o-mini", Name: "GPT-4o Mini", Description: "Fast and affordable"},
				{ID: "gpt-4-turbo", Name: "GPT-4 Turbo", Description: "Previous generation flagship"},
			},
		},
		{
			ID:          "google",
			Name:        "Google AI",
			Description: "Direct access to Gemini models",
			KeyPrefix:   "",
			KeyHint:     "Get your key at aistudio.google.com/apikey",
			DocsURL:     "https://ai.google.dev/docs",
			ValidateURL: "https://generativelanguage.googleapis.com/v1/models",
			Models: []ModelOption{
				{ID: "gemini-2.0-flash", Name: "Gemini 2.0 Flash", Description: "Fast and capable", Default: true},
				{ID: "gemini-1.5-pro", Name: "Gemini 1.5 Pro", Description: "Best for complex tasks"},
				{ID: "gemini-1.5-flash", Name: "Gemini 1.5 Flash", Description: "Fast and efficient"},
			},
		},
		{
			ID:          "ollama",
			Name:        "Ollama (Local)",
			Description: "Run models locally - no API key needed",
			KeyPrefix:   "",
			KeyHint:     "Install from ollama.com, then run: ollama pull qwen3:8b",
			DocsURL:     "https://ollama.com",
			ValidateURL: "http://localhost:11434/api/tags",
			Models: []ModelOption{
				{ID: "llama3.2", Name: "Llama 3.2", Description: "Latest Llama, good all-around", Default: true},
				{ID: "mistral", Name: "Mistral 7B", Description: "Fast and efficient"},
				{ID: "codellama", Name: "Code Llama", Description: "Optimized for code"},
				{ID: "mixtral", Name: "Mixtral 8x7B", Description: "Mixture of experts"},
			},
		},
	}
}

// GetProvider returns a provider by ID
func GetProvider(id string) *Provider {
	for _, p := range AvailableProviders() {
		if p.ID == id {
			return &p
		}
	}
	return nil
}

// ValidateKey tests if an API key is valid for a provider
func ValidateKey(provider *Provider, apiKey string) (bool, string) {
	if provider.ID == "ollama" {
		// For Ollama, check if server is running
		return validateOllama()
	}

	// Check key prefix if specified
	if provider.KeyPrefix != "" && !strings.HasPrefix(apiKey, provider.KeyPrefix) {
		return false, fmt.Sprintf("Key should start with '%s'", provider.KeyPrefix)
	}

	// Make a test request
	client := &http.Client{Timeout: 10 * time.Second}

	req, err := http.NewRequest("GET", provider.ValidateURL, nil)
	if err != nil {
		return false, "Failed to create request"
	}

	// Set auth header based on provider
	switch provider.ID {
	case "openrouter":
		req.Header.Set("Authorization", "Bearer "+apiKey)
	case "anthropic":
		req.Header.Set("x-api-key", apiKey)
		req.Header.Set("anthropic-version", "2023-06-01")
		// Anthropic doesn't have a models endpoint, so we'll just check the key format
		return true, "Key format looks valid"
	case "openai":
		req.Header.Set("Authorization", "Bearer "+apiKey)
	case "google":
		// Google uses query param
		req.URL.RawQuery = "key=" + apiKey
	}

	resp, err := client.Do(req)
	if err != nil {
		return false, "Could not connect to provider"
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode == 401 || resp.StatusCode == 403 {
		return false, "Invalid API key"
	}

	if resp.StatusCode >= 200 && resp.StatusCode < 300 {
		return true, "Key validated successfully"
	}

	return false, fmt.Sprintf("Unexpected response: %d", resp.StatusCode)
}

func validateOllama() (bool, string) {
	client := &http.Client{Timeout: 5 * time.Second}

	resp, err := client.Get("http://localhost:11434/api/tags")
	if err != nil {
		return false, "Ollama not running. Start with: ollama serve"
	}
	defer func() { _ = resp.Body.Close() }()

	if resp.StatusCode == 200 {
		// Check if any models are installed
		var result struct {
			Models []struct {
				Name string `json:"name"`
			} `json:"models"`
		}
		if err := json.NewDecoder(resp.Body).Decode(&result); err == nil {
			if len(result.Models) == 0 {
				return true, "Ollama running but no models. Run: ollama pull qwen3:8b"
			}
			return true, fmt.Sprintf("Ollama running with %d models", len(result.Models))
		}
		return true, "Ollama is running"
	}

	return false, "Ollama returned an error"
}

// FetchModels fetches available models from a provider (for providers that support it)
func FetchModels(provider *Provider, apiKey string) ([]string, error) {
	if provider.ID == "ollama" {
		return fetchOllamaModels()
	}

	client := &http.Client{Timeout: 10 * time.Second}

	req, err := http.NewRequest("GET", provider.ValidateURL, nil)
	if err != nil {
		return nil, err
	}

	switch provider.ID {
	case "openrouter":
		req.Header.Set("Authorization", "Bearer "+apiKey)
	case "openai":
		req.Header.Set("Authorization", "Bearer "+apiKey)
	case "google":
		req.URL.RawQuery = "key=" + apiKey
	default:
		// Return default models for providers without model listing
		models := make([]string, len(provider.Models))
		for i, m := range provider.Models {
			models[i] = m.ID
		}
		return models, nil
	}

	resp, err := client.Do(req)
	if err != nil {
		return nil, err
	}
	defer func() { _ = resp.Body.Close() }()

	// Parse response based on provider
	switch provider.ID {
	case "openrouter":
		var result struct {
			Data []struct {
				ID string `json:"id"`
			} `json:"data"`
		}
		if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
			return nil, err
		}
		models := make([]string, len(result.Data))
		for i, m := range result.Data {
			models[i] = m.ID
		}
		return models, nil

	case "openai":
		var result struct {
			Data []struct {
				ID string `json:"id"`
			} `json:"data"`
		}
		if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
			return nil, err
		}
		// Filter to just GPT models
		var models []string
		for _, m := range result.Data {
			if strings.HasPrefix(m.ID, "gpt-") {
				models = append(models, m.ID)
			}
		}
		return models, nil
	}

	// Default: return predefined models
	models := make([]string, len(provider.Models))
	for i, m := range provider.Models {
		models[i] = m.ID
	}
	return models, nil
}

func fetchOllamaModels() ([]string, error) {
	client := &http.Client{Timeout: 5 * time.Second}

	resp, err := client.Get("http://localhost:11434/api/tags")
	if err != nil {
		return nil, fmt.Errorf("ollama not running")
	}
	defer func() { _ = resp.Body.Close() }()

	var result struct {
		Models []struct {
			Name string `json:"name"`
		} `json:"models"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, err
	}

	models := make([]string, len(result.Models))
	for i, m := range result.Models {
		models[i] = m.Name
	}
	return models, nil
}
