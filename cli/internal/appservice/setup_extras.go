package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/dockerenv"
	"github.com/laborforge/cli/internal/tools/lifecycle"
)

// OllamaPreflightView reports host Ollama reachability and required model tags.
type OllamaPreflightView struct {
	Reachable bool     `json:"reachable"`
	OK        bool     `json:"ok"`
	Installed []string `json:"installed"`
	Missing   []string `json:"missing,omitempty"`
	Warning   string   `json:"warning,omitempty"`
	Error     string   `json:"error,omitempty"`
}

// ModelCatalogView lists models from the active provider for Setup dropdowns.
type ModelCatalogView struct {
	UseLocal      bool     `json:"use_local"`
	Provider      string   `json:"provider"`
	ProviderLabel string   `json:"provider_label"`
	Reachable     bool     `json:"reachable"`
	OK            bool     `json:"ok"`
	Missing       []string `json:"missing,omitempty"`
	Warning       string   `json:"warning,omitempty"`
	Error         string   `json:"error,omitempty"`
	TextModels    []string `json:"text_models"`
	VisionModels  []string `json:"vision_models"`
	EmbedModels   []string `json:"embed_models"`
}

// SecretsStatusView reports whether docker/.env exists (no secret values).
type SecretsStatusView struct {
	EnvFileExists bool   `json:"env_file_exists"`
	ManagedReady  bool   `json:"managed_ready"`
	Path          string `json:"path,omitempty"`
}

// OllamaPreflight checks host Ollama and required model tags for local dev.
func (s *Service) OllamaPreflight(ctx context.Context, textModel, visionModel, embedModel string, skipVision bool) (*OllamaPreflightView, error) {
	cat, err := s.ModelCatalog(ctx, true, textModel, visionModel, embedModel, skipVision)
	if err != nil {
		return nil, err
	}
	view := &OllamaPreflightView{
		Reachable: cat.Reachable,
		OK:        cat.OK,
		Missing:   cat.Missing,
		Warning:   cat.Warning,
		Error:     cat.Error,
	}
	if cat.Reachable {
		view.Installed = append(view.Installed, cat.TextModels...)
		view.Installed = append(view.Installed, cat.VisionModels...)
		view.Installed = append(view.Installed, cat.EmbedModels...)
	}
	return view, nil
}

// ModelCatalog returns provider-specific model lists for Setup dropdowns.
// When useLocalModels is false the view has UseLocal=false and empty lists
// (the UI should hide the model picker).
func (s *Service) ModelCatalog(ctx context.Context, useLocalModels bool, textModel, visionModel, embedModel string, skipVision bool) (*ModelCatalogView, error) {
	_ = ctx
	if !useLocalModels {
		return &ModelCatalogView{UseLocal: false}, nil
	}

	view := &ModelCatalogView{
		UseLocal:      true,
		Provider:      "ollama",
		ProviderLabel: "Ollama",
		Warning:       lifecycle.OllamaConcurrencyWarning(),
	}

	installed, reachable, err := listOllamaModels()
	view.Reachable = reachable
	if err != nil {
		view.Error = err.Error()
		return view, nil
	}
	view.TextModels, view.VisionModels, view.EmbedModels = categorizeOllamaModels(installed)
	view.OK, view.Missing = localModelsPreflight(textModel, visionModel, embedModel, skipVision, installed)
	return view, nil
}

func localModelsPreflight(textModel, visionModel, embedModel string, skipVision bool, installed []string) (bool, []string) {
	opts := lifecycle.LocalOllamaProfile()
	if textModel != "" {
		opts.LocalTextModel = textModel
	}
	if visionModel != "" {
		opts.LocalVisionModel = visionModel
	}
	if embedModel != "" {
		opts.LocalEmbedModel = embedModel
	}
	if skipVision {
		opts.SkipVision = true
	}
	required := opts.LocalRequiredModels()
	installedSet := make(map[string]bool, len(installed))
	for _, name := range installed {
		installedSet[name] = true
	}
	var missing []string
	for _, want := range required {
		if !modelTagInstalled(want, installedSet) {
			missing = append(missing, want)
		}
	}
	return len(missing) == 0, missing
}

func categorizeOllamaModels(names []string) (text, vision, embed []string) {
	for _, n := range names {
		lower := strings.ToLower(n)
		switch {
		case strings.Contains(lower, "embed"),
			strings.Contains(lower, "bge-"),
			strings.HasPrefix(lower, "bge"),
			strings.Contains(lower, "nomic-embed"):
			embed = append(embed, n)
		case strings.Contains(lower, "llava"),
			strings.Contains(lower, "moondream"),
			strings.Contains(lower, "bakllava"),
			strings.Contains(lower, "gemma"),
			strings.Contains(lower, "vision"):
			vision = append(vision, n)
		default:
			text = append(text, n)
		}
	}
	if len(embed) == 0 {
		embed = append([]string(nil), names...)
	}
	if len(vision) == 0 {
		vision = append([]string(nil), names...)
	}
	if len(text) == 0 {
		text = append([]string(nil), names...)
	}
	return text, vision, embed
}

// SecretsStatus reports whether the stack's docker/.env exists and has managed secrets.
func (s *Service) SecretsStatus(ctx context.Context) (*SecretsStatusView, error) {
	_ = ctx
	repo := s.repoRoot(ctx)
	if repo == "" {
		return &SecretsStatusView{}, nil
	}
	path := filepath.Join(repo, "docker", ".env")
	st, err := os.Stat(path)
	if err != nil {
		if os.IsNotExist(err) {
			return &SecretsStatusView{Path: path}, nil
		}
		return nil, err
	}
	ready := true
	data, err := os.ReadFile(path)
	if err == nil {
		for _, key := range dockerenv.ManagedSecrets {
			if !envFileHasKey(string(data), key) {
				ready = false
				break
			}
		}
	}
	return &SecretsStatusView{
		EnvFileExists: st.Mode().IsRegular(),
		ManagedReady:  ready,
		Path:          path,
	}, nil
}

// RunSmoke runs `lf tools run smoke` with streamed output, exclusively and
// through opTracker (durable log + reload recovery), like every other journey.
func (s *Service) RunSmoke(ctx context.Context, suite string, emit func(string)) (string, error) {
	if suite == "" {
		suite = "core"
	}
	release, err := s.excl.begin("a smoke run")
	if err != nil {
		return "", err
	}
	defer release()
	rec := s.ops.start("smoke", "Smoke suite: "+suite)
	log := func(l string) { rec(l); emit(l) }
	res, err := s.runSmoke(ctx, suite, log)
	s.ops.finish(err == nil && res == "done")
	return res, err
}

// runSmoke is the unguarded core, shared with RunReset's post-reset
// verification (which already holds the exclusive slot and its own op).
func (s *Service) runSmoke(ctx context.Context, suite string, emit func(string)) (string, error) {
	emit(fmt.Sprintf("Running smoke suite %q…", suite))
	return s.streamLF(ctx, []string{"tools", "run", "smoke", "suite=" + suite}, emit)
}

func listOllamaModels() (names []string, reachable bool, err error) {
	endpoint := benchEndpoint()
	client := &http.Client{Timeout: 15 * time.Second}
	resp, err := client.Get(endpoint + "/api/tags")
	if err != nil {
		return nil, false, fmt.Errorf("Ollama not reachable at %s — start with `ollama serve`", endpoint)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, true, fmt.Errorf("Ollama returned HTTP %d", resp.StatusCode)
	}
	var tags struct {
		Models []struct {
			Name string `json:"name"`
		} `json:"models"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&tags); err != nil {
		return nil, true, fmt.Errorf("could not parse Ollama /api/tags: %w", err)
	}
	for _, m := range tags.Models {
		names = append(names, m.Name)
	}
	return names, true, nil
}

func modelTagInstalled(required string, installed map[string]bool) bool {
	if installed[required] {
		return true
	}
	if !strings.Contains(required, ":") {
		prefix := required + ":"
		for name := range installed {
			if strings.HasPrefix(name, prefix) {
				return true
			}
		}
		return false
	}
	prefix := required + "-"
	for name := range installed {
		if strings.HasPrefix(name, prefix) {
			return true
		}
	}
	return false
}

func envFileHasKey(content, key string) bool {
	prefix := key + "="
	for _, line := range strings.Split(content, "\n") {
		line = strings.TrimSpace(line)
		if strings.HasPrefix(line, prefix) {
			val := strings.TrimSpace(strings.TrimPrefix(line, prefix))
			return val != ""
		}
	}
	return false
}
