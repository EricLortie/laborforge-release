package appservice

import "testing"

func TestCleanLineStripsANSIAndCR(t *testing.T) {
	cases := map[string]string{
		"\x1b[32mINFO:modules.data_validator: \x1b[0m Field name OK\r": "INFO:modules.data_validator:  Field name OK",
		"plain text":                     "plain text",
		"\x1b[36m\x1b[1mbold cyan\x1b[0m": "bold cyan",
		"trailing cr\r":                  "trailing cr",
	}
	for in, want := range cases {
		if got := cleanLine([]byte(in)); got != want {
			t.Errorf("cleanLine(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestLineWriterSplitsAndCleans(t *testing.T) {
	var got []string
	w := &lineWriter{emit: func(s string) { got = append(got, s) }}
	_, _ = w.Write([]byte("\x1b[32mfirst\x1b[0m\nsec"))
	_, _ = w.Write([]byte("ond\r\n\x1b[31mthird\x1b[0m"))
	w.flush()
	want := []string{"first", "second", "third"}
	if len(got) != len(want) {
		t.Fatalf("got %d lines %q, want %q", len(got), got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Errorf("line %d = %q, want %q", i, got[i], want[i])
		}
	}
}
