package cli

import (
	"fmt"
	"os"
	"os/signal"
	"syscall"

	"github.com/laborforge/cli/internal/tools/computercontrol"
	"github.com/spf13/cobra"
)

// newControlCommand creates the control command group
func (c *CLI) newControlCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "control",
		Short: "Computer control commands",
		Long:  "Commands for managing computer control sessions that allow remote agents to control this computer.",
	}

	cmd.AddCommand(c.newControlStartCommand())
	cmd.AddCommand(c.newControlStopCommand())
	cmd.AddCommand(c.newControlStatusCommand())

	return cmd
}

// newControlStartCommand creates the control start command
func (c *CLI) newControlStartCommand() *cobra.Command {
	var serverURL string
	var permissionMode string
	var ecosystemID int
	var clientName string

	cmd := &cobra.Command{
		Use:   "start",
		Short: "Start a computer control session",
		Long: `Start a computer control session that allows remote agents to control this computer.

The daemon runs in the foreground and maintains a WebSocket connection to the server.
Press Ctrl+C to stop the session.

Permission modes:
  - per_action: Ask for approval before each action (most secure)
  - auto_approve: Automatically approve all actions (least secure)
  - supervised: Show actions as they happen but don't ask for approval`,
		RunE: func(cmd *cobra.Command, args []string) error {
			fmt.Println("Starting computer control session...")
			fmt.Printf("  Server: %s\n", serverURL)
			fmt.Printf("  Permission mode: %s\n", permissionMode)
			if ecosystemID > 0 {
				fmt.Printf("  Ecosystem ID: %d\n", ecosystemID)
			}
			fmt.Println()

			config := computercontrol.DaemonConfig{
				ServerURL:  serverURL,
				ClientName: clientName,
				PermissionConfig: computercontrol.PermissionConfig{
					Mode:           permissionMode,
					AllowedActions: []string{"screenshot", "click", "type", "key", "scroll", "move"},
					BlockedRegions: []computercontrol.Region{},
					SessionTimeout: 60,
				},
				EcosystemID: ecosystemID,
			}

			daemon := computercontrol.NewDaemon(config)
			if err := daemon.Start(config); err != nil {
				return fmt.Errorf("failed to start control session: %w", err)
			}

			computercontrol.SetGlobalDaemon(daemon)
			session := daemon.GetSession()

			fmt.Println("Control session started successfully!")
			fmt.Printf("  Session ID: %s\n", session.SessionID)
			fmt.Printf("  Display: %dx%d\n", session.DisplayWidth, session.DisplayHeight)
			fmt.Printf("  Connected: %v\n", session.Connected)
			fmt.Println()
			fmt.Println("Listening for control requests... Press Ctrl+C to stop.")

			// Wait for interrupt signal
			sigChan := make(chan os.Signal, 1)
			signal.Notify(sigChan, syscall.SIGINT, syscall.SIGTERM)
			<-sigChan

			fmt.Println()
			fmt.Println("Stopping control session...")
			if err := daemon.Stop(); err != nil {
				fmt.Printf("Error stopping daemon: %v\n", err)
			}
			fmt.Println("Control session stopped.")

			return nil
		},
	}

	cmd.Flags().StringVarP(&serverURL, "server", "s", "http://localhost:17000", "LaborForge server URL")
	cmd.Flags().StringVarP(&permissionMode, "mode", "m", "auto_approve", "Permission mode: per_action, auto_approve, supervised")
	cmd.Flags().IntVarP(&ecosystemID, "ecosystem", "e", 1, "Ecosystem ID to associate with this session")
	cmd.Flags().StringVarP(&clientName, "name", "n", "LaborForge CLI", "Client name for this session")

	return cmd
}

// newControlStopCommand creates the control stop command
func (c *CLI) newControlStopCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "stop",
		Short: "Stop the current control session",
		Long:  "Stop the current computer control session. This only works if the session was started in the same process.",
		RunE: func(cmd *cobra.Command, args []string) error {
			daemon := computercontrol.GetGlobalDaemon()
			if daemon == nil || !daemon.IsRunning() {
				fmt.Println("No control session is running in this process.")
				fmt.Println("If a session is running in another terminal, use Ctrl+C there to stop it.")
				return nil
			}

			session := daemon.GetSession()
			fmt.Printf("Stopping control session %s...\n", session.SessionID)

			if err := daemon.Stop(); err != nil {
				return fmt.Errorf("failed to stop control session: %w", err)
			}

			computercontrol.SetGlobalDaemon(nil)
			fmt.Println("Control session stopped.")
			return nil
		},
	}
}

// newControlStatusCommand creates the control status command
func (c *CLI) newControlStatusCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "status",
		Short: "Show control session status",
		Long:  "Show the status of the current computer control session.",
		RunE: func(cmd *cobra.Command, args []string) error {
			daemon := computercontrol.GetGlobalDaemon()

			if daemon == nil {
				fmt.Println("Status: Not configured")
				fmt.Println("No control session is configured in this process.")
				return nil
			}

			if !daemon.IsRunning() {
				fmt.Println("Status: Stopped")
				fmt.Println("Control daemon exists but is not running.")
				return nil
			}

			session := daemon.GetSession()
			if session == nil {
				fmt.Println("Status: Initializing")
				fmt.Println("Control daemon is running but session not yet established.")
				return nil
			}

			status := "Disconnected"
			if session.Connected {
				status = "Connected"
			}

			fmt.Printf("Status: %s\n", status)
			fmt.Printf("Session ID: %s\n", session.SessionID)
			fmt.Printf("Server: %s\n", session.ServerURL)
			fmt.Printf("Display: %dx%d\n", session.DisplayWidth, session.DisplayHeight)

			return nil
		},
	}
}
