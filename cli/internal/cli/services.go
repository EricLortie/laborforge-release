package cli

import (
	"fmt"
	"time"

	"github.com/laborforge/cli/internal/app"
	"github.com/laborforge/cli/internal/tools/computercontrol"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

func (c *CLI) newStartCommand() *cobra.Command {
	var skipControl bool

	cmd := &cobra.Command{
		Use:   "start",
		Short: "Start LaborForge services",
		RunE: func(cmd *cobra.Command, args []string) error {
			if err := app.Start(); err != nil {
				return err
			}

			// Start computer control daemon in background
			if !skipControl {
				startControlDaemon()
			}

			return nil
		},
	}

	cmd.Flags().BoolVar(&skipControl, "skip-control", false, "Don't start computer control daemon")

	return cmd
}

func (c *CLI) newStopCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "stop",
		Short: "Stop LaborForge services",
		RunE: func(cmd *cobra.Command, args []string) error {
			// Stop computer control daemon first
			stopControlDaemon()

			return app.Stop()
		},
	}
}

func (c *CLI) newLogsCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "logs [service]",
		Short: "Show logs from LaborForge services",
		Args:  cobra.MaximumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			service := ""
			if len(args) > 0 {
				service = args[0]
			}
			follow, _ := cmd.Flags().GetBool("follow")
			return app.Logs(service, follow)
		},
	}

	cmd.Flags().BoolP("follow", "f", false, "Follow log output")

	return cmd
}

// runStart executes start (for menu mode)
func (c *CLI) runStart() {
	fmt.Println(ui.SectionHeader("Starting Services"))
	if err := app.Start(); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
		return
	}
	fmt.Println(ui.SuccessMessage("Services started successfully"))

	// Start computer control daemon in background
	fmt.Println()
	startControlDaemon()
}

// runStop executes stop (for menu mode)
func (c *CLI) runStop() {
	fmt.Println(ui.SectionHeader("Stopping Services"))

	// Stop computer control daemon first
	stopControlDaemon()

	if err := app.Stop(); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
	} else {
		fmt.Println(ui.SuccessMessage("Services stopped successfully"))
	}
}

// runRestart executes restart (for menu mode)
func (c *CLI) runRestart() {
	fmt.Println(ui.SectionHeader("Restarting Services"))

	// Stop control daemon
	stopControlDaemon()

	if err := app.Stop(); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
	}
	if err := app.Start(); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
		return
	}
	fmt.Println(ui.SuccessMessage("Services restarted successfully"))

	// Start control daemon
	fmt.Println()
	startControlDaemon()
}

// runLogs shows logs (for menu mode)
func (c *CLI) runLogs() {
	fmt.Println(ui.SectionHeader("Service Logs"))
	if err := app.Logs("", false); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
	}
}

// startControlDaemon starts the computer control daemon in background
func startControlDaemon() {
	// Check if already running
	if daemon := computercontrol.GetGlobalDaemon(); daemon != nil && daemon.IsRunning() {
		fmt.Println("Computer Control: Already running")
		return
	}

	fmt.Print("Computer Control: Starting... ")

	config := computercontrol.DaemonConfig{
		ServerURL:  "http://localhost:17000",
		ClientName: "LaborForge CLI",
		PermissionConfig: computercontrol.PermissionConfig{
			Mode:           "auto_approve",
			AllowedActions: []string{"screenshot", "click", "type", "key", "scroll", "move"},
			BlockedRegions: []computercontrol.Region{},
			SessionTimeout: 60,
		},
		EcosystemID: 1,
	}

	// Wait for API to be ready (max 30 seconds)
	maxRetries := 15
	for i := 0; i < maxRetries; i++ {
		daemon := computercontrol.NewDaemon(config)
		if err := daemon.Start(config); err == nil {
			computercontrol.SetGlobalDaemon(daemon)
			session := daemon.GetSession()
			fmt.Println(ui.SuccessMessage("Connected"))
			fmt.Printf("  Session: %s\n", session.SessionID[:12]+"...")
			fmt.Printf("  Display: %dx%d\n", session.DisplayWidth, session.DisplayHeight)
			return
		}

		// Wait and retry (API might not be ready yet)
		if i < maxRetries-1 {
			time.Sleep(2 * time.Second)
		}
	}

	fmt.Println(ui.WarningMessage("Failed (API not ready)"))
	fmt.Println("  Run 'lf control start' manually once API is healthy")
}

// stopControlDaemon stops the computer control daemon
func stopControlDaemon() {
	daemon := computercontrol.GetGlobalDaemon()
	if daemon == nil || !daemon.IsRunning() {
		return
	}

	fmt.Print("Computer Control: Stopping... ")
	if err := daemon.Stop(); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
	} else {
		fmt.Println(ui.SuccessMessage("Stopped"))
	}
	computercontrol.SetGlobalDaemon(nil)
}
