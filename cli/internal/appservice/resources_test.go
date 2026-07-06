package appservice

import "testing"

func TestToGB(t *testing.T) {
	cases := map[string]float64{
		"1.5GiB": 1.5,
		"60GiB":  60,
		"512MiB": 0.5,
		"2GB":    2,
		"100MB":  0.097656, // ~100/1024
		"0B":     0,
	}
	for in, want := range cases {
		got := toGB(in)
		if got < want-0.001 || got > want+0.001 {
			t.Errorf("toGB(%q) = %v, want ~%v", in, got, want)
		}
	}
}

func TestParsePercentAndMemUsage(t *testing.T) {
	if got := parsePercent("12.34%"); got < 12.33 || got > 12.35 {
		t.Errorf("parsePercent = %v", got)
	}
	used, limit := parseMemUsage("1.5GiB / 60GiB")
	if used < 1.49 || used > 1.51 || limit < 59.9 || limit > 60.1 {
		t.Errorf("parseMemUsage = %v / %v", used, limit)
	}
}
