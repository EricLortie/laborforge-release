package diskcleanup

import (
	"context"
	"strings"
	"testing"
)

// fakeRunner scripts subprocess output via a handler so tests never touch the host.
type fakeRunner struct {
	calls   [][]string
	handler func(args []string) (string, error)
}

func (f *fakeRunner) Look(string) (string, error) { return "found", nil }

func (f *fakeRunner) Run(_ context.Context, name string, args ...string) ([]byte, error) {
	f.calls = append(f.calls, append([]string{name}, args...))
	if f.handler == nil {
		return nil, nil
	}
	s, err := f.handler(args)
	return []byte(s), err
}

func argsContain(args []string, want string) bool {
	for _, a := range args {
		if a == want {
			return true
		}
	}
	return false
}

func (f *fakeRunner) ran(sub string) bool {
	for _, c := range f.calls {
		if strings.Contains(strings.Join(c, " "), sub) {
			return true
		}
	}
	return false
}

func TestDormantProjects(t *testing.T) {
	r := &fakeRunner{handler: func(args []string) (string, error) {
		if argsContain(args, "-a") { // `ps -a` → all projects
			return "laborforge-dev\nlaborforge-fed\nlaborforge-dev\n", nil
		}
		return "laborforge-dev\n", nil // `ps` → running only
	}}
	got := DormantProjects(context.Background(), r)
	if len(got) != 1 || got[0] != "laborforge-fed" {
		t.Fatalf("expected [laborforge-fed], got %v", got)
	}
}

func TestPruneDispatch(t *testing.T) {
	r := &fakeRunner{handler: func(args []string) (string, error) {
		if argsContain(args, "builder") {
			return "deleted...\nTotal reclaimed space: 30.04GB\n", nil
		}
		return "", nil
	}}
	steps := Prune(context.Background(), r, PruneOptions{BuildCache: true, Dangling: true, Containers: true})
	if len(steps) != 3 {
		t.Fatalf("expected 3 prune steps, got %d", len(steps))
	}
	if steps[0].Name != "build cache" || steps[0].Reclaimed != "Total reclaimed space: 30.04GB" {
		t.Errorf("build cache step wrong: %+v", steps[0])
	}
	if !r.ran("builder prune -af") || !r.ran("image prune -f") || !r.ran("container prune -f") {
		t.Errorf("expected all three prune commands, calls=%v", r.calls)
	}
}

func TestDefaultPruneOptionsAreSafe(t *testing.T) {
	o := DefaultPruneOptions()
	if !o.BuildCache || !o.Dangling || o.Containers {
		t.Errorf("default prune should be cache+dangling only, got %+v", o)
	}
}

func TestExtractReclaimed(t *testing.T) {
	if got := extractReclaimed("foo\nTotal reclaimed space: 1.2GB\nbar"); got != "Total reclaimed space: 1.2GB" {
		t.Errorf("got %q", got)
	}
	if got := extractReclaimed("nothing here"); got != "" {
		t.Errorf("expected empty, got %q", got)
	}
}

func TestRemoveProjectRefusesRunning(t *testing.T) {
	r := &fakeRunner{handler: func(args []string) (string, error) {
		if args[0] == "ps" && !argsContain(args, "-aq") {
			return "laborforge-fed\n", nil // running set includes the project
		}
		return "", nil
	}}
	_, err := RemoveProject(context.Background(), r, "laborforge-fed")
	if err == nil || !strings.Contains(err.Error(), "running containers") {
		t.Fatalf("expected refusal for a running project, got %v", err)
	}
	if r.ran("rm -f") || r.ran("rmi") {
		t.Errorf("must not remove anything when the project is running")
	}
}

func TestRemoveProjectRemoves(t *testing.T) {
	r := &fakeRunner{handler: func(args []string) (string, error) {
		switch {
		case args[0] == "ps" && argsContain(args, "-aq"):
			return "c1\nc2\n", nil
		case args[0] == "ps": // running set empty → not running
			return "", nil
		case args[0] == "images":
			return "img1\nimg1\nimg2\n", nil // duplicate ID → exercises dedupe
		case args[0] == "volume" && args[1] == "ls":
			return "v1\nv2\n", nil
		default:
			return "", nil
		}
	}}
	log, err := RemoveProject(context.Background(), r, "laborforge-fed")
	if err != nil {
		t.Fatalf("RemoveProject: %v", err)
	}
	for _, want := range []string{"2 container", "2 image", "2 volume"} {
		if !strings.Contains(log, want) {
			t.Errorf("log missing %q: %s", want, log)
		}
	}
	if !r.ran("rm -f c1 c2") || !r.ran("rmi -f") || !r.ran("volume rm v1") {
		t.Errorf("expected removal commands, calls=%v", r.calls)
	}
}

func TestDiskpartScript(t *testing.T) {
	path := `C:\Users\webst\AppData\Local\Docker\wsl\disk\docker_data.vhdx`
	s := DiskpartScript(path)
	for _, want := range []string{"attach vdisk readonly", "compact vdisk", path} {
		if !strings.Contains(s, want) {
			t.Errorf("diskpart script missing %q: %s", want, s)
		}
	}
	// Regression: the path must NOT be Go-escaped into double backslashes —
	// diskpart rejects "C:\\Users\\..." with "must be fully qualified".
	if strings.Contains(s, `\\`) {
		t.Errorf("diskpart script has double-backslashes (Go-escaped path): %s", s)
	}
}

func TestCompactScriptSelfElevates(t *testing.T) {
	path := `C:\Users\webst\AppData\Local\Docker\wsl\disk\docker_data.vhdx`
	s := CompactScript(path)
	for _, want := range []string{"RunAs", "compact vdisk", "wsl --shutdown", "$vhdx = '" + path + "'"} {
		if !strings.Contains(s, want) {
			t.Errorf("compact script missing %q", want)
		}
	}
	// Regression: the embedded path must use single backslashes (PowerShell
	// single-quoted literal), not Go's %q double-backslash escaping.
	if strings.Contains(s, `\\`) {
		t.Errorf("compact script has double-backslashes (Go-escaped path): %s", s)
	}
}
