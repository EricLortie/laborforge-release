// Package secrets is a small, reusable backend abstraction for storing and
// retrieving named platform secrets (signing keys, shared secrets, …).
//
// Its first consumer is the federation manifest *release root* signing key
// (trust model B in docs/architecture/FEDERATION_IDENTITY_STANDARD.md): the
// private half must live off-box (a secret manager), never committed and never
// a plaintext file on a prod VM. The same abstraction is intended for other
// platform secrets as the need arises (APP_SECRET, AUTH_SECRET,
// INTERNAL_SERVICE_JWT_SECRET, per-instance keys), so the provisioning UX and
// custody story are uniform rather than ad hoc.
package secrets

import (
	"fmt"
	"os"
	"path/filepath"
)

// Backend stores and retrieves named secret values.
type Backend interface {
	// Kind is a stable identifier for the backend ("local", "gcp-secret-manager").
	Kind() string
	// Put stores value under name, returning an opaque reference (a path, a
	// resource id, …) the operator can record.
	Put(name string, value []byte) (ref string, err error)
	// Get returns the latest value stored under name.
	Get(name string) ([]byte, error)
	// Exists reports whether a secret is already stored under name.
	Exists(name string) (bool, error)
}

// Config selects and parameterises a Backend.
type Config struct {
	Kind    string // "local" (default) | "gcp" / "gcp-secret-manager"
	Dir     string // local: directory to store files in
	Project string // gcp: project id
	Region  string // gcp: optional location for user-managed replication (e.g. "northamerica-northeast1" for Canada). Empty → automatic replication.
}

// New constructs the Backend described by cfg.
func New(cfg Config) (Backend, error) {
	switch cfg.Kind {
	case "", "local":
		dir := cfg.Dir
		if dir == "" {
			dir = "keys"
		}
		return &LocalFileBackend{Dir: dir}, nil
	case "gcp", "gcp-secret-manager":
		if cfg.Project == "" {
			return nil, fmt.Errorf("the gcp secret backend requires a project id")
		}
		return NewGCPSecretManager(cfg.Project, cfg.Region), nil
	default:
		return nil, fmt.Errorf("unknown secret backend %q (want: local, gcp)", cfg.Kind)
	}
}

// LocalFileBackend stores each secret as a 0600 file under Dir. Suitable for
// dev and for the operator's machine; NOT for storing a private key on a
// shared/prod host.
type LocalFileBackend struct {
	Dir string
}

func (b *LocalFileBackend) Kind() string { return "local" }

func (b *LocalFileBackend) pathFor(name string) string {
	return filepath.Join(b.Dir, name)
}

func (b *LocalFileBackend) Put(name string, value []byte) (string, error) {
	if err := os.MkdirAll(b.Dir, 0o700); err != nil {
		return "", fmt.Errorf("create secrets dir: %w", err)
	}
	p := b.pathFor(name)
	if err := os.WriteFile(p, value, 0o600); err != nil {
		return "", fmt.Errorf("write secret %s: %w", name, err)
	}
	return p, nil
}

func (b *LocalFileBackend) Get(name string) ([]byte, error) {
	return os.ReadFile(b.pathFor(name))
}

func (b *LocalFileBackend) Exists(name string) (bool, error) {
	_, err := os.Stat(b.pathFor(name))
	if err == nil {
		return true, nil
	}
	if os.IsNotExist(err) {
		return false, nil
	}
	return false, err
}
