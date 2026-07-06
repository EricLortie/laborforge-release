package packages

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"encoding/hex"
	"encoding/pem"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/secrets"
	"github.com/laborforge/cli/internal/tools"
)

// Default on-disk name for the pinned public root (committed / shipped to every
// node; the federation verifier prefers keys/manifest_root_public.pem). See
// docs/architecture/FEDERATION_IDENTITY_STANDARD.md and KEY_PROVISIONING.md.
const (
	rootPublicKeyName        = "manifest_root_public.pem"
	localPrivateKeyName      = "manifest_private.pem" // what package_sign_all signs with
	defaultGCPRootSecretName = "laborforge-manifest-root-private"
)

// generateRootKeypair makes an Ed25519 keypair in PEM forms compatible with the
// Python ManifestSigner (PKCS8 private, PKIX public) and the fingerprint scheme
// (sha256(raw pub)[:16]) used across the platform.
func generateRootKeypair() (privPEM, pubPEM []byte, fingerprint string, err error) {
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return nil, nil, "", err
	}
	privDER, err := x509.MarshalPKCS8PrivateKey(priv)
	if err != nil {
		return nil, nil, "", err
	}
	pubDER, err := x509.MarshalPKIXPublicKey(pub)
	if err != nil {
		return nil, nil, "", err
	}
	privPEM = pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: privDER})
	pubPEM = pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: pubDER})
	sum := sha256.Sum256(pub)
	fingerprint = hex.EncodeToString(sum[:])[:16]
	return privPEM, pubPEM, fingerprint, nil
}

// ProvisionRootKeyTool generates and provisions the platform RELEASE ROOT
// manifest signing key (trust model B). The public half is pinned on disk
// (manifest_root_public.pem); the private half is stored in a chosen secret
// backend (local file for dev; GCP Secret Manager for prod, escrowed off-box).
type ProvisionRootKeyTool struct{}

func (t *ProvisionRootKeyTool) Name() string { return "package_provision_root_key" }

func (t *ProvisionRootKeyTool) Description() string {
	return "Generate and provision the platform RELEASE ROOT manifest signing key (trust model B). " +
		"Writes the pinned public root to keys/manifest_root_public.pem and stores the private key in a " +
		"secret backend (local file, or GCP Secret Manager escrowed off-box). Generated host-side; no running stack required."
}

func (t *ProvisionRootKeyTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"backend": map[string]any{
				"type":        "string",
				"enum":        []string{"local", "gcp"},
				"description": "Where to store the PRIVATE key. 'local' = keys/manifest_private.pem (dev/release machine); 'gcp' = GCP Secret Manager (prod, escrowed).",
				"default":     "local",
			},
			"project":     map[string]any{"type": "string", "description": "GCP project id (required for backend=gcp)."},
			"region":      map[string]any{"type": "string", "description": "Optional GCP location for user-managed replication, e.g. northamerica-northeast1 (data residency). Empty = automatic."},
			"keys_dir":    map[string]any{"type": "string", "description": "Directory for the pinned public root.", "default": "keys"},
			"secret_name": map[string]any{"type": "string", "description": "Secret name for the private key in the gcp backend.", "default": defaultGCPRootSecretName},
			"force":       map[string]any{"type": "boolean", "description": "Overwrite/rotate an existing pinned root.", "default": false},
		},
	}
}

func (t *ProvisionRootKeyTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: false, // host-side keygen; no running stack needed
		RequiresAPI:    false,
		Dangerous:      true, // generates / can rotate a signing root of trust
	}
}

func (t *ProvisionRootKeyTool) Execute(args map[string]any) (*tools.Result, error) {
	backendKind, _ := args["backend"].(string)
	if backendKind == "" {
		backendKind = "local"
	}
	keysDir, _ := args["keys_dir"].(string)
	if keysDir == "" {
		keysDir = "keys"
	}
	project, _ := args["project"].(string)
	region, _ := args["region"].(string)
	secretName, _ := args["secret_name"].(string)
	if secretName == "" {
		secretName = defaultGCPRootSecretName
	}
	force, _ := args["force"].(bool)

	publicRootPath := filepath.Join(keysDir, rootPublicKeyName)
	if _, err := os.Stat(publicRootPath); err == nil && !force {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("a pinned root already exists at %s; use force=true to rotate it", publicRootPath),
		}, nil
	}

	backend, err := secrets.New(secrets.Config{Kind: backendKind, Dir: keysDir, Project: project, Region: region})
	if err != nil {
		return &tools.Result{Success: false, Error: err.Error()}, nil
	}

	privPEM, pubPEM, fingerprint, err := generateRootKeypair()
	if err != nil {
		return &tools.Result{Success: false, Error: fmt.Sprintf("keygen failed: %v", err)}, nil
	}

	// Pin the public root on disk (committed / shipped to every node).
	if err := os.MkdirAll(keysDir, 0o700); err != nil {
		return &tools.Result{Success: false, Error: err.Error()}, nil
	}
	if err := os.WriteFile(publicRootPath, pubPEM, 0o644); err != nil {
		return &tools.Result{Success: false, Error: fmt.Sprintf("write public root: %v", err)}, nil
	}

	// Store the private key in the backend.
	privName := localPrivateKeyName
	if backend.Kind() != "local" {
		privName = secretName
	}
	ref, err := backend.Put(privName, privPEM)
	if err != nil {
		return &tools.Result{Success: false, Error: fmt.Sprintf("store private key: %v", err)}, nil
	}

	var sb strings.Builder
	sb.WriteString("Release Root Signing Key Provisioned\n")
	sb.WriteString("====================================\n\n")
	sb.WriteString(fmt.Sprintf("Fingerprint:   %s\n", fingerprint))
	sb.WriteString(fmt.Sprintf("Public root:   %s  (pin / commit / ship to every node)\n", publicRootPath))
	sb.WriteString(fmt.Sprintf("Private key:   %s  (backend: %s)\n", ref, backend.Kind()))
	sb.WriteString("\nNext steps:\n")
	if backend.Kind() == "local" {
		sb.WriteString("  1. Run 'package_sign_all' to sign the canonical bundle with this root key.\n")
		sb.WriteString("  2. Commit keys/manifest_root_public.pem (NEVER the private key).\n")
	} else {
		sb.WriteString("  1. At release time, fetch the private key from the backend to sign the bundle;\n")
		sb.WriteString("     do not persist it on disk or on any VM.\n")
		sb.WriteString("  2. Commit/ship keys/manifest_root_public.pem to every node.\n")
	}
	sb.WriteString("  3. Ensure prod 'lf reset' is verify-only so it never re-signs over the root\n")
	sb.WriteString("     (see docs/architecture/KEY_PROVISIONING.md).\n")
	sb.WriteString("\nThe federation verifier prefers manifest_root_public.pem; once pinned, posture/\n")
	sb.WriteString("provenance verification reports root_pinned=true.\n")

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"fingerprint":      fingerprint,
			"public_root_path": publicRootPath,
			"private_ref":      ref,
			"backend":          backend.Kind(),
		},
	}, nil
}
