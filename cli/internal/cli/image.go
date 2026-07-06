package cli

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"sort"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/spf13/cobra"
)

// imageUsePySnippet sets an ecosystem's image_generation model via the proper
// write path (EcosystemService → settings patch → provider-cache invalidation).
// All operator input arrives via LF_IMG_* env vars (never interpolated) so there
// is no injection surface — same pattern as the autonomy command.
const imageUsePySnippet = `
import json, os
from modules.database import AdminSessionLocal
from modules.services.entity_management.ecosystem_service import EcosystemService
from modules.models import Ecosystem

name = os.environ.get("LF_IMG_MODEL") or ""
slug = os.environ.get("LF_IMG_ECOSYSTEM") or ""
db = AdminSessionLocal()
try:
    eco = (db.query(Ecosystem).filter(Ecosystem.slug == slug).first() if slug
           else db.query(Ecosystem).filter(Ecosystem.id == 1).first())
    if not eco:
        print(json.dumps({"success": False, "error": "ecosystem not found: " + (slug or "admin")}))
    else:
        patch = {
            "model_config": {"image_generation": {"provider": "openai_compatible", "model": name}},
            "capability_models": {"image_generation": "openai_compatible:" + name},
        }
        r = EcosystemService(db).update(eco.id, settings_patch=patch)
        print(json.dumps({
            "success": bool(getattr(r, "success", True)) and not getattr(r, "error", None),
            "error": getattr(r, "error", None), "ecosystem": eco.slug, "model": name,
        }))
finally:
    db.close()
`

// imageUseDockerArgs builds the `docker exec` argv for `image models use`. Pure +
// testable; operator inputs ride -e env vars so the snippet stays a fixed const.
func imageUseDockerArgs(container, model, ecosystem string) []string {
	return []string{
		"exec", "-i",
		"-e", "LF_IMG_MODEL=" + model,
		"-e", "LF_IMG_ECOSYSTEM=" + ecosystem,
		container, "python", "-c", imageUsePySnippet,
	}
}

// Local image model management — an ollama-style find/pull loop for the dev-only
// local image engine (LocalAI). This is a MANAGEMENT-PLANE tool: it talks to the
// engine's management endpoints over plain HTTP and is deliberately OUT-OF-BAND
// from the inference path — it never touches the provider client, circuit
// breaker, cost metering, or degradation system, and it soft-fails (friendly
// message, exit 0) when no local engine is reachable. So it can't "sound alarms
// in the wrong circumstances": in prod / cloud-image deployments there is no
// local engine and every command is a graceful no-op.
//
// See docs/architecture/LOCAL_IMAGE_MODEL_MANAGER.md.

func imageEngineBaseURL() string {
	port := strings.TrimSpace(os.Getenv("LF_PORT_18080"))
	if port == "" {
		port = "18080"
	}
	return "http://localhost:" + port
}

func imageEngineReachable() bool {
	resp, err := (&http.Client{Timeout: 3 * time.Second}).Get(imageEngineBaseURL() + "/readyz")
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	return resp.StatusCode == http.StatusOK
}

// isLikelyImageModel is a name heuristic for image-generation models in the
// engine gallery, which mixes text/audio/image entries. Conservative — matches
// the diffusion families (no bare "image" to avoid false positives).
func isLikelyImageModel(name string) bool {
	n := strings.ToLower(name)
	for _, m := range []string{
		"stable-diffusion", "stablediffusion", "sd-", "sd_", "sd3", "sdxl",
		"diffus", "flux", "dreamshaper", "qwen-image", "z-image",
	} {
		if strings.Contains(n, m) {
			return true
		}
	}
	return false
}

func imageEngineUnreachableMessage() {
	fmt.Printf("No local image engine reachable at %s.\n", imageEngineBaseURL())
	fmt.Println("This is a dev/local feature. Start the engine with:")
	fmt.Println("  docker compose -f docker/docker-compose.dev.yml -f docker/docker-compose.localai.yml up -d localai")
}

func (c *CLI) newImageCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "image",
		Short: "Local image-generation model management (ollama-style find/pull)",
		Long: "Browse and install LOCAL image-generation models from the dev image " +
			"engine's gallery. Dev/local only — a graceful no-op when no local engine " +
			"is reachable (e.g. in production, where image generation is cloud-served).",
	}
	cmd.AddCommand(c.newImageModelsCommand())
	return cmd
}

func (c *CLI) newImageModelsCommand() *cobra.Command {
	models := &cobra.Command{
		Use:   "models",
		Short: "List or install local image models",
	}
	models.AddCommand(
		&cobra.Command{
			Use:   "list",
			Short: "List installed + installable local image models",
			RunE:  func(cmd *cobra.Command, args []string) error { return imageModelsList() },
		},
		&cobra.Command{
			Use:   "install <model>",
			Short: "Install a local image model from the engine gallery (like `ollama pull`)",
			Args:  cobra.ExactArgs(1),
			RunE:  func(cmd *cobra.Command, args []string) error { return imageModelsInstall(args[0]) },
		},
		newImageModelsUseCommand(),
	)
	return models
}

func newImageModelsUseCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "use <model>",
		Short: "Point an ecosystem at an installed local image model (selection)",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			ecosystem, _ := cmd.Flags().GetString("ecosystem")
			return imageModelsUse(args[0], ecosystem)
		},
	}
	cmd.Flags().String("ecosystem", "", "Ecosystem slug to configure (default: admin / platform default)")
	return cmd
}

func imageModelsUse(name, ecosystem string) error {
	if !imageEngineReachable() {
		imageEngineUnreachableMessage()
		return nil // soft no-op
	}
	// Gate: never point config at a model that isn't installed — that would
	// resolve to a missing model and 500 at generation (tripping degradation).
	installed := false
	for _, m := range fetchInstalledImageModels() {
		if m == name {
			installed = true
			break
		}
	}
	if !installed {
		return fmt.Errorf("model %q is not installed on the local engine — install it first:\n  lf image models install %s", name, name)
	}

	container := compose.DefaultContainerName("api")
	out, err := executil.Command("docker", imageUseDockerArgs(container, name, ecosystem)...).Output()
	if err != nil {
		return fmt.Errorf("failed to set image model (is the stack running?): %w", err)
	}
	// The snippet prints one JSON line; tolerate import noise by parsing the last.
	lines := strings.Split(strings.TrimSpace(string(out)), "\n")
	var res struct {
		Success   bool   `json:"success"`
		Error     string `json:"error"`
		Ecosystem string `json:"ecosystem"`
		Model     string `json:"model"`
	}
	if jerr := json.Unmarshal([]byte(lines[len(lines)-1]), &res); jerr != nil {
		return fmt.Errorf("unexpected response setting image model: %s", strings.TrimSpace(string(out)))
	}
	if !res.Success {
		return fmt.Errorf("could not set image model: %s", res.Error)
	}
	target := res.Ecosystem
	if target == "" {
		target = "admin"
	}
	fmt.Printf("Ecosystem %q now uses local image model %q (openai_compatible:%s).\n", target, res.Model, res.Model)
	return nil
}

func imageGetJSON(path string, out interface{}) error {
	resp, err := (&http.Client{Timeout: 20 * time.Second}).Get(imageEngineBaseURL() + path)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("engine returned HTTP %d for %s", resp.StatusCode, path)
	}
	return json.NewDecoder(resp.Body).Decode(out)
}

func fetchInstalledImageModels() []string {
	var payload struct {
		Data []struct {
			ID string `json:"id"`
		} `json:"data"`
	}
	if err := imageGetJSON("/v1/models", &payload); err != nil {
		return nil
	}
	out := make([]string, 0, len(payload.Data))
	for _, m := range payload.Data {
		if m.ID != "" {
			out = append(out, m.ID)
		}
	}
	sort.Strings(out)
	return out
}

func fetchInstallableImageModels() []string {
	var gallery []struct {
		Name string `json:"name"`
	}
	if err := imageGetJSON("/models/available", &gallery); err != nil {
		return nil
	}
	out := make([]string, 0)
	for _, g := range gallery {
		if g.Name != "" && isLikelyImageModel(g.Name) {
			out = append(out, g.Name)
		}
	}
	sort.Strings(out)
	return out
}

func imageModelsList() error {
	if !imageEngineReachable() {
		imageEngineUnreachableMessage()
		return nil // soft: management no-op, not a failure
	}

	installed := fetchInstalledImageModels()
	installable := fetchInstallableImageModels()
	installedSet := make(map[string]bool, len(installed))
	for _, m := range installed {
		installedSet[m] = true
	}

	fmt.Printf("Local image engine: %s\n\n", imageEngineBaseURL())
	fmt.Printf("INSTALLED (%d):\n", len(installed))
	if len(installed) == 0 {
		fmt.Println("  (none)")
	}
	for _, m := range installed {
		fmt.Printf("  [installed] %s\n", m)
	}

	fmt.Printf("\nINSTALLABLE image models (%d) — `lf image models install <name>`:\n", len(installable))
	shown := 0
	for _, m := range installable {
		if installedSet[m] {
			continue
		}
		fmt.Printf("  - %s\n", m)
		shown++
		if shown >= 60 {
			fmt.Printf("  ... (%d more in the gallery)\n", len(installable)-shown)
			break
		}
	}
	return nil
}

func imageModelsInstall(name string) error {
	if !imageEngineReachable() {
		imageEngineUnreachableMessage()
		return nil // soft no-op
	}

	fmt.Printf("Installing image model %q (first run downloads weights; this can take a while)...\n", name)
	body, _ := json.Marshal(map[string]string{"id": name})
	resp, err := (&http.Client{Timeout: 30 * time.Second}).Post(
		imageEngineBaseURL()+"/models/apply", "application/json", bytes.NewReader(body),
	)
	if err != nil {
		return fmt.Errorf("install request failed: %w", err)
	}
	var applied struct {
		UUID string `json:"uuid"`
	}
	func() {
		defer resp.Body.Close()
		_ = json.NewDecoder(resp.Body).Decode(&applied)
	}()
	if resp.StatusCode >= 400 || applied.UUID == "" {
		return fmt.Errorf("engine rejected install of %q (HTTP %d) — is the name a valid gallery id? `lf image models list`", name, resp.StatusCode)
	}

	deadline := time.Now().Add(30 * time.Minute)
	for time.Now().Before(deadline) {
		var job struct {
			Processed bool   `json:"processed"`
			Error     string `json:"error"`
			Message   string `json:"message"`
		}
		if err := imageGetJSON("/models/jobs/"+applied.UUID, &job); err == nil {
			if job.Error != "" {
				return fmt.Errorf("install failed: %s", job.Error)
			}
			if job.Processed {
				fmt.Printf("Installed %q.\n", name)
				fmt.Printf("Point an ecosystem at it via model_config.image_generation = openai_compatible:%s\n", name)
				return nil
			}
		}
		time.Sleep(10 * time.Second)
	}
	return fmt.Errorf("install of %q did not finish within 30m; check `docker logs laborforge-dev-localai-1`", name)
}
