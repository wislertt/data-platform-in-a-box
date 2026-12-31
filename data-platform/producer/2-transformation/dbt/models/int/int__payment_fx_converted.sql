select
    payment.payment_id,
    -- doubles, because Trino and DuckDB divide decimals differently
    cast(
        round(cast(payment.amount as double) / cast(rate.units_per_eur as double), 2) as decimal(14, 2)
    ) as amount_eur,
    rate.units_per_eur,
    rate.rate_date as fx_rate_date,
    payment._logical_date,
    {{ run_metadata_columns() }}
from {{ ref("stg__payment") }} as payment
-- left, so a payment with no rate fails a not-null test instead of vanishing
left join {{ ref("stg__fx_rate") }} as rate
    on payment._logical_date = rate._logical_date and payment.currency = rate.currency
