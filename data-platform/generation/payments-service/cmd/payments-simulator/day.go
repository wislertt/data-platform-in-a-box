package main

import (
	"context"
	_ "embed"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/wislertt/data-platform-in-a-box/data-platform/generation/payments-service/simulator"
)

//go:embed schema.sql
var schema string

// inTurn runs `work` in one transaction on the tables of schema.sql, one run at a time.
func inTurn(ctx context.Context, conn *pgx.Conn, work func(pgx.Tx) (bool, error)) (bool, error) {
	// read committed, so that a run that waited for the lock sees what the run before it wrote
	tx, err := conn.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return false, err
	}
	// does nothing after a commit
	defer func() { _ = tx.Rollback(ctx) }()

	// one run at a time, from here to the end of the transaction
	if _, err := tx.Exec(ctx, "select pg_advisory_xact_lock(hashtext('payments-simulator'))"); err != nil {
		return false, err
	}
	if _, err := tx.Exec(ctx, schema); err != nil {
		return false, fmt.Errorf("apply schema.sql: %w", err)
	}
	changed, err := work(tx)
	if !changed || err != nil {
		return false, err
	}
	if err := tx.Commit(ctx); err != nil {
		return false, err
	}
	return true, nil
}

// finishDay marks `date` as finished, and reports false when it already was.
func finishDay(ctx context.Context, tx pgx.Tx, date time.Time) (bool, error) {
	var finished bool
	err := tx.QueryRow(ctx, "select finished from simulated_day where logical_date = $1", date).Scan(&finished)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, fmt.Errorf("%s is not simulated, so it cannot be finished", date.Format(time.DateOnly))
	}
	if err != nil || finished {
		return false, err
	}
	_, err = tx.Exec(ctx, "update simulated_day set finished = true where logical_date = $1", date)
	return err == nil, err
}

// writeDay writes `date`, and reports false when that day was already written.
func writeDay(ctx context.Context, tx pgx.Tx, date time.Time, seed int64, count int) (bool, error) {
	if done, err := checkOrder(ctx, tx, date, seed); done || err != nil {
		return false, err
	}
	state, err := readState(ctx, tx)
	if err != nil {
		return false, fmt.Errorf("read the current state: %w", err)
	}
	day, err := simulator.Simulate(state, date, seed, count)
	if err != nil {
		return false, err
	}
	rows := inserts(day)
	rows.Queue("insert into simulated_day (logical_date, seed, payment_count, finished) values ($1, $2, $3, false)",
		date, seed, len(day.Payments))
	if err := tx.SendBatch(ctx, rows).Close(); err != nil {
		return false, fmt.Errorf("write %s: %w", date.Format(time.DateOnly), err)
	}
	return true, nil
}

// checkOrder reports whether `date` is already written with `seed`, and refuses a date out of order or after a day not finished.
func checkOrder(ctx context.Context, tx pgx.Tx, date time.Time, seed int64) (bool, error) {
	var written int64
	err := tx.QueryRow(ctx, "select seed from simulated_day where logical_date = $1", date).Scan(&written)
	switch {
	case err == nil && written == seed:
		return true, nil
	case err == nil:
		return false, fmt.Errorf("%s was simulated with seed %d, not %d",
			date.Format(time.DateOnly), written, seed)
	case !errors.Is(err, pgx.ErrNoRows):
		return false, err
	}

	var last time.Time
	var finished bool
	err = tx.QueryRow(ctx, "select logical_date, finished from simulated_day"+
		" order by logical_date desc limit 1").Scan(&last, &finished)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if !finished {
		day := last.Format(time.DateOnly)
		return false, fmt.Errorf("%s is simulated but not finished: rerun %s first", day, day)
	}
	if next := last.AddDate(0, 0, 1); !date.Equal(next) {
		return false, fmt.Errorf("the next logical date to simulate is %s, not %s",
			next.Format(time.DateOnly), date.Format(time.DateOnly))
	}
	return false, nil
}

func readState(ctx context.Context, tx pgx.Tx) (simulator.State, error) {
	var state simulator.State
	rows, err := tx.Query(ctx,
		"select card_id, customer_id, brand, last4, status, created_at, updated_at from card")
	if err != nil {
		return state, err
	}
	if state.Cards, err = pgx.CollectRows(rows, pgx.RowToStructByPos[simulator.Card]); err != nil {
		return state, err
	}
	rows, err = tx.Query(ctx, "select merchant_id, name, risk_category, country_code, tz,"+
		" created_at, updated_at from merchant")
	if err != nil {
		return state, err
	}
	state.Merchants, err = pgx.CollectRows(rows, pgx.RowToStructByPos[simulator.Merchant])
	return state, err
}

// inserts queues the day's rows, each new or replacing the row with its id; payments are only new.
func inserts(day simulator.Day) *pgx.Batch {
	batch := &pgx.Batch{}
	for _, c := range day.Customers {
		batch.Queue("insert into customer (customer_id, country_code, tz, created_at, updated_at)"+
			" values ($1, $2, $3, $4, $5) on conflict (customer_id) do update set"+
			" (country_code, tz, created_at, updated_at) ="+
			" (excluded.country_code, excluded.tz, excluded.created_at, excluded.updated_at)",
			c.CustomerID, c.CountryCode, c.TZ, c.CreatedAt, c.UpdatedAt)
	}
	for _, c := range day.Cards {
		batch.Queue("insert into card (card_id, customer_id, brand, last4, status, created_at, updated_at)"+
			" values ($1, $2, $3, $4, $5, $6, $7) on conflict (card_id) do update set"+
			" (customer_id, brand, last4, status, created_at, updated_at) ="+
			" (excluded.customer_id, excluded.brand, excluded.last4, excluded.status,"+
			" excluded.created_at, excluded.updated_at)",
			c.CardID, c.CustomerID, c.Brand, c.Last4, c.Status, c.CreatedAt, c.UpdatedAt)
	}
	for _, m := range day.Merchants {
		batch.Queue("insert into merchant (merchant_id, name, risk_category, country_code, tz,"+
			" created_at, updated_at) values ($1, $2, $3, $4, $5, $6, $7)"+
			" on conflict (merchant_id) do update set"+
			" (name, risk_category, country_code, tz, created_at, updated_at) ="+
			" (excluded.name, excluded.risk_category, excluded.country_code, excluded.tz,"+
			" excluded.created_at, excluded.updated_at)",
			m.MerchantID, m.Name, m.RiskCategory, m.CountryCode, m.TZ, m.CreatedAt, m.UpdatedAt)
	}
	for _, p := range day.Payments {
		batch.Queue("insert into payment (payment_id, card_id, merchant_id, amount, currency, status,"+
			" decline_reason, created_at, updated_at) values ($1, $2, $3, $4, $5, $6, $7, $8, $9)",
			p.PaymentID, p.CardID, p.MerchantID, p.Amount.String(), p.Currency, p.Status,
			p.DeclineReason, p.CreatedAt, p.UpdatedAt)
	}
	return batch
}
