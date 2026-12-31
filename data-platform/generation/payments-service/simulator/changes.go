package simulator

import (
	"cmp"
	"slices"
	"time"
)

func changes(cards []Card, merchants []Merchant, date time.Time, seed int64) (Card, Merchant) {
	card := &cards[stream(seed, date, "card-change").IntN(len(cards))]
	if card.Status == statusActive {
		card.Status = statusBlocked
	} else {
		card.Status = statusActive
	}
	card.UpdatedAt = date

	random := stream(seed, date, "merchant-change")
	merchant := &merchants[random.IntN(len(merchants))]
	others := slices.DeleteFunc(slices.Clone(riskCategories), func(category string) bool {
		return category == merchant.RiskCategory
	})
	merchant.RiskCategory = pick(random, others)
	merchant.UpdatedAt = date

	return *card, *merchant
}

// sorted copies, so the order the rows were read in cannot move a choice
func byCardID(cards []Card) []Card {
	return slices.SortedFunc(slices.Values(cards), func(a, b Card) int { return cmp.Compare(a.CardID, b.CardID) })
}

func byMerchantID(merchants []Merchant) []Merchant {
	return slices.SortedFunc(slices.Values(merchants), func(a, b Merchant) int {
		return cmp.Compare(a.MerchantID, b.MerchantID)
	})
}
