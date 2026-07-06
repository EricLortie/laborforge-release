package appservice

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/diskcleanup"
	"github.com/laborforge/cli/internal/executil"
)

// DiskPrune reclaims Docker build cache + dangling images (the safe set) and
// returns a per-step summary. Mutating but non-destructive to data.
func (s *Service) DiskPrune(ctx context.Context) (string, error) {
	release, err := s.excl.begin("a disk prune")
	if err != nil {
		return "", err
	}
	defer release()
	steps := diskcleanup.Prune(ctx, s.runner, diskcleanup.DefaultPruneOptions())
	var b strings.Builder
	for _, st := range steps {
		switch {
		case st.Err != nil:
			fmt.Fprintf(&b, "%s: error: %v\n", st.Name, st.Err)
		case st.Reclaimed != "":
			fmt.Fprintf(&b, "%s — %s\n", st.Name, st.Reclaimed)
		default:
			fmt.Fprintf(&b, "%s — done\n", st.Name)
		}
	}
	if b.Len() == 0 {
		return "Nothing to prune.", nil
	}
	return b.String(), nil
}

// DiskCompact launches the self-elevating helper that compacts the WSL2 data
// disk to return space to C: (Windows only). It needs admin + briefly stops
// Docker, so it runs as a separate elevated process the user approves.
func (s *Service) DiskCompact(ctx context.Context) (string, error) {
	release, err := s.excl.begin("a disk compact")
	if err != nil {
		return "", err
	}
	defer release()
	rep, err := diskcleanup.GenerateReport(ctx, s.runner)
	if err != nil {
		return "", err
	}
	if !rep.Windows || rep.VhdxPath == "" {
		return "Compact is only needed on Windows/WSL2.", nil
	}
	home, _ := os.UserHomeDir()
	path, err := diskcleanup.WriteCompactScript(filepath.Join(home, ".laborforge"), rep.VhdxPath)
	if err != nil {
		return "", fmt.Errorf("write compact helper: %w", err)
	}
	launch := executil.Command("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path)
	if err := launch.Start(); err != nil {
		return "Could not auto-launch. Run it manually (it self-elevates): " + path, nil
	}
	return fmt.Sprintf("Launched the compact helper (%.1f GB disk). Approve the UAC prompt; "+
		"Docker briefly stops and your containers auto-recover. C: space returns when it finishes.", rep.VhdxSizeGB), nil
}
