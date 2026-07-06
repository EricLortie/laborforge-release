package smoketools

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"path/filepath"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/dockerenv"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/tools/lifecycle"
)

// FreshInstallTool runs a destructive empty-volume install gate (Phase B).
//
// Wipes dev volumes, brings the stack up via reset or bootstrap, then asserts
// the platform is operational (needs_setup=false, admin eco, superuser, agents).
type FreshInstallTool struct{}

func (t *FreshInstallTool) Name() string { return "fresh-install" }

func (t *FreshInstallTool) Description() string {
	return "Destructive fresh-install gate: wipe dev volumes, install via reset or bootstrap, assert operational state. Use with caution!"
}

func (t *FreshInstallTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"confirm": map[string]any{
				"type":        "boolean",
				"description": "Must be true — this wipes the dev database and volumes",
			},
			"path": map[string]any{
				"type":        "string",
				"description": "Install path to exercise: reset (lf reset), bootstrap (/api/setup/bootstrap), or both sequentially",
				"enum":        []string{"reset", "bootstrap", "both"},
				"default":     "reset",
			},
			"profile": map[string]any{
				"type":        "string",
				"description": "Reset profile when path includes reset (default: local_ollama — no cloud credits)",
				"default":     "local_ollama",
			},
			"admin_email": map[string]any{
				"type":        "string",
				"description": "Admin email for bootstrap path (reset uses seeded admin@example.org)",
				"default":     "fresh-install@laborforge.test",
			},
			"text_model": map[string]any{
				"type":        "string",
				"description": "Ollama text model for bootstrap path",
				"default":     "qwen3:8b",
			},
			"run_core_smoke": map[string]any{
				"type":        "boolean",
				"description": "Run the core RC smoke suite after each successful install path",
				"default":     true,
			},
		},
		"required": []string{"confirm"},
	}
}

func (t *FreshInstallTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryTesting,
		RequiresDocker: true,
		RequiresAPI:    false,
	}
}

func (t *FreshInstallTool) Execute(args map[string]any) (*tools.Result, error) {
	confirm := parseBoolArg(args, "confirm")
	if !confirm {
		return &tools.Result{
			Success: false,
			Error:   "fresh-install is destructive; pass confirm=true",
		}, nil
	}

	path := "reset"
	if p, ok := args["path"].(string); ok && p != "" {
		path = p
	}
	profile := "local_ollama"
	if p, ok := args["profile"].(string); ok && p != "" {
		profile = p
	}
	adminEmail := "fresh-install@laborforge.test"
	if e, ok := args["admin_email"].(string); ok && e != "" {
		adminEmail = e
	}
	textModel := "qwen3:8b"
	if m, ok := args["text_model"].(string); ok && m != "" {
		textModel = m
	}
	runCoreSmoke := true
	if v, ok := args["run_core_smoke"]; ok {
		runCoreSmoke = parseBoolValue(v, true)
	}

	var sb strings.Builder
	sb.WriteString("Fresh-install gate (Phase B)\n")
	sb.WriteString(strings.Repeat("=", 70) + "\n")
	sb.WriteString(fmt.Sprintf("path=%s profile=%s\n", path, profile))

	overallOK := true
	var failures []string

	runPath := func(label string, fn func() (string, error)) {
		sb.WriteString(fmt.Sprintf("\n>>> %s\n", label))
		msg, err := fn()
		if msg != "" {
			sb.WriteString(msg)
			if !strings.HasSuffix(msg, "\n") {
				sb.WriteString("\n")
			}
		}
		if err != nil {
			overallOK = false
			failures = append(failures, label+": "+err.Error())
			sb.WriteString(fmt.Sprintf("[FAILED] %s: %s\n", label, err.Error()))
		} else {
			sb.WriteString(fmt.Sprintf("[OK] %s\n", label))
		}
	}

	switch path {
	case "reset":
		runPath("reset path", func() (string, error) {
			return t.runResetPath(profile, "admin@example.org", runCoreSmoke)
		})
	case "bootstrap":
		runPath("bootstrap path", func() (string, error) {
			return t.runBootstrapPath(adminEmail, textModel, runCoreSmoke)
		})
	case "both":
		runPath("reset path", func() (string, error) {
			return t.runResetPath(profile, "admin@example.org", runCoreSmoke)
		})
		if overallOK {
			runPath("bootstrap path", func() (string, error) {
				return t.runBootstrapPath(adminEmail, textModel, runCoreSmoke)
			})
		}
	default:
		return &tools.Result{Success: false, Error: fmt.Sprintf("unknown path %q", path)}, nil
	}

	sb.WriteString("\n" + strings.Repeat("=", 70) + "\n")
	if overallOK {
		sb.WriteString("Fresh-install gate passed.\n")
	} else {
		sb.WriteString(fmt.Sprintf("Fresh-install gate FAILED (%d failure(s)).\n", len(failures)))
		for _, f := range failures {
			sb.WriteString("  - " + f + "\n")
		}
	}

	return &tools.Result{
		Success: overallOK,
		Message: sb.String(),
		Data: map[string]any{
			"path":     path,
			"failures": failures,
		},
	}, nil
}

func (t *FreshInstallTool) runResetPath(profile, adminEmail string, runCoreSmoke bool) (string, error) {
	var log strings.Builder
	resetTool, ok := tools.Global().Get("reset")
	if !ok {
		return log.String(), fmt.Errorf("reset tool not registered")
	}
	result, err := resetTool.Execute(map[string]any{
		"confirm":                   true,
		"profile":                   profile,
		"enable_agent_creation":     true,
		"enable_ecosystem_creation": true,
	})
	if err != nil {
		return log.String(), err
	}
	log.WriteString(result.Message)
	if !result.Success {
		if result.Error != "" {
			return log.String(), fmt.Errorf("%s", result.Error)
		}
		return log.String(), fmt.Errorf("reset failed")
	}

	if err := t.runAssertions(adminEmail); err != nil {
		return log.String(), err
	}
	if runCoreSmoke {
		out, err := t.runCoreSmoke()
		log.WriteString(out)
		if err != nil {
			return log.String(), err
		}
	}
	return log.String(), nil
}

func (t *FreshInstallTool) runBootstrapPath(adminEmail, textModel string, runCoreSmoke bool) (string, error) {
	var log strings.Builder
	if err := t.wipeDevVolumes(); err != nil {
		return log.String(), fmt.Errorf("wipe volumes: %w", err)
	}
	log.WriteString("Dev volumes wiped.\n")

	if err := t.composeUp(); err != nil {
		return log.String(), fmt.Errorf("compose up: %w", err)
	}
	log.WriteString("Stack started (empty DB).\n")

	if err := t.waitForAPI(20 * time.Minute); err != nil {
		return log.String(), err
	}
	log.WriteString("API healthy.\n")

	if err := t.postBootstrap(adminEmail, textModel, 45*time.Minute); err != nil {
		return log.String(), err
	}
	log.WriteString("Bootstrap completed.\n")

	if err := t.runAssertions(adminEmail); err != nil {
		return log.String(), err
	}
	if runCoreSmoke {
		out, err := t.runCoreSmoke()
		log.WriteString(out)
		if err != nil {
			return log.String(), err
		}
	}
	return log.String(), nil
}

func (t *FreshInstallTool) wipeDevVolumes() error {
	composeFile := lifecycle.ResolveComposeFile()
	if composeFile == "" {
		return fmt.Errorf("docker compose file not found")
	}
	if root := repoRootFromCompose(composeFile); root != "" {
		if _, err := dockerenv.EnsureSecrets(root); err != nil {
			return fmt.Errorf("provision docker/.env: %w", err)
		}
	}
	args := []string{"compose", "-f", composeFile, "down", "-v"}
	cmd := executil.Command("docker", args...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		return fmt.Errorf("%w: %s", err, strings.TrimSpace(string(out)))
	}
	return nil
}

func (t *FreshInstallTool) composeUp() error {
	composeFile := lifecycle.ResolveComposeFile()
	args := []string{"compose", "-f", composeFile, "up", "-d"}
	cmd := executil.Command("docker", args...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		return fmt.Errorf("%w: %s", err, strings.TrimSpace(string(out)))
	}
	return nil
}

func (t *FreshInstallTool) waitForAPI(timeout time.Duration) error {
	deadline := time.Now().Add(timeout)
	client := &http.Client{Timeout: 5 * time.Second}
	for time.Now().Before(deadline) {
		resp, err := client.Get("http://127.0.0.1:8000/health")
		if err == nil {
			body, _ := io.ReadAll(resp.Body)
			_ = resp.Body.Close()
			if resp.StatusCode == http.StatusOK {
				var data map[string]any
				if json.Unmarshal(body, &data) == nil {
					if status, _ := data["status"].(string); strings.EqualFold(status, "healthy") {
						return nil
					}
				} else {
					return nil
				}
			}
		}
		time.Sleep(2 * time.Second)
	}
	return fmt.Errorf("API /health did not become ready within %s", timeout)
}

type bootstrapRequest struct {
	PlatformName        string `json:"platform_name"`
	AdminEmail          string `json:"admin_email"`
	AdminName           string `json:"admin_name"`
	LLMProvider         string `json:"llm_provider"`
	APIKey              string `json:"api_key"`
	TextGenerationModel string `json:"text_generation_model"`
}

func (t *FreshInstallTool) postBootstrap(adminEmail, textModel string, timeout time.Duration) error {
	body := bootstrapRequest{
		PlatformName:        "LaborForge",
		AdminEmail:          adminEmail,
		AdminName:           "Fresh Install",
		LLMProvider:         "ollama",
		APIKey:              "",
		TextGenerationModel: textModel,
	}
	raw, err := json.Marshal(body)
	if err != nil {
		return err
	}

	client := &http.Client{Timeout: timeout}
	resp, err := client.Post(
		"http://127.0.0.1:8000/api/setup/bootstrap",
		"application/json",
		bytes.NewReader(raw),
	)
	if err != nil {
		return fmt.Errorf("bootstrap request: %w", err)
	}
	defer resp.Body.Close()
	respBody, _ := io.ReadAll(resp.Body)

	var parsed map[string]any
	_ = json.Unmarshal(respBody, &parsed)
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("bootstrap HTTP %d: %s", resp.StatusCode, strings.TrimSpace(string(respBody)))
	}
	if success, _ := parsed["success"].(bool); !success {
		return fmt.Errorf("bootstrap failed: %s", strings.TrimSpace(string(respBody)))
	}
	return nil
}

func (t *FreshInstallTool) runAssertions(adminEmail string) error {
	dockerArgs := []string{
		"exec",
		"-e", "PYTEST_DB_MODE=shared",
		"-e", "FRESH_INSTALL_GATE=1",
		"-e", fmt.Sprintf("FRESH_INSTALL_ADMIN_EMAIL=%s", adminEmail),
		"laborforge-dev-api-1",
		"pytest", "tests/integration/system/test_fresh_install_smoke.py", "-q", "--tb=short",
	}
	cmd := executil.Command("docker", dockerArgs...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		return fmt.Errorf("%w\n%s", err, string(out))
	}
	return nil
}

func (t *FreshInstallTool) runCoreSmoke() (string, error) {
	smokeTool, ok := tools.Global().Get("smoke")
	if !ok {
		return "", fmt.Errorf("smoke tool not registered")
	}
	result, err := smokeTool.Execute(map[string]any{"suite": "core", "ecosystem_id": 1})
	if err != nil {
		return "", err
	}
	if !result.Success {
		return result.Message, fmt.Errorf("core smoke failed")
	}
	return result.Message, nil
}

func repoRootFromCompose(composeFile string) string {
	if composeFile == "" {
		return ""
	}
	dir := filepath.Dir(composeFile)
	if filepath.Base(dir) == "docker" {
		return filepath.Dir(dir)
	}
	return dir
}

func parseBoolArg(args map[string]any, key string) bool {
	v, ok := args[key]
	if !ok {
		return false
	}
	return parseBoolValue(v, false)
}

func parseBoolValue(v any, defaultVal bool) bool {
	switch t := v.(type) {
	case bool:
		return t
	case string:
		switch strings.ToLower(strings.TrimSpace(t)) {
		case "true", "1", "yes", "on":
			return true
		case "false", "0", "no", "off":
			return false
		default:
			return defaultVal
		}
	default:
		return defaultVal
	}
}
