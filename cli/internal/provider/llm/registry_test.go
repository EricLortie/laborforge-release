package llm

import (
	"context"
	"testing"

	"github.com/laborforge/cli/internal/domain"
)

// mockProvider implements domain.LLMProvider for testing
type mockProvider struct {
	info   domain.ProviderInfo
	config domain.ProviderConfig
}

func newMockProvider(id, name string) *mockProvider {
	return &mockProvider{
		info: domain.ProviderInfo{
			ID:          id,
			Name:        name,
			Type:        domain.ProviderTypeLLM,
			Description: "Mock provider for testing",
			KeyRequired: true,
		},
	}
}

func (p *mockProvider) Info() domain.ProviderInfo {
	return p.info
}

func (p *mockProvider) Configure(cfg domain.ProviderConfig) error {
	p.config = cfg
	return nil
}

func (p *mockProvider) ValidateKey(ctx context.Context, key string) error {
	return nil
}

func (p *mockProvider) ListModels(ctx context.Context) ([]domain.Model, error) {
	return []domain.Model{
		{ID: "test-model", Name: "Test Model", Default: true},
	}, nil
}

func (p *mockProvider) Chat(ctx context.Context, req domain.ChatRequest) (*domain.ChatResponse, error) {
	return &domain.ChatResponse{
		Content: "Test response",
		Model:   "test-model",
	}, nil
}

func TestNewRegistry(t *testing.T) {
	reg := NewRegistry()
	if reg == nil {
		t.Fatal("NewRegistry() returned nil")
	}
	if reg.Count() != 0 {
		t.Errorf("NewRegistry() should have 0 providers, got %d", reg.Count())
	}
}

func TestRegistryRegister(t *testing.T) {
	reg := NewRegistry()

	provider := newMockProvider("test", "Test Provider")
	reg.Register(provider)

	if reg.Count() != 1 {
		t.Errorf("Expected 1 provider, got %d", reg.Count())
	}

	// Verify can retrieve
	p, ok := reg.Get("test")
	if !ok {
		t.Error("Get() should return true for registered provider")
	}
	if p.Info().ID != "test" {
		t.Errorf("Expected provider ID 'test', got %q", p.Info().ID)
	}
}

func TestRegistryGetNotFound(t *testing.T) {
	reg := NewRegistry()

	_, ok := reg.Get("nonexistent")
	if ok {
		t.Error("Get() should return false for unregistered provider")
	}
}

func TestRegistryList(t *testing.T) {
	reg := NewRegistry()

	reg.Register(newMockProvider("provider1", "Provider 1"))
	reg.Register(newMockProvider("provider2", "Provider 2"))
	reg.Register(newMockProvider("provider3", "Provider 3"))

	providers := reg.List()
	if len(providers) != 3 {
		t.Errorf("Expected 3 providers, got %d", len(providers))
	}

	// Verify order is maintained
	expected := []string{"provider1", "provider2", "provider3"}
	for i, p := range providers {
		if p.Info().ID != expected[i] {
			t.Errorf("Provider %d: expected %q, got %q", i, expected[i], p.Info().ID)
		}
	}
}

func TestRegistrySetDefault(t *testing.T) {
	reg := NewRegistry()

	reg.Register(newMockProvider("provider1", "Provider 1"))
	reg.Register(newMockProvider("provider2", "Provider 2"))

	// First registered becomes default
	def := reg.Default()
	if def == nil {
		t.Error("Default() should not return nil after registration")
	}
	if def.Info().ID != "provider1" {
		t.Errorf("Default should be first registered 'provider1', got %q", def.Info().ID)
	}

	// Set different default
	err := reg.SetDefault("provider2")
	if err != nil {
		t.Errorf("SetDefault() error: %v", err)
	}

	// Verify new default
	def = reg.Default()
	if def == nil {
		t.Error("Default() should not return nil after SetDefault")
	}
	if def.Info().ID != "provider2" {
		t.Errorf("Default provider should be 'provider2', got %q", def.Info().ID)
	}
}

func TestRegistrySetDefaultNotFound(t *testing.T) {
	reg := NewRegistry()

	err := reg.SetDefault("nonexistent")
	if err == nil {
		t.Error("SetDefault() should error for nonexistent provider")
	}
}

func TestRegistryDuplicateRegister(t *testing.T) {
	reg := NewRegistry()

	provider1 := newMockProvider("test", "Test 1")
	provider2 := newMockProvider("test", "Test 2")

	reg.Register(provider1)
	reg.Register(provider2) // Should overwrite

	if reg.Count() != 1 {
		t.Errorf("Expected 1 provider after duplicate register, got %d", reg.Count())
	}

	p, _ := reg.Get("test")
	if p.Info().Name != "Test 2" {
		t.Errorf("Duplicate register should overwrite, got name %q", p.Info().Name)
	}
}

func TestGlobalRegistry(t *testing.T) {
	// Global registry should be initialized with all providers
	reg := Global()
	if reg == nil {
		t.Fatal("Global() returned nil")
	}

	// Should have at least some providers
	if reg.Count() == 0 {
		t.Error("Global registry should have providers from init()")
	}

	// Verify same instance returned
	reg2 := Global()
	if reg != reg2 {
		t.Error("Global() should return same instance")
	}
}

func TestAllProviders(t *testing.T) {
	providers := AllProviders()
	if len(providers) == 0 {
		t.Error("AllProviders() should return at least one provider")
	}

	// Verify we have expected providers
	ids := make(map[string]bool)
	for _, p := range providers {
		ids[p.Info().ID] = true
	}

	expected := []string{"openrouter", "anthropic", "openai", "google", "ollama"}
	for _, id := range expected {
		if !ids[id] {
			t.Errorf("AllProviders() missing provider %q", id)
		}
	}
}

func TestProviderByID(t *testing.T) {
	tests := []struct {
		id    string
		found bool
	}{
		{"openrouter", true},
		{"anthropic", true},
		{"openai", true},
		{"google", true},
		{"ollama", true},
		{"nonexistent", false},
	}

	for _, tt := range tests {
		t.Run(tt.id, func(t *testing.T) {
			p, ok := ProviderByID(tt.id)
			if ok != tt.found {
				t.Errorf("ProviderByID(%q) = %v, want %v", tt.id, ok, tt.found)
			}
			if tt.found && p.Info().ID != tt.id {
				t.Errorf("ProviderByID(%q) returned provider with ID %q", tt.id, p.Info().ID)
			}
		})
	}
}

func TestCloudProviders(t *testing.T) {
	providers := CloudProviders()

	for _, p := range providers {
		if !p.Info().KeyRequired {
			t.Errorf("CloudProviders() returned provider %q with KeyRequired=false", p.Info().ID)
		}
	}
}

func TestLocalProviders(t *testing.T) {
	providers := LocalProviders()

	for _, p := range providers {
		if p.Info().KeyRequired {
			t.Errorf("LocalProviders() returned provider %q with KeyRequired=true", p.Info().ID)
		}
	}

	// Ollama should be in local providers
	found := false
	for _, p := range providers {
		if p.Info().ID == "ollama" {
			found = true
			break
		}
	}
	if !found {
		t.Error("LocalProviders() should include ollama")
	}
}

func TestDefaultProvider(t *testing.T) {
	p := DefaultProvider()
	if p == nil {
		t.Fatal("DefaultProvider() returned nil")
	}

	if p.Info().ID != "openrouter" {
		t.Errorf("DefaultProvider() should be openrouter, got %q", p.Info().ID)
	}
}
