package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/laborforge/cli/internal/dockerenv"
	"github.com/laborforge/cli/internal/reporoot"
)

// Mode is the desktop app's landing surface. The browser already lands users on
// the site, so the app defaults to the shell (the system control surface).
type Mode string

const (
	ModeShell Mode = "shell"
	ModeSite  Mode = "site"
)

// StartStack brings the dev stack up (starts existing containers).
//
// A genuinely fresh checkout has never pulled the ~40-50 service images this
// stack needs, which can take many minutes on a slow connection. The batch
// `compose()` helper (CombinedOutput, nothing surfaced until the whole command
// exits) made that indistinguishable from a hang — "Starting stack…" would sit
// in the console with nothing else, for as long as the pull took, with no way
// to tell progress from a stall. emit streams docker compose's own per-service
// "Pulling"/"Created"/"Started" lines live, the same pattern RunBootstrap and
// Reset already use.
func (s *Service) StartStack(ctx context.Context, emit func(string)) (string, error) {
	release, err := s.excl.begin("a stack start")
	if err != nil {
		return "", err
	}
	defer release()
	file := s.resolveCompose(ctx)
	if file == "" {
		return "", fmt.Errorf("could not locate a usable docker-compose.dev.yml (set %s to the repo root)", reporoot.EnvHint())
	}
	if root := composeRoot(file); root != "" {
		_, _ = dockerenv.EnsureSecrets(root)
	}
	if emit == nil {
		emit = func(string) {}
	}
	return s.stream(ctx, "docker", []string{"compose", "-f", file, "up", "-d"}, emit)
}

// StopStack stops the dev stack's containers (keeps data).
func (s *Service) StopStack(ctx context.Context) (string, error) {
	release, err := s.excl.begin("a stack stop")
	if err != nil {
		return "", err
	}
	defer release()
	return s.compose(ctx, "stop")
}

// RestartStack restarts the dev stack's containers.
func (s *Service) RestartStack(ctx context.Context) (string, error) {
	release, err := s.excl.begin("a stack restart")
	if err != nil {
		return "", err
	}
	defer release()
	return s.compose(ctx, "restart")
}

// Logs returns the last `tail` lines of the stack's combined logs. Read-only —
// safe to call while the stack is busy.
func (s *Service) Logs(ctx context.Context, tail int) (string, error) {
	if tail <= 0 || tail > 1000 {
		tail = 100
	}
	return s.compose(ctx, "logs", "--no-color", "--tail", strconv.Itoa(tail))
}

// compose runs `docker compose -f <file> <args...>` and returns the output.
// These are quick lifecycle ops; richer streaming (logs, reset progress) lands
// in a later slice.
func (s *Service) compose(ctx context.Context, args ...string) (string, error) {
	file := s.resolveCompose(ctx)
	if file == "" {
		return "", fmt.Errorf("could not locate a usable docker-compose.dev.yml (set %s to the repo root)", reporoot.EnvHint())
	}
	// A fresh clone's docker/.env is gitignored and doesn't exist yet — the dev
	// compose has no fallback for INTERNAL_SERVICE_JWT_SECRET, so the very first
	// `docker compose up` fails at variable interpolation before anything starts.
	// `lf reset`/`lf start` already guard this at their own chokepoint (see
	// internal/tools/docker/helpers.go); the desktop app's compose path had never
	// been given the same guard, so Start Stack on a never-seeded checkout failed
	// this way. Best-effort: on failure the compose command below still runs and
	// surfaces the real error.
	if root := composeRoot(file); root != "" {
		_, _ = dockerenv.EnsureSecrets(root)
	}
	full := append([]string{"compose", "-f", file}, args...)
	out, err := s.runner.Run(ctx, "docker", full...)
	if err != nil {
		// Wails only delivers the error to the caller on failure — the (string,
		// error) return's string half is silently dropped — so the command's
		// actual stdout/stderr must be folded into the error text itself, or the
		// UI only ever sees a bare "exit status 1".
		return string(out), fmt.Errorf("%w: %s", err, strings.TrimSpace(string(out)))
	}
	return string(out), nil
}

// composeRoot derives the repo root from a resolved compose file path
// (<root>/docker/docker-compose*.yml), matching the CLI's own convention.
func composeRoot(composeFile string) string {
	dir := filepath.Dir(composeFile)
	if filepath.Base(dir) == "docker" {
		return filepath.Dir(dir)
	}
	return dir
}

// resolveCompose finds the compose file to operate on, preferring the file the
// *running* stack actually uses (so the app targets the real project even when
// launched from a worktree/build dir without a .env), then a searched file that
// has a sibling docker/.env, then any searched file.
func (s *Service) resolveCompose(ctx context.Context) string {
	if f := s.runningComposeFile(ctx); f != "" {
		return f
	}
	if f := searchedComposeFile(true); f != "" {
		return f
	}
	return searchedComposeFile(false)
}

// runningComposeFile returns the config file of a running LaborForge compose
// project, via `docker compose ls`.
func (s *Service) runningComposeFile(ctx context.Context) string {
	out, err := s.runner.Run(ctx, "docker", "compose", "ls", "--format", "json")
	if err != nil {
		return ""
	}
	var projects []struct {
		Name        string `json:"Name"`
		ConfigFiles string `json:"ConfigFiles"`
	}
	if json.Unmarshal(out, &projects) != nil {
		return ""
	}
	pick := func(cfg string) string { // ConfigFiles may be comma-separated
		if i := strings.IndexByte(cfg, ','); i >= 0 {
			return strings.TrimSpace(cfg[:i])
		}
		return strings.TrimSpace(cfg)
	}
	for _, p := range projects {
		if strings.Contains(p.Name, "laborforge") && p.ConfigFiles != "" {
			return pick(p.ConfigFiles)
		}
	}
	// No LaborForge project running. Never fall back to an arbitrary compose
	// project — Stop/Update/Rebuild would then target someone else's app. The
	// searched-file path (LABORFORGE_ROOT / cwd walk) takes over instead.
	return ""
}

// searchedComposeFile walks up from $LABORFORGE_ROOT (or an accepted alias —
// see the reporoot package) / the working dir for a dev compose file. When
// requireEnv is set, it only accepts one with a sibling docker/.env — so it
// skips a worktree checkout that lacks env vars.
func searchedComposeFile(requireEnv bool) string {
	rel := filepath.Join("docker", "docker-compose.dev.yml")
	envRel := filepath.Join("docker", ".env")
	ok := func(base string) string {
		p := filepath.Join(base, rel)
		if !fileExists(p) {
			return ""
		}
		if requireEnv && !fileExists(filepath.Join(base, envRel)) {
			return ""
		}
		return p
	}

	if repo := reporoot.FromEnv(); repo != "" {
		if p := ok(repo); p != "" {
			return p
		}
	}
	dir, err := os.Getwd()
	if err != nil {
		return ""
	}
	for i := 0; i < 8; i++ {
		if p := ok(dir); p != "" {
			return p
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return ""
}

func fileExists(p string) bool {
	_, err := os.Stat(p)
	return err == nil
}
