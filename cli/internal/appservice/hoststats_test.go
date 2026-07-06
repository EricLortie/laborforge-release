package appservice

import "testing"

func TestParseNvidiaCSV(t *testing.T) {
	// Two GPUs, the exact shape of `--format=csv,noheader,nounits`.
	out := "NVIDIA GeForce RTX 4070 Laptop GPU, 21, 7538, 8188, 63, 25.77\n" +
		"NVIDIA RTX A2000, 0, 120, 4096, 41, 8.0\n"
	gpus := parseNvidiaCSV(out)
	if len(gpus) != 2 {
		t.Fatalf("got %d GPUs, want 2", len(gpus))
	}
	g := gpus[0]
	if g.Name != "NVIDIA GeForce RTX 4070 Laptop GPU" {
		t.Errorf("name = %q", g.Name)
	}
	if g.UtilPercent != 21 || g.MemUsedMB != 7538 || g.MemTotalMB != 8188 || g.TempC != 63 || g.PowerW != 25.77 {
		t.Errorf("row0 = %+v", g)
	}
}

func TestParseNvidiaCSVEmptyAndMalformed(t *testing.T) {
	if got := parseNvidiaCSV(""); got != nil {
		t.Errorf("empty: got %v, want nil", got)
	}
	// Too few fields → skipped, not panicking.
	if got := parseNvidiaCSV("only, three, fields\n"); len(got) != 0 {
		t.Errorf("malformed: got %v, want none", got)
	}
}
