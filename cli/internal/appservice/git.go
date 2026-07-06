package appservice

import (
	"context"
	"fmt"
	"path/filepath"
	"strconv"
	"strings"
)

// GitView is the repo state for the Git panel.
type GitView struct {
	Available  bool   `json:"available"` // a git repo was found
	RepoRoot   string `json:"repo_root"`
	Branch     string `json:"branch"`
	Dirty      bool   `json:"dirty"`
	Ahead      int    `json:"ahead"`
	Behind     int    `json:"behind"`
	LastCommit string `json:"last_commit"`
}

// repoRoot derives the repo from the resolved compose file (<repo>/docker/...).
func (s *Service) repoRoot(ctx context.Context) string {
	cf := s.resolveCompose(ctx)
	if cf == "" {
		return ""
	}
	return filepath.Dir(filepath.Dir(cf))
}

// GitInfo reports the repo's branch, dirty state, and ahead/behind vs upstream.
// Read-only. Available=false when no repo is present (e.g. an installed app).
func (s *Service) GitInfo(ctx context.Context) (*GitView, error) {
	repo := s.repoRoot(ctx)
	v := &GitView{RepoRoot: repo}
	if repo == "" {
		return v, nil
	}
	if _, err := s.runner.Run(ctx, "git", "-C", repo, "rev-parse", "--is-inside-work-tree"); err != nil {
		return v, nil
	}
	v.Available = true

	if out, err := s.runner.Run(ctx, "git", "-C", repo, "rev-parse", "--abbrev-ref", "HEAD"); err == nil {
		v.Branch = strings.TrimSpace(string(out))
	}
	if out, err := s.runner.Run(ctx, "git", "-C", repo, "status", "--porcelain"); err == nil {
		v.Dirty = strings.TrimSpace(string(out)) != ""
	}
	if out, err := s.runner.Run(ctx, "git", "-C", repo, "log", "-1", "--format=%h %s"); err == nil {
		v.LastCommit = strings.TrimSpace(string(out))
	}
	if out, err := s.runner.Run(ctx, "git", "-C", repo, "rev-list", "--left-right", "--count", "HEAD...@{upstream}"); err == nil {
		fields := strings.Fields(strings.TrimSpace(string(out)))
		if len(fields) == 2 {
			v.Ahead, _ = strconv.Atoi(fields[0])
			v.Behind, _ = strconv.Atoi(fields[1])
		}
	}
	return v, nil
}

// GitPull fast-forwards the repo to the latest upstream. Mutating. ff-only is
// the safe arbiter: it keeps local changes when they don't conflict and errors
// (without clobbering) when they would — so it's fine to attempt on a dirty tree.
func (s *Service) GitPull(ctx context.Context) (string, error) {
	release, err := s.excl.begin("a pull")
	if err != nil {
		return "", err
	}
	defer release()
	rec := s.ops.start("pull", "Pulling latest")
	repo := s.repoRoot(ctx)
	if repo == "" {
		s.ops.finish(false)
		return "", fmt.Errorf("no repo found to pull")
	}
	rec("$ git -C " + repo + " pull --ff-only")
	out, runErr := s.runner.Run(ctx, "git", "-C", repo, "pull", "--ff-only")
	text := strings.TrimSpace(string(out))
	for _, ln := range strings.Split(text, "\n") {
		if ln != "" {
			rec(ln)
		}
	}
	s.ops.finish(runErr == nil)
	return text, runErr
}

// RebuildCommand returns the shell command that rebuilds + restarts the core
// services, for the "Rebuild in terminal" escape hatch — a real console where
// streaming is the OS's job, identical to running it by hand.
func (s *Service) RebuildCommand(ctx context.Context) (string, error) {
	file := s.resolveCompose(ctx)
	if file == "" {
		return "", fmt.Errorf("no compose file found to rebuild")
	}
	svcs := "api worker worker-low celery-beat"
	return fmt.Sprintf("docker compose -f %q build %s && docker compose -f %q up -d %s", file, svcs, file, svcs), nil
}

// RebuildStream rebuilds the core services and brings them back up, streaming
// output line-by-line via emit. Mutating and slow (minutes) — streaming is what
// lets the UI show continuous progress and a live completion signal.
func (s *Service) RebuildStream(ctx context.Context, emit func(string)) (string, error) {
	release, err := s.excl.begin("a rebuild")
	if err != nil {
		return "", err
	}
	defer release()
	rec := s.ops.start("rebuild", "Rebuilding core services")
	log := func(l string) { rec(l); emit(l) } // record (reload-safe) + emit (live)
	file := s.resolveCompose(ctx)
	if file == "" {
		s.ops.finish(false)
		return "", fmt.Errorf("no compose file found to rebuild")
	}
	services := []string{"api", "worker", "worker-low", "celery-beat"}
	log("$ docker compose build " + strings.Join(services, " "))
	if _, err := streamCommand(ctx, "docker", append([]string{"compose", "-f", file, "build"}, services...), log); err != nil {
		s.ops.finish(false)
		return "failed", err
	}
	log("$ docker compose up -d " + strings.Join(services, " "))
	res, err := streamCommand(ctx, "docker", append([]string{"compose", "-f", file, "up", "-d"}, services...), log)
	s.ops.finish(err == nil)
	return res, err
}
