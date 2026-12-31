CREATE TABLE IF NOT EXISTS customer (
    customer_id text PRIMARY KEY,
    country_code text NOT NULL,
    tz text NOT NULL,
    created_at timestamptz(6) NOT NULL,
    updated_at timestamptz(6) NOT NULL
);

CREATE TABLE IF NOT EXISTS card (
    card_id text PRIMARY KEY,
    customer_id text NOT NULL REFERENCES customer,
    brand text NOT NULL CHECK (brand IN ('visa', 'mastercard')),
    last4 text NOT NULL,
    status text NOT NULL CHECK (status IN ('active', 'blocked')),
    created_at timestamptz(6) NOT NULL,
    updated_at timestamptz(6) NOT NULL
);

CREATE TABLE IF NOT EXISTS merchant (
    merchant_id text PRIMARY KEY,
    name text NOT NULL,
    risk_category text NOT NULL CHECK (risk_category IN ('low', 'medium', 'high')),
    country_code text NOT NULL,
    tz text NOT NULL,
    created_at timestamptz(6) NOT NULL,
    updated_at timestamptz(6) NOT NULL
);

CREATE TABLE IF NOT EXISTS payment (
    payment_id text PRIMARY KEY,
    card_id text NOT NULL REFERENCES card,
    merchant_id text NOT NULL REFERENCES merchant,
    amount numeric(12, 2) NOT NULL CHECK (amount > 0),
    currency text NOT NULL CHECK (currency IN ('EUR', 'USD', 'GBP', 'CHF', 'JPY')),
    status text NOT NULL CHECK (status IN ('approved', 'declined')),
    decline_reason text CHECK (decline_reason IN ('card_blocked', 'insufficient_funds')),
    created_at timestamptz(6) NOT NULL,
    updated_at timestamptz(6) NOT NULL,
    CHECK ((status = 'approved') = (decline_reason IS NULL))
);

CREATE TABLE IF NOT EXISTS simulated_day (
    logical_date date PRIMARY KEY,
    seed bigint NOT NULL,
    payment_count integer NOT NULL,
    finished boolean NOT NULL
);
