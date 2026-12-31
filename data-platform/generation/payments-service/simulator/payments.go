package simulator

import (
	"fmt"
	"slices"
	"time"
)

const (
	statusApproved           = "approved"
	statusDeclined           = "declined"
	insufficientFundsPercent = 3
)

var currencies = []string{"EUR", "USD", "GBP", "CHF", "JPY"}

func payments(cards []Card, merchants []Merchant, changedMerchant string, date time.Time, seed int64, count int) []Payment {
	random := stream(seed, date, "payments")

	times := []time.Time{date}
	for range count - 1 {
		times = append(times, date.Add(time.Duration(random.Int64N((24*time.Hour).Microseconds()))*time.Microsecond))
	}
	slices.SortFunc(times, time.Time.Compare)

	// these positions take one currency each, so that all of them appear
	certain := random.Perm(count)[:len(currencies)]

	day := make([]Payment, count)
	for i, at := range times {
		card := pick(random, cards)
		merchant := pick(random, merchants).MerchantID
		if i == 0 && changedMerchant != "" {
			merchant = changedMerchant
		}
		currency := pick(random, currencies)
		if n := slices.Index(certain, i); n >= 0 {
			currency = currencies[n]
		}
		// 1.00 to 500.00 of the currency, or 100 to 50,000 yen, which has no minor unit
		amount := Amount(100 + random.IntN(49_901))
		if currency == "JPY" {
			amount *= 100
		}
		status, reason := statusApproved, ""
		switch {
		case card.Status == statusBlocked:
			status, reason = statusDeclined, "card_blocked"
		case random.IntN(100) < insufficientFundsPercent:
			status, reason = statusDeclined, "insufficient_funds"
		}
		day[i] = Payment{
			PaymentID:  fmt.Sprintf("pay_%s_%06d", date.Format("20060102"), i+1),
			CardID:     card.CardID,
			MerchantID: merchant,
			Amount:     amount,
			Currency:   currency,
			Status:     status,
			CreatedAt:  at, UpdatedAt: at,
		}
		if reason != "" {
			day[i].DeclineReason = &reason
		}
	}
	return day
}
