package lifecycle

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"
)

// LocalModelsRequiredModels is the FALLBACK set the pre-flight checks when the
// caller passes no explicit list (see CheckLocalModelsPreflight). These are the
// overlay DEFAULTS — keep in lockstep with the DEFAULT_LOCAL_* constants in
// modules/local_models_overlay.py. The reset normally passes
// ResetOptions.LocalRequiredModels() instead, which honors operator overrides
// (and drops the vision model when vision is disabled).
//
// Embeddings are intentionally NOT in this list — a missing embed model
// degrades memory rather than breaking the seed, and minimal local stacks skip
// RAG entirely.
var LocalModelsRequiredModels = []string{
	"qwen3:8b",  // text_generation (standard tier) — think=false forced at runtime
	"qwen3:4b",  // background_text_generation (economy/utility tier)
	"gemma3:4b", // vision_analysis
	// The reasoning (heavy) tier defaults to the standard qwen3:8b above — admin
	// just needs a bigger num_ctx, not a bigger model — so it adds nothing to
	// this list. Only an operator who overrides it to qwen3:30b-a3b (~18 GB,
	// ≥16 GB VRAM) pulls that tag, and even then heavy agents fall back to the
	// standard model if it's absent (see assign_agent_local_models) — never a
	// broken seed. Embeddings (bge-m3) likewise excluded.
}

// LocalModelsOllamaURL is the Ollama endpoint as seen from the host
// (where the CLI runs). The seeder inside the API container talks to
// `host.docker.internal:11434`, but here we check from outside Docker.
const LocalModelsOllamaURL = "http://localhost:11434"

// ollamaTagsResponse mirrors the relevant subset of `GET /api/tags`.
type ollamaTagsResponse struct {
	Models []struct {
		Name string `json:"name"`
	} `json:"models"`
}

// CheckLocalModelsPreflight verifies that Ollama is reachable on the host AND
// that every tag in `required` (the overlay's configured models — see
// ResetOptions.LocalRequiredModels) is already pulled. An empty `required`
// falls back to LocalModelsRequiredModels. Returns nil on success, or an error
// whose message is suitable for direct display to the operator (includes the
// exact `ollama pull` commands needed).
func CheckLocalModelsPreflight(required []string) error {
	if len(required) == 0 {
		required = LocalModelsRequiredModels
	}
	client := &http.Client{Timeout: 30 * time.Second}

	resp, err := client.Get(LocalModelsOllamaURL + "/api/tags")
	if err != nil {
		return fmt.Errorf(
			"Ollama not reachable at %s — start it with `ollama serve` "+
				"(verify with `ollama list`). Underlying error: %w",
			LocalModelsOllamaURL, err,
		)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf(
			"Ollama returned HTTP %d at %s — is the daemon healthy?",
			resp.StatusCode, LocalModelsOllamaURL,
		)
	}

	var tags ollamaTagsResponse
	if err := json.NewDecoder(resp.Body).Decode(&tags); err != nil {
		return fmt.Errorf("could not parse Ollama /api/tags response: %w", err)
	}

	installed := make(map[string]bool, len(tags.Models))
	for _, m := range tags.Models {
		installed[m.Name] = true
	}

	var missing []string
	for _, want := range required {
		if !modelInstalled(want, installed) {
			missing = append(missing, want)
		}
	}

	if len(missing) > 0 {
		var pullCmds []string
		for _, m := range missing {
			pullCmds = append(pullCmds, fmt.Sprintf("  ollama pull %s", m))
		}
		return fmt.Errorf(
			"Ollama is reachable but missing %d required model(s): %s\n"+
				"Pull them first:\n%s",
			len(missing),
			strings.Join(missing, ", "),
			strings.Join(pullCmds, "\n"),
		)
	}

	return nil
}

// OllamaConcurrencyWarning returns operator guidance (or "" when the setting is
// already adequate) about the Ollama daemon's max-loaded-models limit.
//
// Local mode runs TWO models at once: an interactive chat model and a
// background embedding model (bge-m3, feeding memory + RAG). Ollama keeps only
// ONE model resident by default under VRAM pressure — on a ~8 GB GPU it
// computes OLLAMA_MAX_LOADED_MODELS=1 — so loading the embedder evicts the chat
// model (and vice-versa). The embedding call then stalls behind an
// eviction/reload war: observed as /api/embeddings hanging 90-120 s while chat
// was active, which silently degrades memory/RAG to "memory hit rate 0%".
//
// The runtime overlay already pins the embedder to CPU (num_gpu=0) so it
// doesn't fight for VRAM, but that's only half the fix: the daemon must also be
// allowed to hold >=2 models so the CPU embedder and GPU chat model coexist.
//
// Best-effort + non-fatal: this reads the OLLAMA_MAX_LOADED_MODELS env var the
// CLI host sees. The running daemon may have been started with a different
// value, so the guidance says to set it AND restart Ollama. Unset or "1" -> a
// warning string; ">=2" -> "" (silent).
func OllamaConcurrencyWarning() string {
	raw := strings.TrimSpace(os.Getenv("OLLAMA_MAX_LOADED_MODELS"))
	if n, err := strconv.Atoi(raw); err == nil && n >= 2 {
		return ""
	}
	return "Ollama may keep only one model loaded at a time (OLLAMA_MAX_LOADED_MODELS " +
		"is unset or 1). Local mode needs the chat model AND the embedding model " +
		"resident together — otherwise embeddings stall and memory/RAG degrade " +
		"silently (\"memory hit rate 0%\"). Fix: set OLLAMA_MAX_LOADED_MODELS=2 " +
		"(setx OLLAMA_MAX_LOADED_MODELS 2 on Windows) and restart Ollama before seeding."
}

// modelInstalled returns true when an installed model name matches the
// required tag exactly, or has it as a `<required>:` prefix. This accepts
// both bare names ("bge-m3" matches "bge-m3:latest") and explicit tags
// ("qwen2.5:14b" matches "qwen2.5:14b" or "qwen2.5:14b-q4_K_M").
func modelInstalled(required string, installed map[string]bool) bool {
	if installed[required] {
		return true
	}
	// Accept any tag of the bare name (e.g. "bge-m3" → "bge-m3:latest").
	if !strings.Contains(required, ":") {
		bareWithColon := required + ":"
		for name := range installed {
			if strings.HasPrefix(name, bareWithColon) {
				return true
			}
		}
		return false
	}
	// Accept refined tags of an explicit pin (e.g. "qwen3:8b" → "qwen3:8b-q4_K_M").
	pinWithDash := required + "-"
	for name := range installed {
		if strings.HasPrefix(name, pinWithDash) {
			return true
		}
	}
	return false
}
