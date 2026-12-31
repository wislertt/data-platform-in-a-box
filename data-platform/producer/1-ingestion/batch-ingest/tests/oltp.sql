-- The OLTP tables of the batch payments spec, database `payments`; the simulator owns the real ones.
create table customer (
    customer_id text primary key,
    country_code text not null,
    tz text not null,
    created_at timestamptz(6) not null,
    updated_at timestamptz(6) not null
);
create table card (
    card_id text primary key,
    customer_id text not null references customer,
    brand text not null check (brand in ('visa', 'mastercard')),
    last4 text not null,
    status text not null check (status in ('active', 'blocked')),
    created_at timestamptz(6) not null,
    updated_at timestamptz(6) not null
);
create table merchant (
    merchant_id text primary key,
    name text not null,
    risk_category text not null check (risk_category in ('low', 'medium', 'high')),
    country_code text not null,
    tz text not null,
    created_at timestamptz(6) not null,
    updated_at timestamptz(6) not null
);
create table payment (
    payment_id text primary key,
    card_id text not null references card,
    merchant_id text not null references merchant,
    amount numeric(12, 2) not null check (amount > 0),
    currency text not null check (currency in ('EUR', 'USD', 'GBP', 'CHF', 'JPY')),
    status text not null check (status in ('approved', 'declined')),
    decline_reason text check (decline_reason in ('card_blocked', 'insufficient_funds')),
    created_at timestamptz(6) not null,
    updated_at timestamptz(6) not null,
    check ((decline_reason is null) = (status = 'approved'))
);
create table simulated_day (
    logical_date date primary key,
    seed bigint not null,
    payment_count integer not null,
    finished boolean not null
);
