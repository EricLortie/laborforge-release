// Package gitsync provides local git working-tree operations for the `lf sync`
// wizard (branch listing, checkout, fetch, pull, stash). The CLI previously only
// had read-only git helpers (in rebuildtools); this adds the mutation surface.
//
// CRITICAL: every operation targets the checkout the running stack is mounted
// from — NOT necessarily the process working directory. The dev compose
// bind-mounts the repo root the compose file lives under into the containers, so
// callers resolve the root via RepoRoot(composeFile) (`git -C <composeDir>
// rev-parse --show-toplevel`) and pass that to every other function. Running the
// wizard from a linked worktree must still drive git against that mounted root,
// or a checkout wouldn't change the code the containers actually run.
package gitsync

import (
	"errors"
	"fmt"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/executil"
)

// ErrNonFastForward signals PullFFOnly could not fast-forward (the local branch
// has diverged from its upstream). Callers keep the local tip and warn.
var ErrNonFastForward = errors.New("local branch has diverged from upstream (non-fast-forward)")

// BranchInfo describes a branch for the picker.
type BranchInfo struct {
	Name     string // short name, e.g. "main" or "claude/foo"
	Ref      string // ref to act on (short name for local; "origin/<name>" for remote-only)
	Upstream string // configured upstream short name, if any
	Remote   bool   // true when this is a remote-only branch (no local counterpart)
	Current  bool   // true when currently checked out
}

// run executes git in dir and returns trimmed stdout, folding stderr into the
// error so callers get the real git message.
func run(dir string, args ...string) (string, error) {
	cmd := executil.Command("git", args...)
	cmd.Dir = dir
	out, err := cmd.Output()
	if err != nil {
		var ee *exec.ExitError
		if errors.As(err, &ee) && len(ee.Stderr) > 0 {
			return "", fmt.Errorf("git %s: %s", strings.Join(args, " "), strings.TrimSpace(string(ee.Stderr)))
		}
		return "", fmt.Errorf("git %s: %w", strings.Join(args, " "), err)
	}
	return strings.TrimSpace(string(out)), nil
}

// RepoRoot returns the top-level directory of the checkout that owns the given
// compose file — the tree the running stack is bind-mounted from. Pass the
// compose file path resolved by the caller (e.g. lifecycle.findComposeFile()).
func RepoRoot(composeFile string) (string, error) {
	dir := filepath.Dir(composeFile)
	if dir == "" {
		dir = "."
	}
	return run(dir, "rev-parse", "--show-toplevel")
}

// IsLinkedWorktree reports whether root is a linked git worktree (its git dir
// lives under <main>/.git/worktrees/). Used to warn the operator that the
// wizard targets the mounted checkout, which may differ from their shell cwd.
func IsLinkedWorktree(root string) (bool, error) {
	gitDir, err := run(root, "rev-parse", "--git-dir")
	if err != nil {
		return false, err
	}
	return strings.Contains(filepath.ToSlash(gitDir), "/worktrees/"), nil
}

// CurrentBranch returns the checked-out branch, or "HEAD" when detached.
func CurrentBranch(root string) (string, error) {
	return run(root, "rev-parse", "--abbrev-ref", "HEAD")
}

// CurrentCommit returns the full HEAD SHA.
func CurrentCommit(root string) (string, error) {
	return run(root, "rev-parse", "HEAD")
}

// CurrentCommitShort returns the short HEAD SHA.
func CurrentCommitShort(root string) (string, error) {
	return run(root, "rev-parse", "--short", "HEAD")
}

// IsDetached reports whether HEAD is detached.
func IsDetached(root string) (bool, error) {
	b, err := CurrentBranch(root)
	if err != nil {
		return false, err
	}
	return b == "HEAD", nil
}

// RevParse resolves a ref to its SHA.
func RevParse(root, ref string) (string, error) {
	return run(root, "rev-parse", ref)
}

// ListBranches returns local branches first (current marked), then remote-only
// branches under origin, deduped by short name.
func ListBranches(root string) ([]BranchInfo, error) {
	cur, _ := CurrentBranch(root)

	localOut, err := run(root, "for-each-ref", "--format=%(refname:short)%09%(upstream:short)", "refs/heads")
	if err != nil {
		return nil, err
	}
	var branches []BranchInfo
	have := map[string]bool{}
	for _, line := range strings.Split(localOut, "\n") {
		line = strings.TrimRight(line, "\r")
		if strings.TrimSpace(line) == "" {
			continue
		}
		parts := strings.SplitN(line, "\t", 2)
		name := strings.TrimSpace(parts[0])
		upstream := ""
		if len(parts) > 1 {
			upstream = strings.TrimSpace(parts[1])
		}
		have[name] = true
		branches = append(branches, BranchInfo{Name: name, Ref: name, Upstream: upstream, Current: name == cur})
	}

	// Remote-only branches (origin/*) that have no local counterpart.
	if remoteOut, rerr := run(root, "for-each-ref", "--format=%(refname:short)", "refs/remotes/origin"); rerr == nil {
		for _, line := range strings.Split(remoteOut, "\n") {
			short := strings.TrimSpace(strings.TrimRight(line, "\r"))
			if short == "" || strings.HasSuffix(short, "/HEAD") {
				continue
			}
			name := strings.TrimPrefix(short, "origin/")
			if name == "" || have[name] {
				continue
			}
			have[name] = true
			branches = append(branches, BranchInfo{Name: name, Ref: short, Remote: true, Upstream: short})
		}
	}
	return branches, nil
}

// Fetch updates remote-tracking refs from origin (pruning deleted ones).
func Fetch(root string) error {
	_, err := run(root, "fetch", "--prune", "origin")
	return err
}

// IsDirty reports whether the working tree has staged/unstaged/untracked changes
// and returns the porcelain status lines.
func IsDirty(root string) (bool, []string, error) {
	out, err := run(root, "status", "--porcelain")
	if err != nil {
		return false, nil, err
	}
	if out == "" {
		return false, nil, nil
	}
	var files []string
	for _, l := range strings.Split(out, "\n") {
		if s := strings.TrimSpace(l); s != "" {
			files = append(files, s)
		}
	}
	return len(files) > 0, files, nil
}

// Stash saves working-tree changes (including untracked). Returns false when
// there was nothing to stash. Never auto-popped (cross-branch pop can conflict).
func Stash(root string) (bool, error) {
	out, err := run(root, "stash", "push", "--include-untracked", "-m", "lf-sync autostash")
	if err != nil {
		return false, err
	}
	if strings.Contains(out, "No local changes") {
		return false, nil
	}
	return true, nil
}

// StashPop restores the most recent stash. Best-effort; used only on the
// checkout-failure recovery path.
func StashPop(root string) error {
	_, err := run(root, "stash", "pop")
	return err
}

// Checkout switches to the target branch, creating a tracking branch for a
// remote-only target.
func Checkout(root string, b BranchInfo) error {
	if b.Remote {
		_, err := run(root, "checkout", "-b", b.Name, "--track", "origin/"+b.Name)
		return err
	}
	_, err := run(root, "checkout", b.Name)
	return err
}

// PullFFOnly fast-forwards the current branch to its upstream. It is a no-op
// when no upstream is configured, and returns ErrNonFastForward when the local
// branch has diverged (caller keeps the local tip and warns).
func PullFFOnly(root string) error {
	if _, err := run(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"); err != nil {
		return nil // no upstream → nothing to pull
	}
	if _, err := run(root, "pull", "--ff-only"); err != nil {
		msg := strings.ToLower(err.Error())
		if strings.Contains(msg, "non-fast-forward") || strings.Contains(msg, "not possible to fast-forward") || strings.Contains(msg, "cannot fast-forward") {
			return ErrNonFastForward
		}
		return err
	}
	return nil
}
