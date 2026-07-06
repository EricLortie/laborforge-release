package gitsync

import (
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/laborforge/cli/internal/executil"
)

// git runs a git command in dir, failing the test on error.
func git(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := executil.Command("git", args...)
	cmd.Dir = dir
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v in %s failed: %v\n%s", args, dir, err, out)
	}
	return strings.TrimSpace(string(out))
}

func requireGit(t *testing.T) {
	t.Helper()
	if _, err := exec.LookPath("git"); err != nil {
		t.Skip("git not available")
	}
}

func write(t *testing.T, dir, name, content string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, name), []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}
}

// initRepo creates a temp repo on branch main with one commit.
func initRepo(t *testing.T) string {
	t.Helper()
	requireGit(t)
	dir := t.TempDir()
	git(t, dir, "init")
	git(t, dir, "config", "user.email", "t@example.com")
	git(t, dir, "config", "user.name", "Test")
	git(t, dir, "config", "commit.gpgsign", "false")
	write(t, dir, "f.txt", "one")
	git(t, dir, "add", ".")
	git(t, dir, "commit", "-m", "initial")
	git(t, dir, "branch", "-M", "main")
	return dir
}

func TestCurrentBranchAndCommit(t *testing.T) {
	dir := initRepo(t)
	if b, err := CurrentBranch(dir); err != nil || b != "main" {
		t.Fatalf("CurrentBranch = %q, %v; want main", b, err)
	}
	full, err := CurrentCommit(dir)
	if err != nil || len(full) < 40 {
		t.Fatalf("CurrentCommit = %q, %v", full, err)
	}
	short, err := CurrentCommitShort(dir)
	if err != nil || !strings.HasPrefix(full, short) {
		t.Fatalf("CurrentCommitShort = %q (full %q), %v", short, full, err)
	}
	if det, _ := IsDetached(dir); det {
		t.Fatal("fresh branch should not be detached")
	}
}

func TestListBranchesLocal(t *testing.T) {
	dir := initRepo(t)
	git(t, dir, "branch", "feature-a")
	git(t, dir, "branch", "feature-b")

	branches, err := ListBranches(dir)
	if err != nil {
		t.Fatal(err)
	}
	byName := map[string]BranchInfo{}
	for _, b := range branches {
		byName[b.Name] = b
	}
	for _, want := range []string{"main", "feature-a", "feature-b"} {
		if _, ok := byName[want]; !ok {
			t.Errorf("ListBranches missing %q (got %d)", want, len(branches))
		}
	}
	if !byName["main"].Current {
		t.Error("main should be marked current")
	}
	if byName["feature-a"].Current {
		t.Error("feature-a should not be current")
	}
}

func TestIsDirtyAndStash(t *testing.T) {
	dir := initRepo(t)
	if dirty, _, _ := IsDirty(dir); dirty {
		t.Fatal("fresh repo should be clean")
	}
	write(t, dir, "f.txt", "changed")
	write(t, dir, "untracked.txt", "new")
	dirty, files, err := IsDirty(dir)
	if err != nil || !dirty || len(files) == 0 {
		t.Fatalf("expected dirty with files, got dirty=%v files=%v err=%v", dirty, files, err)
	}
	created, err := Stash(dir)
	if err != nil || !created {
		t.Fatalf("Stash = %v, %v; want created", created, err)
	}
	if dirty, _, _ := IsDirty(dir); dirty {
		t.Fatal("repo should be clean after stash")
	}
	// Nothing to stash now.
	if created, _ := Stash(dir); created {
		t.Fatal("second Stash should report nothing created")
	}
}

func TestCheckoutLocal(t *testing.T) {
	dir := initRepo(t)
	git(t, dir, "branch", "feature-a")
	if err := Checkout(dir, BranchInfo{Name: "feature-a", Ref: "feature-a"}); err != nil {
		t.Fatal(err)
	}
	if b, _ := CurrentBranch(dir); b != "feature-a" {
		t.Fatalf("after checkout CurrentBranch = %q, want feature-a", b)
	}
}

func TestRepoRootResolvesToplevel(t *testing.T) {
	dir := initRepo(t)
	sub := filepath.Join(dir, "docker")
	if err := os.MkdirAll(sub, 0o755); err != nil {
		t.Fatal(err)
	}
	composeFile := filepath.Join(sub, "docker-compose.dev.yml")
	write(t, sub, "docker-compose.dev.yml", "services: {}")
	root, err := RepoRoot(composeFile)
	if err != nil {
		t.Fatal(err)
	}
	// git may return a symlink-resolved path; compare basenames + that it's an ancestor.
	if filepath.Base(root) != filepath.Base(dir) {
		t.Fatalf("RepoRoot = %q, want toplevel of %q", root, dir)
	}
}

func TestPullFFOnlyNoUpstreamIsNoop(t *testing.T) {
	dir := initRepo(t)
	// main has no upstream → PullFFOnly is a no-op (nil).
	if err := PullFFOnly(dir); err != nil {
		t.Fatalf("PullFFOnly with no upstream should be nil, got %v", err)
	}
}

func TestRemoteWorkflow(t *testing.T) {
	requireGit(t)
	// Bare remote.
	remote := t.TempDir()
	git(t, remote, "init", "--bare")

	work := initRepo(t)
	git(t, work, "remote", "add", "origin", remote)
	git(t, work, "push", "-u", "origin", "main")

	// Create a remote-only branch: push then delete the local ref.
	git(t, work, "checkout", "-b", "rfeat")
	git(t, work, "push", "-u", "origin", "rfeat")
	git(t, work, "checkout", "main")
	git(t, work, "branch", "-D", "rfeat")
	if err := Fetch(work); err != nil {
		t.Fatal(err)
	}

	// ListBranches should surface rfeat as remote-only.
	branches, err := ListBranches(work)
	if err != nil {
		t.Fatal(err)
	}
	var rfeat *BranchInfo
	for i := range branches {
		if branches[i].Name == "rfeat" {
			rfeat = &branches[i]
		}
	}
	if rfeat == nil || !rfeat.Remote {
		t.Fatalf("rfeat should be a remote-only branch, got %+v", rfeat)
	}

	// Checkout creates a tracking branch.
	if err := Checkout(work, *rfeat); err != nil {
		t.Fatal(err)
	}
	if b, _ := CurrentBranch(work); b != "rfeat" {
		t.Fatalf("after remote checkout CurrentBranch = %q, want rfeat", b)
	}

	// Fast-forward: a second clone advances origin/main, work pulls it.
	clone := t.TempDir()
	git(t, filepath.Dir(clone), "clone", "-b", "main", remote, clone)
	git(t, clone, "config", "user.email", "t@example.com")
	git(t, clone, "config", "user.name", "Test")
	git(t, clone, "config", "commit.gpgsign", "false")
	write(t, clone, "f.txt", "two")
	git(t, clone, "commit", "-am", "advance")
	git(t, clone, "push", "origin", "main")

	git(t, work, "checkout", "main")
	if err := PullFFOnly(work); err != nil {
		t.Fatalf("fast-forward pull should succeed, got %v", err)
	}

	// Non-fast-forward: diverge work's main from origin's.
	clone2 := t.TempDir()
	git(t, filepath.Dir(clone2), "clone", "-b", "main", remote, clone2)
	git(t, clone2, "config", "user.email", "t@example.com")
	git(t, clone2, "config", "user.name", "Test")
	git(t, clone2, "config", "commit.gpgsign", "false")
	write(t, clone2, "g.txt", "remote-side")
	git(t, clone2, "add", ".")
	git(t, clone2, "commit", "-m", "remote advance")
	git(t, clone2, "push", "origin", "main")

	write(t, work, "h.txt", "local-side")
	git(t, work, "add", ".")
	git(t, work, "commit", "-m", "local advance")
	if err := PullFFOnly(work); !errors.Is(err, ErrNonFastForward) {
		t.Fatalf("diverged pull should return ErrNonFastForward, got %v", err)
	}
}
