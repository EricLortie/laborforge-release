package cloud

import (
	"fmt"
	"sync"
)

var (
	providersMu sync.RWMutex
	providers   = make(map[ProviderType]CloudProvider)
)

// RegisterProvider registers a cloud provider implementation
func RegisterProvider(p CloudProvider) {
	providersMu.Lock()
	defer providersMu.Unlock()
	providers[p.Name()] = p
}

// GetProvider returns the provider for the given type
func GetProvider(t ProviderType) (CloudProvider, error) {
	providersMu.RLock()
	defer providersMu.RUnlock()

	p, ok := providers[t]
	if !ok {
		return nil, fmt.Errorf("cloud provider '%s' not registered", t)
	}
	return p, nil
}

// ListProviders returns all registered provider types
func ListProviders() []ProviderType {
	providersMu.RLock()
	defer providersMu.RUnlock()

	types := make([]ProviderType, 0, len(providers))
	for t := range providers {
		types = append(types, t)
	}
	return types
}

// ProviderExists checks if a provider is registered
func ProviderExists(t ProviderType) bool {
	providersMu.RLock()
	defer providersMu.RUnlock()
	_, ok := providers[t]
	return ok
}
