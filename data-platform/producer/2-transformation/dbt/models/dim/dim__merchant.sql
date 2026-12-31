select
    merchant_sk,
    merchant_id,
    name,
    risk_category,
    country_code,
    tz,
    valid_from,
    valid_to,
    valid_to is null as is_current,
    {{ utc_date("valid_from") }} as _logical_date,
    {{ run_metadata_columns() }}
from {{ ref("dim__merchant_history") }}
