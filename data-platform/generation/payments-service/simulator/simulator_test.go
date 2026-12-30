package simulator_test

import (
	"maps"
	"math/rand/v2"
	"reflect"
	"slices"
	"testing"
	"time"

	"github.com/wislertt/data-platform-in-a-box/data-platform/generation/payments-service/simulator"
)

var firstDate = time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)

func simulate(t *testing.T, state simulator.State, date time.Time, seed int64) simulator.Day {
	t.Helper()
	day, err := simulator.Simulate(state, date, seed, 1000)
	if err != nil {
		t.Fatal(err)
	}
	return day
}

func TestTheFirstDayCreatesThePopulation(t *testing.T) {
	day := simulate(t, simulator.State{}, firstDate, 42)
	got := [3]int{len(day.Customers), len(day.Cards), len(day.Merchants)}
	if want := [3]int{500, 800, 200}; got != want {
		t.Fatalf("customers, cards, merchants = %v, want %v", got, want)
	}
}

// after is the state once `day` is written on top of `state`.
func after(state simulator.State, day simulator.Day) simulator.State {
	cards := map[string]simulator.Card{}
	for _, card := range append(slices.Clone(state.Cards), day.Cards...) {
		cards[card.CardID] = card
	}
	merchants := map[string]simulator.Merchant{}
	for _, merchant := range append(slices.Clone(state.Merchants), day.Merchants...) {
		merchants[merchant.MerchantID] = merchant
	}
	return simulator.State{
		Cards:     slices.Collect(maps.Values(cards)),
		Merchants: slices.Collect(maps.Values(merchants)),
	}
}

func TestALaterDayChangesOneCardAndOneMerchant(t *testing.T) {
	state := after(simulator.State{}, simulate(t, simulator.State{}, firstDate, 42))
	day := simulate(t, state, firstDate.AddDate(0, 0, 1), 42)
	got := [3]int{len(day.Customers), len(day.Cards), len(day.Merchants)}
	if want := [3]int{0, 1, 1}; got != want {
		t.Fatalf("customers, cards, merchants = %v, want %v", got, want)
	}
}

func TestThirtyDaysKeepTheRules(t *testing.T) {
	state, rules := simulator.State{}, newBusiness()
	for n := range 30 {
		date := firstDate.AddDate(0, 0, n)
		day := simulate(t, state, date, 42)
		rules.checkDay(t, date, encode(day), 1000)
		state = after(state, day)
	}
	rate := float64(rules.declines["insufficient_funds"]) / float64(rules.onActiveCards)
	if rate < 0.025 || rate > 0.035 {
		t.Errorf("insufficient_funds on %.4f of the payments on active cards, want about 0.03", rate)
	}
	if rules.declines["card_blocked"] == 0 {
		t.Error("no payment met a blocked card, so the card_blocked rule was never tried")
	}
}

// secondDayState is the state seed 42 leaves after its first day.
func secondDayState(t *testing.T) simulator.State {
	t.Helper()
	return after(simulator.State{}, simulate(t, simulator.State{}, firstDate, 42))
}

func TestTheSameInputGivesTheSameDayTenTimes(t *testing.T) {
	state := secondDayState(t)
	date := firstDate.AddDate(0, 0, 1)
	first := simulate(t, state, date, 42)
	for range 10 {
		// the order rows were read in from a database must not matter
		rand.Shuffle(len(state.Cards), func(i, j int) { state.Cards[i], state.Cards[j] = state.Cards[j], state.Cards[i] })
		rand.Shuffle(len(state.Merchants), func(i, j int) {
			state.Merchants[i], state.Merchants[j] = state.Merchants[j], state.Merchants[i]
		})
		if again := simulate(t, state, date, 42); !reflect.DeepEqual(again, first) {
			t.Fatal("the same state, date and seed gave another day")
		}
	}
}

func TestSimulateLeavesItsStateAsItWas(t *testing.T) {
	state := secondDayState(t)
	before := simulator.State{Cards: slices.Clone(state.Cards), Merchants: slices.Clone(state.Merchants)}
	simulate(t, state, firstDate.AddDate(0, 0, 1), 42)
	if !reflect.DeepEqual(state, before) {
		t.Fatal("Simulate changed the caller's state")
	}
}

func TestAnotherSeedGivesAnotherDay(t *testing.T) {
	one := simulate(t, simulator.State{}, firstDate, 42)
	other := simulate(t, simulator.State{}, firstDate, 43)
	for name, same := range map[string]bool{
		"cards":     reflect.DeepEqual(one.Cards, other.Cards),
		"merchants": reflect.DeepEqual(one.Merchants, other.Merchants),
		"payments":  reflect.DeepEqual(one.Payments, other.Payments),
	} {
		if same {
			t.Errorf("seeds 42 and 43 give the same %s", name)
		}
	}
}

func TestEveryPaymentOnABlockedCardIsDeclined(t *testing.T) {
	state := secondDayState(t)
	for i := range state.Cards {
		state.Cards[i].Status = "blocked"
	}
	day := simulate(t, state, firstDate.AddDate(0, 0, 1), 42)
	// the day's own change flips one card back to active
	unblocked := day.Cards[0].CardID
	for _, payment := range day.Payments {
		if payment.CardID == unblocked {
			continue
		}
		if payment.Status != "declined" || payment.DeclineReason == nil || *payment.DeclineReason != "card_blocked" {
			t.Fatalf("a payment on a blocked card is not declined as card_blocked: %+v", payment)
		}
	}
}

func TestSimulateRefusesWhatItCannotPlay(t *testing.T) {
	state := secondDayState(t)
	for name, call := range map[string]struct {
		state    simulator.State
		date     time.Time
		payments int
	}{
		"too few payments for five currencies": {state, firstDate, 4},
		"a time of day":                        {state, firstDate.Add(time.Hour), 1000},
		"a date before the business opened":    {state, firstDate.AddDate(0, 0, -1), 1000},
		"cards without merchants":              {simulator.State{Cards: state.Cards}, firstDate, 1000},
		"merchants without cards":              {simulator.State{Merchants: state.Merchants}, firstDate, 1000},
	} {
		if _, err := simulator.Simulate(call.state, call.date, 42, call.payments); err == nil {
			t.Errorf("%s: no error", name)
		}
	}
}

func TestFivePaymentsUseAllFiveCurrencies(t *testing.T) {
	day, err := simulator.Simulate(secondDayState(t), firstDate, 42, 5)
	if err != nil {
		t.Fatal(err)
	}
	currencies := map[string]bool{}
	for _, payment := range day.Payments {
		currencies[payment.Currency] = true
	}
	if len(currencies) != 5 {
		t.Fatalf("five payments use %d currencies, want 5", len(currencies))
	}
}
