package storage

import (
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestFileStorage(t *testing.T) {
	// Create temp directory
	tmpDir, err := os.MkdirTemp("", "storage_test")
	if err != nil {
		t.Fatalf("Failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tmpDir)

	storage, err := NewFileStorage(tmpDir)
	if err != nil {
		t.Fatalf("Failed to create storage: %v", err)
	}

	ctx := context.Background()

	// Test Set and Get
	t.Run("SetAndGet", func(t *testing.T) {
		err := storage.Set(ctx, "test-key", []byte("test-value"))
		if err != nil {
			t.Fatalf("Set failed: %v", err)
		}

		data, err := storage.Get(ctx, "test-key")
		if err != nil {
			t.Fatalf("Get failed: %v", err)
		}

		if string(data) != "test-value" {
			t.Errorf("Expected 'test-value', got '%s'", string(data))
		}
	})

	// Test Exists
	t.Run("Exists", func(t *testing.T) {
		if !storage.Exists(ctx, "test-key") {
			t.Error("Expected key to exist")
		}

		if storage.Exists(ctx, "nonexistent") {
			t.Error("Expected key to not exist")
		}
	})

	// Test Delete
	t.Run("Delete", func(t *testing.T) {
		err := storage.Delete(ctx, "test-key")
		if err != nil {
			t.Fatalf("Delete failed: %v", err)
		}

		if storage.Exists(ctx, "test-key") {
			t.Error("Expected key to be deleted")
		}
	})

	// Test Get nonexistent
	t.Run("GetNotFound", func(t *testing.T) {
		_, err := storage.Get(ctx, "nonexistent")
		if err != ErrNotFound {
			t.Errorf("Expected ErrNotFound, got %v", err)
		}
	})

	// Test Keys
	t.Run("Keys", func(t *testing.T) {
		storage.Set(ctx, "prefix_a", []byte("a"))
		storage.Set(ctx, "prefix_b", []byte("b"))
		storage.Set(ctx, "other_c", []byte("c"))

		keys, err := storage.Keys(ctx, "prefix_")
		if err != nil {
			t.Fatalf("Keys failed: %v", err)
		}

		if len(keys) != 2 {
			t.Errorf("Expected 2 keys, got %d", len(keys))
		}
	})
}

func TestFileStateStorage(t *testing.T) {
	tmpDir, err := os.MkdirTemp("", "state_test")
	if err != nil {
		t.Fatalf("Failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tmpDir)

	storage, err := NewFileStateStorage(tmpDir)
	if err != nil {
		t.Fatalf("Failed to create storage: %v", err)
	}

	ctx := context.Background()

	// Test typed state
	t.Run("TypedState", func(t *testing.T) {
		type Config struct {
			Name    string `json:"name"`
			Version int    `json:"version"`
		}

		original := Config{Name: "test", Version: 1}
		err := storage.SetState(ctx, "config", &original)
		if err != nil {
			t.Fatalf("SetState failed: %v", err)
		}

		var retrieved Config
		err = storage.GetState(ctx, "config", &retrieved)
		if err != nil {
			t.Fatalf("GetState failed: %v", err)
		}

		if retrieved.Name != original.Name || retrieved.Version != original.Version {
			t.Errorf("State mismatch: got %+v, want %+v", retrieved, original)
		}
	})

	// Test UpdateState
	t.Run("UpdateState", func(t *testing.T) {
		storage.Set(ctx, "counter", []byte("1"))

		err := storage.UpdateState(ctx, "counter", func(current []byte) ([]byte, error) {
			return []byte("2"), nil
		})
		if err != nil {
			t.Fatalf("UpdateState failed: %v", err)
		}

		data, _ := storage.Get(ctx, "counter")
		if string(data) != "2" {
			t.Errorf("Expected '2', got '%s'", string(data))
		}
	})
}

func TestMemoryCache(t *testing.T) {
	cache := NewMemoryCache()
	ctx := context.Background()

	// Test basic Set/Get
	t.Run("SetAndGet", func(t *testing.T) {
		cache.Set(ctx, "key", []byte("value"), time.Minute)

		data, ok := cache.Get(ctx, "key")
		if !ok {
			t.Error("Expected key to exist")
		}
		if string(data) != "value" {
			t.Errorf("Expected 'value', got '%s'", string(data))
		}
	})

	// Test expiration
	t.Run("Expiration", func(t *testing.T) {
		cache.Set(ctx, "expiring", []byte("value"), 10*time.Millisecond)

		// Should exist initially
		_, ok := cache.Get(ctx, "expiring")
		if !ok {
			t.Error("Expected key to exist initially")
		}

		// Wait for expiration
		time.Sleep(20 * time.Millisecond)

		// Should be expired
		_, ok = cache.Get(ctx, "expiring")
		if ok {
			t.Error("Expected key to be expired")
		}
	})

	// Test Delete
	t.Run("Delete", func(t *testing.T) {
		cache.Set(ctx, "to_delete", []byte("value"), time.Minute)
		cache.Delete(ctx, "to_delete")

		_, ok := cache.Get(ctx, "to_delete")
		if ok {
			t.Error("Expected key to be deleted")
		}
	})

	// Test Clear
	t.Run("Clear", func(t *testing.T) {
		cache.Set(ctx, "key1", []byte("value1"), time.Minute)
		cache.Set(ctx, "key2", []byte("value2"), time.Minute)

		cache.Clear()

		_, ok1 := cache.Get(ctx, "key1")
		_, ok2 := cache.Get(ctx, "key2")
		if ok1 || ok2 {
			t.Error("Expected cache to be cleared")
		}
	})
}

func TestKeyringStorage(t *testing.T) {
	tmpDir, err := os.MkdirTemp("", "keyring_test")
	if err != nil {
		t.Fatalf("Failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tmpDir)

	storage, err := NewKeyringStorage("test-service", tmpDir)
	if err != nil {
		t.Fatalf("Failed to create keyring storage: %v", err)
	}
	defer storage.Close()

	ctx := context.Background()

	// Test basic secret operations
	t.Run("SetAndGetSecret", func(t *testing.T) {
		err := storage.SetSecret(ctx, "provider", "api_key", "secret-value")
		if err != nil {
			t.Fatalf("SetSecret failed: %v", err)
		}

		value, err := storage.GetSecret(ctx, "provider", "api_key")
		if err != nil {
			t.Fatalf("GetSecret failed: %v", err)
		}

		if value != "secret-value" {
			t.Errorf("Expected 'secret-value', got '%s'", value)
		}
	})

	// Test Delete
	t.Run("DeleteSecret", func(t *testing.T) {
		storage.SetSecret(ctx, "provider", "to_delete", "value")
		storage.DeleteSecret(ctx, "provider", "to_delete")

		_, err := storage.GetSecret(ctx, "provider", "to_delete")
		if err != ErrNotFound {
			t.Errorf("Expected ErrNotFound, got %v", err)
		}
	})
}

func TestCredentialStore(t *testing.T) {
	tmpDir, err := os.MkdirTemp("", "cred_test")
	if err != nil {
		t.Fatalf("Failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tmpDir)

	keyring, err := NewKeyringStorage("test-service", tmpDir)
	if err != nil {
		t.Fatalf("Failed to create keyring: %v", err)
	}
	defer keyring.Close()

	store := NewCredentialStore(keyring, "provider")
	ctx := context.Background()

	// Test API key storage
	t.Run("APIKey", func(t *testing.T) {
		err := store.SetAPIKey(ctx, "openai", "sk-test-123")
		if err != nil {
			t.Fatalf("SetAPIKey failed: %v", err)
		}

		key, err := store.GetAPIKey(ctx, "openai")
		if err != nil {
			t.Fatalf("GetAPIKey failed: %v", err)
		}

		if key != "sk-test-123" {
			t.Errorf("Expected 'sk-test-123', got '%s'", key)
		}
	})

	// Test full credential
	t.Run("Credential", func(t *testing.T) {
		cred := &Credential{
			Username: "user",
			Password: "pass",
			Metadata: map[string]string{"org": "test"},
		}

		err := store.Set(ctx, "service", cred)
		if err != nil {
			t.Fatalf("Set failed: %v", err)
		}

		retrieved, err := store.Get(ctx, "service")
		if err != nil {
			t.Fatalf("Get failed: %v", err)
		}

		if retrieved.Username != cred.Username {
			t.Errorf("Username mismatch: got %s, want %s", retrieved.Username, cred.Username)
		}
	})
}

func TestDefaultDirectories(t *testing.T) {
	// These should not panic
	storageDir := DefaultStorageDir()
	cacheDir := DefaultCacheDir()
	dataDir := DefaultDataDir()

	if storageDir == "" {
		t.Error("DefaultStorageDir returned empty string")
	}
	if cacheDir == "" {
		t.Error("DefaultCacheDir returned empty string")
	}
	if dataDir == "" {
		t.Error("DefaultDataDir returned empty string")
	}
}

func TestStorageManager(t *testing.T) {
	tmpDir, err := os.MkdirTemp("", "manager_test")
	if err != nil {
		t.Fatalf("Failed to create temp dir: %v", err)
	}
	defer os.RemoveAll(tmpDir)

	primary, _ := NewFileStorage(filepath.Join(tmpDir, "primary"))
	secrets, _ := NewKeyringStorage("test", filepath.Join(tmpDir, "secrets"))
	cache := NewMemoryCache()
	state, _ := NewFileStateStorage(filepath.Join(tmpDir, "state"))

	manager := NewManager(
		WithPrimary(primary),
		WithSecrets(secrets),
		WithCache(cache),
		WithState(state),
	)

	if manager.Primary() == nil {
		t.Error("Expected primary storage")
	}
	if manager.Secrets() == nil {
		t.Error("Expected secrets storage")
	}
	if manager.Cache() == nil {
		t.Error("Expected cache storage")
	}
	if manager.State() == nil {
		t.Error("Expected state storage")
	}

	if err := manager.Close(); err != nil {
		t.Errorf("Close failed: %v", err)
	}
}
