// Package storage provides persistence abstractions for the CLI
package storage

import (
	"context"
	"encoding/json"
	"errors"
	"time"
)

var (
	// ErrNotFound is returned when a key is not found
	ErrNotFound = errors.New("key not found")
	// ErrInvalidData is returned when data is corrupted
	ErrInvalidData = errors.New("invalid data")
	// ErrStorageUnavailable is returned when storage is unavailable
	ErrStorageUnavailable = errors.New("storage unavailable")
)

// Storage is the main storage interface
type Storage interface {
	// Get retrieves a value by key
	Get(ctx context.Context, key string) ([]byte, error)

	// Set stores a value with the given key
	Set(ctx context.Context, key string, value []byte) error

	// Delete removes a value by key
	Delete(ctx context.Context, key string) error

	// Exists checks if a key exists
	Exists(ctx context.Context, key string) bool

	// Keys returns all keys with the given prefix
	Keys(ctx context.Context, prefix string) ([]string, error)

	// Close closes the storage
	Close() error
}

// SecretStorage is for storing sensitive credentials
type SecretStorage interface {
	// GetSecret retrieves a secret
	GetSecret(ctx context.Context, service, key string) (string, error)

	// SetSecret stores a secret
	SetSecret(ctx context.Context, service, key, value string) error

	// DeleteSecret removes a secret
	DeleteSecret(ctx context.Context, service, key string) error

	// Close closes the storage
	Close() error
}

// StateStorage manages application state
type StateStorage interface {
	Storage

	// GetState retrieves typed state
	GetState(ctx context.Context, key string, v any) error

	// SetState stores typed state
	SetState(ctx context.Context, key string, v any) error

	// UpdateState atomically updates state
	UpdateState(ctx context.Context, key string, fn func(current []byte) ([]byte, error)) error
}

// CacheStorage provides caching with TTL
type CacheStorage interface {
	// Get retrieves a cached value
	Get(ctx context.Context, key string) ([]byte, bool)

	// Set stores a value with TTL
	Set(ctx context.Context, key string, value []byte, ttl time.Duration)

	// Delete removes a cached value
	Delete(ctx context.Context, key string)

	// Clear removes all cached values
	Clear()
}

// Item represents a stored item with metadata
type Item struct {
	Key       string    `json:"key"`
	Value     []byte    `json:"value"`
	CreatedAt time.Time `json:"created_at"`
	UpdatedAt time.Time `json:"updated_at"`
	ExpiresAt time.Time `json:"expires_at,omitempty"`
	Metadata  Metadata  `json:"metadata,omitempty"`
}

// Metadata contains optional metadata for items
type Metadata map[string]string

// IsExpired returns true if the item has expired
func (i *Item) IsExpired() bool {
	if i.ExpiresAt.IsZero() {
		return false
	}
	return time.Now().After(i.ExpiresAt)
}

// MarshalValue marshals a value to JSON
func MarshalValue(v any) ([]byte, error) {
	return json.Marshal(v)
}

// UnmarshalValue unmarshals a value from JSON
func UnmarshalValue(data []byte, v any) error {
	return json.Unmarshal(data, v)
}

// Manager manages multiple storage backends
type Manager struct {
	primary Storage
	secrets SecretStorage
	cache   CacheStorage
	state   StateStorage
}

// NewManager creates a new storage manager
func NewManager(opts ...ManagerOption) *Manager {
	m := &Manager{}
	for _, opt := range opts {
		opt(m)
	}
	return m
}

// ManagerOption is a functional option for Manager
type ManagerOption func(*Manager)

// WithPrimary sets the primary storage
func WithPrimary(s Storage) ManagerOption {
	return func(m *Manager) {
		m.primary = s
	}
}

// WithSecrets sets the secrets storage
func WithSecrets(s SecretStorage) ManagerOption {
	return func(m *Manager) {
		m.secrets = s
	}
}

// WithCache sets the cache storage
func WithCache(s CacheStorage) ManagerOption {
	return func(m *Manager) {
		m.cache = s
	}
}

// WithState sets the state storage
func WithState(s StateStorage) ManagerOption {
	return func(m *Manager) {
		m.state = s
	}
}

// Primary returns the primary storage
func (m *Manager) Primary() Storage {
	return m.primary
}

// Secrets returns the secrets storage
func (m *Manager) Secrets() SecretStorage {
	return m.secrets
}

// Cache returns the cache storage
func (m *Manager) Cache() CacheStorage {
	return m.cache
}

// State returns the state storage
func (m *Manager) State() StateStorage {
	return m.state
}

// Close closes all storage backends
func (m *Manager) Close() error {
	var errs []error

	if m.primary != nil {
		if err := m.primary.Close(); err != nil {
			errs = append(errs, err)
		}
	}
	if m.secrets != nil {
		if err := m.secrets.Close(); err != nil {
			errs = append(errs, err)
		}
	}
	if m.state != nil {
		if err := m.state.Close(); err != nil {
			errs = append(errs, err)
		}
	}

	if len(errs) > 0 {
		return errors.Join(errs...)
	}
	return nil
}
