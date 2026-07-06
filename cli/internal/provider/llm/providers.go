package llm

import "github.com/laborforge/cli/internal/domain"

// AllProviders returns all available LLM providers
func AllProviders() []domain.LLMProvider {
	return []domain.LLMProvider{
		NewOpenRouterProvider(),
		NewAnthropicProvider(),
		NewOpenAIProvider(),
		NewGoogleProvider(),
		NewOllamaProvider(),
	}
}

// ProviderByID returns a provider by its ID
func ProviderByID(id string) (domain.LLMProvider, bool) {
	for _, p := range AllProviders() {
		if p.Info().ID == id {
			return p, true
		}
	}
	return nil, false
}

// CloudProviders returns providers that require API keys (cloud-based)
func CloudProviders() []domain.LLMProvider {
	providers := AllProviders()
	result := make([]domain.LLMProvider, 0)
	for _, p := range providers {
		if p.Info().KeyRequired {
			result = append(result, p)
		}
	}
	return result
}

// LocalProviders returns providers that run locally (no API key needed)
func LocalProviders() []domain.LLMProvider {
	providers := AllProviders()
	result := make([]domain.LLMProvider, 0)
	for _, p := range providers {
		if !p.Info().KeyRequired {
			result = append(result, p)
		}
	}
	return result
}

// DefaultProvider returns the default provider (OpenRouter)
func DefaultProvider() domain.LLMProvider {
	return NewOpenRouterProvider()
}
