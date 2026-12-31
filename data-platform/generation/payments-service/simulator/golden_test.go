package simulator_test

import (
	"bytes"
	"encoding/csv"
	"flag"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"github.com/wislertt/data-platform-in-a-box/data-platform/generation/payments-service/simulator"
)

var update = flag.Bool("update", false, "rewrite the golden files from the simulator")

// The tables each golden day writes: a later day has no new customer.
var goldenDays = []struct {
	date   string
	tables []string
}{
	{"2026-01-01", []string{"customer", "card", "merchant", "payment"}},
	{"2026-01-02", []string{"card", "merchant", "payment"}},
}

func goldenFile(date, table string) string {
	return filepath.Join("testdata", "seed42", date, table+".csv")
}

func csvText(t *testing.T, table string, rows []row) []byte {
	t.Helper()
	records := [][]string{columns[table]}
	for _, r := range rows {
		record := make([]string, len(columns[table]))
		for i, column := range columns[table] {
			record[i] = r[column]
		}
		records = append(records, record)
	}
	var out bytes.Buffer
	if err := csv.NewWriter(&out).WriteAll(records); err != nil {
		t.Fatal(err)
	}
	return out.Bytes()
}

func readGolden(t *testing.T, date, table string) []row {
	t.Helper()
	content, err := os.ReadFile(goldenFile(date, table))
	if err != nil {
		t.Fatal(err)
	}
	records, err := csv.NewReader(bytes.NewReader(content)).ReadAll()
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(records[0], columns[table]) {
		t.Fatalf("%s has columns %q, want %q", goldenFile(date, table), records[0], columns[table])
	}
	var rows []row
	for _, record := range records[1:] {
		r := row{}
		for i, column := range records[0] {
			r[column] = record[i]
		}
		rows = append(rows, r)
	}
	return rows
}

func TestSeed42MatchesTheGoldenFiles(t *testing.T) {
	state := simulator.State{}
	for n, golden := range goldenDays {
		day := simulate(t, state, firstDate.AddDate(0, 0, n), 42)
		state = after(state, day)
		out := encode(day)
		for _, table := range golden.tables {
			got, path := csvText(t, table, out[table]), goldenFile(golden.date, table)
			if *update {
				if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(path, got, 0o644); err != nil {
					t.Fatal(err)
				}
			}
			want, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			if !bytes.Equal(got, want) {
				t.Errorf("%s no longer matches the simulator", path)
			}
		}
	}
}

// The golden rows are judged by the spec's rules on their own, without the simulator.
func TestTheGoldenFilesKeepTheRules(t *testing.T) {
	rules := newBusiness()
	for n, golden := range goldenDays {
		day := tables{}
		for _, table := range golden.tables {
			day[table] = readGolden(t, golden.date, table)
		}
		rules.checkDay(t, firstDate.AddDate(0, 0, n), day, 1000)
	}
	if rules.declines["card_blocked"] == 0 || rules.declines["insufficient_funds"] == 0 {
		t.Errorf("the golden days show only these declines: %v", rules.declines)
	}
}
