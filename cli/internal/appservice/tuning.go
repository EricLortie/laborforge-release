package appservice

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
)

// Platform tuning — operator knobs that live in env vars, outside the platform/
// ecosystem cascading-config scopes, so a fresh instance can be spooled up at the
// right size without hand-editing files. The compose knobs are persisted to the
// stack's docker/.env (a surgical upsert that never touches the secrets in there)
// and applied by recreating api + workers; the Ollama knobs are host env (the
// engine runs on the host) and take effect on an Ollama restart.

// concurrencyProfiles mirrors modules/concurrency_config.py CONCURRENCY_PROFILES.
// Kept here (rather than read live) because the set is stable and the LaborForge
// tab must render it without a slow round-trip into the container. The LLM field
// mirrors each profile's llm_semaphore_limit (used for the "semaphore vs
// OLLAMA_NUM_PARALLEL" coupling warning); Desc is Console display copy. The
// leading blank entry is the Console's "Auto" representation — it is NOT a
// Python profile; blank means the runtime derives the profile from the
// environment (see recommendedProfile).
var concurrencyProfiles = []ProfileInfo{
	{Name: "", Desc: "Auto — LaborForge picks a safe profile for your environment", LLM: 0},
	{Name: "cloud", Desc: "Cloud providers, dev/staging — 10 concurrent LLM, 40 jobs", LLM: 10},
	{Name: "production", Desc: "Cloud, production scale — 25 concurrent LLM, 100 jobs", LLM: 25},
	{Name: "conservative", Desc: "Local single-GPU or big models — 1 at a time, 4 jobs", LLM: 1},
	{Name: "balanced", Desc: "Local mixed (13B–30B), roomy VRAM — 2 concurrent LLM, 8 jobs", LLM: 2},
	{Name: "aggressive", Desc: "Local small (7–8B), abundant VRAM — 4 concurrent LLM, 16 jobs", LLM: 4},
}

// Managed keys in docker/.env. The compose reads each as ${KEY:-default}, so an
// empty value cleanly falls back to the compose default.
const (
	envConcurrencyProfile   = "CONCURRENCY_PROFILE"
	envWorkerPool           = "CELERY_WORKER_POOL"
	envWorkerConcurrency    = "CELERY_WORKER_CONCURRENCY"
	envWorkerLowConcurrency = "CELERY_WORKER_LOW_CONCURRENCY"
)

// Host env keys for the Ollama engine (it runs on the host, not in compose).
const (
	envOllamaMaxLoaded   = "OLLAMA_MAX_LOADED_MODELS"
	envOllamaNumParallel = "OLLAMA_NUM_PARALLEL"
	envOllamaKeepAlive   = "OLLAMA_KEEP_ALIVE"
)

// Read-only. The environment the runtime uses to pick a default concurrency
// profile when CONCURRENCY_PROFILE is unset. The Console reads it to recommend
// the right profile; it never writes it.
const envLaborforgeEnv = "LABORFORGE_ENV"

// ProfileInfo is one selectable concurrency profile for the UI.
type ProfileInfo struct {
	Name string `json:"name"`
	Desc string `json:"desc"`
	// LLM is the profile's max concurrent LLM calls (llm_semaphore_limit); 0 for
	// the "Auto" option (resolved per-environment at runtime). Lets the UI warn
	// when the profile admits more concurrent calls than OLLAMA_NUM_PARALLEL can
	// actually decode in parallel — a mismatch that just builds an Ollama queue.
	LLM int `json:"llm"`
}

// TuningView is the current platform-tuning state for the Settings tab.
type TuningView struct {
	Profiles []ProfileInfo `json:"profiles"`
	Profile  string        `json:"profile"`
	// RecommendedProfile is the profile the runtime uses when CONCURRENCY_PROFILE
	// is unset (environment-derived). The UI preselects/badges it so a local
	// single-GPU stack isn't shown the misleading blank="cloud/10" default it
	// never actually runs.
	RecommendedProfile   string        `json:"recommended_profile"`
	EnvLabel             string        `json:"env_label"` // resolved LABORFORGE_ENV (e.g. "local")
	WorkerPool           string        `json:"worker_pool"`
	WorkerConcurrency    string        `json:"worker_concurrency"`
	WorkerLowConcurrency string        `json:"worker_low_concurrency"`
	OllamaManaged        bool          `json:"ollama_managed"` // host Ollama knobs editable (Windows host engine)
	OllamaMaxLoaded      string        `json:"ollama_max_loaded"`
	OllamaNumParallel    string        `json:"ollama_num_parallel"`
	OllamaKeepAlive      string        `json:"ollama_keep_alive"`
	EnvPath              string        `json:"env_path"`
	Available            bool          `json:"available"` // false when no repo/.env target is resolvable
}

// TuningInput carries the operator's edits from the Settings tab.
type TuningInput struct {
	Profile              string `json:"profile"`
	WorkerPool           string `json:"worker_pool"`
	WorkerConcurrency    string `json:"worker_concurrency"`
	WorkerLowConcurrency string `json:"worker_low_concurrency"`
	OllamaMaxLoaded      string `json:"ollama_max_loaded"`
	OllamaNumParallel    string `json:"ollama_num_parallel"`
	OllamaKeepAlive      string `json:"ollama_keep_alive"`
	RestartOllama        bool   `json:"restart_ollama"`
}

// PlatformTuning reads the current tuning state from docker/.env (+ host env for
// Ollama). Never errors hard: an unreadable target yields Available=false.
func (s *Service) PlatformTuning(ctx context.Context) (*TuningView, error) {
	v := &TuningView{Profiles: concurrencyProfiles}
	envPath := s.dockerEnvPath(ctx)
	if envPath == "" {
		return v, nil
	}
	v.Available = true
	v.EnvPath = envPath
	env := readEnvFile(envPath)
	v.Profile = env[envConcurrencyProfile]
	v.EnvLabel, v.RecommendedProfile = recommendedProfile(env)
	v.WorkerPool = env[envWorkerPool]
	v.WorkerConcurrency = env[envWorkerConcurrency]
	v.WorkerLowConcurrency = env[envWorkerLowConcurrency]

	if runtime.GOOS == "windows" {
		v.OllamaManaged = true
		v.OllamaMaxLoaded = s.hostUserEnv(ctx, envOllamaMaxLoaded)
		v.OllamaNumParallel = s.hostUserEnv(ctx, envOllamaNumParallel)
		v.OllamaKeepAlive = s.hostUserEnv(ctx, envOllamaKeepAlive)
	}
	return v, nil
}

// ApplyTuning validates the edits, writes the compose knobs to docker/.env
// (preserving every other line, including secrets), sets the Ollama host env, and
// recreates api + workers so the change takes effect. Returns a human summary.
func (s *Service) ApplyTuning(ctx context.Context, in TuningInput, emit func(string)) (string, error) {
	if err := validateTuning(in); err != nil {
		return "", err
	}
	release, err := s.excl.begin("a tuning apply")
	if err != nil {
		return "", err
	}
	defer release()
	log := func(msg string) {
		if emit != nil {
			emit(msg)
		}
	}

	envPath := s.dockerEnvPath(ctx)
	if envPath == "" {
		return "", fmt.Errorf("could not locate the stack's docker/.env (is the stack set up?)")
	}

	// 1) Compose knobs → docker/.env (surgical upsert; empty falls back to default).
	updates := map[string]string{
		envConcurrencyProfile:   strings.TrimSpace(in.Profile),
		envWorkerPool:           strings.TrimSpace(in.WorkerPool),
		envWorkerConcurrency:    strings.TrimSpace(in.WorkerConcurrency),
		envWorkerLowConcurrency: strings.TrimSpace(in.WorkerLowConcurrency),
	}
	if err := upsertEnvFile(envPath, updates); err != nil {
		return "", fmt.Errorf("write %s: %w", envPath, err)
	}
	log(fmt.Sprintf("Wrote concurrency settings to %s", envPath))

	// 2) Ollama host env (Windows host engine), best-effort.
	ollamaChanged := false
	if runtime.GOOS == "windows" {
		for k, val := range map[string]string{
			envOllamaMaxLoaded:   strings.TrimSpace(in.OllamaMaxLoaded),
			envOllamaNumParallel: strings.TrimSpace(in.OllamaNumParallel),
			envOllamaKeepAlive:   strings.TrimSpace(in.OllamaKeepAlive),
		} {
			if s.setHostUserEnv(ctx, k, val) {
				ollamaChanged = true
			}
		}
		if ollamaChanged {
			log("Updated Ollama host env (OLLAMA_*) for new processes")
		}
	}

	// 3) Recreate api + workers so they pick up docker/.env. compose up -d only
	//    recreates containers whose resolved config actually changed.
	log("Recreating api + workers to apply…")
	out, err := s.compose(ctx, "up", "-d", "api", "worker", "worker-low", "celery-beat")
	if err != nil {
		return out, fmt.Errorf("recreate services: %w", err)
	}
	log("api + workers recreated")

	// 4) Optionally restart Ollama so the host engine picks up its new env. Only
	//    when asked and something actually changed — the operator owns this engine.
	if in.RestartOllama && ollamaChanged && runtime.GOOS == "windows" {
		if rerr := s.restartOllama(ctx); rerr != nil {
			log("Ollama restart skipped: " + rerr.Error())
		} else {
			log("Ollama restarted with the new settings")
		}
	}

	return strings.TrimSpace(out), nil
}

// RestartOllamaEngine restarts the host Ollama process (Windows; no-op on
// other platforms where the operator manages the engine as a service). The
// exported face of the tuning path's restart — also used by the Overview's
// "Restart Ollama" fix action when the runtime probe finds the engine dead
// on a running stack.
func (s *Service) RestartOllamaEngine(ctx context.Context) error {
	return s.restartOllama(ctx)
}

// recommendedProfile mirrors the runtime's default-profile choice
// (modules/concurrency_config.py::_default_profile_for_environment via
// modules/mcp_environment_profiles.py::get_current_environment): the profile
// the platform uses when CONCURRENCY_PROFILE is unset — prod→cloud, dev→balanced,
// local/minimal/admin_only→conservative, unknown→cloud (fail-closed to prod).
// The dev compose defaults LABORFORGE_ENV to "local" (${LABORFORGE_ENV:-local})
// and the Console drives that compose, so an unset value is treated as local —
// matching what the running api container actually resolves to.
func recommendedProfile(env map[string]string) (envLabel, profile string) {
	e := strings.ToLower(strings.TrimSpace(env[envLaborforgeEnv]))
	switch e { // common-variation mapping, mirrors get_current_environment's env_mapping
	case "development", "test", "testing":
		e = "dev"
	case "workstation":
		e = "local"
	case "production":
		e = "prod"
	case "":
		e = "local" // dev compose default: ${LABORFORGE_ENV:-local}
	}
	switch e {
	case "prod":
		profile = "cloud"
	case "dev":
		profile = "balanced"
	case "local", "minimal", "admin_only":
		profile = "conservative"
	default:
		profile = "cloud" // unknown env -> safe for prod
	}
	return e, profile
}

func validateTuning(in TuningInput) error {
	if p := strings.TrimSpace(in.Profile); p != "" {
		ok := false
		for _, pi := range concurrencyProfiles {
			if pi.Name != "" && pi.Name == p {
				ok = true
				break
			}
		}
		if !ok {
			return fmt.Errorf("unknown concurrency profile %q", p)
		}
	}
	if pool := strings.TrimSpace(in.WorkerPool); pool != "" && pool != "threads" && pool != "prefork" {
		return fmt.Errorf("worker pool must be 'threads' or 'prefork', got %q", pool)
	}
	for label, val := range map[string]string{
		"worker concurrency":  in.WorkerConcurrency,
		"low-priority worker": in.WorkerLowConcurrency,
		"Ollama max loaded":   in.OllamaMaxLoaded,
		"Ollama parallel":     in.OllamaNumParallel,
	} {
		if err := validatePosIntOrEmpty(label, val); err != nil {
			return err
		}
	}
	if err := validateKeepAlive(in.OllamaKeepAlive); err != nil {
		return err
	}
	return nil
}

// validateKeepAlive accepts an Ollama keep-alive: blank, a duration like "5m" /
// "30s" / "1h", a plain second-count, or "-1" (keep forever). The restricted
// charset also makes it safe to embed in the host-env setter.
func validateKeepAlive(val string) error {
	val = strings.TrimSpace(val)
	if val == "" || val == "-1" {
		return nil
	}
	if body := strings.TrimRight(val, "smh"); !isAllDigits(body) {
		return fmt.Errorf("Ollama keep-alive must be like '5m', '30s', '1h', a number of seconds, or -1 (got %q)", val)
	}
	return nil
}

func isAllDigits(s string) bool {
	if s == "" {
		return false
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}

func validatePosIntOrEmpty(label, val string) error {
	val = strings.TrimSpace(val)
	if val == "" {
		return nil
	}
	n, err := strconv.Atoi(val)
	if err != nil || n < 1 || n > 256 {
		return fmt.Errorf("%s must be a whole number 1–256 (or blank for the default), got %q", label, val)
	}
	return nil
}

// dockerEnvPath resolves <repo>/docker/.env from the running stack's compose file.
func (s *Service) dockerEnvPath(ctx context.Context) string {
	root := s.repoRoot(ctx)
	if root == "" {
		return ""
	}
	return filepath.Join(root, "docker", ".env")
}

// readEnvFile parses KEY=VALUE lines into a map (best-effort, ignores comments).
func readEnvFile(path string) map[string]string {
	out := map[string]string{}
	data, err := os.ReadFile(path)
	if err != nil {
		return out
	}
	for _, line := range strings.Split(string(data), "\n") {
		line = strings.TrimRight(line, "\r")
		t := strings.TrimSpace(line)
		if t == "" || strings.HasPrefix(t, "#") {
			continue
		}
		eq := strings.IndexByte(line, '=')
		if eq < 0 {
			continue
		}
		key := strings.TrimSpace(line[:eq])
		out[key] = strings.TrimSpace(line[eq+1:])
	}
	return out
}

// upsertEnvFile updates only the given keys in path, preserving every other line
// verbatim (comments, ordering, and — critically — the secrets the dev compose
// keeps in docker/.env). Keys absent from the file are appended. Creates the file
// if it doesn't exist.
func upsertEnvFile(path string, kv map[string]string) error {
	var lines []string
	if data, err := os.ReadFile(path); err == nil {
		lines = strings.Split(string(data), "\n")
	}
	seen := map[string]bool{}
	for i, line := range lines {
		raw := strings.TrimRight(line, "\r")
		t := strings.TrimSpace(raw)
		if t == "" || strings.HasPrefix(t, "#") {
			continue
		}
		eq := strings.IndexByte(raw, '=')
		if eq < 0 {
			continue
		}
		key := strings.TrimSpace(raw[:eq])
		if val, ok := kv[key]; ok && !seen[key] {
			lines[i] = key + "=" + val
			seen[key] = true
		}
	}
	var add []string
	// Stable order for appended keys.
	for _, key := range []string{envConcurrencyProfile, envWorkerPool, envWorkerConcurrency, envWorkerLowConcurrency} {
		if val, ok := kv[key]; ok && !seen[key] {
			add = append(add, key+"="+val)
		}
	}
	if len(add) > 0 {
		if len(lines) > 0 && strings.TrimSpace(lines[len(lines)-1]) != "" {
			lines = append(lines, "# LaborForge Console — platform tuning")
		}
		lines = append(lines, add...)
	}
	out := strings.Join(lines, "\n")
	if !strings.HasSuffix(out, "\n") {
		out += "\n"
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	// docker/.env carries the platform's unrecoverable secrets (APP_SECRET & co).
	// Write via temp file + rename so a crash mid-write can never truncate it.
	tmp, err := os.CreateTemp(filepath.Dir(path), ".env-*.tmp")
	if err != nil {
		return err
	}
	tmpPath := tmp.Name()
	if _, err := tmp.WriteString(out); err != nil {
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
	if err := os.Rename(tmpPath, path); err != nil {
		_ = os.Remove(tmpPath)
		return err
	}
	return nil
}
