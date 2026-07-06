package storage

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// FileStorage implements Storage using the filesystem
type FileStorage struct {
	mu      sync.RWMutex
	baseDir string
}

// NewFileStorage creates a new file-based storage
func NewFileStorage(baseDir string) (*FileStorage, error) {
	// Ensure directory exists
	if err := os.MkdirAll(baseDir, 0755); err != nil {
		return nil, fmt.Errorf("failed to create storage directory: %w", err)
	}

	return &FileStorage{
		baseDir: baseDir,
	}, nil
}

// keyToPath converts a key to a file path
func (s *FileStorage) keyToPath(key string) string {
	// Replace invalid characters
	safe := strings.ReplaceAll(key, ":", "_")
	safe = strings.ReplaceAll(safe, "/", "_")
	return filepath.Join(s.baseDir, safe+".json")
}

// Get retrieves a value by key
func (s *FileStorage) Get(ctx context.Context, key string) ([]byte, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()

	path := s.keyToPath(key)
	data, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, ErrNotFound
		}
		return nil, fmt.Errorf("failed to read file: %w", err)
	}

	var item Item
	if err := json.Unmarshal(data, &item); err != nil {
		return nil, ErrInvalidData
	}

	// Check expiration
	if item.IsExpired() {
		_ = os.Remove(path)
		return nil, ErrNotFound
	}

	return item.Value, nil
}

// Set stores a value with the given key
func (s *FileStorage) Set(ctx context.Context, key string, value []byte) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	item := Item{
		Key:       key,
		Value:     value,
		CreatedAt: time.Now(),
		UpdatedAt: time.Now(),
	}

	data, err := json.MarshalIndent(item, "", "  ")
	if err != nil {
		return fmt.Errorf("failed to marshal item: %w", err)
	}

	path := s.keyToPath(key)
	if err := os.WriteFile(path, data, 0644); err != nil {
		return fmt.Errorf("failed to write file: %w", err)
	}

	return nil
}

// Delete removes a value by key
func (s *FileStorage) Delete(ctx context.Context, key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	path := s.keyToPath(key)
	if err := os.Remove(path); err != nil {
		if os.IsNotExist(err) {
			return nil // Already deleted
		}
		return fmt.Errorf("failed to delete file: %w", err)
	}

	return nil
}

// Exists checks if a key exists
func (s *FileStorage) Exists(ctx context.Context, key string) bool {
	s.mu.RLock()
	defer s.mu.RUnlock()

	path := s.keyToPath(key)
	_, err := os.Stat(path)
	return err == nil
}

// Keys returns all keys with the given prefix
func (s *FileStorage) Keys(ctx context.Context, prefix string) ([]string, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()

	entries, err := os.ReadDir(s.baseDir)
	if err != nil {
		return nil, fmt.Errorf("failed to read directory: %w", err)
	}

	var keys []string
	for _, entry := range entries {
		if entry.IsDir() {
			continue
		}

		name := entry.Name()
		if !strings.HasSuffix(name, ".json") {
			continue
		}

		// Remove .json extension
		key := name[:len(name)-5]

		// Check prefix
		if prefix != "" && !strings.HasPrefix(key, prefix) {
			continue
		}

		keys = append(keys, key)
	}

	return keys, nil
}

// Close closes the storage
func (s *FileStorage) Close() error {
	return nil
}

// FileStateStorage implements StateStorage using files
type FileStateStorage struct {
	*FileStorage
}

// NewFileStateStorage creates a new file-based state storage
func NewFileStateStorage(baseDir string) (*FileStateStorage, error) {
	fs, err := NewFileStorage(baseDir)
	if err != nil {
		return nil, err
	}

	return &FileStateStorage{FileStorage: fs}, nil
}

// GetState retrieves typed state
func (s *FileStateStorage) GetState(ctx context.Context, key string, v any) error {
	data, err := s.Get(ctx, key)
	if err != nil {
		return err
	}

	return json.Unmarshal(data, v)
}

// SetState stores typed state
func (s *FileStateStorage) SetState(ctx context.Context, key string, v any) error {
	data, err := json.Marshal(v)
	if err != nil {
		return fmt.Errorf("failed to marshal state: %w", err)
	}

	return s.Set(ctx, key, data)
}

// UpdateState atomically updates state
func (s *FileStateStorage) UpdateState(ctx context.Context, key string, fn func(current []byte) ([]byte, error)) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	// Read current value
	path := s.keyToPath(key)
	var current []byte

	data, err := os.ReadFile(path)
	if err == nil {
		var item Item
		if json.Unmarshal(data, &item) == nil {
			current = item.Value
		}
	}

	// Apply update
	newValue, err := fn(current)
	if err != nil {
		return err
	}

	// Write new value
	item := Item{
		Key:       key,
		Value:     newValue,
		CreatedAt: time.Now(),
		UpdatedAt: time.Now(),
	}

	newData, err := json.MarshalIndent(item, "", "  ")
	if err != nil {
		return fmt.Errorf("failed to marshal item: %w", err)
	}

	return os.WriteFile(path, newData, 0644)
}

// MemoryCache implements CacheStorage in memory
type MemoryCache struct {
	mu    sync.RWMutex
	items map[string]*cacheItem
}

type cacheItem struct {
	value     []byte
	expiresAt time.Time
}

// NewMemoryCache creates a new memory cache
func NewMemoryCache() *MemoryCache {
	c := &MemoryCache{
		items: make(map[string]*cacheItem),
	}

	// Start cleanup goroutine
	go c.cleanup()

	return c
}

// Get retrieves a cached value
func (c *MemoryCache) Get(ctx context.Context, key string) ([]byte, bool) {
	c.mu.RLock()
	defer c.mu.RUnlock()

	item, ok := c.items[key]
	if !ok {
		return nil, false
	}

	if !item.expiresAt.IsZero() && time.Now().After(item.expiresAt) {
		return nil, false
	}

	return item.value, true
}

// Set stores a value with TTL
func (c *MemoryCache) Set(ctx context.Context, key string, value []byte, ttl time.Duration) {
	c.mu.Lock()
	defer c.mu.Unlock()

	var expiresAt time.Time
	if ttl > 0 {
		expiresAt = time.Now().Add(ttl)
	}

	c.items[key] = &cacheItem{
		value:     value,
		expiresAt: expiresAt,
	}
}

// Delete removes a cached value
func (c *MemoryCache) Delete(ctx context.Context, key string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	delete(c.items, key)
}

// Clear removes all cached values
func (c *MemoryCache) Clear() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.items = make(map[string]*cacheItem)
}

func (c *MemoryCache) cleanup() {
	ticker := time.NewTicker(time.Minute)
	defer ticker.Stop()

	for range ticker.C {
		c.mu.Lock()
		now := time.Now()
		for key, item := range c.items {
			if !item.expiresAt.IsZero() && now.After(item.expiresAt) {
				delete(c.items, key)
			}
		}
		c.mu.Unlock()
	}
}
