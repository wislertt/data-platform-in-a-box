with copies as (
    select
        *,
        row_number() over (partition by merchant_id, updated_at order by _logical_date) as copy_number
    from {{ source("raw", "oltp_merchants") }}
)

select
    merchant_id,
    name,
    risk_category,
    country_code,
    tz,
    created_at,
    updated_at,
    _logical_date,
    {{ run_metadata_columns() }}
from copies
where copy_number = 1
