package appservice

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// Local-model benchmark — a deliberately small, self-contained probe wired to the
// Overview "Benchmark" button. It measures the ONE metric a napping laptop can't
// corrupt: per-generation throughput from Ollama's own reported timing
// (eval_count / eval_duration), NOT a wall-clock window. Passive telemetry can't
// help here — unified_cost_records.duration_seconds is null for local calls — so
// we probe Ollama directly with a fixed prompt set and grade a couple of the
// quality signals we've actually seen regress on 4b (empty responses, <think>
// leakage, JSON-contract adherence). Full raw runs are written to a gitignored
// file for offline analysis; this is a hack MVP, not the eval-pipeline harness in
// docs/plans/MODEL_BENCHMARKS.md — it needs no seeded stack, just Ollama.

// benchEndpoint is where the host-side Console reaches Ollama (override with
// OLLAMA_HOST / LF_OLLAMA_ENDPOINT for a non-default port).
func benchEndpoint() string {
	for _, k := range []string{"LF_OLLAMA_ENDPOINT", "OLLAMA_HOST"} {
		if v := strings.TrimSpace(os.Getenv(k)); v != "" {
			if !strings.HasPrefix(v, "http") {
				v = "http://" + v
			}
			return strings.TrimRight(v, "/")
		}
	}
	return "http://127.0.0.1:11434"
}

// benchPrompts is the fixed, standardized corpus. Small on purpose (fast button):
// one reasoning task, one persona task, one strict-JSON task (the 4b weak spot).
var benchPrompts = []struct{ Name, Prompt string }{
	{"reasoning", "You are an operations analyst. In 2-3 sentences, propose one concrete, specific improvement to a local AI agent platform that keeps stalling at 0 tokens/sec. Be actionable, no preamble."},
	{"persona", "You are a warm host in a quiet online commons. Someone just joined and hasn't spoken. Write ONE brief, welcoming message (1-2 sentences) that invites without hovering."},
	{"structured", "Return ONLY a compact JSON object with keys \"summary\" (string, <=12 words) and \"priority\" (integer 1-5) for this task: 'restart the database container'. No prose, no markdown fences — just the JSON."},
}

// BenchOptions configures a benchmark run. The zero value reproduces the
// original quick-probe: host Ollama, every installed model (capped), the full
// prompt corpus, one iteration.
type BenchOptions struct {
	// Provider selects the driver + endpoint preset:
	//   "" / "ollama"  — native Ollama /api/generate (engine-reported tok/s:
	//                    eval_count / eval_duration — sleep-proof)
	//   "openrouter"   — OpenAI-compatible chat API at openrouter.ai, bearer
	//                    key read from config/api_keys.yaml (NEVER supplied by
	//                    the frontend). Real API spend — the UI warns.
	//   "custom"       — any OpenAI-compatible base URL (LM Studio, vLLM,
	//                    LocalAI, …). Endpoint required, no auth.
	Provider string `json:"provider"`
	// Endpoint overrides the preset base URL. For "custom" it is required and
	// must be the full OpenAI-compatible base (e.g. http://127.0.0.1:1234/v1).
	Endpoint string `json:"endpoint"`
	// Models to grade. Empty → ollama: every installed model (capped);
	// other providers: required (we won't guess billable model ids).
	Models []string `json:"models"`
	// PromptSets filters the corpus by name (reasoning/persona/structured).
	// Empty → all.
	PromptSets []string `json:"prompt_sets"`
	// Iterations runs each prompt N times (1..5) for steadier rates.
	Iterations int `json:"iterations"`
}

// benchMaxDefaultModels caps the no-selection ollama default so "just press
// run" stays a quick probe even on a box with many models pulled.
const benchMaxDefaultModels = 6

// benchMaxRuns caps models × prompts × iterations — a misconfigured run should
// refuse, not spin for an hour (or bill a cloud key for one).
const benchMaxRuns = 60

// BenchRun is one model×prompt generation (persisted raw for offline analysis).
type BenchRun struct {
	Model     string  `json:"model"`
	Prompt    string  `json:"prompt"`
	TokPerSec float64 `json:"tok_per_sec"`
	OutTokens int     `json:"out_tokens"`
	LatencyMs float64 `json:"latency_ms"`
	Empty     bool    `json:"empty"`
	ThinkLeak bool    `json:"think_leak"`
	JSONOk    bool    `json:"json_ok,omitempty"`
	Error     string  `json:"error,omitempty"`
	Sample    string  `json:"sample"`
}

// BenchModelResult is the per-model rollup shown in the results table.
type BenchModelResult struct {
	Model         string  `json:"model"`
	Runs          int     `json:"runs"`
	TokPerSec     float64 `json:"tok_per_sec"` // see MetricSource for how it was measured
	AvgOutTokens  float64 `json:"avg_out_tokens"`
	AvgLatencyMs  float64 `json:"avg_latency_ms"`
	EmptyRate     float64 `json:"empty_rate"`
	ThinkLeakRate float64 `json:"think_leak_rate"`
	JSONValidRate float64 `json:"json_valid_rate"` // over the strict-JSON prompt(s)
	Errors        int     `json:"errors"`
}

// BenchResult is the full run — summary + where the raw data landed.
type BenchResult struct {
	StartedAt string `json:"started_at"`
	Provider  string `json:"provider"`
	Endpoint  string `json:"endpoint"`
	// MetricSource says what tok/s means for this run: "engine" = the model
	// runtime's own generate-time numbers (sleep-proof; native Ollama), or
	// "wall_clock" = completion tokens ÷ elapsed request time (the only option
	// over OpenAI-compatible APIs — a sleeping laptop or slow network skews it).
	MetricSource string             `json:"metric_source"`
	Prompts      int                `json:"prompts"`
	Iterations   int                `json:"iterations"`
	Models       []BenchModelResult `json:"models"`
	Runs         []BenchRun         `json:"runs"`
	SavedPath    string             `json:"saved_path"`
}

// ollamaGenResp is the subset of Ollama's /api/generate reply we grade on.
type ollamaGenResp struct {
	Response      string `json:"response"`
	EvalCount     int    `json:"eval_count"`     // output tokens
	EvalDuration  int64  `json:"eval_duration"`  // ns spent generating (NOT wall-clock/idle)
	TotalDuration int64  `json:"total_duration"` // ns end-to-end
}

// benchNormalize resolves options: provider preset → endpoint + auth + driver,
// default model set, prompt subset, iteration clamp, and the total-run cap.
func (s *Service) benchNormalize(ctx context.Context, opts BenchOptions) (provider, endpoint, bearer string, models []string, prompts []struct{ Name, Prompt string }, iters int, err error) {
	provider = strings.TrimSpace(strings.ToLower(opts.Provider))
	if provider == "" {
		provider = "ollama"
	}

	switch provider {
	case "ollama":
		endpoint = strings.TrimSpace(opts.Endpoint)
		if endpoint == "" {
			endpoint = benchEndpoint()
		}
	case "openrouter":
		endpoint = "https://openrouter.ai/api/v1"
		bearer, err = s.providerAPIKey(ctx, "openrouter")
		if err != nil {
			return
		}
	case "custom":
		endpoint = strings.TrimRight(strings.TrimSpace(opts.Endpoint), "/")
		if endpoint == "" || !strings.HasPrefix(endpoint, "http") {
			err = fmt.Errorf("custom provider needs a full OpenAI-compatible base URL (e.g. http://127.0.0.1:1234/v1)")
			return
		}
	default:
		err = fmt.Errorf("unknown benchmark provider %q (ollama, openrouter, custom)", provider)
		return
	}

	// Models: explicit list wins; ollama defaults to what's installed (capped);
	// billable providers never get a guessed default.
	for _, m := range opts.Models {
		if m = strings.TrimSpace(m); m != "" {
			models = append(models, m)
		}
	}
	if len(models) == 0 {
		if provider != "ollama" {
			err = fmt.Errorf("pick at least one model — no defaults are guessed for %s", provider)
			return
		}
		installed, ierr := benchInstalled(ctx, endpoint)
		if ierr != nil {
			err = fmt.Errorf("ollama not reachable at %s: %w", endpoint, ierr)
			return
		}
		for m := range installed {
			models = append(models, m)
		}
		sort.Strings(models)
		if len(models) > benchMaxDefaultModels {
			models = models[:benchMaxDefaultModels]
		}
		if len(models) == 0 {
			err = fmt.Errorf("no models installed at %s — pull one first (ollama pull …)", endpoint)
			return
		}
	}

	// Prompt subset (empty → full corpus).
	if len(opts.PromptSets) == 0 {
		prompts = benchPrompts
	} else {
		want := map[string]bool{}
		for _, n := range opts.PromptSets {
			want[strings.TrimSpace(strings.ToLower(n))] = true
		}
		for _, p := range benchPrompts {
			if want[p.Name] {
				prompts = append(prompts, p)
			}
		}
		if len(prompts) == 0 {
			err = fmt.Errorf("no known prompt sets in %v (reasoning, persona, structured)", opts.PromptSets)
			return
		}
	}

	iters = opts.Iterations
	if iters < 1 {
		iters = 1
	}
	if iters > 5 {
		iters = 5
	}

	if total := len(models) * len(prompts) * iters; total > benchMaxRuns {
		err = fmt.Errorf("%d models × %d prompts × %d iterations = %d runs — cap is %d; narrow the selection", len(models), len(prompts), iters, total, benchMaxRuns)
	}
	return
}

// RunBenchmark grades the selected models on the prompt corpus and returns
// per-model throughput + quality, saving the raw runs to a gitignored file.
// Blocking (up to a few minutes) — the caller shows progress state.
func (s *Service) RunBenchmark(ctx context.Context, opts BenchOptions) (*BenchResult, error) {
	provider, ep, bearer, models, prompts, iters, err := s.benchNormalize(ctx, opts)
	if err != nil {
		return nil, err
	}

	metric := "engine"
	if provider != "ollama" {
		metric = "wall_clock"
	}
	res := &BenchResult{
		StartedAt:    time.Now().UTC().Format(time.RFC3339),
		Provider:     provider,
		Endpoint:     ep,
		MetricSource: metric,
		Prompts:      len(prompts),
		Iterations:   iters,
	}

	// For native ollama, skip models that aren't actually pulled (an explicit
	// selection may be stale) rather than erroring the whole run.
	var installed map[string]bool
	if provider == "ollama" {
		installed, _ = benchInstalled(ctx, ep)
	}

	for _, m := range models {
		if provider == "ollama" && installed != nil && !installed[m] {
			res.Models = append(res.Models, BenchModelResult{Model: m, Errors: 1})
			res.Runs = append(res.Runs, BenchRun{Model: m, Error: "not installed at " + ep})
			continue
		}
		agg := BenchModelResult{Model: m}
		var totEval, totDurNs int64
		var latSum float64
		var emptyN, thinkN, jsonN, structN, graded int
		for _, p := range prompts {
			for i := 0; i < iters; i++ {
				var out *ollamaGenResp
				var gerr error
				if provider == "ollama" {
					out, gerr = benchGenerate(ctx, ep, m, p.Prompt)
				} else {
					out, gerr = benchChatOpenAI(ctx, ep, bearer, m, p.Prompt)
				}
				run := BenchRun{Model: m, Prompt: p.Name}
				if gerr != nil {
					agg.Errors++
					run.Error = gerr.Error()
					res.Runs = append(res.Runs, run)
					continue
				}
				agg.Runs++
				graded++
				totEval += int64(out.EvalCount)
				totDurNs += out.EvalDuration
				run.OutTokens = out.EvalCount
				run.TokPerSec = tokPerSec(out.EvalCount, out.EvalDuration)
				run.LatencyMs = float64(out.TotalDuration) / 1e6
				latSum += run.LatencyMs

				resp := strings.TrimSpace(out.Response)
				if resp == "" {
					emptyN++
					run.Empty = true
				}
				if strings.Contains(strings.ToLower(resp), "<think>") {
					thinkN++
					run.ThinkLeak = true
				}
				if p.Name == "structured" {
					structN++
					if isCompactJSON(resp) {
						jsonN++
						run.JSONOk = true
					}
				}
				run.Sample = truncate(resp, 220)
				res.Runs = append(res.Runs, run)
			}
		}
		if totDurNs > 0 {
			agg.TokPerSec = round1(float64(totEval) / (float64(totDurNs) / 1e9))
		}
		if agg.Runs > 0 {
			agg.AvgOutTokens = round1(float64(totEval) / float64(agg.Runs))
			agg.AvgLatencyMs = round1(latSum / float64(agg.Runs))
		}
		if graded > 0 {
			agg.EmptyRate = round1(float64(emptyN) / float64(graded))
			agg.ThinkLeakRate = round1(float64(thinkN) / float64(graded))
		}
		if structN > 0 {
			agg.JSONValidRate = round1(float64(jsonN) / float64(structN))
		}
		res.Models = append(res.Models, agg)
	}
	res.SavedPath = s.saveBench(ctx, res)
	return res, nil
}

// OllamaAlive is the runtime liveness probe for the host model engine: a fast
// (1.5s) /api/version check against the default endpoint. The lifecycle Phase
// is derived from Docker + the platform API only, so before this probe a dead
// Ollama was invisible — the Console said "running" while every local LLM
// call stalled (recorded fresh-install wall; surfaced 2026-07-03). The
// Overview polls this and offers a fix action when it goes false on a
// running stack.
func (s *Service) OllamaAlive(ctx context.Context) bool {
	probeCtx, cancel := context.WithTimeout(ctx, 1500*time.Millisecond)
	defer cancel()
	req, _ := http.NewRequestWithContext(probeCtx, http.MethodGet, benchEndpoint()+"/api/version", nil)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	return resp.StatusCode == http.StatusOK
}

// BenchModels lists the model tags installed at an Ollama endpoint — feeds the
// benchmark UI's model picker. Empty endpoint → the default host Ollama.
func (s *Service) BenchModels(ctx context.Context, endpoint string) ([]string, error) {
	ep := strings.TrimSpace(endpoint)
	if ep == "" {
		ep = benchEndpoint()
	}
	installed, err := benchInstalled(ctx, ep)
	if err != nil {
		return nil, fmt.Errorf("ollama not reachable at %s: %w", ep, err)
	}
	out := make([]string, 0, len(installed))
	for m := range installed {
		out = append(out, m)
	}
	sort.Strings(out)
	return out, nil
}

// providerAPIKey reads one provider's real api_key from config/api_keys.yaml.
// The key stays Go-side — it is used as a bearer header and never returned to
// the frontend.
func (s *Service) providerAPIKey(ctx context.Context, provider string) (string, error) {
	path := s.apiKeysPath(ctx)
	if path == "" {
		return "", fmt.Errorf("could not locate config/api_keys.yaml — this needs the source checkout")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return "", fmt.Errorf("config/api_keys.yaml not readable: %w", err)
	}
	var doc map[string]any
	if err := yaml.Unmarshal(data, &doc); err != nil {
		return "", fmt.Errorf("config/api_keys.yaml did not parse: %w", err)
	}
	if blk, ok := doc[provider].(map[string]any); ok {
		if k, ok := blk["api_key"].(string); ok && isRealKey(k) {
			return strings.TrimSpace(k), nil
		}
	}
	return "", fmt.Errorf("no %s key configured — add one in Setup → Models & providers first", provider)
}

// benchChatOpenAI runs one non-streamed generation against an OpenAI-compatible
// chat API. tok/s here is completion tokens ÷ wall-clock elapsed (no engine
// timing is exposed over this API) — see BenchResult.MetricSource.
func benchChatOpenAI(ctx context.Context, endpoint, bearer, model, prompt string) (*ollamaGenResp, error) {
	payload := map[string]any{
		"model":       model,
		"messages":    []map[string]string{{"role": "user", "content": prompt}},
		"stream":      false,
		"max_tokens":  256,
		"temperature": 0.4,
	}
	buf, _ := json.Marshal(payload)
	req, _ := http.NewRequestWithContext(ctx, http.MethodPost, endpoint+"/chat/completions", bytes.NewReader(buf))
	req.Header.Set("Content-Type", "application/json")
	if bearer != "" {
		req.Header.Set("Authorization", "Bearer "+bearer)
	}
	start := time.Now()
	resp, err := (&http.Client{Timeout: 300 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	elapsed := time.Since(start)
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("chat/completions: status %d", resp.StatusCode)
	}
	var body struct {
		Choices []struct {
			Message struct {
				Content string `json:"content"`
			} `json:"message"`
		} `json:"choices"`
		Usage struct {
			CompletionTokens int `json:"completion_tokens"`
		} `json:"usage"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		return nil, err
	}
	content := ""
	if len(body.Choices) > 0 {
		content = body.Choices[0].Message.Content
	}
	// Map into the shared shape: EvalDuration carries wall-clock ns so the
	// aggregation math is identical; MetricSource on the result says which
	// semantics apply.
	return &ollamaGenResp{
		Response:      content,
		EvalCount:     body.Usage.CompletionTokens,
		EvalDuration:  elapsed.Nanoseconds(),
		TotalDuration: elapsed.Nanoseconds(),
	}, nil
}

// benchInstalled returns the set of model tags Ollama has pulled.
func benchInstalled(ctx context.Context, endpoint string) (map[string]bool, error) {
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, endpoint+"/api/tags", nil)
	resp, err := (&http.Client{Timeout: 8 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	var body struct {
		Models []struct {
			Name string `json:"name"`
		} `json:"models"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		return nil, err
	}
	out := map[string]bool{}
	for _, m := range body.Models {
		out[m.Name] = true
	}
	return out, nil
}

// benchGenerate runs one non-streamed generation with a bounded output so the
// button stays quick; the tok/s reading is unaffected by the num_predict cap.
func benchGenerate(ctx context.Context, endpoint, model, prompt string) (*ollamaGenResp, error) {
	payload := map[string]any{
		"model":   model,
		"prompt":  prompt,
		"stream":  false,
		"options": map[string]any{"num_ctx": 8192, "num_predict": 256, "temperature": 0.4},
	}
	// Production parity: the platform forces think=false on thinking-capable
	// families (local_models_overlay.apply_to_litellm_params) — without it a
	// qwen3 model burns the whole num_predict budget inside <think> and the
	// probe reports 100% empty (observed live 2026-07-03), which grades the
	// probe, not the model.
	if strings.HasPrefix(strings.ToLower(model), "qwen3") {
		payload["think"] = false
	}
	buf, _ := json.Marshal(payload)
	req, _ := http.NewRequestWithContext(ctx, http.MethodPost, endpoint+"/api/generate", bytes.NewReader(buf))
	req.Header.Set("Content-Type", "application/json")
	resp, err := (&http.Client{Timeout: 300 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("ollama generate: status %d", resp.StatusCode)
	}
	var out ollamaGenResp
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		return nil, err
	}
	return &out, nil
}

// saveBench writes the full result (summary + raw runs) to a gitignored file and
// returns the path. Prefers <repo>/logs/benchmarks (logs/ is gitignored); falls
// back to ~/.laborforge/benchmarks (outside the repo entirely). Best-effort —
// returns "" on failure rather than failing the benchmark.
func (s *Service) saveBench(ctx context.Context, res *BenchResult) string {
	dir := ""
	if repo := s.repoRoot(ctx); repo != "" {
		dir = filepath.Join(repo, "logs", "benchmarks")
	} else if home, err := os.UserHomeDir(); err == nil {
		dir = filepath.Join(home, ".laborforge", "benchmarks")
	}
	if dir == "" {
		return ""
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return ""
	}
	name := "bench-" + strings.ReplaceAll(res.StartedAt, ":", "-") + ".json"
	path := filepath.Join(dir, name)
	data, err := json.MarshalIndent(res, "", "  ")
	if err != nil {
		return ""
	}
	if err := os.WriteFile(path, data, 0o644); err != nil {
		return ""
	}
	return path
}

// --- small pure helpers (unit-tested in benchmark_test.go) ---

// tokPerSec is the sleep-proof rate: output tokens over the model's own generate
// time (nanoseconds), so idle/sleep between calls never enters the number.
func tokPerSec(evalCount int, evalDurationNs int64) float64 {
	if evalDurationNs <= 0 {
		return 0
	}
	return round1(float64(evalCount) / (float64(evalDurationNs) / 1e9))
}

// isCompactJSON reports whether s parses as a JSON object with the required
// benchmark keys — the "did the model honor the strict-output contract" grader.
func isCompactJSON(s string) bool {
	s = strings.TrimSpace(s)
	// tolerate a ```json fence the model may add despite instructions
	s = strings.TrimPrefix(s, "```json")
	s = strings.TrimPrefix(s, "```")
	s = strings.TrimSuffix(s, "```")
	s = strings.TrimSpace(s)
	var m map[string]any
	if err := json.Unmarshal([]byte(s), &m); err != nil {
		return false
	}
	_, hasSummary := m["summary"]
	_, hasPriority := m["priority"]
	return hasSummary && hasPriority
}

func truncate(s string, n int) string {
	s = strings.Join(strings.Fields(s), " ") // collapse whitespace for a compact sample
	if len(s) <= n {
		return s
	}
	return s[:n] + "…"
}
