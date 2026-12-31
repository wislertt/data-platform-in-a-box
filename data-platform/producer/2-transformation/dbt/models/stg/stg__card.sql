with copies as (
    select
        *,
        row_number() over (partition by card_id, updated_at order by _logical_date) as copy_number
    from {{ source("raw", "oltp_cards") }}
)

select
    card_id,
    customer_id,
    brand,
    last4,
    status,
    created_at,
    updated_at,
    _logical_date,
    {{ run_metadata_columns() }}
from copies
where copy_number = 1
