// Package simulator plays the business: it turns a seed and a logical date into one day of rows.
package simulator

import (
	"errors"
	"fmt"
	"time"
)

var firstLogicalDate = populationCreatedAt.AddDate(0, 0, 1)

// Simulate returns the rows that the logical date `date`, a UTC midnight, writes on top of `state`,
// with `count` payments. The same arguments give the same rows, and `state` is left as it was.
func Simulate(state State, date time.Time, seed int64, count int) (Day, error) {
	switch {
	case !date.Equal(date.UTC().Truncate(24 * time.Hour)):
		return Day{}, fmt.Errorf("logical date %s is not a UTC midnight", date.Format(time.RFC3339))
	case date.Before(firstLogicalDate):
		return Day{}, fmt.Errorf("logical date %s is before %s",
			date.Format(time.DateOnly), firstLogicalDate.Format(time.DateOnly))
	case count < len(currencies):
		return Day{}, fmt.Errorf("%d payments cannot show all %d currencies", count, len(currencies))
	case (len(state.Cards) == 0) != (len(state.Merchants) == 0):
		return Day{}, errors.New("the state has cards or merchants, but not both")
	}
	date = date.UTC()

	var day Day
	var cards []Card
	var merchants []Merchant
	changedMerchant := ""
	if len(state.Cards) == 0 {
		day = population(seed)
		cards, merchants = day.Cards, day.Merchants
	} else {
		cards, merchants = byCardID(state.Cards), byMerchantID(state.Merchants)
		card, merchant := changes(cards, merchants, date, seed)
		day = Day{Cards: []Card{card}, Merchants: []Merchant{merchant}}
		changedMerchant = merchant.MerchantID
	}
	day.Payments = payments(cards, merchants, changedMerchant, date, seed, count)
	return day, nil
}
