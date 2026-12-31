package simulator_test

import (
	"strconv"
	"time"

	"github.com/wislertt/data-platform-in-a-box/data-platform/generation/payments-service/simulator"
)

// The columns of each table, as the spec's "OLTP tables" lists them.
var columns = map[string][]string{
	"customer": {"customer_id", "country_code", "tz", "created_at", "updated_at"},
	"card":     {"card_id", "customer_id", "brand", "last4", "status", "created_at", "updated_at"},
	"merchant": {"merchant_id", "name", "risk_category", "country_code", "tz", "created_at", "updated_at"},
	"payment": {
		"payment_id", "card_id", "merchant_id", "amount", "currency", "status", "decline_reason",
		"created_at", "updated_at",
	},
}

// row is one row as text by column; a NULL is the empty text.
type row map[string]string

type tables map[string][]row

func timestamp(at time.Time) string { return at.Format("2006-01-02T15:04:05.000000Z07:00") }

func text(values ...string) []string { return values }

func encode(day simulator.Day) tables {
	out := tables{}
	add := func(table string, values []string) {
		if len(values) != len(columns[table]) {
			panic(table + " has " + strconv.Itoa(len(values)) + " values")
		}
		r := row{}
		for i, column := range columns[table] {
			r[column] = values[i]
		}
		out[table] = append(out[table], r)
	}
	for _, c := range day.Customers {
		add("customer", text(c.CustomerID, c.CountryCode, c.TZ, timestamp(c.CreatedAt), timestamp(c.UpdatedAt)))
	}
	for _, c := range day.Cards {
		add("card", text(c.CardID, c.CustomerID, c.Brand, c.Last4, c.Status, timestamp(c.CreatedAt), timestamp(c.UpdatedAt)))
	}
	for _, m := range day.Merchants {
		add("merchant", text(m.MerchantID, m.Name, m.RiskCategory, m.CountryCode, m.TZ,
			timestamp(m.CreatedAt), timestamp(m.UpdatedAt)))
	}
	for _, p := range day.Payments {
		reason := ""
		if p.DeclineReason != nil {
			reason = *p.DeclineReason
		}
		add("payment", text(p.PaymentID, p.CardID, p.MerchantID, p.Amount.String(), p.Currency, p.Status, reason,
			timestamp(p.CreatedAt), timestamp(p.UpdatedAt)))
	}
	return out
}
