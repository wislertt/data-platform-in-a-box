package simulator_test

import (
	"fmt"
	"maps"
	"regexp"
	"slices"
	"testing"
	"time"
)

var (
	decimalText = regexp.MustCompile(`^(0|[1-9]\d{0,9})\.\d\d$`)
	last4       = regexp.MustCompile(`^\d{4}$`)
)

// business replays the rows of each day in turn and holds every day to the spec's "Simulator".
type business struct {
	customers, cards, merchants map[string]row
	declines                    map[string]int
	onActiveCards               int
}

func newBusiness() *business {
	return &business{
		customers: map[string]row{}, cards: map[string]row{}, merchants: map[string]row{},
		declines: map[string]int{},
	}
}

func oneOf(t *testing.T, r row, column string, allowed ...string) {
	t.Helper()
	if !slices.Contains(allowed, r[column]) {
		t.Errorf("%s = %q, want one of %q: %v", column, r[column], allowed, r)
	}
}

func (b *business) checkDay(t *testing.T, date time.Time, day tables, payments int) {
	t.Helper()
	midnight := timestamp(date)
	changedMerchant := ""
	if len(b.cards) == 0 {
		b.checkPopulation(t, day)
	} else {
		changedMerchant = b.checkChanges(t, midnight, day)
	}
	b.checkPayments(t, date, day["payment"], payments, changedMerchant)
	if t.Failed() {
		t.Fatalf("the rows of %s break the rules above", date.Format(time.DateOnly))
	}
}

func (b *business) checkPopulation(t *testing.T, day tables) {
	t.Helper()
	const createdAt = "2025-12-31T00:00:00.000000Z"
	load := func(table, prefix string, want int, into map[string]row) {
		if len(day[table]) != want {
			t.Errorf("%d rows of %s, want %d", len(day[table]), table, want)
		}
		for i, r := range day[table] {
			if id := fmt.Sprintf("%s_%06d", prefix, i+1); r[table+"_id"] != id {
				t.Errorf("%s_id = %q, want %q", table, r[table+"_id"], id)
			}
			if r["created_at"] != createdAt || r["updated_at"] != createdAt {
				t.Errorf("created or updated other than %s: %v", createdAt, r)
			}
			into[r[table+"_id"]] = r
		}
	}
	load("customer", "cus", 500, b.customers)
	load("card", "card", 800, b.cards)
	load("merchant", "mer", 200, b.merchants)
	for _, card := range b.cards {
		oneOf(t, card, "status", "active")
		oneOf(t, card, "brand", "visa", "mastercard")
		if _, ok := b.customers[card["customer_id"]]; !ok || !last4.MatchString(card["last4"]) {
			t.Errorf("card with an unknown customer or a last4 that is not 4 digits: %v", card)
		}
	}
	for _, merchant := range b.merchants {
		oneOf(t, merchant, "risk_category", "low", "medium", "high")
	}
}

// onlyMoved reports a change to any column but `column`, or an `updated_at` other than `midnight`.
func onlyMoved(t *testing.T, before, now row, column, midnight string) {
	t.Helper()
	want := maps.Clone(before)
	want[column], want["updated_at"] = now[column], midnight
	if !maps.Equal(now, want) || now[column] == before[column] {
		t.Errorf("changed from %v to %v, want only %s and updated_at %s", before, now, column, midnight)
	}
}

// checkChanges returns the id of the merchant the day changed.
func (b *business) checkChanges(t *testing.T, midnight string, day tables) string {
	t.Helper()
	if len(day["customer"]) != 0 || len(day["card"]) != 1 || len(day["merchant"]) != 1 {
		t.Fatalf("a later day writes %d customers, %d cards and %d merchants, want 0, 1 and 1",
			len(day["customer"]), len(day["card"]), len(day["merchant"]))
	}
	card, merchant := day["card"][0], day["merchant"][0]
	oneOf(t, card, "status", "active", "blocked")
	onlyMoved(t, b.cards[card["card_id"]], card, "status", midnight)
	oneOf(t, merchant, "risk_category", "low", "medium", "high")
	onlyMoved(t, b.merchants[merchant["merchant_id"]], merchant, "risk_category", midnight)
	b.cards[card["card_id"]] = card
	b.merchants[merchant["merchant_id"]] = merchant
	return merchant["merchant_id"]
}

func (b *business) checkPayments(t *testing.T, date time.Time, rows []row, count int, changedMerchant string) {
	t.Helper()
	if len(rows) != count {
		t.Errorf("%d payments, want %d", len(rows), count)
	}
	currencies := map[string]bool{}
	atMidnight := false
	for i, p := range rows {
		if id := fmt.Sprintf("pay_%s_%06d", date.Format("20060102"), i+1); p["payment_id"] != id {
			t.Errorf("payment_id = %q, want %q", p["payment_id"], id)
		}
		card, knownCard := b.cards[p["card_id"]]
		if _, ok := b.merchants[p["merchant_id"]]; !ok || !knownCard {
			t.Errorf("unknown card or merchant: %v", p)
		}
		if !decimalText.MatchString(p["amount"]) || p["amount"] == "0.00" {
			t.Errorf("amount is not a numeric(12,2) above 0: %v", p)
		}
		oneOf(t, p, "currency", "EUR", "USD", "GBP", "CHF", "JPY")
		currencies[p["currency"]] = true
		if p["currency"] == "JPY" && p["amount"][len(p["amount"])-3:] != ".00" {
			t.Errorf("JPY amount is not whole: %v", p)
		}
		created, err := time.Parse(time.RFC3339Nano, p["created_at"])
		if err != nil || created.Before(date) || !created.Before(date.AddDate(0, 0, 1)) {
			t.Errorf("created_at is not on %s UTC: %v", date.Format(time.DateOnly), p)
		}
		if p["updated_at"] != p["created_at"] {
			t.Errorf("updated_at differs from created_at: %v", p)
		}
		if p["created_at"] == timestamp(date) && (changedMerchant == "" || p["merchant_id"] == changedMerchant) {
			atMidnight = true
		}
		switch {
		case card["status"] == "blocked":
			oneOf(t, p, "status", "declined")
			oneOf(t, p, "decline_reason", "card_blocked")
		case p["status"] == "declined":
			oneOf(t, p, "decline_reason", "insufficient_funds")
		default:
			oneOf(t, p, "status", "approved")
			oneOf(t, p, "decline_reason", "")
		}
		b.declines[p["decline_reason"]]++
		if card["status"] == "active" {
			b.onActiveCards++
		}
	}
	if len(currencies) != 5 {
		t.Errorf("currencies on %s = %v, want all five", date.Format(time.DateOnly), currencies)
	}
	if !atMidnight {
		t.Errorf("no payment at 00:00:00Z on the changed merchant %q", changedMerchant)
	}
}
