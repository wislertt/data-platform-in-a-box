select
    card_sk,
    card_id,
    status,
    valid_from,
    valid_to,
    valid_to is null as is_current,
    _logical_date,
    {{ run_metadata_columns() }}
from {{ ref("dim__toy_card_history") }}
