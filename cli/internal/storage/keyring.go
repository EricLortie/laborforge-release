package storage

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sync"
)

// KeyringStorage implements SecretStorage using the system keyring
// Falls back to encrypted file storage if keyring is unavailable
type KeyringStorage struct {
	mu          sync.RWMutex
	serviceName string
	fallback    *FileStorage
	useFallback bool
}

// NewKeyringStorage creates a new keyring storage
func NewKeyringStorage(serviceName string, fallbackDir string) (*KeyringStorage, error) {
	var fallback *FileStorage
	var err error

	// Create fallback storage in case keyring is unavailable
	if fallbackDir != "" {
		secretsDir := filepath.Join(fallbackDir, "secrets")
		fallback, err = NewFileStorage(secretsDir)
		if err != nil {
			return nil, fmt.Errorf("failed to create fallback storage: %w", err)
		}
	}

	return &KeyringStorage{
		serviceName: serviceName,
		fallback:    fallback,
		useFallback: true, // Default to fallback for cross-platform compatibility
	}, nil
}

// GetSecret retrieves a secret
func (k *KeyringStorage) GetSecret(ctx context.Context, service, key string) (string, error) {
	k.mu.RLock()
	defer k.mu.RUnlock()

	fullKey := k.fullKey(service, key)

	if k.useFallback && k.fallback != nil {
		data, err := k.fallback.Get(ctx, fullKey)
		if err != nil {
			return "", err
		}
		return string(data), nil
	}

	// System keyring would go here
	// For now, use fallback
	if k.fallback != nil {
		data, err := k.fallback.Get(ctx, fullKey)
		if err != nil {
			return "", err
		}
		return string(data), nil
	}

	return "", ErrNotFound
}

// SetSecret stores a secret
func (k *KeyringStorage) SetSecret(ctx context.Context, service, key, value string) error {
	k.mu.Lock()
	defer k.mu.Unlock()

	fullKey := k.fullKey(service, key)

	if k.useFallback && k.fallback != nil {
		return k.fallback.Set(ctx, fullKey, []byte(value))
	}

	// System keyring would go here
	// For now, use fallback
	if k.fallback != nil {
		return k.fallback.Set(ctx, fullKey, []byte(value))
	}

	return ErrStorageUnavailable
}

// DeleteSecret removes a secret
func (k *KeyringStorage) DeleteSecret(ctx context.Context, service, key string) error {
	k.mu.Lock()
	defer k.mu.Unlock()

	fullKey := k.fullKey(service, key)

	if k.useFallback && k.fallback != nil {
		return k.fallback.Delete(ctx, fullKey)
	}

	// System keyring would go here
	if k.fallback != nil {
		return k.fallback.Delete(ctx, fullKey)
	}

	return ErrStorageUnavailable
}

// Close closes the storage
func (k *KeyringStorage) Close() error {
	if k.fallback != nil {
		return k.fallback.Close()
	}
	return nil
}

func (k *KeyringStorage) fullKey(service, key string) string {
	return fmt.Sprintf("%s_%s_%s", k.serviceName, service, key)
}

// CredentialStore provides typed access to credentials
type CredentialStore struct {
	storage SecretStorage
	service string
}

// NewCredentialStore creates a credential store
func NewCredentialStore(storage SecretStorage, service string) *CredentialStore {
	return &CredentialStore{
		storage: storage,
		service: service,
	}
}

// Credential represents a stored credential
type Credential struct {
	Username string            `json:"username,omitempty"`
	Password string            `json:"password,omitempty"`
	Token    string            `json:"token,omitempty"`
	APIKey   string            `json:"api_key,omitempty"`
	Metadata map[string]string `json:"metadata,omitempty"`
}

// Get retrieves a credential by key
func (c *CredentialStore) Get(ctx context.Context, key string) (*Credential, error) {
	data, err := c.storage.GetSecret(ctx, c.service, key)
	if err != nil {
		return nil, err
	}

	var cred Credential
	if err := json.Unmarshal([]byte(data), &cred); err != nil {
		// Try as plain string (API key)
		return &Credential{APIKey: data}, nil
	}

	return &cred, nil
}

// Set stores a credential
func (c *CredentialStore) Set(ctx context.Context, key string, cred *Credential) error {
	data, err := json.Marshal(cred)
	if err != nil {
		return fmt.Errorf("failed to marshal credential: %w", err)
	}

	return c.storage.SetSecret(ctx, c.service, key, string(data))
}

// SetAPIKey stores a simple API key
func (c *CredentialStore) SetAPIKey(ctx context.Context, key, apiKey string) error {
	return c.storage.SetSecret(ctx, c.service, key, apiKey)
}

// GetAPIKey retrieves a simple API key
func (c *CredentialStore) GetAPIKey(ctx context.Context, key string) (string, error) {
	cred, err := c.Get(ctx, key)
	if err != nil {
		return "", err
	}

	if cred.APIKey != "" {
		return cred.APIKey, nil
	}
	if cred.Token != "" {
		return cred.Token, nil
	}

	return "", ErrNotFound
}

// Delete removes a credential
func (c *CredentialStore) Delete(ctx context.Context, key string) error {
	return c.storage.DeleteSecret(ctx, c.service, key)
}

// DefaultStorageDir returns the default storage directory
func DefaultStorageDir() string {
	// Check for XDG config home
	if xdgConfig := os.Getenv("XDG_CONFIG_HOME"); xdgConfig != "" {
		return filepath.Join(xdgConfig, "laborforge")
	}

	// Use home directory
	home, err := os.UserHomeDir()
	if err != nil {
		home = "."
	}

	return filepath.Join(home, ".laborforge")
}

// DefaultCacheDir returns the default cache directory
func DefaultCacheDir() string {
	// Check for XDG cache home
	if xdgCache := os.Getenv("XDG_CACHE_HOME"); xdgCache != "" {
		return filepath.Join(xdgCache, "laborforge")
	}

	// Use home directory
	home, err := os.UserHomeDir()
	if err != nil {
		home = "."
	}

	return filepath.Join(home, ".cache", "laborforge")
}

// DefaultDataDir returns the default data directory
func DefaultDataDir() string {
	// Check for XDG data home
	if xdgData := os.Getenv("XDG_DATA_HOME"); xdgData != "" {
		return filepath.Join(xdgData, "laborforge")
	}

	// Use home directory
	home, err := os.UserHomeDir()
	if err != nil {
		home = "."
	}

	return filepath.Join(home, ".local", "share", "laborforge")
}
