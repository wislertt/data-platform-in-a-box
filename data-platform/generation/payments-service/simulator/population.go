package simulator

import (
	"fmt"
	"math/rand/v2"
	"time"
)

const (
	customerCount = 500
	cardCount     = 800
	merchantCount = 200
)

var populationCreatedAt = time.Date(2025, 12, 31, 0, 0, 0, 0, time.UTC)

type place struct{ country, tz string }

var places = []place{
	{"AT", "Europe/Vienna"},
	{"CH", "Europe/Zurich"},
	{"DE", "Europe/Berlin"},
	{"ES", "Europe/Madrid"},
	{"FR", "Europe/Paris"},
	{"GB", "Europe/London"},
	{"IT", "Europe/Rome"},
	{"JP", "Asia/Tokyo"},
	{"NL", "Europe/Amsterdam"},
	{"US", "America/New_York"},
}

var (
	brands         = []string{"visa", "mastercard"}
	riskCategories = []string{"low", "medium", "high"}
	nameStarts     = []string{"Amber", "Cedar", "Harbour", "Juniper", "Maple", "North", "River", "Summit"}
	nameEnds       = []string{"Books", "Cafe", "Cycles", "Electronics", "Grocery", "Pharmacy", "Studio", "Travel"}
)

const (
	statusActive  = "active"
	statusBlocked = "blocked"
)

func population(seed int64) Day {
	at := populationCreatedAt
	random := func(name string) *rand.Rand { return stream(seed, at, name) }
	var day Day

	customers := random("customers")
	for n := 1; n <= customerCount; n++ {
		home := pick(customers, places)
		day.Customers = append(day.Customers, Customer{
			CustomerID:  fmt.Sprintf("cus_%06d", n),
			CountryCode: home.country, TZ: home.tz,
			CreatedAt: at, UpdatedAt: at,
		})
	}

	cards := random("cards")
	for n := 1; n <= cardCount; n++ {
		owner := day.Customers[(n-1)%customerCount]
		if n > customerCount {
			owner = pick(cards, day.Customers)
		}
		day.Cards = append(day.Cards, Card{
			CardID:     fmt.Sprintf("card_%06d", n),
			CustomerID: owner.CustomerID,
			Brand:      pick(cards, brands),
			Last4:      fmt.Sprintf("%04d", cards.IntN(10_000)),
			Status:     statusActive,
			CreatedAt:  at, UpdatedAt: at,
		})
	}

	merchants := random("merchants")
	for n := 1; n <= merchantCount; n++ {
		home := pick(merchants, places)
		day.Merchants = append(day.Merchants, Merchant{
			MerchantID:   fmt.Sprintf("mer_%06d", n),
			Name:         pick(merchants, nameStarts) + " " + pick(merchants, nameEnds),
			RiskCategory: pick(merchants, riskCategories),
			CountryCode:  home.country, TZ: home.tz,
			CreatedAt: at, UpdatedAt: at,
		})
	}
	return day
}
