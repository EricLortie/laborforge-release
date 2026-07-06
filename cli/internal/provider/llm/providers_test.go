package llm

import (
	"testing"

	"github.com/laborforge/cli/internal/domain"
)

func TestOpenRouterProvider(t *testing.T) {
	p := NewOpenRouterProvider()
	if p == nil {
		t.Fatal("NewOpenRouterProvider() returned nil")
	}

	info := p.Info()
	if info.ID != "openrouter" {
		t.Errorf("Info().ID = %q, want %q", info.ID, "openrouter")
	}
	if info.Name != "OpenRouter" {
		t.Errorf("Info().Name = %q, want %q", info.Name, "OpenRouter")
	}
	if info.Type != domain.ProviderTypeLLM {
		t.Errorf("Info().Type = %v, want %v", info.Type, domain.ProviderTypeLLM)
	}
	if !info.KeyRequired {
		t.Error("OpenRouter should require API key")
	}
	if info.KeyPrefix != "sk-or-" {
		t.Errorf("Info().KeyPrefix = %q, want %q", info.KeyPrefix, "sk-or-")
	}
}

func TestAnthropicProvider(t *testing.T) {
	p := NewAnthropicProvider()
	if p == nil {
		t.Fatal("NewAnthropicProvider() returned nil")
	}

	info := p.Info()
	if info.ID != "anthropic" {
		t.Errorf("Info().ID = %q, want %q", info.ID, "anthropic")
	}
	if info.Name != "Anthropic" {
		t.Errorf("Info().Name = %q, want %q", info.Name, "Anthropic")
	}
	if !info.KeyRequired {
		t.Error("Anthropic should require API key")
	}
	if info.KeyPrefix != "sk-ant-" {
		t.Errorf("Info().KeyPrefix = %q, want %q", info.KeyPrefix, "sk-ant-")
	}
}

func TestOpenAIProvider(t *testing.T) {
	p := NewOpenAIProvider()
	if p == nil {
		t.Fatal("NewOpenAIProvider() returned nil")
	}

	info := p.Info()
	if info.ID != "openai" {
		t.Errorf("Info().ID = %q, want %q", info.ID, "openai")
	}
	if info.Name != "OpenAI" {
		t.Errorf("Info().Name = %q, want %q", info.Name, "OpenAI")
	}
	if !info.KeyRequired {
		t.Error("OpenAI should require API key")
	}
	if info.KeyPrefix != "sk-" {
		t.Errorf("Info().KeyPrefix = %q, want %q", info.KeyPrefix, "sk-")
	}
}

func TestGoogleProvider(t *testing.T) {
	p := NewGoogleProvider()
	if p == nil {
		t.Fatal("NewGoogleProvider() returned nil")
	}

	info := p.Info()
	if info.ID != "google" {
		t.Errorf("Info().ID = %q, want %q", info.ID, "google")
	}
	if info.Name != "Google AI" {
		t.Errorf("Info().Name = %q, want %q", info.Name, "Google AI")
	}
	if !info.KeyRequired {
		t.Error("Google should require API key")
	}
}

func TestOllamaProvider(t *testing.T) {
	p := NewOllamaProvider()
	if p == nil {
		t.Fatal("NewOllamaProvider() returned nil")
	}

	info := p.Info()
	if info.ID != "ollama" {
		t.Errorf("Info().ID = %q, want %q", info.ID, "ollama")
	}
	if info.Name != "Ollama" {
		t.Errorf("Info().Name = %q, want %q", info.Name, "Ollama")
	}
	if info.KeyRequired {
		t.Error("Ollama should NOT require API key")
	}
}

func TestOllamaProviderConfigure(t *testing.T) {
	p := NewOllamaProvider()

	// Configure with custom base URL
	cfg := domain.ProviderConfig{
		BaseURL: "http://custom:11434",
	}

	err := p.Configure(cfg)
	if err != nil {
		t.Errorf("Configure() error: %v", err)
	}

	if p.baseURL != "http://custom:11434" {
		t.Errorf("baseURL = %q, want %q", p.baseURL, "http://custom:11434")
	}
}

func TestProviderInfoFields(t *testing.T) {
	providers := AllProviders()

	for _, p := range providers {
		info := p.Info()
		t.Run(info.ID, func(t *testing.T) {
			// ID should not be empty
			if info.ID == "" {
				t.Error("Info().ID should not be empty")
			}

			// Name should not be empty
			if info.Name == "" {
				t.Error("Info().Name should not be empty")
			}

			// Type should be LLM
			if info.Type != domain.ProviderTypeLLM {
				t.Errorf("Info().Type = %v, want %v", info.Type, domain.ProviderTypeLLM)
			}

			// Description should not be empty
			if info.Description == "" {
				t.Error("Info().Description should not be empty")
			}

			// DocsURL should not be empty
			if info.DocsURL == "" {
				t.Error("Info().DocsURL should not be empty")
			}

			// Cloud providers should have key prefix
			if info.KeyRequired && info.ID != "google" && info.KeyPrefix == "" {
				t.Error("Cloud provider should have KeyPrefix")
			}

			// All providers should have key hint
			if info.KeyHint == "" {
				t.Error("Info().KeyHint should not be empty")
			}
		})
	}
}

func TestProviderImplementsInterface(t *testing.T) {
	// Verify all providers implement domain.LLMProvider
	var _ domain.LLMProvider = (*OpenRouterProvider)(nil)
	var _ domain.LLMProvider = (*AnthropicProvider)(nil)
	var _ domain.LLMProvider = (*OpenAIProvider)(nil)
	var _ domain.LLMProvider = (*GoogleProvider)(nil)
	var _ domain.LLMProvider = (*OllamaProvider)(nil)
}

func TestProviderGlobalRegistration(t *testing.T) {
	// All providers should be registered via init()
	reg := Global()

	expected := []string{"openrouter", "anthropic", "openai", "google", "ollama"}
	for _, id := range expected {
		p, ok := reg.Get(id)
		if !ok {
			t.Errorf("Provider %q not registered in global registry", id)
			continue
		}
		if p.Info().ID != id {
			t.Errorf("Registered provider has ID %q, expected %q", p.Info().ID, id)
		}
	}
}
