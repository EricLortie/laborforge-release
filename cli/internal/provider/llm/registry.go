// Package llm provides LLM provider implementations
package llm

import (
	"fmt"
	"sync"

	"github.com/laborforge/cli/internal/domain"
)

// Registry is the default implementation of ProviderRegistry
type Registry struct {
	mu        sync.RWMutex
	providers map[string]domain.LLMProvider
	order     []string // maintains registration order
	defaultID string
}

// NewRegistry creates a new provider registry
func NewRegistry() *Registry {
	return &Registry{
		providers: make(map[string]domain.LLMProvider),
		order:     make([]string, 0),
	}
}

// Register adds a provider to the registry
func (r *Registry) Register(provider domain.LLMProvider) {
	r.mu.Lock()
	defer r.mu.Unlock()

	info := provider.Info()
	id := info.ID

	// Check if already registered
	if _, exists := r.providers[id]; !exists {
		r.order = append(r.order, id)
	}

	r.providers[id] = provider

	// Set as default if first provider
	if r.defaultID == "" {
		r.defaultID = id
	}
}

// Get retrieves a provider by ID
func (r *Registry) Get(id string) (domain.LLMProvider, bool) {
	r.mu.RLock()
	defer r.mu.RUnlock()

	provider, ok := r.providers[id]
	return provider, ok
}

// List returns all registered providers in registration order
func (r *Registry) List() []domain.LLMProvider {
	r.mu.RLock()
	defer r.mu.RUnlock()

	providers := make([]domain.LLMProvider, 0, len(r.order))
	for _, id := range r.order {
		if provider, ok := r.providers[id]; ok {
			providers = append(providers, provider)
		}
	}
	return providers
}

// ListInfo returns info for all providers
func (r *Registry) ListInfo() []domain.ProviderInfo {
	r.mu.RLock()
	defer r.mu.RUnlock()

	infos := make([]domain.ProviderInfo, 0, len(r.order))
	for _, id := range r.order {
		if provider, ok := r.providers[id]; ok {
			infos = append(infos, provider.Info())
		}
	}
	return infos
}

// Default returns the default provider
func (r *Registry) Default() domain.LLMProvider {
	r.mu.RLock()
	defer r.mu.RUnlock()

	if r.defaultID == "" {
		return nil
	}
	return r.providers[r.defaultID]
}

// SetDefault sets the default provider
func (r *Registry) SetDefault(id string) error {
	r.mu.Lock()
	defer r.mu.Unlock()

	if _, ok := r.providers[id]; !ok {
		return fmt.Errorf("provider %q not found", id)
	}
	r.defaultID = id
	return nil
}

// Unregister removes a provider from the registry
func (r *Registry) Unregister(id string) {
	r.mu.Lock()
	defer r.mu.Unlock()

	delete(r.providers, id)

	// Remove from order
	for i, oid := range r.order {
		if oid == id {
			r.order = append(r.order[:i], r.order[i+1:]...)
			break
		}
	}

	// Reset default if needed
	if r.defaultID == id {
		if len(r.order) > 0 {
			r.defaultID = r.order[0]
		} else {
			r.defaultID = ""
		}
	}
}

// Count returns the number of registered providers
func (r *Registry) Count() int {
	r.mu.RLock()
	defer r.mu.RUnlock()
	return len(r.providers)
}

// Has checks if a provider is registered
func (r *Registry) Has(id string) bool {
	r.mu.RLock()
	defer r.mu.RUnlock()
	_, ok := r.providers[id]
	return ok
}

// global registry instance
var (
	globalRegistry     *Registry
	globalRegistryOnce sync.Once
)

// Global returns the global provider registry
func Global() *Registry {
	globalRegistryOnce.Do(func() {
		globalRegistry = NewRegistry()
	})
	return globalRegistry
}

// RegisterGlobal registers a provider in the global registry
func RegisterGlobal(provider domain.LLMProvider) {
	Global().Register(provider)
}

// GetGlobal gets a provider from the global registry
func GetGlobal(id string) (domain.LLMProvider, bool) {
	return Global().Get(id)
}
