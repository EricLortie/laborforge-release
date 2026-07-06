package appservice

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"gopkg.in/yaml.v3"
)

// The Console's Setup flow lets the operator pick a cloud LLM provider and paste
// a key BEFORE the reset seeds. Keys land in config/api_keys.yaml — the seed-time
// store the reset reads (values of "placeholder" mean "not configured"). This is
// deliberately the seed-time file, not the runtime ecosystem_secrets table: at
// setup time the stack isn't up yet, so the key has to be on disk for the seeder
// to pick it up when the platform first comes online.

// ProviderView is one LLM provider and whether it has a real key on disk.
type ProviderView struct {
	Name       string `json:"name"`  // openrouter | anthropic | openai | gemini
	Label      string `json:"label"` // display name
	Hint       string `json:"hint"`  // one-line orientation
	Configured bool   `json:"configured"`
}

// ProvidersStatusView is the cloud-provider key state for the Setup panel.
type ProvidersStatusView struct {
	Path      string         `json:"path"`
	Exists    bool           `json:"exists"`
	Providers []ProviderView `json:"providers"`
}

// llmProviders is the curated cloud LLM set the Setup panel offers. OpenRouter
// leads because one key reaches many models.
var llmProviders = []struct{ name, label, hint string }{
	{"openrouter", "OpenRouter", "One key, many models — recommended"},
	{"anthropic", "Anthropic", "Claude models"},
	{"openai", "OpenAI", "GPT models"},
	{"gemini", "Gemini", "Google Gemini models"},
}

func isKnownProvider(name string) bool {
	for _, p := range llmProviders {
		if p.name == name {
			return true
		}
	}
	return false
}

func (s *Service) apiKeysPath(ctx context.Context) string {
	repo := s.repoRoot(ctx)
	if repo == "" {
		return ""
	}
	return filepath.Join(repo, "config", "api_keys.yaml")
}

// isRealKey reports whether a value is a genuine key vs the template placeholder.
func isRealKey(v string) bool {
	v = strings.TrimSpace(v)
	return v != "" && !strings.EqualFold(v, "placeholder")
}

// ProvidersStatus reports which cloud LLM providers have a real key configured.
func (s *Service) ProvidersStatus(ctx context.Context) (*ProvidersStatusView, error) {
	path := s.apiKeysPath(ctx)
	v := &ProvidersStatusView{Path: path}
	var doc map[string]any
	if path != "" {
		if data, err := os.ReadFile(path); err == nil {
			v.Exists = true
			_ = yaml.Unmarshal(data, &doc)
		}
	}
	for _, p := range llmProviders {
		configured := false
		if blk, ok := doc[p.name].(map[string]any); ok {
			if k, ok := blk["api_key"].(string); ok {
				configured = isRealKey(k)
			}
		}
		v.Providers = append(v.Providers, ProviderView{
			Name: p.name, Label: p.label, Hint: p.hint, Configured: configured,
		})
	}
	return v, nil
}

// SetProviderKey writes a real api_key for one provider into config/api_keys.yaml,
// preserving every other line (comments, other providers, ordering). The file is
// created from the template first if absent. The value is never echoed back.
func (s *Service) SetProviderKey(ctx context.Context, provider, key string) error {
	provider = strings.ToLower(strings.TrimSpace(provider))
	if !isKnownProvider(provider) {
		return fmt.Errorf("unknown provider %q", provider)
	}
	if strings.TrimSpace(key) == "" {
		return fmt.Errorf("the API key is empty")
	}
	path := s.apiKeysPath(ctx)
	if path == "" {
		return fmt.Errorf("could not locate config/api_keys.yaml — this needs the source checkout")
	}
	if !fileExists(path) {
		tmpl := filepath.Join(filepath.Dir(path), "api_keys_template.yaml")
		if !fileExists(tmpl) {
			return fmt.Errorf("config/api_keys_template.yaml is missing — cannot create api_keys.yaml")
		}
		data, err := os.ReadFile(tmpl)
		if err != nil {
			return err
		}
		if err := os.WriteFile(path, data, 0o600); err != nil {
			return err
		}
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	updated, ok := setProviderAPIKey(string(data), provider, strings.TrimSpace(key))
	if !ok {
		return fmt.Errorf("could not find a %q: api_key: block in api_keys.yaml to update", provider)
	}
	return writeFileAtomic(path, []byte(updated), 0o600)
}

// setProviderAPIKey does a surgical line edit: find the top-level `<provider>:`
// block, then its first `api_key:` line, and replace only that value. Everything
// else (comments, other keys, formatting) is preserved verbatim.
func setProviderAPIKey(content, provider, key string) (string, bool) {
	head := provider + ":"
	lines := strings.Split(content, "\n")
	inBlock := false
	for i := range lines {
		l := strings.TrimRight(lines[i], "\r")
		topLevel := len(l) > 0 && l[0] != ' ' && l[0] != '\t' && l[0] != '#'
		if !inBlock {
			if topLevel && strings.HasPrefix(l, head) {
				// boundary check so "openai:" doesn't match "openai_api_key:"
				rest := l[len(head):]
				if rest == "" || rest[0] == ' ' || rest[0] == '\t' || rest[0] == '#' {
					inBlock = true
				}
			}
			continue
		}
		if topLevel { // reached the next top-level key without an api_key line
			return content, false
		}
		ts := strings.TrimSpace(l)
		if strings.HasPrefix(ts, "api_key:") {
			indent := l[:len(l)-len(strings.TrimLeft(l, " \t"))]
			lines[i] = indent + `api_key: "` + strings.ReplaceAll(key, `"`, `\"`) + `"`
			return strings.Join(lines, "\n"), true
		}
	}
	return content, false
}

// writeFileAtomic writes via a temp file + rename so a crash can't truncate the
// existing config.
func writeFileAtomic(path string, data []byte, perm os.FileMode) error {
	tmp, err := os.CreateTemp(filepath.Dir(path), ".apikeys-*.tmp")
	if err != nil {
		return err
	}
	tmpPath := tmp.Name()
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		_ = os.Remove(tmpPath)
		return err
	}
	if err := tmp.Sync(); err != nil {
		_ = tmp.Close()
		_ = os.Remove(tmpPath)
		return err
	}
	if err := tmp.Close(); err != nil {
		_ = os.Remove(tmpPath)
		return err
	}
	_ = os.Chmod(tmpPath, perm)
	if err := os.Rename(tmpPath, path); err != nil {
		_ = os.Remove(tmpPath)
		return err
	}
	return nil
}
