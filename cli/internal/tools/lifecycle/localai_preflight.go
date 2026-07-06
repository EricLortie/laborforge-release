package lifecycle

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/output"
)

// LocalImageEngineURL is the dev-only LocalAI engine as published by the
// docker-compose.localai.yml overlay (127.0.0.1:18080 -> container :8080).
// The CLI runs on the host, so it reaches the engine on the published port;
// the API container reaches the same engine at http://localai:8080 (service
// name) — see modules/local_models_overlay.DEFAULT_LOCAL_IMAGE_ENDPOINT.
const LocalImageEngineURL = "http://localhost:18080"

// defaultLocalImageModel mirrors DEFAULT_LOCAL_IMAGE_MODEL in
// modules/local_models_overlay.py. Keep in lockstep. sd-1.5-ggml is a real,
// CPU-friendly LocalAI gallery id (verified to install + serve); there is no
// bare "sdxl" gallery entry.
const defaultLocalImageModel = "sd-1.5-ggml"

// defaultLocalImageSteps is the CPU-safe diffusion step count pinned on the
// local image model so a generation completes under the engine request timeout.
// SD1.5 at ~8 steps yields a recognizable image in ~2 min on a fast laptop CPU;
// the gallery default (25) overruns the timeout. Raise via
// LF_LOCAL_MODELS_IMAGE_STEPS on a GPU for higher quality.
const defaultLocalImageSteps = 8

// localImageGPUOverlay is layered on top of the base LocalAI overlay to run
// diffusion on an NVIDIA GPU (CUDA image + device reservation) — see
// docker/docker-compose.localai-gpu.yml.
const localImageGPUOverlay = "docker-compose.localai-gpu.yml"

// localImageGPUAvailable reports whether local image generation can actually
// PERFORM here — i.e. an NVIDIA GPU is present. CPU diffusion is impractically
// slow (~4-5 min/image, overrunning the engine's request timeout → generations
// hang), so the capability is GPU-gated: with no GPU we don't bring up an engine
// that can't perform, and the seed-time overlay drops the image_generation
// capability (via LF_LOCAL_IMAGE_GPU) so nothing tries.
//
// Cheap host probe (nvidia-smi). The actual Docker GPU passthrough is validated
// when the CUDA overlay container starts — a missing NVIDIA Container Toolkit
// fails the bring-up, which callers treat as a warning. LF_LOCAL_IMAGE_GPU is an
// explicit operator override (force on/off).
func localImageGPUAvailable() bool {
	if v := strings.TrimSpace(os.Getenv("LF_LOCAL_IMAGE_GPU")); v != "" {
		return v == "1" || strings.EqualFold(v, "true") || strings.EqualFold(v, "yes") || strings.EqualFold(v, "on")
	}
	if _, err := exec.LookPath("nvidia-smi"); err != nil {
		return false
	}
	out, err := executil.Command("nvidia-smi", "-L").Output()
	return err == nil && strings.Contains(string(out), "GPU 0")
}

// StartLocalImageEngine brings up the dev-only LocalAI overlay container and
// blocks until its image model is ready, so the seed's ecosystem/agent image
// steps have a working endpoint. Best-effort: image generation is fail-safe at
// seed time, so the caller treats a failure here as a warning, not a halt.
//
// Strictly local: callers gate on ResetOptions.UseLocalImageEngine, which is
// only set for local profiles. The overlay is never part of the prod compose.
func StartLocalImageEngine(opts *ResetOptions, composeFile string, composeEnv []string, useV2 bool) error {
	overlay := filepath.Join(filepath.Dir(composeFile), "docker-compose.localai.yml")
	if _, err := os.Stat(overlay); err != nil {
		return fmt.Errorf("local image overlay not found at %s: %w", overlay, err)
	}

	// Capability gate: local image generation is only viable on a GPU. With none,
	// do NOT bring up an engine that can't perform (CPU diffusion overruns the
	// request timeout). The seed-time overlay also drops the image_generation
	// capability (LF_LOCAL_IMAGE_GPU unset), so the platform never tries.
	if !localImageGPUAvailable() {
		fmt.Printf("%sLocal image generation:%s gated off — no NVIDIA GPU detected "+
			"(CPU diffusion is impractically slow). Set LF_LOCAL_IMAGE_GPU=1 to force-enable.\n",
			output.Bold, output.Reset)
		return nil
	}

	// Prefer a host directory for the model store so weights live on the OS
	// filesystem — reused across resets and every `lf instance` stack instead of
	// duplicated into a per-stack Docker volume. Falls back to the named volume
	// (the overlay's default) when a host dir isn't viable on this system.
	composeEnv = withLocalImageModelsDir(composeEnv)

	args := buildComposeArgs(useV2, composeFile)
	args = append(args, "-f", overlay)
	// GPU present → layer the CUDA overlay so diffusion runs on the GPU.
	gpuOverlay := filepath.Join(filepath.Dir(composeFile), localImageGPUOverlay)
	if _, err := os.Stat(gpuOverlay); err == nil {
		args = append(args, "-f", gpuOverlay)
		fmt.Printf("%sLocal image generation:%s NVIDIA GPU detected — running diffusion on the GPU (CUDA LocalAI).\n",
			output.Bold, output.Reset)
	}
	args = append(args, "up", "-d", "localai")

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", args...)
	} else {
		cmd = executil.Command("docker-compose", args...)
	}
	cmd.Env = composeEnv
	if err := runComposeCmdWithOutput(cmd); err != nil {
		return fmt.Errorf("failed to start localai container: %w", err)
	}

	model := defaultLocalImageModel
	if opts != nil && strings.TrimSpace(opts.LocalImageModel) != "" {
		model = strings.TrimSpace(opts.LocalImageModel)
	} else if m := strings.TrimSpace(os.Getenv("LF_LOCAL_MODELS_IMAGE_MODEL")); m != "" {
		model = m
	}

	return ensureLocalImageModel(model)
}

// withLocalImageModelsDir resolves a host directory for the LocalAI model store
// and returns composeEnv with LF_LOCAL_MODELS_IMAGE_DIR set to it, so the
// overlay bind-mounts that path instead of a Docker named volume. The host
// store is shared across resets and every `lf instance` stack — one copy of the
// (multi-GB) weights, not one per stack.
//
// Degrades gracefully: an operator override is honored; otherwise we use a
// per-user path under the home dir. If neither resolves or the directory can't
// be created (locked-down host, no home), we leave the env unset and the
// overlay falls back to its named volume — so the bring-up always works.
func withLocalImageModelsDir(composeEnv []string) []string {
	dir := resolveLocalImageModelsDir()
	if dir == "" {
		fmt.Printf("%sLocal image engine:%s no host model dir available; using Docker named volume.\n",
			output.Bold, output.Reset)
		return composeEnv
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		fmt.Fprintf(os.Stderr,
			"[reset] WARN: could not create host model dir %s (%v); falling back to Docker named volume\n", dir, err)
		return composeEnv
	}
	fmt.Printf("%sLocal image engine:%s model weights -> %s (shared host store)\n",
		output.Bold, output.Reset, dir)
	// Fresh slice so we never mutate the caller's backing array.
	out := append([]string{}, composeEnv...)
	return append(out, "LF_LOCAL_MODELS_IMAGE_DIR="+dir)
}

// resolveLocalImageModelsDir returns the host model-store path: an operator
// override if set, else a per-user default. Empty string means "no viable host
// dir — use the named-volume fallback".
func resolveLocalImageModelsDir() string {
	if d := strings.TrimSpace(os.Getenv("LF_LOCAL_MODELS_IMAGE_DIR")); d != "" {
		return d
	}
	home, err := os.UserHomeDir()
	if err != nil || strings.TrimSpace(home) == "" {
		return ""
	}
	return filepath.Join(home, ".laborforge", "localai-models")
}

// ensureLocalImageModel waits for the engine to be ready, then ensures the
// named model is installed AND pinned to a CPU-safe step count.
//
// The step pin is the crux of making image gen actually COMPLETE on CPU: the
// platform's seed calls image generation with no step parameter, so the model
// uses its gallery-default step count (e.g. 25 for sd-1.5-ggml), which on a
// laptop CPU is ~290s/image — past the engine's request timeout, so the seed's
// ecosystem/agent image steps silently fail (fail-safe) and produce nothing.
// We (re)apply the model with an `overrides.step` so generations finish in time.
// The apply is idempotent: cached weights are not re-downloaded; it just pins
// the YAML — so this also corrects a model installed by a prior reset.
func ensureLocalImageModel(model string) error {
	if err := waitLocalImageEngineReady(180 * time.Second); err != nil {
		return err
	}

	steps := localImageSteps()
	already := localImageModelPresent(model)
	if already {
		fmt.Printf("%s%sLocal image engine:%s model %q present; pinning step=%d for CPU.\n",
			output.Bold, output.Green, output.Reset, model, steps)
	} else {
		fmt.Printf("%s%sLocal image engine:%s installing model %q (step=%d; first run downloads several GB)...\n",
			output.Bold, output.Reset, output.Reset, model, steps)
	}

	if err := triggerLocalImageModelInstall(model, steps); err != nil {
		if already {
			// The model is usable; only the step pin failed. Warn and proceed —
			// generations may be slow but won't be blocked.
			fmt.Fprintf(os.Stderr,
				"[reset] WARN: could not pin step=%d on image model %q (%v); using its existing config\n",
				steps, model, err)
			return nil
		}
		return fmt.Errorf(
			"could not start install of image model %q on the local engine: %w\n"+
				"Install it manually then re-run, e.g.:\n"+
				"  docker exec laborforge-dev-localai-1 local-ai models install %s",
			model, err, model,
		)
	}

	// Cached weights → present immediately; the step override applies async and
	// is picked up on the next generation (well before the seed runs).
	if already {
		return nil
	}

	timeout := localImagePullTimeout()
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		if localImageModelPresent(model) {
			fmt.Printf("%s%sLocal image engine:%s model %q ready (step=%d).\n",
				output.Bold, output.Green, output.Reset, model, steps)
			return nil
		}
		time.Sleep(5 * time.Second)
	}
	return fmt.Errorf(
		"image model %q did not become ready within %s — ecosystem/agent images "+
			"may be skipped this reset. Check `docker logs laborforge-dev-localai-1`",
		model, timeout,
	)
}

// localImageSteps is the diffusion step count pinned on the local image model.
// Default is CPU-safe (few steps so a generation finishes under the engine
// timeout); operators on a GPU can raise it via LF_LOCAL_MODELS_IMAGE_STEPS for
// higher quality.
func localImageSteps() int {
	if raw := strings.TrimSpace(os.Getenv("LF_LOCAL_MODELS_IMAGE_STEPS")); raw != "" {
		if n, err := strconv.Atoi(raw); err == nil && n > 0 {
			return n
		}
	}
	return defaultLocalImageSteps
}

// localImagePullTimeout is how long to wait for a first-run model download.
// Generous default (model weights are multi-GB); tunable for slow links.
func localImagePullTimeout() time.Duration {
	if raw := strings.TrimSpace(os.Getenv("LF_LOCAL_MODELS_IMAGE_PULL_TIMEOUT_SECS")); raw != "" {
		if n, err := strconv.Atoi(raw); err == nil && n > 0 {
			return time.Duration(n) * time.Second
		}
	}
	return 30 * time.Minute
}

func waitLocalImageEngineReady(timeout time.Duration) error {
	client := &http.Client{Timeout: 10 * time.Second}
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		resp, err := client.Get(LocalImageEngineURL + "/readyz")
		if err == nil {
			resp.Body.Close()
			if resp.StatusCode == http.StatusOK {
				return nil
			}
		}
		time.Sleep(3 * time.Second)
	}
	return fmt.Errorf(
		"local image engine not ready at %s within %s — is the localai container healthy? (`docker ps`, `docker logs laborforge-dev-localai-1`)",
		LocalImageEngineURL, timeout,
	)
}

// localImageModelPresent returns true when the engine lists the model id via the
// OpenAI-compatible /v1/models endpoint. Tolerant of partial/refined ids.
func localImageModelPresent(model string) bool {
	client := &http.Client{Timeout: 10 * time.Second}
	resp, err := client.Get(LocalImageEngineURL + "/v1/models")
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return false
	}
	var payload struct {
		Data []struct {
			ID string `json:"id"`
		} `json:"data"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		return false
	}
	for _, m := range payload.Data {
		if m.ID == model || strings.HasPrefix(m.ID, model) {
			return true
		}
	}
	return false
}

// triggerLocalImageModelInstall asks the engine to install the model from its
// gallery (LocalAI `POST /models/apply`) and, when steps > 0, pins
// `overrides.step` so the resulting model YAML carries a CPU-safe step count.
// Idempotent: cached weights are not re-downloaded; the override is still
// applied. Returns nil if the apply was accepted; readiness is polled separately.
func triggerLocalImageModelInstall(model string, steps int) error {
	payload := map[string]any{"id": model}
	if steps > 0 {
		payload["overrides"] = map[string]any{"step": steps}
	}
	body, _ := json.Marshal(payload)
	client := &http.Client{Timeout: 30 * time.Second}
	resp, err := client.Post(
		LocalImageEngineURL+"/models/apply",
		"application/json",
		bytes.NewReader(body),
	)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 400 {
		return fmt.Errorf("engine returned HTTP %d to /models/apply", resp.StatusCode)
	}
	return nil
}
