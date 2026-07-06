package components

import (
	"strings"
	"testing"

	"github.com/laborforge/cli/internal/ui/theme"
)

func init() {
	// Set default theme for tests
	theme.Set(theme.NewDefaultTheme())
}

func TestBadge(t *testing.T) {
	tests := []struct {
		name     string
		text     string
		variant  BadgeVariant
		expected string // what to look for in output (uppercase)
	}{
		{"success badge", "OK", BadgeSuccess, "OK"},
		{"error badge", "Error", BadgeError, "ERROR"}, // Badge renders uppercase
		{"warning badge", "Warning", BadgeWarning, "WARNING"},
		{"info badge", "Info", BadgeInfo, "INFO"},
		{"default badge", "Default", BadgeDefault, "DEFAULT"},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			badge := NewBadge(tt.text).Variant(tt.variant)
			result := badge.Render()

			if result == "" {
				t.Error("badge render returned empty string")
			}

			// Badge renders text uppercase
			if !containsText(result, tt.expected) {
				t.Errorf("badge should contain text %q, got %q", tt.expected, result)
			}
		})
	}
}

func TestBox(t *testing.T) {
	t.Run("basic box", func(t *testing.T) {
		box := NewBox().Content("Hello, World!")
		result := box.Render()

		if result == "" {
			t.Error("box render returned empty string")
		}

		if !containsText(result, "Hello, World!") {
			t.Error("box should contain content")
		}
	})

	t.Run("box with title", func(t *testing.T) {
		box := NewBox().Title("My Title").Content("Content here")
		result := box.Render()

		if !containsText(result, "My Title") {
			t.Error("box should contain title")
		}

		if !containsText(result, "Content here") {
			t.Error("box should contain content")
		}
	})

	t.Run("box variants", func(t *testing.T) {
		variants := []BoxVariant{BoxDefault, BoxAccent, BoxSuccess, BoxWarning, BoxError}

		for _, v := range variants {
			box := NewBox().Content("Test").Variant(v)
			result := box.Render()

			if result == "" {
				t.Errorf("box with variant %s returned empty", v)
			}
		}
	})
}

func TestCard(t *testing.T) {
	card := NewCard("Title", "Content")
	result := card.Render()

	if !containsText(result, "Title") {
		t.Error("card should contain title")
	}

	if !containsText(result, "Content") {
		t.Error("card should contain content")
	}
}

func TestMessageBox(t *testing.T) {
	tests := []struct {
		name    string
		message string
		variant BoxVariant
	}{
		{"success", "Operation completed", BoxSuccess},
		{"error", "Something went wrong", BoxError},
		{"warning", "Be careful", BoxWarning},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			mb := NewMessageBox(tt.message, tt.variant)
			result := mb.Render()

			if !containsText(result, tt.message) {
				t.Errorf("message box should contain message %q", tt.message)
			}
		})
	}
}

func TestTable(t *testing.T) {
	t.Run("simple table", func(t *testing.T) {
		table := NewTable().
			Headers("Name", "Value").
			AddRow("foo", "bar").
			AddRow("baz", "qux")

		result := table.Render()

		if !containsText(result, "Name") {
			t.Error("table should contain header 'Name'")
		}
		if !containsText(result, "foo") {
			t.Error("table should contain 'foo'")
		}
		if !containsText(result, "bar") {
			t.Error("table should contain 'bar'")
		}
	})

	t.Run("empty table", func(t *testing.T) {
		table := NewTable()
		result := table.Render()

		if result != "" {
			t.Error("empty table should return empty string")
		}
	})

	t.Run("zebra table", func(t *testing.T) {
		table := NewTable().
			Headers("A", "B").
			AddRow("1", "2").
			AddRow("3", "4").
			Zebra()

		result := table.Render()
		if result == "" {
			t.Error("zebra table should not be empty")
		}
	})
}

func TestKeyValueTable(t *testing.T) {
	kv := NewKeyValueTable().
		Add("Key1", "Value1").
		Add("Key2", "Value2")

	result := kv.Render()

	if !containsText(result, "Key1") {
		t.Error("should contain Key1")
	}
	if !containsText(result, "Value1") {
		t.Error("should contain Value1")
	}
}

func TestStatusTable(t *testing.T) {
	st := NewStatusTable().
		Add("Service A", "ok").
		Add("Service B", "error").
		Add("Service C", "warning")

	result := st.Render()

	if !containsText(result, "Service A") {
		t.Error("should contain Service A")
	}

	// Should have status icons
	if !strings.Contains(result, "✓") && !strings.Contains(result, "✗") {
		t.Error("should contain status icons")
	}
}

func TestProgressBar(t *testing.T) {
	t.Run("basic progress", func(t *testing.T) {
		pb := NewProgressBar().Percent(0.5).BarWidth(20)
		result := pb.Render()

		if result == "" {
			t.Error("progress bar should not be empty")
		}

		// Should contain percentage
		if !containsText(result, "50%") {
			t.Error("should show 50%")
		}
	})

	t.Run("progress with label", func(t *testing.T) {
		pb := NewProgressBar().
			Percent(0.75).
			Label("Loading").
			BarWidth(20)

		result := pb.Render()

		if !containsText(result, "Loading") {
			t.Error("should contain label")
		}
	})

	t.Run("progress styles", func(t *testing.T) {
		styles := []ProgressStyle{
			ProgressStyleDefault,
			ProgressStyleBlocks,
			ProgressStyleDots,
			ProgressStyleArrow,
		}

		for _, s := range styles {
			pb := NewProgressBar().Percent(0.5).Style(s).BarWidth(20)
			result := pb.Render()

			if result == "" {
				t.Errorf("progress bar with style %s should not be empty", s)
			}
		}
	})
}

func TestStepProgress(t *testing.T) {
	sp := NewStepProgress().
		Steps("Step 1", "Step 2", "Step 3").
		Current(1)

	result := sp.Render()

	if !containsText(result, "Step 1") {
		t.Error("should contain Step 1")
	}
	if !containsText(result, "Step 2") {
		t.Error("should contain Step 2")
	}

	// Current step should be highlighted differently
	if !strings.Contains(result, "●") {
		t.Error("should show current step indicator")
	}
}

func TestSpinner(t *testing.T) {
	t.Run("basic spinner", func(t *testing.T) {
		spinner := NewSpinner()
		result := spinner.Render()

		if result == "" {
			t.Error("spinner should not be empty")
		}
	})

	t.Run("spinner with label", func(t *testing.T) {
		spinner := NewSpinner().Label("Loading...")
		result := spinner.Render()

		if !containsText(result, "Loading...") {
			t.Error("spinner should show label")
		}
	})

	t.Run("spinner styles", func(t *testing.T) {
		styles := []SpinnerStyle{
			SpinnerStyleDots,
			SpinnerStyleLine,
			SpinnerStyleCircle,
			SpinnerStyleBounce,
		}

		for _, s := range styles {
			spinner := NewSpinner().Style(s)
			result := spinner.Render()

			if result == "" {
				t.Errorf("spinner with style %s should not be empty", s)
			}
		}
	})

	t.Run("spinner advance", func(t *testing.T) {
		spinner := NewSpinner()
		frame1 := spinner.Frame()
		spinner.Advance()
		frame2 := spinner.Frame()

		if frame1 == frame2 {
			t.Error("frames should change after advance")
		}
	})
}

func TestLoadingIndicator(t *testing.T) {
	t.Run("loading state", func(t *testing.T) {
		li := NewLoadingIndicator("Processing...")
		result := li.Render()

		if !containsText(result, "Processing...") {
			t.Error("should show message")
		}
	})

	t.Run("complete success", func(t *testing.T) {
		li := NewLoadingIndicator("Done").Complete(true)
		result := li.Render()

		if !strings.Contains(result, "✓") {
			t.Error("should show success icon")
		}
	})

	t.Run("complete failure", func(t *testing.T) {
		li := NewLoadingIndicator("Failed").Complete(false)
		result := li.Render()

		if !strings.Contains(result, "✗") {
			t.Error("should show failure icon")
		}
	})
}

func TestDivider(t *testing.T) {
	t.Run("simple divider", func(t *testing.T) {
		d := NewDivider()
		d.SetWidth(40)
		result := d.Render()

		if result == "" {
			t.Error("divider should not be empty")
		}
	})

	t.Run("divider with label", func(t *testing.T) {
		d := NewDivider().Label("Section")
		d.SetWidth(40)
		result := d.Render()

		if !containsText(result, "Section") {
			t.Error("divider should contain label")
		}
	})
}

func TestSection(t *testing.T) {
	s := NewSection("My Section")
	result := s.Render()

	if !containsText(result, "MY SECTION") { // Section renders uppercase
		t.Error("section should contain title")
	}
}

func TestList(t *testing.T) {
	t.Run("bullet list", func(t *testing.T) {
		list := NewList("Item 1", "Item 2", "Item 3")

		result := list.Render()

		if !containsText(result, "Item 1") {
			t.Error("list should contain Item 1")
		}
	})

	t.Run("numbered list", func(t *testing.T) {
		list := NewList("First", "Second").Numbered()

		result := list.Render()

		if !containsText(result, "First") {
			t.Error("list should contain First")
		}
		if !strings.Contains(result, "1") {
			t.Error("numbered list should show numbers")
		}
	})
}

func TestSelect(t *testing.T) {
	t.Run("basic select", func(t *testing.T) {
		sel := NewSelect().
			AddOption("Option 1", "opt1").
			AddOption("Option 2", "opt2")

		result := sel.Render()

		if !containsText(result, "Option 1") {
			t.Error("select should contain Option 1")
		}
	})

	t.Run("select with description", func(t *testing.T) {
		sel := NewSelect().
			AddOptionWithDescription("Choice", "choice", "A description")

		result := sel.Render()

		if !containsText(result, "A description") {
			t.Error("select should show description")
		}
	})
}

func TestInput(t *testing.T) {
	t.Run("basic input", func(t *testing.T) {
		input := NewInput().
			Label("Name").
			Placeholder("Enter your name")

		result := input.Render()

		if !containsText(result, "Name") {
			t.Error("input should show label")
		}
	})

	t.Run("input with value", func(t *testing.T) {
		input := NewInput().Value("John")

		if input.GetValue() != "John" {
			t.Error("input should return value")
		}
	})

	t.Run("password input", func(t *testing.T) {
		input := NewInput().Type(InputTypePassword).Value("secret")
		result := input.Render()

		// Should not show actual password
		if strings.Contains(result, "secret") {
			t.Error("password should be masked")
		}
	})
}

func TestValidators(t *testing.T) {
	t.Run("required validator", func(t *testing.T) {
		validator := RequiredValidator("Name")

		valid, _ := validator("test")
		if !valid {
			t.Error("should be valid with value")
		}

		valid, msg := validator("")
		if valid {
			t.Error("should be invalid without value")
		}
		if !strings.Contains(msg, "required") {
			t.Error("should mention required")
		}
	})

	t.Run("min length validator", func(t *testing.T) {
		validator := MinLengthValidator(5)

		valid, _ := validator("hello")
		if !valid {
			t.Error("should be valid with 5 chars")
		}

		valid, _ = validator("hi")
		if valid {
			t.Error("should be invalid with 2 chars")
		}
	})

	t.Run("API key validator", func(t *testing.T) {
		validator := APIKeyValidator("sk-")

		valid, _ := validator("sk-aaaabbbbccccddddeeeeffffgggghhhhiiii")
		if !valid {
			t.Error("should be valid with proper format")
		}

		valid, _ = validator("invalid")
		if valid {
			t.Error("should be invalid with wrong prefix")
		}
	})
}

// containsText checks if rendered output contains text (ignoring ANSI codes)
func containsText(rendered, text string) bool {
	// Simple check - could be improved to strip ANSI
	return strings.Contains(rendered, text)
}
