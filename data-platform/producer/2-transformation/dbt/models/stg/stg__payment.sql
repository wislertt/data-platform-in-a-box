select
    payment_id,
    card_id,
    merchant_id,
    amount,
    currency,
    status,
    decline_reason,
    created_at,
    updated_at,
    _logical_date,
    {{ run_metadata_columns() }}
from {{ source("raw", "oltp_payments") }}
