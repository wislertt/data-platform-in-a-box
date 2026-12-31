with dated as (
    select
        _logical_date,
        currency,
        rate_date,
        units_per_eur,
        row_number() over (partition by _logical_date, currency order by rate_date desc) as age
    from {{ source("raw", "ecb_fx_rates") }}
    where rate_date <= _logical_date
),

latest as (
    select _logical_date, currency, units_per_eur, rate_date
    from dated
    where age = 1
),

with_euro as (
    select _logical_date, currency, units_per_eur, rate_date
    from latest
    union all
    select
        _logical_date,
        cast('EUR' as varchar) as currency,
        cast(1 as decimal(18, 8)) as units_per_eur,
        max(rate_date) as rate_date
    from latest
    group by _logical_date
)

select
    currency,
    units_per_eur,
    rate_date,
    _logical_date,
    {{ run_metadata_columns() }}
from with_euro
