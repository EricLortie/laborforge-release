package lifecycle

// Pre-compose shared-secret resolver.
//
// Walks `imports/packages/mcp_servers/*/manifest.json` and for every
// `required_secrets` entry with `acquisition_method: "generate"`, ensures a
// stable value exists at the CLI/compose layer BEFORE `docker compose up`
// runs. The value flows into the running stack via `docker/.secrets.env`,
// which compose reads via env_file so both ends of the shared-secret JWT
// pair (api container + external MCP container) get the same value.
//
// The "two sides of the same secret" problem this solves:
//   1. The external MCP container (e.g. liminal-mcp) starts at `docker
//      compose up` time and reads LIMINAL_AUTH_SECRET from its env.
//   2. The Python seeder runs later, after the api container is healthy,
//      and reads the same env var inside the api container — persisting it
//      into ecosystem_secrets AND MCPServerInstance.secrets so the JWT
//      minter signs with the matching value.
// If those two reads get different values, every tool call fails with a
// JWT signature error. The .secrets.env file is the single source the CLI
// owns; compose interpolation puts the same value on every side.
//
// Persistence across resets:
//   - First reset on a fresh checkout: file doesn't exist, we mint each
//     `generate` secret, write to `docker/.secrets.env`, the seeder
//     mirrors into ecosystem_secrets.
//   - Subsequent resets: the file already exists, we re-export its values
//     so the container env stays stable. ecosystem_secrets in Postgres
//     also gets re-populated on each reset (it's wiped with the DB).
//   - The file is in .gitignore — secrets never leave the dev machine.
//   - Operators who want to provision their own value can either edit the
//     file directly OR set the env var in their shell before reset (the
//     CLI prefers an existing env-var value if present).

import (
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// SecretsEnvRelPath is where the CLI persists CLI-managed shared secrets,
// relative to the repo root. Compose reads this via env_file: clause on the
// services that need the secrets.
const SecretsEnvRelPath = "docker/.secrets.env"

// secretAcquisitionGenerate marks a secret whose value should be auto-minted
// at seed time. Any other value (including empty) is treated as "operator
// provides via env / .env file".
const secretAcquisitionGenerate = "generate"

// requiredSecretsManifest is the partial shape we parse from each MCP
// manifest to find auto-generate-style secrets. Other manifest fields are
// ignored at this layer (the LoadMCPManifestsFromPackages loader covers
// everything else).
type requiredSecretsManifest struct {
	PackageID       string                   `json:"package_id"`
	PackageType     string                   `json:"package_type"`
	RequiredSecrets []map[string]interface{} `json:"required_secrets"`
}

// ManifestSecret is one resolved secret ready to inject into compose. The
// caller exports each as an env var; compose's env_file picks them up.
type ManifestSecret struct {
	PackageID         string // Source package (e.g. "liminal-game")
	Key               string // Secret key declared in manifest (e.g. "LIMINAL_AUTH_SECRET")
	EnvVar            string // Env var name compose reads from (defaults to Key)
	Value             string // Resolved value
	AcquisitionMethod string // Method declared in manifest
	Source            string // "env" / "file" / "generated"
}

// ResolveManifestSecrets walks all MCP manifests and produces a list of
// secrets the CLI should inject into the compose process environment. For
// each `generate` secret it:
//   - Returns the value from the operator's environment if set
//   - Otherwise loads from docker/.secrets.env if present
//   - Otherwise generates a 32-byte URL-safe token and persists it
//
// The persisted file is created with mode 0600 (owner read/write only).
//
// Returns the resolved secrets in a stable order suitable for env var
// injection. Empty slice and nil error when no `generate` secrets exist or
// the imports tree can't be located.
func ResolveManifestSecrets() ([]ManifestSecret, error) {
	root := findRepoRoot()
	if root == "" {
		return nil, nil // No repo root → no secrets to resolve
	}

	manifestSecrets, err := scanManifestSecrets(root)
	if err != nil {
		return nil, fmt.Errorf("scan manifests: %w", err)
	}
	if len(manifestSecrets) == 0 {
		return nil, nil
	}

	secretsFile := filepath.Join(root, SecretsEnvRelPath)
	persisted, err := readSecretsEnvFile(secretsFile)
	if err != nil {
		return nil, fmt.Errorf("read %s: %w", secretsFile, err)
	}

	resolved := make([]ManifestSecret, 0, len(manifestSecrets))
	mutated := false
	for _, ms := range manifestSecrets {
		envVar := ms.EnvVar
		if envVar == "" {
			envVar = ms.Key
		}
		ms.EnvVar = envVar

		// 1. Operator's env wins (allows manual override / CI injection)
		if v, ok := os.LookupEnv(envVar); ok && v != "" {
			ms.Value = v
			ms.Source = "env"
			resolved = append(resolved, ms)
			continue
		}
		// 2. Previously-persisted value
		if v, ok := persisted[envVar]; ok && v != "" {
			ms.Value = v
			ms.Source = "file"
			resolved = append(resolved, ms)
			continue
		}
		// 3. Generate
		v, err := generateSecret()
		if err != nil {
			return nil, fmt.Errorf("generate secret for %s/%s: %w", ms.PackageID, ms.Key, err)
		}
		ms.Value = v
		ms.Source = "generated"
		persisted[envVar] = v
		mutated = true
		resolved = append(resolved, ms)
	}

	if mutated {
		if err := writeSecretsEnvFile(secretsFile, persisted); err != nil {
			return nil, fmt.Errorf("write %s: %w", secretsFile, err)
		}
	}

	sort.Slice(resolved, func(i, j int) bool {
		if resolved[i].PackageID != resolved[j].PackageID {
			return resolved[i].PackageID < resolved[j].PackageID
		}
		return resolved[i].Key < resolved[j].Key
	})
	return resolved, nil
}

// ApplyManifestSecretsToEnv merges resolved secrets onto an env slice
// (the format exec.Cmd.Env wants). Existing entries with the same key are
// dropped — the resolved value wins.
func ApplyManifestSecretsToEnv(base []string, secrets []ManifestSecret) []string {
	if len(secrets) == 0 {
		return base
	}
	overrides := make(map[string]string, len(secrets))
	for _, s := range secrets {
		if s.EnvVar == "" || s.Value == "" {
			continue
		}
		overrides[s.EnvVar] = s.Value
	}
	if len(overrides) == 0 {
		return base
	}
	out := make([]string, 0, len(base)+len(overrides))
	for _, kv := range base {
		eq := strings.IndexByte(kv, '=')
		if eq < 0 {
			out = append(out, kv)
			continue
		}
		if _, replace := overrides[kv[:eq]]; replace {
			continue
		}
		out = append(out, kv)
	}
	for k, v := range overrides {
		out = append(out, k+"="+v)
	}
	return out
}

// scanManifestSecrets walks imports/packages/mcp_servers/<id>/manifest.json
// and returns every required_secrets entry with acquisition_method=generate.
// Non-generate entries are intentionally ignored — they're the operator's
// responsibility to populate via env or platform secrets API.
func scanManifestSecrets(repoRoot string) ([]ManifestSecret, error) {
	serversDir := filepath.Join(repoRoot, "imports", "packages", "mcp_servers")
	entries, err := os.ReadDir(serversDir)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, nil
		}
		return nil, err
	}

	var out []ManifestSecret
	for _, entry := range entries {
		if !entry.IsDir() {
			continue
		}
		if name := entry.Name(); len(name) == 0 || name[0] == '.' || name[0] == '_' {
			continue
		}
		manifestPath := filepath.Join(serversDir, entry.Name(), "manifest.json")
		data, err := os.ReadFile(manifestPath)
		if err != nil {
			continue // No manifest = not a package, skip silently
		}
		var m requiredSecretsManifest
		if err := json.Unmarshal(data, &m); err != nil {
			return nil, fmt.Errorf("parse %s: %w", manifestPath, err)
		}
		if m.PackageType != "mcp_server" {
			continue
		}
		for _, secret := range m.RequiredSecrets {
			method, _ := secret["acquisition_method"].(string)
			if strings.ToLower(method) != secretAcquisitionGenerate {
				continue
			}
			key, _ := secret["key"].(string)
			if key == "" {
				if n, ok := secret["name"].(string); ok {
					key = n
				}
			}
			if key == "" {
				continue
			}
			envVar, _ := secret["env_var"].(string)
			if envVar == "" {
				envVar = key
			}
			out = append(out, ManifestSecret{
				PackageID:         m.PackageID,
				Key:               key,
				EnvVar:            envVar,
				AcquisitionMethod: method,
			})
		}
	}
	return out, nil
}

// readSecretsEnvFile parses docker/.secrets.env as `KEY=value` lines.
// Missing file returns (nil, nil); malformed lines are skipped with a
// warning to stderr.
func readSecretsEnvFile(path string) (map[string]string, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			return make(map[string]string), nil
		}
		return nil, err
	}
	out := make(map[string]string)
	for _, line := range strings.Split(string(data), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		eq := strings.IndexByte(line, '=')
		if eq <= 0 {
			fmt.Fprintf(os.Stderr, "[manifest-secrets] skipping malformed line in %s: %q\n", path, line)
			continue
		}
		out[line[:eq]] = line[eq+1:]
	}
	return out, nil
}

// writeSecretsEnvFile writes the map back as `KEY=value` lines with a
// header explaining what the file is. Mode 0600 — owner-only.
//
// We intentionally don't quote values: the only writers are the CLI
// (random base64 tokens with no special chars) and the operator (who
// should know what they're doing). Compose's env_file parser handles
// unquoted values fine.
func writeSecretsEnvFile(path string, values map[string]string) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	var sb strings.Builder
	sb.WriteString("# CLI-managed shared secrets for MCP server containers.\n")
	sb.WriteString("# DO NOT EDIT BY HAND unless you know what you're doing — the CLI\n")
	sb.WriteString("# preserves operator-edited values across runs.\n")
	sb.WriteString("# This file is gitignored; secrets never leave the dev machine.\n")
	sb.WriteString("# Generated by lifecycle.ResolveManifestSecrets at reset/up time.\n")
	keys := make([]string, 0, len(values))
	for k := range values {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		sb.WriteString(k)
		sb.WriteByte('=')
		sb.WriteString(values[k])
		sb.WriteByte('\n')
	}
	return os.WriteFile(path, []byte(sb.String()), 0o600)
}

// generateSecret returns 32 random bytes encoded as URL-safe base64
// without padding. Matches the Python side's `secrets.token_urlsafe(32)`
// shape — high-entropy, fits comfortably in a JWT signing key slot.
func generateSecret() (string, error) {
	buf := make([]byte, 32)
	if _, err := rand.Read(buf); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(buf), nil
}
