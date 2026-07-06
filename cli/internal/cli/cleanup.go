package cli

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/diskcleanup"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

// newCleanupCommand registers `lf cleanup` (alias `lf reclaim`): report and
// reclaim the disk the local Docker stack eats — build cache, dangling images,
// dormant stacks, and the WSL2 data disk that grows but never auto-shrinks.
func (c *CLI) newCleanupCommand() *cobra.Command {
	var prune, compact, all, containers bool
	var removeProject string

	cmd := &cobra.Command{
		Use:     "cleanup",
		Aliases: []string{"reclaim"},
		Short:   "Report and reclaim disk used by the local Docker stack",
		Long: `Cleanup reports Docker disk usage (images, build cache, volumes), the WSL2
data-disk size, and host free space, and reclaims it.

  lf cleanup                         # report only (default; changes nothing)
  lf cleanup --prune                 # prune build cache + dangling images
  lf cleanup --prune --containers    # also remove stopped containers
  lf cleanup --remove-project <name> # tear down a dormant stack (refuses if running)
  lf cleanup --compact               # compact the WSL2 disk → returns space to C:
  lf cleanup --all                   # prune + compact

The compact is Windows/WSL2-only and needs admin: it writes a self-elevating
helper and launches it (approve the UAC prompt). It briefly stops Docker;
containers with restart policy unless-stopped auto-recover.`,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runCleanup(cleanupOpts{
				prune:         prune || all,
				compact:       compact || all,
				containers:    containers,
				removeProject: removeProject,
			})
		},
	}

	cmd.Flags().BoolVar(&prune, "prune", false, "Prune build cache + dangling images")
	cmd.Flags().BoolVar(&containers, "containers", false, "Also remove stopped containers (with --prune)")
	cmd.Flags().StringVar(&removeProject, "remove-project", "", "Tear down a dormant compose project by name")
	cmd.Flags().BoolVar(&compact, "compact", false, "Compact the WSL2 data disk (Windows; returns space to C:)")
	cmd.Flags().BoolVar(&all, "all", false, "Prune and compact")

	return cmd
}

type cleanupOpts struct {
	prune         bool
	compact       bool
	containers    bool
	removeProject string
}

func (c *CLI) runCleanup(o cleanupOpts) error {
	ctx := context.Background()
	r := diskcleanup.DefaultRunner()

	rep, err := diskcleanup.GenerateReport(ctx, r)
	if err != nil {
		return err
	}
	printDiskReport(rep)

	if o.removeProject != "" {
		fmt.Println(ui.SectionHeader("Remove Stack: " + o.removeProject))
		log, err := diskcleanup.RemoveProject(ctx, r, o.removeProject)
		if err != nil {
			fmt.Println("  " + ui.ErrorMessage(err.Error()))
		} else {
			for _, line := range splitNonEmpty(log) {
				fmt.Printf("  [+] %s\n", line)
			}
		}
		fmt.Println()
	}

	if o.prune {
		opts := diskcleanup.DefaultPruneOptions()
		opts.Containers = o.containers
		fmt.Println(ui.SectionHeader("Pruning"))
		for _, s := range diskcleanup.Prune(ctx, r, opts) {
			switch {
			case s.Err != nil:
				fmt.Printf("  [x] %s: %v\n", s.Name, s.Err)
			case s.Reclaimed != "":
				fmt.Printf("  [+] %s — %s\n", s.Name, s.Reclaimed)
			default:
				fmt.Printf("  [+] %s — done\n", s.Name)
			}
		}
		fmt.Println()
	}

	if o.compact {
		return c.runCompact(ctx, rep)
	}

	if !o.prune && o.removeProject == "" {
		fmt.Println(ui.Tip("Reclaim with: --prune (cache+images), --remove-project <name> (dormant stacks), --compact (return space to C:), or --all."))
	}
	return nil
}

// runCompact writes the self-elevating helper and launches it (Windows only).
func (c *CLI) runCompact(ctx context.Context, rep *diskcleanup.Report) error {
	if !rep.Windows {
		fmt.Println(ui.Tip("Compact is Windows/WSL2-only — on this OS, prune is the whole story."))
		return nil
	}
	if rep.VhdxPath == "" {
		fmt.Println(ui.WarningMessage("Could not locate the Docker WSL2 data disk; skipping compact."))
		return nil
	}

	home, _ := os.UserHomeDir()
	scriptPath, err := diskcleanup.WriteCompactScript(filepath.Join(home, ".laborforge"), rep.VhdxPath)
	if err != nil {
		return fmt.Errorf("write compact helper: %w", err)
	}

	fmt.Println(ui.SectionHeader("Compact WSL2 Disk"))
	fmt.Printf("  Disk:  %s (%.1f GB on disk)\n", rep.VhdxPath, rep.VhdxSizeGB)
	fmt.Println("  Compacting needs admin and briefly stops Docker (containers auto-recover).")
	fmt.Printf("  Helper: %s\n", scriptPath)

	launch := executil.Command("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", scriptPath)
	if err := launch.Start(); err != nil {
		fmt.Println("  " + ui.WarningMessage("Could not auto-launch. Run it manually (it self-elevates): "+scriptPath))
		return nil
	}
	fmt.Println("  " + ui.SuccessMessage("Launched. Approve the UAC prompt; C: space returns when it finishes."))
	return nil
}

func printDiskReport(rep *diskcleanup.Report) {
	fmt.Println(ui.SectionHeader("Docker Disk Usage"))
	fmt.Println(rep.DockerDf)
	fmt.Println()

	if rep.Windows && rep.VhdxPath != "" {
		fmt.Println(ui.SectionHeader("WSL2 Data Disk"))
		fmt.Printf("  %s\n", rep.VhdxPath)
		fmt.Printf("  size on disk: %.1f GB   |   C: free: %.1f GB\n", rep.VhdxSizeGB, rep.DriveFreeGB)
		fmt.Println("  This disk grows but only shrinks when compacted (lf cleanup --compact).")
		fmt.Println()
	}

	if len(rep.DormantProjects) > 0 {
		fmt.Println(ui.SectionHeader("Dormant Stacks (no running containers)"))
		for _, p := range rep.DormantProjects {
			fmt.Printf("  - %s   →  lf cleanup --remove-project %s\n", p, p)
		}
		fmt.Println()
	}
}

func splitNonEmpty(s string) []string {
	var out []string
	for _, l := range strings.Split(s, "\n") {
		if l = strings.TrimSpace(l); l != "" {
			out = append(out, l)
		}
	}
	return out
}

// --- menu entry points ---

func (c *CLI) runDiskReport() {
	_ = c.runCleanup(cleanupOpts{})
}

func (c *CLI) runDiskCleanup() {
	_ = c.runCleanup(cleanupOpts{prune: true})
	fmt.Print("Compact the WSL2 disk now to return space to C:? [y/N]: ")
	var resp string
	fmt.Scanln(&resp)
	if resp == "y" || resp == "Y" {
		ctx := context.Background()
		if rep, err := diskcleanup.GenerateReport(ctx, diskcleanup.DefaultRunner()); err == nil {
			_ = c.runCompact(ctx, rep)
		}
	}
}
