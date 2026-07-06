package appservice

import (
	"context"
	"fmt"
	"os"
	"os/exec"

	"github.com/laborforge/cli/internal/executil"
)

// lfGUIChildEnv marks lf subprocesses spawned by the desktop Console so the CLI
// skips console logging and stderr banners — output is captured by the GUI.
const lfGUIChildEnv = "LF_GUI_CHILD=1"

func lfGUIEnv() []string {
	return append(os.Environ(), lfGUIChildEnv)
}

func (s *Service) lfBinaryOrErr(ctx context.Context) (string, error) {
	lf := s.lfBinary(ctx)
	if lf == "" {
		return "", fmt.Errorf("lf binary not found — this action needs the source checkout (cli/laborforge.exe)")
	}
	return lf, nil
}

func (s *Service) lfCommand(ctx context.Context, args ...string) (*exec.Cmd, error) {
	lf, err := s.lfBinaryOrErr(ctx)
	if err != nil {
		return nil, err
	}
	cmd := executil.CommandContext(ctx, lf, args...)
	cmd.Env = lfGUIEnv()
	return cmd, nil
}

// streamLF runs an lf subcommand with line-by-line streaming into emit.
func (s *Service) streamLF(ctx context.Context, args []string, emit func(string)) (string, error) {
	cmd, err := s.lfCommand(ctx, args...)
	if err != nil {
		return "", err
	}
	lw := &lineWriter{emit: emit}
	cmd.Stdout = lw
	cmd.Stderr = lw
	err = cmd.Run()
	lw.flush()
	if err != nil {
		return "failed", err
	}
	return "done", nil
}
