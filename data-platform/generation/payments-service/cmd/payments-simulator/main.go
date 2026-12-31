// Command payments-simulator writes one logical date of the business into database `payments`, once.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"os"
	"time"

	"github.com/jackc/pgx/v5"
)

func main() {
	if err := run(context.Background()); err != nil {
		fmt.Fprintln(os.Stderr, "payments-simulator:", err)
		os.Exit(1)
	}
}

func run(ctx context.Context) error {
	logicalDate := flag.String("logical-date", "", "the day to simulate, as YYYY-MM-DD (required)")
	seed := flag.Int64("seed", 0, "the seed of the day's rows (required)")
	count := flag.Int("payments", 1000, "how many payments the day has")
	flag.Parse()

	date, err := time.Parse(time.DateOnly, *logicalDate)
	if err != nil {
		return fmt.Errorf("--logical-date takes YYYY-MM-DD, not %q", *logicalDate)
	}
	seedGiven := false
	flag.Visit(func(f *flag.Flag) { seedGiven = seedGiven || f.Name == "seed" })
	if !seedGiven {
		return errors.New("--seed is required")
	}

	config, err := pgx.ParseConfig(os.Getenv("PAYMENTS_DSN"))
	if err != nil {
		// the parser's own message quotes the connection string, which holds the password
		return errors.New("PAYMENTS_DSN is not a Postgres connection string")
	}
	// a killed container can vanish without closing its connection, which leaves its lock held until TCP gives up
	config.RuntimeParams["tcp_keepalives_idle"] = "5"
	config.RuntimeParams["tcp_keepalives_interval"] = "5"
	config.RuntimeParams["tcp_keepalives_count"] = "3"
	config.RuntimeParams["tcp_user_timeout"] = "20000"
	conn, err := pgx.ConnectConfig(ctx, config)
	if err != nil {
		return err
	}
	defer conn.Close(ctx)

	written, err := writeDay(ctx, conn, date, *seed, *count)
	if err != nil {
		return err
	}
	if !written {
		fmt.Printf("%s is already simulated, nothing changed\n", *logicalDate)
		return nil
	}
	fmt.Printf("simulated %s with seed %d: %d payments\n", *logicalDate, *seed, *count)
	return nil
}
