package packages

import (
	"crypto/ed25519"
	"crypto/x509"
	"encoding/pem"
	"os"
	"path/filepath"
	"testing"
)

func parsePrivPEM(t *testing.T, b []byte) ed25519.PrivateKey {
	t.Helper()
	blk, _ := pem.Decode(b)
	if blk == nil || blk.Type != "PRIVATE KEY" {
		t.Fatalf("private PEM block = %v", blk)
	}
	k, err := x509.ParsePKCS8PrivateKey(blk.Bytes)
	if err != nil {
		t.Fatalf("parse PKCS8: %v", err)
	}
	ed, ok := k.(ed25519.PrivateKey)
	if !ok {
		t.Fatal("not an ed25519 private key")
	}
	return ed
}

func parsePubPEM(t *testing.T, b []byte) ed25519.PublicKey {
	t.Helper()
	blk, _ := pem.Decode(b)
	if blk == nil || blk.Type != "PUBLIC KEY" {
		t.Fatalf("public PEM block = %v", blk)
	}
	k, err := x509.ParsePKIXPublicKey(blk.Bytes)
	if err != nil {
		t.Fatalf("parse PKIX: %v", err)
	}
	ed, ok := k.(ed25519.PublicKey)
	if !ok {
		t.Fatal("not an ed25519 public key")
	}
	return ed
}

func TestGenerateRootKeypair(t *testing.T) {
	privPEM, pubPEM, fp, err := generateRootKeypair()
	if err != nil {
		t.Fatalf("generateRootKeypair: %v", err)
	}
	if len(fp) != 16 {
		t.Fatalf("fingerprint = %q (want 16 hex chars)", fp)
	}

	priv := parsePrivPEM(t, privPEM)
	pub := parsePubPEM(t, pubPEM)

	// The public PEM is the private key's public half.
	if !priv.Public().(ed25519.PublicKey).Equal(pub) {
		t.Fatal("public key does not match private key")
	}

	// And the pair actually signs/verifies (sanity that PEM forms are usable).
	msg := []byte("federation root of trust")
	if !ed25519.Verify(pub, msg, ed25519.Sign(priv, msg)) {
		t.Fatal("sign/verify with generated keypair failed")
	}
}

func TestProvisionRootKeyLocal(t *testing.T) {
	keysDir := filepath.Join(t.TempDir(), "keys")
	tool := &ProvisionRootKeyTool{}

	res, err := tool.Execute(map[string]any{"backend": "local", "keys_dir": keysDir})
	if err != nil {
		t.Fatalf("Execute: %v", err)
	}
	if !res.Success {
		t.Fatalf("provision failed: %s", res.Error)
	}

	pubPath := filepath.Join(keysDir, "manifest_root_public.pem")
	privPath := filepath.Join(keysDir, "manifest_private.pem")
	pubBytes, err := os.ReadFile(pubPath)
	if err != nil {
		t.Fatalf("public root not written: %v", err)
	}
	privBytes, err := os.ReadFile(privPath)
	if err != nil {
		t.Fatalf("private key not written: %v", err)
	}

	// The pinned public root and the stored private key are a matching pair.
	priv := parsePrivPEM(t, privBytes)
	pub := parsePubPEM(t, pubBytes)
	if !priv.Public().(ed25519.PublicKey).Equal(pub) {
		t.Fatal("written public root does not match the stored private key")
	}

	data, _ := res.Data.(map[string]any)
	if data["backend"] != "local" {
		t.Fatalf("backend = %v", data["backend"])
	}
	if fp, _ := data["fingerprint"].(string); len(fp) != 16 {
		t.Fatalf("fingerprint = %v", data["fingerprint"])
	}

	// Re-provisioning without force must refuse (don't silently rotate the root).
	if again, _ := tool.Execute(map[string]any{"backend": "local", "keys_dir": keysDir}); again.Success {
		t.Fatal("expected refusal to overwrite an existing root without force")
	}
	// With force it rotates.
	if rot, _ := tool.Execute(map[string]any{"backend": "local", "keys_dir": keysDir, "force": true}); !rot.Success {
		t.Fatalf("force rotation failed: %s", rot.Error)
	}
}
