package simulator

import (
	"fmt"
	"time"
)

// Customer is one row of table `customer`.
type Customer struct {
	CustomerID, CountryCode, TZ string
	CreatedAt, UpdatedAt        time.Time
}

// Card is one row of table `card`.
type Card struct {
	CardID, CustomerID, Brand, Last4, Status string
	CreatedAt, UpdatedAt                     time.Time
}

// Merchant is one row of table `merchant`.
type Merchant struct {
	MerchantID, Name, RiskCategory, CountryCode, TZ string
	CreatedAt, UpdatedAt                            time.Time
}

// State is what the business holds before a day, in any order; the zero value is an empty platform.
type State struct {
	Cards     []Card
	Merchants []Merchant
}

// Day holds the rows one logical date writes to each table: each is new or replaces the row with its id.
type Day struct {
	Customers []Customer
	Cards     []Card
	Merchants []Merchant
	Payments  []Payment
}

// Amount is money in minor units, hundredths of the currency's unit.
type Amount int64

// String is the amount as `numeric(12,2)` text.
func (a Amount) String() string { return fmt.Sprintf("%d.%02d", a/100, a%100) }

// Payment is one row of table `payment`.
type Payment struct {
	PaymentID, CardID, MerchantID string
	Amount                        Amount
	Currency, Status              string
	// nil, which is NULL, when the payment is approved
	DeclineReason        *string
	CreatedAt, UpdatedAt time.Time
}
