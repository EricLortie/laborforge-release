package components

import (
	"time"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// SpinnerStyle defines the animation style
type SpinnerStyle string

const (
	SpinnerStyleDots   SpinnerStyle = "dots"
	SpinnerStyleLine   SpinnerStyle = "line"
	SpinnerStyleCircle SpinnerStyle = "circle"
	SpinnerStyleBounce SpinnerStyle = "bounce"
	SpinnerStyleGrow   SpinnerStyle = "grow"
	SpinnerStylePulse  SpinnerStyle = "pulse"
	SpinnerStyleMeter  SpinnerStyle = "meter"
)

// Spinner frame sets
var spinnerFrames = map[SpinnerStyle][]string{
	SpinnerStyleDots:   {"⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"},
	SpinnerStyleLine:   {"-", "\\", "|", "/"},
	SpinnerStyleCircle: {"◐", "◓", "◑", "◒"},
	SpinnerStyleBounce: {"⠁", "⠂", "⠄", "⠂"},
	SpinnerStyleGrow:   {"▁", "▂", "▃", "▄", "▅", "▆", "▇", "█", "▇", "▆", "▅", "▄", "▃", "▂"},
	SpinnerStylePulse:  {"█", "▓", "▒", "░", "▒", "▓"},
	SpinnerStyleMeter:  {"▰▱▱▱▱", "▰▰▱▱▱", "▰▰▰▱▱", "▰▰▰▰▱", "▰▰▰▰▰", "▰▰▰▰▱", "▰▰▰▱▱", "▰▰▱▱▱", "▰▱▱▱▱"},
}

// Spinner is an animated spinner component
type Spinner struct {
	*BaseInteractive
	style   SpinnerStyle
	label   string
	frame   int
	fps     time.Duration
	running bool
	color   lipgloss.Color
}

// SpinnerTickMsg is sent on each animation frame
type SpinnerTickMsg struct{}

// NewSpinner creates a new spinner
func NewSpinner() *Spinner {
	return &Spinner{
		BaseInteractive: NewBaseInteractive(),
		style:           SpinnerStyleDots,
		fps:             time.Millisecond * 80,
		running:         true,
	}
}

// Style sets the spinner style
func (s *Spinner) Style(style SpinnerStyle) *Spinner {
	s.style = style
	return s
}

// Label sets the spinner label
func (s *Spinner) Label(label string) *Spinner {
	s.label = label
	return s
}

// FPS sets the animation speed
func (s *Spinner) FPS(fps time.Duration) *Spinner {
	s.fps = fps
	return s
}

// Color sets the spinner color
func (s *Spinner) Color(color lipgloss.Color) *Spinner {
	s.color = color
	return s
}

// Start starts the spinner animation
func (s *Spinner) Start() *Spinner {
	s.running = true
	return s
}

// Stop stops the spinner animation
func (s *Spinner) Stop() *Spinner {
	s.running = false
	return s
}

// Tick returns a command that sends tick messages
func (s *Spinner) Tick() tea.Cmd {
	return tea.Tick(s.fps, func(t time.Time) tea.Msg {
		return SpinnerTickMsg{}
	})
}

// Update handles messages
func (s *Spinner) Update(msg tea.Msg) (*Spinner, tea.Cmd) {
	switch msg.(type) {
	case SpinnerTickMsg:
		if s.running {
			frames := spinnerFrames[s.style]
			s.frame = (s.frame + 1) % len(frames)
			return s, s.Tick()
		}
	}
	return s, nil
}

// Render returns the current spinner frame
func (s *Spinner) Render() string {
	t := s.Theme()

	frames := spinnerFrames[s.style]
	if len(frames) == 0 {
		frames = spinnerFrames[SpinnerStyleDots]
	}

	frame := frames[s.frame%len(frames)]

	color := s.color
	if color == "" {
		color = t.Primary()
	}

	spinnerStyle := lipgloss.NewStyle().Foreground(color)
	result := spinnerStyle.Render(frame)

	if s.label != "" {
		labelStyle := lipgloss.NewStyle().Foreground(t.Text())
		result += " " + labelStyle.Render(s.label)
	}

	return result
}

// Frame returns the current frame string (for non-interactive use)
func (s *Spinner) Frame() string {
	frames := spinnerFrames[s.style]
	if len(frames) == 0 {
		return "..."
	}
	return frames[s.frame%len(frames)]
}

// Advance moves to the next frame (for manual animation)
func (s *Spinner) Advance() *Spinner {
	frames := spinnerFrames[s.style]
	s.frame = (s.frame + 1) % len(frames)
	return s
}

// LoadingIndicator is a simple loading message with spinner
type LoadingIndicator struct {
	*Spinner
	message  string
	complete bool
	success  bool
}

// NewLoadingIndicator creates a new loading indicator
func NewLoadingIndicator(message string) *LoadingIndicator {
	return &LoadingIndicator{
		Spinner: NewSpinner(),
		message: message,
	}
}

// Complete marks the loading as complete
func (l *LoadingIndicator) Complete(success bool) *LoadingIndicator {
	l.complete = true
	l.success = success
	l.Stop()
	return l
}

// Render returns the styled loading indicator
func (l *LoadingIndicator) Render() string {
	t := l.Theme()

	var icon string
	var iconColor lipgloss.Color

	if l.complete {
		if l.success {
			icon = "✓"
			iconColor = t.Success()
		} else {
			icon = "✗"
			iconColor = t.Error()
		}
	} else {
		icon = l.Frame()
		iconColor = t.Primary()
	}

	iconStyle := lipgloss.NewStyle().Foreground(iconColor)
	msgStyle := lipgloss.NewStyle().Foreground(t.Text())

	return iconStyle.Render(icon) + " " + msgStyle.Render(l.message)
}

// TaskList is a list of tasks with status indicators
type TaskList struct {
	*BaseComponent
	tasks []task
}

type task struct {
	label   string
	status  taskStatus
	spinner *Spinner
}

type taskStatus int

const (
	taskPending taskStatus = iota
	taskRunning
	taskComplete
	taskFailed
)

// NewTaskList creates a new task list
func NewTaskList() *TaskList {
	return &TaskList{
		BaseComponent: NewBaseComponent(),
	}
}

// AddTask adds a pending task
func (t *TaskList) AddTask(label string) *TaskList {
	t.tasks = append(t.tasks, task{
		label:   label,
		status:  taskPending,
		spinner: NewSpinner(),
	})
	return t
}

// StartTask marks a task as running
func (t *TaskList) StartTask(index int) *TaskList {
	if index >= 0 && index < len(t.tasks) {
		t.tasks[index].status = taskRunning
	}
	return t
}

// CompleteTask marks a task as complete
func (t *TaskList) CompleteTask(index int, success bool) *TaskList {
	if index >= 0 && index < len(t.tasks) {
		if success {
			t.tasks[index].status = taskComplete
		} else {
			t.tasks[index].status = taskFailed
		}
	}
	return t
}

// Advance advances all running spinners
func (t *TaskList) Advance() *TaskList {
	for i := range t.tasks {
		if t.tasks[i].status == taskRunning {
			t.tasks[i].spinner.Advance()
		}
	}
	return t
}

// Render returns the styled task list
func (t *TaskList) Render() string {
	th := t.Theme()

	var result string
	for i, task := range t.tasks {
		var icon string
		var color lipgloss.Color

		switch task.status {
		case taskPending:
			icon = "○"
			color = th.TextMuted()
		case taskRunning:
			icon = task.spinner.Frame()
			color = th.Primary()
		case taskComplete:
			icon = "✓"
			color = th.Success()
		case taskFailed:
			icon = "✗"
			color = th.Error()
		}

		iconStyle := lipgloss.NewStyle().Foreground(color)
		labelStyle := lipgloss.NewStyle().Foreground(th.Text())

		result += iconStyle.Render(icon) + " " + labelStyle.Render(task.label)
		if i < len(t.tasks)-1 {
			result += "\n"
		}
	}

	return result
}

// GetSpinnerFrames returns frames for a style (for external use)
func GetSpinnerFrames(style SpinnerStyle) []string {
	if frames, ok := spinnerFrames[style]; ok {
		return frames
	}
	return spinnerFrames[SpinnerStyleDots]
}

// SimpleSpinner creates a simple spinner with label
func SimpleSpinner(label string) *Spinner {
	s := NewSpinner().Label(label)
	s.BaseInteractive.BaseComponent.SetTheme(theme.Current())
	return s
}
