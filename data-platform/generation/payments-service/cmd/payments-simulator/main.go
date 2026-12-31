// Command payments-simulator writes one logical date of the business into database `payments`, once.
// With `finish-day` as its first argument it marks that date as finished instead, and checks nothing else.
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
	args := os.Args[1:]
	finishing := len(args) > 0 && args[0] == "finish-day"
	if finishing {
		args = args[1:]
	}
	logicalDate := flag.String("logical-date", "", "the day to simulate or finish, as YYYY-MM-DD (required)")
	seed := flag.Int64("seed", 0, "the seed of the day's rows (required to simulate)")
	count := flag.Int("payments", 1000, "how many payments the day has")
	// exits on a bad flag
	_ = flag.CommandLine.Parse(args)

	date, err := time.Parse(time.DateOnly, *logicalDate)
	if err != nil {
		return fmt.Errorf("--logical-date takes YYYY-MM-DD, not %q", *logicalDate)
	}
	seedGiven := false
	flag.Visit(func(f *flag.Flag) { seedGiven = seedGiven || f.Name == "seed" })
	if !finishing && !seedGiven {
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

	if finishing {
		changed, err := inTurn(ctx, conn, func(tx pgx.Tx) (bool, error) {
			return finishDay(ctx, tx, date)
		})
		if err != nil {
			return err
		}
		if !changed {
			fmt.Printf("%s is already finished, nothing changed\n", *logicalDate)
			return nil
		}
		fmt.Printf("finished %s\n", *logicalDate)
		return nil
	}

	written, err := inTurn(ctx, conn, func(tx pgx.Tx) (bool, error) {
		return writeDay(ctx, tx, date, *seed, *count)
	})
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
