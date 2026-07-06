package appservice

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// fakeRunner records dispatched commands; it never touches the host.
type fakeRunner struct {
	calls [][]string
	out   string
	err   error
}

func (f *fakeRunner) Look(string) (string, error) { return "found", nil }
func (f *fakeRunner) Run(_ context.Context, name string, args ...string) ([]byte, error) {
	f.calls = append(f.calls, append([]string{name}, args...))
	return []byte(f.out), f.err
}
func (f *fakeRunner) last() string {
	if len(f.calls) == 0 {
		return ""
	}
	return strings.Join(f.calls[len(f.calls)-1], " ")
}

func (f *fakeRunner) ran(sub string) bool {
	for _, c := range f.calls {
		if strings.Contains(strings.Join(c, " "), sub) {
			return true
		}
	}
	return false
}

// mkRepo creates a temp repo with a dev compose file, optionally with a .env.
func mkRepo(t *testing.T, withEnv bool) string {
	t.Helper()
	repo := t.TempDir()
	dir := filepath.Join(repo, "docker")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "docker-compose.dev.yml"), []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	if withEnv {
		_ = os.WriteFile(filepath.Join(dir, ".env"), []byte("X=1"), 0o644)
	}
	return repo
}

func TestSearchedComposeFileEnvRequirement(t *testing.T) {
	// A repo with compose but no .env is accepted loosely, rejected when env required.
	// Isolate the working dir so the cwd-walk can't find the real repo's .env.
	t.Chdir(t.TempDir())
	repo := mkRepo(t, false)
	t.Setenv("LABORFORGE_REPO", repo)
	if searchedComposeFile(false) == "" {
		t.Error("loose search should accept a compose file without .env")
	}
	if searchedComposeFile(true) != "" {
		t.Error("env-required search must skip a compose file lacking .env (e.g. a worktree)")
	}
}

func TestRunningComposeFilePicksLaborforge(t *testing.T) {
	f := &fakeRunner{out: `[{"Name":"laborforge-dev","Status":"running(54)","ConfigFiles":"C:\\Dev\\Code\\laborforge\\docker\\docker-compose.dev.yml"}]`}
	s := &Service{runner: f}
	got := s.runningComposeFile(context.Background())
	if !strings.HasSuffix(filepath.ToSlash(got), "docker/docker-compose.dev.yml") {
		t.Errorf("runningComposeFile = %q, want the laborforge-dev config file", got)
	}
}

func TestRunningComposeFileNeverPicksForeignProject(t *testing.T) {
	// A non-LaborForge compose project is running (and LaborForge is not).
	// The resolver must return "" — falling back to projects[0] would aim
	// Stop/Update/Rebuild at someone else's app.
	f := &fakeRunner{out: `[{"Name":"someones-blog","Status":"running(3)","ConfigFiles":"C:\\Dev\\blog\\docker-compose.yml"}]`}
	s := &Service{runner: f}
	if got := s.runningComposeFile(context.Background()); got != "" {
		t.Errorf("runningComposeFile = %q, want \"\" when no laborforge project is running", got)
	}
}

// fakeStreamer stands in for streamRunner: it records the dispatched command
// like fakeRunner, without touching the host, and lets a test script the
// lines StartStack would emit live plus the terminal result.
type fakeStreamer struct {
	calls [][]string
	lines []string
	out   string
	err   error
}

func (f *fakeStreamer) run(_ context.Context, name string, args []string, emit func(string)) (string, error) {
	f.calls = append(f.calls, append([]string{name}, args...))
	for _, l := range f.lines {
		emit(l)
	}
	if f.err != nil {
		return "failed", f.err
	}
	return f.out, nil
}

func (f *fakeStreamer) last() string {
	if len(f.calls) == 0 {
		return ""
	}
	return strings.Join(f.calls[len(f.calls)-1], " ")
}

func TestLifecycleDispatch(t *testing.T) {
	repo := mkRepo(t, true)
	t.Setenv("LABORFORGE_REPO", repo)

	fs := &fakeStreamer{out: "done"}
	f := &fakeRunner{out: "ok"}
	s := &Service{runner: f, streamRunner: fs.run}
	ctx := context.Background()

	if _, err := s.StartStack(ctx, nil); err != nil {
		t.Fatalf("StartStack: %v", err)
	}
	if c := fs.last(); !strings.Contains(c, "compose") || !strings.Contains(c, "up -d") {
		t.Errorf("start dispatch wrong: %s", c)
	}
	if _, err := s.StopStack(ctx); err != nil {
		t.Fatalf("StopStack: %v", err)
	}
	if c := f.last(); !strings.HasSuffix(c, "stop") {
		t.Errorf("stop dispatch wrong: %s", c)
	}
	if _, err := s.RestartStack(ctx); err != nil {
		t.Fatalf("RestartStack: %v", err)
	}
	if c := f.last(); !strings.HasSuffix(c, "restart") {
		t.Errorf("restart dispatch wrong: %s", c)
	}
}

func TestLogsDispatch(t *testing.T) {
	t.Setenv("LABORFORGE_REPO", mkRepo(t, true))

	f := &fakeRunner{out: "log line"}
	s := &Service{runner: f}
	if _, err := s.Logs(context.Background(), 200); err != nil {
		t.Fatalf("Logs: %v", err)
	}
	c := f.last()
	if !strings.Contains(c, "logs") || !strings.Contains(c, "--tail 200") {
		t.Errorf("logs dispatch wrong: %s", c)
	}
}

// TestStartStackGeneratesEnvOnFreshClone guards the exact bug this closes: a
// never-seeded checkout has no docker/.env (gitignored), and the dev compose
// has no fallback for INTERNAL_SERVICE_JWT_SECRET — so the very first Start
// Stack click failed compose interpolation before anything started. StartStack
// must provision the secrets itself, same as `lf reset`/`lf start` already do.
func TestStartStackGeneratesEnvOnFreshClone(t *testing.T) {
	// Isolate the working dir so the cwd-walk fallback in searchedComposeFile
	// can't find the real repo's already-populated docker/.env instead of the
	// fresh-clone temp repo this test is exercising (see
	// TestSearchedComposeFileEnvRequirement for the same isolation need).
	t.Chdir(t.TempDir())
	repo := mkRepo(t, false) // no .env — a genuinely fresh clone
	t.Setenv("LABORFORGE_REPO", repo)

	s := &Service{runner: &fakeRunner{out: "ok"}, streamRunner: (&fakeStreamer{out: "done"}).run}
	if _, err := s.StartStack(context.Background(), nil); err != nil {
		t.Fatalf("StartStack: %v", err)
	}
	data, err := os.ReadFile(filepath.Join(repo, "docker", ".env"))
	if err != nil {
		t.Fatalf("expected docker/.env to be generated, read failed: %v", err)
	}
	for _, key := range []string{"APP_SECRET", "AUTH_SECRET", "INTERNAL_SERVICE_JWT_SECRET"} {
		if !strings.Contains(string(data), key+"=") {
			t.Errorf("docker/.env missing generated %s", key)
		}
	}
}

// TestStartStackStreamsProgressLive guards the fix for a first-time bring-up
// (many images pulled) being indistinguishable from a hang: docker compose's
// own progress lines must reach the caller's emit callback as they happen,
// not just as a final summary once the whole command exits.
func TestStartStackStreamsProgressLive(t *testing.T) {
	t.Setenv("LABORFORGE_REPO", mkRepo(t, true))
	fs := &fakeStreamer{lines: []string{"Pulling api...", "Pulling postgres...", "Started"}, out: "done"}
	s := &Service{runner: &fakeRunner{}, streamRunner: fs.run}

	var seen []string
	if _, err := s.StartStack(context.Background(), func(line string) { seen = append(seen, line) }); err != nil {
		t.Fatalf("StartStack: %v", err)
	}
	if strings.Join(seen, "|") != strings.Join(fs.lines, "|") {
		t.Errorf("emit got %v, want %v", seen, fs.lines)
	}
}

// TestComposeFailureCarriesRealOutput guards against the Wails gotcha where
// only the error half of a (string, error) return reaches the JS caller on
// failure — a bare `exec.ExitError` renders as an undiagnosable "exit status
// 1" unless the command's actual output is folded into the error text itself.
// StopStack still goes through the batch compose() path (no image pulls, so
// no need for live streaming); StartStack's equivalent transparency fix is
// TestStartStackStreamsProgressLive above.
func TestComposeFailureCarriesRealOutput(t *testing.T) {
	t.Setenv("LABORFORGE_REPO", mkRepo(t, true))
	f := &fakeRunner{out: "some real diagnostic from docker compose", err: errors.New("exit status 1")}
	s := &Service{runner: f}
	_, err := s.StopStack(context.Background())
	if err == nil {
		t.Fatal("expected an error")
	}
	if !strings.Contains(err.Error(), "some real diagnostic from docker compose") {
		t.Errorf("error dropped the command output — Wails callers will only see %q", err.Error())
	}
}

func TestComposeFailsWithoutFile(t *testing.T) {
	// No repo env, and a temp cwd with no compose file above it.
	dir := t.TempDir()
	t.Setenv("LABORFORGE_REPO", "")
	old, _ := os.Getwd()
	defer os.Chdir(old)
	_ = os.Chdir(dir)

	s := &Service{runner: &fakeRunner{}}
	if _, err := s.StartStack(context.Background(), nil); err == nil {
		t.Error("expected an error when the compose file can't be found")
	}
}
