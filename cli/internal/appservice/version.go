package appservice

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// VersionView is the app + codebase identity shown in the sidebar footer.
type VersionView struct {
	AppVersion string `json:"app_version"` // the repo's VERSION file, or "dev"
	RepoFound  bool   `json:"repo_found"`  // a source checkout is present
	Branch     string `json:"branch"`
	ShortSHA   string `json:"short_sha"`
	Dirty      bool   `json:"dirty"`
	Ahead      int    `json:"ahead"`
	Behind     int    `json:"behind"`
	LastCommit string `json:"last_commit"`

	// Desktop binary identity (axis 3) — distinct from the platform code/stack
	// above. DesktopBuild is the ldflags-stamped build of the Console exe itself
	// ("dev" when unstamped); DesktopUpdateAvailable is true only when that build
	// is known to be behind the checked-out source. Populated by the desktop App
	// layer (cli/desktop/app.go), not the GUI-agnostic CLI, so the UI can stop
	// implying the stack "Update" also updates the Console binary.
	DesktopBuild           string `json:"desktop_build"`
	DesktopUpdateAvailable bool   `json:"desktop_update_available"`

	// ReleaseStage is the product maturity label surfaced in the UI ("beta" →
	// shown as a tag over the wordmark + a chip by the version). This is the
	// single place the Console flips when LaborForge leaves beta; see
	// docs/RELEASE_STAGE.md. Empty string == GA (no badge).
	ReleaseStage string `json:"release_stage"`
}

// ReleaseStage is the Console's product-maturity label. Flip to "" (GA) when
// LaborForge leaves beta. Kept in lockstep with the platform's
// frontend/src/constants/release.ts — see docs/RELEASE_STAGE.md.
const ReleaseStage = "beta"

// Version reads the checked-out platform version (the repo's VERSION file) and
// the codebase's git identity. No network: Behind reflects the last fetch — call
// CheckUpdates (Fetch + Version) to refresh it.
func (s *Service) Version(ctx context.Context) *VersionView {
	v := &VersionView{AppVersion: "dev", ReleaseStage: ReleaseStage}
	repo := s.repoRoot(ctx)
	if repo != "" {
		if b, err := os.ReadFile(filepath.Join(repo, "VERSION")); err == nil {
			if t := strings.TrimSpace(string(b)); t != "" {
				v.AppVersion = t
			}
		}
	}
	if g, _ := s.GitInfo(ctx); g != nil && g.Available {
		v.RepoFound = true
		v.Branch = g.Branch
		v.Dirty = g.Dirty
		v.Ahead, v.Behind = g.Ahead, g.Behind
		v.LastCommit = g.LastCommit
		if f := strings.Fields(g.LastCommit); len(f) > 0 {
			v.ShortSHA = f[0] // GitInfo's LastCommit is "%h %s"
		}
	}
	return v
}

// Fetch updates remote-tracking refs so Behind is accurate. Network, ~seconds.
func (s *Service) Fetch(ctx context.Context) error {
	repo := s.repoRoot(ctx)
	if repo == "" {
		return fmt.Errorf("no source checkout found")
	}
	_, err := s.runner.Run(ctx, "git", "-C", repo, "fetch", "--quiet")
	return err
}

// UpdateStack pulls the latest code (ff-only) and rebuilds the core services,
// streaming progress. The ff-only pull is the safe arbiter for local changes —
// it keeps them when they don't conflict and errors (without clobbering) when
// they would — so we attempt it rather than pre-refusing on a dirty tree.
// Mutating and slow (minutes).
func (s *Service) UpdateStack(ctx context.Context, emit func(string)) (string, error) {
	release, err := s.excl.begin("an update")
	if err != nil {
		return "", err
	}
	defer release()
	rec := s.ops.start("update", "Updating — pull + rebuild")
	log := func(l string) { rec(l); emit(l) }
	repo := s.repoRoot(ctx)
	file := s.resolveCompose(ctx)
	if repo == "" || file == "" {
		s.ops.finish(false)
		return "", fmt.Errorf("no source checkout found to update")
	}
	log("$ git -C " + repo + " pull --ff-only")
	if _, err := streamCommand(ctx, "git", []string{"-C", repo, "pull", "--ff-only"}, log); err != nil {
		log("Pull failed — local changes likely conflict with incoming updates; resolve them and retry.")
		s.ops.finish(false)
		return "failed", err
	}
	svcs := []string{"api", "worker", "worker-low", "celery-beat"}
	log("$ docker compose build " + strings.Join(svcs, " "))
	if _, err := streamCommand(ctx, "docker", append([]string{"compose", "-f", file, "build"}, svcs...), log); err != nil {
		s.ops.finish(false)
		return "failed", err
	}
	log("$ docker compose up -d " + strings.Join(svcs, " "))
	res, err := streamCommand(ctx, "docker", append([]string{"compose", "-f", file, "up", "-d"}, svcs...), log)
	if err == nil {
		// Honest scope note: Update rebuilds the core services only. Stale MCP
		// containers are a documented failure class (CLAUDE.md) — say so rather
		// than implying the whole stack is now current.
		log("Core services updated (api, workers, celery). Frontend and MCP server images are NOT rebuilt by Update — rebuild them if the pulled changes touch platform modules or the frontend.")
	}
	s.ops.finish(err == nil)
	return res, err
}
