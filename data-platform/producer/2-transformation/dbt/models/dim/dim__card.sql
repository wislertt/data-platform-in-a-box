select
    card_sk,
    card_id,
    customer_id,
    brand,
    last4,
    status,
    valid_from,
    valid_to,
    valid_to is null as is_current,
    {{ utc_date("valid_from") }} as _logical_date,
    {{ run_metadata_columns() }}
from {{ ref("dim__card_history") }}
